"""Cross-template migration and all-slide inheritance audit."""
from deck import *
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

def inventory(file):
    d=Presentation(file)
    rows={}
    for i,page in enumerate(d.slides,1):
        for z in page.shapes:
            row=shapeinfo(z)
            if z.has_table:row['table']=[[c.text for c in r.cells] for r in z.table.rows]
            row['xml']=sha256(z._element.xml.encode()).hexdigest()
            rows[f'{i}/{z.shape_id}']=row
        if page.has_notes_slide:
            tf=page.notes_slide.notes_text_frame
            if tf and tf.text:rows[f'{i}/notes']=dict(text=tf.text)
    return dict(sha256=hashfile(file),objects=rows)

def audit(p,out,write=False):
    c=load(p)
    verify(p,out)
    base=p.parent/c['base']
    src=Presentation(base)
    deck=Presentation(out/'talk.pptx')
    lineage=None
    if 'start' in c:
        lineage=inventory(p.parent/c['start'])
        need(lineage['sha256']==c['start_hash'],'starting deck changed')
        need(set(c['routes'])==set(lineage['objects']),'incomplete source coverage '+str(set(c['routes'])^set(lineage['objects'])))
        for k,r in c['routes'].items():
            need(r['why'].strip() and (r['to'] or r.get('omit_allowed_by','').strip()),'unjustified omission '+k)
            for page,target in r['to']:
                need(1<=page<=len(c['slides']),'destination page '+k)
                s=c['slides'][page-1]
                valid={e['slot'] for e in s['fields']}|{'notes'}
                if 'picture' in s:valid.add(s['picture']['slot'])
                need(target in valid,'unknown target '+k)
        lineage['routes']=c['routes']
    pages=[];styles={}
    for n,(page,s) in enumerate(zip(deck.slides,c['slides']),1):
        tag=f'slide {n}: '
        m,l=s['layout']
        ref=src.slide_masters[m].slide_layouts[l]
        layout=page.slide_layout
        master=layout.slide_master
        def chain(a):
            b=a.slide_master
            theme=b.part.part_related_by(RT.THEME)
            return [str(x.partname) for x in (a.part,b.part,theme)]+[sha256(theme.blob).hexdigest()]
        need(chain(layout)==chain(ref),tag+'layout/master/theme relationship mismatch')
        fields=[]
        need(page._element.get('show','1') not in ('0','false'),tag+'hidden slide')
        footer={}
        if n not in c.get('skip_footer',[]):
            for name,val in c.get('footer',{}).items():
                z,=[a for a in page.placeholders if a.placeholder_format.type==getattr(PH,name)]
                need(z.text==val.replace('{n}',str(n)),tag+'footer text')
                footer[name]=dict(text=z.text,box=geometry(z))
        from lxml import etree
        theme=etree.fromstring(master.part.part_related_by(RT.THEME).blob)
        fonts={k:[dict(t.attrib) for t in theme.findall('.//{*}'+k+'/*') if t.get('script') in (None,'Hans','Hant')] for k in ['majorFont','minorFont']}
        palette={etree.QName(x).localname:dict(x[0].attrib) for x in theme.findall('.//{*}clrScheme/*') if len(x)}

        targets=s['fields']+([s['picture']] if 'picture' in s else [])
        for e in targets:
            z=slot(page,e['slot'])
            need(z.is_placeholder,tag+'free shape lacks template binding '+e['slot'])
            idx=z.placeholder_format.idx
            ph=[a for a in ref.placeholders if a.placeholder_format.idx==idx]
            need(len(ph)==1 and ph[0].placeholder_format.type==z.placeholder_format.type,tag+'placeholder type/index mismatch')
            box=geometry(ph[0]);actual=geometry(z)
            x,y,w,h=actual
            need(min(x,y,deck.slide_width-x-w,deck.slide_height-y-h)>=-1270,tag+'slot outside slide '+e['slot'])
            for info in footer.values():
                u,v,a,b=info['box']
                need(min(x+w,u+a)<=max(x,u) or min(y+h,v+b)<=max(y,v),tag+'footer collision')
            if 'rect' in e:
                from PIL import Image
                w,h=Image.open(BytesIO(z.image.blob)).size
                x,y,a,b=actual;u,v,cw,ch=box
                need(abs(a*h-b*w)<=max(w,h) and min(x-u,y-v,u+cw-x-a,v+ch-y-b)>=0 and
                     not any((z.crop_top,z.crop_bottom,z.crop_left,z.crop_right)),tag+'picture distortion/crop')
            else:
                need(box==actual,tag+'placeholder moved '+str(idx))
                key=(m,l,idx)
                fmt=z._element.xpath('.//a:rPr | .//a:defRPr | .//a:pPr | .//a:bodyPr')
                from lxml.etree import tostring
                sig=sha256(b''.join(tostring(x,method='c14n',exclusive=True) for x in fmt)).hexdigest()
                need(styles.setdefault(key,sig)==sig,tag+'format drift '+str(idx))
            fields.append(dict(idx=idx,shape=z.shape_id,template_box=box,actual=actual,
                explicit_transform=bool(z._element.xpath('./p:spPr/a:xfrm')),kind=str(z.placeholder_format.type)))
        pages.append(dict(page=n,chain=chain(layout),slots=fields,fonts=fonts,palette=palette,footer=footer))
    result=json.loads(json.dumps(dict(start=lineage,pages=pages,styles={str(k):v for k,v in styles.items()},
            evidence=hashfile(out/'evidence.json'))))
    if write:save(out/'inheritance.json',result)
    else:need(load(out/'inheritance.json')==result,'audit differs')
    print('INHERITANCE VERIFIED',len(pages),'slides',len(styles),'style groups')

if __name__=='__main__':
    op,a,b=sys.argv[1:];p=Path(a);out=Path(b)
    if op=='scan':save(out,inventory(p))
    elif op=='apply':
        build(p,out)
        audit(p,out,True)
    elif op=='check':audit(p,out)
    else:raise ValueError('scan/apply/check')
