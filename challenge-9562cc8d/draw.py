"""Source-linked figures. No implicit aggregation or fabricated uncertainty."""
import csv,hashlib,json,math,platform,shutil,sqlite3,sys,warnings
from collections import Counter,defaultdict
from pathlib import Path
from datetime import datetime,timezone
import matplotlib as mpl
mpl.use("Agg")
from matplotlib import pyplot as plt, font_manager
import numpy as np
from PIL import Image

def require(ok,why):
    if not ok: raise ValueError(why)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,d): p.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def source(p,c):
    if "table" in c:
        with sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True) as db:
            db.execute("pragma query_only=on")
            name=c["table"]
            require((name,) in db.execute("select name from sqlite_master where type='table'").fetchall(),"missing table")
            table='"'+name.replace('"','""')+'"'
            query="SELECT * FROM "+table+" ORDER BY "+'"'+c["id"].replace('"','""')+'"'
            cur=db.execute(query)
            h=[a[0] for a in cur.description]
            data=cur.fetchall()
            meta=dict(sql=query,schema=db.execute("PRAGMA table_info("+table+")").fetchall(),sqlite=sqlite3.sqlite_version)
    else:
        with p.open(encoding=c.get("encoding","utf-8-sig"),newline="") as stream:
            reader=csv.reader(stream,delimiter=c.get("delimiter",","),strict=True)
            h=next(reader,[])
            data=list(reader)
        meta=dict(header=h)
    required=[c["id"],c["group"],c["y"]]+([c["x"]] if c["kind"]=="scatter" else [])
    require(len(h)==len(set(h)) and set(required)<=set(h) and len(set(required))==len(required),"missing/duplicate fields")
    require(all(len(r)==len(h) for r in data),"ragged table")
    return [dict(zip(h,r)) for r in data],meta

def clean(rows,c):
    audit=[]
    seen=defaultdict(list)
    for i,r in enumerate(rows,1):
        rid=r[c["id"]]
        g=r[c["group"]]
        t=dict(row=i,id=rid,group=g,action="keep",flags=[])
        audit.append(t)
        if rid is None or not str(rid).strip() or str(rid) in c["missing"]:
            t["action"]="missing_id"
            continue
        seen[rid].append(t)
        if g not in c["groups"]:t["flags"].append("unmapped_group")
        for axis in ("xy" if c["kind"]=="scatter" else "y"):
            v=r[c[axis]]
            t["raw_"+axis]=v
            if v is None or str(v).strip() in c["missing"]:
                t["flags"].append("missing_"+axis)
                continue
            try:x=float(v)
            except (TypeError,ValueError):
                t["flags"].append("parse_"+axis)
                continue
            if not math.isfinite(x) or not c.get(axis+"min",-math.inf)<=x<=c.get(axis+"max",math.inf):
                t["flags"].append("invalid_"+axis)
            else:t[axis]=x
        if t["flags"]:t["action"]="exclude"
    for members in seen.values():
        if len(members)<2:continue
        first=members[0]["row"]
        same=all(rows[t["row"]-1]==rows[first-1] for t in members)
        collapse=same and c["dedup"]=="equal_first"
        for j,t in enumerate(members):
            t["flags"].append("repeated_id")
            if not collapse:t["action"]="conflict"
            elif j:t.update(action="duplicate",peer=first)
    return audit

