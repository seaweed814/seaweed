"""Run-level PPTX revisions. Patch a copy and verify all uncompressed package parts."""
from pathlib import Path
import sys, zipfile, shutil, datetime, platform, tempfile, re
from hashlib import sha256
from lxml import etree as ET
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
import pptx
from deck import hashfile,load,save,need,texts,flat,numbers,literal,geometry,sentences,FIGREF,guard

NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p':'http://schemas.openxmlformats.org/presentationml/2006/main'}
def digest(b):return sha256(b).hexdigest()
def targets(file):
    try:
        d=Presentation(file)
    except Exception as e:
        need(False,'unreadable deck: '+repr(e))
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
                paras=[]
                if z.has_text_frame:
                    for pi,pn in enumerate(z._element.xpath('./p:txBody/a:p')):
                        ts=pn.xpath('./a:r/a:t')
                        protected=bool(pn.xpath('./a:fld | ./a:br | .//a:hlinkClick'))
                        paras.append(dict(para=pi,text=''.join(t.text or '' for t in ts),
                            runs=[t.text or '' for t in ts],editable=bool(ts) and not protected))
                out.append(dict(page=i,area=area,shape=z.shape_id,name=z.name,
                    part=str(slide.part.partname).lstrip('/'),box=b,runs=[r.text or '' for r in runs],paras=paras))
    return dict(sha256=hashfile(file),slide_count=len(d.slides),size=[d.slide_width,d.slide_height],targets=out)
def parts(p):
    try:
        with zipfile.ZipFile(p) as z:
            need(len(z.namelist())==len(set(z.namelist())),'duplicate package member')
            need(not any(k.lower().startswith('_xmlsignatures/') for k in z.namelist()),'signed package')
            return {k:digest(z.read(k)) for k in z.namelist()}
    except zipfile.BadZipFile:
        need(False,'corrupt package: not a readable zip')
    except zipfile.LargeZipFile:
        need(False,'package exceeds ZIP64 safety limits')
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
def find_para(root,op):
    """Whole-paragraph rewrite inside an editable non-table text frame (first run keeps formatting)."""
    nodes=root.xpath('./p:cSld/p:spTree/*[*/p:cNvPr[@id=$id]]',namespaces=NS,id=str(op['shape']))
    need(len(nodes)==1,'ambiguous shape')
    ps=nodes[0].xpath('./p:txBody/a:p',namespaces=NS)
    i=op['para']
    need(type(i)==int and 0<=i<len(ps),'bad paragraph')
    need(not ps[i].xpath('./a:fld | ./a:br | .//a:hlinkClick',namespaces=NS),'protected paragraph')
    ts=ps[i].xpath('./a:r/a:t',namespaces=NS)
    need(len(ts)>=1,'paragraph has no runs')
    return ps[i],ts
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
    used=set();para_shapes=set();run_shapes=set()
    for e in c['changes']:
        is_para='para' in e
        need(is_para or 'run' in e,'change needs run or para index')
        need(not (is_para and 'run' in e),'use either run or para, not both')
        addr=key(e)+(('para',e['para']) if is_para else (e['run'],))
        need(addr not in used and key(e) in index,'missing or duplicate target '+str(addr))
        need(e['why'].strip() and e['before']!=e['after'] and e['after'].strip(),'invalid change')
        need(not re.search(r'[\x00-\x1f]',e['after']),'invalid change')
        used.add(addr)
        obj=index[key(e)];a=e['before'];b=e['after']
        if is_para:
            need(type(e['para'])==int and 0<=e['para']<len(obj.get('paras',[])),'bad paragraph')
            pr=obj['paras'][e['para']]
            need(pr['editable'],'protected paragraph (multi-run field/hyperlink/table unsupported)')
            need(pr['text']==a,'old paragraph changed')
            need(not (e['area']=='slide' and obj['shape'] in run_shapes),'mixing run and para edits on one shape')
            para_shapes.add((e['page'],e['area'],obj['shape']))
        else:
            need(type(e['run'])==int and 0<=e['run']<len(obj['runs']) and obj['runs'][e['run']]==a,'old text changed')
            need(not (e['area']=='slide' and obj['shape'] in para_shapes),'mixing run and para edits on one shape')
            run_shapes.add((e['page'],e['area'],obj['shape']))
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
                    if 'para' in op:
                        _,ts=find_para(root,op)
                        need(''.join(t.text or '' for t in ts)==op['before'],'XML paragraph differs')
                        ts[0].text=op['after']
                        for t in ts[1:]:t.text=''
                    else:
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
                    if 'para' in e:
                        _,ts=find_para(updated,e)
                        need(''.join(t.text or '' for t in ts)==e['after'],'new paragraph mismatch')
                        oldruns=index[key(e)]['paras'][e['para']]['runs']
                        need(len(ts)==len(oldruns),'paragraph run structure changed')
                        for t,v in zip(ts,oldruns):t.text=v
                    else:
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
        for e in ops:
            if 'para' in e:
                need(check[key(e)]['paras'][e['para']]['text']==e['after'],'paragraph readback failed')
            else:
                need(check[key(e)]['runs'][e['run']]==e['after'],'run readback failed')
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
def numvals(t):
    out=set()
    for s in numbers(t):
        s2=s.replace('%','').replace('‰','').replace(',','.')
        try:out.add(float(s2))
        except ValueError:pass
    return out
