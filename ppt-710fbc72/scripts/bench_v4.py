"""v4 local benchmark: delivery contract, free picture boxes, font audit, case_scan.

Run: python3 -B scripts/bench_v4.py --out /tmp/ppt710_v4_bench
Writes report.json, per-case work directories and a readable summary. All fixtures are
synthetic; no platform score or hidden case is claimed.
"""
from pathlib import Path
import argparse, json, shutil, subprocess, sys, time

ROOT = Path(__file__).resolve().parent.parent


def run(args, cwd):
    p = subprocess.run([sys.executable, '-B'] + [str(x) for x in args], cwd=str(cwd), text=True, capture_output=True, timeout=300)
    return dict(rc=p.returncode, out=p.stdout[-1600:], err=p.stderr[-1600:])


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def write(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf8')


def make_paper(d):
    """A real one-page PDF with a raster figure and a citation-checkable sentence."""
    import pymupdf
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (640, 360), 'white')
    dr = ImageDraw.Draw(img)
    dr.rectangle([70, 50, 570, 310], outline='black', width=3)
    dr.line([100, 260, 540, 100], fill='blue', width=3)
    dr.text((20, 20), 'Delay (ms)', fill='black')
    img.save(d / 'fig.png')
    doc = pymupdf.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_textbox(pymupdf.Rect(50, 50, 545, 150),
                      'Results. The measured delay was 8 ms on the bench at 25 C for two groups.', fontsize=11)
    pg.insert_image(pymupdf.Rect(90, 160, 505, 390), filename=str(d / 'fig.png'))
    pg.insert_textbox(pymupdf.Rect(50, 420, 545, 470),
                      'Figure 1. Delay comparison for two groups at 25 C.', fontsize=10)
    doc.save(d / 'paper.pdf')
    doc.close()


def base_slide(fields, claim='Delay was 8 ms', layout=None, **kw):
    s = dict(layout=layout or [0, 1], seconds=30, claim=claim,
             sources=[dict(doc='d', page=1, locator='Results',
                           quote='The measured delay was 8 ms on the bench at 25 C for two groups.', kind='measured'),
                      dict(doc='d', page=1, locator='Figure 1',
                           quote='Figure 1. Delay comparison for two groups at 25 C.', kind='schematic')],
             fields=fields, explain='Point to the measured delay and the plotted two-group comparison.',
             boundary='Only 25 C and two groups were tested.', transition='What changes at another temperature?')
    s.update(kw)
    return s


def make_plan(d, case_extra=None, picture=True, free=False):
    (d / 'case').mkdir(parents=True, exist_ok=True)
    make_paper(d / 'case')
    from pptx import Presentation
    Presentation().save(d / 'case/template.pptx')
    if free:
        s = base_slide([
            dict(slot='box:title', text='Delay was 8 ms', refs=[0], locks=['8 ms', '8'], result=True, pt=28),
            dict(slot='box:body', text='Measured delay: 8 ms at 25 C.', refs=[0], locks=['8 ms', '8', '25'], pt=18),
            dict(slot='box:caption', text='Figure 1. Delay comparison for two groups at 25 C.',
                 refs=[1], locks=['Figure 1', '1', '25'], pt=14)],
            layout=[0, 6],
            picture=dict(slot='picbox:fig1', ref=1, rect=[90, 160, 505, 390],
                         caption='Figure 1. Delay comparison for two groups at 25 C.'),
            boxes={'title': {'box_pt': [40, 28, 640, 46]},
                   'body': {'box_pt': [40, 92, 270, 210]},
                   'caption': {'box_pt': [340, 286, 260, 44]},
                   'fig1': {'box_pt': [340, 92, 260, 180]}},
            fallback_reason='Blank layout has no placeholders; all boxes and the figure use explicit free regions.')
    else:
        fields = [dict(slot='ph:0', text='Delay was 8 ms', refs=[0], locks=['8 ms', '8'], result=True),
                  dict(slot='ph:2', text='Figure 1. Delay comparison for two groups at 25 C.',
                       refs=[1], locks=['Figure 1', '1', '25'])]
        if picture:
            pic = dict(slot='ph:1', ref=1, rect=[90, 160, 505, 390],
                       caption='Figure 1. Delay comparison for two groups at 25 C.')
        else:
            pic = None
        s = base_slide(fields, layout=[0, 8], **({'picture': pic} if pic else {}))
    plan = dict(case_id='v4case', mode='create', base='template.pptx', docs={'d': 'paper.pdf'},
                audience='Lab seminar', seconds=60, limit=1, exact=1, min_pt=14, slides=[s])
    write(d / 'case/plan.json', plan)
    case = dict(case_id='v4case', title='Delay study', template='template.pptx', paper='paper.pdf')
    if case_extra:
        case.update(case_extra)
    write(d / 'case/case.json', case)
    return plan, case


