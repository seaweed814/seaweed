#!/usr/bin/env python3
"""Independent verifier for heatmap.py outputs.

Usage: python3 verify_heatmap.py <source.csv|source.db> <out_dir>
"""
import csv
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from vizlib import load_json, read_table, require, sha
from heatmap import clean_matrix, compute_matrix


def close(a, b, tol=1e-8):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol


def parse_floats(d):
    return list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", d)))


def node(root, gid):
    return root.find(".//*[@id='" + gid + "']")


def independent_holm(pairs):
    valid = sorted([(k, p) for k, p in pairs if p is not None], key=lambda z: z[1])
    out, prev, m = {}, 0.0, len(valid)
    for i, (k, p) in enumerate(valid):
        prev = max(prev, min(1.0, p * (m - i)))
        out[k] = prev
    return out


def main():
    src, out = map(Path, sys.argv[1:3])
    cfg = load_json(out / "figure.json")
    run = load_json(out / "run.json")
    mapping = load_json(out / "mapping.json")
    require(sha(src) == run["source_sha256"], "wrong input version")
    rows, meta = read_table(src, cfg)
    fresh = clean_matrix(rows, cfg, meta["header"])
    saved = load_json(out / "rows.json")
    require(len(saved) == len(fresh) == len(rows), "row count")
    for a, b in zip(saved, fresh):
        require(a["row"] == b["row"] and a["action"] == b["action"]
                and a["reasons"] == b["reasons"] and a["flags"] == b["flags"], "row audit mismatch")
        for name in a["values"]:
            require(a["values"][name]["status"] == b["values"][name]["status"]
                    and a["values"][name]["value"] == b["values"][name]["value"],
                    "value audit mismatch row " + str(a["row"]))
    measures = cfg["measures"]
    min_n = int(cfg.get("min_n", 3))
    pair_rows, lookup, R, N, valid, constant = compute_matrix(fresh, measures, min_n)
    require(mapping["variables"] and len(mapping["variables"]) == len(measures), "variable count")
    for i, v in enumerate(mapping["variables"]):
        require(v["name"] == measures[i], "variable order")
        require(v["n_valid"] == len(valid[measures[i]]) and v["constant"] == bool(constant[measures[i]]),
                "variable valid n/constant")
    # Recompute CSV and compare every field, including independent Holm adjustment.
    with (out / "correlations.csv").open(encoding="utf8") as f:
        csv_rows = list(csv.DictReader(f))
    require(len(csv_rows) == len(pair_rows), "CSV pair count")
    by_key = {(r["var1"], r["var2"]): r for r in csv_rows}
    hp = independent_holm([((r["var1"], r["var2"]), r["pearson_p"]) for r in
                           [dict(var1=q["var1"], var2=q["var2"], pearson_p=q["p"]) for q in pair_rows]])
    hs = independent_holm([((r["var1"], r["var2"]), r["spearman_p"]) for r in
                           [dict(var1=q["var1"], var2=q["var2"], spearman_p=q["spearman_p"]) for q in pair_rows]])
    for rec in pair_rows:
        key = (rec["var1"], rec["var2"])
        require(key in by_key, "missing CSV pair " + str(key))
        got = by_key[key]
        require(int(got["n"]) == rec["n"], "n mismatch " + str(key))
        for col in ("pearson_r", "ci_low", "ci_high", "p", "spearman_rho", "spearman_p", "delta_r_rho"):
            want = rec[col]
            val = float(got[col]) if got[col] not in ("", None) else None
            require(close(val, want, 2e-8), f"{col} mismatch {key}: {val} vs {want}")
        for col, want in [("holm_p", hp.get(key)), ("spearman_holm_p", hs.get(key))]:
            val = float(got[col]) if got[col] not in ("", None) else None
            require(close(val, want, 2e-8), f"{col} mismatch {key}")
        require(got["warnings"] == rec["warnings"], "warning mismatch " + str(key))
    mapping_pairs = len(pair_rows)
    require(mapping["pair_count"] == mapping_pairs, "pair count")
    require(mapping["tested_pairs"] == sum(1 for r in pair_rows if r["pearson_r"] is not None), "tested count")
    # SVG geometry and cell colours/annotations.
    svg = ET.parse(out / "figure.svg").getroot()
    _, _, W, H = map(float, svg.attrib["viewBox"].split())
    require(abs(W - cfg["width_mm"] * 72 / 25.4) < .01
            and abs(H - cfg["height_mm"] * 72 / 25.4) < .01, "SVG size")
    left, bottom, width, height = mapping["axes_fraction"]
    x0, x1 = mapping["xlim"]
    y0, y1 = mapping["ylim"]
    def px(x):
        return (left + width * (x - x0) / (x1 - x0)) * W
    def py(y):
        return (1 - (bottom + height * (y - y0) / (y1 - y0))) * H
    m = len(measures)
    expected_cells = [(i, j) for i in range(m) for j in range(m)
                      if (cfg.get("layout", "lower") != "lower" or j <= i)]
    require(len(mapping["cells"]) == len(expected_cells), "drawn cell count")
    by_cell = {(c["row"], c["col"]): c for c in mapping["cells"]}
    flags_seen = 0
    for (i, j) in expected_cells:
        require((i, j) in by_cell, "mapping cell missing")
        mc = by_cell[(i, j)]
        require(close(mc["r"], R[i][j], 1e-10), "matrix r mismatch")
        if N[i][j] is not None:
            require(mc["n"] == N[i][j], "matrix n mismatch")
        cell = node(svg, f"cell-{i}-{j}")
        require(cell is not None, f"SVG cell missing {i},{j}")
        path = cell.find("{http://www.w3.org/2000/svg}path")
        require(path is not None, "cell path missing")
        coords = parse_floats(path.get("d"))
        require(len(coords) >= 8, "cell path coordinates")
        xs, ys = coords[0::2], coords[1::2]
        require(abs(min(xs) - px(j)) < .25 and abs(max(xs) - px(j + 1)) < .25,
                f"cell x bounds {i},{j}")
        require(abs(min(ys) - py(i)) < .25 and abs(max(ys) - py(i + 1)) < .25,
                f"cell y bounds {i},{j}")
        # Every vertex must sit on one of the four cell corners (not merely keep the bounds).
        ux = sorted({round(x, 3) for x in xs})
        uy = sorted({round(y, 3) for y in ys})
        require(len(ux) == 2 and len(uy) == 2
                and abs(ux[0] - px(j)) < .25 and abs(ux[1] - px(j + 1)) < .25
                and abs(uy[0] - py(i)) < .25 and abs(uy[1] - py(i + 1)) < .25,
                f"cell corner mismatch {i},{j}")
        style = path.attrib.get("style", "")
        require("fill: " + mc["color"].lower() in style.lower(), "cell fill mismatch")
        text_node = node(svg, f"celltext-{i}-{j}")
        if cfg.get("annotate", True):
            require(text_node is not None, f"annotation missing {i},{j}")
            require(mc["text"] == ("n/a" if mc["r"] is None else f"{mc['r']:+.2f}"), "annotation text")
            require(len(list(text_node)) > 0, "annotation rendered empty")
            tr = text_node.find(".//{http://www.w3.org/2000/svg}g")
            if tr is not None and tr.attrib.get("transform"):
                nums = parse_floats(tr.attrib["transform"])
                if len(nums) >= 2:
                    require(px(j) - 2 <= nums[0] <= px(j + 1) + 2
                            and py(i) - 2 <= nums[1] <= py(i + 1) + 2, "annotation outside cell")
        flag_node = node(svg, f"flag-{i}-{j}")
        if mc["flag"]:
            flags_seen += 1
            require(flag_node is not None, "flag dot missing")
        else:
            require(flag_node is None, "unexpected flag dot")
    require(flags_seen == mapping["flagged_pairs"], "flag count")
    require(node(svg, "colorbar") is not None, "colorbar missing")
    require(mapping["vmin"] == -1.0 and mapping["vmax"] == 1.0, "colour limits must be fixed")
    caption = (out / "caption.txt").read_text(encoding="utf8")
    require(cfg["title"] in caption and cfg["source"] in caption, "caption title/source")
    require("fixed from -1 to +1" in caption and "Pairwise n ranges" in caption, "caption scale/n")
    require("Holm-adjusted" in caption and "Spearman" in caption, "caption methods")
    require(f"{mapping['flagged_pairs']} pairs carry a dot flag" in caption, "caption flags")
    require(f"{len(rows)} records" in caption and f"{mapping['n_excluded']} excluded" in caption, "caption counts")
    with Image.open(out / "figure.png") as im:
        require(all(abs(r - cfg["dpi"]) < .02 for r in im.info["dpi"]), "PNG dpi")
        require(all(abs(z - mm * cfg["dpi"] / 25.4) < 1.2
                    for z, mm in zip(im.size, [cfg["width_mm"], cfg["height_mm"]])), "PNG dimensions")
    with Image.open(out / "gray.png") as im:
        require(im.mode == "L", "gray proof")
    pdf = (out / "figure.pdf").read_bytes()
    require(b"/FontFile2" in pdf and b"/Type3" not in pdf, "embedded TrueType PDF fonts")
    acc = load_json(out / "accessibility.json")
    require(acc["checks"]["signed_numeric_annotations"] and acc["checks"]["fixed_zero_centered_scale"],
            "accessibility heatmap checks")
    for name, digest in run["files"].items():
        require(sha(out / name) == digest, "modified file " + name)
    print("verified", len(expected_cells), "cells,", len(pair_rows), "pairs,", flags_seen,
          "flags, correlations/Holm, geometry, fonts, hashes")


if __name__ == "__main__":
    main()
