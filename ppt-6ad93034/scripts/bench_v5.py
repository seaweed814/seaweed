#!/usr/bin/env python3
"""v5 local regression checks: paragraph-span rewrite, native chart creation,
PDF figure candidates, scaffold title+body, append mode and result contract.
Run: python3 -B scripts/bench_v5.py --out <dir>
No model calls; uses python-pptx/PyMuPDF/Pillow/LibreOffice already in the image.
"""
import argparse, json, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import deck, revise, contract

def run(args, cwd=None, timeout=180):
    r = subprocess.run([str(x) for x in args], cwd=cwd, text=True, capture_output=True, timeout=timeout)
    return {"rc": r.returncode, "out": r.stdout[-1200:], "err": r.stderr[-1200:]}

def save(p, obj):
    p.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf8")

def para_fixture(d):
    from pptx import Presentation
    from pptx.util import Pt
    d.mkdir(parents=True, exist_ok=True)
    prs = Presentation()
    sl = prs.slides.add_slide(prs.slide_layouts[1])
    sl.shapes.title.text = "Bench test"
    body = sl.placeholders[1]
    tf = body.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    for txt, bold in (("The measured delay was ", False), ("8 ms", True), (" on the bench.", False)):
        r = p.add_run(); r.text = txt; r.font.bold = bold
    sl.notes_slide.notes_text_frame.text = "Point to the reference clock."
    prs.save(d / "initial.pptx")
    (d / "source.txt").write_text("Table A. The measured delay was 8 ms on the bench.", encoding="utf8")

