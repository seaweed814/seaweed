#!/usr/bin/env python3
"""v3 benchmark: v2 regression + new capability scenarios + negative probes.

No model calls. Uses real python-pptx files, PyMuPDF figure crops and LibreOffice
PDF/PNG export where available. Run: python3 -B scripts/bench_v3.py --out <dir>
The optional --v2 points at an older package copy for a local A/B probe; it is
not required to reproduce the v3 result.
"""
import argparse,json,shutil,subprocess,sys,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

def run(args,cwd=None,timeout=180):
    p=subprocess.run([sys.executable,'-B']+[str(x) for x in args],cwd=cwd,capture_output=True,text=True,timeout=timeout)
    return dict(rc=p.returncode,out=p.stdout.strip(),err=p.stderr.strip()[-700:])

def write_contract(work,extra=None):
    schema=dict(case_id='contract-demo',output_contract=dict(required=['case_id','deck','slides','notes','status','summary','limitations'],properties={
        'deck':{'type':'string'},'slides':{'type':'array'},'notes':{'type':'string'},'status':{'type':'string'},
        'summary':{'type':'string'},'limitations':{'type':'string'}}))
    if extra:schema.update(extra)
    (work/'case.json').write_text(json.dumps(schema,ensure_ascii=False,indent=1),encoding='utf8')

def export_and_contract(work,plan='plan.json',outdir='v1',dest='delivery'):
    ex=run([ROOT/'deck.py','export',plan,outdir,dest,f'{dest}/result.json','case.json'],work)
    ct=run([ROOT/'contract.py','case.json',f'{dest}/result.json','--output-dir',dest,'--report',f'{dest}/contract_report.json'],work) if ex['rc']==0 else dict(rc=9,out='',err='export failed')
    return ex,ct

def review(work,plan,outdir='v1',gold='gold.json',proof='proof'):
    return run([ROOT/'review.py',gold,f'{outdir}/talk.pptx','review',f'{proof}/talk.pdf'],work)

def s1_multipara_free(out):
    from pptx import Presentation
    d=out/'s1_case';w=out/'s1_work';d.mkdir();w.mkdir()
    Presentation().save(d/'template.pptx')
    (d/'paper.txt').write_text('Results. The delay was 8 ms on the bench.\n\fTwo groups were tested.\nThe bench was warm.',encoding='utf8')
    s=dict(layout=[0,5],seconds=30,claim='The delay was 8 ms',
        sources=[dict(doc='d',page=1,locator='Results',quote='The delay was 8 ms on the bench.',kind='measured'),
                 dict(doc='d',page=2,locator='Two groups',quote='Two groups were tested.',kind='method')],
        fields=[dict(slot='ph:0',text='The delay was 8 ms',refs=[0],locks=['8 ms','8'],result=True),
                dict(slot='box:body',paras=['Two groups were tested.','The bench was warm.'],refs=[0,1],pt=20)],
        boxes={'body':{'box_pt':[48,130,624,300]}},
        fallback_reason='Template layout has no content placeholder; native box on the grid for this test.',
        explain='Point to the bench measurement and the two tested groups.',
        boundary='Only the bench condition is reported here.',transition='How was the bench controlled?')
    plan=dict(case_id='s1',mode='create',base='template.pptx',docs={'d':'paper.txt'},audience='Lab',seconds=60,limit=1,exact=1,min_pt=16,slides=[s])
    (d/'plan.json').write_text(json.dumps(plan,indent=1),encoding='utf8')
    gold=dict(template='template.pptx',docs={'d':'paper.txt'},seconds=60,required=['method'],pages=[dict(
        claim='The delay was 8 ms',seconds=30,layout=[0,5],roles=['method'],
        evidence=[dict(doc='d',page=1,locator='Results',quote='The delay was 8 ms on the bench.',kind='measured',keep=['8 ms'])],
        acceptable='equivalent wording allowed',uncertainty='one bench',cue='bench measurement',forbid=[])])
    (d/'gold.json').write_text(json.dumps(gold,indent=1),encoding='utf8')
    for f in ('template.pptx','paper.txt','plan.json','gold.json'):shutil.copy(d/f,w/f)
    write_contract(w)
    a=run([ROOT/'adapt.py','apply','plan.json','v1'],w)
    inh=json.loads((w/'v1/inheritance.json').read_text()) if a['rc']==0 else {}
    free=any(sl['binding']=='free' for p in inh.get('pages',[]) for sl in p.get('slots',[]))
    pv=run([ROOT/'preview.py','plan.json','v1','proof'],w) if a['rc']==0 else dict(rc=9)
    rv=review(w,'plan.json') if pv['rc']==0 else dict(rc=9)
    ex,ct=export_and_contract(w) if rv['rc']==0 else (dict(rc=9),dict(rc=9))
    checks=dict(build_verify=a['rc']==0,free_box_audit=free,preview_render=pv['rc']==0,review_pass=rv['rc']==0,export_contract=ct['rc']==0)
    return dict(name='v3 create: multi-paragraph + free text box + contract',checks=checks,secs=None,details=dict(steps=[a,pv,rv,ex,ct]),plan=plan,work=str(w))

