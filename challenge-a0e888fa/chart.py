"""Two audit charts for aggregate QC v3: missing-rate bar and same-unit bounds strip.
Usage: python3 chart.py QUALITY_JSON ALL_CSV OUT_DIR   (stdlib only, deterministic)
"""
import csv, hashlib, json, html, sys
from decimal import Decimal as D
from pathlib import Path

W = 720
LEFT = 190
BAR = 16
GAP = 8
PAD_T, PAD_B = 46, 26

def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"))

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def esc(s):
    return html.escape(str(s), quote=True)

def txt_w(s, size=12):
    return sum(size * (1.0 if ord(ch) > 127 else 0.56) for ch in str(s))

def missing_svg(report):
    items = []
    seen = set()
    for sec in ("metrics", "fields"):
        for name, d in sorted(report.get(sec, {}).items()):
            m = d.get("missing", {})
            sig = (int(m.get("count", 0)), int(m.get("denominator", 0)))
            if sec == "fields" and (name, sig) in seen:
                continue  # wide layout: field row repeats the metric row, keep one bar
            seen.add((name, sig))
            items.append(dict(scope=sec, name=name, count=sig[0], denominator=sig[1],
                              rate=m.get("rate")))
    plate = (report.get("n_input", report.get("records", 0)))
    h = PAD_T + max(1, len(items)) * (BAR + GAP) + PAD_B
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="missing rate by metric and field">',
           '<rect width="100%" height="100%" fill="#ffffff"/>',
           f'<text x="16" y="24" font-size="15" font-weight="600" fill="#111827">Missing rate by metric / field (denominator = per-scope input cells)</text>',
           f'<text x="16" y="40" font-size="11" fill="#6b7280">denominator from quality.json missing.denominator; records = {esc(plate)}</text>']
    bw = W - LEFT - 110
    for i, it in enumerate(items):
        y = PAD_T + i * (BAR + GAP)
        label = f"{it['scope']}:{it['name']}"
        rate = it["rate"] if isinstance(it["rate"], (int, float)) else None
        out.append(f'<text x="{LEFT - 10}" y="{y + BAR - 4}" font-size="12" text-anchor="end" fill="#1f2937">{esc(label)}</text>')
        out.append(f'<rect x="{LEFT}" y="{y}" width="{bw}" height="{BAR}" fill="#f3f4f6" stroke="#d1d5db" stroke-width="0.5"/>')
        if rate is not None and rate > 0:
            out.append(f'<rect x="{LEFT}" y="{y}" width="{max(1.0, bw * min(rate, 1.0)):.1f}" height="{BAR}" fill="#dc2626"/>')
        val = "n/a (n=0)" if rate is None else f"{rate * 100:.1f}% ({it['count']}/{it['denominator']})"
        out.append(f'<text x="{LEFT + bw + 8}" y="{y + BAR - 4}" font-size="11" fill="#374151">{esc(val)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n", items

def bounds_data(rows, report):
    """Kept numeric values per metric, in the target unit (qc_unit), from all.csv."""
    data = {}
    for r in rows:
        metric = r.get("qc_metric", "")
        if r.get("qc_action") != "keep" or not r.get("qc_value", "").strip():
            continue
        try:
            v = float(D(r["qc_value"].strip()))
        except Exception:
            continue
        data.setdefault(metric, []).append(v)
    return {k: sorted(v) for k, v in data.items()}

def bounds_svg(values, rules, report):
    metrics = rules.get("metrics", {})
    names = sorted(values)
    for k in metrics:
        if k not in names:
            names.append(k)
    row_h = 46
    top = 58
    h = top + max(1, len(names)) * row_h + 18
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="retained values against rule bounds">',
           '<rect width="100%" height="100%" fill="#ffffff"/>',
           '<text x="16" y="24" font-size="15" font-weight="600" fill="#111827">Retained values (qc_action=keep) against rule bounds, target unit</text>',
           '<text x="16" y="40" font-size="11" fill="#6b7280">grey ticks = kept cells; red = min/max hard bounds; amber = warn bounds; n shown per row</text>']
    notes = []
    for i, name in enumerate(names):
        vals = values.get(name, [])
        rule = metrics.get(name, {})
        y = top + i * row_h
        lo = hi = None
        cand = list(vals)
        for key in ("min", "max", "warn_min", "warn_max"):
            if rule.get(key) not in (None, ""):
                try:
                    cand.append(float(rule[key]))
                except Exception:
                    pass
        if cand:
            lo, hi = min(cand), max(cand)
        out.append(f'<text x="16" y="{y + 18}" font-size="12" fill="#1f2937">{esc(name)}</text>')
        out.append(f'<text x="16" y="{y + 33}" font-size="10" fill="#6b7280">n={len(vals)} {esc(report.get("metrics", {}).get(name, {}).get("n", ""))}</text>' if name in report.get("metrics", {}) else f'<text x="16" y="{y + 33}" font-size="10" fill="#6b7280">n={len(vals)}</text>')
        span = (hi - lo) if (lo is not None and hi is not None and hi > lo) else None
        x0, x1 = LEFT, W - 60
        out.append(f'<line x1="{x0}" y1="{y + 28}" x2="{x1}" y2="{y + 28}" stroke="#d1d5db" stroke-width="1"/>')
        if span is None:
            out.append(f'<text x="{x0 + 8}" y="{y + 42}" font-size="10" fill="#6b7280">no numeric extent to plot</text>')
            notes.append(dict(metric=name, skipped="no numeric extent"))
            continue
        def X(v):
            return x0 + (v - lo) / span * (x1 - x0)
        for key, color in (("min", "#dc2626"), ("max", "#dc2626"), ("warn_min", "#d97706"), ("warn_max", "#d97706")):
            if rule.get(key) not in (None, ""):
                try:
                    bx = X(float(rule[key]))
                except Exception:
                    continue
                out.append(f'<line x1="{bx:.1f}" y1="{y + 4}" x2="{bx:.1f}" y2="{y + 28}" stroke="{color}" stroke-width="1.2" stroke-dasharray="4 3"/>')
        for v in vals:
            out.append(f'<line x1="{X(v):.1f}" y1="{y + 14}" x2="{X(v):.1f}" y2="{y + 28}" stroke="#6b7280" stroke-width="1"/>')
        out.append(f'<text x="{x0}" y="{y + 42}" font-size="10" fill="#374151">{lo:.6g}</text>')
        out.append(f'<text x="{x1}" y="{y + 42}" font-size="10" text-anchor="end" fill="#374151">{hi:.6g}</text>')
        notes.append(dict(metric=name, n=len(vals), extent=[lo, hi]))
    out.append("</svg>")
    return "\n".join(out) + "\n", notes

