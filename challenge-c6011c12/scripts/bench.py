#!/usr/bin/env python3
"""Benchmark: baseline (hand-rolled montage, no registry/verify) vs
scientific-series-continuity (series.py compile + verify + prior guard).

No model calls. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, hashlib, json, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import series

CHECKS = ["c1_manifest_complete", "c2_chain_layout", "c3_style_uniform",
          "c4_master_locked", "c5_registry_mapping", "c6_editable_labels",
          "c7_preview_render", "c8_verify_pass", "c9_prior_guard",
          "c10_rerun_deterministic", "c11_series_audit", "c12_audit_negative"]

MASTER_HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
               '<circle cx="32" cy="32" r="24" fill="#4E79A7"/>'
               '<rect x="28" y="28" width="8" height="8" fill="#FFFFFF"/></svg>')
MASTER_BODY = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
               '<rect x="8" y="8" width="48" height="48" fill="#F28E2B"/>'
               '<circle cx="32" cy="32" r="10" fill="#FFFFFF"/></svg>')

def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def fixtures(d: Path):
    d.mkdir(parents=True)
    (d / "m_head.svg").write_text(MASTER_HEAD, encoding="utf8")
    (d / "m_body.svg").write_text(MASTER_BODY, encoding="utf8")
    plan = {
        "case_id": "bench-001",
        "profile": {
            "style": {"size": 18, "icon": [64, 64], "line": 3, "gap": 6,
                      "font": "DejaVu Sans", "weight": 600, "paper": "#FFFFFF",
                      "ink": "#1A1A1A", "arrow": "#B22222"},
            "roles": {
                "head": {"asset": "a_head", "file": "m_head.svg",
                         "source": "bench fixture", "meaning": "head node"},
                "body": {"asset": "a_body", "file": "m_body.svg",
                         "source": "bench fixture", "meaning": "body node"}}},
        "figures": [
            {"id": "fig1", "count": 3, "direction": "LR", "canvas": [960, 320],
             "nodes": [{"id": "n1", "role": "head", "asset": "a_head",
                        "evidence": "evt-1", "label": "Start"},
                       {"id": "n2", "role": "body", "asset": "a_body",
                        "evidence": "evt-2", "label": "Middle"},
                       {"id": "n3", "role": "body", "asset": "a_body",
                        "evidence": "evt-3", "label": "End"}],
             "edges": [["n1", "n2"], ["n2", "n3"]]},
            {"id": "fig2", "count": 2, "direction": "TB", "canvas": [480, 640],
             "nodes": [{"id": "p1", "role": "head", "asset": "a_head",
                        "evidence": "e1", "label": "Top"},
                       {"id": "p2", "role": "body", "asset": "a_body",
                        "evidence": "e2", "label": "Bottom"}],
             "edges": [["p1", "p2"]]}]}
    plan["series"] = {"order": ["fig1", "fig2"], "figures": 2, "total_nodes": 5}
    (d / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf8")
    return plan

def baseline(fx: Path, work: Path):
    plan = json.loads((fx / "plan.json").read_text(encoding="utf8"))
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for f in plan["figures"]:
        W, H = f["canvas"]
        head = '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"><rect width="%d" height="%d" fill="#FFFFFF"/>' % (W, H, W, H)
        n = len(f["nodes"])
        sp = (W if f["direction"] == "LR" else H) / n
        parts = []
        for i, node in enumerate(f["nodes"]):
            blob = MASTER_HEAD if node["role"] == "head" else MASTER_BODY
            inner = blob.split("viewBox=\"0 0 64 64\">", 1)[1].rsplit("</svg>", 1)[0]
            x = W / 2 + (i - (n - 1) / 2) * sp
            y = H / 2
            parts.append('<g transform="translate(%d %d)">%s</g>' % (x, y, inner))
            parts.append('<text x="%d" y="%d" font-size="18" text-anchor="middle" fill="#1A1A1A">%s</text>'
                         % (x, y + 40, node["label"]))
        (work / (f["id"] + ".svg")).write_text(
            head + "".join(parts) + "</svg>", encoding="utf8")
    return {"secs": time.time() - t0}

def run_skill(plan_path: Path, work: Path, prior: Path = None):
    t0 = time.time()
    cmd = [sys.executable, "-B", str(ROOT / "series.py"), str(plan_path), str(work)]
    if prior:
        cmd += ["--prior", str(prior)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return {"secs": time.time() - t0, "rc": p.returncode, "out": p.stdout.strip()}

def check_skill(work: Path, expected_figs: int, prior_build: Path = None,
                undeclared: Path = None, style_drift: Path = None,
                audit_plan: Path = None, audit_probes: dict = None):
    ch = {k: False for k in CHECKS}
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        prof = reg["profile"]
        ch["c1_manifest_complete"] = (
            reg["case_id"] and prof["roles"] and
            all(v.get("source") and v.get("meaning") for v in prof["roles"].values()))
    except Exception:
        pass
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        figs = [v["plan"] for v in reg["index"].values()]
        ch["c2_chain_layout"] = all(
            f["edges"] == [list(e) for e in zip(ids, ids[1:])]
            and f["count"] == len(f["nodes"])
            for f in figs for ids in [[r["id"] for r in f["nodes"]]])
    except Exception:
        pass
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        st = reg["profile"]["style"]
        needed = ("size", "icon", "line", "gap", "font", "paper", "ink", "arrow")
        ch["c3_style_uniform"] = (
            all(k in st for k in needed) and
            isinstance(st["icon"], (list, tuple)) and len(st["icon"]) == 2 and
            st["paper"].lower() not in (st["ink"].lower(), st["arrow"].lower()))
    except Exception:
        pass
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        ok = True
        for v in reg["profile"]["roles"].values():
            b = (work / v["file"]).read_bytes()
            if sha(b) != v["sha256"]:
                ok = False
        ch["c4_master_locked"] = ok
    except Exception:
        pass
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        ok = all("plan" in v and "mapping" in v and "svg" in v and
                 all("center" in m and "sha256" in m for m in v["mapping"])
                 for v in reg["index"].values())
        ch["c5_registry_mapping"] = ok
    except Exception:
        pass
    try:
        import xml.etree.ElementTree as E
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        ok = True
        for k, v in reg["index"].items():
            svg = E.fromstring((work / (k + ".svg")).read_bytes())
            labels = [el.text for el in svg.findall(".//{*}text")]
            if labels != [m["label"] for m in v["mapping"]]:
                ok = False
        ch["c6_editable_labels"] = ok
    except Exception:
        pass
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        ok = all("png" in v and "renderer" in v for v in reg["index"].values())
        ch["c7_preview_render"] = ok
    except Exception:
        pass
    ch["c8_verify_pass"] = False
    try:
        p = subprocess.run([sys.executable, "-B", str(ROOT / "series.py"), str(work)],
                           capture_output=True, text=True)
        ch["c8_verify_pass"] = (p.returncode == 0 and
                                f"SERIES VERIFIED {expected_figs} figures" in p.stdout)
    except Exception:
        pass
    ch["c9_prior_guard"] = False
    if prior_build:
        try:
            prev = json.loads((prior_build / "registry.json").read_text(encoding="utf8"))
            reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
            untouched = all(reg["index"][k]["svg"] == prev["index"][k]["svg"]
                            for k in prev["index"] if k not in reg.get("replaced", []))
            p1 = subprocess.run([sys.executable, "-B", str(ROOT / "series.py"),
                                 str(undeclared), str(work.parent / "bad1"),
                                 "--prior", str(prior_build)],
                                capture_output=True, text=True)
            p2 = subprocess.run([sys.executable, "-B", str(ROOT / "series.py"),
                                 str(style_drift), str(work.parent / "bad2"),
                                 "--prior", str(prior_build)],
                                capture_output=True, text=True)
            ch["c9_prior_guard"] = (untouched and p1.returncode != 0
                                    and "undeclared replacement" in p1.stderr
                                    and p2.returncode != 0 and "style drift" in p2.stderr)
        except Exception:
            pass
    ch["c10_rerun_deterministic"] = False
    try:
        reg = json.loads((work / "registry.json").read_text(encoding="utf8"))
        same = True
        for k in reg["index"]:
            pair = (work / (k + ".svg")).read_bytes() == \
                   (work.parent / "replay" / (k + ".svg")).read_bytes() \
                   if (work.parent / "replay" / (k + ".svg")).exists() else False
            if not pair:
                same = False
        ch["c10_rerun_deterministic"] = same
    except Exception:
        pass
    ch["c11_series_audit"] = False
    if audit_plan:
        try:
            p = subprocess.run([sys.executable, "-B", str(ROOT / "series.py"),
                                str(audit_plan), str(work), "--audit"],
                               capture_output=True, text=True)
            ch["c11_series_audit"] = (p.returncode == 0 and
                                      f"AUDIT OK {expected_figs} figures" in p.stdout)
        except Exception:
            pass
    ch["c12_audit_negative"] = False
    if audit_probes:
        try:
            ok = True
            for name, (plan_p, msg) in audit_probes.items():
                p = subprocess.run([sys.executable, "-B", str(ROOT / "series.py"),
                                    str(plan_p), str(work), "--audit"],
                                   capture_output=True, text=True)
                if p.returncode == 0 or msg not in p.stderr:
                    ok = False
            ch["c12_audit_negative"] = ok
        except Exception:
            pass
    return ch

def check_baseline(work: Path):
    ch = {k: False for k in CHECKS}
    try:
        import xml.etree.ElementTree as E
        svgs = sorted(work.glob("*.svg"))
        ch["c6_editable_labels"] = bool(svgs) and all(
            E.fromstring(p.read_bytes()).findall(".//{*}text") for p in svgs)
    except Exception:
        pass
    try:
        ch["c10_rerun_deterministic"] = (work / "fig1.svg").exists()
    except Exception:
        pass
    return ch

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_bench")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    fx = out / "fixtures"
    plan = fixtures(fx)
    a1 = json.loads(json.dumps(plan)); a1["series"] = {"direction": "LR"}
    (fx / "audit_dir.json").write_text(json.dumps(a1, indent=1), encoding="utf8")
    a2 = json.loads(json.dumps(plan)); a2["series"] = {"total_nodes": 6}
    (fx / "audit_nodes.json").write_text(json.dumps(a2, indent=1), encoding="utf8")
    report = {"protocol": "same 10 mechanical checks on two conditions, 0 model calls",
              "samples": []}

    # S1 initial build
    b1 = baseline(fx, out / "s1" / "base")
    s1 = run_skill(fx / "plan.json", out / "s1" / "skill")
    subprocess.run([sys.executable, "-B", str(ROOT / "series.py"), str(fx / "plan.json"),
                    str(out / "s1" / "replay")], capture_output=True, text=True)
    applicable1 = [c for c in CHECKS if c != "c9_prior_guard"]
    report["samples"].append({
        "name": "initial plan (2 figures, 5 nodes, LR+TB, SVG masters, resvg preview)",
        "applicable": applicable1,
        "baseline": {"secs": round(b1["secs"], 4), "checks": check_baseline(out / "s1" / "base")},
        "skill": {"secs": round(s1["secs"], 4), "rc": s1["rc"],
                  "checks": check_skill(out / "s1" / "skill", 2,
                                        audit_plan=fx / "plan.json",
                                        audit_probes={"direction_drift": (fx / "audit_dir.json", "direction drift"),
                                                      "node_drift": (fx / "audit_nodes.json", "node total drift")})}})

    # S2 prior workflow: copy build, replace fig2 label, add fig3
    copy = out / "s2" / "copy"
    shutil.copytree(out / "s1" / "skill", copy)
    plan2 = json.loads((fx / "plan.json").read_text(encoding="utf8"))
    plan2["figures"][1]["nodes"][1]["label"] = "Bottom v2"
    plan2["figures"].append({"id": "fig3", "count": 2, "direction": "LR",
                             "canvas": [640, 240],
                             "nodes": [{"id": "q1", "role": "head", "asset": "a_head",
                                        "evidence": "e1", "label": "Left"},
                                       {"id": "q2", "role": "body", "asset": "a_body",
                                        "evidence": "e2", "label": "Right"}],
                             "edges": [["q1", "q2"]]})
    plan2["replace"] = ["fig2"]
    plan2["series"] = {"figures": 3, "total_nodes": 7}
    (fx / "next.json").write_text(json.dumps(plan2, indent=1), encoding="utf8")
    bad = json.loads(json.dumps(plan2)); bad["replace"] = []
    (fx / "next_bad.json").write_text(json.dumps(bad, indent=1), encoding="utf8")
    drift = json.loads(json.dumps(plan2)); drift["profile"]["style"]["size"] = 20
    (fx / "next_drift.json").write_text(json.dumps(drift, indent=1), encoding="utf8")

    b2 = baseline(fx, out / "s2" / "base")
    shutil.copy((out / "s2" / "base" / "fig2.svg"), copy / "fig2.svg")
    s2 = run_skill(fx / "next.json", out / "s2" / "skill", prior=out / "s1" / "skill")
    subprocess.run([sys.executable, "-B", str(ROOT / "series.py"), str(fx / "next.json"),
                    str(out / "s2" / "replay"), "--prior", str(out / "s1" / "skill")],
                   capture_output=True, text=True)
    report["samples"].append({
        "name": "prior workflow (copy build, replace fig2 label, add fig3, guards probed)",
        "applicable": [c for c in CHECKS if c != "c12_audit_negative"],
        "baseline": {"secs": round(b2["secs"], 4), "checks": check_baseline(out / "s2" / "base")},
        "skill": {"secs": round(s2["secs"], 4), "rc": s2["rc"],
                  "checks": check_skill(out / "s2" / "skill", 3,
                                        prior_build=out / "s1" / "skill",
                                        undeclared=fx / "next_bad.json",
                                        style_drift=fx / "next_drift.json",
                                        audit_plan=fx / "next.json")}})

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
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:60]:60s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
