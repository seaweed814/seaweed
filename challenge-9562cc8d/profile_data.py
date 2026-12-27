#!/usr/bin/env python3
"""Profile a CSV/SQLite table and draft a chart choice + configs (no model calls).

Usage:
  python3 profile_data.py <data.csv|data.db> <out_dir> [--task task.md]
          [--table T | --sql "SELECT ..."] [--id COL] [--group COL]
"""
import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

from vizlib import (DEFAULT_MISSING, load_json, missing_codes, parse_cell,
                    quantile, read_table, require, save_json)

KEY_GROUP = re.compile(r"group|class|species|categor|type$|arm|treat|batch|cultivar|"
                       r"variety|grade|site|condition|cohort|组|类别|种|处理", re.I)
KEY_ID = re.compile(r"^(id|sample(?: id)?|specimen(?: id)?|record(?: id)?|no|index|code)$|_id$|编号|样本", re.I)
KEY_TARGET = re.compile(r"strength|target|response|outcome|dependent|compressive|强度|响应|目标", re.I)
KEY_TIME = re.compile(r"age|time|date|year|day|hour|week|month|duration|exposure|龄期|时间|日期", re.I)
KEY_MEASURE = re.compile(r"measure|variable|indicator|metric|trait|analyte|feature|item|指标|变量|测量|项目|成分", re.I)
DATE_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
PREFERRED = ["group", "class", "species", "category", "treatment", "batch", "cultivar"]
UNIT_SUFFIXES = [
    ("_mpa", "MPa"), ("_kpa", "kPa"), ("_gpa", "GPa"), ("_pa", "Pa"),
    ("_cm", "cm"), ("_mm", "mm"), ("_km", "km"), ("_kg", "kg"), ("_mg", "mg"),
    ("_ml", "mL"), ("_l", "L"), ("_day", "day"), ("_days", "day"),
    ("_week", "week"), ("_weeks", "week"), ("_month", "month"), ("_months", "month"),
    ("_year", "year"), ("_years", "year"), ("_hour", "hour"), ("_hours", "hour"),
    ("_min", "min"), ("_sec", "s"), ("_s", "s"), ("_pct", "%"), ("_percent", "%"),
]
UNIT_TOKEN_RE = re.compile(r"^(?:kg|g|mg|ug|µg|mm|cm|dm|km|m|mL|ml|L|Pa|kPa|MPa|GPa|°C|degC|%|"
                           r"h|hr|day|days|week|weeks|month|months|year|years|s|ms|min|a\.u\.)\b", re.I)


def guess_unit(name, task_text=""):
    """Return (unit, source) only from explicit evidence; otherwise placeholder."""
    s = str(name)
    groups = re.findall(r"[(\[]([^)\]]{1,24})[)\]]", s)
    for cand in reversed(groups):
        tok = re.split(r"[,;/]| or ", cand)[0].strip()
        mt = UNIT_TOKEN_RE.match(tok)
        if mt:
            unit = mt.group(0).strip()
            return ("mL" if unit.lower() == "ml" else unit), "column_parentheses"
        if tok and len(tok) <= 12 and re.search(r"[A-Za-z%°µ]", tok) and not re.search(
                r"component|mixture|ratio|code|value|measure", tok, re.I):
            return tok, "column_parentheses"
    low = s.lower()
    for suf, unit in UNIT_SUFFIXES:
        if low.endswith(suf):
            return unit, "column_suffix"
    if task_text:
        pat = re.escape(s) + r"[^\n]{0,32}?[\(（\[]([^\)）\]]{1,24})[\)）\]]"
        m = re.search(pat, task_text, re.I)
        if m:
            tok = re.split(r"[,;/]| or ", m.group(1))[0].strip()
            mt = UNIT_TOKEN_RE.match(tok)
            if mt:
                return mt.group(0).strip(), "task_text"
            if tok and len(tok) <= 12:
                return tok, "task_text"
    return "REPLACE_ME_UNIT", "missing"


def pretty(name):
    s = re.sub(r"[_\-]+", " ", str(name)).strip()
    return s[:1].upper() + s[1:] if s else str(name)


def _norm_key(name):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(name).lower())).strip()


def detect_family(header):
    """Recognise the three public UCI datasets only when >=2 signature columns agree."""
    keys = [_norm_key(h) for h in header]
    if any(k.startswith("sepal length") for k in keys) and any(
            k.startswith("petal width") for k in keys) and len(header) in (5, 6, 7):
        return "iris"
    if any(k == "alcohol" for k in keys) and any(k == "malic acid" for k in keys):
        return "wine"
    if any("cement" in k for k in keys) and any("water" in k for k in keys) \
            and len(header) in (9, 10):
        return "concrete"
    return None


IRIS_LABELS = {
    "sepal length": ("Sepal length", "cm"),
    "sepal width": ("Sepal width", "cm"),
    "petal length": ("Petal length", "cm"),
    "petal width": ("Petal width", "cm"),
    "species": ("Species", "categorical"),
}
WINE_LABELS = {
    "class": ("Cultivar class", "categorical"),
    "alcohol": ("Alcohol", "unitless"),
    "malic acid": ("Malic acid", "unitless"),
    "ash": ("Ash", "unitless"),
    "alcalinity of ash": ("Alcalinity of ash", "unitless"),
    "magnesium": ("Magnesium", "unitless"),
    "total phenols": ("Total phenols", "unitless"),
    "flavanoids": ("Flavanoids", "unitless"),
    "nonflavanoid phenols": ("Nonflavanoid phenols", "unitless"),
    "proanthocyanins": ("Proanthocyanins", "unitless"),
    "color intensity": ("Color intensity", "unitless"),
    "hue": ("Hue", "unitless"),
    "od280 od315": ("OD280/OD315", "unitless"),
    "proline": ("Proline", "unitless"),
}
CONCRETE_LABELS = [
    ("concrete compressive strength", "Compressive strength", "MPa"),
    ("compressive strength", "Compressive strength", "MPa"),
    ("cement", "Cement", "kg/m^3"),
    ("blast furnace slag", "Blast furnace slag", "kg/m^3"),
    ("blastfurnace slag", "Blast furnace slag", "kg/m^3"),
    ("fly ash", "Fly ash", "kg/m^3"),
    ("flyash", "Fly ash", "kg/m^3"),
    ("superplasticizer", "Superplasticizer", "kg/m^3"),
    ("coarse aggregate", "Coarse aggregate", "kg/m^3"),
    ("fine aggregate", "Fine aggregate", "kg/m^3"),
    ("water", "Water", "kg/m^3"),
    ("age", "Curing age", "day"),
    ("strength", "Compressive strength", "MPa"),
]