def s2_pdf_picture(out):
    import pymupdf
    from PIL import Image,ImageDraw
    from pptx import Presentation
    d=out/'s2_case';w=out/'s2_work';d.mkdir();w.mkdir()
    Presentation().save(d/'template.pptx')
    img=Image.new('RGB',(640,360),'white');dr=ImageDraw.Draw(img)
    dr.rectangle([70,50,570,310],outline='black',width=3);dr.line([100,260,540,100],fill='blue',width=3)
    dr.text((20,20),'Delay (ms)',fill='black');img.save(d/'fig.png')
    doc=pymupdf.open();pg=doc.new_page(width=595,height=842)
    pg.insert_textbox(pymupdf.Rect(50,50,545,150),'Results. The measured delay was 8 ms on the bench.',fontsize=11)
    pg.insert_image(pymupdf.Rect(90,160,505,390),filename=str(d/'fig.png'))
    pg.insert_textbox(pymupdf.Rect(50,420,545,470),'Figure 1. Delay comparison for two groups at 25 C.',fontsize=10)
    doc.save(d/'paper.pdf');doc.close()
    s=dict(layout=[0,8],seconds=30,claim='Delay was 8 ms',
        sources=[dict(doc='d',page=1,locator='Results',quote='The measured delay was 8 ms on the bench.',kind='measured'),
                 dict(doc='d',page=1,locator='Figure 1',quote='Figure 1. Delay comparison for two groups at 25 C.',kind='schematic')],
        fields=[dict(slot='ph:0',text='Delay was 8 ms',refs=[0],locks=['8 ms','8'],result=True),
                dict(slot='ph:2',text='Figure 1. Delay comparison for two groups at 25 C.',refs=[1],locks=['Figure 1','1','25'])],
        picture=dict(slot='ph:1',ref=1,rect=[90,160,505,390],caption='Figure 1. Delay comparison for two groups at 25 C.'),
        explain='Point to the plotted delay and the two groups.',
        boundary='Only 25 C was tested.',transition='What changes at another temperature?')
    plan=dict(case_id='s2',mode='create',base='template.pptx',docs={'d':'paper.pdf'},audience='Lab',seconds=60,limit=1,exact=1,min_pt=14,slides=[s])
    (d/'plan.json').write_text(json.dumps(plan,indent=1),encoding='utf8')
    gold=dict(template='template.pptx',docs={'d':'paper.pdf'},seconds=60,required=['context'],pages=[dict(
        claim='Delay was 8 ms',seconds=30,layout=[0,8],roles=['context'],
        evidence=[dict(doc='d',page=1,locator='Results',quote='The measured delay was 8 ms on the bench.',kind='measured',keep=['8 ms'])],
        acceptable='equivalent wording allowed',uncertainty='one temperature',cue='plotted delay',forbid=[])])
    (d/'gold.json').write_text(json.dumps(gold,indent=1),encoding='utf8')
    for f in ('template.pptx','paper.pdf','plan.json','gold.json'):shutil.copy(d/f,w/f)
    write_contract(w)
    a=run([ROOT/'adapt.py','apply','plan.json','v1'],w)
    pv=run([ROOT/'preview.py','plan.json','v1','proof'],w) if a['rc']==0 else dict(rc=9)
    ren=json.loads((w/'proof/render.json').read_text()) if pv['rc']==0 else {}
    vis=bool(ren.get('pages') and ren['pages'][0].get('visuals') and ren['pages'][0]['visuals'][0]['matches']==1 and ren['pages'][0]['visuals'][0]['mean_error']<5)
    rv=review(w,'plan.json') if pv['rc']==0 else dict(rc=9)
    ex,ct=export_and_contract(w) if rv['rc']==0 else (dict(rc=9),dict(rc=9))
    checks=dict(build_verify=a['rc']==0,picture_binding=bool(a['rc']==0 and (w/'v1/inheritance.json').exists()),visual_match=vis,review_pass=rv['rc']==0,export_contract=ct['rc']==0)
    return dict(name='v3 create: PDF figure crop + visual check + contract',checks=checks,details=dict(steps=[a,pv,rv,ex,ct]),work=str(w))

