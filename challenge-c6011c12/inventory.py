"""Read-only inventory of a case input directory (materials + contract outline).

Usage:
  python3 inventory.py /input work/case_inventory.json

Lists every visible input file with size/sha256 and, for images/vector/JSON/CSV,
the facts needed before planning (canvas, text labels, colours, ids, contract
field names).  It writes JSON only; it never modifies input files, never calls
a model and never guesses scientific meaning.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import xml.etree.ElementTree as ET

import stylecheck as SC
import contract as CT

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
        texts = [el.text or "" for el in root.iter() if el.tag.split("}")[-1].lower() == "text"]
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
        return info
    except Exception as e:
        return {"error": str(e)[:200]}

def _csv_info(p):
    try:
        with p.open(encoding="utf-8-sig", errors="replace") as f:
            header = f.readline().strip().split(",")
            rows = sum(1 for _ in f) + 1
        return {"header": header[:30], "rows_incl_header": rows}
    except Exception as e:
        return {"error": str(e)[:200]}

def scan(in_dir, out_json):
    root = Path(in_dir)
    need = lambda ok, msg: (_ for _ in ()).throw(ValueError(msg)) if not ok else None
    need(root.is_dir(), "input dir not found: " + str(root))
    files = []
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
            rec["kind"] = "json"; rec.update(_json_info(p))
        elif ext in (".csv", ".tsv"):
            rec["kind"] = "table"
            if ext == ".csv":
                rec.update(_csv_info(p))
        elif ext in (".md", ".txt", ".yaml", ".yml"):
            rec["kind"] = "text"
            rec["first_lines"] = b.decode("utf-8", errors="replace").splitlines()[:12]
        files.append(rec)
    out = {"input_dir": str(root), "files": files,
           "counts": {k: sum(1 for f in files if f["kind"] == k)
                      for k in sorted({f["kind"] for f in files})},
           "note": "read-only inventory; verify scientific meaning and task.md manually"}
    Path(out_json).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf8")
    print("INVENTORY", len(files), "files ->", out_json, out["counts"])

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("in_dir", type=Path)
    ap.add_argument("out_json", type=Path)
    a = ap.parse_args()
    scan(a.in_dir, a.out_json)
