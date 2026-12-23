"""Compile straight stage chains from approved masters. Python >=3.10."""
import base64, hashlib, json, math, re, shutil, struct, subprocess, sys
from pathlib import Path
import xml.etree.ElementTree as E

def need(ok,msg):
    if not ok: raise ValueError(msg)
def read(p):
    def unique(items):
        need(len(items)==len(dict(items)),'duplicate JSON key')
        return dict(items)
    return json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
def put(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
def digest(b):
    return hashlib.sha256(b).hexdigest()
def safe(s):
    need(re.fullmatch('[A-Za-z][A-Za-z0-9_-]*',s),'unsafe id '+s)
    return s
def add(parent,tag,**kw):
    return E.SubElement(parent,tag,{k.replace('_','-'):str(v) for k,v in kw.items()})
def size(b):
    need(b.startswith(b'\x89PNG\r\n\x1a\n') and b[12:16]==b'IHDR' and b[-8:-4]==b'IEND','invalid PNG')
    return struct.unpack('>II',b[16:24])
def master(blob,parent,x,y,w,h):
    if blob.startswith(b'\x89PNG'):
        iw,ih=size(blob)
        need(iw*ih>0,'empty PNG')
        scale=min(w/iw,h/ih)
        a,b=iw*scale,ih*scale
        item=add(parent,'image',x=x-a/2,y=y-b/2,width=a,height=b)
        item.set('{http://www.w3.org/1999/xlink}href','data:image/png;base64,'+base64.b64encode(blob).decode())
        return
    need(b'<!' not in blob,'use simple SVG without declarations/comments')
    obj=E.fromstring(blob)
    need(obj.tag.split('}')[-1]=='svg','not SVG')
    u,v,iw,ih=map(float,obj.attrib['viewBox'].replace(',',' ').split())
    need(iw>0 and ih>0 and all(map(math.isfinite,(u,v,iw,ih))),'bad viewBox')
    for el in obj.iter():
        el.tag=el.tag.split('}')[-1]
        need(el.tag in 'svg g path circle ellipse rect polygon polyline line title desc'.split(),'expand unsupported vector element '+el.tag)
        el.attrib.pop('id',None)
        for k,t in el.attrib.items():
            need(k in 'viewBox width height transform d x y x1 x2 y1 y2 cx cy rx ry r points fill stroke fill-rule stroke-width stroke-linecap stroke-linejoin opacity fill-opacity stroke-opacity stroke-dasharray stroke-miterlimit'.split() and 'url' not in t.lower() and '%' not in t,'flatten SVG attribute '+k)
    sc=min(w/iw,h/ih)
    g=add(parent,'g',transform=f'translate({x} {y}) scale({sc}) translate({-u-iw/2} {-v-ih/2})')
    obj.tag='g'
    for k in ['viewBox','width','height','x','y']:obj.attrib.pop(k,None)
    g.append(obj)

def compile_page(f,lock,assets):
    s=lock['style']; nodes=f['nodes']; n=len(nodes)
    need(n==f['count'] and n>0,'node count '+f['id'])
    ids=[safe(r['id']) for r in nodes]
    need(len(set(ids))==n,'duplicate node')
    need(f['edges']==[list(e) for e in zip(ids,ids[1:])],'edge mismatch: only ordered chains')
    dx,dy={'LR':(1,0),'RL':(-1,0),'TB':(0,1),'BT':(0,-1)}[f['direction']]
    W,H=f['canvas']; fs=s['size']; w,h=s['icon']; lw=s['line']; gap=s['gap']
    need(all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in [W,H,fs,w,h,lw,gap]),'dimensions')
    need(type(W)==type(H)==int and W*H<=40000000,'canvas')
    need(s['font'].strip() and all(re.fullmatch('#[0-9A-Fa-f]{6}',s[k]) for k in ('paper','ink','arrow')),'style')
    need(s['paper'].lower() not in (s['ink'].lower(),s['arrow'].lower()),'invisible label or arrow')
    root=E.Element('svg',xmlns='http://www.w3.org/2000/svg',width=str(W),height=str(H),viewBox=f'0 0 {W} {H}')
    add(root,'rect',width=W,height=H,fill=s['paper'])
    spacing=(W if dx else H)/n
    bh=h+gap+fs*1.4
    need((W/n if dx else W)>w+2*gap and (H if dx else H/n)>bh+2*gap,'icon overflow')
    radius=(w if dx else bh)/2+gap
    tip=lw*4
    need(n==1 or spacing-2*radius>tip*1.5,'arrow clearance')
    centers=[(W/2+dx*(i-(n-1)/2)*spacing,H/2+dy*(i-(n-1)/2)*spacing) for i in range(n)]
    for i,(x,y) in enumerate(centers[:-1]):
        if dx:y-=(bh-h)/2
        a,b=x+dx*radius,y+dy*radius
        c,d=x+dx*(spacing-radius),y+dy*(spacing-radius)
        g=add(root,'g',id='edge-'+ids[i]+'-'+ids[i+1],fill=s['arrow'])
        add(g,'line',x1=a,y1=b,x2=c-dx*tip*.8,y2=d-dy*tip*.8,stroke=s['arrow'],stroke_width=lw)
        pts=[(c,d)]+[(c-dx*tip+dy*t,d-dy*tip-dx*t) for t in (-tip*.54,tip*.54)]
        add(g,'polygon',points=' '.join(f'{a},{b}' for a,b in pts))
    mapping=[]
    for r,(x,y) in zip(nodes,centers):
        role=r['role']; spec=lock['roles'][role]; key=spec['asset']
        need(r['asset']==key,'asset mismatch '+role)
        need(r['evidence'].strip() and r['label'].strip() and '\n' not in r['label'],'label/evidence')
        need(sum(1 if ord(ch)>255 else .64 for ch in r['label'])*fs<(W/n if dx else W)-gap*2,'estimated label overflow '+r['id'])
        g=add(root,'g',id='node-'+r['id'],data_role=role,data_asset=key)
        master(assets[key],g,x,y-(bh-h)/2,w,h)
        add(g,'text',x=x,y=y+bh/2-.3*fs,font_family=s['font'],font_size=fs,font_weight=s['weight'],text_anchor='middle',fill=s['ink']).text=r['label']
        mapping.append(dict(r,center=[x,y],sha256=spec['sha256']))
    return E.tostring(root,encoding='utf-8'),mapping

