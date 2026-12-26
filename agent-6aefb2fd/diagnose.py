#!/usr/bin/env python3
"""Optional assumption diagnostics for a completed evidence-group-flow run.

Usage: python3 -B diagnose.py <run-dir> [--alpha 0.05]

Reads <run-dir>/clean.json, statistics.json and plan.json; writes
diagnostics.json, diagnostics.md, qq.svg and qq.png inside the run directory.
It never edits clean/statistics and never decides significance on its own.
"""
import json, math, sys
from pathlib import Path
from statistics import NormalDist

ND = NormalDist()


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def finite(x):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def moments(v):
    n = len(v)
    if n < 3:
        return None, None
    m = sum(v) / n
    m2 = sum((x - m) ** 2 for x in v) / n
    if m2 <= 0:
        return None, None
    m3 = sum((x - m) ** 3 for x in v) / n
    m4 = sum((x - m) ** 4 for x in v) / n
    g1 = m3 / m2 ** 1.5
    skew = math.sqrt(n * (n - 1)) / (n - 2) * g1
    g2 = m4 / m2 ** 2 - 3
    kurt = ((n + 1) * g2 + 6) * (n - 1) / ((n - 2) * (n - 3)) if n > 3 else None
    return finite(skew), finite(kurt)


def shapiro(v):
    """Return (W, p, note). Uses scipy when available; never guesses."""
    n = len(v)
    if n < 3:
        return None, None, 'n<3'
    if n > 5000:
        return None, None, 'n>5000: use a sampled Q-Q plot and skew/kurtosis'
    try:
        from scipy import stats
        w, p = stats.shapiro(v)
        return finite(w), finite(p), None
    except Exception as exc:  # noqa: BLE001 - diagnostics must degrade, not fail
        return None, None, 'scipy unavailable: ' + type(exc).__name__


def levene(groups):
    if len(groups) < 2 or any(len(v) < 2 for v in groups):
        return None, None, 'need >=2 groups with n>=2'
    try:
        from scipy import stats
        w, p = stats.levene(*groups, center='median')
        return finite(w), finite(p), None
    except Exception as exc:  # noqa: BLE001
        return None, None, 'scipy unavailable: ' + type(exc).__name__


def quant(v, p):
    v = sorted(v)
    h = (len(v) - 1) * p
    lo, hi = int(math.floor(h)), int(math.ceil(h))
    return v[lo] + (h - lo) * (v[hi] - v[lo])


def qq_plot(groups, y, unit, d):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    matplotlib.rcParams['svg.hashsalt'] = 'diagnose1'
    usable = [(g, sorted(v)) for g, v in groups.items() if len(v) >= 3]
    if usable:
        cols = 2 if len(usable) > 1 else 1
        rows = math.ceil(len(usable) / cols)
    else:
        cols, rows = 1, 1
    fig, axes = plt.subplots(rows, cols, figsize=(4.6 * cols, 3.6 * rows), squeeze=False)
    flat = [ax for row in axes for ax in row]
    if not usable:
        flat[0].text(0.5, 0.5, 'no group has n>=3', ha='center', va='center')
        flat[0].set_axis_off()
    for ax, (g, v) in zip(flat, usable):
        n = len(v)
        z = [ND.inv_cdf((i + 0.5) / n) for i in range(n)]
        ax.scatter(z, v, s=14, color='#225ea8', alpha=0.85)
        z25, z75 = ND.inv_cdf(0.25), ND.inv_cdf(0.75)
        q1, q3 = quant(v, 0.25), quant(v, 0.75)
        if z75 > z25:
            slope = (q3 - q1) / (z75 - z25)
            ax.plot([z[0], z[-1]], [q1 + slope * (z[0] - z25), q1 + slope * (z[-1] - z25)],
                    color='#d94801', lw=1.2)
        ax.set_title(g, fontsize=9)
        ax.set_xlabel('Theoretical normal quantile', fontsize=8)
        ax.set_ylabel(str(y) + ' (' + str(unit) + ')', fontsize=8)
        ax.tick_params(labelsize=7)
    for ax in flat[len(usable):]:
        ax.set_axis_off()
    fig.tight_layout()
    fig.savefig(d / 'qq.png', dpi=150, metadata={'Software': 'evidence-group-flow/diagnose'})
    fig.savefig(d / 'qq.svg', metadata={'Date': None, 'Creator': 'evidence-group-flow/diagnose'})
    plt.close(fig)


