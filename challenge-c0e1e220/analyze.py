"""Auditable continuous endpoint contrasts. Python 3.10+, NumPy and SciPy."""
import csv, io, re, sys, json, sqlite3, hashlib, math, shutil, platform, html
from pathlib import Path
from collections import Counter, defaultdict
from itertools import combinations
from datetime import datetime, timezone
import numpy as np
import scipy
from scipy import stats

def check(ok,reason):
    if not ok: raise ValueError(reason)

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def save(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False,default=float),encoding="utf8")

def read(p,c):
    if "table" in c:
        with sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True) as db:
            db.execute("PRAGMA query_only=ON")
            table=c["table"]
            check((table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),"missing table")
            quoted='"'+table.replace('"','""')+'"'
            sql="SELECT * FROM "+quoted
            cur=db.execute(sql)
            h=[a[0] for a in cur.description]
            rows=cur.fetchall()
            meta=dict(sql=sql,schema=db.execute("PRAGMA table_info("+quoted+")").fetchall(),sqlite=sqlite3.sqlite_version)
    else:
        data=p.read_bytes()
        enc=c.get("encoding","utf-8-sig")
        try:
            text=data.decode(enc,errors="strict")
        except UnicodeDecodeError:
            if data[:2] in (b'\xff\xfe',b'\xfe\xff'): text=data.decode("utf-16",errors="strict")
            else: raise
        reader=csv.reader(io.StringIO(text,newline=""),delimiter=c.get("delimiter",","),strict=True)
        h=next(reader,[])
        rows=list(reader)
        meta=dict(columns=h)
    d=c.get("design")
    need=[c["id"]]+([c["x"],c["y"]] if d=="association" else [c["row"],c["col"]] if d=="contingency" else [c["group"],c["outcome"]])
    check(len(h)==len(set(h)) and set(need)<=set(h),"ambiguous or missing columns")
    check(all(len(r)==len(h) for r in rows),"ragged input")
    return [dict(zip(h,r)) for r in rows],meta

TRANS=str.maketrans({'−':'-','－':'-','–':'-','．':'.','＋':'+','０':'0','１':'1','２':'2',
                     '３':'3','４':'4','５':'5','６':'6','７':'7','８':'8','９':'9'})
def tofloat(v,c):
    """Shared numeric field normalisation; returns (value, action)."""
    if v is None or str(v).strip() in c["missing"]: return None,"missing"
    try:
        sv=str(v).strip().translate(TRANS)
        if re.fullmatch(r'[+-]?\d+,\d+',sv): sv=sv.replace(',','.')
        x=float(sv)
    except (ValueError,TypeError): return None,"invalid"
    lo=c.get("minimum");hi=c.get("maximum")
    lo=-math.inf if lo is None else lo
    hi=math.inf if hi is None else hi
    if not math.isfinite(x) or not lo<=x<=hi: return None,"invalid"
    return x,"include"

def prepare(rows,c):
    by=defaultdict(list)
    audit=[]
    for i,r in enumerate(rows,1):
        rid,g,v=[r[k] for k in [c["id"],c["group"],c["outcome"]]]
        t=dict(row=i,id=rid,group=g,raw=v,action="include",flags=[])
        audit.append(t)
        if rid is None or not str(rid).strip(): t["action"]="no_id"
        elif g not in c["groups"]: t["action"]="other_group"
        else: by[(rid,g if c["design"]=="paired" else None)].append(t)
        if t["action"]!="include": continue
        x,act=tofloat(v,c)
        if act!="include": t["action"]=act
        else: t["value"]=x
    for group in by.values():
        if len(group)<2: continue
        same=all(rows[t["row"]-1]==rows[group[0]["row"]-1] for t in group)
        collapse=same and c["dedup"]=="equal_first"
        for j,t in enumerate(group):
            t["flags"].append("repeat")
            t["prior"]=t["action"]
            if not collapse:t["action"]="conflict"
            elif j:t.update(action="duplicate",peer=group[0]["row"])
    if c["design"]=="paired":
        counts=Counter(t["id"] for t in audit if t["action"]=="include")
        for t in audit:
            if t["action"]=="include" and counts[t["id"]]!=2:t["action"]="incomplete_pair"
    data=[]
    for g in c["groups"]:
        members=sorted([t for t in audit if t["group"]==g and t["action"]=="include"],key=lambda t:str(t["id"]))
        x=np.asarray([t["value"] for t in members])
        if len(x)>=4:
            lo,hi=np.quantile(x,[.25,.75])
            for t in members:
                if not lo-1.5*(hi-lo)<=t["value"]<=hi+1.5*(hi-lo):t["flags"].append("IQR_keep")
        data.append(x)
    return data,audit

def normal(x):
    if not 3<=len(x)<=5000 or np.ptp(x)==0:return None
    return dict(zip(["W","p"],stats.shapiro(x)))

def describe(x,alpha):
    d=dict(n=len(x))
    if not len(x):return d
    d.update(mean=np.mean(x),min=min(x),max=max(x),shapiro=normal(x))
    d.update(zip(["q1","median","q3"],np.quantile(x,[.25,.5,.75])))
    d["iqr"]=d["q3"]-d["q1"]
    if len(x)>1:
        d["sd"]=np.std(x,ddof=1)
        if d["sd"]>0:
            d["mean_ci_t"]=list(stats.t.interval(1-alpha,len(x)-1,loc=d["mean"],scale=stats.sem(x)))
            if len(x)>2:d["skew"]=stats.skew(x,bias=False)
    return d

def accounting(audit,labels):
    """Per-group row ledger: how many rows arrived, how many were usable, how many were dropped and why."""
    out=[]
    for g in labels:
        sub=[t for t in audit if t.get("group")==g]
        c=Counter(t["action"] for t in sub)
        n=len(sub)
        rec=dict(label=g,n_rows=n,included=c.get("include",0),missing=c.get("missing",0),
                 invalid=c.get("invalid",0),duplicate=c.get("duplicate",0),conflict=c.get("conflict",0),
                 no_id=c.get("no_id",0),excluded=n-c.get("include",0),
                 missing_rate=(c.get("missing",0)/n if n else None),
                 excluded_rate=((n-c.get("include",0))/n if n else None))
        if c.get("incomplete_pair"): rec["incomplete_pair"]=c["incomplete_pair"]
        out.append(rec)
    return out

