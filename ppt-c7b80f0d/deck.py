"""Evidence-bound template writer. All indices except page, slide and cell coordinates are zero-based."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
import argparse,json,re,sys,zipfile,unicodedata
import pptx
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.util import Pt

P=Path

# --- structured failure: every entry point reports kind + hint instead of a bare traceback ---
FAILURE_MAP=[("slide count","page_limit_exceeded"),("page budget","page_limit_exceeded"),("time budget","page_limit_exceeded"),
 ("page count","page_limit_exceeded"),("missing slides","page_limit_exceeded"),
 ("export slide count mismatch","page_limit_exceeded"),("delete page out of range","page_limit_exceeded"),
 ("slide out of range","page_limit_exceeded"),("nothing left","page_limit_exceeded"),
 ("missing or ambiguous slot","template_slot_missing"),("not a text slot","template_slot_missing"),
 ("notes placeholder unavailable","template_slot_missing"),("picture placeholder required","template_slot_missing"),
 ("unresolved slot geometry","template_slot_missing"),("template has no layouts","template_slot_missing"),
 ("no usable layout","template_slot_missing"),("layout index out of range","template_slot_missing"),
 ("layout mismatch","template_slot_missing"),("unexpected master/layout","template_slot_missing"),
 ("missing or duplicate target","template_slot_missing"),("ambiguous shape","template_slot_missing"),
 ("small font","font_missing"),("missing or outlined text","font_missing"),
 ("encrypted PDF","pdf_encrypted"),
 ("chart index out of range","figure_data_unavailable"),("series index out of range","figure_data_unavailable"),
 ("empty chart plan","figure_data_unavailable"),("length mismatch between expect","figure_data_unavailable"),
 ("image part shared","figure_data_unavailable"),("expect_sha256 does not match","figure_data_unavailable"),
 ("image file not found","source_missing"),("page doc not in docs mapping","source_missing"),
 ("source mismatch","source_missing"),("source page","source_missing"),
 ("no usable sentences","source_missing"),("no numeric or figure sentences","source_missing"),
 ("figmap needs a PDF","source_missing"),("picture reference","source_missing"),
 ("stale version","stale_base"),("base changed","stale_base"),("parent damaged","stale_base"),
 ("request changed","stale_base"),("old text changed","stale_base"),("before text mismatch","stale_base"),
 ("Office renderer absent","export_failed"),("wrong PDF length","export_failed"),
 ("preview aspect ratio","export_failed"),("preview size changed","export_failed"),
 ("new report path required","export_failed"),("choose new version directory","export_failed"),
 ("corrupt","corrupt_file"),("unreadable deck","corrupt_file"),("signed package","corrupt_file"),
 ("duplicate package member","corrupt_file"),("ZIP64","corrupt_file")]
FAILURE_HINT={
 "page_limit_exceeded":"页数或时长超出模板/工单预算：先合并或删页，再重排 seconds，不要硬塞",
 "template_slot_missing":"模板没有可用槽位或目标不存在：先 inspect 看 layouts/占位符，改用存在的槽位或换母版",
 "font_missing":"字体缺失或字号过小导致文字不可读：换可用字体或加大字号后重渲染，别把转曲文字当成功",
 "pdf_encrypted":"PDF 加密：请对方提供可读取的授权副本，不要猜测内容",
 "figure_data_unavailable":"图是位图或图表对象不可取数：改用原文表格数值并注明来源，不要从像素猜数",
 "source_missing":"论文缺图/来源文件缺失或引文对不上：补齐来源或删掉该论断，不要编造证据",
 "stale_base":"起始稿或请求已过期：重新 scan 取最新 sha256 与 run 文本，再重发这一轮",
 "export_failed":"导出失败：换一个全新输出目录或提供真实 PDF，检查渲染器是否可用",
 "corrupt_file":"文件损坏或受保护：核对来源与格式，重新导出后再跑",
 "input_missing":"输入路径不存在：核对文件名与相对路径，不要当空输入继续",
 "permission_denied":"没有读写权限：换可读副本或申请权限",
 "rule_mismatch":"计划与模板/证据对不上：按 error 指出的字段改计划，不要重试同一条命令",
 "runtime_error":"未预期错误：保留 failure.json 与工作目录，向用户报告失败"}
def failure_kind(exc):
    if isinstance(exc,(FileNotFoundError,IsADirectoryError)):return "input_missing"
    if isinstance(exc,PermissionError):return "permission_denied"
    if isinstance(exc,FileExistsError):return "export_failed"
    if isinstance(exc,zipfile.BadZipFile):return "corrupt_file"
    msg=str(exc)
    for token,kind in FAILURE_MAP:
        if token in msg:return kind
    if isinstance(exc,(ValueError,KeyError,IndexError,TypeError)):return "rule_mismatch"
    return "runtime_error"
def guard(cmd,fn,*args):
    """Run one command; on failure write failure.json + FAILED.txt in the working directory and exit 3."""
    try:
        fn(*args);return 0
    except Exception as exc:
        kind=failure_kind(exc)
        info=dict(status="failed",command=cmd,kind=kind,hint=FAILURE_HINT[kind],
                  error=type(exc).__name__+": "+str(exc)[:400],cwd=str(Path.cwd()))
        payload=json.dumps(info,ensure_ascii=False,indent=1)+"\n"
        for name in ("failure.json","FAILED.txt"):
            try:(Path.cwd()/name).write_text(payload,encoding="utf8")
            except OSError:pass
        print("FAILED",kind,info["error"][:400],file=sys.stderr)
        print("FAILED",kind,"see",Path.cwd()/"failure.json")
        return 3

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
def flat(t):return ' '.join(unicodedata.normalize('NFKC',t).split())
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
    return re.findall(r'[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?[%‰]?',unicodedata.normalize('NFKC',t))
def literal(a,t):
    return re.search(r'(?<![A-Za-z0-9+−-])(?<!\d[.,])'+re.escape(flat(a))+r'(?![A-Za-z0-9%‰²³]|[.,]\d)',flat(t)) is not None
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
            need(flat(v['locator']) and literal(v['locator'],page),tag+'locator absent on cited page')
            need(v['kind'] in ['context','method','schematic','measured','simulation','prior','limitation','interpretation','theory','metadata'],tag+'classify evidence')
        for e in s['fields']:
            need(e['refs'] and all(type(i)==int and 0<=i<len(s['sources']) for i in e['refs']),tag+'field references')
            refs=[s['sources'][i] for i in e['refs']]
            for x in science(e['text']):
                need(any(literal(x,v['quote']) or flat(x)==flat(v['locator']) for v in refs),tag+'check unit or figure '+x)
            if e.get('result'):need(any(v['kind'] in ('measured','simulation','theory') for v in refs),tag+'unsupported result')
            for a in e.get('locks',[]):
                need(a.strip() and literal(a,e['text']) and any(literal(a,v['quote']) or flat(a)==flat(v['locator']) for v in refs),tag+'unsupported literal '+a)
            for num in numbers(e['text']):
                need(any(num in numbers(t) for t in e.get('locks',[])),tag+'unlocked number '+num)
        for k in ('explain','boundary','transition'):
            for x in science(s[k]):
                need(any(literal(x,v['quote']) or flat(x)==flat(v['locator']) for v in s['sources']),tag+'note unit or figure '+x)
            for num in numbers(s[k]):
                need(any(num in numbers(v['quote']) for v in s['sources']),tag+'unsupported note number '+num)
def crop(base,c,s):
    import pymupdf
    pic=s['picture'];i=pic['ref']
    need(0<=i<len(s['sources']),'picture reference')
    ref=s['sources'][i]
    need(literal(ref['locator'],pic['caption']) and pic['caption'] in [e['text'] for e in s['fields'] if i in e['refs']],'visible cited caption required')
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
    if not edit_mode and c.get('sample_template_sha256'):
        need(c['mode']=='create' and hashfile(source)==c['sample_template_sha256'],'sample template mismatch')
        need(c['discard_samples']==len(deck.slides) and not deck._element.xpath('.//p:custShowLst | .//p:extLst'),'check samples, sections and custom shows')
        ids=deck.slides._sldIdLst
        for item in list(ids):
            deck.part.drop_rel(item.rId)
            ids.remove(item)
    need(c['mode'] in ('edit','create'),'mode')
    need(len(deck.slides)==(len(c['slides']) if edit_mode else 0),'base must be a matched starting deck or empty template')
    for n,s in enumerate(c['slides']):
        master,layout=s['layout']
        need(0<=master<len(deck.slide_masters) and 0<=layout<len(deck.slide_masters[master].slide_layouts),'layout index out of range')
        l=deck.slide_masters[master].slide_layouts[layout]
        slide=deck.slides[n] if edit_mode else deck.slides.add_slide(l)
        need(slide.slide_layout.part is l.part,'layout mismatch')
        for e in s['fields']:
            z=slot(slide,e['slot'])
            if z.is_placeholder:need(z.placeholder_format.type not in (PH.FOOTER,PH.DATE,PH.SLIDE_NUMBER),'protected placeholder')
            if 'pt' in e:need(e['pt']>=c['min_pt'],'small font')
            edit(frame(z,e),e,edit_mode)
        if 'picture' in s:graphic(slide,s['picture']['slot'],crop(base,c,s))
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
FIGREF=re.compile(r'(?:Fig(?:ure)?\.?|Table|Eq\.?|图|表|公式)\s*\d+[a-zA-Z]?')
def sentences(t):
    out=[]
    for part in re.split(r'(?<=[。！？；;])|\n+',t):
        for seg in re.split(r'(?<=[.!?])(?<![Ff]ig\.|etc\.)(?<!Eq\.|vs\.|cf\.|No\.|no\.|al\.)(?=\s+(?:[A-Z0-9(（"“])|$)',part):
            s=' '.join(seg.split())
            if len(s)>=12:out.append(s)
    return out
def pick_layout(insp,first):
    need(insp.get('layouts'),'template has no layouts')
    lst=insp['layouts']
    has=lambda e,i:any(s.get('ph')==i for s in e.get('slots',[]))
    if first:
        t=[e for e in lst if 'title' in str(e.get('name','')).lower() and has(e,0)]
        if t:return t[0]
    b=[e for e in lst if 'content' in str(e.get('name','')).lower() and has(e,1)]
    if not b:b=[e for e in lst if 'title' in str(e.get('name','')).lower() and has(e,1)]
    if b:return b[0]
    good=[e for e in lst if has(e,0)]
    need(good or lst,'no usable layout')
    return (good or lst)[0]
def field_slot(e):
    for i in (0,1):
        if any(s.get('ph')==i for s in e.get('slots',[])):return 'ph:'+str(i)
    for s in e.get('slots',[]):
        if s.get('id') and s.get('kind') and 'TEXT' in str(s['kind']).upper():return 'id:'+str(s['id'])
    return None
def scaffold(p,q,r):
    c=load(q);pages=load(p)
    need(c['case_id'] and c['audience'].strip(),'case/audience')
    multi=bool(c.get('docs'))
    need((c.get('doc','').strip() and c.get('doc_file','').strip()) or multi,'doc/doc_file or docs mapping')
    need(all(type(x['page'])==int and type(x['text'])==str for x in pages),'pages.json shape')
    docs_map=dict(c['docs']) if multi else {c['doc']:c['doc_file']}
    for pg in pages:
        if 'doc' in pg:need(pg['doc'] in docs_map,'page doc not in docs mapping: '+str(pg['doc']))
    cands=[]
    for pg in pages:
        doc=pg.get('doc') or c.get('doc')
        for s in sentences(pg['text']):
            score=3*len(numbers(s))+3*len(FIGREF.findall(s))
            if score>0:cands.append(dict(doc=doc,page=pg['page'],sentence=s,score=score))
    fallback=False
    if not cands:
        fallback=True
        for pg in pages:
            doc=pg.get('doc') or c.get('doc')
            for s in sentences(pg['text']):
                cands.append(dict(doc=doc,page=pg['page'],sentence=s,score=len(s)))
        need(cands,'no usable sentences found')
        # qualitative paper: rank by sentence length instead of numeric density
    best={}
    for x in cands:
        if (x['doc'],x['page']) not in best or x['score']>best[(x['doc'],x['page'])]['score']:best[(x['doc'],x['page'])]=x
    chosen=sorted(sorted(best.values(),key=lambda x:(x['doc'],x['page']))[:c['limit']],key=lambda x:(x['doc'],x['page']))
    base=c['seconds']//len(chosen);rem=c['seconds']-base*len(chosen)
    insp=load(Path(q).parent/c['layouts']) if c.get('layouts') else None
    slides=[];layout_basis=[]
    for i,x in enumerate(chosen):
        if insp:
            e=pick_layout(insp,i==0);sn=field_slot(e)
            need(sn,'layout '+str(e.get('name'))+' has no editable slot')
            layout=[e['master'],e['layout']];layout_basis.append(str(e.get('name'))+' '+sn)
        else:
            layout=[0,1];sn='ph:0';layout_basis.append('default [0,1]; confirm against template')
        nums=numbers(x['sentence']);refs=FIGREF.findall(x['sentence'])
        loc=refs[0] if refs else ' '.join(x['sentence'].split()[:6])
        slides.append(dict(layout=layout,seconds=base+(1 if i<rem else 0),claim=x['sentence'],
            sources=[dict(doc=x['doc'],page=x['page'],locator=loc,quote=x['sentence'],
                kind='measured' if nums else 'context')],
            fields=[dict(slot=sn,text=x['sentence'],refs=[0],
                locks=sorted(set(nums+refs)),result=bool(nums),pt=c.get('min_pt',18))],
            explain='Locate %s and walk through the evidence.'%(loc,),
            boundary='State the limiting condition this evidence does NOT establish.',
            transition='State the next question this page raises.'))
    plan=dict(case_id=c['case_id'],audience=c['audience'],mode=c.get('mode','create'),base=c['base'],
        docs=docs_map,limit=c['limit'],seconds=c['seconds'],min_pt=c.get('min_pt',18),slides=slides,
        _scaffold=dict(pages=len(pages),docs=sorted(docs_map),candidates=len(cands),kept=len(chosen),
            layout_basis=layout_basis,qualitative_fallback=fallback,
            note='draft: fix kind/result/notes/layout/slots/locators against the inspected template before build'))
    if c.get('exact'):plan['exact']=c['exact']
    save(r,plan)
    print('SCAFFOLD',len(chosen),'slides from',len(cands),'candidates')
def mergeindex(paths,out):
    need(len(paths)>=2,'mergeindex needs two or more pages.json files')
    merged=[];seen=set()
    for spec in paths:
        name=None
        if isinstance(spec,str) and '=' in spec:
            name,fp=spec.split('=',1);spec=Path(fp)
        else:
            spec=Path(spec)
        name=name or spec.stem
        need(name and name not in seen,'duplicate doc name '+str(name));seen.add(name)
        pages=load(spec)
        need(all(type(x['page'])==int and type(x['text'])==str for x in pages),'pages.json shape '+str(spec))
        merged+=sorted([dict(doc=name,page=x['page'],text=x['text']) for x in pages],key=lambda x:x['page'])
    save(out,merged)
    print('MERGED',len(seen),'docs,',len(merged),'pages')
def shape(x):
    if isinstance(x,dict):return {k:shape(v) for k,v in x.items()}
    if isinstance(x,list):return [shape(i) for i in x[:1]]
    return None
def fits(a,b):
    if isinstance(b,dict) and isinstance(a,dict):
        return a.keys()==b.keys() and all(fits(a[k],b[k]) for k in b)
    if isinstance(b,list) and isinstance(a,list):
        if not b:return True
        return all(any(fits(i,j) for j in b) for i in a)
    return True
CAPLABEL=re.compile(r'^(Fig(?:ure)?\.?|Table|Tab\.?|图|表)\s*([0-9]+[a-zA-Z]?)\s*([\.:：|\-—]?)\s*(.*)$')
CAPVERB={'shows','show','is','are','illustrates','illustrate','presents','present','summarizes',
         'summarize','depicts','reports','gives','compares','display','显示','展示','给出','说明','表明','汇总','列出'}

def caplabel(kind,num):
    k=kind.lower()
    if k.startswith('fig'):return 'Fig. '+num
    if k.startswith('tab'):return 'Table '+num
    return kind+' '+num

def figmap(pdf,out):
    """Locate figure/table caption lines in a PDF: label, physical page, caption text and bbox."""
    import pymupdf
    pdf,out=Path(pdf),Path(out)
    need(pdf.suffix.lower()=='.pdf','figmap needs a PDF')
    with pymupdf.open(pdf) as doc:
        need(not doc.needs_pass,'encrypted PDF: authorized readable source needed')
        items=[];skipped=[]
        for pno,page in enumerate(doc,1):
            for b in page.get_text('dict')['blocks']:
                if b.get('type')!=0:continue
                for l in b['lines']:
                    t=' '.join(sp['text'].strip() for sp in l['spans'] if sp['text'].strip()).strip()
                    m=CAPLABEL.match(t)
                    if not m:continue
                    rest=m.group(4).strip();sep=m.group(3)
                    if rest and rest.split(None,1)[0].strip('.,;:').lower() in CAPVERB:
                        skipped.append(dict(page=pno,line=t[:120],why='looks like an in-text mention'))
                        continue
                    if not rest and not sep:
                        continue
                    label=caplabel(m.group(1),m.group(2))
                    bb=[round(float(x),2) for x in l['bbox']]
                    items.append(dict(label=label,page=pno,caption=t,bbox=bb,has_separator=bool(sep)))
        seen=set();uniq=[]
        for it in items:
            if (it['label'],it['page']) in seen:continue
            seen.add((it['label'],it['page']));uniq.append(it)
        res=dict(file=pdf.name,pages=len(doc),items=uniq,skipped_mentions=skipped,
                 counts=dict(figures=sum(1 for x in uniq if x['label'].startswith('Fig.')),
                             tables=sum(1 for x in uniq if x['label'].startswith('Table')),
                             other=sum(1 for x in uniq if not x['label'].startswith(('Fig.','Table')))))
    save(out,res)
    print('FIGMAP',len(uniq),'captions;',len(skipped),'mentions skipped')

def export(p,out,delivery,rj=None,contract=None):
    verify(p,out)
    meta=load(out/'evidence.json');plan=load(p)
    delivery.mkdir(parents=True,exist_ok=False)
    slides=[];notes=[]
    for i,sl in enumerate(meta['slides'],1):
        s=plan['slides'][i-1]
        slides.append(dict(page=i,claim=sl['claim'],seconds=sl['seconds'],
            sources=[dict(doc=v['doc'],page=v['page'],locator=v['locator'],kind=v['kind'],quote=v['quote']) for v in sl['sources']],
            visible=[f['actual'] for f in sl['fields']],boundary=s['boundary'],picture=sl.get('picture')))
        notes.append(f"## {i} · {sl['claim']} ({sl['seconds']} s)\n\n{sl['notes']}")
    total=sum(x['seconds'] for x in slides);clock=0;per=[]
    for i,x in enumerate(slides,1):
        clock+=x['seconds'];per.append(dict(page=i,seconds=x['seconds'],end_seconds=clock))
    budget=plan.get('seconds')
    save(delivery/'slides.json',dict(case_id=meta['case_id'],audience=meta['audience'],
        deck_sha256=meta['deck_sha256'],plan_sha256=meta['plan_sha256'],slides=slides,status='exported_for_delivery',
        timing=dict(total_seconds=total,budget_seconds=budget,within_budget=(budget is None or total<=budget),per_slide=per)))
    print('TIMING',total,'s of',budget,'s budget;',len(per),'slides')
    (delivery/'notes.md').write_text('\n\n'.join(notes),encoding='utf8')
    if rj:
        r=load(Path(rj));need(r.get('case_id')==meta['case_id'],'result.json case_id mismatch')
        if contract:
            c=load(Path(contract))
            need(fits(r,c),'result.json does not fit contract schema')
        print('EXPORT OK',len(slides),'slides; result.json contract checked')
    else:
        print('EXPORT OK',len(slides),'slides (result.json not checked)')
def restructure(ops,src,dest):
    """Delete or move whole slides on a copy (v4.10): remaining slide payloads, notes and masters stay byte-identical."""
    import tempfile,shutil,datetime,platform
    from lxml import etree as ET
    ops=P(ops);o=load(ops)
    need(o.get('case_id') and o.get('round') and str(o.get('audience','')).strip() and o.get('ops'),'empty structure plan')
    src=P(src);need(o['base_sha256']==hashfile(src),'stale version')
    a=Presentation(src);n=len(a.slides);need(n==o['before_pages'],'page count changed before op')
    need(not a._element.xpath('.//p:custShowLst | .//p:sectionLst'),'custom shows or sections unsupported')
    size=(a.slide_width,a.slide_height);order=list(range(1,n+1))
    for op in o['ops']:
        if op['op']=='delete':
            need(type(op.get('page'))==int and 1<=op['page']<=len(order),'delete page out of range');order.pop(op['page']-1)
        elif op['op']=='move':
            need(all(type(op.get(k))==int for k in ('from','to')) and 1<=op['from']<=len(order) and 1<=op['to']<=len(order),'move page out of range')
            order.insert(op['to']-1,order.pop(op['from']-1))
        else:need(False,'unknown op '+str(op.get('op')))
    need(order==o['expect'],'expect does not match ops');need(len(order)>=1,'nothing left')
    canon=lambda b:ET.tostring(ET.fromstring(b),method='c14n')
    before=[s.part.blob for s in a.slides];keep=[before[i-1] for i in order]
    ids=list(a.slides._sldIdLst)
    for i in range(1,n+1):
        if i not in order:a.part.drop_rel(ids[i-1].rId)
    lst=a.slides._sldIdLst
    for e in list(lst):lst.remove(e)
    for i in order:lst.append(ids[i-1])
    dest=P(dest);need(not dest.exists(),'choose new version directory')
    with tempfile.TemporaryDirectory(dir=str(dest.parent)) as tmp:
        root=P(tmp);out=root/'talk.pptx';a.save(out)
        b=Presentation(out)
        need(len(b.slides)==len(order),'page count after op');need((b.slide_width,b.slide_height)==size,'canvas changed')
        need(all(canon(s.part.blob)==canon(keep[i-1]) for i,s in enumerate(b.slides,1)),'slide payload changed')
        need(masters(out)==masters(src),'master/layout/theme changed')
        save(root/'ops.json',dict(case_id=o['case_id'],round=o['round'],audience=o['audience'],base_sha256=hashfile(src),
            out_sha256=hashfile(out),before_pages=n,order=order,old_to_new={old:new for new,old in enumerate(order,1)},
            ops=o['ops'],utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),python=platform.python_version(),pptx=pptx.__version__))
        shutil.copyfile(ops,root/'request.json');root.rename(dest)
    print('STRUCTURE VERIFIED',n,'->',len(order),'slides; order',order)
def _cli():
    args=sys.argv[1:];P=Path
    if not args:raise ValueError('inspect | index | mergeindex | scaffold | build | verify | export | figmap | struct')
    cmd=args[0]
    if cmd=='inspect':save(P(args[2]),inspect(P(args[1])))
    elif cmd=='index':save(P(args[-1]),[dict(page=i,text=t) for i,t in enumerate(texts(P(args[1])),1)])
    elif cmd=='mergeindex':mergeindex(args[1:-1],P(args[-1]))
    elif cmd=='scaffold':scaffold(P(args[1]),P(args[2]),P(args[3]))
    elif cmd=='build':build(P(args[1]),P(args[2]))
    elif cmd=='verify':verify(P(args[1]),P(args[2]))
    elif cmd=='export':export(P(args[1]),P(args[2]),P(args[3]),*[P(x) for x in args[4:6]])
    elif cmd=='figmap':figmap(P(args[1]),P(args[2]))
    elif cmd=='struct':restructure(args[1],args[2],args[3])
    else:raise ValueError('inspect | index | mergeindex | scaffold | build | verify | export | figmap | struct')

if __name__=='__main__':
    sys.exit(guard(sys.argv[1] if len(sys.argv)>1 else 'deck',_cli))
