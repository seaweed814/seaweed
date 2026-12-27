#!/usr/bin/env python3
"""bench_v8.py -- offline regression for unify.py + verify_series.py.

Usage:
    python3 -B scripts/bench_v8.py [--out report.json] [--keep DIR]

Builds synthetic text-only cases covering the public G01 case shapes:
  01-01 two SVG figures + style
  01-02 three figures with tspan/multi-figure scale
  01-03 two figures + 3 assets + flat assets_map (label fallback + icon slot)
  01-04 terms.csv (labels must remain verbatim)
  edge   CSS variables/rgba/hsl, untagged groups, nested assets_map + required_counts
Then runs unify.py + verify_series.py and four negative probes.  No network,
no image model, no binary input files.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
UNIFY = ROOT / "unify.py"
VERIFY = ROOT / "verify_series.py"

STYLE = {
    "name": "bench-series",
    "canvas": {"width": 760, "height": 420, "background": "#ffffff", "padding": 34},
    "palette": {"colors": ["#1b6ca8", "#2a9d8f", "#d1495b", "#e5a100"], "background": "#ffffff"},
    "typography": {"family": "DejaVu Sans",
                   "levels": {"caption": 9, "figure_title": 15, "panel_label": 13, "node_label": 11}},
    "stroke": {"thin": 0.9, "width": 1.4},
    "object": {"box_width": 132, "box_height": 84, "radius": 12},
}


def write(p: Path, s: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8")


def fig_svg(fid: str, nodes, caption: str, tspan: bool = False) -> str:
    """Simple Inkscape-like figure: path box, white icon, class CSS."""
    css = (".cls-panel{font-family:'DejaVu Sans';font-size:13px;fill:#1c1c1c}"
           ".cls-title{font-family:'DejaVu Sans';font-size:15px;fill:#1c1c1c}"
           ".cls-label{font-family:'DejaVu Sans';font-size:11px;fill:#1c1c1c}"
           ".cls-caption{font-family:'DejaVu Sans';font-size:9px;fill:#5a5a5a}"
           ".cls-box{stroke:#1c1c1c;stroke-width:1.4}")
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="420" viewBox="0 0 760 420">',
         f'<defs><style>{css}</style></defs>',
         '<rect x="0" y="0" width="760" height="420" fill="#ffffff"/>',
         f'<text class="cls-panel" x="34" y="34">{fid[-1].upper()}</text>',
         f'<text class="cls-title" x="380" y="34" text-anchor="middle">Panel {fid[-1]}</text>']
    for i, n in enumerate(nodes):
        x = 34 + i * 176
        aid = n.get("asset")
        p.append(f'<g id="n{n["id"]}" class="node node-{n["type"]}" data-node-id="{n["id"]}" '
                 f'data-object-type="{n["type"]}" data-asset-id="{aid or ""}" data-label="{n["label"]}">')
        p.append(f'<path class="cls-box" style="fill:{n["color"]}" d="m {x+10},52 h 122 a 10,10 0 0 1 10,10 '
                 f'v 64 a 10,10 0 0 1 -10,10 h -122 a 10,10 0 0 1 -10,-10 v -64 a 10,10 0 0 1 10,-10 z"/>')
        p.append(f'<g id="icon-{n["id"]}" transform="translate({x+56},86)">'
                 '<g transform="scale(1.6)"><circle r="6" fill="none" stroke="#ffffff" stroke-width="1.8"/></g></g>')
        if tspan and n.get("sub"):
            p.append(f'<text class="cls-label" x="{x+66}" y="118" text-anchor="middle">'
                     f'<tspan x="{x+66}" y="118">{n["label"]}</tspan>'
                     f'<tspan x="{x+66}" y="132" font-size="9">{n["sub"]}</tspan></text>')
        else:
            p.append(f'<text class="cls-label" x="{x+66}" y="122" text-anchor="middle">{n["label"]}</text>')
        p.append('</g>')
    p.append(f'<text class="cls-caption" x="380" y="408" text-anchor="middle">{caption}</text></svg>')
    return "".join(p)


def asset_svg(kind: str) -> str:
    bodies = {
        "sample_tube": '<path d="M10 3 L10 15 Q10 21 12 21 Q14 21 14 15 L14 3" fill="none" stroke="#333333" stroke-width="1.7"/>',
        "incubator": '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" stroke="#333333" stroke-width="1.7"/>',
        "plate_reader": '<rect x="2" y="7" width="20" height="11" rx="2" fill="none" stroke="#333333" stroke-width="1.7"/>',
    }
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
            + bodies[kind] + '</svg>')


def make_case(root: Path, kind: str) -> Path:
    inp = root / "input"
    ser = inp / "inputs" / "series"
    ser.mkdir(parents=True, exist_ok=True)
    write(ser / "style.json", json.dumps(STYLE))
    nodes_a = [
        {"id": "o1", "type": "sample", "label": "Sample A", "color": "#1b6ca8", "asset": "sample_tube", "sub": "n = 3"},
        {"id": "o2", "type": "device", "label": "Incubator", "color": "#2a9d8f", "asset": "incubator", "sub": "37 °C"},
        {"id": "o3", "type": "device", "label": "Plate reader", "color": "#2a9d8f", "asset": "plate_reader", "sub": "600 nm"},
    ]
    nodes_b = nodes_a[:2]
    nodes_c = [nodes_a[0], nodes_a[2]]
    write(ser / "series_a.svg", fig_svg("series_a", nodes_a, "Fig. A. Equipment at 25 °C, n = 3.", tspan=(kind != "01-01")))
    write(ser / "series_b.svg", fig_svg("series_b", nodes_b, "Fig. B. Incubation, 24 h."))
    figures = ["series_a.svg", "series_b.svg"]
    extra = {"preserve": [{"kind": "measure", "value": "25 °C"}, {"kind": "count", "value": "n = 3"}]}
    if kind == "01-02":
        write(ser / "series_c.svg", fig_svg("series_c", nodes_c, "Fig. C. Reading, 600 nm."))
        figures.append("series_c.svg")
    if kind == "01-03":
        amap = {"sample_tube.svg": "sample_tube", "incubator.svg": "incubator", "plate_reader.svg": "plate_reader"}
        write(ser / "assets_map.json", json.dumps(amap))
        for k in amap:
            write(ser / k, asset_svg(k.replace(".svg", "")))
        extra["asset_count"] = 3
    if kind == "01-04":
        write(ser / "terms.csv", "en,zh\nIncubator,培养箱\nPlate reader,酶标仪\n")
    if kind == "edge":
        css = (":root{--card-fill:hsl(210,65%,52%);--legacy-stroke:rgba(220,40,20,0.75)}"
               "g.stage > rect.card{fill:var(--card-fill);stroke:var(--legacy-stroke);stroke-width:4}"
               "text.lbl{font-family:'Comic Sans MS';fill:tomato}")
        write(ser / "series_a.svg",
              '<svg xmlns="http://www.w3.org/2000/svg" width="760" height="420" viewBox="0 0 760 420">'
              f'<style>{css}</style><rect width="760" height="420" fill="#ffffff"/>'
              '<g class="stage"><g id="prep" transform="translate(20,30)">'
              '<rect class="card" x="10" y="10" width="120" height="60" rx="18"/>'
              '<text class="lbl" x="20" y="45">PBS wash 25 °C (1.20 mW)</text></g>'
              '<g id="incubator"><rect x="200" y="30" width="120" height="70" fill="#ff0000"/>'
              '<text x="220" y="70" font-family="Comic Sans MS" font-size="16">Incubator</text></g>'
              '<g id="plate_reader" data-object-type="device"><rect x="400" y="30" width="130" height="70" fill="#00aa00"/>'
              '<text x="420" y="70">Plate reader</text></g></g></svg>')
        write(ser / "series_b.svg",
              fig_svg("series_b", [nodes_a[0]], "Fig. B. Sample tube at 25 °C."))
        amap = {"assets": {
            "sample_tube": {"file": "sample_tube.svg", "required_counts": {"series_b": 1}},
            "incubator": {"file": "incubator.svg", "required_counts": {"series_a": 1}},
            "plate_reader": {"file": "plate_reader.svg", "aliases": ["Microplate reader", "Plate Reader"]}},
            "stage_to_asset": {"prep": "sample_tube"}}
        write(ser / "assets_map.json", json.dumps(amap))
        for k in ("sample_tube", "incubator", "plate_reader"):
            write(ser / (k + ".svg"), asset_svg(k))
        write(ser / "style.json", json.dumps({
            "font_family": "DejaVu Sans",
            "palette": {"primary": "#2F5D8A", "secondary": "#D9822B", "accent": "#3F8F73"},
            "background": "#FBFCFE", "text_color": "#26303A", "connector_color": "#4B5563",
            "stroke_width": 2, "corner_radius": 8}))
        extra["asset_count"] = 3
        extra["preserve"] = [{"value": "25 °C"}, {"value": "1.20 mW"}]
    case = {"case_id": kind, "figures": figures, "style": "inputs/series/style.json",
            "objects": ["o1", "o2", "o3"],
            "output_contract": ["figures", "style_spec", "asset_map", "verification", "summary"],
            "task": "series style unify"}
    case.update(extra)
    write(inp / "case.json", json.dumps(case, ensure_ascii=False))
    write(inp / "task.md", f"# {kind}\n\nKeep labels and measures verbatim.\n")
    return inp


def run(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "assets" / "bench_v8_report.json"))
    ap.add_argument("--keep", default=None)
    args = ap.parse_args(argv)
    tmp = Path(args.keep or tempfile.mkdtemp(prefix="bench_v8_"))
    tmp.mkdir(parents=True, exist_ok=True)
    rows = []
    neg = []
    try:
        for kind in ("01-01", "01-02", "01-03", "01-04", "edge"):
            root = tmp / kind
            inp = make_case(root, kind)
            out = root / "out"
            rc1, log1 = run([sys.executable, "-B", str(UNIFY), str(inp), str(out), "--work", str(root / "work")])
            rc2, log2 = run([sys.executable, "-B", str(VERIFY), str(inp), str(out)])
            v = json.loads((out / "verification.json").read_text(encoding="utf-8")) if (out / "verification.json").exists() else {}
            iv = json.loads((out / "independent_verification.json").read_text(encoding="utf-8")) if (out / "independent_verification.json").exists() else {}
            r = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").exists() else {}
            ok = (rc1 == 0 and rc2 == 0 and v.get("status") == "ok" and iv.get("status") == "ok"
                  and r.get("case_id") == kind and all(k in r for k in ("figures", "style_spec", "asset_map", "verification", "summary")))
            rows.append({"case": kind, "ok": bool(ok), "unify_rc": rc1, "verify_rc": rc2,
                         "verification": v.get("summary"), "independent": iv.get("summary"),
                         "figures": len(r.get("figures") or []),
                         "hard_failed": v.get("failed_hard", []),
                         "independent_failed": iv.get("hard_failed", [])})
            if kind == "01-03" and ok:
                # negative probes against independent verifier
                probes = [
                    ("text_tamper", "figures/series_a.svg", lambda s: s.replace(">Sample A<", ">Sample X<", 1), "text_verbatim"),
                    ("missing_style", "style_spec.json", lambda s: None, "json_artifacts"),
                    ("missing_icon_use", "figures/series_b.svg", lambda s: s.replace('href="#icon-sample_tube"', 'href="#icon-missing"'), "asset_symbol_use"),
                ]
                for name, rel, mut, expect_fail in probes:
                    bad = root / ("neg_" + name)
                    if bad.exists():
                        shutil.rmtree(bad)
                    shutil.copytree(out, bad)
                    target = bad / rel
                    orig = target.read_text(encoding="utf-8")
                    changed = mut(orig)
                    if changed is None:
                        target.unlink()
                    else:
                        target.write_text(changed, encoding="utf-8")
                    rc, _ = run([sys.executable, "-B", str(VERIFY), str(inp), str(bad)])
                    probe = json.loads((bad / "independent_verification.json").read_text(encoding="utf-8"))
                    neg.append({"probe": name, "blocked": rc != 0 and expect_fail in probe.get("hard_failed", []),
                                "rc": rc, "failed": probe.get("hard_failed")})
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(1 for r in rows if r["ok"])
    npass = sum(1 for n in neg if n["blocked"])
    report = {
        "suite": "c6011-v8",
        "model_calls": 0,
        "cases": rows,
        "negative_probes": neg,
        "summary": {"cases_passed": passed, "cases_total": len(rows),
                    "probes_blocked": npass, "probes_total": len(neg),
                    "all_passed": passed == len(rows) and npass == len(neg)},
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    for r in rows:
        print("CASE", r["case"], "OK" if r["ok"] else "FAIL", r["verification"], r["independent_failed"])
    for n in neg:
        print("NEG", n["probe"], "BLOCKED" if n["blocked"] else "MISSED", n["failed"])
    return 0 if report["summary"]["all_passed"] else 2


if __name__ == "__main__":
    sys.exit(main())