def mapcmd(scan, pages, out):
    t=load(scan);pg=load(pages)
    need(t.get('targets'),'scan output shape: run revise.py scan first')
    slides={}
    for x in t['targets']:
        if x['area']=='slide':slides.setdefault(x['page'],[]).append(x)
    rows=[]
    for page_no,targets in sorted(slides.items()):
        vis=' '.join(''.join(tg['runs']) for tg in targets)
        n=set(numbers(vis));r=set(FIGREF.findall(vis));v=numvals(vis)
        cand=[]
        for p in pg:
            for s in sentences(p['text']):
                sn=set(numbers(s));sr=set(FIGREF.findall(s));sv=numvals(s)
                shared_n=sorted(n&sn);shared_r=sorted(r&sr)
                if shared_n or shared_r or (v&sv):
                    cand.append(dict(doc=p.get('doc',''),page=p['page'],sentence=s,
                        shared_numbers=shared_n,shared_refs=shared_r,
                        shared_values=sorted(v&sv)))
        rows.append(dict(slide=page_no,visible=vis,numbers=sorted(n),refs=sorted(r),candidates=cand))
    save(out,dict(matches=rows,note='draft evidence map: pick quote/locator from candidates and verify kind/result'))
    print('MAP',len(rows),'slides,',sum(len(x['candidates'])>0 for x in rows),'with candidates')
def source_ok(v,docs,base):
    if v.get('doc') not in docs:return False
    try:
        src=texts(base/docs[v['doc']]);p=v['page']
        if not(type(p)==int and 1<=p<=len(src)):return False
        t=flat(src[p-1])
        return bool(flat(v.get('quote','')) and flat(v['quote']) in t and flat(v.get('locator','')) and flat(v['locator']) in t)
    except Exception:
        return False