def export_plan(d, name):
    w = d / 'work'
    w.mkdir(parents=True, exist_ok=True)
    for f in ('plan.json', 'case.json', 'template.pptx', 'paper.pdf'):
        shutil.copy2(d / 'case' / f, w / f)
    a = run([ROOT / 'adapt.py', 'apply', 'plan.json', 'v1'], w)
    pv = run([ROOT / 'preview.py', 'plan.json', 'v1', 'proof'], w) if a['rc'] == 0 else dict(rc=9)
    return w, a, pv


def t_deliver_list(out):
    d = out / 't1_deliver_list'; d.mkdir(parents=True)
    extra = {'output_contract': ['case_id', 'deck', 'pdf', 'slides', 'notes', 'preview', 'evidence',
                                 'inheritance', 'render', 'font_report', 'template', 'summary', 'status']}
    plan, case = make_plan(d, case_extra=extra)
    w, a, pv = export_plan(d, 't1')
    gold = dict(template='template.pptx', docs={'d': 'paper.pdf'}, seconds=60, required=['result'], pages=[dict(
        claim='Delay was 8 ms', seconds=30, layout=[0, 8], roles=['result'],
        evidence=[dict(doc='d', page=1, locator='Results',
                       quote='The measured delay was 8 ms on the bench at 25 C for two groups.',
                       kind='measured', keep=['8 ms'])],
        acceptable='Equivalent wording allowed', uncertainty='Only 25 C', cue='two-group', forbid=[])])
    write(w / 'gold.json', gold)
    rv = run([ROOT / 'review.py', 'gold.json', 'v1/talk.pptx', 'review', 'proof/talk.pdf'], w) if pv['rc'] == 0 else dict(rc=9)
    dl = run([ROOT / 'deliver.py', 'case.json', 'plan.json', 'v1', 'proof', 'out', '--review', 'review'], w) if rv['rc'] == 0 else dict(rc=9)
    ct = run([ROOT / 'contract.py', 'case.json', 'out/result.json', '--output-dir', 'out', '--strict'], w) if dl['rc'] == 0 else dict(rc=9)
    res = load(w / 'out/result.json') if (w / 'out/result.json').exists() else {}
    man = load(w / 'out/deliver_manifest.json') if (w / 'out/deliver_manifest.json').exists() else {}
    fr = load(w / 'out/font_report.json') if (w / 'out/font_report.json').exists() else {}
    ren = load(w / 'out/render.json') if (w / 'out/render.json').exists() else {}
    checks = dict(build=a['rc'] == 0, render=pv['rc'] == 0, deliver=dl['rc'] == 0, contract_strict=ct['rc'] == 0,
                  status_complete=res.get('status') == 'complete', list_contract_filled=res.get('deck') == 'talk.pptx' and res.get('pdf') == 'talk.pdf' and isinstance(res.get('slides'), list) and len(res.get('slides', [])) == 1,
                  artifacts=(w / 'out/contact_sheet.png').exists() and (w / 'out/previews/slide-1.png').exists() and (w / 'out/template.pptx').exists() and (w / 'out/deliver_manifest.json').exists(),
                  font_audit=bool(fr.get('declared_theme_fonts') and fr.get('observed_fonts') and ren.get('font_audit', {}).get('report') == 'font_report.json'),
                  manifest_complete=man.get('status') == 'complete' and not man.get('unresolved_required'),
                  review_copied=rv['rc'] == 0 and (w / 'out/review.json').exists() and man.get('checks', {}).get('review_present') is True)
    return dict(name='v4 deliver: top-level list contract + evidence/rendered artifacts + font audit', checks=checks,
                details=dict(steps=[a, pv, rv, dl, ct], run=dl))


