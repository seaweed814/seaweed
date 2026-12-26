#!/usr/bin/env python3
"""Profile a CSV/SQLite table and draft a chart choice + configs (no model calls).

Usage:
  python3 profile_data.py <data.csv|data.db> <out_dir> [--task task.md]
          [--table T | --sql "SELECT ..."] [--id COL] [--group COL]
"""
import argparse
import math
import re
import sys
from collections import Counter
from pathlib import Path

from vizlib import (DEFAULT_MISSING, load_json, missing_codes, parse_cell,
                    quantile, read_table, require, save_json)

KEY_GROUP = re.compile(r"group|class|species|categor|type$|arm|treat|batch|cultivar|"
                       r"variety|grade|site|condition|cohort|组|类别|种|处理", re.I)
KEY_ID = re.compile(r"^(id|sample|specimen|record|no|index|code)$|_id$|编号|样本", re.I)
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
    groups = []
    if group:
        seen = []
        for r in rows:
            v = str(r[group]).strip()
            if v and v not in seen:
                seen.append(v)
        groups = seen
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
    units = {p["name"]: dict(zip(("unit", "unit_source"), guess_unit(p["name"], task_text)))
             for p in profiles if p["kind"] == "numeric"}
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
    kw_corr = any(k in t for k in ["correl", "heatmap", "相关", "热图", "关系矩阵", "association", "co-occurrence"])
    kw_compare = any(k in t for k in ["compare", "comparison", "difference", "distribution", "species",
                                      "cultivar", "group", "比较", "差异", "分布", "组间", "品种"])
    kw_scatter = any(k in t for k in ["scatter", "regress", "trend", "against", "versus", " vs", "散点",
                                      "回归", "趋势", "强度", "strength"])
    kw_trend = any(k in t for k in ["regress", "trend", "fit", "回归", "趋势", "拟合"])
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
    if group and measure_no_target and len(groups) >= 2:
        use_m = measure_no_target[:16]
        score = 0.55 + (0.30 if kw_compare else 0) + (0.10 if 2 <= len(groups) <= 6 else 0)
        if len(measure_no_target) > 16:
            score -= 0.1
        candidates.append(dict(
            chart="panels", score=round(score, 3),
            why=["grouped continuous measures (%d) across %d groups" % (len(use_m), len(groups)),
                 "points + median/IQR avoid mean-bar overstatement and expose sample sizes"],
            avoid=["pie chart: orderless categories have no part-to-whole denominator",
                   "mean-only bar chart: hides spread and n"],
            config_file="panels_config.json", measures=use_m, group=group))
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
            trend="ols" if kw_trend else "none"))
    for c in candidates:
        if kw_corr and c["chart"] == "heatmap":
            c["why"].append("task.md mentions correlation/relationship")
        if kw_compare and c["chart"] == "panels":
            c["why"].append("task.md asks for comparison/distribution")
        if kw_scatter and c["chart"] == "scatter":
            c["why"].append("task.md asks for a continuous relationship or trend")
    order = {"panels": 0, "scatter": 1, "heatmap": 2}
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
    return dict(group=group, groups=groups, id=id_col, target=target_col,
                time_like=time_cols, date_cols=date_cols, long_format=long_format,
                units=units, measures=measures,
                corr_with_target=[dict(variable=x, pearson_r=(round(r, 3) if r is not None else None))
                                  for _, x, r in target_corr],
                candidates=candidates, kw=dict(corr=kw_corr, compare=kw_compare,
                                               scatter=kw_scatter, trend=kw_trend))