def _bracket_root(f,start,direction):
    """Walk from start in direction (+1/-1) until f changes sign, then solve f=0."""
    from scipy.optimize import brentq
    x0=float(start);f0=f(x0)
    if f0==0:return x0
    step=1.0
    for _ in range(60):
        x1=x0+direction*step;f1=f(x1)
        if f0*f1<0:return float(brentq(f,min(x0,x1),max(x0,x1),xtol=1e-12,rtol=1e-13,maxiter=200))
        x0,f0=x1,f1;step*=2
    raise ValueError("standardized CI bracket not found")

def ncp_ci(t_obs,df,alpha):
    """Two-sided 1-alpha CI for the noncentrality parameter of a noncentral t:
    lower solves P(T>=t_obs|ncp)=alpha/2, upper solves P(T<=t_obs|ncp)=alpha/2."""
    lo=_bracket_root(lambda x:stats.nct.sf(t_obs,df,x)-alpha/2,t_obs,-1)
    hi=_bracket_root(lambda x:stats.nct.cdf(t_obs,df,x)-alpha/2,t_obs,+1)
    return [lo,hi]

def _monotone_root(f,lo,hi):
    """f is decreasing on [lo,inf) with f(lo)>0; double hi until f<0, then solve."""
    from scipy.optimize import brentq
    h=float(hi);fh=f(h);n=0
    while fh>0 and n<200:h=h*2 if h>0 else h+1;fh=f(h);n+=1
    if fh>0:raise ValueError("root not bracketed")
    return float(brentq(f,lo,h,xtol=1e-12,rtol=1e-13,maxiter=200))

def ncx2_lam_ci(chi2,df,alpha):
    """Two-sided 1-alpha CI for the noncentrality parameter of a chi-square (cdf decreasing in lambda)."""
    f=lambda x:float(stats.ncx2.cdf(chi2,df,x))
    c0=f(0.0)
    lo=0.0 if c0<=1-alpha/2 else _monotone_root(lambda x:f(x)-(1-alpha/2),0.0,max(1.0,chi2))
    hi=0.0 if c0<=alpha/2 else _monotone_root(lambda x:f(x)-alpha/2,0.0,max(1.0,chi2))
    return lo,hi

def boot_rank_ci(a,b,paired,seed,alpha,B=2000):
    """Percentile bootstrap CI for the rank-biserial correlation. Pairs are resampled whole."""
    rng=np.random.default_rng(0 if seed is None else int(seed))
    vals=[];deg=0;n=len(a)
    for _ in range(B):
        if paired:
            dd=(a-b)[rng.integers(0,n,size=n)]
            nz=dd[dd!=0]
            if len(nz)==0:deg+=1;continue
            r=stats.rankdata(np.abs(nz));tp=float(r[nz>0].sum());tm=float(r[nz<0].sum())
            vals.append((tp-tm)/(tp+tm) if tp+tm>0 else 0.0)
        else:
            aa=a[rng.integers(0,n,size=n)];bb=b[rng.integers(0,len(b),size=len(b))]
            rk=stats.rankdata(np.concatenate([aa,bb]))
            u=float(rk[:n].sum())-n*(n+1)/2
            vals.append(2*u/(n*len(b))-1)
    if not vals:return None,1.0
    lo,hi=np.quantile(vals,[alpha/2,1-alpha/2])
    return [float(lo),float(hi)],deg/B

def _auto_kind(c):
    """design:auto -> which branch the plan's own fields point at."""
    if "row" in c and "col" in c: return "contingency"
    if "x" in c and "y" in c: return "association"
    return "group"

def _derive_groups(rows,c):
    seen=[]
    for r in rows:
        g=r.get(c["group"])
        if g is None: continue
        g=str(g).strip()
        if g and g not in seen: seen.append(g)
    return seen

def _auto_questions(auto, unit=None, columns=None, audit=None):
    """口径不明时给出可回答的追问，而不是替用户假定。只在 auto 分支调用。
    每条都附触发它的证据；没有证据就不问。"""
    qs = []

    def add(field, issue, evidence, question):
        qs.append(dict(field=field, issue=issue, evidence=evidence, question=question))

    for branch in ("design", "method"):
        b = auto.get(branch)
        if not isinstance(b, dict):
            continue
        for u in b.get("unverifiable") or []:
            add(branch, "assumption not verifiable from the file", u,
                "请确认：" + u + "；若无法确认，结论只按已验证的条件表述")
    d = auto.get("design")
    if isinstance(d, dict) and d.get("resolved") == "independent":
        add("id", "group pairing unclear", d.get("why", ""),
            "同一受试者在两组里是否用了不同 ID？若是配对研究请给出 ID 对应关系，否则按独立样本解读")
    if auto.get("groups"):
        add("groups", "contrast direction assumed", str(auto["groups"].get("resolved")),
            "组顺序按首次出现推得，差值方向为第一组减第二组；请确认这是你要的比较方向")
    m = auto.get("method")
    if isinstance(m, dict) and m.get("resolved") == "rank":
        add("outcome", "estimand of the rank test", m.get("why", ""),
            "秩检验比较的是分布位置，不等同中位数差；请确认结论要按哪一种表述")
    if unit is not None and columns is not None:
        looks = [h for h in columns if str(h).strip().lower() in
                 ("unit", "units", "单位", "量纲", "unit_name", "uom")]
        if not looks:
            add("unit", "unit declared but not present in the file",
                "plan.unit=%r; columns=%s" % (unit, list(columns)),
                "源表没有单位列，plan 声明单位为 %s；请确认所有取值已统一到该单位，否则不要跨单位比较" % unit)
    if audit:
        bad = sorted({str(t.get("raw", t.get("value", ""))) for t in audit
                      if t.get("action") == "invalid"})[:6]
        if bad:
            add("outcome", "values excluded as invalid", "; ".join(bad),
                "这些取值被排除：或无法解析为数值，或超出 plan 的 minimum/maximum 物理界限。"
                "请确认它们是缺失码、删失标记、录入错误，还是界限设置过严；当前未参与统计")
    return qs


