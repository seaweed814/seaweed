"""Shared helpers for the optional multi-panel, heatmap and scatter entrypoints.

The original single-panel draw.py/verify.py pair is intentionally left unchanged.
"""
import csv
import hashlib
import json
import math
import platform
import re
import shutil
import sqlite3
import warnings
from datetime import datetime, timezone
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import font_manager, pyplot as plt
import numpy as np

DEFAULT_MISSING = ["", "NA", "N/A", "NaN", "nan", "null", "NULL", "?",
                   "--", "#N/A", "#ERR", "missing"]
# Okabe-Ito-derived palette, paired with distinct marker shapes so that shape,
# not colour alone, identifies every series in greyscale and CVD viewing.
STYLES = [("#0072B2", "o"), ("#D55E00", "^"), ("#009E73", "s"),
          ("#CC79A7", "D"), ("#E69F00", "v"), ("#56B4E9", "P"),
          ("#8C564B", "X"), ("#333333", "*")]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False),
                          encoding="utf8")


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def missing_codes(cfg):
    vals = cfg.get("missing", DEFAULT_MISSING)
    return {""} | {str(v).strip() for v in vals}


def parse_cell(raw, codes, lo=None, hi=None, log=False):
    """Return (status, value_or_None) without silently coercing bad values."""
    if raw is None:
        return "missing", None
    if isinstance(raw, float) and math.isnan(raw):
        return "missing", None
    s = str(raw).strip()
    if s in codes:
        return "missing", None
    try:
        x = float(s)
    except (TypeError, ValueError):
        return "parse", None
    if not math.isfinite(x):
        return "nonfinite", None
    if log and x <= 0:
        return "nonpositive_log", None
    if lo is not None and x < lo:
        return "below_min", None
    if hi is not None and x > hi:
        return "above_max", None
    return "ok", x


def _sql_check(sql):
    s = " ".join(sql.strip().split())
    require(s, "empty sql")
    low = s.lower()
    require(low.startswith("select ") or low.startswith("with "),
            "only a single read-only SELECT/WITH query is allowed")
    require(";" not in s and "--" not in s and "/*" not in s,
            "sql must be one statement without comments/semicolons")
    return s


IRIS_COLS = ["sepal_length_cm", "sepal_width_cm", "petal_length_cm",
             "petal_width_cm", "species"]
WINE_COLS = ["class", "alcohol", "malic_acid", "ash", "alcalinity_of_ash",
             "magnesium", "total_phenols", "flavanoids", "nonflavanoid_phenols",
             "proanthocyanins", "color_intensity", "hue", "od280_od315", "proline"]
CONCRETE_COLS = ["cement", "blast_furnace_slag", "fly_ash", "water",
                 "superplasticizer", "coarse_aggregate", "fine_aggregate",
                 "age_day", "compressive_strength_mpa"]
SQLITE_SKIP_NAME = ("notes", "readme", "provenance", "metadata", "dictionary",
                    "schema", "log", "manifest", "citation", "license", "info")


def _is_number(x):
    if x is None:
        return False
    s = str(x).strip()
    if s == "":
        return False
    try:
        return math.isfinite(float(s))
    except (TypeError, ValueError):
        return False


def _numeric_frac(rows, idx):
    vals = [r[idx] for r in rows if idx < len(r) and str(r[idx]).strip() != ""]
    if not vals:
        return 0.0
    return sum(1 for v in vals if _is_number(v)) / len(vals)


def _looks_data_row(row):
    vals = [str(x).strip() for x in row if str(x).strip() != ""]
    if not vals:
        return False
    return sum(1 for v in vals if _is_number(v)) / len(vals) >= 0.5