def s3_migrate(out):
    from pptx import Presentation
    from PIL import Image
    d=out/'s3_case';w=out/'s3_work';d.mkdir();w.mkdir()
    Image.new('RGB',(320,200),(60,140,80)).save(d/'fig.png')
    base=Presentation();s2=base.slides.add_slide(base.slide_layouts[6])
    tb=s2.shapes.add_textbox(100000,100000,6000000,500000);tb.text='Delay comparison.'
    s2.shapes.add_picture(str(d/'fig.png'),1000000,900000,width=3000000,height=1800000)
    cap=s2.shapes.add_textbox(100000,3000000,6000000,500000);cap.text='Figure 1. Delay comparison for two groups.'
    s2.notes_slide.notes_text_frame.text='Show the figure caption.'
    base.save(d/'start.pptx')
    p=Presentation();s1=p.slides.add_slide(p.slide_layouts[1]);s1.shapes.title.text='The measured delay was 8 ms on the bench.';s1.placeholders[1].text='Two groups were tested.\nThe bench was warm.';s1.notes_slide.notes_text_frame.text='Explain the bench measurement.'
    p.save(d/'start1.pptx')
    # merge start1 + start2? simpler rebuild single deck with first slide text and second picture
    prs=Presentation(d/'start1.pptx');sl=prs.slides.add_slide(prs.slide_layouts[1]);sl.shapes.title.text='Delay comparison.';sl.placeholders[1].text='Figure 1. Delay comparison for two groups.';sl.notes_slide.notes_text_frame.text='Show the figure caption.'
    # add picture to slide 2 by copying blob from start.pptx via python-pptx add_picture after clearing body? keep caption body slot + add picture outside; migrate recognizes pics on slide regardless placeholder
    sl.shapes.add_picture(str(d/'fig.png'),1000000,1800000,width=2500000,height=1500000)
    prs.save(d/'start_mig.pptx')
    Presentation().save(d/'template.pptx')
    (d/'paper.txt').write_text('Results. The measured delay was 8 ms on the bench. Two groups were tested. The bench was warm.\n\fFigure 1. Delay comparison for two groups.\n\fProtocol. Clocks shared a trigger.',encoding='utf8')
    opts=dict(case_id='s3',mode='create',base='template.pptx',start='start_mig.pptx',docs={'d':'paper.txt'},audience='Lab',seconds=120,limit=2,min_pt=12,title='Delay study')
    (d/'options.json').write_text(json.dumps(opts,indent=1),encoding='utf8')
    for f in ('template.pptx','start_mig.pptx','paper.txt','options.json'):shutil.copy(d/f,w/f)
    ins=run([ROOT/'deck.py','inspect','template.pptx','inspect.json'],w)
    idx=run([ROOT/'deck.py','index','paper.txt','pages.json'],w)
    mg=run([ROOT/'migrate.py','inspect.json','start_mig.pptx','pages.json','options.json','plan.json','gold.json','--report','migrate_report.json'],w) if ins['rc']==0 and idx['rc']==0 else dict(rc=9)
    rep=json.loads((w/'migrate_report.json').read_text()) if mg['rc']==0 else {}
    a=run([ROOT/'adapt.py','apply','plan.json','v1'],w) if mg['rc']==0 else dict(rc=9)
    pv=run([ROOT/'preview.py','plan.json','v1','proof'],w) if a['rc']==0 else dict(rc=9)
    rv=review(w,'plan.json') if pv['rc']==0 else dict(rc=9)
    write_contract(w)
    ex,ct=export_and_contract(w) if rv['rc']==0 else (dict(rc=9),dict(rc=9))
    plan=json.loads((w/'plan.json').read_text()) if mg['rc']==0 else {}
    route_ok=bool(plan and plan.get('routes') and all(('to' in r or r.get('omit_allowed_by')) for r in plan['routes'].values()))
    clean=bool(mg['rc']==0 and rep.get('unresolved')==[] and len(plan.get('slides',[]))==2)
    checks=dict(migrate_plan_clean=clean,build_verify=a['rc']==0,routes_complete=route_ok,preview_render=pv['rc']==0,review_pass=rv['rc']==0,export_contract=ct['rc']==0)
    return dict(name='v3 migrate: starting deck -> target template (text+picture+notes+routes)',checks=checks,details=dict(steps=[ins,idx,mg,a,pv,rv,ex,ct]),plan=plan,work=str(w))

