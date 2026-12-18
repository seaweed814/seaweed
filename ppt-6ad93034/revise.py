"""Run-level PPTX revisions. Patch a copy and verify all uncompressed package parts."""
from pathlib import Path
import sys, zipfile, shutil, datetime, platform, tempfile, re
from hashlib import sha256
from lxml import etree as ET
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
import pptx
from deck import hashfile,load,save,need,texts,flat,numbers,literal,geometry

NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p':'http://schemas.openxmlformats.org/presentationml/2006/main'}
def digest(b):return sha256(b).hexdigest()
def targets(file):
    d=Presentation(file)
    out=[]
    for i,s in enumerate(d.slides,1):
        parts=[('slide',s)]
        if s.has_notes_slide:parts.append(('notes',s.notes_slide))
        for area,slide in parts:
            for z in slide.shapes:
                if z.is_placeholder:
                    typ=z.placeholder_format.type
                    if area=='notes' and typ!=PH.BODY:continue
                    if typ in (PH.DATE,PH.FOOTER,PH.SLIDE_NUMBER,PH.HEADER):continue
                if not(z.has_text_frame or z.has_table):continue
                runs=z._element.xpath('.//a:p/a:r/a:t')
                if not runs:continue
                try: b=geometry(z) if area=='slide' else None
                except ValueError:b=None
                out.append(dict(page=i,area=area,shape=z.shape_id,name=z.name,
                    part=str(slide.part.partname).lstrip('/'),box=b,runs=[r.text or '' for r in runs]))
    return dict(sha256=hashfile(file),slide_count=len(d.slides),size=[d.slide_width,d.slide_height],targets=out)
def parts(p):
    with zipfile.ZipFile(p) as z:
        need(len(z.namelist())==len(set(z.namelist())),'duplicate package member')
        need(not any(k.lower().startswith('_xmlsignatures/') for k in z.namelist()),'signed package')
        return {k:digest(z.read(k)) for k in z.namelist()}
def key(e):return e['page'],e['area'],e['shape']
def find(root,op):
    nodes=root.xpath('./p:cSld/p:spTree/*[*/p:cNvPr[@id=$id]]',namespaces=NS,id=str(op['shape']))
    need(len(nodes)==1,'ambiguous shape')
    runs=nodes[0].xpath('.//a:p/a:r/a:t',namespaces=NS)
    i=op['run']
    need(type(i)==int and 0<=i<len(runs),'bad run')
    n=runs[i]
    need(not n.getparent().xpath('.//a:hlinkClick',namespaces=NS),'hyperlink edit unsupported')
    return n
def validate(plan,src):
    c=load(plan);inv=targets(src)
    need(c['base_sha256']==inv['sha256'],'stale version')
    need(c['case_id'] and c['round'] and c['audience'].strip() and c['changes'],'empty plan')
    need(inv['slide_count']==len(c['pages'])<=c['limit'],'page budget')
    need(all(type(x['seconds'])==int and x['seconds']>0 for x in c['pages']) and sum(x['seconds'] for x in c['pages'])<=c['seconds'],'time budget')
    docs={k:texts(plan.parent/v) for k,v in c['docs'].items()}
    def evidence(v):
        doc=docs[v['doc']];p=v['page']
        need(type(p)==int and 1<=p<=len(doc),'source page')
        t=flat(doc[p-1])
        for k in ('locator','quote'):
            need(flat(v[k]) and flat(v[k]) in t,'source mismatch '+k)
        need(v['kind'] in ['measured','method','schematic','prior','context','theory','simulation','limitation','interpretation','metadata'],'evidence kind')
    for i,row in enumerate(c['pages'],1):
        need(row['page']==i and all(row[k].strip() for k in ('role','claim','boundary')) and row['sources'],'page evidence required')
        for ref in row['sources']:evidence(ref)
    index={key(t):t for t in inv['targets']}
    used=set()
    for e in c['changes']:
        addr=key(e)+(e['run'],)
        need(addr not in used and key(e) in index,'missing or duplicate target '+str(addr))
        used.add(addr)
        obj=index[key(e)];a=e['before'];b=e['after']
        need(type(e['run'])==int and 0<=e['run']<len(obj['runs']) and obj['runs'][e['run']]==a,'old text changed')
        need(e['why'].strip() and a!=b and b.strip() and not re.search(r'[\x00-\x1f]',b),'invalid change')
        refs=c['pages'][e['page']-1]['sources']
        need(e['refs'] and all(type(j)==int and 0<=j<len(refs) for j in e['refs']),'bad citation')
        selected=[refs[j] for j in e['refs']]
        if e.get('result'):need(any(r['kind'] in ('measured','simulation','theory') for r in selected),'not primary evidence')
        for value in e['locks']:
            need(value and literal(value,b) and any(literal(value,v['quote']) or value==v['locator'] for v in selected),'unsupported fact '+value)
        need(all(any(num in numbers(v) for v in e['locks']) for num in numbers(b)),'unlocked number')
        if numbers(a)!=numbers(b):need(e.get('correction_reason','').strip(),'explain changed or removed number')
        for value in e.get('retain',[]):need(value and value in a and value in b,'lost qualifier '+value)
    return c,inv,index
def make(src,c,index,dest):
    grouped={}
    for e in c['changes']:grouped.setdefault(index[key(e)]['part'],[]).append(e)
    with zipfile.ZipFile(src) as orig,zipfile.ZipFile(dest,'x') as out:
        for info in orig.infolist():
            data=orig.read(info)
            if info.filename in grouped:
                root=ET.fromstring(data,ET.XMLParser(resolve_entities=False,no_network=True))
                for op in grouped[info.filename]:
                    n=find(root,op)
                    need((n.text or '')==op['before'],'XML text differs')
                    n.text=op['after']
                data=ET.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True)
            out.writestr(info,data)
