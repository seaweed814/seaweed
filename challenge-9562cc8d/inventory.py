#!/usr/bin/env python3
"""Read-only inventory of /input (files, CSV/TSV, SQLite, JSON, task.md).

Usage:
  python3 inventory.py <input_dir> [--case case.json] [--task task.md]
                       [--out work/input_inventory.json]

The inventory is evidence for the first workflow step: it hashes every file,
lists real table names/columns/row counts, reads case_id and output_contract
keys, and never edits or copies source data.  It does not guess answers.
"""
import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

MAX_ROWS = 200000
MAX_FILES = 300
MISSING = {"", "NA", "N/A", "NaN", "nan", "null", "NULL", "?", "--", "#N/A", "#ERR", "missing"}
DATE_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
UNIT_RE = re.compile(r"(?:\(|\[|_)((?:mm|cm|dm|km|m|kg|g|mg|ug|µg|mL|mL|ml|L|Pa|kPa|MPa|GPa|°C|degC|%|h|hr|day|days|week|weeks|month|months|year|years|s|ms|min|a\.u\.|AU))(?:\]|\)|$)", re.I)


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def try_text(path, limit=None):
    data = Path(path).read_bytes()
    if limit is not None:
        data = data[:limit]
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def sniff_delimiter(path, enc):
    text, _ = try_text(path, 65536)
    lines = [ln for ln in text.splitlines() if ln.strip()][:8]
    if not lines:
        return ","
    best, best_score = ",", -1.0
    for delim in (",", "\t", ";", "|"):
        counts = [ln.count(delim) for ln in lines]
        score = min(counts) * 2 + max(0, len(counts) - 1)
        if counts and min(counts) > 0 and score > best_score:
            best, best_score = delim, score
    return best


def guess_type(values):
    vals = [v.strip() for v in values if v is not None and str(v).strip() not in MISSING]
    if not vals:
        return "empty"
    numeric = 0
    for v in vals:
        try:
            float(v)
            numeric += 1
        except (TypeError, ValueError):
            pass
    if numeric / len(vals) >= 0.9:
        return "numeric"
    dated = sum(1 for v in vals if DATE_RE.match(v))
    if dated / len(vals) >= 0.9:
        return "datetime"
    uniq = len(set(vals))
    if uniq <= 1:
        return "constant"
    if uniq <= 12:
        return "categorical"
    return "text"


def profile_table_rows(header, rows, truncated=False):
    cols = []
    n = len(rows)
    for j, name in enumerate(header):
        vals = [r[j] if j < len(r) else "" for r in rows]
        nonmissing = [str(v).strip() for v in vals if str(v).strip() not in MISSING]
        unique = len(set(nonmissing))
        rec = dict(name=str(name), n_missing=sum(1 for v in vals if str(v).strip() in MISSING),
                   n_nonmissing=len(nonmissing), n_unique=unique,
                   type_guess=guess_type(vals), examples=nonmissing[:3])
        if rec["type_guess"] == "numeric" and nonmissing:
            xs = [float(v) for v in nonmissing]
            rec.update(min=min(xs), max=max(xs))
        cols.append(rec)
    return dict(rows=n, columns=len(cols), truncated=truncated, column_profiles=cols)