def s4_edit_multipara(out):
    from pptx import Presentation
    d=out/'s4_case';w=out/'s4_work';d.mkdir();w.mkdir()
    prs=Presentation();sl=prs.slides.add_slide(prs.slide_layouts[1])
    sl.shapes.title.text='Clocks shared a trigger';sl.placeholders[1].text='Old line one\nOld line two'
    extra=sl.shapes.add_textbox(100000,6200000,7000000,500000);extra.text='Decorative signature line'
    sl.notes_slide.notes_text_frame.text='Old notes.'
    prs.save(d/'editbase.pptx')
    (d/'paper.txt').write_text('Protocol. Clocks shared a trigger.\n\fAll clocks shared a common trigger.',encoding='utf8')
    s=dict(layout=[0,1],seconds=25,claim='All clocks shared a common trigger.',
        sources=[dict(doc='d',page=2,locator='All clocks',quote='All clocks shared a common trigger.',kind='method'),
                 dict(doc='d',page=1,locator='Protocol',quote='Clocks shared a trigger.',kind='method')],
        fields=[dict(slot='ph:0',text='All clocks shared a common trigger.',before='Clocks shared a trigger',refs=[0]),
                dict(slot='ph:1',paras=['New line one.','New line two.'],before='Old line one\nOld line two',refs=[0,1],pt=20)],
        before_notes='Old notes.',explain='Point out the common trigger origin.',
        boundary='Only one trigger configuration was tested.',transition='What comparison does this allow?')
    plan=dict(case_id='s4',mode='edit',base='editbase.pptx',docs={'d':'paper.txt'},audience='Lab',seconds=30,limit=1,exact=1,min_pt=16,slides=[s])
    (d/'plan.json').write_text(json.dumps(plan,indent=1),encoding='utf8')
    gold=dict(template='editbase.pptx',docs={'d':'paper.txt'},seconds=30,required=['method'],pages=[dict(
        claim='All clocks shared a common trigger.',seconds=25,layout=[0,1],roles=['method'],
        evidence=[dict(doc='d',page=2,locator='All clocks',quote='All clocks shared a common trigger.',kind='method',keep=['common trigger'])],
        acceptable='equivalent wording allowed',uncertainty='one configuration',cue='trigger origin',forbid=['Old line one'])])
    (d/'gold.json').write_text(json.dumps(gold,indent=1),encoding='utf8')
    for f in ('editbase.pptx','paper.txt','plan.json','gold.json'):shutil.copy(d/f,w/f)
    write_contract(w)
    a=run([ROOT/'adapt.py','apply','plan.json','v1'],w)
    kept=False
    if a['rc']==0:
        from pptx import Presentation
        x=Presentation(w/'v1/talk.pptx');orig=Presentation(w/'editbase.pptx')
        kept=any(z.text=='Decorative signature line' and z._element.xml==o._element.xml for z,o in zip(x.slides[0].shapes,orig.slides[0].shapes))
    pv=run([ROOT/'preview.py','plan.json','v1','proof'],w) if a['rc']==0 else dict(rc=9)
    rv=review(w,'plan.json') if pv['rc']==0 else dict(rc=9)
    ex,ct=export_and_contract(w) if rv['rc']==0 else (dict(rc=9),dict(rc=9))
    checks=dict(build_verify=a['rc']==0,edit_untouched_preserved=kept,preview_render=pv['rc']==0,review_pass=rv['rc']==0,export_contract=ct['rc']==0)
    return dict(name='v3 edit: multi-paragraph rewrite + untouched object preserved',checks=checks,details=dict(steps=[a,pv,rv,ex,ct]),work=str(w))