def autofix(scan_p,map_p,draft_p,out_p):
    t=load(scan_p);m=load(map_p);draft=load(draft_p)
    need(t.get('targets'),'scan output shape: run revise.py scan first')
    rows={x['slide']:x for x in m['matches']}
    docs=draft.get('docs') or {}
    report=dict(fixed=[],unfixable=[],problems=0)
    for i,page in enumerate(draft['pages'],1):
        problems=[k for k in ('sources',) if not page.get('sources') or not all(source_ok(v,docs,draft_p.parent) for v in page['sources'])]
        if not problems:continue
        report['problems']+=1
        row=rows.get(page['page'])
        changes=[e for e in draft.get('changes',[]) if e.get('page')==page['page']]
        if not row or not row.get('candidates'):
            report['unfixable'].append(dict(page=i,reason='no candidates for slide '+str(page['page'])))
            continue
        if any(e.get('refs')!=[0] for e in changes):
            report['unfixable'].append(dict(page=i,reason='change refs point at multiple sources; merge manually'))
            continue
        locks=[lk for e in changes for lk in e.get('locks',[])]
        results=[e for e in changes if e.get('result')]
        fixed=None
        for cand in row['candidates']:
            loc=cand['shared_refs'][0] if cand.get('shared_refs') else ' '.join(cand['sentence'].split()[:6])
            if any(not(literal(lk,cand['sentence']) or flat(lk)==flat(loc)) for lk in locks):continue
            kind='measured' if (results and (cand.get('shared_numbers') or cand.get('shared_values'))) else 'context'
            if results and kind not in ('measured','simulation','theory'):continue
            fixed=dict(doc=cand.get('doc') or (next(iter(docs)) if docs else ''),page=cand['page'],
                locator=loc,quote=cand['sentence'],kind=kind,_autofix='candidate evidence: verify kind and wording')
            break
        if fixed:
            page['sources']=[fixed]
            report['fixed'].append(dict(page=i,source=fixed,candidates=len(row['candidates'])))
        else:
            report['unfixable'].append(dict(page=i,reason='no candidate supports all change locks/result'))
    total=sum(x.get('seconds',0) for x in draft['pages'])
    if draft.get('seconds') and total>draft['seconds'] and draft['pages']:
        base=draft['seconds']//len(draft['pages']);rem=draft['seconds']-base*len(draft['pages'])
        for i,x in enumerate(draft['pages']):x['seconds']=base+(1 if i<rem else 0)
        report['seconds']=dict(before=total,after=draft['seconds'],split=base)
    need(not report['unfixable'],'unfixable pages: '+str([(x['page'],x['reason']) for x in report['unfixable']]))
    draft['_autofix']=report
    save(out_p,draft)
    print('AUTOFIX',len(report['fixed']),'pages fixed,',report.get('problems',0),'problems')
def c14n(b):return ET.tostring(ET.fromstring(b),method='c14n')
def structure(plan,src,dest):
    """Delete or move whole slides on a copy: slide payloads, notes and masters stay byte-identical."""
    c=load(plan)
    need(c['case_id'] and c['round'] and c['audience'].strip() and c.get('ops'),'empty structure plan')
    need(c['base_sha256']==hashfile(src),'stale version')
    a=Presentation(src);n=len(a.slides)
    need(n==c['before_pages'],'page count changed before op')
    need(not a._element.xpath('.//p:custShowLst | .//p:sectionLst'),'custom shows or sections unsupported')
    size=(a.slide_width,a.slide_height)
    order=list(range(1,n+1))
    for op in c['ops']:
        if op['op']=='delete':
            need(type(op.get('page'))==int and 1<=op['page']<=len(order),'delete page out of range')
            order.pop(op['page']-1)
        elif op['op']=='move':
            need(all(type(op.get(k))==int for k in ('from','to')) and 1<=op['from']<=len(order) and 1<=op['to']<=len(order),'move page out of range')
            order.insert(op['to']-1,order.pop(op['from']-1))
        else:need(False,'unknown op '+str(op.get('op')))
    need(order==c['expect'],'expect does not match ops')
    need(len(order)>=1,'nothing left')
    before=[c14n(s.part.blob) for s in a.slides]
    keep=[before[i-1] for i in order]
    ids=list(a.slides._sldIdLst)
    for i in range(1,n+1):
        if i not in order:a.part.drop_rel(ids[i-1].rId)
    lst=a.slides._sldIdLst
    for e in list(lst):lst.remove(e)
    for i in order:lst.append(ids[i-1])
    need(not dest.exists(),'choose new version directory')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root=Path(tmp);out=root/'talk.pptx';a.save(out)
        b=Presentation(out)
        need(len(b.slides)==len(order),'page count after op')
        need((b.slide_width,b.slide_height)==size,'canvas changed')
        need([c14n(s.part.blob) for s in b.slides]==keep,'slide payload changed')
        from deck import masters
        need(masters(out)==masters(src),'master/layout/theme changed')
        save(root/'struct.json',dict(case_id=c['case_id'],round=c['round'],audience=c['audience'],
            base_sha256=hashfile(src),out_sha256=hashfile(out),before_pages=n,order=order,
            old_to_new={old:new for new,old in enumerate(order,1)},ops=c['ops'],
            utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            python=platform.python_version(),pptx=pptx.__version__))
        shutil.copyfile(plan,root/'request.json')
        root.rename(dest)
    print('STRUCTURE VERIFIED',n,'->',len(order),'slides; order',order)