def _detect_paired(rows,c,labels):
    """Paired when exactly two groups exist, no id repeats inside a group, and the ids that
    appear once in both groups are at least as many as the ids seen in only one group."""
    if len(labels)!=2: return False,"more than two groups, so an unpaired contrast is used"
    per={g:defaultdict(int) for g in labels}
    for r in rows:
        rid=r.get(c["id"]);g=r.get(c["group"])
        if rid is None or g not in per: continue
        rid=str(rid).strip()
        if not rid: continue
        x,act=tofloat(r.get(c["outcome"]),c)
        if act!="include": continue
        per[g][rid]+=1
    ids=set(per[labels[0]])|set(per[labels[1]])
    if not ids: return False,"no usable rows to test pairing, so rows are treated as independent"
    repeat=[i for i in ids if per[labels[0]].get(i,0)>1 or per[labels[1]].get(i,0)>1]
    if repeat: return False,"an id repeats inside a group, so rows are treated as independent"
    both=[i for i in ids if per[labels[0]].get(i,0)==1 and per[labels[1]].get(i,0)==1]
    single=[i for i in ids if i not in set(both)]
    if len(both)>=2 and len(both)>=len(single):
        note=f"{len(both)} ids appear once in each group"
        if single: note+=f"; {len(single)} id(s) appear in one group only and will be dropped as incomplete pairs"
        return True,note
    return False,f"only {len(both)} id(s) appear in both groups against {len(single)} seen in one group, so rows are treated as independent"

def _auto_method(data,paired,alpha):
    """method:auto -> mean unless the distribution or the sample size argues for ranks.
    Returns (method, why, unverifiable, extra)."""
    sizes=[len(x) for x in data];unver=[];extra=dict(normality={},normality_rejected=False)
    if min(sizes)<2:
        return "mean",["a group has fewer than two usable values, so no contrast can be computed"],["normality","variance homogeneity"],extra
    if any(len(x) and np.ptp(x)==0 for x in data):
        return "rank",["at least one group is constant, so no mean contrast can be computed for the pairs that involve it; "
                       "the rank test is used for the remaining pairs"],["normality","variance homogeneity"],extra
    if paired:
        d=np.asarray(data[0],dtype=float)-np.asarray(data[1],dtype=float)
        sh=normal(d)
        if sh is None:
            return "rank",["fewer than three pairs or constant differences: normality of the differences cannot be checked"],["normality of the differences"],extra
        extra["normality"]["differences"]=dict(W=float(sh["W"]),p=float(sh["p"]))
        if sh["p"]<alpha:
            extra["normality_rejected"]=True
            return "rank",[f"Shapiro-Wilk on the paired differences rejects normality (W={sh['W']:.4g}, p={sh['p']:.4g} < alpha={alpha})"],unver,extra
        unver.append("independence between pairs cannot be verified from the file")
        return "mean",[f"Shapiro-Wilk on the paired differences does not reject normality (W={sh['W']:.4g}, p={sh['p']:.4g} >= alpha={alpha})"],unver,extra
    ps=[]
    for g,x in zip(range(len(data)),data):
        sh=normal(x)
        if sh is None:
            ps.append(None);unver.append("normality in a group with fewer than three values or constant values")
        else:
            ps.append(float(sh["p"]));extra["normality"]["group%d"%(g+1)]=dict(W=float(sh["W"]),p=float(sh["p"]))
    bad=[p for p in ps if p is not None and p<alpha]
    extra["normality_rejected"]=bool(bad)
    unver.append("independence between observations cannot be verified from the file")
    if any(p is None for p in ps):
        return "rank",["normality cannot be checked in at least one group",f"smallest group n={min(sizes)} (<20), so the rank test is the safer primary analysis"],unver,extra
    if bad and min(sizes)<20:
        return "rank",["Shapiro-Wilk rejects normality in at least one group (smallest p=%.4g < alpha=%g)"%(min(bad),alpha),
                       f"smallest group n={min(sizes)} (<20), so the rank test is the safer primary analysis"],unver,extra
    if bad:
        return "mean",["Shapiro-Wilk rejects normality in at least one group (smallest p=%.4g < alpha=%g)"%(min(bad),alpha),
                       f"smallest group n={min(sizes)} (>=20), so the mean contrast stays primary and the rank test is reported as a check"],unver,extra
    return "mean",[f"Shapiro-Wilk does not reject normality in any group (smallest p={min(ps):.4g} >= alpha={alpha})",
                   f"smallest group n={min(sizes)}"],unver,extra

def compare(a,b,paired,alpha,m,method,equal=False,rank_ci=False,seed=None):
    if min(len(a),len(b))<2:return dict(reason="insufficient observations")
    if paired:
        d=a-b
        df=len(d)-1
        se=stats.sem(d)
        scale=np.std(d,ddof=1)
    else:
        va,vb=np.var(a,ddof=1),np.var(b,ddof=1)
        if min(va,vb)==0:return dict(reason="constant group")
        if equal:
            df=len(a)+len(b)-2
            scale=math.sqrt(((len(a)-1)*va+(len(b)-1)*vb)/df)
            se=scale*math.sqrt(1/len(a)+1/len(b))
        else:
            u,v=va/len(a),vb/len(b)
            df=(u+v)**2/(u*u/(len(a)-1)+v*v/(len(b)-1))
            se=math.sqrt(u+v)
            scale=math.sqrt(((len(a)-1)*va+(len(b)-1)*vb)/(len(a)+len(b)-2))
    if not se:return dict(reason="zero difference variance")
    delta=float(np.mean(a-b) if paired else np.mean(a)-np.mean(b))
    t=delta/se
    p=float(2*stats.t.sf(abs(t),df))
    # Independent implementation checks the signed contrast.
    if paired:reference=stats.ttest_rel(a,b)
    else:reference=stats.ttest_ind(a,b,equal_var=bool(equal))
    check(np.allclose([t,p],[reference.statistic,reference.pvalue],rtol=1e-9,atol=1e-13),"test crosscheck")
    width=stats.t.isf(alpha/(2*m),df)*se
    ci=[delta-width,delta+width]
    name=("paired t" if paired else ("Student t" if equal else "Welch t"))
    # Standardized effect size with a CI: invert the noncentral t (exact for paired t / Student t;
    # Welch df plugged in for Welch t, which is an approximation). Same confidence as ci (1-alpha/m).
    k=math.sqrt(len(d)) if paired else math.sqrt(len(a)*len(b)/(len(a)+len(b)))
    nci=ncp_ci(t,df,alpha/m)
    sd_ci=[nci[0]/k,nci[1]/k]
    J=1-3/(4*df-1) if df>1 else 1.0
    result=dict(method=name,difference=delta,se=se,df=df,t=t,p=p,
                p_bonferroni=min(1,p*m),ci=ci,confidence=1-alpha/m,standardized=delta/scale,
                standardizer="dz" if paired else "pooled SD (Cohen d)",
                standardized_ci=sd_ci,
                standardized_ci_method=("noncentral t inversion" if (paired or equal) else "noncentral t inversion with Welch df (approximate)"),
                hedges_g=delta/scale*J,hedges_g_ci=[sd_ci[0]*J,sd_ci[1]*J],hedges_g_correction=J,
                excludes_zero=bool(ci[0]>0 or ci[1]<0))
    if abs(p*m-alpha)>1e-10:
        check(result["excludes_zero"]==(p*m<alpha),"CI and adjusted p disagree")
    if method=="rank":
        if paired:
            z=stats.wilcoxon(d,alternative="two-sided",zero_method="wilcox")
            nz=d[d!=0];tp=float(stats.rankdata(np.abs(nz))[nz>0].sum()) if len(nz) else 0.0
            tm=float(stats.rankdata(np.abs(nz))[nz<0].sum()) if len(nz) else 0.0
            result["rank"]=dict(method="Wilcoxon",statistic=z.statistic,p=z.pvalue,n_pairs=int(len(d)),
                                n_nonzero=int(len(nz)),rank_biserial=((tp-tm)/(tp+tm)) if (tp+tm)>0 else None,
                                effect_size="matched-pairs rank-biserial (W+ - W-)/(W+ + W-), zero diffs dropped")
        else:
            z=stats.mannwhitneyu(a,b,alternative="two-sided")
            result["rank"]=dict(method="Mann-Whitney",U=z.statistic,p=z.pvalue,
                                rank_biserial=2*z.statistic/(len(a)*len(b))-1)
        result["rank"]["p_bonferroni"]=min(1,z.pvalue*m)
        if rank_ci:
            rci,deg=boot_rank_ci(np.asarray(a,dtype=float),np.asarray(b,dtype=float),paired,seed,alpha/m)
            result["rank"].update(ci=rci,ci_confidence=1-alpha/m,degenerate_fraction=deg,
                ci_method=("percentile bootstrap, B=2000, whole pairs resampled" if paired
                           else "percentile bootstrap, B=2000, each group resampled independently"),
                ci_seed=seed)
        result["mean_analysis"]="sensitivity only; CI targets mean, not ranks"
    return result