def s5_scaffold_fig(out):
    import pymupdf
    from PIL import Image,ImageDraw
    from pptx import Presentation
    d=out/'s5_case';w=out/'s5_work';d.mkdir();w.mkdir()
    Presentation().save(d/'template.pptx')
    img=Image.new('RGB',(640,360),'white');dr=ImageDraw.Draw(img)
    dr.rectangle([80,60,560,300],outline='black',width=3);dr.line([100,260,540,100],fill='blue',width=3)
    dr.text((20,20),'Delay (ms)',fill='black');img.save(d/'fig.png')
    doc=pymupdf.open()
    pg=doc.new_page(width=595,height=842)
    pg.insert_textbox(pymupdf.Rect(50,50,545,800),'Abstract. This study measures a delay of 8 ms on the bench.\n\nMethods. Two groups were tested at 25 C with 120 samples.',fontsize=11)
    pg=doc.new_page(width=595,height=842)
    pg.insert_textbox(pymupdf.Rect(50,50,545,130),'Results. The measured delay was 8 ms on the bench and was lower than the control.',fontsize=11)
    pg.insert_image(pymupdf.Rect(90,160,505,390),filename=str(d/'fig.png'))
    pg.insert_textbox(pymupdf.Rect(50,420,545,470),'Figure 1. Delay comparison for two groups at 25 C with 120 samples.',fontsize=10)
    doc.save(d/'paper.pdf');doc.close()
    opts=dict(case_id='s5',base='template.pptx',docs={'d':'paper.pdf'},audience='Lab',seconds=120,limit=3,min_pt=14,figures='figmap.json',roles=['result','method'])
    (d/'options.json').write_text(json.dumps(opts,indent=1),encoding='utf8')
    for f in ('template.pptx','paper.pdf','options.json'):shutil.copy(d/f,w/f)
    ins=run([ROOT/'deck.py','inspect','template.pptx','inspect.json'],w)
    idx=run([ROOT/'deck.py','index','paper.pdf','pages.json'],w)
    fm=run([ROOT/'deck.py','figmap','paper.pdf','figmap.json','fig_previews'],w)
    sc=run([ROOT/'scaffold.py','pages.json','inspect.json','options.json','plan.json','gold.json'],w) if ins['rc']==0 and idx['rc']==0 and fm['rc']==0 else dict(rc=9)
    plan=json.loads((w/'plan.json').read_text()) if sc['rc']==0 else {}
    has_fig=any(s.get('picture') for s in plan.get('slides',[]))
    a=run([ROOT/'adapt.py','apply','plan.json','v1'],w) if sc['rc']==0 else dict(rc=9)
    pv=run([ROOT/'preview.py','plan.json','v1','proof'],w) if a['rc']==0 else dict(rc=9)
    rv=review(w,'plan.json') if pv['rc']==0 else dict(rc=9)
    write_contract(w)
    ex,ct=export_and_contract(w) if rv['rc']==0 else (dict(rc=9),dict(rc=9))
    checks=dict(scaffold_draft=bool(sc['rc']==0 and len(plan.get('slides',[]))>=3 and not any('_draft_unresolved' in s for s in plan.get('slides',[]))),figure_attached=has_fig,build_verify=a['rc']==0,preview_render=pv['rc']==0,review_pass=rv['rc']==0,export_contract=ct['rc']==0)
    return dict(name='v3 scaffold: paper -> template draft with figure candidate',checks=checks,details=dict(steps=[ins,idx,fm,sc,a,pv,rv,ex,ct]),work=str(w))

