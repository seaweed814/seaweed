#!/usr/bin/env python3
"""Independent geometry/OLS verifier for scatter.py outputs.

Usage: python3 verify_scatter.py <source.csv|source.db> <out_dir>
"""
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from vizlib import fmt_p, load_json, read_table, require, sha
from scatter import clean_scatter, p_from_t, t_crit_975


def same(a, b, tol=.002):
    require(math.dist(a, b) < tol, f"SVG mismatch {a} {b}")


def node(root, gid):
    return root.find(".//*[@id='" + gid + "']")


def uses(root, gid, optional=False):
    n = node(root, gid)
    if n is None:
        require(optional, "missing " + gid)
        return []
    return list(n.iter("{http://www.w3.org/2000/svg}use"))


def floats(d):
    return list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", d)))


def expected_grid(points, cfg):
    n = len(points)
    if n < 3:
        return None
    xlog, ylog = cfg.get("xscale") == "log", cfg.get("yscale") == "log"
    tx = [math.log10(x) if xlog else x for x, _ in points]
    ty = [math.log10(y) if ylog else y for _, y in points]
    mx, my = sum(tx) / n, sum(ty) / n
    sxx = sum((a - mx) ** 2 for a in tx)
    syy = sum((b - my) ** 2 for b in ty)
    sxy = sum((a - mx) * (b - my) for a, b in zip(tx, ty))
    if sxx <= 0 or syy <= 0:
        return None
    slope = sxy / sxx
    intercept = my - slope * mx
    r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    r2 = r * r
    sse = sum((b - (intercept + slope * a)) ** 2 for a, b in zip(tx, ty))
    s = math.sqrt(max(0.0, sse / (n - 2)))
    se = s / math.sqrt(sxx)
    tc = t_crit_975(n - 2)
    p = 0.0 if abs(slope / max(se, 1e-300)) > 1e150 else p_from_t(slope / se, n - 2)
    lo_t, hi_t = min(tx), max(tx)
    grid = []
    for i in range(80):
        g = lo_t + (hi_t - lo_t) * i / 79
        yhat = intercept + slope * g
        half = tc * s * math.sqrt(1.0 / n + (g - mx) ** 2 / sxx)
        if ylog:
            yc, yl, yh = 10 ** yhat, 10 ** (yhat - half), 10 ** (yhat + half)
        else:
            yc, yl, yh = yhat, yhat - half, yhat + half
        grid.append(dict(x=10 ** g if xlog else g, y=yc, y_lo=yl, y_hi=yh))
    return dict(n=n, slope=slope, intercept=intercept, r=r, r2=r2, p=p,
                slope_ci=[slope - tc * se, slope + tc * se], t_crit=tc,
                grid=grid, line_first=[grid[0]["x"], grid[0]["y"]],
                line_last=[grid[-1]["x"], grid[-1]["y"]])


def close(a, b, tol=1e-8):
    return abs(a - b) <= max(tol, tol * max(abs(a), abs(b)))