def plot(path,data,labels,unit,paired):
    vals=[float(x) for xs in data for x in xs]
    if not vals:return
    a,b=min(vals),max(vals)
    def y(v):return 320-260*(v-a)/(b-a or 1)
    w=160*len(labels)+110
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="390"><rect width="100%" height="100%" fill="white"/><text x="12" y="22">{html.escape(unit)}</text>']
    for tick in np.linspace(a,b,5) if a!=b else [a]:
        out.append(f'<path d="M85 {y(tick)}H{w}" stroke="#ddd"/><text x="4" y="{y(tick)}">{tick:.5g}</text>')
    if paired:
        for x,z in zip(*data):out.append(f'<path d="M160 {y(x)} L320 {y(z)}" stroke="#8294ab" opacity=".45"/>')
    for i,xs in enumerate(data,1):
        out.append(f'<text x="{160*i}" y="357" text-anchor="middle">{html.escape(str(labels[i-1]))} (n={len(xs)})</text>')
        for j,x in enumerate(xs):
            shift=0 if paired else (j*37%71)-35
            out.append(f'<circle cx="{160*i+shift}" cy="{y(x)}" r="3" fill="#006e75" opacity=".6"/>')
    path.write_text("".join(out)+"</svg>",encoding="utf8")

def multiplicity(comparisons,alpha,method):
    """Adjusted p-values for a family of two-sided pairwise tests."""
    idx=[i for i,x in enumerate(comparisons) if "p" in x]
    m=len(idx);ps=[comparisons[i]["p"] for i in idx]
    if method=="bonferroni":adj=[min(1,p*m) for p in ps]
    elif method=="holm":
        order=sorted(range(m),key=lambda i:ps[i]);adj=[0.0]*m;runv=0.0
        for r,i in enumerate(order):
            runv=max(runv,min(1,(m-r)*ps[i]));adj[i]=runv
    else:
        order=sorted(range(m),key=lambda i:ps[i]);adj=[0.0]*m;runv=1.0
        for r in range(m-1,-1,-1):
            i=order[r];runv=min(runv,min(1,ps[i]*m/(r+1)));adj[i]=runv
    for i,a in zip(idx,adj):
        comparisons[i]["p_adjusted"]=float(a);comparisons[i]["correction"]=method
        comparisons[i]["reject"]=bool(a<alpha)
    return dict(method=method,m=m,alpha=alpha)

def scatter(path,xs,ys,labelx,labely,slope,intercept):
    x0,x1=min(xs),max(xs);y0,y1=min(ys),max(ys)
    def px(v):return 70+400*(v-x0)/((x1-x0) or 1)
    def py(v):return 340-270*(v-y0)/((y1-y0) or 1)
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="520" height="400"><rect width="100%" height="100%" fill="white"/>',
         '<line x1="70" y1="340" x2="470" y2="340" stroke="#333"/><line x1="70" y1="70" x2="70" y2="340" stroke="#333"/>',
         f'<text x="270" y="385" text-anchor="middle">{html.escape(labelx)}</text>',
         f'<text x="12" y="26">{html.escape(labely)}</text>',
         f'<line x1="{px(x0):.1f}" y1="{py(intercept+slope*x0):.1f}" x2="{px(x1):.1f}" y2="{py(intercept+slope*x1):.1f}" stroke="#b23" stroke-dasharray="4 3"/>']
    for x,y in zip(xs,ys):
        out.append(f'<circle cx="{px(x):.1f}" cy="{py(y):.1f}" r="3" fill="#006e75" opacity=".6"/>')
    path.write_text("".join(out)+"</svg>",encoding="utf8")

