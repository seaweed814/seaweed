#!/usr/bin/env python3
"""Source-linked mean bar chart with optional error bars and raw observations.

Usage: python3 bars.py <source.csv|source.db> <bars_config.json> <new_out_dir>

Designed for grouped mean comparisons such as mean compressive strength by
curing age (up to 30 categories) where a distribution panel grid would exceed
its 2-12 group limit.  Bars always start at zero; error bars are explicitly
defined (sample SD, SEM, or 95% CI of the mean) and never drawn for n=1.
"""
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from vizlib import (accessibility_report, finalize, load_json, mean_interval,
                    missing_codes, parse_cell, read_table, require, resolve_font,
                    save_figure, save_json, setup_style, text_collision_check,
                    value_accounting)


def missing_zero_tracking(acct):
    return {"measured_zero_values": acct.get("n_zero_values"),
            "empty_or_missing_values": acct.get("n_missing_values"),
            "invalid_values": acct.get("n_invalid_values"),
            "policy": "measured zeros are valid observations and are retained; empty/missing cells are "
                      "never imputed; invalid cells are excluded and counted in rows.json"}


def safe_raw(v):
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def wrap(s, width=12):
    s = str(s).replace("_", " ")
    words, lines, cur = s.split(), [], ""
    for w in words:
        cand = w if not cur else cur + " " + w
        if len(cand) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return "\n".join(lines) if lines else s


def clean_bars(rows, cfg, header):
    codes = missing_codes(cfg)
    xcol, ycol = cfg["x"], cfg["y"]
    cats = [str(c) for c in cfg["categories"]]
    require(2 <= len(cats) == len(set(cats)) <= 30, "bars require 2-30 unique categories")
    require(cfg.get("dedup", "review") in ("review", "equal_first", "none"),
            "dedup must be review/equal_first/none")
    req = [xcol, ycol] + ([cfg["id"]] if cfg.get("id") else [])
    require(len(req) == len(set(req)), "duplicate field names in config")
    require(set(req) <= set(header), "missing fields: " + str(sorted(set(req) - set(header))))
    full = [tuple(str(r[h]).strip() for h in header) for r in rows]
    first = {}
    dups = set()
    for i, k in enumerate(full):
        if k in first and cfg.get("dedup") == "equal_first":
            dups.add(i)
        first.setdefault(k, i)
    audit = []
    for i, r in enumerate(rows):
        xr = r[xcol]
        xv = "" if xr is None else str(xr).strip()
        entry = dict(row=i + 1, id=safe_raw(r.get(cfg["id"])) if cfg.get("id") else None,
                     category=xv, action="keep", reasons=[], flags=[], values={})
        if xv not in cats:
            entry["reasons"].append("unmapped_category")
        if i in dups:
            entry["reasons"].append("duplicate_equal_first")
        elif full[i] in first and first[full[i]] != i:
            entry["flags"].append("duplicate_row_review")
        st, val = parse_cell(r[ycol], codes, cfg.get("ymin"), cfg.get("ymax"))
        entry["values"][ycol] = dict(raw=safe_raw(r[ycol]), status=st, value=val)
        if st != "ok":
            entry["reasons"].append("no_valid_y")
        if entry["reasons"]:
            entry["action"] = "exclude"
        audit.append(entry)
    return audit


