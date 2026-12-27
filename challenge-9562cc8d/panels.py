#!/usr/bin/env python3
"""Source-linked multi-panel grouped distribution figure.

Usage: python3 panels.py <source.csv|source.db> <panels_config.json> <new_out_dir>
"""
import csv
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import NullFormatter, ScalarFormatter

from vizlib import (STYLES, accessibility_report, finalize, holm_adjust, load_json,
                    value_accounting,
                    mean_interval, missing_codes, parse_cell, quantile, read_table, require,
                    resolve_font, save_figure, save_json, setup_style,
                    text_collision_check, welch_test)


def missing_zero_tracking(acct):
    return {"measured_zero_values": acct.get("n_zero_values"),
            "empty_or_missing_values": acct.get("n_missing_values"),
            "invalid_values": acct.get("n_invalid_values"),
            "policy": "measured zeros are valid observations and are retained; empty/missing cells are "
                      "never imputed; invalid cells are excluded and counted in rows.json"}

def safe_raw(v):
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def wrap_label(s, width):
    s = str(s)
    out, cur = [], ""
    for part in s.replace("_", " ").split(" "):
        cand = part if not cur else cur + " " + part
        if len(cand) > width and cur:
            out.append(cur)
            cur = part
        else:
            cur = cand
    if cur:
        out.append(cur)
    return "\n".join(out) if out else s


def clean(rows, cfg, header):
    codes = missing_codes(cfg)
    measures = cfg["measures"]
    groups = [str(g) for g in cfg["groups"]]
    group_col = cfg["group"]
    id_col = cfg.get("id")
    required = [group_col] + [m["name"] for m in measures] + ([id_col] if id_col else [])
    require(len(required) == len(set(required)), "duplicate field names in config")
    require(set(required) <= set(header), "missing fields: " + str(sorted(set(required) - set(header))))
    require(2 <= len(groups) == len(set(groups)) <= 12, "panels require 2-12 unique groups")
    require(cfg.get("dedup", "review") in ("review", "equal_first", "none"), "dedup must be review/equal_first/none")
    full = [tuple(str(r[h]).strip() for h in header) for r in rows]
    first_index = {}
    duplicate_rows = set()
    for i, key in enumerate(full):
        if key in first_index and cfg.get("dedup") == "equal_first":
            duplicate_rows.add(i)
        first_index.setdefault(key, i)
    audit = []
    for i, r in enumerate(rows):
        g_raw = r[group_col]
        g = "" if g_raw is None else str(g_raw).strip()
        entry = dict(row=i + 1, id=safe_raw(r.get(id_col)) if id_col else None,
                     group=g, action="keep", reasons=[], flags=[], values={})
        if g not in groups:
            entry["reasons"].append("unmapped_group")
        if i in duplicate_rows:
            entry["reasons"].append("duplicate_equal_first")
        elif full[i] in first_index and first_index[full[i]] != i:
            entry["flags"].append("duplicate_row_review")
        any_ok = False
        for m in measures:
            st, val = parse_cell(r[m["name"]], codes, m.get("min"), m.get("max"),
                                 log=(m.get("scale") == "log"))
            entry["values"][m["name"]] = dict(raw=safe_raw(r[m["name"]]), status=st, value=val)
            any_ok = any_ok or st == "ok"
        if not any_ok:
            entry["reasons"].append("no_valid_measure")
        if entry["reasons"]:
            entry["action"] = "exclude"
        audit.append(entry)
    # Flag IQR extremes (kept) per panel/group, mirroring draw.py's transparent policy.
    for m in measures:
        for g in groups:
            vals = [(e, e["values"][m["name"]]["value"]) for e in audit
                    if e["action"] == "keep" and e["group"] == g and e["values"][m["name"]]["status"] == "ok"]
            if len(vals) >= 4:
                ys = [v for _, v in vals]
                q1, _, q3 = quantile(ys, [.25, .5, .75])
                lo, hi = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
                for e, v in vals:
                    if v < lo or v > hi:
                        e["flags"].append(m["name"] + ":IQR_keep")
    return audit


def panel_letter(i):
    require(0 <= i < 26, "too many panels for A-Z labels; split the figure")
    return chr(65 + i)