def make_drafts(out, meta, profiles, plan, rows):
    group = plan["group"]
    groups = plan["groups"]
    if group:
        seen = []
        for r in rows:
            v = str(r[group]).strip()
            if v and v not in seen and v not in ("NA", "nan", "None"):
                seen.append(v)
        if 2 <= len(seen) <= 12:
            groups = seen
    for c in plan["candidates"]:
        if c["chart"] == "panels":
            use = c.get("measures", [])
            measures = [dict(name=m, label=pretty(m),
                             unit=plan.get("units", {}).get(m, {}).get("unit", "REPLACE_ME_UNIT"))
                        for m in use]
            cfg = dict(status="draft — confirm units, groups, title and bounds from task.md",
                       source="DESCRIBE source snapshot and dictionary",
                       title="Distribution of measurements by " + str(group),
                       kind="panels", id=plan["id"], group=group, groups=groups,
                       measures=measures, missing=DEFAULT_MISSING, dedup="review",
                       width_mm=183, dpi=450, font="DejaVu Sans")
            save_json(out / "panels_config.json", cfg)
            c["config_file"] = "panels_config.json"
            ph = [m["name"] for m in measures if "REPLACE_ME" in str(m["unit"])]
            c["warnings"] = list(c.get("warnings", [])) + (["units remain placeholders for " + ", ".join(ph) +
                              "; replace every REPLACE_ME_UNIT before rendering"] if ph else
                             ["units were inferred from explicit column/task text; confirm them against the data dictionary"]) + [
                             "review group order against the data dictionary"]
            total_m = len(plan["measures"])
            if total_m > 16:
                c["warnings"].append(f"draft includes {len(use)} of {total_m} measures; "
                                     "split the figure or use the heatmap for the full matrix")
        elif c["chart"] == "heatmap":
            cfg = dict(status="draft — confirm variable labels/units from task.md",
                       source="DESCRIBE source snapshot and dictionary",
                       title="Pairwise correlations among " + str(len(c.get("measures", []))) + " variables",
                       kind="heatmap", id=plan["id"], measures=c.get("measures", []),
                       labels={m: pretty(m) for m in c.get("measures", [])},
                       missing=DEFAULT_MISSING, layout="lower", method="pearson",
                       secondary="spearman", annotate=True, dedup="review",
                       width_mm=183, height_mm=170, dpi=450, font="DejaVu Sans")
            save_json(out / "heatmap_config.json", cfg)
            c["config_file"] = "heatmap_config.json"
            c["warnings"] = list(c.get("warnings", [])) + ["correlation is descriptive; do not claim causation",
                             "units do not enter r; state them in caption/labels if required"]
        elif c["chart"] == "scatter":
            xu = plan.get("units", {}).get(c["x"], {}).get("unit", "REPLACE_ME_UNIT")
            yu = plan.get("units", {}).get(c["y"], {}).get("unit", "REPLACE_ME_UNIT")
            cfg = dict(status="draft — confirm units, axis scales and whether a trend is requested",
                       source="DESCRIBE source snapshot and dictionary",
                       title=pretty(c["y"]) + " versus " + pretty(c["x"]),
                       kind="scatter", id=plan["id"], group=group, groups=groups if group else ["All observations"],
                       x=c["x"], xlabel=pretty(c["x"]), xunit=xu,
                       y=c["y"], ylabel=pretty(c["y"]), yunit=yu,
                       xscale="linear", yscale="linear", trend=c.get("trend", "none"),
                       missing=DEFAULT_MISSING, dedup="review",
                       width_mm=89, height_mm=82, dpi=450, font="DejaVu Sans")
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
    lines.append(f"- 候选分组列：`{plan['group']}`；候选记录键：`{plan['id']}`；目标列：`{plan['target']}`；"
                 f"时间/有序列：{plan['time_like'] or '无'}；日期列：{plan.get('date_cols') or '无'}。")
    inferred = {k: v["unit"] for k, v in plan.get("units", {}).items() if v.get("unit_source") != "missing"}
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("out")
    ap.add_argument("--task", default=None)
    ap.add_argument("--table", default=None)
    ap.add_argument("--sql", default=None)
    ap.add_argument("--encoding", default="utf-8-sig")
    ap.add_argument("--delimiter", default=",")
    ap.add_argument("--id", dest="id_col", default=None)
    ap.add_argument("--group", dest="group_col", default=None)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    require(not out.exists() or not any(out.iterdir()), "output directory must be new/empty")
    out.mkdir(parents=True, exist_ok=True)
    cfg = dict(encoding=args.encoding, delimiter=args.delimiter)
    if args.table:
        cfg["table"] = args.table
    if args.sql:
        cfg["sql"] = args.sql
    rows, meta, profiles, dup = build_profile(Path(args.source), cfg)
    task_text = ""
    if args.task:
        tp = Path(args.task)
        if tp.is_file():
            task_text = tp.read_text(encoding="utf-8", errors="replace")
        else:
            task_text = str(args.task)
    plan = choose_candidates(meta, profiles, rows, dup, task_text, args.id_col, args.group_col)
    plan, groups = make_drafts(out, meta, profiles, plan, rows)
    save_json(out / "profile.json", dict(source=Path(args.source).name,
                                         source_sha256=__import__("hashlib").sha256(Path(args.source).read_bytes()).hexdigest(), meta=meta,
                                         n_rows=profiles[0]["n_total"], duplicate_rows=dup,
                                         columns=profiles))
    save_json(out / "recommend.json", plan)
    md_report(plan, meta, profiles, dup, out)
    print("profile:", len(profiles), "columns,", profiles[0]["n_total"], "rows;",
          "duplicates:", dup, "; recommended:", plan["candidates"][0]["chart"])


if __name__ == "__main__":
    main()