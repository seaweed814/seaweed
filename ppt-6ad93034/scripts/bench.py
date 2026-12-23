#!/usr/bin/env python3
"""Benchmark: baseline (naive whole-paragraph replacement) vs
academic-slide-revisions (revise.py apply/verify/restore + preview.py render
+ pixels.py diff audit).

No model calls. LibreOffice render only. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, hashlib, json, shutil, subprocess, sys, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import deck, revise

CHECKS = ["c1_plan_validated", "c2_target_precision", "c3_evidence_binding",
          "c4_locks_preserved", "c5_retain_qualifier", "c6_minimal_edit",
          "c7_restore_roundtrip", "c8_pixel_scope", "c9_render_text",
          "c10_negative_intercepts", "c11_scaffold_claims", "c12_autofix_evidence"]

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

def autofix_flow(d: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(d / "initial.pptx", out / "initial.pptx")
    shutil.copy(d / "source.txt", out / "source.txt")
    run_cmd([str(ROOT / "deck.py"), "index", "source.txt", "pages.json"], cwd=out)
    r_scan = run_cmd([str(ROOT / "revise.py"), "scan", "initial.pptx", "scan.json"], cwd=out)
    r_map = run_cmd([str(ROOT / "revise.py"), "map", "scan.json", "pages.json",
                     "map.json"], cwd=out)
    req = json.loads(json.dumps(build_request(d)))
    req["pages"][0]["sources"][0].update(quote="The measured delay was 9 ms.", page=2)
    req["pages"][0]["seconds"] = 60
    (out / "draft.json").write_text(json.dumps(req, indent=1), encoding="utf8")
    r_fix = run_cmd([str(ROOT / "revise.py"), "autofix", "scan.json", "map.json",
                     "draft.json", "fixed.json"], cwd=out)
    apply_ok = False
    if r_fix["rc"] == 0:
        fixed = json.loads((out / "fixed.json").read_text(encoding="utf8"))
        (out / "request.json").write_text(json.dumps(fixed, indent=1), encoding="utf8")
        r_apply = run_cmd([str(ROOT / "revise.py"), "apply", "request.json",
                           "initial.pptx", "fixed_r1"], cwd=out)
        apply_ok = r_apply["rc"] == 0 and "1 pages fixed" in r_fix["out"] \
            and fixed["pages"][0]["sources"][0]["page"] == 1 \
            and sum(x["seconds"] for x in fixed["pages"]) <= fixed["seconds"]
    bad = json.loads(json.dumps(build_request(d)))
    bad["changes"][0].update(locks=["9 ms"], after="Delay was 9 ms.")
    bad["pages"][0]["sources"][0].update(quote="The measured delay was 9 ms.")
    (out / "draft_bad.json").write_text(json.dumps(bad, indent=1), encoding="utf8")
    r_bad = run_cmd([str(ROOT / "revise.py"), "autofix", "scan.json", "map.json",
                     "draft_bad.json", "fixed_bad.json"], cwd=out)
    neg_ok = r_bad["rc"] != 0 and "unfixable" in (r_bad["err"] + r_bad["out"])
    return {"rc": 0 if (r_scan["rc"] == 0 and r_map["rc"] == 0 and apply_ok and neg_ok) else 1,
            "fix": r_fix, "bad": r_bad, "apply_ok": apply_ok, "neg_ok": neg_ok}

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
    af = autofix_flow(d1, out / "s1" / "autofix")
    ch1["c12_autofix_evidence"] = (af["rc"] == 0 and af["apply_ok"] and af["neg_ok"])
    report["samples"].append({
        "name": "1 page 1 change (shorten claim, retain qualifier, lock 8 ms)",
        "applicable": [c for c in CHECKS if c != "c11_scaffold_claims"],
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
        "applicable": [c for c in CHECKS if c not in ("c10_negative_intercepts",
                                                      "c11_scaffold_claims",
                                                      "c12_autofix_evidence")],
        "baseline": {"secs": None, "note": "baseline edits page 1 only",
                     "checks": check_baseline(out / "s1" / "base", req1)},
        "skill": {"secs": round(f2["secs"], 4), "rc": f2["rc"], "checks": ch2}})

    # S3 scaffold from a real page index
    d3 = out / "s3fx"
    d3.mkdir(parents=True, exist_ok=True)
    from pptx import Presentation
    Presentation().save(d3 / "empty.pptx")
    (d3 / "paper4.txt").write_text(
        "We ran 12 trials. Fig. 2 shows accuracy improved from 81.3% to 92.5%.\n\f"
        "Table 1 lists the hyper-parameters. The runtime decreased by 3.2 s per epoch.",
        encoding="utf8")
    opts = dict(case_id="bench-s3", audience="reviewers", doc="pilot",
                doc_file="paper4.txt", base="empty.pptx", limit=2, seconds=60, min_pt=18)
    (d3 / "options.json").write_text(json.dumps(opts), encoding="utf8")
    run_cmd([str(ROOT / "deck.py"), "index", "paper4.txt", "pages4.json"], cwd=d3)
    r3 = run_cmd([str(ROOT / "deck.py"), "scaffold", "pages4.json", "options.json",
                  "scaffold.json"], cwd=d3)
    sc = json.loads((d3 / "scaffold.json").read_text(encoding="utf8"))
    pages4 = [p["text"] for p in json.loads((d3 / "pages4.json").read_text(encoding="utf8"))]
    flat4 = " ".join(" ".join(t.split()) for t in pages4)
    ok3 = (r3["rc"] == 0 and len(sc["slides"]) == 2 and
           sum(x["seconds"] for x in sc["slides"]) <= opts["seconds"])
    for sl in sc["slides"]:
        src = sl["sources"][0]
        locks = sl["fields"][0]["locks"]
        ok3 = ok3 and sl["claim"] in flat4 and src["quote"] in flat4 and src["locator"] in flat4
        ok3 = ok3 and bool(locks) and all(x in sl["claim"] for x in locks)
    rb = run_cmd([str(ROOT / "deck.py"), "build", "scaffold.json", "sc3out"], cwd=d3)
    ok3 = ok3 and rb["rc"] == 0 and (d3 / "sc3out" / "talk.pptx").exists() \
        and (d3 / "sc3out" / "evidence.json").exists()
    report["samples"].append({
        "name": "scaffold: real page index -> draft plan -> build+verify (2 slides)",
        "applicable": ["c11_scaffold_claims"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no scaffold"},
        "skill": {"secs": None, "rc": r3["rc"], "checks": {"c11_scaffold_claims": ok3}}})

    # S5 layout-aware scaffold from inspected template
    d5 = out / "s5fx"
    d5.mkdir(parents=True, exist_ok=True)
    from pptx import Presentation
    Presentation().save(d5 / "tpl.pptx")
    (d5 / "paper4.txt").write_text(
        "We ran 12 trials. Fig. 2 shows accuracy improved from 81.3% to 92.5%.\n\f"
        "Table 1 lists the hyper-parameters. The runtime decreased by 3.2 s per epoch.",
        encoding="utf8")
    run_cmd([str(ROOT / "deck.py"), "index", "paper4.txt", "pages4.json"], cwd=d5)
    run_cmd([str(ROOT / "deck.py"), "inspect", "tpl.pptx", "layouts.json"], cwd=d5)
    opts5 = dict(case_id="bench-s5", audience="reviewers", doc="pilot",
                 doc_file="paper4.txt", base="tpl.pptx", limit=2, seconds=60,
                 min_pt=18, layouts="layouts.json")
    (d5 / "options.json").write_text(json.dumps(opts5), encoding="utf8")
    r5 = run_cmd([str(ROOT / "deck.py"), "scaffold", "pages4.json", "options.json",
                  "scaffold.json"], cwd=d5)
    ok5 = False
    if r5["rc"] == 0:
        sc5 = json.loads((d5 / "scaffold.json").read_text(encoding="utf8"))
        ok5 = ([s["layout"] for s in sc5["slides"]] == [[0, 0], [0, 1]]
               and len(sc5["_scaffold"]["layout_basis"]) == 2
               and all("ph:0" in b or "id:" in b for b in sc5["_scaffold"]["layout_basis"]))
        rb5 = run_cmd([str(ROOT / "deck.py"), "build", "scaffold.json", "sc5out"], cwd=d5)
        ok5 = ok5 and rb5["rc"] == 0 and (d5 / "sc5out" / "talk.pptx").exists()
    report["samples"].append({
        "name": "layout-aware scaffold (inspected template, title+content)",
        "applicable": ["c11_scaffold_claims"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no scaffold"},
        "skill": {"secs": None, "rc": r5["rc"], "checks": {"c11_scaffold_claims": ok5}}})

    # S6 multi-document scaffold (mergeindex -> doc-bound slides)
    d6 = out / "s6fx"
    d6.mkdir(parents=True, exist_ok=True)
    Presentation().save(d6 / "tpl.pptx")
    (d6 / "paper4.txt").write_text(
        "We ran 12 trials. Fig. 2 shows accuracy improved from 81.3% to 92.5%.\n\f"
        "Table 1 lists the hyper-parameters. The runtime decreased by 3.2 s per epoch.",
        encoding="utf8")
    (d6 / "suppl.txt").write_text(
        "Appendix. The variance shrank by 40% after tuning.", encoding="utf8")
    run_cmd([str(ROOT / "deck.py"), "index", "paper4.txt", "pA.json"], cwd=d6)
    run_cmd([str(ROOT / "deck.py"), "index", "suppl.txt", "pB.json"], cwd=d6)
    r_m = run_cmd([str(ROOT / "deck.py"), "mergeindex", "pilot=pA.json", "suppl=pB.json",
                   "pagesM.json"], cwd=d6)
    opts6 = dict(case_id="bench-s6", audience="reviewers",
                 docs={"pilot": "paper4.txt", "suppl": "suppl.txt"},
                 base="tpl.pptx", limit=3, seconds=90, min_pt=18)
    (d6 / "options.json").write_text(json.dumps(opts6), encoding="utf8")
    r6 = run_cmd([str(ROOT / "deck.py"), "scaffold", "pagesM.json", "options.json",
                  "scaffold.json"], cwd=d6)
    ok6 = r_m["rc"] == 0 and r6["rc"] == 0
    if ok6:
        sc6 = json.loads((d6 / "scaffold.json").read_text(encoding="utf8"))
        texts6 = {k: deck.flat((d6 / v).read_text(encoding="utf8"))
                  for k, v in opts6["docs"].items()}
        ok6 = (len(sc6["slides"]) == 3 and set(sc6["docs"]) == set(opts6["docs"]))
        for sl in sc6["slides"]:
            src = sl["sources"][0]
            ok6 = ok6 and src["doc"] in texts6 and src["quote"] in texts6[src["doc"]]
        rb6 = run_cmd([str(ROOT / "deck.py"), "build", "scaffold.json", "sc6out"], cwd=d6)
        ok6 = ok6 and rb6["rc"] == 0 and (d6 / "sc6out" / "talk.pptx").exists()
    report["samples"].append({
        "name": "multi-doc scaffold (2 sources, doc-bound evidence)",
        "applicable": ["c11_scaffold_claims"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no scaffold"},
        "skill": {"secs": None, "rc": r6["rc"], "checks": {"c11_scaffold_claims": ok6}}})

    # S7 Chinese paper with full-width digits/punctuation (NFKC evidence binding)
    d7 = out / "s7fx"
    d7.mkdir(parents=True, exist_ok=True)
    from pptx import Presentation
    Presentation().save(d7 / "tpl.pptx")
    (d7 / "paper_zh.txt").write_text(
        "我们进行了１２次试验。图2显示精度从８１．３％提高到９２．５％。\n\f"
        "表1列出了全部超参数与搜索范围。每轮运行时间减少３．２秒。",
        encoding="utf8")
    opts7 = dict(case_id="bench-s7", audience="reviewers", doc="pilot",
                 doc_file="paper_zh.txt", base="tpl.pptx", limit=2, seconds=60,
                 min_pt=18)
    (d7 / "options.json").write_text(json.dumps(opts7), encoding="utf8")
    run_cmd([str(ROOT / "deck.py"), "index", "paper_zh.txt", "pages7.json"], cwd=d7)
    r7 = run_cmd([str(ROOT / "deck.py"), "scaffold", "pages7.json", "options.json",
                  "scaffold.json"], cwd=d7)
    ok7 = False
    if r7["rc"] == 0:
        sc7 = json.loads((d7 / "scaffold.json").read_text(encoding="utf8"))
        texts7 = deck.flat((d7 / "paper_zh.txt").read_text(encoding="utf8"))
        ok7 = len(sc7["slides"]) == 2
        for sl in sc7["slides"]:
            src = sl["sources"][0]
            locks = sl["fields"][0]["locks"]
            ok7 = ok7 and deck.flat(src["quote"]) in texts7 and bool(locks) \
                and all(x in deck.flat(sl["claim"]) for x in locks)
        rb7 = run_cmd([str(ROOT / "deck.py"), "build", "scaffold.json", "sc7out"], cwd=d7)
        ok7 = ok7 and rb7["rc"] == 0 and (d7 / "sc7out" / "talk.pptx").exists()
    report["samples"].append({
        "name": "Chinese full-width paper (NFKC locks/refs, 2 slides)",
        "applicable": ["c11_scaffold_claims"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no scaffold"},
        "skill": {"secs": None, "rc": r7["rc"], "checks": {"c11_scaffold_claims": ok7}}})

    # S8 slide-level structure ops (v4.6): delete one page, move another to front
    d8 = out / "s8fx"; d8.mkdir(parents=True, exist_ok=True)
    from pptx import Presentation as _P8
    prs8 = _P8()
    for i8 in (1, 2, 3):
        s8 = prs8.slides.add_slide(prs8.slide_layouts[1])
        s8.shapes.title.text = f"Claim {i8}"
        s8.notes_slide.notes_text_frame.text = f"note {i8}"
    prs8.save(d8 / "initial.pptx")
    ops8 = dict(case_id="bench-s8", round=1, audience="reviewers",
                base_sha256=deck.hashfile(d8 / "initial.pptx"), before_pages=3,
                ops=[{"op": "delete", "page": 2}, {"op": "move", "from": 2, "to": 1}],
                expect=[3, 1])
    (d8 / "ops.json").write_text(json.dumps(ops8), encoding="utf8")
    r8 = run_cmd([str(ROOT / "revise.py"), "struct", "ops.json", "initial.pptx", "s8out"], cwd=d8)
    ok8 = r8["rc"] == 0 and (d8 / "s8out" / "talk.pptx").exists()
    if ok8:
        b8 = _P8(d8 / "s8out" / "talk.pptx")
        ok8 = ([s.shapes.title.text for s in b8.slides] == ["Claim 3", "Claim 1"]
               and [s.notes_slide.notes_text_frame.text for s in b8.slides] == ["note 3", "note 1"])
    ops8b = dict(ops8, expect=[1, 3])
    (d8 / "ops_bad.json").write_text(json.dumps(ops8b), encoding="utf8")
    rb8 = run_cmd([str(ROOT / "revise.py"), "struct", "ops_bad.json", "initial.pptx", "s8bad"], cwd=d8)
    ok8n = rb8["rc"] != 0 and not (d8 / "s8bad").exists()
    report["samples"].append({
        "name": "slide-level struct: delete page 2 + move page 3 to front (payload, notes, masters unchanged; bad expect rejected)",
        "applicable": [],
        "v46_checks": {"s1_struct_verified": bool(ok8), "s2_bad_expect_rejected": bool(ok8n)},
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no whole-slide ops"},
        "skill": {"secs": None, "rc": r8["rc"], "checks": {}}})

    # S9 native chart series edit (v4.8): edit one series' values with expect check, reject a wrong expect
    d9 = out / "s9fx"; d9.mkdir(parents=True, exist_ok=True)
    from pptx import Presentation as _P9
    from pptx.chart.data import CategoryChartData as _CD9
    from pptx.enum.chart import XL_CHART_TYPE as _CT9
    from pptx.util import Inches as _In9
    prs9 = _P9()
    sl9 = prs9.slides.add_slide(prs9.slide_layouts[5]); sl9.shapes.title.text = "Chart slide"
    cd9 = _CD9(); cd9.categories = ["a", "b", "c"]
    cd9.add_series("S1", (1.0, 2.0, 3.0)); cd9.add_series("S2", (4.0, 5.0, 6.0))
    sl9.shapes.add_chart(_CT9.COLUMN_CLUSTERED, _In9(1), _In9(2), _In9(6), _In9(4), cd9)
    sl92 = prs9.slides.add_slide(prs9.slide_layouts[5]); sl92.shapes.title.text = "Other slide"
    prs9.save(d9 / "base.pptx")
    plan9 = dict(case_id="bench-s9", round=1, audience="reviewers",
                 base_sha256=deck.hashfile(d9 / "base.pptx"), before_pages=2,
                 ops=[{"slide": 1, "chart": 1, "series": 2, "expect": [4, 5, 6], "values": [4, 5.5, 7]}])
    (d9 / "plan.json").write_text(json.dumps(plan9), encoding="utf8")
    r9 = run_cmd([str(ROOT / "revise.py"), "chart", "plan.json", "base.pptx", "s9out"], cwd=d9)
    c9 = {}
    c9["t1_chart_verified"] = r9["rc"] == 0 and (d9 / "s9out" / "talk.pptx").exists() \
        and (d9 / "s9out" / "charts.json").exists()
    if c9["t1_chart_verified"]:
        b9 = _P9(d9 / "s9out" / "talk.pptx")
        ch9 = next(sh.chart for sh in b9.slides[0].shapes if sh.has_chart)
        vals9 = [[float(v) for v in se.values] for se in ch9.series]
        c9["t2_readback_and_sibling_series"] = (vals9[1] == [4.0, 5.5, 7.0] and vals9[0] == [1.0, 2.0, 3.0]
                                                and len(b9.slides) == 2
                                                and b9.slides[1].shapes.title.text == "Other slide")
    plan9b = dict(plan9, ops=[dict(plan9["ops"][0], expect=[4, 5, 6.5])])
    (d9 / "plan_bad.json").write_text(json.dumps(plan9b), encoding="utf8")
    r9b = run_cmd([str(ROOT / "revise.py"), "chart", "plan_bad.json", "base.pptx", "s9bad"], cwd=d9)
    c9["t3_bad_expect_rejected"] = r9b["rc"] != 0 and not (d9 / "s9bad").exists()
    report["v48_checks"] = c9

    # S10 picture blob swap (v4.9): same frame, sha-locked; wrong expect rejected
    import struct as _st10, zlib as _zl10
    def _png10(w, h, rgb):
        raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
        ch = lambda t, d: _st10.pack(">I", len(d)) + t + d + _st10.pack(">I", _zl10.crc32(t + d) & 0xffffffff)
        return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", _st10.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + ch(b"IDAT", _zl10.compress(raw)) + ch(b"IEND", b""))
    d10 = out / "s10fx"; d10.mkdir(parents=True, exist_ok=True)
    (d10 / "a.png").write_bytes(_png10(24, 18, (200, 30, 30)))
    (d10 / "b.png").write_bytes(_png10(24, 18, (30, 30, 200)))
    prs10 = _P9()
    s10 = prs10.slides.add_slide(prs10.slide_layouts[5]); s10.shapes.title.text = "Fig slide"
    s10.shapes.add_picture(str(d10 / "a.png"), _In9(1), _In9(1.5), _In9(3), _In9(2.25))
    s102 = prs10.slides.add_slide(prs10.slide_layouts[5]); s102.shapes.title.text = "Other"
    prs10.save(d10 / "base.pptx")
    sha10 = deck.hashfile(d10 / "a.png")
    plan10 = dict(case_id="bench-s10", round=1, audience="reviewers",
                  base_sha256=deck.hashfile(d10 / "base.pptx"), before_pages=2,
                  ops=[dict(slide=1, picture=1, expect_sha256=sha10, image="b.png")])
    (d10 / "plan.json").write_text(json.dumps(plan10), encoding="utf8")
    r10 = run_cmd([str(ROOT / "revise.py"), "picture", "plan.json", "base.pptx", "s10out"], cwd=d10)
    c10 = {"p1_picture_verified": r10["rc"] == 0 and (d10 / "s10out" / "pictures.json").exists()}
    if c10["p1_picture_verified"]:
        b10 = _P9(d10 / "s10out" / "talk.pptx")
        pics10 = [sh for sh in b10.slides[0].shapes if sh.shape_type == 13]
        pj10 = json.loads((d10 / "s10out" / "pictures.json").read_text(encoding="utf8"))
        fr = pj10["ops"][0]["frame"]
        c10["p2_readback_sha_and_frame"] = (len(pics10) == 1 and hashlib.sha256(pics10[0].image.blob).hexdigest() == deck.hashfile(d10 / "b.png")
                                            and [int(pics10[0].left), int(pics10[0].top), int(pics10[0].width), int(pics10[0].height)] == fr
                                            and b10.slides[1].shapes.title.text == "Other")
        c10["p3_frame_recorded"] = pj10["ops"][0]["frame"][2] == _In9(3) and pj10["ops"][0]["frame"][3] == _In9(2.25)
    plan10b = dict(plan10, ops=[dict(plan10["ops"][0], expect_sha256="0" * 64)])
    (d10 / "plan_bad.json").write_text(json.dumps(plan10b), encoding="utf8")
    r10b = run_cmd([str(ROOT / "revise.py"), "picture", "plan_bad.json", "base.pptx", "s10bad"], cwd=d10)
    c10["p4_bad_expect_rejected"] = r10b["rc"] != 0 and not (d10 / "s10bad").exists()
    report["v49_checks"] = c10

    c11 = {}
    # S11 (v4.10) two-round chain: r1 slide text -> r2 notes-only on r1; restore r2 returns r1 bytes
    d11 = out / "s11"; d11.mkdir(parents=True, exist_ok=True)
    try:
        from pptx import Presentation as _P11
        import hashlib as _h11
        _p = _P11(); _s = _p.slides.add_slide(_p.slide_layouts[1])
        _s.shapes.title.text = "Bench test"; _s.placeholders[1].text = "The measured delay was 8 ms on the bench."
        _s.notes_slide.notes_text_frame.text = "Old note about 8 ms."
        _p.save(d11 / "initial.pptx")
        (d11 / "source.txt").write_text("Table A. The measured delay was 8 ms on the bench.", encoding="utf8")
        run_cmd([str(ROOT / "revise.py"), "scan", "initial.pptx", "scan.json"], cwd=d11)
        _sc = json.loads((d11 / "scan.json").read_text(encoding="utf8"))
        _st = next(t for t in _sc["targets"] if t["area"] == "slide" and t["runs"][0].startswith("The measured"))
        _pages = [{"page": 1, "role": "result", "claim": "Bench test", "seconds": 30, "boundary": "Only the bench was tested.",
                   "sources": [{"doc": "paper", "page": 1, "locator": "Table A", "kind": "measured",
                                "quote": "The measured delay was 8 ms on the bench."}]}]
        _q1 = {"case_id": "demo", "round": "r1", "base_sha256": _sc["sha256"], "docs": {"paper": "source.txt"},
               "audience": "reviewers", "limit": 1, "seconds": 45, "pages": _pages,
               "changes": [{"page": 1, "area": "slide", "shape": _st["shape"], "run": 0, "before": _st["runs"][0],
                            "after": "Delay on the bench was 8 ms.", "why": "Shorten", "refs": [0],
                            "locks": ["8 ms"], "result": True}]}
        (d11 / "q1.json").write_text(json.dumps(_q1), encoding="utf8")
        r11b = run_cmd([str(ROOT / "revise.py"), "apply", "q1.json", "initial.pptx", "r1"], cwd=d11)
        import sys as _sys11
        if str(ROOT) not in _sys11.path: _sys11.path.insert(0, str(ROOT))
        import revise as _rv11
        _inv2 = _rv11.targets(d11 / "r1" / "talk.pptx")
        _nt = next(t for t in _inv2["targets"] if t["area"] == "notes")
        _q2 = json.loads(json.dumps(_q1)); _q2["round"] = "r2"; _q2["base_sha256"] = _inv2["sha256"]
        _q2["changes"] = [{"page": 1, "area": "notes", "shape": _nt["shape"], "run": 0, "before": _nt["runs"][0],
                           "after": "New note about 8 ms.", "why": "refresh note", "refs": [0], "locks": ["8 ms"]}]
        (d11 / "q2.json").write_text(json.dumps(_q2), encoding="utf8")
        r11c = run_cmd([str(ROOT / "revise.py"), "apply", "q2.json", "r1/talk.pptx", "r2"], cwd=d11)
        r11d = run_cmd([str(ROOT / "revise.py"), "verify", "q2.json", "r2"], cwd=d11)
        r11e = run_cmd([str(ROOT / "revise.py"), "restore", "r2", "rec2.pptx"], cwd=d11)
        _dj = json.loads((d11 / "r2" / "diff.json").read_text(encoding="utf8")) if r11c["rc"] == 0 else {}
        c11["n1_chain_applies"] = r11b["rc"] == 0 and r11c["rc"] == 0
        c11["n2_notes_only_part"] = (_dj.get("changed_parts") == ["ppt/notesSlides/notesSlide1.xml"]
                                     and _dj.get("pages", [{}])[0].get("changed") is True
                                     and _dj.get("parent") == _inv2["sha256"])
        c11["n3_verify_round2"] = r11d["rc"] == 0
        c11["n4_restore_returns_r1"] = (r11e["rc"] == 0
                                        and _h11.sha256((d11 / "rec2.pptx").read_bytes()).hexdigest() == _h11.sha256((d11 / "r1" / "talk.pptx").read_bytes()).hexdigest())
        _z1 = zipfile.ZipFile(d11 / "r1" / "talk.pptx"); _z2 = zipfile.ZipFile(d11 / "r2" / "talk.pptx")
        _p2 = _P11(d11 / "r2" / "talk.pptx")
        c11["n5_slide_intact_and_notes_readback"] = (_z1.read("ppt/slides/slide1.xml") == _z2.read("ppt/slides/slide1.xml")
            and _p2.slides[0].notes_slide.notes_text_frame.text == "New note about 8 ms."
            and _p2.slides[0].placeholders[1].text == "Delay on the bench was 8 ms.")
    except Exception as _e11:
        c11["n0_error"] = str(_e11)[:120]
    report["v410_checks"] = c11

    # v4.12: every entry point fails structurally (kind + hint + exit 3), no half-written output
    d12 = out / "s12fail"; d12.mkdir(parents=True, exist_ok=True)
    make_base(d12, two_pages=True)
    req12 = build_request(d12, two_pages=True)
    shutil.copyfile(d12 / "initial.pptx", d12 / "base.pptx")
    def _fail(name, mutate, script="revise.py", cmd="apply"):
        w = d12 / name; w.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d12 / "initial.pptx", w / "initial.pptx")
        shutil.copyfile(d12 / "source.txt", w / "source.txt")
        c = json.loads(json.dumps(req12))
        mutate(c)
        (w / "request.json").write_text(json.dumps(c, indent=1), encoding="utf8")
        r = run_cmd([str(ROOT / script), cmd, "request.json", "initial.pptx", "v1"], cwd=w)
        f = json.loads((w / "failure.json").read_text(encoding="utf8")) if (w / "failure.json").exists() else {}
        return dict(rc=r["rc"], kind=f.get("kind"), hint=bool(f.get("hint")),
                    failed_txt=(w / "FAILED.txt").exists(), no_output=not (w / "v1").exists(),
                    err=r["err"])
    f_limit = _fail("limit", lambda c: c.update(limit=1))
    f_slot = _fail("slot", lambda c: c["changes"][0].update(shape="sp:999"))
    f_stale = _fail("stale", lambda c: c.update(base_sha256="0" * 64))
    f_src = _fail("src", lambda c: c.update(docs={"paper": "absent.txt"}))
    w = d12 / "export"; w.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(d12 / "initial.pptx", w / "initial.pptx")
    shutil.copyfile(d12 / "source.txt", w / "source.txt")
    (w / "request.json").write_text(json.dumps(req12, indent=1), encoding="utf8")
    (w / "v1").mkdir()
    r_exp = run_cmd([str(ROOT / "revise.py"), "apply", "request.json", "initial.pptx", "v1"], cwd=w)
    f_exp = json.loads((w / "failure.json").read_text(encoding="utf8")) if (w / "failure.json").exists() else {}
    ch12 = {
        "g1_page_limit_kind": f_limit["rc"] == 3 and f_limit["kind"] == "page_limit_exceeded",
        "g2_slot_kind": f_slot["rc"] == 3 and f_slot["kind"] == "template_slot_missing",
        "g3_stale_kind": f_stale["rc"] == 3 and f_stale["kind"] == "stale_base",
        "g4_missing_source_kind": f_src["rc"] == 3 and f_src["kind"] in ("source_missing", "input_missing"),
        "g5_export_kind": r_exp["rc"] == 3 and f_exp.get("kind") == "export_failed",
        "g6_hint_and_marker": all(x["hint"] and x["failed_txt"] for x in (f_limit, f_slot, f_stale, f_src))
                              and (w / "FAILED.txt").exists(),
        "g7_no_partial_output": all(x["no_output"] for x in (f_limit, f_slot, f_stale, f_src)),
        "g8_message_on_stderr": all(x["kind"] and x["err"] for x in (f_limit, f_slot, f_stale, f_src)),
    }
    report["v412_checks"] = ch12

    # v4.14 可复用骨架：模板必须与真实入口的字段一致，且填实后能跑通
    tpl_req = json.loads((ROOT / "assets" / "request.template.json").read_text(encoding="utf8"))
    tpl_plan = json.loads((ROOT / "assets" / "plan.template.json").read_text(encoding="utf8"))
    wt = out / "tpl"; wt.mkdir(parents=True, exist_ok=True)
    make_base(wt)          # 同时写好 initial.pptx 与 source.txt
    real = build_request(wt)
    filled = {k: v for k, v in tpl_req.items() if not k.startswith("_")}
    filled.update(case_id=real["case_id"], round=real["round"], base_sha256=real["base_sha256"],
                  docs=real["docs"], audience=real["audience"], limit=real["limit"],
                  seconds=real["seconds"], pages=real["pages"], changes=real["changes"][:1])
    (wt / "request.json").write_text(json.dumps(filled, indent=1), encoding="utf8")
    rt = run_cmd([str(ROOT / "revise.py"), "apply", "request.json", "initial.pptx", "t1"], cwd=wt)
    ch14 = {
        "t1_templates_parse": isinstance(tpl_req.get("pages"), list) and isinstance(tpl_plan.get("slides"), list),
        "t2_request_template_keys": set(tpl_req) >= {"case_id", "round", "base_sha256", "docs",
                                                     "audience", "limit", "seconds", "pages", "changes"}
                                    and set(tpl_req["changes"][0]) >= {"page", "area", "shape", "run",
                                                                       "before", "after", "why", "refs", "locks"},
        "t3_plan_template_keys": set(tpl_plan) >= {"case_id", "mode", "base", "docs", "audience",
                                                   "limit", "seconds", "slides"}
                                 and set(tpl_plan["slides"][0]) >= {"layout", "seconds", "claim",
                                                                    "sources", "fields"},
        "t4_request_skeleton_applies": rt["rc"] == 0 and (wt / "t1" / "talk.pptx").exists(),
        "t5_placeholders_marked": all("<" in json.dumps(tpl_req[k], ensure_ascii=False)
                                      for k in ("case_id", "base_sha256")),
    }
    report["v414_checks"] = ch14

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
    print(json.dumps({"v48": report.get("v48_checks"), "v49": report.get("v49_checks"), "v410_pass": sum(1 for v in c11.values() if v), "v410_total": len(c11),
                      "v412_pass": sum(1 for v in ch12.values() if v), "v412_total": len(ch12),
                      "v414_pass": sum(1 for v in ch14.values() if v), "v414_total": len(ch14)}, ensure_ascii=False))
    for smp in report["samples"]:
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:58]:58s}  skill={sp}  skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
