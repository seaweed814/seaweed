#!/usr/bin/env python3
"""Independent geometry/accounting verifier for panels.py outputs.

Usage: python3 verify_panels.py <source.csv|source.db> <out_dir>
"""
import csv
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


def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def _betai(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1 - x) / b


def _t_p(t, df):
    if t is None or df <= 0:
        return None
    x = df / (df + t * t)
    return max(0.0, min(1.0, _betai(df / 2.0, 0.5, x)))


def _tcrit(df):
    lo, hi = 0.0, 1.0
    while _t_p(hi, df) > 0.05:
        hi *= 2.0
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if _t_p(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _mean_ref(vals, kind):
    n = len(vals)
    mean = sum(vals) / n
    if n < 2:
        return dict(n=n, mean=mean, sd=None, se=None, lo=None, hi=None, tcrit=None)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    se = sd / math.sqrt(n)
    if kind == "mean_sd":
        return dict(n=n, mean=mean, sd=sd, se=se, lo=mean - sd, hi=mean + sd, tcrit=None)
    if kind == "mean_sem":
        return dict(n=n, mean=mean, sd=sd, se=se, lo=mean - se, hi=mean + se, tcrit=None)
    tc = _tcrit(n - 1)
    return dict(n=n, mean=mean, sd=sd, se=se, lo=mean - tc * se, hi=mean + tc * se, tcrit=tc)


def _welch_ref(a, b):
    n1, n2 = len(a), len(b)
    m1, m2 = sum(a) / n1, sum(b) / n2
    v1 = sum((x - m1) ** 2 for x in a) / (n1 - 1)
    v2 = sum((x - m2) ** 2 for x in b) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0:
        return dict(status="zero_variance", n_a=n1, n_b=n2, mean_a=m1, mean_b=m2,
                    mean_diff=m1 - m2, se=None, df=None, t=None, p=None,
                    ci_low=None, ci_high=None, cohen_d=None)
    se = math.sqrt(se2)
    df = se2 * se2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    t = (m1 - m2) / se
    p = _t_p(t, df)
    tc = _tcrit(df)
    den = (n1 - 1) * v1 + (n2 - 1) * v2
    pooled = math.sqrt(den / (n1 + n2 - 2)) if den > 0 else None
    return dict(status="ok", n_a=n1, n_b=n2, mean_a=m1, mean_b=m2,
                mean_diff=m1 - m2, se=se, df=df, t=t, p=p,
                ci_low=m1 - m2 - tc * se, ci_high=m1 - m2 + tc * se,
                cohen_d=((m1 - m2) / pooled if pooled else None))


def _holm_ref(pvals):
    valid = sorted([(i, p) for i, p in enumerate(pvals) if p is not None], key=lambda z: z[1])
    out, prev = [None] * len(pvals), 0.0
    for k, (i, p) in enumerate(valid):
        prev = min(1.0, max(prev, p * (len(valid) - k)))
        out[i] = prev
    return out


def _stars(q):
    return "***" if q < 0.001 else ("**" if q < 0.01 else ("*" if q < 0.05 else "ns"))


def _close(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= 1e-9 + 1e-8 * abs(b)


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
    summary_mode = cfg.get("summary", "median_iqr")
    sig_method = cfg.get("sig", "none")
    show_sig = bool(cfg.get("show_sig", False))
    sig_alpha = float(cfg.get("sig_alpha", 0.05))
    if summary_mode == "median_iqr":
        require("not confidence intervals or error bars" in caption and "Q1-Q3" in caption,
                "caption interval meaning")
    elif summary_mode == "mean_sd":
        require("sample SD" in caption and "not standard error" in caption
                and "IQR" in caption, "caption SD interval meaning")
    elif summary_mode == "mean_sem":
        require("standard error (SE = sample SD/sqrt(n))" in caption
                and "not +/-1 SD" in caption and "95% confidence interval" in caption
                and "IQR" in caption, "caption SEM interval meaning")
    else:
        require("95% confidence interval of the mean" in caption
                and "t critical value" in caption and "not +/-1 SD" in caption,
                "caption CI interval meaning")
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
        def point(x, y, left=left, width=width, x0=x0, x1=x1,
                  bottom=bottom, height=height, y0=y0, y1=y1):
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
            if vals and summary_mode == "median_iqr":
                med = uses(svg, f"median-{letter}-{gi}")
                require(len(med) == 1, "median node")
                same(point(gi + .14, ref_q[1]), (float(med[0].get("x")), float(med[0].get("y"))))
                path = svg.find(".//*[@id='iqr-" + letter + "-" + str(gi) + "']/{http://www.w3.org/2000/svg}path")
                require(path is not None, "IQR path missing")
                coords = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", path.get("d"))))
                require(len(coords) == 4, "IQR path coordinates")
                same(point(gi + .14, ref_q[0]), coords[:2])
                same(point(gi + .14, ref_q[2]), coords[2:])
            if vals and summary_mode != "median_iqr":
                ref_m = _mean_ref(vals, summary_mode)
                stored_mean = panel.get("mean_by_group", {}).get(g)
                require(stored_mean is not None, "mean summary missing " + letter + " " + g)
                require(stored_mean.get("kind") == summary_mode,
                        "mean summary kind mismatch " + letter + " " + g)
                for key in ("n", "mean", "sd", "se", "lo", "hi", "tcrit"):
                    require(key in stored_mean and _close(stored_mean.get(key), ref_m.get(key)),
                            "mean summary mismatch " + key + " " + letter + " " + g)
                pos = gi + .14
                mnode = uses(svg, f"mean-{letter}-{gi}")
                require(len(mnode) == 1, "mean marker node")
                same(point(pos, ref_m["mean"]), (float(mnode[0].get("x")), float(mnode[0].get("y"))))
                if ref_m["lo"] is None:
                    require(node(svg, f"err-{letter}-{gi}") is None,
                            "n=1 group must not draw an error bar")
                else:
                    epath = svg.find(".//*[@id='err-" + letter + "-" + str(gi) + "']/{http://www.w3.org/2000/svg}path")
                    require(epath is not None, "error bar path missing")
                    ec = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", epath.get("d"))))
                    require(len(ec) == 4, "error bar coordinates")
                    same(point(pos, ref_m["lo"]), ec[:2])
                    same(point(pos, ref_m["hi"]), ec[2:])
                    for tag, yy in (("lo", ref_m["lo"]), ("hi", ref_m["hi"])):
                        cpath = svg.find(".//*[@id='errcap-" + tag + "-" + letter + "-" + str(gi)
                                         + "']/{http://www.w3.org/2000/svg}path")
                        require(cpath is not None, "error bar cap missing " + tag)
                        cc = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", cpath.get("d"))))
                        require(len(cc) == 4, "error bar cap coordinates")
                        same(point(pos - .075, yy), cc[:2])
                        same(point(pos + .075, yy), cc[2:])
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
        if sig_method == "welch":
            def gvals_ref(gname):
                return [e["values"][panel["measure"]]["value"] for e in fresh
                        if e["action"] == "keep" and e["group"] == gname
                        and e["values"][panel["measure"]]["status"] == "ok"]
            fresh_pairs = []
            for ia in range(len(groups)):
                for ib in range(ia + 1, len(groups)):
                    a, b = gvals_ref(groups[ia]), gvals_ref(groups[ib])
                    if len(a) >= 2 and len(b) >= 2:
                        rec = _welch_ref(a, b)
                    else:
                        rec = dict(status="insufficient_n", n_a=len(a), n_b=len(b),
                                   mean_a=(sum(a) / len(a) if a else None),
                                   mean_b=(sum(b) / len(b) if b else None),
                                   mean_diff=None, se=None, df=None, t=None, p=None,
                                   ci_low=None, ci_high=None, cohen_d=None)
                    rec.update(group_a=groups[ia], group_b=groups[ib],
                               group_a_index=ia, group_b_index=ib)
                    fresh_pairs.append(rec)
            adj = _holm_ref([r.get("p") for r in fresh_pairs])
            stored = panel.get("comparisons", [])
            require(len(stored) == len(fresh_pairs), "comparison count " + letter)
            for sp, fp, aq in zip(stored, fresh_pairs, adj):
                require(sp.get("group_a") == fp["group_a"] and sp.get("group_b") == fp["group_b"],
                        "comparison groups " + letter)
                for key in ("n_a", "n_b", "mean_a", "mean_b", "mean_diff", "se", "df", "t",
                            "p", "ci_low", "ci_high", "cohen_d"):
                    require(_close(sp.get(key), fp.get(key)),
                            "comparison %s mismatch %s %s-%s" % (key, letter, fp["group_a"], fp["group_b"]))
                require(_close(sp.get("holm_p"), aq), "Holm p mismatch " + letter)
                require(bool(sp.get("significant")) == bool(aq is not None and aq < sig_alpha),
                        "significance flag mismatch " + letter)
            if show_sig:
                sigs = [(r, aq) for r, aq in zip(fresh_pairs, adj)
                        if aq is not None and aq < sig_alpha]
                sigs.sort(key=lambda z: (z[1], abs(z[0]["group_a_index"] - z[0]["group_b_index"]),
                                         z[0]["group_a_index"], z[0]["group_b_index"]))
                drawn = sigs[:6]
                stored_drawn = panel.get("drawn_significance", [])
                require(len(stored_drawn) == len(drawn), "drawn significance count " + letter)
                for k, ((fp, aq), sd) in enumerate(zip(drawn, stored_drawn)):
                    require(sd.get("group_a") == fp["group_a"] and sd.get("group_b") == fp["group_b"],
                            "drawn bracket groups")
                    require(_close(sd.get("holm_p"), aq), "drawn bracket Holm p")
                    stars = _stars(aq)
                    require(sd.get("stars") == stars, "drawn bracket stars")
                    xa, xb = fp["group_a_index"], fp["group_b_index"]
                    y_top, y_low = sd.get("y_top"), sd.get("y_low")
                    spath = svg.find(".//*[@id='sig-" + letter + "-" + str(k) + "']/{http://www.w3.org/2000/svg}path")
                    require(spath is not None, "significance bracket path missing")
                    sc = list(map(float, re.findall(r"[-+]?\d*\.?\d+(?:[eE][+-]?\d+)?", spath.get("d"))))
                    require(len(sc) == 8, "significance bracket coordinates")
                    exp = [point(xa, y_low), point(xa, y_top), point(xb, y_top), point(xb, y_low)]
                    for got, want in zip(zip(sc[0::2], sc[1::2]), exp):
                        same(want, got)
                    tnode = node(svg, "sigtext-" + letter + "-" + str(k))
                    require(tnode is not None, "significance text node missing")
                    # SVG text is converted to glyph paths; each star glyph is one <use>.
                    glyphs = list(tnode.iter("{http://www.w3.org/2000/svg}use"))
                    require(len(glyphs) == len(stars), "significance star glyph count mismatch")
        if panel_n == 0:
            require(node(svg, "nodata-" + letter) is not None, "empty panel lacks note")
        if panel["scale"] == "log":
            require("[log10]" in caption, "log scale caption missing")
    if sig_method == "welch":
        require("Welch t-tests" in caption and "Holm" in caption, "caption significance method")
        flat = m.get("comparisons", [])
        require(len(flat) == sum(len(p.get("comparisons", [])) for p in m["panels"]),
                "flat comparison list count")
        with (out / "comparisons.csv").open(encoding="utf8", newline="") as f:
            crows = list(csv.DictReader(f))
        require(len(crows) == len(flat), "comparisons.csv row count")
        for row, rec in zip(crows, flat):
            require(row["panel"] == rec["panel"] and row["measure"] == rec["measure"]
                    and row["group_a"] == rec["group_a"] and row["group_b"] == rec["group_b"],
                    "comparisons.csv identity mismatch")
            for k in ("p", "holm_p"):
                got = float(row[k]) if row[k] != "" else None
                require(_close(got, rec.get(k)), "comparisons.csv %s mismatch" % k)
            require(row["significant"] == ("yes" if rec.get("significant") else "no"),
                    "comparisons.csv significance mismatch")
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