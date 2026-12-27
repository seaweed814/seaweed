#!/usr/bin/env python3
"""Source-linked correlation heatmap with pairwise-complete n and assumption flags.

Usage: python3 heatmap.py <source.csv|source.db> <heatmap_config.json> <new_out_dir>
"""
import csv
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.patches import Rectangle
from matplotlib.ticker import NullLocator

from vizlib import (accessibility_report, finalize, load_json, missing_codes, parse_cell,
                    read_table, require, resolve_font, save_figure, save_json,
                    setup_style, text_collision_check, value_accounting)

CMAP_COLORS = ["#B2182B", "#F7F7F7", "#2166AC"]


def missing_zero_tracking(acct):
    return {"measured_zero_values": acct.get("n_zero_values"),
            "empty_or_missing_values": acct.get("n_missing_values"),
            "invalid_values": acct.get("n_invalid_values"),
            "policy": "measured zeros are valid observations and are retained; empty/missing cells are "
                      "never imputed; invalid cells are excluded and counted in rows.json"}

def require_finite(x):
    require(x is None or math.isfinite(x), "non-finite statistic")


def betacf(a, b, x):
    MAXIT, EPS, FPMIN = 250, 3e-14, 1e-300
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
    x = df / (df + t * t)
    p = betai(df / 2.0, 0.5, x)
    return max(0.0, min(1.0, p))


def pearson_test(x, y):
    n = len(x)
    if n < 3:
        return None, None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None, None
    r = sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(sxx * syy)
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        p = 0.0
    else:
        t = r * math.sqrt((n - 2) / max(1e-300, 1 - r * r))
        p = p_from_t(t, n - 2)
    return r, p


def ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    out = [0.0] * len(vals)
    i = 0
    while i < len(vals):
        j = i
        while j + 1 < len(vals) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            out[order[k]] = avg
        i = j + 1
    return out


def spearman_test(x, y):
    if len(x) < 3:
        return None, None
    return pearson_test(ranks(x), ranks(y))


def fisher_ci(r, n):
    if r is None or n is None or n <= 3:
        return None, None
    if abs(r) >= 0.999999:
        return (1.0, 1.0) if r > 0 else (-1.0, -1.0)
    z = math.atanh(r)
    se = 1.0 / math.sqrt(n - 3)
    return max(-1.0, math.tanh(z - 1.95996398454 * se)), min(1.0, math.tanh(z + 1.95996398454 * se))


def holm(items):
    """items: list of (key, p_or_None). Returns dict key -> adjusted p."""
    valid = [(k, p) for k, p in items if p is not None]
    m = len(valid)
    valid.sort(key=lambda z: z[1])
    out, prev = {}, 0.0
    for i, (k, p) in enumerate(valid):
        adj = min(1.0, max(prev, p * (m - i)))
        out[k] = adj
        prev = adj
    return out


def clean_matrix(rows, cfg, header):
    codes = missing_codes(cfg)
    measures = cfg["measures"]
    require(2 <= len(measures) <= 26, "heatmap supports 2-26 variables")
    require(len(measures) == len(set(measures)), "duplicate measures")
    require(set(measures) <= set(header), "missing columns: " + str(sorted(set(measures) - set(header))))
    require(cfg.get("dedup", "review") in ("review", "equal_first", "none"), "bad dedup")
    full = [tuple(str(r[h]).strip() for h in header) for r in rows]
    seen, dup_rows = {}, set()
    for i, key in enumerate(full):
        if key in seen and cfg.get("dedup") == "equal_first":
            dup_rows.add(i)
        seen.setdefault(key, i)
    audit = []
    for i, r in enumerate(rows):
        e = dict(row=i + 1, action="keep", reasons=[], flags=[], values={})
        if i in dup_rows:
            e["reasons"].append("duplicate_equal_first")
        elif seen[full[i]] != i:
            e["flags"].append("duplicate_row_review")
        any_ok = False
        for m in measures:
            st, val = parse_cell(r[m], codes)
            e["values"][m] = dict(raw=r[m] if isinstance(r[m], (str, int, float, bool)) or r[m] is None else str(r[m]),
                                  status=st, value=val)
            any_ok = any_ok or st == "ok"
        if not any_ok:
            e["reasons"].append("no_valid_measure")
        if e["reasons"]:
            e["action"] = "exclude"
        audit.append(e)
    return audit


