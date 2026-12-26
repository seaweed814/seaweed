"""Independent ledger checks and deterministic replay. Use only your own trusted code."""
import csv, hashlib, io, json, re, sys, tempfile, subprocess, unicodedata
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path

def check(test,msg):
    if not test: raise ValueError(msg)

FW=str.maketrans({"．":".","＋":"+","０":"0","１":"1","２":"2","３":"3","４":"4","５":"5","６":"6","７":"7","８":"8","９":"9",
    "，":",","＜":"<","＞":">","＝":"=","％":"%"})
ZW="\u200b\u200c\u200d\u2060\ufeff"
MICRO="\u00b5"; MU="\u03bc"
def norm(s):
    return unicodedata.normalize("NFC",str(s)).strip().strip(ZW).strip()
def unmojibake(s):
    if not any(x in s for x in ("Ã","Â","â€","ï¿½")): return s
    for enc in ("latin-1","cp1252"):
        try: t=s.encode(enc).decode("utf-8")
        except (UnicodeEncodeError,UnicodeDecodeError): continue
        if t!=s: return t
    return s
def unit_canon(u,units):
    u=unmojibake(u)
    seen=set(); cands=[]
    def add(x):
        if x and x not in seen: seen.add(x); cands.append(x)
    add(u); t=unicodedata.normalize("NFKC",u); add(t)
    for base in (t,u):
        add(base.replace(MICRO,MU)); add(base.replace(MU,MICRO))
    for base in (t,t.replace(MICRO,MU)):
        n=base.replace("·","/").replace("⋅","/").replace("∙","/").replace("*","/")
        n=re.sub(r"\s*/\s*","/",n)
        n=re.sub(r"([A-Za-zμ]+)\s+([A-Za-zμ]+)\s*(?:\^)?\s*[-−]\s*1\b",r"\1/\2",n)
        n=re.sub(r"\s+","",n); add(n)
        add(n.replace("mcg","μg")); add(re.sub(r"(?<![A-Za-z])ug(?=/|mL|ml|L|l|$)", "μg", n))
        if n.casefold() in {"percent","percentage"}: add("%")
    for x in cands:
        if x in units: return x
    for x in cands:
        hits=[k for k in units if k.casefold()==x.casefold()]
        if len(hits)==1: return hits[0]
    raise ValueError("unit not in dictionary: "+repr(u))
SUP_MAP=str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺","0123456789-+")
def _sup(a):
    m=re.search(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+",a)
    return (a[:m.start()]+"^"+m.group(0).translate(SUP_MAP)+a[m.end():]) if m else a
def _split_suffix(a,units):
    sci=r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)\s*[×xX]\s*10\s*(?:\^)?\s*(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+|[+-]?\d+)"
    plain=r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?(?:[eE][+-]?\d+)?|[+-]?(?:\d[\d.,]*|[.,]\d+)(?:[eE][+-]?\d+)?"
    m=re.fullmatch(r"\s*(<=|>=|<|>|≤|≥)?\s*("+sci+"|"+plain+r")\s*(\(?[^\d\s+-][^\n]*?\)?)\s*",a)
    if not m: return None
    op,val,u=(m.group(1) or ""),m.group(2),m.group(3).strip()
    if u.startswith("(") and u.endswith(")"): u=u[1:-1].strip()
    if not u or len(u)>24: return None
    try: known=unit_canon(u,units); looks=bool(re.search(r"[/%µμ]|^[A-Za-zμµ]{2,}$",u))
    except ValueError: known=None; looks=bool(re.search(r"[/%µµμ]|^[A-Za-zµμ]{2,}$",u))
    if known is None and not looks: return None
    return (op+" "+val).strip(), (known if known is not None else u)
def _sci(a):
    t=unicodedata.normalize("NFKC",a).replace("−","-").replace("–","-").replace("—","-")
    m=re.fullmatch(r"\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+))\s*[×xX]\s*10\s*(?:\^)?\s*([+-]?\d+)\s*",t)
    return (m.group(1).replace(",",".")+"E"+m.group(2)) if m else a
