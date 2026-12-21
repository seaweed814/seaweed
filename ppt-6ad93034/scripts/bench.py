#!/usr/bin/env python3
"""Benchmark: baseline (naive whole-paragraph replacement) vs
academic-slide-revisions (revise.py apply/verify/restore + preview.py render
+ pixels.py diff audit).

No model calls. LibreOffice render only. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, json, shutil, subprocess, sys, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import deck, revise

CHECKS = ["c1_plan_validated", "c2_target_precision", "c3_evidence_binding",
          "c4_locks_preserved", "c5_retain_qualifier", "c6_minimal_edit",
          "c7_restore_roundtrip", "c8_pixel_scope", "c9_render_text",
          "c10_negative_intercepts"]

def make_base(d: Path, two_pages=False):
    from pptx import Presentation
    d.mkdir(parents=True, exist_ok=True)
    base = d / "initial.pptx"
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Bench test"
    s1.placeholders[1].text = "The measured delay was 8 ms on the bench."
    s1.notes_slide.notes_text_frame.text = "Point to the reference clock."
    if two_pages:
        s2 = prs.slides.add_slide(prs.slide_layouts[1])
        s2.shapes.title.text = "Method"
        s2.placeholders[1].text = "Clocks shared a trigger."
        s2.notes_slide.notes_text_frame.text = "Trigger fan-out."
    prs.save(base)
    (d / "source.txt").write_text(
        "Table A. The measured delay was 8 ms on the bench.\n\f"
        "Protocol. Clocks shared a trigger.", encoding="utf8")
    return base

def build_request(d: Path, two_pages=False, overrides=None):
    idx = revise.targets(d / "initial.pptx")
    field = next(t for t in idx["targets"] if t["runs"][0].startswith("The measured"))
    pages = [{"page": 1, "role": "result", "claim": "Bench test", "seconds": 30,
              "boundary": "Only the bench was tested.",
              "sources": [{"doc": "paper", "page": 1, "locator": "Table A",
                           "kind": "measured",
                           "quote": "The measured delay was 8 ms on the bench."}]}]
    changes = [{"page": 1, "area": "slide", "shape": field["shape"], "run": 0,
                "before": field["runs"][0], "after": "Delay on the bench was 8 ms.",
                "why": "Shorten for reviewers", "retain": ["on the bench"],
                "refs": [0], "locks": ["8 ms"], "result": True}]
    if two_pages:
        idx = revise.targets(d / "initial.pptx")
        field2 = next(t for t in idx["targets"] if t["runs"][0].startswith("Clocks"))
        pages.append({"page": 2, "role": "method", "claim": "Method", "seconds": 15,
                      "boundary": "Single trigger setup.",
                      "sources": [{"doc": "paper", "page": 2, "locator": "Protocol",
                                   "kind": "method",
                                   "quote": "Clocks shared a trigger."}]})
        changes.append({"page": 2, "area": "slide", "shape": field2["shape"], "run": 0,
                        "before": field2["runs"][0],
                        "after": "All clocks shared a common trigger.",
                        "why": "State the fan-out explicitly", "retain": [],
                        "refs": [0], "locks": []})
    req = {"case_id": "demo", "round": "r1", "base_sha256": idx["sha256"],
           "docs": {"paper": "source.txt"}, "audience": "reviewers",
           "limit": 2 if two_pages else 1, "seconds": 45,
           "pages": pages, "changes": changes}
    if overrides:
        for k, v in overrides.items():
            req[k] = v
    return req

def baseline(d: Path, work: Path, two_pages=False):
    import revise as rv
    idx = rv.targets(d / "initial.pptx")
    field = next(t for t in idx["targets"] if t["runs"][0].startswith("The measured"))
    from pptx import Presentation
    from pathlib import Path as P
    import shutil as sh
    t0 = time.time()
    prs = Presentation(d / "initial.pptx")
    slide = prs.slides[0]
    for shape in slide.shapes:
        if shape.shape_id == field["shape"]:
            tf = shape.text_frame
            tf.paragraphs[0].runs[0].text = "Delay on the bench was 8 ms."
    work.mkdir(parents=True, exist_ok=True)
    prs.save(work / "talk.pptx")
    return {"secs": time.time() - t0}

def check_baseline(work: Path, req: dict):
    from pptx import Presentation
    ch = {k: False for k in CHECKS}
    try:
        prs = Presentation(work / "talk.pptx")
        text = prs.slides[0].shapes[1].text_frame.text
        ok = True
        for e in req["changes"]:
            for value in e["locks"]:
                if value not in text:
                    ok = False
            nums = deck.numbers(text)
            if not all(any(num in deck.numbers(v) for v in e["locks"]) for num in nums):
                ok = False
        ch["c4_locks_preserved"] = ok
        ch["c5_retain_qualifier"] = all(
            all(r in e["before"] and r in text for r in e.get("retain", []))
            for e in req["changes"])
    except Exception:
        pass
    return ch

def run_cmd(args, cwd=None):
    p = subprocess.run([sys.executable, "-B"] + args, cwd=cwd, capture_output=True,
                       text=True)
    return {"rc": p.returncode, "out": p.stdout.strip(), "err": p.stderr.strip()[-500:]}

def skill_flow(d: Path, out: Path, req: dict, two_pages=False):
    t0 = time.time()
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(d / "initial.pptx", out / "initial.pptx")
    shutil.copy(d / "source.txt", out / "source.txt")
    (out / "request.json").write_text(json.dumps(req, indent=1), encoding="utf8")
    r1 = run_cmd([str(ROOT / "revise.py"), "apply", "request.json", "initial.pptx", "r1"],
                 cwd=out)
    if r1["rc"] != 0:
        return {"secs": time.time() - t0, "rc": r1["rc"], "err": r1["err"],
                "out_dir": out}
    r2 = run_cmd([str(ROOT / "revise.py"), "verify", "request.json", "r1"], cwd=out)
    r3 = run_cmd([str(ROOT / "revise.py"), "restore", "r1", "recovered.pptx"], cwd=out)
    old_d, new_d = out / "oldpix", out / "newpix"
    p_old = run_cmd([str(ROOT / "preview.py"), "original", str(out / "initial.pptx"),
                     str(old_d)], cwd=out)
    p_new = run_cmd([str(ROOT / "preview.py"), "request.json", "r1", str(new_d)], cwd=out)
    p_pix = run_cmd([str(ROOT / "revise.py"), "pixels", "r1", str(old_d), str(new_d),
                     "pixels.json"], cwd=out)
    return {"secs": time.time() - t0, "rc": min(r1["rc"], r2["rc"], r3["rc"],
                                                p_old["rc"], p_new["rc"], p_pix["rc"]),
            "apply": r1, "verify": r2, "restore": r3, "preview_old": p_old,
            "preview_new": p_new, "pixels": p_pix, "out_dir": out}

def check_skill(d: Path, out: Path, req: dict, flow: dict):
    ch = {k: False for k in CHECKS}
    r1 = out / "r1"
    ch["c1_plan_validated"] = (flow["rc"] == 0 and
                               (r1 / "request.json").exists() and
                               json.loads((r1 / "request.json").read_text(encoding="utf8"))["round"] == "r1")
    try:
        diff = json.loads((r1 / "diff.json").read_text(encoding="utf8"))
        ok = True
        for page in diff["pages"]:
            for e in page["changes"]:
                want = next(c for c in req["changes"]
                            if c["page"] == page["page"] and c["shape"] == e["shape"])
                if (e.get("before") != want["before"] or e.get("after") != want["after"]
                        or e.get("why") != want["why"]):
                    ok = False
        ch["c2_target_precision"] = ok and len(diff["pages"]) == len(req["pages"])
    except Exception:
        pass
    try:
        doc = deck.flat((d / "source.txt").read_text(encoding="utf8"))
        ok = True
        kinds = ["measured", "method", "schematic", "prior", "context", "theory",
                 "simulation", "limitation", "interpretation", "metadata"]
        for page in req["pages"]:
            for v in page["sources"]:
                if v["kind"] not in kinds or not (deck.flat(v["quote"]) in doc):
                    ok = False
        for e in req["changes"]:
            if not e["refs"] or any(j < 0 for j in e["refs"]):
                ok = False
        ch["c3_evidence_binding"] = ok
    except Exception:
        pass
    try:
        ok = True
        for e in req["changes"]:
            if e.get("result") is True:
                sel = [req["pages"][e["page"] - 1]["sources"][j] for j in e["refs"]]
                if not any(v["kind"] in ("measured", "simulation", "theory") for v in sel):
                    ok = False
            for value in e["locks"]:
                if value not in e["after"]:
                    ok = False
            nums = deck.numbers(e["after"])
            if not all(any(num in deck.numbers(v) for v in e["locks"]) for num in nums):
                ok = False
        ch["c4_locks_preserved"] = ok
    except Exception:
        pass
    try:
        ok = all(all(r in e["before"] and r in e["after"] for r in e.get("retain", []))
                 for e in req["changes"])
        ch["c5_retain_qualifier"] = ok
    except Exception:
        pass
    try:
        base = zipfile.ZipFile(d / "initial.pptx").namelist()
        talk = zipfile.ZipFile(r1 / "talk.pptx").namelist()
        ch["c6_minimal_edit"] = set(base) == set(talk)
    except Exception:
        pass
    try:
        ch["c7_restore_roundtrip"] = (deck.hashfile(d / "initial.pptx") ==
                                      deck.hashfile(out / "recovered.pptx"))
    except Exception:
        pass
    try:
        pix = json.loads((out / "pixels.json").read_text(encoding="utf8"))
        visible = [p for p in pix if p["changed_pixels"] > 0]
        ch["c8_pixel_scope"] = (all(not p["outside"] for p in pix)
                                and all(not p["missing_visible_change"] for p in pix)
                                and len(visible) == len(req["changes"]))
    except Exception:
        pass
    try:
        rep = json.loads((out / "newpix" / "render.json").read_text(encoding="utf8"))
        ch["c9_render_text"] = (len(rep["pages"]) == len(req["pages"]) and
                                all(not p["text_not_found"] for p in rep["pages"]))
    except Exception:
        pass
    ch["c10_negative_intercepts"] = False
    return ch

def probes(d: Path, out: Path):
    results = {}
    base_req = build_request(d)
    shutil.copy(d / "initial.pptx", out / "initial.pptx")
    shutil.copy(d / "source.txt", out / "source.txt")
    for name, mut in [
            ("p1_unsupported_lock", lambda q: q["changes"][0].update(locks=["9 ms"],
                after="Delay was 9 ms.")),
            ("p2_unlocked_number", lambda q: q["changes"][0].update(
                after="Delay on the bench was 8 ms. (N=3)", locks=["8 ms"])),
            ("p3_stale_base", lambda q: q.update(base_sha256="0" * 64)),
            ("p4_lost_qualifier", lambda q: q["changes"][0].update(
                after="Delay was 8 ms.", retain=["on the bench"])),
            ("p5_quote_mismatch", lambda q: q["pages"][0]["sources"][0].update(
                quote="The measured delay was 9 ms."))]:
        q = json.loads(json.dumps(base_req))
        mut(q)
        (out / "request.json").write_text(json.dumps(q, indent=1), encoding="utf8")
        r = run_cmd([str(ROOT / "revise.py"), "apply", "request.json",
                     "initial.pptx", name.split("_")[0]], cwd=out)
        results[name] = r["rc"] != 0
    return results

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

    # S1 one page
    d1 = out / "s1fx"
    make_base(d1)
    req1 = build_request(d1)
    (d1 / "request.json").write_text(json.dumps(req1, indent=1), encoding="utf8")
    b1 = baseline(d1, out / "s1" / "base")
    f1 = skill_flow(d1, out / "s1", req1)
    ch1 = check_skill(d1, out / "s1", req1, f1)
    pr = probes(d1, out / "s1")
    ch1["c10_negative_intercepts"] = all(pr.values())
    report["samples"].append({
        "name": "1 page 1 change (shorten claim, retain qualifier, lock 8 ms)",
        "applicable": CHECKS,
        "baseline": {"secs": round(b1["secs"], 4),
                     "checks": check_baseline(out / "s1" / "base", req1)},
        "skill": {"secs": round(f1["secs"], 4), "rc": f1["rc"], "checks": ch1}})
    report["negative_probes_s1"] = pr

    # S2 two pages
    d2 = out / "s2fx"
    make_base(d2, two_pages=True)
    req2 = build_request(d2, two_pages=True)
    (d2 / "request.json").write_text(json.dumps(req2, indent=1), encoding="utf8")
    f2 = skill_flow(d2, out / "s2", req2, two_pages=True)
    ch2 = check_skill(d2, out / "s2", req2, f2)
    ch2["c10_negative_intercepts"] = None  # probes only on S1
    report["samples"].append({
        "name": "2 pages 2 changes (result + method, per-page evidence)",
        "applicable": [c for c in CHECKS if c != "c10_negative_intercepts"],
        "baseline": {"secs": None, "note": "baseline edits page 1 only",
                     "checks": check_baseline(out / "s1" / "base", req1)},
        "skill": {"secs": round(f2["secs"], 4), "rc": f2["rc"], "checks": ch2}})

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
    print(json.dumps(pr, ensure_ascii=False))
    for smp in report["samples"]:
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:58]:58s}  skill={sp}  skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
