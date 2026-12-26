"""Evidence-bound template writer. All indices except page, slide and cell coordinates are zero-based."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
import argparse,json,re,sys,zipfile,unicodedata
import pptx
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.util import Pt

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
    return re.findall(r'(?<![A-Za-z0-9])[+−-]?\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?[%‰]?',unicodedata.normalize('NFKC',t))
def literal(a,t):
    return re.search(r'(?<![0-9.,+−-])'+re.escape(flat(a))+r'(?![A-Za-z0-9%‰²³])',flat(t)) is not None
CHART_TYPES=None
def chart_data(c,base):
    """Load an editable native chart's source data from CSV or JSON and return a hash-locked copy."""
    ch=c.get('data')
    need(isinstance(ch,str) and ch.strip(),'chart data file required (CSV or JSON)')
    fp=base/ch
    need(fp.is_file(),'chart data file not found: '+str(ch))
    raw=fp.read_bytes()
    cats=[];ser=[]
    if fp.suffix.lower()=='.json':
        obj=load(fp);cats=obj.get('categories');ser=obj.get('series')
    else:
        import csv,io
        rows=list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
        need(len(rows)>=2 and len(rows[0])>=2,'chart CSV needs header, category column and at least one value column')
        cats=[r[0].strip() for r in rows[1:] if r and r[0].strip()]
        for j,h in enumerate(rows[0][1:],1):
            vals=[]
            for r in rows[1:]:
                if not r or not r[0].strip():continue
                need(j<len(r) and r[j].strip(),'chart CSV row short or blank: '+str(j))
                try:v=float(r[j].strip())
                except ValueError:need(False,'chart CSV non-numeric value')
                vals.append(v)
            ser.append(dict(name=(h or 'Series %d'%j).strip(),values=vals))
    need(isinstance(cats,list) and cats and all(isinstance(x,str) and x.strip() for x in cats),'chart categories must be non-empty strings')
    cats=[x.strip() for x in cats]
    need(isinstance(ser,list) and ser,'chart needs at least one series')
    out=[]
    for j,row in enumerate(ser,1):
        need(isinstance(row,dict) and str(row.get('name','')).strip(),'chart series needs name')
        vals=row.get('values');need(isinstance(vals,list) and len(vals)==len(cats),'chart series length mismatch')
        nums=[]
        for v in vals:
            need(isinstance(v,(int,float)) and not isinstance(v,bool),'chart value not numeric')
            v=float(v);need(v==v and abs(v)!=float('inf'),'chart value non-finite')
            nums.append(v)
        out.append(dict(name=str(row['name']).strip(),values=nums))
    return dict(categories=cats,series=out,sha256=hashfile(fp),file=ch)

def _chart_types():
    from pptx.enum.chart import XL_CHART_TYPE
    return {'column':XL_CHART_TYPE.COLUMN_CLUSTERED,'bar':XL_CHART_TYPE.BAR_CLUSTERED,
            'line':XL_CHART_TYPE.LINE_MARKERS,'pie':XL_CHART_TYPE.PIE,'doughnut':XL_CHART_TYPE.DOUGHNUT}

def chart_validate(s,base,slide_no):
    ch=s.get('chart')
    if ch is None:return None
    tag='slide %d chart '%slide_no
    need(isinstance(ch,dict),tag+'must be an object')
    need(ch.get('slot'),tag+'slot required')
    need(str(ch.get('kind','')).lower() in ('column','bar','line','pie','doughnut'),tag+'kind must be column|bar|line|pie|doughnut')
    need(str(ch.get('title','')).strip(),tag+'title required')
    need(str(ch.get('caption','')).strip(),tag+'caption required')
    refs=ch.get('refs');sources=s.get('sources',[])
    need(isinstance(refs,list) and refs and all(type(i)==int and 0<=i<len(sources) for i in refs),tag+'bad refs')
    sel=[sources[i] for i in refs]
    src=str(ch.get('source','')).strip();need(src,tag+'source locator required')
    need(any(src in v['quote'] or src==v['locator'] for v in sel),tag+'source locator not in cited sources')
    cap=ch['caption']
    need(any(e['text']==cap for e in s['fields']),tag+'caption must be a visible field text')
    need(any(e['text']==cap and set(refs)<=set(e['refs']) for e in s['fields']),tag+'caption field must cite all chart refs')
    need(not any(e['slot']==ch['slot'] for e in s['fields']),tag+'slot collides with a text field')
    data=chart_data(ch,base)
    return data