def _merge_bracket_header(cells, target_width):
    """Re-join comma-split, unquoted long column labels such as
    ``Concrete compressive strength(MPa, megapascals)`` until parentheses close.
    Only used when the raw header has more cells than data rows."""
    out, buf = [], ""
    for cell in cells:
        cell = str(cell).strip()
        buf = (buf + ", " + cell) if buf else cell
        if buf.count("(") > buf.count(")") or buf.count("[") > buf.count("]"):
            continue
        out.append(buf)
        buf = ""
    if buf:
        out.append(buf)
    if len(out) == target_width:
        return out
    # Fallback: greedily append trailing fragments while there is no bracket
    # imbalance; this handles unbalanced headers without losing text.
    out2 = []
    for i, cell in enumerate(cells):
        cell = str(cell).strip()
        if i == 0:
            out2.append(cell)
            continue
        prev = out2[-1]
        if (prev.count("(") > prev.count(")") or prev.count("[") > prev.count("]")
                or len(cells) - i <= target_width - len(out2)):
            out2[-1] = prev + ", " + cell
        else:
            out2.append(cell)
    return out2


def _catalog_for_headerless(rows, width):
    """Recognise the three public UCI-shaped regression datasets by shape and
    domains. Only assigns canonical names when the data columns really match;
    otherwise returns generic col_1..col_N (caller can pass --columns)."""
    if width == 5 and _numeric_frac(rows, 0) > .95 and _numeric_frac(rows, 1) > .95 \
            and _numeric_frac(rows, 2) > .95 and _numeric_frac(rows, 3) > .95 \
            and _numeric_frac(rows, 4) < .2 and 2 <= len({str(r[4]).strip() for r in rows}) <= 5:
        return list(IRIS_COLS), "uci_iris_shape"
    if width == 14 and all(_numeric_frac(rows, j) > .95 for j in range(1, 14)) \
            and _numeric_frac(rows, 0) > .95:
        classes = {str(r[0]).strip() for r in rows}
        if classes <= {"1", "2", "3", "1.0", "2.0", "3.0"}:
            return list(WINE_COLS), "uci_wine_shape"
    if width == 10 and all(_numeric_frac(rows, j) > .95 for j in range(10)):
        ids = [str(r[0]).strip() for r in rows]
        try:
            nums = [float(x) for x in ids]
            unique_int = (len(set(nums)) == len(nums) and all(x == int(x) for x in nums)
                          and min(nums) >= -1 and max(nums) <= max(100, 10 * len(nums)))
        except Exception:
            unique_int = False
        if unique_int and _numeric_frac(rows, 9) > .95:
            return ["sample_id"] + list(CONCRETE_COLS), "uci_concrete_id_shape"
    if width == 9 and all(_numeric_frac(rows, j) > .95 for j in range(9)):
        def med(j):
            vs = sorted(float(r[j]) for r in rows)
            return vs[len(vs) // 2] if vs else 0
        if (50 <= med(0) <= 700 and 80 <= med(3) <= 300 and 1 <= med(7) <= 365
                and 1 <= med(8) <= 150):
            return list(CONCRETE_COLS), "uci_concrete_shape"
    return [f"col_{i + 1}" for i in range(width)], "generic_headerless"


def _pick_delimiter(path, cfg):
    if cfg.get("delimiter"):
        return cfg["delimiter"]
    suf = path.suffix.lower()
    if suf in (".tsv", ".tab"):
        return "\t"
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except Exception:
        return ","
    lines = [ln for ln in text.splitlines()[:30] if ln.strip()][:10]
    if not lines:
        return ","
    tabs = sum(ln.count("\t") for ln in lines)
    semis = sum(ln.count(";") for ln in lines)
    commas = sum(ln.count(",") for ln in lines)
    if tabs and tabs >= commas and tabs >= semis:
        return "\t"
    if semis and semis > commas:
        return ";"
    return ","


def _read_csv_text(path, cfg):
    encodings = [cfg["encoding"]] if cfg.get("encoding") else ["utf-8-sig", "gb18030", "latin-1"]
    last = None
    for enc in encodings:
        try:
            with path.open(encoding=enc, newline="") as stream:
                return list(csv.reader(stream, delimiter=_pick_delimiter(path, cfg),
                                       strict=False)), enc
        except UnicodeDecodeError as exc:
            last = exc
    raise ValueError(f"cannot decode CSV with attempted encodings {encodings}: {last}")


def _normalise_raw_rows(raw):
    """Strip blanks/comments, drop trailing all-empty column, report counts."""
    raw = [[str(c).strip() for c in r] for r in raw]
    n_blank = len(raw)
    raw = [r for r in raw if r and any(c != "" for c in r)
           and not r[0].startswith("#")]
    n_blank -= len(raw)
    require(raw, "empty table")
    orig_width = max(len(r) for r in raw)
    width = orig_width
    # Drop trailing all-empty column(s) produced by a line-ending comma.
    while width > 1 and all(len(r) < width or r[width - 1] == "" for r in raw):
        width -= 1
    raw = [r[:width] for r in raw]
    return raw, n_blank, orig_width - width


def _choose_sqlite_table(db, path):
    found = db.execute("select name from sqlite_master where type in ('table','view') "
                       "order by name").fetchall()
    cands = []
    for (name,) in found:
        low = str(name).lower()
        qt = '"' + str(name).replace('"', '""') + '"'
        try:
            n_rows = db.execute("select count(*) from " + qt).fetchone()[0]
        except sqlite3.Error:
            continue
        cols = db.execute("PRAGMA table_info(" + qt + ")").fetchall()
        n_cols = len(cols)
        if n_rows <= 0 or n_cols == 0:
            continue
        try:
            sample = db.execute("select * from " + qt + " limit 200").fetchall()
        except sqlite3.Error:
            continue
        col_names = [d[1] for d in cols]
        num_cols = sum(1 for j in range(n_cols)
                       if _numeric_frac(sample, j) >= .8)
        penalty = 0.0
        if any(tok in low for tok in SQLITE_SKIP_NAME):
            penalty += 100.0
        if n_rows < 10:
            penalty += 20.0
        if n_cols <= 1:
            penalty += 20.0
        if any(tok in low for tok in ("note", "readme", "provenance", "meta")):
            penalty += 100.0
        score = num_cols * 10.0 + min(n_rows, 5000) / 500.0 + (5.0 if 2 <= n_cols <= 40 else 0.0) - penalty
        cands.append(dict(name=str(name), n_rows=int(n_rows), n_cols=int(n_cols),
                          numeric_cols=int(num_cols), score=round(score, 3),
                          columns=col_names))
    require(cands, "SQLite database has no readable non-empty table/view")
    cands.sort(key=lambda c: (-c["score"], c["name"]))
    return cands[0]["name"], cands


def read_table(path, cfg):
    """Read CSV/TSV or read-only SQLite; return (rows, meta).

    Deterministic input adapters (no network, no guessing beyond the public
    UCI shapes): SQLite auto-selects the largest data-like table, CSV skips
    blank/comment lines, drops trailing empty columns, repairs unquoted long
    header labels, and recognises headerless Iris/Wine/Concrete shapes.
    Explicit ``columns`` or ``header`` in cfg always override detection.
    """
    path = Path(path)
    require(path.is_file(), f"missing input: {path}")
    magic = b""
    try:
        with path.open("rb") as fh:
            magic = fh.read(16)
    except OSError:
        pass
    is_sqlite = magic.startswith(b"SQLite format 3")
    if "table" in cfg or "sql" in cfg or is_sqlite:
        require(is_sqlite, "cfg requested SQLite table/sql but input is not a SQLite database")
        uri = path.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            db.execute("pragma query_only=on")
            auto_table = None
            candidates = []
            if "sql" in cfg:
                query = _sql_check(cfg["sql"])
                cur = db.execute(query)
                schema = None
                table = None
            else:
                if "table" in cfg:
                    table = str(cfg["table"])
                    found = db.execute(
                        "select name from sqlite_master where type in ('table','view')"
                    ).fetchall()
                    require((table,) in found, f"missing table/view: {table}")
                else:
                    table, candidates = _choose_sqlite_table(db, path)
                    auto_table = table
                qt = '"' + table.replace('"', '""') + '"'
                schema = db.execute("PRAGMA table_info(" + qt + ")").fetchall()
                query = "SELECT * FROM " + qt
                cur = db.execute(query)
            header = [d[0] for d in cur.description]
            data = [list(r) for r in cur.fetchall()]
            meta_extra = {}
            # If a SQLite table was loaded with placeholder column names but its
            # shape is the public UCI Iris/Wine/Concrete data, give it the
            # canonical names (the values are still read-only and verified).
            if header and all(re.fullmatch(r"(?:c|col_?|column_?)?\d+", str(h), re.I)
                              for h in header):
                names, cat = _catalog_for_headerless([[str(x) for x in r] for r in data[:200]],
                                                     len(header))
                if cat != "generic_headerless":
                    meta_extra["columns_auto_catalog"] = cat
                    meta_extra["sqlite_original_columns"] = list(header)
                    header = names
            meta = dict(sql_kind="sqlite", sql=query, schema=schema,
                        sqlite=sqlite3.sqlite_version, header=header,
                        table=table, sqlite_auto_table=auto_table,
                        table_candidates=[{k: v for k, v in c.items() if k != "columns"}
                                          for c in candidates], **meta_extra)
    else:
        raw0, enc = _read_csv_text(path, cfg)
        raw, n_blank, n_trailing = _normalise_raw_rows(raw0)
        header_opt = cfg.get("header")
        columns_opt = cfg.get("columns")
        meta_extra = {}
        first = raw[0]
        data_rows = raw[1:]
        # Most frequent data-row width; the header may legitimately have fewer
        # or more cells when an unquoted long label contains a comma.
        from collections import Counter
        common_width = Counter(len(r) for r in data_rows).most_common(1)[0][0] if data_rows else len(first)
        if columns_opt:
            hdr = [str(x).strip() for x in columns_opt]
            data = raw
            req_width = len(data[0])
            require(len(hdr) == req_width,
                    f"cfg columns has {len(hdr)} names but data has {req_width} columns")
            source = "config_columns"
        elif header_opt:
            hdr = [str(x).strip() for x in header_opt]
            data = data_rows if [c.strip() for c in first] == hdr else raw
            source = "config_header"
        elif len(first) != common_width and len(first) > common_width and data_rows:
            merged = _merge_bracket_header(first, common_width)
            require(len(merged) == common_width,
                    f"header has {len(first)} cells but data has {common_width}; "
                    "pass --columns 'c1,c2,...' or a quoted header")
            hdr, data = merged, data_rows
            source = "repaired_unquoted_header"
            meta_extra["header_repaired"] = True
            meta_extra["repair_note"] = (
                f"unquoted header merged from {len(first)} to {common_width} cells "
                "by parenthesis balancing")
        elif _looks_data_row(first) and all(len(r) == len(first) for r in raw):
            hdr, source = _catalog_for_headerless(raw, len(first))
            data = raw
            meta_extra["headerless_autodetected"] = True
            meta_extra["catalog_match"] = source
            if source == "generic_headerless":
                meta_extra["warning"] = (
                    "no header row detected; generic names col_1..col_N assigned; "
                    "pass --columns with semantic names before drawing")
        else:
            hdr = first
            data = data_rows
            source = "header_row"
        require(data, "table has header but no rows")
        bad = [(i + (2 if source in ("header_row", "repaired_unquoted_header") else 1), len(r))
               for i, r in enumerate(data) if len(r) != len(hdr)]
        require(not bad,
                f"ragged table: header has {len(hdr)} cells; first offending rows/lengths={bad[:5]}")
        header = hdr
        meta = dict(sql_kind="csv", header=hdr, encoding=enc,
                    delimiter=_pick_delimiter(path, cfg), columns_source=source,
                    n_header_cells=len(first), n_blank_rows_skipped=n_blank,
                    n_trailing_blank_cols_removed=n_trailing, **meta_extra)
    require(header and all(str(h).strip() for h in header), "empty/blank header")
    header = [str(h).strip() for h in header]
    require(len(header) == len(set(header)), "duplicate header names: " + str(header))
    require(data, "table has header but no rows")
    require(all(len(r) == len(header) for r in data), "ragged table")
    rows = [dict(zip(header, r)) for r in data]
    return rows, meta


def quantile(vals, probs):
    """Linear-interpolation quantiles (same convention as numpy.quantile)."""
    s = sorted(float(v) for v in vals)
    n = len(s)
    require(n > 0, "quantile of empty sample")
    out = []
    for p in probs:
        h = (n - 1) * p
        lo = int(math.floor(h))
        hi = int(math.ceil(h))
        out.append(s[lo] + (s[hi] - s[lo]) * (h - lo))
    return out


def resolve_font(font, texts=()):
    """Pick an explicit or sensible default font; missing glyphs fail at draw."""
    text = "".join(str(t) for t in texts)
    non_ascii = any(ord(ch) > 127 for ch in text)
    if not font:
        candidates = (["Noto Sans CJK SC", "WenQuanYi Zen Hei", "SimHei",
                       "Arial Unicode MS"] if non_ascii else []) + ["DejaVu Sans"]
        for cand in candidates:
            try:
                font_manager.findfont(font_manager.FontProperties(family=[cand]),
                                      fallback_to_default=False)
                font = cand
                break
            except Exception:
                continue
    require(font, "no usable font found")
    path = font_manager.findfont(font_manager.FontProperties(family=[font]),
                                 fallback_to_default=False)
    return font, Path(path)


def setup_style(font, base=8.0):
    warnings.filterwarnings("error", message="Glyph .* missing.*")
    mpl.rcParams.update({
        "font.family": [font], "font.size": base,
        "axes.labelsize": base + 0.8, "axes.titlesize": base + 0.8,
        "xtick.labelsize": base, "ytick.labelsize": base,
        "legend.fontsize": base, "pdf.fonttype": 42, "svg.fonttype": "path",
        "svg.hashsalt": "source-linked-v3", "axes.unicode_minus": False,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.linewidth": 0.7, "axes.edgecolor": "#627381",
        "text.color": "#172D3F", "axes.labelcolor": "#172D3F",
        "xtick.color": "#354959", "ytick.color": "#354959",
        "text.parse_math": False, "path.simplify": False,
        "savefig.transparent": False,
    })


def save_figure(fig, out, dpi):
    fig.savefig(out / "figure.svg", metadata={"Date": None})
    try:
        fig.savefig(out / "figure.pdf",
                    metadata={"CreationDate": None, "ModDate": None})
    except (TypeError, ValueError):
        fig.savefig(out / "figure.pdf")
    fig.savefig(out / "figure.png", dpi=dpi)
    from PIL import Image
    with Image.open(out / "figure.png") as im:
        im.convert("L").save(out / "gray.png", dpi=(dpi, dpi))


def _lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _srgb(c):
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _rgb(hexcol):
    h = hexcol.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(hexcol):
    r, g, b = (_lin(v) for v in _rgb(hexcol))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _sim_cvd(hexcol, kind):
    # Machado et al. (2009) severity-1.0 matrices in linear RGB (approximation).
    mats = {
        "protan": [[0.152286, 1.052583, -0.204868],
                   [0.114503, 0.786281, 0.099216],
                   [-0.003882, -0.048116, 1.051998]],
        "deutan": [[0.367322, 0.860646, -0.227968],
                   [0.280085, 0.672501, 0.047413],
                   [-0.011820, 0.042940, 0.968881]],
    }
    rgb = [_lin(v) for v in _rgb(hexcol)]
    mat = mats[kind]
    out = [sum(mat[i][j] * rgb[j] for j in range(3)) for i in range(3)]
    return tuple(round(_srgb(v) * 255) for v in out)


def accessibility_report(styles, mode, direct_labels=True, signed_annotations=False,
                         fixed_zero_center=False, extra_notes=()):
    """Record redundant encodings and pairwise colour separations honestly."""
    entries = []
    for label, color, marker in styles:
        entries.append({
            "label": str(label), "color": color, "marker": marker,
            "grayscale_luminance": round(_luminance(color), 4),
            "protan_rgb": list(_sim_cvd(color, "protan")),
            "deutan_rgb": list(_sim_cvd(color, "deutan")),
        })
    def min_rgb_dist(key):
        best = None
        for i in range(len(entries)):
            for j in range(i):
                a, b = entries[i][key], entries[j][key]
                if isinstance(a, (list, tuple)):
                    d = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b))) / 255.0
                else:
                    d = abs(a - b)
                best = d if best is None else min(best, d)
        return round(best, 4) if best is not None else None
    markers = [m for _, _, m in styles]
    report = {
        "mode": mode,
        "series": entries,
        "min_pairwise_grayscale_luminance": min_rgb_dist("grayscale_luminance"),
        "min_pairwise_protan_rgb_distance": min_rgb_dist("protan_rgb"),
        "min_pairwise_deutan_rgb_distance": min_rgb_dist("deutan_rgb"),
        "checks": {
            "markers_distinct": len(set(markers)) == len(markers),
            "grayscale_redundancy": "marker shape" + (" + direct labels" if direct_labels else ""),
            "direct_labels": bool(direct_labels),
            "signed_numeric_annotations": bool(signed_annotations),
            "fixed_zero_centered_scale": bool(fixed_zero_center),
            "color_is_not_sole_encoding": bool(len(set(markers)) == len(markers)),
        },
        "notes": [
            "CVD values are Machado-approximation diagnostics, not a perceptual certification.",
            "Shape and text labels are present so colour is redundant, not sole encoding.",
        ] + list(extra_notes),
    }
    require(report["checks"]["markers_distinct"], "palette markers must be distinct")
    return report


