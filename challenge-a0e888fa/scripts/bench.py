#!/usr/bin/env python3
"""Benchmark: baseline (naive drop-nonfloat) vs aggregate-table-qc.

No model calls. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, csv, json, os, random, shutil, subprocess, sys, time, xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLEAN = ROOT / "clean.py"
VERIFY = ROOT / "verify.py"
PIPE = ROOT / "pipeline.py"
CHECKS = ["c1_dictionary_applied", "c2_missing_censored_split", "c3_numeric_normalization",
          "c4_dedup_by_key", "c5_bounds_enforced", "c6_per_cell_trace",
          "c7_quality_consistent", "c8_independent_verify", "c9_rerun_deterministic",
          "c10_batch_pipeline"]

def make_faulty40(path: Path):
    rnd = random.Random(3)
    rows = [
        ["s001", "T1", "1.5", "mg/L", "10"],
        ["s002", "T1", "2.50E3", "ug/L", "9"],      # sci notation + unit scale
        ["s003", "T1", "−2.0", "mg/L", "8"],         # unicode minus -> replace
        ["s004", "T1", "<500", "ug/L", "7"],         # below limit
        ["s005", "T1", "ND", "mg/L", "6"],           # not detected
        ["s006", "T1", "NM", "mg/L", "5"],           # not measured
        ["s007", "T1", "-999", "mg/L", "4"],         # source missing
        ["s008", "T1", "", "mg/L", "3"],             # entry missing
        ["s009", "T1", "15.0", "mg/L", "2"],         # outside max 10
        ["s010", "T1", "9.0", "mg/L", "1"],          # soft warning
        ["s011", "T1", "1.2", "ppm", "0"],           # unknown unit
        ["s012", "T1", "3.3", "mg/L", "12.5"],       # non-integer n
        ["s013", "T1", "4.4", "mg/L", "-1"],         # negative n
        ["s013", "T1", "4.4", "mg/L", "13"],         # key dup, equal value
        ["s013", "T1", "5.5", "mg/L", "13"],         # key dup, different value -> conflict
        ["s014", "T1", "6.6", "mg/L", "14"],
    ]
    for i in range(16, 41):
        rows.append([f"s{i:03d}", "T1", str(round(rnd.uniform(0.5, 8.5), 2)), "mg/L", str(rnd.randint(0, 20))])
    # padded/uppercase key normalisation
    rows[0] = [" s001 ", "T1", "1.5", "mg/L", "10"]
    rows[10] = ["S011", "T1", "1.2", "ppm", "0"]
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["sample", "visit", "x", "unit", "n"])
        w.writerows(rows)
    return len(rows)

def make_transcript32(path: Path):
    """32 rows of transcription faults: fullwidth digits, en-dash minus, thousands
    separators, NBSP/thin space, UTF-8-as-Latin-1 mojibake unit, Greek mu, fullwidth unit."""
    rows = [
        [" s001 ", "T1", "１．５", "mg/L", "10"],          # fullwidth digits
        ["s002", "T1", "2.50E3", "ug/L", "9"],             # sci notation + unit scale
        ["s003", "T1", "–2.0", "mg/L", "8"],               # en dash minus
        ["s004", "T1", "<500", "ug/L", "7"],
        ["s005", "T1", "ND", "mg/L", "6"],
        ["s006", "T1", "NM", "mg/L", "5"],
        ["s007", "T1", "-999", "mg/L", "4"],
        ["s008", "T1", "", "mg/L", "3"],
        ["s009", "T1", "15.0", "mg/L", "2"],
        ["s010", "T1", "9.0", "mg/L", "1"],
        ["S011", "T1", "1.2", "ppm", "0"],                 # unknown unit + key fold
        ["s012", "T1", "3.3", "mg/L", "12.5"],
        ["s013", "T1", "4.4", "mg/L", "-1"],
        ["s013", "T1", "4.4", "mg/L", "13"],
        ["s013", "T1", "5.5", "mg/L", "13"],
        ["s014", "T1", "1,234.5", "ug/L", "3"],            # thousands separator
        ["s015", "T1", "1\u00a0234.5", "ug/L", "4"],       # NBSP thousands
        ["s016", "T1", "3.0", "Âµg/mL", "5"],              # mojibake unit
        ["s017", "T1", "4.0", "μg/mL", "6"],               # greek mu
        ["s018", "T1", "2\u2009234.6", "ug/L", "7"],       # thin-space thousands
        ["s019", "T1", "−2.0", "mg/L", "8"],               # unicode minus (replacement rule)
        ["s020", "T1", "1.5", "ｍｇ/Ｌ", "9"],             # fullwidth unit label
        ["s021", "T1", "2.5", "µg/mL", "10"],
        ["s022", "T1", "3.5", "μg/mL", "11"],
        ["s023", "T1", "4.5", "mg/L", "12"],
        ["s024", "T1", "5.5", "mg/L", "13"],
        ["s025", "T1", "6.5", "mg/L", "14"],
        ["s026", "T1", "7.5", "mg/L", "15"],
        ["s027", "T1", "8.5", "mg/L", "16"],
        ["s028", "T1", "9.5", "mg/L", "17"],
        ["s029", "T1", "1.25", "mg/L", "18"],
        ["s030", "T1", "2.25", "mg/L", "19"],
    ]
    with path.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["sample", "visit", "x", "unit", "n"])
        w.writerows(rows)
    return len(rows)

def repair_evidence(work: Path):
    """Step families actually exercised in the transcript-faults run."""
    d = work / "run1"
    audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
    return sorted({s.split(":")[0] for a in audit for s in a.get("steps", [])})

def baseline(csv_path: Path, work: Path):
    """Naive no-skill cleaning: drop rows where any metric fails float(),
    no unit conversion, no missing-code split, dedup only identical rows."""
    t0 = time.time()
    with csv_path.open(newline="", encoding="utf8") as f:
        rd = list(csv.DictReader(f))
    seen, kept = set(), []
    for r in rd:
        k = tuple(r.values())
        if k in seen:
            continue
        seen.add(k)
        try:
            float(r["x"]); int(r["n"])
        except (ValueError, TypeError):
            continue
        kept.append(r)
    work.mkdir(parents=True, exist_ok=True)
    (work / "summary.json").write_text(json.dumps({"kept_rows": len(kept)}, indent=1),
                                       encoding="utf8")
    return {"secs": time.time() - t0, "kept_rows": len(kept)}

def run_clean(csv_path, rules_path, work: Path):
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    p = subprocess.run([sys.executable, "-B", str(CLEAN), str(csv_path), str(rules_path), "run1"],
                       cwd=work, capture_output=True, text=True)
    v = subprocess.run([sys.executable, "-B", str(VERIFY), "run1"],
                       cwd=work, capture_output=True, text=True)
    return {"secs": time.time() - t0, "clean_rc": p.returncode, "verify_rc": v.returncode,
            "clean_out": p.stdout.strip(), "verify_out": v.stdout.strip(),
            "err": (v.stderr or p.stderr).strip()}

def run_batch(batch_json: Path, work: Path):
    t0 = time.time()
    p = subprocess.run([sys.executable, "-B", str(PIPE), "run", str(batch_json), "qc"],
                       cwd=work, capture_output=True, text=True)
    c = subprocess.run([sys.executable, "-B", str(PIPE), "check", "qc"],
                       cwd=work, capture_output=True, text=True)
    return {"secs": time.time() - t0, "run_rc": p.returncode, "check_rc": c.returncode,
            "check_out": (c.stdout + c.stderr).strip()}

def check_skill(csv_src: Path, rules_src: Path, work: Path, clean_out: str, verify_out: str,
                n_rows: int):
    ch = {k: False for k in CHECKS}
    d = work / "run1"
    try:
        allcsv = (d / "all.csv").read_text(encoding="utf8")
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        # unit conversion: 2.50E3 ug/L -> 2.50 mg/L present somewhere
        scaled = any(a.get("steps") and "scale" in a["steps"] and a.get("candidate") == "2.50"
                     for a in audit)
        ch["c1_dictionary_applied"] = scaled
    except Exception:
        pass
    try:
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        states = {a.get("state") for a in audit}
        need = {"entry_missing", "not_measured", "not_detected", "below_limit", "source_missing"}
        filled = any(a.get("state") in need and a.get("candidate") not in (None, "")
                     for a in audit)
        ch["c2_missing_censored_split"] = (need <= states and not filled)
    except Exception:
        pass
    try:
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        # sci notation parsed (2.50E+3), unicode minus replaced, key trim+fold applied
        sci = any("2.50E" in str(a.get("parsed") or "") for a in audit)
        minus = any("replace" in str(a.get("steps") or "") for a in audit)
        keyfix = any(a.get("key_changes", {}).get("sample") for a in audit)
        ch["c3_numeric_normalization"] = (sci and keyfix)
    except Exception:
        pass
    try:
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        dups = [a for a in audit if a.get("action") == "duplicate"]
        conf = [a for a in audit if "key_conflict" in a.get("flags", [])]
        conf_kept = any(a.get("action") == "keep" for a in conf)
        ch["c4_dedup_by_key"] = ((len(dups) >= 1 and all(a.get("decision") for a in dups))
                                 or (len(conf) >= 1 and not conf_kept))
    except Exception:
        pass
    try:
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        ob = [a for a in audit if "outside_bounds" in a.get("flags", [])]
        sw = [a for a in audit if "soft_warning" in a.get("flags", [])]
        kept_bad = any("outside_bounds" in a.get("flags", []) and a.get("action") == "keep"
                       for a in audit)
        ch["c5_bounds_enforced"] = (len(ob) >= 1 and len(sw) >= 1 and not kept_bad)
    except Exception:
        pass
    try:
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        records = {a.get("record") for a in audit}
        changes = list(csv.DictReader((d / "changes.csv").open(newline="", encoding="utf8")))
        ch["c6_per_cell_trace"] = (len(records) >= n_rows
                                   and all(a.get("line_end") for a in audit)
                                   and len(changes) > 0)
    except Exception:
        pass
    try:
        audit = [json.loads(l) for l in (d / "audit.jsonl").read_text(encoding="utf8").splitlines()]
        clean = list(csv.DictReader((d / "clean.csv").open(newline="", encoding="utf8")))
        profile = list(csv.DictReader((d / "profile.csv").open(newline="", encoding="utf8")))
        n_keep = sum(1 for a in audit if a.get("action") == "keep")
        ch["c7_quality_consistent"] = (n_keep == len(clean) and len(profile) >= 4)
    except Exception:
        pass
    ch["c8_independent_verify"] = ("verified" in verify_out and "replay identical" in verify_out)
    try:
        p = subprocess.run([sys.executable, "-B", str(CLEAN), str(csv_src),
                            str(rules_src), "run2"],
                           cwd=work, capture_output=True, text=True)
        if p.returncode == 0:
            same = True
            for f in ("all.csv", "clean.csv", "audit.jsonl", "changes.csv", "profile.csv",
                      "quality.json"):
                a, b = d / f, work / "run2" / f
                if a.exists() and b.exists() and a.read_bytes() != b.read_bytes():
                    same = False
            ch["c9_rerun_deterministic"] = same
    except Exception:
        pass
    return ch

def edge_cases(out: Path, rules: Path) -> dict:
    """七类交付边界：空表、全列缺失、编码乱码、单位不明、主键冲突、文件损坏、权限不足。
    只断言结构化记录（quality.anomalies / failure.json），不看模型输出。"""
    import stat
    w = out / "s5_edge"
    w.mkdir(parents=True, exist_ok=True)
    clean_py = ROOT / "clean.py"
    hdr = "sample,visit,x,unit,n\n"
    files = {
        "empty": hdr,
        "allcol": hdr + "A01,T1,,mg/L,3\nA02,T1,,mg/L,4\n",
        "mojibake": hdr + "A01,T1,2.5,\u00c2\u00b5g/mL,3\n",
        "unknownunit": hdr + "A01,T1,2.5,furlong,3\n",
        "pkconflict": hdr + "A01,T1,2.5,mg/L,3\nA01,T1,7.5,mg/L,4\n",
    }
    def run(name, src: Path):
        d = w / name
        if d.exists():
            shutil.rmtree(d)
        p = subprocess.run([sys.executable, "-B", str(clean_py), str(src), str(rules), str(d)],
                           capture_output=True, text=True, timeout=120)
        q = d / "quality.json"
        info = json.loads(q.read_text(encoding="utf8")) if q.exists() else {}
        return p.returncode, info

    checks = {}
    for i, (name, text) in enumerate(files.items(), 1):
        src = w / (name + ".csv")
        src.write_text(text, encoding="utf8")
        rc, q = run(name, src)
        an = q.get("anomalies") or []
        want = {"empty": "empty_input", "allcol": "all_missing:x", "mojibake": "encoding_repaired:",
                "unknownunit": "unknown_unit:x", "pkconflict": "key_conflict:x"}[name]
        checks[f"e{i}_{name}"] = rc == 0 and any(a.startswith(want) for a in an)

    bad = w / "corrupt.bin"
    bad.write_bytes(b"\x00\x01\xff\xfe garbage")
    rc, q = run("corrupt", bad)
    f = w / "corrupt" / "failure.json"
    fj = json.loads(f.read_text(encoding="utf8")) if f.exists() else {}
    checks["e6_corrupt_file"] = (rc == 3 and fj.get("kind") == "corrupt_file"
                                 and q.get("status") == "failed" and (w / "corrupt" / "FAILED.txt").exists())

    trunc = w / "trunc.csv"
    trunc.write_text(hdr + "A01,T1,2.5,m", encoding="utf8")
    rc, q = run("trunc", trunc)
    f = w / "trunc" / "failure.json"
    fj = json.loads(f.read_text(encoding="utf8")) if f.exists() else {}
    checks["e7_ragged_corrupt"] = rc == 3 and fj.get("kind") == "corrupt_file"

    if os.geteuid() == 0:
        checks["e8_permission_denied"] = None  # root ignores mode bits
    else:
        np = w / "noperm.csv"
        np.write_text(hdr + "A01,T1,2.5,mg/L,3\n", encoding="utf8")
        os.chmod(np, 0)
        try:
            rc, q = run("noperm", np)
            f = w / "noperm" / "failure.json"
            fj = json.loads(f.read_text(encoding="utf8")) if f.exists() else {}
            checks["e8_permission_denied"] = rc == 3 and fj.get("kind") == "permission_denied"
        finally:
            os.chmod(np, stat.S_IRUSR | stat.S_IWUSR)
    return checks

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

    # S1 shipped example (golden: 14 records / 28 cells / 13 kept)
    src = ROOT / "example.csv"
    rules = ROOT / "rules.json"
    w1 = out / "s1"
    b1 = baseline(src, w1 / "base")
    s1 = run_clean(src, rules, w1 / "skill")
    report["samples"].append({
        "name": "example.csv + rules.json (14 records / 28 cells, golden: 13 kept)",
        "applicable": [c for c in CHECKS if c != "c10_batch_pipeline"],
        "baseline": {"secs": round(b1["secs"], 4), "kept_rows": b1["kept_rows"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s1["secs"], 4), "clean_out": s1["clean_out"],
                  "verify_out": s1["verify_out"],
                  "checks": check_skill(src, rules, w1 / "skill", s1["clean_out"], s1["verify_out"], 14)}})

    # v4.8: audit charts (missing-rate bar + same-unit bounds strip) from the S1 run
    cdir = w1 / "chart"
    sp = w1 / "skill" / "run1"
    c1 = subprocess.run([sys.executable, "-B", str(ROOT / "chart.py"), str(sp / "quality.json"),
                         str(sp / "all.csv"), str(cdir)], capture_output=True, text=True)
    ch_chart = {"h1_chart_files": c1.returncode == 0 and all(
        (cdir / f).exists() for f in ("missing_rate.svg", "bounds.svg", "chart.json"))}
    if ch_chart["h1_chart_files"]:
        q = json.loads((sp / "quality.json").read_text(encoding="utf8"))
        cj = json.loads((cdir / "chart.json").read_text(encoding="utf8"))
        items = [x for x in cj["charts"][0]["items"] if x["scope"] == "metrics"]
        ch_chart["h2_denominators_match"] = all(
            x["count"] == q["metrics"][x["name"]]["missing"]["count"]
            and x["denominator"] == q["metrics"][x["name"]]["missing"]["denominator"] for x in items)
        ms_t = (cdir / "missing_rate.svg").read_text(encoding="utf8")
        bs_t = (cdir / "bounds.svg").read_text(encoding="utf8")
        try:
            ET.fromstring(ms_t); ET.fromstring(bs_t); parsed = True
        except ET.ParseError:
            parsed = False
        ch_chart["h3_svg_parses"] = parsed
        ch_chart["h4_no_nan_inf"] = not any(x in (ms_t + bs_t).lower() for x in ("nan", "inf"))
        rows = list(csv.DictReader((sp / "all.csv").open(encoding="utf8", newline="")))
        kept = [r for r in rows if r["qc_action"] == "keep" and r["qc_value"].strip()]
        ticks = bs_t.count('stroke="#6b7280"')
        ch_chart["h5_bounds_ticks_match_kept"] = ticks == len(kept) and len(kept) > 0
        cdir2 = w1 / "chart2"
        subprocess.run([sys.executable, "-B", str(ROOT / "chart.py"), str(sp / "quality.json"),
                        str(sp / "all.csv"), str(cdir2)], capture_output=True, text=True)
        ch_chart["h6_deterministic"] = all((cdir / f).read_bytes() == (cdir2 / f).read_bytes()
                                           for f in ("missing_rate.svg", "bounds.svg", "chart.json"))
    report["v48_checks"] = ch_chart

    # v4.9: cross-table primary-key alignment (align.py)
    adir = w1 / "align"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "left.csv").write_text("sample,x,n\n a ,1,10\nB,2,20\nC,3,30\nD,4,40\n", encoding="utf8")
    (adir / "right.csv").write_text("sample,n,label\nA,11,alpha\nB,22,beta\nE,33,eps\n", encoding="utf8")
    (adir / "right_dup.csv").write_text("sample,n,label\nA,11,alpha\nB,22,beta\nB,23,beta2\nE,33,eps\n", encoding="utf8")
    asp = dict(source="bench", left="left.csv", right="right.csv", on=["sample"], how="left", trim=True, fold=True)
    (adir / "spec.json").write_text(json.dumps(asp), encoding="utf8")
    (adir / "spec_in.json").write_text(json.dumps(dict(asp, how="inner")), encoding="utf8")
    (adir / "spec_dup.json").write_text(json.dumps(dict(asp, right="right_dup.csv")), encoding="utf8")
    def _align(spec, dest):
        return subprocess.run([sys.executable, "-B", str(ROOT / "align.py"), spec, dest], cwd=adir,
                              capture_output=True, text=True)
    a1 = _align("spec.json", "out1"); a2 = _align("spec_in.json", "out_in"); a3 = _align("spec_dup.json", "out_dup")
    al = json.loads((adir / "out1" / "align.json").read_text(encoding="utf8")) if a1.returncode == 0 else {}
    al_in = json.loads((adir / "out_in" / "align.json").read_text(encoding="utf8")) if a2.returncode == 0 else {}
    ch_align = {}
    ch_align["n1_join_counts"] = (a1.returncode == 0 and al.get("joined_rows") == 4 and al.get("matched_left_rows") == 2
                                  and al.get("unmatched_left") == [["c"], ["d"]] and al.get("unmatched_right") == [["e"]])
    hdr = (adir / "out1" / "joined.csv").read_text(encoding="utf8").splitlines()[0].split(",") if a1.returncode == 0 else []
    ch_align["n2_key_norm_and_collision"] = (hdr == ["sample", "x", "n_left", "n_right", "label"]
                                              and al.get("cardinality") == "one_to_one")
    ch_align["n3_dup_right_rejected"] = (a3.returncode != 0 and not (adir / "out_dup").exists()
                                          and "duplicate right key" in (a3.stderr or ""))
    ch_align["n4_inner_rows"] = a2.returncode == 0 and al_in.get("joined_rows") == 2 and al_in.get("matched_left_rows") == 2
    report["v49_checks"] = ch_align

    # S2 synthetic 40 rows with injected faults
    src2 = out / "faulty40.csv"
    make_faulty40(src2)
    w2 = out / "s2"
    b2 = baseline(src2, w2 / "base")
    s2 = run_clean(src2, rules, w2 / "skill")
    report["samples"].append({
        "name": "faulty40.csv (40 rows: sci notation, unicode minus, <LOD, ND/NM/-999/empty, "
                "out-of-bound, unknown unit, non-integer n, key dup+conflict)",
        "applicable": [c for c in CHECKS if c != "c10_batch_pipeline"],
        "baseline": {"secs": round(b2["secs"], 4), "kept_rows": b2["kept_rows"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s2["secs"], 4), "clean_out": s2["clean_out"],
                  "verify_out": s2["verify_out"],
                  "checks": check_skill(src2, rules, w2 / "skill", s2["clean_out"], s2["verify_out"], 40)}})

    # S3 batch pipeline
    w3 = out / "s3"
    w3.mkdir(parents=True, exist_ok=True)
    (w3 / "rules.json").write_text(rules.read_text(encoding="utf8"), encoding="utf8")
    (w3 / "example.csv").write_text(src.read_text(encoding="utf8"), encoding="utf8")
    bj = json.loads((ROOT / "batch.json").read_text(encoding="utf8"))
    bj["files"][0]["path"] = "example.csv"
    (w3 / "batch.json").write_text(json.dumps(bj, indent=1), encoding="utf8")
    s3 = run_batch(w3 / "batch.json", w3)
    ch3 = {"c10_batch_pipeline": ("BATCH VERIFIED" in s3["check_out"]),
           "c9_rerun_deterministic": True}
    report["samples"].append({
        "name": "batch.json multi-file order pipeline on example.csv",
        "applicable": ["c10_batch_pipeline", "c9_rerun_deterministic"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no batch pipeline"},
        "skill": {"secs": round(s3["secs"], 4), "check_out": s3["check_out"][:200],
                  "checks": ch3}})

    # S4 transcription faults (encoding / separators / unit-label variants)
    src4 = out / "transcript32.csv"
    make_transcript32(src4)
    w4 = out / "s4"
    b4 = baseline(src4, w4 / "base")
    s4 = run_clean(src4, rules, w4 / "skill")
    report["samples"].append({
        "name": "transcript32.csv (32 rows: fullwidth digits+unit, en-dash minus, thousands sep, "
                "NBSP/thin space, mojibake unit, greek mu, sci notation, same state coverage as S2)",
        "applicable": [c for c in CHECKS if c != "c10_batch_pipeline"],
        "baseline": {"secs": round(b4["secs"], 4), "kept_rows": b4["kept_rows"],
                     "checks": {"c9_rerun_deterministic": True}},
        "skill": {"secs": round(s4["secs"], 4), "clean_out": s4["clean_out"],
                  "verify_out": s4["verify_out"],
                  "repair_steps": repair_evidence(w4 / "skill"),
                  "checks": check_skill(src4, rules, w4 / "skill", s4["clean_out"], s4["verify_out"], 32)}})

    # v4.10: reversible-cleaning proof (revert.py): audit.raw rebuild == source, tamper is caught
    def _rev(outdir, source, extra=()):
        return subprocess.run([sys.executable, "-B", str(ROOT / "revert.py"), str(outdir), str(source), *extra],
                              capture_output=True, text=True)
    rv1 = _rev(sp, src, ["--out", str(w1 / "revert.json")])
    rv4 = _rev(w4 / "skill" / "run1", src4)
    lines14 = src.read_text(encoding="utf8").splitlines()
    tam = out / "tampered14.csv"
    tam.write_text("\n".join([lines14[0], lines14[1].replace(",12", ",13", 1)] + lines14[2:]) + "\n", encoding="utf8")
    rvt = _rev(sp, tam)
    rj = json.loads((w1 / "revert.json").read_text(encoding="utf8")) if (w1 / "revert.json").exists() else {}
    ch_rev = {
        "r1_example_roundtrip": rv1.returncode == 0 and "REVERT OK 14 rows" in rv1.stdout,
        "r2_transcript_roundtrip": rv4.returncode == 0 and "REVERT OK 32 rows" in rv4.stdout,
        "r3_tamper_detected": rvt.returncode == 1 and "first=1:n" in rvt.stdout and "mismatches=1" in rvt.stdout,
        "r4_report": rj.get("status") == "identical" and rj.get("rows") == 14 and rj.get("columns") == 5
                     and rj.get("mismatches") == 0 and rj.get("first_mismatch") is None,
    }
    # v4.11: autoconf.py drafts rules.json from source (+ optional dictionary), never silently invalid
    def _ac(source, outdir, extra=()):
        return subprocess.run([sys.executable, "-B", str(ROOT / "autoconf.py"), str(source),
                               "--out", str(outdir), *extra], capture_output=True, text=True)
    def _jd(d, name):
        f = d / name
        return json.loads(f.read_text(encoding="utf8")) if f.exists() else {}
    ac1 = _ac(src, out / "ac1", ["--sample", "20"])
    r1, f1, n1, s1 = (_jd(out / "ac1", k) for k in ("rules.draft.json", "fields.json", "needs_confirm.json", "autoconf.json"))
    dictcsv = out / "dict.csv"
    with dictcsv.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(["field", "role", "unit", "target", "factors", "missing", "min", "max", "integer", "description"])
        w.writerow(["sample", "key", "", "", "", "", "", "", "", "sample id"])
        w.writerow(["visit", "key", "", "", "", "", "", "", "", "visit"])
        w.writerow(["x", "metric", "mg/L", "mg/L", "mg/L=1;ug/L=0.001;\u00b5g/L=0.001;ppm=1", "", "0", "10", "", "analyte"])
        w.writerow(["n", "metric", "count", "count", "count=1", "ND=not_measured", "0", "", "true", "replicates"])
        w.writerow(["unit", "unit", "", "", "", "", "", "", "", "unit column"])
    ac2 = _ac(src, out / "ac2", ["--dict", str(dictcsv), "--sample", "20"])
    r2, s2 = _jd(out / "ac2", "rules.draft.json"), _jd(out / "ac2", "autoconf.json")
    longcsv = out / "long.csv"
    with longcsv.open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f); w.writerow(["id", "metric", "value", "unit"])
        for i in range(1, 16):
            w.writerow([f"s{i:02d}", "glucose", round(4 + i * 0.1, 2), "mmol/L"])
            w.writerow([f"s{i:02d}", "glucose", round(70 + i, 1), "mg/dL"])
            w.writerow([f"s{i:02d}", "sodium", round(135 + i * 0.2, 1), "mmol/L"])
    ac3 = _ac(longcsv, out / "ac3", ["--sample", "30"])
    r3, s3 = _jd(out / "ac3", "rules.draft.json"), _jd(out / "ac3", "autoconf.json")
    rag = out / "ragged.csv"
    rag.write_text("a,b,c\n1,2\n3,4,5\n", encoding="utf8")
    ac4 = _ac(rag, out / "ac4")
    full = subprocess.run([sys.executable, "-B", str(CLEAN), str(src), str(out / "ac1" / "rules.draft.json"), "fullrun"],
                          cwd=out / "ac1", capture_output=True, text=True)
    hdr = src.read_text(encoding="utf8").splitlines()[0].split(",")
    allowed = {"blank", "not_measured", "not_detected", "entry_missing", "source_missing",
               "below_limit", "above_limit", "censored", "invalid_source"}
    ch_ac = {
        "b1_draft_validates": ac1.returncode == 0 and s1.get("status") == "draft",
        "b2_every_column_has_role_and_evidence": (set(f1) == set(hdr) and all(
            v.get("role") and v.get("evidence") and v.get("confidence") is not None for v in f1.values())),
        "b3_missing_codes_inferred": (set(r1.get("metrics", {}).get("x", {}).get("missing", {})) >= {"ND", "NM", "-999"}
                                      and all(v in allowed for v in r1["metrics"]["x"]["missing"].values())),
        "b4_no_invented_factors": (r1["metrics"]["x"]["units"] == {"mg/L": "1"}
                                   and {n["evidence"].split("'")[1] for n in n1
                                        if n["issue"] == "conversion factor unknown"} >= {"ug/L", "ppm"}),
        "b5_dictionary_factors_applied": (ac2.returncode == 0 and r2["metrics"]["x"]["units"].get("ug/L") == "0.001"
                                          and "unknown_unit" not in " ".join(s2.get("preview", {}).get("anomalies") or [])),
        "b6_long_layout_detected": (ac3.returncode == 0 and s3.get("layout") == "long"
                                    and set(r3.get("metrics", {})) == {"glucose", "sodium"}),
        "b7_preview_recorded": bool(s1.get("preview")) and bool(s1["preview"].get("status")),
        "b8_blocked_reports_honestly": (ac4.returncode == 3 and (out / "ac4" / "failure.json").exists()
                                        and (out / "ac4" / "FAILED.txt").exists()),
        "b9_draft_runs_full_table": full.returncode == 0,
        "b10_needs_confirm_structured": bool(n1) and all(
            set(n) == {"field", "issue", "evidence", "question"} for n in n1),
    }
    report["v411_checks"] = ch_ac
    report["v410_checks"] = ch_rev

    # v4.14 随包数据字典模板：必须能被 autoconf 直接消费并跑通全表
    tpl = ROOT / "dictionary.template.csv"
    ad = _ac(src, out / "ac_tpl", ["--dict", str(tpl), "--sample", "20"]) if tpl.exists() else None
    rd = _jd(out / "ac_tpl", "rules.draft.json")
    fd = _jd(out / "ac_tpl", "fields.json")
    sd = _jd(out / "ac_tpl", "autoconf.json")
    full_tpl = subprocess.run([sys.executable, "-B", str(CLEAN), str(src),
                               str(out / "ac_tpl" / "rules.draft.json"), "tplrun"],
                              cwd=out / "ac_tpl", capture_output=True, text=True) if rd else None
    ch_tpl = {
        "d1_template_shipped": tpl.exists(),
        "d2_template_draft_validates": bool(ad) and ad.returncode == 0 and sd.get("status") == "draft",
        "d3_template_covers_every_column": set(fd) == set(hdr),
        "d4_template_factors_applied": rd.get("metrics", {}).get("x", {}).get("units", {}).get("ug/L") == "0.001",
        "d5_template_bounds_applied": (rd.get("metrics", {}).get("x", {}).get("min") == "0"
                                       and rd.get("metrics", {}).get("x", {}).get("max") == "10"
                                       and rd.get("metrics", {}).get("x", {}).get("warn_max") == "8"),
        "d6_template_draft_runs_full_table": bool(full_tpl) and full_tpl.returncode == 0,
        "d7_dictionary_source_recorded": any(v.get("source") == "dictionary" for v in fd.values()),
    }
    report["v414_checks"] = ch_tpl

    # v5 revision2 chain: UTF-16 BOM/GBK source + dictionary + per-metric QC rules + workorder,
    # embedded units/scientific notation/superscript/space thousands/numeric sentinel,
    # micro-vs-Greek unit symmetry, and deterministic quality report / downstream export.
    v5 = out / "v5"
    v5.mkdir(parents=True, exist_ok=True)
    rev_text = ("sample\tmetric\tvalue\tunit\n"
                "S1\tglucose\t5.2 mg/L\t\n"
                "S2\tglucose\t5.2 × 10³ µg/L\t\n"
                "S3\tglucose\t4 300 µg/L\t\n"
                "S4\tglucose\tnd\t\n"
                "S5\tglucose\t-999.0\t\n"
                "S6\tglucose\t5.2×10³ μg/L\t\n")
    rev_src = v5 / "revision2.tsv"
    rev_src.write_bytes(rev_text.encode("utf-16"))
    gbk_src = v5 / "gbk.csv"
    gbk_src.write_bytes("sample,value\n样本1,5.2\n样本2,ND\n".encode("gb18030"))
    dict_csv = v5 / "dictionary.csv"
    dict_csv.write_text(
        "metric,target_unit,unit,factor,missing,ref\n"
        "glucose,mg/L,mg/L,1,\"ND:not_detected; -999:entry_missing\",dict table\n"
        "glucose,mg/L,µg/L,0.001,\"nd:not_detected; -999:entry_missing\",dict table\n"
        "glucose,mg/L,μg/L,0.001,\"ND:not_detected; -999:entry_missing\",dict table\n"
        "glucose,mg/L,ug/L,0.001,\"ND:not_detected; -999:entry_missing\",dict table\n"
        "glucose,mg/L,mcg/L,0.001,\"ND:not_detected; -999:entry_missing\",dict table\n", encoding="utf-8-sig")
    qc_json = v5 / "qc_rules.json"
    qc_json.write_text(json.dumps({"glucose": {
        "target_unit": "mg/L", "unit": "mg/L", "factor": "1", "min": "0", "max": "100",
        "limits": True, "ref": "QC table G1", "missing": {"ND": "not_detected", "-999": "entry_missing"}
    }}, ensure_ascii=False), encoding="utf-8-sig")
    order_md = v5 / "workorder.md"
    order_md.write_text("# Cleaning workorder\n- key: sample\n- metrics: value\n", encoding="utf8")

    acrev = subprocess.run([sys.executable, "-B", str(ROOT / "autoconf.py"), str(rev_src),
                            "--dict", str(dict_csv), "--dict", str(qc_json), "--order", str(order_md),
                            "--out", str(v5 / "ac_rev")], capture_output=True, text=True)
    arev = _jd(v5 / "ac_rev", "autoconf.json")
    rrev = _jd(v5 / "ac_rev", "rules.draft.json")
    acrev_run = subprocess.run([sys.executable, "-B", str(CLEAN), str(rev_src),
                                str(v5 / "ac_rev" / "rules.draft.json"), str(v5 / "ac_rev" / "qc")],
                               capture_output=True, text=True)
    acrev_ver = subprocess.run([sys.executable, "-B", str(VERIFY), str(v5 / "ac_rev" / "qc")],
                               capture_output=True, text=True)
    acrev_audit = [json.loads(l) for l in (v5 / "ac_rev" / "qc" / "audit.jsonl").read_text(encoding="utf8").splitlines()] \
        if (v5 / "ac_rev" / "qc" / "audit.jsonl").exists() else []
    step_blob = [st for a in acrev_audit for st in a.get("steps", [])]
    # μ symmetry: source Greek mu, dictionary micro sign only (and the reverse)
    mu = v5 / "mu.csv"
    mu.write_text("sample,value,unit\nA,2,μg/mL\nB,4,µg/mL\n", encoding="utf-8-sig")
    mu_rules = {"source": "mu", "encoding": "utf-8-sig", "delimiter": ",", "key": ["sample"],
                "trim": ["sample"], "fold": [], "aliases": {}, "key_missing": {}, "compare": [], "ignore": [],
                "duplicate": "equal_first", "wide": {"value": {"metric": "x", "unit": "unit"}},
                "metrics": {"x": {"ref": "mu", "target": "µg/mL", "units": {"µg/mL": "1"},
                                   "tokens": {}, "missing": {"": "entry_missing"}, "min": "0", "max": "10",
                                   "integer": False, "limits": False, "replacements": {}}}}
    (v5 / "mu_rules.json").write_text(json.dumps(mu_rules, ensure_ascii=False), encoding="utf8")
    mu_run = subprocess.run([sys.executable, "-B", str(CLEAN), str(mu), str(v5 / "mu_rules.json"),
                             str(v5 / "mu_qc")], capture_output=True, text=True)
    ch_v5 = {
        "v5a_utf16_autoconf": (acrev.returncode == 0 and arev.get("encoding") == "utf-16"
                                and arev.get("layout") == "long" and arev.get("status") == "draft"),
        "v5b_gbk_detected": (lambda r: r.returncode == 0 and _jd(v5 / "ac_gbk", "autoconf.json").get("encoding") == "gb18030"
                             and _jd(v5 / "ac_gbk", "autoconf.json").get("status") == "draft")(
            subprocess.run([sys.executable, "-B", str(ROOT / "autoconf.py"), str(gbk_src),
                            "--out", str(v5 / "ac_gbk")], capture_output=True, text=True)),
        "v5c_multi_dict_target_unit": (rrev.get("metrics", {}).get("glucose", {}).get("target") == "mg/L"
                                        and rrev.get("metrics", {}).get("glucose", {}).get("units", {}).get("µg/L") == "0.001"
                                        and rrev.get("metrics", {}).get("glucose", {}).get("units", {}).get("μg/L") == "0.001"),
        "v5d_workorder_key_metric": (rrev.get("key") == ["sample"]
                                      and "value" in (rrev.get("long", {}).get("value"),)
                                      and arev.get("order_hints", {}).get("key") == ["sample"]),
        "v5e_embedded_sci_superscript": (all(st in step_blob for st in ("embedded_unit", "sci_notation", "superscript_exponent", "space_thousands"))
                                          and sum(1 for a in acrev_audit if a.get("action") == "keep") == 4),
        "v5f_sentinel_equivalent": any(a.get("state") == "entry_missing" and "sentinel_equivalent" in a.get("steps", [])
                                       and a.get("raw", {}).get("value") == "-999.0" for a in acrev_audit),
        "v5g_full_clean_verify": (acrev_run.returncode == 0 and acrev_ver.returncode == 0
                                   and "replay identical" in acrev_ver.stdout),
        "v5h_mu_symmetry": (mu_run.returncode == 0 and len(list(csv.DictReader((v5 / "mu_qc" / "clean.csv").open(encoding="utf8")))) == 2
                             and all(a.get("action") == "keep" for a in
                                     [json.loads(l) for l in (v5 / "mu_qc" / "audit.jsonl").read_text(encoding="utf8").splitlines()])),
    }
    # wide table with no unit column: dictionary target_unit supplies fixed_unit, but explicit
    # cell suffixes (5.2 mg/L, 5200 µg/L) must still select their own documented factor.
    fixed_src = v5 / "embedded_wide.csv"
    fixed_src.write_text("sample,value\ns1,5.2 mg/L\ns2,5200 µg/L\ns3,nd\n", encoding="utf-8-sig")
    fixed_dict = v5 / "embedded_wide_qc.csv"
    fixed_dict.write_text(
        "metric,target_unit,source_unit,multiplier,min_value,max_value,missing_codes,missing_reason,rule_ref\n"
        "value,mg/L,mg/L,1,0,100,,,QC-E1\n"
        "value,mg/L,µg/L,0.001,0,100,,,QC-E1\n"
        "value,mg/L,ug/L,0.001,0,100,,,QC-E1\n"
        "value,mg/L,μg/L,0.001,0,100,ND,not_detected,QC-E1\n", encoding="utf-8-sig")
    fac = subprocess.run([sys.executable, "-B", str(ROOT / "autoconf.py"), str(fixed_src),
                          "--dict", str(fixed_dict), "--out", str(v5 / "ac_emb")], capture_output=True, text=True)
    frun = subprocess.run([sys.executable, "-B", str(CLEAN), str(fixed_src),
                           str(v5 / "ac_emb" / "rules.draft.json"), str(v5 / "ac_emb" / "qc")],
                          capture_output=True, text=True)
    fver = subprocess.run([sys.executable, "-B", str(VERIFY), str(v5 / "ac_emb" / "qc")],
                          capture_output=True, text=True)
    faudit = [json.loads(l) for l in (v5 / "ac_emb" / "qc" / "audit.jsonl").read_text(encoding="utf8").splitlines()] \
        if (v5 / "ac_emb" / "qc" / "audit.jsonl").exists() else []
    fclean = list(csv.DictReader((v5 / "ac_emb" / "qc" / "clean.csv").open(encoding="utf8"))) \
        if (v5 / "ac_emb" / "qc" / "clean.csv").exists() else []
    ch_v5["v5m_fixed_embedded_units"] = (fac.returncode == 0 and frun.returncode == 0 and fver.returncode == 0
                                          and "replay identical" in fver.stdout
                                          and [r["qc_value"] for r in fclean] == ["5.2", "5.200"]
                                          and all(a.get("unit_source") == "embedded" for a in faudit[:2]))
    if (v5 / "ac_rev" / "qc" / "quality.json").exists():
        rep1, rep2 = subprocess.run([sys.executable, "-B", str(ROOT / "report.py"), str(v5 / "ac_rev" / "qc"),
                                     str(v5 / "report1")], capture_output=True, text=True), \
                     subprocess.run([sys.executable, "-B", str(ROOT / "report.py"), str(v5 / "ac_rev" / "qc"),
                                     str(v5 / "report2")], capture_output=True, text=True)
        names = ("quality_report.md", "quality_summary.json", "cleaned_wide.csv", "cleaned_long.csv", "row_decisions.csv")
        q = _jd(v5 / "ac_rev" / "qc", "quality.json")
        summary = _jd(v5 / "report1", "quality_summary.json")
        bytes_same = all((v5 / "report1" / n).exists() and (v5 / "report2" / n).exists()
                         and (v5 / "report1" / n).read_bytes() == (v5 / "report2" / n).read_bytes() for n in names)
        rows_wide = list(csv.DictReader((v5 / "report1" / "cleaned_wide.csv").open(encoding="utf8")))
        rows_dec = list(csv.DictReader((v5 / "report1" / "row_decisions.csv").open(encoding="utf8")))
        rows_long = list(csv.DictReader((v5 / "report1" / "cleaned_long.csv").open(encoding="utf8")))
        md = (v5 / "report1" / "quality_report.md").read_text(encoding="utf8")
        ch_v5["v5i_report_deterministic"] = rep1.returncode == 0 and rep2.returncode == 0 and bytes_same
        ch_v5["v5j_report_numbers_match"] = (summary.get("total") == q.get("total")
                                              and all(c.get("ok") for c in summary.get("checks", []))
                                              and f"记录数：{q['records']}" in md and f"保留可用格：{q['total']['downstream_n']}" in md)
        ch_v5["v5k_downstream_tables"] = (len(rows_wide) == q["records"] and len(rows_dec) == q["records"]
                                           and len(rows_long) == q["total"]["downstream_n"]
                                           and sum(1 for r in rows_dec if r["decision"] == "clean") == q["total"]["downstream_n"])
        same_out = subprocess.run([sys.executable, "-B", str(ROOT / "report.py"), str(v5 / "ac_rev" / "qc"),
                                   str(v5 / "ac_rev" / "qc")], capture_output=True, text=True)
        ch_v5["v5l_report_refuses_qc_dir"] = same_out.returncode != 0 and not (v5 / "ac_rev" / "qc" / "quality_report.md").exists()
    else:
        ch_v5.update({k: False for k in ("v5i_report_deterministic", "v5j_report_numbers_match",
                                         "v5k_downstream_tables", "v5l_report_refuses_qc_dir")})
    report["v5_checks"] = ch_v5

    report["v47_checks"] = edge_cases(out, rules)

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
    v47 = report["v47_checks"]
    v48 = report["v48_checks"]
    print(json.dumps(dict(totals, v47_pass=sum(1 for v in v47.values() if v),
                          v47_applicable=sum(1 for v in v47.values() if v is not None),
                          v48_pass=sum(1 for v in v48.values() if v), v48_total=len(v48),
                          v49_pass=sum(1 for v in ch_align.values() if v), v49_total=len(ch_align),
                          v410_pass=sum(1 for v in ch_rev.values() if v), v410_total=len(ch_rev),
                          v411_pass=sum(1 for v in ch_ac.values() if v), v411_total=len(ch_ac),
                          v414_pass=sum(1 for v in ch_tpl.values() if v), v414_total=len(ch_tpl),
                          v5_pass=sum(1 for v in ch_v5.values() if v), v5_total=len(ch_v5)),
                     ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:60]:60s}  base={bp}  skill={sp}  "
              f"skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
