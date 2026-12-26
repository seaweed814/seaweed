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


def bench_v6(out: Path):
    # v6: arbitrary layout compose, existing-SVG restyle, CSS-aware stylecheck,
    # result.json contract gate, free-layout series and sidecars. All local/synthetic.
    import copy
    ch = {k: False for k in [
        "v6a_restyle_unify", "v6b_restyle_text_changes", "v6c_restyle_unmapped_guard",
        "v6d_stylecheck_css_offstyle", "v6e_stylecheck_extract_canon",
        "v6f_compose_svg_verify", "v6g_compose_text_guard", "v6h_compose_raster_pixels",
        "v6i_contract_valid", "v6j_contract_negatives", "v6k_free_layout_sidecars",
        "v6l_inventory", "v6m_compose_erase_complex", "v6n_compose_prior_guard"]}
    v6 = out / "v6"
    v6.mkdir(parents=True, exist_ok=True)

    def run(*args):
        return subprocess.run([sys.executable, "-B"] + [str(a) for a in args],
                              capture_output=True, text=True)

    # ---------- restyle + CSS-aware stylecheck ----------
    rin = v6 / "restyle_in"; rin.mkdir()
    svg_a = '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180" viewBox="0 0 300 180">\n<style>.lab { fill: #FF0000; font-family: "Times New Roman"; font-size: 14px; }</style>\n<rect width="300" height="180" fill="#FFFFFF"/>\n<g id="n1"><circle cx="60" cy="70" r="28" style="fill: rgb(0, 128, 0); stroke: #0000FF; stroke-width: 1.5"/>\n<text id="t1" class="lab" x="60" y="120" font-family="Arial" fill="#333333" font-size="14">Step A</text></g>\n<text id="t2" x="220" y="40" font-family="Times New Roman" fill="#FF0000" font-size="14">Protected label</text>\n</svg>'
    svg_b = '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180" viewBox="0 0 300 180">\n<style>.t { fill: red; stroke: blue; stroke-width: 1.5; }</style>\n<rect width="300" height="180" fill="white"/>\n<g id="b1"><rect x="30" y="40" width="70" height="50" class="t"/>\n<text id="tb" x="65" y="120" font-family="Times New Roman" fill="#FF0000" font-size="14">Step B</text></g>\n</svg>'
    (rin / "figA.svg").write_text(svg_a, encoding="utf8")
    (rin / "figB.svg").write_text(svg_b, encoding="utf8")
    rmap = {"colors": {"#FF0000": "#1F2937", "#008000": "#1F2937",
                       "rgb(0,128,0)": "#1F2937", "#0000FF": "#1F2937", "#333333": "#1F2937"},
            "font_family": "Arial", "font_size": {"14px": "16"}, "stroke_width": {"1.5": "2"}}
    (v6 / "rmap.json").write_text(json.dumps(rmap, indent=1), encoding="utf8")
    rwhite = {"fill": ["#FFFFFF", "#1F2937"], "stroke": ["#1F2937"],
              "stroke-width": ["2"], "font-family": ["Arial"], "font-size": ["16"]}
    (v6 / "rwhite.json").write_text(json.dumps(rwhite, indent=1), encoding="utf8")
    p = run(ROOT / "restyle.py", rin, v6 / "restyle_out", v6 / "rmap.json", "--style", v6 / "rwhite.json")
    try:
        rep = json.loads((v6 / "restyle_out" / "restyle_report.json").read_text(encoding="utf8"))
        sc = subprocess.run([sys.executable, "-B", str(ROOT / "stylecheck.py"),
                             str(v6 / "restyle_out"), str(v6 / "recheck.json"), str(v6 / "rwhite.json")],
                            capture_output=True, text=True)
        ch["v6a_restyle_unify"] = (p.returncode == 0 and "RESTYLE OK 2 figures" in p.stdout
                                   and sc.returncode == 0 and "off-style 0" in sc.stdout
                                   and (v6 / "restyle_out" / "figA.png").exists()
                                   and (v6 / "restyle_out" / "figB.png").exists())
        import xml.etree.ElementTree as E
        def texts(path):
            root = E.fromstring((path).read_bytes())
            return [el.text for el in root.iter() if el.tag.split("}")[-1] == "text"]
        outa = (v6 / "restyle_out" / "figA.svg").read_text(encoding="utf8")
        outb = (v6 / "restyle_out" / "figB.svg").read_text(encoding="utf8")
        ch["v6b_restyle_text_changes"] = (
            texts(rin / "figA.svg") == texts(v6 / "restyle_out" / "figA.svg") and
            texts(rin / "figB.svg") == texts(v6 / "restyle_out" / "figB.svg") and
            "rgb(" not in outa and "Times New Roman" not in outa and "Times New Roman" not in outb and
            "red" not in outb.lower() and "#FF0000" not in outa and
            rep["changed_attributes"] > 0 and rep["stylecheck"]["ok"] and
            all("svg_sha256" in f for f in rep["files"]))
    except Exception:
        pass
    badmap = {"colors": {"#008000": "#1F2937"}, "font_family": "Arial"}
    (v6 / "badmap.json").write_text(json.dumps(badmap), encoding="utf8")
    pbad = run(ROOT / "restyle.py", rin, v6 / "restyle_bad", v6 / "badmap.json",
               "--style", v6 / "rwhite.json")
    ch["v6c_restyle_unmapped_guard"] = (pbad.returncode != 0 and
                                        (v6 / "restyle_bad" / "restyle_report.json").exists() and
                                        "unmapped off-style tokens" in pbad.stderr)

    bad_dir = v6 / "sc_bad"; bad_dir.mkdir()
    (bad_dir / "figA.svg").write_text(
        (v6 / "restyle_out" / "figA.svg").read_text(encoding="utf8").replace(
            'font-family="Arial"', 'font-family="Arial" style="fill: #ABCDEF"', 1), encoding="utf8")
    psc = run(ROOT / "stylecheck.py", bad_dir, v6 / "sc_bad.json", v6 / "rwhite.json")
    try:
        scj = json.loads((v6 / "sc_bad.json").read_text(encoding="utf8"))
        ch["v6d_stylecheck_css_offstyle"] = (
            psc.returncode != 0 and scj["whitelist"] is True and
            any(i[1] == "fill" and "#ABCDEF" in i[3] for i in scj["issues"] if len(i) > 3))
    except Exception:
        pass

    refd = v6 / "ref"; refd.mkdir()
    (refd / "ref.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="rgb(31, 41, 55)" stroke="#abc" stroke-width="2px"/><text font-family="Arial" font-size="16" fill="red">x</text></svg>',
        encoding="utf8")
    pex = run(ROOT / "stylecheck.py", "extract", refd, v6 / "refstyle.json")
    try:
        rs = json.loads((v6 / "refstyle.json").read_text(encoding="utf8"))["style"]
        ch["v6e_stylecheck_extract_canon"] = (
            pex.returncode == 0 and "#1F2937" in rs["fill"] and "#AABBCC" in rs["stroke"]
            and "2" in rs["stroke-width"] and rs["font-family"] == ["Arial"] and "16" in rs["font-size"])
    except Exception:
        pass

    # ---------- compose: edit an existing SVG, preserve protected text, verify ----------
    cd = v6 / "compose"; cd.mkdir()
    (cd / "base.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180" viewBox="0 0 300 180">\n<rect id="bg" width="300" height="180" fill="#FFFFFF"/>\n<g id="old-node"><circle cx="60" cy="70" r="28" fill="#999999"/>\n<text id="keep-label" x="60" y="120" font-family="Arial" font-size="16" fill="#1F2937">Old label</text></g>\n<text id="subtitle" x="220" y="30" font-family="Arial" font-size="16" fill="#1F2937">Protected subtitle</text>\n<line id="keep-line" x1="95" y1="70" x2="170" y2="70" stroke="#1F2937" stroke-width="2"/>\n</svg>', encoding="utf8")
    (cd / "lens.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="24" fill="#4E79A7"/><rect x="28" y="28" width="8" height="8" fill="#FFFFFF"/></svg>', encoding="utf8")
    cspec = {"case_id": "v6-compose", "style": {"font": "Arial", "size": 16, "weight": 400,
             "ink": "#1F2937", "paper": "#FFFFFF"}, "base": "base.svg", "output": "fig1",
             "canvas": [300, 180], "ops": [{"id": "lens", "asset": "lens", "role": "lens",
             "file": "lens.svg", "bbox": [180, 45, 80, 80], "label": "Lens",
             "replace_id": "old-node", "keep_ids": ["keep-label"], "source": "fixture"}]}
    (cd / "spec.json").write_text(json.dumps(cspec, indent=1), encoding="utf8")
    pc = run(ROOT / "compose.py", cd / "spec.json", cd / "out")
    pcv = run(ROOT / "compose.py", "--verify", cd / "out")
    pc2 = run(ROOT / "compose.py", cd / "spec.json", cd / "out2")
    try:
        import xml.etree.ElementTree as E
        reg = json.loads((cd / "out" / "compose_registry.json").read_text(encoding="utf8"))
        rec = reg["figures"]["fig1"]
        root = E.fromstring((cd / "out" / "fig1.svg").read_bytes())
        alltexts = [el.text for el in root.iter() if el.tag.split("}")[-1] == "text"]
        ids_now = [el.get("id") for el in root.iter() if el.get("id")]
        ch["v6f_compose_svg_verify"] = (
            pc.returncode == 0 and "COMPOSE OK 1 figures" in pc.stdout and pcv.returncode == 0
            and "COMPOSE VERIFIED 1 figures" in pcv.stdout and
            "keep-label" in ids_now and "subtitle" in ids_now and "old-node" not in ids_now and
            alltexts == ["Old label", "Protected subtitle", "Lens"] and
            rec["original_text_count"] == 2 and rec["mapping"][0]["asset"] == "lens" and
            (cd / "out" / "mapping.csv").exists() and (cd / "out" / "style.json").exists() and
            (cd / "out" / "fig1.png").exists() and
            (cd / "out" / "fig1.svg").read_bytes() == (cd / "out2" / "fig1.svg").read_bytes())
    except Exception:
        pass
    bad = copy.deepcopy(cspec); bad["ops"][0]["keep_ids"] = []
    (cd / "spec_bad.json").write_text(json.dumps(bad, indent=1), encoding="utf8")
    pbad2 = run(ROOT / "compose.py", cd / "spec_bad.json", cd / "out_bad")
    ch["v6g_compose_text_guard"] = (pbad2.returncode != 0 and
                                    "removing text without allow_text_remove" in pbad2.stderr)

    # ---------- compose: raster base keeps untouched pixels ----------
    try:
        from PIL import Image, ImageDraw
        base = Image.new("RGB", (200, 120), "white")
        d = ImageDraw.Draw(base)
        d.rectangle([10, 10, 90, 50], fill=(255, 0, 0))
        base.save(cd / "raster_base.png")
        rspec = {"case_id": "v6-raster", "style": {"font": "Arial", "size": 14,
                 "weight": 400, "ink": "#1F2937", "paper": "#FFFFFF"},
                 "base": "raster_base.png", "output": "rfig",
                 "ops": [{"id": "lens", "asset": "lens", "role": "lens",
                          "file": "lens.svg", "bbox": [120, 30, 50, 50],
                          "label": "Overlay", "source": "fixture"}]}
        (cd / "rspec.json").write_text(json.dumps(rspec, indent=1), encoding="utf8")
        pr = run(ROOT / "compose.py", cd / "rspec.json", cd / "rout")
        regr = json.loads((cd / "rout" / "compose_registry.json").read_text(encoding="utf8"))
        pcv2 = run(ROOT / "compose.py", "--verify", cd / "rout")
        ch["v6h_compose_raster_pixels"] = (
            pr.returncode == 0 and pcv2.returncode == 0 and
            regr["figures"]["rfig"]["base_kind"] == "raster" and
            regr["figures"]["rfig"]["pixel_check"]["changed_outside_boxes"] == 0 and
            (cd / "rout" / "rfig.png").exists())
    except Exception:
        pass

    # ---------- compose: erase_bbox + complex SVG asset + transparent raster base ----------
    try:
        from PIL import Image, ImageDraw
        tr = Image.new("RGBA", (160, 100), (255, 255, 255, 0))
        dr = ImageDraw.Draw(tr); dr.ellipse([20, 20, 80, 80], fill=(0, 120, 200, 255))
        tr.save(cd / "transparent_base.png")
        (cd / "complex.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g">'
            '<stop offset="0" stop-color="#FF0000"/><stop offset="1" stop-color="#0000FF"/></linearGradient></defs>'
            '<circle cx="32" cy="32" r="24" fill="url(#g)"/><text x="32" y="38" font-size="12" text-anchor="middle">X</text></svg>',
            encoding="utf8")
        mspec = {"case_id": "v6-erase", "style": {"font": "Arial", "size": 12,
                 "weight": 400, "ink": "#111111", "paper": "#FFFFFF"},
                 "base": "transparent_base.png", "output": "mfig",
                 "ops": [{"id": "new", "asset": "complex", "role": "r", "file": "complex.svg",
                          "bbox": [90, 20, 40, 40], "erase_bbox": [20, 20, 60, 60],
                          "label": "New", "source": "fixture"}]}
        (cd / "mspec.json").write_text(json.dumps(mspec, indent=1), encoding="utf8")
        pm = run(ROOT / "compose.py", cd / "mspec.json", cd / "mout")
        regm = json.loads((cd / "mout" / "compose_registry.json").read_text(encoding="utf8"))
        mrec = regm["figures"]["mfig"]
        svgm = (cd / "mout" / "mfig.svg").read_text(encoding="utf8")
        ch["v6m_compose_erase_complex"] = (
            pm.returncode == 0 and mrec["mapping"][0]["asset_mode"] == "rasterized_from_svg" and
            mrec["pixel_check"]["changed_outside_boxes"] == 0 and "data-erase" in svgm and
            "patch-new" in svgm and (cd / "mout" / "masters" / "complex.png").exists())
    except Exception:
        pass

    # ---------- compose: prior build style/asset guard ----------
    try:
        prspec = json.loads(json.dumps(cspec)); prspec["output"] = "fig2"
        prspec["ops"][0]["bbox"] = [180, 45, 80, 80]
        prspec["prior"] = "out"
        (cd / "prior_ok.json").write_text(json.dumps(prspec, indent=1), encoding="utf8")
        ppo = run(ROOT / "compose.py", cd / "prior_ok.json", cd / "out_prior")
        regp = json.loads((cd / "out_prior" / "compose_registry.json").read_text(encoding="utf8"))
        prbad = json.loads(json.dumps(prspec)); prbad["style"] = dict(prspec["style"], ink="#000000")
        (cd / "prior_bad.json").write_text(json.dumps(prbad, indent=1), encoding="utf8")
        ppb = run(ROOT / "compose.py", cd / "prior_bad.json", cd / "out_prior_bad")
        ch["v6n_compose_prior_guard"] = (
            ppo.returncode == 0 and "prior_registry_sha256" in regp and
            ppb.returncode != 0 and "style drift vs prior build" in ppb.stderr)
    except Exception:
        pass

    # ---------- contract gate ----------
    case = {"case_id": "v6-contract", "output_contract": {
        "type": "object", "required": ["case_id", "figures", "style_config", "result_file"],
        "properties": {
            "case_id": {"type": "string"},
            "figures": {"type": "array", "items": {"type": "object",
                "required": ["id", "svg", "png", "mapping"], "properties": {
                    "id": {"type": "string"}, "svg": {"type": "string"},
                    "png": {"type": "string"}, "mapping": {"type": "string"}}}},
            "style_config": {"type": "string"}, "result_file": {"type": "string"}}}}
    (cd / "case.json").write_text(json.dumps(case, indent=1), encoding="utf8")
    result = {"case_id": "v6-contract", "figures": [{"id": "fig1", "svg": "fig1.svg",
              "png": "fig1.png", "mapping": "mapping.csv"}],
              "style_config": "style.json", "result_file": "compose_registry.json"}
    (cd / "result.json").write_text(json.dumps(result, indent=1), encoding="utf8")
    pct = run(ROOT / "contract.py", cd / "case.json", cd / "result.json",
              "--output-dir", cd / "out", "--report", cd / "contract_report.json")
    try:
        repc = json.loads((cd / "contract_report.json").read_text(encoding="utf8"))
        ch["v6i_contract_valid"] = (pct.returncode == 0 and repc["passed"] and
                                    repc["contract_found"] and
                                    "$.figures" in repc["checked_fields"])
    except Exception:
        pass
    bad1 = dict(result); bad1.pop("style_config")
    (cd / "result_missing.json").write_text(json.dumps(bad1), encoding="utf8")
    bad2 = dict(result); bad2["case_id"] = "wrong-case"
    (cd / "result_case.json").write_text(json.dumps(bad2), encoding="utf8")
    bad3 = json.loads(json.dumps(result)); bad3["figures"][0]["svg"] = "does_not_exist.svg"
    (cd / "result_path.json").write_text(json.dumps(bad3), encoding="utf8")
    neg = []
    for f in ("result_missing.json", "result_case.json", "result_path.json"):
        r = run(ROOT / "contract.py", cd / "case.json", cd / f, "--output-dir", cd / "out")
        neg.append(r.returncode != 0)
    case2 = {"case_id": "v6-tpl", "output_contract": {"fields": ["case_id", "summary"]}}
    (cd / "case2.json").write_text(json.dumps(case2), encoding="utf8")
    pscaf = run(ROOT / "contract.py", cd / "case2.json", "--scaffold", cd / "scaffold.json")
    scaffold = json.loads((cd / "scaffold.json").read_text(encoding="utf8")) if (cd / "scaffold.json").exists() else {}
    ch["v6j_contract_negatives"] = (all(neg) and pscaf.returncode == 0 and
                                    scaffold.get("case_id") == "v6-tpl" and "summary" in scaffold)

    # ---------- free-layout series + sidecars ----------
    fx = v6 / "v6fx"; fx.mkdir()
    (fx / "m_head.svg").write_text(MASTER_HEAD, encoding="utf8")
    (fx / "m_body.svg").write_text(MASTER_BODY, encoding="utf8")
    plan_free = {"case_id": "v6-free",
        "profile": {"style": {"size": 16, "icon": [64, 64], "line": 3, "gap": 6,
                    "font": "DejaVu Sans", "weight": 600, "paper": "#FFFFFF",
                    "ink": "#1A1A1A", "arrow": "#B22222"},
                    "roles": {
                      "head": {"asset": "a_head", "file": "m_head.svg", "source": "fixture", "meaning": "head"},
                      "body": {"asset": "a_body", "file": "m_body.svg", "source": "fixture", "meaning": "body"}}},
        "figures": [{"id": "figfree", "layout": "free", "count": 3, "canvas": [640, 360],
            "nodes": [
              {"id": "f1", "role": "head", "asset": "a_head", "xy": [110, 180], "evidence": "e1", "label": "Root"},
              {"id": "f2", "role": "body", "asset": "a_body", "xy": [340, 100], "evidence": "e2", "label": "Branch A"},
              {"id": "f3", "role": "body", "asset": "a_body", "xy": [340, 260], "evidence": "e3", "label": "Branch B"}],
            "edges": [["f1", "f2"], ["f1", "f3"]]}]}
    (fx / "free.json").write_text(json.dumps(plan_free, indent=1), encoding="utf8")
    pf1 = run(ROOT / "series.py", fx / "free.json", fx / "free1")
    pf2 = run(ROOT / "series.py", fx / "free.json", fx / "free2")
    pv = run(ROOT / "series.py", fx / "free1")
    badfree = copy.deepcopy(plan_free); badfree["figures"][0]["edges"].append(["f1", "f1"])
    (fx / "free_bad.json").write_text(json.dumps(badfree, indent=1), encoding="utf8")
    pfb = run(ROOT / "series.py", fx / "free_bad.json", fx / "free_bad")
    try:
        svg = (fx / "free1" / "figfree.svg").read_text(encoding="utf8")
        st = json.loads((fx / "free1" / "style.json").read_text(encoding="utf8"))
        mp = (fx / "free1" / "mapping.csv").read_text(encoding="utf8").strip().splitlines()
        ch["v6k_free_layout_sidecars"] = (
            pf1.returncode == 0 and "SERIES VERIFIED 1 figures 3 placements" in pf1.stdout
            and pv.returncode == 0 and pf2.returncode == 0 and
            (fx / "free1" / "figfree.svg").read_bytes() == (fx / "free2" / "figfree.svg").read_bytes()
            and svg.count('id="edge-') == 2 and 'id="node-f1"' in svg and
            st == plan_free["profile"]["style"] and len(mp) == 4 and
            pfb.returncode != 0 and "self edge" in pfb.stderr)
    except Exception:
        pass

    # ---------- inventory ----------
    pinv = run(ROOT / "inventory.py", cd, cd / "inventory.json")
    try:
        inv = json.loads((cd / "inventory.json").read_text(encoding="utf8"))
        svg_rec = [f for f in inv["files"] if f["path"] == "base.svg"][0]
        png_rec = [f for f in inv["files"] if f["path"] == "raster_base.png"][0]
        ch["v6l_inventory"] = (pinv.returncode == 0 and "INVENTORY" in pinv.stdout and
                               svg_rec["kind"] == "svg" and "Protected subtitle" in svg_rec.get("texts", [])
                               and png_rec["kind"] == "image" and png_rec.get("size") == [200, 120])
    except Exception:
        pass
    return ch


def bench_v7(out: Path):
    # v7: full-text tspan preservation, contract list schemas, strict placeholders,
    # asset-count expectations, PNG palette/edge restyle, unified delivery manifest
    # + result backfill, inventory hints and series asset audit.  All synthetic.
    import copy
    import xml.etree.ElementTree as E
    ch = {k: False for k in [
        "v7a_tspan_compose_text", "v7b_contract_list_names", "v7c_stylecheck_attrs",
        "v7d_compose_expect_counts", "v7e_pngrestyle_antialias", "v7f_pngrestyle_guard",
        "v7g_deliver_manifest_result", "v7h_deliver_unresolved", "v7i_deliver_restyle_only",
        "v7j_series_asset_audit", "v7k_inventory_hints", "v7l_deliver_copied_build"]}
    v7 = out / "v7"
    v7.mkdir(parents=True, exist_ok=True)

    def run(*args):
        return subprocess.run([sys.executable, "-B"] + [str(a) for a in args],
                              capture_output=True, text=True)

    # ---------- a) tspan text preserved / guarded in compose ----------
    td = v7 / "tspan"; td.mkdir()
    (td / "base.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180" viewBox="0 0 300 180">'
        '<rect width="300" height="180" fill="#FFFFFF"/>'
        '<g id="old-node"><circle cx="60" cy="70" r="28" fill="#999999"/>'
        '<text id="old-label" x="60" y="120" font-family="Arial" font-size="16" fill="#1F2937">Old <tspan font-weight="700">label</tspan></text></g>'
        '<text id="subtitle" x="220" y="30" font-family="Arial" font-size="16" fill="#1F2937">Keep <tspan>me</tspan></text></svg>',
        encoding="utf8")
    (td / "lens.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="24" fill="#4E79A7"/></svg>',
        encoding="utf8")
    ts = {"case_id": "v7-tspan", "style": {"font": "Arial", "size": 16, "weight": 400,
          "ink": "#1F2937", "paper": "#FFFFFF"}, "base": "base.svg", "output": "fig1",
          "ops": [{"id": "lens", "asset": "lens", "role": "lens", "file": "lens.svg",
                   "bbox": [180, 45, 80, 80], "label": "Lens", "replace_id": "old-node",
                   "keep_ids": ["old-label"], "source": "fixture"}]}
    (td / "spec.json").write_text(json.dumps(ts, indent=1), encoding="utf8")
    pt = run(ROOT / "compose.py", td / "spec.json", td / "ok")
    bad = copy.deepcopy(ts); bad["ops"][0]["keep_ids"] = []
    (td / "spec_bad.json").write_text(json.dumps(bad, indent=1), encoding="utf8")
    ptb = run(ROOT / "compose.py", td / "spec_bad.json", td / "bad")
    pinv = run(ROOT / "inventory.py", td, td / "inv.json")
    try:
        root = E.fromstring((td / "ok" / "fig1.svg").read_bytes())
        texts = [" ".join("".join(el.itertext()).split()) for el in root.iter()
                 if el.tag.split("}")[-1] == "text"]
        reg = json.loads((td / "ok" / "compose_registry.json").read_text(encoding="utf8"))
        inv = json.loads((td / "inv.json").read_text(encoding="utf8"))
        base_inv = [f for f in inv["files"] if f["path"] == "base.svg"][0]
        ch["v7a_tspan_compose_text"] = (
            pt.returncode == 0 and ptb.returncode != 0 and
            texts == ["Old label", "Keep me", "Lens"] and
            reg["figures"]["fig1"]["original_text_count"] == 2 and
            "Old label" in reg["figures"]["fig1"]["original_texts"] and
            "Old label" in base_inv.get("texts", []) and ptb.stderr.find("Old label") >= 0)
    except Exception:
        pass

    # ---------- b) contract list-of-field-names + required dict ----------
    cd = v7 / "contract"; cd.mkdir()
    (cd / "fig.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf8")
    (cd / "style.json").write_text("{}", encoding="utf8")
    case_b = {"case_id": "v7-list", "output_contract": ["case_id", "figures", "style_config"]}
    (cd / "case_list.json").write_text(json.dumps(case_b), encoding="utf8")
    res_b = {"case_id": "v7-list", "figures": "fig.svg", "style_config": "style.json"}
    (cd / "result_ok.json").write_text(json.dumps(res_b), encoding="utf8")
    res_bad = dict(res_b); res_bad.pop("figures")
    (cd / "result_missing.json").write_text(json.dumps(res_bad), encoding="utf8")
    p_b = run(ROOT / "contract.py", cd / "case_list.json", cd / "result_ok.json",
              "--output-dir", cd, "--strict", "--report", cd / "rep.json")
    p_bad = run(ROOT / "contract.py", cd / "case_list.json", cd / "result_missing.json",
                "--output-dir", cd)
    p_sc = run(ROOT / "contract.py", cd / "case_list.json", "--scaffold", cd / "scaf.json")
    # strict must reject null placeholder
    (cd / "result_null.json").write_text(json.dumps({"case_id": "v7-list", "figures": None,
                                                      "style_config": "style.json"}), encoding="utf8")
    p_null = run(ROOT / "contract.py", cd / "case_list.json", cd / "result_null.json",
                 "--output-dir", cd, "--strict")
    # required as dict
    case_d = {"case_id": "v7-list", "output_contract": {"type": "object",
              "required": {"case_id": {"type": "string"}, "style_config": {"type": "string"}}}}
    (cd / "case_dict.json").write_text(json.dumps(case_d), encoding="utf8")
    p_dict = run(ROOT / "contract.py", cd / "case_dict.json", cd / "result_ok.json",
                 "--output-dir", cd)
    try:
        rep = json.loads((cd / "rep.json").read_text(encoding="utf8"))
        scaf = json.loads((cd / "scaf.json").read_text(encoding="utf8"))
        ch["v7b_contract_list_names"] = (
            p_b.returncode == 0 and rep["passed"] and p_bad.returncode != 0 and
            p_sc.returncode == 0 and set(scaf) == {"case_id", "figures", "style_config"} and
            p_null.returncode != 0 and p_dict.returncode == 0)
    except Exception:
        pass

    # ---------- c) stylecheck enforces font-style / text-anchor ----------
    sd = v7 / "scattrs"; sd.mkdir()
    (sd / "fig.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<text x="5" y="20" font-family="Arial" font-size="14" font-style="italic" '
        'text-anchor="start" fill="#1F2937">X</text></svg>', encoding="utf8")
    (sd / "style_bad.json").write_text(json.dumps(
        {"font-style": ["normal"], "text-anchor": ["middle"]}), encoding="utf8")
    (sd / "style_ok.json").write_text(json.dumps(
        {"font-style": ["italic"], "text-anchor": ["start"]}), encoding="utf8")
    p_sb = run(ROOT / "stylecheck.py", sd, sd / "sb.json", sd / "style_bad.json")
    p_so = run(ROOT / "stylecheck.py", sd, sd / "so.json", sd / "style_ok.json")
    try:
        js = json.loads((sd / "sb.json").read_text(encoding="utf8"))
        attrs = {i[1] for i in js["issues"]}
        tok = js["figures"][0]["tokens"]
        ch["v7c_stylecheck_attrs"] = (
            p_sb.returncode != 0 and p_so.returncode == 0 and
            attrs == {"font-style", "text-anchor"} and
            tok["font-style"] == ["italic"] and tok["text-anchor"] == ["start"])
    except Exception:
        pass

    # ---------- d) compose expected asset counts ----------
    ex = copy.deepcopy(ts)
    ex["expect"] = {"counts": {"lens": 1}, "required": ["lens"]}
    (td / "expect_ok.json").write_text(json.dumps(ex, indent=1), encoding="utf8")
    ex_bad = copy.deepcopy(ts); ex_bad["expect"] = {"counts": {"lens": 2}}
    (td / "expect_bad.json").write_text(json.dumps(ex_bad, indent=1), encoding="utf8")
    p_eo = run(ROOT / "compose.py", td / "expect_ok.json", td / "eok")
    p_eb = run(ROOT / "compose.py", td / "expect_bad.json", td / "ebad")
    try:
        ereg = json.loads((td / "eok" / "compose_registry.json").read_text(encoding="utf8"))
        rec = ereg["figures"]["fig1"]
        ch["v7d_compose_expect_counts"] = (
            p_eo.returncode == 0 and p_eb.returncode != 0 and
            "asset count mismatch for lens" in p_eb.stderr and
            rec["asset_counts"] == {"lens": 1} and rec["expect"]["counts"]["lens"] == 1)
    except Exception:
        pass

    # ---------- e/f) PNG palette + anti-alias restyle ----------
    pr = v7 / "pngrestyle"; (pr / "in").mkdir(parents=True)
    (pr / "src.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="220" height="130" viewBox="0 0 220 130">'
        '<rect width="220" height="130" fill="#FFFFFF"/>'
        '<circle cx="70" cy="65" r="38" fill="#D62728"/>'
        '<text x="125" y="70" font-family="Arial" font-size="18" fill="#111111">Label</text></svg>',
        encoding="utf8")
    try:
        series.render(pr / "src.svg", pr / "in" / "figA.png")
        (pr / "map.json").write_text(json.dumps(
            {"colors": {"#D62728": "#1F77B4"}, "paper": "#FFFFFF"}), encoding="utf8")
        (pr / "style.json").write_text(json.dumps(
            {"fill": ["#FFFFFF", "#1F77B4", "#111111"], "paper": "#FFFFFF"}), encoding="utf8")
        p_pr = run(ROOT / "pngrestyle.py", pr / "in", pr / "out", pr / "map.json",
                   "--style", pr / "style.json")
        from PIL import Image
        import numpy as np
        a = np.array(Image.open(pr / "in" / "figA.png").convert("RGBA"))
        b = np.array(Image.open(pr / "out" / "figA.png").convert("RGBA"))
        rep = json.loads((pr / "out" / "pngrestyle_report.json").read_text(encoding="utf8"))
        fr = rep["files"][0]
        center = b[65, 70, :3].tolist()
        reddish_in = int(((a[..., 0] > 150) & (a[..., 1] < 90) & (a[..., 2] < 90)).sum())
        reddish_out = int(((b[..., 0] > 150) & (b[..., 1] < 90) & (b[..., 2] < 90)).sum())
        ch["v7e_pngrestyle_antialias"] = (
            p_pr.returncode == 0 and a.shape == b.shape and
            max(abs(center[i] - [31, 119, 180][i]) for i in range(3)) <= 2 and
            bool((a[..., 3] == b[..., 3]).all()) and reddish_in > 100 and reddish_out == 0 and
            fr["exact_pixels"] > 3000 and 50 < fr["edge_pixels"] < 2000 and
            fr["changed_pixels"] == fr["exact_pixels"] + fr["edge_pixels"] and
            rep["targets_not_in_style"] == [] and
            all(x["rgb"] != "#1F77B4" for x in fr.get("top_remaining_colours", [])))
        (pr / "badmap.json").write_text(json.dumps({"colors": {"#123456": "#654321"}}), encoding="utf8")
        p_bad = run(ROOT / "pngrestyle.py", pr / "in", pr / "badout", pr / "badmap.json")
        ch["v7f_pngrestyle_guard"] = (
            p_bad.returncode != 0 and "no pixels matched" in p_bad.stderr and
            not (pr / "badout" / "figA.png").exists())
    except Exception:
        pass

    # ---------- g/l) unified deliver: manifest, mapping, style, contact sheet, result ----------
    dd = v7 / "deliver"; dd.mkdir()
    (dd / "base.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="180" viewBox="0 0 300 180">'
        '<rect width="300" height="180" fill="#FFFFFF"/>'
        '<g id="old-node"><circle cx="60" cy="70" r="28" fill="#999999"/>'
        '<text id="keep-label" x="60" y="120" font-family="Arial" font-size="16" fill="#1F2937">Old <tspan>label</tspan></text></g>'
        '<text id="subtitle" x="220" y="30" font-family="Arial" font-size="16" fill="#1F2937">Protected <tspan>subtitle</tspan></text></svg>',
        encoding="utf8")
    (dd / "lens.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<circle cx="32" cy="32" r="24" fill="#4E79A7"/></svg>', encoding="utf8")
    style_d = {"font": "Arial", "size": 16, "weight": 400, "ink": "#1F2937", "paper": "#FFFFFF"}
    fspec = {"case_id": "v7-deliver", "style": style_d, "figures": [
        {"base": "base.svg", "output": "fig1", "expect": {"counts": {"lens": 1}},
         "ops": [{"id": "lens", "asset": "lens", "role": "lens", "file": "lens.svg",
                  "bbox": [180, 45, 80, 80], "label": "Lens", "replace_id": "old-node",
                  "keep_ids": ["keep-label"], "source": "fixture"}]},
        {"base": "base.svg", "output": "fig2", "expect": {"counts": {"lens": 1}},
         "ops": [{"id": "lens2", "asset": "lens", "role": "lens", "file": "lens.svg",
                  "bbox": [180, 45, 80, 80], "label": "Lens", "replace_id": "old-node",
                  "keep_ids": ["keep-label"], "source": "fixture"}]}]}
    (dd / "spec.json").write_text(json.dumps(fspec, indent=1), encoding="utf8")
    build = dd / "build"
    p_build = run(ROOT / "compose.py", dd / "spec.json", build)
    case_d = {"case_id": "v7-deliver", "output_contract": {
        "type": "object", "required": ["case_id", "figures", "style_config",
                                        "asset_mapping", "manifest", "summary", "status"],
        "properties": {
            "case_id": {"type": "string"},
            "figures": {"type": "array", "items": {"type": "object", "required": [
                "id", "svg", "png", "labels", "assets_used", "objects", "width", "height"],
                "properties": {"id": {"type": "string"}, "svg": {"type": "string"},
                    "png": {"type": "string"}, "labels": {"type": "array", "items": {"type": "string"}},
                    "assets_used": {"type": "array", "items": {"type": "string"}},
                    "objects": {"type": "array", "items": {"type": "string"}},
                    "width": {"type": "number"}, "height": {"type": "number"}}}},
            "style_config": {"type": "string"}, "asset_mapping": {"type": "string"},
            "manifest": {"type": "string"}, "summary": {"type": "string"},
            "status": {"type": "string", "enum": ["complete", "partial"]}}}}
    (dd / "case.json").write_text(json.dumps(case_d, indent=1), encoding="utf8")
    p_del = run(ROOT / "deliver.py", dd / "case.json", build, "--status", "complete")
    try:
        res = json.loads((build / "result.json").read_text(encoding="utf8"))
        man = json.loads((build / "series_manifest.json").read_text(encoding="utf8"))
        am = json.loads((build / "asset_mapping.json").read_text(encoding="utf8"))
        sc = json.loads((build / "style_config.json").read_text(encoding="utf8"))
        repd = json.loads((build / "deliver_report.json").read_text(encoding="utf8"))
        ch["v7g_deliver_manifest_result"] = (
            p_build.returncode == 0 and p_del.returncode == 0 and repd["contract"]["passed"] and
            len(man["figures"]) == 2 and len(res["figures"]) == 2 and
            res["figures"][0]["labels"] == ["Old label", "Protected subtitle", "Lens"] and
            res["figures"][0]["assets_used"] == ["lens"] and
            res["figures"][0]["objects"] == ["lens"] and
            res["figures"][0]["width"] == 300 and res["figures"][0]["height"] == 180 and
            res["manifest"] == "series_manifest.json" and
            am["assets"]["lens"]["placements"] == 2 and
            am["counts_by_figure"]["fig1"]["lens"] == 1 and
            am["counts_by_figure"]["fig2"]["lens"] == 1 and
            sc["style_consistent"] and sc["style"]["font"] == "Arial" and
            sc["observed_tokens"]["fill"] and
            (build / "series_contact_sheet.png").exists() and
            man["checks"]["asset_issues"] == [])
    except Exception:
        pass

    # h) unknown required field must stay unresolved and fail
    case_u = copy.deepcopy(case_d)
    case_u["output_contract"]["required"].append("novel_theory")
    case_u["output_contract"]["properties"]["novel_theory"] = {"type": "string"}
    (dd / "case_unresolved.json").write_text(json.dumps(case_u, indent=1), encoding="utf8")
    p_du = run(ROOT / "deliver.py", dd / "case_unresolved.json", build,
               "--status", "complete")
    try:
        repu = json.loads((build / "deliver_report.json").read_text(encoding="utf8"))
        resu = json.loads((build / "result.json").read_text(encoding="utf8"))
        ch["v7h_deliver_unresolved"] = (
            p_du.returncode != 0 and "$.novel_theory" in repu["unresolved_required"] and
            "novel_theory" not in resu)  # not fabricated; prior non-empty fields preserved
    except Exception:
        pass

    # i) restyle-only delivery, contract as top-level list of names
    rd = v7 / "restyle_deliver"; (rd / "in").mkdir(parents=True)
    for name, word in (("figA", "Alpha"), ("figB", "Beta")):
        (rd / "in" / (name + ".svg")).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120" viewBox="0 0 240 120">'
            '<rect width="240" height="120" fill="#FFFFFF"/>'
            '<circle cx="60" cy="60" r="26" fill="#FF0000"/>'
            f'<text x="120" y="65" font-family="Times New Roman" font-size="14" fill="#FF0000">{word} <tspan>label</tspan></text></svg>',
            encoding="utf8")
    rmap = {"colors": {"#FF0000": "#1F2937"}, "font_family": "Arial", "font_size": {"14px": "16"}}
    (rd / "map.json").write_text(json.dumps(rmap), encoding="utf8")
    (rd / "style.json").write_text(json.dumps(
        {"fill": ["#FFFFFF", "#1F2937"], "stroke": ["#1F2937"], "font-family": ["Arial"],
         "font-size": ["16"]}), encoding="utf8")
    p_rst = run(ROOT / "restyle.py", rd / "in", rd / "out", rd / "map.json",
                "--style", rd / "style.json")
    case_i = {"case_id": "v7-restyle",
              "output_contract": ["case_id", "figures", "style_config", "asset_mapping", "status"]}
    (rd / "case.json").write_text(json.dumps(case_i), encoding="utf8")
    p_rd = run(ROOT / "deliver.py", rd / "case.json", rd / "out", "--status", "complete")
    try:
        resi = json.loads((rd / "out" / "result.json").read_text(encoding="utf8"))
        mani = json.loads((rd / "out" / "series_manifest.json").read_text(encoding="utf8"))
        ami = json.loads((rd / "out" / "asset_mapping.json").read_text(encoding="utf8"))
        repi = json.loads((rd / "out" / "deliver_report.json").read_text(encoding="utf8"))
        ch["v7i_deliver_restyle_only"] = (
            p_rst.returncode == 0 and p_rd.returncode == 0 and repi["contract"]["passed"] and
            resi["figures"] == ["figA.svg", "figB.svg"] and
            resi["style_config"] == "style_config.json" and
            resi["asset_mapping"] == "asset_mapping.json" and
            resi["status"] == "complete" and len(mani["figures"]) == 2 and
            [f["texts"] for f in mani["figures"]] == [["Alpha label"], ["Beta label"]] and
            ami["total_placements"] == 0 and mani["checks"]["with_png_preview"] == 2)
    except Exception:
        pass

    # j) series asset count audit (pass + fail)
    sfx = v7 / "series_assets"; sfx.mkdir()
    (sfx / "m_head.svg").write_text(MASTER_HEAD, encoding="utf8")
    (sfx / "m_body.svg").write_text(MASTER_BODY, encoding="utf8")
    plan_s = {"case_id": "v7-series",
        "profile": {"style": {"size": 16, "icon": [64, 64], "line": 3, "gap": 6,
                    "font": "DejaVu Sans", "weight": 600, "paper": "#FFFFFF",
                    "ink": "#1A1A1A", "arrow": "#B22222"},
                    "roles": {
                      "head": {"asset": "a_head", "file": "m_head.svg", "source": "fixture", "meaning": "head"},
                      "body": {"asset": "a_body", "file": "m_body.svg", "source": "fixture", "meaning": "body"}}},
        "series": {"figures": 1, "total_nodes": 3, "asset_counts": {"a_head": 1, "a_body": 2}},
        "figures": [{"id": "fs", "layout": "free", "count": 3, "canvas": [640, 360],
            "nodes": [
              {"id": "f1", "role": "head", "asset": "a_head", "xy": [110, 180], "evidence": "e1", "label": "Root"},
              {"id": "f2", "role": "body", "asset": "a_body", "xy": [340, 100], "evidence": "e2", "label": "Branch A"},
              {"id": "f3", "role": "body", "asset": "a_body", "xy": [340, 260], "evidence": "e3", "label": "Branch B"}],
            "edges": [["f1", "f2"], ["f1", "f3"]]}]}
    (sfx / "plan.json").write_text(json.dumps(plan_s, indent=1), encoding="utf8")
    p_sbld = run(ROOT / "series.py", sfx / "plan.json", sfx / "build")
    p_saud = run(ROOT / "series.py", sfx / "plan.json", sfx / "build", "--audit")
    badp = copy.deepcopy(plan_s); badp["series"]["asset_counts"]["a_body"] = 1
    (sfx / "bad.json").write_text(json.dumps(badp, indent=1), encoding="utf8")
    p_sbad = run(ROOT / "series.py", sfx / "bad.json", sfx / "build", "--audit")
    try:
        sreg = json.loads((sfx / "build" / "registry.json").read_text(encoding="utf8"))
        saud = json.loads((sfx / "build" / "audit.json").read_text(encoding="utf8"))
        ch["v7j_series_asset_audit"] = (
            p_sbld.returncode == 0 and p_saud.returncode == 0 and p_sbad.returncode != 0 and
            "asset count drift: a_body" in p_sbad.stderr and
            sreg["asset_counts"]["fs"] == {"a_body": 2, "a_head": 1} and
            saud["asset_counts"] == {"a_body": 2, "a_head": 1})
    except Exception:
        pass

    # k) inventory hints + nested text + contract list schema
    idv = v7 / "inv"; idv.mkdir()
    (idv / "case.json").write_text(json.dumps({
        "case_id": "v7-inv",
        "style_rules": {"palette": ["#1F2937", "#FFFFFF"], "font_family": "Arial"},
        "objects_required": [{"id": "lens", "count": 2}],
        "output_contract": ["case_id", "figures", "style_config"]}), encoding="utf8")
    (idv / "task.md").write_text("统一风格：背景 #FFFFFF，字体 DejaVu Sans；对象 lens 共 2 个。", encoding="utf8")
    (idv / "fig.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<text x="1" y="5">Step <tspan font-weight="700">A</tspan></text></svg>', encoding="utf8")
    p_inv = run(ROOT / "inventory.py", idv, idv / "inv.json")
    try:
        invj = json.loads((idv / "inv.json").read_text(encoding="utf8"))
        fj = [f for f in invj["files"] if f["path"] == "case.json"][0]
        sg = [f for f in invj["files"] if f["path"] == "fig.svg"][0]
        hints = invj["hints"]
        paths = [e["path"] for e in hints["json_fields"]]
        ch["v7k_inventory_hints"] = (
            p_inv.returncode == 0 and sg["texts"] == ["Step A"] and
            fj.get("output_contract_fields") == ["case_id", "figures", "style_config"] and
            "$.style_rules.palette" in paths and "$.objects_required" in paths and
            {"#1F2937", "#FFFFFF"} <= set(hints["hex_colors"]) and
            {"Arial", "DejaVu Sans"} <= set(hints["font_mentions"]))
    except Exception:
        pass

    # l) delivery after copying only final artwork + passing build dir as --work
    cp = dd / "copied_out"; cp.mkdir()
    for name in ("fig1.svg", "fig1.png", "fig2.svg", "fig2.png"):
        shutil.copy(build / name, cp / name)
    shutil.copytree(build / "masters", cp / "masters")
    # case without novel_theory; existing result.json copied to simulate platform rerun
    p_cp = run(ROOT / "deliver.py", dd / "case.json", cp, "--work", build,
               "--status", "complete")
    try:
        manc = json.loads((cp / "series_manifest.json").read_text(encoding="utf8"))
        amc = json.loads((cp / "asset_mapping.json").read_text(encoding="utf8"))
        repc = json.loads((cp / "deliver_report.json").read_text(encoding="utf8"))
        ch["v7l_deliver_copied_build"] = (
            p_cp.returncode == 0 and repc["contract"]["passed"] and
            len(manc["figures"]) == 2 and amc["total_placements"] == 2 and
            amc["assets"]["lens"]["placements"] == 2 and
            manc["figures"][0]["provenance"]["registry_kind"] == "compose" and
            manc["figures"][0]["texts"] == ["Old label", "Protected subtitle", "Lens"] and
            repc["checks"]["asset_master_missing_in_output"] == [])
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
    v6 = bench_v6(out)
    report["v6_checks"] = v6
    report["v6_pass"] = sum(1 for v in v6.values() if v)
    report["v6_total"] = len(v6)
    v7 = bench_v7(out)
    report["v7_checks"] = v7
    report["v7_pass"] = sum(1 for v in v7.values() if v)
    report["v7_total"] = len(v7)
    (out / "bench_report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(totals, ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:60]:60s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")
    print(json.dumps({"v6_pass": report["v6_pass"], "v6_total": report["v6_total"],
                      "v7_pass": report["v7_pass"], "v7_total": report["v7_total"]}))
    if report["v6_pass"] != report["v6_total"]:
        print("v6 failed:", [k for k, v in v6.items() if not v])
    if report["v7_pass"] != report["v7_total"]:
        print("v7 failed:", [k for k, v in v7.items() if not v])

if __name__ == "__main__":
    main()
