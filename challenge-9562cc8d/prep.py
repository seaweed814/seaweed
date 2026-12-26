#!/usr/bin/env python3
"""Lossless table preparation before figure rendering.

Usage:
  python3 prep.py <src.csv|src.db> <out.csv> [--table T | --sql "SELECT ..."]
      [--encoding utf-8-sig] [--delimiter ,]
      [--rename old=new ... | --rename-json map.json]
      [--long group=G,measure=M,value=V,id=I]
      [--date COL ...] [--force]

Supported operations (all recorded in prep.json; original source is untouched):
  * rename columns (English/ASCII names or readable Chinese labels);
  * long -> wide pivot for one row per id (or per group when unique);
  * ISO date/datetime columns -> a numeric column `<col>_days` measured from
    the earliest parsed timestamp (timezone-aware values converted to UTC).
Values are otherwise copied verbatim; no missing value is imputed and no
statistical aggregation is performed.  Ambiguous duplicates raise an error.
"""
import argparse
import csv
import hashlib
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

MISSING = {"", "NA", "N/A", "NaN", "nan", "null", "NULL", "?", "--", "#N/A", "#ERR", "missing"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sql_check(sql):
    s = " ".join(str(sql).strip().split())
    if not s:
        raise ValueError("empty sql")
    low = s.lower()
    if not (low.startswith("select ") or low.startswith("with ")):
        raise ValueError("only a single read-only SELECT/WITH query is allowed")
    if ";" in s or "--" in s or "/*" in s:
        raise ValueError("sql must be one statement without comments/semicolons")
    return s


def read_source(path, encoding="utf-8-sig", delimiter=None, table=None, sql=None):
    path = Path(path)
    if not path.is_file():
        raise ValueError("missing input: " + str(path))
    if table or sql:
        uri = path.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            db.execute("pragma query_only=on")
            if sql:
                query = sql_check(sql)
                cur = db.execute(query)
            else:
                found = db.execute("select name from sqlite_master where type in ('table','view')").fetchall()
                if (str(table),) not in found:
                    raise ValueError("missing table/view: " + str(table))
                qt = '"' + str(table).replace('"', '""') + '"'
                query = "SELECT * FROM " + qt
                cur = db.execute(query)
            header = [str(d[0]).strip() for d in cur.description]
            rows = [[("" if v is None else v) for v in r] for r in cur.fetchall()]
        return header, rows, dict(kind="sqlite", query=query, table=table)
    if delimiter is None:
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding=encoding, newline="") as f:
        raw = list(csv.reader(f, delimiter=delimiter, strict=True))
    if not raw:
        raise ValueError("empty table")
    header = [str(h).strip() for h in raw[0]]
    return header, raw[1:], dict(kind="csv", encoding=encoding, delimiter=delimiter)


def apply_rename(header, rename):
    if not rename:
        return list(header), {}
    for old, new in rename.items():
        if old not in header:
            raise ValueError("rename source column not found: " + repr(old))
        new = str(new).strip()
        if not new or "\n" in new or "\r" in new:
            raise ValueError("invalid new column name for " + repr(old))
    out = [str(rename.get(h, h)).strip() for h in header]
    if len(out) != len(set(out)) or any(not x for x in out):
        raise ValueError("renamed header has empty or duplicate names: " + str(out))
    applied = {old: str(rename[old]).strip() for old in rename if old in header}
    return out, applied


def parse_long(spec):
    rec = {}
    for part in str(spec).split(","):
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError("long spec must be key=column, got: " + part)
        k, v = part.split("=", 1)
        rec[k.strip()] = v.strip()
    if not {"group", "measure", "value"} <= set(rec):
        raise ValueError("--long needs group=,measure=,value= (optional id=)")
    if not all(rec[k] for k in ("group", "measure", "value")):
        raise ValueError("empty column name in --long spec")
    return rec


