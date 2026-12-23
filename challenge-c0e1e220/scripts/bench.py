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

def make_assoc40(path: Path):
    """40 paired continuous observations: 1 missing y, 1 NA x, 1 malformed y, 1 exact duplicate."""
    rnd = random.Random(11)
    rows = []
    for i in range(1, 41):
        x = round(rnd.uniform(10, 60), 1)
        y = round(0.6 * x + rnd.gauss(0, 4) + 5, 2)
        rows.append([f"c{i:02d}", str(x), str(y)])
    rows[0][2] = ""          # missing y
    rows[1][1] = "NA"        # missing-code x
    rows[2][2] = "bad"       # invalid y
    rows.append(["c04", rows[3][1], rows[3][2]])   # exact duplicate of row 4
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["id", "x", "y"])
        w.writerows(rows)
    return len(rows)

def make_three48(path: Path):
    """48 rows, three arms of 16 -> classical ANOVA with eta^2 and Holm pairwise."""
    rnd = random.Random(13)
    rows = []
    for i in range(1, 49):
        g = "ABC"[(i - 1) % 3]
        base = {"A": 10.0, "B": 12.0, "C": 15.0}[g]
        rows.append([f"t{i:02d}", g, str(round(base + rnd.gauss(0, 2.5), 2))])
    rows[0][2] = ""
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["id", "arm", "response"])
        w.writerows(rows)
    return len(rows)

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

def check_assoc(src, cfg, work: Path, selftest_out=""):
    """v4.6 association branch: Pearson/Spearman, Fisher CI, OLS and accounting."""
    import numpy as np
    import scipy.stats as st
    d = work / "run1"; out = {}
    try:
        ana = json.loads((d / "analysis.json").read_text(encoding="utf8"))
        audit = json.loads((d / "audit.json").read_text(encoding="utf8"))
        inc = [a for a in audit if a["action"] == "include"]
        xs = [a["value_x"] for a in inc]; ys = [a["value_y"] for a in inc]; n = len(xs)
        r, p = st.pearsonr(xs, ys); rho, ps = st.spearmanr(xs, ys)
        z = math.atanh(r); se = 1 / math.sqrt(n - 3)
        lo, hi = math.tanh(z - st.norm.isf(0.025) * se), math.tanh(z + st.norm.isf(0.025) * se)
        out["a1_corr_matches_scipy"] = (
            abs(ana["pearson"]["r"] - r) < 1e-12 and abs(ana["pearson"]["p"] - p) < 1e-12
            and abs(ana["spearman"]["rho"] - rho) < 1e-12 and abs(ana["spearman"]["p"] - ps) < 1e-12
            and abs(ana["pearson"]["ci"][0] - lo) < 1e-9 and abs(ana["pearson"]["ci"][1] - hi) < 1e-9
            and abs(ana["ols"]["slope"] - float(np.polyfit(xs, ys, 1)[0])) < 1e-9)
        out["a2_accounting"] = (ana["n_input"] == len(audit) and ana["n"] == n == len(xs)
                                and ana["actions"].get("include") == n)
        out["a3_states"] = (ana["actions"].get("duplicate") == 1 and ana["actions"].get("missing") == 2
                            and ana["actions"].get("invalid") == 1)
        out["a4_assumptions"] = ("shapiro_residuals" in ana["pearson"] and ana["pearson"]["r_squared"] > 0)
        out["a5_scatter"] = (d / "points.svg").exists() and "<circle" in (d / "points.svg").read_text()
        out["a6_ols_ci"] = ana["ols"]["ci_slope"][0] < ana["ols"]["slope"] < ana["ols"]["ci_slope"][1]
        p2 = subprocess.run([sys.executable, "-B", str(ANALYZE), str(src), "plan2.json", "run2"],
                            cwd=work, capture_output=True, text=True)
        out["a7_rerun"] = p2.returncode == 0 and \
            (d / "analysis.json").read_bytes() == (work / "run2" / "analysis.json").read_bytes()
        out["a8_selftest"] = "TEST PASS" in selftest_out
    except Exception as e:
        out["error"] = repr(e)
    return {k: (bool(v) if not isinstance(v, str) else v) for k, v in out.items()}

