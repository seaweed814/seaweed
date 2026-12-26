#!/usr/bin/env python3
"""Real-data v4 check: inventory -> profile -> panels (mean +/- 95% CI, Welch/Holm)
-> independent verify -> deliver/contract on normalized UCI Iris and Wine snapshots.

Usage: python3 -B scripts/real_check_v4.py --raw-dir <dir-with-bezdekIris.data,wine.data,concrete.csv> --out <new_dir>
Uses scripts/real_check.py's normalization and configs; no platform case is included.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_check as rc  # noqa: E402


def run(args, cwd=None):
    p = subprocess.run([PY, "-B"] + [str(x) for x in args], cwd=cwd, capture_output=True, text=True)
    return dict(rc=p.returncode, out=(p.stdout or "").strip()[-900:], err=(p.stderr or "").strip()[-900:])


def load(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf8")


def v4_cfg(base, title):
    cfg = dict(base)
    cfg.update(title=title, summary="mean_ci95", sig="welch", show_sig=True, show_box=False)
    return cfg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--out", default="_real_check_v4")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    data = out / "data"
    iris_csv, wine_csv, _ = rc.normalize(args.raw_dir, data)
    report = dict(protocol="real UCI snapshots; v4 mean/CI + Welch/Holm + delivery; no platform case",
                  raw_sha256={n: rc.sha(Path(args.raw_dir) / n)
                              for n in ("bezdekIris.data", "wine.data", "concrete.csv")},
                  results={})

    # inventory + profile on real normalized tables
    inv_dir = out / "inventory"; inv_dir.mkdir()
    ri = run([ROOT / "inventory.py", data, "--out", inv_dir / "inventory.json"])
    inv = load(inv_dir / "inventory.json") if (inv_dir / "inventory.json").exists() else {}
    prof_dir = out / "profile_iris"
    rp = run([ROOT / "profile_data.py", iris_csv, prof_dir,
              "--task", "Compare sepal and petal measurements (cm) across the three Iris species."])
    pcfg = load(prof_dir / "panels_config.json") if (prof_dir / "panels_config.json").exists() else {}
    report["results"]["inventory_profile"] = dict(
        inventory_rc=ri["rc"], n_tables=sum(1 for f in inv.get("files", []) if f.get("kind") == "table"),
        iris_rows=next((f.get("rows") for f in inv.get("files", []) if f.get("name") == "iris.csv"), None),
        profile_rc=rp["rc"], units=[m.get("unit") for m in pcfg.get("measures", [])])

    # Iris: mean +/- 95% CI + Welch/Holm brackets
    wi = out / "iris_panels"; wi.mkdir()
    save(wi / "cfg.json", v4_cfg(rc.CONFIG_IRIS, "Iris measurements: mean, 95% CI, Welch+Holm"))
    r1 = run([ROOT / "panels.py", iris_csv, wi / "cfg.json", wi / "out"], cwd=wi)
    v1 = run([ROOT / "verify_panels.py", iris_csv, wi / "out"])
    m1 = load(wi / "out" / "mapping.json") if (wi / "out" / "mapping.json").exists() else {}
    comps1 = [c for p in m1.get("panels", []) for c in p.get("comparisons", [])]
    (wi / "verify.log").write_text(v1["out"] + "\n", encoding="utf8")
    report["results"]["iris_mean_ci_welch"] = dict(
        render_rc=r1["rc"], verify_rc=v1["rc"], verify=v1["out"], panels=len(m1.get("panels", [])),
        n_source=m1.get("n_source"), n_kept_any=m1.get("n_kept_any"),
        n_comparisons=len(comps1), n_significant=sum(1 for c in comps1 if c.get("significant")),
        n_drawn=sum(len(p.get("drawn_significance", [])) for p in m1.get("panels", [])),
        sample_comparison={k: comps1[0].get(k) for k in
                           ("group_a", "group_b", "mean_diff", "t", "df", "p", "holm_p", "cohen_d")
                           } if comps1 else None)

    # Wine: 13 panels mean +/- 95% CI + Welch/Holm
    ww = out / "wine_panels"; ww.mkdir()
    save(ww / "cfg.json", v4_cfg(rc.CONFIG_WINE_PANELS, "Wine measurements: mean, 95% CI, Welch+Holm"))
    r2 = run([ROOT / "panels.py", wine_csv, ww / "cfg.json", ww / "out"], cwd=ww)
    v2 = run([ROOT / "verify_panels.py", wine_csv, ww / "out"])
    m2 = load(ww / "out" / "mapping.json") if (ww / "out" / "mapping.json").exists() else {}
    comps2 = [c for p in m2.get("panels", []) for c in p.get("comparisons", [])]
    report["results"]["wine_mean_ci_welch"] = dict(
        render_rc=r2["rc"], verify_rc=v2["rc"], verify=v2["out"], panels=len(m2.get("panels", [])),
        n_source=m2.get("n_source"), n_comparisons=len(comps2),
        n_significant=sum(1 for c in comps2 if c.get("significant")),
        n_drawn=sum(len(p.get("drawn_significance", [])) for p in m2.get("panels", [])))

    # Delivery: fill result.json from Iris outputs, validate against a synthetic contract
    wd = out / "deliver"; wd.mkdir()
    case = {"case_id": "real-v4-iris", "output_contract": {
        "required": ["case_id", "status", "figure_png", "figure_pdf", "figure_svg", "caption",
                     "figures", "files", "summary", "n_source", "n_significant"],
        "properties": {
            "case_id": {"type": "string"}, "status": {"type": "string", "enum": ["complete", "partial", "failed"]},
            "figure_png": {"type": "string"}, "figure_pdf": {"type": "string"}, "figure_svg": {"type": "string"},
            "caption": {"type": "string"}, "figures": {"type": "array", "items": {"type": "string"}},
            "files": {"type": "array", "items": {"type": "string"}}, "summary": {"type": "string"},
            "n_source": {"type": "integer"}, "n_significant": {"type": "integer"}}}}
    save(wd / "case.json", case)
    rd = run([ROOT / "deliver.py", "--case", wd / "case.json", "--output-dir", wd / "out",
              "--stage", str(wi / "out") + "=.", "--verification", wi / "verify.log",
              "--status", "complete", "--report", "contract_report.json"])
    res = load(wd / "out" / "result.json") if (wd / "out" / "result.json").exists() else {}
    rep = load(wd / "out" / "contract_report.json") if (wd / "out" / "contract_report.json").exists() else {}
    report["results"]["deliver_contract"] = dict(
        rc=rd["rc"], contract_passed=rep.get("passed"), errors=rep.get("errors"),
        n_source=res.get("n_source"), n_significant=res.get("n_significant"),
        status=res.get("status"), n_files=len(res.get("files", [])))
    report["all_pass"] = all([
        ri["rc"] == 0, rp["rc"] == 0, r1["rc"] == 0, v1["rc"] == 0, r2["rc"] == 0, v2["rc"] == 0,
        rd["rc"] == 0, bool(rep.get("passed")), res.get("n_source") == 150])
    save(out / "real_check_v4_report.json", report)
    print(json.dumps(report["results"], ensure_ascii=False, indent=1))
    print("all_pass:", report["all_pass"])
    raise SystemExit(0 if report["all_pass"] else 1)


if __name__ == "__main__":
    main()