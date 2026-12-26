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

FULLWIDTH=str.maketrans({"．":".","＋":"+","０":"0","１":"1","２":"2","３":"3","４":"4","５":"5","６":"6","７":"7","８":"8","９":"9",
    "，":",","＜":"<","＞":">","＝":"=","％":"%"})
MICRO="\u00b5"
MU="\u03bc"
DASHES="−－–—"
SPACES="\u00a0\u2007\u2009\u202f\u200b\u200c\u200d\u2060\ufeff"
ZERO_WIDTH="\u200b\u200c\u200d\u2060\ufeff"
REASONS=MISSING|CENSORED|{"invalid_source"}

def norm(s):
    return unicodedata.normalize("NFC",str(s)).strip().strip(ZERO_WIDTH).strip()

def repair_mojibake(s):
    """Undo UTF-8-read-as-Latin-1/cp1252 mojibake when the round trip is clean."""
    if not any(x in s for x in ("Ã","Â","â€","ï¿½")): return s,None
    for enc in ("latin-1","cp1252"):
        try: t=s.encode(enc).decode("utf-8")
        except (UnicodeEncodeError,UnicodeDecodeError): continue
        if t!=s: return t,"encoded_as_"+enc
    return s,None

def reason_name(v):
    """Normalise dictionary missing-reason aliases to the machine vocabulary."""
    s=re.sub(r"[\s\-]+","_",unicodedata.normalize("NFKC",str(v)).strip().lower())
    aliases={"not_detected":"not_detected","nd":"not_detected","未检出":"not_detected",
             "not_measured":"not_measured","nm":"not_measured","未测":"not_measured","未测量":"not_measured",
             "entry_missing":"entry_missing","录入缺失":"entry_missing","漏录":"entry_missing",
             "source_missing":"source_missing","缺失":"source_missing","未知":"source_missing",
             "not_detected_":"not_detected","below_limit":"below_limit","bdl":"below_limit",
             "低于检出限":"below_limit","低于定量限":"below_limit","above_limit":"above_limit",
             "censored":"censored","删失":"censored","invalid_source":"invalid_source","无效":"invalid_source",
             "无效源值":"invalid_source","空白":"blank","blank":"blank"}
    if s in aliases: return aliases[s]
    return s if s in REASONS else None

def unit_candidates(b):
    """Ordered spellings of a unit label; the caller never guesses a dimension."""
    seen=set(); out=[]
    def add(x,step):
        if x and x not in seen:
            seen.add(x); out.append((x,step))
    add(b,None)
    t=unicodedata.normalize("NFKC",b)
    add(t,"nfkc")
    for base,prefix in ((t,"nfkc"),(b,None)):
        for u,ms in ((base.replace(MICRO,MU),"micro_sign"),(base.replace(MU,MICRO),"micro_sign")):
            add(u, ("nfkc+"+ms) if prefix=="nfkc" and u!=t else ms)
    for base in [t, t.replace(MICRO,MU)]:
        n=base.replace("·","/").replace("⋅","/").replace("∙","/").replace("*","/")
        n=re.sub(r"\s*/\s*","/",n)
        n=re.sub(r"([A-Za-zμ]+)\s+([A-Za-zμ]+)\s*(?:\^)?\s*[-−]\s*1\b",r"\1/\2",n)
        n=re.sub(r"\s+","",n)
        add(n,"notation")
        add(n.replace("mcg","μg"),"alias")
        add(re.sub(r"(?<![A-Za-z])ug(?=/|mL|ml|L|l|$)", "μg", n),"alias")
        if n.casefold() in {"percent","percentage"}: add("%","alias")
    return out

def unit_resolve(b,units):
    """Return (dictionary key, step trace) for a unit label; never invent a factor."""
    if not b: return None,None
    for cand,step in unit_candidates(b):
        if cand in units: return cand,step
    folded=defaultdict(list)
    for k in units: folded[k.casefold()].append(k)
    for cand,step in unit_candidates(b):
        hits=folded.get(cand.casefold(),[])
        if len(hits)==1:
            return hits[0], ((step+"+casefold") if step else "casefold")
    return None,None

def unit_key(b,units):
    return unit_resolve(b,units)