def s6_case_scan(out):
    from pptx import Presentation
    d=out/'s6_case';w=out/'s6_work';d.mkdir();w.mkdir()
    Presentation().save(d/'template.pptx');Presentation().save(d/'starting_deck.pptx')
    # Make the target template design genuinely different from the starting deck (otherwise
    # v5's same-design rule correctly recommends in-place edit rather than cross-template migrate).
    import zipfile as _zf
    _raw=(d/'template.pptx').read_bytes(); import io as _io
    _zi=_zf.ZipFile(_io.BytesIO(_raw)); _buf=_io.BytesIO(); _zo=_zf.ZipFile(_buf,'w',_zf.ZIP_DEFLATED)
    for _it in _zi.infolist():
        _b=_zi.read(_it.filename)
        if _it.filename.startswith('ppt/theme/') and _it.filename.endswith('.xml'):
            _t=_b.decode('utf8').replace('4F81BD','C00000').replace('C0504D','00B050'); _b=_t.encode('utf8')
        _zo.writestr(_it,_b)
    _zo.close(); (d/'template.pptx').write_bytes(_buf.getvalue())
    (d/'paper.txt').write_text('Protocol. Clocks shared a trigger.',encoding='utf8')
    case=dict(case_id='s6',template_path='template.pptx',starting_deck='starting_deck.pptx',paper={'path':'paper.txt'},
              audience='Lab meeting',duration='2 min',slide_count=2,min_font_pt=14,missing='no-such.pdf',
              output_contract={'required':['case_id','deck','slides']})
    (d/'case.json').write_text(json.dumps(case,ensure_ascii=False),encoding='utf8')
    for f in ('template.pptx','starting_deck.pptx','paper.txt','case.json'):shutil.copy(d/f,w/f)
    r=run([ROOT/'case_scan.py','case.json','--out','options.json','--report','scan.json'],w)
    rep=json.loads((w/'scan.json').read_text()) if r['rc']==0 else {}
    opts=json.loads((w/'options.json').read_text()) if r['rc']==0 else {}
    ok_files=bool(opts.get('base')=='template.pptx' and opts.get('start')=='starting_deck.pptx' and opts.get('docs'))
    ok_con=bool(opts.get('seconds')==120 and opts.get('limit')==2 and opts.get('audience')=='Lab meeting' and opts.get('min_pt')==14)
    ok_missing=bool(rep.get('missing') and rep.get('recommended')=='migrate.py')
    return dict(name='v3 case_scan: unknown case.json input discovery',checks=dict(files_detected=ok_files,constraints_detected=ok_con,missing_reported=ok_missing),details=dict(step=r))