def compare(src,out,c,inv,index):
    before=parts(src);after=parts(out)
    need(before.keys()==after.keys(),'package inventory changed')
    changed={k for k in before if before[k]!=after[k]}
    expected={index[key(e)]['part'] for e in c['changes']}
    need(changed==expected,'unexpected package changes '+repr(changed^expected))
    with zipfile.ZipFile(src) as a,zipfile.ZipFile(out) as b:
        for part in sorted(changed):
            original=ET.fromstring(a.read(part));updated=ET.fromstring(b.read(part))
            for e in c['changes']:
                if index[key(e)]['part']==part:
                    n=find(updated,e);need(n.text==e['after'],'new text mismatch')
                    n.text=e['before']
            need(ET.tostring(original,method='c14n')==ET.tostring(updated,method='c14n'),'unapproved XML change '+part)
    current=targets(out)
    need(current['size']==inv['size'] and current['slide_count']==inv['slide_count'],'canvas or page count changed')
    check={key(t):t for t in current['targets']}
    changes=[]
    for row in c['pages']:
        i=row['page']
        ops=[dict(e,box=index[key(e)]['box']) for e in c['changes'] if e['page']==i]
        for e in ops:need(check[key(e)]['runs'][e['run']]==e['after'],'run readback failed')
        visible=[''.join(t['runs']) for t in current['targets'] if t['area']=='slide' and t['page']==i]
        need(any(flat(row['claim']) in flat(v) for v in visible),'visible claim missing page '+str(i))
        changes.append(dict(row,changes=ops,changed=bool(ops)))
    return dict(case_id=c['case_id'],round=c['round'],audience=c['audience'],size=inv['size'],pages=changes,
        changed_parts=sorted(changed),unchanged_parts=len(before)-len(changed),parent=inv['sha256'],child=current['sha256'])
def apply(plan,src,dest):
    c,inv,index=validate(plan,src)
    need(not dest.exists(),'choose new version directory')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root=Path(tmp);new=root/'talk.pptx'
        shutil.copyfile(src,root/'parent.pptx')
        make(src,c,index,new)
        diff=compare(src,new,c,inv,index)
        need(hashfile(root/'parent.pptx')==diff['parent']==hashfile(src),'base changed during execution')
        diff.update(plan=hashfile(plan),docs={k:hashfile(plan.parent/v) for k,v in c['docs'].items()},
            utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),python=platform.python_version(),pptx=pptx.__version__)
        save(root/'diff.json',diff);shutil.copyfile(plan,root/'request.json')
        root.rename(dest)
    print('REVISION VERIFIED',diff['round'],diff['changed_parts'],diff['unchanged_parts'],'unchanged')
def verify(plan,folder):
    src=folder/'parent.pptx';raw=load(folder/'diff.json')
    need(raw['plan']==hashfile(plan)==hashfile(folder/'request.json'),'request changed')
    c,inv,index=validate(plan,src)
    need(raw['docs']=={k:hashfile(plan.parent/v) for k,v in c['docs'].items()},'source changed')
    current=compare(src,folder/'talk.pptx',c,inv,index)
    need(all(raw[k]==v for k,v in current.items()),'diff mismatch')
    print('REPLAY VERIFIED',raw['round'])
def restore(folder,dest):
    raw=load(folder/'diff.json');p=folder/'parent.pptx'
    need(hashfile(p)==raw['parent']==load(folder/'request.json')['base_sha256'],'parent damaged')
    with dest.open('xb') as f:f.write(p.read_bytes())
    need(hashfile(dest)==raw['parent'],'rollback failed')
    print('RESTORED',hashfile(dest))
def pixels(folder,old,new,output):
    from PIL import Image,ImageChops
    diff=load(folder/'diff.json');W,H=diff['size'];result=[]
    for row in diff['pages']:
        name='slide-'+str(row['page'])+'.png'
        a=Image.open(old/name).convert('RGBA');b=Image.open(new/name).convert('RGBA')
        need(a.size==b.size,'preview size changed')
        w,h=a.size
        need(abs(w/h-W/H)<0.01,'preview aspect ratio')
        bands=ImageChops.difference(a,b).split();delta=bands[0]
        for band in bands[1:]:delta=ImageChops.lighter(delta,band)
        count=w*h-delta.histogram()[0];visible=False
        for e in row['changes']:
            if e['area']=='notes':continue
            visible=True
            need(e['box'],'unresolved geometry')
            x,y,u,v=e['box']
            delta.paste(0,(max(0,int(x*w/W)-2),max(0,int(y*h/H)-2),min(w,int((x+u)*w/W)+3),min(h,int((y+v)*h/H)+3)))
        result.append(dict(page=row['page'],changed_pixels=count,outside=w*h-delta.histogram()[0],
            missing_visible_change=visible and count==0,old=hashfile(old/name),new=hashfile(new/name)))
    need(not output.exists(),'new report path required')
    save(output,result)
    need(not any(i['outside'] or i['missing_visible_change'] for i in result),'inspect visible diff')
    print('PIXEL DIFF VERIFIED',len(result),'pages')
if __name__=='__main__':
    cmd=sys.argv[1];args=list(map(Path,sys.argv[2:]))
    if cmd=='scan':save(args[1],targets(args[0]))
    else:{'apply':apply,'verify':verify,'restore':restore,'pixels':pixels}[cmd](*args)
