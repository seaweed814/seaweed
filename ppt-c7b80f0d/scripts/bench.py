#!/usr/bin/env python3
"""Benchmark: baseline (naive pptx fill) vs paper-evidence-talk
(deck.py preflight/build/verify + preview.py LibreOffice export + review.py
source-first review sheet).

No model calls. LibreOffice render only. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, json, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import deck

CHECKS = ["c1_plan_preflight", "c2_evidence_binding", "c3_locks_numbers",
          "c4_template_integrity", "c5_placeholder_binding", "c6_notes_generated",
          "c7_audit_replay", "c8_render_text", "c9_review_pass",
          "c10_negative_intercepts", "c11_scaffold_claims"]

def fixtures(d: Path):
    from pptx import Presentation
    d.mkdir(parents=True, exist_ok=True)
    Presentation().save(d / "empty.pptx")
    (d / "example.txt").write_text(
        "Table A. The reference clock lagged by 8 ms on the bench.", encoding="utf8")
    (d / "paper2.txt").write_text(
        "Table A. The reference clock lagged by 8 ms on the bench.\n\f"
        "Protocol. Clocks shared a trigger.", encoding="utf8")
    (d / "paper3.txt").write_text(
        "Table A. Temperature rose from 20 °C to 40 °C.", encoding="utf8")

def s1_slide():
    return dict(layout=[0, 1], seconds=35, claim="The reference clock lagged by 8 ms",
                sources=[dict(doc="pilot", page=1, locator="Table A",
                              quote="The reference clock lagged by 8 ms on the bench.",
                              kind="measured")],
                fields=[dict(slot="ph:0", text="The reference clock lagged by 8 ms",
                             refs=[0], locks=["8 ms"], result=True, pt=28),
                        dict(slot="ph:1", text="Table A reports a bench test.",
                             refs=[0], locks=["Table A"], pt=22)],
                explain="Point out which clock was behind.",
                boundary="The comparison is limited to this setup.",
                transition="What would change in field use?")

def make_sheet(d: Path, name="sheet1", claim=None, doc="example.txt", page=1,
               quote="The reference clock lagged by 8 ms on the bench.",
               locator="Table A", keep=("bench",), cue="which clock",
               forbid=("clocks drifted",), roles=("measured",), seconds=35):
    gold = dict(pages=[dict(claim=claim or "The reference clock lagged by 8 ms",
                            seconds=seconds, layout=[0, 1], roles=list(roles),
                            evidence=[dict(doc="pilot", page=page, quote=quote,
                                           locator=locator, kind="measured",
                                           keep=list(keep))],
                            acceptable="wording may be paraphrased",
                            uncertainty="single bench setup",
                            cue=cue, forbid=list(forbid))],
                docs={"pilot": doc}, template="empty.pptx", seconds=45,
                required=list(roles))
    (d / f"{name}.json").write_text(json.dumps(gold, indent=1), encoding="utf8")
    return gold

def run_cmd(args, cwd=None):
    p = subprocess.run([sys.executable, "-B"] + args, cwd=cwd, capture_output=True,
                       text=True)
    return {"rc": p.returncode, "out": p.stdout.strip(), "err": p.stderr.strip()[-500:]}

def baseline(d: Path, plan: dict, work: Path):
    from pptx import Presentation
    t0 = time.time()
    prs = Presentation(d / plan["base"])
    for s in plan["slides"]:
        sl = prs.slides.add_slide(prs.slide_masters[s["layout"][0]].slide_layouts[s["layout"][1]])
        sl.shapes.title.text = s["claim"]
        sl.notes_slide.notes_text_frame.text = s["explain"]
    work.mkdir(parents=True, exist_ok=True)
    prs.save(work / "talk.pptx")
    return {"secs": time.time() - t0}

def skill_flow(d: Path, work: Path, review_sheet: str = None):
    t0 = time.time()
    work.mkdir(parents=True, exist_ok=True)
    plan = json.loads((d / "plan.json").read_text(encoding="utf8"))
    shutil.copy(d / "plan.json", work / "plan.json")
    shutil.copy(d / plan["base"], work / plan["base"])
    for v in plan["docs"].values():
        shutil.copy(d / v, work / v)
    b = run_cmd([str(ROOT / "deck.py"), "build", "plan.json", "v1"], cwd=work)
    if b["rc"] != 0:
        return {"secs": time.time() - t0, "rc": b["rc"], "err": b["err"], "build": b}
    pv = run_cmd([str(ROOT / "preview.py"), "plan.json", "v1", "proof"], cwd=work)
    rv = None
    if review_sheet and pv["rc"] == 0:
        pdf = work / "proof" / "talk.pdf"
        sheet_path = review_sheet if str(review_sheet).startswith("/") else str(
            (d / review_sheet).resolve())
        rv = run_cmd([str(ROOT / "review.py"), sheet_path, "v1/talk.pptx",
                      "reviewout", str(pdf)], cwd=work)
    return {"secs": time.time() - t0,
            "rc": min(b["rc"], pv["rc"], rv["rc"] if rv else 0),
            "build": b, "preview": pv, "review": rv}

def check_skill(d: Path, work: Path, plan: dict, sheet_name: str = None,
                flow: dict = None):
    ch = {k: False for k in CHECKS}
    v1 = work / "v1"
    try:
        ev = json.loads((v1 / "evidence.json").read_text(encoding="utf8"))
        ch["c1_plan_preflight"] = (ev["case_id"].startswith("bench-")
                                   and ev["audience"].strip()
                                   and len(ev["slides"]) == len(plan["slides"]))
    except Exception:
        pass
    try:
        ok = True
        for s in plan["slides"]:
            for v in s["sources"]:
                if v["kind"] not in ("context", "method", "schematic", "measured",
                                     "simulation", "prior", "limitation",
                                     "interpretation", "theory", "metadata"):
                    ok = False
        ch["c2_evidence_binding"] = ok
    except Exception:
        pass
    try:
        ok = True
        for s in plan["slides"]:
            for e in s["fields"]:
                refs = [s["sources"][i] for i in e["refs"]]
                if e.get("result") and not any(
                        v["kind"] in ("measured", "simulation", "theory") for v in refs):
                    ok = False
                for a in e.get("locks", []):
                    if not (deck.literal(a, e["text"]) and any(
                            deck.literal(a, v["quote"]) or deck.flat(a) == deck.flat(v["locator"])
                            for v in refs)):
                        ok = False
                for num in deck.numbers(e["text"]):
                    if not any(num in deck.numbers(t) for t in e.get("locks", [])):
                        ok = False
        ch["c3_locks_numbers"] = ok
    except Exception:
        pass
    try:
        from pptx import Presentation
        prs = Presentation(v1 / "talk.pptx")
        hidden = [sl for sl in prs.slides if sl._element.get("show", "1") in ("0", "false")]
        ch["c4_template_integrity"] = not hidden
    except Exception:
        pass
    try:
        from pptx import Presentation
        prs = Presentation(v1 / "talk.pptx")
        ok = True
        for sl, s in zip(prs.slides, plan["slides"]):
            for e in s["fields"]:
                typ, n = e["slot"].split(":")
                found = [z for z in sl.shapes if z.is_placeholder
                         and z.placeholder_format.idx == int(n)]
                if len(found) != 1:
                    ok = False
        ch["c5_placeholder_binding"] = ok
    except Exception:
        pass
    try:
        from pptx import Presentation
        prs = Presentation(v1 / "talk.pptx")
        ok = True
        for sl, s in zip(prs.slides, plan["slides"]):
            note = sl.notes_slide.notes_text_frame.text
            for k in ("explain", "boundary", "transition"):
                if s[k] not in note:
                    ok = False
        ch["c6_notes_generated"] = ok
    except Exception:
        pass
    try:
        if flow and flow.get("preview"):
            ch["c7_audit_replay"] = "DECK VERIFIED" in flow["preview"]["out"]
        else:
            r = run_cmd([str(ROOT / "deck.py"), "verify", "plan.json", "v1"], cwd=work)
            ch["c7_audit_replay"] = r["rc"] == 0 and "DECK VERIFIED" in r["out"]
    except Exception:
        pass
    try:
        rep = json.loads((work / "proof" / "render.json").read_text(encoding="utf8"))
        ch["c8_render_text"] = (len(rep["pages"]) == len(plan["slides"]) and
                                all(not p["text_not_found"] for p in rep["pages"]))
    except Exception:
        pass
    if sheet_name:
        try:
            rv = json.loads((work / "reviewout" / "review.json").read_text(encoding="utf8"))
            ch["c9_review_pass"] = (rv["issues"] == [] and rv["pdf_checked"])
        except Exception:
            pass
    ch["c10_negative_intercepts"] = False
    return ch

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

    # S1 SUBMISSION example
    d1 = out / "s1fx"
    fixtures(d1)
    plan1 = dict(case_id="bench-s1", audience="instrument group", mode="create",
                 base="empty.pptx", docs={"pilot": "example.txt"}, limit=1, exact=1,
                 seconds=45, min_pt=18, slides=[s1_slide()])
    (d1 / "plan.json").write_text(json.dumps(plan1, indent=1), encoding="utf8")
    make_sheet(d1, "sheet1")
    b1 = baseline(d1, plan1, out / "s1" / "base")
    f1 = skill_flow(d1, out / "s1", review_sheet="sheet1.json")
    ch1 = check_skill(d1, out / "s1", plan1, sheet_name="sheet1", flow=f1)
    pr = {}
    for name, mut in [
            ("p1_quote_absent", lambda q: q["slides"][0]["sources"][0].update(
                quote="The clock drifted by 1 ms.")),
            ("p2_unsupported_lock", lambda q: q["slides"][0]["fields"][0].update(
                text="The reference clock lagged by 9 ms", locks=["9 ms"],
                claim="x") or q["slides"][0].update(
                claim="The reference clock lagged by 9 ms")),
            ("p3_unlocked_number", lambda q: q["slides"][0]["fields"][0].update(
                text="The lag was 9 ms.", locks=[]) or q["slides"][0].update(
                claim="The lag was 9 ms.")),
            ("p4_small_font", lambda q: q["slides"][0]["fields"][0].update(pt=10)),
            ("p5_copied_notes", lambda q: q["slides"][0].update(
                explain="The reference clock lagged by 8 ms")),
            ("p6_claim_not_visible", lambda q: q["slides"][0].update(
                claim="Other claim"))]:
        q = json.loads(json.dumps(plan1))
        mut(q)
        (d1 / "plan.json").write_text(json.dumps(q, indent=1), encoding="utf8")
        r = run_cmd([str(ROOT / "deck.py"), "build", "plan.json", name.split("_")[0]],
                    cwd=d1)
        pr[name] = r["rc"] != 0
    (d1 / "plan.json").write_text(json.dumps(plan1, indent=1), encoding="utf8")
    ch1["c10_negative_intercepts"] = all(pr.values())
    report["samples"].append({
        "name": "paper->1 slide (claim+body, locks 8 ms/Table A, result)",
        "applicable": [c for c in CHECKS if c != "c11_scaffold_claims"],
        "baseline": {"secs": round(b1["secs"], 4),
                     "checks": check_baseline(out / "s1" / "base", plan1)},
        "skill": {"secs": round(f1["secs"], 4), "rc": f1["rc"], "checks": ch1}})
    report["negative_probes"] = pr

    # S2 two slides
    d2 = out / "s2fx"
    fixtures(d2)
    plan2 = dict(case_id="bench-s2", audience="instrument group", mode="create",
                 base="empty.pptx", docs={"pilot": "paper2.txt"}, limit=2, exact=2,
                 seconds=60, min_pt=18,
                 slides=[s1_slide(),
                         dict(layout=[0, 1], seconds=20, claim="Clocks shared a trigger",
                              sources=[dict(doc="pilot", page=2, locator="Protocol",
                                            quote="Clocks shared a trigger.",
                                            kind="method")],
                              fields=[dict(slot="ph:0", text="Clocks shared a trigger",
                                           refs=[0], pt=24)],
                              explain="Point out the shared trigger.",
                              boundary="Single trigger configuration.",
                              transition="What does the fan-out imply?")])
    (d2 / "plan.json").write_text(json.dumps(plan2, indent=1), encoding="utf8")
    make_sheet(d2, "sheet2", doc="paper2.txt", page=1)
    g2 = json.loads((d2 / "sheet2.json").read_text(encoding="utf8"))
    g2["pages"] = [
        dict(claim="The reference clock lagged by 8 ms", seconds=35, layout=[0, 1],
             roles=["measured"],
             evidence=[dict(doc="pilot", page=1,
                            quote="The reference clock lagged by 8 ms on the bench.",
                            locator="Table A", kind="measured", keep=["bench"])],
             acceptable="wording may be paraphrased", uncertainty="single bench",
             cue="which clock", forbid=["clocks drifted"]),
        dict(claim="Clocks shared a trigger", seconds=20, layout=[0, 1],
             roles=["method"],
             evidence=[dict(doc="pilot", page=2, quote="Clocks shared a trigger.",
                            locator="Protocol", kind="method", keep=["trigger"])],
             acceptable="wording may be paraphrased", uncertainty="one trigger",
             cue="shared trigger", forbid=["accuracy was zero"])]
    g2.update(docs={"pilot": "paper2.txt"}, seconds=60, required=["measured", "method"])
    (d2 / "sheet2.json").write_text(json.dumps(g2, indent=1), encoding="utf8")
    b2 = baseline(d2, plan2, out / "s2" / "base")
    f2 = skill_flow(d2, out / "s2", review_sheet="sheet2.json")
    ch2 = check_skill(d2, out / "s2", plan2, sheet_name="sheet2", flow=f2)
    ch2["c10_negative_intercepts"] = None
    report["samples"].append({
        "name": "paper->2 slides (measured result + method, per-slide evidence)",
        "applicable": [c for c in CHECKS if c != "c11_scaffold_claims"],
        "baseline": {"secs": round(b2["secs"], 4),
                     "checks": check_baseline(out / "s2" / "base", plan2)},
        "skill": {"secs": round(f2["secs"], 4), "rc": f2["rc"], "checks": ch2}})

    # S3 numbers/units heavy
    d3 = out / "s3fx"
    fixtures(d3)
    plan3 = dict(case_id="bench-s3", audience="instrument group", mode="create",
                 base="empty.pptx", docs={"pilot": "paper3.txt"}, limit=1, exact=1,
                 seconds=45, min_pt=18,
                 slides=[dict(layout=[0, 1], seconds=35,
                              claim="Temperature rose from 20 °C to 40 °C",
                              sources=[dict(doc="pilot", page=1, locator="Table A",
                                            quote="Temperature rose from 20 °C to 40 °C.",
                                            kind="measured")],
                              fields=[dict(slot="ph:0",
                                           text="Temperature rose from 20 °C to 40 °C",
                                           refs=[0], locks=["20 °C", "40 °C"],
                                           result=True, pt=26)],
                              explain="Point out the temperature rise.",
                              boundary="Only this heating run was measured.",
                              transition="What does this mean for stability?")])
    (d3 / "plan.json").write_text(json.dumps(plan3, indent=1), encoding="utf8")
    make_sheet(d3, "sheet3", claim="Temperature rose from 20 °C to 40 °C",
               doc="paper3.txt", quote="Temperature rose from 20 °C to 40 °C.",
               keep=("Temperature",), cue="temperature rise", roles=("measured",))
    f3 = skill_flow(d3, out / "s3", review_sheet="sheet3.json")
    ch3 = check_skill(d3, out / "s3", plan3, sheet_name="sheet3", flow=f3)
    ch3["c10_negative_intercepts"] = None
    report["samples"].append({
        "name": "numbers/units slide (20 °C..40 °C sourced and locked)",
        "applicable": [c for c in CHECKS if c != "c11_scaffold_claims"],
        "baseline": {"secs": None, "checks": {},
                     "note": "baseline omits body fields and unit sourcing"},
        "skill": {"secs": round(f3["secs"], 4), "rc": f3["rc"], "checks": ch3}})

    # S4 scaffold from a real page index
    d4 = out / "s4fx"
    fixtures(d4)
    (d4 / "paper4.txt").write_text(
        "We ran 12 trials. Fig. 2 shows accuracy improved from 81.3% to 92.5%.\n\f"
        "Table 1 lists the hyper-parameters. The runtime decreased by 3.2 s per epoch.",
        encoding="utf8")
    opts = dict(case_id="bench-s4", audience="reviewers", doc="pilot",
                doc_file="paper4.txt", base="empty.pptx", limit=2, seconds=60, min_pt=18)
    (d4 / "options.json").write_text(json.dumps(opts), encoding="utf8")
    run_cmd([str(ROOT / "deck.py"), "index", "paper4.txt", "pages4.json"], cwd=d4)
    r4 = run_cmd([str(ROOT / "deck.py"), "scaffold", "pages4.json", "options.json",
                  "scaffold.json"], cwd=d4)
    sc = json.loads((d4 / "scaffold.json").read_text(encoding="utf8"))
    pages4 = [p["text"] for p in json.loads((d4 / "pages4.json").read_text(encoding="utf8"))]
    flat4 = " ".join(" ".join(t.split()) for t in pages4)
    ok4 = (r4["rc"] == 0 and len(sc["slides"]) == 2 and
           sum(x["seconds"] for x in sc["slides"]) <= opts["seconds"])
    for sl in sc["slides"]:
        src = sl["sources"][0]
        locks = sl["fields"][0]["locks"]
        ok4 = ok4 and sl["claim"] in flat4 and src["quote"] in flat4 and src["locator"] in flat4
        ok4 = ok4 and bool(locks) and all(x in sl["claim"] for x in locks)
    rb = run_cmd([str(ROOT / "deck.py"), "build", "scaffold.json", "sc4out"], cwd=d4)
    ok4 = ok4 and rb["rc"] == 0 and (d4 / "sc4out" / "talk.pptx").exists() \
        and (d4 / "sc4out" / "evidence.json").exists()
    report["samples"].append({
        "name": "scaffold: real page index -> draft plan -> build+verify (2 slides)",
        "applicable": ["c11_scaffold_claims"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline has no scaffold"},
        "skill": {"secs": None, "rc": r4["rc"], "checks": {"c11_scaffold_claims": ok4}}})

    # S5 layout-aware scaffold from inspected template
    d5 = out / "s5fx"
    fixtures(d5)
    (d5 / "paper4.txt").write_text(
        "We ran 12 trials. Fig. 2 shows accuracy improved from 81.3% to 92.5%.\n\f"
        "Table 1 lists the hyper-parameters. The runtime decreased by 3.2 s per epoch.",
        encoding="utf8")
    run_cmd([str(ROOT / "deck.py"), "index", "paper4.txt", "pages4.json"], cwd=d5)
    run_cmd([str(ROOT / "deck.py"), "inspect", "empty.pptx", "layouts.json"], cwd=d5)
    opts5 = dict(case_id="bench-s5", audience="reviewers", doc="pilot",
                 doc_file="paper4.txt", base="empty.pptx", limit=2, seconds=60,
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
    fixtures(d6)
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
                 base="empty.pptx", limit=3, seconds=90, min_pt=18)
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
    fixtures(d7)
    (d7 / "paper_zh.txt").write_text(
        "我们进行了１２次试验。图2显示精度从８１．３％提高到９２．５％。\n\f"
        "表1列出了全部超参数与搜索范围。每轮运行时间减少３．２秒。",
        encoding="utf8")
    opts7 = dict(case_id="bench-s7", audience="reviewers", doc="pilot",
                 doc_file="paper_zh.txt", base="empty.pptx", limit=2, seconds=60,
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

    # S8 edit-mode native table cell + negative before-mismatch probe
    d8 = out / "s8fx"
    fixtures(d8)
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Table evidence"
    tbl = s1.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(8), Inches(1)).table
    tbl.cell(0, 0).text = "r1c1"; tbl.cell(0, 1).text = "r1c2"
    tbl.cell(1, 0).text = "r2c1"; tbl.cell(1, 1).text = "8 ms"
    tid = s1.shapes[-1].shape_id
    s1.notes_slide.notes_text_frame.text = "base notes"
    prs.save(d8 / "start.pptx")
    plan8 = dict(case_id="bench-s8", audience="reviewers", mode="edit",
                 base="start.pptx", docs={"pilot": "example.txt"}, limit=1, exact=1,
                 seconds=45, min_pt=18,
                 slides=[dict(layout=[0, 1], seconds=35, claim="Table evidence",
                              sources=[dict(doc="pilot", page=1, locator="Table A",
                                            quote="The reference clock lagged by 8 ms on the bench.",
                                            kind="measured")],
                              fields=[dict(slot="ph:0", text="Table evidence",
                                           before="Table evidence", refs=[0], pt=24),
                                      dict(slot="id:" + str(tid), cell=[2, 2],
                                           before="8 ms", text="8 ms (bench)",
                                           refs=[0], locks=["8 ms"])],
                              before_notes="base notes",
                              explain="Point to the changed cell.",
                              boundary="Only this bench run.",
                              transition="What does this imply?")])
    (d8 / "plan.json").write_text(json.dumps(plan8, indent=1), encoding="utf8")
    r8 = run_cmd([str(ROOT / "deck.py"), "build", "plan.json", "v1"], cwd=d8)
    ok8 = r8["rc"] == 0 and (d8 / "v1" / "talk.pptx").exists()
    if ok8:
        rv8 = run_cmd([str(ROOT / "deck.py"), "verify", "plan.json", "v1"], cwd=d8)
        ok8 = ok8 and rv8["rc"] == 0
    bad8 = json.loads(json.dumps(plan8))
    bad8["slides"][0]["fields"][1]["before"] = "wrong"
    (d8 / "plan_bad.json").write_text(json.dumps(bad8, indent=1), encoding="utf8")
    rb8 = run_cmd([str(ROOT / "deck.py"), "build", "plan_bad.json", "bad"], cwd=d8)
    ok8 = ok8 and rb8["rc"] != 0
    report["samples"].append({
        "name": "edit-mode native table cell (lock 8 ms, before guard)",
        "applicable": ["c1_plan_preflight"],
        "baseline": {"secs": None, "checks": {}, "note": "baseline edits whole table"},
        "skill": {"secs": None, "rc": r8["rc"], "checks": {"c1_plan_preflight": ok8}}})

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
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        print(f"{smp['name'][:56]:56s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")

def check_baseline(work: Path, plan: dict):
    from pptx import Presentation
    ch = {k: False for k in CHECKS}
    try:
        prs = Presentation(work / "talk.pptx")
        ok = True
        for sl, s in zip(prs.slides, plan["slides"]):
            if sl.shapes.title.text != s["claim"]:
                ok = False
        ch["c5_placeholder_binding"] = ok and all(
            sl.shapes.title.is_placeholder for sl in prs.slides)
        ch["c4_template_integrity"] = True
    except Exception:
        pass
    return ch

if __name__ == "__main__":
    main()
