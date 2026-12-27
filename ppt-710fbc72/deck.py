"""Evidence-bound template writer. All indices except page, slide and cell coordinates are zero-based."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
from copy import deepcopy
import argparse,json,re,sys,zipfile,unicodedata,shutil
import pptx
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.util import Pt
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from lxml import etree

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
def field_texts(e):
    if e.get('paras') is not None:
        ps=e['paras']
        need(isinstance(ps,list) and ps and all(isinstance(x,str) for x in ps),'paras must be a non-empty string list')
        return ps
    return [e.get('text','')]
def field_text(e):
    return '\n'.join(field_texts(e)) if e.get('paras') is not None else e.get('text','')
def slide_pictures(s):
    if 'pictures' in s:
        need(isinstance(s['pictures'],list),'pictures must be a list')
        return s['pictures']
    return [s['picture']] if s.get('picture') else []
def shapeinfo(s):
    d=dict(id=s.shape_id,name=s.name,ph=s.placeholder_format.idx if s.is_placeholder else None,
        kind=str(s.placeholder_format.type if s.is_placeholder else s.shape_type),
        box=[s.left,s.top,s.width,s.height],text=s.text if s.has_text_frame else None)
    if hasattr(s,'image'):
        try:d['image_sha256']=sha256(s.image.blob).hexdigest()
        except Exception:pass
    if s.has_table:d['table']=[[c.text for c in r.cells] for r in s.table.rows]
    return d
def theme_info(master):
    try:root=etree.fromstring(master.part.part_related_by(RT.THEME).blob)
    except Exception:return {}
    fonts={k:[dict(t.attrib) for t in root.findall('.//{*}'+k+'/*') if t.get('script') in (None,'Hans','Hant')]
           for k in ('majorFont','minorFont')}
    palette={etree.QName(x).localname:dict(x[0].attrib) for x in root.findall('.//{*}clrScheme/*') if len(x)}
    return dict(fonts=fonts,palette=palette)
def inspect(p):
    d=Presentation(p)
    themes=[];seen=set()
    for m in d.slide_masters:
        t=theme_info(m)
        key=json.dumps(t,sort_keys=True)
        if key not in seen:seen.add(key);themes.append(t)
    return dict(file=p.name,sha256=hashfile(p),size=[d.slide_width,d.slide_height],theme=themes,layouts=[
      dict(master=i,layout=j,name=l.name,slots=[shapeinfo(s) for s in l.placeholders])
      for i,m in enumerate(d.slide_masters) for j,l in enumerate(m.slide_layouts)],
      slides=[dict(slide=i,layout=s.slide_layout.name,shapes=[shapeinfo(x) for x in s.shapes]) for i,s in enumerate(d.slides,1)])
def slot(slide,name):
    typ,n=name.split(':');need(typ in ('id','ph'),'use id:N or ph:N')
    found=[z for z in slide.shapes if (z.shape_id==int(n) if typ=='id' else z.is_placeholder and z.placeholder_format.idx==int(n))]
    need(len(found)==1,'missing or ambiguous slot '+name)
    return found[0]
def managed(slide,name):
    if name.startswith(('box:','picbox:')):
        found=[z for z in slide.shapes if z.name==name]
        need(len(found)==1,'missing or ambiguous '+name)
        return found[0]
    return slot(slide,name)
def frame(s,entry):
    if 'cell' in entry:
        r,c=entry['cell'];need(s.has_table and min(r,c)>=1,'expected native table')
        return s.table.cell(r-1,c-1).text_frame
    need(s.has_text_frame,'not a text slot')
    return s.text_frame
def _set_paras(tf,items,e):
    qn='{http://schemas.openxmlformats.org/drawingml/2006/main}'
    tx=tf._txBody;ps=tx.findall(qn+'p')
    need(ps,'missing paragraph')
    base=ps[0]
    shell=deepcopy(base)
    rpr=None
    for r in base.findall(qn+'r'):
        x=r.find(qn+'rPr')
        if x is not None:rpr=deepcopy(x);break
    for p in ps:tx.remove(p)
    for text in items:
        p=deepcopy(shell)
        for ch in list(p):
            if ch.tag!=qn+'pPr':p.remove(ch)
        r=etree.SubElement(p,qn+'r')
        if rpr is not None:r.append(deepcopy(rpr))
        t=etree.SubElement(r,qn+'t');t.text=text
        tx.append(p)
    if 'pt' in e:
        for p in tx.findall(qn+'p'):
            for r in p.findall(qn+'r'):
                rp=r.find(qn+'rPr')
                if rp is None:
                    rp=etree.Element(qn+'rPr');r.insert(0,rp)
                rp.set('sz',str(int(round(e['pt']*100))))
def edit(tf,e,existing):
    if existing:need(e.get('before')==tf.text,'before text mismatch '+e['slot'])
    items=field_texts(e)
    need(all(x.strip() and not any(c in x for c in '\r\n\v') for x in items),'each paragraph must be one non-empty line')
    need(not tf._txBody.xpath('.//a:fld | .//a:hlinkClick | .//a:br'),'protected rich text/field/break: edit individual objects in a copy or declare a free box')
    _set_paras(tf,items,e)
def notes(s):
    return '\n'.join([s[k] for k in ('explain','boundary','transition')]+[
        ' | '.join(f"{v['doc']} p.{v['page']} {v['locator']} [{v['kind']}]" for v in s['sources'])])
def numbers(t):
    return re.findall(r'(?<![A-Za-z0-9])[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?[%‰]?',t)
def literal(a,t):
    return re.search(r'(?<![0-9.,+−-])'+re.escape(flat(a))+r'(?![A-Za-z0-9%‰²³])',flat(t)) is not None
def science(t):
    return re.findall(r'(?:Fig(?:ure)?\.?|Table|Eq\.?|图|表)\s*\d+[a-zA-Z]?|[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?\s*(?:[%‰]|(?:[kMmunpμµ]?mol|[kMmunpμµ]?g|[mμµn]?L|[mμµn]?s|[kM]?Hz|[kM]?Pa|[munμμ]?m|[mμ]?V|°C|K|h|min)(?:/[a-zA-Zμµ]+)?(?![a-zA-Z]))',flat(t))
def preflight(c,base):
    pages=c['slides']
    need(c.get('case_id') and str(c.get('audience','')).strip() and pages,'case/audience')
    need(len(pages)<=c['limit'] and len(pages)==c.get('exact',len(pages)),'slide count')
    need(all(isinstance(x['seconds'],int) and x['seconds']>0 for x in pages) and sum(x['seconds'] for x in pages)<=c['seconds'],'time budget')
    docs={k:texts(base/v) for k,v in c['docs'].items()}
    for n,s in enumerate(pages,1):
        tag='slide '+str(n)+' '
        need(s.get('claim','').strip() and s['sources'] and s['fields'],tag+'incomplete')
        textlist=[field_text(e) for e in s['fields']]
        para_lists=[field_texts(e) for e in s['fields']]
        need(any(s['claim']==t or s['claim'] in ps for t,ps in zip(textlist,para_lists)),tag+'claim must be visible')
        need(all(s.get(k,'').strip() and flat(s[k]) not in {flat(t) for t in textlist} for k in ('explain','boundary','transition')),tag+'missing or copied notes')
        if any(e['slot'].startswith('box:') for e in s['fields']):
            need(str(s.get('fallback_reason','')).strip(),tag+'free box needs fallback_reason')
            for e in s['fields']:
                if not e['slot'].startswith('box:'):continue
                name=e['slot'][4:]
                spec=s.get('boxes',{}).get(name)
                need(isinstance(spec,dict) and isinstance(spec.get('box_pt'),list) and len(spec['box_pt'])==4
                     and all(isinstance(x,(int,float)) for x in spec['box_pt']) and min(spec['box_pt'][2:])>0,
                     tag+'free box geometry '+name)
        for p in slide_pictures(s):
            if p.get('slot','').startswith('picbox:'):
                name=p['slot'][7:]
                spec=s.get('boxes',{}).get(name)
                need(isinstance(spec,dict) and isinstance(spec.get('box_pt'),list) and len(spec['box_pt'])==4
                     and all(isinstance(x,(int,float)) for x in spec['box_pt']) and min(spec['box_pt'][2:])>0,
                     tag+'free picture geometry '+name)
                need(str(s.get('fallback_reason','')).strip(),tag+'free picture needs fallback_reason')
        slots=[e['slot'] for e in s['fields']]+[p.get('slot','') for p in slide_pictures(s)]
        need(len(set(slots))==len(slots),tag+'duplicate target slot')
        for v in s['sources']:
            p=v['page'];source=docs[v['doc']]
            need(type(p)==int and 1<=p<=len(source),tag+'source page')
            page=flat(source[p-1])
            need(flat(v['quote']) and flat(v['quote']) in page,tag+'quote absent on cited page')
            need(flat(v['locator']) and flat(v['locator']) in page,tag+'locator absent on cited page')
            need(v['kind'] in ['context','method','schematic','measured','simulation','prior','limitation','interpretation','theory','metadata'],tag+'classify evidence')
        for e in s['fields']:
            if 'cell' in e:
                need(isinstance(e['cell'],list) and len(e['cell'])==2 and all(type(i)==int and i>=1 for i in e['cell']),tag+'table cell must be [row,col] 1-based')
                need(e['slot'].startswith('id:'),tag+'table cell edits target a native shape id:N in edit mode')
            need(e.get('refs') and all(type(i)==int and 0<=i<len(s['sources']) for i in e['refs']),tag+'field references')
            refs=[s['sources'][i] for i in e['refs']]
            ft=field_text(e)
            if e.get('result'):need(any(v['kind'] in ('measured','simulation','theory') for v in refs),tag+'unsupported result')
            if not e.get('workorder'):
                for a in e.get('locks',[]):
                    need(a.strip() and literal(a,ft) and any(literal(a,v['quote']) or flat(a)==flat(v['locator']) for v in refs),tag+'unsupported literal '+a)
                for token in science(ft):
                    need(any(literal(token,v['quote']) or flat(token)==flat(v['locator']) for v in refs),tag+'unit or citation mismatch '+token)
                for num in numbers(ft):
                    need(any(num in numbers(t) for t in e.get('locks',[])),tag+'unlocked number '+num)
        for p in slide_pictures(s):
            need(p.get('slot') and str(p.get('caption','')).strip(),tag+'picture slot/caption')
            vis=[field_text(e) for e in s['fields']]
            need(p['caption'] in vis,tag+'picture caption must be visible')
            if p.get('start_page') is not None:
                need('start' in c,tag+'start picture requires start deck')
                need(str(p.get('shape_id','')).strip(),tag+'start picture shape_id')
            else:
                i=p.get('ref');need(type(i)==int and 0<=i<len(s['sources']),tag+'picture reference')
                ref=s['sources'][i]
                need(ref['locator'] in p['caption'] and p['caption'] in [field_text(e) for e in s['fields'] if i in e['refs']],tag+'visible cited caption required')
        for k in ('explain','boundary','transition'):
            for num in numbers(s[k]):
                need(any(num in numbers(v['quote']) for v in s['sources']),tag+'unsupported note number '+num)
def picture_bytes(base,c,s,p):
    if p.get('start_page') is not None:
        src=Presentation(base/c['start'])
        z=slot(src.slides[int(p['start_page'])-1],'id:'+str(p['shape_id']))
        need(hasattr(z,'image'),'start picture shape has no image')
        return z.image.blob
    import pymupdf
    ref=s['sources'][p['ref']]
    with pymupdf.open(base/c['docs'][ref['doc']]) as f:
        page=f[ref['page']-1];rect=pymupdf.Rect(p['rect'])
        need(not rect.is_empty and page.rect.contains(rect) and not page.rotation,'crop outside page or rotated source')
        return page.get_pixmap(clip=rect,dpi=200,alpha=False).tobytes('png')
def geometry(z):
    b=[z.left,z.top,z.width,z.height]
    need(None not in b and min(b[2:])>0,'unresolved slot geometry')
    return b
def graphic(slide,slotname,blob):
    z=managed(slide,slotname)
    need(z.is_placeholder and z.placeholder_format.type==PH.PICTURE,'picture placeholder required')
    x,y,w,h=geometry(z)
    from PIL import Image
    a,d=Image.open(BytesIO(blob)).size
    scale=min(w/a,h/d)
    pic=z.insert_picture(BytesIO(blob))
    pic.crop_left=pic.crop_right=pic.crop_top=pic.crop_bottom=0
    pic.width,pic.height=int(a*scale),int(d*scale)
    pic.left=x+(w-pic.width)//2;pic.top=y+(h-pic.height)//2
    return pic
def graphic_free(slide,slotname,blob,box_pt):
    need(slotname.startswith('picbox:'),'free picture slot name')
    x,y,w,h=[float(v)*12700 for v in box_pt]
    from PIL import Image
    a,d=Image.open(BytesIO(blob)).size
    need(min(a,d)>0,'empty picture')
    scale=min(w/a,h/d)
    pic=slide.shapes.add_picture(BytesIO(blob),int(x+(w-a*scale)//2),int(y+(h-d*scale)//2),int(a*scale),int(d*scale))
    pic.name=slotname
    pic.crop_left=pic.crop_right=pic.crop_top=pic.crop_bottom=0
    return pic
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
            deck.part.drop_rel(sid.rId);ids.remove(sid)
    need(len(deck.slides)==(len(c['slides']) if edit_mode else 0),'base must be a matched starting deck or empty template')
    for n,s in enumerate(c['slides']):
        master,layout=s['layout']
        need(min(master,layout)>=0,'layout index')
        l=deck.slide_masters[master].slide_layouts[layout]
        slide=deck.slides[n] if edit_mode else deck.slides.add_slide(l)
        need(slide.slide_layout.part is l.part,'layout mismatch')
        for e in s['fields']:
            if e['slot'].startswith('box:'):
                name=e['slot'][4:];spec=s['boxes'][name]
                need(not any(z.name=='box:'+name for z in slide.shapes),'duplicate free box '+name)
                x,y,w,h=[float(v)*12700 for v in spec['box_pt']]
                z=slide.shapes.add_textbox(int(x),int(y),int(w),int(h))
                z.name='box:'+name
                if z.has_text_frame:z.text_frame.word_wrap=True
            else:z=managed(slide,e['slot'])
            if z.is_placeholder:need(z.placeholder_format.type not in (PH.FOOTER,PH.DATE,PH.SLIDE_NUMBER),'protected placeholder')
            if 'pt' in e:need(e['pt']>=c['min_pt'],'small font')
            edit(frame(z,e),e,edit_mode)
        for pic in slide_pictures(s):
            if pic['slot'].startswith('picbox:'):
                name=pic['slot'][7:];spec=s['boxes'][name]
                need(not any(z.name==pic['slot'] for z in slide.shapes),'duplicate free picture '+name)
                graphic_free(slide,pic['slot'],picture_bytes(base,c,s,pic),spec['box_pt'])
            else:graphic(slide,pic['slot'],picture_bytes(base,c,s,pic))
        for key,val in c.get('footer',{}).items():
            need(key in ('FOOTER','SLIDE_NUMBER'),'bad footer key '+str(key))
            if n+1 in c.get('skip_footer',[]):continue
            typ=getattr(PH,key)
            ph=[a for a in l.placeholders if a.placeholder_format.type==typ]
            existing=[a for a in slide.placeholders if a.placeholder_format.type==typ]
            if edit_mode and existing:
                footer=existing[0]
            else:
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
        changed=set();boxes={};record=[];pics=[]
        for e in s['fields']:
            z=managed(slide,e['slot']);tf=frame(z,e)
            want=field_text(e)
            need(tf.text==want,'edited text differs '+str(i)+' '+e['slot'])
            key=(z.shape_id,tuple(e.get('cell',[])));need(key not in changed,'duplicate field')
            changed.add(key);boxes[z.shape_id]=geometry(z)
            if e['slot'].startswith('box:'):
                spec=s['boxes'][e['slot'][4:]];wantbox=[int(round(float(v)*12700)) for v in spec['box_pt']]
                need(all(abs(a-b)<=12700 for a,b in zip(boxes[z.shape_id],wantbox)),'free box moved '+e['slot'])
            r=dict(e,shape_id=z.shape_id,actual=tf.text)
            r['text']=tf.text
            record.append(r)
        for pic in slide_pictures(s):
            z=managed(slide,pic['slot'])
            need(hasattr(z,'image') and z.image.blob==picture_bytes(base,c,s,pic),'wrong figure '+pic['slot'])
            boxes[z.shape_id]=geometry(z)
            if pic['slot'].startswith('picbox:'):
                need(not z.is_placeholder,'free picture must not bind a placeholder')
                spec=s['boxes'][pic['slot'][7:]];wantbox=[int(round(float(v)*12700)) for v in spec['box_pt']]
                x,y,w,h=boxes[z.shape_id];u,v,a,b=wantbox
                from PIL import Image
                iw,ih=Image.open(BytesIO(z.image.blob)).size
                need(abs(iw*h-ih*w)<=2*max(iw,ih)+2,'free picture distorted '+pic['slot'])
                need(min(x-u,y-v,u+a-x-w,v+b-y-h)>=-12700,'free picture outside its box '+pic['slot'])
            pics.append(dict(pic,shape_id=z.shape_id))
        if c['mode']=='edit':
            footer_ids=set()
            if i not in c.get('skip_footer',[]) and c.get('footer'):
                footer_ids={a.shape_id for a in orig.slides[i-1].shapes
                            if a.is_placeholder and a.placeholder_format.type in (PH.FOOTER,PH.DATE,PH.SLIDE_NUMBER)}
            for a in orig.slides[i-1].shapes:
                z=slot(slide,'id:'+str(a.shape_id))
                if a.shape_id not in boxes and a.shape_id not in footer_ids:need(a._element.xml==z._element.xml,'untouched object changed')
                elif a.shape_id in boxes and a.has_text_frame:need(geometry(a)==geometry(z),'text box moved')
        for k,(x,y,w,h) in boxes.items():
            need(0<=x<=d.slide_width-w and 0<=y<=d.slide_height-h,'out of slide '+str(i))
            for j,(u,v,a,b) in boxes.items():
                if k<j:need(min(x+w,u+a)<=max(x,u) or min(y+h,v+b)<=max(y,v),'overlapping managed slots '+str(i))
        mapping.append(dict(slide=i,claim=s['claim'],sources=s['sources'],fields=record,notes=notes(s),
                            seconds=s['seconds'],layout=s['layout'],boxes_emu=boxes,picture=pics[0] if pics else None,
                            pictures=pics,fallback_reason=s.get('fallback_reason','')))
    result=dict(case_id=c['case_id'],audience=c['audience'],source_hashes={k:hashfile(base/v) for k,v in c['docs'].items()},
        base_sha256=hashfile(src),plan_sha256=hashfile(p),deck_sha256=hashfile(file),version=pptx.__version__,
        added_themes=sorted(after.keys()-before.keys()),slides=mapping,status='structure_checked_render_and_review_pending')
    if replay:need(json.loads(json.dumps(result))==load(out/'evidence.json'),'artifact or provenance changed')
    else:save(out/'evidence.json',result)
    print('DECK VERIFIED',len(mapping),'pages',sum(x['seconds'] for x in mapping),'seconds')
CAPRE=re.compile(r'^\s*((?:Fig(?:ure)?\.?|图)\s*\d+[A-Za-z]?(?:\s*\([A-Za-z0-9]+\))?)',re.I)
def figmap(pdf,out,preview=None):
    """Propose figure-caption crops in a PDF (PDF pt, top-left origin). Candidates only: open previews first."""
    pdf=Path(pdf);out=Path(out)
    need(pdf.suffix.lower()=='.pdf','figmap needs a PDF: '+str(pdf))
    import pymupdf
    with pymupdf.open(pdf) as doc:
        need(not doc.needs_pass,'encrypted PDF: readable authorized source needed')
        npages=len(doc);rows=[]
        for pi,page in enumerate(doc,1):
            blocks=page.get_text('dict').get('blocks',[])
            tblocks=[b for b in blocks if b.get('type')==0]
            iblocks=[b for b in blocks if b.get('type')==1]
            pw,ph=page.rect.width,page.rect.height;n=0
            for b in tblocks:
                lines=[]
                for ln in b.get('lines',[]):
                    t=' '.join(sp.get('text','') for sp in ln.get('spans',[])).strip()
                    if t:lines.append(t)
                if not lines:continue
                m=CAPRE.match(lines[0])
                if not m:continue
                caption=' '.join(lines).strip();label=re.sub(r'\s+',' ',m.group(1)).strip()
                cr=pymupdf.Rect(b['bbox']);irs=[pymupdf.Rect(x['bbox']) for x in iblocks]
                above=[r for r in irs if r.y1<=cr.y0+4 and cr.y0-r.y1<280 and r.x1>cr.x0-80 and r.x0<cr.x1+80]
                below=[r for r in irs if r.y0>=cr.y1-4 and r.y0-cr.y1<140 and r.x1>cr.x0-80 and r.x0<cr.x1+80]
                method='raster_image_above';conf='high';chosen=[]
                if above:
                    near=min(r.y1 for r in above);chosen=[r for r in above if near-r.y1<=60]
                elif below:
                    near=min(r.y0 for r in below);chosen=[r for r in below if r.y0-near<=60]
                    method='raster_image_below'
                if chosen:
                    rect=pymupdf.Rect(chosen[0])
                    for r in chosen[1:]:rect|=r
                    rect=pymupdf.Rect(rect.x0-2,rect.y0-2,rect.x1+2,rect.y1+2)&page.rect
                else:
                    prev=[pymupdf.Rect(x['bbox']) for x in tblocks if x is not b and x['bbox'][3]<=cr.y0+1]
                    top=max([r.y1 for r in prev if r.y1<cr.y0-20] or [max(36,cr.y0-320)])
                    region=pymupdf.Rect(36,max(36,top),pw-36,cr.y0-4)
                    if region.y1-region.y0<60:region.y0=max(36,region.y1-220)
                    draws=[]
                    try:
                        for dr in page.get_drawings():
                            r=pymupdf.Rect(dr.get('rect',region))
                            if r.intersects(region) and r.width>2 and r.height>2:draws.append(r)
                    except Exception:draws=[]
                    if draws:
                        u=pymupdf.Rect(draws[0])
                        for r in draws[1:]:u|=r
                        u=pymupdf.Rect(u.x0-4,u.y0-4,u.x1+4,u.y1+4)&region&page.rect
                        if u.width>60 and u.height>40:rect=u;method='vector_drawings_above';conf='medium'
                        else:rect=region;method='text_region_candidate';conf='low'
                    else:rect=region;method='text_region_candidate';conf='low'
                n+=1
                row=dict(label=label,page=pi,caption=caption,rect=[round(float(v),2) for v in (rect.x0,rect.y0,rect.x1,rect.y1)],
                    method=method,confidence=conf,preview=None,
                    note='candidate only: inspect full page and preview before use; rect is PDF pt from top-left')
                if preview:
                    pd=Path(preview);pd.mkdir(parents=True,exist_ok=True)
                    fn='fig-p%d-%d.png'%(pi,n)
                    page.get_pixmap(clip=rect,dpi=110,alpha=False).save(pd/fn);row['preview']=fn
                rows.append(row)
    save(out,dict(pdf=pdf.name,pdf_sha256=hashfile(pdf),pages=npages,figure_count=len(rows),figures=rows,
                  status='candidates_require_visual_confirmation'))
    print('FIGMAP',len(rows),'candidates')
    return rows
def export(p,out,dest,result=None,case=None):
    """Copy verified artifacts to dest, write slides.json + notes.md, optionally fill standard result keys."""
    verify(p,out)
    c=load(p);meta=load(out/'evidence.json');dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    for name in ('talk.pptx','evidence.json','inheritance.json'):
        if (out/name).exists():shutil.copy2(out/name,dest/name)
    slides=[];md=['# Speaker notes','']
    for i,(s,e) in enumerate(zip(c['slides'],meta['slides']),1):
        role=s.get('role') or ('cover' if i==1 else 'content')
        rec=dict(page=i,role=role,layout=s['layout'],claim=s['claim'],seconds=s['seconds'],
                 fields=[dict(slot=f['slot'],text=f.get('actual',f.get('text','')),refs=f['refs'],locks=f.get('locks',[])) for f in e['fields']],
                 sources=s['sources'],pictures=[dict(slot=x['slot'],caption=x.get('caption','')) for x in e.get('pictures',[])],
                 speaker_notes=dict(explain=s['explain'],boundary=s['boundary'],transition=s['transition']),
                 evidence_locators=[dict(doc=v['doc'],page=v['page'],locator=v['locator'],quote=v['quote']) for v in s['sources']])
        slides.append(rec)
        md+=['## Slide %d — %s'%(i,s['claim']),'',
             '- Layout: master %d / layout %d; %d s'%(s['layout'][0],s['layout'][1],s['seconds']),
             '- Explain: '+s['explain'],'- Boundary: '+s['boundary'],'- Transition: '+s['transition'],'- Sources: '+'; '.join(
                 '%s p.%s %s [%s]'%(v['doc'],v['page'],v['locator'],v['kind']) for v in s['sources']),'']
    save(dest/'slides.json',slides)
    (dest/'notes.md').write_text('\n'.join(md),encoding='utf8')
    if result:
        result=Path(result)
        base={}
        if case:
            from contract import scaffold as cscaffold
            cscaffold(Path(case),result);base=load(result)
        standard=dict(case_id=c['case_id'],deck='talk.pptx',pptx='talk.pptx',presentation='talk.pptx',
            slides='slides.json',notes='notes.md',speaker_notes='notes.md',evidence='evidence.json',inheritance='inheritance.json',
            previews='',pdf='',status='structurally_verified_render_and_review_pending',
            summary='%d slides, %d s, audience: %s. Structure verified; complete PDF/PNG preview and visual review before claiming final.'%(len(slides),sum(x['seconds'] for x in slides),c['audience']),
            limitations='Only structural/evidence checks passed at export; rendered PDF/PNG and visual/scientific review must be recorded separately.')
        for k in list(base):
            if k=='case_id':continue
            if k in standard:
                v=standard[k]
                if isinstance(base[k],list) and k=='slides':v=slides
                base[k]=v
            elif k in ('slide_manifest','page_evidence','slide_evidence') and isinstance(base[k],list):base[k]=slides
            elif k in ('output_files','artifacts') and isinstance(base[k],list):base[k]=['talk.pptx','slides.json','notes.md','evidence.json']
        if 'case_id' not in base:base['case_id']=c['case_id']
        save(result,base)
    print('EXPORT OK',len(slides),'slides ->',dest)
if __name__=='__main__':
    a=sys.argv[1:]
    if not a:raise ValueError('inspect | index | figmap | build | verify | export')
    cmd=a[0]
    if cmd=='inspect':save(Path(a[2]),inspect(Path(a[1])))
    elif cmd=='index':save(Path(a[2]),[dict(page=i,text=t) for i,t in enumerate(texts(Path(a[1])),1)])
    elif cmd=='figmap':
        if len(a)<3:raise ValueError('figmap PDF out.json [preview_dir]')
        figmap(Path(a[1]),Path(a[2]),Path(a[3]) if len(a)>3 else None)
    elif cmd=='build':build(Path(a[1]),Path(a[2]))
    elif cmd=='verify':verify(Path(a[1]),Path(a[2]))
    elif cmd=='export':
        if len(a)<4:raise ValueError('export plan.json out_dir dest_dir [result.json] [case.json]')
        export(Path(a[1]),Path(a[2]),Path(a[3]),Path(a[4]) if len(a)>4 else None,Path(a[5]) if len(a)>5 else None)
    else:raise ValueError('inspect | index | figmap | build | verify | export')