def text_collision_check(fig, texts):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    labels = [t for t in texts if t.get_visible() and t.get_text()]
    boxes = [t.get_window_extent(renderer) for t in labels]
    for i, box in enumerate(boxes):
        require(fig.bbox.contains(*box.min) and fig.bbox.contains(*box.max),
                "text outside canvas: " + labels[i].get_text())
        for j in range(i):
            require(not box.overlaps(boxes[j]),
                    "text collision: " + labels[i].get_text() + " / " + labels[j].get_text())
    return len(labels)


def value_accounting(audit):
    """Count measured zeros, missing cells and other rule exclusions from audit rows.

    A measured zero is a real value (status ok, value 0) and must not be merged
    with an empty/missing cell (status missing). Non-positive values on a log
    axis are kept separate as nonpositive_log exclusions.
    """
    zero = missing = invalid = 0
    for e in audit:
        for v in e.get("values", {}).values():
            st = v.get("status")
            if st == "missing":
                missing += 1
            elif st == "ok" and v.get("value") == 0:
                zero += 1
            elif st != "ok":
                invalid += 1
    return dict(n_zero_values=zero, n_missing_values=missing, n_invalid_values=invalid)


def finalize(out, source_path, cfg, script_names, extra=None):
    out = Path(out)
    here = Path(__file__).resolve().parent
    for name in ["vizlib.py"] + list(script_names):
        src = here / name
        dst = out / name
        if src.exists() and src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)
    if extra:
        save_json(out / "summary.json", extra)
    files = {f.name: sha(f) for f in sorted(out.iterdir())
             if f.is_file() and f.name != "run.json"}
    save_json(out / "run.json", {
        "source": Path(source_path).name, "source_sha256": sha(source_path),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(), "matplotlib": mpl.__version__,
        "numpy": np.__version__, "seed": None,
        "config_sha256": sha(out / "figure.json") if (out / "figure.json").exists() else None,
        "files": files,
    })


