"""Draft a rules.json for clean.py from a source table plus an optional data dictionary.

    python3 autoconf.py SOURCE [--dict DICT] [--order TEXT] --out NEW_DIRECTORY [--sample N]

Writes rules.draft.json, fields.json (per column role / source / confidence / evidence),
needs_confirm.json (every guess that a human must confirm) and autoconf.json (summary).
The draft is always checked with clean.validate against the real header; an invalid draft
is never written silently. With --sample N the first N records are replayed through
clean.py and the preview summary is stored in autoconf.json.

Nothing here invents a unit conversion factor, a bound or a token value: what cannot be
derived from the dictionary or from the data itself is reported, not guessed.
"""
import argparse, csv, hashlib, json, re, subprocess, sys, unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clean  # noqa: E402

ENCODINGS = ["utf-8-sig", "utf-8", "gb18030", "cp1252"]
DELIMS = [",", ";", "\t", "|"]
NUMRE = re.compile(r"^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$")
LIMITRE = re.compile(r"^(<=|>=|<|>|≤|≥)\s*[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$")
THOUSANDS = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
COMMA_DEC = re.compile(r"^[+-]?\d+,\d+$")
DOT_DEC = re.compile(r"^[+-]?\d+\.\d+$")
UNITISH = re.compile(r"^[^\d\s]{1,12}$")

# token -> (reason, confidence). Reasons must stay inside clean.MISSING | clean.CENSORED | {"invalid_source"}.
MISSING_MAP = {
    "": ("entry_missing", 0.9),
    "na": ("entry_missing", 0.6), "n/a": ("entry_missing", 0.6), "#n/a": ("entry_missing", 0.6),
    "nan": ("entry_missing", 0.5), "null": ("entry_missing", 0.5), "none": ("entry_missing", 0.5),
    "?": ("entry_missing", 0.5), "-": ("entry_missing", 0.4), "--": ("entry_missing", 0.4),
    "—": ("entry_missing", 0.4), "–": ("entry_missing", 0.4),
    "nm": ("not_measured", 0.8), "not measured": ("not_measured", 0.9), "notmeasured": ("not_measured", 0.8),
    "未测": ("not_measured", 0.8), "未测量": ("not_measured", 0.8), "未检测": ("not_measured", 0.6),
    "nd": ("not_detected", 0.8), "not detected": ("not_detected", 0.9), "notdetected": ("not_detected", 0.8),
    "未检出": ("not_detected", 0.9), "未检": ("not_detected", 0.7),
    "bdl": ("below_limit", 0.8), "below limit": ("below_limit", 0.9), "below detection": ("below_limit", 0.8),
    "<lod": ("below_limit", 0.9), "<loq": ("below_limit", 0.9), "lod": ("below_limit", 0.5), "loq": ("below_limit", 0.5),
    "低于检出限": ("below_limit", 0.9), "低于定量限": ("below_limit", 0.9),
    "censored": ("censored", 0.8), "删失": ("censored", 0.7),
    "invalid": ("invalid_source", 0.7), "invalid source": ("invalid_source", 0.9), "错误": ("invalid_source", 0.6),
    "unknown": ("source_missing", 0.6), "未知": ("source_missing", 0.6), "缺失": ("source_missing", 0.6),
}
NUMERIC_SENTINELS = {"-999", "-99", "999", "9999", "99999", "-9999", "999999"}
KEY_MISSING_TOKENS = {"?", "na", "n/a", "#n/a", "unknown", "未知", "-", "—", "–", "null", "none"}

NAME_KEYS = {"field", "name", "column", "col", "header", "metric", "measure", "analyte", "parameter", "字段", "列名", "变量", "variable", "字段名", "指标", "项目", "检测项目"}
ROLE_KEYS = {"role", "type", "kind", "字段类型", "角色", "类型", "用途"}
UNIT_KEYS = {"unit", "units", "sourceunit", "source_unit", "unitfrom", "unit_from", "原始单位", "源单位", "单位", "量纲"}
TARGET_KEYS = {"target", "targetunit", "target_unit", "tounit", "to_unit", "canonicalunit", "canonical_unit", "standardunit", "目标单位", "目标", "标准单位"}
FACTOR_KEYS = {"factor", "factors", "conversion", "conversions", "unitfactors", "unit_factors", "unitmap", "unit_map", "unitconversion", "unit_conversion", "multiplier", "scale", "换算", "换算系数", "系数", "倍率", "乘数", "单位换算", "单位映射"}
MISSING_KEYS = {"missing", "missingcodes", "missing_codes", "missingtokens", "missing_tokens", "missingvalues", "missing_values", "缺失", "缺失码", "缺失码表", "缺失标记", "缺失值"}
MISSING_REASON_KEYS = {"missingreason", "missing_reason", "missingsemantics", "missing_semantics", "缺失原因", "缺失语义"}
MIN_KEYS = {"min", "minimum", "minvalue", "min_value", "lower", "lowerbound", "lower_bound", "下限", "最小值", "下界", "下限值"}
MAX_KEYS = {"max", "maximum", "maxvalue", "max_value", "upper", "upperbound", "upper_bound", "上限", "最大值", "上界", "上限值"}
WARN_MIN_KEYS = {"warnmin", "warn_min", "预警下限"}
WARN_MAX_KEYS = {"warnmax", "warn_max", "预警上限"}
INT_KEYS = {"integer", "int", "isinteger", "is_integer", "整数"}
LIMIT_KEYS = {"limits", "limit", "censoring", "censored", "detectionlimit", "detection_limit", "检出限"}
DECIMAL_KEYS = {"decimal", "decimalseparator", "decimal_mark", "小数点", "小数分隔符"}
REF_KEYS = {"ref", "reference", "sourceref", "source_ref", "ruleref", "rule_ref", "desc", "description", "note", "说明", "描述", "备注", "定义", "依据", "出处", "规则来源"}

