#!/usr/bin/env python3
"""Draft a plan.json + field dictionary from an unseen CSV/SQLite source.

Usage:
  python3 -B autoplan.py SOURCE --out DIR [--table T | --sql Q] [--group COL]
      [--id COL] [--y COL ...] [--unit UNIT] [--case-id ID] [--samples 3]

The draft is a starting point for the Agent, not an oracle: guessed roles and
placeholder unit/bounds are listed in `needs_confirm`. The Agent must read
task.md / the data dictionary and confirm them before running flow.py.
Writes autoplan.json, plan.draft.json and field_dictionary.md into DIR.
"""
import argparse, json, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import flow  # noqa: E402

COMMON_MISSING = ['', 'NA', 'N/A', 'NaN', 'nan', 'null', 'NULL']
CENSORED_HINTS = {'ND', '<LOD', 'LOD', 'BDL', '<DL', 'DL', 'NC'}
NAME_LIKE = re.compile(r'(?:^|_)(id|sample|code|key|record|subject|patient|no|num)(?:$|_)', re.I)
GROUP_LIKE = re.compile(r'(?:^|_)(group|grp|arm|class|treatment|trt|batch|site|category|label)(?:$|_)', re.I)
TRANS = str.maketrans({'−': '-', '－': '-', '–': '-', '．': '.', '＋': '+',
                       '０': '0', '１': '1', '２': '2', '３': '3', '４': '4',
                       '５': '5', '６': '6', '７': '7', '８': '8', '９': '9'})


