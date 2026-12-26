#!/usr/bin/env python3
"""v3 benchmark: baseline naive plots vs panels / heatmap / scatter pipelines.

No model calls. Run: python3 scripts/bench_v3.py --out <dir>
"""
import argparse
import csv
import hashlib
import json
import math
import random
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PANELS = ROOT / "panels.py"
VPANELS = ROOT / "verify_panels.py"
HEAT = ROOT / "heatmap.py"
VHEAT = ROOT / "verify_heatmap.py"
SCAT = ROOT / "scatter.py"
VSCAT = ROOT / "verify_scatter.py"
PROFILE = ROOT / "profile_data.py"


def run_tool(cmd, cwd):
    t0 = time.time()
    p = subprocess.run([sys.executable, "-B"] + [str(x) for x in cmd], cwd=cwd,
                       capture_output=True, text=True)
    return dict(rc=p.returncode, secs=round(time.time() - t0, 3),
                out=(p.stdout or "").strip(), err=(p.stderr or "").strip()[-1200:])


def gj(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def quantile(vals, probs):
    s = sorted(vals); n = len(s)
    out = []
    for p in probs:
        h = (n - 1) * p
        lo, hi = math.floor(h), math.ceil(h)
        out.append(s[lo] + (s[hi] - s[lo]) * (h - lo))
    return out


def pearson(x, y):
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(sxx * syy)


def ranks(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    out = [0.0] * len(v); i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = avg
        i = j + 1
    return out


def holm(pairs):
    valid = sorted([(k, p) for k, p in pairs if p is not None], key=lambda z: z[1])
    out, prev, m = {}, 0.0, len(valid)
    for i, (k, p) in enumerate(valid):
        prev = max(prev, min(1.0, p * (m - i)))
        out[k] = prev
    return out


# ------------------------------------------------------------------ fixtures

def make_wide(out):
    out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(11)
    rows = []
    for i in range(1, 91):
        g = ["A", "B", "C"][(i - 1) % 3]
        shift = {"A": 0, "B": 1.2, "C": 2.0}[g]
        rows.append([f"S{i:03d}", g,
                     round(5 + shift + rnd.gauss(0, 1.0), 3),
                     round(8 + shift + rnd.gauss(0, 1.5), 3),
                     round(4 + .4 * shift + rnd.gauss(0, .7), 3),
                     round(12 + 2 * shift + rnd.gauss(0, 2.0), 3)])
    # injected faults (row numbers kept fixed for later assertions)
    rows[3][2] = "NA"          # m1 missing
    rows[7][3] = ""            # m2 missing
    rows[11][4] = "#ERR"       # m3 malformed
    rows[15][5] = "0"          # m4 non-positive on log
    rows[19][3] = "-2"         # m2 below min
    rows[49][4] = "30"         # m3 IQR extreme kept
    rows[59][3] = "?"          # m2 missing code
    rows.append(list(rows[28]))  # exact duplicate row
    rows.append(["S091", "Unmapped", 5.0, 8.0, 4.0, 12.0])
    with (out / "wide_iris.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f); w.writerow(["specimen", "group", "m1", "m2", "m3", "m4"]); w.writerows(rows)
    cfg = dict(source="synthetic wide_iris.csv (v3 bench, not a platform case)",
               title="Four measurements by group", kind="panels", id="specimen",
               group="group", groups=["A", "B", "C"],
               measures=[dict(name="m1", label="Marker one", unit="mmol/L", min=0),
                         dict(name="m2", label="Marker two", unit="mg/L", min=1),
                         dict(name="m3", label="Marker three", unit="a.u."),
                         dict(name="m4", label="Marker four", unit="U/L", min=0, scale="log")],
               missing=["", "NA", "?"], dedup="equal_first", width_mm=183, dpi=450, font="DejaVu Sans")
    (out / "wide_iris.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")
    return len(rows), cfg


def make_corr(out):
    out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(22)
    rows = []
    for i in range(1, 71):
        x1 = rnd.uniform(1, 5)
        x2 = rnd.uniform(0, 4)
        x3 = rnd.uniform(2, 8)
        x4 = rnd.uniform(-2, 2)
        v1 = x1 + rnd.gauss(0, .15)
        v2 = .8 * x1 + rnd.gauss(0, .5)
        v3 = -.6 * x1 + .5 * x2 + rnd.gauss(0, .4)
        v4 = (x1 - 3) ** 2 + rnd.gauss(0, .12)   # nonlinear: |r - rho| > .15 with v1
        v5 = x2 + rnd.gauss(0, .3)
        v6 = x3 + rnd.gauss(0, .5)
        v7 = x4 + rnd.gauss(0, .4)
        rows.append([f"R{i:03d}"] + [round(v, 3) for v in (v1, v2, v3, v4, v5, v6, v7)] + [1.0])
    rows[0][4] = "40"    # v4 outlier => |Pearson r - Spearman rho| > 0.15
    rows[4][1] = ""      # v1 missing
    rows[9][2] = "NA"    # v2 missing
    rows[14][3] = "?"    # v3 missing
    rows[19][4] = ""     # v4 missing
    rows[6][5] = "#ERR"  # v5 malformed
    rows.append(list(rows[29]))  # exact duplicate row
    with (out / "wine_corr.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["id", "v1", "v2", "v3", "v4", "v5", "v6", "v7", "const"]); w.writerows(rows)
    cfg = dict(source="synthetic wine_corr.csv (v3 bench, not a platform case)",
               title="Pairwise correlations among eight variables", kind="heatmap",
               measures=["v1", "v2", "v3", "v4", "v5", "v6", "v7", "const"],
               labels={f"v{i}": f"Variable {i}" for i in range(1, 8)} | {"const": "Constant"},
               layout="lower", method="pearson", secondary="spearman", annotate=True,
               missing=["", "NA", "?"], dedup="review", width_mm=183, height_mm=170,
               dpi=450, font="DejaVu Sans")
    (out / "wine_corr.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")
    return len(rows), cfg


def make_scatter(out):
    out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(33)
    ages = [1, 3, 7, 14, 28, 56, 90, 180, 360]
    rows = []
    for i in range(1, 121):
        a = ages[(i - 1) % len(ages)]
        y = 10 + 17 * math.log10(a) + rnd.gauss(0, 5)
        rows.append([f"X{i:03d}", a, round(y, 3)])
    rows[4][1] = "NA"
    rows[9][1] = "-5"
    rows[14][2] = ""
    rows[19][1] = "1000"
    rows[29][2] = "150"      # extreme but finite/in-range
    rows.append(list(rows[24]))  # exact duplicate retained under review
    with (out / "concrete_xy.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f); w.writerow(["record", "age_day", "strength_mpa"]); w.writerows(rows)
    cfg = dict(source="synthetic concrete_xy.csv (v3 bench, not a platform case)",
               title="Strength versus curing age", kind="scatter", group=None,
               groups=["All observations"], x="age_day", xlabel="Curing age", xunit="day",
               xscale="log", y="strength_mpa", ylabel="Strength", yunit="MPa",
               yscale="linear", xmin=0, xmax=365, ymin=0, trend="ols",
               missing=["", "NA", "?"], dedup="review", width_mm=89, height_mm=82,
               dpi=450, font="DejaVu Sans")
    (out / "concrete_xy.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")
    return len(rows), cfg


# ------------------------------------------------------------------ naive baselines

def baseline_panels(src, work):
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    vals = []
    with src.open(newline="", encoding="utf8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            try:
                vals.append((i, float(r["m1"])))
            except (TypeError, ValueError):
                continue
    plt.figure()
    plt.scatter([a for a, _ in vals], [b for _, b in vals], s=10, c="#1f77b4")
    plt.savefig(work / "figure.png", dpi=100)
    plt.close()
    return time.time() - t0


def baseline_heat(src, work):
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    cols = [f"v{i}" for i in range(1, 8)] + ["const"]
    data = {c: [] for c in cols}
    with src.open(newline="", encoding="utf8") as f:
        for r in csv.DictReader(f):
            for c in cols:
                try:
                    data[c].append(float(r[c]))
                except (TypeError, ValueError):
                    data[c].append(float("nan"))
    arr = np.array([data[c] for c in cols], dtype=float)
    with np.errstate(all="ignore"):
        corr = np.corrcoef(arr)
    plt.figure()
    plt.imshow(corr, vmin=-1, vmax=1, cmap="coolwarm")
    plt.savefig(work / "figure.png", dpi=100)
    plt.close()
    return time.time() - t0


def baseline_scatter(src, work):
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    xs, ys = [], []
    with src.open(newline="", encoding="utf8") as f:
        for r in csv.DictReader(f):
            try:
                x, y = float(r["age_day"]), float(r["strength_mpa"])
                if x > 0:
                    xs.append(x); ys.append(y)
            except (TypeError, ValueError):
                continue
    plt.figure()
    plt.scatter(xs, ys, s=10, c="#1f77b4")
    plt.savefig(work / "figure.png", dpi=100)
    plt.close()
    return time.time() - t0


def baseline_det(base_fn, src, work, fname="figure.png"):
    a, b = work / "b1", work / "b2"
    secs = base_fn(src, a)
    base_fn(src, b)
    same = (a / fname).exists() and (b / fname).exists() and \
           (a / fname).read_bytes() == (b / fname).read_bytes()
    return round(secs, 3), same


# ------------------------------------------------------------------ check helpers

def check_panels(src, cfg, run, work):
    d = work / "skill" / "run1"
    rows = gj(d / "rows.json")
    m = gj(d / "mapping.json")
    cap = (d / "caption.txt").read_text(encoding="utf8")
    checks = {}
    checks["p1_workorder_units"] = (cfg["title"] in cap and cfg["source"] in cap
                                    and all(f"{x['label']} ({x['unit']})" in cap for x in cfg["measures"]))
    by_row = {r["row"]: r for r in rows}
    checks["p2_cleaning_accounted"] = (
        len(rows) == 92
        and by_row[4]["values"]["m1"]["status"] == "missing"
        and by_row[8]["values"]["m2"]["status"] == "missing"
        and by_row[12]["values"]["m3"]["status"] == "parse"
        and by_row[16]["values"]["m4"]["status"] == "nonpositive_log"
        and by_row[20]["values"]["m2"]["status"] == "below_min"
        and by_row[60]["values"]["m2"]["status"] == "missing"
        and by_row[91]["action"] == "exclude" and "duplicate_equal_first" in by_row[91]["reasons"]
        and by_row[92]["action"] == "exclude" and "unmapped_group" in by_row[92]["reasons"]
        and any("m3:IQR_keep" in r["flags"] for r in rows)
    )
    kept = {r["row"] for r in rows if r["action"] == "keep"}
    mapped = set()
    for p in m["panels"]:
        for g in cfg["groups"]:
            mapped |= set(p["rows_by_group"][g])
    checks["p3_per_row_trace"] = mapped <= kept and mapped == {
        r["row"] for r in rows if r["action"] == "keep"
        and any(v["status"] == "ok" for v in r["values"].values())}
    checks["p4_marks_match_source"] = run["rc"] == 0 and "verified" in run["out"]
    ok = True
    for pi, p in enumerate(m["panels"]):
        for g in cfg["groups"]:
            vals = [r["values"][cfg["measures"][pi]["name"]]["value"] for r in rows
                    if r["row"] in p["rows_by_group"][g]]
            if vals:
                ref = quantile(vals, [.25, .5, .75])
                got = p["q_by_group"][g]
                if got is None or any(abs(a - b) > 1e-9 for a, b in zip(got, ref)):
                    ok = False
    checks["p5_summary_quantiles"] = ok
    checks["p6_panel_labels_units"] = (len(m["panels"]) == 4
                                       and all(p["letter"] == "ABCD"[i] for i, p in enumerate(m["panels"]))
                                       and all(f"{p['label']} ({p['unit']}):" in cap for p in m["panels"]))
    # exports
    dpi = 0
    try:
        from PIL import Image
        with Image.open(d / "figure.png") as im:
            dpi = im.info["dpi"][0]
    except Exception:
        pass
    pdf = (d / "figure.pdf").read_bytes() if (d / "figure.pdf").exists() else b""
    checks["p7_pub_exports"] = (all((d / x).exists() for x in ("figure.svg", "figure.pdf", "figure.png", "gray.png"))
                                and dpi >= 300 and b"/FontFile2" in pdf and b"/Type3" not in pdf
                                and "<svg" in (d / "figure.svg").read_text(encoding="utf8")[:500])
    try:
        from PIL import Image
        with Image.open(d / "gray.png") as im:
            mode = im.mode
    except Exception:
        mode = None
    acc = gj(d / "accessibility.json") if (d / "accessibility.json").exists() else {}
    checks["p8_grayscale_access"] = (mode == "L" and acc.get("checks", {}).get("markers_distinct") is True
                                     and "min_pairwise_grayscale_luminance" in acc)
    checks["p9_caption_meaning"] = ("not confidence intervals or error bars" in cap
                                    and "Q1-Q3" in cap and "92 records" in cap
                                    and f"{m['n_excluded']} not plotted" in cap
                                    and "1 exact duplicate rows dropped (first copy kept)" in cap)
    # rerun
    rr = run_cmd(work)
    checks["p10_rerun_deterministic"] = rr["rc"] == 0 and rr["same"]
    return checks


def run_cmd(work):
    out2 = work / "skill2"
    cfg_path = work / "wide_iris.json"
    src = work / "wide_iris.csv"
    p = subprocess.run([sys.executable, "-B", str(PANELS), str(src), str(cfg_path), "run1"],
                       cwd=out2, capture_output=True, text=True) if out2.mkdir(parents=True, exist_ok=True) is None else None
    same = True
    for f in ("figure.svg", "figure.png", "mapping.json", "rows.json", "caption.txt"):
        a, b = work / "skill" / "run1" / f, out2 / "run1" / f
        if not (a.exists() and b.exists() and a.read_bytes() == b.read_bytes()):
            same = False
    return dict(rc=p.returncode, same=same, err=(p.stderr or "")[-300:])


def check_heat(src, cfg, run, work):
    d = work / "skill" / "run1"
    rows = gj(d / "rows.json")
    m = gj(d / "mapping.json")
    cap = (d / "caption.txt").read_text(encoding="utf8")
    with (d / "correlations.csv").open(encoding="utf8") as f:
        cr = list(csv.DictReader(f))
    by_pair = {(r["var1"], r["var2"]): r for r in cr}
    checks = {}
    checks["h1_workorder_labels"] = (cfg["title"] in cap and cfg["source"] in cap
                                     and len(m["variables"]) == 8 and len(cr) == 28)
    checks["h2_cleaning_accounted"] = (len(rows) == 71
                                       and rows[4]["values"]["v1"]["status"] == "missing"
                                       and rows[9]["values"]["v2"]["status"] == "missing"
                                       and rows[14]["values"]["v3"]["status"] == "missing"
                                       and rows[19]["values"]["v4"]["status"] == "missing"
                                       and rows[6]["values"]["v5"]["status"] == "parse"
                                       and rows[70]["action"] == "keep"
                                       and "duplicate_row_review" in rows[70]["flags"]
                                       and m["n_excluded"] == 0)
    # independent clean and pairwise n
    with src.open(newline="", encoding="utf8") as f:
        raw = list(csv.DictReader(f))
    def val(r, c):
        s = str(r[c]).strip()
        if s in ("", "NA", "?"):
            return None
        try:
            return float(s)
        except ValueError:
            return None
    ok_n, nset = True, set()
    for (a, b), rec in by_pair.items():
        xs = [(val(r, a), val(r, b)) for r in raw]
        n = sum(1 for x, y in xs if x is not None and y is not None)
        nset.add(n)
        if int(rec["n"]) != n:
            ok_n = False
    checks["h3_pairwise_n"] = ok_n and len(nset) >= 3
    ok_r, r_ps = True, []
    for (a, b), rec in by_pair.items():
        xs = [(val(r, a), val(r, b)) for r in raw]
        x = [u for u, v in xs if u is not None and v is not None]
        y = [v for u, v in xs if u is not None and v is not None]
        r = pearson(x, y)
        rho = pearson(ranks(x), ranks(y)) if r is not None else None
        r_ps.append(((a, b), None if rec["p"] == "" else float(rec["p"]), r))
        if (r is None) != (rec["pearson_r"] == ""):
            ok_r = False
        elif r is not None and abs(r - float(rec["pearson_r"])) > 1e-8:
            ok_r = False
        if rho is not None and abs(rho - float(rec["spearman_rho"])) > 1e-8:
            ok_r = False
    # verify Holm independently for p-values present (p=0 stays 0; tiny underflow not expected here)
    hp = holm([(k, 0.0 if p <= 1e-300 else p) for k, p, _ in r_ps if p is not None])
    ok_h = True
    for rec in cr:
        if rec["p"] != "":
            k = (rec["var1"], rec["var2"])
            if abs(float(rec["holm_p"]) - hp[k]) > 1e-6:
                ok_h = False
        if rec["ci_low"] != "":
            if not (float(rec["ci_low"]) <= float(rec["pearson_r"]) <= float(rec["ci_high"])):
                ok_h = False
    checks["h4_r_ci_holm"] = ok_r and ok_h
    svg = (d / "figure.svg").read_text(encoding="utf8")
    checks["h5_fixed_scale_colorbar"] = (m["vmin"] == -1.0 and m["vmax"] == 1.0
                                         and len(m["cmap_colors"]) == 3
                                         and 'id="colorbar"' in svg and "fixed from -1 to +1" in cap)
    cells = m["cells"]
    expected = 8 * 9 // 2
    checks["h6_annotations_cells"] = (run["rc"] == 0 and "verified" in run["out"]
                                      and len(cells) == expected
                                      and all(f'id="celltext-{c["row"]}-{c["col"]}"' in svg for c in cells)
                                      and all(c["text"] == ("n/a" if c["r"] is None else f"{c['r']:+.2f}") for c in cells)
                                      and any(c["r"] is None for c in cells)
                                      and all(c["text"] == "+1.00" for c in cells if c["row"] == c["col"] and c["r"] == 1.0))
    nl = by_pair[("v1", "v4")]
    checks["h7_flag_nonlinearity"] = (nl["warnings"] != "" and "|r-rho|>0.15" in nl["warnings"]
                                      and m["flagged_pairs"] >= 1 and "pairs carry a dot flag" in cap
                                      and any(c["flag"] for c in cells))
    checks["h8_caption_methods"] = ("Pairwise-complete Pearson" in cap and "Spearman" in cap
                                    and "Holm-adjusted" in cap and "Pairwise n ranges" in cap
                                    and "Descriptive only" in cap and "correlation does not imply causation" in cap
                                    and "exact duplicate rows retained" in cap)
    try:
        from PIL import Image
        with Image.open(d / "figure.png") as im:
            dpi = im.info["dpi"][0]
        with Image.open(d / "gray.png") as im:
            gmode = im.mode
    except Exception:
        dpi, gmode = 0, None
    pdf = (d / "figure.pdf").read_bytes() if (d / "figure.pdf").exists() else b""
    acc = gj(d / "accessibility.json")
    checks["h9_exports_access"] = (dpi >= 300 and gmode == "L" and b"/FontFile2" in pdf
                                    and b"/Type3" not in pdf
                                    and acc["checks"]["signed_numeric_annotations"]
                                    and acc["checks"]["fixed_zero_centered_scale"])
    # rerun
    out2 = work / "skill2"
    out2.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([sys.executable, "-B", str(HEAT), str(src), str(work / "wine_corr.json"), "run1"],
                       cwd=out2, capture_output=True, text=True)
    same = all((work / "skill" / "run1" / f).read_bytes() == (out2 / "run1" / f).read_bytes()
               for f in ("figure.svg", "figure.png", "mapping.json", "rows.json", "caption.txt", "correlations.csv"))
    checks["h10_rerun_deterministic"] = p.returncode == 0 and same
    return checks


def check_scatter(src, cfg, run, work):
    d = work / "skill" / "run1"
    rows = gj(d / "rows.json")
    m = gj(d / "mapping.json")
    cap = (d / "caption.txt").read_text(encoding="utf8")
    svg = (d / "figure.svg").read_text(encoding="utf8")
    checks = {}
    checks["s1_workorder_axes"] = (cfg["title"] in cap and cfg["source"] in cap
                                   and "Curing age (day, log10 scale)" in cap
                                   and "Strength (MPa)" in cap)
    checks["s2_cleaning_log_guard"] = (len(rows) == 121
                                       and rows[4]["values"]["x"]["status"] == "missing"
                                       and rows[9]["values"]["x"]["status"] == "nonpositive_log"
                                       and rows[14]["values"]["y"]["status"] == "missing"
                                       and rows[19]["values"]["x"]["status"] == "above_max"
                                       and rows[120]["action"] == "keep"
                                       and "duplicate_row_review" in rows[120]["flags"])
    checks["s3_trace_verify"] = (run["rc"] == 0 and "verified" in run["out"]
                                 and m["n_plotted"] == 117 and m["n_excluded"] == 4
                                 and sum(g["n"] for g in m["groups"]) == 117)
    # independent OLS on log10 x
    pts = []
    for r in rows:
        if r["action"] == "keep" and r["values"]["x"]["status"] == "ok" and r["values"]["y"]["status"] == "ok":
            pts.append((r["values"]["x"]["value"], r["values"]["y"]["value"]))
    tx = [math.log10(x) for x, _ in pts]; ty = [y for _, y in pts]
    n = len(tx); mx, my = sum(tx) / n, sum(ty) / n
    sxx = sum((a - mx) ** 2 for a in tx); syy = sum((b - my) ** 2 for b in ty)
    sxy = sum((a - mx) * (b - my) for a, b in zip(tx, ty))
    slope = sxy / sxx; intercept = my - slope * mx
    r = sxy / math.sqrt(sxx * syy); r2 = r * r
    tr = m["trend_result"]
    ok = tr["status"] == "ok" and tr["n"] == n
    ok = ok and abs(tr["slope"] - slope) < 1e-8 and abs(tr["r2"] - r2) < 1e-8
    ok = ok and tr["slope_ci"][0] < slope < tr["slope_ci"][1]
    checks["s4_ols_stats"] = ok and f"R2 = {r2:.4f}" in cap and f"slope = {slope:.4g}" in cap
    band = svg[svg.find('id="trend-band"'):] if 'id="trend-band"' in svg else ""
    checks["s5_band_line_geometry"] = (run["rc"] == 0 and 'id="trend-line"' in svg
                                       and 'id="trend-band"' in svg and "fill-opacity: 0.13" in band)
    checks["s6_caption_meaning"] = ("95% CI of the mean response, not a prediction interval" in cap
                                    and "per log10 unit" in cap and "exact duplicate rows retained" in cap
                                    and "Descriptive only" in cap and "p < 0.001" in cap)
    try:
        from PIL import Image
        with Image.open(d / "figure.png") as im:
            dpi = im.info["dpi"][0]
        with Image.open(d / "gray.png") as im:
            gmode = im.mode
    except Exception:
        dpi, gmode = 0, None
    pdf = (d / "figure.pdf").read_bytes()
    acc = gj(d / "accessibility.json")
    checks["s7_exports_fonts"] = (all((d / f).exists() for f in ("figure.svg", "figure.pdf", "figure.png", "gray.png"))
                                  and dpi >= 300 and b"/FontFile2" in pdf and b"/Type3" not in pdf)
    checks["s8_accessibility"] = (gmode == "L" and acc["checks"]["markers_distinct"]
                                  and "min_pairwise_grayscale_luminance" in acc)
    out2 = work / "skill2"
    out2.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([sys.executable, "-B", str(SCAT), str(src), str(work / "concrete_xy.json"), "run1"],
                       cwd=out2, capture_output=True, text=True)
    same = all((work / "skill" / "run1" / f).read_bytes() == (out2 / "run1" / f).read_bytes()
               for f in ("figure.svg", "figure.png", "mapping.json", "rows.json", "caption.txt"))
    checks["s9_rerun_deterministic"] = p.returncode == 0 and same
    return checks


def tamper_check(kind, src, skill_out, verify, work):
    tdir = work / f"tamper_{kind}"
    if tdir.exists():
        shutil.rmtree(tdir)
    shutil.copytree(skill_out, tdir)
    svg_path = tdir / "figure.svg"
    svg = svg_path.read_text(encoding="utf8")
    if kind == "panels":
        gid, needle = 'observations-A-0', 'x="'
    elif kind == "heatmap":
        gid, needle = 'cell-1-0', 'M '
    else:
        gid, needle = 'observations-0', 'x="'
    i = svg.index('id="' + gid + '"')
    j = svg.index(needle, i)
    if kind == "heatmap":
        k = svg.index("<path", i); j = svg.index('d="M ', k) + 5
    else:
        j = svg.index('x="', i) + 3
    e = j
    while e < len(svg) and (svg[e].isdigit() or svg[e] in ".-"):
        e += 1
    new = svg[:j] + str(float(svg[j:e]) + 2.5) + svg[e:]
    svg_path.write_text(new, encoding="utf8")
    run = gj(tdir / "run.json")
    run["files"]["figure.svg"] = sha(svg_path)
    (tdir / "run.json").write_text(json.dumps(run, indent=2), encoding="utf8")
    p = subprocess.run([sys.executable, "-B", str(verify), str(src), str(tdir)],
                       capture_output=True, text=True)
    return p.returncode != 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_bench_v3")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    report = {"protocol": "naive one-shot plot vs panels/heatmap/scatter pipelines; 0 model calls; synthetic fixtures",
              "samples": []}
    # ---------------- panels
    work = out / "s1"
    n_wide, cfg_p = make_wide(work)
    b_secs, b_same = baseline_det(baseline_panels, work / "wide_iris.csv", work / "base")
    w = work / "skill"; w.mkdir()
    p = subprocess.run([sys.executable, "-B", str(PANELS), str(work / "wide_iris.csv"),
                        str(work / "wide_iris.json"), "run1"], cwd=w, capture_output=True, text=True)
    run = dict(rc=p.returncode, out=(p.stdout or "").strip(), err=(p.stderr or "")[-500:])
    v = subprocess.run([sys.executable, "-B", str(VPANELS), str(work / "wide_iris.csv"),
                        str(w / "run1")], capture_output=True, text=True)
    run["rc"] = v.returncode
    run["out"] = (v.stdout or "").strip()
    cp = check_panels(work / "wide_iris.csv", cfg_p, run, work)
    applicable = list(cp.keys())
    bc = {k: False for k in applicable}; bc["p10_rerun_deterministic"] = b_same
    report["samples"].append({"name": "wide_iris.csv: 92 rows, 3 groups, 4 panels, injected faults",
                              "baseline": {"secs": b_secs, "checks": bc},
                              "skill": {"secs": run["secs"] if "secs" in run else None,
                                        "verify": run["out"], "err": run["err"], "checks": cp}})
    # ---------------- heatmap
    work = out / "s2"
    n_corr, cfg_h = make_corr(work)
    b_secs, b_same = baseline_det(baseline_heat, work / "wine_corr.csv", work / "base")
    w = work / "skill"; w.mkdir()
    p = subprocess.run([sys.executable, "-B", str(HEAT), str(work / "wine_corr.csv"),
                        str(work / "wine_corr.json"), "run1"], cwd=w, capture_output=True, text=True)
    run = dict(rc=p.returncode, out=(p.stdout or "").strip(), err=(p.stderr or "")[-500:])
    v = subprocess.run([sys.executable, "-B", str(VHEAT), str(work / "wine_corr.csv"),
                        str(w / "run1")], capture_output=True, text=True)
    run["rc"] = v.returncode; run["out"] = (v.stdout or "").strip()
    ch = check_heat(work / "wine_corr.csv", cfg_h, run, work)
    applicable = list(ch.keys())
    bc = {k: False for k in applicable}; bc["h10_rerun_deterministic"] = b_same
    report["samples"].append({"name": "wine_corr.csv: 71 rows, 8 variables incl constant, nonlinear pair",
                              "baseline": {"secs": b_secs, "checks": bc},
                              "skill": {"verify": run["out"], "err": run["err"], "checks": ch}})
    # ---------------- scatter
    work = out / "s3"
    n_xy, cfg_s = make_scatter(work)
    b_secs, b_same = baseline_det(baseline_scatter, work / "concrete_xy.csv", work / "base")
    w = work / "skill"; w.mkdir()
    p = subprocess.run([sys.executable, "-B", str(SCAT), str(work / "concrete_xy.csv"),
                        str(work / "concrete_xy.json"), "run1"], cwd=w, capture_output=True, text=True)
    run = dict(rc=p.returncode, out=(p.stdout or "").strip(), err=(p.stderr or "")[-500:])
    v = subprocess.run([sys.executable, "-B", str(VSCAT), str(work / "concrete_xy.csv"),
                        str(w / "run1")], capture_output=True, text=True)
    run["rc"] = v.returncode; run["out"] = (v.stdout or "").strip()
    cs = check_scatter(work / "concrete_xy.csv", cfg_s, run, work)
    applicable = list(cs.keys())
    bc = {k: False for k in applicable}; bc["s9_rerun_deterministic"] = b_same
    report["samples"].append({"name": "concrete_xy.csv: 121 rows, log10 x, OLS+CI, injected faults",
                              "baseline": {"secs": b_secs, "checks": bc},
                              "skill": {"verify": run["out"], "err": run["err"], "checks": cs}})
    # ---------------- SQLite branch consistency
    db = out / "wide_db.db"
    con = sqlite3.connect(db)
    with (out / "s1" / "wide_iris.csv").open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    cols = ["specimen", "group", "m1", "m2", "m3", "m4"]
    con.execute("CREATE TABLE wide (" + ",".join(f'"{c}" TEXT' for c in cols) + ")")
    con.executemany("INSERT INTO wide VALUES (?,?,?,?,?,?)", [tuple(r[c] for c in cols) for r in rd])
    con.commit(); con.close()
    wdb = out / "s4"; wdb.mkdir()
    cfg_db = json.loads((out / "s1" / "wide_iris.json").read_text(encoding="utf8")); cfg_db["table"] = "wide"
    (wdb / "cfg.json").write_text(json.dumps(cfg_db), encoding="utf8")
    p1 = subprocess.run([sys.executable, "-B", str(PANELS), str(db), str(wdb / "cfg.json"), "run1"],
                        cwd=wdb, capture_output=True, text=True)
    p2 = subprocess.run([sys.executable, "-B", str(VPANELS), str(db), str(wdb / "run1")],
                        capture_output=True, text=True)
    same_svg = (out / "s1" / "skill" / "run1" / "figure.svg").read_bytes() == \
               (wdb / "run1" / "figure.svg").read_bytes()
    db_check = p1.returncode == 0 and p2.returncode == 0 and same_svg
    # ---------------- optional Tukey box overlay + geometry tamper
    wbox = out / "s5"; wbox.mkdir()
    cfg_box = json.loads((out / "s1" / "wide_iris.json").read_text(encoding="utf8"))
    cfg_box["show_box"] = True
    (wbox / "cfg.json").write_text(json.dumps(cfg_box), encoding="utf8")
    p1 = subprocess.run([sys.executable, "-B", str(PANELS), str(out / "s1" / "wide_iris.csv"),
                         str(wbox / "cfg.json"), "run1"], cwd=wbox, capture_output=True, text=True)
    p2 = subprocess.run([sys.executable, "-B", str(VPANELS), str(out / "s1" / "wide_iris.csv"),
                         str(wbox / "run1")], capture_output=True, text=True)
    mm = gj(wbox / "run1" / "mapping.json")
    svg_box = (wbox / "run1" / "figure.svg").read_text(encoding="utf8")
    box_ok = (p1.returncode == 0 and p2.returncode == 0
              and "box_by_group" in mm["panels"][0]
              and "box-A-0" in svg_box and "whisker-lo-A-0" in svg_box
              and "Tukey boxes" in (wbox / "run1" / "caption.txt").read_text(encoding="utf8"))
    tdir = out / "tamper_box"
    if tdir.exists():
        shutil.rmtree(tdir)
    shutil.copytree(wbox / "run1", tdir)
    svg_path = tdir / "figure.svg"
    svg = svg_path.read_text(encoding="utf8")
    i = svg.index('id="box-A-0"')
    k = svg.index("<path", i); j = svg.index('d="M ', k) + 5
    e = j
    while e < len(svg) and (svg[e].isdigit() or svg[e] in ".-"):
        e += 1
    svg_path.write_text(svg[:j] + str(float(svg[j:e]) + 2.5) + svg[e:], encoding="utf8")
    run = gj(tdir / "run.json"); run["files"]["figure.svg"] = sha(svg_path)
    (tdir / "run.json").write_text(json.dumps(run, indent=2), encoding="utf8")
    pt = subprocess.run([sys.executable, "-B", str(VPANELS), str(out / "s1" / "wide_iris.csv"),
                         str(tdir)], capture_output=True, text=True)
    # ---------------- profile recommendations + guard
    prof_checks = {}
    for tag, src, task, want in [
        ("wide", out / "s1" / "wide_iris.csv", "Compare distributions by group with appropriate chart", "panels"),
        ("corr", out / "s2" / "wine_corr.csv", "Show a correlation heatmap among variables", "heatmap"),
        ("xy", out / "s3" / "concrete_xy.csv", "Show the relationship between strength and age with scatter/trend", "scatter"),
    ]:
        po = out / f"prof_{tag}"
        r = run_tool([PROFILE, src, po, "--task", task], cwd=out)
        rec = gj(po / "recommend.json") if r["rc"] == 0 else {}
        prof_checks[f"profile_{tag}_top"] = bool(rec.get("candidates")
                                                  and rec["candidates"][0]["chart"] == want
                                                  and all(c["chart"] != "pie" for c in rec["candidates"]))
    # placeholder guard: draft panels config must be rejected before rendering
    wguard = out / "guard"; wguard.mkdir()
    r = subprocess.run([sys.executable, "-B", str(PANELS), str(out / "s1" / "wide_iris.csv"),
                        str(out / "prof_wide" / "panels_config.json"), "run1"],
                       cwd=wguard, capture_output=True, text=True)
    prof_checks["profile_placeholder_guard"] = r.returncode != 0 and "placeholder unit" in (r.stderr or "")
    # ---------------- tamper detection
    tamper = {}
    for kind, src, outdir, ver in [
        ("panels", out / "s1" / "wide_iris.csv", out / "s1" / "skill" / "run1", VPANELS),
        ("heatmap", out / "s2" / "wine_corr.csv", out / "s2" / "skill" / "run1", VHEAT),
        ("scatter", out / "s3" / "concrete_xy.csv", out / "s3" / "skill" / "run1", VSCAT),
    ]:
        tamper[f"tamper_{kind}_caught"] = tamper_check(kind, src, outdir, ver, out)
    # ---------------- totals
    all_checks = []
    for smp in report["samples"]:
        all_checks += list(smp["skill"]["checks"].keys())
    all_checks += ["db_branch_panels", "show_box_verified", "tamper_box_caught"] + list(prof_checks.keys()) + list(tamper.keys())
    report["extra_checks"] = {"db_branch_panels": db_check, "show_box_verified": box_ok,
                              "tamper_box_caught": pt.returncode != 0, **prof_checks, **tamper}
    base_pass = sum(1 for smp in report["samples"] for v in smp["baseline"]["checks"].values() if v)
    skill_pass = sum(1 for smp in report["samples"] for v in smp["skill"]["checks"].values() if v)
    skill_pass += sum(1 for v in report["extra_checks"].values() if v)
    total = len(all_checks)
    report["checks"] = all_checks
    report["totals"] = {"baseline_pass": base_pass, "skill_pass": skill_pass, "total_checks": total}
    (out / "bench_v3_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(report["totals"], ensure_ascii=False))
    for smp in report["samples"]:
        b = sum(1 for v in smp["baseline"]["checks"].values() if v)
        s = sum(1 for v in smp["skill"]["checks"].values() if v)
        print(f"{smp['name'][:58]:58s} base={b}/{len(smp['skill']['checks'])} skill={s}/{len(smp['skill']['checks'])}")
    print("extra:", json.dumps(report["extra_checks"], ensure_ascii=False))


if __name__ == "__main__":
    main()