def t_deliver_typed(out):
    d = out / 't2_deliver_typed'; d.mkdir(parents=True)
    schema = dict(type='object', required=dict(
        case_id=dict(type='string'), deck=dict(type='string'), rendered_pdf=dict(type='string'),
        slides=dict(type='array', items=dict(type='object')), speaker_notes=dict(type='array'),
        preview=dict(type='object'), font_report=dict(type='object'),
        status=dict(type='string', enum=['complete', 'partial']), slide_count=dict(type='integer'),
        duration_seconds=dict(type='number'),
        checks=dict(type='object', required=dict(structural=dict(type='boolean'), render=dict(type='boolean'))),
        output_files=dict(type='array', items=dict(type='string')), manifest=dict(type='string'),
        output_pptx=dict(type='string'), delivery_pdf=dict(type='string'), slide_preview=dict(type='string')))
    plan, case = make_plan(d, case_extra={'output_contract': schema})
    w, a, pv = export_plan(d, 't2')
    dl = run([ROOT / 'deliver.py', 'case.json', 'plan.json', 'v1', 'proof', 'out'], w) if pv['rc'] == 0 else dict(rc=9)
    ct = run([ROOT / 'contract.py', 'case.json', 'out/result.json', '--output-dir', 'out', '--strict'], w) if dl['rc'] == 0 else dict(rc=9)
    res = load(w / 'out/result.json') if (w / 'out/result.json').exists() else {}
    checks = dict(build=a['rc'] == 0, render=pv['rc'] == 0, deliver=dl['rc'] == 0, contract_strict=ct['rc'] == 0,
                  typed_fields=(isinstance(res.get('slides'), list) and isinstance(res.get('speaker_notes'), list)
                                and res.get('slide_count') == 1 and res.get('duration_seconds') == 30
                                and res.get('status') == 'complete'
                                and res.get('checks', {}).get('structural') is True and res.get('checks', {}).get('render') is True),
                  files_manifest=isinstance(res.get('output_files'), list) and 'talk.pptx' in res.get('output_files', []) and res.get('manifest') == 'deliver_manifest.json',
                  alias_fields=res.get('output_pptx') == 'talk.pptx' and res.get('delivery_pdf') == 'talk.pdf' and res.get('slide_preview') == 'previews/slide-1.png')
    return dict(name='v4 deliver: typed nested contract + counts + checks object', checks=checks,
                details=dict(steps=[a, pv, dl, ct], run=dl))


def t_deliver_partial(out):
    d = out / 't3_deliver_partial'; d.mkdir(parents=True)
    schema = dict(type='object', required=dict(case_id=dict(type='string'), deck=dict(type='string'),
                                               status=dict(type='string', enum=['complete', 'partial']),
                                               limitations=dict(type='string')))
    plan, case = make_plan(d, case_extra={'output_contract': schema})
    w, a, pv = export_plan(d, 't3')
    dl1 = run([ROOT / 'deliver.py', 'case.json', 'plan.json', 'v1', 'missing-proof', 'out'], w) if a['rc'] == 0 else dict(rc=9)
    dl2 = run([ROOT / 'deliver.py', 'case.json', 'plan.json', 'v1', 'missing-proof', 'out', '--allow-incomplete'], w) if a['rc'] == 0 else dict(rc=9)
    res = load(w / 'out/result.json') if (w / 'out/result.json').exists() else {}
    man = load(w / 'out/deliver_manifest.json') if (w / 'out/deliver_manifest.json').exists() else {}
    ct = run([ROOT / 'contract.py', 'case.json', 'out/result.json', '--output-dir', 'out'], w) if dl2['rc'] == 0 else dict(rc=9)
    checks = dict(build=a['rc'] == 0, first_nonzero=dl1['rc'] != 0, allow_incomplete_zero=dl2['rc'] == 0,
                  recorded_partial=res.get('status') == 'partial' and man.get('status') == 'partial',
                  no_fake_pdf=not (w / 'out/talk.pdf').exists() and res.get('deck') == 'talk.pptx',
                  limitations=bool(res.get('limitations', '').strip()),
                  contract_ok=ct['rc'] == 0)
    return dict(name='v4 deliver: missing proof is recorded partial (no fake complete)', checks=checks,
                details=dict(steps=[a, pv, dl1, dl2, ct]))