def canon(a,r,units=None,unit_hint=None):
    """Same representation repairs as clean.py, re-implemented for the replay check.
    Returns (numeric_text, canonical_unit_key_or_None)."""
    a=norm(a)
    a=unmojibake(a)
    unit_key_hint=None
    if unit_hint not in (None,""):
        unit_key_hint=unit_canon(norm(unit_hint),units)
    for before,after in r.get("replacements",{}).items(): a=a.replace(before,after)
    tok=r.get("tokens",{}).get(a,a)
    if not isinstance(tok,str): tok=str(tok)
    if tok!=a: a=tok
    if a[:1] in "−－–—": a="-"+a[1:]
    a=a.translate(FW)
    a=_sup(a)
    sp=_split_suffix(a,units) if units is not None else None
    if sp:
        a,suf=sp
        suf_key=unit_canon(suf,units)
        if unit_key_hint is None:
            unit_key_hint=suf_key
        elif unit_key_hint!=suf_key:
            if not (units is not None and unit_key_hint in units and suf_key in units
                    and F(units[unit_key_hint])==F(units[suf_key])):
                raise ValueError("unit conflict: field "+unit_key_hint+" cell "+suf_key)
    a="".join(ch for ch in a if ch not in "\u00a0\u2007\u2009\u202f"+ZW)
    a=unicodedata.normalize("NFKC",a)
    if r.get("decimal")==",":
        if re.fullmatch(r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?",a): a=re.sub(r"[ \u00a0\u202f]","",a)
    elif re.fullmatch(r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?",a):
        a=re.sub(r"[ \u00a0\u202f]","",a)
    if r.get("decimal")==",":
        if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?",a): a=a.replace(".","").replace(",",".")
        elif "," in a: a=a.replace(",",".")
    elif re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?",a):
        a=a.replace(",","")
    if a[:1] in "−－–—": a="-"+a[1:]
    a=_sci(a)
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",a):
        t=unicodedata.normalize("NFKC",a)
        if t!=a: a=t
    return a,unit_key_hint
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
    data=(p/"source.bin").read_bytes()
    enc=c.get("encoding","utf-8-sig")
    try:
        text=data.decode(enc,errors="strict")
    except UnicodeDecodeError:
        if data[:2] in (b'\xff\xfe',b'\xfe\xff'): text=data.decode("utf-16",errors="strict")
        else: raise
    src=csv.DictReader(io.StringIO(text,newline=""),delimiter=c.get("delimiter",","))
    records=[{unicodedata.normalize("NFC",k).strip():v for k,v in r.items()} for r in src]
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
            s=c["long"] if "long" in c else c["wide"][field]
            if "unit" in s:
                raw_unit=norm(raw[s["unit"]])
                if t.get("unit_source")=="embedded":
                    try: unit_canon(raw_unit,r["units"])
                    except ValueError: raw_unit=""  # unknown column label overridden by explicit cell unit
            else:
                raw_unit=norm(s["fixed_unit"])
                if t.get("unit_source")=="embedded":
                    # explicit cell suffix was logged as the source unit; recover it from raw[field]
                    try: _, emb=_split_suffix(_sup(unicodedata.normalize("NFKC", norm(unmojibake(raw[field])).translate(FW))), r["units"])
                    except Exception: emb=None
                    if emb:
                        try: raw_unit=unit_canon(emb,r["units"])
                        except ValueError: raw_unit=emb
            a,unit=canon(raw[field],r,r["units"],raw_unit)
            check(a and a not in r.get("missing",{}),label+" missing")
            check(unit is not None and unit in r["units"],label+" unit")
            scale=F(r["units"][unit])
            y=F(a)*scale
            if t.get("unit_used") is not None:
                uu=t["unit_used"]
                check(uu in r["units"] and unit in r["units"] and F(r["units"][uu])==F(r["units"][unit]),label+" unit origin")
            check(y==F(row["qc_value"])==F(t["candidate"]) and row["qc_unit"]==r["target"] and
                  (r.get("min") is None or F(r["min"])<=y) and (r.get("max") is None or y<=F(r["max"])) and
                  (not r.get("integer") or y.denominator==1),label+" numeric")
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
    for k in [unicodedata.normalize("NFC",x).strip() for x in src.fieldnames]:
        check(q["columns"][k]["blank"]==sum(not r[k].strip() for r in records) and
              q["columns"][k]["normalized_records"]==sum(k in t["key_changes"] for t in log[::len(fields)]),k+" field counts")
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/"replay"
        subprocess.run([sys.executable,Path(__file__).with_name("clean.py"),p/"source.bin",p/"rules.json",dest],check=True,stdout=subprocess.PIPE)
        for name in names:
            check((p/name).read_bytes()==(dest/name).read_bytes(),"replay "+name)
        check(load("run.json")["status"]==json.loads((dest/"run.json").read_text(encoding="utf8"))["status"],"status")
    print("verified",len(records),"records",len(log),"cells",len(clean),"kept; replay identical")

def _kind(exc):
    if isinstance(exc,(FileNotFoundError,IsADirectoryError)):return "input_missing","核对路径与文件名；不要把它当空表"
    if isinstance(exc,PermissionError):return "permission_denied","换可读副本或申请权限"
    if isinstance(exc,FileExistsError):return "export_failed","换一个全新输出目录"
    if isinstance(exc,(ValueError,KeyError,IndexError)):return "rule_mismatch","按 error 指出的字段核对配置与产物，不要重试同一条命令"
    return "runtime_error","保留本目录与消息，向用户报告失败"

def _cli():
    if len(sys.argv)!=2:raise ValueError("verify.py OUTPUT_DIRECTORY")
    verify(Path(sys.argv[1]))

if __name__=="__main__":
    try:
        _cli()
    except Exception as exc:
        kind,hint=_kind(exc)
        info=dict(status="failed",command="verify",kind=kind,hint=hint,
                  error=type(exc).__name__+": "+str(exc)[:400],cwd=str(Path.cwd()))
        payload=json.dumps(info,ensure_ascii=False,indent=1)+"\n"
        for name in ("failure.json","FAILED.txt"):
            try:(Path.cwd()/name).write_text(payload,encoding="utf8")
            except OSError:pass
        print("FAILED",kind,info["error"][:400],file=sys.stderr)
        print("FAILED",kind,"see",Path.cwd()/"failure.json")
        sys.exit(3)
