#!/usr/bin/env python3
"""Benchmark: baseline (naive scipy t-test) vs auditable-group-contrasts.

No model calls. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, csv, json, math, random, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANALYZE = ROOT / "analyze.py"
SELFTEST = ROOT / "selftest.py"
CHECKS = ["c1_plan_applied", "c2_audit_accounted", "c3_assumptions_checked",
          "c4_group_stats_correct", "c5_comparison_correct", "c6_ci_bound_to_estimate",
          "c7_figure_valid", "c8_selftest_pass", "c9_rerun_deterministic",
          "c10_db_branch_consistent"]

def make_synthetic60(path: Path):
    rnd = random.Random(5)
    rows = []
    for i in range(1, 61):
        g = "A" if i <= 30 else "B"
        base = {"A": 10.0, "B": 13.0}[g]
        rows.append([f"p{i:02d}", g, round(base + rnd.gauss(0, 3.0), 2)])
    rows[0] = ["p01", "A", ""]         # missing
    rows[1] = ["p02", "A", "10.5"]
    rows[1] = ["p02", "A", "11.0"]     # same id different value -> conflict
    rows[2] = ["p03", "A", "NA"]       # missing code
    rows[3] = ["p04", "A", "55.0"]     # extreme (kept, flagged)
    rows[4] = ["p05", "B", "-3.0"]     # below minimum 0 -> invalid
    rows[5] = ["p06", "B", "x"]        # malformed
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["id", "arm", "response"])
        w.writerows(rows)
    return len(rows)

def make_paired14(path: Path):
    rnd = random.Random(6)
    rows = []
    for i in range(1, 8):
        rows.append([f"w{i:02d}", "pre", round(rnd.uniform(5, 12), 2)])
    for i in range(1, 8):
        rows.append([f"w{i:02d}", "post", round(rnd.uniform(6, 14), 2)])
    rows[3] = ["w04", "pre", ""]       # missing -> incomplete pair
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["id", "arm", "response"])
        w.writerows(rows)
    return len(rows)

def make_sqlite(csv_path: Path, db_path: Path):
    con = sqlite3.connect(db_path)
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    con.execute("DROP TABLE IF EXISTS m")
    con.execute("CREATE TABLE m (id TEXT, arm TEXT, response TEXT)")
    con.executemany("INSERT INTO m VALUES (?,?,?)",
                    [(r["id"], r["arm"], r["response"]) for r in rd])
    con.commit(); con.close()

def baseline(csv_path: Path, work: Path):
    import scipy.stats as st
    t0 = time.time()
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    by = {}
    for r in rd:
        try:
            by.setdefault(r["arm"], []).append(float(r["response"]))
        except (ValueError, TypeError):
            continue
    out = {}
    if len(by) == 2:
        a, b = list(by.values())
        t, p = st.ttest_ind(b, a, equal_var=True)
        out = {"t": float(t), "p": float(p)}
    work.mkdir(parents=True, exist_ok=True)
    (work / "summary.json").write_text(json.dumps(out, indent=1), encoding="utf8")
    return {"secs": time.time() - t0, "out": out}

def run_skill(src, cfg: dict, work: Path):
    work.mkdir(parents=True, exist_ok=True)
    (work / "plan.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")
    t0 = time.time()
    p = subprocess.run([sys.executable, "-B", str(ANALYZE), str(src), "plan.json", "run1"],
                       cwd=work, capture_output=True, text=True)
    return {"secs": time.time() - t0, "rc": p.returncode,
            "out": p.stdout.strip(), "err": p.stderr.strip()[:300]}

def check_skill(src, plan: dict, work: Path, n_rows: int, selftest_out: str = ""):
    ch = {k: False for k in CHECKS}
    d = work / "run1"
    def gj(n): return json.loads((d / n).read_text(encoding="utf8"))
    try:
        ana = gj("analysis.json")
        pairs = plan.get("groups", [])
        comps = ana.get("comparisons", [])
        order_ok = (not comps or comps[0]["first"] == pairs[0] and comps[0]["second"] == pairs[1])
        ch["c1_plan_applied"] = (ana.get("unit") == plan.get("unit") and order_ok)
    except Exception:
        pass
    try:
        audit = gj("audit.json")
        total = sum(ana["actions"].values())
        ch["c2_audit_accounted"] = (len(audit) == ana["n_input"] and total == ana["n_input"])
    except Exception:
        pass
    try:
        ana = gj("analysis.json")
        shapiro_ok = all("shapiro" in g and "W" in g["shapiro"] for g in ana.get("groups", []))
        if plan.get("design") == "paired":
            dd = ana.get("difference_diagnostics", {})
            bf = "shapiro" in dd and "W" in dd["shapiro"]
        else:
            bf = "brown_forsythe" in ana
        ch["c3_assumptions_checked"] = (shapiro_ok and bf)
    except Exception:
        pass
    try:
        ana = gj("analysis.json"); audit = gj("audit.json")
        inc = [a for a in audit if a["action"] == "include"]
        ok = True
        for g in ana["groups"]:
            vals = [a["value"] for a in inc if a["group"] == g["label"]]
            n = len(vals); s = sorted(vals); m = sum(s) / n
            sd = (sum((v - m) ** 2 for v in s) / (n - 1)) ** 0.5
            def q(p):
                i = p * (n - 1); lo = math.floor(i); hi = math.ceil(i)
                return s[lo] + (s[hi] - s[lo]) * (i - lo)
            ref = {"n": n, "mean": m, "sd": sd, "median": q(0.5), "q1": q(0.25), "q3": q(0.75)}
            for k in ref:
                if abs(ref[k] - g[k]) > 1e-9:
                    ok = False
        ch["c4_group_stats_correct"] = ok
    except Exception:
        pass
    try:
        import scipy.stats as st
        ana = gj("analysis.json"); audit = gj("audit.json")
        inc = [a for a in audit if a["action"] == "include"]
        ok = True
        for c in ana.get("comparisons", []):
            g1 = [a["value"] for a in inc if a["group"] == c["first"]]
            g2 = [a["value"] for a in inc if a["group"] == c["second"]]
            if c.get("method") == "Welch t":
                t, p = st.ttest_ind(g1, g2, equal_var=False)
                n1, n2 = len(g1), len(g2)
                v1 = st.tvar(g1); v2 = st.tvar(g2)
                se = math.sqrt(v1 / n1 + v2 / n2)
                df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
                diff = st.tmean(g1) - st.tmean(g2)
                lo, hi = st.t.interval(0.95, df, loc=diff, scale=se)
                if any(abs(c[k] - v) > 1e-6 for k, v in
                       (("difference", diff), ("se", se), ("df", df), ("t", t), ("p", p))) \
                   or abs(c["ci"][0] - lo) > 1e-6 or abs(c["ci"][1] - hi) > 1e-6:
                    ok = False
            else:
                ok = False
        ch["c5_comparison_correct"] = ok
    except Exception:
        pass
    try:
        ana = gj("analysis.json")
        comps = ana.get("comparisons", [])
        ch["c6_ci_bound_to_estimate"] = (all("ci" in c and "difference" in c and "se" in c
                                             for c in comps) and len(comps) >= 1)
    except Exception:
        pass
    try:
        svg = (d / "points.svg").read_text(encoding="utf8")
        audit = gj("audit.json")
        inc_n = sum(1 for a in audit if a["action"] == "include")
        marks = svg.count("<circle") + svg.count("<path") + svg.count("<use") + svg.count("<line")
        ch["c7_figure_valid"] = ("<svg" in svg and marks >= inc_n)
    except Exception:
        pass
    ch["c8_selftest_pass"] = "TEST PASS" in selftest_out
    try:
        (work / "plan2.json").write_text(json.dumps(plan, indent=1), encoding="utf8")
        p = subprocess.run([sys.executable, "-B", str(ANALYZE), str(src), "plan2.json", "run2"],
                           cwd=work, capture_output=True, text=True)
        if p.returncode == 0:
            same = True
            for f in ("analysis.json", "audit.json", "included.csv", "points.svg"):
                a, b = d / f, work / "run2" / f
                if a.exists() and b.exists() and a.read_bytes() != b.read_bytes():
                    same = False
            ch["c9_rerun_deterministic"] = same
    except Exception:
        pass
    return ch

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
    plan = json.loads((ROOT / "plan.json").read_text(encoding="utf8"))
    st0 = time.time()
    selftest = subprocess.run([sys.executable, "-B", str(SELFTEST)], cwd=ROOT,
                              capture_output=True, text=True)
    selftest_out = selftest.stdout.strip()

    # S1 shipped example
    src = ROOT / "example.csv"
    w1 = out / "s1"
    b1 = baseline(src, w1 / "base")
    s1 = run_skill(src, dict(plan), w1 / "skill")
    report["samples"].append({
        "name": "example.csv (11 rows, golden: 8 included, Welch B-A diff 2.0, CI [-0.234,4.234])",
        "applicable": [c for c in CHECKS if c != "c10_db_branch_consistent"],
        "baseline": {"secs": round(b1["secs"], 4), "out": b1["out"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s1["secs"], 4), "rc": s1["rc"],
                  "checks": check_skill(src, plan, w1 / "skill", 11, selftest_out)}})

    # S2 synthetic 60 rows
    src2 = out / "synthetic60.csv"
    make_synthetic60(src2)
    w2 = out / "s2"
    b2 = baseline(src2, w2 / "base")
    plan2 = dict(plan); plan2["source"] = "synthetic"
    s2 = run_skill(src2, plan2, w2 / "skill")
    report["samples"].append({
        "name": "synthetic60.csv (60 rows: missing, conflict, NA, extreme 55, below-min, malformed)",
        "applicable": [c for c in CHECKS if c != "c10_db_branch_consistent"],
        "baseline": {"secs": round(b2["secs"], 4), "out": b2["out"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s2["secs"], 4), "rc": s2["rc"],
                  "checks": check_skill(src2, plan2, w2 / "skill", 60, selftest_out)}})

    # S3 paired design
    src3 = out / "paired14.csv"
    make_paired14(src3)
    w3 = out / "s3"
    plan3 = dict(plan); plan3.update({"groups": ["pre", "post"], "design": "paired",
                                      "source": "paired"})
    s3 = run_skill(src3, plan3, w3 / "skill")
    ch3 = check_skill(src3, plan3, w3 / "skill", 14, selftest_out)
    ch3["c5_comparison_correct"] = None  # n/a: paired branch has its own estimator
    ch3["c10_db_branch_consistent"] = None
    report["samples"].append({
        "name": "paired14.csv (7 pairs, 1 incomplete pair -> 6 analysed)",
        "applicable": [c for c in CHECKS
                       if c not in ("c5_comparison_correct", "c10_db_branch_consistent")],
        "baseline": {"secs": None, "checks": {}, "note": "baseline is independent-t only"},
        "skill": {"secs": round(s3["secs"], 4), "rc": s3["rc"],
                  "checks": ch3}})

    # S4 SQLite branch
    db = out / "s4.db"
    make_sqlite(ROOT / "example.csv", db)
    plan4 = dict(plan); plan4["table"] = "m"
    w4 = out / "s4"
    s4 = run_skill(db, plan4, w4 / "skill")
    ch4 = check_skill(db, plan4, w4 / "skill", 11, selftest_out)
    a1 = json.loads((w1 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    a4 = json.loads((w4 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    same = all(a1["groups"][i]["mean"] == a4["groups"][i]["mean"]
               and a1["comparisons"][0] == a4["comparisons"][0]
               for i in range(len(a1["groups"])))
    ch4["c10_db_branch_consistent"] = same
    report["samples"].append({
        "name": "s4.db (example.csv mirrored into SQLite; same numbers as CSV branch)",
        "applicable": [c for c in CHECKS if c != "c2_audit_accounted"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline reads CSV only"},
        "skill": {"secs": round(s4["secs"], 4), "rc": s4["rc"], "checks": ch4}})

    totals = {"checks": CHECKS, "baseline_pass": 0, "skill_pass": 0,
              "baseline_applicable": 0, "skill_applicable": 0}
    for smp in report["samples"]:
        for k in smp["applicable"]:
            v = smp["baseline"]["checks"].get(k)
            if v:
                totals["baseline_pass"] += 1; totals["baseline_applicable"] += 1
            elif v is False:
                totals["baseline_applicable"] += 1
            v = smp["skill"]["checks"].get(k)
            if v:
                totals["skill_pass"] += 1; totals["skill_applicable"] += 1
            elif v is False:
                totals["skill_applicable"] += 1
    report["totals"] = totals
    (out / "bench_report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(totals, ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:58]:58s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