def pivot_long(header, rows, spec, measure_order=None, keep=()):
    g, m, v = spec["group"], spec["measure"], spec["value"]
    idc = spec.get("id") or None
    for c in [g, m, v] + ([idc] if idc else []):
        if c not in header:
            raise ValueError("long column not found: " + str(c))
    if m == v or m in {g, idc} or v in {g, idc}:
        raise ValueError("long measure and value columns must be distinct from group/id columns")
    keep = [str(x).strip() for x in keep]
    for c in keep:
        if c not in header:
            raise ValueError("long keep column not found: " + str(c))
    if len(keep) != len(set(keep)) or any(c in {g, m, v, idc} for c in keep):
        raise ValueError("long keep columns must be distinct from group/measure/value/id")
    gi, mi, vi = header.index(g), header.index(m), header.index(v)
    id_i = header.index(idc) if idc else None
    measures = []
    for r in rows:
        mv = str(r[mi]).strip()
        if mv in MISSING:
            raise ValueError("missing measure name in long table")
        if mv not in measures:
            measures.append(mv)
    if measure_order:
        wanted = [x.strip() for x in measure_order.split(",") if x.strip()]
        for x in wanted:
            if x not in measures:
                raise ValueError("measure_order names unknown measure: " + x)
        rest = [x for x in measures if x not in wanted]
        measures = wanted + rest
    index_cols = ([idc] if idc else []) + ([g] if g and g != idc else [])
    if not index_cols:
        raise ValueError("long pivot needs an id or group column")
    pivot, order, kept = {}, [], {}
    for r in rows:
        key = tuple(str(r[header.index(c)]).strip() for c in index_cols)
        mv = str(r[mi]).strip()
        val = r[vi]
        if key not in pivot:
            pivot[key] = {}
            order.append(key)
            kept[key] = {}
        if mv in pivot[key]:
            raise ValueError("duplicate long cell for key " + repr(key) + " measure " + repr(mv) +
                             "; add an id column or aggregate explicitly before pivoting")
        pivot[key][mv] = val
        for c in keep:
            kv = str(r[header.index(c)]).strip()
            if c in kept[key] and kept[key][c] not in MISSING and kv not in MISSING and kept[key][c] != kv:
                raise ValueError("long keep column %s conflicts within key %r: %r vs %r" %
                                 (c, key, kept[key][c], kv))
            if c not in kept[key] or kept[key][c] in MISSING:
                kept[key][c] = r[header.index(c)]
    out_header = index_cols + keep + measures
    if len(out_header) != len(set(out_header)):
        raise ValueError("pivot output has duplicate column names: " + str(out_header))
    out_rows = []
    missing_cells = 0
    for key in order:
        row = list(key) + [kept[key].get(c, "") for c in keep]
        for mv in measures:
            if mv in pivot[key]:
                row.append(pivot[key][mv])
            else:
                row.append("")
                missing_cells += 1
        out_rows.append(row)
    info = dict(group=g, measure=m, value=v, id=idc, measures=measures,
                index_cols=index_cols, keep=keep, n_input_rows=len(rows), n_output_rows=len(out_rows),
                n_missing_cells=missing_cells, n_measures=len(measures))
    return out_header, out_rows, info