def run_assoc(src,cfg,c,out):
    """Two continuous variables: Pearson/Spearman, Fisher-z CI and a fitted line."""
    alpha=c["alpha"]
    check(0<alpha<1,"alpha")
    check(c.get("method") in ("pearson","spearman","auto"),"association method")
    check(c["unit"].strip() and c["source"].strip(),"rules")
    check(len({c["id"],c["x"],c["y"]})==3,"field roles overlap")
    check(all(str(v).strip() not in {"0","0.0"} for v in c["missing"]),"check zero sentinel")
    rows,meta=read(src,c)
    audit=[]
    for i,r in enumerate(rows,1):
        rid=r[c["id"]]
        t=dict(row=i,id=rid,raw_x=r[c["x"]],raw_y=r[c["y"]],action="include",flags=[])
        audit.append(t)
        if rid is None or not str(rid).strip():t["action"]="no_id";continue
        xv,ax=tofloat(r[c["x"]],c);yv,ay=tofloat(r[c["y"]],c)
        if "invalid" in (ax,ay):t["action"]="invalid"
        elif ax!="include" or ay!="include":t["action"]="missing"
        else:t["value_x"]=xv;t["value_y"]=yv
    seen={}
    for t in audit:
        if t["action"]!="include":continue
        k=str(t["id"]).strip()
        if k not in seen:seen[k]=t;continue
        p=seen[k]
        if p.get("value_x")==t.get("value_x") and p.get("value_y")==t.get("value_y"):
            t["action"]="duplicate";t["peer"]=p["row"]
        else:t["action"]="conflict";p["action"]="conflict"
    inc=[t for t in audit if t["action"]=="include"]
    xs=[t["value_x"] for t in inc];ys=[t["value_y"] for t in inc]
    n=len(xs)
    check(n>=4,"need at least four complete pairs")
    xa=np.asarray(xs,dtype=float);ya=np.asarray(ys,dtype=float)
    check(np.ptp(xa)>0 and np.ptp(ya)>0,"constant variable")
    auto_assoc=None
    if c["method"]=="auto":
        sx=normal(xa);sy=normal(ya)
        if sx is None or sy is None:
            m="spearman";why=["normality of x or y cannot be checked (fewer than three values or constant)"]
        elif sx["p"]<alpha or sy["p"]<alpha:
            m="spearman";why=[f"Shapiro-Wilk rejects normality (x p={sx['p']:.4g}, y p={sy['p']:.4g} < alpha={alpha})"]
        else:
            m="pearson";why=[f"Shapiro-Wilk does not reject normality (x p={sx['p']:.4g}, y p={sy['p']:.4g})"]
        c["method"]=m
        auto_assoc=dict(requested="auto",resolved=m,why=why,
                        unverifiable=["independence of observations cannot be verified from the file",
                                      "linearity is not tested; inspect the scatter before reading Pearson r"])
    pr=stats.pearsonr(xa,ya);sr=stats.spearmanr(xa,ya)
    r=float(pr.statistic);p=float(pr.pvalue);rho=float(sr.statistic);ps=float(sr.pvalue)
    z=math.atanh(r);se=1/math.sqrt(n-3);crit=float(stats.norm.isf(alpha/2))
    ci=[math.tanh(z-crit*se),math.tanh(z+crit*se)]
    zr=math.atanh(rho) if abs(rho)<1 else math.copysign(8.0,rho)
    ci_s=[math.tanh(zr-crit*se),math.tanh(zr+crit*se)]
    slope=float(np.polyfit(xa,ya,1)[0]);intercept=float(ya.mean()-slope*xa.mean())
    resid=ya-(intercept+slope*xa)
    sxx=float(((xa-xa.mean())**2).sum());sse=float((resid**2).sum())
    se_slope=math.sqrt(sse/(n-2)/sxx);t_slope=slope/se_slope
    p_slope=float(2*stats.t.sf(abs(t_slope),n-2))
    check(abs(p_slope-p)<1e-9,"slope and correlation disagree")
    q=float(stats.t.isf(alpha/2,n-2))
    out.mkdir(parents=True,exist_ok=False)
    save(out/"audit.json",audit);save(out/"fields.json",meta)
    shutil.copyfile(cfg,out/"plan.json");shutil.copyfile(__file__,out/"analyze.py")
    with (out/"included.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.writer(f);w.writerow(["source_row","id","x","y"])
        w.writerows([t["row"],t["id"],t["value_x"],t["value_y"]] for t in inc)
    counts=Counter(t["action"] for t in audit)
    check(counts["include"]==n and len(rows)==sum(counts.values()),"accounting")
    result=dict(n_input=len(rows),actions=counts,unit=c["unit"],alpha=alpha,primary=c["method"],
        design="association",n=n,
        pearson=dict(r=r,p=p,ci=ci,confidence=1-alpha,r_squared=r*r,df=n-2,shapiro_residuals=normal(resid)),
        spearman=dict(rho=rho,p=ps,ci=ci_s),
        ols=dict(slope=slope,intercept=intercept,se_slope=se_slope,t=t_slope,p=p_slope,
                 ci_slope=[slope-q*se_slope,slope+q*se_slope],
                 r_squared=1-sse/float(((ya-ya.mean())**2).sum())),
        shapiro=dict(x=normal(xa),y=normal(ya)))
    if auto_assoc: result["auto"]=auto_assoc
    if c.get("figure")=="scatter":scatter(out/"points.svg",xs,ys,c["x"],c["y"],slope,intercept)
    save(out/"analysis.json",result)
    save(out/"run.json",dict(utc=datetime.now(timezone.utc).isoformat(),python=platform.python_version(),
        scipy=scipy.__version__,numpy=np.__version__,source_sha256=sha(src),source=src.name,
        seed=c.get("seed"),random_used=False,files={p.name:sha(p) for p in out.iterdir()}))
    print("verified",len(rows),dict(counts))

def proportion_bar(path,table,rowlab,collab,alpha):
    """Stacked proportion bar per row level; counts printed, denominator = row total."""
    r=len(table);c=len(table[0]);W=680;H=80+r*54
    cols=["#2563eb","#dc2626","#16a34a","#d97706","#7c3aed","#0891b2","#be185d","#4b5563"]
    o=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
       '<rect width="100%" height="100%" fill="#ffffff"/>',
       f'<text x="16" y="22" font-size="14" font-weight="600" fill="#111827">Row composition (denominator = row total)</text>']
    x0,x1=150,W-30
    for i,row in enumerate(table):
        y=40+i*54;tot=sum(row) or 1;x=x0
        o.append(f'<text x="{x0-8}" y="{y+20}" font-size="12" text-anchor="end" fill="#1f2937">{rowlab[i]} (n={sum(row)})</text>')
        for j,v in enumerate(row):
            w=(x1-x0)*v/tot
            if w>0:
                o.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="26" fill="{cols[j%len(cols)]}"/>')
                if w>34:o.append(f'<text x="{x+w/2:.1f}" y="{y+18}" font-size="11" text-anchor="middle" fill="#ffffff">{v}</text>')
            x+=w
    lx=150
    for j,name in enumerate(collab):
        o.append(f'<rect x="{lx}" y="{H-24}" width="10" height="10" fill="{cols[j%len(cols)]}"/><text x="{lx+14}" y="{H-15}" font-size="11" fill="#374151">{html.escape(str(name))}</text>')
        lx+=24+9*len(str(name))
    o.append("</svg>")
    path.write_text("\n".join(o)+"\n",encoding="utf8")