def compute_matrix(audit, measures, min_n):
    keep = [e for e in audit if e["action"] == "keep"]
    valid = {}
    for m in measures:
        vals = [e["values"][m]["value"] for e in keep if e["values"][m]["status"] == "ok"]
        valid[m] = vals
    constant = {}
    for m in measures:
        v = valid[m]
        constant[m] = len(v) < 2 or max(v) == min(v)
    pair_rows, lookup = [], {}
    for i, a in enumerate(measures):
        for j in range(i + 1, len(measures)):
            b = measures[j]
            xs, ys = [], []
            for e in keep:
                va, vb = e["values"][a], e["values"][b]
                if va["status"] == "ok" and vb["status"] == "ok":
                    xs.append(va["value"])
                    ys.append(vb["value"])
            n = len(xs)
            r = p = rho = sp = None
            warns = []
            if constant[a] or constant[b]:
                warns.append("constant_variable")
            elif n < min_n:
                warns.append(f"n<{min_n}")
            else:
                r, p = pearson_test(xs, ys)
                rho, sp = spearman_test(xs, ys)
                if n < 10:
                    warns.append("small_n<10")
                if r is not None and rho is not None and abs(r - rho) > 0.15:
                    warns.append("|r-rho|>0.15")
            lo, hi = fisher_ci(r, n)
            rec = dict(var1=a, var2=b, n=n, pearson_r=r, ci_low=lo, ci_high=hi,
                       p=p, holm_p=None, spearman_rho=rho, spearman_p=sp,
                       spearman_holm_p=None,
                       delta_r_rho=(r - rho if r is not None and rho is not None else None),
                       warnings=";".join(warns))
            pair_rows.append(rec)
            lookup[(i, j)] = rec
    hp = holm([((rec["var1"], rec["var2"]), rec["p"]) for rec in pair_rows])
    hs = holm([((rec["var1"], rec["var2"]), rec["spearman_p"]) for rec in pair_rows])
    for rec in pair_rows:
        key = (rec["var1"], rec["var2"])
        rec["holm_p"], rec["spearman_holm_p"] = hp.get(key), hs.get(key)
        for k, v in list(rec.items()):
            if isinstance(v, float):
                rec[k] = float(f"{v:.12g}")
    R = [[None] * len(measures) for _ in measures]
    N = [[None] * len(measures) for _ in measures]
    for i, a in enumerate(measures):
        R[i][i] = None if constant[a] else 1.0
        N[i][i] = len(valid[a])
        for j in range(i + 1, len(measures)):
            rec = lookup[(i, j)]
            R[i][j] = R[j][i] = rec["pearson_r"]
            N[i][j] = N[j][i] = rec["n"]
    return pair_rows, lookup, R, N, valid, constant


def wrap(s, n=16):
    out, cur = [], ""
    for part in str(s).replace("_", " ").split(" "):
        cand = part if not cur else cur + " " + part
        if len(cand) > n and cur:
            out.append(cur); cur = part
        else:
            cur = cand
    if cur:
        out.append(cur)
    return "\n".join(out)