def run(qpath, allpath, out):
    qpath, allpath, out = Path(qpath), Path(allpath), Path(out)
    report = load(qpath)
    rules = load(allpath.with_name("rules.json"))
    rows = list(csv.DictReader(allpath.open(encoding="utf8", newline="")))
    out.mkdir(parents=True, exist_ok=True)
    ms, items = missing_svg(report)
    (out / "missing_rate.svg").write_text(ms, encoding="utf8")
    values = bounds_data(rows, report)
    bs, notes = bounds_svg(values, rules, report)
    (out / "bounds.svg").write_text(bs, encoding="utf8")
    meta = dict(
        charts=[
            dict(file="missing_rate.svg", kind="bar",
                 choice="missing rate bar: same denominator per scope, bar length = missing.count / missing.denominator",
                 denominator="quality.json metrics/fields[*].missing", items=items),
            dict(file="bounds.svg", kind="strip",
                 choice="same-unit strip: qc_value already converted to target unit, so one axis per metric is commensurable",
                 unit="qc_unit (target unit)", rows=notes),
        ],
        source=dict(quality_sha256=sha(qpath), all_sha256=sha(allpath)),
        kept_rows=len(rows), no_nan=True)
    (out / "chart.json").write_text(json.dumps(meta, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf8")
    print("charts", "missing_rate.svg", len(items), "bounds.svg", len(notes))

if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("python3 chart.py QUALITY_JSON ALL_CSV OUT_DIR")
    run(*sys.argv[1:])