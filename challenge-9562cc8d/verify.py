"""Read actual vector coordinates, not the plotting objects."""
import sys,math,re,json,hashlib,statistics,xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
sys.dont_write_bytecode=True
from draw import load,source,require,sha,clean

def verify(src,out):
    c=load(out/"figure.json")
    run=load(out/"run.json")
    m=load(out/"mapping.json")
    require(sha(src)==run["sha256"],"wrong input version")
    rows,_=source(src,c)
    audit=load(out/"rows.json")
    fresh=clean(rows,c)
    require(len(rows)==len(audit)==m["n_source"] and all(t["action"]==u["action"] for t,u in zip(audit,fresh)),"partition")
    svg=ET.parse(out/"figure.svg").getroot()
    _,_,w,h=map(float,svg.attrib["viewBox"].split())
    require(abs(w-c["width_mm"]*72/25.4)<.01 and abs(h-c["height_mm"]*72/25.4)<.01,"SVG size")
    left,bottom,width,height=m["axes_fraction"]
    def point(x,y):
        a,b=m["xlim"]
        d,e=m["ylim"]
        return ((left+width*(x-a)/(b-a))*w,(1-bottom-height*(y-d)/(e-d))*h)
    def same(a,b):
        require(math.dist(a,b)<.002,f"SVG mismatch {a} {b}")
    def uses(name):
        node=svg.find(".//*[@id='"+name+"']")
        require(node is not None,"missing "+name)
        return list(node.iter("{http://www.w3.org/2000/svg}use"))
    seen=[]
    shapes=set()
    caption=(out/"caption.txt").read_text(encoding="utf8")
    require(c["ylabel"]+" ("+c["yunit"]+")" in caption and c["source"] in caption,"caption")
    require(len(m["groups"])==len(c["groups"]),"group coverage")
    for i,g in enumerate(m["groups"]):
        ids=g["rows"]
        marks=uses("observations-"+str(i))
        require(str(g["group"])+" n="+str(len(ids)) in caption,"caption n")
        refs={a.get("{http://www.w3.org/1999/xlink}href") for a in marks}
        require(len(refs)==1 and not refs.intersection(shapes),"shape redundancy")
        shapes.update(refs)
        require(len(ids)==len(marks)==g["n"] and g["group"]==c["groups"][i],"series")
        values=[]
        for j,(n,mark) in enumerate(zip(ids,marks)):
            row=rows[n-1]
            require(row[c["group"]]==g["group"] and g["color"].lower() in mark.attrib["style"].lower(),"color/group")
            x=float(row[c["x"]]) if c["kind"]=="scatter" else i-.13+.22*((j*.61803398875+.5)%1-.5)
            y=float(row[c["y"]])
            values.append(y)
            seen.append(n)
            same(point(x,y),(float(mark.get("x")),float(mark.get("y"))))
        if c["kind"]=="compare":
            q=statistics.quantiles(values,n=4,method="inclusive") if len(values)>1 else values*3
            med,=uses("median-"+str(i))
            same(point(i+.14,q[1]),(float(med.get("x")),float(med.get("y"))))
            path=svg.find(".//*[@id='iqr-"+str(i)+"']/{http://www.w3.org/2000/svg}path")
            coords=list(map(float,re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?",path.get("d"))))
            require(len(coords)==4,"interval path")
            same(point(i+.14,q[0]),coords[:2])
            same(point(i+.14,q[2]),coords[2:])
    require(sorted(seen)==[t["row"] for t in fresh if t["action"]=="keep"],"source coverage")
    with Image.open(out/"figure.png") as im:
        require(all(abs(r-c["dpi"])<.02 for r in im.info["dpi"]) and all(abs(z-mm*c["dpi"]/25.4)<1.1 for z,mm in zip(im.size,[c["width_mm"],c["height_mm"]])),"PNG dimensions")
    pdf=(out/"figure.pdf").read_bytes()
    require(b"/FontFile2" in pdf and b"/Type3" not in pdf,"verify embedded TrueType")
    for name,digest in run["files"].items():require(sha(out/name)==digest,"modified file "+name)
    print("verified",len(seen),"source marks,",len(m["groups"]),"groups, dimensions, fonts, hashes")

if __name__=="__main__":verify(*map(Path,sys.argv[1:]))
