"""Render with LibreOffice, or check a PDF actually exported by the target application."""
from pathlib import Path
import json,hashlib,subprocess,sys,tempfile,shutil
import pymupdf
from deck import verify,load,save,hashfile,need,flat,guard
def compact(t):return ''.join(flat(t).split())
def run(plan,out,dest,external=None):
    if (out/'diff.json').exists():
        import revise
        revise.verify(plan,out)
        diff=load(out/'diff.json')
        meta=dict(deck_sha256=diff['child'],slides=[])
        for row in diff['pages']:
            fields=[dict(slot='claim',actual=row['claim'])]
            fields.extend(dict(slot=str(e['shape'])+'/'+str(e['run']),actual=e['after'])
                          for e in row['changes'] if e['area']=='slide')
            meta['slides'].append(dict(fields=fields))
    elif str(plan)=='original':
        from pptx import Presentation
        meta=dict(deck_sha256=hashfile(out),slides=[dict(fields=[]) for slide in Presentation(out).slides])
    else:
        verify(plan,out)
        meta=load(out/'evidence.json')
    source=out if str(plan)=='original' else out/'talk.pptx'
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
            miss=[f['slot'] for f in slide['fields'] if compact(f['actual']) not in text]
            pix=page.get_pixmap(matrix=pymupdf.Matrix(1.6,1.6),alpha=False)
            img=dest/f'slide-{i}.png';pix.save(img)
            report['pages'].append(dict(slide=i,preview=img.name,sha256=hashfile(img),text_not_found=miss,
                fonts=sorted({f[3] for f in page.get_fonts()}),size_pt=[round(page.rect.width,1),round(page.rect.height,1)]))
    save(dest/'render.json',report)
    need(not any(x['text_not_found'] for x in report['pages']),'missing or outlined text: inspect render.json and PNGs')
    print('Export text checked. Open every preview to check visibility and layout.')
def _cli():
    if len(sys.argv)<4:raise ValueError('preview.py PLAN_JSON VERSION_DIR PROOF_DIR [EXTERNAL_PDF]')
    run(*map(Path,sys.argv[1:]))

if __name__=='__main__':
    sys.exit(guard('preview',_cli))
