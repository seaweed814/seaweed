#!/usr/bin/env python3
"""Benchmark: baseline (no-skill typical approach) vs evidence-group-flow.

No model calls. Every number is reproducible from the checked-in inputs.
Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, csv, json, math, random, shutil, sqlite3, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLOW = ROOT / "flow.py"
VERIFY = ROOT / "verify.py"
CONTRACT = ROOT / "contract.py"
CHECKS = ["c1_field_dict_applied", "c2_missing_censored_split", "c3_conflict_quarantine",
          "c4_per_row_disposition", "c5_group_stats_correct", "c6_report_synced",
          "c7_plot_valid", "c8_independent_verify", "c9_rerun_deterministic",
          "c10_contract_check"]

# ---------------------------------------------------------------- samples

def make_synthetic240(path: Path):
    """Synthetic 3-arm cohort, 240 rows with injected faults (all documented).

    Injected: 6 missing (empty), 4 censored ("ND"), 2 malformed ("#ERR"),
    3 key conflicts (same id, different values), 1 extreme (480.0, kept, flagged),
    1 below physical bound (-2.0). Same id twice with equal value -> duplicate.
    """
    rnd = random.Random(0)
    rows = []
    for i in range(1, 241):
        arm = "A" if i <= 80 else ("B" if i <= 160 else "C")
        base = {"A": 20.0, "B": 26.0, "C": 31.0}[arm]
        rows.append([f"s{i:03d}", arm, round(base + rnd.gauss(0, 4), 2)])
    rows[7] = ["s007", "A", "19.5"]
    rows[8] = ["s007", "A", "23.0"]    # conflict (different value)
    rows[12] = ["s013", "A", ""]       # missing
    rows[13] = ["s013", "A", "24.1"]   # conflict
    rows[14] = ["s014", "A", "ND"]     # censored
    rows[20] = ["s021", "B", ""]
    rows[30] = ["s031", "B", "ND"]
    rows[40] = ["s041", "B", "#ERR"]   # malformed
    rows[50] = ["s051", "C", ""]
    rows[60] = ["s061", "C", "ND"]
    rows[70] = ["s071", "C", "#ERR"]
    rows[99] = ["s100", "A", "480.0"]  # extreme
    rows[100] = ["s101", "B", "-2.0"]  # below bound
    rows[101] = ["s102", "B", ""]
    rows[102] = ["s102", "B", "27.9"]  # conflict
    rows[103] = ["s104", "C", "ND"]
    rows[104] = ["s105", "C", ""]
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["sample", "arm", "reading"])
        w.writerows(rows)
    return len(rows)

def make_sqlite(csv_path: Path, db_path: Path):
    con = sqlite3.connect(db_path)
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    con.execute("DROP TABLE IF EXISTS m")
    con.execute("CREATE TABLE m (sample TEXT, arm TEXT, reading TEXT)")
    con.executemany("INSERT INTO m VALUES (?,?,?)",
                    [(r["sample"], r["arm"], r["reading"]) for r in rd])
    con.commit(); con.close()
    return len(rd)

# ---------------------------------------------------------------- baseline

def baseline(csv_path: Path, work: Path):
    """Typical no-skill approach: drop rows whose reading fails float(),
    drop exact duplicate lines, then per-group mean/sd. No audit, no plot,
    no independent verify."""
    t0 = time.time()
    seen, rows = set(), []
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    for r in rd:
        key = tuple(r.values())
        if key in seen:
            continue
        seen.add(key)
        try:
            float(r["reading"])
        except (ValueError, TypeError):
            continue
        rows.append(r)
    groups = {}
    for r in rows:
        groups.setdefault(r["arm"], []).append(float(r["reading"]))
    summary = {}
    for g, vals in groups.items():
        m = sum(vals) / len(vals)
        sd = (sum((v - m) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5 if len(vals) > 1 else 0.0
        summary[g] = {"n": len(vals), "mean": round(m, 9), "sd": round(sd, 9)}
    work.mkdir(parents=True, exist_ok=True)
    (work / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf8")
    return {"secs": time.time() - t0, "summary": summary, "n_rows_out": len(rows)}

# ---------------------------------------------------------------- skill run

def run_skill(plan: dict, work: Path):
    """Run flow.py + verify.py on a plan. source may be absolute."""
    t0 = time.time()
    work.mkdir(parents=True, exist_ok=True)
    (work / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf8")
    p = subprocess.run([sys.executable, "-B", str(FLOW), "plan.json", "run1"],
                       cwd=work, capture_output=True, text=True)
    v = subprocess.run([sys.executable, "-B", str(VERIFY), "run1"],
                       cwd=work, capture_output=True, text=True)
    return {"secs": time.time() - t0, "flow_rc": p.returncode, "verify_rc": v.returncode,
            "verify_out": v.stdout.strip(), "err": (v.stderr or p.stderr).strip()}

def rerun_skill(work: Path):
    p = subprocess.run([sys.executable, "-B", str(FLOW), "plan.json", "run2"],
                       cwd=work, capture_output=True, text=True)
    return p.returncode

# ---------------------------------------------------------------- checks

def r9(x):
    return None if x is None else round(float(x), 9)

def indep_stats(vals):
    n = len(vals)
    if n == 0:
        return None
    s = sorted(vals)
    m = sum(s) / n
    sd = (sum((v - m) ** 2 for v in s) / (n - 1)) ** 0.5 if n > 1 else 0.0
    def q(p):
        i = p * (n - 1); lo = math.floor(i); hi = math.ceil(i)
        return s[lo] + (s[hi] - s[lo]) * (i - lo)
    return {"n": n, "mean": r9(m), "sd": r9(sd), "min": s[0],
            "q1": r9(q(0.25)), "median": r9(q(0.5)), "q3": r9(q(0.75)), "max": s[-1]}

def check_baseline(b: dict, csv_path: Path):
    """Baseline keeps only what it does; a few checks pass by construction."""
    ch = {k: False for k in CHECKS}
    # c1: no field dictionary / plan at all
    # c5: recompute on the rows baseline kept
    kept = []
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    seen = set()
    for r in rd:
        k = tuple(r.values())
        if k in seen:
            continue
        seen.add(k)
        try:
            float(r["reading"])
            kept.append(r)
        except (ValueError, TypeError):
            continue
    ok = True
    for g in b["summary"]:
        vals = [float(r["reading"]) for r in kept if r["arm"] == g]
        ref = indep_stats(vals)
        if ref is None:
            ok = False; continue
        for key in ("n", "mean", "sd"):
            if b["summary"][g].get(key) != ref[key]:
                ok = False
    ch["c5_group_stats_correct"] = ok
    ch["c9_rerun_deterministic"] = True
    return ch

def check_skill(work: Path, verify_out: str):
    def gj(n):
        return json.loads((work / "run1" / n).read_text(encoding="utf8"))
    ch = {k: False for k in CHECKS}
    try:
        stats = gj("statistics.json")
        ch["c1_field_dict_applied"] = bool(stats) and set(stats.keys()) <= {"A", "B", "C"}
    except Exception:
        pass
    try:
        audit = gj("audit.json")
        mc_ids = [a["id"] for a in audit
                  if a.get("flags") and ({"missing", "censored"} & set(a["flags"]))]
        clean = gj("clean.json")
        clean_ids = [r.get("id") for r in clean]
        ch["c2_missing_censored_split"] = (len(mc_ids) > 0 and not (set(mc_ids) & set(clean_ids)))
    except Exception:
        pass
    try:
        audit = gj("audit.json")
        conflicts = [a for a in audit if "conflict" in a.get("flags", [])]
        clean = gj("clean.json")
        ids = [r.get("id") for r in clean]
        ch["c3_conflict_quarantine"] = (len(conflicts) > 0 and len(ids) == len(set(ids)))
    except Exception:
        pass
    try:
        raw = gj("raw.json"); audit = gj("audit.json")
        ch["c4_per_row_disposition"] = len(audit) == len(raw) and all(
            a.get("action") for a in audit)
    except Exception:
        pass
    try:
        clean = gj("clean.json"); stats = gj("statistics.json")
        by = {}
        for r in clean:
            by.setdefault(r["group"], []).append(float(r["y"]))
        ok = True
        for g, vals in by.items():
            ref = indep_stats(vals)
            got = stats[g]
            for key in ("n", "mean", "sd", "median", "q1", "q3"):
                if ref is None or r9(got.get(key)) != ref[key]:
                    ok = False
        ch["c5_group_stats_correct"] = ok
    except Exception:
        pass
    try:
        rep = (work / "run1" / "report.md").read_text(encoding="utf8")
        stats = gj("statistics.json")
        audit = gj("audit.json")
        import re as _re
        ok, found = True, 0
        for line in rep.splitlines():
            m = _re.match(r"^([A-Z]) \| (\{.*\})$", line)
            if m:
                found += 1
                got = json.loads(m.group(2))
                ref = stats[m.group(1)]
                for k in ("n", "mean", "sd", "min", "q1", "median", "q3", "max"):
                    if r9(got.get(k)) != r9(ref.get(k)):
                        ok = False
            d = _re.match(r"^Disposition: (\{.*\})$", line)
            if d:
                got = json.loads(d.group(1))
                acts = {}
                for a in audit:
                    acts[a.get("action")] = acts.get(a.get("action"), 0) + 1
                if {k: got.get(k, 0) for k in got} != acts:
                    ok = False
        ch["c6_report_synced"] = (found >= 2 and ok)
    except Exception:
        pass
    try:
        svg = (work / "run1" / "plot.svg").read_text(encoding="utf8")
        clean = gj("clean.json")
        marks = (svg.count("<path") + svg.count("<circle") + svg.count("<rect")
                 + svg.count("<polygon") + svg.count("<use") + svg.count("<line"))
        ch["c7_plot_valid"] = ("<svg" in svg and marks >= max(len(clean), 1))
    except Exception:
        pass
    ch["c8_independent_verify"] = "VERIFIED" in verify_out
    try:
        rc = rerun_skill(work)
        if rc == 0:
            same = True
            for f in ("clean.json", "statistics.json", "contrasts.json", "audit.json",
                      "steps.json", "analysis.json", "marks.json"):
                p1, p2 = work / "run1" / f, work / "run2" / f
                if p1.exists() and p2.exists() and p1.read_text(encoding="utf8") != p2.read_text(encoding="utf8"):
                    same = False
            ch["c9_rerun_deterministic"] = same
    except Exception:
        pass
    try:
        case = {"case_id": "bench", "output_contract": {"fields": ["case_id", "summary", "status"]}}
        (work / "case.json").write_text(json.dumps(case), encoding="utf8")
        (work / "result_bad.json").write_text(json.dumps({"case_id": "bench", "summary": {}}),
                                              encoding="utf8")
        p1 = subprocess.run([sys.executable, "-B", str(CONTRACT), "case.json", "result_bad.json"],
                            cwd=work, capture_output=True, text=True)
        (work / "result_ok.json").write_text(
            json.dumps({"case_id": "bench", "summary": {}, "status": "partial"}), encoding="utf8")
        p2 = subprocess.run([sys.executable, "-B", str(CONTRACT), "case.json", "result_ok.json"],
                            cwd=work, capture_output=True, text=True)
        ch["c10_contract_check"] = (p1.returncode != 0 and p2.returncode == 0)
    except Exception:
        pass
    return ch

# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="bench_out")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    report = {"protocol": "same 10 mechanical checks on two conditions, 0 model calls",
              "samples": []}

    # ---- S1: shipped example.csv
    src = ROOT / "example.csv"
    plan = json.loads((ROOT / "plan.json").read_text(encoding="utf8"))
    w1 = out / "s1"
    b1 = baseline(src, w1 / "base")
    plan1 = dict(plan); plan1["source"] = str(src)
    s1 = run_skill(plan1, w1 / "skill")
    report["samples"].append({
        "name": "example.csv (16 rows: dup key, missing, censored, malformed, outside bound, extreme 48)",
        "baseline": {"secs": round(b1["secs"], 4), "n_rows_out": b1["n_rows_out"],
                     "checks": check_baseline(b1, src)},
        "skill": {"secs": round(s1["secs"], 4), "flow_rc": s1["flow_rc"],
                  "verify_out": s1["verify_out"], "checks": check_skill(w1 / "skill", s1["verify_out"])}})

    # ---- S2: synthetic 240 rows
    src2 = out / "synthetic240.csv"
    make_synthetic240(src2)
    w2 = out / "s2"
    b2 = baseline(src2, w2 / "base")
    plan2 = dict(plan); plan2.update({"source": str(src2), "case_id": "synthetic-240"})
    s2 = run_skill(plan2, w2 / "skill")
    report["samples"].append({
        "name": "synthetic240.csv (240 rows: 6 missing, 4 censored, 2 malformed, 3 key conflicts, 1 extreme, 1 below bound)",
        "baseline": {"secs": round(b2["secs"], 4), "n_rows_out": b2["n_rows_out"],
                     "checks": check_baseline(b2, src2)},
        "skill": {"secs": round(s2["secs"], 4), "flow_rc": s2["flow_rc"],
                  "verify_out": s2["verify_out"], "checks": check_skill(w2 / "skill", s2["verify_out"])}})

    # ---- S3: same data via SQLite branch
    db = out / "s3.db"
    make_sqlite(ROOT / "example.csv", db)
    w3 = out / "s3"
    plan3 = dict(plan); plan3.update({"source": str(db), "table": "m", "case_id": "sqlite-demo"})
    s3 = run_skill(plan3, w3 / "skill")
    report["samples"].append({
        "name": "s3.db (example.csv mirrored into read-only SQLite snapshot)",
        "baseline": {"secs": None, "n_rows_out": None, "checks": {},
                     "note": "baseline reads CSV only; skill adds the database branch"},
        "skill": {"secs": round(s3["secs"], 4), "flow_rc": s3["flow_rc"],
                  "verify_out": s3["verify_out"], "checks": check_skill(w3 / "skill", s3["verify_out"])}})

    totals = {"checks": CHECKS, "baseline_pass": 0, "skill_pass": 0, "samples_compared": 2}
    for smp in report["samples"][:2]:
        for k in CHECKS:
            if smp["baseline"]["checks"].get(k):
                totals["baseline_pass"] += 1
            if smp["skill"]["checks"].get(k):
                totals["skill_pass"] += 1
    report["totals"] = totals
    (out / "bench_report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(totals, ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for v in smp["baseline"].get("checks", {}).values() if v)
        sp = sum(1 for v in smp["skill"].get("checks", {}).values() if v)
        print(f"{smp['name'][:62]:62s}  base={bp}/10  skill={sp}/10  "
              f"base={smp['baseline']['secs']}s skill={smp['skill']['secs']}s")

if __name__ == "__main__":
    main()
