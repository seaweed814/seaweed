#!/usr/bin/env python3
"""Source-linked continuous x-y scatter with optional log axes and OLS trend.

Usage: python3 scatter.py <source.csv|source.db> <scatter_config.json> <new_out_dir>
"""
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import NullFormatter, ScalarFormatter

from vizlib import (STYLES, accessibility_report, finalize, fmt_num, fmt_p, load_json,
                    missing_codes, parse_cell, quantile, read_table, require, resolve_font,
                    save_figure, save_json, setup_style, text_collision_check,
                    value_accounting)


def missing_zero_tracking(acct):
    return {"measured_zero_values": acct.get("n_zero_values"),
            "empty_or_missing_values": acct.get("n_missing_values"),
            "invalid_values": acct.get("n_invalid_values"),
            "policy": "measured zeros are valid observations and are retained; empty/missing cells are "
                      "never imputed; invalid cells are excluded and counted in rows.json"}

def betacf(a, b, x):
    MAXIT, EPS, FPMIN = 250, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1.0 - qab * x / qap
    d = FPMIN if abs(d) < FPMIN else d
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = FPMIN if abs(1 + aa * d) < FPMIN else 1 + aa * d
        c = FPMIN if abs(1 + aa / c) < FPMIN else 1 + aa / c
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = FPMIN if abs(1 + aa * d) < FPMIN else 1 + aa * d
        c = FPMIN if abs(1 + aa / c) < FPMIN else 1 + aa / c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def betai(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return bt * betacf(a, b, x) / a
    return 1.0 - bt * betacf(b, a, 1 - x) / b


def p_from_t(t, df):
    if t is None or df <= 0:
        return None
    return max(0.0, min(1.0, betai(df / 2.0, 0.5, df / (df + t * t))))


def t_crit_975(df):
    lo, hi = 0.0, 4.0
    while p_from_t(hi, df) > 0.05:
        hi *= 2
    for _ in range(80):
        mid = (lo + hi) / 2
        if p_from_t(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clean_scatter(rows, cfg, header):
    codes = missing_codes(cfg)
    group_col = cfg.get("group")
    id_col = cfg.get("id")
    groups = [str(g) for g in (cfg.get("groups") or ["All observations"])]
    if not group_col:
        groups = ["All observations"]
    required = [cfg["x"], cfg["y"]] + ([group_col] if group_col else []) + ([id_col] if id_col else [])
    require(len(required) == len(set(required)), "duplicate fields in config")
    require(set(required) <= set(header), "missing columns: " + str(sorted(set(required) - set(header))))
    require(1 <= len(groups) == len(set(groups)) <= 8, "scatter supports 1-8 groups")
    require(cfg.get("dedup", "review") in ("review", "equal_first", "none"), "bad dedup")
    full = [tuple(str(r[h]).strip() for h in header) for r in rows]
    seen, dups = {}, set()
    for i, key in enumerate(full):
        if key in seen and cfg.get("dedup") == "equal_first":
            dups.add(i)
        seen.setdefault(key, i)
    audit = []
    for i, r in enumerate(rows):
        g = str(r[group_col]).strip() if group_col else "All observations"
        e = dict(row=i + 1, id=r.get(id_col) if id_col else None, group=g, action="keep",
                 reasons=[], flags=[], values={})
        if group_col and g not in groups:
            e["reasons"].append("unmapped_group")
        if i in dups:
            e["reasons"].append("duplicate_equal_first")
        elif seen[full[i]] != i:
            e["flags"].append("duplicate_row_review")
        for axis in ("x", "y"):
            spec = dict(lo=cfg.get(axis + "min"), hi=cfg.get(axis + "max"),
                        log=(cfg.get(axis + "scale", "linear") == "log"))
            st, val = parse_cell(r[cfg[axis]], codes, spec["lo"], spec["hi"], log=spec["log"])
            e["values"][axis] = dict(raw=r[cfg[axis]] if isinstance(r[cfg[axis]], (str, int, float, bool))
                                     or r[cfg[axis]] is None else str(r[cfg[axis]]),
                                     status=st, value=val)
            if st != "ok":
                e["reasons"].append(f"{axis}:{st}")
        if e["reasons"]:
            e["action"] = "exclude"
        audit.append(e)
    for axis, col in (("x", cfg["x"]), ("y", cfg["y"])):
        for g in groups:
            vals = [(e, e["values"][axis]["value"]) for e in audit
                    if e["action"] == "keep" and e["group"] == g and e["values"][axis]["status"] == "ok"]
            if len(vals) >= 4:
                ys = [v for _, v in vals]
                q1, _, q3 = quantile(ys, [.25, .5, .75])
                lo, hi = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
                for e, v in vals:
                    if v < lo or v > hi:
                        e["flags"].append(axis + ":IQR_keep")
    return audit


def ols_fit(points, cfg):
    """points: list of (x,y) on original scale. Fit on plotted (possibly log10) scale."""
    n = len(points)
    if n < 3:
        return dict(status="insufficient_n", n=n)
    xlog = cfg.get("xscale", "linear") == "log"
    ylog = cfg.get("yscale", "linear") == "log"
    tx = [math.log10(x) if xlog else x for x, _ in points]
    ty = [math.log10(y) if ylog else y for _, y in points]
    mx, my = sum(tx) / n, sum(ty) / n
    sxx = sum((a - mx) ** 2 for a in tx)
    syy = sum((b - my) ** 2 for b in ty)
    sxy = sum((a - mx) * (b - my) for a, b in zip(tx, ty))
    if sxx <= 0 or syy <= 0:
        return dict(status="constant_axis", n=n)
    slope = sxy / sxx
    intercept = my - slope * mx
    r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    r2 = r * r
    sse = sum((b - (intercept + slope * a)) ** 2 for a, b in zip(tx, ty))
    s = math.sqrt(max(0.0, sse / (n - 2)))
    se_slope = s / math.sqrt(sxx)
    df = n - 2
    tc = t_crit_975(df)
    p = 0.0 if abs(slope / max(se_slope, 1e-300)) > 1e150 else p_from_t(slope / se_slope, df)
    lo_t, hi_t = min(tx), max(tx)
    grid_t = [lo_t + (hi_t - lo_t) * i / 79 for i in range(80)]
    grid = []
    for g in grid_t:
        yhat = intercept + slope * g
        half = tc * s * math.sqrt(1.0 / n + (g - mx) ** 2 / sxx)
        if ylog:
            yc, yl, yh = 10 ** yhat, 10 ** (yhat - half), 10 ** (yhat + half)
        else:
            yc, yl, yh = yhat, yhat - half, yhat + half
        gx = 10 ** g if xlog else g
        grid.append(dict(tx=g, x=gx, y=yc, y_lo=yl, y_hi=yh))
    # Back-transform endpoint/predicted values only for reporting; stats stay on fit scale.
    return dict(status="ok", n=n, slope=slope, intercept=intercept, r=r, r2=r2, p=p,
                slope_ci=[slope - tc * se_slope, slope + tc * se_slope],
                t_crit=tc, df=df, resid_sd=s, xbar=mx, sxx=sxx,
                x_scale=cfg.get("xscale", "linear"), y_scale=cfg.get("yscale", "linear"),
                grid=grid, line_first=[grid[0]["x"], grid[0]["y"]],
                line_last=[grid[-1]["x"], grid[-1]["y"]])


def main():
    source, cfg_path, out = map(Path, sys.argv[1:4])
    cfg = load_json(cfg_path)
    require(cfg.get("kind") == "scatter", "config kind must be 'scatter'")
    require(cfg.get("source") and cfg.get("title"), "source and title required")
    require(cfg.get("xlabel") and cfg.get("xunit") and cfg.get("ylabel") and cfg.get("yunit"),
            "xlabel/xunit/ylabel/yunit required")
    for k in ("xunit", "yunit"):
        require("REPLACE_ME" not in str(cfg[k]), "replace placeholder unit " + k)
    require(cfg.get("xscale", "linear") in ("linear", "log")
            and cfg.get("yscale", "linear") in ("linear", "log"), "bad axis scale")
    require(cfg.get("trend", "none") in ("none", "ols"), "trend must be none/ols")
    require(cfg.get("dpi", 0) >= 300, "dpi >= 300")
    require(cfg.get("width_mm", 0) >= 75 and cfg.get("height_mm", 0) >= 65, "figure too small")
    rows, meta = read_table(source, cfg)
    header = meta["header"]
    cfg["groups"] = [str(g) for g in (cfg.get("groups") or ["All observations"])]
    if not cfg.get("group"):
        cfg["groups"] = ["All observations"]
    audit = clean_scatter(rows, cfg, header)
    require(any(e["action"] == "keep" for e in audit), "no usable points after cleaning")
    groups = cfg["groups"]
    font, font_path = resolve_font(cfg.get("font"), [cfg["title"], cfg["source"], cfg["xlabel"],
                                                      cfg["ylabel"], cfg["xunit"], cfg["yunit"]] + groups)
    cfg["font"] = font
    setup_style(font)
    width_mm, height_mm = float(cfg["width_mm"]), float(cfg["height_mm"])
    w, h = width_mm / 25.4, height_mm / 25.4
    Hpt = h * 72.0
    fig, ax = plt.subplots(figsize=(w, h), dpi=144)
    fig.subplots_adjust(left=.175, right=.965, top=1 - 58 / Hpt, bottom=max(.16, 40 / Hpt))
    fig.text(.075, 1 - 17 / Hpt, cfg["title"], size=11.2, weight="bold", va="center")
    scale_note = []
    if cfg.get("xscale") == "log":
        scale_note.append("x log10")
    if cfg.get("yscale") == "log":
        scale_note.append("y log10")
    sub = "Each point: one observation" + (("; " + ", ".join(scale_note)) if scale_note else "")
    fig.text(.075, 1 - 38 / Hpt, sub, size=7.6, color="#425766", va="center")
    if cfg.get("xscale") == "log":
        ax.set_xscale("log")
        ax.xaxis.set_major_formatter(ScalarFormatter())
        ax.xaxis.set_minor_formatter(NullFormatter())
    if cfg.get("yscale") == "log":
        ax.set_yscale("log")
        ax.yaxis.set_major_formatter(ScalarFormatter())
        ax.yaxis.set_minor_formatter(NullFormatter())
    ax.set_xlabel(cfg["xlabel"] + " (" + cfg["xunit"] + (", log10 scale" if cfg["xscale"] == "log" else "") + ")")
    ax.set_ylabel(cfg["ylabel"] + " (" + cfg["yunit"] + (", log10 scale" if cfg["yscale"] == "log" else "") + ")")
    ax.set_axisbelow(True)
    ax.grid(True, which="major", color="#DBE2E7", lw=.55)
    ax.tick_params(length=3, width=.65, labelsize=7.8)
    mapping = dict(kind="scatter", source=cfg["source"], title=cfg["title"], font=font,
                   font_path=str(font_path), width_mm=width_mm, height_mm=height_mm,
                   dpi=cfg["dpi"], x=cfg["x"], y=cfg["y"], xlabel=cfg["xlabel"],
                   ylabel=cfg["ylabel"], xunit=cfg["xunit"], yunit=cfg["yunit"],
                   xscale=cfg.get("xscale", "linear"), yscale=cfg.get("yscale", "linear"),
                   trend=cfg.get("trend", "none"), groups=[])
    all_pts = []
    all_seen = set()
    handles = []
    for gi, g in enumerate(groups):
        color, marker = STYLES[gi]
        pts = [(e["row"], e["values"]["x"]["value"], e["values"]["y"]["value"]) for e in audit
               if e["action"] == "keep" and e["group"] == g
               and e["values"]["x"]["status"] == "ok" and e["values"]["y"]["status"] == "ok"]
        require(pts or len(groups) > 1, "no usable points in the only group")
        xs = [p[1] for p in pts]
        ys = [p[2] for p in pts]
        ms = 4.1 if len(pts) < 100 else (2.9 if len(pts) < 400 else 1.9)
        alpha = .78 if len(pts) < 100 else (.55 if len(pts) < 400 else .34)
        artist, = ax.plot(xs, ys, ls="none", marker=marker, ms=ms, mec=color, mew=.5,
                          mfc=color, alpha=alpha, label=f"{g} (n={len(pts)})")
        artist.set_gid(f"observations-{gi}")
        handles.append(Line2D([0], [0], ls="none", marker=marker, color=color, mec=color,
                              mfc=color, ms=4.5, mew=.5, label=f"{g} (n={len(pts)})"))
        mapping["groups"].append(dict(group=g, color=color, marker=marker,
                                      rows=[p[0] for p in pts], n=len(pts)))
        all_pts.extend([(p[1], p[2]) for p in pts])
        all_seen.update(p[0] for p in pts)
    trend = None
    if cfg.get("trend") == "ols":
        trend = ols_fit(all_pts, cfg)
        if trend["status"] == "ok":
            gx = [pt["x"] for pt in trend["grid"]]
            gy = [pt["y"] for pt in trend["grid"]]
            glo = [pt["y_lo"] for pt in trend["grid"]]
            ghi = [pt["y_hi"] for pt in trend["grid"]]
            ax.fill_between(gx, glo, ghi, color="#17212B", alpha=.13, lw=0, zorder=1)
            # fill_between returns PolyCollection; attach gid for the verifier.
            ax.collections[-1].set_gid("trend-band")
            line, = ax.plot(gx, gy, color="#17212B", lw=1.3, zorder=2)
            line.set_gid("trend-line")
            handles.append(Line2D([0], [0], color="#17212B", lw=1.3,
                                  label="OLS fit (95% CI of mean)"))
        else:
            require(trend["status"] == "insufficient_n", "trend cannot be estimated: " + trend["status"])
    mapping["trend_result"] = trend
    ax.set_xlim(*ax.get_xlim())
    ax.margins(x=.07, y=.10)
    if handles:
        ax.legend(handles=handles, loc="best", frameon=False, fontsize=7.4,
                  handlelength=1.2, handletextpad=.5, borderaxespad=.3)
    texts = [t for t in fig.texts] + [ax.xaxis.label, ax.yaxis.label]
    if ax.get_legend():
        texts += list(ax.get_legend().get_texts())
    text_collision_check(fig, texts)
    fig.canvas.draw()
    mapping["axes_fraction"] = list(ax.get_position().bounds)
    mapping["xlim"] = list(ax.get_xlim())
    mapping["ylim"] = list(ax.get_ylim())
    mapping["counts"] = dict(Counter(e["action"] for e in audit))
    mapping["n_source"] = len(rows)
    mapping["n_excluded"] = sum(1 for e in audit if e["action"] != "keep")
    mapping["n_plotted"] = len(all_pts)
    out.mkdir(parents=True, exist_ok=False)
    save_json(out / "rows.json", audit)
    save_json(out / "fields.json", meta)
    save_json(out / "mapping.json", mapping)
    save_figure(fig, out, cfg["dpi"])
    plt.close(fig)
    cap = (f"{cfg['title']}. Each marker is one observation"
           + (f"; groups: " + ", ".join(f"{g['group']} n={g['n']}" for g in mapping["groups"])
              if cfg.get("group") else f" (n={mapping['n_plotted']})") + ". ")
    if trend and trend["status"] == "ok":
        lo, hi = trend["slope_ci"]
        if cfg["xscale"] == "log" and cfg["yscale"] == "log":
            slope_unit = "log10(y) per log10(x)"
        elif cfg["xscale"] == "log":
            slope_unit = f"{cfg['yunit']} per log10 unit of {cfg['xlabel']}"
        elif cfg["yscale"] == "log":
            slope_unit = f"log10({cfg['yunit']}) per {cfg['xunit']}"
        else:
            slope_unit = f"{cfg['yunit']} per {cfg['xunit']}"
        cap += (f"OLS fit on the plotted scale: slope = {trend['slope']:.4g} "
                f"({slope_unit}; 95% CI {lo:.4g} to {hi:.4g}); "
                f"R2 = {trend['r2']:.4f}; Pearson r = {trend['r']:.4f}; "
                f"{fmt_p(trend['p'])}; n = {trend['n']}. "
                "The shaded band is the 95% CI of the mean response, not a prediction interval. ")
    elif cfg.get("trend") == "ols":
        cap += "OLS trend requested but not estimable (n < 3 or constant axis); no line drawn. "
    else:
        cap += "No fitted trend or inferential test was drawn. "
    cap += (f"Horizontal axis: {cfg['xlabel']} ({cfg['xunit']}"
            + (", log10 scale" if cfg["xscale"] == "log" else "") + "); vertical axis: "
            + f"{cfg['ylabel']} ({cfg['yunit']}" + (", log10 scale" if cfg["yscale"] == "log" else "") + "). "
            + f"Source: {cfg['source']}. {len(rows)} records; {mapping['n_excluded']} not plotted "
              "(see rows.json); finite in-range observations retained, including extremes. "
            + (f"{sum(1 for e in audit if 'duplicate_row_review' in e['flags'])} exact duplicate rows retained "
               "under review policy. " if any('duplicate_row_review' in e['flags'] for e in audit) else "")
            + (f"{sum(1 for e in audit if 'duplicate_equal_first' in e['reasons'])} exact duplicate rows dropped "
               "(first copy kept). " if any('duplicate_equal_first' in e['reasons'] for e in audit) else "")
            + "Descriptive only.")
    acct = value_accounting(audit)
    cap += (f"Value accounting: {acct['n_zero_values']} measured zero(s) kept on linear axes; "
            f"{acct['n_missing_values']} empty/missing cell(s) not imputed; "
            f"{acct['n_invalid_values']} other exclusion(s) (non-positive on log axes or "
            "outside explicit bounds; see rows.json).")
    cap_text = cap + "\n"
    (out / "caption.txt").write_text(cap_text, encoding="utf8")
    (out / "caption.md").write_text(cap_text, encoding="utf8")
    save_json(out / "figure.json", cfg)
    acc = accessibility_report([(g, STYLES[i][0], STYLES[i][1]) for i, g in enumerate(groups)],
                               mode="scatter", direct_labels=True,
                               extra_notes=["Fitted line/band use line style and legend text in addition to colour."])
    save_json(out / "accessibility.json", acc)
    summary = dict(kind="scatter", chart="scatter", x=cfg.get("x"), y=cfg.get("y"),
                   xscale=cfg.get("xscale", "linear"), yscale=cfg.get("yscale", "linear"),
                   status="complete", n_source=len(rows), **acct,
                   n_kept_any=len(rows) - mapping["n_excluded"],
                   n_excluded=mapping["n_excluded"], n_plotted=mapping["n_plotted"],
                   groups=groups, trend_status=(trend or {}).get("status"),
                   r2=(trend or {}).get("r2"), slope=(trend or {}).get("slope"),
                   dpi=cfg["dpi"], missing_zero_tracking=missing_zero_tracking(acct),
                   files=["figure.pdf", "figure.svg", "figure.png", "gray.png",
                                          "caption.txt", "caption.md", "rows.json", "mapping.json", "fields.json",
                                          "accessibility.json"])
    finalize(out, source, cfg, ["scatter.py", "verify_scatter.py"], summary)
    print("rendered", mapping["n_plotted"], "points;", len(groups), "groups; trend",
          (trend or {}).get("status"))


if __name__ == "__main__":
    main()