def inspect_csv(path):
    text, enc = try_text(path)
    delim = sniff_delimiter(path, enc)
    with Path(path).open(encoding=enc, newline="") as f:
        reader = csv.reader(f, delimiter=delim)
        header = next(reader, [])
        rows = []
        truncated = False
        for i, r in enumerate(reader):
            if i >= MAX_ROWS:
                truncated = True
                break
            rows.append(r)
    header = [h.strip() for h in header]
    first_numeric = 0
    for h in header:
        try:
            float(h)
            first_numeric += 1
        except ValueError:
            pass
    prof = profile_table_rows(header, rows, truncated)
    prof.update(kind="table", encoding=enc, delimiter=("\\t" if delim == "\t" else delim),
                header=header, first_row_looks_data=(first_numeric >= max(1, len(header) // 2)),
                ragged_rows=sum(1 for r in rows if len(r) != len(header)),
                duplicate_full_rows=n_duplicates(rows))
    return prof


def n_duplicates(rows):
    seen, dup = set(), 0
    for r in rows:
        key = tuple(str(x).strip() for x in r)
        if key in seen:
            dup += 1
        else:
            seen.add(key)
    return dup


def inspect_sqlite(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    tables, errors = [], []
    try:
        with sqlite3.connect(uri, uri=True) as db:
            db.execute("pragma query_only=on")
            items = db.execute("select name, type from sqlite_master "
                               "where type in ('table','view') order by type, name").fetchall()
            for name, kind in items:
                qt = '"' + str(name).replace('"', '""') + '"'
                try:
                    info = db.execute("PRAGMA table_info(" + qt + ")").fetchall()
                    cols = [dict(name=r[1], declared_type=r[2] or "TEXT", notnull=bool(r[3]),
                                 pk=bool(r[5])) for r in info]
                    n = db.execute("SELECT COUNT(*) FROM " + qt).fetchone()[0]
                    cur = db.execute("SELECT * FROM " + qt + " LIMIT 200")
                    header = [d[0] for d in cur.description]
                    sample = [["" if v is None else str(v) for v in r] for r in cur.fetchall()]
                    guess = profile_table_rows(header, sample, truncated=(n > len(sample)))
                    for c in guess["column_profiles"]:
                        declared = next((x["declared_type"] for x in cols if x["name"] == c["name"]), "")
                        c["declared_type"] = declared
                    tables.append(dict(name=str(name), kind=kind, n_rows=n, columns=cols,
                                       sample_scan_rows=len(sample), sample_profiles=guess["column_profiles"]))
                except Exception as exc:  # keep inventory honest per table
                    errors.append(dict(table=str(name), error=type(exc).__name__ + ": " + str(exc)))
    except Exception as exc:
        errors.append(dict(table="*", error=type(exc).__name__ + ": " + str(exc)))
    return dict(kind="sqlite", sqlite_version=sqlite3.sqlite_version, tables=tables, errors=errors)


def inspect_json(path):
    def bad(x):
        raise ValueError("non-finite JSON number: " + str(x))
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=bad)
    except Exception as exc:
        return dict(kind="json_error", error=type(exc).__name__ + ": " + str(exc))
    out = dict(kind="json", top_type=type(obj).__name__)
    if isinstance(obj, dict):
        out["keys"] = list(obj.keys())
        for k in ("case_id", "output_contract", "outputContract", "task_id", "title"):
            if k in obj:
                out[k] = obj[k]
        if isinstance(obj.get("output_contract"), (dict, list)):
            out["output_contract_summary"] = list(obj["output_contract"].keys()) \
                if isinstance(obj["output_contract"], dict) else obj["output_contract"][:30]
    elif isinstance(obj, list):
        out["length"] = len(obj)
        if obj and isinstance(obj[0], dict):
            out["first_keys"] = list(obj[0].keys())
    return out


def file_entry(path):
    rec = dict(name=path.name, relative=str(path), size=path.stat().st_size, sha256=sha256(path))
    suffix = path.suffix.lower()
    try:
        if path.name.startswith("."):
            rec.update(kind="hidden")
        elif suffix in (".db", ".sqlite", ".sqlite3"):
            rec.update(inspect_sqlite(path))
        elif suffix in (".csv", ".tsv", ".data") or (suffix == ".txt" and sniff_delimiter(path, try_text(path, 4096)[1]) != ","):
            rec.update(inspect_csv(path))
        elif suffix == ".json":
            rec.update(inspect_json(path))
        elif suffix in (".md", ".txt", ".yaml", ".yml", ".py", ".r", ".sql"):
            text, enc = try_text(path, 3000)
            rec.update(kind="text", encoding=enc, preview=text[:1800])
        else:
            rec.update(kind="other")
    except Exception as exc:
        rec.update(kind="error", error=type(exc).__name__ + ": " + str(exc))
    return rec


def unit_hints_for_columns(columns):
    hints = {}
    for c in columns:
        m = UNIT_RE.search(str(c))
        if m:
            hints[c] = m.group(1)
    return hints


def make_markdown(inv):
    lines = ["# Input inventory", ""]
    lines.append(f"- input_dir: `{inv['input_dir']}`")
    lines.append(f"- case_id: `{inv.get('case_id')}`")
    lines.append(f"- files: {len(inv['files'])}")
    if inv.get("output_contract") is not None:
        lines.append(f"- output_contract: `{json.dumps(inv['output_contract'], ensure_ascii=False)[:500]}`")
    lines += ["", "## Files", "", "| path | bytes | kind | summary |", "|---|---:|---|---|"]
    for f in inv["files"]:
        if f.get("kind") == "sqlite":
            summary = ", ".join(f"{t['name']} ({t['n_rows']} rows)" for t in f.get("tables", [])) or "no tables"
        elif f.get("kind") == "table":
            summary = f"{f['rows']} rows × {f['columns']} cols; header={f.get('header')}; first_row_looks_data={f.get('first_row_looks_data')}"
        elif f.get("kind") == "json":
            summary = f"keys={f.get('keys')}" if "keys" in f else f"{f.get('top_type')} len={f.get('length')}"
        elif f.get("kind") == "text":
            summary = "text preview available"
        else:
            summary = f.get("error") or f.get("kind")
        lines.append(f"| `{f['name']}` | {f['size']} | {f.get('kind')} | {str(summary)[:240]} |")
    for f in inv["files"]:
        if f.get("kind") == "table":
            units = unit_hints_for_columns(f.get("header", []))
            lines += ["", f"### {f['name']} columns", "",
                      "| column | type_guess | missing | unique | examples |", "|---|---|---:|---:|---|"]
            for c in f["column_profiles"]:
                lines.append(f"| {c['name']} | {c['type_guess']} | {c['n_missing']} | {c['n_unique']} | {c['examples']} |")
            if units:
                lines.append(f"\nUnit hints from column names: `{units}`")
        elif f.get("kind") == "sqlite":
            for t in f.get("tables", []):
                lines += ["", f"### {f['name']} :: {t['name']} ({t['n_rows']} rows, {t['kind']})", "",
                          "| column | declared_type | type_guess | missing in sample |", "|---|---|---|---:|"]
                for c in t.get("sample_profiles", []):
                    lines.append(f"| {c['name']} | {c.get('declared_type','')} | {c['type_guess']} | {c['n_missing']} |")
            if f.get("errors"):
                lines.append(f"\nErrors: `{f['errors']}`")
    if inv.get("task_preview"):
        lines += ["", "## task.md preview", "", "```text", inv["task_preview"][:1200], "```"]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input_dir")
    ap.add_argument("--case", default=None)
    ap.add_argument("--task", default=None)
    ap.add_argument("--out", default="input_inventory.json")
    args = ap.parse_args()
    root = Path(args.input_dir).resolve()
    if not root.is_dir():
        raise SystemExit("not a directory: " + str(root))
    out = Path(args.out)
    if out.suffix.lower() != ".json":
        out = out / "input_inventory.json"
    case_path = Path(args.case) if args.case else (root / "case.json")
    task_path = Path(args.task) if args.task else (root / "task.md")
    inv = dict(input_dir=str(root), files=[], errors=[])
    if case_path.is_file():
        c = inspect_json(case_path)
        inv["case_file"] = str(case_path)
        inv["case_id"] = c.get("case_id")
        inv["output_contract"] = c.get("output_contract", c.get("outputContract"))
        inv["case_keys"] = c.get("keys")
    if task_path.is_file():
        text, enc = try_text(task_path, 8000)
        inv["task_file"] = str(task_path)
        inv["task_preview"] = text[:3000]
        inv["task_encoding"] = enc
    files = sorted(p for p in root.rglob("*") if p.is_file())
    if len(files) > MAX_FILES:
        inv["errors"].append("file count %d exceeds scan cap %d; scanned first %d" % (len(files), MAX_FILES, MAX_FILES))
        files = files[:MAX_FILES]
    for p in files:
        if p.name in ("case.json", "task.md"):
            # Still record hash/size, but avoid duplicating a large preview.
            rec = dict(name=p.name, relative=str(p), size=p.stat().st_size, sha256=sha256(p),
                       kind="json" if p.suffix == ".json" else "text")
            inv["files"].append(rec)
            continue
        inv["files"].append(file_entry(p))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf8")
    md = out.with_suffix(".md")
    md.write_text(make_markdown(inv), encoding="utf8")
    print("inventory:", len(inv["files"]), "files ->", out, "and", md.name)
    for f in inv["files"]:
        if f.get("kind") == "sqlite":
            print(" sqlite", f["name"], [(t["name"], t["n_rows"]) for t in f.get("tables", [])])
        elif f.get("kind") == "table":
            print(" table ", f["name"], f["rows"], "x", f["columns"], "header_looks_data=", f.get("first_row_looks_data"))


if __name__ == "__main__":
    main()