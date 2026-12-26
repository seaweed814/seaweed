#!/usr/bin/env python3
"""Optional correlation analysis for wide tables (CSV or SQLite query).

Usage:
  python3 -B correlate.py plan.json run_dir [--alpha 0.05]
  python3 -B correlate.py --verify run_dir

Reads columns with pairwise-complete numeric values, writes correlations.json,
correlations.csv, corr_heatmap.png/.svg, report.md and plan.json into run_dir.
Pearson r uses Fisher-z 95% CI and Holm-adjusted p-values across pairs;
Spearman rho is reported as a rank-based sensitivity check. Missing/censored
tokens are excluded pairwise and counted, never imputed.
"""
import csv, json, math, sys
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import flow  # noqa: E402

TRANSLATE = str.maketrans({'−': '-', '－': '-', '–': '-', '．': '.', '＋': '+',
                           '０': '0', '１': '1', '２': '2', '３': '3', '４': '4',
                           '５': '5', '６': '6', '７': '7', '８': '8', '９': '9'})


def dump(p, x):
    Path(p).write_text(json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def parse_value(text, missing, censored):
    s = '' if text is None else str(text).strip()
    if s in missing or s in censored or s == '':
        return None
    try:
        t = s.translate(TRANSLATE)
        if len(t) > 1 and t[0] in '+-':
            body = t[1:]
            if body.count(',') == 1 and body.replace(',', '').isdigit():
                t = t[0] + body.replace(',', '.')
        elif t.count(',') == 1 and t.replace(',', '').isdigit():
            t = t.replace(',', '.')
        v = float(t)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def rank_avg(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    ranks = [0.0] * len(v)
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def pearson_raw(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def pearson(a, b):
    r = pearson_raw(a, b)
    if r is None:
        return None, None, None
    r = max(-1.0, min(1.0, r))
    n = len(a)
    p = None
    try:
        from scipy import stats
        p = float(stats.pearsonr(a, b)[1])
    except Exception:  # noqa: BLE001
        if n > 2 and abs(r) < 1:
            t = r * math.sqrt((n - 2) / (1 - r * r))
            try:
                from scipy import stats
                p = float(2 * stats.t.sf(abs(t), n - 2))
            except Exception:  # noqa: BLE001
                p = None
    ci = None
    if n > 3 and abs(r) < 1:
        z = math.atanh(r)
        se = 1.0 / math.sqrt(n - 3)
        ci = [math.tanh(z - 1.959963984540054 * se), math.tanh(z + 1.959963984540054 * se)]
    return r, p, ci


def spearman(a, b):
    ra, rb = rank_avg(a), rank_avg(b)
    rho = pearson_raw(ra, rb)
    if rho is None:
        return None, None
    p = None
    try:
        from scipy import stats
        p = float(stats.spearmanr(a, b)[1])
    except Exception:  # noqa: BLE001
        p = None
    return rho, p


def holm(pairs):
    idx = [i for i, o in enumerate(pairs) if o.get('pearson_p') is not None]
    m = len(idx)
    order = sorted(idx, key=lambda i: pairs[i]['pearson_p'])
    adj = [None] * len(pairs)
    running = 0.0
    for rank, i in enumerate(order):
        val = min(1.0, pairs[i]['pearson_p'] * (m - rank))
        running = max(running, val)
        adj[i] = running
    for i in idx:
        pairs[i]['pearson_p_holm'] = adj[i]


def analyze(plan, base):
    conf = {k: plan[k] for k in ('table', 'sql', 'encoding', 'delimiter') if k in plan}
    src = Path(plan['source'])
    if not src.is_absolute():
        src = (base / src).resolve()
    meta, raw = flow.read(src, conf)
    missing = set(plan.get('missing', ['', 'NA']))
    censored = set(plan.get('censored', []))
    cols = list(meta['columns'])
    numeric = {}
    profiles = {}
    for c in cols:
        vals = [parse_value(r.get(c), missing, censored) for r in raw]
        ok = sum(v is not None for v in vals)
        profiles[c] = {'non_missing': ok, 'numeric_rate': ok / len(vals) if vals else 0.0}
        numeric[c] = vals
    chosen = plan.get('columns') or 'auto'
    if chosen == 'auto':
        chosen = [c for c in cols if profiles[c]['numeric_rate'] >= 0.9 and profiles[c]['non_missing'] >= 3]
    if not isinstance(chosen, list) or len(chosen) < 2:
        raise ValueError('columns must list at least two numeric columns (auto found %r)' % (chosen,))
    for c in chosen:
        if c not in meta['columns']:
            raise ValueError('column absent: ' + c)
    if len(set(chosen)) != len(chosen):
        raise ValueError('duplicate column names')

    pairs = []
    for x, y in combinations(chosen, 2):
        a, b = [], []
        for xv, yv in zip(numeric[x], numeric[y]):
            if xv is not None and yv is not None:
                a.append(xv)
                b.append(yv)
        o = {'x': x, 'y': y, 'n': len(a), 'n_excluded': len(raw) - len(a),
             'pearson_r': None, 'pearson_p': None, 'pearson_ci95': None,
             'spearman_rho': None, 'spearman_p': None}
        if len(a) >= 3:
            r, p, ci = pearson(a, b)
            o.update(pearson_r=r, pearson_p=p, pearson_ci95=ci)
            rho, sp = spearman(a, b)
            o.update(spearman_rho=rho, spearman_p=sp)
        pairs.append(o)
    holm(pairs)

    out = {
        'report': 'correlations-1',
        'case_id': plan.get('case_id'),
        'source_sha256': meta['source_sha256'],
        'n_rows': meta['n'],
        'sql': meta.get('sql'),
        'columns': chosen,
        'column_profiles': profiles,
        'missing_tokens': sorted(missing),
        'censored_tokens': sorted(censored),
        'pairs': pairs,
        'notes': [
            'Each pair uses all rows where both values parse as finite numeric; no imputation.',
            'Pearson CI uses Fisher z with a normal approximation; Holm adjusts p across tested pairs.',
            'Correlation measures association, not causation; check group structure and outliers first.',
        ],
    }
    return out, numeric


def render(out, numeric, run):
    cols = out['columns']
    k = len(cols)
    mat = [[None] * k for _ in range(k)]
    for i, c in enumerate(cols):
        vals = [v for v in numeric.get(c, []) if v is not None]
        mat[i][i] = 1.0 if len(set(vals)) > 1 else None
    pos = {c: i for i, c in enumerate(cols)}
    for p in out['pairs']:
        if p['pearson_r'] is not None:
            mat[pos[p['x']]][pos[p['y']]] = p['pearson_r']
            mat[pos[p['y']]][pos[p['x']]] = p['pearson_r']

    # CSV
    with open(run / 'correlations.csv', 'w', encoding='utf8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['x', 'y', 'n', 'pearson_r', 'pearson_p', 'pearson_p_holm',
                    'pearson_ci_lo', 'pearson_ci_hi', 'spearman_rho', 'spearman_p'])
        for p in out['pairs']:
            ci = p['pearson_ci95'] or [None, None]
            w.writerow([p['x'], p['y'], p['n'], p['pearson_r'], p['pearson_p'],
                        p.get('pearson_p_holm'), ci[0], ci[1], p['spearman_rho'], p['spearman_p']])

    # Report
    fmt = lambda x: 'n/a' if x is None else '%.4f' % x  # noqa: E731
    lines = ['# Correlation analysis', '',
             '- case_id: `%s`' % out['case_id'],
             '- source: `%s` (sha256 %s)' % (out['source_sha256'][:12], out['n_rows']),
             '- columns: ' + ', '.join('`%s`' % c for c in cols), '',
             '| x | y | n | Pearson r | 95% CI | p | p (Holm) | Spearman rho | p |',
             '|-|-|-|-|-|-|-|-|-|']
    for p in out['pairs']:
        ci = p['pearson_ci95']
        lines.append('| %s | %s | %d | %s | %s | %s | %s | %s | %s |' % (
            p['x'], p['y'], p['n'], fmt(p['pearson_r']),
            'n/a' if ci is None else '[%s, %s]' % (fmt(ci[0]), fmt(ci[1])),
            fmt(p['pearson_p']), fmt(p.get('pearson_p_holm')),
            fmt(p['spearman_rho']), fmt(p['spearman_p'])))
    lines += ['', 'Heatmap: `corr_heatmap.png` / `corr_heatmap.svg` (Pearson r, pairwise complete).', '',
              'Notes:'] + ['- ' + n for n in out['notes']]
    (run / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')

    # Heatmap
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    matplotlib.rcParams['svg.hashsalt'] = 'correlate1'
    size = max(4.2, 0.62 * k + 1.8)
    fig, ax = plt.subplots(figsize=(size, size))
    data = [[float('nan') if v is None else v for v in row] for row in mat]
    im = ax.imshow(data, cmap='RdBu_r', vmin=-1, vmax=1)
    ax.set_xticks(range(k))
    ax.set_yticks(range(k))
    ax.set_xticklabels(cols, rotation=45, ha='right', fontsize=8)
    ax.set_yticklabels(cols, fontsize=8)
    if k <= 12:
        for i in range(k):
            for j in range(k):
                v = mat[i][j]
                ax.text(j, i, 'n/a' if v is None else '%.2f' % v,
                        ha='center', va='center', fontsize=7)
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    ax.set_title('Pearson r (pairwise complete)', fontsize=10)
    fig.tight_layout()
    fig.savefig(run / 'corr_heatmap.png', dpi=150, metadata={'Software': 'evidence-group-flow/correlate'})
    fig.savefig(run / 'corr_heatmap.svg', metadata={'Date': None, 'Creator': 'evidence-group-flow/correlate'})
    plt.close(fig)


def verify(run):
    plan = json.loads((run / 'plan.json').read_text(encoding='utf8'))
    saved = json.loads((run / 'correlations.json').read_text(encoding='utf8'))
    plan.pop('_base', None)
    base = run
    fresh, _ = analyze(plan, base)
    for key in ('case_id', 'source_sha256', 'n_rows', 'columns', 'pairs'):
        if key == 'pairs':
            if len(saved['pairs']) != len(fresh['pairs']):
                raise ValueError('pair count mismatch')
            for a, b in zip(saved['pairs'], fresh['pairs']):
                if (a['x'], a['y'], a['n']) != (b['x'], b['y'], b['n']):
                    raise ValueError('pair identity mismatch: %r vs %r' % (a, b))
                for f in ('pearson_r', 'pearson_p', 'pearson_p_holm', 'spearman_rho', 'spearman_p'):
                    if (a[f] is None) != (b[f] is None):
                        raise ValueError('null mismatch in %s' % f)
                    if a[f] is not None and abs(a[f] - b[f]) > 1e-9:
                        raise ValueError('numeric mismatch in %s: %r vs %r' % (f, a[f], b[f]))
                if (a['pearson_ci95'] is None) != (b['pearson_ci95'] is None):
                    raise ValueError('CI null mismatch')
                if a['pearson_ci95'] is not None and any(
                        abs(u - v) > 1e-9 for u, v in zip(a['pearson_ci95'], b['pearson_ci95'])):
                    raise ValueError('CI mismatch')
        elif saved.get(key) != fresh.get(key):
            raise ValueError('mismatch in ' + key)
    rows = list(csv.DictReader(open(run / 'correlations.csv', encoding='utf8')))
    if len(rows) != len(saved['pairs']):
        raise ValueError('csv row count mismatch')
    md = (run / 'report.md').read_text(encoding='utf8')
    for p in saved['pairs']:
        if ('| %s | %s |' % (p['x'], p['y'])) not in md:
            raise ValueError('report missing pair ' + p['x'] + '/' + p['y'])
    for name in ('corr_heatmap.png', 'corr_heatmap.svg'):
        if (run / name).stat().st_size < 1000:
            raise ValueError('missing or empty ' + name)
    print('VERIFIED pairs=%d columns=%d rows=%d' % (len(saved['pairs']), len(saved['columns']), saved['n_rows']))
    return 0


def main(argv):
    if len(argv) >= 2 and argv[1] == '--verify':
        return verify(Path(argv[2]).resolve())
    if len(argv) < 3:
        print('usage: correlate.py plan.json run_dir | --verify run_dir', file=sys.stderr)
        return 2
    plan_path = Path(argv[1]).resolve()
    run = Path(argv[2])
    alpha = 0.05
    if '--alpha' in argv:
        alpha = float(argv[argv.index('--alpha') + 1])
    plan = json.loads(plan_path.read_text(encoding='utf-8-sig'))
    if not Path(plan['source']).is_absolute():
        plan['source'] = str((plan_path.parent / plan['source']).resolve())
    run.mkdir(parents=True, exist_ok=True)
    saved_plan = dict(plan)
    dump(run / 'plan.json', saved_plan)
    out, numeric = analyze(plan, Path.cwd())
    out['alpha'] = alpha
    dump(run / 'correlations.json', out)
    render(out, numeric, run)
    print('CORRELATED columns=%d pairs=%d rows=%d' % (len(out['columns']), len(out['pairs']), out['n_rows']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))