ROLE_VALUES = {
    "key": {"key", "id", "ids", "identifier", "primarykey", "primary_key", "主键", "标识", "编号", "键"},
    "metric": {"metric", "measure", "measurement", "numeric", "value", "指标", "数值", "测量", "测量值", "测定值"},
    "unit": {"unit", "units", "单位", "量纲"},
    "ignore": {"ignore", "skip", "drop", "忽略", "跳过", "备注", "说明", "note", "comment"},
}
LONG_METRIC_NAMES = {"metric", "variable", "analyte", "parameter", "指标", "项目", "测定项", "检测项目"}
LONG_VALUE_NAMES = {"value", "result", "结果", "测定值", "数值", "测量值"}
LONG_UNIT_NAMES = {"unit", "units", "单位", "量纲"}
COUNT_HINTS = {"n", "count", "counts", "数量", "例数", "个数", "件数"}
METRIC_HINTS = set(LONG_VALUE_NAMES) | {"conc", "concentration", "measurement", "measure", "value", "result", "count", "number", "amount", "level", "reading", "observation", "y", "x", "浓度", "含量", "结果", "测量值", "数值", "测定值", "检测值", "指标值", "值"}


def keynorm(s):
    return re.sub(r"[\s_\-（）()]+", "", unicodedata.normalize("NFKC", str(s)).strip()).lower()