styles=[("#006B80","o"),("#B74C10","^"),("#674293","s"),("#287745","D"),("#8E385E","P")]
def run(p,cfg,out):
    c=load(cfg)
    groups=c["groups"]
    compare=c["kind"]=="compare"
    require(c["kind"] in ("scatter","compare") and 1<=len(groups)==len(set(groups))<=5,"facet or adapt layout")
    require(c["source"] and c["ylabel"] and c["yunit"] and (compare or (c["xlabel"] and c["xunit"])),"metadata")
    require(c["dedup"] in ("review","equal_first") and c["dpi"]>=300,"dedup or dpi")
    require(c["width_mm"]>=75 and c["height_mm"]>=65,"increase dimensions")
    rows,meta=source(p,c)
    audit=clean(rows,c)
    data=[[t for t in audit if t["group"]==g and t["action"]=="keep"] for g in groups]
    out.mkdir(parents=True,exist_ok=False)
    save(out/"rows.json",audit)
    save(out/"fields.json",meta)
    require(all(data),"no usable points for a declared group; inspect rows.json")
    font=c["font"]
    path=font_manager.findfont(font_manager.FontProperties(family=[font]),fallback_to_default=False)
    warnings.filterwarnings("error",message="Glyph .* missing.*")
    mpl.rcParams.update({"font.family":[font],"font.size":8,"axes.labelsize":8.5,"xtick.labelsize":8,
        "ytick.labelsize":8,"legend.fontsize":8,"pdf.fonttype":42,"svg.fonttype":"path",
        "svg.hashsalt":"linked-v1","axes.unicode_minus":False,"axes.spines.top":False,
        "axes.spines.right":False,"axes.linewidth":.7,"axes.edgecolor":"#627381",
        "text.color":"#172D3F","axes.labelcolor":"#172D3F","xtick.color":"#354959",
        "ytick.color":"#354959","text.parse_math":False,"path.simplify":False})
    w,h=c["width_mm"]/25.4,c["height_mm"]/25.4
    fig,ax=plt.subplots(figsize=(w,h),dpi=144)
    fig.subplots_adjust(left=.20,right=.955,bottom=.19 if compare else .21,top=.81 if compare else .74)
    fig.text(.06,.929,c["title"],size=11,weight="bold",va="center")
    fig.text(.06,.856,"Points: observations   |   Black: median and IQR" if compare else "Each point represents one observation",fontsize=8,color="#425766")
    ax.set_ylabel(c["ylabel"]+" ("+c["yunit"]+")")
    ax.set_axisbelow(True)
    ax.grid(axis="y",color="#DBE2E7",lw=.55)
    ax.tick_params(length=3,width=.65)
    counts=Counter(t["action"] for t in audit)
    mapping=[]
    for i,(name,g) in enumerate(zip(groups,data)):
        color,marker=styles[i]
        y=[t["y"] for t in g]
        q=np.quantile(y,[.25,.5,.75]).tolist()
        for t in g:
            if len(y)>=4 and not q[0]-1.5*(q[2]-q[0])<=t["y"]<=q[2]+1.5*(q[2]-q[0]):
                t["flags"].append("IQR_keep")
        x=[(i-.13+.22*((j*.61803398875+.5)%1-.5)) if compare else t["x"] for j,t in enumerate(g)]
        label=f"{name} (n={len(g)})"
        artist,=ax.plot(x,y,ls="none",marker=marker,ms=4.4 if len(g)<100 else 3.1,
            mec=color,mew=.55,mfc=color,alpha=.79 if len(g)<100 else .48,label=label)
        artist.set_gid("observations-"+str(i))
        for t,xx in zip(g,x):t["plot_x"]=xx
        entry=dict(group=name,marker=marker,color=color,rows=[t["row"] for t in g],n=len(g))
        if compare:
            pos=i+.14
            entry.update(q=q,summary_x=pos)
            line,=ax.plot([pos,pos],[q[0],q[2]],color="#17212B",lw=1.65,solid_capstyle="butt")
            line.set_gid("iqr-"+str(i))
            med,=ax.plot([pos],[q[1]],marker="D",ms=4.7,color="#17212B",mec="white",mew=.55)
            med.set_gid("median-"+str(i))
        mapping.append(entry)
    if compare:
        ax.set_xticks(range(len(groups)),[f"{g}\nn = {len(data[i])}" for i,g in enumerate(groups)])
        ax.set_xlim(-.48,len(groups)-.52)
    else:
        ax.set_xlabel(c["xlabel"]+" ("+c["xunit"]+")")
        ax.legend(loc="lower center",bbox_to_anchor=(.5,1),ncol=len(groups),frameon=False,
                  handlelength=1,handletextpad=.25,columnspacing=.65,borderaxespad=0)
    ax.margins(y=.12,x=.07)
    fig.canvas.draw()
    renderer=fig.canvas.get_renderer()
    labels=list(fig.texts)+[ax.xaxis.label,ax.yaxis.label,ax.xaxis.offsetText,ax.yaxis.offsetText]
    for axis in [ax.xaxis,ax.yaxis]:
        lo,hi=axis.get_view_interval()
        labels.extend(t.label1 for t in axis.get_major_ticks() if lo<=t.get_loc()<=hi)
    if ax.get_legend():labels.extend(ax.get_legend().get_texts())
    labels=[t for t in labels if t.get_visible() and t.get_text()]
    boxes=[t.get_window_extent(renderer) for t in labels]
    for i,box in enumerate(boxes):
        require(fig.bbox.contains(*box.min) and fig.bbox.contains(*box.max),"clipping: "+labels[i].get_text())
        for j in range(i):
            require(not box.overlaps(boxes[j]),"text collision: "+labels[i].get_text()+" / "+labels[j].get_text())
    bounds=list(ax.get_position().bounds)
    meta.update(xlim=list(ax.get_xlim()),ylim=list(ax.get_ylim()),axes_fraction=bounds,groups=mapping,
                counts=counts,n_source=len(rows),font_sha256=sha(Path(path)),min_pt=min(t.get_fontsize() for t in labels))
    save(out/"rows.json",audit)
    save(out/"mapping.json",meta)
    for ext in ["svg","pdf","png"]:
        fig.savefig(out/("figure."+ext),dpi=c["dpi"],metadata={"Date":None} if ext=="svg" else None)
    plt.close(fig)
    with Image.open(out/"figure.png") as im:
        im.convert("L").save(out/"gray.png",dpi=(c["dpi"],c["dpi"]))
    cap=(c["title"]+". "+c["ylabel"]+" ("+c["yunit"]+"). "+
         ("Horizontal offsets separate observations only. Black diamonds mark medians; lines span Q1 to Q3 (linear interpolation), not confidence intervals. " if compare else
          "Horizontal axis: "+c["xlabel"]+" ("+c["xunit"]+"). Markers can overlap. No fitted trend. ")+
         ", ".join(f'{r["group"]} n={r["n"]}' for r in mapping)+
         f'. Source: {c["source"]}. {len(rows)} records; {len(rows)-counts["keep"]} not plotted. '+
         "Finite in-range observations retained, including distributional extremes. Descriptive only.")
    (out/"caption.txt").write_text(cap+"\n",encoding="utf8")
    (out/"caption.md").write_text(cap+"\n",encoding="utf8")
    shutil.copyfile(cfg,out/"figure.json")
    for f in ["draw.py","verify.py"]:shutil.copyfile(Path(__file__).with_name(f),out/f)
    save(out/"run.json",dict(source=p.name,sha256=sha(p),utc=datetime.now(timezone.utc).isoformat(),
        python=platform.python_version(),matplotlib=mpl.__version__,numpy=np.__version__,seed=None,
        files={f.name:sha(f) for f in out.iterdir()}))
    print("rendered",counts)

if __name__=="__main__":run(*map(Path,sys.argv[1:]))