def dump(p, x):
    Path(p).write_text(json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def num(v, missing, censored):
    s = '' if v is None else str(v).strip()
    if s in missing or s in censored or s == '':
        return None
    try:
        t = s.translate(TRANS)
        if t.count(',') == 1 and t.replace(',', '').replace('+', '').replace('-', '').isdigit():
            t = t.replace(',', '.')
        x = float(t)
        return x if x == x and abs(x) != float('inf') else None
    except ValueError:
        return None


def quant(v, p):
    v = sorted(v)
    h = (len(v) - 1) * p
    lo, hi = int(h), min(len(v) - 1, int(h) + (0 if h == int(h) else 1))
    return v[lo] + (h - lo) * (v[hi] - v[lo])


def slug(name, used):
    s = re.sub(r'[^0-9a-zA-Z]+', '_', str(name)).strip('_').lower() or 'endpoint'
    base, k = s, 2
    while s in used:
        s = '%s_%d' % (base, k)
        k += 1
    used.add(s)
    return s


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('source')
    ap.add_argument('--out', required=True)
    ap.add_argument('--table')
    ap.add_argument('--sql')
    ap.add_argument('--encoding')
    ap.add_argument('--delimiter')
    ap.add_argument('--group')
    ap.add_argument('--id')
    ap.add_argument('--y', action='append')
    ap.add_argument('--unit')
    ap.add_argument('--case-id')
    ap.add_argument('--samples', type=int, default=3)
    a = ap.parse_args(argv[1:])

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    src = Path(a.source).resolve()
    conf = {}
    for k in ('table', 'sql', 'encoding', 'delimiter'):
        if getattr(a, k) is not None:
            conf[k] = getattr(a, k)
    meta, raw = flow.read(src, conf)
    cols = meta['columns']
    n = len(raw)
    vals = {c: ['' if r.get(c) is None else str(r.get(c)).strip() for r in raw] for c in cols}
    present = {t for c in cols for t in vals[c]}
    missing = [t for t in COMMON_MISSING if t == '' or t in present]
    censored = sorted(t for t in present if t in CENSORED_HINTS and t not in missing)

    profiles = {}
    numeric = {}
    for c in cols:
        arr = vals[c]
        nums = [num(v, set(missing), set(censored)) for v in arr]
        nums = [x for x in nums if x is not None]
        nonblank = [v for v in arr if v != '']
        effective = [v for v in arr if v not in missing]
        uniq = len(set(nonblank))
        prof = {
            'nonblank': len(nonblank), 'unique': uniq,
            'numeric_count': len(nums),
            'numeric_rate_nonblank': round(len(nums) / len(effective), 4) if effective else 0.0,
            'examples': list(dict.fromkeys(x for x in nonblank if x not in missing and x not in censored))[:a.samples],
        }
        if nums:
            prof.update(min=min(nums), q1=quant(nums, 0.25), median=quant(nums, 0.5),
                        q3=quant(nums, 0.75), max=max(nums))
        if GROUP_LIKE.search(c) and c != (a.id or '') and 2 <= uniq <= 30 and uniq < len(nonblank):
            prof['kind'] = 'categorical'
        elif NAME_LIKE.search(c) and c != (a.group or '') and uniq >= max(2, 0.8 * len(nonblank)):
            prof['kind'] = 'identifier'
        elif len(nums) >= 3 and prof['numeric_rate_nonblank'] >= 0.8:
            prof['kind'] = 'numeric'
        elif uniq == len(nonblank) and len(nonblank) == n:
            prof['kind'] = 'identifier'
        elif 2 <= uniq <= 30 and uniq < len(nonblank):
            prof['kind'] = 'categorical'
        else:
            prof['kind'] = 'text'
        profiles[c] = prof
        numeric[c] = nums

    needs = []
    # group role
    group = a.group
    if group is None:
        cand = [c for c in cols if profiles[c]['kind'] == 'categorical'
                and 2 <= profiles[c]['unique'] <= 20]
        if cand:
            group = cand[0]
            needs.append('group column guessed as %r; confirm against task.md/data dictionary' % group)
        else:
            needs.append('no categorical group column found; pass --group explicitly')
    elif group not in cols:
        raise SystemExit('group column absent: ' + group)

    # id role
    idcol = a.id
    if idcol is None:
        cand = [c for c in cols if c != group and profiles[c]['kind'] == 'identifier']
        idcol = cand[0] if cand else None
        if idcol and profiles[idcol]['unique'] == profiles[idcol]['nonblank']:
            needs.append('id column guessed as %r (all values unique); confirm' % idcol)
        elif idcol:
            needs.append('id column guessed as %r by name, but values repeat; duplicate/conflict rules will apply — confirm' % idcol)
        else:
            needs.append('no unique id column; flow will use 1-based row numbers as id')
    elif idcol not in cols:
        raise SystemExit('id column absent: ' + idcol)

    # endpoints
    ys = a.y or [c for c in cols if c not in (group, idcol) and profiles[c]['kind'] == 'numeric']
    for y in ys:
        if y not in cols:
            raise SystemExit('y column absent: ' + y)
        if y in (group, idcol):
            raise SystemExit('y column overlaps group/id: ' + y)
    if not ys:
        needs.append('no numeric endpoint column found; pass --y explicitly')

    used = set()
    endpoints = []
    for y in ys:
        endpoints.append({
            'name': slug(y, used), 'y': y,
            'unit': a.unit or 'REPLACE_ME_UNIT',
            'bounds': [None, None],
            'basis': 'autoplan draft: confirm unit, bounds and basis from the data dictionary',
        })
    if not a.unit:
        needs.append('unit is a placeholder REPLACE_ME_UNIT; replace it from the data dictionary')
    needs += [
        'bounds are open [null,null]; set physical bounds if the dictionary defines them',
        'basis text must state the inclusion rule and data version before running',
        'task.md may require a different endpoint or grouping; read it before using this draft',
    ]
    if censored:
        needs.append('censored-like tokens found and listed as censored: %s; verify' % ', '.join(censored))

    case_id = a.case_id or src.stem
    base = {'case_id': case_id, 'source': str(src), 'fields': {'id': idcol, 'group': group}}
    for k in ('table', 'sql', 'encoding', 'delimiter'):
        if k in conf:
            base[k] = conf[k]
    base.update(missing=missing, censored=censored, factor=1, independent=False, welch=False)
    if len(endpoints) == 1:
        ep = endpoints[0]
        draft = dict(base)
        draft['fields'] = {'id': idcol, 'group': group, 'y': ep['y']}
        for k in ('unit', 'bounds', 'basis'):
            draft[k] = ep[k]
    else:
        draft = dict(base)
        draft['endpoints'] = endpoints
        if a.unit:
            draft['unit'] = a.unit

    report = {
        'report': 'autoplan-1', 'source': str(src), 'source_sha256': meta['source_sha256'],
        'n_rows': n, 'columns': cols, 'profiles': profiles,
        'sql': meta.get('sql'), 'ddl': meta.get('ddl'),
        'missing_tokens': missing, 'censored_tokens': censored,
        'proposed': {'id': idcol, 'group': group, 'endpoints': [e['y'] for e in endpoints]},
        'needs_confirm': needs,
        'mode': 'single' if len(endpoints) == 1 else 'batch',
    }
    dump(out / 'autoplan.json', report)
    dump(out / 'plan.draft.json', draft)

    md = ['# Field dictionary (autoplan draft)', '',
          '- source: `%s`' % src.name, '- rows: %d' % n,
          '- proposed id: `%s`; group: `%s`; endpoints: %s' % (
              idcol, group, ', '.join('`%s`' % y for y in ys) or 'none'), '',
          '| column | kind | nonblank | numeric rate | unique | min | q1 | median | q3 | max | examples |',
          '|-|-|-|-|-|-|-|-|-|-|-|']
    f = lambda x: '' if x is None else ('%.4g' % x)  # noqa: E731
    for c in cols:
        p = profiles[c]
        md.append('| %s | %s | %d | %.2f | %d | %s | %s | %s | %s | %s | %s |' % (
            c, p['kind'], p['nonblank'], p['numeric_rate_nonblank'], p['unique'],
            f(p.get('min')), f(p.get('q1')), f(p.get('median')), f(p.get('q3')), f(p.get('max')),
            '; '.join(p['examples'])))
    md += ['', '## Needs confirmation before running', ''] + ['- ' + x for x in needs]
    (out / 'field_dictionary.md').write_text('\n'.join(md) + '\n', encoding='utf8')
    print('AUTOPLAN rows=%d columns=%d endpoints=%d mode=%s' % (n, len(cols), len(ys), report['mode']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))