def sniff_encoding(path):
    """BOM first (UTF-16/UTF-8), then UTF-8; GB18030 only with real CJK evidence,
    otherwise cp1252. Never let cp1252 swallow a UTF-16LE or GBK table."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            raw.decode("utf-16"); return "utf-16", raw
        except UnicodeDecodeError:
            pass
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            raw.decode("utf-8-sig"); return "utf-8-sig", raw
        except UnicodeDecodeError:
            pass
    try:
        raw.decode("utf-8")
        return "utf-8", raw
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252"):
        try:
            t = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        if enc == "gb18030":
            cjk = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff")
            if cjk == 0:
                continue
        if any(ord(ch) < 32 and ch not in "\r\n\t" for ch in t[:2000]):
            continue
        return enc, raw
    return None, raw


def sniff_delimiter(text):
    try:
        return csv.Sniffer().sniff(text[:8192], delimiters="".join(DELIMS)).delimiter
    except csv.Error:
        head = text.splitlines()[0] if text.splitlines() else ""
        counts = {d: head.count(d) for d in DELIMS}
        best = max(counts, key=counts.get)
        return best if counts[best] else ","


def read_table(path, enc, delim, limit=20000):
    with path.open("r", encoding=enc, newline="") as f:
        r = csv.reader(f, delimiter=delim)
        header = [h for h in next(r)]
        rows, ragged = [], 0
        for i, row in enumerate(r):
            if i >= limit:
                break
            if len(row) != len(header):
                ragged += 1
            rows.append(row)
    return header, rows, ragged


def numeric_info(s):
    """Return (core_decimal, is_censoring_limit) if the cell carries a number
    (optionally after a unit suffix or in 5.2 × 10^3 notation), else None."""
    t = clean.norm(s)
    if not t:
        return None
    t, _ = clean.superscript_pow(t)
    t = t.translate(clean.FULLWIDTH)
    if t[:1] in clean.DASHES:
        t = "-" + t[1:]
    sp = clean.split_embedded(t, {})
    if sp:
        t = sp[0]
    t, _ = clean.normalize_sci(t)
    t = t.replace("−", "-").replace("–", "-").replace("—", "-").strip()
    t = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", t)
    if THOUSANDS.match(t):
        t = t.replace(",", "")
    if re.fullmatch(clean.NUM, t):
        return t, False
    m = LIMITRE.match(t)
    if m:
        return t, True
    return None

def looks_numeric(s):
    return numeric_info(s) is not None

def normalized_unit(u):
    u, _ = clean.repair_mojibake(clean.norm(u))
    return clean.norm(u)


def col_stats(header, rows):
    out = {}
    for j, name in enumerate(header):
        vals = [(row[j] if j < len(row) else "") for row in rows]
        normed = [clean.norm(v) for v in vals]
        nonempty = [v for v in normed if v]
        parsed = [(v, numeric_info(v)) for v in nonempty]
        numeric = [v for v, info in parsed if info is not None]
        cores = [info[0] for v, info in parsed if info is not None and not info[1]]
        tokens = Counter(v for v, info in parsed if info is None)
        comma = sum(1 for c in cores if COMMA_DEC.match(c))
        dot = sum(1 for c in cores if DOT_DEC.match(c))
        thousands = sum(1 for c in cores if THOUSANDS.match(c))
        out[name] = dict(
            n=len(vals), nonempty=len(nonempty), distinct=len(set(nonempty)),
            unique_ratio=(len(set(nonempty)) / len(nonempty)) if nonempty else 0.0,
            numeric_ratio=(len(numeric) / len(nonempty)) if nonempty else 0.0,
            tokens=tokens, comma_decimal=comma, dot_decimal=dot, thousands=thousands,
            has_limit=any(info is not None and info[1] for v, info in parsed),
            int_like=all(re.match(r"^[+-]?\d+$", c) for c in cores) if cores else False,
            unit_like=(sum(1 for v in nonempty if UNITISH.match(v)) / len(nonempty)) if nonempty else 0.0,
            sample=nonempty[:5],
            sentinels=Counter(v for v in nonempty if v.replace("\u2212", "-").replace("\u2013", "-") in NUMERIC_SENTINELS),
        )
    return out


def parse_pairs(text):
    """'a=1;b=0.001' / 'a:1, b:0.001' / JSON object -> dict"""
    text = (text or "").strip()
    if not text:
        return {}
    if text[0] in "{[":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return {str(k): str(v) for k, v in obj.items()}
        except ValueError:
            pass
    out = {}
    for m in re.finditer(r"([^=:,;\n|]+?)\s*[=:]\s*([^,;\n|]+)", text):
        k, v = m.group(1).strip(), m.group(2).strip()
        if k:
            out[k] = v
    return out

def parse_missing_codes(text):
    text = (text or "").strip()
    if not text:
        return {}
    pairs = parse_pairs(text)
    if pairs:
        return pairs
    toks = [t.strip() for t in re.split(r"[,;|]+", text) if t.strip()]
    if len(toks) > 1:
        return {t: (clean.reason_name(t) or "") for t in toks}
    return {text: (clean.reason_name(text) or "")}

def read_dict_text(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def truthy(v):
    return keynorm(v) in {"1", "true", "yes", "y", "是", "on"}


def load_dictionary(path):
    """Return {fieldname_key: {fact: value}} from one or more JSON/CSV/Markdown
    dictionary files. Multiple rows for the same metric are merged, so a
    long-unit QC table (one row per metric x unit) keeps every factor."""
    paths = []
    if path:
        paths = list(path) if isinstance(path, (list, tuple)) else [path]
    out = {}
    for one in paths:
        if not one:
            continue
        text = read_dict_text(one)
        records = []
        stripped = text.lstrip()
        if stripped.startswith("{") or stripped.startswith("["):
            obj = json.loads(text)
            if isinstance(obj, dict):
                for key in ("fields", "metrics", "columns", "dictionary"):
                    if key in obj and isinstance(obj[key], (list, dict)):
                        obj = obj[key]; break
                if isinstance(obj, dict):
                    if all(isinstance(v, dict) for v in obj.values()):
                        records = [dict(v, **{"__name__": k}) for k, v in obj.items()]
                    else:
                        records = [obj]
                elif isinstance(obj, list):
                    records = [r for r in obj if isinstance(r, dict)]
            elif isinstance(obj, list):
                records = [r for r in obj if isinstance(r, dict)]
        else:
            lines = [ln for ln in text.splitlines() if ln.strip()]
            table = [ln for ln in lines if ln.strip().startswith("|")]
            if len(table) >= 2:
                cells = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in table]
                head = cells[0]
                body = [r for r in cells[2:] if not set("".join(r)) <= set("-: ")]
                records = [dict(zip(head, r)) for r in body if len(r) == len(head)]
            else:
                rows = list(csv.reader(lines))
                if rows and len(rows) >= 2:
                    head = rows[0]
                    records = [dict(zip(head, r)) for r in rows[1:] if len(r) == len(head)]
        for rec in records:
            facts = {}
            for k, v in rec.items():
                kn = keynorm(k)
                if kn in NAME_KEYS or k == "__name__":
                    facts["__name__"] = str(v)
                elif kn in ROLE_KEYS:
                    facts["role"] = str(v)
                elif kn in UNIT_KEYS:
                    if isinstance(v, dict):
                        facts.setdefault("factors", {}).update({str(a): str(b) for a, b in v.items()})
                    elif isinstance(v, list):
                        facts["unit_list"] = [str(x) for x in v if str(x).strip()]
                    else:
                        facts["unit"] = str(v)
                elif kn in TARGET_KEYS:
                    facts["target"] = str(v)
                elif kn in FACTOR_KEYS:
                    if isinstance(v, dict):
                        facts.setdefault("factors", {}).update({str(a): str(b) for a, b in v.items()})
                    else:
                        pairs = parse_pairs(str(v))
                        if pairs:
                            facts.setdefault("factors", {}).update(pairs)
                        elif str(v).strip() not in ("", "-", "—"):
                            facts["factor_scalar"] = str(v).strip()
                elif kn in MISSING_KEYS:
                    if isinstance(v, dict):
                        facts["missing"] = {str(a): str(b) for a, b in v.items()}
                    else:
                        facts["missing"] = parse_missing_codes(str(v))
                elif kn in MISSING_REASON_KEYS:
                    facts["missing_reason"] = str(v).strip()
                elif kn in MIN_KEYS:
                    facts["min"] = str(v)
                elif kn in MAX_KEYS:
                    facts["max"] = str(v)
                elif kn in WARN_MIN_KEYS:
                    facts["warn_min"] = str(v)
                elif kn in WARN_MAX_KEYS:
                    facts["warn_max"] = str(v)
                elif kn in INT_KEYS:
                    facts["integer"] = truthy(v)
                elif kn in LIMIT_KEYS:
                    facts["limits"] = truthy(v)
                elif kn in DECIMAL_KEYS:
                    facts["decimal"] = str(v).strip() or "."
                elif kn in REF_KEYS:
                    facts["ref"] = str(v)
            if facts.get("missing_reason") and facts.get("missing"):
                for code in list(facts["missing"]):
                    if not facts["missing"][code]:
                        facts["missing"][code] = facts["missing_reason"]
            name = facts.get("__name__")
            if not name:
                continue
            d = out.setdefault(keynorm(name), {})
            if facts.get("unit"):
                if "target" not in d and "unit" not in d:
                    d["unit"] = facts["unit"]
                elif "unit" not in d:
                    d["unit"] = facts["unit"]
            if facts.get("unit_list") and "unit" not in d:
                d["unit"] = facts["unit_list"][0]
            if facts.get("factors"):
                d.setdefault("factors", {}).update(facts["factors"])
            if facts.get("factor_scalar"):
                unit = facts.get("unit")
                if unit:
                    d.setdefault("factors", {}).update({unit: facts["factor_scalar"]})
                else:
                    d["factor_scalar"] = facts["factor_scalar"]
            if facts.get("missing"):
                d.setdefault("missing", {}).update(facts["missing"])
            for k, v in facts.items():
                if k in ("__name__", "unit", "factor_scalar", "factors", "missing", "unit_list"):
                    continue
                if k not in d or d[k] in ("", None) or k in ("integer", "limits", "decimal"):
                    d[k] = v
    return out


def role_from_text(v):
    kn = keynorm(v)
    for role, names in ROLE_VALUES.items():
        if kn in names:
            return role
    return None


ORDER_PATTERNS = {
    "key": r"(?:primary\s+key|key\s+columns?|key|主键|关键字段|标识列)",
    "metric": r"(?:metrics?|measures?|measurement\s+columns?|指标|测量项|检测项目)",
    "ignore": r"(?:ignore(?:d)?(?:\s+columns?)?|drop\s+columns?|忽略列?|忽略字段)",
}

def load_order_hints(path, header):
    hints = {k: [] for k in ORDER_PATTERNS}
    if not path:
        return hints
    try:
        text = read_dict_text(path)
    except OSError:
        return hints
    bykey = {keynorm(h): h for h in header}
    for line in text.splitlines():
        stripped = line.strip().strip("-*").strip()
        for role, pat in ORDER_PATTERNS.items():
            m = re.match(r"^" + pat + r"\s*[:：]\s*(.+)$", stripped, re.I)
            if not m:
                continue
            for tok in re.split(r"[,;，；、|]+", m.group(1)):
                tok = clean.norm(tok.strip().strip("`\"'"))
                if tok in header and tok not in hints[role]:
                    hints[role].append(tok)
                elif keynorm(tok) in bykey and bykey[keynorm(tok)] not in hints[role]:
                    hints[role].append(bykey[keynorm(tok)])
    return hints

def unit_equiv(a, b):
    a, b = normalized_unit(a), normalized_unit(b)
    if not a or not b:
        return False
    return bool(clean.unit_resolve(a, {b: "1"})[0])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--dict", dest="dictionary", action="append", default=None,
                    help="data dictionary (JSON/CSV/Markdown); repeat for dictionary + per-metric QC rules")
    ap.add_argument("--order", dest="order")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", type=int, default=200)
    a = ap.parse_args()

    src, out = Path(a.source), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    needs, blocked = [], []

    def confirm(field, issue, evidence, question):
        needs.append(dict(field=field, issue=issue, evidence=evidence, question=question))

    enc, raw = sniff_encoding(src)
    if enc is None:
        blocked.append(dict(field=None, issue="encoding", evidence="no candidate encoding decodes the file",
                            question="re-export the table as UTF-8 and rerun"))
        (out / "failure.json").write_text(json.dumps(dict(status="failed", kind="corrupt_file",
            input=str(src), blocked=blocked, hint="先确认编码再重跑；不要把它当空表"), ensure_ascii=False, indent=1) + "\n", encoding="utf8")
        (out / "FAILED.txt").write_text("autoconf blocked: undecodable source\n", encoding="utf8")
        print("failed", "corrupt_file")
        return 3

    text = raw.decode(enc)
    delim = sniff_delimiter(text)
    header, rows, ragged = read_table(src, enc, delim)
    if not header or any(not clean.norm(h) for h in header) or len(set(header)) != len(header):
        blocked.append(dict(field=None, issue="header", evidence=f"header={header!r}",
                            question="fix the header row (blank or duplicated names) before drafting rules"))
    if ragged:
        blocked.append(dict(field=None, issue="ragged_rows", evidence=f"{ragged} rows do not match the header width",
                            question="repair the ragged rows; clean.py refuses to guess column alignment"))
    if blocked:
        (out / "failure.json").write_text(json.dumps(dict(status="failed", kind="corrupt_file", input=str(src),
            blocked=blocked, hint="先修表结构再重跑；不要静默当空集"), ensure_ascii=False, indent=1) + "\n", encoding="utf8")
        (out / "FAILED.txt").write_text("autoconf blocked: " + "; ".join(b["issue"] for b in blocked) + "\n", encoding="utf8")
        print("failed", "corrupt_file", "; ".join(b["issue"] for b in blocked))
        return 3

    st = col_stats(header, rows)
    dfacts = load_dictionary(a.dictionary)
    order_hints = load_order_hints(a.order, header)
    fields, rules_metrics, key_cols, ignore_cols = {}, {}, [], []
    unit_col = None
    long_cols = {}

    # ---- long layout detection ----
    for h in header:
        kn = keynorm(h)
        if kn in LONG_METRIC_NAMES:
            long_cols["metric"] = h
        elif kn in LONG_VALUE_NAMES:
            long_cols["value"] = h
        elif kn in LONG_UNIT_NAMES:
            long_cols["unit"] = h
    layout = "long" if len(long_cols) == 3 else "wide"

    # ---- roles ----
    for h in header:
        f = dfacts.get(keynorm(h), {})
        s = st[h]
        role, source, conf, evidence = None, None, 0.0, []
        if f.get("role"):
            r = role_from_text(f["role"])
            if r:
                role, source, conf = r, "dictionary", 0.95
                evidence.append(f"dictionary role={f['role']!r}")
            else:
                confirm(h, "dictionary role not recognised", f"role={f['role']!r}", "确认该列角色（key/metric/unit/ignore）")
        if h in order_hints.get("key", []):
            role, source, conf = "key", "order", 0.9
            evidence.append("explicit cleaning workorder: key column")
        elif h in order_hints.get("ignore", []):
            role, source, conf = "ignore", "order", 0.9
            evidence.append("explicit cleaning workorder: ignore column")
        elif h in order_hints.get("metric", []):
            role, source, conf = "metric", "order", 0.9
            evidence.append("explicit cleaning workorder: metric column")
        if role is None and f and ({"target", "factors", "factor_scalar", "unit"} & set(f)) \
                and keynorm(h) not in UNIT_KEYS and keynorm(h) not in LONG_UNIT_NAMES:
            role, source, conf = "metric", "dictionary", 0.9
            evidence.append("dictionary supplies unit/QC rule for this column")
        if role is None:
            kn = keynorm(h)
            if layout == "long" and h in long_cols.values():
                role, source, conf = ("unit" if h == long_cols["unit"] else "ignore"), "layout", 0.7
                evidence.append("column name matches the long-layout vocabulary")
            elif kn in UNIT_KEYS or kn in LONG_UNIT_NAMES:
                role, source, conf = "unit", "name", 0.8
                evidence.append(f"name {h!r} reads as a unit column")
            elif re.match(r"^(id|ids|sample|subject|patient|visit|site|batch|record|编号|样本|受试者|访视|批次|记录)", kn):
                role, source, conf = "key", "name", 0.75
                evidence.append(f"name {h!r} reads as an identifier; unique_ratio={s['unique_ratio']:.2f}")
            elif (kn in METRIC_HINTS or any(k in kn for k in ("value", "result", "conc", "measure", "浓度", "含量", "结果", "测量"))) \
                    and (s["numeric_ratio"] > 0 or s["tokens"]):
                role, source, conf = "metric", "name", 0.7
                evidence.append(f"name {h!r} reads as a measurement; numeric_ratio={s['numeric_ratio']:.0%}, tokens={sum(s['tokens'].values())}")
            elif s["numeric_ratio"] >= 0.6:
                role, source, conf = "metric", "data", 0.7
                evidence.append(f"{s['numeric_ratio']:.0%} of non-empty values parse as numbers")
            elif s["unique_ratio"] >= 0.95 and s["nonempty"]:
                role, source, conf = "key", "data", 0.6
                evidence.append(f"unique_ratio={s['unique_ratio']:.2f} with non-numeric values")
            else:
                role, source, conf = "ignore", "data", 0.4
                evidence.append(f"numeric_ratio={s['numeric_ratio']:.0%}, unique_ratio={s['unique_ratio']:.2f}")
                confirm(h, "role inferred as ignore", evidence[-1], "确认该列是否应参与清洗（key/metric/ignore）")
        if role == "unit":
            if unit_col is None:
                unit_col = h
            else:
                role = "ignore"
                confirm(h, "second unit column", f"already using {unit_col!r}", "确认保留哪一个单位列")
        fields[h] = dict(field=h, role=role, source=source, confidence=round(conf, 2), evidence=evidence)
        if role == "key":
            key_cols.append(h)
        elif role == "ignore":
            ignore_cols.append(h)

    if not key_cols:
        cand = max(header, key=lambda h: st[h]["unique_ratio"])
        key_cols.append(cand)
        fields[cand].update(role="key", source="fallback", confidence=0.3,
                            evidence=[f"no key column was identified; picked the most unique column (unique_ratio={st[cand]['unique_ratio']:.2f})"])
        ignore_cols = [c for c in ignore_cols if c != cand]
        confirm(cand, "key column chosen by fallback", fields[cand]["evidence"][0], "确认主键列（可多列）")

    # ---- metrics ----
    def metric_rule(name, field, unit_values, f, s=None, label=None):
        s = s or st[field]
        label = label or field
        rule = dict(ref=(f.get("ref") or f"autoconf draft for {label} in {src.name}").strip(), target="", units={})
        units = {}
        for k, v in (f.get("factors") or {}).items():
            units[normalized_unit(k)] = str(v)
        target = normalized_unit(f.get("target") or f.get("unit") or "")
        observed = []
        for u in unit_values:
            u = normalized_unit(u)
            if u and u not in observed:
                observed.append(u)
        if not target:
            if observed:
                target = observed[0]
            elif keynorm(field) in COUNT_HINTS:
                target = "count"
            else:
                target = "1"
                confirm(field, "unit not declared", "no unit column and no dictionary unit", "给出该指标的单位与目标单位")
        rule["target"] = target
        # if dictionary spells the target with micro/Greek variant, reuse that key's factor
        hit, _ = clean.unit_resolve(target, units)
        if hit is None:
            units.setdefault(target, "1")
        elif hit != target:
            try:
                one = clean.num(units[hit]) == 1
            except Exception:
                one = False
            if one:
                target = hit
                rule["target"] = target
            else:
                confirm(field, "target unit factor conflict",
                        f"dictionary spells target {target!r} but lists equivalent key {hit!r} with factor {units[hit]!r}",
                        f"确认目标单位 {target!r} 的换算系数应为 1，并修正字典中的等价写法")
                units.setdefault(target, "1")
        rule["units"] = {k: str(v) for k, v in units.items()}
        for u in observed:
            known, _ = clean.unit_resolve(u, units)
            if known is None:
                confirm(field, "conversion factor unknown",
                        f"unit {u!r} appears in the data but no factor is documented",
                        f"给出 {u!r} → {target!r} 的换算系数；在补上之前这些行会记为 unknown_unit")
        # missing codes
        miss = {}
        for code, reason in (f.get("missing") or {}).items():
            c = clean.norm(str(code))
            raw_reason = reason if reason not in (None, "") else "entry_missing"
            nr = clean.reason_name(raw_reason)
            if nr is None:
                confirm(field, "dictionary missing reason not supported", f"{code!r}->{reason!r}",
                        "改用 blank/not_measured/not_detected/entry_missing/source_missing/below_limit/above_limit/censored/invalid_source")
                continue
            miss[c] = nr
        for token, cnt in s.get("sentinels", {}).items():
            if clean.code_lookup(miss, token)[0] is not None or clean.numeric_sentinel(token, miss)[0] is not None:
                continue
            miss[token] = "source_missing"
            confirm(field, "numeric sentinel guessed", f"{token!r} x{cnt} -> source_missing",
                    "确认该数值是否为源系统缺失哨兵（若是，请改用非数值缺失码或保留原值）")
        for token, cnt in s["tokens"].items():
            if clean.code_lookup(miss, token)[0] is not None:
                continue
            kn = token.lower()
            reason, conf = MISSING_MAP.get(kn, (None, 0))
            if reason is None and token in NUMERIC_SENTINELS:
                reason, conf = "source_missing", 0.4
            if reason is None:
                continue
            if re.fullmatch(clean.NUM, token) and clean.num(token) == 0:
                continue  # zero sentinel is forbidden by clean.validate
            miss[token] = reason
            if conf < 0.8:
                confirm(field, "missing code guessed", f"{token!r} x{cnt} -> {reason}",
                        "确认该缺失码的含义（not_measured / not_detected / entry_missing / source_missing / below_limit）")
        if miss:
            rule["missing"] = miss
        if s["has_limit"] or f.get("limits"):
            rule["limits"] = True
        if f.get("decimal") in (".", ","):
            rule["decimal"] = f["decimal"]
        elif s["comma_decimal"] and not s["dot_decimal"] and not s["thousands"]:
            rule["decimal"] = ","
        elif s["comma_decimal"] and s["dot_decimal"]:
            rule["decimal"] = "," if s["comma_decimal"] > s["dot_decimal"] else "."
            confirm(field, "decimal mark ambiguous",
                    f"comma={s['comma_decimal']} dot={s['dot_decimal']} thousands={s['thousands']}",
                    "确认小数点与千分位写法")
        if f.get("integer") is True or (s["int_like"] and not s["comma_decimal"] and not s["dot_decimal"] and not s["has_limit"]):
            rule["integer"] = True
            if f.get("integer") is not True:
                confirm(field, "integer inferred", "every value is a plain integer", "确认该指标是否必须为整数")
        for opt in ("min", "max", "warn_min", "warn_max"):
            if f.get(opt) not in (None, ""):
                rule[opt] = str(f[opt])
        return rule

    use_unit_col = set()
    if unit_col and layout == "wide":
        ju = header.index(unit_col)
        observed_units = {normalized_unit(row[ju]) for row in rows if ju < len(row)}
        for h in header:
            if fields[h]["role"] != "metric":
                continue
            f = dfacts.get(keynorm(h), {})
            declared = f.get("target") or f.get("unit")
            if keynorm(h) in COUNT_HINTS and not declared:
                continue
            if not declared or any(unit_equiv(declared, u) for u in observed_units):
                use_unit_col.add(h)
        if not use_unit_col:
            ignore_cols.append(unit_col)
            fields[unit_col].update(role="ignore", source="fallback", confidence=0.4,
                                    evidence=["no metric consumes this unit column"])
            confirm(unit_col, "unit column left unused", "no metric declares a unit that appears in this column",
                    "确认该列是否应作为某个指标的单位列")

    if layout == "long":
        mcol, vcol, ucol = long_cols["metric"], long_cols["value"], long_cols["unit"]
        names = []
        for row in rows:
            j = header.index(mcol)
            v = clean.norm(row[j]) if j < len(row) else ""
            if v and v not in names:
                names.append(v)
        jm, ju = header.index(mcol), header.index(ucol)
        for nm in names:
            sub = [row for row in rows if jm < len(row) and clean.norm(row[jm]) == nm]
            unit_values = [clean.norm(row[ju]) for row in sub if ju < len(row)]
            f = dfacts.get(keynorm(nm), {})
            rules_metrics[nm] = metric_rule(nm, nm, unit_values, f, s=col_stats(header, sub)[vcol], label=f"metric {nm}")
            fields.setdefault(nm, dict(field=nm, role="metric", source="long_layout", confidence=0.8,
                                       evidence=[f"metric name from column {mcol!r}"]))
        for c in (mcol, vcol, ucol):
            if c in ignore_cols:
                ignore_cols.remove(c)
    else:
        for h in header:
            if fields[h]["role"] != "metric":
                continue
            f = dfacts.get(keynorm(h), {})
            unit_values = []
            if h in use_unit_col:
                j = header.index(unit_col)
                unit_values = [clean.norm(row[j]) for row in rows if j < len(row)]
                if not (f.get("target") or f.get("unit")):
                    confirm(h, "shared unit column applied",
                            f"column {unit_col!r} is used as the unit of {h!r} because the dictionary declares none",
                            f"确认 {h!r} 的单位是否真的来自 {unit_col!r}")
            elif unit_col:
                confirm(h, "unit column not applied",
                        f"{h!r} does not take its unit from {unit_col!r}",
                        f"确认 {h!r} 的单位（当前 target={f.get('target') or f.get('unit') or 'count'}）")
            rules_metrics[h] = metric_rule(h, h, unit_values, f)

    # ---- key rules ----
    trim, fold, key_missing = [], [], {}
    for k in key_cols:
        s = st[k]
        j = header.index(k)
        vals = [clean.norm(row[j]) if j < len(row) else "" for row in rows]
        if any(v != (row[j] if j < len(row) else "") for v, row in zip(vals, rows)):
            trim.append(k)
        lowered = Counter(v.lower() for v in vals if v)
        if any(cnt > 1 and len({v for v in vals if v.lower() == low}) > 1 for low, cnt in lowered.items()):
            fold.append(k)
            confirm(k, "case fold applied", "the same key appears with different letter case",
                    "确认大小写差异是否属于同一实体")
        km = sorted({v for v in vals if v.lower() in KEY_MISSING_TOKENS})
        if km:
            key_missing[k] = km
            confirm(k, "key placeholder found", f"{km}", "确认这些值是否表示主键缺失")
    dup_groups = 0
    seen = Counter(tuple(clean.norm(row[header.index(k)]) if header.index(k) < len(row) else "" for k in key_cols) for row in rows)
    dup_groups = sum(1 for v in seen.values() if v > 1)
    if dup_groups:
        confirm("+".join(key_cols), "duplicate keys present", f"{dup_groups} key groups repeat",
                "确认重复策略（equal_first 只在取值完全一致时保留首行）")

    wide = {}
    if layout == "wide":
        for h in header:
            if fields[h]["role"] == "metric":
                wide[h] = dict(metric=h, **({"unit": unit_col} if h in use_unit_col else {"fixed_unit": rules_metrics[h]["target"]}))

    rules = dict(
        source=f"autoconf draft from {src.name} (sha256={hashlib.sha256(raw).hexdigest()[:16]})"
               + (f"; dictionary=" + ",".join(Path(x).name for x in a.dictionary) if a.dictionary else "; dictionary=none")
               + (f"; order={Path(a.order).name}" if a.order else ""),
        encoding=enc, delimiter=delim, key=key_cols, trim=trim or list(key_cols), fold=fold,
        aliases={}, key_missing=key_missing, compare=[], ignore=ignore_cols,
        duplicate="equal_first", metrics=rules_metrics,
    )
    if layout == "wide":
        rules["wide"] = wide
    else:
        rules["long"] = long_cols

    # ---- validate ----
    try:
        clean.validate(rules, header)
        status = "draft"
    except Exception as exc:  # noqa: BLE001 - report honestly, never write an invalid draft silently
        status = "blocked"
        blocked.append(dict(field=None, issue="validate_failed", evidence=f"{type(exc).__name__}: {exc}",
                            question="fix the reported configuration problem before running clean.py"))

    (out / "rules.draft.json").write_text(json.dumps(rules, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf8")
    (out / "fields.json").write_text(json.dumps(fields, ensure_ascii=False, indent=1) + "\n", encoding="utf8")
    (out / "needs_confirm.json").write_text(json.dumps(needs, ensure_ascii=False, indent=1) + "\n", encoding="utf8")

    preview = None
    if status == "draft" and a.sample and rows:
        smp = out / "_sample_source.csv"
        with smp.open("w", encoding=enc, newline="") as f:
            w = csv.writer(f, delimiter=delim)
            w.writerow(header)
            w.writerows(rows[:a.sample])
        pv = out / "preview"
        p = subprocess.run([sys.executable, "-B", str(HERE / "clean.py"), str(smp), str(out / "rules.draft.json"), str(pv)],
                           capture_output=True, text=True)
        q = pv / "quality.json"
        if p.returncode == 0 and q.exists():
            qd = json.loads(q.read_text(encoding="utf8"))
            preview = dict(rows=min(a.sample, len(rows)), status=qd.get("status"), anomalies=qd.get("anomalies"),
                           total=qd.get("total"))
        else:
            preview = dict(rows=min(a.sample, len(rows)), failed=True, returncode=p.returncode,
                           stderr=(p.stderr or p.stdout)[-300:],
                           failure=(json.loads((pv / "failure.json").read_text(encoding="utf8"))
                                    if (pv / "failure.json").exists() else None))
            blocked.append(dict(field=None, issue="preview_failed", evidence=preview.get("stderr") or str(preview.get("failure")),
                                question="先在样本上修好配置，再跑全表"))

    summary = dict(status=status, input=str(src), encoding=enc, delimiter=delim, layout=layout,
                   key=key_cols, metrics=sorted(rules_metrics), ignore=ignore_cols,
                   unit_column=unit_col, duplicate_key_groups=dup_groups,
                   dictionary=[Path(x).name for x in (a.dictionary or [])], order=Path(a.order).name if a.order else None,
                   order_hints=order_hints,
                   needs_confirm=len(needs), blocked=blocked, preview=preview,
                   files=["rules.draft.json", "fields.json", "needs_confirm.json", "autoconf.json"])
    (out / "autoconf.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf8")
    if status != "draft" or any(b["issue"] == "preview_failed" for b in blocked):
        (out / "FAILED.txt").write_text("autoconf did not produce a runnable draft: "
                                        + "; ".join(b["issue"] for b in blocked) + "\n", encoding="utf8")
        print("failed", status, "; ".join(b["issue"] for b in blocked))
        return 3
    print("draft", layout, "key=" + "+".join(key_cols), f"metrics={len(rules_metrics)}",
          f"needs_confirm={len(needs)}", f"preview={preview.get('status') if preview else 'skipped'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
