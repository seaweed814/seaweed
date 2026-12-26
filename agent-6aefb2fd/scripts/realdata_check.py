#!/usr/bin/env python3
"""Real-data check on the three public UCI snapshots shipped in examples/.

Run: python3 scripts/realdata_check.py --out _realdata
No model calls; deterministic except timings/event timestamps.
Writes <out>/realdata_report.json and prints a one-line summary per dataset.
"""
import argparse, json, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "examples"
AUTOPLAN = ROOT / "autoplan.py"
FLOW = ROOT / "flow.py"
VERIFY = ROOT / "verify.py"
BATCH = ROOT / "batch.py"
DIAGNOSE = ROOT / "diagnose.py"
CORRELATE = ROOT / "correlate.py"


def sh(args, cwd=None):
    t0 = time.time()
    p = subprocess.run([sys.executable, "-B"] + [str(a) for a in args],
                       cwd=cwd, capture_output=True, text=True)
    return {"rc": p.returncode, "secs": round(time.time() - t0, 3),
            "out": (p.stdout or "").strip()[-300:], "err": (p.stderr or "").strip()[-500:]}


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="realdata_out")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    checks, datasets, cmds = {}, {}, {}

    # ---------------- Iris: autoplan -> 4-endpoint batch -> verify -> diagnose
    cmds["iris_autoplan"] = sh([AUTOPLAN, EX / "uci_iris_wide.csv", "--out", out / "auto_iris",
                                "--group", "arm", "--id", "sample", "--unit", "cm"])
    cmds["iris_batch"] = sh([BATCH, out / "auto_iris" / "plan.draft.json", out / "iris_batch", "--jobs", "4"])
    cmds["iris_verify"] = sh([BATCH, "--verify", out / "iris_batch"])
    cmds["iris_diagnose"] = sh([DIAGNOSE, out / "iris_batch" / "run1" / "petal_length"])
    ib = load(out / "iris_batch" / "batch.json")
    idia = load(out / "iris_batch" / "run1" / "petal_length" / "diagnostics.json")
    datasets["uci_iris"] = {
        "rows": 150, "groups": ["Iris-setosa", "Iris-versicolor", "Iris-virginica"],
        "endpoints": ib["n_endpoints"], "verified": ib["n_verified"],
        "eligible_per_endpoint": sorted({e["n_eligible"] for e in ib["endpoints"]}),
        "petal_length_means": {g: round(v["mean"], 4) for g, v in
                               ib["endpoints"][2]["statistics"].items()},
        "petal_length_diagnostics": {
            "normality": {g: o["normality_at_alpha"] for g, o in idia["groups"].items()},
            "levene_p": idia["variance"]["levene_p"],
            "variance": idia["variance"]["variance_at_alpha"],
        },
    }
    checks["iris_batch_4_verified"] = (
        cmds["iris_verify"]["rc"] == 0 and ib["n_endpoints"] == 4 and ib["n_verified"] == 4
        and all(e["n_eligible"] == 150 and len(e["groups"]) == 3 for e in ib["endpoints"]))
    checks["iris_diagnostics_ran"] = (
        cmds["iris_diagnose"]["rc"] == 0 and idia["n_eligible"] == 150
        and idia["variance"]["variance_at_alpha"] == "heterogeneous"
        and (out / "iris_batch" / "run1" / "petal_length" / "qq.png").stat().st_size > 1000)

    # ---------------- Wine: autoplan -> 13-endpoint batch -> diagnose + correlation
    cmds["wine_autoplan"] = sh([AUTOPLAN, EX / "uci_wine_wide.csv", "--out", out / "auto_wine",
                                "--group", "wine_class", "--id", "sample", "--unit", "wine_raw"])
    cmds["wine_batch"] = sh([BATCH, out / "auto_wine" / "plan.draft.json", out / "wine_batch", "--jobs", "4"])
    cmds["wine_verify"] = sh([BATCH, "--verify", out / "wine_batch"])
    cmds["wine_diagnose"] = sh([DIAGNOSE, out / "wine_batch" / "run1" / "alcohol"])
    corr_plan = {"case_id": "wine-corr", "source": str(EX / "uci_wine_wide.csv"),
                 "columns": "auto", "missing": ["", "NA"], "censored": []}
    (out / "corr_wine.json").write_text(json.dumps(corr_plan, indent=1), encoding="utf8")
    cmds["wine_correlate"] = sh([CORRELATE, out / "corr_wine.json", out / "wine_corr"])
    cmds["wine_corr_verify"] = sh([CORRELATE, "--verify", out / "wine_corr"])
    wb = load(out / "wine_batch" / "batch.json")
    wdia = load(out / "wine_batch" / "run1" / "alcohol" / "diagnostics.json")
    wc = load(out / "wine_corr" / "correlations.json")
    top = max((p for p in wc["pairs"] if p["pearson_r"] is not None),
              key=lambda p: abs(p["pearson_r"]))
    datasets["uci_wine"] = {
        "rows": 178, "groups": ["class1", "class2", "class3"],
        "endpoints": wb["n_endpoints"], "verified": wb["n_verified"],
        "eligible_per_endpoint": sorted({e["n_eligible"] for e in wb["endpoints"]}),
        "alcohol_normality": {g: o["normality_at_alpha"] for g, o in wdia["groups"].items()},
        "corr_columns": len(wc["columns"]), "corr_pairs": len(wc["pairs"]),
        "corr_n_range": [min(p["n"] for p in wc["pairs"]), max(p["n"] for p in wc["pairs"])],
        "top_pearson": {"x": top["x"], "y": top["y"],
                        "pearson_r": round(top["pearson_r"], 4),
                        "spearman_rho": round(top["spearman_rho"], 4),
                        "ci95": [round(top["pearson_ci95"][0], 4), round(top["pearson_ci95"][1], 4)]},
    }
    checks["wine_batch_13_verified"] = (
        cmds["wine_verify"]["rc"] == 0 and wb["n_endpoints"] == 13 and wb["n_verified"] == 13
        and all(e["n_eligible"] == 178 and len(e["groups"]) == 3 for e in wb["endpoints"]))
    checks["wine_diagnostics_ran"] = (
        cmds["wine_diagnose"]["rc"] == 0 and wdia["n_eligible"] == 178
        and wdia["variance"]["variance_at_alpha"] == "not_rejected")
    checks["wine_correlation_78_verified"] = (
        cmds["wine_corr_verify"]["rc"] == 0 and len(wc["columns"]) == 13
        and len(wc["pairs"]) == 78 and wc["pairs"][0]["n"] == 178
        and all(p["pearson_p_holm"] is not None for p in wc["pairs"]))

    # ---------------- Concrete: autoplan single endpoint -> flow -> verify -> diagnose
    cmds["concrete_autoplan"] = sh([AUTOPLAN, EX / "uci_concrete_wide.csv", "--out", out / "auto_concrete",
                                    "--group", "age_bin", "--id", "sample",
                                    "--unit", "source_unit", "--y", "Strength"])
    cmds["concrete_flow"] = sh([FLOW, out / "auto_concrete" / "plan.draft.json", out / "concrete_run"])
    cmds["concrete_verify"] = sh([VERIFY, out / "concrete_run"])
    cmds["concrete_diagnose"] = sh([DIAGNOSE, out / "concrete_run"])
    cd = load(out / "concrete_run" / "diagnostics.json")
    cs = load(out / "concrete_run" / "statistics.json")
    datasets["uci_concrete"] = {
        "rows": 1030, "groups": sorted(cs), "eligible": sum(v["n"] for v in cs.values()),
        "strength_means": {g: round(v["mean"], 4) for g, v in cs.items()},
        "normality": {g: o["normality_at_alpha"] for g, o in cd["groups"].items()},
        "levene_p": cd["variance"]["levene_p"],
    }
    checks["concrete_flow_1030_verified"] = (
        cmds["concrete_verify"]["rc"] == 0 and "1030 records 1030 eligible" in cmds["concrete_verify"]["out"]
        and sum(v["n"] for v in cs.values()) == 1030)
    checks["concrete_diagnostics_ran"] = (
        cmds["concrete_diagnose"]["rc"] == 0
        and all(o["normality_at_alpha"] == "reject_normality" for o in cd["groups"].values()))

    report = {
        "protocol": "3 public UCI snapshots from examples/, 0 model calls, "
                    "autoplan -> batch/flow -> verify -> diagnose/correlate",
        "datasets": datasets, "checks": checks,
        "summary": {"passed": sum(checks.values()), "total": len(checks)},
        "commands": cmds,
        "notes": [
            "UCI snapshots are public research data, not the platform's fixed cases.",
            "Concrete age bins have no row in (28,55], so only age_le_28 and age_gt_55 are present.",
            "Diagnostics report evidence for test choice; they are not proof of normality or independence.",
        ],
    }
    (out / "realdata_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    for k, v in checks.items():
        print("  %s: %s" % (k, v))
    for k, d in datasets.items():
        print(k, json.dumps({x: d[x] for x in d if x not in ('petal_length_means',)}, ensure_ascii=False))
    return 0 if report["summary"]["passed"] == report["summary"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())