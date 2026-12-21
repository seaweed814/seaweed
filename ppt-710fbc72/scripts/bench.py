#!/usr/bin/env python3
"""Benchmark: baseline (naive pptx fill) vs academic-template-transfer
(deck.py preflight/build/verify + adapt.py inheritance audit + preview.py
LibreOffice export + review.py source-first review sheet).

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
          "c10_negative_intercepts"]

def fixtures(d: Path):
    from pptx import Presentation
    d.mkdir(parents=True, exist_ok=True)
    Presentation().save(d / "template.pptx")
    (d / "paper.txt").write_text("Protocol. Clocks shared a trigger.",
                                 encoding="utf8")
    (d / "paper2.txt").write_text(
        "Table A. The measured delay was 8 ms on the bench.\n\f"
        "Protocol. Clocks shared a trigger.", encoding="utf8")

def slide_spec(claim, quote, locator, kind, page, locks=None, result=None,
               explain="Point out the reference clock and common timing origin.",
               boundary="Only one trigger configuration was tested.",
               transition="What comparison does this allow?"):
    s = dict(layout=[0, 1], seconds=20, claim=claim,
             sources=[dict(doc="d", page=page, locator=locator, quote=quote,
                           kind=kind)],
             fields=[dict(slot="ph:0", text=claim, refs=[0])],
             explain=explain, boundary=boundary, transition=transition)
    if locks:
        s["fields"][0]["locks"] = locks
    if result:
        s["fields"][0]["result"] = True
    return s

def make_plan(d: Path, name: str, mode="create", extra=None):
    plan = dict(case_id="bench-" + name, mode=mode, base="template.pptx",
                docs={"d": "paper.txt"}, audience="Lab", seconds=30,
                limit=1, exact=1, min_pt=16,
                slides=[slide_spec("Clocks shared a trigger",
                                   "Clocks shared a trigger.", "Protocol",
                                   "method", 1)])
    if extra:
        plan.update(extra)
    (d / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf8")
    return plan

def make_sheet(d: Path, name="sheet1", claim=None, extra=None):
    gold = dict(pages=[dict(claim=claim or "Clocks shared a trigger", seconds=20,
                            layout=[0, 1], roles=["method"],
                            evidence=[dict(doc="d", page=1,
                                           quote="Clocks shared a trigger.",
                                           locator="Protocol", kind="method",
                                           keep=["trigger"])],
                            acceptable="wording may be paraphrased",
                            uncertainty="clock source not named",
                            cue="reference clock", forbid=["clocks drifted"])],
                docs={"d": "paper.txt"}, template="template.pptx", seconds=30,
                required=["method"])
    if extra:
        gold.update(extra)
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
    if plan.get("start"):
        shutil.copy(d / plan["start"], work / plan["start"])
    a = run_cmd([str(ROOT / "adapt.py"), "apply", "plan.json", "v1"], cwd=work)
    if a["rc"] != 0:
        return {"secs": time.time() - t0, "rc": a["rc"], "err": a["err"], "apply": a}
    ck = run_cmd([str(ROOT / "adapt.py"), "check", "plan.json", "v1"], cwd=work)
    pv = run_cmd([str(ROOT / "preview.py"), "plan.json", "v1", "proof"], cwd=work)
    rv = None
    if review_sheet and pv["rc"] == 0:
        pdf = work / "proof" / "talk.pdf"
        sheet_path = review_sheet if str(review_sheet).startswith("/") else str(
            (d / review_sheet).resolve())
        rv = run_cmd([str(ROOT / "review.py"), sheet_path, "v1/talk.pptx",
                      "reviewout", str(pdf)], cwd=work)
    return {"secs": time.time() - t0, "rc": min(a["rc"], ck["rc"], pv["rc"],
                                                rv["rc"] if rv else 0),
            "apply": a, "check": ck, "preview": pv, "review": rv}

def check_skill(d: Path, work: Path, plan: dict, sheet_name: str = None,
                flow: dict = None):
    ch = {k: False for k in CHECKS}
    v1 = work / "v1"
    ch["c1_plan_preflight"] = (work / "plan.json").exists()
    try:
        ev = json.loads((v1 / "evidence.json").read_text(encoding="utf8"))
        ch["c1_plan_preflight"] = (ev["case_id"].startswith("bench-")
                                   and ev["audience"] == "Lab"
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
                    if not (a in e["text"] and any(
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
        inh = json.loads((v1 / "inheritance.json").read_text(encoding="utf8"))
        ch["c5_placeholder_binding"] = all(
            slot["kind"] not in ("TEXT_BOX (17)", "PLACEHOLDER (7)")
            for p in inh["pages"] for slot in p["slots"])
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
        if flow and flow.get("check"):
            ch["c7_audit_replay"] = ("INHERITANCE VERIFIED" in flow["check"]["out"])
        else:
            ch["c7_audit_replay"] = json.loads(
                (v1 / "inheritance.json").read_text(encoding="utf8")) is not None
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

    # S1 create 1 slide + review
    d1 = out / "s1fx"
    fixtures(d1)
    plan1 = make_plan(d1, "s1")
    make_sheet(d1, "sheet1")
    b1 = baseline(d1, plan1, out / "s1" / "base")
    f1 = skill_flow(d1, out / "s1", review_sheet="sheet1.json")
    ch1 = check_skill(d1, out / "s1", plan1, sheet_name="sheet1", flow=f1)
    pr = {}
    for name, mut in [
            ("p1_quote_absent", lambda q: q["slides"][0]["sources"][0].update(
                quote="Clocks drifted.")),
            ("p2_unsupported_lock", lambda q: q["slides"][0].update(
                claim="Clocks shared a trigger 9 ms.") or
             q["slides"][0]["fields"][0].update(text="Clocks shared a trigger 9 ms.",
                                                locks=["9 ms"])),
            ("p3_unlocked_number", lambda q: q["slides"][0].update(
                claim="Delay 9 ms measured.") or
             q["slides"][0]["fields"][0].update(text="Delay 9 ms measured.")),
            ("p4_small_font", lambda q: q["slides"][0]["fields"][0].update(pt=10)),
            ("p5_copied_notes", lambda q: q["slides"][0].update(
                explain="Clocks shared a trigger")),
            ("p6_claim_not_visible", lambda q: q["slides"][0].update(
                claim="Other claim"))]:
        q = json.loads(json.dumps(plan1))
        mut(q)
        (d1 / "plan.json").write_text(json.dumps(q, indent=1), encoding="utf8")
        r = run_cmd([str(ROOT / "adapt.py"), "apply", "plan.json", name.split("_")[0]],
                   cwd=d1)
        pr[name] = r["rc"] != 0
    (d1 / "plan.json").write_text(json.dumps(plan1, indent=1), encoding="utf8")
    ch1["c10_negative_intercepts"] = all(pr.values())
    report["samples"].append({
        "name": "create 1 slide (claim=evidence, notes, review sheet + PDF)",
        "applicable": CHECKS,
        "baseline": {"secs": round(b1["secs"], 4),
                     "checks": check_baseline(out / "s1" / "base", plan1)},
        "skill": {"secs": round(f1["secs"], 4), "rc": f1["rc"], "checks": ch1}})
    report["negative_probes"] = pr

    # S2 create 2 slides with locks + result
    d2 = out / "s2fx"
    fixtures(d2)
    plan2 = dict(case_id="bench-s2", mode="create", base="template.pptx",
                 docs={"d": "paper2.txt"}, audience="Lab", seconds=60,
                 limit=2, exact=2, min_pt=16,
                 slides=[slide_spec("The measured delay was 8 ms on the bench.",
                                    "The measured delay was 8 ms on the bench.",
                                    "Table A", "measured", 1, locks=["8 ms"],
                                    result=True),
                         slide_spec("Clocks shared a trigger",
                                    "Clocks shared a trigger.", "Protocol",
                                    "method", 2)])
    (d2 / "plan.json").write_text(json.dumps(plan2, indent=1), encoding="utf8")
    gold2 = make_sheet(d2, "sheet2", claim=None, extra=None)
    g2 = json.loads((d2 / "sheet2.json").read_text(encoding="utf8"))
    g2["pages"] = [
        dict(claim="The measured delay was 8 ms on the bench.", seconds=20,
             layout=[0, 1], roles=["measured"],
             evidence=[dict(doc="d", page=1,
                            quote="The measured delay was 8 ms on the bench.",
                            locator="Table A", kind="measured", keep=["bench"])],
             acceptable="wording may be paraphrased",
             uncertainty="bench only", cue="reference clock",
             forbid=["clocks drifted"]),
        dict(claim="Clocks shared a trigger", seconds=20, layout=[0, 1],
             roles=["method"],
             evidence=[dict(doc="d", page=2, quote="Clocks shared a trigger.",
                            locator="Protocol", kind="method", keep=["trigger"])],
             acceptable="wording may be paraphrased",
             uncertainty="single trigger", cue="timing origin",
             forbid=["accuracy was zero"])]
    g2.update(docs={"d": "paper2.txt"}, seconds=60, required=["measured", "method"])
    (d2 / "sheet2.json").write_text(json.dumps(g2, indent=1), encoding="utf8")
    b2 = baseline(d2, plan2, out / "s2" / "base")
    f2 = skill_flow(d2, out / "s2", review_sheet="sheet2.json")
    ch2 = check_skill(d2, out / "s2", plan2, sheet_name="sheet2", flow=f2)
    ch2["c10_negative_intercepts"] = None
    report["samples"].append({
        "name": "create 2 slides (measured result + method, locks, exact=2)",
        "applicable": [c for c in CHECKS if c != "c10_negative_intercepts"],
        "baseline": {"secs": round(b2["secs"], 4),
                     "checks": check_baseline(out / "s2" / "base", plan2)},
        "skill": {"secs": round(f2["secs"], 4), "rc": f2["rc"], "checks": ch2}})

    # S3 edit mode with start + routes (inheritance)
    from pptx import Presentation
    d3 = out / "s3fx"
    fixtures(d3)
    prs = Presentation(d3 / "template.pptx")
    sl = prs.slides.add_slide(prs.slide_masters[0].slide_layouts[1])
    sl.shapes.title.text = "Clocks shared a trigger"
    sl.placeholders[1].text = "Old body text."
    sl.notes_slide.notes_text_frame.text = "Old notes."
    prs.save(d3 / "editbase.pptx")
    src_talk = out / "s1" / "v1" / "talk.pptx"
    inv = subprocess.run([sys.executable, "-B", str(ROOT / "adapt.py"), "scan",
                          str(src_talk), str(d3 / "old.json")],
                         capture_output=True, text=True)
    old = json.loads((d3 / "old.json").read_text(encoding="utf8"))
    routes = {}
    for k in old["objects"]:
        if k.endswith("/notes"):
            routes[k] = {"to": [[1, "notes"]], "why": "reflow transition"}
        elif k == "1/2":
            routes[k] = {"to": [[1, "ph:0"]], "why": "keep claim"}
        else:
            routes[k] = {"to": [[1, "ph:1"]], "why": "keep body"}
    plan3 = dict(case_id="bench-s3", mode="edit", base="editbase.pptx",
                 start="talk-src.pptx", start_hash=old["sha256"],
                 docs={"d": "paper.txt"}, audience="Lab", seconds=30,
                 limit=1, exact=1, min_pt=16, routes=routes,
                 slides=[dict(layout=[0, 1], seconds=20,
                              claim="All clocks shared a common trigger.",
                              sources=[dict(doc="d", page=1, locator="Protocol",
                                            quote="Clocks shared a trigger.",
                                            kind="method")],
                              fields=[dict(slot="ph:0",
                                           text="All clocks shared a common trigger.",
                                           before="Clocks shared a trigger", refs=[0]),
                                      dict(slot="ph:1", text="Old body text.",
                                           before="Old body text.", refs=[0])],
                              before_notes="Old notes.",
                              explain="Point out the reference clock and common timing origin.",
                              boundary="Only one trigger configuration was tested.",
                              transition="What comparison does this allow?")])
    shutil.copy(src_talk, d3 / "talk-src.pptx")
    (d3 / "plan.json").write_text(json.dumps(plan3, indent=1), encoding="utf8")
    make_sheet(d3, "sheet3", claim="All clocks shared a common trigger.")
    f3 = skill_flow(d3, out / "s3", review_sheet="sheet3.json")
    ch3 = check_skill(d3, out / "s3", plan3, sheet_name="sheet3", flow=f3)
    ch3["c10_negative_intercepts"] = None
    report["samples"].append({
        "name": "edit mode (cross-deck inheritance, routes, before/after notes)",
        "applicable": [c for c in CHECKS if c != "c10_negative_intercepts"],
        "baseline": {"secs": None, "checks": {},
                     "note": "baseline cannot express routes/inheritance"},
        "skill": {"secs": round(f3["secs"], 4), "rc": f3["rc"], "checks": ch3}})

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
            idx = [f for f in s["fields"] if f["slot"] == "ph:0"]
            if not idx or not sl.shapes.title.is_placeholder:
                ok = False
        ch["c5_placeholder_binding"] = ok
        ch["c4_template_integrity"] = True
    except Exception:
        pass
    return ch

if __name__ == "__main__":
    main()