def t_deliver_unknown(out):
    d = out / 't4_deliver_unknown'; d.mkdir(parents=True)
    plan, case = make_plan(d, case_extra={'output_contract': ['case_id', 'custom_metric']})
    w, a, pv = export_plan(d, 't4')
    dl = run([ROOT / 'deliver.py', 'case.json', 'plan.json', 'v1', 'proof', 'out'], w) if pv['rc'] == 0 else dict(rc=9)
    res = load(w / 'out/result.json') if (w / 'out/result.json').exists() else {}
    man = load(w / 'out/deliver_manifest.json') if (w / 'out/deliver_manifest.json').exists() else {}
    checks = dict(build=a['rc'] == 0, render=pv['rc'] == 0, deliver_nonzero=dl['rc'] != 0,
                  not_invented='custom_metric' not in res or res.get('custom_metric') in ('', None),
                  unresolved_reported=any('custom_metric' in x for x in man.get('unresolved_required', [])),
                  status_partial=man.get('status') == 'partial')
    return dict(name='v4 deliver: unknown required contract field stays unresolved', checks=checks,
                details=dict(steps=[a, pv, dl], run=dl))


def t_free_picbox(out):
    d = out / 't5_free_picbox'; d.mkdir(parents=True)
    plan, case = make_plan(d, picture=True, free=True)
    w, a, pv = export_plan(d, 't5')
    inh = load(w / 'v1/inheritance.json') if a['rc'] == 0 else {}
    slots = [s for p in inh.get('pages', []) for s in p.get('slots', [])]
    pics = [s for s in slots if s.get('kind') == 'FREEPICTURE']
    ren = load(w / 'proof/render.json') if pv['rc'] == 0 else {}
    vis = ren.get('pages', [{}])[0].get('visuals', [{}]) if pv['rc'] == 0 else []
    checks = dict(build=a['rc'] == 0, render=pv['rc'] == 0,
                  free_binding=len(pics) == 1 and pics[0].get('binding') == 'free' and pics[0].get('inheritance_loss') is True,
                  fallback_recorded=bool(pics and 'no placeholders' in pics[0].get('fallback_reason', '')),
                  visual_match=bool(vis and vis[0].get('matches') == 1 and vis[0].get('mean_error', 99) < 5),
                  font_report=(w / 'proof/font_report.json').exists() and bool(ren.get('font_audit', {}).get('report')))
    return dict(name='v4 free picbox: template with no picture placeholder + visual check', checks=checks,
                details=dict(steps=[a, pv]))