def chart_shapes(slide):
    return [sh for sh in slide.shapes if getattr(sh,'has_chart',False)]

def charts(plan,src,dest):
    """Edit values of an existing native chart series on a copy; other series and other slides stay intact."""
    from pptx.chart.data import CategoryChartData
    c=load(plan)
    need(c['case_id'] and c['round'] and c['audience'].strip() and c.get('ops'),'empty chart plan')
    need(c['base_sha256']==hashfile(src),'stale version')
    a=Presentation(src);n=len(a.slides)
    if c.get('before_pages') is not None:need(n==c['before_pages'],'page count changed before op')
    before=[c14n(s.part.blob) for s in a.slides]
    snap=[];log=[]
    for op in c['ops']:
        need(all(type(op.get(x))==int for x in ('slide','chart','series')),'chart op indices must be int')
        i,k,j=op['slide'],op['chart'],op['series']
        need(1<=i<=n,'slide out of range')
        chs=chart_shapes(a.slides[i-1])
        need(1<=k<=len(chs),'chart index out of range')
        ch=chs[k-1].chart
        need(len(ch.plots)==1 and hasattr(ch.plots[0],'categories'),'only single-plot category charts are supported')
        need(1<=j<=len(ch.series),'series index out of range')
        old=[float(v) for v in ch.series[j-1].values]
        exp=[float(x) for x in op['expect']];val=[float(x) for x in op['values']]
        need(len(old)==len(exp)==len(val),'length mismatch between expect, values and current series')
        need(all(abs(x-y)<=1e-9*(1+abs(y)) for x,y in zip(old,exp)),'expect does not match current series values')
        others={si:[float(v) for v in list(se.values)] for si,se in enumerate(ch.series,1)}
        cats=[str(cc.label) for cc in ch.plots[0].categories]
        cd=CategoryChartData();cd.categories=cats
        for si,se in enumerate(ch.series,1):cd.add_series(se.name,tuple(val if si==j else others[si]))
        name=ch.series[j-1].name
        ch.replace_data(cd)
        log.append(dict(slide=i,chart=k,series=j,name=name,before=old,after=val))
        snap.append((i,k,others,val,j))
    need(not dest.exists(),'choose new version directory')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root=Path(tmp);out=root/'talk.pptx';a.save(out)
        b=Presentation(out)
        need(len(b.slides)==n,'page count after op')
        need((b.slide_width,b.slide_height)==(a.slide_width,a.slide_height),'canvas changed')
        touched={x[0] for x in snap}
        for i in range(1,n+1):
            if i not in touched:need(c14n(b.slides[i-1].part.blob)==before[i-1],'untouched slide changed')
        s0=Presentation(src)
        stext=lambda sl:' | '.join(flat(sh.text_frame.text) for sh in sl.shapes if getattr(sh,'has_text_frame',False))
        need([stext(sl) for sl in b.slides]==[stext(sl) for sl in s0.slides],'slide text changed')
        checked=[]
        for i,k,others,val,j in snap:
            ch=chart_shapes(b.slides[i-1])[k-1].chart
            got=[[float(v) for v in list(se.values)] for se in ch.series]
            need(all(abs(x-y)<=1e-9*(1+abs(y)) for x,y in zip(got[j-1],val)),'new series values not read back')
            for si,vv in others.items():
                if si!=j:need(all(abs(x-y)<=1e-9*(1+abs(y)) for x,y in zip(got[si-1],vv)),'other series changed')
            checked.append(dict(slide=i,chart=k,series=j,values=got))
        from deck import masters
        need(masters(out)==masters(src),'master/layout/theme changed')
        save(root/'charts.json',dict(case_id=c['case_id'],round=c['round'],audience=c['audience'],
            base_sha256=hashfile(src),out_sha256=hashfile(out),before_pages=n,ops=log,checked=checked,
            utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            python=platform.python_version(),pptx=pptx.__version__))
        shutil.copyfile(plan,root/'request.json')
        root.rename(dest)
    print('CHART VERIFIED',len(log),'series edits; slides',n)