def main():
    source, cfg_path, out = map(Path, sys.argv[1:4])
    cfg = load_json(cfg_path)
    require(cfg.get("kind") == "bars", "config kind must be 'bars'")
    require(cfg.get("source") and cfg.get("title"), "source and title required")
    require(cfg.get("x") and cfg.get("y") and cfg.get("categories"), "x, y, categories required")
    require(cfg.get("xlabel") and cfg.get("ylabel") and cfg.get("yunit") is not None,
            "xlabel, ylabel, yunit required")
    require("REPLACE_ME" not in str(cfg["yunit"]), "replace placeholder yunit")
    err = cfg.get("error", "sd")
    require(err in ("sd", "sem", "ci95", "none"), "error must be sd/sem/ci95/none")
    require(cfg.get("dpi", 0) >= 300, "dpi must be >= 300")
    require(cfg.get("width_mm", 0) >= 75, "width_mm must be >= 75")
    show_points = bool(cfg.get("show_points", True))
    show_n = bool(cfg.get("show_n", True))
    rows, meta = read_table(source, cfg)
    header = meta["header"]
    cats = [str(c) for c in cfg["categories"]]
    audit = clean_bars(rows, cfg, header)
    ycol = cfg["y"]
    kept = [e for e in audit if e["action"] == "keep"]
    grouped = {c: [e for e in kept if e["category"] == c] for c in cats}
    for c in cats:
        require(grouped[c], "category has no valid observations: " + c)
    acct = value_accounting(audit)
    counts = Counter(e["action"] for e in audit)
    # Resolve label font/text.
    ylabel = f"{cfg['ylabel']}" + (f" ({cfg['yunit']})" if str(cfg["yunit"]).strip() else "")
    xlabel = str(cfg["xlabel"]) + (f" ({cfg['xunit']})" if cfg.get("xunit") else "")
    all_texts = [cfg["title"], xlabel, ylabel] + cats + [f"n={len(grouped[c])}" for c in cats]
    font, font_sha = resolve_font(cfg.get("font"), all_texts)
    setup_style(font, base=8.0)
    width_mm = float(cfg["width_mm"])
    # Height grows with label rotation/long category names but stays bounded.
    height_mm = float(cfg.get("height_mm", 115))
    require(65 <= height_mm <= 300, "height_mm must be 65-300")
    fig, ax = plt.subplots(figsize=(width_mm / 25.4, height_mm / 25.4))
    ncat = len(cats)
    bw = 0.68
    stats = []
    for i, c in enumerate(cats):
        vals = [e["values"][ycol]["value"] for e in grouped[c]]
        n = len(vals)
        mean = sum(vals) / n
        sd = None if n < 2 else math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
        se = None if sd is None else sd / math.sqrt(n)
        if err == "none" or n < 2:
            half = None
        elif err == "sd":
            half = sd
        elif err == "sem":
            half = se
        else:
            mi = mean_interval(vals, "ci95")
            half = (mi["hi"] - mi["lo"]) / 2.0
        lo = mean - half if half is not None else None
        hi = mean + half if half is not None else None
        # Deterministic horizontal offsets for raw points, inside the bar width.
        pts = []
        for j, e in enumerate(grouped[c]):
            off = ((j + .5) / n - .5) * bw * .72 if n > 1 else 0.0
            pts.append([i + off, e["values"][ycol]["value"], e["row"]])
        stats.append(dict(category=c, n=n, mean=mean, sd=sd, se=se, err_half=half,
                          y_low=lo, y_high=hi, x_index=i, points=pts,
                          rows=[e["row"] for e in grouped[c]]))
    # Zero-baseline y-axis; reserve room above for n labels / raw extreme points.
    tops = [max([s["mean"]] + ([s["y_high"]] if s["y_high"] is not None else [])
                + [p[1] for p in s["points"]]) for s in stats]
    bots = [min([s["mean"], 0.0] + ([s["y_low"]] if s["y_low"] is not None else [])
                + [p[1] for p in s["points"]]) for s in stats]
    hi = max(tops)
    lo = min(bots)
    span = hi - lo
    if span <= 0:
        span = 1.0
    axis_lo = lo - .04 * span if lo < 0 else 0.0
    axis_hi = hi + (.14 if show_n else .06) * span
    ax.set_xlim(-.6, ncat - .4)
    ax.set_ylim(axis_lo, axis_hi)
    ax.axhline(0.0, color="#17212B", lw=.7, zorder=1)
    # Bars starting at zero; single consistent colour so colour is not a sole encoding.
    bar_color = "#0072B2"
    for s in stats:
        i = s["x_index"]
        y0 = min(0.0, s["mean"])
        h = abs(s["mean"])
        rect = Rectangle((i - bw / 2, y0), bw, h, facecolor=bar_color, edgecolor="#17212B",
                         linewidth=0.55, alpha=.82, zorder=2)
        rect.set_gid(f"bar-{i}")
        ax.add_patch(rect)
        if s["err_half"] is not None:
            eline = ax.plot([i, i], [s["y_low"], s["y_high"]], color="#17212B", lw=1.0,
                            solid_capstyle="butt", zorder=4)[0]
            eline.set_gid(f"err-{i}")
            for tag, yv in (("lo", s["y_low"]), ("hi", s["y_high"])):
                cap = ax.plot([i - .11, i + .11], [yv, yv], color="#17212B", lw=1.0,
                              solid_capstyle="butt", zorder=4)[0]
                cap.set_gid(f"cap-{tag}-{i}")
        if show_points and s["points"]:
            ax.scatter([p[0] for p in s["points"]], [p[1] for p in s["points"]],
                       s=7, color="#17212B", alpha=.36, linewidths=0, zorder=3)
        if show_n:
            ytop = s["y_high"] if s["y_high"] is not None else s["mean"]
            ax.text(i, ytop + .018 * (axis_hi - axis_lo), f"n={s['n']}", ha="center",
                    va="bottom", fontsize=6.4, color="#17212B", zorder=5)
    labels = [wrap(c, 12) for c in cats]
    rot = 0 if max(len(x.replace("\n", " ")) for x in cats) <= 4 else 35
    ax.set_xticks(range(ncat))
    ax.set_xticklabels(labels, rotation=rot, ha="center" if rot == 0 else "right",
                       rotation_mode="anchor", fontsize=7.4)
    ax.set_xlabel(xlabel, fontsize=8.2)
    ax.set_ylabel(ylabel, fontsize=8.2)
    ax.set_title(cfg["title"], fontsize=8.8, pad=8)
    ax.tick_params(axis="y", labelsize=7.6)
    ax.tick_params(axis="x", length=2.5)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_linewidth(.7)
    ax.spines["bottom"].set_linewidth(.7)
    ax.grid(axis="y", color="#D9DDE3", lw=.45, zorder=0)
    ax.set_axisbelow(True)
    fig.subplots_adjust(left=.105, right=.985, top=.875, bottom=.30 if rot else .205)
    texts = [ax.title, ax.xaxis.label, ax.yaxis.label] + list(ax.get_xticklabels()) + list(ax.texts)
    text_collision_check(fig, texts)
    fig.canvas.draw()
    left, bottom, width, height = ax.get_position().bounds
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    # Pixel coordinates in the SVG viewBox (72 pt/in; figure size in points).
    W = width_mm * 72.0 / 25.4
    H = height_mm * 72.0 / 25.4
    def px(xv, yv):
        return [(left + width * (xv - x0) / (x1 - x0)) * W,
                (1 - (bottom + height * (yv - y0) / (y1 - y0))) * H]
    mapping = dict(kind="bars", x=cfg["x"], y=ycol, error=err, categories=[],
                   bar_width=bw, xlim=[x0, x1], ylim=[y0, y1],
                   axes_fraction=[left, bottom, width, height], fig_points=[W, H],
                   n_source=len(rows), n_kept_any=len(kept),
                   n_excluded=len(rows) - len(kept), counts=dict(counts),
                   error_definition={
                       "sd": "+/- 1 sample SD (n-1 denominator)",
                       "sem": "+/- 1 standard error (SD/sqrt(n))",
                       "ci95": "95% confidence interval of the mean (t critical, n-1 df)",
                       "none": "no error bars"}[err])
    out.mkdir(parents=True, exist_ok=False)
    for s in stats:
        i = s["x_index"]
        by0 = min(0.0, s["mean"])
        bh = abs(s["mean"])
        bx0, by1 = px(i - bw / 2, by0 + bh)
        bx1, by0p = px(i + bw / 2, by0)
        rec = dict(category=s["category"], x_index=i, n=s["n"], rows=s["rows"],
                   mean=s["mean"], sd=s["sd"], se=s["se"], err_half=s["err_half"],
                   y_low=s["y_low"], y_high=s["y_high"],
                   bar_rect=[min(bx0, bx1), min(by0p, by1), abs(bx1 - bx0), abs(by0p - by1)],
                   points=[[p[0], p[1], p[2]] for p in s["points"]])
        if s["err_half"] is not None:
            rec["err_x"] = px(i, 0)[0]
            rec["err_y"] = [px(i, s["y_low"])[1], px(i, s["y_high"])[1]]
            rec["cap_y"] = rec["err_y"]
            rec["cap_x"] = [px(i - .11, 0)[0], px(i + .11, 0)[0]]
        mapping["categories"].append(rec)
    save_json(out / "rows.json", audit)
    save_json(out / "fields.json", meta)
    save_json(out / "mapping.json", mapping)
    save_json(out / "figure.json", cfg)
    save_figure(fig, out, cfg["dpi"])
    plt.close(fig)
    parts = []
    for s in stats:
        parts.append(f"{s['category']} n={s['n']}")
    if err == "sd":
        ep = ("error bars span +/- 1 sample SD (n-1 denominator), not standard error, "
              "confidence interval or IQR")
    elif err == "sem":
        ep = ("error bars span +/- 1 standard error (SE = sample SD/sqrt(n)), not +/-1 SD "
              "or a 95% confidence interval")
    elif err == "ci95":
        ep = ("error bars span the 95% confidence interval of the mean using the t critical "
              "value (n-1 df; mean +/- t*SD/sqrt(n)), not +/-1 SD or standard error")
    else:
        ep = "no error bars are drawn (error='none'); bars show arithmetic means only"
    cap = (f"{cfg['title']}. Bars show arithmetic means with the baseline fixed at zero; {ep}. "
           + ("Overlaid dots are individual observations (horizontal offsets separate points only); "
              "categories with n=1 have no error bar. " if show_points else "")
           + "Categories: " + ", ".join(parts) + ". "
           f"Source: {cfg['source']}. {len(rows)} records; {len(rows) - len(kept)} not plotted "
           "(see rows.json for reasons); finite in-range observations are retained, including "
           "distributional extremes. "
           + f"Value accounting: {acct['n_zero_values']} measured zero(s) retained as valid observations; "
           + f"{acct['n_missing_values']} empty/missing cell(s) not imputed; "
           + f"{acct['n_invalid_values']} other invalid value(s) excluded. Descriptive only.\n")
    (out / "caption.txt").write_text(cap, encoding="utf8")
    (out / "caption.md").write_text(cap, encoding="utf8")
    acc = accessibility_report([("categories", bar_color, "bar")], mode="bars", direct_labels=True,
                               extra_notes=["Categories are identified by x-axis position and text "
                                            "labels; bar colour is constant and not a sole encoding.",
                                            "Dots are observations; bars and error bars carry the "
                                            "summary statistics."])
    save_json(out / "accessibility.json", acc)
    files = ["figure.pdf", "figure.svg", "figure.png", "gray.png", "caption.txt", "caption.md",
             "rows.json", "mapping.json", "fields.json", "accessibility.json"]
    summary = dict(kind="bars", chart="bar_mean_error" if err != "none" else "bar_mean",
                   status="complete", error=err, n_categories=len(cats),
                   n_source=len(rows), n_kept_any=len(kept),
                   n_excluded=len(rows) - len(kept), dpi=cfg["dpi"],
                   width_mm=width_mm, height_mm=height_mm,
                   missing_zero_tracking=missing_zero_tracking(acct), files=files, **acct)
    finalize(out, source, cfg, ["bars.py", "verify_bars.py"], summary)
    print("rendered", len(cats), "bars;", len(kept), "records; error", err)


if __name__ == "__main__":
    main()
