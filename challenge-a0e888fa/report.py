"""Deterministic, human-readable quality report and downstream table export.

    python3 report.py QC_DIR [REPORT_DIR]

Reads only the sealed outputs of clean.py (quality.json, all.csv, clean.csv,
audit.jsonl, rules.json, run.json) and writes, in a separate directory:
  quality_report.md     field/metric problem list, duplicate groups, conversions,
                        affected IDs and limitations, with numbers taken from quality.json
  quality_summary.json  the same numbers in machine-readable form + consistency checks
  cleaned_wide.csv      original rows retained; non-kept cells empty; target units
  cleaned_long.csv      tidy key + metric + value + unit table (kept cells only)
  row_decisions.csv     one line per source record explaining its final fate

No imputation, no new rounding, no timestamp: rerunning on the same QC folder is
byte-identical, so the report can be hashed and checked. report.py never edits
QC_DIR.
"""
import csv, hashlib, io, json, re, sys
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clean  # noqa: E402


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def table(p):
    with Path(p).open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def dump(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf8")


def write_csv(p, header, rows):
    with Path(p).open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rate_part(d):
    if d["rate"] is None:
        return f"{d['count']}/{d['denominator']}（未定义）"
    return f"{d['count']}/{d['denominator']}（{d['rate'] * 100:.2f}%）"


def ids_ranges(ids):
    ids = sorted(set(int(x) for x in ids))
    if not ids:
        return "无"
    out, start, prev = [], ids[0], ids[0]
    for x in ids[1:]:
        if x == prev + 1:
            prev = x
            continue
        out.append(str(start) if start == prev else f"{start}-{prev}")
        start = prev = x
    out.append(str(start) if start == prev else f"{start}-{prev}")
    return ", ".join(out)


def format_counts(counter):
    if not counter:
        return "—"
    return ", ".join(f"{k}={v}" for k, v in sorted(counter.items()))


def build_report(qc):
    qc = Path(qc)
    q = load(qc / "quality.json")
    rules = load(qc / "rules.json")
    run = load(qc / "run.json") if (qc / "run.json").exists() else {}
    log = [json.loads(ln) for ln in (qc / "audit.jsonl").read_text(encoding="utf8").splitlines() if ln.strip()]
    allrows = table(qc / "all.csv")
    cleanrows = table(qc / "clean.csv")
    changes = table(qc / "changes.csv")
    require = clean.require
    require(len(log) == len(allrows) == len(changes), "audit/all/changes length mismatch")
    require(len(cleanrows) == sum(1 for r in allrows if r["qc_action"] == "keep"), "clean.csv is not the kept subset")
    total = q["total"]
    require(sum(1 for r in allrows if r["qc_action"] == "keep") == total["actions"].get("keep", 0), "keep count mismatch")
    require(sum(1 for r in allrows if r["qc_action"] == "review") == total["actions"].get("review", 0), "review count mismatch")
    require(sum(1 for r in allrows if r["qc_action"] == "duplicate") == total["actions"].get("duplicate", 0), "duplicate count mismatch")

    fields = list(rules["wide"]) if "wide" in rules else [rules["long"]["value"]]
    keycols = list(rules["key"])
    header = list(q["columns"].keys())

    # ---- per-record cell maps ----
    cells = defaultdict(dict)          # record 1..N -> field -> all.csv row
    audit_by_record = defaultdict(list)
    for i, row in enumerate(allrows):
        t = log[i]
        rec = int(t["record"])
        cells[rec][t["field"]] = row
        audit_by_record[rec].append(t)
    require(sorted(cells) == list(range(1, q["records"] + 1)), "record coverage")

    # ---- decide unit targets for wide shared unit columns ----
    unit_targets = defaultdict(set)
    fixed_units = {}
    if "wide" in rules:
        for f, s in rules["wide"].items():
            m = rules["metrics"].get(s["metric"], {})
            if "unit" in s:
                unit_targets[s["unit"]].add(m.get("target", ""))
            else:
                fixed_units[f] = s.get("fixed_unit", "")
    for col, ts in unit_targets.items():
        require(len(ts) == 1, f"shared unit column {col!r} maps to multiple targets: {sorted(ts)}")

    # ---- cleaned wide CSV (one row per original record, full row count) ----
    wide_header = []
    if "wide" in rules:
        for h in header:
            if h in keycols or h in rules["wide"] or h in rules.get("compare", []) or h in rules.get("ignore", []):
                wide_header.append(h)
            elif h in unit_targets:
                wide_header.append(h)
        # any target unit whose original column disappeared is not invented
    else:
        wide_header = keycols + [m for m in rules["metrics"] if m in {t["metric"] for t in log}]
    wide_rows = []
    clean_long_rows = []
    for rec in range(1, q["records"] + 1):
        ts = audit_by_record[rec]
        if "wide" in rules:
            first = ts[0]
            raw = first["raw"]
            keys = {k: next((r[k] for r in allrows if int(r["qc_id"]) == ts[0]["id"]), raw.get(k, "")) for k in keycols}
            out = []
            for h in wide_header:
                if h in keycols:
                    out.append(keys.get(h, raw.get(h, "")))
                elif h in rules["wide"]:
                    row = cells[rec].get(h)
                    out.append(row["qc_value"] if row and row["qc_action"] == "keep" else "")
                elif h in unit_targets:
                    target = next(iter(unit_targets[h]))
                    has_kept = any(cells[rec].get(f) and cells[rec][f]["qc_action"] == "keep"
                                   for f, s in rules["wide"].items() if s.get("unit") == h)
                    out.append(target if has_kept else "")
                else:
                    out.append(raw.get(h, ""))
            wide_rows.append(out)
        else:
            lm = rules["long"]["metric"]
            metric_order = [m for m in rules["metrics"]]
            row = []
            for k in keycols:
                # key value is canonical in every audit entry; take normalized raw key if no cell
                ks = ts[0]["key"]
                idx = keycols.index(k)
                row.append(ks[idx] if idx < len(ks) else "")
            for m in metric_order:
                hit = next((cells[rec].get(f) for f in fields if f in cells[rec] and cells[rec][f]["qc_metric"] == m), None)
                row.append(hit["qc_value"] if hit and hit["qc_action"] == "keep" else "")
            wide_rows.append(row)
        for t, row in zip(ts, [cells[rec].get(h) for h in sorted(fields)]):
            if row and row["qc_action"] == "keep":
                clean_long_rows.append(list(t["key"]) + [row["qc_metric"], row["qc_value"], row["qc_unit"]])
    if "wide" in rules:
        # clean_long in field order per record (fields may be a subset of header)
        clean_long_rows = []
        for rec in range(1, q["records"] + 1):
            for f in fields:
                row = cells[rec].get(f)
                if row and row["qc_action"] == "keep":
                    t = log[int(row["qc_id"]) - 1]
                    clean_long_rows.append(list(t["key"]) + [row["qc_metric"], row["qc_value"], row["qc_unit"]])

    # ---- row decisions ----
    row_dec_header = ["record", "key", "n_cells", "kept", "duplicate", "review", "decision",
                      "states", "flags", "kept_fields", "review_fields", "duplicate_fields"]
    row_dec_rows = []
    row_dec_counts = Counter()
    for rec in range(1, q["records"] + 1):
        ts = audit_by_record[rec]
        acts = Counter(t["action"] for t in ts)
        states = Counter(t["state"] for t in ts)
        flags = Counter(f for t in ts for f in t["flags"])
        kept_fields = [t["field"] if t["field"] not in keycols else t["metric"] for t in ts if t["action"] == "keep"]
        # field labels: for long tables use metric names, for wide use field names
        if "long" in rules:
            kept_fields = [t["metric"] for t in ts if t["action"] == "keep"]
            review_fields = [t["metric"] for t in ts if t["action"] == "review"]
            dup_fields = [t["metric"] for t in ts if t["action"] == "duplicate"]
        else:
            review_fields = [t["field"] for t in ts if t["action"] == "review"]
            dup_fields = [t["field"] for t in ts if t["action"] == "duplicate"]
        if len(ts) and acts.get("keep", 0) == len(ts):
            decision = "clean"
        elif acts.get("keep", 0) == 0:
            decision = "excluded"
        else:
            decision = "partial"
        row_dec_counts[decision] += 1
        row_dec_rows.append([rec, "|".join(ts[0]["key"]), len(ts), acts.get("keep", 0),
                             acts.get("duplicate", 0), acts.get("review", 0), decision,
                             format_counts(states), format_counts(flags),
                             ";".join(kept_fields), ";".join(review_fields), ";".join(dup_fields)])

    # ---- affected IDs by field/metric ----
    affected = OrderedDict()
    for t in log:
        if t["action"] != "keep":
            affected.setdefault((t["field"], t["metric"]), []).append(t["id"])

    # ---- consistency checks ----
    checks = []
    def check(name, cond):
        checks.append({"check": name, "ok": bool(cond)})
        require(cond, "report consistency check failed: " + name)
    check("records_equal_audit_records", q["records"] == (max(cells) if cells else 0))
    check("cells_equal_audit", total["n"] == len(log))
    check("field_n_sums_to_cells", sum(v["n"] for v in q["fields"].values()) == len(log))
    check("metric_n_sums_to_cells", sum(v["n"] for v in q["metrics"].values()) == len(log))
    check("kept_equals_clean_rows", len(cleanrows) == total["downstream_n"])
    check("row_decisions_cover_records", sum(row_dec_counts.values()) == q["records"])
    check("row_decision_kept_sum", sum(int(r[3]) for r in row_dec_rows) == len(cleanrows))
    check("actions_sum_to_cells", sum(total["actions"].values()) == len(log))
    check("states_sum_to_cells", sum(total["states"].values()) == len(log))

    # ---- markdown ----
    md = []
    md.append("# 科研数据清洗质量报告")
    md.append("")
    md.append(f"- 来源规则：{rules.get('source', '')}")
    md.append(f"- 输入文件：{run.get('input_name', rules.get('source', ''))}；状态：{q.get('status')}")
    md.append(f"- 记录数：{q['records']}；逐格审计：{len(log)}；保留可用格：{total['downstream_n']}；清洗表行数：{len(cleanrows)}")
    md.append(f"- 缺失：{rate_part(total['missing'])}；删失：{rate_part(total['censored'])}；无效/未解析：{rate_part(total['invalid'])}")
    md.append(f"- 处理动作：{format_counts(Counter(total['actions']))}")
    md.append(f"- 状态分布：{format_counts(Counter(total['states']))}")
    md.append(f"- 标记分布：{format_counts(Counter(total['flags']))}")
    md.append(f"- 下游可用格 {total['downstream_n']}；保留零值 {total['zero_kept']}；数值被规范化后保留 {total['changed_value_kept']}；单位/标记改变后保留 {total['changed_unit_kept']}；换算候选 {total['scale_candidates']}（实际保留 {total['scaled_kept']}）")
    md.append(f"- 重复组：{total['duplicate_groups']} 组，涉格 {total['rows_in_groups']}")
    md.append(f"- 异常提示：{', '.join(q.get('anomalies', [])) if q.get('anomalies') else '无'}")
    md.append("")
    md.append("> 口径：缺失、删失与无效分别计数，互不合并；未做均值/回归填补，未把未检出当作 0。只有 `qc_action=keep` 的格进入 `clean.csv` 和下游宽表；其余格保留在 `all.csv`/`audit.jsonl` 中等待人工。比率分母均为该字段/指标的总格数 n，n=0 时比率未定义。")
    md.append("")
    md.append("## 1. 字段级问题清单")
    md.append("")
    md.append("| 字段 | n | keep | review | duplicate | 缺失 n/比率 | 删失 n/比率 | 无效 n/比率 | 原因/状态 |")
    md.append("|---|---|---|---|---|---|---|---|---|")
    for f, d in q["fields"].items():
        md.append(f"| {f} | {d['n']} | {d['actions'].get('keep',0)} | {d['actions'].get('review',0)} | {d['actions'].get('duplicate',0)} | {rate_part(d['missing'])} | {rate_part(d['censored'])} | {rate_part(d['invalid'])} | {format_counts(Counter(d['states']))} |")
    md.append("")
    md.append("## 2. 指标级规则与结果")
    md.append("")
    md.append("| 指标 | 目标单位 | 规则定位 | n | keep | review | duplicate | 缺失 | 删失 | 无效 | 状态 |")
    md.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for m, d in q["metrics"].items():
        mr = rules["metrics"].get(m, {})
        md.append(f"| {m} | {mr.get('target','')} | {mr.get('ref','')} | {d['n']} | {d['actions'].get('keep',0)} | {d['actions'].get('review',0)} | {d['actions'].get('duplicate',0)} | {rate_part(d['missing'])} | {rate_part(d['censored'])} | {rate_part(d['invalid'])} | {format_counts(Counter(d['states']))} |")
    md.append("")
    md.append("## 3. 逐源字段覆盖与主键规范化")
    md.append("")
    md.append("| 源列 | 空白记录数 | 主键规范化记录数 |")
    md.append("|---|---|---|")
    for c, d in q["columns"].items():
        md.append(f"| {c} | {d.get('blank',0)} | {d.get('normalized_records',0)} |")
    md.append("")
    md.append("## 4. 重复记录组")
    md.append("")
    if q.get("groups"):
        md.append("| 组 | 键（key + metric） | 成员 qc_id | 处理结果 |")
        md.append("|---|---|---|---|")
        for i, g in enumerate(q["groups"], 1):
            members = g["members"]
            acts = Counter(log[j - 1]["action"] for j in members)
            md.append(f"| {i} | {g['key']} | {', '.join(str(x) for x in members)} | {format_counts(acts)} |")
        md.append("")
        md.append("说明：重复组只按 `key` 与 `metric` 判定，不按整行相等；`duplicate` 格的原始值保留在 `all.csv`，保留格（review 或 keep）由 `duplicate` 策略决定。")
    else:
        md.append("未发现重复组。")
    md.append("")
    md.append("## 5. 转换与保留记录")
    md.append("")
    md.append(f"- 数值规范化后保留：{total['changed_value_kept']} 格；单位标记/单位转换后保留：{total['changed_unit_kept']} 格；尺缩换算保留：{total['scaled_kept']} 格。")
    md.append(f"- 保留零值：{total['zero_kept']} 格（零值只在明确为真值 0 时保留，与空白、未检出、低于检出限分开）。")
    md.append("- 每格变换步骤、原始值、候选值与规则定位见 `audit.jsonl`；前后差异见 `changes.csv`。")
    md.append("")
    md.append("## 6. 受影响记录（非 keep 格）")
    md.append("")
    md.append("| 字段 | 指标 | qc_id（逗号或区间） |")
    md.append("|---|---|---|")
    if affected:
        for (f, m), ids in affected.items():
            md.append(f"| {f} | {m} | {ids_ranges(ids)} |")
    else:
        md.append("| — | — | 无 |")
    md.append("")
    md.append("## 7. 未解决、异常与人工确认")
    md.append("")
    if q.get("anomalies"):
        for a in q["anomalies"]:
            md.append(f"- `{a}`")
    else:
        md.append("- 无自动异常提示。")
    md.append("- `review`（缺失、删失、未知单位、越界、非整数、解析失败等）格不会进入下游表；需按规则或人工确认后再处理。")
    md.append("- 未知单位不会被猜测换算；数值哨兵若未在字典中声明，会保留为 review 并在异常清单提示。")
    md.append("")
    md.append("## 8. 可复跑与复核")
    md.append("")
    md.append(f"- 规则文件 `rules.json` sha256：`{sha(qc / 'rules.json') if (qc / 'rules.json').exists() else ''}`")
    md.append(f"- 清洗代码 `clean.py` sha256：`{sha(qc / 'clean.py') if (qc / 'clean.py').exists() else ''}`")
    md.append(f"- 原始快照 `source.bin` sha256：`{run.get('sha256', {}).get('source.bin', '（未提供）')}`")
    md.append("- 复核命令依次为：`python3 verify.py <QC_DIR>`；`python3 report.py <QC_DIR> <REPORT_DIR>`；同一输入重复运行应逐字节一致。")
    md.append("- 产物：`cleaned_wide.csv`（保留原记录行数，非 keep 格留空）、`cleaned_long.csv`（tidy 长表）、`row_decisions.csv`（逐记录去向）、`quality_summary.json`（本报告数字的机器可读版本与一致性检查）。")
    md.append("")
    md.append(f"本报告中的统计数字均取自 `quality.json` 与 `audit.jsonl`；已通过 {len(checks)} 项一致性检查（见 `quality_summary.json`）。")
    md.append("")

    files = {
        "quality_report.md": "\n".join(md),
    }

    summary = OrderedDict([
        ("format_version", "5.0"),
        ("source", rules.get("source", "")),
        ("status", q.get("status")),
        ("records", q["records"]),
        ("cells", len(log)),
        ("kept_cells", len(cleanrows)),
        ("total", total),
        ("fields", q["fields"]),
        ("metrics", q["metrics"]),
        ("columns", q["columns"]),
        ("groups", q.get("groups", [])),
        ("anomalies", q.get("anomalies", [])),
        ("affected_ids", {"|".join(k): ids for k, ids in affected.items()}),
        ("row_decisions", dict(row_dec_counts)),
        ("checks", checks),
        ("outputs", ["quality_report.md", "quality_summary.json", "cleaned_wide.csv", "cleaned_long.csv", "row_decisions.csv"]),
        ("inputs", {name: sha(qc / name) for name in ("quality.json", "all.csv", "clean.csv", "audit.jsonl", "rules.json")
                    if (qc / name).exists()}),
    ])
    return {"quality_report.md": files["quality_report.md"],
            "quality_summary.json": json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            "cleaned_wide.csv": _csv_text(wide_header, wide_rows),
            "cleaned_long.csv": _csv_text(keycols + ["metric", "value", "unit"], clean_long_rows),
            "row_decisions.csv": _csv_text(row_dec_header, row_dec_rows)}


def _csv_text(header, rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def main():
    if len(sys.argv) not in (2, 3):
        raise ValueError("usage: report.py QC_DIR [REPORT_DIR]")
    qc = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) == 3 else qc.parent / (qc.name + "_report")
    if out.resolve() == qc.resolve():
        raise ValueError("REPORT_DIR must differ from QC_DIR (report.py never edits sealed QC outputs)")
    out.mkdir(parents=True, exist_ok=True)
    arts = build_report(qc)
    for name, content in arts.items():
        (out / name).write_text(content, encoding="utf8")
    print("reported", len(arts), "files to", out)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        try:
            out = Path(sys.argv[2]) if len(sys.argv) == 3 else Path.cwd() / "report_failure"
            out.mkdir(parents=True, exist_ok=True)
            (out / "failure.json").write_text(json.dumps(
                dict(status="failed", command="report", error=type(exc).__name__ + ": " + str(exc)[:500]),
                ensure_ascii=False, indent=1) + "\n", encoding="utf8")
            (out / "FAILED.txt").write_text("report failed\n", encoding="utf8")
        except OSError:
            pass
        print("FAILED", type(exc).__name__, str(exc)[:300], file=sys.stderr)
        sys.exit(3)