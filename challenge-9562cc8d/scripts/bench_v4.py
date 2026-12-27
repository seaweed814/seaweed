#!/usr/bin/env python3
"""Deterministic v4 checks: contract, inventory, prep, deliver, mean/CI and Welch.

Usage: python3 -B scripts/bench_v4.py --out _bench_v4
All data are synthetic; no model or network call is made.
"""
import argparse
import csv
import json
import math
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def run(args, cwd=None):
    p = subprocess.run([PY, "-B"] + [str(x) for x in args], cwd=cwd, capture_output=True, text=True)
    return dict(rc=p.returncode, out=(p.stdout or "").strip()[-1200:],
                err=(p.stderr or "").strip()[-1200:])


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def sha(p):
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def check(checks, name, fn):
    try:
        detail = fn()
        checks[name] = dict(ok=True, detail=detail if detail is not None else "")
    except Exception as exc:
        checks[name] = dict(ok=False, detail=type(exc).__name__ + ": " + str(exc))


def make_synthetic(out):
    out.mkdir(parents=True, exist_ok=True)
    # 1) wide data for mean/SD/CI + Welch tests (3 groups x 12)
    rows = []
    for gi, (g, base) in enumerate([("A", 10.0), ("B", 12.5), ("C", 15.0)]):
        for i in range(12):
            rows.append(dict(id=f"{g}{i + 1:02d}", group=g,
                             m1=f"{base + 0.8 * math.sin(i * 1.7) + (i % 3) * 0.1:.6f}",
                             m2=f"{abs(base * 0.5 + 0.4 * math.cos(i * 1.1)) + 0.2:.6f}"))
    with (out / "wide.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "group", "m1", "m2"])
        w.writeheader(); w.writerows(rows)
    # 2) n=1 group edge case
    rows2 = [dict(id="a1", group="A", m1="5.0")]
    for i in range(5):
        rows2.append(dict(id=f"b{i + 1}", group="B", m1=f"{8.0 + i * 0.3:.4f}"))
    with (out / "n1.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "group", "m1"])
        w.writeheader(); w.writerows(rows2)
    # 3) long Chinese table: 2 groups x 5 ids x 2 measures, dates vary by id
    recs = []
    measures = [("长度", "length_mm"), ("宽度", "width_mm")]
    for gi, g in enumerate(["甲组", "乙组"]):
        for i in range(5):
            rid = f"{'A' if gi == 0 else 'B'}-{i + 1}"
            date = f"2024-01-{1 + i:02d}"
            for j, (cm, _) in enumerate(measures):
                val = 10 + gi * 3 + j * 1.5 + i * 0.4 + (0.05 * (i % 2))
                recs.append({"样本": rid, "组别": g, "指标": cm, "数值": f"{val:.3f}", "日期": date})
    with (out / "long_zh.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=["样本", "组别", "指标", "数值", "日期"])
        w.writeheader(); w.writerows(recs)
    # 4) SQLite copy of wide.csv
    db = out / "wide.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE measurements (id TEXT, grp TEXT, m1 REAL, m2 REAL)")
    con.executemany("INSERT INTO measurements VALUES (?,?,?,?)",
                    [(r["id"], r["group"], float(r["m1"]), float(r["m2"])) for r in rows])
    con.commit(); con.close()
    # case.json with a nested contract
    case = {"case_id": "v4-synthetic", "output_contract": {
        "required": ["case_id", "status", "figure_png", "figure_pdf", "caption", "figures",
                     "files", "summary", "n_source", "comparison_p"],
        "properties": {
            "case_id": {"type": "string"}, "status": {"type": "string", "enum": ["complete", "partial", "failed"]},
            "figure_png": {"type": "string"}, "figure_pdf": {"type": "string"},
            "caption": {"type": "string"}, "figures": {"type": "array", "items": {"type": "string"}},
            "files": {"type": "array", "items": {"type": "string"}},
            "summary": {"type": "string"}, "n_source": {"type": "integer"},
            "comparison_p": {"type": "number"}}}}
    save(out / "case.json", case)
    (out / "task.md").write_text("# synthetic v4 case\nCompare groups; show mean and CI if requested.\n", encoding="utf8")
    return case


def validate_contract(report_path, ok=True, name=""):
    rep = load(report_path)
    if ok and not rep.get("passed"):
        raise AssertionError((name, rep.get("errors")))
    if not ok and rep.get("passed"):
        raise AssertionError((name, "expected failure but passed"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_bench_v4")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    data = out / "inputs"
    case = make_synthetic(data)
    checks = {}

    # ---------- inventory ----------
    inv_dir = out / "inventory"
    r = run([ROOT / "inventory.py", data, "--out", inv_dir / "inventory.json"])
    inv = load(inv_dir / "inventory.json")

    def inv_ok():
        assert r["rc"] == 0, r
        assert inv["case_id"] == "v4-synthetic"
        assert "output_contract" in inv and inv["output_contract"]["required"]
        kinds = {f["name"]: f for f in inv["files"]}
        assert kinds["wide.csv"]["kind"] == "table" and kinds["wide.csv"]["rows"] == 36
        assert kinds["wide.db"]["kind"] == "sqlite" and kinds["wide.db"]["tables"][0]["name"] == "measurements"
        assert kinds["wide.db"]["tables"][0]["n_rows"] == 36
        assert kinds["long_zh.csv"]["columns"] == 5
        assert kinds["long_zh.csv"]["header"] == ["样本", "组别", "指标", "数值", "日期"]
        assert kinds["wide.csv"]["sha256"] == sha(data / "wide.csv")
        for f in inv["files"]:
            assert f["sha256"] == sha(data / f["name"])
        assert (inv_dir / "inventory.md").exists()
        return "files/table/db/hash/contract recorded"
    check(checks, "inventory_scan", inv_ok)

    # ---------- prep + profile v4 ----------
    prep_dir = out / "prep"
    prep_dir.mkdir()
    rp = run([ROOT / "prep.py", data / "long_zh.csv", prep_dir / "prepared.csv",
              "--rename", "样本=id", "--rename", "组别=group", "--rename", "指标=measure",
              "--rename", "数值=value", "--rename", "日期=date",
              "--long", "id=id,group=group,measure=measure,value=value",
              "--long-keep", "date", "--date", "date"])
    pinfo = load(prep_dir / "prepared.json")

    def prep_ok():
        assert rp["rc"] == 0, rp
        with (prep_dir / "prepared.csv").open(encoding="utf8", newline="") as f:
            got = list(csv.DictReader(f))
        assert len(got) == 10 and list(got[0]) == ["id", "group", "date", "长度", "宽度", "date_days"]
        assert got[0]["长度"] == "10.000" and got[-1]["date_days"] == "4.0"
        assert pinfo["long"]["n_input_rows"] == 20 and pinfo["long"]["n_output_rows"] == 10
        assert pinfo["rename"]["样本"] == "id" and pinfo["long"]["keep"] == ["date"]
        assert pinfo["dates"][0]["name"] == "date_days" and pinfo["dates"][0]["max_days"] == 4.0
        assert pinfo["source_sha256"] == sha(data / "long_zh.csv")
        return "20 long rows -> 10 wide rows + date_days"
    check(checks, "prep_long_rename_date", prep_ok)

    prof = out / "profile_long"
    rpr = run([ROOT / "profile_data.py", data / "long_zh.csv", prof,
               "--task", "比较组别的长度（mm）和宽度（mm）"])
    plan = load(prof / "recommend.json")

    def profile_long_ok():
        assert rpr["rc"] == 0, rpr
        assert plan["long_format"] is not None
        assert plan["long_format"]["measure"] == "指标" and plan["long_format"]["value"] == "数值"
        assert plan["date_cols"] == ["日期"]
        assert any("long-format input" in w for w in plan["candidates"][0]["warnings"])
        assert any("datetime column" in w for w in plan["candidates"][0]["warnings"])
        return "long format + date warning + prep command drafted"
    check(checks, "profile_long_date", profile_long_ok)

    prof_iris = out / "profile_iris"
    # create normalized Iris-like small file with suffix units
    with (out / "iris_like.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f); w.writerow(["sepal_length_cm", "sepal_width_cm", "species"])
        for i in range(18):
            sp = ["setosa", "versicolor", "virginica"][i % 3]
            w.writerow([f"{4 + i * 0.1:.2f}", f"{3 + (i % 4) * 0.1:.2f}", sp])
    rpi = run([ROOT / "profile_data.py", out / "iris_like.csv", prof_iris,
               "--task", "Compare the measurements (cm) across species."])
    picfg = load(prof_iris / "panels_config.json")

    def profile_unit_ok():
        assert rpi["rc"] == 0, rpi
        assert all(m["unit"] == "cm" for m in picfg["measures"])
        assert load(prof_iris / "recommend.json")["units"]["sepal_length_cm"]["unit_source"] == "column_suffix"
        assert "REPLACE_ME_UNIT" not in json.dumps(picfg)
        return "column suffix units cm filled in draft"
    check(checks, "profile_units", profile_unit_ok)

    def profile_placeholder_guard_ok():
        guard_dir = out / "profile_guard"
        rgu = run([ROOT / "profile_data.py", data / "wide.csv", guard_dir, "--task", "compare groups"])
        assert rgu["rc"] == 0, rgu
        cfg = load(guard_dir / "panels_config.json")
        assert any("REPLACE_ME_UNIT" in m["unit"] for m in cfg["measures"])
        # rendering must refuse placeholder
        rr = run([ROOT / "panels.py", data / "wide.csv", guard_dir / "panels_config.json", out / "guard_render"])
        assert rr["rc"] != 0 and "placeholder" in rr["err"].lower()
        return "unknown units stay placeholder and render is refused"
    check(checks, "profile_placeholder_guard", profile_placeholder_guard_ok)

    # ---------- panels: mean_sd / mean_ci95 / Welch / n=1 / log ----------
    def panels_cfg(kind="mean_sd", sig="none", show_sig=False, measures=None, show_box=False):
        return dict(source="synthetic v4 wide.csv (not a platform case)", title="Synthetic v4 mean/sig check",
                    kind="panels", id="id", group="group", groups=["A", "B", "C"],
                    measures=measures or [{"name": "m1", "label": "Measure 1", "unit": "u", "min": 0},
                                         {"name": "m2", "label": "Measure 2", "unit": "u", "min": 0}],
                    missing=["", "NA", "?"], dedup="review", show_box=show_box,
                    summary=kind, sig=sig, show_sig=show_sig, sig_alpha=0.05,
                    width_mm=183, dpi=450, font="DejaVu Sans")

    p_sd = out / "panels_sd"; p_sd.mkdir()
    save(p_sd / "cfg.json", panels_cfg("mean_sd"))
    r1 = run([ROOT / "panels.py", data / "wide.csv", p_sd / "cfg.json", p_sd / "out"])
    v1 = run([ROOT / "verify_panels.py", data / "wide.csv", p_sd / "out"])
    m1 = load(p_sd / "out" / "mapping.json")

    def mean_sd_ok():
        assert r1["rc"] == 0 and v1["rc"] == 0, (r1, v1)
        cap = (p_sd / "out" / "caption.txt").read_text(encoding="utf8")
        assert "sample SD" in cap and "not standard error" in cap
        assert all(p["summary_mode"] == "mean_sd" for p in m1["panels"])
        # independent check of one group's mean and sample SD
        vals = []
        with (data / "wide.csv").open(encoding="utf8") as f:
            for row in csv.DictReader(f):
                if row["group"] == "A":
                    vals.append(float(row["m1"]))
        mean = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (len(vals) - 1))
        st = m1["panels"][0]["mean_by_group"]["A"]
        assert abs(st["mean"] - mean) < 1e-9 and abs(st["sd"] - sd) < 1e-9
        assert abs(st["lo"] - (mean - sd)) < 1e-9 and abs(st["hi"] - (mean + sd)) < 1e-9
        return "mean +/- sample SD recomputed; verifier passed"
    check(checks, "panels_mean_sd", mean_sd_ok)

    def mean_sem_ok():
        d = out / "panels_sem"; d.mkdir()
        save(d / "cfg.json", panels_cfg("mean_sem", measures=[{"name": "m1", "label": "M1", "unit": "u", "min": 0}]))
        rr = run([ROOT / "panels.py", data / "wide.csv", d / "cfg.json", d / "out"])
        vv = run([ROOT / "verify_panels.py", data / "wide.csv", d / "out"])
        assert rr["rc"] == 0 and vv["rc"] == 0, (rr, vv)
        m = load(d / "out" / "mapping.json")
        cap = (d / "out" / "caption.txt").read_text(encoding="utf8")
        assert "standard error (SE = sample SD/sqrt(n))" in cap and "not +/-1 SD" in cap
        vals = []
        with (data / "wide.csv").open(encoding="utf8") as f:
            for row in csv.DictReader(f):
                if row["group"] == "A":
                    vals.append(float(row["m1"]))
        mean = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (len(vals) - 1))
        se = sd / math.sqrt(len(vals))
        st = m["panels"][0]["mean_by_group"]["A"]
        assert st["kind"] == "mean_sem" and abs(st["se"] - se) < 1e-9
        assert abs(st["lo"] - (mean - se)) < 1e-9 and abs(st["hi"] - (mean + se)) < 1e-9
        return "mean +/- SEM independently recomputed; verifier passed"
    check(checks, "panels_mean_sem", mean_sem_ok)

    p_sig = out / "panels_sig"; p_sig.mkdir()
    cfg_sig = panels_cfg("mean_ci95", "welch", True)
    save(p_sig / "cfg.json", cfg_sig)
    r2 = run([ROOT / "panels.py", data / "wide.csv", p_sig / "cfg.json", p_sig / "out"])
    v2 = run([ROOT / "verify_panels.py", data / "wide.csv", p_sig / "out"])
    m2 = load(p_sig / "out" / "mapping.json")
    with (p_sig / "out" / "comparisons.csv").open(encoding="utf8", newline="") as f:
        crows = list(csv.DictReader(f))

    def ci_sig_ok():
        assert r2["rc"] == 0 and v2["rc"] == 0, (r2, v2)
        cap = (p_sig / "out" / "caption.txt").read_text(encoding="utf8")
        assert "95% confidence interval of the mean" in cap and "Welch t-tests" in cap and "Holm" in cap
        # 2 panels x 3 pairs = 6 rows; every panel pair count is 3
        assert len(crows) == 6 and all(len(p["comparisons"]) == 3 for p in m2["panels"])
        # Holm monotonic and significance flags consistent
        for p in m2["panels"]:
            ps = [c["p"] for c in p["comparisons"]]
            hs = [c["holm_p"] for c in p["comparisons"]]
            assert all(h >= q - 1e-15 for h, q in zip(hs, ps))
            assert all(c["significant"] == (c["holm_p"] < 0.05) for c in p["comparisons"])
            # independent Welch formula for first pair
            a, b = [], []
            with (data / "wide.csv").open(encoding="utf8") as f:
                for row in csv.DictReader(f):
                    if row["group"] == "A":
                        a.append(float(row[p["measure"]]))
                    if row["group"] == "B":
                        b.append(float(row[p["measure"]]))
            m_a, m_b = sum(a) / len(a), sum(b) / len(b)
            v_a = sum((x - m_a) ** 2 for x in a) / (len(a) - 1)
            v_b = sum((x - m_b) ** 2 for x in b) / (len(b) - 1)
            se2 = v_a / len(a) + v_b / len(b)
            df = se2 * se2 / ((v_a / len(a)) ** 2 / (len(a) - 1) + (v_b / len(b)) ** 2 / (len(b) - 1))
            t = (m_a - m_b) / math.sqrt(se2)
            c0 = p["comparisons"][0]
            assert abs(c0["t"] - t) < 1e-9 and abs(c0["df"] - df) < 1e-9
            assert abs(c0["mean_diff"] - (m_a - m_b)) < 1e-9
            assert 0 <= c0["p"] <= 1
            assert abs(c0["ci_high"] - c0["ci_low"]) > 0
        # SVG bracket and star glyph count for drawn pairs
        import xml.etree.ElementTree as ET
        svg = ET.parse(p_sig / "out" / "figure.svg").getroot()
        drawn = sum(len(p.get("drawn_significance", [])) for p in m2["panels"])
        assert drawn >= 1
        for p in m2["panels"]:
            for rec in p.get("drawn_significance", []):
                gid = f"sig-{p['letter']}-{rec['index']}"
                assert svg.find(".//*[@id='" + gid + "']/{http://www.w3.org/2000/svg}path") is not None
                tnode = svg.find(".//*[@id='sigtext-" + p['letter'] + "-" + str(rec['index']) + "']")
                assert tnode is not None
                uses = list(tnode.iter("{http://www.w3.org/2000/svg}use"))
                assert len(uses) == len(rec["stars"])
        return f"Welch/Holm 6 pairs; {drawn} brackets; formulas independently matched"
    check(checks, "panels_ci95_welch_sig", ci_sig_ok)

    def n1_ok():
        d = out / "n1"; d.mkdir()
        cfg = dict(source="synthetic n=1 edge", title="n=1 edge", kind="panels", id="id",
                   group="group", groups=["A", "B"],
                   measures=[{"name": "m1", "label": "M1", "unit": "u", "min": 0}],
                   missing=["", "NA"], dedup="review", summary="mean_ci95",
                   sig="welch", show_sig=True, sig_alpha=0.05,
                   width_mm=89, height_mm=75, dpi=450, font="DejaVu Sans")
        save(d / "cfg.json", cfg)
        rr = run([ROOT / "panels.py", data / "n1.csv", d / "cfg.json", d / "out"])
        vv = run([ROOT / "verify_panels.py", data / "n1.csv", d / "out"])
        assert rr["rc"] == 0 and vv["rc"] == 0, (rr, vv)
        m = load(d / "out" / "mapping.json")
        p = m["panels"][0]
        assert p["mean_by_group"]["A"]["lo"] is None and p["n_by_group"]["A"] == 1
        assert p["comparisons"][0]["note"] == "insufficient_n" and p["comparisons"][0]["p"] is None
        assert "n=1 have no interval" in (d / "out" / "caption.txt").read_text(encoding="utf8")
        return "single-observation group passes without fake error bar/test"
    check(checks, "panels_n1_edge", n1_ok)

    def log_sig_ok():
        d = out / "log_sig"; d.mkdir()
        cfg = panels_cfg("mean_ci95", "welch", True,
                         measures=[{"name": "m2", "label": "M2", "unit": "u", "min": 0, "scale": "log"}])
        cfg["groups"] = ["A", "B", "C"]
        save(d / "cfg.json", cfg)
        rr = run([ROOT / "panels.py", data / "wide.csv", d / "cfg.json", d / "out"])
        vv = run([ROOT / "verify_panels.py", data / "wide.csv", d / "out"])
        assert rr["rc"] == 0 and vv["rc"] == 0, (rr, vv)
        assert "[log10]" in (d / "out" / "caption.txt").read_text(encoding="utf8")
        return "log-scale panel with mean CI and Welch brackets verified"
    check(checks, "panels_log_sig", log_sig_ok)

    def tamper(path, mutate, tag, extra_run_update=True):
        outd = out / ("tamper_" + tag)
        shutil.copytree(Path(path), outd)
        before = (outd / "run.json").read_bytes()
        runj = load(outd / "run.json")
        mutate(outd)
        if extra_run_update:
            runj["files"] = {n: sha(outd / n) for n in runj["files"]}
            save(outd / "run.json", runj)
        return run([ROOT / "verify_panels.py", data / "wide.csv", outd])

    def tamper_errbar():
        def mut(d):
            p = d / "figure.svg"; s = p.read_text(encoding="utf8")
            # change the first error-bar path coordinate by a small amount
            s = s.replace('id="err-A-0"', 'id="err-A-0" data-x="1"', 1).replace('d="M ', 'd="M 999 ', 1)
            p.write_text(s, encoding="utf8")
        # safer targeted mutation: find err-A-0 path and alter a number
        def mut2(d):
            p = d / "figure.svg"; s = p.read_text(encoding="utf8")
            import re
            pat = re.compile(r'(<g id="err-A-0">\s*<path d="M )([-0-9.]+)')
            s2, n = pat.subn(lambda m: m.group(1) + str(float(m.group(2)) + 2.0), s, count=1)
            assert n == 1
            p.write_text(s2, encoding="utf8")
        r = tamper(p_sig / "out", mut2, "errbar")
        assert r["rc"] != 0
        return "modified error-bar coordinate rejected even with updated run.json hash"
    check(checks, "tamper_errbar_caught", tamper_errbar)

    def tamper_sig():
        import re
        def mut(d):
            p = d / "figure.svg"; s = p.read_text(encoding="utf8")
            pat = re.compile(r'(<g id="sig-A-0">\s*<path d="M )([-0-9.]+)')
            s2, n = pat.subn(lambda m: m.group(1) + str(float(m.group(2)) + 2.0), s, count=1)
            assert n == 1
            p.write_text(s2, encoding="utf8")
        r = tamper(p_sig / "out", mut, "sig")
        assert r["rc"] != 0
        return "modified significance bracket rejected"
    check(checks, "tamper_sig_caught", tamper_sig)

    def tamper_csv():
        d = out / "tamper_csv"
        shutil.copytree(p_sig / "out", d)
        rows = list(csv.DictReader((d / "comparisons.csv").open(encoding="utf8")))
        rows[0]["p"] = "0.5"
        with (d / "comparisons.csv").open("w", newline="", encoding="utf8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
        r = run([ROOT / "verify_panels.py", data / "wide.csv", d])
        assert r["rc"] != 0
        return "edited comparisons.csv p rejected"
    check(checks, "tamper_comparisons_csv_caught", tamper_csv)

    # ---------- contract.py ----------
    cdir = out / "contract"; cdir.mkdir()
    valid_out = cdir / "out"; valid_out.mkdir()
    for nm, body in [("figure.png", "png"), ("figure.pdf", "pdf"), ("figure.svg", "svg")]:
        (valid_out / nm).write_text(body, encoding="utf8")
    valid = {"case_id": "v4-synthetic", "status": "complete", "figure_png": "figure.png",
             "figure_pdf": "figure.pdf", "caption": "Synthetic caption", "figures": ["figure.png", "figure.pdf"],
             "files": ["figure.png", "figure.pdf"], "summary": "ok", "n_source": 36, "comparison_p": 0.01}
    save(cdir / "result_ok.json", valid)
    rco = run([ROOT / "contract.py", data / "case.json", cdir / "result_ok.json",
               "--output-dir", valid_out, "--report", cdir / "report_ok.json"])

    def contract_ok():
        assert rco["rc"] == 0, rco
        validate_contract(cdir / "report_ok.json", True, "ok")
        rep = load(cdir / "report_ok.json")
        assert len(rep["checked_fields"]) >= 9 and not rep["errors"]
        return "nested properties/types/paths and case_id accepted"
    check(checks, "contract_valid_and_report", contract_ok)

    def contract_scaffold():
        r = run([ROOT / "contract.py", data / "case.json", "--scaffold", cdir / "draft.json"])
        assert r["rc"] == 0 and (cdir / "draft.json").exists()
        draft = load(cdir / "draft.json")
        assert set(case["output_contract"]["required"]) <= set(draft)
        r2 = run([ROOT / "contract.py", data / "case.json", cdir / "draft.json",
                  "--output-dir", valid_out, "--report", cdir / "report_draft.json"])
        assert r2["rc"] != 0, "v5 strict mode must reject empty scaffold placeholders"
        rep = load(cdir / "report_draft.json")
        assert rep["errors"] and any("empty" in e or "null" in e for e in rep["errors"])
        return "scaffold contains required keys but strict validation rejects placeholders"
    check(checks, "contract_scaffold", contract_scaffold)

    def contract_missing():
        bad = dict(valid); bad.pop("figure_png")
        save(cdir / "bad_missing.json", bad)
        r = run([ROOT / "contract.py", data / "case.json", cdir / "bad_missing.json",
                 "--output-dir", valid_out, "--report", cdir / "rep_missing.json"])
        assert r["rc"] != 0
        rep = load(cdir / "rep_missing.json")
        assert any("figure_png" in e for e in rep["errors"])
        return "missing required field rejected"
    check(checks, "contract_missing_field", contract_missing)

    def contract_type():
        bad = dict(valid); bad["n_source"] = "36"
        save(cdir / "bad_type.json", bad)
        r = run([ROOT / "contract.py", data / "case.json", cdir / "bad_type.json",
                 "--output-dir", valid_out, "--report", cdir / "rep_type.json"])
        assert r["rc"] != 0
        rep = load(cdir / "rep_type.json")
        assert any("n_source" in e and "type" in e for e in rep["errors"])
        return "wrong scalar type rejected"
    check(checks, "contract_wrong_type", contract_type)

    def contract_caseid():
        bad = dict(valid); bad["case_id"] = "other-case"
        save(cdir / "bad_id.json", bad)
        r = run([ROOT / "contract.py", data / "case.json", cdir / "bad_id.json",
                 "--output-dir", valid_out, "--report", cdir / "rep_id.json"])
        assert r["rc"] != 0
        rep = load(cdir / "rep_id.json")
        assert any("case_id" in e for e in rep["errors"])
        return "case_id mismatch rejected"
    check(checks, "contract_case_id", contract_caseid)

    def contract_missing_file():
        bad = dict(valid); bad["figure_png"] = "does_not_exist.png"
        save(cdir / "bad_path.json", bad)
        r = run([ROOT / "contract.py", data / "case.json", cdir / "bad_path.json",
                 "--output-dir", valid_out, "--report", cdir / "rep_path.json"])
        assert r["rc"] != 0
        assert any("does_not_exist" in e for e in load(cdir / "rep_path.json")["errors"])
        return "referenced missing file rejected"
    check(checks, "contract_missing_file", contract_missing_file)

    def contract_nan():
        bad_text = json.dumps(valid).replace('"comparison_p": 0.01', '"comparison_p": NaN')
        (cdir / "bad_nan.json").write_text(bad_text, encoding="utf8")
        r = run([ROOT / "contract.py", data / "case.json", cdir / "bad_nan.json",
                 "--output-dir", valid_out])
        assert r["rc"] != 0
        return "NaN rejected"
    check(checks, "contract_nan", contract_nan)

    def contract_list_shape():
        c2 = cdir / "case_list.json"
        save(c2, {"case_id": "list-case", "output_contract": ["case_id", "status", "figure_png"]})
        r = run([ROOT / "contract.py", c2, cdir / "draft.json", "--output-dir", valid_out,
                 "--report", cdir / "rep_list.json"])
        # draft has case_id/status/figure_png (all required) with scaffold placeholders -> should pass after case_id check?
        # case_id in draft is v4-synthetic, case json expects list-case -> expected failure; create a matching one.
        res = {"case_id": "list-case", "status": "complete", "figure_png": "figure.png"}
        save(cdir / "result_list.json", res)
        r2 = run([ROOT / "contract.py", c2, cdir / "result_list.json", "--output-dir", valid_out,
                  "--report", cdir / "rep_list.json"])
        assert r2["rc"] == 0, r2
        assert "$.figure_png" in load(cdir / "rep_list.json")["checked_fields"]
        return "list-of-field-names contract shape supported"
    check(checks, "contract_list_shape", contract_list_shape)

    def contract_input_ref():
        c3 = data / "case_inputref.json"
        save(c3, {"case_id": "inputref", "output_contract": {
            "required": ["case_id", "status", "figure_png", "input_data"],
            "properties": {"case_id": {"type": "string"}, "status": {"type": "string"},
                           "figure_png": {"type": "string"}, "input_data": {"type": "string"}}}})
        res = {"case_id": "inputref", "status": "complete", "figure_png": "figure.png",
               "input_data": "wide.csv"}
        save(cdir / "result_inputref.json", res)
        r = run([ROOT / "contract.py", c3, cdir / "result_inputref.json",
                 "--output-dir", valid_out, "--report", cdir / "rep_inputref.json"])
        assert r["rc"] == 0, r
        rep = load(cdir / "rep_inputref.json")
        assert any("input reference" in w for w in rep["warnings"])
        return "relative input reference beside case.json tolerated as warning"
    check(checks, "contract_input_ref_tolerated", contract_input_ref)

    # ---------- deliver.py ----------
    deliv = out / "deliver_out"
    vlog = out / "verify.log"
    vlog.write_text("verified 2 panels, 36 source rows\n", encoding="utf8")
    rd = run([ROOT / "deliver.py", "--case", data / "case.json", "--output-dir", deliv,
              "--stage", str(p_sig / "out") + "=.",
              "--file", str(ROOT / "panels.py") + "=code/panels.py",
              "--set", "comparison_p=0.0123", "--status", "complete",
              "--verification", vlog, "--report", "contract_report.json"])
    deliv_res = load(deliv / "result.json") if (deliv / "result.json").exists() else {}
    deliv_manifest = load(deliv / "delivery_manifest.json") if (deliv / "delivery_manifest.json").exists() else {}

    def deliver_ok():
        assert rd["rc"] == 0, rd
        assert deliv_res["case_id"] == "v4-synthetic" and deliv_res["status"] == "complete"
        assert deliv_res["figure_png"] == "figure.png" and deliv_res["n_source"] == 36
        assert abs(deliv_res["comparison_p"] - 0.0123) < 1e-12
        assert "figure.pdf" in deliv_res["files"] and "code/panels.py" in deliv_res["files"]
        assert "figure.png" in deliv_res["figures"] and "caption" in deliv_res and "Welch" in deliv_res["caption"]
        assert "verification.log" in deliv_res["files"]
        assert (deliv / "contract_report.json").exists() and load(deliv / "contract_report.json")["passed"]
        # manifest hashes match all listed files
        assert deliv_manifest["case_id"] == "v4-synthetic"
        for rel, info in deliv_manifest["files"].items():
            assert sha(deliv / rel) == info["sha256"]
        assert deliv_manifest["files"]["result.json"]["sha256"] == sha(deliv / "result.json") if "result.json" in deliv_manifest["files"] else True
        return "result fields auto-filled from real files; contract passed; hashes match"
    check(checks, "deliver_contract_fill", deliver_ok)

    def deliver_bad_type():
        d2 = out / "deliver_bad"
        r = run([ROOT / "deliver.py", "--case", data / "case.json", "--output-dir", d2,
                 "--stage", str(p_sig / "out") + "=.", "--set", "n_source=not_an_int",
                 "--status", "complete", "--report", "contract_report.json"])
        assert r["rc"] != 0
        rep = load(d2 / "contract_report.json")
        assert any("n_source" in e for e in rep["errors"])
        return "manual wrong type is reported and exit non-zero"
    check(checks, "deliver_bad_type_exit", deliver_bad_type)

    def deliver_missing_path():
        d2 = out / "deliver_path"
        r = run([ROOT / "deliver.py", "--case", data / "case.json", "--output-dir", d2,
                 "--stage", str(p_sig / "out") + "=.", "--set", "figure_png=missing.png",
                 "--status", "complete", "--report", "contract_report.json"])
        assert r["rc"] != 0
        rep = load(d2 / "contract_report.json")
        assert any("missing.png" in e for e in rep["errors"])
        return "manual missing path is reported"
    check(checks, "deliver_missing_path_exit", deliver_missing_path)

    def deliver_existing_preserve():
        d2 = out / "deliver_preserve"
        d2.mkdir(parents=True)
        save(d2 / "result.json", {"case_id": "v4-synthetic", "status": "partial",
                                  "summary": "hand-written summary", "comparison_p": 0.99})
        r = run([ROOT / "deliver.py", "--case", data / "case.json", "--output-dir", d2,
                 "--stage", str(p_sig / "out") + "=.", "--status", "complete",
                 "--report", "contract_report.json"])
        assert r["rc"] == 0, r
        res = load(d2 / "result.json")
        assert res["summary"] == "hand-written summary" and abs(res["comparison_p"] - 0.99) < 1e-12
        assert res["status"] == "complete"
        return "non-empty existing fields preserved; missing fields scaffolded/filled"
    check(checks, "deliver_existing_preserve", deliver_existing_preserve)

    # ---------- summary ----------
    passed = sum(1 for v in checks.values() if v["ok"])
    report = dict(protocol="v4 deterministic unit/integration checks (synthetic data; no model calls)",
                  total_checks=len(checks), passed=passed, failed=len(checks) - passed,
                  checks=checks)
    save(out / "bench_v4_report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    raise SystemExit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    main()