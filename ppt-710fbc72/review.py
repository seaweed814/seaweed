"""Check a finished talk against a separate, source-first review sheet."""
from deck import *
import pymupdf,platform
from collections import Counter
def norm(t):
    return re.sub(r'\s+','',flat(t).replace(chr(0x2022),'').replace(chr(0x25cf),'').replace(chr(0x25aa),'').replace(chr(0x25e6),'')).casefold()
def actual(shapes):
    for z in shapes:
        if hasattr(z,'shapes'):
            yield from actual(z.shapes)
        elif z.has_table:
            for row in z.table.rows:
                for cell in row.cells:yield cell.text
        elif z.has_text_frame:yield z.text
def check(sheet,file,dest,pdf=None):
    gold=load(sheet)
    base=sheet.parent
    d=Presentation(file)
    need(gold['pages'] and len(d.slides)==len(gold['pages']),'missing slides')
    docs={k:texts(base/v) for k,v in gold['docs'].items()}
    template=base/gold['template']
    expected=masters(template);saved=masters(file)
    need(all(saved.get(k)==v for k,v in expected.items()),'template parts differ')
    export=pymupdf.open(pdf) if pdf else None
    if export is not None:need(len(export)==len(d.slides),'wrong PDF length')
    dest.mkdir(parents=True,exist_ok=False)
    rows=[];issues=[];roles=set();talk=[];total=0
    for i,(sl,g) in enumerate(zip(d.slides,gold['pages']),1):
        def flag(ok,msg):
            if not ok:issues.append([i,msg])
        flag(all(g.get(key,'').strip() for key in ['acceptable','uncertainty']),'missing judgment boundaries')
        roles.update(g['roles'])
        visible=list(filter(str.strip,actual(sl.shapes)))
        body='\n'.join(visible)
        note=sl.notes_slide.notes_text_frame.text if sl.has_notes_slide and sl.notes_slide.notes_text_frame is not None else ''
        m,l=g['layout']
        flag(sl.slide_layout.part==d.slide_masters[m].slide_layouts[l].part,'layout')
        flag(sl._element.get('show','1') not in ['false','0'],'hidden')
        lines=[]
        for t in visible:lines.extend(t.splitlines())
        flag(g['claim'].strip() and (flat(g['claim']) in map(flat,lines) or flat(g['claim']) in map(flat,visible)),'claim missing from editable text')
        flag(g['seconds']>0 and g['roles'] and g['evidence'],'empty page spec')
        total+=g['seconds']
        lines=[flat(t) for t in note.splitlines() if t.strip()]
        spoken=[t for t in lines if not re.search(r' p\.\d+ ',t)]
        flag(len(set(spoken)-set(map(flat,visible)))>=3,'notes need interpretation, caveat and transition')
        for t in spoken:
            for x in science(t):
                flag(any(literal(x,e['quote']) or flat(x)==flat(e['locator']) for e in g['evidence']),'unsupported note '+x)
        flag(bool(g['cue'].strip()) and g['cue'] in note and g['cue'] not in body,'spoken cue')
        flag(not any(x in body or x in note for x in g.get('forbid',[])),'stale/forbidden string')
        for e in g['evidence']:
            src=docs[e['doc']]
            need(1<=e['page']<=len(src),'invalid physical page')
            raw=flat(src[e['page']-1])
            flag(bool(e['quote'].strip()) and flat(e['quote']) in raw,'quote not found')
            flag(e['locator'].strip() and literal(e['locator'],raw),'locator not found')
            flag(literal(e['locator'],note) or literal(e['locator'],body),'source missing from talk')
            for x in e['keep']:
                flag(bool(x.strip()) and literal(x,e['quote']) and literal(x,body),'check literal '+x)
            if e.get('panel'):
                flag(e['panel'] in body and e['panel'] in raw,'panel mismatch')
                flag(any(hasattr(z,'image') or z.has_chart or z.has_table for z in sl.shapes),'visual missing')
        talk.append(f"## {i} · {g['claim']} ({g['seconds']} s)\n\n"+note)
        item=dict(page=i,text=visible,notes=note,layout=sl.slide_layout.name,reference=g)
        if export is not None:
            page=export[i-1]
            t=page.get_text()
            flag(abs(page.rect.width-d.slide_width/12700)<1 and abs(page.rect.height-d.slide_height/12700)<1,'PDF page size')
            for part,count in Counter(norm(x) for x in visible).items():
                flag(norm(t).count(part)>=count,'PDF text missing '+part[:45])
            flag('\ufffd' not in t and '\u25a1' not in t,'suspect glyph')
            flag(all(page.rect.contains(pymupdf.Rect(w[:4])) for w in page.get_text('words')),'PDF text outside')
            fonts=sorted({f[3].split('+')[-1] for f in page.get_fonts()})
            if gold.get('fonts'):flag(set(fonts)<=set(gold['fonts']),'unexpected PDF font')
            img=dest/f'{i:03}.png';page.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False).save(img)
            item.update(fonts=fonts,preview=img.name,sha256=hashfile(img),pdf_text=t)
        rows.append(item)
    for missing in set(gold['required'])-roles:issues.append([0,'missing role '+missing])
    if total>gold['seconds']:issues.append([0,'time budget'])
    if export is not None:export.close()
    (dest/'speaker.md').write_text('\n\n'.join(talk),encoding='utf8')
    save(dest/'review.json',dict(issues=issues,pages=rows,seconds=total,manual_review='required',
        files={str(p.name):hashfile(p) for p in [sheet,file,template,*([pdf] if pdf else [])]},
        sources={k:hashfile(base/v) for k,v in gold['docs'].items()},pdf_checked=bool(pdf),
        versions=[platform.python_version(),pptx.__version__,pymupdf.VersionBind]))
    need(not issues,str(issues[:6]))
    print('TALK REVIEW',len(rows),'slides, PDF checked:',bool(pdf),'visual and scientific review required')
if __name__=='__main__':check(*map(Path,sys.argv[1:]))
