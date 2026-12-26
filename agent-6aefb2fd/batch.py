#!/usr/bin/env python3
"""Optional multi-endpoint batch orchestration for evidence-group-flow.

Usage:
  python3 -B batch.py batch_plan.json run_dir [--jobs 4]
  python3 -B batch.py --verify run_dir

batch_plan.json:
{
  "case_id": "...", "source": "data.csv",   # or "table": "t" / "sql": "SELECT ..."
  "fields": {"id": "sample", "group": "arm"},
  "missing": ["", "NA"], "censored": [], "factor": 1, "independent": false,
  "endpoints": [
    {"name": "y1", "y": "col1", "unit": "mg/L", "bounds": [0, null], "basis": "..."},
    {"name": "y2", "y": "col2", "unit": "cm", "bounds": [null, null], "basis": "..."}
  ]
}

Each endpoint inherits top-level keys and overrides them with its own fields.
It runs flow.py + verify.py in run_dir/run1/<name>/; one failed endpoint is
recorded and never blocks the others. Writes batch.json and report.md into
run_dir. Re-running into the same dir continues from verified endpoints.
"""
import argparse, json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
FLOW = HERE / 'flow.py'
VERIFY = HERE / 'verify.py'
SKIP = {'endpoints', 'fields'}


def dump(p, x):
    Path(p).write_text(json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def run_one(plan_path, out, ep, base):
    name = ep['name']
    sub_rel = Path('run1') / name
    planfile = out / 'plans' / (name + '.json')
    merged = {k: v for k, v in base.items() if k not in SKIP}
    for k, v in ep.items():
        if k != 'name':
            merged[k] = v
    merged['case_id'] = base['case_id']
    merged['fields'] = {
        'id': base.get('fields', {}).get('id'), 'group': base.get('fields', {}).get('group'),
        'y': ep['y']}
    planfile.parent.mkdir(parents=True, exist_ok=True)
    dump(planfile, merged)
    p1 = subprocess.run([sys.executable, '-B', str(FLOW), str(planfile), str(sub_rel)],
                        cwd=out, capture_output=True, text=True)
    if p1.returncode != 0:
        return {'name': name, 'y': ep['y'], 'unit': ep.get('unit'), 'status': 'failed',
                'stage': 'flow', 'error': (p1.stderr or p1.stdout).strip()[-600:]}
    p2 = subprocess.run([sys.executable, '-B', str(VERIFY), str(sub_rel)],
                        cwd=out, capture_output=True, text=True)
    if p2.returncode != 0:
        return {'name': name, 'y': ep['y'], 'unit': ep.get('unit'), 'status': 'failed',
                'stage': 'verify', 'error': (p2.stderr or p2.stdout).strip()[-600:]}
    d = out / sub_rel
    load = lambda n: json.loads((d / n).read_text(encoding='utf8'))  # noqa: E731
    stats = load('statistics.json')
    try:
        contrasts = load('contrasts.json')
    except FileNotFoundError:
        contrasts = None
    analysis = load('analysis.json')
    outline = load('plan.json')
    report = (d / 'report.md').read_text(encoding='utf8')
    return {
        'name': name, 'y': ep['y'], 'unit': outline.get('unit'), 'status': 'verified',
        'verify_output': (p2.stdout or '').strip().splitlines()[-1] if p2.stdout.strip() else '',
        'n_rows': len(load('raw.json')),
        'n_eligible': sum(v['n'] for v in stats.values()),
        'groups': list(stats.keys()), 'statistics': stats, 'contrasts': contrasts,
        'review_rows': [r['id'] for r in load('clean.json') if r.get('screen') == 'review'],
        'report_excerpt': '\n'.join(report.splitlines()[:14]),
        'plot': str(sub_rel / 'plot.png'), 'svg': str(sub_rel / 'plot.svg'),
    }


def summarize(base, results, out):
    ok = [r for r in results if r['status'] == 'verified']
    lens = [len(base.get('endpoints', [])), len(results), len(ok)]
    batch = {
        'report': 'batch-1', 'case_id': base['case_id'], 'source': base['source'],
        'n_endpoints': lens[1], 'n_verified': lens[2], 'verified_all': lens[1] == lens[2] and lens[1] > 0,
        'endpoints': results, 'scope_note': 'statistics per endpoint; no cross-endpoint model; no imputation',
    }
    dump(out / 'batch.json', batch)
    lines = ['# Batch summary: `%s`' % base['case_id'], '',
             '- source: `%s`' % base['source'],
             '- endpoints: %d; verified: %d' % (lens[1], lens[2]), '',
             '| endpoint | column | unit | n | groups | status |',
             '|-|-|-|-|-|-|']
    for r in results:
        lines.append('| %s | %s | %s | %s | %s | %s |' % (
            r['name'], r['y'], r.get('unit') or '', r.get('n_eligible') or '',
            ', '.join(r.get('groups') or []), r['status']))
    lines += ['', '## Per-endpoint key numbers', '']
    for r in results:
        lines.append('### %s — `%s` (%s)' % (r['name'], r['y'], r.get('unit') or 'unit not set'))
        if r['status'] != 'verified':
            lines.append('- FAILED at %s: %s' % (r.get('stage'), r.get('error')))
            lines.append('')
            continue
        for g, s in r['statistics'].items():
            lines.append('- %s | %s' % (g, json.dumps(s, ensure_ascii=False, sort_keys=True)))
        if r.get('contrasts'):
            lines.append('- contrasts | `%s`' % json.dumps(r['contrasts'], ensure_ascii=False, sort_keys=True))
        lines.append('- plot | `%s`' % r['plot'])
        lines.append('')
    lines += ['Scope: ' + batch['scope_note'],
              'Per-endpoint evidence stays in `run1/<name>/` (source/raw/audit/clean/statistics/report).']
    (out / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    return batch


def verify(run):
    run = Path(run).resolve()
    batch = json.loads((run / 'batch.json').read_text(encoding='utf8'))
    eps = batch['endpoints']
    if not eps or batch['n_endpoints'] != len(eps):
        raise ValueError('endpoint count mismatch')
    ok = 0
    for r in eps:
        sub = run / 'run1' / r['name']
        if r['status'] == 'verified':
            p = subprocess.run([sys.executable, '-B', str(VERIFY), str(sub)],
                               cwd=run, capture_output=True, text=True)
            if p.returncode != 0:
                raise ValueError('verify failed for %s: %s' % (r['name'], p.stderr.strip()[-300:]))
            stats = json.loads((sub / 'statistics.json').read_text(encoding='utf8'))
            if stats != r['statistics']:
                raise ValueError('batch statistics diverge from %s/statistics.json' % r['name'])
            ok += 1
        else:
            if not r.get('stage') or not r.get('error'):
                raise ValueError('failed endpoint %s lacks stage/error' % r['name'])
    md = (run / 'report.md').read_text(encoding='utf8')
    for r in eps:
        if '| %s |' % r['name'] not in md:
            raise ValueError('report missing endpoint ' + r['name'])
    print('VERIFIED endpoints=%d verified=%d failed=%d' % (len(eps), ok, len(eps) - ok))
    return 0


def main(argv):
    if len(argv) >= 2 and argv[1] == '--verify':
        return verify(argv[2])
    ap = argparse.ArgumentParser()
    ap.add_argument('plan')
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args(argv[1:])
    plan_path = Path(a.plan).resolve()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    base = json.loads(plan_path.read_text(encoding='utf-8-sig'))
    if not Path(base['source']).is_absolute():
        base['source'] = str((plan_path.parent / base['source']).resolve())
    if not base.get('endpoints'):
        raise SystemExit('batch plan needs a non-empty endpoints list')
    names = [e.get('name') or e.get('y') for e in base['endpoints']]
    if len(names) != len(set(names)) or not all(names):
        raise SystemExit('every endpoint needs a unique non-empty name')
    for e in base['endpoints']:
        e['name'] = e.get('name') or e['y']
        if 'y' not in e or not e['y']:
            raise SystemExit('endpoint missing y: %r' % e)
    order = {n: i for i, n in enumerate(names)}
    with ThreadPoolExecutor(max_workers=max(1, min(a.jobs, len(base['endpoints'])))) as ex:
        results = list(ex.map(lambda e: run_one(plan_path, out, e, base), base['endpoints']))
    results.sort(key=lambda r: order[r['name']])
    batch = summarize(base, results, out)
    print('BATCH endpoints=%d verified=%d failed=%d' % (
        batch['n_endpoints'], batch['n_verified'], batch['n_endpoints'] - batch['n_verified']))
    return 0 if batch['verified_all'] else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))