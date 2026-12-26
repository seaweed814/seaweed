"""Render with LibreOffice, or check a PDF actually exported by the target application."""
from pathlib import Path
import json,hashlib,subprocess,sys,tempfile,shutil,re
import pymupdf
from deck import verify,load,save,hashfile,need,flat,managed,slide_pictures,field_text

def compact(t):return ''.join(flat(t).replace(chr(0x2022),'').replace(chr(0x25cf),'').replace(chr(0x25aa),'').replace(chr(0x25e6),'').split())

def run(plan,out,dest,external=None):
    from adapt import audit
    audit(plan,out)
    c=load(plan)
    inheritance=load(out/'inheritance.json')['pages']
    styles={}
    meta=load(out/'evidence.json')
    source=out/'talk.pptx'
    from pptx import Presentation
    deck=Presentation(source)
    W,H=deck.slide_width/12700,deck.slide_height/12700
    dest.mkdir(parents=True,exist_ok=False)
    if external:
        pdf=external
        engine='supplied export: verify renderer and provenance separately'
    else:
        exe=shutil.which('libreoffice') or shutil.which('soffice')
        need(exe,'Office renderer absent; supply actual matching PDF as fourth argument')
        engine=subprocess.check_output([exe,'--version'],text=True,timeout=20).strip()
        with tempfile.TemporaryDirectory() as profile:
            subprocess.run([exe,'-env:UserInstallation='+Path(profile).resolve().as_uri(),'--headless',
                '--convert-to','pdf:impress_pdf_Export','--outdir',str(dest.resolve()),str(source.resolve())],check=True,timeout=150)
        pdf=dest/(source.stem+'.pdf')
    report={'deck':meta['deck_sha256'],'pdf':hashfile(pdf),'renderer':engine,'pages':[],'visual_review':'required'}
    with pymupdf.open(pdf) as doc:
        need(len(doc)==len(meta['slides']),'export slide count mismatch')
        for i,(page,slide) in enumerate(zip(doc,meta['slides']),1):
            text=compact(page.get_text())
            flags=[]
            if abs(page.rect.width-W)>1 or abs(page.rect.height-H)>1:flags.append('page dimensions differ')
            if '\ufffd' in text:flags.append('replacement character')
            regions=[]
            for f in slide['fields']:
                x,y,w,h=slide['boxes_emu'][str(f['shape_id'])]
                bx=pymupdf.Rect(x/12700-3,y/12700-3,(x+w)/12700+3,(y+h)/12700+3)
                section=page.get_text('dict',clip=bx,flags=0)
                spans=[s for b in section['blocks'] for l in b.get('lines',[]) for s in l['spans']]
                if compact(f['actual']) not in compact(''.join(s['text'] for s in spans)):
                    flags.append('inspect text location '+f['slot'])
                if any(s['size']+0.5<f.get('pt',load(plan)['min_pt']) for s in spans):
                    flags.append('inspect small type '+f['slot'])
                # Overflow: spans that pass the clipped search but put their glyph box outside the managed slot.
                tight=pymupdf.Rect(x/12700,y/12700,(x+w)/12700,(y+h)/12700)
                tol_x=max(3,0.03*w/12700);tol_y=max(4,0.12*h/12700)
                overflow=[]
                for s in spans:
                    if not s.get('text','').strip():continue
                    q=pymupdf.Rect(s['bbox'])
                    if q.x0<tight.x0-tol_x or q.y0<tight.y0-tol_y or q.x1>tight.x1+tol_x or q.y1>tight.y1+tol_y:
                        overflow.append([round(v,1) for v in q])
                if overflow:flags.append('overflow '+f['slot'])
                rule=c.get('style',{}).get('/'.join(map(str,slide['layout']))+'/'+f['slot'],{})
                # Ignore sole bullet glyphs: their fallback font is not text styling.
                useful=[s for s in spans if s['text'].strip(' \u00a0•●▪◦')]
                observed=sorted({(s['font'].split('+')[-1],round(s['size'],1),'%06X'%s['color']) for s in useful})
                def dominant(vals):
                    from collections import Counter
                    c=Counter()
                    for s in vals:
                        txt=s['text'];w=len(re.findall(r'[A-Za-z0-9\u4e00-\u9fff]',txt))
                        c[(round(s['size'],1),'%06X'%s['color'])]+=max(1,w)
                    return c.most_common(1)[0][0] if c else None
                def dom_font(vals):
                    from collections import Counter
                    c=Counter()
                    for s in vals:
                        txt=s['text']
                        if re.search(r'[A-Za-z0-9\u4e00-\u9fff]',txt):
                            c[s['font'].split('+')[-1]]+=max(1,len(re.findall(r'[A-Za-z0-9\u4e00-\u9fff]',txt)))
                    return c.most_common(1)[0][0] if c else None
                sig=(dominant(useful),dom_font(useful))
                k=(*slide['layout'],f['slot'])
                if styles.setdefault(k,sig)!=sig:flags.append('compare font/size/color across pages '+f['slot'])
                for font,size,color in observed:
                    if rule.get('fonts') and font not in rule['fonts']:flags.append('font substitution '+font)
                    if rule.get('colors') and color not in rule['colors']:flags.append('unexpected color '+color)
                    if rule.get('pt') and abs(size-rule['pt'])>0.5:flags.append('size '+f['slot'])
                regions.append(dict(observed=observed,slot=f['slot'],fonts=sorted({s['font'] for s in spans}),
                    sizes=sorted({round(s['size'],2) for s in spans}),box=[round(v,1) for v in tight],overflow=overflow))
            for kind,row in inheritance[i-1]['footer'].items():
                x,y,w,h=[a/12700 for a in row['box']]
                if compact(row['text']) not in compact(page.get_textbox(pymupdf.Rect(x-3,y-3,x+w+3,y+h+3))):flags.append('footer '+kind)
            visuals=[]
            for pic in slide.get('pictures',[]):
                from PIL import Image,ImageChops,ImageStat
                from io import BytesIO
                z=managed(deck.slides[i-1],pic['slot'])
                box=pymupdf.Rect(z.left/12700,z.top/12700,(z.left+z.width)/12700,(z.top+z.height)/12700)
                matches=[q for q in page.get_image_info() if max(abs(a-b) for a,b in zip(q['bbox'],box))<=2]
                buf=page.get_pixmap(clip=box,matrix=pymupdf.Matrix(2,2),alpha=False)
                def thumb(img):return img.convert('RGB').resize((96,96),Image.Resampling.LANCZOS)
                diff=ImageChops.difference(thumb(Image.open(BytesIO(z.image.blob))),thumb(Image.frombytes('RGB',(buf.width,buf.height),buf.samples)))
                mae=sum(ImageStat.Stat(diff).mean)/3
                original=thumb(Image.open(BytesIO(z.image.blob)))
                spread=sum(ImageStat.Stat(original).stddev)/3
                relative=sum(ImageStat.Stat(diff).rms)/3/max(1,spread)
                v=dict(slot=pic['slot'],box=list(box),matches=len(matches),mean_error=mae,relative_rms=relative)
                visuals.append(v)
                if not matches or mae>10 or (relative>0.45 and mae>4):flags.append('inspect missing, moved or altered figure '+pic['slot'])
            miss=[f['slot'] for f in slide['fields'] if compact(f['actual']) not in text]
            pix=page.get_pixmap(matrix=pymupdf.Matrix(1.6,1.6),alpha=False)
            img=dest/f'slide-{i}.png';pix.save(img)
            report['pages'].append(dict(slide=i,preview=img.name,sha256=hashfile(img),text_not_found=miss,
                visual=visuals[0] if visuals else None,visuals=visuals,regions=regions,flags=flags,
                fonts=sorted({f[3] for f in page.get_fonts()}),size_pt=list(page.rect)))
    save(dest/'render.json',report)
    need(not any(x['text_not_found'] for x in report['pages']),'missing or outlined text: inspect render.json and PNGs')
    need(not any(x['flags'] for x in report['pages']),'review flags in render.json')
    print('Export text checked. Open every preview to check visibility and layout.')
if __name__=='__main__':run(*map(Path,sys.argv[1:]))