def chart_add(slide,ch,data):
    from pptx.chart.data import CategoryChartData
    cd=CategoryChartData();cd.categories=data['categories']
    for row in data['series']:cd.add_series(row['name'],tuple(row['values']))
    from pptx.enum.chart import XL_LEGEND_POSITION
    z=slot(slide,ch['slot']);x,y,w,h=geometry(z)
    gf=slide.shapes.add_chart(_chart_types()[str(ch['kind']).lower()],x,y,w,h,cd)
    chart=gf.chart
    chart.has_title=True;chart.chart_title.text_frame.text=str(ch['title'])
    if ch.get('x_title') and hasattr(chart,'category_axis'):
        chart.category_axis.has_title=True;chart.category_axis.axis_title.text_frame.text=str(ch['x_title'])
    if ch.get('y_title') and hasattr(chart,'value_axis'):
        chart.value_axis.has_title=True;chart.value_axis.axis_title.text_frame.text=str(ch['y_title'])
    if ch.get('number_format') and hasattr(chart,'value_axis'):
        chart.value_axis.tick_labels.number_format=str(ch['number_format']);chart.value_axis.tick_labels.number_format_is_linked=False
    if len(data['series'])>1:
        chart.has_legend=True;chart.legend.position=XL_LEGEND_POSITION.BOTTOM;chart.legend.include_in_layout=False
    return gf

def chart_readback(slide,ch,data,tag='chart'):
    charts=[z for z in slide.shapes if getattr(z,'has_chart',False)]
    need(len(charts)==1,tag+' slide must contain exactly one native chart')
    gf=charts[0];chart=gf.chart
    need(getattr(chart,'has_title',False) and chart.chart_title.text_frame.text==str(ch['title']),tag+' title changed')
    need(len(chart.series)==len(data['series']),tag+' series count changed')
    need(len(chart.plots)>=1 and hasattr(chart.plots[0],'categories'),tag+' not a category chart')
    cats=[str(c.label) for c in chart.plots[0].categories]
    need(cats==data['categories'],tag+' categories changed')
    for k,row in enumerate(data['series']):
        se=chart.series[k]
        need(str(se.name)==row['name'],tag+' series name changed')
        got=[float(v) for v in list(se.values)]
        need(all(abs(a-b)<=1e-9*(1+abs(b)) for a,b in zip(got,row['values'])),tag+' values changed')
    b=geometry(gf);need(min(b[2:])>0,tag+' chart has no geometry')
    return gf,b