def main():
    src, out = map(Path, sys.argv[1:3])
    cfg = load_json(out / "figure.json")
    run = load_json(out / "run.json")
    m = load_json(out / "mapping.json")
    require(sha(src) == run["source_sha256"], "wrong input version")
    rows, meta = read_table(src, cfg)
    fresh = clean_scatter(rows, cfg, meta["header"])
    saved = load_json(out / "rows.json")
    require(len(saved) == len(fresh) == len(rows), "row count")
    for a, b in zip(saved, fresh):
        require(a["row"] == b["row"] and a["action"] == b["action"]
                and a["reasons"] == b["reasons"] and a["flags"] == b["flags"], "row audit mismatch")
        for axis in ("x", "y"):
            require(a["values"][axis]["status"] == b["values"][axis]["status"]
                    and a["values"][axis]["value"] == b["values"][axis]["value"],
                    "value audit mismatch row " + str(a["row"]))
    groups = [str(g) for g in cfg["groups"]]
    svg = ET.parse(out / "figure.svg").getroot()
    _, _, W, H = map(float, svg.attrib["viewBox"].split())
    require(abs(W - cfg["width_mm"] * 72 / 25.4) < .01
            and abs(H - cfg["height_mm"] * 72 / 25.4) < .01, "SVG size")
    left, bottom, width, height = m["axes_fraction"]
    x0, x1 = m["xlim"]
    y0, y1 = m["ylim"]
    xlog, ylog = cfg.get("xscale") == "log", cfg.get("yscale") == "log"
    if xlog:
        require(x0 > 0 and x1 > 0, "log x limits")
    if ylog:
        require(y0 > 0 and y1 > 0, "log y limits")
    def point(x, y):
        if xlog:
            fx = (math.log10(x) - math.log10(x0)) / (math.log10(x1) - math.log10(x0))
        else:
            fx = (x - x0) / (x1 - x0)
        if ylog:
            fy = (math.log10(y) - math.log10(y0)) / (math.log10(y1) - math.log10(y0))
        else:
            fy = (y - y0) / (y1 - y0)
        return ((left + width * fx) * W, (1 - (bottom + height * fy)) * H)
    group_refs = {}
    all_pts = []
    seen_rows = set()
    for gi, g in enumerate(groups):
        pts = [(e["row"], e["values"]["x"]["value"], e["values"]["y"]["value"]) for e in fresh
               if e["action"] == "keep" and e["group"] == g
               and e["values"]["x"]["status"] == "ok" and e["values"]["y"]["status"] == "ok"]
        require(m["groups"][gi]["group"] == g and m["groups"][gi]["n"] == len(pts), "group n")
        require(m["groups"][gi]["rows"] == [p[0] for p in pts], "group row membership")
        marks = uses(svg, f"observations-{gi}", optional=(len(pts) == 0))
        require(len(marks) == len(pts), f"mark count group {g}")
        if pts:
            refs = {a.get("{http://www.w3.org/1999/xlink}href") for a in marks}
            require(len(refs) == 1, "marker ref ambiguity")
            ref = next(iter(refs))
            require(ref not in group_refs.values(), "groups share one marker shape")
            group_refs[g] = ref
            for (rowno, x, y), mark in zip(pts, marks):
                same(point(x, y), (float(mark.get("x")), float(mark.get("y"))))
                require(m["groups"][gi]["color"].lower() in mark.attrib.get("style", "").lower(),
                        "colour/group mismatch")
                all_pts.append((x, y))
                seen_rows.add(rowno)
    require(len(all_pts) == m["n_plotted"], "plotted count")
    expected_rows = {e["row"] for e in fresh if e["action"] == "keep"}
    # ALL kept rows must have both x and y valid (clean_scatter excludes otherwise).
    require(seen_rows == expected_rows, "source coverage")
    # Independent OLS recomputation and SVG trend geometry.
    trend = m.get("trend_result")
    if cfg.get("trend") == "ols":
        exp = expected_grid(all_pts, cfg)
        if exp is None:
            require(trend is not None and trend["status"] == "insufficient_n", "trend status")
            require(node(svg, "trend-line") is None and node(svg, "trend-band") is None,
                    "unexpected trend drawing")
        else:
            require(trend and trend["status"] == "ok", "trend should be estimable")
            for k in ("n", "slope", "intercept", "r", "r2", "p"):
                require(close(trend[k], exp[k], 1e-7), f"trend {k} mismatch {trend[k]} vs {exp[k]}")
            require(close(trend["slope_ci"][0], exp["slope_ci"][0], 1e-7)
                    and close(trend["slope_ci"][1], exp["slope_ci"][1], 1e-7), "slope CI")
            require(len(trend["grid"]) == 80, "trend grid")
            line_node = node(svg, "trend-line")
            require(line_node is not None, "trend line missing")
            path = line_node.find("{http://www.w3.org/2000/svg}path")
            coords = floats(path.get("d"))
            pairs = list(zip(coords[0::2], coords[1::2]))
            require(len(pairs) >= 2, "trend path points")
            exp_pairs = [point(p["x"], p["y"]) for p in exp["grid"]]
            same(pairs[0], exp_pairs[0], .02)
            same(pairs[-1], exp_pairs[-1], .02)
            for px, py in pairs:
                require(min(math.dist((px, py), q) for q in exp_pairs) < .02,
                        "trend line point off expected OLS grid")
            band = node(svg, "trend-band")
            require(band is not None, "trend band missing")
            use = band.find(".//{http://www.w3.org/2000/svg}use")
            require(use is not None, "trend band use missing")
            href = use.get("{http://www.w3.org/1999/xlink}href") or use.get("href")
            refpath = svg.find(".//*[@id='" + href.lstrip("#") + "']")
            require(refpath is not None, "trend band path missing")
            c = floats(refpath.get("d"))
            bx = [v + float(use.get("x", 0)) for v in c[0::2]]
            by = [v + float(use.get("y", 0)) for v in c[1::2]]
            ex = [p[0] for p in exp_pairs]
            elo = [point(p["x"], p["y_lo"])[1] for p in exp["grid"]]
            ehi = [point(p["x"], p["y_hi"])[1] for p in exp["grid"]]
            require(abs(min(bx) - min(ex)) < .5 and abs(max(bx) - max(ex)) < .5, "band x extent")
            require(abs(min(by) - min(elo + ehi)) < .5 and abs(max(by) - max(elo + ehi)) < .5,
                    "band y extent")
            require("fill-opacity: 0.13" in use.attrib.get("style", ""), "band opacity")
    else:
        require(node(svg, "trend-line") is None and node(svg, "trend-band") is None,
                "unexpected trend drawing")
    # Caption checks.
    cap = (out / "caption.txt").read_text(encoding="utf8")
    require(cfg["title"] in cap and cfg["source"] in cap, "caption title/source")
    require(f"{cfg['xlabel']} ({cfg['xunit']}" in cap and f"{cfg['ylabel']} ({cfg['yunit']}" in cap,
            "caption axis labels/units")
    require(f"{len(rows)} records; {m['n_excluded']} not plotted" in cap, "caption counts")
    for g in m["groups"]:
        require(f"{g['group']} n={g['n']}" in cap if cfg.get("group") else f"(n={m['n_plotted']})" in cap,
                "caption group n")
    if cfg.get("xscale") == "log":
        require("log10 scale" in cap, "caption x log")
    if cfg.get("yscale") == "log":
        require("log10 scale" in cap, "caption y log")
    if cfg.get("trend") == "ols":
        if trend and trend["status"] == "ok":
            require(f"slope = {trend['slope']:.4g}" in cap and f"R2 = {trend['r2']:.4f}" in cap,
                    "caption trend stats")
            require(fmt_p(trend["p"]) in cap, "caption trend p")
            require("95% CI of the mean response, not a prediction interval" in cap, "caption CI meaning")
        else:
            require("not estimable" in cap, "caption insufficient trend")
    else:
        require("No fitted trend" in cap, "caption no-trend statement")
    with Image.open(out / "figure.png") as im:
        require(all(abs(r - cfg["dpi"]) < .02 for r in im.info["dpi"]), "PNG dpi")
        require(all(abs(z - mm * cfg["dpi"] / 25.4) < 1.2
                    for z, mm in zip(im.size, [cfg["width_mm"], cfg["height_mm"]])), "PNG dimensions")
    with Image.open(out / "gray.png") as im:
        require(im.mode == "L", "gray proof")
    pdf = (out / "figure.pdf").read_bytes()
    require(b"/FontFile2" in pdf and b"/Type3" not in pdf, "embedded TrueType PDF fonts")
    acc = load_json(out / "accessibility.json")
    require(acc["checks"]["markers_distinct"], "accessibility markers")
    for name, digest in run["files"].items():
        require(sha(out / name) == digest, "modified file " + name)
    print("verified", len(all_pts), "points,", len(groups), "groups, trend", (trend or {}).get("status"),
          ", geometry, OLS, exports, fonts, hashes")


if __name__ == "__main__":
    main()