def code_lookup(mapping,key):
    """Exact code first; then NFKC and unique case-fold fallback (ND vs nd)."""
    if key in mapping: return mapping[key],None
    t=unicodedata.normalize("NFKC",key)
    if t in mapping: return mapping[t],"nfkc_code"
    matches=[k for k in mapping if k.casefold()==t.casefold()]
    if len(matches)==1: return mapping[matches[0]],"casefold_code"
    return None,None

def numeric_sentinel(key,mapping):
    """Recognise -999.0 / -999 as the same nonzero numeric sentinel."""
    t=key.replace("−","-").replace("–","-").replace("—","-")
    if not re.fullmatch(NUM,t): return None,None
    try: x=D(t)
    except Exception: return None,None
    hits=[]
    for k,v in mapping.items():
        z=unicodedata.normalize("NFKC",str(k)).replace("−","-").replace("–","-").replace("—","-")
        if re.fullmatch(NUM,z):
            try:
                if D(z)!=0 and D(z)==x: hits.append((k,v))
            except Exception: pass
    if len({v for k,v in hits})==1: return hits[0][1],"sentinel_equivalent"
    return None,None

SUP_MAP=str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺","0123456789-+")
def superscript_pow(a):
    m=re.search(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+",a)
    if not m: return a,False
    return a[:m.start()]+"^"+m.group(0).translate(SUP_MAP)+a[m.end():],True

def normalize_sci(a):
    """Accept 5.2 × 10^3 / 5.2×10³ / 5.2 x 10^3 as decimal scientific notation."""
    t=unicodedata.normalize("NFKC",a).replace("−","-").replace("–","-").replace("—","-")
    m=re.fullmatch(r"\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+))\s*[×xX]\s*10\s*(?:\^)?\s*([+-]?\d+)\s*",t)
    if not m: return a,None
    mant=m.group(1).replace(",",".")
    return mant+"E"+m.group(2),"sci_notation"

def split_embedded(s,units):
    """Split '5.2 mg/L' / '<500 µg/L' / '45 %' when the unit column is blank.
    Returns (numeric_part, unit_label) or None; never strips arbitrary prose."""
    sci=r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)\s*[×xX]\s*10\s*(?:\^)?\s*(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+|[+-]?\d+)"
    plain=r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?(?:[eE][+-]?\d+)?|[+-]?(?:\d[\d.,]*|[.,]\d+)(?:[eE][+-]?\d+)?"
    m=re.fullmatch(r"\s*(<=|>=|<|>|≤|≥)?\s*("+sci+"|"+plain+r")\s*(\(?[^\d\s+-][^\n]*?\)?)\s*",s)
    if not m: return None
    op,val,u=(m.group(1) or ""),m.group(2),m.group(3).strip()
    if u.startswith("(") and u.endswith(")"): u=u[1:-1].strip()
    if not u or len(u)>24: return None
    known,_=unit_resolve(u,units)
    looks_unit=bool(re.search(r"[/%µμ]|^[A-Za-zμµ]{2,}$",u))
    if not known and not looks_unit: return None
    return (op+" "+val).strip(),u

def num(s):
    if isinstance(s,(int,float)) and not isinstance(s,bool): s=str(s)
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
            require(all(norm(str(a))==str(a) for a in r.get(collection,{})),"noncanonical dictionary token "+name)
        for a,b in list(r.get("tokens",{}).items()):
            require(norm(a) and isinstance(b,(str,int,float)) and not isinstance(b,bool),"invalid token rule")
            b=str(b); r["tokens"][a]=b
            ax,bx=(v.replace(",",".") if r.get("decimal")=="," else v for v in (a,b))
            require(not re.fullmatch(NUM,ax) or (re.fullmatch(NUM,bx) and num(ax)==num(bx)),"do not change valid source numbers")
        for u,f in list(r["units"].items()):
            require(isinstance(f,(str,int,float)) and not isinstance(f,bool),"bad unit factor "+u)
            f=str(f); r["units"][u]=f
            to_target=any(c==r["target"] for c,_ in unit_candidates(u))
            require(num(f)>0 and (not to_target or num(f)==1),"bad unit factor "+u)
        for lo,hi in [("min","max"),("warn_min","warn_max")]:
            if r.get(lo) is not None:
                r[lo]=str(r[lo]); num(r[lo])
            if r.get(hi) is not None:
                r[hi]=str(r[hi]); num(r[hi])
            if r.get(lo) is not None and r.get(hi) is not None: require(num(r[lo])<=num(r[hi]),"inverted interval")
        for code,reason in list(r.get("missing",{}).items()):
            nr=reason_name(reason)
            require(nr is not None,"unsupported state "+str(reason))
            r["missing"][code]=nr
            z=code.replace("−","-").replace(",",".") if r.get("decimal")=="," else code.replace("−","-")
            require(not re.fullmatch(NUM,z) or num(z)!=0,"zero sentinel forbidden")
        for a,b in r.get("replacements",{}).items():
            require(isinstance(a,str) and isinstance(b,str),"invalid representation rule")
            require(a and b and not any(ch.isdecimal() for ch in a+b) and a not in "+-.,eE<>","unsafe representation change")