def run_contingency(src,cfg,c,out,auto=None):
    """Two categorical variables: r x c table, Pearson chi-square, 2x2 Yates and Fisher exact."""
    alpha=c["alpha"];check(0<alpha<1,"alpha")
    check(c["source"].strip(),"rules")
    check(len({c["id"],c["row"],c["col"]})==3,"field roles overlap")
    check(all(str(v).strip() not in {"0","0.0"} for v in c["missing"]),"check zero sentinel")
    rows,meta=read(src,c)
    miss={str(v).strip() for v in c["missing"]}
    audit=[]
    for i,r in enumerate(rows,1):
        t=dict(row=i,id=r[c["id"]],raw_row=r[c["row"]],raw_col=r[c["col"]],action="include",flags=[])
        audit.append(t)
        if r[c["id"]] is None or not str(r[c["id"]]).strip():t["action"]="no_id";continue
        a=str(r[c["row"]] if r[c["row"]] is not None else "").strip()
        b=str(r[c["col"]] if r[c["col"]] is not None else "").strip()
        if a in miss or b in miss or not a or not b:t["action"]="missing"
        else:t["row_level"]=a;t["col_level"]=b
    seen={}
    for t in audit:
        if t["action"]!="include":continue
        k=str(t["id"]).strip()
        if k not in seen:seen[k]=t;continue
        p=seen[k]
        if p.get("row_level")==t.get("row_level") and p.get("col_level")==t.get("col_level"):
            t["action"]="duplicate";t["peer"]=p["row"]
        else:t["action"]="conflict";p["action"]="conflict"
    inc=[t for t in audit if t["action"]=="include"]
    rowlab=[]
    for t in inc:
        if t["row_level"] not in rowlab:rowlab.append(t["row_level"])
    collab=[]
    for t in inc:
        if t["col_level"] not in collab:collab.append(t["col_level"])
    check(len(rowlab)>=2 and len(collab)>=2,"need at least two levels in each variable")
    ri={k:i for i,k in enumerate(rowlab)};ci={k:i for i,k in enumerate(collab)}
    table=np.zeros((len(rowlab),len(collab)),dtype=np.int64)
    for t in inc:table[ri[t["row_level"]],ci[t["col_level"]]]+=1
    n=int(table.sum());check(n>=10,"need at least ten included records")
    check(all(table.sum(1)>0) and all(table.sum(0)>0),"empty margin")
    expected=stats.contingency.expected_freq(table)
    chi2=float(((table-expected)**2/expected).sum());df=(len(rowlab)-1)*(len(collab)-1)
    p=float(stats.chi2.sf(chi2,df))
    z=stats.chi2_contingency(table,correction=False)
    check(abs(float(z[0])-chi2)<1e-9 and int(z[2])==df,"chi2 crosscheck")
    res=dict(design="contingency",n=n,n_input=len(rows),actions=Counter(t["action"] for t in audit),
        row=c["row"],col=c["col"],row_levels=rowlab,col_levels=collab,
        table=table.tolist(),row_totals=table.sum(1).tolist(),col_totals=table.sum(0).tolist(),
        expected=[[float(x) for x in r] for r in expected],
        min_expected=float(expected.min()),cells_expected_lt5=int((expected<5).sum()),
        alpha=alpha,chi2=dict(stat=chi2,df=df,p=p,method="Pearson chi-square, no continuity correction"),
        cramers_v=math.sqrt(chi2/(n*min(len(rowlab)-1,len(collab)-1))))
    kk=min(len(rowlab)-1,len(collab)-1)
    lam_lo,lam_hi=ncx2_lam_ci(chi2,df,alpha)
    res["cramers_v_ci"]=[math.sqrt(max(lam_lo,0.0)/(n*kk)),math.sqrt(max(lam_hi,0.0)/(n*kk))]
    res["cramers_v_ci_method"]="noncentral chi-square inversion (two-sided 1-alpha)"
    decision="use_chi_square"
    if len(rowlab)==2 and len(collab)==2:
        yates=float(stats.chi2_contingency(table,correction=True)[0])
        fo=stats.fisher_exact(table)
        odds=float(table[0,0]*table[1,1]/(table[0,1]*table[1,0])) if table[0,1]*table[1,0]>0 else None
        if odds is not None and (table>0).all():
            se=math.sqrt(sum(1/float(x) for x in table.ravel()));zc=float(stats.norm.isf(alpha/2))
            oci=[math.exp(math.log(odds)-zc*se),math.exp(math.log(odds)+zc*se)]
        else:oci=None
        res["yates"]=dict(stat=yates,p=float(stats.chi2.sf(yates,1)))
        res["fisher"]=dict(p_two_sided=float(fo.pvalue),odds_ratio_conditional=float(fo.statistic),
                           odds_ratio=odds,odds_ratio_ci=oci,ci_method="Woolf log CI" if oci else None)
        decision="use_fisher" if float(expected.min())<5 else "use_chi_square"
    res["decision"]=decision
    if auto and (auto["requested"]["design"]=="auto" or auto["requested"]["method"]=="auto"):
        res["auto"]=dict(requested=auto["requested"],
            design=dict(resolved="contingency",why="the plan supplies row and col columns, so a contingency table is used"),
            method=dict(resolved=("Fisher exact" if decision=="use_fisher" else "Pearson chi-square"),
                        why=f"smallest expected count is {res['min_expected']:.4g}"
                            +(" (<5 in a 2x2 table, so the exact test is primary)" if decision=="use_fisher"
                              else (" (<5, so the chi-square approximation is unreliable: merge sparse levels or read the p value with caution)" if res["min_expected"]<5
                                    else " (>=5, so the chi-square approximation is used)")),
                        unverifiable=["the sampling design behind the counts cannot be verified from the file"]))
    res["warnings"]=[]
    if res["cells_expected_lt5"]:res["warnings"].append(f"{res['cells_expected_lt5']} cells expected <5")
    if res["min_expected"]<1:res["warnings"].append("min expected <1: chi-square approximation unreliable")
    res["p_primary"]=res["fisher"]["p_two_sided"] if decision=="use_fisher" else p
    res["reject"]=bool(res["p_primary"]<alpha)
    out.mkdir(parents=True,exist_ok=False)
    save(out/"audit.json",audit);save(out/"fields.json",meta)
    shutil.copyfile(cfg,out/"plan.json");shutil.copyfile(__file__,out/"analyze.py")
    with (out/"included.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.writer(f);w.writerow(["source_row","id",c["row"],c["col"]])
        w.writerows([t["row"],t["id"],t["row_level"],t["col_level"]] for t in inc)
    with (out/"table.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.writer(f);w.writerow([c["row"]+"\\"+c["col"]]+collab+["row_total"])
        for i,k in enumerate(rowlab):w.writerow([k]+table[i].tolist()+[int(table[i].sum())])
        w.writerow(["col_total"]+table.sum(0).tolist()+[n])
    if c.get("figure")=="bar":proportion_bar(out/"points.svg",table.tolist(),rowlab,collab,alpha)
    save(out/"analysis.json",res)
    save(out/"run.json",dict(utc=datetime.now(timezone.utc).isoformat(),python=platform.python_version(),
        scipy=scipy.__version__,numpy=np.__version__,source_sha256=sha(src),source=src.name,
        seed=c.get("seed"),random_used=False,files={p.name:sha(p) for p in out.iterdir()}))
    print("verified",len(rows),dict(res["actions"]))

def run(src,cfg,out):
    c=json.loads(cfg.read_text(encoding="utf-8-sig"))
    auto=dict(requested=dict(design=c.get("design"),method=c.get("method")))
    if c.get("design")=="auto":
        kind=_auto_kind(c)
        c["design"]=dict(contingency="contingency",association="association").get(kind,"independent")
        auto["design_kind"]=kind
    if c["design"]=="association":return run_assoc(src,cfg,c,out)
    if c["design"]=="contingency":return run_contingency(src,cfg,c,out,auto)
    labels=c.get("groups")
    paired=c["design"]=="paired"
    alpha=c["alpha"]
    check(0<alpha<1,"alpha")
    if labels is not None:
        check(len(labels)==len(set(labels))>=2 and (not paired or len(labels)==2),"check groups/alpha")
    check(c["design"] in ("paired","independent") and c["method"] in ("mean","rank","describe","auto"),"unsupported design")
    check(c["unit"].strip() and c["source"].strip() and c["dedup"] in ("review","equal_first"),"rules")
    check(len({c["id"],c["group"],c["outcome"]})==3,"field roles overlap")
    check(all(str(v).strip() not in {"0","0.0"} for v in c["missing"]),"check zero sentinel")
    rows,meta=read(src,c)
    if auto["requested"]["design"]=="auto" and auto.get("design_kind")=="group":
        if not labels:
            labels=_derive_groups(rows,c)
            auto["groups"]=dict(resolved=labels,why="derived from the group column in first-appearance order")
        ok,why=_detect_paired(rows,c,labels)
        c["design"]="paired" if ok else "independent"
        paired=c["design"]=="paired"
        auto["design"]=dict(resolved=c["design"],why=why)
    check(len(labels)==len(set(labels))>=2 and (not paired or len(labels)==2),"check groups/alpha")
    c["groups"]=labels
    data,audit=prepare(rows,c)
    if c["method"]=="auto":
        m,why,unver,extra=_auto_method(data,paired,alpha)
        c["method"]=m
        auto["method"]=dict(resolved=m,why=why,unverifiable=unver,**extra)
    if paired:
        ids=[{t["id"] for t in audit if t["action"]=="include" and t["group"]==g} for g in labels]
        check(ids[0]==ids[1] and len(ids[0])==len(data[0])==len(data[1]),"pair alignment")
    out.mkdir(parents=True,exist_ok=False)
    save(out/"audit.json",audit)
    save(out/"fields.json",meta)
    shutil.copyfile(cfg,out/"plan.json")
    shutil.copyfile(__file__,out/"analyze.py")
    if auto["requested"]["design"]=="auto" or auto["requested"]["method"]=="auto":
        save(out/"plan_resolved.json",c)
    with (out/"included.csv").open("w",encoding="utf8",newline="") as f:
        w=csv.writer(f)
        w.writerow(["source_row","id","group","value"])
        w.writerows([t["row"],t["id"],t["group"],t["value"]] for t in audit if t["action"]=="include")
    counts=Counter(t["action"] for t in audit)
    check(counts["include"]==sum(map(len,data)) and len(rows)==sum(counts.values()),"accounting")
    result=dict(n_input=len(rows),actions=counts,unit=c["unit"],groups=[dict(label=g,**describe(x,alpha)) for g,x in zip(labels,data)],
                alpha=alpha,primary=c["method"],comparisons=[],outliers_retained=[t["row"] for t in audit if "IQR_keep" in t["flags"]])
    acc=accounting(audit,labels)
    result["accounting"]=dict(by_group=acc,
        missing_rate=(counts.get("missing",0)/len(rows) if rows else None),
        excluded_rate=((len(rows)-counts["include"])/len(rows) if rows else None))
    result["warnings"]=[]
    mw=c.get("missing_warn")
    if mw is not None:
        check(isinstance(mw,(int,float)) and 0<=mw<=1,"missing_warn must be within [0,1]")
        for rec in acc:
            if rec["missing_rate"] is not None and rec["missing_rate"]>mw:
                result["warnings"].append("missing rate %.3f exceeds %.3f in group %s (n_rows=%d); report the limit, do not impute"%(rec["missing_rate"],mw,rec["label"],rec["n_rows"]))
    if auto["requested"]["design"]=="auto" or auto["requested"]["method"]=="auto":
        auto["questions"]=_auto_questions(auto,unit=c["unit"],columns=meta.get("columns"),audit=audit)
        result["auto"]=auto
    if paired: result["difference_diagnostics"]=describe(data[0]-data[1],alpha)
    elif all(len(x)>1 and np.ptp(x)>0 for x in data):
        if sum(np.var(abs(x-np.median(x))) for x in data)>0:
            result["brown_forsythe"]=dict(zip(["F","p"],stats.levene(*data,center="median")))
        if len(labels)>2 and c["method"]!="describe":
            if c["method"]=="rank": result["kruskal"]=dict(zip(["H","p"],stats.kruskal(*data)))
            else:
                n=np.array(list(map(len,data)))
                weights=n/np.array([np.var(x,ddof=1) for x in data])
                k=len(n)
                s=sum((1-weights/sum(weights))**2/(n-1))
                z=stats.f_oneway(*data,equal_var=False)
                result["welch_anova"]=dict(F=z.statistic,p=z.pvalue,df1=k-1,df2=(k*k-1)/(3*s))
                if c.get("equal_var") is True:
                    z2=stats.f_oneway(*data)
                    grand=float(np.concatenate(data).mean())
                    ssb=float(sum(len(x)*(float(x.mean())-grand)**2 for x in data))
                    ssw=float(sum(float(((x-x.mean())**2).sum()) for x in data))
                    df1=k-1;df2=int(n.sum())-k
                    msb,msm=ssb/df1,ssw/df2
                    check(abs(msb/msm-float(z2.statistic))<1e-9,"classical ANOVA crosscheck")
                    result["anova_classical"]=dict(F=float(z2.statistic),p=float(z2.pvalue),df1=df1,df2=df2,
                        ss_between=ssb,ss_within=ssw,ms_between=msb,ms_within=msm,
                        eta_squared=ssb/(ssb+ssw),omega_squared=(ssb-df1*msm)/(ssb+ssw+msm))
    if c["method"]!="describe":
        for i,j in combinations(range(len(labels)),2):
            result["comparisons"].append(dict(first=labels[i],second=labels[j],
                **compare(data[i],data[j],paired,alpha,math.comb(len(labels),2),c["method"],
                          equal=bool(c.get("equal_var") is True),
                          rank_ci=bool(c.get("rank_ci") is True),seed=c.get("seed"))))
        corr=c.get("correction","bonferroni")
        check(corr in ("bonferroni","holm","bh"),"unknown correction")
        result["multiplicity"]=multiplicity(result["comparisons"],alpha,corr)
        if auto.get("method",{}).get("normality_rejected") and c["method"]=="mean":
            chk=[]
            for i,j in combinations(range(len(labels)),2):
                r=compare(data[i],data[j],paired,alpha,math.comb(len(labels),2),"rank",equal=bool(c.get("equal_var") is True))
                if "rank" in r: chk.append(dict(first=labels[i],second=labels[j],**r["rank"]))
            if chk: result["auto"]["rank_check"]=chk
    if c.get("sensitivity") is True and c["method"]!="describe":
        dropped=[t["row"] for t in audit if "IQR_keep" in t["flags"]]
        drop_ids={str(t["id"]) for t in audit if "IQR_keep" in t["flags"]}
        av=[np.array([t["value"] for t in audit if t["action"]=="include" and t["group"]==g and str(t["id"]) not in drop_ids],dtype=float) for g in labels]
        if not dropped:
            result["sensitivity"]=dict(excluded_rows=[],note="no IQR_keep rows flagged; nothing to re-run")
        elif any(len(x)<2 for x in av) or (paired and len({len(x) for x in av})>1):
            result["sensitivity"]=dict(excluded_rows=sorted(dropped),skipped="too few rows left after exclusion")
        else:
            sen=[]
            for (i,j),cmp0 in zip(combinations(range(len(labels)),2),result["comparisons"]):
                s0=compare(av[i],av[j],paired,alpha,math.comb(len(labels),2),c["method"],equal=bool(c.get("equal_var") is True))
                sen.append(dict(first=labels[i],second=labels[j],n=[int(len(av[i])),int(len(av[j]))],
                    p=s0.get("p"),difference=s0.get("difference"),ci=s0.get("ci"),method=s0.get("method"),
                    reason=s0.get("reason"),
                    conclusion_changed=(None if "p" not in s0 or "p" not in cmp0 else bool((s0["p"]<alpha)!=(cmp0["p"]<alpha)))))
            result["sensitivity"]=dict(excluded_rows=sorted(dropped),estimand=c["method"],comparisons=sen,
                note="primary analysis unchanged; this block only checks whether dropping IQR_keep rows alters the decision")
    if c.get("figure")=="strip":plot(out/"points.svg",data,labels,c["unit"],paired)
    save(out/"analysis.json",result)
    save(out/"run.json",dict(utc=datetime.now(timezone.utc).isoformat(),python=platform.python_version(),
        scipy=scipy.__version__,numpy=np.__version__,source_sha256=sha(src),source=src.name,
        seed=c.get("seed"),random_used=bool(c.get("rank_ci") is True and c["method"]=="rank"),files={p.name:sha(p) for p in out.iterdir()}))
    print("verified",len(rows),dict(counts))

KIND_HINT={"input_missing":"核对路径与文件名；不要把它当成空数据继续统计",
  "permission_denied":"换可读副本或申请权限；不要当成空数据",
  "db_connect_failed":"数据库文件打不开（路径/只读模式/损坏）；不要当成空表，报原句并请对方导出 CSV",
  "db_query_failed":"表名或 SQL 出错；用 sqlite_master 列出真实表名后重试，不要猜列名",
  "corrupt_file":"核对编码、分隔符与是否截断；按 plan 的 encoding 重新导出后再跑",
  "rule_or_data_mismatch":"plan 的字段、分组、方法或数据前提对不上，按消息修正配置或指出缺哪列",
  "runtime_error":"保留本目录与消息，向用户报告失败"}

def classify(exc):
    if isinstance(exc,(FileNotFoundError,IsADirectoryError)): return "input_missing"
    if isinstance(exc,PermissionError): return "permission_denied"
    if isinstance(exc,sqlite3.OperationalError):
        return "db_connect_failed" if "unable to open" in str(exc) else "db_query_failed"
    if isinstance(exc,sqlite3.DatabaseError): return "db_connect_failed"
    if isinstance(exc,(UnicodeDecodeError,csv.Error)): return "corrupt_file"
    if isinstance(exc,(ValueError,KeyError)): return "rule_or_data_mismatch"
    return "runtime_error"

def fail(src,cfg,out,exc):
    kind=classify(exc)
    info=dict(status="failed",kind=kind,input=str(src),config=str(cfg),
              error=type(exc).__name__+": "+str(exc)[:400],hint=KIND_HINT[kind])
    out.mkdir(parents=True,exist_ok=True)
    save(out/"failure.json",info)
    (out/"FAILED.txt").write_text(json.dumps(info,ensure_ascii=False)+"\n",encoding="utf8")
    print("failed",kind,info["error"][:200])
    return 3

if __name__=="__main__":
    if len(sys.argv)!=4: sys.exit("python analyze.py SOURCE PLAN NEW_DIRECTORY")
    try: run(*map(Path,sys.argv[1:]))
    except FileExistsError: sys.exit("output directory already exists; choose a fresh one")
    except Exception as exc: sys.exit(fail(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]),exc))