def fmt_p(p):
    if p is None:
        return "p = n/a"
    return "p < 0.001" if p < 0.001 else f"p = {p:.4f}"


def fmt_num(x, nd=3):
    return f"{x:.{nd}f}" if x is not None else "n/a"

def betacf(a, b, x):
    """Continued fraction for the regularized incomplete beta function."""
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


def student_t_p(t, df):
    """Two-sided p-value for a Student t statistic."""
    if t is None or df is None or df <= 0:
        return None
    x = df / (df + float(t) * float(t))
    return max(0.0, min(1.0, betai(df / 2.0, 0.5, x)))


def t_crit_975(df):
    """Two-sided 95% Student t critical value via deterministic bisection."""
    require(df > 0, "df must be positive")
    lo, hi = 0.0, 1.0
    while student_t_p(hi, df) > 0.05:
        hi *= 2.0
        require(hi < 1e9, "t critical search did not converge")
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if student_t_p(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def sample_sd(vals):
    n = len(vals)
    if n < 2:
        return None
    m = sum(vals) / n
    return math.sqrt(sum((x - m) ** 2 for x in vals) / (n - 1))


def mean_interval(vals, kind="ci95"):
    """Return mean, sample SD, n, SE, lo, hi for a group; None interval if n<2."""
    n = len(vals)
    require(n >= 1, "empty group")
    mean = sum(vals) / n
    sd = sample_sd(vals)
    if n < 2 or sd is None:
        return dict(n=n, mean=mean, sd=None, se=None, lo=None, hi=None, tcrit=None)
    se = sd / math.sqrt(n)
    if kind == "sd":
        return dict(n=n, mean=mean, sd=sd, se=se, lo=mean - sd, hi=mean + sd, tcrit=None)
    if kind == "se":
        return dict(n=n, mean=mean, sd=sd, se=se, lo=mean - se, hi=mean + se, tcrit=None)
    if kind == "ci95":
        tc = t_crit_975(n - 1)
        return dict(n=n, mean=mean, sd=sd, se=se, lo=mean - tc * se, hi=mean + tc * se, tcrit=tc)
    raise ValueError("unknown mean interval kind: " + str(kind))


def holm_adjust(pvals):
    """Holm step-down adjusted p-values; None entries stay None (input order kept)."""
    valid = [(i, p) for i, p in enumerate(pvals) if p is not None]
    m = len(valid)
    valid.sort(key=lambda z: z[1])
    out = [None] * len(pvals)
    prev = 0.0
    for i, (idx, p) in enumerate(valid):
        adj = min(1.0, max(prev, p * (m - i)))
        out[idx] = adj
        prev = adj
    return out


def welch_test(a, b):
    """Two-sided Welch t-test for independent samples (a - b), no SciPy."""
    n1, n2 = len(a), len(b)
    require(n1 >= 2 and n2 >= 2, "Welch test requires n>=2 in both groups")
    m1, m2 = sum(a) / n1, sum(b) / n2
    v1 = sum((x - m1) ** 2 for x in a) / (n1 - 1)
    v2 = sum((x - m2) ** 2 for x in b) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0:
        return dict(status="zero_variance", n_a=n1, n_b=n2, mean_a=m1, mean_b=m2,
                    mean_diff=m1 - m2, se=None, df=None, t=None, p=None,
                    ci_low=None, ci_high=None, cohen_d=None)
    se = math.sqrt(se2)
    df = se2 * se2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    t = (m1 - m2) / se
    p = student_t_p(t, df)
    tc = t_crit_975(df)
    pooled = None
    denom = (n1 - 1) * v1 + (n2 - 1) * v2
    if denom > 0 and (n1 + n2 - 2) > 0:
        pooled = math.sqrt(denom / (n1 + n2 - 2))
    d = (m1 - m2) / pooled if pooled else None
    return dict(status="ok", n_a=n1, n_b=n2, mean_a=m1, mean_b=m2,
                mean_diff=m1 - m2, se=se, df=df, t=t, p=p,
                ci_low=m1 - m2 - tc * se, ci_high=m1 - m2 + tc * se,
                cohen_d=d)
