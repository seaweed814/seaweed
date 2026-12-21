"""Aggregate QC v3. Python 3.9+. Never write to the input directory implicitly."""
import csv, hashlib, io, json, re, shutil, sys, unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D, getcontext, Inexact
from pathlib import Path

getcontext().prec = 256
getcontext().traps[Inexact] = True
NUM = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
MISSING = {"blank", "not_measured", "not_detected", "entry_missing", "source_missing"}
CENSORED = {"below_limit", "above_limit", "censored"}

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def unique(pairs):
    d = {}
    for k,v in pairs:
        require(k not in d, "duplicate rule: "+k)
        d[k] = v
    return d

def dump(p, obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n",encoding="utf8")

def write(p, header, rows):
    with p.open("w",encoding="utf8",newline="") as f:
        w=csv.writer(f)
        w.writerow(header)
        w.writerows(rows)

def norm(s):
    return unicodedata.normalize("NFC",s).strip()

def num(s):
    require(isinstance(s,str) and re.fullmatch(NUM,s), "expected decimal string: "+repr(s))
    x=D(s)
    require(abs(x.adjusted())<=500 and len(x.as_tuple().digits)<=100, "decimal exceeds limits")
    return x

def validate(c,h):
    require(h and all(norm(x) for x in h) and len(set(h))==len(h),"missing or ambiguous header")
    require(c["source"].strip() and c["key"] and c["metrics"],"empty source, key or dictionary")
    require(not (set(c)-set("source encoding delimiter key compare ignore trim fold aliases key_missing metrics long wide duplicate".split())), "unknown configuration option")
    key=c["key"]
    require(isinstance(key,list) and all(isinstance(c.get(k),list) for k in ['compare','ignore']),"key/compare/ignore must be lists")
    for k,aliases in c.get("aliases",{}).items():
        for a,b in aliases.items():
            require(norm(a) and norm(b) and aliases.get(b,b)==b and a not in c.get("key_missing",{}).get(k,[]),"invalid/chained key alias "+k)
    require(len(key)==len(set(key)), "duplicate key column")
    require((set(c.get("trim",[]))|set(c.get("fold",[]))|set(c.get("aliases",{}))|set(c.get("key_missing",{})))<=set(key),"check key rules")
    require(c["duplicate"] in ["review","equal_first","valid_first"],"unknown duplicate policy")
    require(("wide" in c) != ("long" in c),"choose one layout")
    used=set(key)
    if "long" in c:
        layout=c["long"]
        require(set(layout)=={"metric","value","unit"} and len(set(layout.values()))==3,"long layout")
        require(not used.intersection(layout.values()),"metric is appended automatically")
        used.update(layout.values())
    else:
        require(c["wide"],"no measures")
        for field,s in c["wide"].items():
            require(field not in used and s["metric"] in c["metrics"],"invalid wide field "+field)
            require(set(s) in ({"metric","unit"},{"metric","fixed_unit"}),"wide unit mapping")
            used.add(field)
        uc={s["unit"] for s in c["wide"].values() if "unit" in s}
        require(not uc.intersection(used),"unit column overlap")
        used.update(uc)
    for field in c.get("compare",[])+c.get("ignore",[]):
        require(field not in used,"overlapping field "+field)
        used.add(field)
    require(used==set(h),"unmapped or absent fields: "+repr(used.symmetric_difference(h)))
    require(not set(key).intersection({"qc_id","qc_metric","qc_value","qc_unit","qc_state","qc_flags","qc_action","qc_peer","qc_field"}),"reserved qc_ heading")
    for name,r in c["metrics"].items():
        require(name.strip() and r["ref"].strip() and r["target"].strip() and r["units"],"incomplete "+name)
        require(not (set(r)-set("ref target units min max warn_min warn_max missing tokens decimal integer limits replacements".split())),"unknown metric rule "+name)
        require(r.get("decimal",".") in {".",","},"decimal mark")
        for option in ("integer","limits"):
            require(type(r.get(option,False)) is bool,"boolean required: "+option)
        for collection in ("tokens","missing","units"):
            require(all(norm(a)==a for a in r.get(collection,{})),"noncanonical dictionary token "+name)
        for a,b in r.get("tokens",{}).items():
            require(norm(a) and isinstance(b,str),"invalid token rule")
            ax,bx=(v.replace(",",".") if r.get("decimal")=="," else v for v in (a,b))
            require(not re.fullmatch(NUM,ax) or (re.fullmatch(NUM,bx) and num(ax)==num(bx)),"do not change valid source numbers")
        for u,f in r["units"].items():
            require(num(f)>0 and (u!=r["target"] or num(f)==1),"bad unit factor "+u)
        for lo,hi in [("min","max"),("warn_min","warn_max")]:
            if lo in r: num(r[lo])
            if hi in r: num(r[hi])
            if lo in r and hi in r: require(num(r[lo])<=num(r[hi]),"inverted interval")
        for code,reason in r.get("missing",{}).items():
            require(reason in MISSING|CENSORED|{"invalid_source"},"unsupported state "+reason)
            z=code.replace("−","-").replace(",",".") if r.get("decimal")=="," else code.replace("−","-")
            require(not re.fullmatch(NUM,z) or num(z)!=0,"zero sentinel forbidden")
        for a,b in r.get("replacements",{}).items():
            require(a and b and not any(ch.isdecimal() for ch in a+b) and a not in "+-.,eE<>","unsafe representation change")

def parse(raw,unit,r):
    info=dict(candidate=None,factor=None,parsed=None,limit=None,flags=[],steps=[])
    flags=info["flags"]
    steps=info["steps"]
    a,b=norm(raw),norm(unit)
    if a!=raw: steps.append("value:NFC+trim")
    if b!=unit: steps.append("unit:NFC+trim")
    if not r:
        return dict(info,state="unknown_metric",flags=["unknown_metric"])
    if b not in r["units"]: flags.append("unknown_unit")
    else: info["factor"]=r["units"][b]
    if a in r.get("missing",{}):
        state=r["missing"][a]
        return dict(info,state=state,flags=flags+[state],token=a)
    for before,after in r.get("replacements",{}).items():
        if before in a:
            a=a.replace(before,after)
            steps.append("replace:"+before+"→"+after)
    if a in r.get("tokens",{}):
        a=r["tokens"][a]
        steps.append("exact_token")
    if a[:1] in ("−","－"):
        a="-"+a[1:]
        steps.append("unicode_minus")
    info["token"]=a
    if a in r.get("missing",{}) or not a:
        state=r.get("missing",{}).get(a,"blank")
        flags.append(state)
        return dict(info,state=state)
    if r.get("decimal")==",":
        if "." in a: return dict(info,state="unparsed",flags=flags+["unexpected_dot"])
        if "," in a:
            a=a.replace(",",".")
            steps.append("decimal_comma")
    limit=re.fullmatch(r"(<=|>=|<|>|≤|≥)\s*("+NUM+")",a) if r.get("limits") is True else None
    try:
        x=num(limit[2] if limit else a)
    except ValueError:
        return dict(info,state="unparsed",flags=flags+["unparsed"])
    info["parsed"]=str(x)
    if limit:
        state="below_limit" if limit[1] in ["<","<=","≤"] else "above_limit"
        info["limit"]={"op":limit[1],"raw_number":str(x),"target_number":None}
        if info["factor"] is not None: info["limit"]["target_number"]=str(x*num(info["factor"]))
        return dict(info,state=state,flags=flags+[state])
    if info["factor"] is None: return dict(info,state="unknown_unit")
    f=num(info["factor"])
    y=x*f
    info["candidate"]=str(y)
    if f!=1: steps.append("scale")
    if b!=r["target"]: steps.append("unit_label")
    if ("min" in r and y<num(r["min"])) or ("max" in r and y>num(r["max"])):
        flags.append("outside_bounds")
    if r.get("integer") is True and y!=y.to_integral_value(): flags.append("noninteger")
    if flags: return dict(info,state="invalid")
    if ("warn_min" in r and y<num(r["warn_min"])) or ("warn_max" in r and y>num(r["warn_max"])):
        flags.append("soft_warning")
    return dict(info,state="zero" if not y else "valid")

def extract(c,raw):
    if "long" in c:
        s=c["long"]
        yield s["value"],norm(raw[s["metric"]]),s["unit"],raw[s["unit"]]
    else:
        for col,s in c["wide"].items():
            yield col,s["metric"],s.get("unit"),raw[s["unit"]] if "unit" in s else s["fixed_unit"]

def resolve(c,groups):
    decisions=[]
    for k,g in groups.items():
        if len(g)<2: continue
        ok=[t for t in g if t["action"]=="keep"]
        values={D(t["candidate"]) for t in ok}
        compare={tuple(t["raw"][col] for col in c["compare"]) for t in g}
        policy=c["duplicate"]
        reason="conflict" if len(values)>1 or len(compare)>1 else "ambiguous"
        winner=None
        if len(values)==len(compare)==1 and policy!="review" and (len(ok)==len(g) or policy=="valid_first"):
            winner=ok[0]
            reason="equal_first" if len(ok)==len(g) else "valid_first"
        decisions.append(dict(key=k,members=[t["id"] for t in g],selected=winner["id"] if winner else None,reason=reason))
        for t in g:
            t["group"]=g[0]["id"]
            t["decision"]=reason
            if winner is None:
                t["action"]="review"
                t["flags"].append("key_"+reason)
            elif t is not winner:
                t["peer"]=winner["id"]
                if t["action"]=="keep":
                    t["action"]="duplicate"
                    t["flags"].append("equivalent")
    return decisions

def summarize(g):
    n=len(g)
    keep=[t for t in g if t["action"]=="keep"]
    def ratio(k): return {"count":k,"denominator":n,"rate":round(k/n,8) if n else None}
    return dict(n=n,states=Counter(t["state"] for t in g),actions=Counter(t["action"] for t in g),
        flags=Counter(f for t in g for f in t["flags"]),
        missing=ratio(sum(t["state"] in MISSING for t in g)),
        censored=ratio(sum(t["state"] in CENSORED for t in g)),
        invalid=ratio(sum(t["state"] in {"invalid","invalid_source","unparsed"} for t in g)),
        duplicate_groups=len({t["group"] for t in g if t["group"]}),
        rows_in_groups=sum(bool(t["group"]) for t in g),
        scale_candidates=sum("scale" in t["steps"] for t in g),
        scaled_kept=sum("scale" in t["steps"] for t in keep),
        changed_value_kept=sum(t["candidate"]!=t["raw"][t["field"]] for t in keep),
        changed_unit_kept=sum(t["target"]!=t["raw_unit"] for t in keep),
        downstream_n=len(keep),zero_kept=sum(t["state"]=="zero" for t in keep))

def run(source,rules,out):
    data=source.read_bytes()
    spec=rules.read_bytes()
    c=json.loads(spec.decode("utf-8-sig"),object_pairs_hook=unique)
    text=data.decode(c.get("encoding","utf-8-sig"),errors="strict")
    require("\0" not in text and "\ufffd" not in text,"suspect encoding")
    reader=csv.reader(io.StringIO(text,newline=""),delimiter=c.get("delimiter",","),strict=True)
    h=next(reader,[])
    validate(c,h)
    cells,groups,records=[],defaultdict(list),[]
    for i,fields in enumerate(reader,1):
        require(len(fields)==len(h),f"ragged record {i}, line {reader.line_num}")
        raw=dict(zip(h,fields))
        records.append(raw)
        key=[]
        changes={}
        for col in c["key"]:
            a=raw[col]
            if col in c.get("trim",[]): a=norm(a)
            if col in c.get("fold",[]): a=a.casefold()
            a=c.get("aliases",{}).get(col,{}).get(a,a)
            if a!=raw[col]: changes[col]=a
            key.append(a)
        bad=[col for col,a in zip(c["key"],key) if not norm(a) or a in c.get("key_missing",{}).get(col,[])]
        for col,metric,uc,unit in extract(c,raw):
            r=c["metrics"].get(metric)
            t=parse(raw[col],unit,r)
            t.update(id=len(cells)+1,record=i,line_end=reader.line_num,field=col,raw=raw,
                     key=key,key_changes=changes,metric=metric,raw_unit=unit,unit_field=uc,
                     target=r["target"] if r else None,ref=r["ref"] if r else c["source"],
                     peer=None,group=None,decision="single")
            if bad:
                t["flags"].extend("missing_key:"+x for x in bad)
                t["decision"]="incomplete_key"
            elif r: groups[tuple(key+[metric])].append(t)
            t["action"]="keep" if not bad and t["state"] in {"valid","zero"} else "review"
            cells.append(t)
    decisions=resolve(c,groups)
    kept=[t for t in cells if t["action"]=="keep"]
    out.mkdir(parents=True,exist_ok=False)
    (out/"source.bin").write_bytes(data)
    (out/"rules.json").write_bytes(spec)
    for script in ["clean.py","verify.py"]:
        shutil.copyfile(Path(__file__).with_name(script),out/script)
    with (out/"audit.jsonl").open("w",encoding="utf8",newline="\n") as f:
        for t in cells: f.write(json.dumps(t,ensure_ascii=False,sort_keys=True)+"\n")
    header=c["key"]+["qc_metric","qc_value","qc_unit","qc_id","qc_field","qc_state","qc_action","qc_flags","qc_peer"]
    def row(t):
        return t["key"]+[t["metric"],t["candidate"] if t["action"]=="keep" else "",
              t["target"],t["id"],t["field"],t["state"],t["action"],"|".join(t["flags"]),t["peer"]]
    write(out/"all.csv",header,map(row,cells))
    write(out/"clean.csv",header,map(row,kept))
    write(out/"changes.csv",["id","record","field","before","candidate","after","unit_before","target","factor","key_changes","steps","flags","decision","action","peer","ref"],
          ([t["id"],t["record"],t["field"],t["raw"][t["field"]],t["candidate"],row(t)[len(c["key"])+1],
            t["raw_unit"],t["target"],t["factor"],json.dumps(t["key_changes"],ensure_ascii=False,sort_keys=True),
            "|".join(t["steps"]),"|".join(t["flags"]),t["decision"],t["action"],t["peer"],t["ref"]] for t in cells))
    report=dict(records=len(records),total=summarize(cells),groups=decisions,metrics={},fields={},columns={})
    for field in h:
        report["columns"][field]=dict(blank=sum(not norm(d[field]) for d in records),
            normalized_records=len({t["record"] for t in cells if field in t["key_changes"]}),
            source=c["source"])
    for attr,section,expected in [("metric","metrics",c["metrics"]),("field","fields",c.get("wide",{}) or [c["long"]["value"]])]:
        by=defaultdict(list)
        for t in cells: by[t[attr]].append(t)
        for name in sorted(set(by)|set(expected)): report[section][name]=summarize(by[name])
    dump(out/"quality.json",report)
    summary=[]
    for section in ["metrics","fields"]:
        for name,d in report[section].items():
            summary.append([section,name,d["n"],d["missing"]["count"],d["missing"]["rate"],
                d["censored"]["count"],d["invalid"]["count"],d["flags"].get("unknown_unit",0),
                d["flags"].get("soft_warning",0),d["duplicate_groups"],d["actions"].get("duplicate",0),
                d["actions"].get("review",0),d["scaled_kept"],d["zero_kept"],d["downstream_n"]])
    write(out/"profile.csv",["scope","name","input_n","missing_n","missing_rate","censored_n",
          "invalid_n","unknown_unit_n","warning_n","duplicate_groups","redundant_n","review_n",
          "scaled_kept","zero_kept","usable_n"],summary)
    status="empty" if not cells else "review" if any(t["flags"] and t["action"]!="duplicate" for t in cells) else "ok"
    dump(out/"run.json",dict(version="3.0",utc=datetime.now(timezone.utc).isoformat(),
         python=sys.version,seed=None,input_name=source.name,status=status,
         replay="python3 clean.py source.bin rules.json NEW_DIRECTORY",
         sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()}))
    print(status,len(records),"records",len(cells),"cells",len(kept),"kept")

if __name__=="__main__":
    if len(sys.argv)!=4: sys.exit("python clean.py SOURCE RULES NEW_DIRECTORY")
    run(*map(Path,sys.argv[1:]))