def pictures(plan,src,dest):
    """Swap the image blob of one picture (same frame, same crop); sha-locked by expect_sha256."""
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from hashlib import sha256 as _sha
    c=load(plan)
    need(c['case_id'] and c['round'] and c['audience'].strip() and c.get('ops'),'empty picture plan')
    need(c['base_sha256']==hashfile(src),'stale version')
    a=Presentation(src);n=len(a.slides)
    if c.get('before_pages') is not None:need(n==c['before_pages'],'page count changed before op')
    before=[c14n(s.part.blob) for s in a.slides]
    pics=lambda sl:[sh for sh in sl.shapes if sh.shape_type==MSO_SHAPE_TYPE.PICTURE]
    log=[]
    for op in c['ops']:
        need(type(op.get('slide'))==int and type(op.get('picture'))==int,'slide/picture indices must be int')
        i,k=op['slide'],op['picture']
        need(1<=i<=n,'slide out of range')
        ps=pics(a.slides[i-1]);need(1<=k<=len(ps),'picture index out of range')
        ph=ps[k-1];old=ph.image.blob
        need(_sha(old).hexdigest()==op['expect_sha256'],'expect_sha256 does not match current picture')
        img=Path(op['image']);img=img if img.is_absolute() else Path(plan).parent/img
        need(img.is_file(),'image file not found: '+str(op['image']))
        new=img.read_bytes();need(_sha(new).hexdigest()!=_sha(old).hexdigest(),'replacement image is identical')
        rid=ph._element.blip_rId
        part=a.slides[i-1].part.related_part(rid)
        users=[(j+1,q) for j,sl in enumerate(a.slides) for q,sh in enumerate(pics(sl)) if sh._element.blip_rId
               and sl.part.related_part(sh._element.blip_rId) is part]
        need(len(users)==1,'image part shared by several pictures: '+str(users))
        part._blob=new
        log.append(dict(slide=i,picture=k,name=img.name,before_sha256=_sha(old).hexdigest(),after_sha256=_sha(new).hexdigest(),
                        frame=[int(ph.left),int(ph.top),int(ph.width),int(ph.height)]))
    need(not dest.exists(),'choose new version directory')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root=Path(tmp);out=root/'talk.pptx';a.save(out)
        b=Presentation(out)
        need(len(b.slides)==n,'page count after op')
        touched={x['slide'] for x in log}
        for i in range(1,n+1):
            if i not in touched:need(c14n(b.slides[i-1].part.blob)==before[i-1],'untouched slide changed')
        s0=Presentation(src)
        stext=lambda sl:' | '.join(flat(sh.text_frame.text) for sh in sl.shapes if getattr(sh,'has_text_frame',False))
        need([stext(sl) for sl in b.slides]==[stext(sl) for sl in s0.slides],'slide text changed')
        for x in log:
            ph=pics(b.slides[x['slide']-1])[x['picture']-1]
            need(_sha(ph.image.blob).hexdigest()==x['after_sha256'],'new picture not read back')
            need([int(ph.left),int(ph.top),int(ph.width),int(ph.height)]==x['frame'],'picture frame changed')
        from deck import masters
        need(masters(out)==masters(src),'master/layout/theme changed')
        save(root/'pictures.json',dict(case_id=c['case_id'],round=c['round'],audience=c['audience'],
            base_sha256=hashfile(src),out_sha256=hashfile(out),before_pages=n,ops=log,
            utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            python=platform.python_version(),pptx=pptx.__version__))
        shutil.copyfile(plan,root/'request.json')
        root.rename(dest)
    print('PICTURE VERIFIED',len(log),'image swaps; slides',n)

def _cli():
    if len(sys.argv)<2:raise ValueError('scan | map | autofix | struct | chart | picture | apply | verify | restore | pixels')
    cmd=sys.argv[1];args=list(map(Path,sys.argv[2:]))
    if cmd=='scan':save(args[1],targets(args[0]))
    elif cmd=='map':mapcmd(*args)
    elif cmd=='autofix':autofix(*args)
    elif cmd=='struct':structure(*args)
    elif cmd=='chart':charts(*args)
    elif cmd=='picture':pictures(*args)
    else:{'apply':apply,'verify':verify,'restore':restore,'pixels':pixels}[cmd](*args)

if __name__=='__main__':
    sys.exit(guard(sys.argv[1] if len(sys.argv)>1 else 'revise',_cli))
