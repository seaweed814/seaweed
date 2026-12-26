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
    (out / "bench_report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(totals, ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:60]:60s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")
    print(json.dumps({"v6_pass": report["v6_pass"], "v6_total": report["v6_total"]}))
    if report["v6_pass"] != report["v6_total"]:
        print("v6 failed:", [k for k, v in v6.items() if not v])

if __name__ == "__main__":
    main()
