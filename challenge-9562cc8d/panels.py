#!/usr/bin/env python3
"""Source-linked multi-panel grouped distribution figure.

Usage: python3 panels.py <source.csv|source.db> <panels_config.json> <new_out_dir>
"""
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import NullFormatter, ScalarFormatter

from vizlib import (STYLES, accessibility_report, finalize, load_json, missing_codes,
                    parse_cell, quantile, read_table, require, resolve_font,
                    save_figure, save_json, setup_style, text_collision_check)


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
    require(1 <= len(cfg.get("groups", [])) <= 12, "invalid groups")
    n = len(measures)
    ncols = int(cfg.get("ncols") or (2 if n <= 4 else 3 if n <= 9 else 4))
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
    cfg.update(width_mm=width_mm, height_mm=height_mm, ncols=ncols, font=font)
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
    if show_box:
        sub = (f"{n} panels | points: observations | boxes: Q1-Q3, Tukey whiskers"
               if width_mm >= 120 else f"{n} panels | Tukey boxes + points")
    else:
        sub = f"{n} panels | points: individual observations | black diamond/line: median and Q1-Q3 (IQR)"
    if log_names:
        sub += " | log10 panels marked"
    fig.text(.055, sub_y, sub, size=8, color="#425766", va="center")
    legend_handles = [Line2D([0], [0], ls="none", marker=STYLES[i][1], color=STYLES[i][0],
                             mec=STYLES[i][0], mfc=STYLES[i][0], ms=5, mew=.6, label=g)
                      for i, g in enumerate(groups)]
    fig.legend(handles=legend_handles, loc="upper center", bbox_to_anchor=(.5, legend_y),
               ncol=min(len(groups), 4), frameon=False, handlelength=1, handletextpad=.25,
               columnspacing=.95, borderaxespad=0, fontsize=7.8)
    mapping = dict(kind="panels", source=cfg["source"], title=cfg["title"],
                   font=font, font_path=str(font_path), width_mm=width_mm, height_mm=height_mm,
                   dpi=cfg["dpi"], n_source=len(rows), groups=[], panels=[])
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
                     n_by_group={}, rows_by_group={}, q_by_group={})
        if show_box:
            panel["box_by_group"] = {}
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
            line, = ax.plot([pos, pos], [q[0], q[2]], color="#17212B", lw=1.45, solid_capstyle="butt")
            line.set_gid(f"iqr-{letter}-{gi}")
            med, = ax.plot([pos], [q[1]], marker="D", ms=4.1, color="#17212B", mec="white", mew=.5)
            med.set_gid(f"median-{letter}-{gi}")
        ax.set_xticks(range(len(groups)),
                      [wrap_label(g, 14) + f"\nn={panel['n_by_group'][g]}" for g in groups])
        if rotation:
            ax.tick_params(axis="x", labelrotation=rotation)
        ax.set_xlim(-.48, len(groups) - .52)
        if n_total_panel == 0:
            ax.text(.5, .5, "No valid observations", transform=ax.transAxes, ha="center",
                    va="center", color="#6B7280", fontsize=8, gid=f"nodata-{letter}")
        ax.margins(y=.12)
        letter_text = ax.text(-.115, 1.022, letter, transform=ax.transAxes, weight="bold",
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
    cap = (f"{cfg['title']}. Panels: " + "; ".join(parts) +
           (". Overlaid Tukey boxes span Q1-Q3 with whiskers to the most extreme observations "
            "within 1.5 IQR; " if show_box else ". Points are individual observations (horizontal offsets separate points only); ")
           + "black diamonds mark medians and vertical lines span Q1-Q3 (linear interpolation), "
           "not confidence intervals or error bars. Panels marked [log10] use a log10 y-axis; "
           "non-positive values are excluded and counted in rows.json. "
           f"Source: {cfg['source']}. {len(rows)} records; {mapping['n_excluded']} not plotted "
           "(see rows.json for reasons); finite in-range observations are retained, including "
           "distributional extremes. "
           + (f"{sum(1 for e in audit if 'duplicate_row_review' in e['flags'])} exact duplicate rows retained "
              "under review policy. " if any('duplicate_row_review' in e['flags'] for e in audit) else "")
           + (f"{sum(1 for e in audit if 'duplicate_equal_first' in e['reasons'])} exact duplicate rows dropped "
              "(first copy kept). " if any('duplicate_equal_first' in e['reasons'] for e in audit) else "")
           + "Descriptive only.")
    (out / "caption.txt").write_text(cap + "\n", encoding="utf8")
    save_json(out / "figure.json", cfg)
    acc = accessibility_report([(g, STYLES[i][0], STYLES[i][1]) for i, g in enumerate(groups)],
                               mode="panels", direct_labels=True)
    save_json(out / "accessibility.json", acc)
    summary = dict(kind="panels", status="complete", n_source=len(rows),
                   n_kept_any=mapping["n_kept_any"], n_excluded=mapping["n_excluded"],
                   panels=len(measures), groups=groups, dpi=cfg["dpi"],
                   width_mm=width_mm, height_mm=height_mm,
                   files=["figure.pdf", "figure.svg", "figure.png", "gray.png", "caption.txt",
                          "rows.json", "mapping.json", "fields.json", "accessibility.json"])
    finalize(out, source, cfg, ["panels.py", "verify_panels.py"], summary)
    print("rendered", count_actions)


if __name__ == "__main__":
    main()