"""Evidence-bound template writer. All indices except page, slide and cell coordinates are zero-based."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
import argparse,json,re,sys,zipfile,unicodedata
import pptx
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.util import Pt

def need(ok,msg):
    if not ok:raise ValueError(msg)
def load(p):
    def unique(pairs):
        need(len(dict(pairs))==len(pairs),'duplicate JSON key')
        return dict(pairs)
    return json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
def save(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
def hashfile(p):return sha256(p.read_bytes()).hexdigest()
def flat(t):return ' '.join(unicodedata.normalize('NFC',t).split())
def texts(p):
    if p.suffix.lower()=='.pdf':
        import pymupdf
        with pymupdf.open(p) as doc:
            need(not doc.needs_pass,'encrypted PDF: authorized readable source needed')
            return [page.get_text('text',sort=True) for page in doc]
    need(p.suffix.lower() in ('.md','.txt'),'supply PDF or UTF-8 text with form-feed page breaks')
    return p.read_text(encoding='utf-8-sig').split('\f')
def shapeinfo(s):
    return dict(id=s.shape_id,name=s.name,ph=s.placeholder_format.idx if s.is_placeholder else None,
        kind=str(s.placeholder_format.type if s.is_placeholder else s.shape_type),
        box=[s.left,s.top,s.width,s.height],text=s.text if s.has_text_frame else None)
def inspect(p):
    d=Presentation(p)
    return dict(size=[d.slide_width,d.slide_height],layouts=[
      dict(master=i,layout=j,name=l.name,slots=[shapeinfo(s) for s in l.placeholders])
      for i,m in enumerate(d.slide_masters) for j,l in enumerate(m.slide_layouts)],
      slides=[dict(slide=i,layout=s.slide_layout.name,shapes=[shapeinfo(x) for x in s.shapes]) for i,s in enumerate(d.slides,1)])
def slot(slide,name):
    typ,n=name.split(':');need(typ in ('id','ph'),'use id:N or ph:N')
    found=[z for z in slide.shapes if (z.shape_id==int(n) if typ=='id' else z.is_placeholder and z.placeholder_format.idx==int(n))]
    need(len(found)==1,'missing or ambiguous slot '+name)
    return found[0]
def frame(s,entry):
    if 'cell' in entry:
        r,c=entry['cell'];need(s.has_table and min(r,c)>=1,'expected native table')
        return s.table.cell(r-1,c-1).text_frame
    need(s.has_text_frame,'not a text slot')
    return s.text_frame
def edit(tf,e,existing):
    if existing:need(e['before']==tf.text,'before text mismatch '+e['slot'])
    need(e['text'].strip() and not any(x in e['text'] for x in '\r\n\v'),'one paragraph per field')
    need(len(tf.paragraphs)==1 and len(tf.paragraphs[0].runs)<=1 and not tf._txBody.xpath('.//a:fld | .//a:hlinkClick | .//a:br'),'protected rich text/field: edit individual runs in a copy')
    p=tf.paragraphs[0]
    run=p.runs[0] if p.runs else p.add_run()
    run.text=e['text']
    if 'pt' in e:run.font.size=Pt(e['pt'])
def citation(s):
    return ' | '.join(f"{v['doc']} p.{v['page']} {v['locator']} [{v['kind']}]" for v in s['sources'])
def notes(s):
    return '\n'.join([s[k] for k in ('explain','boundary','transition')]+[citation(s)])
def numbers(t):
    return re.findall(r'[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?[%‰]?',t)
def literal(a,t):
    return re.search(r'(?<![0-9.,+−-])'+re.escape(flat(a))+r'(?![A-Za-z0-9%‰²³])',flat(t)) is not None
def science(t):
    return re.findall(r'(?:Fig(?:ure)?\.?|Table|Eq\.?|图|表)\s*\d+[a-zA-Z]?|[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?\s*(?:[%‰]|(?:[kMmunpμµ]?mol|[kMmunpμµ]?g|[mμµn]?L|[mμµn]?s|[kM]?Hz|[kM]?Pa|[munμµ]?m|[mμ]?V|°C|K|h|min)(?:/[a-zA-Zμµ]+)?(?![a-zA-Z]))',flat(t))
def preflight(c,base):
    pages=c['slides']
    need(c['case_id'] and c['audience'].strip() and pages,'case/audience')
    need(len(pages)<=c['limit'] and len(pages)==c.get('exact',len(pages)),'slide count')
    need(all(isinstance(x['seconds'],int) and x['seconds']>0 for x in pages) and sum(x['seconds'] for x in pages)<=c['seconds'],'time budget')
    docs={k:texts(base/v) for k,v in c['docs'].items()}
    for n,s in enumerate(pages,1):
        tag='slide '+str(n)+' '
        need(s['claim'].strip() and s['sources'] and s['fields'],tag+'incomplete')
        need(any(s['claim']==e['text'] for e in s['fields']),tag+'claim must be visible')
        need(all(s[k].strip() and flat(s[k]) not in {flat(e['text']) for e in s['fields']} for k in ('explain','boundary','transition')),tag+'missing or copied notes')
        for v in s['sources']:
            p=v['page'];source=docs[v['doc']]
            need(type(p)==int and 1<=p<=len(source),tag+'source page')
            page=flat(source[p-1])
            need(flat(v['quote']) and flat(v['quote']) in page,tag+'quote absent on cited page')
            need(flat(v['locator']) and flat(v['locator']) in page,tag+'locator absent on cited page')
            need(v['kind'] in ['context','method','schematic','measured','simulation','prior','limitation','interpretation','theory','metadata'],tag+'classify evidence')
        for e in s['fields']:
            need(e['refs'] and all(type(i)==int and 0<=i<len(s['sources']) for i in e['refs']),tag+'field references')
            refs=[s['sources'][i] for i in e['refs']]
            if e.get('result'):need(any(v['kind'] in ('measured','simulation','theory') for v in refs),tag+'unsupported result')
            for a in e.get('locks',[]):
                need(a.strip() and literal(a,e['text']) and any(literal(a,v['quote']) or flat(a)==flat(v['locator']) for v in refs),tag+'unsupported literal '+a)
            for token in science(e['text']):
                need(any(literal(token,v['quote']) or flat(token)==flat(v['locator']) for v in refs),tag+'unit or citation mismatch '+token)
            for num in numbers(e['text']):
                need(any(num in numbers(t) for t in e.get('locks',[])),tag+'unlocked number '+num)
        for k in ('explain','boundary','transition'):
            for num in numbers(s[k]):
                need(any(num in numbers(v['quote']) for v in s['sources']),tag+'unsupported note number '+num)
def crop(base,c,s):
    import pymupdf
    pic=s['picture'];i=pic['ref']
    need(0<=i<len(s['sources']),'picture reference')
    ref=s['sources'][i]
    need(ref['locator'] in pic['caption'] and pic['caption'] in [e['text'] for e in s['fields'] if i in e['refs']],'visible cited caption required')
    with pymupdf.open(base/c['docs'][ref['doc']]) as f:
        page=f[ref['page']-1];rect=pymupdf.Rect(pic['rect'])
        need(not rect.is_empty and page.rect.contains(rect) and not page.rotation,'crop outside page or rotated source')
        return page.get_pixmap(clip=rect,dpi=200,alpha=False).tobytes('png')
def geometry(z):
    b=[z.left,z.top,z.width,z.height]
    need(None not in b and min(b[2:])>0,'unresolved slot geometry')
    return b
def graphic(slide,slotname,b):
    z=slot(slide,slotname)
    need(z.is_placeholder and z.placeholder_format.type==PH.PICTURE,'picture placeholder required')
    x,y,w,h=geometry(z)
    from PIL import Image
    a,d=Image.open(BytesIO(b)).size
    scale=min(w/a,h/d)
    pic=z.insert_picture(BytesIO(b))
    pic.crop_left=pic.crop_right=pic.crop_top=pic.crop_bottom=0
    pic.width,pic.height=int(a*scale),int(d*scale)
    pic.left=x+(w-pic.width)//2;pic.top=y+(h-pic.height)//2
def build(p,out):
    c=load(p);base=p.parent;preflight(c,base)
    source=base/c['base'];deck=Presentation(source)
    edit_mode=c['mode']=='edit'
    need(c['mode'] in ('edit','create'),'mode')
    if not edit_mode and len(deck.slides):
        permit=c.get('samples',{})
        need(permit.get('sha256')==hashfile(source) and permit.get('authority','').strip()
             and permit.get('pages')==list(range(1,len(deck.slides)+1)), 'authorize template sample pages individually')
        need('start' not in c or (base/c['start']).resolve()!=source.resolve(),'cannot remove starting deck')
        ids=deck.slides._sldIdLst
        need(not deck.part._element.xpath('.//p:custShowLst | .//*[local-name()="sectionLst"]'),'preserve custom shows or sections manually')
        for sid in list(ids):
            deck.part.drop_rel(sid.rId)
            ids.remove(sid)
    need(len(deck.slides)==(len(c['slides']) if edit_mode else 0),'base must be a matched starting deck or empty template')
    for n,s in enumerate(c['slides']):
        master,layout=s['layout']
        need(min(master,layout)>=0,'layout index')
        l=deck.slide_masters[master].slide_layouts[layout]
        slide=deck.slides[n] if edit_mode else deck.slides.add_slide(l)
        need(slide.slide_layout.part is l.part,'layout mismatch')
        for e in s['fields']:
            z=slot(slide,e['slot'])
            if z.is_placeholder:need(z.placeholder_format.type not in (PH.FOOTER,PH.DATE,PH.SLIDE_NUMBER),'protected placeholder')
            if 'pt' in e:need(e['pt']>=c['min_pt'],'small font')
            edit(frame(z,e),e,edit_mode)
        if 'picture' in s:graphic(slide,s['picture']['slot'],crop(base,c,s))
        for key,val in c.get('footer',{}).items():
            need(not edit_mode and key in ('FOOTER','SLIDE_NUMBER'),'footer only on creation')
            if n+1 in c.get('skip_footer',[]):continue
            ph=[a for a in l.placeholders if a.placeholder_format.type==getattr(PH,key)]
            need(len(ph)==1,'missing footer placeholder '+key)
            slide.shapes.clone_placeholder(ph[0])
            footer=slot(slide,'ph:'+str(ph[0].placeholder_format.idx))
            footer.text=val.replace('{n}',str(n+1))
        tf=slide.notes_slide.notes_text_frame
        need(tf is not None,'notes placeholder unavailable')
        if edit_mode:need(tf.text==s['before_notes'],'notes mismatch')
        tf.text=notes(s)
    out.mkdir(parents=True,exist_ok=False)
    deck.save(out/'talk.pptx')
    verify(p,out,False)
def masters(p):
    with zipfile.ZipFile(p) as f:
        need(f.testzip() is None,'corrupt ZIP')
        return {k:sha256(f.read(k)).hexdigest() for k in f.namelist() if k.startswith(('ppt/slideMasters/','ppt/slideLayouts/','ppt/theme/')) and k.endswith('.xml')}
def verify(p,out,replay=True):
    base=p.parent;c=load(p);preflight(c,base)
    src=base/c['base'];file=out/'talk.pptx'
    d=Presentation(file);orig=Presentation(src)
    before,after=masters(src),masters(file)
    need(all(after.get(k)==v for k,v in before.items()),'original master/layout/theme changed')
    need(all(k.startswith('ppt/theme/') for k in after.keys()-before.keys()),'unexpected master/layout')
    need((d.slide_width,d.slide_height)==(orig.slide_width,orig.slide_height),'canvas changed')
    need(len(d.slides)==len(c['slides']),'page count')
    mapping=[]
    for i,(slide,s) in enumerate(zip(d.slides,c['slides']),1):
        m,l=s['layout'];need(slide.slide_layout.part==d.slide_masters[m].slide_layouts[l].part,'layout changed')
        need(slide.has_notes_slide and slide.notes_slide.notes_text_frame.text==notes(s),'notes changed')
        changed=set();boxes={};record=[]
        for e in s['fields']:
            z=slot(slide,e['slot']);tf=frame(z,e)
            need(tf.text==e['text'],'edited text differs '+str(i)+' '+e['slot'])
            key=(z.shape_id,tuple(e.get('cell',[])));need(key not in changed,'duplicate field')
            changed.add(key);boxes[z.shape_id]=geometry(z)
            record.append(dict(e,shape_id=z.shape_id,actual=tf.text))
        if 'picture' in s:
            pic=slot(slide,s['picture']['slot'])
            need(pic.image.blob==crop(base,c,s),'wrong figure')
            boxes[pic.shape_id]=geometry(pic)
        if c['mode']=='edit':
            for a in orig.slides[i-1].shapes:
                z=slot(slide,'id:'+str(a.shape_id))
                if a.shape_id not in boxes:need(a._element.xml==z._element.xml,'untouched object changed')
                elif a.has_text_frame:need(geometry(a)==geometry(z),'text box moved')
        for k,(x,y,w,h) in boxes.items():
            need(0<=x<=d.slide_width-w and 0<=y<=d.slide_height-h,'out of slide '+str(i))
            for j,(u,v,a,b) in boxes.items():
                if k<j:need(min(x+w,u+a)<=max(x,u) or min(y+h,v+b)<=max(y,v),'overlapping managed slots '+str(i))
        mapping.append(dict(slide=i,claim=s['claim'],sources=s['sources'],fields=record,notes=notes(s),
                            seconds=s['seconds'],layout=s['layout'],boxes_emu=boxes,picture=s.get('picture')))
    result=dict(case_id=c['case_id'],audience=c['audience'],source_hashes={k:hashfile(base/v) for k,v in c['docs'].items()},
        base_sha256=hashfile(src),plan_sha256=hashfile(p),deck_sha256=hashfile(file),version=pptx.__version__,
        added_themes=sorted(after.keys()-before.keys()),slides=mapping,status='structure_checked_render_and_review_pending')
    if replay:need(json.loads(json.dumps(result))==load(out/'evidence.json'),'artifact or provenance changed')
    else:save(out/'evidence.json',result)
    print('DECK VERIFIED',len(mapping),'pages',sum(x['seconds'] for x in mapping),'seconds')
if __name__=='__main__':
    cmd,p,q=sys.argv[1:];p=Path(p);q=Path(q)
    if cmd=='inspect':save(q,inspect(p))
    elif cmd=='index':save(q,[dict(page=i,text=t) for i,t in enumerate(texts(p),1)])
    elif cmd=='build':build(p,q)
    elif cmd=='verify':verify(p,q)
    else:raise ValueError('inspect | index | build | verify')