def render(p,out):
    if shutil.which('inkscape'):
        subprocess.run(['inkscape',str(p),'--export-filename='+str(out)],check=True,timeout=60)
        return 'inkscape'
    if shutil.which('rsvg-convert'):
        subprocess.run(['rsvg-convert','-o',str(out),str(p)],check=True,timeout=60)
        return 'rsvg-convert'
    try:import cairosvg
    except (ImportError,OSError):
        import resvg_py
        out.write_bytes(resvg_py.svg_to_bytes(svg_string=p.read_text(encoding='utf8')))
        return 'resvg_py '+resvg_py.__version__
    cairosvg.svg2png(url=str(p),write_to=str(out))
    return 'cairosvg '+cairosvg.__version__

def run(plan,out,prior=None,svg_only=False):
    cfg=read(plan);pages=cfg['figures'];policy=cfg['profile']
    need(cfg['case_id'] and pages and policy['roles'],'missing data')
    previous=read(prior/'registry.json') if prior else None
    assets={};locked={}
    for role,spec in policy['roles'].items():
        key=safe(spec['asset'])
        need(spec['source'].strip() and spec['meaning'].strip(),'missing provenance')
        p=plan.parent/spec['file']
        b=p.read_bytes()
        need(key not in assets or assets[key]==b,'asset id collision')
        assets[key]=b
        suffix='.png' if b.startswith(b'\x89PNG') else '.svg'
        locked[role]=dict(spec,file='masters/'+key+suffix,sha256=digest(b))
        if 'sha256' in spec:need(spec['sha256']==digest(b),'master changed')
    profile=dict(policy,roles=locked)
    if previous:
        need(previous['profile']['style']==profile['style'],'style drift')
        for k,v in previous['profile']['roles'].items():need(locked.get(k)==v,'role drift '+k)
    made={};index={}
    for f in pages:
        k=safe(f['id'])
        need(k.casefold() not in {i.casefold() for i in made},'duplicate figure')
        data,mapping=compile_page(f,profile,assets)
        if previous and k in previous['index'] and f!=previous['index'][k]['plan']:
            need(k in cfg.get('replace',[]),'undeclared replacement '+k)
        made[k]=data
        index[k]=dict(plan=f,mapping=mapping,svg=digest(data))
    if previous:
        need(set(previous['index'])<=set(index),'prior page missing')
        for k,old in previous['index'].items():
            if k not in cfg.get('replace',[]):need(index[k]['svg']==old['svg'],'untouched SVG drift')
    out.mkdir(parents=True,exist_ok=False)
    (out/'masters').mkdir()
    for v in locked.values():(out/v['file']).write_bytes(assets[v['asset']])
    put(out/'plan.json',dict(case_id=cfg['case_id'],profile=profile,figures=pages))
    for k,data in made.items():
        svg=out/(k+'.svg');svg.write_bytes(data)
        if not svg_only:
            png=out/(k+'.png')
            index[k]['renderer']=render(svg,png)
            need(list(size(png.read_bytes()))==index[k]['plan']['canvas'],'preview dimensions')
            index[k]['png']=digest(png.read_bytes())
    put(out/'registry.json',dict(case_id=cfg['case_id'],profile=profile,index=index,previous=digest((prior/'registry.json').read_bytes()) if prior else None,replaced=cfg.get('replace',[])))
    verify(out)

