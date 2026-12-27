#!/usr/bin/env python3
"""Independent statistics/geometry/accounting verifier for bars.py outputs.

Usage: python3 verify_bars.py <source.csv|source.db> <out_dir>
"""
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from vizlib import load_json, read_table, require, sha, t_crit_975
from bars import clean_bars


def same(a, b, tol=.004):
    require(math.dist(a, b) < tol, f"SVG mismatch {tuple(round(x, 3) for x in a)} vs {tuple(round(x, 3) for x in b)}")


def path_coords(svg, gid):
    path = svg.find(".//*[@id='" + gid + "']/{http://www.w3.org/2000/svg}path")
    require(path is not None, "missing SVG node " + gid)
    return list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", path.get("d"))))


def ref_stats(vals, err):
    n = len(vals)
    mean = sum(vals) / n
    if n < 2:
        return dict(n=n, mean=mean, sd=None, se=None, half=None, lo=None, hi=None)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    se = sd / math.sqrt(n)
    if err == "none":
        half = None
    elif err == "sd":
        half = sd
    elif err == "sem":
        half = se
    else:
        half = t_crit_975(n - 1) * se
    return dict(n=n, mean=mean, sd=sd, se=se, half=half,
                lo=None if half is None else mean - half,
                hi=None if half is None else mean + half)