def main(argv):
    if len(argv) < 2:
        print('usage: diagnose.py RUN_DIR [--alpha 0.05]', file=sys.stderr)
        return 2
    d = Path(argv[1]).resolve()
    alpha = 0.05
    if '--alpha' in argv:
        alpha = float(argv[argv.index('--alpha') + 1])
    plan = load(d / 'plan.json')
    clean = load(d / 'clean.json')
    stats = load(d / 'statistics.json')
    keep = [r for r in clean if r.get('action') == 'keep']
    groups = {}
    for r in keep:
        groups.setdefault(r['group'], []).append(float(r['y']))
    unit, y = plan.get('unit', ''), plan.get('fields', {}).get('y', '')

    out_groups = {}
    for g, v in groups.items():
        skew, kurt = moments(v)
        w, p, note = shapiro(v)
        if p is None:
            flag = 'unavailable'
        else:
            flag = 'reject_normality' if p <= alpha else 'not_rejected'
        out_groups[str(g)] = {
            'n': len(v), 'mean': finite(sum(v) / len(v)),
            'sd': finite(stats[str(g)].get('sd')) if isinstance(stats, dict) and str(g) in stats else None,
            'skewness': skew, 'excess_kurtosis': kurt,
            'shapiro_w': w, 'shapiro_p': p, 'normality_at_alpha': flag,
            'note': note,
        }

    glist = list(groups.values())
    lw, lp, lnote = levene(glist)
    variances = [s ** 2 for s in (out_groups[g]['sd'] for g in out_groups) if s is not None]
    ratio = finite(max(variances) / min(variances)) if variances and min(variances) > 0 else None
    if lp is None:
        vflag = 'unavailable'
    else:
        vflag = 'heterogeneous' if lp <= alpha else 'not_rejected'
    variance = {'levene_stat': lw, 'levene_p': lp, 'variance_ratio_max_min': ratio,
                'variance_at_alpha': vflag, 'note': lnote}

    flags = [g['normality_at_alpha'] for g in out_groups.values()]
    rejected = sum(1 for f in flags if f == 'reject_normality')
    notes = [
        'Independence cannot be tested from the numbers alone; justify it from the collection design.',
        'Shapiro-Wilk is sensitive to tiny departures at large n; read it together with skewness, kurtosis and the Q-Q plot.',
        'Levene uses the median (Brown-Forsythe) and is computed once over all groups, not per pair.',
        'A non-significant test does not prove normality or equal variance.',
    ]
    if any(f == 'unavailable' for f in flags) or lp is None:
        notes.append('Some diagnostics were unavailable (small n or missing scipy); inspect qq.png before choosing a test.')
    if rejected and vflag == 'heterogeneous':
        rec = ('Some groups reject normality and variances differ: prefer a rank-based test (Kruskal-Wallis) '
               'for a location shift, or report Welch anyway only together with the diagnostic caveat; '
               'always report effect sizes and multiplicity control.')
    elif rejected:
        rec = ('At least one group rejects normality: the Welch t-test is still usable at moderate n by the CLT, '
               'but report the Shapiro/QQ evidence and consider a rank-based sensitivity analysis.')
    elif vflag == 'heterogeneous':
        rec = ('Normality is not rejected but variances differ: use Welch t-tests (independent design) with '
               'Holm correction, or a Welch ANOVA; do not pool variances.')
    else:
        rec = ('No diagnostic rejects normality or equal variance at alpha=%.2f: Welch t-tests remain valid; '
               'report the diagnostics as support rather than proof.' % alpha)

    diag = {
        'report': 'diagnostics-1',
        'case_id': plan.get('case_id'),
        'y': y, 'unit': unit, 'alpha': alpha,
        'n_eligible': len(keep), 'n_groups': len(groups),
        'groups': out_groups, 'variance': variance,
        'tests_rejected_normality': rejected,
        'recommendation': rec, 'notes': notes,
    }
    (d / 'diagnostics.json').write_text(json.dumps(diag, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')
    qq_plot(groups, y, unit, d)

    lines = ['# Statistical assumption diagnostics', '',
             '- case_id: `%s`' % plan.get('case_id'), '- variable: `%s` (%s)' % (y, unit),
             '- eligible rows: %d; groups: %d; alpha: %.2f' % (len(keep), len(groups), alpha), '',
             '| group | n | skewness | excess kurtosis | Shapiro W | p | verdict |',
             '|-|-|-|-|-|-|-|']
    for g, o in out_groups.items():
        lines.append('| %s | %d | %s | %s | %s | %s | %s |' % (
            g, o['n'], fmt(o['skewness']), fmt(o['excess_kurtosis']),
            fmt(o['shapiro_w']), fmt(o['shapiro_p']), o['normality_at_alpha']))
    lines += ['', 'Variance: Levene W=%s, p=%s, max/min variance ratio=%s, verdict=`%s`.' % (
        fmt(lw), fmt(lp), fmt(ratio), vflag), '',
        'Recommendation: ' + rec, '', 'Q-Q plot: `qq.png` / `qq.svg`.', '', 'Notes:']
    lines += ['- ' + n for n in notes]
    (d / 'diagnostics.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print('DIAGNOSED groups=%d norm_rejected=%d variance=%s' % (len(groups), rejected, vflag))
    return 0


def fmt(x):
    return 'n/a' if x is None else ('%.4g' % x)


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))