def parse(raw,unit,r,fixed=False):
    info=dict(candidate=None,factor=None,parsed=None,limit=None,flags=[],steps=[],unit_used=None,unit_source=None,embedded_unit=None)
    flags=info["flags"]
    steps=info["steps"]
    a,b=norm(raw),norm(unit)
    if a!=raw: steps.append("value:NFC+trim")
    if b!=unit: steps.append("unit:NFC+trim")
    if not r:
        return dict(info,state="unknown_metric",flags=["unknown_metric"])
    a,how=repair_mojibake(a)
    if how: steps.append("mojibake:"+how)
    b,how=repair_mojibake(b)
    if how: steps.append("unit_mojibake:"+how)
    # First check: raw dictionary sentinels (exact, NFKC or unique case-fold) before any authorised repair.
    val,code_how=code_lookup(r.get("missing",{}),a)
    if val is not None:
        if code_how: steps.append(code_how)
        return dict(info,state=val,flags=flags+[val],token=a)
    for before,after in r.get("replacements",{}).items():
        if before in a:
            a=a.replace(before,after)
            steps.append("replace:"+before+"→"+after)
    tok,code_how=code_lookup(r.get("tokens",{}),a)
    if tok is not None:
        a=str(tok); steps.append("exact_token")
        if code_how: steps.append("token_"+code_how)
    if a[:1] in DASHES:
        a="-"+a[1:]
        steps.append("unicode_minus")
    aw=a.translate(FULLWIDTH)
    if aw!=a: steps.append("fullwidth_normalize")
    a=aw
    a,sup_how=superscript_pow(a)
    if sup_how: steps.append("superscript_exponent")
    if any(c in a for c in SPACES):
        a="".join(c for c in a if c not in SPACES)
        steps.append("thin_space")
    # Mixed numeric+text cell: an explicit unit suffix on the value is split out.
    # - blank unit column: use the suffix;
    # - fixed_unit default (no source unit column): explicit suffix wins over the default;
    # - real unit column: accept suffix only when its factor equals the column unit,
    #   otherwise flag unit_conflict instead of silently choosing one.
    unit_from_value=False
    sp=split_embedded(a,r["units"])
    if sp:
        val_part,emb=sp
        if not b:
            a,b=val_part,emb; unit_from_value=True; info["embedded_unit"]=emb; steps.append("embedded_unit")
        elif fixed:
            a,b=val_part,emb; unit_from_value=True; info["embedded_unit"]=emb; steps.append("embedded_unit")
        else:
            fk,_=unit_key(b,r["units"]); ek,_=unit_key(emb,r["units"])
            if fk is not None and ek is not None:
                if num(r["units"][fk])==num(r["units"][ek]):
                    a=val_part; unit_from_value=True; info["embedded_unit"]=emb; steps.append("embedded_unit")
                else:
                    a=val_part; info["embedded_unit"]=emb; steps.append("embedded_unit_conflict")
                    flags.append("unit_conflict")
            elif fk is None and ek is not None:
                a,b=val_part,emb; unit_from_value=True; info["embedded_unit"]=emb
                steps.append("embedded_unit"); steps.append("embedded_override_unknown_field")
            elif fk is not None and ek is None:
                pass  # unit column authoritative; an unrecognised suffix is left for unparsed
            else:
                a,b=val_part,emb; unit_from_value=True; info["embedded_unit"]=emb; steps.append("embedded_unit")
    nt=unicodedata.normalize("NFKC",a)
    if nt!=a:
        a=nt; steps.append("nfkc")
    if r.get("decimal")==",":
        if re.fullmatch(r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?",a):
            a=re.sub(r"[ \u00a0\u202f]","",a); steps.append("space_thousands")
    elif re.fullmatch(r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?",a):
        a=re.sub(r"[ \u00a0\u202f]","",a); steps.append("space_thousands")
    if r.get("decimal")==",":
        if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?",a):
            a=a.replace(".","").replace(",",".")
            steps.append("decimal_comma_eu")
        elif "." in a and "," not in a: return dict(info,state="unparsed",flags=flags+["unexpected_dot"])
        elif "," in a:
            a=a.replace(",",".")
            steps.append("decimal_comma")
    elif re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?",a):
        a=a.replace(",","")
        steps.append("thousands_sep")
    if a[:1] in DASHES:
        a="-"+a[1:]; steps.append("unicode_minus")
    sa,how=normalize_sci(a)
    if how:
        a=sa; steps.append(how)
    info["token"]=a
    if a=="" or a in r.get("missing",{}):
        state=r.get("missing",{}).get(a,"blank")
        flags.append(state)
        return dict(info,state=state)
    val,code_how=code_lookup(r.get("missing",{}),a)
    if val is not None:
        if code_how: steps.append(code_how)
        flags.append(val)
        return dict(info,state=val)
    val,num_how=numeric_sentinel(a,r.get("missing",{}))
    if val is not None:
        if num_how: steps.append(num_how)
        flags.append(val)
        return dict(info,state=val)
    tok,code_how=code_lookup(r.get("tokens",{}),a)
    if tok is not None:
        a=str(tok); steps.append("token_after_norm")
        if code_how: steps.append("token_"+code_how)
    matched,uhow=unit_key(b,r["units"])
    if uhow: steps.append("unit_variant:"+uhow)
    if matched is None:
        flags.append("unknown_unit")
    else:
        info["factor"]=r["units"][matched]
        info["unit_used"]=matched
        info["unit_source"]="embedded" if unit_from_value else ("fixed" if fixed else "field")
    def match(s):
        return re.fullmatch(r"(<=|>=|<|>|≤|≥)\s*("+NUM+")",s) if r.get("limits") is True else None
    limit=match(a)
    try:
        x=num(limit[2] if limit else a)
    except ValueError:
        t=unicodedata.normalize("NFKC",a)
        if t==a: return dict(info,state="unparsed",flags=flags+["unparsed"])
        try: x=num(match(t)[2] if match(t) else t)
        except ValueError: return dict(info,state="unparsed",flags=flags+["unparsed"])
        a=t; limit=match(t); steps.append("nfkc")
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
    if matched!=r["target"]: steps.append("unit_label")
    if (r.get("min") is not None and y<num(r["min"])) or (r.get("max") is not None and y>num(r["max"])):
        flags.append("outside_bounds")
    if r.get("integer") is True and y!=y.to_integral_value(): flags.append("noninteger")
    if flags: return dict(info,state="invalid")
    if (r.get("warn_min") is not None and y<num(r["warn_min"])) or (r.get("warn_max") is not None and y>num(r["warn_max"])):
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
    enc=c.get("encoding","utf-8-sig")
    try:
        text=data.decode(enc,errors="strict")
    except UnicodeDecodeError:
        if data[:2] in (b'\xff\xfe',b'\xfe\xff'): text=data.decode("utf-16",errors="strict")
        else: raise
    require("\0" not in text and "\ufffd" not in text,"suspect encoding")
    reader=csv.reader(io.StringIO(text,newline=""),delimiter=c.get("delimiter",","),strict=True)
    h=next(reader,[])
    h=[norm(x) for x in h]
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
            t=parse(raw[col],unit,r,fixed=(uc is None))
            audit_unit=(t.get("embedded_unit") if (uc is None and t.get("unit_source")=="embedded" and t.get("embedded_unit")) else unit)
            t.update(id=len(cells)+1,record=i,line_end=reader.line_num,field=col,raw=raw,
                     key=key,key_changes=changes,metric=metric,raw_unit=audit_unit,unit_field=uc,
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
    steps=Counter(x for t in cells for x in t["steps"])
    repaired=sum(v for k,v in steps.items() if k.startswith(("mojibake","unit_mojibake","unit_variant","nfkc","thin_space","thousands_sep")))
    anomalies=[]
    if not cells: anomalies.append("empty_input")
    for col,d in report["columns"].items():
        if records and d["blank"]==len(records): anomalies.append("all_missing:"+col)
    for sec in ["metrics","fields"]:
        for name,d in report[sec].items():
            if d["flags"].get("unknown_unit"): anomalies.append("unknown_unit:"+name)
            if d["flags"].get("key_conflict"): anomalies.append("key_conflict:"+name)
    if repaired: anomalies.append("encoding_repaired:"+str(repaired))
    report=dict(report,status=status,anomalies=sorted(set(anomalies)))
    dump(out/"quality.json",report)
    dump(out/"run.json",dict(version="3.0",utc=datetime.now(timezone.utc).isoformat(),
         python=sys.version,seed=None,input_name=source.name,status=status,
         replay="python3 clean.py source.bin rules.json NEW_DIRECTORY",
         sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()}))
    print(status,len(records),"records",len(cells),"cells",len(kept),"kept")

KIND_HINT={"input_missing":"核对路径与文件名；不要把它当空表","permission_denied":"换可读副本或申请权限；不要把它当空表",
  "corrupt_file":"核对编码、分隔符、引号与是否截断；按 rules 的 encoding 重新导出后再跑，不要静默当空集",
  "rule_mismatch":"rules 与表头/字段对不上，先对齐配置再跑","runtime_error":"保留本目录与消息，向用户报告失败"}

def classify(exc):
    if isinstance(exc,FileNotFoundError) or isinstance(exc,IsADirectoryError): return "input_missing"
    if isinstance(exc,PermissionError): return "permission_denied"
    if isinstance(exc,(UnicodeDecodeError,csv.Error)): return "corrupt_file"
    msg=str(exc)
    if isinstance(exc,ValueError) and any(k in msg for k in ("ragged","suspect encoding","missing or ambiguous header","duplicate rule")): return "corrupt_file"
    if isinstance(exc,(ValueError,KeyError)): return "rule_mismatch"
    return "runtime_error"

def fail(source,rules,out,exc):
    kind=classify(exc)
    info=dict(status="failed",version="3.0",kind=kind,input=str(source),rules=str(rules),
              error=type(exc).__name__+": "+str(exc)[:400],hint=KIND_HINT[kind])
    out.mkdir(parents=True,exist_ok=True)
    dump(out/"failure.json",info)
    dump(out/"quality.json",dict(status="failed",anomalies=[kind],records=0,columns={},fields={},metrics={},total={},groups=[]))
    (out/"FAILED.txt").write_text(json.dumps(info,ensure_ascii=False)+"\n",encoding="utf8")
    print("failed",kind,info["error"][:200])
    return 3

def guard(cmd,fn,*args):
    """Run one command; on failure write failure.json + FAILED.txt in the working directory, exit 3."""
    try:
        fn(*args);return 0
    except Exception as exc:
        kind=classify(exc)
        info=dict(status="failed",command=cmd,kind=kind,hint=KIND_HINT.get(kind,KIND_HINT["runtime_error"]),
                  error=type(exc).__name__+": "+str(exc)[:400],cwd=str(Path.cwd()))
        payload=json.dumps(info,ensure_ascii=False,indent=1)+"\n"
        for name in ("failure.json","FAILED.txt"):
            try:(Path.cwd()/name).write_text(payload,encoding="utf8")
            except OSError:pass
        print("FAILED",kind,info["error"][:400],file=sys.stderr)
        print("FAILED",kind,"see",Path.cwd()/"failure.json")
        return 3

if __name__=="__main__":
    if len(sys.argv)!=4: sys.exit("python clean.py SOURCE RULES NEW_DIRECTORY")
    src,rl,od=map(Path,sys.argv[1:])
    try: run(src,rl,od)
    except FileExistsError: sys.exit("output directory already exists; choose a fresh one")
    except Exception as exc: sys.exit(fail(src,rl,od,exc))