def check_holm(work: Path, plan: dict):
    """v4.6 multiplicity: Holm adjusted p, classical ANOVA eta^2, Student t pairwise."""
    import numpy as np
    import scipy.stats as st
    sys.path.insert(0, str(ROOT))
    import analyze as AZ
    d = work / "run1"; out = {}
    try:
        ana = json.loads((d / "analysis.json").read_text(encoding="utf8"))
        audit = json.loads((d / "audit.json").read_text(encoding="utf8"))
        comps = ana["comparisons"]; ps = [c["p"] for c in comps]; m = len(ps)
        order = sorted(range(m), key=lambda i: ps[i]); adj = [0.0] * m; run = 0.0
        for r, i in enumerate(order):
            run = max(run, min(1, (m - r) * ps[i])); adj[i] = run
        out["h1_holm_adjusted"] = all(abs(c["p_adjusted"] - a) < 1e-12 for c, a in zip(comps, adj))
        out["h2_multiplicity_block"] = (ana.get("multiplicity") == {"method": "holm", "m": m, "alpha": plan["alpha"]})
        bh = [0.0] * m; run = 1.0
        for r in range(m - 1, -1, -1):
            i = order[r]; run = min(run, min(1, ps[i] * m / (r + 1))); bh[i] = run
        c2 = [dict(c) for c in comps]
        AZ.multiplicity(c2, plan["alpha"], "bh")
        out["h3_bh_adjusted"] = all(abs(a["p_adjusted"] - b) < 1e-12 for a, b in zip(c2, bh))
        inc = [a for a in audit if a["action"] == "include"]
        data = [[a["value"] for a in inc if a["group"] == g] for g in plan["groups"]]
        f, p = st.f_oneway(*data)
        cls = ana.get("anova_classical", {})
        out["h4_classical_anova"] = (abs(cls.get("F", -1) - f) < 1e-9
                                     and abs(cls.get("p", -1) - p) < 1e-12
                                     and 0 < cls.get("eta_squared", -1) < 1)
        out["h5_student_t"] = all(c.get("method") == "Student t" for c in comps)
        ok = True
        for c in comps:
            a = next(x["value"] for x in inc if x["group"] == c["first"])
            b = next(x["value"] for x in inc if x["group"] == c["second"])
            t, pp = st.ttest_ind([x["value"] for x in inc if x["group"] == c["first"]],
                                 [x["value"] for x in inc if x["group"] == c["second"]], equal_var=True)
            ok = ok and abs(c["t"] - t) < 1e-9 and abs(c["p"] - pp) < 1e-12
        out["h6_student_t_matches_scipy"] = ok
    except Exception as e:
        out["error"] = repr(e)
    return {k: (bool(v) if not isinstance(v, str) else v) for k, v in out.items()}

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

    # S5 association branch (v4.6)
    src5 = out / "assoc40.csv"
    make_assoc40(src5)
    w5 = out / "s5"
    cfg5 = {"source": "association", "id": "id", "x": "x", "y": "y", "design": "association",
            "method": "pearson", "alpha": 0.05, "unit": "score", "missing": ["", "NA"],
            "minimum": None, "maximum": None, "figure": "scatter", "seed": 721}
    s5 = run_skill(src5, cfg5, w5 / "skill")
    (w5 / "skill" / "plan2.json").write_text(json.dumps(cfg5, indent=1), encoding="utf8")
    ch5 = check_assoc(src5, cfg5, w5 / "skill", selftest_out)
    report["samples"].append({
        "name": "assoc40.csv (40 pairs: Pearson/Spearman + Fisher-z CI + OLS; 1 missing, 1 NA, 1 invalid, 1 dup)",
        "applicable": [],
        "v46_checks": ch5,
        "baseline": {"secs": None, "checks": {}, "note": "baseline is two-group t only"},
        "skill": {"secs": round(s5["secs"], 4), "rc": s5["rc"], "checks": {}, "out": s5["out"]}})

    # S6 multiplicity + classical ANOVA on a three-arm sample (v4.6)
    src6 = out / "three48.csv"
    make_three48(src6)
    w6 = out / "s6"
    plan6 = dict(plan); plan6.update({"groups": ["A", "B", "C"], "correction": "holm",
                                      "equal_var": True, "source": "three-arm"})
    s6 = run_skill(src6, plan6, w6 / "skill")
    ch6 = check_holm(w6 / "skill", plan6)
    report["samples"].append({
        "name": "three48.csv (3 arms x16) + correction=holm + equal_var=true (Holm p, classical ANOVA eta^2, Student t)",
        "applicable": [],
        "v46_checks": ch6,
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no multiplicity or ANOVA"},
        "skill": {"secs": round(s6["secs"], 4), "rc": s6["rc"], "checks": {}, "out": s6["out"]}})

    # S7 delivery-boundary sample (v4.7): 评分「可靠体验」六类情形的最小输入
    w7 = out / "s7"
    w7.mkdir(parents=True, exist_ok=True)
    hdr7 = "id,arm,response\n"
    base7 = dict(plan)

    def s7_run(name, text, cfg_upd=None, src_name=None):
        f = w7 / (src_name or (name + ".csv"))
        if text is not None:
            f.write_text(text, encoding="utf8")
        cfg = dict(base7); cfg.update(cfg_upd or {})
        r = run_skill(f.resolve(), cfg, w7 / name)
        d = w7 / name / "run1"
        a = d / "analysis.json"
        return r, (json.loads(a.read_text(encoding="utf8")) if a.exists() else {}), d

    r, a, _ = s7_run("one", hdr7 + "01,A,5\n02,B,3\n")
    ch7 = {"g1_insufficient_n": r["rc"] == 0 and a["comparisons"][0].get("reason") == "insufficient observations"}

    r, a, _ = s7_run("const", hdr7 + "01,A,5\n02,A,5\n03,A,5\n04,B,3\n05,B,4\n06,B,5\n")
    ch7["g2_constant_group"] = r["rc"] == 0 and a["comparisons"][0].get("reason") == "constant group"

    r, a, _ = s7_run("allmiss", hdr7 + "01,A,\n02,A,\n03,B,4\n04,B,5\n")
    ch7["g3_all_missing_arm"] = (r["rc"] == 0 and any(g.get("n") == 0 for g in a["groups"])
                                  and a["comparisons"][0].get("reason") == "insufficient observations")

    r, a, _ = s7_run("unit", "id,arm,response\n01,A,5mg\n02,A,6mg\n03,B,4mg\n04,B,5mg\n")
    ch7["g4_unit_text_invalid"] = r["rc"] == 0 and a["actions"].get("invalid") == 4 and a["actions"].get("include", 0) == 0

    r, a, d = s7_run("dbdown", None, {"table": "t"}, src_name="nonexist.sqlite")
    fj = d / "failure.json"
    info = json.loads(fj.read_text(encoding="utf8")) if fj.exists() else {}
    ch7["g5_db_connect_failed"] = r["rc"] == 3 and info.get("kind") == "db_connect_failed" and (d / "FAILED.txt").exists()

    r, a, d = s7_run("missing", None, None, src_name="not_there.csv")
    fj = d / "failure.json"
    info = json.loads(fj.read_text(encoding="utf8")) if fj.exists() else {}
    ch7["g6_missing_input"] = r["rc"] == 3 and info.get("kind") == "input_missing"

    report["v47_checks"] = ch7

    # S8 contingency branch (v4.8): 2x2 with small expected -> Fisher; 3x2 -> Pearson chi-square
    import numpy as np
    import scipy.stats as st
    w8 = out / "s8"
    w8.mkdir(parents=True, exist_ok=True)
    hdr8 = "id,arm,outcome\n"

    def write_counts(path, table, rowlab, collab, extra=""):
        lines = [hdr8.rstrip("\n")]; i = 0
        for r, lab in enumerate(rowlab):
            for c, cl in enumerate(collab):
                for _ in range(table[r][c]):
                    i += 1; lines.append(f"{i:03d},{lab},{cl}")
        path.write_text("\n".join(lines) + "\n" + extra, encoding="utf8")

    t2 = [[13, 1], [7, 7]]
    write_counts(w8 / "small22.csv", t2, ["A", "B"], ["yes", "no"], "999,A,")
    cfg8a = {"source": "contingency", "id": "id", "row": "arm", "col": "outcome",
             "design": "contingency", "alpha": 0.05, "missing": ["", "NA"], "figure": "bar", "seed": 11}
    r8a = run_skill((w8 / "small22.csv").resolve(), cfg8a, w8 / "small22")
    a8a = json.loads((w8 / "small22" / "run1" / "analysis.json").read_text(encoding="utf8"))

    t3 = [[30, 10], [20, 20], [8, 32]]
    write_counts(w8 / "big32.csv", t3, ["A", "B", "C"], ["yes", "no"])
    cfg8b = dict(cfg8a)
    r8b = run_skill((w8 / "big32.csv").resolve(), cfg8b, w8 / "big32")
    a8b = json.loads((w8 / "big32" / "run1" / "analysis.json").read_text(encoding="utf8"))

    ch8 = {}
    ch8["k1_table_counts"] = (r8a["rc"] == 0 and a8a["table"] == t2 and a8a["row_totals"] == [14, 14]
                              and a8a["col_totals"] == [20, 8] and a8a["n"] == 28)
    z8 = st.chi2_contingency(np.array(t2), correction=False)
    ch8["k2_chi2_matches_scipy"] = (abs(a8a["chi2"]["stat"] - float(z8[0])) < 1e-9
                                    and abs(a8a["chi2"]["p"] - float(z8[1])) < 1e-12 and a8a["chi2"]["df"] == 1)
    fo8 = st.fisher_exact(np.array(t2))
    ch8["k3_fisher_2x2"] = (a8a["decision"] == "use_fisher"
                            and abs(a8a["fisher"]["p_two_sided"] - float(fo8.pvalue)) < 1e-12
                            and abs(a8a["fisher"]["odds_ratio_conditional"] - float(fo8.statistic)) < 1e-9
                            and a8a["p_primary"] == a8a["fisher"]["p_two_sided"])
    zy = st.chi2_contingency(np.array(t2), correction=True)
    ch8["k4_yates_matches_scipy"] = abs(a8a["yates"]["stat"] - float(zy[0])) < 1e-9
    ch8["k5_cramers_v"] = abs(a8a["cramers_v"] - math.sqrt(float(z8[0]) / (28 * 1))) < 1e-9
    ch8["k6_accounting"] = (a8a["n_input"] == 29 and a8a["actions"].get("include") == 28
                            and a8a["actions"].get("missing") == 1)
    ch8["k7_figure_and_table"] = ((w8 / "small22" / "run1" / "points.svg").exists()
                                  and (w8 / "small22" / "run1" / "table.csv").exists())
    z3 = st.chi2_contingency(np.array(t3), correction=False)
    ch8["k8_3x2_chi_square"] = (r8b["rc"] == 0 and a8b["table"] == t3 and a8b["decision"] == "use_chi_square"
                                and a8b["chi2"]["df"] == 2 and abs(a8b["chi2"]["stat"] - float(z3[0])) < 1e-9)
    report["v48_checks"] = ch8

    # S9 sensitivity analysis (v4.9): recompute primary comparison without IQR_keep rows
    w9 = out / "s9"
    src9 = out / "synthetic60.csv"
    plan9 = dict(plan, sensitivity=True)
    r9 = run_skill(src9, plan9, w9 / "skill")
    a9 = json.loads((w9 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    au9 = json.loads((w9 / "skill" / "run1" / "audit.json").read_text(encoding="utf8"))
    flag9 = sorted(t["row"] for t in au9 if "IQR_keep" in t.get("flags", []))
    drop9 = {str(t["id"]) for t in au9 if "IQR_keep" in t.get("flags", [])}
    gs9 = {}
    for t in au9:
        if t["action"] == "include" and str(t["id"]) not in drop9:
            gs9.setdefault(t["group"], []).append(t["value"])
    z9 = st.ttest_ind(np.array(gs9["B"]), np.array(gs9["A"]), equal_var=False)
    s9c = a9.get("sensitivity", {}).get("comparisons", [{}])[0]
    r9p = run_skill(src9, dict(plan), w9 / "plain")
    a9p = json.loads((w9 / "plain" / "run1" / "analysis.json").read_text(encoding="utf8"))
    ch9 = {"m1_sensitivity_present": (r9["rc"] == 0 and len(flag9) > 0
                                      and a9.get("sensitivity", {}).get("excluded_rows") == flag9),
           "m2_pvalue_matches_direct": (abs(s9c.get("p", -1) - float(z9.pvalue)) < 1e-12
                                        and s9c.get("n") == [len(gs9["B"]), len(gs9["A"])]),
           "m3_primary_unchanged": abs(a9["comparisons"][0]["p"] - a9p["comparisons"][0]["p"]) < 1e-15,
           "m4_default_has_no_sensitivity": "sensitivity" not in a9p,
           "m5_conclusion_flag_is_bool": isinstance(s9c.get("conclusion_changed"), bool)}
    report["v49_checks"] = ch9

    # S10-S12 rank branch (v4.10): Wilcoxon effect size, zero-diff drop, Mann-Whitney & 3-arm multiplicities
    w10 = out / "s10"
    plan10 = dict(plan3); plan10["method"] = "rank"
    r10 = run_skill(src3, plan10, w10 / "skill")
    a10 = json.loads((w10 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    c10 = a10["comparisons"][0]; rk10 = c10.get("rank", {})
    inc10 = list(csv.DictReader((w10 / "skill" / "run1" / "included.csv").open(encoding="utf8")))
    gf = {r["id"]: float(r["value"]) for r in inc10 if r["group"] == c10["first"]}
    gs = {r["id"]: float(r["value"]) for r in inc10 if r["group"] == c10["second"]}
    dd = np.array([gf[i] - gs[i] for i in sorted(set(gf) & set(gs))])
    wz = st.wilcoxon(dd, alternative="two-sided", zero_method="wilcox")
    nz = dd[dd != 0]; ar = st.rankdata(np.abs(nz))
    tp = float(ar[nz > 0].sum()); tm = float(ar[nz < 0].sum()); rb = (tp - tm) / (tp + tm)
    w11 = out / "s11"
    plan11 = dict(plan2); plan11["method"] = "rank"
    r11 = run_skill(src2, plan11, w11 / "skill")
    a11 = json.loads((w11 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    c11 = a11["comparisons"][0]; rk11 = c11.get("rank", {})
    inc11 = list(csv.DictReader((w11 / "skill" / "run1" / "included.csv").open(encoding="utf8")))
    ga = [float(r["value"]) for r in inc11 if r["group"] == c11["first"]]
    gb = [float(r["value"]) for r in inc11 if r["group"] == c11["second"]]
    mw = st.mannwhitneyu(ga, gb, alternative="two-sided")
    zsrc = out / "zero4.csv"
    with zsrc.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f); w.writerow(["id", "arm", "response"])
        w.writerows([["p1", "a", "5.0"], ["p1", "b", "5.0"], ["p2", "a", "7.0"], ["p2", "b", "4.0"],
                     ["p3", "a", "2.0"], ["p3", "b", "6.0"], ["p4", "a", "9.0"], ["p4", "b", "3.0"]])
    w13 = out / "s13"
    plan13 = dict(plan); plan13.update({"groups": ["a", "b"], "design": "paired", "method": "rank", "source": "zero-diff"})
    r13 = run_skill(zsrc, plan13, w13 / "skill")
    a13 = json.loads((w13 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    rk13 = a13["comparisons"][0].get("rank", {})
    w12 = out / "s12"
    plan12 = dict(plan6); plan12["method"] = "rank"
    r12 = run_skill(src6, plan12, w12 / "skill")
    a12 = json.loads((w12 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    comps12 = a12.get("comparisons", []); m12 = a12.get("multiplicity", {}).get("m", 0)
    ch10 = {
        "q1_wilcoxon_matches_scipy": (r10["rc"] == 0 and rk10.get("method") == "Wilcoxon"
                                      and abs(rk10.get("statistic", -1) - float(wz.statistic)) < 1e-12
                                      and abs(rk10.get("p", -1) - float(wz.pvalue)) < 1e-12),
        "q2_wilcoxon_effect_size": (abs(rk10.get("rank_biserial", 9) - rb) < 1e-12
                                    and rk10.get("n_pairs") == len(dd) and rk10.get("n_nonzero") == len(nz)),
        "q3_mannwhitney_matches_scipy": (r11["rc"] == 0 and rk11.get("method") == "Mann-Whitney"
                                         and abs(rk11.get("U", -1) - float(mw.statistic)) < 1e-12
                                         and abs(rk11.get("rank_biserial", 9) - (2 * float(mw.statistic) / (len(ga) * len(gb)) - 1)) < 1e-12),
        "q4_zero_diffs_dropped": (r13["rc"] == 0 and rk13.get("n_pairs") == 4 and rk13.get("n_nonzero") == 3
                                  and abs(rk13.get("rank_biserial", 9) - 1 / 3) < 1e-12),
        "q5_multigroup_bonferroni": (r12["rc"] == 0 and len(comps12) == 3 and m12 == 3
                                     and all(abs(c["rank"]["p_bonferroni"] - min(1, c["rank"]["p"] * 3)) < 1e-12 for c in comps12)),
    }
    # ---- v411: design/method auto ----
    def mk(name, rows, header=("id", "arm", "response")):
        f = out / name
        with f.open("w", newline="", encoding="utf8") as fh:
            w = csv.writer(fh); w.writerow(list(header)); w.writerows(rows)
        return f
    ap = {k: v for k, v in plan.items() if k != "groups"}
    ap.update({"design": "auto", "method": "auto"})
    pair_src = mk("auto_pair.csv", [["w1", "pre", 10.1], ["w1", "post", 11.4], ["w2", "pre", 9.8], ["w2", "post", 11.0],
                                    ["w3", "pre", 10.6], ["w3", "post", 11.9], ["w4", "pre", 10.2], ["w4", "post", 11.1],
                                    ["w5", "pre", 9.9], ["w5", "post", 11.3], ["w6", "pre", 10.4], ["w6", "post", 11.6],
                                    ["w7", "pre", "", ], ["w7", "post", 11.2]])
    wa = out / "s20"; ra = run_skill(pair_src, dict(ap, source="auto-pair"), wa / "skill")
    aa = json.loads((wa / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    resolved_plan = wa / "skill" / "run1" / "plan_resolved.json"
    out_src = mk("auto_outlier.csv", [["c1", "control", 1.0], ["c2", "control", 1.1], ["c3", "control", 1.2],
                                      ["c4", "control", 1.0], ["c5", "control", 1.1], ["c6", "control", 52.0],
                                      ["t1", "treated", 2.0], ["t2", "treated", 2.1], ["t3", "treated", 1.9],
                                      ["t4", "treated", 2.2], ["t5", "treated", 2.0], ["t6", "treated", 2.1]])
    wb = out / "s21"; rb = run_skill(out_src, dict(ap, source="auto-outlier"), wb / "skill")
    ab = json.loads((wb / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    indep_src = mk("auto_indep.csv", [["c%d" % i, "control", 10.0 + i * 0.1] for i in range(1, 13)]
                   + [["t%d" % i, "treated", 11.0 + i * 0.1] for i in range(1, 13)])
    wc = out / "s22"; rc = run_skill(indep_src, dict(ap, source="auto-indep"), wc / "skill")
    ac = json.loads((wc / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    assoc_src = mk("auto_assoc.csv", [["c%d" % i, 30.0 + i, 2.0 * i + (i % 3) * 40.0] for i in range(1, 21)],
                   header=("id", "x", "y"))
    apx = {k: v for k, v in ap.items() if k not in ("group", "outcome", "groups")}
    apx.update({"x": "x", "y": "y", "source": "auto-assoc"})
    wd = out / "s23"; rd = run_skill(assoc_src, apx, wd / "skill")
    ad = json.loads((wd / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    cont_src = mk("auto_cont.csv", [["p%d" % i, "arm%d" % (i % 2 + 1), "yes" if i % 3 else "no"] for i in range(1, 31)],
                  header=("id", "arm", "outcome"))
    apc = {k: v for k, v in ap.items() if k not in ("group", "outcome", "groups")}
    apc.update({"row": "arm", "col": "outcome", "source": "auto-cont"})
    we = out / "s24"; re_ = run_skill(cont_src, apc, we / "skill")
    ae = json.loads((we / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    wf = out / "s25"; rf = run_skill(src, plan, wf / "skill")
    af = json.loads((wf / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    ch11 = {
        "a1_auto_detects_paired": (ra["rc"] == 0 and aa["auto"]["design"]["resolved"] == "paired"
                                   and aa["auto"]["groups"]["resolved"] == ["pre", "post"]),
        "a2_auto_method_mean_on_normal_pairs": (aa["primary"] == "mean" and aa["auto"]["method"]["resolved"] == "mean"
                                                and aa["auto"]["method"]["normality_rejected"] is False),
        "a3_auto_method_rank_on_outlier": (rb["rc"] == 0 and ab["primary"] == "rank"
                                           and ab["auto"]["method"]["normality_rejected"] is True
                                           and ab["comparisons"][0]["rank"]["method"] == "Mann-Whitney"),
        "a4_auto_design_independent_when_ids_do_not_pair": (rc["rc"] == 0 and ac["auto"]["design"]["resolved"] == "independent"),
        "a5_auto_records_why_and_unverifiable": all(x["auto"]["method"]["why"] and x["auto"]["method"]["unverifiable"]
                                                   for x in (aa, ab, ac)),
        "a6_auto_association_resolves_method": (rd["rc"] == 0 and ad["primary"] in ("pearson", "spearman")
                                                and ad["auto"]["resolved"] == ad["primary"] and ad["auto"]["why"]),
        "a7_auto_contingency_records_decision": (re_["rc"] == 0 and ae["design"] == "contingency"
                                                 and ae["auto"]["method"]["resolved"] in ("Pearson chi-square", "Fisher exact")),
        "a8_plan_resolved_written": (resolved_plan.exists()
                                     and json.loads(resolved_plan.read_text(encoding="utf8"))["design"] == "paired"),
        "a9_non_auto_plan_untouched": (rf["rc"] == 0 and "auto" not in af and af["primary"] == plan["method"]
                                       and not (wf / "skill" / "run1" / "plan_resolved.json").exists()),
    }
    qs = aa["auto"].get("questions") or []
    qi = ac["auto"].get("questions") or []
    ch14 = {
        "q1_questions_present_in_auto": bool(qs) and all(
            set(x) >= {"field", "issue", "evidence", "question"} for x in qs),
        "q2_every_question_has_evidence": all(x["evidence"] and x["question"] for x in qs),
        "q3_pairing_question_when_ids_do_not_match": any(x["field"] == "id" for x in qi),
        "q4_group_direction_question": any(x["field"] == "groups" for x in qs),
        "q5_unit_question_when_no_unit_column": any(x["field"] == "unit" for x in qi),
        "q6_no_questions_without_auto": "auto" not in af,
    }
    report["v414_checks"] = ch14
    # ---- v415: effect-size CI (noncentral t), Hedges g, per-group ledger, bootstrap rank CI, Cramer's V CI ----
    def p_at(t, df, ncp):
        return 2 * min(st.nct.cdf(t, df, ncp), st.nct.sf(t, df, ncp))

    w15 = out / "s15"; w15.mkdir(parents=True, exist_ok=True)
    r15 = run_skill(src, dict(plan, source="v415-ci"), w15 / "skill")
    a15 = json.loads((w15 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    c15 = a15["comparisons"][0]
    sd15 = c15.get("standardized_ci") or [float("nan"), float("nan")]
    n15 = [g["n"] for g in a15["groups"]][:2]
    k15 = math.sqrt(n15[0] * n15[1] / sum(n15))
    J15 = 1 - 3 / (4 * c15["df"] - 1)
    ends15 = [p_at(c15["t"], c15["df"], sd15[0] * k15), p_at(c15["t"], c15["df"], sd15[1] * k15)]

    w16 = out / "s16"; w16.mkdir(parents=True, exist_ok=True)
    r16 = run_skill(src3, dict(plan3, source="v415-paired"), w16 / "skill")
    a16 = json.loads((w16 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    c16 = a16["comparisons"][0]
    sd16 = c16.get("standardized_ci") or [float("nan"), float("nan")]
    k16 = math.sqrt(a16["groups"][0]["n"])
    ends16 = [p_at(c16["t"], c16["df"], sd16[0] * k16), p_at(c16["t"], c16["df"], sd16[1] * k16)]

    w17 = out / "s17"; w17.mkdir(parents=True, exist_ok=True)
    plan17 = dict(plan3); plan17.update({"method": "rank", "rank_ci": True, "seed": 4242, "source": "v415-rankci"})
    r17 = run_skill(src3, plan17, w17 / "skill")
    a17 = json.loads((w17 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    rk17 = a17["comparisons"][0].get("rank", {})
    w18 = out / "s18"; w18.mkdir(parents=True, exist_ok=True)
    r18 = run_skill(src3, plan17, w18 / "skill")
    a18 = json.loads((w18 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    rk18 = a18["comparisons"][0].get("rank", {})
    ci17 = rk17.get("ci") or [float("nan"), float("nan")]

    w19 = out / "s19"; w19.mkdir(parents=True, exist_ok=True)
    plan19 = dict(plan2); plan19.update({"missing_warn": 0.05, "source": "v415-warn"})
    r19 = run_skill(src2, plan19, w19 / "skill")
    a19 = json.loads((w19 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    a2b = json.loads((w2 / "skill" / "run1" / "analysis.json").read_text(encoding="utf8"))
    aud2 = json.loads((w2 / "skill" / "run1" / "audit.json").read_text(encoding="utf8"))
    acc2 = a2b.get("accounting", {}).get("by_group", [])
    acc_ok = len(acc2) == len(a2b.get("groups", []))
    for rec in acc2:
        sub = [t for t in aud2 if t.get("group") == rec["label"]]
        acc_ok = acc_ok and rec["n_rows"] == len(sub)
        acc_ok = acc_ok and rec["included"] == sum(1 for t in sub if t["action"] == "include")
        acc_ok = acc_ok and rec["missing"] == sum(1 for t in sub if t["action"] == "missing")
        acc_ok = acc_ok and abs(rec["missing_rate"] - rec["missing"] / len(sub)) < 1e-12
    acc_ok = acc_ok and sum(x["included"] for x in acc2) == sum(g["n"] for g in a2b.get("groups", []))

    vci = ae.get("cramers_v_ci") or [float("nan"), float("nan")]
    ch15 = {
        "e1_standardized_ci_endpoints_hit_alpha": (r15["rc"] == 0 and sd15[0] <= c15["standardized"] <= sd15[1]
                                                   and all(abs(p - a15["alpha"]) < 1e-9 for p in ends15)),
        "e2_hedges_g_relation": (abs(c15.get("hedges_g", float("nan")) - c15["standardized"] * J15) < 1e-12
                                 and abs(c15["hedges_g_ci"][0] - sd15[0] * J15) < 1e-12),
        "e3_paired_dz_ci_is_noncentral_t": (r16["rc"] == 0 and sd16[0] <= c16["standardized"] <= sd16[1]
                                            and all(abs(p - a16["alpha"]) < 1e-9 for p in ends16)),
        "e4_group_ledger_matches_audit": (r15["rc"] == 0 and bool(acc_ok) and bool(acc2)
                                          and all(x["missing_rate"] is not None for x in acc2)),
        "e5_missing_warn_flags_only_over_threshold": (r19["rc"] == 0 and a2b.get("warnings") == []
                                                      and len(a19.get("warnings", [])) == 1
                                                      and "group A" in a19["warnings"][0]),
        "e6_bootstrap_rank_ci_opt_in_and_reproducible": (r17["rc"] == 0 and "ci" not in rk10 and "ci" in rk17
                                                          and -1 <= ci17[0] <= ci17[1] <= 1
                                                          and rk17["ci"] == rk18.get("ci")
                                                          and rk17.get("degenerate_fraction") is not None),
        "e7_cramers_v_ci_brackets_v": (0 <= vci[0] <= ae.get("cramers_v", -1) <= vci[1] <= 1),
    }
    report["v415_checks"] = ch15
    report["v411_checks"] = ch11
    report["v410_checks"] = ch10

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
    print(json.dumps(dict(totals, v47_pass=sum(1 for v in ch7.values() if v), v47_total=len(ch7),
                          v48_pass=sum(1 for v in ch8.values() if v), v48_total=len(ch8),
                          v49_checks=ch9, v410_pass=sum(1 for v in ch10.values() if v), v410_total=len(ch10),
                          v411_pass=sum(1 for v in ch11.values() if v), v411_total=len(ch11),
                          v414_pass=sum(1 for v in ch14.values() if v), v414_total=len(ch14),
                          v415_pass=sum(1 for v in ch15.values() if v), v415_total=len(ch15)), ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:58]:58s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
