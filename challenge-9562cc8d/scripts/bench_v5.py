#!/usr/bin/env python3
"""v5 regression bench: raw/headerless/SQLite inputs, single-command render+verify,
caption.md/value accounting, strict contract and contract-aware delivery.

No model calls. Usage:
  python3 -B scripts/bench_v5.py --out <new_dir> [--raw-dir <dir with bezdekIris.data,wine.data,concrete.csv>]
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


def run(cmd, cwd=None, timeout=300):
    p = subprocess.run([str(x) for x in cmd], cwd=str(cwd or ROOT), text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    return p.returncode, p.stdout


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def copy_snapshot(src_dir, dst_dir):
    shutil.copytree(src_dir, dst_dir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default="/home/user/Doubao/chats/38454579033207298/realcases")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists() and any(out.iterdir()):
        raise SystemExit("--out must be new/empty: " + str(out))
    out.mkdir(parents=True, exist_ok=True)
    raw = Path(args.raw_dir).resolve()
    iris = raw / "bezdekIris.data"
    wine = raw / "wine.data"
    concrete = raw / "concrete.csv"
    for p in (iris, wine, concrete):
        if not p.is_file():
            raise SystemExit("missing raw fixture: " + str(p))
    checks = []

    def check(name, fn):
        try:
            detail = fn()
            checks.append({"name": name, "ok": True, "detail": detail or "ok"})
        except Exception as exc:
            checks.append({"name": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}"})

    # ---------- 1. raw headerless Iris -> profile -> render_verified -> deliver
    def iris_flow():
        case = out / "iris_case"
        case.mkdir()
        shutil.copy(iris, case / "bezdekIris.data")
        (case / "task.md").write_text(
            "uci-iris-compare-001\nCompare sepal and petal measurements across the three species "
            "with box plots plus jittered points; report n per group and keep all 150 records.\n",
            encoding="utf8")
        (case / "case.json").write_text(json.dumps({
            "case_id": "uci-iris-compare-001",
            "output_contract": ["case_id", "sources", "status", "chart", "figure_paths",
                                "caption", "verification", "missing_information"]}),
            encoding="utf8")
        prof = out / "iris_prof"
        rc, log = run([PY, "-B", "profile_data.py", case, prof])
        assert rc == 0, log
        pj = load(prof / "profile.json")
        assert pj["n_rows"] == 150 and len(pj["columns"]) == 5, pj["n_rows"]
        assert pj["family"] == "iris", pj["family"]
        cfg = load(prof / "panels_config.json")
        assert cfg["group"] == "species" and len(cfg["measures"]) == 4
        assert cfg["show_box"] is True and cfg["dedup"] == "review"
        assert all(m["unit"] == "cm" for m in cfg["measures"]), cfg["measures"]
        rdir = case / "out"
        rc, log = run([PY, "-B", "render_verified.py", case / "bezdekIris.data",
                       prof / "panels_config.json", rdir])
        assert rc == 0, log
        s = load(rdir / "summary.json")
        assert s["chart"] == "box_jitter" and s["show_box"] is True
        assert s["n_source"] == 150 and s["n_kept_any"] == 150 and s["panels"] == 4
        assert s["missing_zero_tracking"]["measured_zero_values"] == 0
        assert (rdir / "caption.md").read_text(encoding="utf8").strip() == \
               (rdir / "caption.txt").read_text(encoding="utf8").strip()
        assert "Value accounting" in (rdir / "caption.txt").read_text(encoding="utf8")
        vj = load(rdir / "verification.json")
        assert vj["status"] == "passed" and vj["verify_returncode"] == 0
        fl = load(rdir / "run.json")["files"]
        assert fl["verification.json"] == sha(rdir / "verification.json")
        assert fl["verification.log"] == sha(rdir / "verification.log")
        rc, log = run([PY, "-B", "deliver.py", "--case", case / "case.json",
                       "--output-dir", rdir, "--stage", str(rdir) + "=."])
        assert rc == 0, log
        res = load(rdir / "result.json")
        assert res["case_id"] == "uci-iris-compare-001" and res["status"] == "success"
        assert res["chart"] == "box_jitter" and res["missing_information"] == []
        assert res["sources"] and len(res["sources"]) == 1
        assert "figure.png" in res["figure_paths"] and res["verification"]["status"] == "passed"
        # tamper the PNG -> independent verifier must catch it
        before = (rdir / "figure.png").read_bytes()
        (rdir / "figure.png").write_bytes(before + b"x")
        rc2, log2 = run([PY, "-B", "verify_panels.py", case / "bezdekIris.data", rdir])
        (rdir / "figure.png").write_bytes(before)
        assert rc2 != 0 and ("hash" in log2.lower() or "sha" in log2.lower()), log2[-400:]
        return "raw Iris 150x5, box_jitter, 4 panels, caption.md, strict list contract, tamper caught"

    check("iris_raw_end_to_end", iris_flow)

    # ---------- 2. wine.sqlite with placeholder columns + notes table beside wine.csv
    def wine_flow():
        case = out / "wine_case"
        case.mkdir()
        shutil.copy(wine, case / "wine.csv")
        dbp = case / "wine.sqlite"
        con = sqlite3.connect(dbp)
        con.execute("CREATE TABLE wine (" + ",".join(f"c{i} REAL" for i in range(14)) + ")")
        with wine.open(encoding="utf8") as fh:
            for row in csv.reader(fh):
                if row:
                    con.execute("INSERT INTO wine VALUES (" + ",".join("?" for _ in row) + ")", row)
        con.execute("CREATE TABLE notes (key TEXT, value TEXT)")
        con.executemany("INSERT INTO notes VALUES (?,?)",
                        [("source", "UCI Wine"), ("note", "do not plot this table")])
        con.commit(); con.close()
        (case / "task.md").write_text(
            "Use the declared wine.sqlite table. Compare the 13 chemical measurements across "
            "the three cultivar classes with box plots and jittered points; report n per class.\n",
            encoding="utf8")
        (case / "case.json").write_text(json.dumps({
            "caseId": "wine-sqlite-178",
            "data": {"wine.sqlite": {"role": "data", "table": "wine"}},
            "output_contract": ["case_id", "sources", "status", "chart", "figure_paths",
                                "caption", "verification", "missing_information", "warnings"]}),
            encoding="utf8")
        prof = out / "wine_prof"
        rc, log = run([PY, "-B", "profile_data.py", case, prof])
        assert rc == 0, log
        pj = load(prof / "profile.json")
        assert pj["n_rows"] == 178 and len(pj["columns"]) == 14, (pj["n_rows"], len(pj["columns"]))
        assert pj["source"] == "wine.sqlite" and pj["meta"]["table"] == "wine", pj["source"]
        assert pj["meta"].get("columns_auto_catalog") == "uci_wine_shape", pj["meta"].get("columns_auto_catalog")
        assert pj["discovery"]["used_table"] == "wine"
        cfg = load(prof / "panels_config.json")
        assert cfg["group"] == "class" and len(cfg["measures"]) == 13
        assert all(m["unit"] == "unitless" for m in cfg["measures"])
        assert cfg["show_box"] is True and cfg.get("table") == "wine"
        rdir = case / "out"
        rc, log = run([PY, "-B", "render_verified.py", case / "wine.sqlite",
                       prof / "panels_config.json", rdir])
        assert rc == 0, log
        s = load(rdir / "summary.json")
        assert s["n_source"] == 178 and s["n_kept_any"] == 178 and s["panels"] == 13
        assert s["chart"] == "box_jitter"
        rc, log = run([PY, "-B", "deliver.py", "--case", case / "case.json",
                       "--output-dir", rdir, "--stage", str(rdir) + "=."])
        assert rc == 0, log
        res = load(rdir / "result.json")
        assert res["case_id"] == "wine-sqlite-178" and res["chart"] == "box_jitter"
        # no case.json / task.md sibling -> auto table selection still skips notes
        lone = out / "wine_lone"
        lone.mkdir()
        shutil.copy(dbp, lone / "wine_lone.sqlite")
        prof2 = out / "wine_lone_prof"
        rc, log = run([PY, "-B", "profile_data.py", lone / "wine_lone.sqlite", prof2])
        assert rc == 0, log
        pj2 = load(prof2 / "profile.json")
        assert pj2["n_rows"] == 178 and pj2["meta"]["table"] == "wine", (pj2["n_rows"], pj2["meta"].get("table"))
        return "SQLite wine selected over csv, c0..c13 canonicalised, notes skipped, 13 panels, unitless"

    check("wine_sqlite_placeholder_flow", wine_flow)

    # ---------- 3. Concrete official-like unquoted long header + trailing comma + log10 OLS
    def concrete_flow():
        case = out / "concrete_case"
        case.mkdir()
        long_names = ["Cement (component 1)(kg in a m^3 mixture)",
                      "Blast Furnace Slag (component 2)(kg in a m^3 mixture)",
                      "Fly Ash (component 3)(kg in a m^3 mixture)",
                      "Water (component 4)(kg in a m^3 mixture)",
                      "Superplasticizer (component 5)(kg in a m^3 mixture)",
                      "Coarse Aggregate (component 6)(kg in a m^3 mixture)",
                      "Fine Aggregate (component 7)(kg in a m^3 mixture)",
                      "Age (day)", "Concrete compressive strength(MPa, megapascals)"]
        with concrete.open(encoding="utf8", newline="") as fh:
            rows = list(csv.reader(fh))
        with (case / "concrete_data.csv").open("w", encoding="utf8", newline="") as fh:
            fh.write(",".join(["Sample ID"] + long_names) + "\n")
            for i, r in enumerate(rows[1:], 1):
                fh.write(",".join([str(i)] + r) + "\n")
        (case / "task.md").write_text(
            "Plot compressive strength against curing age on a log10 x axis with an OLS trend "
            "line and 95% confidence band; keep all 1030 records and report R2.\n", encoding="utf8")
        (case / "case.json").write_text(json.dumps({
            "case_id": "uci-concrete-log-001",
            "output_contract": ["case_id", "sources", "status", "chart", "figure_paths",
                                "caption", "verification", "missing_information"]}), encoding="utf8")
        prof = out / "concrete_prof"
        rc, log = run([PY, "-B", "profile_data.py", case, prof])
        assert rc == 0, log
        pj = load(prof / "profile.json")
        assert pj["n_rows"] == 1030 and len(pj["columns"]) == 10, (pj["n_rows"], len(pj["columns"]))
        assert pj["meta"].get("header_repaired") is True, pj["meta"]
        assert pj["family"] == "concrete", pj["family"]
        names = [c["name"] for c in pj["columns"]]
        assert "Sample ID" in names, names
        assert any(n.startswith("Concrete compressive strength") for n in names), names
        cfgp = prof / "scatter_config.json"
        assert cfgp.is_file(), [p.name for p in prof.iterdir()]
        cfg = load(cfgp)
        assert cfg["x"].startswith("Age") and cfg["y"].startswith("Concrete compressive strength"), (cfg["x"], cfg["y"])
        assert cfg.get("id") == "Sample ID", cfg.get("id")
        assert cfg["xscale"] == "log" and cfg["trend"] == "ols", (cfg["xscale"], cfg["trend"])
        assert cfg["yunit"] == "MPa" and cfg["xunit"] == "day", (cfg["xunit"], cfg["yunit"])
        rdir = case / "out"
        rc, log = run([PY, "-B", "render_verified.py", case / "concrete_data.csv",
                       cfgp, rdir])
        assert rc == 0, log
        s = load(rdir / "summary.json")
        assert s["n_source"] == 1030 and s["n_kept_any"] == 1030 and s["n_plotted"] == 1030
        assert s["chart"] == "scatter" and s["trend_status"] == "ok"
        assert s["r2"] is not None and s["xscale"] == "log"
        assert s["missing_zero_tracking"]["measured_zero_values"] == 0
        assert s["missing_zero_tracking"]["empty_or_missing_values"] == 0
        rc, log = run([PY, "-B", "deliver.py", "--case", case / "case.json",
                       "--output-dir", rdir, "--stage", str(rdir) + "=."])
        assert rc == 0, log
        res = load(rdir / "result.json")
        assert res["chart"] == "scatter" and res["verification"]["status"] == "passed"
        return "1030x10 repaired unquoted header, Sample ID excluded, log10 OLS verified, R2 present"

    check("concrete_unquoted_log_flow", concrete_flow)

    # ---------- 3b. Concrete grouped-mean bar chart (14 curing ages, SD error bars)
    def concrete_bar_flow():
        case = out / "concrete_bar_case"
        case.mkdir()
        long_names = ["Cement (component 1)(kg in a m^3 mixture)",
                      "Blast Furnace Slag (component 2)(kg in a m^3 mixture)",
                      "Fly Ash (component 3)(kg in a m^3 mixture)",
                      "Water (component 4)(kg in a m^3 mixture)",
                      "Superplasticizer (component 5)(kg in a m^3 mixture)",
                      "Coarse Aggregate (component 6)(kg in a m^3 mixture)",
                      "Fine Aggregate (component 7)(kg in a m^3 mixture)",
                      "Age (day)", "Concrete compressive strength(MPa, megapascals)"]
        with concrete.open(encoding="utf8", newline="") as fh:
            rows = list(csv.reader(fh))
        with (case / "concrete_data.csv").open("w", encoding="utf8", newline="") as fh:
            fh.write(",".join(["Sample ID"] + long_names) + "\n")
            for i, r in enumerate(rows[1:], 1):
                fh.write(",".join([str(i)] + r) + "\n")
        (case / "task.md").write_text(
            "Create a grouped bar chart showing the mean (with standard deviation error bars) "
            "of concrete compressive strength by curing age. Retain all records. Report n per "
            "age group.\n", encoding="utf8")
        (case / "case.json").write_text(json.dumps({
            "case_id": "uci-concrete-bar-001",
            "output_contract": ["case_id", "sources", "status", "chart", "figure_paths",
                                "caption", "verification", "missing_information",
                                "missing_zero_tracking"]}), encoding="utf8")
        prof = out / "concrete_bar_prof"
        rc, log = run([PY, "-B", "profile_data.py", case, prof])
        assert rc == 0 and "recommended: bars" in log, log
        pj = load(prof / "recommend.json")
        assert pj["candidates"][0]["chart"] == "bars", pj["candidates"][0]
        assert len(pj["candidates"][0]["categories"]) == 14
        assert pj["candidates"][0]["error"] == "sd"
        cfgp = prof / "bars_config.json"
        cfg = load(cfgp)
        assert cfg["kind"] == "bars" and cfg["error"] == "sd"
        assert cfg["x"] == "Age (day)" and cfg["y"].startswith("Concrete compressive strength")
        assert cfg["xunit"] == "day" and cfg["yunit"] == "MPa"
        assert len(cfg["categories"]) == 14 and cfg["show_n"] is True
        rdir = case / "out"
        rc, log = run([PY, "-B", "render_verified.py", "bars", case / "concrete_data.csv", cfgp, rdir])
        assert rc == 0, log
        s = load(rdir / "summary.json")
        assert s["kind"] == "bars" and s["chart"] == "bar_mean_error"
        assert s["n_source"] == 1030 and s["n_kept_any"] == 1030 and s["n_categories"] == 14
        assert s["missing_zero_tracking"]["measured_zero_values"] == 0
        mp = load(rdir / "mapping.json")
        assert [c["n"] for c in mp["categories"]] == [2, 134, 126, 62, 425, 91, 54, 22, 52, 3, 26, 13, 6, 14]
        cap = (rdir / "caption.txt").read_text(encoding="utf8")
        assert "sample SD" in cap and "n=425" in cap and "Value accounting" in cap
        assert (rdir / "caption.md").read_text(encoding="utf8") == cap
        # Negative test: tampering a mean in mapping must be rejected by the independent verifier.
        bad = load(rdir / "mapping.json")
        bad["categories"][0]["mean"] += 1.0
        (rdir / "mapping.json").write_text(json.dumps(bad), encoding="utf8")
        rc, log = run([PY, "-B", "verify_bars.py", case / "concrete_data.csv", rdir])
        assert rc != 0 and ("mismatch" in log or "modified file" in log), log
        # Restore and re-run full verified render plus delivery against the contract.
        shutil.rmtree(rdir)
        rc, log = run([PY, "-B", "render_verified.py", "bars", case / "concrete_data.csv", cfgp, rdir])
        assert rc == 0, log
        rc, log = run([PY, "-B", "deliver.py", "--case", case / "case.json",
                       "--output-dir", rdir, "--stage", str(rdir) + "=."])
        assert rc == 0, log
        res = load(rdir / "result.json")
        assert res["chart"] == "bar_mean_error" and res["verification"]["status"] == "passed"
        assert res["missing_zero_tracking"]["measured_zero_values"] == 0
        return "14 age bars, n=2..425, SD error bars, zero baseline, tamper rejected, contract delivered"

    check("concrete_bar_grouped_mean_flow", concrete_bar_flow)

    # ---------- 4. measured zero vs empty/missing/invalid accounting
    def zero_flow():
        case = out / "zero_case"
        case.mkdir()
        rows = [["group", "x", "y"]]
        for i in range(1, 13):
            g = "A" if i <= 6 else "B"
            x = str(i)
            if i == 3:
                y = "0"
            elif i == 4:
                y = "0.0"
            elif i == 5:
                y = ""
            elif i == 6:
                y = "NA"
            elif i == 8:
                y = "not_a_number"
            else:
                y = str(round(1.5 * i + (i % 3), 2))
            rows.append([g, x, y])
        with (case / "zero.csv").open("w", encoding="utf8", newline="") as fh:
            csv.writer(fh).writerows(rows)
        (case / "task.md").write_text(
            "Scatter y against x, grouped by group, with a linear OLS trend. Keep measured zeros as "
            "valid, do not impute missing cells, and document exclusions.\n", encoding="utf8")
        (case / "case.json").write_text(json.dumps({
            "case_id": "zero-vs-missing", "output_contract": ["case_id", "status", "chart", "sources",
                                                             "missing_zero_tracking", "verification"]}),
            encoding="utf8")
        prof = out / "zero_prof"
        rc, log = run([PY, "-B", "profile_data.py", case, prof])
        assert rc == 0, log
        pj = load(prof / "profile.json")
        assert pj["n_rows"] == 12
        cfgp = prof / "scatter_config.json"
        assert cfgp.is_file(), [p.name for p in prof.iterdir()]
        cfg = load(cfgp)
        assert cfg["yunit"] == "REPLACE_ME_UNIT", cfg["yunit"]
        cfg["yunit"] = "unitless"
        cfg["xunit"] = "unitless"
        cfg["title"] = "y vs x (zeros kept)"
        cfg["dedup"] = "review"
        cfgp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf8")
        rdir = case / "out"
        rc, log = run([PY, "-B", "render_verified.py", case / "zero.csv", cfgp, rdir])
        assert rc == 0, log
        s = load(rdir / "summary.json")
        assert s["n_source"] == 12 and s["n_kept_any"] == 9, (s["n_source"], s["n_kept_any"])
        assert s["n_zero_values"] == 2, s["n_zero_values"]
        assert s["n_missing_values"] == 2, s["n_missing_values"]
        assert s["n_invalid_values"] == 1, s["n_invalid_values"]
        mzt = s["missing_zero_tracking"]
        assert mzt["measured_zero_values"] == 2 and mzt["empty_or_missing_values"] == 2
        rowsj = load(rdir / "rows.json")
        zero_rows = [r for r in rowsj if r["row"] in (3, 4)]
        assert all(r["action"] == "keep" for r in zero_rows), zero_rows
        cap = (rdir / "caption.txt").read_text(encoding="utf8")
        assert "measured zero" in cap.lower() and "2" in cap
        rc, log = run([PY, "-B", "deliver.py", "--case", case / "case.json",
                       "--output-dir", rdir, "--stage", str(rdir) + "=."])
        assert rc == 0, log
        res = load(rdir / "result.json")
        assert res["missing_zero_tracking"]["measured_zero_values"] == 2
        return "12 rows: 9 kept, 2 measured zeros valid, 2 missing + 1 invalid excluded and counted"

    check("measured_zero_vs_missing", zero_flow)

    # ---------- 5. explicit columns + semicolon/BOM + case.json hints for generic headerless
    def generic_flow():
        case = out / "generic_case"
        case.mkdir()
        (case / "unknown.data").write_text(
            "\ufeffS1;10.5\nS1;0\nS2;12.5\nS2;13.0\nS3;NA\nS3;11.0\n", encoding="utf8")
        (case / "task.md").write_text("Compare value across batch with boxplots.\n", encoding="utf8")
        (case / "case.json").write_text(json.dumps({
            "case_id": "generic-cols",
            "columns": ["batch", "value"],
            "group_key": "batch",
            "output_contract": ["case_id", "status", "sources", "caption"]}), encoding="utf8")
        prof = out / "generic_prof"
        rc, log = run([PY, "-B", "profile_data.py", case, prof])
        assert rc == 0, log
        pj = load(prof / "profile.json")
        assert [c["name"] for c in pj["columns"]] == ["batch", "value"], [c["name"] for c in pj["columns"]]
        assert pj["n_rows"] == 6 and pj["meta"]["delimiter"] == ";"
        assert pj["discovery"]["used_columns"] == ["batch", "value"]
        # explicit --columns overrides auto names on a headerless file
        one = out / "one.data"
        one.write_text("1,2,3\n4,5,6\n7,8,9\n", encoding="utf8")
        prof2 = out / "one_prof"
        rc, log = run([PY, "-B", "profile_data.py", one, prof2, "--columns", "a,b,c"])
        assert rc == 0, log
        pj2 = load(prof2 / "profile.json")
        assert [c["name"] for c in pj2["columns"]] == ["a", "b", "c"] and pj2["n_rows"] == 3
        # trailing empty column produced by line-ending commas in header and all rows
        tr = out / "trailing.csv"
        tr.write_text("g,a,b,\nX,1,2,\nX,0,3,\nY,2,4,\nY,,\n", encoding="utf8")
        prof3 = out / "trailing_prof"
        rc, log = run([PY, "-B", "profile_data.py", tr, prof3])
        assert rc == 0, log
        pj3 = load(prof3 / "profile.json")
        assert len(pj3["columns"]) == 3 and pj3["n_rows"] == 4, (len(pj3["columns"]), pj3["n_rows"])
        assert pj3["meta"].get("n_trailing_blank_cols_removed", 0) == 1
        return "case.json columns/group hints applied, BOM+semicolon parsed, CLI --columns honored, trailing comma dropped"

    check("generic_columns_hints", generic_flow)

    # ---------- 6. strict contract: empty allowed fields vs empty data fields; no placeholder scaffold
    def contract_flow():
        cdir = out / "contract_case"
        cdir.mkdir()
        (cdir / "case.json").write_text(json.dumps({
            "case_id": "strict-1",
            "output_contract": {"type": "object",
                                "required": ["case_id", "status", "caption", "sources",
                                             "missing_information", "limitations"],
                                "required_files": ["figure.png", "result.json"]}}), encoding="utf8")
        shutil.copy(out / "iris_case" / "out" / "figure.png", cdir / "figure.png")
        (cdir / "a.csv").write_text("x,y\n1,2\n", encoding="utf8")
        res = {"case_id": "strict-1", "status": "success", "caption": "c", "sources": ["a.csv"],
               "missing_information": [], "limitations": []}
        rp = cdir / "result.json"
        rp.write_text(json.dumps(res), encoding="utf8")
        rc, log = run([PY, "-B", "contract.py", cdir / "case.json", rp, "--output-dir", cdir])
        assert rc == 0 and "CONTRACT OK" in log, log
        bad = dict(res, caption="")
        rp.write_text(json.dumps(bad), encoding="utf8")
        rc, log = run([PY, "-B", "contract.py", cdir / "case.json", rp, "--output-dir", cdir])
        assert rc != 0 and "empty string" in log, log
        bad2 = dict(res, sources=[])
        rp.write_text(json.dumps(bad2), encoding="utf8")
        rc, log = run([PY, "-B", "contract.py", cdir / "case.json", rp, "--output-dir", cdir])
        assert rc != 0 and "empty list" in log, log
        # scaffold is still rejected by strict check
        rc, log = run([PY, "-B", "contract.py", cdir / "case.json", "--scaffold", cdir / "draft.json"])
        assert rc == 0
        rc, log = run([PY, "-B", "contract.py", cdir / "case.json", cdir / "draft.json", "--output-dir", cdir])
        assert rc != 0 and "empty" in log.lower(), log
        # deliver must not invent an unprovable string field
        cdir2 = out / "contract_deliver"
        cdir2.mkdir()
        (cdir2 / "case.json").write_text(json.dumps({
            "case_id": "strict-2",
            "output_contract": ["case_id", "status", "chart", "sources", "figure_paths",
                                "verification", "change_records", "rules", "missing_information",
                                "manual_review_note"]}), encoding="utf8")
        shutil.copytree(out / "iris_case" / "out", cdir2 / "out")
        rc, log = run([PY, "-B", "deliver.py", "--case", cdir2 / "case.json",
                       "--output-dir", cdir2 / "out", "--stage", str(cdir2 / "out") + "=."])
        assert rc != 0 and "manual_review_note" in log, log
        rc, log = run([PY, "-B", "deliver.py", "--case", cdir2 / "case.json",
                       "--output-dir", cdir2 / "out", "--stage", str(cdir2 / "out") + "=.",
                       "--set", "manual_review_note=checked by local bench"])
        assert rc == 0, log
        r = load(cdir2 / "out" / "result.json")
        assert r["manual_review_note"].startswith("checked")
        assert r["missing_information"] == [] and r["sources"]
        assert r["change_records"] and r["rules"]
        return "empty allowed for missing_information/limitations, rejected for caption/sources; scaffold rejected; unknown field demands real value"

    check("strict_contract_and_deliver", contract_flow)

    # ---------- 7. profile CLI guards
    def guards():
        rc, log = run([PY, "-B", "profile_data.py", out / "iris_case", out / "iris_prof"])
        assert rc != 0 and "new/empty" in log, log
        fixed = out / "fixed_case"
        fixed.mkdir()
        shutil.copy(out / "iris_case" / "bezdekIris.data", fixed / "bezdekIris.data")
        rc, log = run([PY, "-B", "profile_data.py", fixed, out / "fixed_prof"])
        assert rc == 0, log
        cfg = load(out / "fixed_prof" / "panels_config.json")
        # without task.md the Iris family still has cm units and show_box not forced on
        assert all(m["unit"] == "cm" for m in cfg["measures"])
        assert cfg["show_box"] is False
        prof = load(out / "fixed_prof" / "profile.json")
        assert prof["family"] == "iris" and prof["n_rows"] == 150
        return "non-empty out refused; task-less raw Iris still detects family/units"

    check("profile_cli_guards", guards)

    passed = sum(1 for c in checks if c["ok"])
    print(json.dumps({"total": len(checks), "passed": passed,
                      "failed": [c for c in checks if not c["ok"]], "checks": checks},
                     ensure_ascii=False, indent=2))
    raise SystemExit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    main()