def t_free_picbox_negative(out):
    d = out / 't6_negatives'; d.mkdir(parents=True)
    results = {}
    # 1. picbox without fallback_reason
    d1 = d / 'no_reason'; d1.mkdir()
    plan, case = make_plan(d1, picture=True, free=True)
    w = d1 / 'work'; w.mkdir()
    for f in ('plan.json', 'case.json', 'template.pptx', 'paper.pdf'):
        shutil.copy2(d1 / 'case' / f, w / f)
    pl = load(w / 'plan.json'); pl['slides'][0].pop('fallback_reason'); write(w / 'plan.json', pl)
    r1 = run([ROOT / 'adapt.py', 'apply', 'plan.json', 'v1'], w)
    results['no_reason'] = r1['rc'] != 0 and 'fallback_reason' in (r1['err'] + r1['out'])
    # 2. picbox overlapping body box
    d2 = d / 'overlap'; d2.mkdir()
    plan, case = make_plan(d2, picture=True, free=True)
    w2 = d2 / 'work'; w2.mkdir()
    for f in ('plan.json', 'case.json', 'template.pptx', 'paper.pdf'):
        shutil.copy2(d2 / 'case' / f, w2 / f)
    pl = load(w2 / 'plan.json'); pl['slides'][0]['boxes']['fig1']['box_pt'] = [200, 100, 260, 180]; write(w2 / 'plan.json', pl)
    r2 = run([ROOT / 'adapt.py', 'apply', 'plan.json', 'v1'], w2)
    results['overlap'] = r2['rc'] != 0 and 'overlap' in (r2['err'] + r2['out'])
    # 3. picbox missing box geometry
    d3 = d / 'no_geometry'; d3.mkdir()
    plan, case = make_plan(d3, picture=True, free=True)
    w3 = d3 / 'work'; w3.mkdir()
    for f in ('plan.json', 'case.json', 'template.pptx', 'paper.pdf'):
        shutil.copy2(d3 / 'case' / f, w3 / f)
    pl = load(w3 / 'plan.json'); pl['slides'][0]['boxes'].pop('fig1'); write(w3 / 'plan.json', pl)
    r3 = run([ROOT / 'adapt.py', 'apply', 'plan.json', 'v1'], w3)
    results['no_geometry'] = r3['rc'] != 0 and 'picture geometry' in (r3['err'] + r3['out'])
    return dict(name='v4 negatives: free picbox reason/geometry/overlap rejected', checks=results,
                details=dict(no_reason=r1, overlap=r2, no_geometry=r3))


def t_case_scan(out):
    d = out / 't7_case_scan'; d.mkdir(parents=True)
    from pptx import Presentation
    Presentation().save(d / 'tpl.pptx')
    (d / 'paper.txt').write_text('Results. The measured delay was 8 ms.', encoding='utf8')
    make_paper(d)
    write(d / 'case_create.json', dict(case_id='cs1', template='tpl.pptx', paper='paper.txt',
                                       exact_slides=5, seconds='4 min', min_font_pt=14))
    r1 = run([ROOT / 'case_scan.py', 'case_create.json', '-o', 'opt1.json', '--report', 'scan1.json'], d)
    o1 = load(d / 'opt1.json') if r1['rc'] == 0 else {}
    write(d / 'case_edit.json', dict(case_id='cs2', existing_deck='tpl.pptx', paper='paper.txt', slide_limit=4))
    r2 = run([ROOT / 'case_scan.py', 'case_edit.json', '-o', 'opt2.json', '--report', 'scan2.json'], d)
    o2 = load(d / 'opt2.json') if r2['rc'] == 0 else {}
    checks = dict(scan_create=r1['rc'] == 0 and o1.get('mode') == 'create' and o1.get('exact') == 5
                  and o1.get('seconds') == 240 and o1.get('limit') == 5,
                  scan_edit=r2['rc'] == 0 and o2.get('mode') == 'edit' and o2.get('base', '').endswith('tpl.pptx')
                  and 'start' not in o2 and o2.get('limit') == 4)
    return dict(name='v4 case_scan: exact page count + edit-only starting deck', checks=checks,
                details=dict(create=o1, edit=o2))