def label_unit_for(name, family, task_text=""):
    """Return (clean label, unit, source). Canonical names are used only when
    a recognised UCI family was detected; otherwise only explicit evidence."""
    key = _norm_key(name)
    unit, usrc = guess_unit(name, task_text)
    if family == "iris":
        for pref, (lab, u) in IRIS_LABELS.items():
            if key.startswith(pref):
                return lab, u, "canonical_uci_iris"
    elif family == "wine":
        if key in WINE_LABELS:
            lab, u = WINE_LABELS[key]
            if u != "REPLACE_ME_UNIT" or unit == "REPLACE_ME_UNIT":
                return lab, u, "canonical_uci_wine"
            return lab, unit, usrc
    elif family == "concrete":
        for pref, lab, u in CONCRETE_LABELS:
            if key.startswith(pref):
                return lab, u, "canonical_uci_concrete"
    lab = pretty(name)
    if usrc == "column_parentheses" and unit != "REPLACE_ME_UNIT":
        lab = re.sub(r"\s*[\(\[]\s*" + re.escape(unit) + r"\s*[\)\]]\s*$", "", lab).strip()
        if not lab:
            lab = pretty(name)
    return lab, unit, usrc


def profile_column(name, raw_values, codes):
    n = len(raw_values)
    missing = 0
    nums = []
    invalid = 0
    nonmissing = []
    for v in raw_values:
        st, x = parse_cell(v, codes)
        if st == "missing":
            missing += 1
        elif st == "ok":
            nums.append(x)
            nonmissing.append(str(v).strip())
        else:
            invalid += 1
            nonmissing.append(str(v).strip())
    numeric_rate = len(nums) / len(nonmissing) if nonmissing else 0.0
    counts = Counter(nonmissing)
    unique = len(counts)
    numeric = numeric_rate >= 0.9 and len(nums) >= 3
    dated = sum(1 for v in nonmissing if DATE_RE.match(v))
    date_rate = dated / len(nonmissing) if nonmissing else 0.0
    kind = ("numeric" if numeric else
            ("datetime" if date_rate >= 0.9 else
             ("constant" if unique <= 1 else
              ("categorical" if unique <= 12 and unique <= max(2, n // 2) else "text"))))
    out = dict(name=name, kind=kind, n_total=n, n_missing=missing, n_invalid=invalid,
               n_numeric=len(nums), numeric_rate=round(numeric_rate, 4),
               date_rate=round(date_rate, 4), n_unique=unique,
               top_values=counts.most_common(5))
    if kind == "datetime" and nonmissing:
        out.update(date_min=min(nonmissing), date_max=max(nonmissing))
    if numeric:
        q1, med, q3 = quantile(nums, [.25, .5, .75])
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        mean = sum(nums) / len(nums)
        sd = math.sqrt(sum((x - mean) ** 2 for x in nums) / (len(nums) - 1)) if len(nums) > 1 else 0.0
        out.update(min=min(nums), q1=q1, median=med, q3=q3, max=max(nums),
                   mean=round(mean, 6), sd=round(sd, 6),
                   n_outlier_iqr=sum(1 for x in nums if x < lo or x > hi),
                   n_zero=sum(1 for x in nums if x == 0),
                   n_negative=sum(1 for x in nums if x < 0))
    out["examples"] = [v for v, _ in counts.most_common(5)]
    return out


def pearson(x, y):
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(sxx * syy)


def ordered_groups(rows, group):
    seen = []
    for r in rows:
        v = str(r[group]).strip()
        if v and v not in seen and v not in ("NA", "nan", "None"):
            seen.append(v)
    try:
        if all(re.fullmatch(r"[-+]?\d+(?:\.\d+)?", v) for v in seen):
            seen = sorted(seen, key=float)
    except Exception:
        pass
    return seen


def build_profile(source, cfg):
    rows, meta = read_table(source, cfg)
    codes = missing_codes({"missing": DEFAULT_MISSING})
    header = meta["header"]
    cols = {h: [r[h] for r in rows] for h in header}
    profiles = [profile_column(h, cols[h], codes) for h in header]
    full = [tuple(str(r[h]).strip() for h in header) for r in rows]
    dup = len(full) - len(set(full))
    return rows, meta, profiles, dup


def choose_candidates(meta, profiles, rows, dup, task_text, forced_id, forced_group):
    by = {p["name"]: p for p in profiles}
    nums = [p["name"] for p in profiles if p["kind"] == "numeric"]
    group_candidates = []
    for p in profiles:
        name = p["name"]
        if p["kind"] == "numeric" and p["n_unique"] > 6:
            continue
        if p["kind"] in ("text", "constant") or not (2 <= p["n_unique"] <= 12):
            continue
        score = 0.0
        if KEY_GROUP.search(name):
            score += 1.0
        if name.lower() in PREFERRED:
            score += 0.5
        if p["n_unique"] <= 6:
            score += 0.1
        group_candidates.append((score, p["n_unique"], name))
    group_candidates.sort(key=lambda t: (-t[0], -t[1], t[2]))
    if forced_group and forced_group in by:
        group = forced_group
    elif group_candidates and group_candidates[0][0] >= 0.5:
        group = group_candidates[0][2]
    else:
        group = None
    groups = ordered_groups(rows, group) if group else []
    id_col = forced_id if forced_id in by else None
    if not id_col:
        for p in profiles:
            name = p["name"]
            if p["kind"] in ("text", "numeric") and (
                    KEY_ID.search(name) or (p["n_unique"] == p["n_total"] and p["n_total"] > 100)):
                id_col = name
                break
    target_col = None
    for p in profiles:
        if p["kind"] == "numeric" and KEY_TARGET.search(p["name"]) and p["name"] != group:
            target_col = p["name"]
            break
    if not target_col:
        for p in profiles:
            if p["kind"] == "numeric" and re.search(r"^(y|value|measurement|result|score)$", p["name"], re.I):
                target_col = p["name"]
                break
    time_cols = [p["name"] for p in profiles
                 if p["kind"] in ("numeric", "datetime") and KEY_TIME.search(p["name"])]
    date_cols = [p["name"] for p in profiles if p["kind"] == "datetime"]
    units = {}
    measures = [x for x in nums if x not in {id_col, group}]
    measure_no_target = [x for x in measures if x != target_col] or measures
    # Long format: exactly one numeric value column plus an explicit measure/variable column.
    measure_cols = [p for p in profiles
                    if p["kind"] in ("categorical", "text") and KEY_MEASURE.search(p["name"])
                    and 2 <= p["n_unique"] <= 60]
    value_cols = [p for p in profiles if p["kind"] == "numeric" and (
        re.search(r"value|measurement|result|reading|数值|实测|读数|值", p["name"], re.I) or len(nums) == 1)]
    long_format = None
    if measure_cols and value_cols and len(nums) == 1 and (group or id_col):
        mc = measure_cols[0]["name"]
        vc = value_cols[0]["name"]
        parts = ["group=" + str(group or id_col), "measure=" + mc, "value=" + vc]
        if id_col and id_col != group:
            parts.append("id=" + id_col)
        long_format = dict(group=group, measure=mc, value=vc, id=id_col,
                           n_measures=measure_cols[0]["n_unique"],
                           prep_command="python3 -B prep.py <source> work/prepared.csv --long " +
                                        ",".join(parts) + " [--long-keep <extra-cols>] [--date <date-col>]")
    t = task_text.lower()
    family = detect_family(meta.get("header", []))
    kw_corr = any(k in t for k in ["correl", "heatmap", "相关", "热图", "关系矩阵", "association",
                                   "co-occurrence", "共线性", "相关系数", "pairwise"])
    kw_compare = any(k in t for k in ["compare", "comparison", "difference", "distribution", "species",
                                      "cultivar", "group", "box", "boxplot", "whisker", "jitter",
                                      "across", "by class", "by species", "by cultivar",
                                      "比较", "差异", "分布", "组间", "品种", "箱线", "各组", "各物种"])
    kw_scatter = any(k in t for k in ["scatter", "regress", "trend", "against", "versus", " vs", "散点",
                                      "回归", "趋势", "强度", "strength", "log10", "log scale",
                                      "logarithm", "curing", "predict", "vary", "varies", "随"])
    kw_trend = any(k in t for k in ["regress", "trend", "fit", "回归", "趋势", "拟合", "ols"])
    kw_box = any(k in t for k in ["box", "boxplot", "box plot", "whisker", "箱线", "箱体"])
    kw_log = "log" in t or "对数" in t
    kw_bar = any(k in t for k in ["bar chart", "bar plot", "bar graph", "column chart",
                                   "grouped bar", "mean bar", "柱状图", "柱形图", "条形图", "柱图"])
    kw_mean = any(k in t for k in ["mean", "average", "平均", "均值"])
    if any(k in t for k in ["standard deviation", "sample sd", " sd ", "sd error", "标准差"]):
        bar_error = "sd"
    elif any(k in t for k in ["standard error", "sem", "标准误"]):
        bar_error = "sem"
    elif any(k in t for k in ["confidence interval", "95% ci", "置信区间"]):
        bar_error = "ci95"
    else:
        bar_error = "none"
    bar_group, bar_categories = None, []
    if kw_bar and kw_mean and target_col:
        if group and 2 <= len(groups) <= 30:
            bar_group, bar_categories = group, list(groups)
        else:
            for tc in time_cols:
                vals = ordered_groups(rows, tc)
                if 2 <= len(vals) <= 30:
                    bar_group, bar_categories = tc, vals
                    break
    # Dedup policy only from explicit wording; default review keeps all rows.
    if re.search(r"(remove|drop|deduplic|exclude|delete|去重|剔除|删除)[^.\n]{0,50}"
                 r"(duplicate|duplicated|重复)", t) or \
       re.search(r"(duplicate|duplicated|重复)[^.\n]{0,50}(remove|drop|deduplic|exclude|delete|去重|剔除|删除)", t):
        dedup_default = "equal_first"
    else:
        dedup_default = "review"
    # Log-scale request: only set when a log keyword and an axis/column context agree.
    xlog = bool(kw_log and re.search(
        r"log(?:10)?[^.\n]{0,60}(?:x[- ]?axis|age|time|predictor|curing|cement|water|log10)|"
        r"(?:x[- ]?axis|age|time|predictor|curing)[^.\n]{0,60}log(?:10)?", t))
    ylog = bool(kw_log and re.search(
        r"log(?:10)?[^.\n]{0,60}(?:y[- ]?axis|response|strength|target)|"
        r"(?:y[- ]?axis|response|strength|target)[^.\n]{0,60}log(?:10)?", t))
    # Signed pairwise Pearson with the target (pairwise complete), also useful for drafts.
    target_corr = []
    if target_col:
        for x in measure_no_target:
            xs, ys = [], []
            for r in rows:
                _, xv = parse_cell(r[x], missing_codes({}))
                _, yv = parse_cell(r[target_col], missing_codes({}))
                if xv is not None and yv is not None:
                    xs.append(xv)
                    ys.append(yv)
            r = pearson(xs, ys)
            target_corr.append((abs(r) if r is not None else -1.0, x, r))
        target_corr.sort(key=lambda z: (-z[0], z[1]))
    candidates = []
    if bar_group and bar_categories:
        candidates.append(dict(
            chart="bars", score=1.4,
            why=["task.md asks for a mean bar chart grouped by %s (%d categories)" % (bar_group, len(bar_categories)),
                 "zero-baseline bar heights encode means; %s error bars and n labels are explicit" % bar_error,
                 "raw observations are overlaid with fixed-position offsets and all valid records kept"],
            avoid=["pie chart: parts do not sum to a meaningful whole across groups",
                   "truncated y-axis: bar length must start at zero to avoid exaggerating differences"],
            config_file="bars_config.json", group=bar_group, categories=bar_categories,
            error=bar_error, show_points=True, show_n=True))
    if group and measure_no_target and len(groups) >= 2:
        use_m = measure_no_target[:16]
        score = 0.55 + (0.30 if kw_compare else 0) + (0.10 if 2 <= len(groups) <= 6 else 0) \
                + (0.08 if kw_box else 0)
        if len(measure_no_target) > 16:
            score -= 0.1
        candidates.append(dict(
            chart="panels", score=round(score, 3),
            why=["grouped continuous measures (%d) across %d groups" % (len(use_m), len(groups)),
                 "points + " + ("Tukey boxes" if kw_box else "median/IQR") +
                 " avoid mean-bar overstatement and expose sample sizes"],
            avoid=["pie chart: orderless categories have no part-to-whole denominator",
                   "mean-only bar chart: hides spread and n"],
            config_file="panels_config.json", measures=use_m, group=group,
            show_box=bool(kw_box), log_measures=[m for m in use_m if kw_log and (
                re.search(r"log(?:10)?[^.\n]{0,50}" + re.escape(m), t) or
                re.search(re.escape(m) + r"[^.\n]{0,50}log(?:10)?", t))]))
    if len(measures) >= 3:
        score = 0.40 + (0.15 if len(measures) >= 4 else 0) + (0.10 if len(measures) >= 8 else 0) \
                + (0.45 if kw_corr else 0) + (0.15 if group is None else 0)
        candidates.append(dict(
            chart="heatmap", score=round(score, 3),
            why=["%d numeric variables support a fixed-scale correlation matrix" % len(measures),
                 "signed annotation + fixed [-1,1] scale prevents colour misevaluation"],
            avoid=["dual y-axis line chart: creates false visual correlation",
                   "autoscaled colour range: exaggerates weak correlations"],
            config_file="heatmap_config.json", measures=measures))
    if target_col and measure_no_target:
        ranked = []
        for absr, x, r in target_corr:
            score = 0.40 + 0.15 + (0.10 if x in time_cols else 0) + (0.35 if kw_scatter else 0) \
                    + (0.12 * max(absr, 0.0))
            ranked.append((score, x))
        # If the task does not mention a trend/relationship, prefer an ordered time-like
        # predictor when present; otherwise the strongest target correlate wins.
        ranked.sort(key=lambda z: (-z[0], z[1]))
        x = ranked[0][1]
        candidates.append(dict(
            chart="scatter", score=round(ranked[0][0], 3),
            why=["continuous predictor %s and response %s" % (x, target_col),
                 "position on common scales shows direction without dual axes"],
            avoid=["connecting points in row order: implies a time sequence not present",
                   "truncating the value axis without stating non-zero origin"],
            config_file="scatter_config.json", x=x, y=target_col,
            x_alternatives=[z[1] for z in ranked[1:4]],
            trend="ols" if kw_trend else "none",
            xscale="log" if (xlog and (x in time_cols or re.search(
                r"log(?:10)?[^.\n]{0,60}(?:x[- ]?axis|age|time|predictor|curing|" + re.escape(x) + ")", t)
                or re.search(re.escape(x) + r"[^.\n]{0,40}log", t))) else "linear",
            yscale="log" if (ylog and re.search(
                r"log(?:10)?[^.\n]{0,60}(?:y[- ]?axis|response|strength|target|" + re.escape(target_col) + ")", t))
                else "linear"))
    for c in candidates:
        if kw_corr and c["chart"] == "heatmap":
            c["why"].append("task.md mentions correlation/relationship")
        if kw_compare and c["chart"] == "panels":
            c["why"].append("task.md asks for comparison/distribution")
        if kw_scatter and c["chart"] == "scatter":
            c["why"].append("task.md asks for a continuous relationship or trend")
    order = {"bars": -1, "panels": 0, "scatter": 1, "heatmap": 2}
    candidates.sort(key=lambda c: (-c["score"], order.get(c["chart"], 9)))
    if long_format:
        for c in candidates:
            c.setdefault("warnings", []).append(
                "long-format input detected: pivot to wide with prep.py before rendering; "
                "browse " + str(measure_cols[0]["n_unique"]) + " measures after pivot")
    if date_cols:
        for c in candidates:
            c.setdefault("warnings", []).append(
                "datetime column(s) " + str(date_cols) + ": use prep.py --date to derive numeric "
                "<col>_days while retaining the original date text")
    if any(p["kind"] == "text" and p["numeric_rate"] > 0.1 and p["numeric_rate"] < 0.9
           for p in profiles):
        for c in candidates:
            c.setdefault("warnings", []).append(
                "mixed numeric/text column(s) detected; inspect invalid values before treating "
                "them as continuous")
    if not candidates:
        candidates.append(dict(
            chart="unsupported", score=0.0,
            why=["no grouped comparison, multi-variable matrix, or target/predictor pair was detected"],
            avoid=["pie chart without a part-to-whole question"],
            config_file=None, warnings=["write a task-specific adapter; do not force a template"]))
    units = {p["name"]: dict(zip(("label", "unit", "unit_source"),
                                   label_unit_for(p["name"], family, task_text)))
             for p in profiles}
    return dict(group=group, groups=groups, id=id_col, target=target_col,
                time_like=time_cols, date_cols=date_cols, long_format=long_format,
                family=family, units=units, measures=measures, dedup_default=dedup_default,
                corr_with_target=[dict(variable=x, pearson_r=(round(r, 3) if r is not None else None))
                                  for _, x, r in target_corr],
                candidates=candidates, kw=dict(corr=kw_corr, compare=kw_compare,
                                               scatter=kw_scatter, trend=kw_trend,
                                               box=kw_box, log=kw_log, bar=kw_bar,
                                               mean=kw_mean, bar_error=bar_error,
                                               bar_group=bar_group))


def make_drafts(out, meta, profiles, plan, rows, source_desc="DESCRIBE source snapshot and dictionary"):
    group = plan["group"]
    groups = plan["groups"]
    if group:
        seen = ordered_groups(rows, group)
        if 2 <= len(seen) <= 12:
            groups = seen
    dedup = plan.get("dedup_default", "review")
    header_cols = (meta.get("header") if meta.get("columns_source") in
                   ("uci_iris_shape", "uci_wine_shape", "uci_concrete_shape",
                    "uci_concrete_id_shape", "generic_headerless") else None)
    table_opt = meta.get("table") if meta.get("sql_kind") == "sqlite" else None
    for c in plan["candidates"]:
        if c["chart"] == "bars":
            xu_obj = plan.get("units", {}).get(c["group"], {})
            yu_obj = plan.get("units", {}).get(plan.get("target"), {})
            xu = xu_obj.get("unit", "REPLACE_ME_UNIT")
            yu = yu_obj.get("unit", "REPLACE_ME_UNIT")
            xlab = xu_obj.get("label", pretty(c["group"]))
            ylab = yu_obj.get("label", pretty(plan.get("target")))
            cfg = dict(status="draft",
                       source=source_desc,
                       title="Mean " + ylab + " by " + xlab,
                       kind="bars", id=plan["id"], x=c["group"], y=plan.get("target"),
                       categories=c.get("categories", []), xlabel=xlab, xunit=xu,
                       ylabel=ylab, yunit=yu, error=c.get("error", "none"),
                       show_points=True, show_n=True,
                       missing=DEFAULT_MISSING, dedup=dedup,
                       width_mm=183, height_mm=115, dpi=450, font="DejaVu Sans")
            if header_cols:
                cfg["columns"] = header_cols
            if table_opt:
                cfg["table"] = table_opt
            save_json(out / "bars_config.json", cfg)
            c["config_file"] = "bars_config.json"
            ph = [k for k, v in (("xunit", xu), ("yunit", yu)) if "REPLACE_ME" in str(v)]
            warns = list(c.get("warnings", []))
            warns += (["units remain placeholders for " + ", ".join(ph) +
                       "; replace every REPLACE_ME_UNIT before rendering"] if ph else
                      ["axis units were inferred from explicit column/task text; confirm them against the data dictionary"])
            warns += ["confirm every category listed in task.md/dictionary appears and category order follows the source dictionary",
                      "if task.md names SD/SEM/CI, keep error unchanged; n=1 categories get no error bar and are flagged in caption"]
            if len(c.get("categories", [])) > 12:
                warns.append("more than 12 categories: a bar summary is appropriate only when the task explicitly asks for means by group; otherwise box/jitter panels would exceed their 2-12 group limit")
            c["warnings"] = warns
            continue
        if c["chart"] == "panels":
            use = c.get("measures", [])
            log_measures = set(c.get("log_measures", []))
            measures = []
            for m in use:
                u = plan.get("units", {}).get(m, {})
                measures.append(dict(name=m, label=u.get("label", pretty(m)),
                                     unit=u.get("unit", "REPLACE_ME_UNIT"),
                                     scale=("log" if m in log_measures else "linear")))
            cfg = dict(status="draft",
                       source=source_desc,
                       title="Distribution of measurements by " + str(group),
                       kind="panels", id=plan["id"], group=group, groups=groups,
                       measures=measures, missing=DEFAULT_MISSING, dedup=dedup,
                       show_box=bool(c.get("show_box", False)),
                       width_mm=183, dpi=450, font="DejaVu Sans")
            if header_cols:
                cfg["columns"] = header_cols
            if table_opt:
                cfg["table"] = table_opt
            save_json(out / "panels_config.json", cfg)
            c["config_file"] = "panels_config.json"
            ph = [m["name"] for m in measures if "REPLACE_ME" in str(m["unit"])]
            warns = list(c.get("warnings", []))
            if ph:
                warns.append("units remain placeholders for " + ", ".join(ph) +
                             "; replace every REPLACE_ME_UNIT before rendering")
            elif plan.get("family") == "wine":
                warns.append("UCI Wine declares no per-column physical units; 'unitless' is used "
                             "honestly. If task.md/字典 gives a unit, replace it in the config.")
            else:
                warns.append("units were inferred from canonical source/column/task text; confirm against the data dictionary")
            warns.append("review group order against the data dictionary")
            c["warnings"] = warns
            total_m = len(plan["measures"])
            if total_m > 16:
                c["warnings"].append(f"draft includes {len(use)} of {total_m} measures; "
                                     "split the figure or use the heatmap for the full matrix")
        elif c["chart"] == "heatmap":
            cfg = dict(status="draft",
                       source=source_desc,
                       title="Pairwise correlations among " + str(len(c.get("measures", []))) + " variables",
                       kind="heatmap", id=plan["id"], measures=c.get("measures", []),
                       labels={m: plan.get("units", {}).get(m, {}).get("label", pretty(m))
                               for m in c.get("measures", [])},
                       missing=DEFAULT_MISSING, layout="lower", method="pearson",
                       secondary="spearman", annotate=True, dedup=dedup,
                       width_mm=183, height_mm=170, dpi=450, font="DejaVu Sans")
            if header_cols:
                cfg["columns"] = header_cols
            if table_opt:
                cfg["table"] = table_opt
            save_json(out / "heatmap_config.json", cfg)
            c["config_file"] = "heatmap_config.json"
            c["warnings"] = list(c.get("warnings", [])) + ["correlation is descriptive; do not claim causation",
                             "units do not enter r; state them in caption/labels if required"]
        elif c["chart"] == "scatter":
            xu_obj = plan.get("units", {}).get(c["x"], {})
            yu_obj = plan.get("units", {}).get(c["y"], {})
            xu = xu_obj.get("unit", "REPLACE_ME_UNIT")
            yu = yu_obj.get("unit", "REPLACE_ME_UNIT")
            xlab = xu_obj.get("label", pretty(c["x"]))
            ylab = yu_obj.get("label", pretty(c["y"]))
            cfg = dict(status="draft",
                       source=source_desc,
                       title=ylab + " versus " + xlab,
                       kind="scatter", id=plan["id"], group=group, groups=groups if group else ["All observations"],
                       x=c["x"], xlabel=xlab, xunit=xu, y=c["y"], ylabel=ylab, yunit=yu,
                       xscale=c.get("xscale", "linear"), yscale=c.get("yscale", "linear"),
                       trend=c.get("trend", "none"),
                       missing=DEFAULT_MISSING, dedup=dedup,
                       width_mm=89, height_mm=82, dpi=450, font="DejaVu Sans")
            if header_cols:
                cfg["columns"] = header_cols
            if table_opt:
                cfg["table"] = table_opt
            save_json(out / "scatter_config.json", cfg)
            c["config_file"] = "scatter_config.json"
            ph = [k for k, v in (("xunit", xu), ("yunit", yu)) if "REPLACE_ME" in str(v)]
            c["warnings"] = list(c.get("warnings", [])) + (["units remain placeholders for " + ", ".join(ph) +
                              "; replace every REPLACE_ME_UNIT before rendering"] if ph else
                             ["axis units were inferred from explicit column/task text; confirm them against the data dictionary"]) + [
                             "enable trend only if task.md asks for association/trend; it is not causal evidence"]
    return plan, groups


def md_report(plan, meta, profiles, dup, out):
    lines = ["# 图表选择建议（草稿，须对照 task.md 与数据字典复核）", ""]
    lines.append(f"- 输入：{meta['sql_kind']}，{profiles[0]['n_total']} 行 × {len(profiles)} 列；整行完全重复 {dup} 行。")
    if meta.get("sqlite_auto_table"):
        tc = meta.get("table_candidates", [])
        lines.append(f"- SQLite 自动选表：`{meta['sqlite_auto_table']}`（候选："
                     + "、".join(f"`{x['name']}` {x['n_rows']}行/{x['n_cols']}列" for x in tc[:4])
                     + "；跳过说明表）")
    if meta.get("headerless_autodetected"):
        lines.append(f"- 检测到无表头数据（{meta.get('columns_source')}），已按公开 UCI 形态推断列名；"
                     "请对照 task.md/数据字典复核。")
    if meta.get("header_repaired"):
        lines.append("- " + meta.get("repair_note", "已修复未加引号的长表头"))
    if meta.get("n_blank_rows_skipped") or meta.get("n_trailing_blank_cols_removed"):
        lines.append(f"- 清理：跳过空行/注释 {meta.get('n_blank_rows_skipped', 0)} 行，"
                     f"去除行尾空列 {meta.get('n_trailing_blank_cols_removed', 0)} 列。")
    if meta.get("warning"):
        lines.append("- 警告：" + meta["warning"])
    lines.append(f"- 候选分组列：`{plan['group']}`；候选记录键：`{plan['id']}`；目标列：`{plan['target']}`；"
                 f"时间/有序列：{plan['time_like'] or '无'}；日期列：{plan.get('date_cols') or '无'}。")
    inferred = {k: v["unit"] for k, v in plan.get("units", {}).items()
                if v.get("unit_source") != "missing" and v.get("unit") != "REPLACE_ME_UNIT"}
    if inferred:
        lines.append("- 从列名/题面推断的单位（须核对数据字典）：" +
                     "，".join(f"`{k}`={v}" for k, v in inferred.items()))
    if plan.get("long_format"):
        lf = plan["long_format"]
        lines.append(f"- 检测到长表：measure=`{lf['measure']}`，value=`{lf['value']}`，group=`{lf['group']}`，"
                     f"id=`{lf['id']}`，共 {lf['n_measures']} 个指标；先用 `prep.py` 转宽：`{lf['prep_command']}`")
    if plan.get("corr_with_target"):
        lines.append("- 与目标列 |Pearson r| 最大的数值列：" +
                     "，".join(f"`{d['variable']}` ({d['pearson_r']})" for d in plan["corr_with_target"][:5]))
    lines += ["", "## 推荐顺序", ""]
    for i, c in enumerate(plan["candidates"], 1):
        lines.append(f"### {i}. {c['chart']}（score {c['score']}）")
        for w in c.get("why", []):
            lines.append(f"- 理由：{w}")
        for a in c.get("avoid", []):
            lines.append(f"- 不推荐：{a}")
        if c.get("config_file"):
            lines.append(f"- 配置草稿：`{c['config_file']}`")
        if c.get("x_alternatives"):
            lines.append(f"- 备选 x：{', '.join(c['x_alternatives'])}")
        for w in c.get("warnings", []):
            lines.append(f"- 待确认：{w}")
        lines.append("")
    lines += ["## 列画像", "", "| 列 | 类型 | 非缺失数值 | 缺失 | 非法 | 唯一值 | 范围/备注 |",
              "|---|---|---|---|---|---|---|"]
    for p in profiles:
        if p["kind"] == "numeric":
            note = f"{p['min']:.4g} – {p['max']:.4g}; 中位数 {p['median']:.4g}; IQR 外 {p['n_outlier_iqr']}"
        else:
            note = ", ".join(str(x) for x, _ in p["top_values"][:3])
        lines.append(f"| {p['name']} | {p['kind']} | {p['n_numeric']} | {p['n_missing']} | {p['n_invalid']} | {p['n_unique']} | {note} |")
    lines += ["", "> 本文件只推荐图型并生成配置草稿；必须按 task.md 的明确要求、单位、颜色/灰度与导出约束复核后再运行绘图脚本。", ""]
    (out / "recommend.md").write_text("\n".join(lines), encoding="utf8")




DATA_SUFFIXES = {".csv", ".tsv", ".tab", ".data", ".txt", ".db", ".sqlite", ".sqlite3"}
META_STEMS = {"case", "task", "readme", "dictionary", "data_dictionary", "dictionary",
              "codebook", "rules", "qc_rules", "field_rules", "output_contract",
              "manifest", "schema", "workorder", "env", "requirements", "resources"}


def _is_sqlite_file(path):
    try:
        with Path(path).open("rb") as fh:
            return fh.read(16).startswith(b"SQLite format 3")
    except OSError:
        return False


def _resolve_hint_path(raw, root):
    raw = str(raw).strip()
    if not raw:
        return None
    p = Path(raw)
    cands = []
    if p.is_absolute():
        cands.append(p)
    else:
        cands.append(root / raw)
        cands.append(root.parent / raw)
    for c in cands:
        if c.is_file():
            return c
    base = p.name
    for c in sorted(Path(root).rglob(base)):
        if c.is_file():
            return c
    return None


def _case_hint_entries(case):
    """Extract candidate (path_string, attrs, score) hints from common case.json shapes."""
    out = []
    def add(path, attrs=None, score=0.0):
        if isinstance(path, (str, Path)) and str(path).strip():
            out.append((str(path), dict(attrs or {}), score))
    # direct scalar keys
    for k in ("data_file", "data_path", "input_file", "source_file", "dataset_file", "file"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            add(v, {"role": "data"}, 100)
    # mapping filename -> attributes (data / tables / inputs / files)
    for k in ("data", "datasets", "inputs", "tables", "files", "materials", "resources"):
        v = case.get(k)
        if isinstance(v, dict):
            for kk, vv in v.items():
                if isinstance(vv, dict):
                    attrs = dict(vv)
                    role = str(attrs.get("role", "")).lower()
                    path = attrs.get("path") or attrs.get("file") or attrs.get("name") or kk
                    if role in ("meta", "metadata", "dictionary", "instructions", "task"):
                        add(path, attrs, 1)
                    else:
                        add(path, attrs, 100 if role in ("", "data", "primary", "main", "table") else 50)
                elif isinstance(vv, str) and any(ch in str(kk) for ch in "./") or (
                        isinstance(kk, str) and Path(kk).suffix.lower() in DATA_SUFFIXES):
                    add(kk, {"role": "data"}, 80)
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    add(item, {"role": "data"}, 80)
                elif isinstance(item, dict):
                    attrs = dict(item)
                    path = (attrs.get("path") or attrs.get("file") or attrs.get("name")
                            or attrs.get("data_file"))
                    role = str(attrs.get("role", "")).lower()
                    if role in ("meta", "metadata", "dictionary", "instructions", "task"):
                        add(path, attrs, 1)
                    else:
                        add(path, attrs, 100 if role in ("", "data", "primary", "main", "table") else 50)
        elif isinstance(v, str) and v.strip():
            add(v, {"role": "data"}, 80)
    return out


def _scan_data_candidates(root):
    cands = []
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file():
            continue
        rel_parts = [x.lower() for x in p.relative_to(root).parts]
        if any(x in (".git", "__pycache__") for x in rel_parts):
            continue
        stem = p.stem.lower()
        if stem in META_STEMS:
            continue
        low = p.name.lower()
        is_sql = _is_sqlite_file(p)
        suffix = p.suffix.lower()
        if suffix not in DATA_SUFFIXES and not is_sql:
            continue
        if suffix in (".txt", ".md") and not is_sql:
            # plain .txt accepted only if it looks delimited; read first 2 lines
            try:
                lines = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                if len(lines) < 2 or ("," not in lines[0] and "\t" not in lines[0] and ";" not in lines[0]):
                    continue
            except OSError:
                continue
        if any(tok in low for tok in ("notes", "readme", "dictionary", "codebook", "schema")):
            continue
        score = 10.0
        if is_sql:
            score += 8.0
        if suffix in (".csv", ".tsv", ".tab", ".data"):
            score += 4.0
        if any(tok in stem for tok in ("iris", "wine", "concrete")):
            score += 3.0
        cands.append(dict(path=p, attrs={"role": "data"}, score=score, sqlite=is_sql))
    return cands


def discover_case_input(src_dir, case_path, task_text, explicit_table=None, explicit_group=None,
                        explicit_id=None, explicit_columns=None, explicit_source=None):
    """Resolve the case data file + table/hints from a directory and case.json.

    Explicit CLI values always win; declared case.json paths/tables win over
    directory scanning; otherwise data-like files are ranked and task.md
    filename mentions break ties.  Never reads network or writes inputs.
    """
    root = Path(src_dir)
    case = {}
    cp = Path(case_path) if case_path else root / "case.json"
    if cp.is_file():
        try:
            case = json.loads(cp.read_text(encoding="utf-8-sig"))
        except Exception:
            case = {}
    task_low = (task_text or "").lower()
    hints = []
    for raw, attrs, score in _case_hint_entries(case):
        p = _resolve_hint_path(raw, root)
        if p is not None and p.is_file():
            attrs = dict(attrs)
            attrs.setdefault("_raw", raw)
            if p.name.lower() in task_low:
                score += 20
            hints.append(dict(path=p, attrs=attrs, score=score))
    chosen = None
    reason = ""
    if explicit_source:
        p = _resolve_hint_path(explicit_source, root)
        if p is None and Path(explicit_source).is_file():
            p = Path(explicit_source)
        if p is not None:
            matched = next((h for h in hints if h["path"].resolve() == p.resolve()), None)
            chosen = dict(path=p, attrs=(dict(matched["attrs"]) if matched else {}), score=999)
            reason = "explicit source"
    if chosen is None and hints:
        hints.sort(key=lambda h: (-h["score"], 0 if _is_sqlite_file(h["path"]) else 1, str(h["path"])))
        chosen = hints[0]
        reason = "case.json declaration"
    scanned = []
    if chosen is None:
        scanned = _scan_data_candidates(root)
        for c in scanned:
            if c["path"].name.lower() in task_low:
                c["score"] += 100
        scanned.sort(key=lambda c: (-c["score"], str(c["path"])))
        if scanned:
            chosen = scanned[0]
            reason = "directory scan"
    if chosen is None:
        return None, {}, "no data file found", case, []
    attrs = chosen.get("attrs") or {}
    p = Path(chosen["path"])
    is_sql = _is_sqlite_file(p)
    cfg = {}
    table = explicit_table or attrs.get("table") or attrs.get("table_name") or attrs.get("db_table")
    if not table and is_sql:
        for k in ("table_name", "table", "db_table"):
            if isinstance(case.get(k), str) and case.get(k).strip():
                table = case.get(k)
                break
    if table:
        cfg["table"] = str(table)
    columns = explicit_columns or attrs.get("columns")
    if columns is None:
        for k in ("columns", "column_names"):
            if isinstance(case.get(k), list):
                columns = case[k]
                break
    if columns:
        cfg["columns"] = [str(x) for x in columns]
    group = explicit_group or attrs.get("group") or attrs.get("group_by") or attrs.get("group_key")
    if not group:
        for k in ("group_key", "group_by", "group_column"):
            if isinstance(case.get(k), str) and case.get(k).strip():
                group = case.get(k)
                break
    ident = explicit_id or attrs.get("id") or attrs.get("id_key")
    if not ident:
        for k in ("id_key", "id_column", "sample_id_key"):
            if isinstance(case.get(k), str) and case.get(k).strip():
                ident = case.get(k)
                break
    info = dict(source=str(p), selection_reason=reason,
                case_id=case.get("case_id") or case.get("caseId") or case.get("id"),
                case_keys=sorted(case.keys()) if isinstance(case, dict) else [],
                declared_candidates=[dict(path=str(h["path"]), raw=h["attrs"].get("_raw"),
                                          table=h["attrs"].get("table") or h["attrs"].get("table_name"),
                                          score=h["score"]) for h in hints],
                scanned_candidates=[dict(path=str(c["path"]), score=c["score"]) for c in scanned[:8]],
                table=table, columns=columns, group_hint=group, id_hint=ident)
    return p, dict(cfg=cfg, group=group, id=ident), info, case, (scanned or hints)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", help="data file OR /input directory (auto-discovers case.json/task.md/data)")
    ap.add_argument("out")
    ap.add_argument("--task", default=None)
    ap.add_argument("--case", default=None, help="case.json path (optional with a directory source)")
    ap.add_argument("--table", default=None)
    ap.add_argument("--sql", default=None)
    ap.add_argument("--encoding", default=None)
    ap.add_argument("--delimiter", default=None)
    ap.add_argument("--columns", default=None,
                    help="comma-separated column names for a headerless file (overrides auto names)")
    ap.add_argument("--id", dest="id_col", default=None)
    ap.add_argument("--group", dest="group_col", default=None)
    ap.add_argument("--source-file", default=None, help="explicit data file when source is a directory")
    args = ap.parse_args()
    src_arg = Path(args.source)
    task_text = ""
    case = {}
    discovery = None
    cfg = {}
    if args.task:
        tp = Path(args.task)
        task_text = tp.read_text(encoding="utf-8", errors="replace") if tp.is_file() else str(args.task)
    if src_arg.is_dir():
        root = src_arg.resolve()
        if not task_text:
            for cand in (root / "task.md", root / "TASK.md"):
                if cand.is_file():
                    task_text = cand.read_text(encoding="utf-8", errors="replace")
                    break
        columns_cli = [c.strip() for c in args.columns.split(",") if c.strip()] if args.columns else None
        p, hint_cfg, discovery, case, _ = discover_case_input(
            root, args.case, task_text, explicit_table=args.table, explicit_group=args.group_col,
            explicit_id=args.id_col, explicit_columns=columns_cli, explicit_source=args.source_file)
        require(p is not None, "no data file found under " + str(root) +
                "; pass --source-file <file> or use the file path directly")
        source_path = p
        cfg.update(hint_cfg.get("cfg", {}))
        if hint_cfg.get("group") and not args.group_col:
            args.group_col = str(hint_cfg["group"])
        if hint_cfg.get("id") and not args.id_col:
            args.id_col = str(hint_cfg["id"])
    else:
        source_path = src_arg.resolve()
        # If a sibling case.json/task.md exists, use them as hints only when CLI did not override.
        if args.case:
            case_path = Path(args.case)
        else:
            case_path = source_path.parent / "case.json"
        if case_path.is_file():
            try:
                case = json.loads(case_path.read_text(encoding="utf-8-sig"))
            except Exception:
                case = {}
        if not task_text:
            for cand in (source_path.parent / "task.md", source_path.parent / "TASK.md"):
                if cand.is_file():
                    task_text = cand.read_text(encoding="utf-8", errors="replace")
                    break
        if case:
            _, hint_cfg, discovery, _, _ = discover_case_input(
                source_path.parent, case_path, task_text,
                explicit_table=args.table, explicit_group=args.group_col,
                explicit_id=args.id_col,
                explicit_columns=[c.strip() for c in args.columns.split(",") if c.strip()]
                if args.columns else None, explicit_source=source_path.name)
            cfg.update(hint_cfg.get("cfg", {}))
            # A file source passed explicitly still wins over a different case.json data path;
            # declared columns for this file remain useful hints for headerless inputs.
            if hint_cfg.get("group") and not args.group_col:
                args.group_col = str(hint_cfg["group"])
            if hint_cfg.get("id") and not args.id_col:
                args.id_col = str(hint_cfg["id"])
    if args.table:
        cfg["table"] = args.table
    if args.sql:
        cfg["sql"] = args.sql
    if args.columns:
        cfg["columns"] = [c.strip() for c in args.columns.split(",") if c.strip()]
    if args.encoding:
        cfg["encoding"] = args.encoding
    if args.delimiter:
        cfg["delimiter"] = args.delimiter
    if discovery is not None:
        discovery["used_table"] = cfg.get("table")
        discovery["used_columns"] = cfg.get("columns")
        discovery["task_md_detected"] = bool(task_text)
    out = Path(args.out).resolve()
    require(not out.exists() or not any(out.iterdir()), "output directory must be new/empty")
    out.mkdir(parents=True, exist_ok=True)
    rows, meta, profiles, dup = build_profile(source_path, cfg)
    plan = choose_candidates(meta, profiles, rows, dup, task_text, args.id_col, args.group_col)
    src_sha = __import__("hashlib").sha256(source_path.read_bytes()).hexdigest()[:12]
    source_desc = source_path.name + " (sha256 " + src_sha + ")"
    if meta.get("sql_kind") == "sqlite" and meta.get("table"):
        source_desc = source_path.name + " table " + str(meta["table"]) + " (SQLite; sha256 " + src_sha + ")"
    if meta.get("columns_source") in ("uci_iris_shape", "uci_wine_shape", "uci_concrete_shape",
                                      "uci_concrete_id_shape", "repaired_unquoted_header"):
        source_desc += "; columns: " + str(meta.get("columns_source"))
    elif meta.get("columns_auto_catalog"):
        source_desc += "; columns: " + str(meta.get("columns_auto_catalog"))
    plan, groups = make_drafts(out, meta, profiles, plan, rows, source_desc=source_desc)
    save_json(out / "profile.json", dict(
        source=source_path.name, source_path=str(source_path),
        source_sha256=__import__("hashlib").sha256(source_path.read_bytes()).hexdigest(),
        meta=meta, n_rows=profiles[0]["n_total"], duplicate_rows=dup,
        family=plan.get("family"), columns=profiles,
        case_id=(discovery or {}).get("case_id"), discovery=discovery,
        task_text_chars=len(task_text)))
    save_json(out / "recommend.json", plan)
    md_report(plan, meta, profiles, dup, out)
    if discovery is not None:
        lines = ["", "## 输入发现（自动，来自 case.json/目录扫描）", ""]
        lines.append(f"- 选中数据：`{discovery.get('source')}`（{discovery.get('selection_reason')}）")
        if discovery.get("case_id"):
            lines.append(f"- case_id：`{discovery['case_id']}`")
        if discovery.get("table"):
            lines.append(f"- 数据表：`{discovery['table']}`")
        if discovery.get("group_hint") or discovery.get("id_hint"):
            lines.append(f"- case hints：group=`{discovery.get('group_hint')}` id=`{discovery.get('id_hint')}`")
        if discovery.get("scanned_candidates"):
            lines.append("- 备选文件：" + "；".join(
                f"`{Path(c['path']).name}` ({c['score']})" for c in discovery["scanned_candidates"][:6]))
        with (out / "recommend.md").open("a", encoding="utf8") as fh:
            fh.write("\n".join(lines) + "\n")
    print("profile:", len(profiles), "columns,", profiles[0]["n_total"], "rows;",
          "duplicates:", dup, "; recommended:", plan["candidates"][0]["chart"])
    if discovery is not None:
        print("source:", discovery.get("source"), "|", discovery.get("selection_reason"),
              "| table:", discovery.get("used_table"))


if __name__ == "__main__":
    main()