def parse_dt(s):
    t = str(s).strip()
    if not t:
        return None
    t = t.replace("/", "-")
    if t.endswith("Z") or t.endswith("z"):
        t = t[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(t)
    except ValueError:
        raise ValueError("unparseable date/datetime value: " + repr(s) +
                         " (ISO YYYY-MM-DD or YYYY-MM-DDTHH:MM[:SS] expected)")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt, True
    return dt, False


def add_date_columns(header, rows, date_cols):
    reports = []
    derived = []
    for col in date_cols:
        if col not in header:
            raise ValueError("date column not found: " + str(col))
        j = header.index(col)
        parsed, flags, bad = [], [], 0
        for r in rows:
            raw = r[j]
            try:
                dt, aware = parse_dt(raw)
            except ValueError:
                bad += 1
                continue
            parsed.append((dt, aware))
            flags.append(aware)
        if bad:
            raise ValueError("date column %s has %d unparseable non-missing values" % (col, bad))
        nonnull = [(dt, aw) for dt, aw in parsed if dt is not None]
        name = col + "_days"
        if name in header or name in derived:
            raise ValueError("derived date column already exists: " + name)
        if nonnull:
            origin = min(dt for dt, _ in nonnull)
            use_utc = any(aw for _, aw in nonnull)
            vals = []
            for r in rows:
                dt, aware = parse_dt(r[j])
                vals.append("" if dt is None else repr((dt - origin).total_seconds() / 86400.0))
            reports.append(dict(source_col=col, name=name, n_nonmissing=len(nonnull),
                                n_missing=len(rows) - len(nonnull), origin=origin.isoformat(sep=" "),
                                tz=("UTC" if use_utc else "naive as given"),
                                unit="days since origin", min_days=0.0,
                                max_days=max((dt - origin).total_seconds() / 86400.0 for dt, _ in nonnull)))
        else:
            vals = [""] * len(rows)
            reports.append(dict(source_col=col, name=name, n_nonmissing=0, n_missing=len(rows),
                                origin=None, tz="n/a", unit="days since origin",
                                min_days=None, max_days=None))
        derived.append(name)
        for i, row in enumerate(rows):
            while len(row) < len(header):
                row.append("")
            row.append(vals[i])
    if derived:
        header = header + derived
    return header, rows, reports


def write_csv(path, header, rows):
    with Path(path).open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow([("" if v is None else v) for v in r])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("out")
    ap.add_argument("--table", default=None)
    ap.add_argument("--sql", default=None)
    ap.add_argument("--encoding", default="utf-8-sig")
    ap.add_argument("--delimiter", default=None)
    ap.add_argument("--rename", action="append", default=[])
    ap.add_argument("--rename-json", default=None)
    ap.add_argument("--long", default=None)
    ap.add_argument("--long-keep", action="append", default=[])
    ap.add_argument("--date", action="append", default=[])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    src, out = Path(args.source), Path(args.out)
    if src.resolve() == out.resolve():
        raise SystemExit("output must not overwrite the source")
    if out.exists() and not args.force:
        raise SystemExit("output exists (use --force to overwrite): " + str(out))
    header, rows, read_info = read_source(src, args.encoding, args.delimiter, args.table, args.sql)
    if len(header) != len(set(header)) or any(not h for h in header):
        raise SystemExit("empty or duplicate header: " + str(header))
    if rows and any(len(r) != len(header) for r in rows):
        raise SystemExit("ragged input table")
    rename = {}
    if args.rename_json:
        rename.update(json.loads(Path(args.rename_json).read_text(encoding="utf-8-sig")))
    for item in args.rename:
        if "=" not in item:
            raise SystemExit("--rename expects old=new, got: " + item)
        old, new = item.split("=", 1)
        rename[old] = new
    header, applied_rename = apply_rename(header, rename)
    long_info = None
    if args.long:
        spec = parse_long(args.long)
        header, rows, long_info = pivot_long(header, rows, spec, keep=args.long_keep)
    date_info = []
    if args.date:
        header, rows, date_info = add_date_columns(header, rows, args.date)
    if rows and any(len(r) != len(header) for r in rows):
        raise SystemExit("internal error: output row width differs from header")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, header, rows)
    info = dict(source=str(src), source_sha256=sha(src), read=read_info,
                n_input=len(rows) if not long_info else long_info["n_input_rows"],
                n_output=len(rows), n_columns=len(header), output=str(out),
                output_sha256=sha(out), columns=header,
                rename=applied_rename, long=long_info, dates=date_info,
                warnings=[])
    if not rows:
        info["warnings"].append("output table has a header but no data rows")
    if long_info:
        info["warnings"].append("long->wide pivot requires unique (key, measure) cells; no aggregation was applied")
    if date_info:
        info["warnings"].append("date-derived columns use days since the earliest timestamp; original date text retained")
    meta = out.with_suffix(".json")
    if meta.resolve() == out.resolve():
        meta = out.with_suffix(".prep.json")
    meta.write_text(json.dumps(info, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    md = out.with_suffix(".prep.md")
    lines = ["# Table preparation record", "",
             f"- source: `{src}` (`{info['source_sha256']}`)",
             f"- output: `{out}` (`{info['output_sha256']}`)",
             f"- rows: {info['n_input']} -> {info['n_output']}; columns: {info['n_columns']}",
             f"- columns: `{header}`"]
    if applied_rename:
        lines.append(f"- rename map: `{applied_rename}`")
    if long_info:
        lines.append(f"- long->wide: `{long_info}`")
    if date_info:
        lines.append(f"- dates: `{date_info}`")
    if info["warnings"]:
        lines.append("- warnings: " + "; ".join(info["warnings"]))
    md.write_text("\n".join(lines) + "\n", encoding="utf8")
    print("prepared", info["n_output"], "rows x", info["n_columns"], "->", out, "and", meta.name)


if __name__ == "__main__":
    main()