"""Cross-template migration and all-slide inheritance audit."""
from deck import *
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

def inventory(file):
    d=Presentation(file)
    rows={}
    for i,page in enumerate(d.slides,1):
        for z in page.shapes:
            row=shapeinfo(z)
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
                valid={e['slot'] for e in s['fields']}|{'notes'}|{x['slot'] for x in slide_pictures(s)}
                need(target in valid,'unknown target '+k)
        lineage['routes']=c['routes']
    pages=[];styles={}
    for n,(page,s) in enumerate(zip(deck.slides,c['slides']),1):
        tag=f'slide {n}: '
        m,l=s['layout']
        ref=src.slide_masters[m].slide_layouts[l]
        layout=page.slide_layout;master=layout.slide_master
        def chain(a):
            b=a.slide_master;theme=b.part.part_related_by(RT.THEME)
            return [str(x.partname) for x in (a.part,b.part,theme)]+[sha256(theme.blob).hexdigest()]
        need(chain(layout)==chain(ref),tag+'layout/master/theme relationship mismatch')
        need(page._element.get('show','1') not in ('0','false'),tag+'hidden slide')
        footer={}
        if n not in c.get('skip_footer',[]):
            for name,val in c.get('footer',{}).items():
                z,=[a for a in page.placeholders if a.placeholder_format.type==getattr(PH,name)]
                need(z.text==val.replace('{n}',str(n)),tag+'footer text')
                footer[name]=dict(text=z.text,box=geometry(z))
        theme=etree.fromstring(master.part.part_related_by(RT.THEME).blob)
        fonts={k:[dict(t.attrib) for t in theme.findall('.//{*}'+k+'/*') if t.get('script') in (None,'Hans','Hant')] for k in ['majorFont','minorFont']}
        palette={etree.QName(x).localname:dict(x[0].attrib) for x in theme.findall('.//{*}clrScheme/*') if len(x)}
        pics=slide_pictures(s);pic_slots={x['slot'] for x in pics}
        targets=s['fields']+pics;slots=[]
        for e in targets:
            is_pic=e['slot'] in pic_slots
            z=managed(page,e['slot'])
            actual=geometry(z)
            x,y,w,h=actual
            need(min(x,y,deck.slide_width-x-w,deck.slide_height-y-h)>=-1270,tag+'slot outside slide '+e['slot'])
            for info in footer.values():
                u,v,a,b=info['box']
                need(min(x+w,u+a)<=max(x,u) or min(y+h,v+b)<=max(y,v),tag+'footer collision '+e['slot'])
            if e['slot'].startswith('box:'):
                need(not z.is_placeholder,tag+'free box bound to placeholder')
                spec=s['boxes'][e['slot'][4:]]
                want=[int(round(float(v)*12700)) for v in spec['box_pt']]
                need(all(abs(a-b)<=12700 for a,b in zip(actual,want)),tag+'free box moved '+e['slot'])
                need(str(s.get('fallback_reason','')).strip(),tag+'free box without reason')
                fmt=z._element.xpath('.//a:rPr | .//a:defRPr | .//a:pPr | .//a:bodyPr')
                sig=sha256(b''.join(etree.tostring(x,method='c14n',exclusive=True) for x in fmt)).hexdigest()
                key=(m,l,'box:'+e['slot'][4:])
                need(styles.setdefault(key,sig)==sig,tag+'free box format drift '+e['slot'])
                slots.append(dict(idx=None,shape=z.shape_id,template_box=actual,actual=actual,
                    binding='free',inheritance_loss=True,fallback_reason=s.get('fallback_reason',''),kind='FREETEXTBOX'))
                continue
            if e['slot'].startswith('picbox:'):
                need(is_pic,'picbox must be a picture slot')
                need(not z.is_placeholder,tag+'free picture bound to placeholder')
                spec=s['boxes'][e['slot'][7:]]
                want=[int(round(float(v)*12700)) for v in spec['box_pt']]
                x,y,w,h=actual;u,v,a,b=want
                need(min(x-u,y-v,u+a-x-w,v+b-y-h)>=-12700,tag+'free picture outside its box '+e['slot'])
                from PIL import Image
                iw,ih=Image.open(BytesIO(z.image.blob)).size
                need(abs(iw*h-ih*w)<=2*max(iw,ih)+2,tag+'free picture distorted '+e['slot'])
                need(str(s.get('fallback_reason','')).strip(),tag+'free picture without reason')
                key=(m,l,'picbox:'+e['slot'][7:])
                need(styles.setdefault(key,actual)==actual,tag+'free picture geometry drift '+e['slot'])
                slots.append(dict(idx=None,shape=z.shape_id,template_box=actual,actual=actual,
                    binding='free',inheritance_loss=True,fallback_reason=s.get('fallback_reason',''),kind='FREEPICTURE'))
                continue
            if not z.is_placeholder:
                need(c.get('mode')=='edit' and e['slot'].startswith('id:'),tag+'free shape lacks template binding '+e['slot'])
                need(z.shape_id in {a.shape_id for a in src.slides[n-1].shapes},tag+'native object not from starting deck '+e['slot'])
                key=(m,l,'native:'+str(z.shape_id))
                need(styles.setdefault(key,actual)==actual,tag+'native object geometry drift '+e['slot'])
                slots.append(dict(idx=None,shape=z.shape_id,template_box=actual,actual=actual,
                    binding='native_object',inheritance_loss=False,fallback_reason='',kind=str(z.shape_type)))
                continue
            need(z.is_placeholder,tag+'free shape lacks template binding '+e['slot'])
            idx=z.placeholder_format.idx
            ph=[a for a in ref.placeholders if a.placeholder_format.idx==idx]
            need(len(ph)==1 and ph[0].placeholder_format.type==z.placeholder_format.type,tag+'placeholder type/index mismatch')
            box=geometry(ph[0])
            if is_pic:
                from PIL import Image
                w,h=Image.open(BytesIO(z.image.blob)).size
                x,y,a,b=actual;u,v,cw,ch=box
                need(abs(w*b-h*a)<=2*max(w,h)+2 and min(x-u,y-v,u+cw-x-a,v+ch-y-b)>=0 and
                     not any((z.crop_top,z.crop_bottom,z.crop_left,z.crop_right)),tag+'picture distortion/crop')
            else:
                need(box==actual,tag+'placeholder moved '+str(idx))
                key=(m,l,idx)
                fmt=z._element.xpath('.//a:rPr | .//a:defRPr | .//a:pPr | .//a:bodyPr')
                sig=sha256(b''.join(etree.tostring(x,method='c14n',exclusive=True) for x in fmt)).hexdigest()
                need(styles.setdefault(key,sig)==sig,tag+'format drift '+str(idx))
            slots.append(dict(idx=idx,shape=z.shape_id,template_box=box,actual=actual,binding='placeholder',
                explicit_transform=bool(z._element.xpath('./p:spPr/a:xfrm')),kind=str(z.placeholder_format.type)))
        pages.append(dict(page=n,layout_name=layout.name,chain=chain(layout),slots=slots,fonts=fonts,
            palette=palette,footer=footer,fallback_reason=s.get('fallback_reason','')))
    result=json.loads(json.dumps(dict(start=lineage,pages=pages,styles={str(k):v for k,v in styles.items()},
            evidence=hashfile(out/'evidence.json'))))
    if write:save(out/'inheritance.json',result)
    else:need(load(out/'inheritance.json')==result,'audit differs')
    print('INHERITANCE VERIFIED',len(pages),'slides',len(styles),'style groups')

if __name__=='__main__':
    op,a,b=sys.argv[1:];p=Path(a);out=Path(b)
    if op=='scan':save(out,inventory(p))
    elif op=='apply':build(p,out);audit(p,out,True)
    elif op=='check':audit(p,out)
    else:raise ValueError('scan/apply/check')