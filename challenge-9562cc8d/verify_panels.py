#!/usr/bin/env python3
"""Independent geometry/accounting verifier for panels.py outputs.

Usage: python3 verify_panels.py <source.csv|source.db> <out_dir>
"""
import json
import math
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from vizlib import load_json, read_table, require, sha
from panels import clean


def same(a, b):
    require(math.dist(a, b) < .002, f"SVG mismatch {a} {b}")


def node(root, gid):
    return root.find(".//*[@id='" + gid + "']")


def uses(root, gid, optional=False):
    n = node(root, gid)
    if n is None:
        require(optional, "missing " + gid)
        return []
    return list(n.iter("{http://www.w3.org/2000/svg}use"))


def stats_q(vals):
    if not vals:
        return None
    if len(vals) == 1:
        return [vals[0]] * 3
    return statistics.quantiles(vals, n=4, method="inclusive")


def verify(src, out):
    src, out = Path(src), Path(out)
    cfg = load_json(out / "figure.json")
    run = load_json(out / "run.json")
    m = load_json(out / "mapping.json")
    require(sha(src) == run["source_sha256"], "wrong input version")
    rows, meta = read_table(src, cfg)
    fresh = clean(rows, cfg, meta["header"])
    saved = load_json(out / "rows.json")
    require(len(rows) == len(saved) == m["n_source"], "source row count")
    for a, b in zip(saved, fresh):
        require(a["row"] == b["row"] and a["action"] == b["action"]
                and a["reasons"] == b["reasons"] and a["flags"] == b["flags"],
                "partition/flags mismatch row " + str(a["row"]))
        for name in a["values"]:
            require(a["values"][name]["status"] == b["values"][name]["status"]
                    and a["values"][name]["value"] == b["values"][name]["value"],
                    "cleaning values mismatch row " + str(a["row"]) + " " + name)
    groups = [str(g) for g in cfg["groups"]]
    require(len(m["panels"]) == len(cfg["measures"]), "panel count")
    svg = ET.parse(out / "figure.svg").getroot()
    _, _, W, H = map(float, svg.attrib["viewBox"].split())
    require(abs(W - cfg["width_mm"] * 72 / 25.4) < .01
            and abs(H - cfg["height_mm"] * 72 / 25.4) < .01, "SVG size")
    caption = (out / "caption.txt").read_text(encoding="utf8")
    show_box = bool(cfg.get("show_box", False))
    require(cfg["title"] in caption and cfg["source"] in caption, "caption title/source")
    require("not confidence intervals or error bars" in caption and "Q1-Q3" in caption, "caption interval meaning")
    if show_box:
        require("Tukey boxes" in caption and "within 1.5 IQR" in caption, "caption Tukey box definition")
    group_refs = {}
    seen_all = set()
    for pi, panel in enumerate(m["panels"]):
        letter = panel["letter"]
        spec = cfg["measures"][pi]
        require(panel["measure"] == spec["name"] and panel["letter"] == "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[pi],
                "panel order/label")
        require(f"{panel['label']} ({panel['unit']}):" in caption, "caption panel unit")
        left, bottom, width, height = panel["axes_fraction"]
        x0, x1 = panel["xlim"]
        y0, y1 = panel["ylim"]
        def point(x, y):
            if panel["scale"] == "log":
                yy = (math.log10(y) - math.log10(y0)) / (math.log10(y1) - math.log10(y0))
            else:
                yy = (y - y0) / (y1 - y0)
            return ((left + width * (x - x0) / (x1 - x0)) * W,
                    (1 - (bottom + height * yy)) * H)
        panel_n = 0
        for gi, g in enumerate(groups):
            pts = [(i + 1, e["values"][panel["measure"]]["value"]) for i, e in enumerate(fresh)
                   if e["action"] == "keep" and e["group"] == g
                   and e["values"][panel["measure"]]["status"] == "ok"]
            vals = [v for _, v in pts]
            panel_n += len(vals)
            require(panel["rows_by_group"][g] == [i for i, _ in pts], "row membership")
            require(panel["n_by_group"][g] == len(vals), "n by group")
            require(f"{g} n={len(vals)}" in caption, "caption n")
            ref_q = stats_q(vals)
            require(ref_q is None or (panel["q_by_group"][g] is not None and all(abs(a - b) < 1e-9 for a, b in zip(panel["q_by_group"][g], ref_q))), "quantile mismatch " + letter + " " + g)
            marks = uses(svg, f"observations-{letter}-{gi}", optional=(len(vals) == 0))
            require(len(marks) == len(vals), f"mark count {letter}/{g}")
            if vals:
                refs = {a.get("{http://www.w3.org/1999/xlink}href") for a in marks}
                require(len(refs) == 1, "marker reference ambiguity")
                ref = next(iter(refs))
                if g in group_refs:
                    require(group_refs[g] == ref, "marker shape changed across panels")
                else:
                    require(ref not in group_refs.values(), "groups share one marker shape")
                    group_refs[g] = ref
                require(panel["scale"] != "log" or all(v > 0 for v in vals), "nonpositive on log")
                for j, ((rowno, val), mark) in enumerate(zip(pts, marks)):
                    x = gi - .13 + .22 * ((j * .61803398875 + .5) % 1 - .5)
                    same(point(x, val), (float(mark.get("x")), float(mark.get("y"))))
                    require(m["groups"][gi]["color"].lower() in mark.attrib.get("style", "").lower(),
                            "colour/group mismatch")
                    seen_all.add(rowno)
            if vals:
                med = uses(svg, f"median-{letter}-{gi}")
                require(len(med) == 1, "median node")
                same(point(gi + .14, ref_q[1]), (float(med[0].get("x")), float(med[0].get("y"))))
                path = svg.find(".//*[@id='iqr-" + letter + "-" + str(gi) + "']/{http://www.w3.org/2000/svg}path")
                require(path is not None, "IQR path missing")
                coords = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", path.get("d"))))
                require(len(coords) == 4, "IQR path coordinates")
                same(point(gi + .14, ref_q[0]), coords[:2])
                same(point(gi + .14, ref_q[2]), coords[2:])
            if show_box and vals:
                iqr = ref_q[2] - ref_q[0]
                lo_fence, hi_fence = ref_q[0] - 1.5 * iqr, ref_q[2] + 1.5 * iqr
                wlo = min(v for v in vals if v >= lo_fence)
                whi = max(v for v in vals if v <= hi_fence)
                stored = panel.get("box_by_group", {}).get(g)
                require(stored is not None
                        and all(abs(stored[k] - v) < 1e-9 for k, v in
                                [("q1", ref_q[0]), ("median", ref_q[1]), ("q3", ref_q[2]),
                                 ("whisker_low", wlo), ("whisker_high", whi)]),
                        "box summary mismatch " + letter + " " + g)
                def line_node(gid):
                    path = svg.find(".//*[@id='" + gid + "']/{http://www.w3.org/2000/svg}path")
                    require(path is not None, "missing line node " + gid)
                    c = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", path.get("d"))))
                    require(len(c) == 4, "line coordinate count " + gid)
                    return path, c
                box_path = svg.find(".//*[@id='box-" + letter + "-" + str(gi) + "']/{http://www.w3.org/2000/svg}path")
                require(box_path is not None, "box node missing " + letter + " " + g)
                bc = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", box_path.get("d"))))
                require(len(bc) >= 8, "box path coordinates")
                bx, by = bc[0::2], bc[1::2]
                x_lo, x_hi = point(gi - .17, ref_q[0])[0], point(gi + .17, ref_q[0])[0]
                y_lo, y_hi = point(gi, ref_q[2])[1], point(gi, ref_q[0])[1]
                require(abs(min(bx) - x_lo) < .02 and abs(max(bx) - x_hi) < .02
                        and abs(min(by) - y_lo) < .02 and abs(max(by) - y_hi) < .02,
                        "box bounds mismatch " + letter + " " + g)
                bux = sorted({round(x, 3) for x in bx})
                buy = sorted({round(y, 3) for y in by})
                require(len(bux) == 2 and len(buy) == 2
                        and abs(bux[0] - x_lo) < .02 and abs(bux[1] - x_hi) < .02
                        and abs(buy[0] - y_lo) < .02 and abs(buy[1] - y_hi) < .02,
                        "box corner mismatch " + letter + " " + g)
                require(m["groups"][gi]["color"].lower() in box_path.attrib.get("style", "").lower(),
                        "box colour mismatch")
                _, mc = line_node(f"boxmed-{letter}-{gi}")
                same(point(gi - .17, ref_q[1]), mc[:2])
                same(point(gi + .17, ref_q[1]), mc[2:])
                _, wc = line_node(f"whisker-lo-{letter}-{gi}")
                same(point(gi, ref_q[0]), wc[:2])
                same(point(gi, wlo), wc[2:])
                _, wc2 = line_node(f"whisker-hi-{letter}-{gi}")
                same(point(gi, ref_q[2]), wc2[:2])
                same(point(gi, whi), wc2[2:])
                _, cc = line_node(f"cap-lo-{letter}-{gi}")
                same(point(gi - .075, wlo), cc[:2])
                same(point(gi + .075, wlo), cc[2:])
                _, cc2 = line_node(f"cap-hi-{letter}-{gi}")
                same(point(gi - .075, whi), cc2[:2])
                same(point(gi + .075, whi), cc2[2:])
        if panel_n == 0:
            require(node(svg, "nodata-" + letter) is not None, "empty panel lacks note")
        if panel["scale"] == "log":
            require("[log10]" in caption, "log scale caption missing")
    expected = {e["row"] for e in fresh if e["action"] == "keep"
                and any(v["status"] == "ok" for v in e["values"].values())}
    require(seen_all <= expected, "mark from excluded row")
    # Every kept row with at least one valid panel must appear in that panel; counted above.
    require(m["n_kept_any"] == len(expected), "kept count")
    with Image.open(out / "figure.png") as im:
        require(all(abs(r - cfg["dpi"]) < .02 for r in im.info["dpi"]), "PNG dpi")
        require(all(abs(z - mm * cfg["dpi"] / 25.4) < 1.2
                    for z, mm in zip(im.size, [cfg["width_mm"], cfg["height_mm"]])), "PNG dimensions")
    require((out / "gray.png").exists(), "grayscale proof missing")
    with Image.open(out / "gray.png") as im:
        require(im.mode == "L", "gray.png must be luminance")
    pdf = (out / "figure.pdf").read_bytes()
    require(b"/FontFile2" in pdf and b"/Type3" not in pdf, "verify embedded TrueType PDF fonts")
    acc = load_json(out / "accessibility.json")
    require(acc["checks"]["markers_distinct"], "accessibility marker check")
    require(len(acc["series"]) == len(groups), "accessibility group coverage")
    for name, digest in run["files"].items():
        require(sha(out / name) == digest, "modified file " + name)
    print("verified", len(m["panels"]), "panels,", len(seen_all), "source rows,", len(groups),
          "groups, positions, quantiles, exports, fonts, hashes")


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:3]))