def main():
    source, cfg_path, out = map(Path, sys.argv[1:4])
    cfg = load_json(cfg_path)
    require(cfg.get("kind") == "heatmap", "config kind must be 'heatmap'")
    require(cfg.get("source") and cfg.get("title"), "source and title required")
    require(cfg.get("dpi", 0) >= 300, "dpi >= 300 required")
    require(cfg.get("width_mm", 0) >= 75 and cfg.get("height_mm", 0) >= 65, "figure too small")
    require(cfg.get("layout", "lower") in ("lower", "full"), "layout must be lower/full")
    require(cfg.get("method", "pearson") == "pearson", "primary method must be pearson")
    min_n = int(cfg.get("min_n", 3))
    rows, meta = read_table(source, cfg)
    header = meta["header"]
    audit = clean_matrix(rows, cfg, header)
    require(any(e["action"] == "keep" for e in audit), "no usable rows after cleaning")
    measures = cfg["measures"]
    pair_rows, lookup, R, N, valid, constant = compute_matrix(audit, measures, min_n)
    n_tested = sum(1 for p in pair_rows if p["pearson_r"] is not None)
    require(n_tested >= 1, "no estimable correlation pairs (check missing/constant columns)")
    labels_map = cfg.get("labels") or {}
    labels = [str(labels_map.get(m, m)) for m in measures]
    text_for_font = [cfg["title"], cfg["source"]] + labels + measures
    font, font_path = resolve_font(cfg.get("font"), text_for_font)
    width_mm, height_mm = float(cfg["width_mm"]), float(cfg["height_mm"])
    cfg.update(font=font, width_mm=width_mm, height_mm=height_mm, layout=cfg.get("layout", "lower"),
               min_n=min_n, method="pearson")
    setup_style(font, base=7.5)
    w, h = width_mm / 25.4, height_mm / 25.4
    Wpt, Hpt = w * 72.0, h * 72.0
    m = len(measures)
    max_y_chars = max(len(wrap(x, 24).split("\n")[0]) for x in labels)
    left_pt = 8 + min(max_y_chars, 26) * 4.1
    left = max(.10, min(.34, left_pt / Wpt))
    max_x_chars = max(len(wrap(x, 18).split("\n")[0]) for x in labels)
    x_label_pt = max_x_chars * 4.1 * 0.71
    top_pt = 42 + min(x_label_pt, 90)
    top = max(.60, 1 - top_pt / Hpt)
    bottom = max(.075, 22 / Hpt)
    fig, ax = plt.subplots(figsize=(w, h), dpi=144)
    fig.subplots_adjust(left=left, right=.86, top=top, bottom=bottom)
    fig.text(.055, 1 - 16 / Hpt, cfg["title"], size=11, weight="bold", va="center")
    sub = ("Pearson r | pairwise-complete observations | fixed -1 to +1 | "
           + ("lower triangle shown (symmetric)" if cfg["layout"] == "lower" else "full symmetric matrix"))
    fig.text(.055, 1 - 36 / Hpt, sub, size=8, color="#425766", va="center")
    cmap = LinearSegmentedColormap.from_list("signed_r", CMAP_COLORS, N=256)
    norm = Normalize(vmin=-1, vmax=1)
    drawn = []
    hex_by = {}
    flag_count = 0
    # Draw row 0 at top: y axis inverted by set_ylim(m, 0).
    ax.set_xlim(0, m)
    ax.set_ylim(m, 0)
    for i in range(m):
        for j in range(m):
            if cfg["layout"] == "lower" and j > i:
                continue
            if i == j:
                val = R[i][i]
                n_cell = N[i][i]
                rec = None
            elif i > j:
                rec = lookup[(j, i)]
                val, n_cell = R[i][j], N[i][j]
            else:
                rec = lookup[(i, j)]
                val, n_cell = R[i][j], N[i][j]
            color = "#E6E6E6" if val is None else mpl.colors.to_hex(cmap(norm(val)))
            rect = Rectangle((j, i), 1, 1, facecolor=color, edgecolor="white", linewidth=.65)
            rect.set_gid(f"cell-{i}-{j}")
            ax.add_patch(rect)
            hex_by[(i, j)] = color
            txt = "n/a" if val is None else f"{val:+.2f}"
            flag = bool(rec and rec["warnings"] and "constant_variable" not in rec["warnings"])
            if flag:
                flag_count += 1
                dot, = ax.plot([j + .88], [i + .14], marker="o", ms=1.9, color="#111111", ls="none")
                dot.set_gid(f"flag-{i}-{j}")
            if cfg.get("annotate", True):
                tc = "#FFFFFF" if (val is not None and abs(val) >= .56) else "#17212B"
                if val is None:
                    tc = "#5B6570"
                tx = ax.text(j + .5, i + .5, txt, ha="center", va="center",
                             fontsize=max(5.0, min(7.8, 2.2 + 74 / m)), color=tc)
                tx.set_gid(f"celltext-{i}-{j}")
            drawn.append(dict(row=i, col=j, var1=measures[i], var2=measures[j], r=val, n=n_cell,
                              color=color, text=txt, flag=flag,
                              warnings=rec["warnings"] if rec else ""))
    ax.set_aspect("equal", adjustable="box")
    xt = [j + .5 for j in range(m)]
    yt = [i + .5 for i in range(m)]
    ax.set_xticks(xt)
    ax.set_yticks(yt)
    ax.set_xticklabels([wrap(x, 18) for x in labels], rotation=42, ha="left",
                       rotation_mode="anchor", fontsize=7.0)
    ax.set_yticklabels([wrap(x, 24) for x in labels], fontsize=7.1)
    ax.xaxis.tick_top()
    ax.tick_params(length=0, pad=3)
    for sp in ax.spines.values():
        sp.set_visible(False)
    sm = mpl.cm.ScalarMappable(norm=norm, cmap=cmap)
    cb = fig.colorbar(sm, ax=ax, fraction=.035, pad=.025, ticks=[-1, -.5, 0, .5, 1])
    cb.ax.set_gid("colorbar")
    cb.set_label("Pearson r (fixed -1 to +1)", fontsize=7.4)
    cb.ax.tick_params(labelsize=7, length=2.5, width=.6)
    cb.outline.set_linewidth(.6)
    cb.outline.set_edgecolor("#627381")
    # Header and figure-level text must stay inside the canvas without collisions.
    texts = list(fig.texts) + list(cb.ax.get_yticklabels()) + [cb.ax.yaxis.label]
    text_collision_check(fig, texts)
    fig.canvas.draw()
    pos = list(ax.get_position().bounds)
    out.mkdir(parents=True, exist_ok=False)
    save_json(out / "rows.json", audit)
    save_json(out / "fields.json", meta)
    with (out / "correlations.csv").open("w", newline="", encoding="utf8") as f:
        cols = ["var1", "var2", "n", "pearson_r", "ci_low", "ci_high", "p", "holm_p",
                "spearman_rho", "spearman_p", "spearman_holm_p", "delta_r_rho", "warnings"]
        wr = csv.DictWriter(f, fieldnames=cols)
        wr.writeheader()
        for rec in pair_rows:
            wr.writerow({k: ("" if rec[k] is None else rec[k]) for k in cols})
    nvals = [p["n"] for p in pair_rows if p["n"] is not None]
    mapping = dict(kind="heatmap", source=cfg["source"], title=cfg["title"], font=font,
                   font_path=str(font_path), width_mm=width_mm, height_mm=height_mm,
                   dpi=cfg["dpi"], method="pearson", secondary="spearman", min_n=min_n,
                   layout=cfg["layout"], vmin=-1.0, vmax=1.0, cmap_colors=CMAP_COLORS,
                   variables=[dict(name=measures[i], label=labels[i], n_valid=len(valid[measures[i]]),
                                   constant=bool(constant[measures[i]])) for i in range(m)],
                   axes_fraction=pos, xlim=list(ax.get_xlim()), ylim=list(ax.get_ylim()),
                   cells=drawn, pair_count=len(pair_rows), tested_pairs=n_tested,
                   n_source=len(rows), n_excluded=sum(1 for e in audit if e["action"] != "keep"),
                   counts=dict(Counter(e["action"] for e in audit)),
                   holm_family_size=n_tested, flagged_pairs=flag_count,
                   n_range=[min(nvals) if nvals else None, max(nvals) if nvals else None])
    save_json(out / "mapping.json", mapping)
    save_figure(fig, out, cfg["dpi"])
    plt.close(fig)
    nmin, nmax = mapping["n_range"]
    cap = (f"{cfg['title']}. Pairwise-complete Pearson correlations among {m} variables "
           f"({'lower triangle; symmetric; upper triangle omitted' if cfg['layout'] == 'lower' else 'full symmetric matrix'}). "
           "Colour scale is fixed from -1 to +1; signed coefficients are printed in every shown cell. "
           f"Pairwise n ranges from {nmin} to {nmax} across {len(pair_rows)} pairs. "
           f"{flag_count} pairs carry a dot flag (|r - Spearman rho| > 0.15 or n < 10); "
           "Spearman rho, 95% Fisher z CI and Holm-adjusted p-values are in correlations.csv. "
           f"Variables that are constant or have n < {min_n} show n/a. Source: {cfg['source']}. "
           f"{len(rows)} records; {mapping['n_excluded']} excluded (see rows.json). "
           + (f"{sum(1 for e in audit if 'duplicate_row_review' in e['flags'])} exact duplicate rows retained "
              "under review policy. " if any('duplicate_row_review' in e['flags'] for e in audit) else "")
           + (f"{sum(1 for e in audit if 'duplicate_equal_first' in e['reasons'])} exact duplicate rows dropped "
              "(first copy kept). " if any('duplicate_equal_first' in e['reasons'] for e in audit) else "")
           + "Descriptive only; correlation does not imply causation.")
    acct = value_accounting(audit)
    cap += (f"Value accounting: {acct['n_zero_values']} measured zero(s) are valid correlation "
            f"inputs; {acct['n_missing_values']} empty/missing cell(s) are omitted pairwise "
            f"(cells with n<10 or a constant pair show n/a); {acct['n_invalid_values']} other "
            "invalid cell(s).")
    cap_text = cap + "\n"
    (out / "caption.txt").write_text(cap_text, encoding="utf8")
    (out / "caption.md").write_text(cap_text, encoding="utf8")
    save_json(out / "figure.json", cfg)
    acc = accessibility_report([("r = -1", "#B2182B", "-"), ("r = 0", "#F7F7F7", "0"),
                                ("r = +1", "#2166AC", "+")], mode="heatmap",
                               direct_labels=True, signed_annotations=True,
                               fixed_zero_center=True,
                               extra_notes=["Signed numeric labels are printed in every cell; "
                                            "colour is redundant in greyscale."])
    save_json(out / "accessibility.json", acc)
    summary = dict(kind="heatmap", chart="heatmap", status="complete", n_source=len(rows), **acct,
                   n_kept_any=len(rows) - mapping["n_excluded"],
                   n_excluded=mapping["n_excluded"], variables=m,
                   pairs=len(pair_rows), tested_pairs=n_tested,
                   flagged_pairs=flag_count, n_range=[nmin, nmax], dpi=cfg["dpi"],
                   missing_zero_tracking=missing_zero_tracking(acct),
                   files=["figure.pdf", "figure.svg", "figure.png", "gray.png", "caption.txt", "caption.md",
                          "correlations.csv", "rows.json", "mapping.json", "fields.json",
                          "accessibility.json"])
    finalize(out, source, cfg, ["heatmap.py", "verify_heatmap.py"], summary)
    print("rendered", len(pair_rows), "pairs;", n_tested, "tested;", flag_count, "flagged")


if __name__ == "__main__":
    main()