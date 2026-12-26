"""Read-only inventory of a case input directory (materials + contract outline).

Usage:
  python3 inventory.py /input work/case_inventory.json

Lists every visible input file with size/sha256 and, for images/vector/JSON/CSV,
the facts needed before planning (canvas, full text labels incl. tspan, colours,
ids, contract field names).  Also collects conservative *candidate* style/asset
hints from case JSON and task text for the operator to confirm; it never decides
scientific meaning and never calls a model.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET

import stylecheck as SC
import contract as CT
import svgtext

HINT_KEY = re.compile(
    r"(style|color|colour|palette|font|typeface|stroke|fill|line|arrow|background|"
    r"paper|ink|asset|object|element|icon|figure|panel|diagram|count|quantity|number|"
    r"required|must|keep|preserve|add|replace|output|deliver|format|contract|canvas|"
    r"width|height|layout|label|legend|title|id)", re.I)
HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
FONT_RE = re.compile(
    r"(?:font(?:[ -]?family)?|typeface|字体)\s*[:：=]?\s*[\"']?([A-Za-z0-9\u4e00-\u9fff _-]{2,40})",
    re.I)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def _svg_info(p):
    raw = p.read_text(encoding="utf-8", errors="replace")
    try:
        root = ET.fromstring(raw)
        tag = root.tag.split("}")[-1].lower()
        if tag != "svg":
            return {"error": "not an SVG root"}
        vb = root.get("viewBox")
        texts = svgtext.text_runs(root)
        ids = [el.get("id") for el in root.iter() if el.get("id")]
        return dict(viewBox=vb, width=root.get("width"), height=root.get("height"),
                    text_count=len(texts), texts=texts[:100],
                    id_count=len(ids), ids=ids[:100],
                    tokens=SC.tokens(p))
    except Exception as e:
        return {"error": str(e)[:200]}

def _img_info(p):
    try:
        from PIL import Image
        im = Image.open(p)
        return dict(format=im.format, size=list(im.size), mode=im.mode)
    except Exception as e:
        return {"error": str(e)[:200]}

def _json_info(p):
    try:
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
        info = {"type": type(obj).__name__}
        if isinstance(obj, dict):
            info["keys"] = list(obj.keys())[:80]
            if "case_id" in obj:
                info["case_id"] = obj["case_id"]
            for k in ("output_contract", "outputContract"):
                if k in obj:
                    sch = CT.norm(obj[k])
                    info["output_contract_fields"] = list(sch.get("required", {}).keys())
        return info, obj
    except Exception as e:
        return {"error": str(e)[:200]}, None

def _csv_info(p):
    try:
        with p.open(encoding="utf-8-sig", errors="replace") as f:
            header = f.readline().strip().split(",")
            rows = sum(1 for _ in f) + 1
        return {"header": header[:30], "rows_incl_header": rows}
    except Exception as e:
        return {"error": str(e)[:200]}

def _short(v, depth=0):
    if isinstance(v, dict):
        if depth >= 2:
            return {"keys": list(v)[:15], "size": len(v)}
        return {str(k): _short(x, depth + 1) for k, x in list(v.items())[:15]}
    if isinstance(v, list):
        return {"length": len(v), "sample": [_short(x, depth + 1) for x in v[:4]]}
    if isinstance(v, str) and len(v) > 200:
        return v[:200] + "…"
    return v

def _build_hints(json_objs, text_blobs):
    """Collect exact JSON key paths plus regex candidates; never infer truth."""
    entries = []
    def walk(x, path, depth):
        if len(entries) >= 120 or depth > 6:
            return
        if isinstance(x, dict):
            for k, v in x.items():
                key = str(k)
                p = f"{path}.{key}"
                if HINT_KEY.search(key):
                    entries.append({"path": p, "key": key, "value": _short(v)})
                if isinstance(v, (dict, list)):
                    walk(v, p, depth + 1)
        elif isinstance(x, list):
            for i, v in enumerate(x[:40]):
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}[{i}]", depth + 1)
    for obj in json_objs:
        if isinstance(obj, dict):
            walk(obj, "$", 0)
    # dedupe exact path+value
    seen, uniq = set(), []
    for e in entries:
        sig = (e["path"], json.dumps(e["value"], sort_keys=True, ensure_ascii=False))
        if sig not in seen:
            seen.add(sig); uniq.append(e)
    colors, fonts = set(), set()
    for blob in text_blobs:
        colors.update(c.upper() for c in HEX_RE.findall(blob))
        for m in FONT_RE.finditer(blob):
            f = re.sub(r"\s+", " ", m.group(1)).strip(" .,;:\"'")
            if f:
                fonts.add(f)
    # font/family values found in JSON hints are stronger candidates
    for e in uniq:
        if re.search(r"font|typeface", e["key"], re.I):
            v = e["value"]
            if isinstance(v, str) and 0 < len(v) <= 80:
                fonts.add(v)
            elif isinstance(v, dict):
                for k in ("family", "name", "font_family", "value"):
                    if isinstance(v.get(k), str):
                        fonts.add(v[k])
    return {"json_fields": uniq[:80], "hex_colors": sorted(colors),
            "font_mentions": sorted(fonts),
            "note": "candidate hints extracted verbatim; confirm against task.md and reference figures"}

def scan(in_dir, out_json):
    root = Path(in_dir)
    need = lambda ok, msg: (_ for _ in ()).throw(ValueError(msg)) if not ok else None
    need(root.is_dir(), "input dir not found: " + str(root))
    files, json_objs, text_blobs = [], [], []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in p.relative_to(root).parts):
            continue
        b = p.read_bytes()
        ext = p.suffix.lower()
        rec = {"path": rel, "bytes": len(b), "sha256": sha(b), "kind": "other"}
        if ext == ".svg":
            rec["kind"] = "svg"; rec.update(_svg_info(p))
        elif ext in (".png", ".jpg", ".jpeg"):
            rec["kind"] = "image"; rec.update(_img_info(p))
        elif ext == ".json":
            rec["kind"] = "json"
            info, obj = _json_info(p)
            rec.update(info)
            if obj is not None:
                json_objs.append(obj)
            text_blobs.append(b.decode("utf-8", errors="replace"))
        elif ext in (".csv", ".tsv"):
            rec["kind"] = "table"
            if ext == ".csv":
                rec.update(_csv_info(p))
        elif ext in (".md", ".txt", ".yaml", ".yml"):
            rec["kind"] = "text"
            txt = b.decode("utf-8", errors="replace")
            text_blobs.append(txt)
            rec["first_lines"] = txt.splitlines()[:12]
        files.append(rec)
    out = {"input_dir": str(root), "files": files,
           "counts": {k: sum(1 for f in files if f["kind"] == k)
                      for k in sorted({f["kind"] for f in files})},
           "hints": _build_hints(json_objs, text_blobs),
           "note": "read-only inventory; hints are candidates, verify scientific meaning and task.md manually"}
    Path(out_json).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf8")
    print("INVENTORY", len(files), "files ->", out_json, out["counts"])
    h = out["hints"]
    print("HINTS", len(h["json_fields"]), "json fields;", len(h["hex_colors"]), "hex;",
          len(h["font_mentions"]), "font candidates")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("in_dir", type=Path)
    ap.add_argument("out_json", type=Path)
    a = ap.parse_args()
    scan(a.in_dir, a.out_json)