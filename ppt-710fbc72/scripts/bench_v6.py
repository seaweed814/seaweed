"""v6 local benchmark: semantic contract alias coverage + traceability artifacts.

Run: python3 -B scripts/bench_v6.py --out /tmp/ppt710_v6_bench
All fixtures are synthetic; no platform/hidden-case score is claimed.
"""
from pathlib import Path
import argparse, json, shutil, subprocess, sys, time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

SEMANTIC = ["case_id", "status", "presentation", "rendered_pdf", "slide_previews",
            "speaker_notes", "evidence_mapping", "slide_plan", "template", "audit",
            "logs", "result_metadata", "provenance", "change_records", "mainline",
            "slide_diff", "gold"]


def run(args, cwd):
    p = subprocess.run([sys.executable, "-B"] + [str(x) for x in args], cwd=str(cwd),
                       text=True, capture_output=True, timeout=300)
    return dict(rc=p.returncode, out=p.stdout[-1800:], err=p.stderr[-1800:])


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def write(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf8")


def check_semantic(out):
    """Create-mode build + semantic (Sulv-yi style) output_contract keys."""
    import bench_v4 as B
    d = out / "t1_semantic"; d.mkdir(parents=True)
    plan, case = B.make_plan(d, case_extra={"output_contract": SEMANTIC})
    w, a, pv = B.export_plan(d, "t1")
    gold = dict(template="template.pptx", docs={"d": "paper.pdf"}, seconds=60, required=["result"],
                pages=[dict(claim="Delay was 8 ms", seconds=30, layout=[0, 8], roles=["result"],
                            evidence=[dict(doc="d", page=1, locator="Results",
                                           quote="The measured delay was 8 ms on the bench at 25 C for two groups.",
                                           kind="measured", keep=["8 ms"])],
                            acceptable="Equivalent wording allowed", uncertainty="Only 25 C",
                            cue="two-group", forbid=[])])
    write(w / "gold.json", gold)
    dl = run([ROOT / "deliver.py", "case.json", "plan.json", "v1", "proof", "out"], w) if pv["rc"] == 0 else dict(rc=9)
    ct = run([ROOT / "contract.py", "case.json", "out/result.json", "--output-dir", "out", "--strict"], w) if dl["rc"] == 0 else dict(rc=9)
    res = load(w / "out/result.json") if (w / "out/result.json").exists() else {}
    man = load(w / "out/deliver_manifest.json") if (w / "out/deliver_manifest.json").exists() else {}
    em = load(w / "out/evidence_map.json") if (w / "out/evidence_map.json").exists() else {}
    au = load(w / "out/audit.json") if (w / "out/audit.json").exists() else {}
    ml = load(w / "out/mainline.json") if (w / "out/mainline.json").exists() else {}
    checks = dict(
        build=a["rc"] == 0, render=pv["rc"] == 0, deliver=dl["rc"] == 0, contract_strict=ct["rc"] == 0,
        semantic_keys_all_mapped=all(k in res and res[k] not in ("", [], {}) for k in SEMANTIC),
        status_complete=res.get("status") == "complete",
        presentation_points_at_file=(w / "out" / str(res.get("presentation"))).is_file(),
        rendered_pdf_points_at_file=(w / "out" / str(res.get("rendered_pdf"))).is_file(),
        evidence_mapping_object=isinstance(res.get("evidence_mapping"), dict) and bool(res["evidence_mapping"].get("slides")),
        slide_plan_mapped=((res.get("slide_plan") == "slide_plan.json" and (w / "out/slide_plan.json").is_file())
                           or (isinstance(res.get("slide_plan"), dict) and res["slide_plan"].get("case_id") == "v4case")),
        audit_mapped=((res.get("audit") == "audit.json" and (w / "out/audit.json").is_file())
                      or (isinstance(res.get("audit"), dict) and isinstance(res["audit"].get("all_pass"), bool))),
        logs_points_at_file=(w / "out" / str(res.get("logs"))).is_file() if isinstance(res.get("logs"), str) else False,
        result_metadata_object=isinstance(res.get("result_metadata"), dict) and res["result_metadata"].get("result_file") == "result.json",
        provenance_hashes=all(isinstance(v, str) and len(v) == 64 for v in
                              [res.get("provenance", {}).get("template_sha256"),
                               res.get("provenance", {}).get("plan_sha256"),
                               res.get("provenance", {}).get("deck_sha256")]),
        change_records_mapped=(isinstance(res.get("change_records"), list) or
                               isinstance(res.get("change_records"), dict)),
        mainline_object=isinstance(res.get("mainline"), dict) and sum(len(v) for v in res["mainline"].values()) == 1,
        slide_diff_object=isinstance(res.get("slide_diff"), dict) and res["slide_diff"].get("total") == 1,
        gold_object=isinstance(res.get("gold"), dict) and res["gold"].get("required") == ["result"],
        no_unresolved=not man.get("unresolved_required"),
        evidence_gates=(em.get("summary", {}).get("gates", {}).get("citation_exists") == "pass"
                        and em["summary"]["gates"].get("number_provenance") == "pass"
                        and em["summary"]["gates"].get("quote_grounded") in ("pass", "not_applicable")),
        audit_shape_ok=isinstance(au.get("all_pass"), bool) and len(au.get("required", [])) == 8,
        run_log_exists=(w / "out/run.log").is_file() and "final_status=" in (w / "out/run.log").read_text(),
        artifact_files=[(w / "out" / f).is_file() for f in
                        ("evidence_map.json", "audit.json", "slide_diff.json", "mainline.json",
                         "provenance.json", "slide_plan.json", "gold.json")].count(True) == 7,
        source_copy=(w / "out/source/paper.pdf").is_file(),
    )
    return dict(name="v6 semantic contract: 17 Sulv-yi style keys all mapped + traceability artifacts", checks=checks,
                details=dict(steps=dict(build=a, render=pv, deliver=dl, contract=ct),
                             result_status=res.get("status"), unresolved=man.get("unresolved_required")))


def check_official_plus_artifacts(out):
    """Official 7-field contract still passes and the new artifacts are present too."""
    import bench_v4 as B
    OFFICIAL = ["case_id", "status", "editable_source", "export_artifact", "content_map",
                "compliance_checks", "exceptions"]
    d = out / "t2_official_plus"; d.mkdir(parents=True)
    plan, case = B.make_plan(d, case_extra={"output_contract": OFFICIAL})
    w, a, pv = B.export_plan(d, "t2")
    dl = run([ROOT / "deliver.py", "case.json", "plan.json", "v1", "proof", "out"], w) if pv["rc"] == 0 else dict(rc=9)
    ct = run([ROOT / "contract.py", "case.json", "out/result.json", "--output-dir", "out", "--strict"], w) if dl["rc"] == 0 else dict(rc=9)
    res = load(w / "out/result.json") if (w / "out/result.json").exists() else {}
    man = load(w / "out/deliver_manifest.json") if (w / "out/deliver_manifest.json").exists() else {}
    files = man.get("files", [])
    checks = dict(
        deliver=dl["rc"] == 0, contract_strict=ct["rc"] == 0,
        official_fields=all(k in res for k in OFFICIAL) and res.get("status") == "ok",
        new_artifacts_in_manifest=all(f in files for f in ("evidence_map.json", "audit.json", "slide_diff.json",
                                                           "mainline.json", "provenance.json", "slide_plan.json", "run.log")),
        canonical=(w / "out/presentation.pptx").is_file() and (w / "out/presentation.pdf").is_file(),
        version_bumped=res.get("version") == "academic-template-transfer-v6" or man.get("version") == "v6",
        no_unresolved=not man.get("unresolved_required"),
    )
    return dict(name="v6 official 7-field contract regression + new artifacts in manifest", checks=checks,
                details=dict(result_status=res.get("status"), unresolved=man.get("unresolved_required")))


def check_workorder_trace(out):
    """Workorder edit mode: evidence map honest gates + change records + provenance."""
    import bench_v5 as B5
    d = out / "t3_workorder_trace"; d.mkdir(parents=True)
    plan, case = B5.make_workorder_case(d / "case")
    w = d / "work"; w.mkdir(parents=True, exist_ok=True)
    for f in ("case.json", "plan.json", "start.pptx", "paper.txt", "slide-workorder.json"):
        shutil.copy2(d / "case" / f, w / f)
    run([ROOT / "case_scan.py", "case.json", "--out", "options.json", "--report", "case_scan.json"], w)
    run([ROOT / "workorder.py", "--case", "case.json", "--plan", "plan.json",
         "--effective-plan", "plan.effective.json", "--out", "workorder_report.json"], w)
    a = run([ROOT / "adapt.py", "apply", "plan.effective.json", "v1"], w)
    pv = run([ROOT / "preview.py", "plan.effective.json", "v1", "proof"], w) if a["rc"] == 0 else dict(rc=9)
    dl = run([ROOT / "deliver.py", "case.json", "plan.effective.json", "v1", "proof", "out",
              "--workorder-report", "workorder_report.json"], w) if pv["rc"] == 0 else dict(rc=9)
    em = load(w / "out/evidence_map.json") if (w / "out/evidence_map.json").exists() else {}
    au = load(w / "out/audit.json") if (w / "out/audit.json").exists() else {}
    man = load(w / "out/deliver_manifest.json") if (w / "out/deliver_manifest.json").exists() else {}
    res = load(w / "out/result.json") if (w / "out/result.json").exists() else {}
    wo = load(w / "out/workorder_report.json") if (w / "out/workorder_report.json").exists() else {}
    checks = dict(
        deliver=dl["rc"] == 0,
        gates_honest=(em.get("summary", {}).get("gates", {}).get("citation_exists") == "pass"
                      and em["summary"]["gates"].get("quote_grounded") in ("pass", "not_applicable")
                      and em["summary"]["gates"].get("number_provenance") == "pass"
                      and em["summary"]["gates"].get("schematic_not_shown_as_data") == "not_applicable"),
        change_records_5=bool(wo) and len(wo.get("items", [])) == 5 and all(
            it.get("before") is not None and it.get("after") is not None for it in wo.get("items", [])
            if it.get("status") == "done"),
        audit_honest=(au.get("all_pass") is False and "review_record_present" in au.get("failed", [])),
        provenance_present=isinstance(load(w / "out/provenance.json"), dict) and len(load(w / "out/provenance.json").get("source_hashes", {})) == 1,
        no_unresolved=not man.get("unresolved_required"),
    )
    return dict(name="v6 workorder edit: honest evidence gates + 5 change records + provenance", checks=checks,
                details=dict(gates=em.get("summary", {}).get("gates", {}), unresolved=man.get("unresolved_required")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/ppt710_v6_bench")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    rows = [check_semantic(out), check_official_plus_artifacts(out), check_workorder_trace(out)]
    total = passed = 0
    for r in rows:
        c = r["checks"]
        total += len(c); ok = sum(1 for v in c.values() if v); passed += ok
        print(r["name"])
        for k, v in c.items():
            if not v:
                print("  FAIL:", k)
        print("  %d/%d" % (ok, len(c)))
    print(json.dumps(dict(total="%d/%d" % (passed, total), elapsed_secs=round(time.time() - t0, 1))))
    rep = dict(ran_at=time.strftime("%Y-%m-%dT%H:%M:%S"), total="%d/%d" % (passed, total), rows=rows)
    write(out / "bench_report_v6.json", rep)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