def make_request(d, para_idx, before, after, shape=2, **extra):
    ch = {"page": 1, "area": "slide", "shape": shape, "para": para_idx, "before": before,
          "after": after, "why": "rewrite paragraph spanning runs", "retain": ["on the bench"],
          "refs": [0], "locks": ["8 ms"], "result": True}
    ch.update(extra)
    return {"case_id": "bench-v5-para", "round": "p1", "base_sha256": deck.hashfile(d / "initial.pptx"),
            "docs": {"paper": "source.txt"}, "audience": "reviewers", "limit": 1, "seconds": 45,
            "pages": [{"page": 1, "role": "result", "claim": "Bench test", "seconds": 35,
                       "boundary": "Only the bench was tested.",
                       "sources": [{"doc": "paper", "page": 1, "locator": "Table A", "kind": "measured",
                                    "quote": "The measured delay was 8 ms on the bench."}]}],
            "changes": [ch]}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="/tmp/ppt6_bench_v5")
    out = Path(ap.parse_args().out).resolve(); out.mkdir(parents=True, exist_ok=True)
    checks = {}

    # A. multi-run paragraph rewrite + formatting + notes + restore
    da = out / "para"; para_fixture(da)
    scan = revise.targets(da / "initial.pptx")
    tid = next(t for t in scan["targets"] if t["area"] == "slide" and any("8 ms" in x for x in t["runs"]))
    body_text = "".join(tid["runs"]); pidx = tid["paras"][0]["para"]
    after = "Delay on the bench was 8 ms."
    save(da / "request.json", make_request(da, pidx, body_text, after, shape=tid["shape"]))
    ra = run([sys.executable, ROOT / "revise.py", "apply", "request.json", "initial.pptx", "r1"], cwd=da)
    ok = ra["rc"] == 0
    if ok:
        rv = run([sys.executable, ROOT / "revise.py", "verify", "request.json", "r1"], cwd=da)
        from pptx import Presentation
        prs = Presentation(da / "r1" / "talk.pptx"); sl = prs.slides[0]
        body = next(sh for sh in sl.placeholders if sh.has_text_frame and "Delay" in sh.text_frame.text)
        para = body.text_frame.paragraphs[0]
        runs = [r.text for r in para.runs]
        notes = sl.notes_slide.notes_text_frame.text
        diff = json.loads((da / "r1" / "diff.json").read_text(encoding="utf8"))
        c = diff["pages"][0]["changes"][0]
        ok = (rv["rc"] == 0 and "".join(runs) == after and len(runs) >= 2 and runs[1:] == [""] * (len(runs) - 1)
              and para.runs[0].font.bold in (False, None) and "on the bench" in para.text
              and notes == "Point to the reference clock." and notes not in para.text
              and c.get("para") == pidx and c.get("before") == body_text and c.get("after") == after)
        rr = run([sys.executable, ROOT / "revise.py", "restore", "r1", "restored.pptx"], cwd=da)
        ok = ok and rr["rc"] == 0 and deck.hashfile(da / "restored.pptx") == deck.hashfile(da / "initial.pptx")
    checks["a1_para_rewrite_apply_verify_restore"] = bool(ok)

    # B. whole-paragraph negatives: wrong before, mixed run+para, paragraph not in span
    db = out / "paraneg"; para_fixture(db)
    scanb = revise.targets(db / "initial.pptx")
    tb = next(t for t in scanb["targets"] if t["area"] == "slide" and any("8 ms" in x for x in t["runs"]))
    pidx = tb["paras"][0]["para"]; btxt = "".join(tb["runs"])
    neg = []
    for name, make in (
        ("wrong_before", lambda: make_request(db, pidx, "not the paragraph", "Delay on the bench was 8 ms.", shape=tb["shape"])),
        ("mixed_run_para", lambda: make_request(db, pidx, btxt, "Delay on the bench was 8 ms.", shape=tb["shape"])),
    ):
        dd = db / name; dd.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(db / "initial.pptx", dd / "initial.pptx"); shutil.copyfile(db / "source.txt", dd / "source.txt")
        req = make()
        if name == "mixed_run_para":
            req["changes"].append({"page": 1, "area": "slide", "shape": tb["shape"], "run": 0,
                                   "before": tb["runs"][0], "after": "The measured delay was 9 ms.",
                                   "why": "mixed", "refs": [0], "locks": ["9 ms"], "result": True})
        save(dd / "request.json", req)
        rn = run([sys.executable, ROOT / "revise.py", "apply", "request.json", "initial.pptx", "out"], cwd=dd)
        neg.append(rn["rc"] != 0 and not (dd / "out").exists())
    checks["a2_negative_before_and_mixed_rejected"] = all(neg)

    # C. native editable chart from substantial CSV + readback + evidence
    dc = out / "chart"; dc.mkdir(parents=True, exist_ok=True)
    from pptx import Presentation
    from pptx.util import Inches
    Presentation().save(dc / "template.pptx")
    (dc / "paper.txt").write_text("Figure 1. Tumour growth across three doses. Control, 5 mg and 10 mg.", encoding="utf8")
    (dc / "chart1.csv").write_text("Dose,Control,Treated\n0 mg,12.5,11.0\n5 mg,18.0,10.5\n10 mg,25.5,9.0\n", encoding="utf8")
    plan = {"case_id": "bench-v5-chart", "audience": "reviewers", "mode": "create", "base": "template.pptx",
            "docs": {"paper": "paper.txt"}, "limit": 2, "exact": 1, "seconds": 60, "min_pt": 18,
            "slides": [{"layout": [0, 3], "role": "result", "seconds": 60,
                        "claim": "Tumour growth differs across three doses.",
                        "sources": [{"doc": "paper", "page": 1, "locator": "Figure 1", "kind": "measured",
                                     "quote": "Figure 1. Tumour growth across three doses."}],
                        "fields": [{"slot": "ph:0", "text": "Tumour growth differs across three doses.", "refs": [0], "locks": ["three"], "result": False},
                                   {"slot": "ph:2", "text": "Figure 1. Tumour growth across three doses.", "refs": [0], "locks": ["Figure 1"], "result": False}],
                        "chart": {"slot": "ph:1", "kind": "column", "data": "chart1.csv", "title": "Tumour growth across three doses",
                                  "x_title": "Dose", "y_title": "Tumour size (mm)", "source": "Figure 1",
                                  "caption": "Figure 1. Tumour growth across three doses.", "refs": [0]},
                        "explain": "Point to the three dose groups.", "boundary": "Animal study only.", "transition": "Next, mechanism."}]}
    save(dc / "plan.json", plan)
    rc = run([sys.executable, ROOT / "deck.py", "build", "plan.json", "out1"], cwd=dc)
    okc = rc["rc"] == 0
    if okc:
        vc = run([sys.executable, ROOT / "deck.py", "verify", "plan.json", "out1"], cwd=dc)
        ev = json.loads((dc / "out1" / "evidence.json").read_text(encoding="utf8"))
        ch = (ev.get("slides") or [{}])[0].get("chart")
        from pptx import Presentation as P2
        prs = P2(dc / "out1" / "talk.pptx")
        charts = [sh.chart for sh in prs.slides[0].shapes if sh.has_chart]
        cats = [str(c) for c in charts[0].plots[0].categories] if charts else []
        vals = [[float(v) for v in s.values] for s in charts[0].series] if charts else []
        names = [s.name for s in charts[0].series] if charts else []
        okc = (vc["rc"] == 0 and ch and ch.get("data_file") == "chart1.csv" and ch.get("source") == "Figure 1"
               and len(charts) == 1 and cats == ["0 mg", "5 mg", "10 mg"]
               and names == ["Control", "Treated"] and vals == [[12.5, 18.0, 25.5], [11.0, 10.5, 9.0]])
        save(dc / "result.json", {"case_id": "bench-v5-chart", "deck": "out1/talk.pptx", "slides": "delivery/slides.json"})
        re_ = run([sys.executable, ROOT / "deck.py", "export", "plan.json", "out1", "delivery", "result.json"], cwd=dc)
        okc = okc and re_["rc"] == 0 and (dc / "delivery" / "slides.json").exists() \
            and json.loads((dc / "delivery" / "slides.json").read_text(encoding="utf8"))["slides"][0].get("role") == "result"
    checks["b1_native_chart_build_verify_export"] = bool(okc)
    bad_chart = 0
    for nm, mut in (("missing_data", lambda q: q["slides"][0]["chart"].update(data="nope.csv")),
                    ("missing_caption_field", lambda q: q["slides"][0]["fields"].pop(1))):
        dd = out / ("chart_" + nm); shutil.copytree(dc, dd, dirs_exist_ok=True)
        q = json.loads((dd / "plan.json").read_text(encoding="utf8")); mut(q); save(dd / "plan.json", q)
        rr = run([sys.executable, ROOT / "deck.py", "build", "plan.json", "outbad"], cwd=dd)
        bad_chart += int(rr["rc"] != 0 and not (dd / "outbad").exists())
    checks["b2_chart_negative_rejected"] = bad_chart == 2

    # D. PDF figure candidates (raster above caption) with preview
    dd = out / "fig"; dd.mkdir(parents=True, exist_ok=True)
    import pymupdf
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (800, 300), "white"); dr = ImageDraw.Draw(img)
    dr.rectangle([20, 20, 780, 280], fill=(210, 225, 240), outline="black", width=3)
    dr.line([40, 260, 760, 40], fill="red", width=6); img.save(dd / "fig.png")
    doc = pymupdf.open(); pg = doc.new_page(width=595, height=842)
    pg.insert_text((72, 90), "Results. Tumour growth in three dose groups.", fontsize=11)
    pg.insert_image(pymupdf.Rect(72, 140, 523, 360), filename=str(dd / "fig.png"))
    pg.insert_text((72, 390), "Figure 1. Tumour growth across three doses.", fontsize=10)
    doc.save(dd / "paper.pdf"); doc.close()
    rf = run([sys.executable, ROOT / "deck.py", "figmap", "paper.pdf", "figmap.json", "previews"], cwd=dd)
    okf = rf["rc"] == 0 and (dd / "figmap.json").exists()
    if okf:
        fm = json.loads((dd / "figmap.json").read_text(encoding="utf8"))
        f0 = fm["figures"][0] if fm.get("figures") else {}
        okf = (fm.get("figure_count") == 1 and fm.get("pages") == 1 and f0.get("label") == "Figure 1"
               and f0.get("method", "").startswith("raster_image_above") and f0.get("confidence") == "high"
               and f0["rect"][2] - f0["rect"][0] > 400 and f0["rect"][3] - f0["rect"][1] > 150
               and (dd / "previews" / f0.get("preview", "none")).exists()
               and fm.get("status") == "candidates_require_visual_confirmation")
    checks["c1_figmap_raster_above"] = bool(okf)

    # E. scaffold title + body slots from a layout-aware template
    de = out / "scaffold"; de.mkdir(parents=True, exist_ok=True)
    Presentation().save(de / "tpl.pptx")
    (de / "paper.txt").write_text(
        "We ran 12 trials. Fig. 2 shows accuracy improved from 81.3% to 92.5%. This suggests the calibration helped.\n\f"
        "Table 1 lists the hyper-parameters, and the learning rate was fixed at 0.001 plus the batch size was 32 for every run. The runtime decreased by 3.2 s per epoch; memory stayed at 4 GB.",
        encoding="utf8")
    run([sys.executable, ROOT / "deck.py", "index", "paper.txt", "pages.json"], cwd=de)
    run([sys.executable, ROOT / "deck.py", "inspect", "tpl.pptx", "layouts.json"], cwd=de)
    save(de / "options.json", {"case_id": "bench-v5-scaffold", "audience": "reviewers", "doc": "pilot",
                              "doc_file": "paper.txt", "base": "tpl.pptx", "limit": 2, "seconds": 60,
                              "min_pt": 18, "layouts": "layouts.json"})
    rsc = run([sys.executable, ROOT / "deck.py", "scaffold", "pages.json", "options.json", "scaffold.json"], cwd=de)
    oks = rsc["rc"] == 0 and (de / "scaffold.json").exists()
    if oks:
        sc = json.loads((de / "scaffold.json").read_text(encoding="utf8"))
        multi = [s for s in sc["slides"] if any(f["slot"] == "ph:1" for f in s["fields"])]
        oks = (len(sc["slides"]) == 2 and len(multi) >= 1 and all(f["slot"] in ("ph:0", "ph:1") for s in multi for f in s["fields"]))
        if multi:
            f0 = next(f for f in multi[0]["fields"] if f["slot"] == "ph:0")["text"]
            f1 = next(f for f in multi[0]["fields"] if f["slot"] == "ph:1")["text"]
            oks = oks and f0 == multi[0]["claim"] and f1 != f0 and len(f1) >= len(f0) and multi[0]["claim"] in " ".join(f1.split())
        rb = run([sys.executable, ROOT / "deck.py", "build", "scaffold.json", "out1"], cwd=de)
        oks = oks and rb["rc"] == 0 and (de / "out1" / "talk.pptx").exists()
    checks["d1_scaffold_title_and_body"] = bool(oks)

    # F. append mode preserves an existing template sample slide/notes
    df = out / "append"; df.mkdir(parents=True, exist_ok=True)
    prs = Presentation(); s0 = prs.slides.add_slide(prs.slide_layouts[0])
    s0.shapes.title.text = "Cover sample"; s0.placeholders[1].text = "Keep me"
    s0.notes_slide.notes_text_frame.text = "Cover note"; prs.save(df / "tpl_sample.pptx")
    (df / "paper.txt").write_text("The mean growth was 12.5, 18.0 and 25.5 mm at day 14.", encoding="utf8")
    planf = {"case_id": "bench-v5-append", "audience": "students", "mode": "append", "base": "tpl_sample.pptx",
             "docs": {"paper": "paper.txt"}, "limit": 3, "exact": 2, "seconds": 120, "min_pt": 18,
             "slides": [{"layout": [0, 1], "seconds": 60,
                         "claim": "The mean growth was 12.5 and 18.0 mm.",
                         "sources": [{"doc": "paper", "page": 1, "locator": "12.5", "kind": "measured",
                                      "quote": "The mean growth was 12.5, 18.0 and 25.5 mm at day 14."}],
                         "fields": [{"slot": "ph:0", "text": "The mean growth was 12.5 and 18.0 mm.", "refs": [0], "locks": ["12.5", "18.0"], "result": True},
                                    {"slot": "ph:1", "text": "The mean growth was 12.5, 18.0 and 25.5 mm at day 14.", "refs": [0], "locks": ["12.5", "18.0", "25.5", "14"], "result": True}],
                         "explain": "Point to day 14.", "boundary": "Day 14 only.", "transition": "Next."}]}
    save(df / "plan.json", planf)
    rfa = run([sys.executable, ROOT / "deck.py", "build", "plan.json", "out1"], cwd=df)
    okap = rfa["rc"] == 0
    if okap:
        rva = run([sys.executable, ROOT / "deck.py", "verify", "plan.json", "out1"], cwd=df)
        ev = json.loads((df / "out1" / "evidence.json").read_text(encoding="utf8"))
        prs = Presentation(df / "out1" / "talk.pptx")
        okap = (rva["rc"] == 0 and len(prs.slides) == 2 and prs.slides[0].shapes.title.text == "Cover sample"
                and prs.slides[0].notes_slide.notes_text_frame.text == "Cover note"
                and prs.slides[1].shapes.title.text == "The mean growth was 12.5 and 18.0 mm."
                and ev.get("base_pages") == 1 and [x["slide"] for x in ev.get("slides", [])] == [2])
    checks["e1_append_preserves_template"] = bool(okap)

    # G. result contract checker
    dg = out / "contract"; dg.mkdir(parents=True, exist_ok=True)
    (dg / "talk.pptx").write_bytes(b"placeholder"); (dg / "slides.json").write_text("{}", encoding="utf8")
    save(dg / "case.json", {"case_id": "contract-case", "output_contract": {"required": ["deck", "slides", "summary"],
         "properties": {"deck": {"type": "string"}, "slides": {"type": "string"}, "summary": {"type": "string"}}}})
    save(dg / "good.json", {"case_id": "contract-case", "deck": "talk.pptx", "slides": "slides.json", "summary": "ok"})
    rg = run([sys.executable, ROOT / "contract.py", "case.json", "good.json", "--output-dir", str(dg), "--report", "rep.json"], cwd=dg)
    bad = 0
    for nm, obj in (("missing", {"case_id": "contract-case", "deck": "talk.pptx", "slides": "slides.json"}),
                    ("wrong_type", {"case_id": "contract-case", "deck": ["talk.pptx"], "slides": "slides.json", "summary": "ok"}),
                    ("missing_file", {"case_id": "contract-case", "deck": "absent.pptx", "slides": "slides.json", "summary": "ok"})):
        save(dg / (nm + ".json"), obj)
        rn = run([sys.executable, ROOT / "contract.py", "case.json", nm + ".json", "--output-dir", str(dg)], cwd=dg)
        bad += int(rn["rc"] != 0)
    (dg / "nan.json").write_text('{"case_id":"contract-case","deck":"talk.pptx","slides":"slides.json","summary":NaN}', encoding="utf8")
    rn = run([sys.executable, ROOT / "contract.py", "case.json", "nan.json", "--output-dir", str(dg)], cwd=dg)
    bad += int(rn["rc"] != 0)
    checks["f1_contract_checks"] = bool(rg["rc"] == 0 and bad == 4)

    checks["pass"] = sum(1 for v in checks.values() if v); checks["total"] = len(checks) - 1
    save(out / "bench_v5_report.json", checks)
    print(json.dumps(checks, ensure_ascii=False))
    return 0 if checks["pass"] == checks["total"] else 1

if __name__ == "__main__":
    sys.exit(main())
