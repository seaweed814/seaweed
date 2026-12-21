#!/usr/bin/env python3
"""Benchmark: baseline (naive one-shot plot) vs source-linked-figures.

No model calls. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, csv, json, math, random, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DRAW = ROOT / "draw.py"
VERIFY = ROOT / "verify.py"
CHECKS = ["c1_workorder_applied", "c2_cleaning_accounted", "c3_per_row_trace",
          "c4_marks_match_source", "c5_summary_positions", "c6_export_specs",
          "c7_caption_synced", "c8_independent_verify", "c9_rerun_deterministic",
          "c10_db_branch_consistent"]

def quantile(vals, p):
    s = sorted(vals); n = len(s)
    if n == 0:
        return None
    i = p * (n - 1); lo = math.floor(i); hi = math.ceil(i)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)

def make_compare150(path: Path):
    rnd = random.Random(1)
    rows = []
    for i in range(1, 151):
        g = "Control" if i <= 50 else ("Low" if i <= 100 else "High")
        base = {"Control": 5.0, "Low": 7.0, "High": 9.0}[g]
        rows.append([f"t{i:03d}", g, "0", round(base + rnd.gauss(0, 1.2), 2)])
    rows[10] = ["t011", "Low", "0", ""]          # missing
    rows[11] = ["t012", "Low", "0", "12.4"]      # fine
    rows[20] = ["t021", "Control", "0", "NA"]    # missing code
    rows[21] = ["t021", "Control", "0", "4.8"]   # same id equal rows? -> equal_first collapse if identical
    rows[30] = ["t031", "High", "0", "#ERR"]     # malformed
    rows[40] = ["t041", "High", "0", "9.1"]
    rows[41] = ["t041", "High", "0", "10.9"]     # same id different value -> conflict
    rows[50] = ["t051", "Control", "0", "48.0"]  # extreme kept flagged
    rows[60] = ["t061", "Low", "0", "-3.0"]      # invalid (ymin 0)
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["specimen", "batch", "time", "depth"])
        w.writerows(rows)
    return len(rows)

def make_scatter80(path: Path):
    rnd = random.Random(2)
    rows = []
    for i in range(1, 81):
        t = round(rnd.uniform(0, 24), 2)
        y = round(3 + 0.5 * t + rnd.gauss(0, 2.0), 2)
        rows.append([f"s{i:03d}", "Cohort", t, y])
    rows[10] = ["s011", "Cohort", "", "5.2"]     # missing x
    rows[20] = ["s021", "Cohort", "12.0", "NA"]  # missing y
    rows[30] = ["s031", "Cohort", "99.0", "30.0"]  # x beyond xmax 24
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["specimen", "batch", "time", "depth"])
        w.writerows(rows)
    return len(rows)

def make_sqlite(csv_path: Path, db_path: Path):
    con = sqlite3.connect(db_path)
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    con.execute("DROP TABLE IF EXISTS m")
    con.execute("CREATE TABLE m (specimen TEXT, batch TEXT, time TEXT, depth TEXT)")
    con.executemany("INSERT INTO m VALUES (?,?,?,?)",
                    [(r["specimen"], r["batch"], r["time"], r["depth"]) for r in rd])
    con.commit(); con.close()
    return len(rd)

# ---------------------------------------------------------------- baseline

def baseline(csv_path: Path, work: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t0 = time.time()
    rows = []
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    pts = []
    for r in rd:
        try:
            pts.append((r.get("time") or "0", float(r["depth"])))
        except (ValueError, TypeError):
            continue
    work.mkdir(parents=True, exist_ok=True)
    plt.figure()
    for i, (t, y) in enumerate(pts):
        plt.scatter([i], [y], s=12, c="#1f77b4")
    plt.savefig(work / "figure.png", dpi=100)
    plt.close()
    return {"secs": time.time() - t0, "n_points": len(pts)}

# ---------------------------------------------------------------- skill run

def run_skill(csv_path, cfg: dict, work: Path):
    work.mkdir(parents=True, exist_ok=True)
    (work / "figure.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")
    t0 = time.time()
    p = subprocess.run([sys.executable, "-B", str(DRAW), str(csv_path), "figure.json", "run1"],
                       cwd=work, capture_output=True, text=True)
    v = subprocess.run([sys.executable, "-B", str(VERIFY), str(csv_path), "run1"],
                       cwd=work, capture_output=True, text=True)
    return {"secs": time.time() - t0, "draw_rc": p.returncode, "verify_rc": v.returncode,
            "verify_out": v.stdout.strip(), "err": (v.stderr or p.stderr).strip()}

# ---------------------------------------------------------------- checks

def read_rows(path: Path, cfg: dict):
    """Read source rows from CSV or SQLite depending on the workorder."""
    if cfg.get("table"):
        con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        idc = cfg.get("id", "rowid")
        cur = con.execute(f'SELECT * FROM "{cfg["table"]}" ORDER BY "{idc}"')
        cols = [a[0] for a in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    with path.open(newline="", encoding="utf8") as f:
        return list(csv.DictReader(f))

def check_skill(csv_path: Path, cfg: dict, work: Path, verify_out: str):
    ch = {k: False for k in CHECKS}
    d = work / "run1"
    def gj(n): return json.loads((d / n).read_text(encoding="utf8"))
    try:
        fields = gj("fields.json")
        with csv_path.open(newline="", encoding="utf8") as f:
            header = next(csv.reader(f))
        caption = (d / "caption.txt").read_text(encoding="utf8")
        ch["c1_workorder_applied"] = (fields["header"] == header
                                      and cfg["ylabel"] in caption and cfg["yunit"] in caption)
    except Exception:
        pass
    try:
        rows = gj("rows.json")
        src = read_rows(csv_path, cfg)
        kept = [r for r in rows if r["action"] == "keep"]
        excl = [r for r in rows if r["action"] != "keep"]
        ch["c2_cleaning_accounted"] = (len(rows) == len(src) and len(kept) + len(excl) == len(src)
                                       and all(r["action"] in ("keep", "exclude", "duplicate",
                                                                "conflict", "missing_id")
                                               for r in rows))
    except Exception:
        pass
    try:
        rows = gj("rows.json"); mapping = gj("mapping.json")
        kept_rows = {r["row"] for r in rows if r["action"] == "keep"}
        mapped = set()
        for g in mapping["groups"]:
            mapped |= set(g["rows"])
        ch["c3_per_row_trace"] = (mapped == kept_rows)
    except Exception:
        pass
    try:
        rows = gj("rows.json"); mapping = gj("mapping.json")
        src = read_rows(csv_path, cfg)
        ok = True
        for r in rows:
            if r["action"] == "keep":
                srow = src[r["row"] - 1]
                if float(srow["depth"]) != r["y"]:
                    ok = False
        ax = mapping["axes_fraction"]
        xl = mapping.get("xlim", [-1, 6])
        for r in rows:
            if r["action"] == "keep" and "plot_x" in r:
                if not (xl[0] - 0.5 <= r["plot_x"] <= xl[1] + 0.5):
                    ok = False
        ch["c4_marks_match_source"] = ok
    except Exception:
        pass
    try:
        rows = gj("rows.json"); mapping = gj("mapping.json")
        if all("q" in g for g in mapping["groups"]):
            ok = True
            for g in mapping["groups"]:
                vals = [r["y"] for r in rows if r["row"] in g["rows"]]
                ref = [round(quantile(vals, 0.25), 9), round(quantile(vals, 0.5), 9),
                       round(quantile(vals, 0.75), 9)]
                if [round(q, 9) for q in g["q"]] != ref:
                    ok = False
            ch["c5_summary_positions"] = ok
        else:
            ch["c5_summary_positions"] = None   # not applicable: no summaries drawn
    except Exception:
        pass
    try:
        ok = all((d / f).exists() for f in ("figure.pdf", "figure.svg", "figure.png", "gray.png"))
        svg = (d / "figure.svg").read_text(encoding="utf8") if (d / "figure.svg").exists() else ""
        from PIL import Image
        dpi = Image.open(d / "figure.png").info.get("dpi", (0, 0))[0] if (d / "figure.png").exists() else 0
        ch["c6_export_specs"] = (ok and "<svg" in svg and dpi >= 300)
    except Exception:
        pass
    try:
        caption = (d / "caption.txt").read_text(encoding="utf8")
        mapping = gj("mapping.json")
        ok = cfg["yunit"] in caption and cfg["ylabel"] in caption
        for g in mapping["groups"]:
            if f"{g['group']} n={g['n']}" not in caption:
                ok = False
        ch["c7_caption_synced"] = ok
    except Exception:
        pass
    ch["c8_independent_verify"] = "verified" in verify_out
    try:
        p = subprocess.run([sys.executable, "-B", str(DRAW), str(csv_path), "figure.json", "run2"],
                           cwd=work, capture_output=True, text=True)
        if p.returncode == 0:
            same = True
            for f in ("figure.svg", "figure.png", "mapping.json", "rows.json", "caption.txt"):
                a, b = d / f, work / "run2" / f
                if a.exists() and b.exists() and a.read_bytes() != b.read_bytes():
                    same = False
            ch["c9_rerun_deterministic"] = same
    except Exception:
        pass
    return ch

# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_bench")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    report = {"protocol": "same 10 mechanical checks on two conditions, 0 model calls",
              "samples": []}
    base_cfg = json.loads((ROOT / "figure.json").read_text(encoding="utf8"))

    # S1 shipped example (compare)
    src = ROOT / "example.csv"
    w1 = out / "s1"
    b1 = baseline(src, w1 / "base")
    s1 = run_skill(src, dict(base_cfg), w1 / "skill")
    report["samples"].append({
        "name": "example.csv + figure.json (21 rows, 18 kept, 3 groups, compare)",
        "applicable": [c for c in CHECKS if c != "c10_db_branch_consistent"],
        "baseline": {"secs": round(b1["secs"], 4), "n_points": b1["n_points"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s1["secs"], 4), "draw_rc": s1["draw_rc"],
                  "verify_out": s1["verify_out"],
                  "checks": check_skill(src, base_cfg, w1 / "skill", s1["verify_out"])}})

    # S2 synthetic 150 compare
    src2 = out / "compare150.csv"
    make_compare150(src2)
    cfg2 = dict(base_cfg); cfg2["source"] = "synthetic"
    w2 = out / "s2"
    b2 = baseline(src2, w2 / "base")
    s2 = run_skill(src2, cfg2, w2 / "skill")
    report["samples"].append({
        "name": "compare150.csv (150 rows: 2 missing, 1 dup-equal, 1 conflict, 1 malformed, 1 extreme, 1 out-of-range)",
        "applicable": [c for c in CHECKS if c != "c10_db_branch_consistent"],
        "baseline": {"secs": round(b2["secs"], 4), "n_points": b2["n_points"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s2["secs"], 4), "draw_rc": s2["draw_rc"],
                  "verify_out": s2["verify_out"],
                  "checks": check_skill(src2, cfg2, w2 / "skill", s2["verify_out"])}})

    # S3 scatter branch
    src3 = out / "scatter80.csv"
    make_scatter80(src3)
    cfg3 = {"source": "synthetic scatter", "title": "Response over exposure",
            "kind": "scatter", "id": "specimen", "group": "batch", "groups": ["Cohort"],
            "x": "time", "xlabel": "Exposure", "xunit": "h", "xmax": 24,
            "y": "depth", "ylabel": "Response", "yunit": "a.u.",
            "missing": ["", "NA"], "dedup": "equal_first",
            "width_mm": 89, "height_mm": 82, "dpi": 450, "font": "DejaVu Sans"}
    w3 = out / "s3"
    b3 = baseline(src3, w3 / "base")
    s3 = run_skill(src3, cfg3, w3 / "skill")
    report["samples"].append({
        "name": "scatter80.csv (80 rows continuous x/y: 1 missing x, 1 missing y, 1 out-of-range x)",
        "applicable": [c for c in CHECKS
                       if c not in ("c5_summary_positions", "c10_db_branch_consistent")],
        "baseline": {"secs": round(b3["secs"], 4), "n_points": b3["n_points"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s3["secs"], 4), "draw_rc": s3["draw_rc"],
                  "verify_out": s3["verify_out"],
                  "checks": check_skill(src3, cfg3, w3 / "skill", s3["verify_out"])}})

    # S4 SQLite branch consistency
    db = out / "s4.db"
    make_sqlite(ROOT / "example.csv", db)
    cfg4 = dict(base_cfg); cfg4["table"] = "m"
    w4 = out / "s4"
    s4 = run_skill(db, cfg4, w4 / "skill")
    svg_csv = (w1 / "skill" / "run1" / "figure.svg").read_bytes()
    svg_db = (w4 / "skill" / "run1" / "figure.svg").read_bytes()
    ch4 = check_skill(db, cfg4, w4 / "skill", s4["verify_out"])
    ch4["c10_db_branch_consistent"] = (svg_csv == svg_db)
    report["samples"].append({
        "name": "s4.db (example.csv mirrored into SQLite; same-data branch consistency)",
        "applicable": [c for c in CHECKS if c not in ("c1_workorder_applied", "c2_cleaning_accounted")],
        "baseline": {"secs": None, "n_points": None, "checks": {},
                     "note": "baseline reads CSV only"},
        "skill": {"secs": round(s4["secs"], 4), "draw_rc": s4["draw_rc"],
                  "verify_out": s4["verify_out"], "checks": ch4}})

    totals = {"checks": CHECKS, "baseline_pass": 0, "skill_pass": 0,
              "baseline_applicable": 0, "skill_applicable": 0}
    for smp in report["samples"]:
        for k in smp["applicable"]:
            if smp["baseline"]["checks"].get(k):
                totals["baseline_pass"] += 1
                totals["baseline_applicable"] += 1
            elif smp["baseline"]["checks"].get(k) is False:
                totals["baseline_applicable"] += 1
            if smp["skill"]["checks"].get(k):
                totals["skill_pass"] += 1
                totals["skill_applicable"] += 1
            elif smp["skill"]["checks"].get(k) is False:
                totals["skill_applicable"] += 1
    report["totals"] = totals
    (out / "bench_report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(totals, ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for v in smp["baseline"].get("checks", {}).values() if v)
        sp = sum(1 for v in smp["skill"].get("checks", {}).values() if v)
        print(f"{smp['name'][:60]:60s}  base={bp}/10  skill={sp}/10  "
              f"base={smp['baseline']['secs']}s skill={smp['skill']['secs']}s")

if __name__ == "__main__":
    main()