def verify(src, out):
    src, out = Path(src), Path(out)
    cfg = load_json(out / "figure.json")
    run = load_json(out / "run.json")
    m = load_json(out / "mapping.json")
    require(cfg.get("kind") == "bars" and m.get("kind") == "bars", "not a bars output")
    require(sha(src) == run["source_sha256"], "wrong input version")
    rows, meta = read_table(src, cfg)
    fresh = clean_bars(rows, cfg, meta["header"])
    saved = load_json(out / "rows.json")
    require(len(rows) == len(saved) == m["n_source"], "source row count")
    for a, b in zip(saved, fresh):
        require(a["row"] == b["row"] and a["action"] == b["action"]
                and a["reasons"] == b["reasons"] and a["flags"] == b["flags"]
                and a["category"] == b["category"], "row partition mismatch " + str(a["row"]))
        for k in a["values"]:
            require(a["values"][k]["status"] == b["values"][k]["status"]
                    and a["values"][k]["value"] == b["values"][k]["value"],
                    "cleaning value mismatch row " + str(a["row"]))
    cats = [str(c) for c in cfg["categories"]]
    err = cfg.get("error", "sd")
    kept = [e for e in fresh if e["action"] == "keep"]
    require(len(kept) == m["n_kept_any"], "kept count")
    require(m["n_excluded"] == len(rows) - len(kept), "excluded count")
    require(len(m["categories"]) == len(cats), "category count")
    svg = ET.parse(out / "figure.svg").getroot()
    _, _, W, H = map(float, svg.attrib["viewBox"].split())
    require(abs(W - cfg["width_mm"] * 72 / 25.4) < .01
            and abs(H - cfg["height_mm"] * 72 / 25.4) < .01, "SVG size")
    left, bottom, width, height = m["axes_fraction"]
    x0, x1 = m["xlim"]
    y0, y1 = m["ylim"]
    bw = m["bar_width"]
    require(y0 <= 0.0 <= y1, "bars must include zero baseline")
    def point(xv, yv):
        return ((left + width * (xv - x0) / (x1 - x0)) * W,
                (1 - (bottom + height * (yv - y0) / (y1 - y0))) * H)
    caption = (out / "caption.txt").read_text(encoding="utf8")
    require(cfg["title"] in caption and cfg["source"] in caption, "caption title/source")
    if err == "sd":
        require("sample SD" in caption and "not standard error" in caption, "caption SD meaning")
    elif err == "sem":
        require("standard error" in caption and "not +/-1 SD" in caption, "caption SEM meaning")
    elif err == "ci95":
        require("95% confidence interval of the mean" in caption
                and "t critical" in caption, "caption CI meaning")
    else:
        require("no error bars" in caption, "caption no-error meaning")
    require("baseline fixed at zero" in caption and "Value accounting" in caption,
            "caption baseline/accounting")
    # Independent recomputation of n/mean/SD/SE/interval for every category.
    expected_counts = [0, 0, 0]
    for i, c in enumerate(cats):
        vals = [e["values"][cfg["y"]]["value"] for e in kept if e["category"] == c]
        require(len(vals) > 0, "empty category " + c)
        ref = ref_stats(vals, err)
        rec = m["categories"][i]
        require(rec["category"] == c and rec["n"] == ref["n"], "category/n mismatch " + c)
        require(rec["rows"] == [e["row"] for e in kept if e["category"] == c], "row ids " + c)
        for k in ("mean", "sd", "se", "err_half", "y_low", "y_high"):
            a, b = rec.get(k), ref[{"err_half": "half", "y_low": "lo", "y_high": "hi"}.get(k, k)]
            require((a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-9),
                    f"{k} mismatch {c}: {a} vs {b}")
        require(f"{c} n={ref['n']}" in caption, "caption n for " + c)
        require(len(rec["points"]) == ref["n"], "point count " + c)
        # SVG bar rectangle bounds (4 corners; collect x/y bbox).
        bc = path_coords(svg, f"bar-{i}")
        require(len(bc) >= 8 and len(bc) % 2 == 0, "bar path coords " + c)
        bx, by = bc[0::2], bc[1::2]
        ylo = min(0.0, rec["mean"])
        yhi = max(0.0, rec["mean"])
        pleft = point(i - bw / 2, ylo)[0]
        pright = point(i + bw / 2, yhi)[0]
        ptop = point(i, yhi)[1]
        pbottom = point(i, ylo)[1]
        require(abs(min(bx) - pleft) < .006 and abs(max(bx) - pright) < .006
                and abs(min(by) - ptop) < .006 and abs(max(by) - pbottom) < .006,
                "bar geometry mismatch " + c)
        mrect = rec["bar_rect"]
        require(abs(mrect[0] - min(bx)) < .006 and abs(mrect[1] - min(by)) < .006
                and abs(mrect[2] - (max(bx) - min(bx))) < .006
                and abs(mrect[3] - (max(by) - min(by))) < .006, "mapping bar rect " + c)
        if ref["half"] is None:
            require(svg.find(".//*[@id='err-" + str(i) + "']") is None,
                    "error bar drawn for n<2 or error=none: " + c)
        else:
            ec = path_coords(svg, f"err-{i}")
            require(len(ec) == 4, "error bar coord count " + c)
            same((ec[0], ec[1]), point(i, ref["lo"]))
            same((ec[2], ec[3]), point(i, ref["hi"]))
            for tag, yv in (("lo", ref["lo"]), ("hi", ref["hi"])):
                cc = path_coords(svg, f"cap-{tag}-{i}")
                require(len(cc) == 4, "cap coord count " + c)
                same((cc[0], cc[1]), point(i - .11, yv))
                same((cc[2], cc[3]), point(i + .11, yv))
        # Points are mapped into the plot area and never outside the bar's slot.
        for xv, yv, rno in rec["points"]:
            require(i - bw / 2 - 1e-9 <= xv <= i + bw / 2 + 1e-9, "point x outside bar " + c)
            require(y0 - 1e-9 <= yv <= y1 + 1e-9, "point y outside axis " + c)
            require(rno in rec["rows"], "point row not in category " + c)
    # Accounting and exports.
    acct = {"zero": 0, "missing": 0, "invalid": 0}
    for e in fresh:
        for v in e["values"].values():
            st = v["status"]
            if st == "missing":
                acct["missing"] += 1
            elif st == "ok" and v.get("value") == 0:
                acct["zero"] += 1
            elif st != "ok":
                acct["invalid"] += 1
    require(m["n_kept_any"] == len(kept) and m["counts"].get("keep", 0) == len(kept), "counts")
    require(m.get("error") == err and m["error_definition"], "error metadata")
    mm = load_json(out / "mapping.json")
    require(mm["n_source"] == len(rows), "mapping n_source")
    with Image.open(out / "figure.png") as im:
        require(all(abs(r - cfg["dpi"]) < .02 for r in im.info["dpi"]), "PNG dpi")
        require(all(abs(z - mm2 * cfg["dpi"] / 25.4) < 1.2
                    for z, mm2 in zip(im.size, [cfg["width_mm"], cfg["height_mm"]])), "PNG size")
    with Image.open(out / "gray.png") as im:
        require(im.mode == "L", "gray.png must be luminance")
    pdf = (out / "figure.pdf").read_bytes()
    require(b"/FontFile2" in pdf and b"/Type3" not in pdf, "embedded TrueType PDF fonts")
    acc = load_json(out / "accessibility.json")
    require(acc["checks"]["direct_labels"] and acc["series"], "accessibility record")
    s = load_json(out / "summary.json")
    require(s["kind"] == "bars" and s["chart"] in ("bar_mean_error", "bar_mean"), "summary chart")
    require(s["n_zero_values"] == acct["zero"] and s["n_missing_values"] == acct["missing"]
            and s["n_invalid_values"] == acct["invalid"], "summary accounting")
    require(s["missing_zero_tracking"]["measured_zero_values"] == acct["zero"], "mzt accounting")
    for name, digest in run["files"].items():
        require((out / name).is_file() and sha(out / name) == digest, "modified file " + name)
    print("verified", len(cats), "bars,", len(kept), "source rows, error", err,
          "means/intervals/geometry, exports, fonts, hashes")


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:3]))
