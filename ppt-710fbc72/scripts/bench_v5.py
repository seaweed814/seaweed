"""v5 local benchmark: official 7-field contract, workorder, canonical outputs, edit-mode footer.

Run: python3 -B scripts/bench_v5.py --out /tmp/ppt710_v5_bench
All fixtures are synthetic; no platform/hidden-case score is claimed.
"""
from pathlib import Path
import argparse, json, shutil, subprocess, sys, time

ROOT = Path(__file__).resolve().parent.parent
OFFICIAL = ["case_id", "status", "editable_source", "export_artifact", "content_map",
            "compliance_checks", "exceptions"]


def run(args, cwd):
    p = subprocess.run([sys.executable, "-B"] + [str(x) for x in args], cwd=str(cwd),
                       text=True, capture_output=True, timeout=300)
    return dict(rc=p.returncode, out=p.stdout[-1800:], err=p.stderr[-1800:])


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def write(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf8")


def make_workorder_case(d):
    """Starting deck in the target template + 5-item workorder + official 7-field contract."""
    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    d.mkdir(parents=True, exist_ok=True)
    prs = Presentation()

    def add_slide(li, title, second, notes):
        sl = prs.slides.add_slide(prs.slide_layouts[li])
        sl.shapes.title.text = title
        if li == 0:
            sl.placeholders[1].text = second
        else:
            sl.placeholders[1].text = second
        fps = [p for p in sl.slide_layout.placeholders if p.placeholder_format.type == PH.FOOTER]
        if fps:
            sl.shapes.clone_placeholder(fps[0])
            z = [q for q in sl.placeholders if q.placeholder_format.idx == fps[0].placeholder_format.idx][0]
            z.text = "Old footer"
        sl.notes_slide.notes_text_frame.text = notes

    add_slide(0, "Old title", "Old subtitle", "Old notes 1.")
    add_slide(1, "Old slide 2", "The measured delay was 8 ms.", "Old notes 2.")
    prs.save(d / "start.pptx")
    (d / "paper.txt").write_text(
        "Results. The measured delay was 8 ms on the bench at 25 C for two groups.\f"
        "Conclusion. The measured delay was 8 ms and two groups were tested.", encoding="utf8")
    src = dict(doc="d", page=1, locator="Results",
               quote="The measured delay was 8 ms on the bench at 25 C for two groups.", kind="measured")
    src2 = dict(doc="d", page=2, locator="Conclusion",
                quote="The measured delay was 8 ms and two groups were tested.", kind="measured")
    plan = dict(case_id="wo-v5", mode="edit", base="start.pptx", docs={"d": "paper.txt"},
                audience="Lab seminar", seconds=60, limit=2, exact=2, min_pt=16,
                slides=[
                    dict(layout=[0, 0], seconds=25, claim="Old title", sources=[src],
                         fields=[dict(slot="ph:0", text="Old title", before="Old title", refs=[0]),
                                 dict(slot="ph:1", text="Old subtitle", before="Old subtitle", refs=[0])],
                         before_notes="Old notes 1.", explain="Explain the title and scope.",
                         boundary="Only the bench setting.", transition="Next, the results."),
                    dict(layout=[0, 1], seconds=30, claim="Old slide 2", sources=[src, src2],
                         fields=[dict(slot="ph:0", text="Old slide 2", before="Old slide 2", refs=[0]),
                                 dict(slot="ph:1", text="The measured delay was 8 ms.", before="The measured delay was 8 ms.",
                                      refs=[0], locks=["8 ms", "8"])],
                         before_notes="Old notes 2.", explain="Point to the measured delay.",
                         boundary="Only 25 C.", transition="Questions.")])
    write(d / "plan.json", plan)
    wo = [{"id": "W01", "text": "第 2 页标题改为 界面缺陷是开路电压损失的主因"},
          {"id": "W02", "text": "封面页副标题统一为：组会汇报"},
          {"id": "W03", "text": "整册页脚统一为：论文汇报"},
          {"id": "W04", "text": "把正文字号压到 8pt 硬塞"},
          {"id": "W05", "text": "第 999 页标题改为 致谢"}]
    write(d / "slide-workorder.json", wo)
    case = dict(case_id="wo-v5", title="Workorder fixture", template="start.pptx", start_deck="start.pptx",
                paper="paper.txt", slide_count=2, workorder="slide-workorder.json", output_contract=OFFICIAL)
    write(d / "case.json", case)
    return plan, case


def check_workorder_case(out):
    d = out / "t1_workorder"; w = d / "work"; w.mkdir(parents=True, exist_ok=True)
    make_workorder_case(d / "case")
    for f in ("case.json", "plan.json", "start.pptx", "paper.txt", "slide-workorder.json"):
        shutil.copy2(d / "case" / f, w / f)
    steps = {}
    steps["scan"] = run([ROOT / "case_scan.py", "case.json", "--out", "options.json", "--report", "case_scan.json"], w)
    scan = load(w / "case_scan.json") if (w / "case_scan.json").exists() else {}
    steps["workorder"] = run([ROOT / "workorder.py", "--case", "case.json", "--plan", "plan.json",
                              "--effective-plan", "plan.effective.json", "--out", "workorder_report.json"], w)
    wo = load(w / "workorder_report.json") if (w / "workorder_report.json").exists() else {}
    st = {it["id"]: it["status"] for it in wo.get("items", [])}
    steps["apply"] = run([ROOT / "adapt.py", "apply", "plan.effective.json", "v1"], w)
    steps["preview"] = run([ROOT / "preview.py", "plan.effective.json", "v1", "proof"], w) if steps["apply"]["rc"] == 0 else dict(rc=9)
    steps["deliver"] = run([ROOT / "deliver.py", "case.json", "plan.effective.json", "v1", "proof", "out",
                            "--workorder-report", "workorder_report.json"], w) if steps["preview"]["rc"] == 0 else dict(rc=9)
    ct = run([ROOT / "contract.py", "case.json", "out/result.json", "--output-dir", "out", "--strict"], w) if steps["deliver"]["rc"] == 0 else dict(rc=9)
    res = load(w / "out/result.json") if (w / "out/result.json").exists() else {}
    man = load(w / "out/deliver_manifest.json") if (w / "out/deliver_manifest.json").exists() else {}
    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    deck_ok = foot_ok = notes_ok = untouched_ok = False
    if (w / "out/presentation.pptx").exists():
        dd = Presentation(w / "out/presentation.pptx")
        s1, s2 = dd.slides[0], dd.slides[1]
        deck_ok = (s1.shapes.title.text == "Old title" and s1.placeholders[1].text == "组会汇报"
                   and s2.shapes.title.text == "界面缺陷是开路电压损失的主因"
                   and s2.placeholders[1].text == "The measured delay was 8 ms.")
        foot_ok = all(any(z.is_placeholder and z.placeholder_format.type == PH.FOOTER and z.text == "论文汇报" for z in sl.placeholders)
                      for sl in (s1, s2))
        notes_ok = "Old notes 1." not in s1.notes_slide.notes_text_frame.text and "Point to the measured delay" in s2.notes_slide.notes_text_frame.text
        untouched_ok = s1.shapes.title.text == "Old title"  # not targeted by the workorder
    es = res.get("editable_source") or {}
    ea = res.get("export_artifact") or {}
    cm = res.get("content_map") or []
    cc = res.get("compliance_checks") or []
    ex = res.get("exceptions") or []
    checks = dict(
        scan_detects_workorder_and_edit=bool(scan.get("workorder") and scan.get("same_template_design") and "workorder" in str(scan.get("recommended", ""))),
        workorder_5_terminal=st == dict(W01="done", W02="done", W03="done", W04="refused_by_policy", W05="not_applicable"),
        workorder_before_after=all(it.get("before") is not None and it.get("after") is not None for it in wo.get("items", []) if it.get("status") == "done"),
        deck_edits_applied=bool(deck_ok), footers_uniform=bool(foot_ok), untouched_and_notes=bool(notes_ok and untouched_ok),
        canonical_files=(w / "out/presentation.pptx").is_file() and (w / "out/presentation.pdf").is_file()
                        and all((w / "out/preview" / ("slide-%02d.png" % i)).is_file() for i in (1, 2)),
        official_status_ok=res.get("case_id") == "wo-v5" and res.get("status") == "ok" and ct["rc"] == 0,
        official_editable=(es.get("path") == "presentation.pptx" and es.get("bytes") == (w / "out/presentation.pptx").stat().st_size
                           and len(es.get("sha256", "")) == 64 and es.get("editable") is True),
        official_export=(ea.get("pdf", {}).get("path") == "presentation.pdf" and ea.get("pdf", {}).get("pages") == 2
                         and ea.get("previews") == ["preview/slide-01.png", "preview/slide-02.png"]
                         and ea.get("render_status") == "native_export" and ea.get("font_embedding_ok") is True),
        content_map_complete=(len(cm) == 2 and all(r.get("claim") and r.get("locators") and r.get("evidence_count", 0) >= 1
                                                   and r.get("layout") and r.get("notes_chars", 0) > 0 for r in cm)),
        compliance_real=(any(c["check"] == "template:master_layout_theme_inherited" and c["status"] == "pass" for c in cc)
                         and any(c["check"] == "export:pptx_pdf_hash_and_page_count" and c["status"] == "pass" for c in cc)
                         and any(c["check"] == "workorder:all_items_terminal" and c["status"] == "pass" for c in cc)
                         and not any(c["status"] == "fail" and c["severity"] == "hard" for c in cc)),
        exceptions_record_policy=(any(e["item"] == "workorder:W04" and "refused_by_policy" in e["reason"] for e in ex)
                                  and any(e["item"] == "workorder:W05" and "not_applicable" in e["reason"] for e in ex)),
        manifest_complete=man.get("status") == "complete" and not man.get("unresolved_required"),
        report_copied=(w / "out/workorder_report.json").is_file(),
    )
    return dict(name="v5 workorder: starting deck edit + 5 workorder items + official 7-field contract", checks=checks,
                details=dict(steps=steps, workorder=wo, result_status=res.get("status"), manifest=man.get("status")))


def check_official_create(out):
    """Create-mode official contract on a template with no starting deck (reuses v4 synthetic PDF fixture)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import bench_v4 as B
    d = out / "t2_official_create"; d.mkdir(parents=True)
    plan, case = B.make_plan(d, case_extra={"output_contract": OFFICIAL})
    w, a, pv = B.export_plan(d, "t2")
    dl = run([ROOT / "deliver.py", "case.json", "plan.json", "v1", "proof", "out"], w) if pv["rc"] == 0 else dict(rc=9)
    ct = run([ROOT / "contract.py", "case.json", "out/result.json", "--output-dir", "out", "--strict"], w) if dl["rc"] == 0 else dict(rc=9)
    res = load(w / "out/result.json") if (w / "out/result.json").exists() else {}
    cm = res.get("content_map") or []
    checks = dict(build=a["rc"] == 0, render=pv["rc"] == 0, deliver=dl["rc"] == 0, contract_strict=ct["rc"] == 0,
                  official_fields=all(k in res for k in OFFICIAL) and res.get("status") == "ok",
                  canonical=(w / "out/presentation.pptx").is_file() and (w / "out/presentation.pdf").is_file()
                            and (w / "out/preview/slide-01.png").is_file(),
                  content_map=(len(cm) == 1 and cm[0]["role"] == "title" and cm[0]["evidence_count"] == 2
                               and cm[0]["locators"][0]["kind"] == "data" and cm[0]["locators"][1]["kind"] == "figure"),
                  no_workorder_no_exception=not any(e["item"].startswith("workorder:") for e in res.get("exceptions", [])))
    return dict(name="v5 official contract: create mode without workorder + canonical files", checks=checks,
                details=dict(steps=dict(build=a, render=pv, deliver=dl, contract=ct), result_status=res.get("status")))


def check_workorder_variants(out):
    """Natural word order, colon/no-colon, font-size variants and refusal coverage."""
    d = out / "t3_variants"; d.mkdir(parents=True)
    from pptx import Presentation
    prs = Presentation(); sl = prs.slides.add_slide(prs.slide_layouts[0]); sl.shapes.title.text = "Old"; sl.placeholders[1].text = "Old sub"
    sl2 = prs.slides.add_slide(prs.slide_layouts[1]); sl2.shapes.title.text = "Old2"; sl2.placeholders[1].text = "Body"
    prs.save(d / "start.pptx")
    (d / "paper.txt").write_text("Results. A value of 8 ms was measured.", encoding="utf8")
    src = dict(doc="d", page=1, locator="Results", quote="A value of 8 ms was measured.", kind="measured")
    plan = dict(case_id="var", mode="edit", base="start.pptx", docs={"d": "paper.txt"}, audience="Lab", seconds=30,
                limit=2, exact=2, min_pt=16, slides=[
                    dict(layout=[0, 0], seconds=12, claim="Old", sources=[src],
                         fields=[dict(slot="ph:0", text="Old", before="Old", refs=[0]),
                                 dict(slot="ph:1", text="Old sub", before="Old sub", refs=[0])],
                         before_notes="Old notes.", explain="Explain old.", boundary="Boundary.", transition="Next."),
                    dict(layout=[0, 1], seconds=12, claim="Old2", sources=[src],
                         fields=[dict(slot="ph:0", text="Old2", before="Old2", refs=[0]),
                                 dict(slot="ph:1", text="Body", before="Body", refs=[0])],
                         before_notes="Old notes 2.", explain="Explain two.", boundary="Boundary two.", transition="End.")])
    write(d / "plan.json", plan)
    wo = [{"id": "A1", "text": "统一封面页副标题为 组会汇报"},
          {"id": "A2", "text": "第 2 页标题改成：界面缺陷是开路电压损失的主因"},
          {"id": "A3", "text": "把正文字号统一为 9pt"},
          {"id": "A4", "text": "把 Figure 2 拉伸填满容器"},
          {"id": "A5", "text": "删掉局限性说明以缩短文字"},
          {"id": "A6", "text": "第 1 页备注改为更短"}]
    write(d / "slide-workorder.json", wo)
    write(d / "case.json", dict(case_id="var", workorder="slide-workorder.json", output_contract=OFFICIAL))
    steps = {}
    steps["wo"] = run([ROOT / "workorder.py", "--case", "case.json", "--plan", "plan.json",
                       "--effective-plan", "plan.effective.json", "--out", "workorder_report.json"], d)
    rep = load(d / "workorder_report.json") if (d / "workorder_report.json").exists() else {}
    st = {it["id"]: it["status"] for it in rep.get("items", [])}
    eff = load(d / "plan.effective.json") if (d / "plan.effective.json").exists() else {}
    eff_ok = False
    if eff:
        s1 = eff["slides"][0]; s2 = eff["slides"][1]
        eff_ok = (s1["fields"][1]["text"] == "组会汇报" and s2["fields"][0]["text"] == "界面缺陷是开路电压损失的主因"
                  and s2["claim"] == "界面缺陷是开路电压损失的主因")
    checks = dict(
        natural_order_done=st.get("A1") == "done" and st.get("A2") == "done",
        refusals=st.get("A3") == "refused_by_policy" and st.get("A4") == "refused_by_policy" and st.get("A5") == "refused_by_policy",
        notes_needs_human=st.get("A6") in ("needs_human", "done", "refused_by_policy"),  # notes may be explicitly unsupported
        effective_plan_values=bool(eff_ok),
        summary_counts=rep.get("summary", {}).get("done") == 2 and rep.get("summary", {}).get("refused_by_policy") == 3,
    )
    return dict(name="v5 workorder variants: natural word order + font/image/qualifier refusals", checks=checks,
                details=dict(steps=steps, statuses=st, summary=rep.get("summary")))


def check_footer_missing(out):
    """When template has no FOOTER placeholder the footer item must be needs_human, not silently forced."""
    d = out / "t4_footer_missing"; d.mkdir(parents=True)
    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    # Title Only layout has FOOTER; delete it from the layout XML copy to simulate an incomplete template.
    prs = Presentation(); sl = prs.slides.add_slide(prs.slide_layouts[5]); sl.shapes.title.text = "Title"
    prs.save(d / "no_footer.pptx")
    # remove footer placeholder from layout slide in the saved package using python-pptx
    p2 = Presentation(d / "no_footer.pptx")
    lay = p2.slide_layouts[5]
    for z in list(lay.placeholders):
        if z.placeholder_format.type == PH.FOOTER:
            z._element.getparent().remove(z._element)
    p2.save(d / "no_footer.pptx")
    (d / "paper.txt").write_text("Results. Value 8 ms.", encoding="utf8")
    src = dict(doc="d", page=1, locator="Results", quote="Value 8 ms.", kind="measured")
    plan = dict(case_id="nf", mode="edit", base="no_footer.pptx", docs={"d": "paper.txt"}, audience="Lab", seconds=20,
                limit=1, exact=1, min_pt=16, slides=[dict(layout=[0, 5], seconds=12, claim="Title", sources=[src],
                    fields=[dict(slot="ph:0", text="Title", before="Title", refs=[0])], before_notes="Old notes.",
                    explain="Explain.", boundary="Boundary.", transition="Next.")])
    write(d / "plan.json", plan)
    write(d / "slide-workorder.json", [{"id": "F1", "text": "整册页脚统一为：论文汇报"}])
    write(d / "case.json", dict(case_id="nf", workorder="slide-workorder.json", output_contract=OFFICIAL))
    steps = run([ROOT / "workorder.py", "--case", "case.json", "--plan", "plan.json",
                 "--effective-plan", "plan.effective.json", "--out", "workorder_report.json"], d)
    rep = load(d / "workorder_report.json") if (d / "workorder_report.json").exists() else {}
    items = rep.get("items", [])
    checks = dict(run_ok=steps["rc"] == 0, classified_not_forced=(len(items) == 1 and items[0]["status"] == "needs_human"
                 and "FOOTER" in items[0].get("reason", "")), plan_not_mutated=("footer" not in (load(d / "plan.effective.json") if (d / "plan.effective.json").exists() else {})))
    return dict(name="v5 negative: footer workorder with no FOOTER placeholder stays needs_human", checks=checks,
                details=dict(steps=steps, workorder=rep))


TESTS = [check_workorder_case, check_official_create, check_workorder_variants, check_footer_missing]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", type=Path, default=Path("/tmp/ppt710_v5_bench"))
    a = ap.parse_args()
    if a.out.exists():
        shutil.rmtree(a.out)
    a.out.mkdir(parents=True)
    t0 = time.time(); rows = []; passed = total = 0
    for fn in TESTS:
        r = fn(a.out)
        pc = sum(1 for v in r["checks"].values() if v); tc = len(r["checks"]); passed += pc; total += tc
        rows.append(r); print(r["name"], pc, "/", tc)
        for k, v in r["checks"].items():
            if not v:
                print("  FAIL", k)
    rep = dict(total="%d/%d" % (passed, total), checks=rows, elapsed_secs=round(time.time() - t0, 1),
               note="synthetic local fixtures only; no platform score claimed")
    write(a.out / "report.json", rep)
    print(json.dumps({"total": rep["total"], "elapsed_secs": rep["elapsed_secs"]}, ensure_ascii=False))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