def stars_for(q):
    if q is None:
        return ""
    return "***" if q < 0.001 else ("**" if q < 0.01 else ("*" if q < 0.05 else "ns"))


COMP_COLS = ["panel", "measure", "group_a", "group_b", "n_a", "n_b", "mean_a", "mean_b",
             "mean_diff_a_minus_b", "se", "df", "t", "p", "holm_p", "ci_low", "ci_high",
             "cohens_d", "significant", "note"]


def main():
    source, cfg_path, out = map(Path, sys.argv[1:4])
    cfg = load_json(cfg_path)
    require(cfg.get("kind") == "panels", "config kind must be 'panels'")
    require(cfg.get("source") and cfg.get("title"), "source and title required")
    measures = cfg.get("measures") or []
    require(1 <= len(measures) <= 16, "panels supports 1-16 measures")
    require(len({m.get("name") for m in measures}) == len(measures), "duplicate measure names")
    for m in measures:
        require(m.get("name") and m.get("label") and m.get("unit"), "each measure needs name/label/unit")
        require("REPLACE_ME" not in str(m["unit"]), "replace placeholder unit for " + str(m["name"]))
        require(m.get("scale", "linear") in ("linear", "log"), "scale must be linear/log")
    require(cfg.get("dpi", 0) >= 300, "dpi must be >= 300")
    require(cfg.get("width_mm", 0) >= 75, "width_mm must be >= 75")
    require(isinstance(cfg.get("show_box", False), bool), "show_box must be true/false")
    show_box = bool(cfg.get("show_box", False))
    summary_mode = cfg.get("summary", "median_iqr")
    require(summary_mode in ("median_iqr", "mean_sd", "mean_sem", "mean_ci95"),
            "summary must be median_iqr/mean_sd/mean_sem/mean_ci95")
    sig_method = cfg.get("sig", "none")
    require(sig_method in ("none", "welch"), "sig must be none/welch")
    show_sig = cfg.get("show_sig", False)
    require(isinstance(show_sig, bool), "show_sig must be true/false")
    require(not show_sig or sig_method == "welch", "show_sig requires sig='welch'")
    sig_alpha = float(cfg.get("sig_alpha", 0.05))
    require(0 < sig_alpha < 1, "sig_alpha must be between 0 and 1")
    require(1 <= len(cfg.get("groups", [])) <= 12, "invalid groups")
    n = len(measures)
    ncols = int(cfg.get("ncols") or (1 if n == 1 else 2 if n <= 4 else 3 if n <= 9 else 4))
    require(1 <= ncols <= min(5, n), "bad ncols")
    nrows = math.ceil(n / ncols)
    width_mm = float(cfg["width_mm"])
    height_mm = float(cfg.get("height_mm") or max(90, min(240, 46 + 42 * nrows)))
    require(height_mm >= 65 and height_mm <= 300, "height_mm out of range (65-300)")
    rows, meta = read_table(source, cfg)
    header = meta["header"]
    audit = clean(rows, cfg, header)
    groups = [str(g) for g in cfg["groups"]]
    require(any(e["action"] == "keep" for e in audit), "no usable observations after cleaning")
    text_for_font = [cfg["title"], cfg["source"]] + [m["label"] + " " + m["unit"] for m in measures] + groups
    font, font_path = resolve_font(cfg.get("font"), text_for_font)
    cfg.update(width_mm=width_mm, height_mm=height_mm, ncols=ncols, font=font,
               summary=summary_mode, sig=sig_method, show_sig=show_sig,
               sig_alpha=sig_alpha, sig_family="panel")
    setup_style(font)
    w, h = width_mm / 25.4, height_mm / 25.4
    Hpt = h * 72.0
    max_title_chars = max(12, int((w * .907 / ncols * 72) / 4.9))
    wrapped_titles = any(len(f"{m['label']} ({m['unit']})") > max_title_chars for m in measures) and ncols >= 3
    title_y, sub_y = 1 - 17 / Hpt, 1 - 39 / Hpt
    legend_y = 1 - 50 / Hpt
    axes_top = 1 - (87 if wrapped_titles else 76) / Hpt
    bottom = max(.11, 27 / Hpt)
    fig, axes = plt.subplots(nrows, ncols, figsize=(w, h), dpi=144, squeeze=False)
    fig.subplots_adjust(left=.078, right=.985, top=axes_top, bottom=bottom, hspace=.55, wspace=.27)
    fig.text(.055, title_y, cfg["title"], size=11.5, weight="bold", va="center")
    log_names = [m["label"] for m in measures if m.get("scale") == "log"]
    narrow = width_mm < 110
    if show_box:
        sub = (f"{n} panels | points: observations | boxes: Q1-Q3, Tukey whiskers"
               if not narrow else f"{n} panels | Tukey boxes + points")
    elif summary_mode == "mean_sd":
        sub = (f"{n} panels | points: observations | marker/bar: mean +/- 1 SD"
               if not narrow else f"{n} panels | mean +/- 1 SD")
    elif summary_mode == "mean_sem":
        sub = (f"{n} panels | points: observations | marker/bar: mean +/- 1 SE"
               if not narrow else f"{n} panels | mean +/- 1 SE")
    elif summary_mode == "mean_ci95":
        sub = (f"{n} panels | points: observations | marker/bar: mean +/- 95% CI"
               if not narrow else f"{n} panels | mean +/- 95% CI")
    else:
        sub = (f"{n} panels | points: individual observations | black diamond/line: median and Q1-Q3 (IQR)"
               if not narrow else f"{n} panels | median and Q1-Q3")
    if log_names:
        sub += " | log10 panels marked"
    if show_sig:
        sub += " | Welch+Holm brackets"
    fig.text(.055, sub_y, sub, size=8, color="#425766", va="center")
    legend_handles = [Line2D([0], [0], ls="none", marker=STYLES[i][1], color=STYLES[i][0],
                             mec=STYLES[i][0], mfc=STYLES[i][0], ms=5, mew=.6, label=g)
                      for i, g in enumerate(groups)]
    fig.legend(handles=legend_handles, loc="upper center", bbox_to_anchor=(.5, legend_y),
               ncol=min(len(groups), 4), frameon=False, handlelength=1, handletextpad=.25,
               columnspacing=.95, borderaxespad=0, fontsize=7.8)
    mapping = dict(kind="panels", source=cfg["source"], title=cfg["title"],
                   font=font, font_path=str(font_path), width_mm=width_mm, height_mm=height_mm,
                   dpi=cfg["dpi"], n_source=len(rows), groups=[], panels=[],
                   summary_mode=summary_mode, sig_method=sig_method,
                   sig_alpha=sig_alpha, show_sig=show_sig, sig_family="panel",
                   comparisons=[])
    for gi, g in enumerate(groups):
        color, marker = STYLES[gi]
        mapping["groups"].append(dict(group=g, color=color, marker=marker))
    tick_labels_long = max(len(wrap_label(g, 14).split("\n")[-1]) for g in groups)
    rotation = 30 if tick_labels_long >= 14 and ncols >= 3 else (18 if tick_labels_long >= 12 else 0)
    texts_to_check = [t for t in fig.texts]
    count_actions = Counter(e["action"] for e in audit)
    for idx, m in enumerate(measures):
        r, c = divmod(idx, ncols)
        ax = axes[r][c]
        letter = panel_letter(idx)
        mname = m["name"]
        scale = m.get("scale", "linear")
        if scale == "log":
            ax.set_yscale("log")
            ax.yaxis.set_major_formatter(ScalarFormatter())
            ax.yaxis.set_minor_formatter(NullFormatter())
        title = f"{m['label']} ({m['unit']})" + (" [log10]" if scale == "log" else "")
        if wrapped_titles and len(title) > max_title_chars:
            title = f"{m['label']}\n({m['unit']})" + (" [log10]" if scale == "log" else "")
        ax.set_title(title, loc="left", pad=6, fontsize=8.0 if "\n" in title else 8.4)
        ax.set_ylabel(m["label"] + " (" + m["unit"] + ")" + (" [log10]" if scale == "log" else ""))
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#DBE2E7", lw=.55)
        ax.tick_params(length=3, width=.65, labelsize=7.2)
        panel = dict(letter=letter, measure=mname, label=m["label"], unit=m["unit"], scale=scale,
                     summary_mode=summary_mode, n_by_group={}, rows_by_group={}, q_by_group={})
        if show_box:
            panel["box_by_group"] = {}
        if summary_mode != "median_iqr":
            panel["mean_by_group"] = {}
        if sig_method == "welch":
            panel["comparisons"] = []
        if show_sig:
            panel["drawn_significance"] = []
        n_total_panel = 0
        for gi, g in enumerate(groups):
            color, marker = STYLES[gi]
            pts = [(i + 1, e["values"][mname]["value"]) for i, e in enumerate(audit)
                   if e["action"] == "keep" and e["group"] == g and e["values"][mname]["status"] == "ok"]
            vals = [v for _, v in pts]
            panel["n_by_group"][g] = len(vals)
            panel["rows_by_group"][g] = [i for i, _ in pts]
            n_total_panel += len(vals)
            q = quantile(vals, [.25, .5, .75]) if vals else None
            panel["q_by_group"][g] = q
            if not vals:
                continue
            if show_box:
                # Tukey box: Q1-Q3 box, median line, whiskers to the most extreme
                # observations inside the 1.5*IQR fences (observed points, not model bounds).
                iqr = q[2] - q[0]
                lo_fence, hi_fence = q[0] - 1.5 * iqr, q[2] + 1.5 * iqr
                wlo = min(v for v in vals if v >= lo_fence)
                whi = max(v for v in vals if v <= hi_fence)
                panel["box_by_group"][g] = dict(q1=q[0], median=q[1], q3=q[2],
                                                whisker_low=wlo, whisker_high=whi)
                box = Rectangle((gi - .17, q[0]), .34, q[2] - q[0], facecolor=color, alpha=.16,
                                edgecolor=color, linewidth=.85, zorder=1)
                box.set_gid(f"box-{letter}-{gi}")
                ax.add_patch(box)
                med_line, = ax.plot([gi - .17, gi + .17], [q[1], q[1]], color=color, lw=1.2,
                                    solid_capstyle="butt", zorder=2)
                med_line.set_gid(f"boxmed-{letter}-{gi}")
                for tag, a, b in [("lo", q[0], wlo), ("hi", q[2], whi)]:
                    wh, = ax.plot([gi, gi], [a, b], color=color, lw=.8, zorder=1)
                    wh.set_gid(f"whisker-{tag}-{letter}-{gi}")
                    cap, = ax.plot([gi - .075, gi + .075], [b, b], color=color, lw=.8, zorder=1)
                    cap.set_gid(f"cap-{tag}-{letter}-{gi}")
            xs = [gi - .13 + .22 * ((j * .61803398875 + .5) % 1 - .5) for j in range(len(vals))]
            ms = 3.7 if len(vals) < 80 else (2.5 if len(vals) < 300 else 1.8)
            alpha = .78 if len(vals) < 80 else (.52 if len(vals) < 300 else .34)
            artist, = ax.plot(xs, vals, ls="none", marker=marker, ms=ms, mec=color, mew=.5,
                              mfc=color, alpha=alpha, label=str(g))
            artist.set_gid(f"observations-{letter}-{gi}")
            pos = gi + .14
            if summary_mode == "median_iqr":
                line, = ax.plot([pos, pos], [q[0], q[2]], color="#17212B", lw=1.45,
                                solid_capstyle="butt")
                line.set_gid(f"iqr-{letter}-{gi}")
                med, = ax.plot([pos], [q[1]], marker="D", ms=4.1, color="#17212B",
                               mec="white", mew=.5)
                med.set_gid(f"median-{letter}-{gi}")
            else:
                kind = {"mean_sd": "sd", "mean_sem": "se", "mean_ci95": "ci95"}[summary_mode]
                mi = mean_interval(vals, kind)
                panel["mean_by_group"][g] = dict(mi, kind=summary_mode)
                med, = ax.plot([pos], [mi["mean"]], marker="D", ms=4.1, color="#17212B",
                               mec="white", mew=.5)
                med.set_gid(f"mean-{letter}-{gi}")
                if mi["lo"] is not None:
                    eline, = ax.plot([pos, pos], [mi["lo"], mi["hi"]], color="#17212B", lw=1.35,
                                     solid_capstyle="butt")
                    eline.set_gid(f"err-{letter}-{gi}")
                    for tag, yy in (("lo", mi["lo"]), ("hi", mi["hi"])):
                        cap, = ax.plot([pos - .075, pos + .075], [yy, yy], color="#17212B", lw=.9)
                        cap.set_gid(f"errcap-{tag}-{letter}-{gi}")
        ax.set_xticks(range(len(groups)),
                      [wrap_label(g, 14) + f"\nn={panel['n_by_group'][g]}" for g in groups])
        if rotation:
            ax.tick_params(axis="x", labelrotation=rotation)
        ax.set_xlim(-.48, len(groups) - .52)
        if n_total_panel == 0:
            ax.text(.5, .5, "No valid observations", transform=ax.transAxes, ha="center",
                    va="center", color="#6B7280", fontsize=8, gid=f"nodata-{letter}")
        ax.margins(y=.12)
        if sig_method == "welch":
            def gvals(gname):
                return [e["values"][mname]["value"] for e in audit
                        if e["action"] == "keep" and e["group"] == gname
                        and e["values"][mname]["status"] == "ok"]
            pairs = []
            for ia in range(len(groups)):
                for ib in range(ia + 1, len(groups)):
                    a, b = gvals(groups[ia]), gvals(groups[ib])
                    if len(a) >= 2 and len(b) >= 2:
                        rec = welch_test(a, b)
                    else:
                        rec = dict(status="insufficient_n", n_a=len(a), n_b=len(b),
                                   mean_a=(sum(a) / len(a) if a else None),
                                   mean_b=(sum(b) / len(b) if b else None),
                                   mean_diff=None, se=None, df=None, t=None, p=None,
                                   ci_low=None, ci_high=None, cohen_d=None)
                    rec.update(group_a=groups[ia], group_b=groups[ib],
                               group_a_index=ia, group_b_index=ib)
                    pairs.append(rec)
            for rec, q in zip(pairs, holm_adjust([r.get("p") for r in pairs])):
                rec["holm_p"] = q
                rec["significant"] = bool(q is not None and q < sig_alpha)
                rec["note"] = "" if rec.get("status") == "ok" else str(rec.get("status"))
            panel["comparisons"] = pairs
            for rec in pairs:
                mapping["comparisons"].append(dict(panel=letter, measure=mname, **rec))
            if show_sig and n_total_panel > 0:
                sigs = [r for r in pairs if r.get("holm_p") is not None and r["holm_p"] < sig_alpha]
                sigs.sort(key=lambda r: (r["holm_p"], abs(r["group_a_index"] - r["group_b_index"]),
                                         r["group_a_index"], r["group_b_index"]))
                drawn = sigs[:6]
                if drawn:
                    cur_lo, cur_hi = ax.get_ylim()
                    log_axis = (scale == "log")
                    if log_axis:
                        lo_l, hi_l = math.log10(cur_lo), math.log10(cur_hi)
                        span = hi_l - lo_l
                        def at(u):
                            return 10 ** (hi_l + u * span)
                        tick_delta = 0.025 * span
                        ypos = lambda y: math.log10(y) - tick_delta
                        txtpos = lambda y: 10 ** (math.log10(y) + 0.012 * span)
                    else:
                        lo_l, hi_l = cur_lo, cur_hi
                        span = hi_l - lo_l
                        def at(u):
                            return hi_l + u * span
                        tick_delta = 0.025 * span
                        ypos = lambda y: y - tick_delta
                        txtpos = lambda y: y + 0.012 * span
                    top_u = 0.10 + 0.05 * len(drawn) + 0.06
                    ax.set_ylim(cur_lo, at(top_u))
                    for k, rec in enumerate(drawn):
                        x1, x2 = rec["group_a_index"], rec["group_b_index"]
                        y = at(0.07 + 0.05 * k)
                        ylow = (10 ** ypos(y)) if log_axis else ypos(y)
                        line, = ax.plot([x1, x1, x2, x2], [ylow, y, y, ylow],
                                        color="#17212B", lw=.8, zorder=6)
                        line.set_gid(f"sig-{letter}-{k}")
                        stars = stars_for(rec["holm_p"])
                        ty = txtpos(y)
                        tx = ax.text((x1 + x2) / 2.0, ty, stars, ha="center", va="bottom",
                                     fontsize=7.2, color="#17212B", weight="bold", zorder=7)
                        tx.set_gid(f"sigtext-{letter}-{k}")
                        panel["drawn_significance"].append(dict(
                            index=k, group_a=rec["group_a"], group_b=rec["group_b"],
                            group_a_index=x1, group_b_index=x2, p=rec.get("p"),
                            holm_p=rec["holm_p"], stars=stars, y_top=y, y_low=ylow,
                            text_y=ty))
        letter_text = ax.text(-.115 if ncols > 1 else -.045, 1.022, letter, transform=ax.transAxes, weight="bold",
                              fontsize=10, va="bottom", ha="left")
        texts_to_check.append(letter_text)
        mapping["panels"].append(panel)
    # Hide any unused axes in the last row.
    for idx in range(n, nrows * ncols):
        r, c = divmod(idx, ncols)
        axes[r][c].set_visible(False)
    for ax in axes.ravel():
        if ax.get_visible() and ax.get_title():
            texts_to_check.append(ax.title)
    for t in fig.legends[0].get_texts() if fig.legends else []:
        texts_to_check.append(t)
    text_collision_check(fig, texts_to_check)
    fig.canvas.draw()
    for idx, m in enumerate(measures):
        r, c = divmod(idx, ncols)
        ax = axes[r][c]
        panel = mapping["panels"][idx]
        panel["axes_fraction"] = list(ax.get_position().bounds)
        panel["xlim"] = list(ax.get_xlim())
        panel["ylim"] = list(ax.get_ylim())
    mapping["counts"] = dict(count_actions)
    mapping["n_excluded"] = sum(1 for e in audit if e["action"] != "keep")
    mapping["n_kept_any"] = sum(1 for e in audit if e["action"] == "keep")
    out.mkdir(parents=True, exist_ok=False)
    save_json(out / "rows.json", audit)
    save_json(out / "fields.json", meta)
    save_json(out / "mapping.json", mapping)
    save_figure(fig, out, cfg["dpi"])
    plt.close(fig)
    # Caption with per-panel, per-group n and explicit interval meaning.
    parts = []
    for p in mapping["panels"]:
        ns = ", ".join(f"{g} n={p['n_by_group'][g]}" for g in groups)
        parts.append(f"{p['letter']} {p['label']} ({p['unit']}): {ns}")
    if summary_mode == "median_iqr":
        overlay = ("black diamonds mark medians and vertical lines span Q1-Q3 (linear interpolation), "
                   "not confidence intervals or error bars. ")
    elif summary_mode == "mean_sd":
        overlay = ("black diamonds mark group means and vertical error bars span +/- 1 sample SD "
                   "(n-1 denominator), not standard error, confidence interval or IQR; groups with "
                   "n=1 have no interval. ")
    elif summary_mode == "mean_sem":
        overlay = ("black diamonds mark group means and vertical error bars span +/- 1 standard "
                   "error (SE = sample SD/sqrt(n)), not +/-1 SD, 95% confidence interval or IQR; "
                   "groups with n=1 have no interval. ")
    else:
        overlay = ("black diamonds mark group means and vertical error bars span the 95% confidence "
                   "interval of the mean using the t critical value (n-1 df; mean +/- t*SD/sqrt(n)), "
                   "not +/-1 SD, standard error or IQR; groups with n=1 have no interval. ")
    cap = (f"{cfg['title']}. Panels: " + "; ".join(parts) +
           (". Overlaid Tukey boxes span Q1-Q3 with whiskers to the most extreme observations "
            "within 1.5 IQR; " if show_box else ". Points are individual observations (horizontal offsets separate points only); ")
           + overlay
           + "Panels marked [log10] use a log10 y-axis; "
           "non-positive values are excluded and counted in rows.json. "
           f"Source: {cfg['source']}. {len(rows)} records; {mapping['n_excluded']} not plotted "
           "(see rows.json for reasons); finite in-range observations are retained, including "
           "distributional extremes. "
           + (f"{sum(1 for e in audit if 'duplicate_row_review' in e['flags'])} exact duplicate rows retained "
              "under review policy. " if any('duplicate_row_review' in e['flags'] for e in audit) else "")
           + (f"{sum(1 for e in audit if 'duplicate_equal_first' in e['reasons'])} exact duplicate rows dropped "
              "(first copy kept). " if any('duplicate_equal_first' in e['reasons'] for e in audit) else ""))
    if sig_method == "welch":
        sig_total = sum(1 for c in mapping["comparisons"] if c.get("significant"))
        sig_drawn = sum(len(p.get("drawn_significance", [])) for p in mapping["panels"])
        cap += (f"Group comparisons: two-sided Welch t-tests on raw values, Holm-adjusted within "
                f"each panel (family = estimable pairs in that panel, alpha={sig_alpha:g}); "
                f"{sig_total} of {len(mapping['comparisons'])} pairwise comparison(s) significant")
        if show_sig:
            cap += (f"; the {sig_drawn} most significant bracket(s) are drawn (up to 6 per panel; "
                    "* p<0.05, ** p<0.01, *** p<0.001 based on Holm-adjusted p)")
        cap += (". Full statistics, 95% CI of the mean difference and Cohen's d are in "
                "comparisons.csv. ")
    else:
        cap += "Descriptive only."
    acct = value_accounting(audit)
    cap += (f"Value accounting: {acct['n_zero_values']} measured zero(s) retained as valid "
            f"values on linear axes; {acct['n_missing_values']} empty/missing cell(s) not imputed; "
            f"{acct['n_invalid_values']} other rule exclusion(s) (rows.json).")
    cap_text = cap + "\n"
    (out / "caption.txt").write_text(cap_text, encoding="utf8")
    (out / "caption.md").write_text(cap_text, encoding="utf8")
    if sig_method == "welch":
        with (out / "comparisons.csv").open("w", newline="", encoding="utf8") as f:
            w = csv.DictWriter(f, fieldnames=COMP_COLS)
            w.writeheader()
            for rec in mapping["comparisons"]:
                row = dict(panel=rec.get("panel", ""), measure=rec.get("measure", ""),
                           group_a=rec.get("group_a", ""), group_b=rec.get("group_b", ""),
                           n_a=rec.get("n_a"), n_b=rec.get("n_b"),
                           mean_a=rec.get("mean_a"), mean_b=rec.get("mean_b"),
                           mean_diff_a_minus_b=rec.get("mean_diff"),
                           se=rec.get("se"), df=rec.get("df"), t=rec.get("t"),
                           p=rec.get("p"), holm_p=rec.get("holm_p"),
                           ci_low=rec.get("ci_low"), ci_high=rec.get("ci_high"),
                           cohens_d=rec.get("cohen_d"),
                           significant=("" if rec.get("significant") is None
                                        else ("yes" if rec["significant"] else "no")),
                           note=rec.get("note", ""))
                w.writerow({k: ("" if v is None else v) for k, v in row.items()})
    save_json(out / "figure.json", cfg)
    acc = accessibility_report([(g, STYLES[i][0], STYLES[i][1]) for i, g in enumerate(groups)],
                               mode="panels", direct_labels=True)
    save_json(out / "accessibility.json", acc)
    files = ["figure.pdf", "figure.svg", "figure.png", "gray.png", "caption.txt", "caption.md",
             "rows.json", "mapping.json", "fields.json", "accessibility.json"]
    if sig_method == "welch":
        files.append("comparisons.csv")
    summary = dict(kind="panels", chart=("box_jitter" if show_box else "strip_median_iqr"),
                   show_box=bool(show_box), dedup_mode=cfg.get("dedup", "review"),
                   dedup_actions=mapping.get("counts", {}),
                   status="complete", n_source=len(rows),
                   n_kept_any=mapping["n_kept_any"], n_excluded=mapping["n_excluded"],
                   panels=len(measures), groups=groups, dpi=cfg["dpi"],
                   summary_mode=summary_mode, sig_method=sig_method,
                   n_comparisons=len(mapping["comparisons"]),
                   n_significant=sum(1 for c in mapping["comparisons"] if c.get("significant")),
                   width_mm=width_mm, height_mm=height_mm, files=files,
                   missing_zero_tracking=missing_zero_tracking(acct), **acct)
    finalize(out, source, cfg, ["panels.py", "verify_panels.py"], summary)
    print("rendered", count_actions)


if __name__ == "__main__":
    main()