def negative_probes(out):
    probes={}
    def add(name,ok,detail=''):probes[name]=dict(passed=bool(ok),detail=detail[:400])
    w=out/'s1_work';d=out/'s1_case'
    def fresh(tag):
        x=out/('neg_'+tag);x.mkdir();
        for f in ('template.pptx','paper.txt','plan.json','gold.json','case.json'):
            if (w/f).exists():shutil.copy(w/f,x/f)
        return x
    # 1 free box without fallback_reason
    x=fresh('nofallback');p=json.loads((x/'plan.json').read_text());p['slides'][0].pop('fallback_reason',None);(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'deck.py','build','plan.json','o'],x)
    add('free_box_without_reason',r['rc']!=0 and 'fallback_reason' in r['err'],r['err'])
    # 2 duplicate target slot
    x=fresh('dupslot');p=json.loads((x/'plan.json').read_text());p['slides'][0]['fields'].append(dict(p['slides'][0]['fields'][0]));(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'deck.py','build','plan.json','o'],x)
    add('duplicate_target_slot',r['rc']!=0 and 'duplicate' in r['err'],r['err'])
    # 3 unlocked number
    x=fresh('unlocked');p=json.loads((x/'plan.json').read_text());p['slides'][0]['fields'][0]['locks']=[];(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'deck.py','build','plan.json','o'],x)
    add('unlocked_number',r['rc']!=0 and 'unlocked number' in r['err'],r['err'])
    # 4 copied notes
    x=fresh('copynotes');p=json.loads((x/'plan.json').read_text());p['slides'][0]['explain']=p['slides'][0]['fields'][0]['text'];(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'deck.py','build','plan.json','o'],x)
    add('notes_copied_from_slide',r['rc']!=0 and 'copied notes' in r['err'],r['err'])
    # 5 picture on title placeholder
    x=out/'neg_picbad';x.mkdir();w2=out/'s2_work'
    for f in ('template.pptx','paper.pdf','plan.json','gold.json','case.json'):shutil.copy(w2/f,x/f)
    p=json.loads((x/'plan.json').read_text());p['slides'][0]['picture']['slot']='ph:0';(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'deck.py','build','plan.json','o'],x)
    add('picture_not_in_picture_placeholder',r['rc']!=0,r['err'])
    # 6 picture crop outside PDF page
    x=out/'neg_rect';x.mkdir()
    for f in ('template.pptx','paper.pdf','plan.json','gold.json','case.json'):shutil.copy(w2/f,x/f)
    p=json.loads((x/'plan.json').read_text());p['slides'][0]['picture']['rect']=[700,700,900,900];(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'deck.py','build','plan.json','o'],x)
    add('picture_crop_outside_page',r['rc']!=0,r['err'])
    # 7 start route missing
    x=out/'neg_route';x.mkdir();w3=out/'s3_work'
    for f in ('template.pptx','start_mig.pptx','paper.txt','plan.json','gold.json'):shutil.copy(w3/f,x/f)
    p=json.loads((x/'plan.json').read_text());p['routes'].pop(next(iter(p['routes'])));(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'adapt.py','apply','plan.json','o'],x)
    add('start_route_missing',r['rc']!=0 and 'incomplete source coverage' in r['err'],r['err'])
    # 8 start hash changed
    x=out/'neg_hash';x.mkdir()
    for f in ('template.pptx','start_mig.pptx','paper.txt','plan.json','gold.json'):shutil.copy(w3/f,x/f)
    p=json.loads((x/'plan.json').read_text());p['start_hash']='0'*64;(x/'plan.json').write_text(json.dumps(p));r=run([ROOT/'adapt.py','apply','plan.json','o'],x)
    add('start_hash_mismatch',r['rc']!=0 and 'starting deck changed' in r['err'],r['err'])
    # 9 contract missing required field
    x=out/'neg_contract';x.mkdir()
    for f in ('case.json',):shutil.copy(w/f,x/f)
    (x/'result.json').write_text(json.dumps(dict(case_id='contract-demo',slides=[],notes='n',status='s',summary='s',limitations='l')))
    r=run([ROOT/'contract.py','case.json','result.json','--output-dir',x],x)
    add('contract_missing_field',r['rc']!=0 and 'missing required field' in r['out']+r['err'],r['out']+r['err'])
    # 10 tamper after build
    x=out/'neg_tamper';x.mkdir();w4=out/'s1_work'
    for f in ('template.pptx','paper.txt','plan.json','gold.json'):shutil.copy(w4/f,x/f)
    shutil.copytree(w4/'v1',x/'v1')
    from pptx import Presentation
    prs=Presentation(x/'v1/talk.pptx');prs.slides[0].shapes.title.text='tampered title';prs.save(x/'v1/talk.pptx')
    r=run([ROOT/'deck.py','verify','plan.json','v1'],x)
    add('tamper_after_build',r['rc']!=0 and 'edited text differs' in r['err'],r['err'])
    return probes