def verify(out):
    reg=read(out/'registry.json');plan=read(out/'plan.json')
    need(plan['profile']==reg['profile'] and reg['case_id']==plan['case_id'],'registry mismatch')
    assets={}
    for v in reg['profile']['roles'].values():
        b=(out/v['file']).read_bytes()
        need(digest(b)==v['sha256'],'master checksum')
        assets[v['asset']]=b
    need(plan['figures']==[v['plan'] for v in reg['index'].values()],'figure manifest')
    for k,v in reg['index'].items():
        b=(out/(k+'.svg')).read_bytes()
        rebuilt,mapping=compile_page(v['plan'],reg['profile'],assets)
        need(b==rebuilt and digest(b)==v['svg'] and mapping==v['mapping'],'SVG/mapping changed '+k)
        svg=E.fromstring(b)
        need([el.text for el in svg.findall('.//{*}text')]==[m['label'] for m in mapping],'editable labels')
        if 'png' in v:
            data=(out/(k+'.png')).read_bytes()
            need(digest(data)==v['png'] and list(size(data))==v['plan']['canvas'],'preview changed')
    print('SERIES VERIFIED',len(reg['index']),'figures',sum(len(i['mapping']) for i in reg['index'].values()),'placements')

def audit(plan_p,out):
    plan=read(plan_p);reg=read(out/'registry.json')
    need(reg['case_id']==plan['case_id'],'audit case mismatch')
    idx=reg['index'];ids=[f['id'] for f in plan['figures']]
    need(sorted(idx)==sorted(ids),'figure drift: registry '+str(sorted(idx))+' vs plan '+str(sorted(ids)))
    cont=plan.get('series') or {}
    need(isinstance(cont,dict),'series contract must be an object')
    if 'figures' in cont:
        need(len(ids)==cont['figures'],'figure count drift: declared '+str(cont['figures'])+' actual '+str(len(ids)))
    if 'order' in cont:
        need(len(set(cont['order']))==len(cont['order']) and set(cont['order'])==set(ids),'order drift: '+str(cont['order']))
    nodes={}
    for k,v in idx.items():
        f=v['plan']
        need(f['count']==len(v['mapping']),'node count drift '+k)
        nodes[k]=len(v['mapping'])
        if 'direction' in cont:need(f['direction']==cont['direction'],'direction drift '+k)
    if 'total_nodes' in cont:
        need(sum(nodes.values())==cont['total_nodes'],'node total drift: declared '+str(cont['total_nodes'])+' actual '+str(sum(nodes.values())))
    report=dict(case_id=plan['case_id'],figures=sorted(idx),nodes=nodes,
        direction={k:idx[k]['plan']['direction'] for k in idx},declared=cont,
        status='series_contract_audited')
    put(out/'audit.json',report)
    print('AUDIT OK',len(idx),'figures,',sum(nodes.values()),'nodes')
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('plan_or_registry_dir',type=Path)
    p.add_argument('out',nargs='?',type=Path)
    p.add_argument('--prior',type=Path)
    p.add_argument('--svg-only',action='store_true')
    p.add_argument('--audit',action='store_true')
    a=p.parse_args()
    if a.audit:
        need(a.out is not None,'--audit needs plan.json and build dir')
        audit(a.plan_or_registry_dir,a.out)
    elif a.out:run(a.plan_or_registry_dir,a.out,a.prior,a.svg_only)
    else:verify(a.plan_or_registry_dir)