def preflight(c,base):
    pages=c['slides']
    need(c['case_id'] and c['audience'].strip() and pages,'case/audience')
    base_len=0
    if c.get('mode')=='append':
        from pptx import Presentation
        base_len=len(Presentation(base/c['base']).slides)
    total=base_len+len(pages)
    need(total<=c['limit'] and total==c.get('exact',total),'slide count')
    need(all(isinstance(x['seconds'],int) and x['seconds']>0 for x in pages) and sum(x['seconds'] for x in pages)<=c['seconds'],'time budget')
    docs={k:texts(base/v) for k,v in c['docs'].items()}
    for n,s in enumerate(pages,1):
        tag='slide '+str(n)+' '
        need(s['claim'].strip() and s['sources'] and s['fields'],tag+'incomplete')
        need(not ('role' in s and not str(s.get('role','')).strip()),tag+'empty role')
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
            for num in numbers(e['text']):
                need(any(num in numbers(t) for t in e.get('locks',[])),tag+'unlocked number '+num)
        if 'chart' in s:
            need(c['mode'] in ('create','append'),'chart creation only supported in create/append mode; edit existing chart values with revise.py chart')
            chart_validate(s,base,n)
        for k in ('explain','boundary','transition'):
            for num in numbers(s[k]):
                need(any(num in numbers(v['quote']) or num in numbers(v['locator']) or num==str(v['page']) for v in s['sources']),tag+'unsupported note number '+num)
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
    append_mode=c['mode']=='append'
    need(c['mode'] in ('edit','create','append'),'mode')
    if edit_mode:need(len(deck.slides)==len(c['slides']),'base must be a matched starting deck or empty template')
    elif append_mode:need(len(deck.slides)>=1,'append mode needs a non-empty starting deck')
    else:need(len(deck.slides)==0,'create mode needs an empty-slide template (use append for a template with sample slides)')
    base_slides=len(deck.slides) if append_mode else 0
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
        if 'chart' in s:chart_add(slide,s['chart'],chart_data(s['chart'],base))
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
    append_mode=c['mode']=='append'
    base_slides=len(orig.slides) if append_mode else 0
    need(len(d.slides)==base_slides+len(c['slides']),'page count')
    if append_mode:
        for j in range(base_slides):
            need(d.slides[j].part.blob==orig.slides[j].part.blob,'existing slide changed '+str(j+1))
            if orig.slides[j].has_notes_slide:
                need(d.slides[j].has_notes_slide and d.slides[j].notes_slide.notes_text_frame.text==orig.slides[j].notes_slide.notes_text_frame.text,'existing notes changed '+str(j+1))
    mapping=[]
    new_slides=[d.slides[j] for j in range(base_slides,len(d.slides))]
    for offset,(slide,s) in enumerate(zip(new_slides,c['slides']),1):
        i=base_slides+offset
        m,l=s['layout'];need(slide.slide_layout.part==d.slide_masters[m].slide_layouts[l].part,'layout changed')
        need(slide.has_notes_slide and slide.notes_slide.notes_text_frame.text==notes(s),'notes changed')
        changed=set();boxes={};record=[]
        for e in s['fields']:
            z=slot(slide,e['slot']);tf=frame(z,e)
            need(tf.text==e['text'],'edited text differs '+str(i)+' '+e['slot'])
            key=(z.shape_id,tuple(e.get('cell',[])));need(key not in changed,'duplicate field')
            changed.add(key);boxes[z.shape_id]=geometry(z)
            record.append(dict(e,shape_id=z.shape_id,actual=tf.text))
        chart_rec=None
        if 'picture' in s:
            pic=slot(slide,s['picture']['slot'])
            need(pic.image.blob==crop(base,c,s),'wrong figure')
            boxes[pic.shape_id]=geometry(pic)
        if 'chart' in s:
            ch=s['chart'];cdata=chart_data(ch,base)
            gf,gb=chart_readback(slide,ch,cdata,'slide %d chart'%i)
            boxes[gf.shape_id]=gb
            chart_rec=dict(title=ch['title'],kind=ch['kind'],data_file=cdata['file'],data_sha256=cdata['sha256'],
                categories=cdata['categories'],series=cdata['series'],source=ch['source'],refs=ch['refs'],
                caption=ch['caption'],shape_id=gf.shape_id,box_emu=gb)
        if c['mode']=='edit':
            for a in orig.slides[i-1].shapes:
                z=slot(slide,'id:'+str(a.shape_id))
                if a.shape_id not in boxes:need(a._element.xml==z._element.xml,'untouched object changed')
                elif a.has_text_frame:need(geometry(a)==geometry(z),'text box moved')
        for k,(x,y,w,h) in boxes.items():
            need(0<=x<=d.slide_width-w and 0<=y<=d.slide_height-h,'out of slide '+str(i))
            for j,(u,v,a,b) in boxes.items():
                if k<j:need(min(x+w,u+a)<=max(x,u) or min(y+h,v+b)<=max(y,v),'overlapping managed slots '+str(i))
        mapping.append(dict(slide=i,role=s.get('role',''),claim=s['claim'],sources=s['sources'],fields=record,notes=notes(s),
                            seconds=s['seconds'],layout=s['layout'],boxes_emu=boxes,picture=s.get('picture'),
                            chart=chart_rec))
    result=dict(case_id=c['case_id'],audience=c['audience'],source_hashes={k:hashfile(base/v) for k,v in c['docs'].items()},
        base_sha256=hashfile(src),plan_sha256=hashfile(p),deck_sha256=hashfile(file),version=pptx.__version__,
        added_themes=sorted(after.keys()-before.keys()),base_pages=base_slides,slides=mapping,status='structure_checked_render_and_review_pending')
    if replay:need(json.loads(json.dumps(result))==load(out/'evidence.json'),'artifact or provenance changed')
    else:save(out/'evidence.json',result)
    print('DECK VERIFIED',len(mapping),'pages',sum(x['seconds'] for x in mapping),'seconds')