def optional_v2_probes(v2,out):
    """Run a few v3-shaped plans against an older package to document capability gap."""
    v2=Path(v2);res={}
    if not (v2/'deck.py').exists():return dict(available=False,reason='v2 deck.py not found')
    w=out/'v2_probe';w.mkdir();d=out/'s1_case'
    for f in ('template.pptx','paper.txt','plan.json'):shutil.copy(d/f,w/f)
    r=run([v2/'deck.py','build','plan.json','o'],w)
    res['v2_multiparagraph_free_box']=dict(rc=r['rc'],intercepted=r['rc']!=0,error=r['err'][:300])
    res['v2_has_migrate_script']=bool((v2/'migrate.py').exists())
    res['v2_has_scaffold_script']=bool((v2/'scaffold.py').exists())
    res['v2_has_contract_script']=bool((v2/'contract.py').exists())
    res['v2_has_start_picture_support']='start_page' in (v2/'deck.py').read_text()
    return dict(available=True,probes=res)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',default='/tmp/ppt710_bench_v3');ap.add_argument('--v2');ap.add_argument('--skip-v2-regression',action='store_true')
    a=ap.parse_args();out=Path(a.out).resolve();out.mkdir(parents=True,exist_ok=True);t0=time.time()
    report=dict(environment=dict(python=sys.version.split()[0]),generated=True,negative={},scenarios={})
    if not a.skip_v2_regression:
        old=out/'v2_regression'
        r=run([ROOT/'scripts/bench.py','--out',old],timeout=600)
        report['v2_regression']=json.loads((old/'bench_report.json').read_text()) if (old/'bench_report.json').exists() else dict(error=r['err'],rc=r['rc'])
    for fn in (s1_multipara_free,s2_pdf_picture,s3_migrate,s4_edit_multipara,s5_scaffold_fig,s6_case_scan):
        try:
            key=fn.__name__;v=fn(out);report['scenarios'][key]=v
        except Exception as e:
            report['scenarios'][fn.__name__]=dict(name=fn.__name__,error=str(e),trace=traceback.format_exc()[-1000:],checks={})
    try:report['negative']=negative_probes(out)
    except Exception as e:report['negative_error']=traceback.format_exc()[-1000:]
    if a.v2:report['v2_probes']=optional_v2_probes(a.v2,out)
    # tallies
    sc_tot=sc_pass=0
    for v in report['scenarios'].values():
        for ok in v.get('checks',{}).values():
            sc_tot+=1;sc_pass+=bool(ok)
    neg=report['negative'];report['summary']=dict(
        v2_regression_skill='%d/%d'%(report.get('v2_regression',{}).get('totals',{}).get('skill_pass',0),report.get('v2_regression',{}).get('totals',{}).get('skill_applicable',0)) if 'totals' in report.get('v2_regression',{}) else 'n/a',
        v2_regression_baseline='%d/%d'%(report.get('v2_regression',{}).get('totals',{}).get('baseline_pass',0),report.get('v2_regression',{}).get('totals',{}).get('baseline_applicable',0)) if 'totals' in report.get('v2_regression',{}) else 'n/a',
        v3_new_skill='%d/%d'%(sc_pass,sc_tot),negative='%d/%d'%(sum(1 for x in neg.values() if x.get('passed')),len(neg)),elapsed_secs=round(time.time()-t0,1))
    (out/'bench_v3_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=1),encoding='utf8')
    print(json.dumps(report['summary'],ensure_ascii=False))
    for k,v in report['scenarios'].items():
        ck=v.get('checks',{});print(k,sum(bool(x) for x in ck.values()),'/',len(ck),v.get('error',''))
    for k,v in neg.items():
        if not v.get('passed'):print('NEG FAIL',k,v.get('detail'))
if __name__=='__main__':main()
