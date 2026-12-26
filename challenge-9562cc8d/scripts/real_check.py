#!/usr/bin/env python3
"""Reproducible real-data check on attributed UCI snapshots (Iris, Wine, Concrete).

Raw inputs (download from the UCI Machine Learning Repository):
  bezdekIris.data, wine.data, concrete.csv
Usage:
  python3 scripts/real_check.py --raw-dir <dir> --out <new_dir>
The script normalizes headers into <out>/data/*.csv (and iris.db), runs the
panels / heatmap / scatter pipelines plus their independent verifiers, and
writes <out>/real_check_report.json. No platform case or answer is included.
"""
import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run(cmd, cwd=None):
    p = subprocess.run([PY, "-B"] + [str(x) for x in cmd], cwd=cwd, capture_output=True, text=True)
    return dict(rc=p.returncode, out=(p.stdout or "").strip()[-800:], err=(p.stderr or "").strip()[-800:])


def load(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def save(p, obj):
    Path(p).write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf8")


def normalize(raw_dir, data_dir):
    data_dir.mkdir(parents=True)
    iris_raw = Path(raw_dir) / "bezdekIris.data"
    wine_raw = Path(raw_dir) / "wine.data"
    conc_raw = Path(raw_dir) / "concrete.csv"
    for f in (iris_raw, wine_raw, conc_raw):
        if not f.exists():
            raise SystemExit("missing raw file: " + str(f))
    # Iris (bezdek variant): 4 numeric + species, no header.
    iris_cols = ["sepal_length_cm", "sepal_width_cm", "petal_length_cm", "petal_width_cm", "species"]
    with iris_raw.open(encoding="utf8") as f, (data_dir / "iris.csv").open("w", newline="", encoding="utf8") as g:
        w = csv.writer(g); w.writerow(iris_cols)
        for line in f:
            parts = [x.strip() for x in line.strip().split(",") if x.strip() != ""]
            if len(parts) >= 5:
                w.writerow(parts[:4] + [parts[4]])
    # Wine: class + 13 numeric, no header.
    wine_cols = ["class", "alcohol", "malic_acid", "ash", "alcalinity_of_ash", "magnesium",
                 "total_phenols", "flavanoids", "nonflavanoid_phenols", "proanthocyanins",
                 "color_intensity", "hue", "od280_od315", "proline"]
    with wine_raw.open(encoding="utf8") as f, (data_dir / "wine.csv").open("w", newline="", encoding="utf8") as g:
        w = csv.writer(g); w.writerow(wine_cols)
        for line in f:
            parts = [x.strip() for x in line.strip().split(",")]
            if len(parts) == 14:
                w.writerow(parts)
    # Concrete: original header -> documented snake_case names.
    ren = {"Cement": "cement", "BlastFurnaceSlag": "blast_furnace_slag", "FlyAsh": "fly_ash",
           "Water": "water", "Superplasticizer": "superplasticizer", "CoarseAggregate": "coarse_aggregate",
           "FineAggregate": "fine_aggregate", "Age": "age_day", "Strength": "compressive_strength_mpa"}
    with conc_raw.open(newline="", encoding="utf-8-sig") as f, (data_dir / "concrete.csv").open(
            "w", newline="", encoding="utf8") as g:
        r = csv.DictReader(f)
        w = csv.DictWriter(g, fieldnames=list(ren.values())); w.writeheader()
        for row in r:
            w.writerow({ren[k]: row[k].strip() for k in r.fieldnames})
    return data_dir / "iris.csv", data_dir / "wine.csv", data_dir / "concrete.csv"


CONFIG_IRIS = {
    "source": "UCI Iris (bezdek variant), public snapshot, 150 records",
    "title": "Morphological measurements by Iris species",
    "kind": "panels", "id": None, "group": "species",
    "groups": ["Iris-setosa", "Iris-versicolor", "Iris-virginica"],
    "measures": [
        {"name": "sepal_length_cm", "label": "Sepal length", "unit": "cm", "min": 0, "scale": "linear"},
        {"name": "sepal_width_cm", "label": "Sepal width", "unit": "cm", "min": 0, "scale": "linear"},
        {"name": "petal_length_cm", "label": "Petal length", "unit": "cm", "min": 0, "scale": "linear"},
        {"name": "petal_width_cm", "label": "Petal width", "unit": "cm", "min": 0, "scale": "linear"}],
    "missing": ["", "NA", "?"], "dedup": "equal_first", "width_mm": 183, "dpi": 450, "font": "DejaVu Sans"}

WINE_MEASURES = ["alcohol", "malic_acid", "ash", "alcalinity_of_ash", "magnesium", "total_phenols",
                 "flavanoids", "nonflavanoid_phenols", "proanthocyanins", "color_intensity", "hue",
                 "od280_od315", "proline"]
WINE_LABELS = {"alcohol": "Alcohol", "malic_acid": "Malic acid", "ash": "Ash",
               "alcalinity_of_ash": "Alcalinity of ash", "magnesium": "Magnesium",
               "total_phenols": "Total phenols", "flavanoids": "Flavanoids",
               "nonflavanoid_phenols": "Nonflavanoid phenols", "proanthocyanins": "Proanthocyanins",
               "color_intensity": "Color intensity", "hue": "Hue", "od280_od315": "OD280/OD315",
               "proline": "Proline"}
CONFIG_WINE_PANELS = {
    "source": "UCI Wine public snapshot (13 chemical measurements)",
    "title": "Chemical measurements by wine cultivar",
    "kind": "panels", "group": "class", "groups": ["1", "2", "3"],
    "measures": [{"name": k, "label": WINE_LABELS[k], "unit": "a.u.", "min": 0} for k in WINE_MEASURES],
    "missing": ["", "NA", "?"], "dedup": "review", "width_mm": 183, "height_mm": 240, "dpi": 450,
    "font": "DejaVu Sans"}
CONFIG_WINE_HEAT = {
    "source": "UCI Wine public snapshot, 178 records",
    "title": "Pairwise correlations among wine chemical measurements",
    "kind": "heatmap", "measures": WINE_MEASURES, "labels": WINE_LABELS,
    "layout": "lower", "method": "pearson", "secondary": "spearman", "annotate": True,
    "missing": ["", "NA", "?"], "dedup": "equal_first", "width_mm": 183, "height_mm": 170,
    "dpi": 450, "font": "DejaVu Sans"}
CONFIG_CONCRETE = {
    "source": "UCI Concrete compressive strength public snapshot, 1030 records",
    "title": "Compressive strength versus curing age",
    "kind": "scatter", "id": None, "group": None, "groups": ["All observations"],
    "x": "age_day", "xlabel": "Curing age", "xunit": "day", "xscale": "log",
    "y": "compressive_strength_mpa", "ylabel": "Compressive strength", "yunit": "MPa", "yscale": "linear",
    "xmin": 0, "ymin": 0, "trend": "ols", "missing": ["", "NA", "?"], "dedup": "review",
    "width_mm": 89, "height_mm": 82, "dpi": 450, "font": "DejaVu Sans"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--out", default="_real_check")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    data = out / "data"
    iris_csv, wine_csv, conc_csv = normalize(args.raw_dir, data)
    report = {"protocol": "real UCI snapshots, local normalized CSV/SQLite; no platform case",
              "raw_sha256": {f: sha(Path(args.raw_dir) / f) for f in
                             ("bezdekIris.data", "wine.data", "concrete.csv")},
              "normalized_sha256": {p.name: sha(p) for p in (iris_csv, wine_csv, conc_csv)},
              "results": {}}
    # ---- 1. Iris panels CSV
    work = out / "iris_panels"; work.mkdir()
    save(work / "cfg.json", CONFIG_IRIS)
    r1 = run([ROOT / "panels.py", iris_csv, work / "cfg.json", work / "out"], cwd=work)
    v1 = run([ROOT / "verify_panels.py", iris_csv, work / "out"])
    m1 = load(work / "out" / "mapping.json")
    report["results"]["iris_panels_csv"] = dict(
        verify_rc=v1["rc"], verify=v1["out"], render_rc=r1["rc"],
        n_source=m1["n_source"], n_kept_any=m1["n_kept_any"], n_excluded=m1["n_excluded"],
        counts=m1["counts"], panels=len(m1["panels"]),
        excluded_reason_duplicate=sum(1 for e in load(work / "out" / "rows.json")
                                      if "duplicate_equal_first" in e["reasons"]),
        svg_sha256=sha(work / "out" / "figure.svg"))
    # ---- 2. Iris panels SQLite (must match CSV SVG byte-for-byte)
    db = data / "iris.db"
    con = sqlite3.connect(db)
    with iris_csv.open(newline="", encoding="utf8") as f:
        rows = list(csv.reader(f))
    con.execute("CREATE TABLE iris (" + ",".join('"' + c + '" TEXT' for c in rows[0]) + ")")
    con.executemany("INSERT INTO iris VALUES (" + ",".join("?" * len(rows[0])) + ")", rows[1:])
    con.commit(); con.close()
    wdb = out / "iris_panels_db"; wdb.mkdir()
    cfg_db = dict(CONFIG_IRIS); cfg_db["table"] = "iris"
    save(wdb / "cfg.json", cfg_db)
    r2 = run([ROOT / "panels.py", db, wdb / "cfg.json", wdb / "out"], cwd=wdb)
    v2 = run([ROOT / "verify_panels.py", db, wdb / "out"])
    report["results"]["iris_panels_sqlite"] = dict(
        verify_rc=v2["rc"], verify=v2["out"], render_rc=r2["rc"],
        svg_equals_csv=(wdb / "out" / "figure.svg").read_bytes() == (work / "out" / "figure.svg").read_bytes(),
        n_kept_any=load(wdb / "out" / "mapping.json")["n_kept_any"])
    # ---- 3. Wine panels
    work = out / "wine_panels"; work.mkdir()
    save(work / "cfg.json", CONFIG_WINE_PANELS)
    r3 = run([ROOT / "panels.py", wine_csv, work / "cfg.json", work / "out"], cwd=work)
    v3 = run([ROOT / "verify_panels.py", wine_csv, work / "out"])
    m3 = load(work / "out" / "mapping.json")
    report["results"]["wine_panels"] = dict(
        verify_rc=v3["rc"], verify=v3["out"], render_rc=r3["rc"], panels=len(m3["panels"]),
        groups=len(m3["groups"]), n_source=m3["n_source"], n_kept_any=m3["n_kept_any"])
    # ---- 4. Wine correlation heatmap
    work = out / "wine_heatmap"; work.mkdir()
    save(work / "cfg.json", CONFIG_WINE_HEAT)
    r4 = run([ROOT / "heatmap.py", wine_csv, work / "cfg.json", work / "out"], cwd=work)
    v4 = run([ROOT / "verify_heatmap.py", wine_csv, work / "out"])
    m4 = load(work / "out" / "mapping.json")
    with (work / "out" / "correlations.csv").open(encoding="utf8") as f:
        cr = {(x["var1"], x["var2"]): x for x in csv.DictReader(f)}
    pick = {}
    for key in [("total_phenols", "flavanoids"), ("color_intensity", "hue"), ("color_intensity", "magnesium")]:
        x = cr.get(key) or cr.get((key[1], key[0]))
        pick["~".join(key)] = dict(r=x["pearson_r"], p=x["p"], holm=x["holm_p"],
                                    spearman=x["spearman_rho"], warnings=x["warnings"])
    report["results"]["wine_heatmap"] = dict(
        verify_rc=v4["rc"], verify=v4["out"], render_rc=r4["rc"], cells=len(m4["cells"]),
        pairs=m4["pair_count"], flagged_pairs=m4["flagged_pairs"], n_range=m4["n_range"],
        selected_pairs=pick)
    # ---- 5. Concrete scatter with log x + OLS
    work = out / "concrete_scatter"; work.mkdir()
    save(work / "cfg.json", CONFIG_CONCRETE)
    r5 = run([ROOT / "scatter.py", conc_csv, work / "cfg.json", work / "out"], cwd=work)
    v5 = run([ROOT / "verify_scatter.py", conc_csv, work / "out"])
    m5 = load(work / "out" / "mapping.json")
    report["results"]["concrete_scatter"] = dict(
        verify_rc=v5["rc"], verify=v5["out"], render_rc=r5["rc"], n_source=m5["n_source"],
        n_plotted=m5["n_plotted"], n_excluded=m5["n_excluded"],
        duplicates_retained=sum(1 for e in load(work / "out" / "rows.json")
                                if "duplicate_row_review" in e["flags"]),
        trend_result=m5["trend_result"])
    report["all_verify_pass"] = all(v["verify_rc"] == 0 for v in report["results"].values())
    save(out / "real_check_report.json", report)
    print(json.dumps({k: {"verify_rc": v.get("verify_rc"), "verify": v.get("verify")}
                      for k, v in report["results"].items()}, ensure_ascii=False, indent=1))
    print("all_verify_pass:", report["all_verify_pass"])


if __name__ == "__main__":
    main()