def t_table_edit(out):
    d = out / 't8_table_edit'; d.mkdir(parents=True)
    from pptx import Presentation
    prs = Presentation(); sl = prs.slides.add_slide(prs.slide_layouts[1])
    sl.shapes.title.text = 'Old title'
    tbl = sl.shapes.add_table(2, 2, 1000000, 1800000, 5500000, 1800000).table
    tbl.cell(0, 0).text = 'Old A'; tbl.cell(0, 1).text = 'Old B'
    tbl.cell(1, 0).text = 'Old C'; tbl.cell(1, 1).text = 'Old D'
    sl.notes_slide.notes_text_frame.text = 'Old notes.'
    prs.save(d / 'editbase.pptx')
    (d / 'paper.txt').write_text('Results. The new value is 8 ms on the bench.', encoding='utf8')
    # inspect shape id via python-pptx (same as deck.py would report)
    tid = next(z.shape_id for z in sl.shapes if z.has_table)
    plan = dict(case_id='t8', mode='edit', base='editbase.pptx', docs={'d': 'paper.txt'},
                audience='Lab', seconds=40, limit=1, exact=1, min_pt=16, slides=[dict(
                    layout=[0, 1], seconds=25, claim='The new value is 8 ms.',
                    sources=[dict(doc='d', page=1, locator='Results', quote='The new value is 8 ms on the bench.', kind='measured')],
                    fields=[dict(slot='ph:0', text='The new value is 8 ms.', before='Old title', refs=[0], locks=['8 ms', '8']),
                            dict(slot='id:%d' % tid, cell=[2, 2], text='The new value is 8 ms.',
                                 before='Old D', refs=[0], locks=['8 ms', '8'], result=True)],
                    before_notes='Old notes.',
                    explain='Point to the updated table cell and the measured value.',
                    boundary='Only the bench value is reported.', transition='Next, check the comparison table.')])
    write(d / 'plan.json', plan)
    w = d / 'work'; w.mkdir()
    for f in ('plan.json', 'editbase.pptx', 'paper.txt'):
        shutil.copy2(d / f, w / f)
    a = run([ROOT / 'adapt.py', 'apply', 'plan.json', 'v1'], w)
    pv = run([ROOT / 'preview.py', 'plan.json', 'v1', 'proof'], w) if a['rc'] == 0 else dict(rc=9)
    inh = load(w / 'v1/inheritance.json') if a['rc'] == 0 else {}
    native = [s for p in inh.get('pages', []) for s in p.get('slots', []) if s.get('binding') == 'native_object']
    from pptx import Presentation as P
    cell_ok = untouched_ok = False
    if a['rc'] == 0:
        dd = P(w / 'v1/talk.pptx'); tt = next(z.table for z in dd.slides[0].shapes if z.has_table)
        cell_ok = tt.cell(1, 1).text == 'The new value is 8 ms.'
        untouched_ok = tt.cell(0, 1).text == 'Old B' and dd.slides[0].shapes.title.text == 'The new value is 8 ms.'
    checks = dict(build=a['rc'] == 0, render=pv['rc'] == 0, native_binding=len(native) == 1,
                  cell_updated=cell_ok, untouched_preserved=untouched_ok)
    return dict(name='v4 edit: native table cell rewrite keeps native object binding', checks=checks,
                details=dict(steps=[a, pv]))


TESTS = [t_deliver_list, t_deliver_typed, t_deliver_partial, t_deliver_unknown,
         t_free_picbox, t_free_picbox_negative, t_table_edit, t_case_scan]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--out', type=Path, default=Path('/tmp/ppt710_v4_bench'))
    a = ap.parse_args()
    if a.out.exists():
        shutil.rmtree(a.out)
    a.out.mkdir(parents=True)
    t0 = time.time(); rows = []
    for fn in TESTS:
        try:
            row = fn(a.out)
        except Exception as e:
            import traceback
            row = dict(name=fn.__name__, checks={'exception': False}, error=traceback.format_exc()[-2000:])
        rows.append(row)
        passed = sum(1 for v in row['checks'].values() if v)
        print(row['name'], f'{passed} / {len(row["checks"])}', flush=True)
        for k, v in row['checks'].items():
            if not v:
                print('  FAIL', k, flush=True)
    total = sum(len(r['checks']) for r in rows)
    ok = sum(1 for r in rows for v in r['checks'].values() if v)
    report = dict(skill='academic-template-transfer', version='v4', generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  passed=ok, total=total, elapsed_secs=round(time.time() - t0, 1), rows=rows)
    write(a.out / 'report.json', report)
    print(json.dumps(dict(total=f'{ok}/{total}', elapsed_secs=report['elapsed_secs']), ensure_ascii=False))
    sys.exit(0 if ok == total else 1)


if __name__ == '__main__':
    main()