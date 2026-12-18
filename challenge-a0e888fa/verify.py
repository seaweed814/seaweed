"""Independent ledger checks and deterministic replay. Use only your own trusted code."""
import csv, hashlib, io, json, sys, tempfile, subprocess, unicodedata
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path

def check(test,msg):
    if not test: raise ValueError(msg)

def verify(p):
    def load(name):
        return json.loads((p/name).read_text(encoding="utf-8-sig"))
    def table(name):
        with (p/name).open(encoding="utf8",newline="") as f:
            return list(csv.DictReader(f))
    manifest=load("run.json")
    names={"clean.py","verify.py","rules.json","source.bin","audit.jsonl","quality.json","clean.csv","all.csv","changes.csv"}
    names.add("profile.csv")
    check(names==set(manifest["sha256"]),"manifest files")
    for name,h in manifest["sha256"].items():
        check(hashlib.sha256((p/name).read_bytes()).hexdigest()==h,"hash "+name)
    c=load("rules.json")
    q=load("quality.json")
    src=csv.DictReader(io.StringIO((p/"source.bin").read_bytes().decode(c.get("encoding","utf-8-sig")),newline=""),delimiter=c.get("delimiter",","))
    records=list(src)
    with (p/"audit.jsonl").open(encoding="utf8") as f:
        log=[json.loads(line) for line in f]
    allrows,clean,changes=map(table,["all.csv","clean.csv","changes.csv"])
    fields=list(c["wide"]) if "wide" in c else [c["long"]["value"]]
    check(q["records"]==len(records) and len(records)*len(fields)==len(log)==len(allrows)==len(changes),"coverage")
    check([row for row in allrows if row["qc_action"]=="keep"]==clean,"clean subset")
    keys=set()
    groups=defaultdict(list)
    for i,(t,row,ch) in enumerate(zip(log,allrows,changes),1):
        record=(i-1)//len(fields)+1
        field=fields[(i-1)%len(fields)]
        raw=records[record-1]
        label=f"{record}:{field}"
        check(t["id"]==i and str(i)==row["qc_id"]==ch["id"] and t["record"]==record and
              t["field"]==row["qc_field"]==ch["field"]==field and raw==t["raw"] and ch["before"]==raw[field],label+" origin")
        key=[]
        for k in c["key"]:
            a=raw[k]
            if k in c.get("trim",[]): a=unicodedata.normalize("NFC",a).strip()
            if k in c.get("fold",[]): a=a.casefold()
            key.append(c.get("aliases",{}).get(k,{}).get(a,a))
        check(key==t["key"]==[row[k] for k in c["key"]],label+" key")
        check(row["qc_action"]==t["action"]==ch["action"] and row["qc_state"]==t["state"] and
              row["qc_value"]==ch["after"] and row["qc_flags"]==ch["flags"]=="|".join(t["flags"]),label+" action")
        k=tuple(key+[t["metric"]])
        if t["decision"]!="incomplete_key" and t["metric"] in c["metrics"]: groups[k].append(i)
        if t["action"]=="keep":
            check(k not in keys and t["state"] in {"valid","zero"},label+" uniqueness")
            keys.add(k)
            r=c["metrics"][t["metric"]]
            a=unicodedata.normalize("NFC",raw[field]).strip()
            for before,after in r.get("replacements",{}).items(): a=a.replace(before,after)
            a=r.get("tokens",{}).get(a,a)
            check(a and a not in r.get("missing",{}),label+" missing")
            if r.get("decimal")==",": a=a.replace(",",".")
            s=c["long"] if "long" in c else c["wide"][field]
            unit=raw[s["unit"]] if "unit" in s else s["fixed_unit"]
            scale=F(r["units"][unicodedata.normalize("NFC",unit).strip()])
            y=F(a)*scale
            check(y==F(row["qc_value"])==F(t["candidate"]) and row["qc_unit"]==r["target"] and
                  F(r.get("min",y))<=y<=F(r.get("max",y)) and (not r.get("integer") or y.denominator==1),label+" numeric")
        else:
            check(row["qc_value"]=="" and t["action"] in {"review","duplicate"},label+" leakage")
            if t["action"]=="duplicate":
                winner=log[t["peer"]-1]
                check(winner["action"]=="keep" and winner["key"]==key and winner["metric"]==t["metric"]
                      and F(winner["candidate"])==F(t["candidate"]),label+" duplicate")
    repeated={k:v for k,v in groups.items() if len(v)>1}
    check(len(repeated)==len(q["groups"]) and repeated=={tuple(g["key"]):g["members"] for g in q["groups"]},"groups")
    for ids in repeated.values():
        check(all(log[j-1]["group"]==ids[0] for j in ids),"group links")
    def totals(items,d,name):
        n=len(items)
        retained=[x for x in items if x["action"]=="keep"]
        states=Counter(x["state"] for x in items)
        check(n==d["n"] and d["states"]==states and d["actions"]==Counter(x["action"] for x in items)
              and d["flags"]==Counter(f for x in items for f in x["flags"]),name+" counts")
        for item,codes in [("missing","blank entry_missing source_missing not_measured not_detected"),
                           ("censored","censored below_limit above_limit"),("invalid","unparsed invalid_source invalid")]:
            count=sum(states[k] for k in codes.split())
            check(d[item]==dict(count=count,denominator=n,rate=round(count/n,8) if n else None),name+" "+item)
        def scaled(x): return x["candidate"] is not None and F(x["factor"])!=1
        expected=dict(downstream_n=len(retained),zero_kept=sum(F(x["candidate"])==0 for x in retained),
            duplicate_groups=len({x["group"] for x in items}-{None}),rows_in_groups=sum(x["group"] is not None for x in items),
            changed_value_kept=sum(x["raw"][x["field"]]!=x["candidate"] for x in retained),
            changed_unit_kept=sum(x["raw_unit"]!=x["target"] for x in retained),
            scale_candidates=sum(map(scaled,items)),scaled_kept=sum(map(scaled,retained)))
        for k,v in expected.items(): check(d[k]==v,name+" "+k)
    totals(log,q["total"],"total")
    for attr,section,expected in [("field","fields",fields),("metric","metrics",c["metrics"])]:
        by=defaultdict(list)
        for t in log: by[t[attr]].append(t)
        check(set(q[section])==set(expected)|set(by),section+" coverage")
        for k,d in q[section].items(): totals(by[k],d,k)
    for k in src.fieldnames:
        check(q["columns"][k]["blank"]==sum(not r[k].strip() for r in records) and
              q["columns"][k]["normalized_records"]==sum(k in t["key_changes"] for t in log[::len(fields)]),k+" field counts")
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/"replay"
        subprocess.run([sys.executable,Path(__file__).with_name("clean.py"),p/"source.bin",p/"rules.json",dest],check=True,stdout=subprocess.PIPE)
        for name in names:
            check((p/name).read_bytes()==(dest/name).read_bytes(),"replay "+name)
        check(load("run.json")["status"]==json.loads((dest/"run.json").read_text(encoding="utf8"))["status"],"status")
    print("verified",len(records),"records",len(log),"cells",len(clean),"kept; replay identical")

if __name__=="__main__":
    verify(Path(sys.argv[1]))