FIGREF=re.compile(r'(?:Fig(?:ure)?\.?|Table|Eq\.?|图|表|公式)\s*\d+[a-zA-Z]?')
def sentences(t):
    # PDF text extraction wraps lines with single newlines; join them before sentence splitting, keep blank-line breaks
    t=re.sub(r'(?<!\n)\n(?!\n)',' ',t)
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
    nm=lambda e:str(e.get('name','')).lower()
    cover=('title slide','标题幻灯片','封面','cover')
    title=('title','标题')
    content=('content','内容','正文')
    if first:
        t=[e for e in lst if any(k in nm(e) for k in cover) and has(e,0)]
        if t:return t[0]
        t=[e for e in lst if any(k in nm(e) for k in title) and has(e,0)]
        if t:return t[0]
    b=[e for e in lst if any(k in nm(e) for k in content) and has(e,1)]
    if not b:b=[e for e in lst if any(k in nm(e) for k in title) and has(e,1)]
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
    need(cands,'no numeric or figure sentences found')
    best={}
    for x in cands:
        if (x['doc'],x['page']) not in best or x['score']>best[(x['doc'],x['page'])]['score']:best[(x['doc'],x['page'])]=x
    chosen=sorted(sorted(best.values(),key=lambda x:(x['doc'],x['page']))[:c['limit']],key=lambda x:(x['doc'],x['page']))
    base=c['seconds']//len(chosen);rem=c['seconds']-base*len(chosen)
    insp=load(Path(q).parent/c['layouts']) if c.get('layouts') else None
    slides=[];layout_basis=[]
    def locks_for(t):return sorted(set(numbers(t)+FIGREF.findall(t)))
    def shorten(t,n=76):
        t=' '.join(t.split())
        if len(t)<=n:return t
        cut=t[:n]
        for sep in (';','；',':','：',' — ',' - ',', '):
            if sep in cut:
                part=cut.rsplit(sep,1)[0].strip()
                if len(part)>=16:return part
        if ' ' in cut:
            part=cut.rsplit(' ',1)[0].strip()
            if len(part)>=16:return part
        return cut.strip()
    for i,x in enumerate(chosen):
        if insp:
            e=pick_layout(insp,i==0);sn=field_slot(e)
            need(sn,'layout '+str(e.get('name'))+' has no editable slot')
            phs={z.get('ph') for z in e.get('slots',[]) if z.get('ph') is not None}
            coverish=i==0 and any(k in str(e.get('name','')).lower() for k in ('title slide','标题幻灯片','cover','封面'))
            body='ph:1' if 1 in phs and sn!='ph:1' and not coverish else None
            layout=[e['master'],e['layout']]
            layout_basis.append(str(e.get('name'))+' '+sn+(' + '+body if body else ''))
        else:
            layout=[0,1];sn='ph:0';body='ph:1';layout_basis.append('default [0,1]; confirm against template')
        nums=numbers(x['sentence']);refs=FIGREF.findall(x['sentence'])
        loc=refs[0] if refs else ' '.join(x['sentence'].split()[:6])
        claim=shorten(x['sentence'])
        if body and claim==x['sentence']:body=None
        fields=[dict(slot=sn,text=claim,refs=[0],locks=locks_for(claim),result=bool(numbers(claim)),pt=c.get('min_pt',18))]
        if body:
            fields.append(dict(slot=body,text=x['sentence'],refs=[0],locks=locks_for(x['sentence']),result=bool(nums),pt=c.get('min_pt',18)))
        role=('cover' if i==0 and insp and any(k in str(pick_layout(insp,True).get('name','')).lower() for k in ('title slide','标题幻灯片','cover','封面')) else ('introduction' if i==0 else 'evidence'))
        slides.append(dict(layout=layout,role=role,seconds=base+(1 if i<rem else 0),claim=claim,
            sources=[dict(doc=x['doc'],page=x['page'],locator=loc,quote=x['sentence'],
                kind='measured' if nums else 'context')],
            fields=fields,
            explain='Point to %s and read the supporting sentence aloud; do not read every word.'%(loc,),
            boundary='State what this evidence does not establish; add a source-backed limitation.',
            transition='State the question that leads into the next slide.'))
    plan=dict(case_id=c['case_id'],audience=c['audience'],mode=c.get('mode','create'),base=c['base'],
        docs=docs_map,limit=c['limit'],seconds=c['seconds'],min_pt=c.get('min_pt',18),slides=slides,
        _scaffold=dict(pages=len(pages),docs=sorted(docs_map),candidates=len(cands),kept=len(chosen),
            layout_basis=layout_basis,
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
def export(p,out,delivery,rj=None,contract=None):
    verify(p,out)
    meta=load(out/'evidence.json');plan=load(p)
    delivery.mkdir(parents=True,exist_ok=False)
    slides=[];notes=[]
    for i,sl in enumerate(meta['slides'],1):
        s=plan['slides'][i-1]
        page=sl['slide']
        slides.append(dict(page=page,role=sl.get('role',''),claim=sl['claim'],seconds=sl['seconds'],
            sources=[dict(doc=v['doc'],page=v['page'],locator=v['locator'],kind=v['kind'],quote=v['quote']) for v in sl['sources']],
            visible=[f['actual'] for f in sl['fields']],boundary=s['boundary'],picture=sl.get('picture'),
            chart=sl.get('chart')))
        notes.append(f"## {page} · {sl['claim']} ({sl['seconds']} s)\n\n{sl['notes']}")
    save(delivery/'slides.json',dict(case_id=meta['case_id'],audience=meta['audience'],
        deck_sha256=meta['deck_sha256'],plan_sha256=meta['plan_sha256'],slides=slides,status='exported_for_delivery'))
    (delivery/'notes.md').write_text('\n\n'.join(notes),encoding='utf8')
    if rj:
        r=load(Path(rj));need(r.get('case_id')==meta['case_id'],'result.json case_id mismatch')
        if contract:
            c=load(Path(contract))
            if isinstance(c,dict) and c.get('output_contract') is not None:c=c['output_contract']
            need(fits(r,c),'result.json does not fit contract schema')
        print('EXPORT OK',len(slides),'slides; result.json contract checked')
    else:
        print('EXPORT OK',len(slides),'slides (result.json not checked)')
CAPRE=re.compile(r'^\s*((?:Fig(?:ure)?\.?|图)\s*\d+[A-Za-z]?(?:\s*\([A-Za-z0-9]+\))?)',re.I)
def figmap(pdf,out,preview=None):
    """Locate figure captions and candidate crop rectangles in a PDF (PDF points, top-left origin).
    Candidates are proposals: inspect the saved preview and the rendered page before using a rect."""
    pdf=Path(pdf);out=Path(out)
    need(pdf.suffix.lower()=='.pdf','figmap needs a PDF: '+str(pdf))
    import pymupdf
    with pymupdf.open(pdf) as doc:
        need(not doc.needs_pass,'encrypted PDF: readable authorized source needed')
        total_pages=len(doc)
        rows=[]
        for pi,page in enumerate(doc,1):
            d=page.get_text('dict');blocks=d.get('blocks',[])
            tblocks=[b for b in blocks if b.get('type')==0]
            iblocks=[b for b in blocks if b.get('type')==1]
            pw,ph=page.rect.width,page.rect.height
            n=0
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
                    near=min(r.y1 for r in above)
                    chosen=[r for r in above if near-r.y1<=60]
                elif below:
                    near=min(r.y0 for r in below)
                    chosen=[r for r in below if r.y0-near<=60]
                    method='raster_image_below'
                if chosen:
                    rect=pymupdf.Rect(chosen[0])
                    for r in chosen[1:]:rect|=r
                    rect=pymupdf.Rect(rect.x0-2,rect.y0-2,rect.x1+2,rect.y1+2)&page.rect
                else:
                    # vector figures: union drawings sitting above the caption below the nearest text block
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
                        if u.width>60 and u.height>40:
                            rect=u;method='vector_drawings_above';conf='medium'
                        else:rect=region;method='text_region_candidate';conf='low'
                    else:rect=region;method='text_region_candidate';conf='low'
                n+=1
                row=dict(label=label,page=pi,caption=caption,rect=[round(float(v),2) for v in (rect.x0,rect.y0,rect.x1,rect.y1)],
                    method=method,confidence=conf,preview=None,
                    note='candidate only: inspect full page and preview; rect uses PDF pt top-left origin')
                if preview:
                    pd=Path(preview);pd.mkdir(parents=True,exist_ok=True)
                    fn='fig-p%d-%d.png'%(pi,n)
                    page.get_pixmap(clip=rect,dpi=110,alpha=False).save(pd/fn)
                    row['preview']=fn
                rows.append(row)
    save(out,dict(pdf=pdf.name,pdf_sha256=hashfile(pdf),pages=total_pages,
        figure_count=len(rows),figures=rows,status='candidates_require_visual_confirmation'))
    print('FIGMAP',len(rows),'candidates')
    return rows

def _cli():
    args=sys.argv[1:];P=Path
    if not args:raise ValueError('inspect | index | mergeindex | figmap | scaffold | build | verify | export')
    cmd=args[0]
    if cmd=='inspect':save(P(args[2]),inspect(P(args[1])))
    elif cmd=='index':save(P(args[-1]),[dict(page=i,text=t) for i,t in enumerate(texts(P(args[1])),1)])
    elif cmd=='mergeindex':mergeindex(args[1:-1],P(args[-1]))
    elif cmd=='figmap':figmap(P(args[1]),P(args[2]),P(args[3]) if len(args)>3 else None)
    elif cmd=='scaffold':scaffold(P(args[1]),P(args[2]),P(args[3]))
    elif cmd=='build':build(P(args[1]),P(args[2]))
    elif cmd=='verify':verify(P(args[1]),P(args[2]))
    elif cmd=='export':export(P(args[1]),P(args[2]),P(args[3]),*[P(x) for x in args[4:6]])
    else:raise ValueError('inspect | index | mergeindex | figmap | scaffold | build | verify | export')

if __name__=='__main__':
    sys.exit(guard(sys.argv[1] if len(sys.argv)>1 else 'deck',_cli))
