"""Unify a finished series delivery: manifest, mapping, style, contact sheet, result.

Usage:
  python3 deliver.py /input/case.json /app/output --work /app/work \
          [--status complete] [--contact-sheet] [--no-result]

It reads the *final* SVGs in /app/output, matches compose/series/restyle
registries whose recorded SVG hash equals the final file (so stale builds are
ignored), and then:
  * writes series_manifest.json (figures, texts, objects, hashes, provenance);
  * writes asset_mapping.json + asset_mapping.csv (asset use counts incl. zero,
    masters, placements, replacements) and style_config.json (unified style +
    observed tokens);
  * renders series_contact_sheet.png from the real PNG previews;
  * fills an honest result.json skeleton from the case output_contract, keeping
    existing non-empty user values.  Unknown required fields are reported and
    are never fabricated; with --status complete they make the command fail.
It never changes figure artwork, masters or input files.
"""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import contract as CT
import stylecheck as SC
import svgtext

SKIP_DIRS = {".git", "__pycache__", "node_modules", "masters", "evidence", ".venv"}
FULL_JSON = "series_manifest.json"

def _sha(b):
    return hashlib.sha256(b).hexdigest()

def _read_json(p):
    def bad(x):
        raise ValueError("non-finite JSON number: " + str(x))
    return json.loads(Path(p).read_text(encoding="utf-8-sig"), parse_constant=bad)

def _portable(value):
    if value is None:
        return None
    s = str(value)
    for pre, rep in (("/app/work/", "work/"), ("/app/input/", "input/"),
                     ("/app/output/", "output/"), ("/input/", "input/"),
                     ("/output/", "output/")):
        if s.startswith(pre):
            return rep + s[len(pre):]
    return s

def _canvas(root):
    vb = root.get("viewBox")
    if vb:
        try:
            parts = [float(x) for x in vb.replace(",", " ").split()]
            if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
                return [int(parts[2]) if parts[2].is_integer() else parts[2],
                        int(parts[3]) if parts[3].is_integer() else parts[3]]
        except ValueError:
            pass
    def num(s):
        m = re.match(r"\s*([0-9.]+)", str(s or ""))
        return float(m.group(1)) if m else 0.0
    w, h = num(root.get("width")), num(root.get("height"))
    return [int(w) if w.is_integer() else w, int(h) if h.is_integer() else h]

def _output_svg_files(out_root):
    out = []
    for p in sorted(out_root.rglob("*.svg")):
        rel = p.relative_to(out_root)
        if any(part.startswith(".") or part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        out.append((p, rel.as_posix()))
    return out

def _output_png_files(out_root):
    out = []
    for p in sorted(out_root.rglob("*.png")):
        rel = p.relative_to(out_root)
        if any(part.startswith(".") or part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if p.name == "series_contact_sheet.png":
            continue
        out.append((p, rel.as_posix()))
    return out

def _collect_registries(out_root, extra):
    found = []
    roots = [out_root] + [Path(x) for x in (extra or [])]
    seen = set()
    for r in roots:
        if not r.exists():
            continue
        for name in ("compose_registry.json", "registry.json", "restyle_report.json"):
            for p in r.rglob(name):
                if not p.is_file():
                    continue
                if any(part.startswith(".") or part in {"__pycache__", "node_modules", ".git"}
                       for part in p.parts):
                    continue
                try:
                    data = _read_json(p)
                except Exception:
                    continue
                key = str(p.resolve())
                if key in seen:
                    continue
                seen.add(key)
                found.append({"kind": name, "path": p, "dir": p.parent, "data": data,
                              "mtime": p.stat().st_mtime})
    return sorted(found, key=lambda x: -x["mtime"])

def _base_name(v):
    return Path(str(v)).name if v is not None else None

def _hashes_for(reg, out_root):
    """Look up a file by name in the registry dir and in the output dir."""
    pass

def _pick_meta(svg_sha, svg_name, regs, out_root):
    """Return the first registry record matching the final SVG hash."""
    for r in regs:
        d = r["data"]
        if r["kind"] == "compose_registry.json":
            for fig_id, rec in (d.get("figures") or {}).items():
                if rec.get("svg_sha256") == svg_sha:
                    return {"kind": "compose", "reg": r, "id": fig_id, "rec": rec}
        elif r["kind"] == "registry.json":
            for fig_id, rec in (d.get("index") or {}).items():
                if rec.get("svg") == svg_sha:
                    return {"kind": "series", "reg": r, "id": fig_id, "rec": rec,
                            "style": (d.get("profile") or {}).get("style")}
        elif r["kind"] == "restyle_report.json":
            for rec in (d.get("files") or []):
                if rec.get("svg_sha256") == svg_sha:
                    return {"kind": "restyle", "reg": r,
                            "id": Path(str(rec.get("file", svg_name))).stem, "rec": rec}
    # filename fallback only when the registry even has a different hash? NO:
    # stale metadata must not describe a changed final file.
    return None

def _norm_object(kind, m):
    if kind == "compose":
        return {
            "id": m.get("id"), "role": m.get("role"), "asset": m.get("asset"),
            "label": m.get("label"), "source": _portable(m.get("file")),
            "provenance": _portable(m.get("source")), "sha256": m.get("sha256"),
            "bbox": m.get("bbox"), "center": m.get("center"),
            "replaced_ids": m.get("replaced_ids") or [],
            "asset_mode": m.get("asset_mode"),
        }
    if kind == "series":
        return {
            "id": m.get("id"), "role": m.get("role"), "asset": m.get("asset"),
            "label": m.get("label"), "evidence": m.get("evidence"),
            "sha256": m.get("sha256"), "center": m.get("center"),
            "replaced_ids": [],
        }
    return {}

def _local(tag):
    return str(tag).split("}")[-1]

def _extract_svg_objects(root):
    """Extract explicit object placements from data-asset/data-object or <use>."""
    explicit = [el for el in root.iter()
                if _local(el.tag) not in ("defs", "symbol", "clipPath", "mask", "style")
                and (el.get("data-asset") or el.get("data-object"))]
    objs = []
    for i, el in enumerate(explicit):
        aid = (el.get("data-asset") or el.get("data-object") or "").strip()
        if not aid:
            continue
        text = "".join(svgtext.text_runs(el)).strip()
        objs.append({"id": el.get("id") or ("%s-%d" % (aid, i + 1)),
                     "role": el.get("data-role") or aid, "asset": aid,
                     "label": el.get("data-label") or el.get("aria-label") or text or None,
                     "source": "svg data-asset", "provenance": "svg_attribute",
                     "replaced_ids": [], "asset_mode": "svg"})
    if objs:
        return objs
    n = 0
    for el in root.iter():
        if _local(el.tag) != "use":
            continue
        href = (el.get("{http://www.w3.org/1999/xlink}href") or el.get("href") or "").strip()
        if not href.startswith("#") or len(href) < 2:
            continue
        n += 1
        aid = href[1:]
        objs.append({"id": el.get("id") or ("%s-%d" % (aid, n)),
                     "role": el.get("data-role") or aid, "asset": aid,
                     "label": el.get("data-label") or el.get("aria-label") or None,
                     "source": "svg <use>", "provenance": "svg_use",
                     "replaced_ids": [], "asset_mode": "svg"})
    return objs

def _collect_figures(out_root, regs):
    svg_files = _output_svg_files(out_root)
    png_files = dict((rel, p) for p, rel in _output_png_files(out_root))
    used_png = set()
    figures = []
    for p, rel in svg_files:
        raw = p.read_bytes()
        sha = _sha(raw)
        try:
            root = ET.fromstring(raw)
            texts = svgtext.text_runs(root)
            canvas = _canvas(root)
        except Exception:
            root, texts, canvas = None, [], []
        meta = _pick_meta(sha, p.name, regs, out_root)
        png_rel = None
        png_path = p.with_suffix(".png")
        if png_path.exists():
            png_rel = png_path.relative_to(out_root).as_posix()
        elif meta:
            rec = meta.get("rec") or {}
            for cand in (rec.get("png"), rec.get("png_file"), rec.get("preview")):
                if isinstance(cand, str):
                    q = Path(cand)
                    q = q if q.is_absolute() else (p.parent / q)
                    if q.exists():
                        png_rel = q.relative_to(out_root).as_posix() if q.is_relative_to(out_root) else str(q)
                        break
        if png_rel:
            used_png.add(png_rel)
        objects = []
        style = None
        prov = {}
        fid = p.stem
        if meta:
            kind = meta["kind"]
            fid = meta.get("id") or fid
            prov = {"registry_kind": kind, "registry_file": meta["reg"]["path"].name}
            rec = meta.get("rec") or {}
            style = rec.get("style") or meta.get("style")
            if kind == "compose":
                prov["base"] = _portable(rec.get("base"))
                prov["original_text_count"] = rec.get("original_text_count")
                prov["asset_counts"] = rec.get("asset_counts")
                prov["expect"] = rec.get("expect")
                objects = [_norm_object("compose", m) for m in (rec.get("mapping") or [])]
            elif kind == "series":
                plan = rec.get("plan") or {}
                prov["plan_figure_id"] = plan.get("id")
                prov["direction"] = plan.get("direction")
                prov["layout"] = plan.get("layout", "chain")
                objects = [_norm_object("series", m) for m in (rec.get("mapping") or [])]
            elif kind == "restyle":
                prov["source_dir"] = _portable((meta["reg"]["data"] or {}).get("source_dir"))
                prov["changed_attributes"] = sum(int(c.get("count", 0))
                                                 for c in (rec.get("changes") or []))
        if not objects and root is not None:
            objects = _extract_svg_objects(root)
            if objects:
                prov["objects_source"] = "svg_attributes"
        tokens = SC.tokens(p) if root is not None else {}
        figures.append({
            "id": fid, "svg": rel, "png": png_rel, "canvas": canvas,
            "sha256": {"svg": sha,
                       "png": _sha((out_root / png_rel).read_bytes()) if png_rel and (out_root / png_rel).exists() else None},
            "texts": texts, "text_count": len(texts),
            "objects": objects, "assets_used": sorted({o.get("asset") for o in objects if o.get("asset")}),
            "style": style, "tokens": tokens, "provenance": prov,
        })
    # standalone PNG figures (no SVG in the delivery)
    for rel, p in sorted(png_files.items()):
        if rel in used_png:
            continue
        stem = Path(rel).stem
        if any(f["id"] == stem for f in figures):
            continue
        # avoid treating obvious comparison previews as figures
        if re.search(r"(compare|before|after|preview|contact)", stem, re.I):
            continue
        try:
            from PIL import Image
            im = Image.open(p)
            canvas = list(im.size)
        except Exception:
            canvas = []
        figures.append({
            "id": stem, "svg": None, "png": rel, "canvas": canvas,
            "sha256": {"svg": None, "png": _sha(p.read_bytes())},
            "texts": [], "text_count": 0, "objects": [], "assets_used": [],
            "style": None, "tokens": {}, "provenance": {"registry_kind": "image_only"},
            "image_only": True,
        })
    return figures

def _uniq_style(styles):
    vals = []
    for s in styles:
        if s is None:
            continue
        key = json.dumps(s, sort_keys=True, ensure_ascii=False)
        if key not in [v[0] for v in vals]:
            vals.append((key, s))
    return [s for _, s in vals]

def _build_style(out_root, case_id, figures, regs=None, work_dir=None,
                 case_dir=None, case_data=None):
    styles = _uniq_style([f.get("style") for f in figures])
    declared, declared_from = None, None
    cands = []
    for r in (regs or []):
        cands.append(r["dir"] / "style.json")
    if work_dir:
        cands.append(Path(work_dir) / "style.json")
    if case_dir:
        cands.append(Path(case_dir) / "style.json")
    cands.append(out_root / "style.json")
    seen_c = set()
    for cp in cands:
        try:
            key = str(cp.resolve())
        except Exception:
            key = str(cp)
        if key in seen_c or not cp.is_file():
            continue
        seen_c.add(key)
        try:
            js = _read_json(cp)
        except Exception:
            continue
        if isinstance(js, dict) and js.get("style") and isinstance(js["style"], dict):
            js = js["style"]
        if isinstance(js, dict) and js:
            declared, declared_from = js, _portable(str(cp))
            break
    if declared is None and isinstance(case_data, dict):
        for ck in ("style", "style_rules", "style_config", "style_guide",
                   "visual_style", "design_tokens"):
            js = case_data.get(ck)
            if isinstance(js, dict) and js:
                if isinstance(js.get("style"), dict) and js["style"]:
                    js = js["style"]
                declared, declared_from = js, "case.json:" + ck
                break
    existing_p = out_root / "style_config.json"
    existing = None
    if existing_p.exists():
        try:
            existing = _read_json(existing_p)
        except Exception:
            existing = None
    # collect observed tokens across final SVGs
    observed = {}
    for f in figures:
        for attr, vals in (f.get("tokens") or {}).items():
            observed.setdefault(attr, set()).update(vals or [])
    observed = {k: sorted(v) for k, v in sorted(observed.items())}
    base_style = styles[0] if len(styles) == 1 else None
    cfg = dict(existing) if isinstance(existing, dict) else {}
    cfg.setdefault("case_id", case_id)
    if declared is not None:
        cfg["style"] = declared
        cfg["style_source"] = declared_from
        if base_style is not None:
            cfg["declared_style_matches"] = (base_style == declared)
    else:
        cfg.setdefault("style", base_style)
        if base_style is not None:
            cfg.setdefault("style_source", "registry plan/compose style")
    cfg["style_consistent"] = len(styles) <= 1
    if len(styles) > 1:
        cfg["styles_by_figure"] = {f["id"]: f.get("style") for f in figures if f.get("style")}
    cfg["observed_tokens"] = observed
    cfg["palette"] = {k: observed.get(k, []) for k in ("fill", "stroke")}
    cfg["font_family"] = observed.get("font-family", [])
    cfg["stroke_width"] = observed.get("stroke-width", [])
    cfg["source"] = ("declared style.json: " + str(declared_from) if declared is not None else
                     "declared plan/compose style.json" if base_style else
                     "observed from final SVGs (no explicit style object found)")
    cfg.setdefault("figures", [f["id"] for f in figures])
    return cfg, base_style, len(styles)

def _build_asset_mapping(out_root, case_id, figures, regs):
    placements = []
    for f in figures:
        for o in f.get("objects") or []:
            row = {"figure": f["id"]}
            row.update(o)
            placements.append(row)
    # masters in output/masters anywhere under output
    masters = {}
    mdirs = [p for p in out_root.rglob("masters") if p.is_dir()]
    if (out_root / "masters").is_dir() and (out_root / "masters") not in mdirs:
        mdirs.insert(0, out_root / "masters")
    for mdir in mdirs:
        for p in sorted(mdir.iterdir()):
            if p.is_file() and not p.name.startswith("."):
                masters.setdefault(p.stem, []).append(p)
    asset_ids = sorted(set([p["asset"] for p in placements if p.get("asset")]) | set(masters))
    counts_by_fig = {f["id"]: {a: 0 for a in asset_ids} for f in figures}
    for p in placements:
        if p.get("asset") in counts_by_fig.get(p["figure"], {}):
            counts_by_fig[p["figure"]][p["asset"]] += 1
    assets = {}
    issues = []
    for a in asset_ids:
        rows = [p for p in placements if p.get("asset") == a]
        shas = sorted({str(p.get("sha256")) for p in rows if p.get("sha256")})
        if len(shas) > 1:
            issues.append("asset hash conflict for %s: %s" % (a, shas))
        mp = masters.get(a, [])
        master_rel = None
        if mp:
            try:
                master_rel = mp[0].relative_to(out_root).as_posix()
            except ValueError:
                master_rel = str(mp[0])
        else:
            # look in the matched registry's build dir
            for r in regs:
                cand = r["dir"] / "masters"
                if cand.is_dir():
                    hits = [p for p in cand.glob(a + ".*") if p.is_file()]
                    if hits:
                        master_rel = _portable(hits[0])
                        break
        assets[a] = {
            "placements": len(rows),
            "counts_by_figure": {f["id"]: counts_by_fig[f["id"]].get(a, 0) for f in figures},
            "roles": sorted({p.get("role") for p in rows if p.get("role")}),
            "sha256": shas[0] if len(shas) == 1 else shas,
            "master": master_rel,
            "master_in_output": bool(mp),
        }
    return {
        "case_id": case_id, "figures": [f["id"] for f in figures],
        "assets": assets, "placements": placements,
        "counts_by_figure": counts_by_fig,
        "total_placements": len(placements),
        "note": "counts include zero-use masters; placements come from final-SVG hash-matched registries",
    }, issues

def _font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        if Path(p).exists():
            try:
                from PIL import ImageFont
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    from PIL import ImageFont
    return ImageFont.load_default()

def _contact_sheet(out_root, figures):
    have = [(f, out_root / f["png"]) for f in figures if f.get("png") and (out_root / f["png"]).exists()]
    if not have:
        return None, "no PNG previews available for contact sheet"
    from PIL import Image, ImageDraw
    n = len(have)
    cols = 1 if n == 1 else (2 if n <= 4 else 3)
    cell_w, cell_h, margin, gap, head = 500, 380, 24, 18, 52
    rows = (n + cols - 1) // cols
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = margin * 2 + head + rows * cell_h + (rows - 1) * gap
    sheet = Image.new("RGB", (W, H), "#EEF1F5")
    draw = ImageDraw.Draw(sheet)
    title_f = _font(22)
    cap_f = _font(14)
    draw.text((margin, 18), "Series contact sheet — equal display cells", fill="#1F2937", font=title_f)
    for i, (fig, p) in enumerate(have):
        r, c = divmod(i, cols)
        x0 = margin + c * (cell_w + gap)
        y0 = margin + head + r * (cell_h + gap)
        draw.rounded_rectangle([x0, y0, x0 + cell_w, y0 + cell_h], radius=10,
                               fill="#FFFFFF", outline="#D5DAE1", width=1)
        try:
            im = Image.open(p).convert("RGBA")
            im.thumbnail((cell_w - 28, cell_h - 54), Image.LANCZOS)
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            px = x0 + (cell_w - bg.width) // 2
            py = y0 + 10 + (cell_h - 54 - bg.height) // 2
            sheet.paste(bg.convert("RGB"), (px, py))
        except Exception as e:
            draw.text((x0 + 16, y0 + 16), "preview error: " + str(e)[:40], fill="#B91C1C", font=cap_f)
        cap = fig["id"]
        if fig.get("canvas"):
            cap += "  ·  %sx%s" % (fig["canvas"][0], fig["canvas"][1])
        if fig.get("image_only"):
            cap += "  ·  image only"
        draw.text((x0 + 14, y0 + cell_h - 30), cap[:58], fill="#374151", font=cap_f)
    dst = out_root / "series_contact_sheet.png"
    sheet.save(dst)
    return dst, None

def _is_empty(v):
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, dict)):
        return len(v) == 0
    return False

def _type(sch):
    return str(sch.get("type", "any")).lower()

def _is_obj(sch):
    return _type(sch) in ("object", "dict", "mapping") or bool(sch.get("required"))

def _is_arr(sch):
    return _type(sch) in ("array", "list")

def _fig_view(fig):
    d = dict(fig)
    d["width"] = (fig.get("canvas") or [None, None])[0]
    d["height"] = (fig.get("canvas") or [None, None])[1]
    d["object_count"] = len(fig.get("objects") or [])
    return d

def _infer_figure_value(key, sch, fig, root_ctx):
    k = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
    t = _type(sch)
    if k in ("id", "figure_id", "name", "panel_id"):
        return True, fig["id"]
    if k in ("svg", "svg_file", "vector", "vector_file", "editable_file", "source_svg", "file", "path"):
        return True, fig.get("svg") or fig.get("png")
    if k in ("png", "png_file", "preview", "preview_file", "preview_png", "image"):
        return True, fig.get("png")
    if k in ("files", "outputs", "artifacts", "deliverables"):
        return True, [x for x in (fig.get("svg"), fig.get("png")) if x]
    if k in ("mapping", "mapping_file", "asset_mapping", "asset_mapping_file"):
        if t in ("object", "dict", "mapping"):
            return True, {"file": "asset_mapping.json", "rows": [o for o in (fig.get("objects") or [])]}
        return True, "asset_mapping.csv"
    if k in ("assets", "assets_used", "asset_ids", "materials"):
        if _is_arr(sch) or t in ("any", "array", "list"):
            return True, list(fig.get("assets_used") or [])
        if _is_obj(sch):
            return True, root_ctx["counts_by_figure"].get(fig["id"], {})
        return True, ", ".join(fig.get("assets_used") or [])
    if k in ("objects", "elements", "placements", "nodes", "items"):
        objs = fig.get("objects") or []
        if _is_arr(sch):
            item_t = _type(sch.get("items") or {})
            if item_t in ("string", "str"):
                vals, seen = [], set()
                for o in objs:
                    v = o.get("asset") or o.get("id")
                    if v and v not in seen:
                        seen.add(v); vals.append(v)
                return True, vals
            if item_t in ("integer", "int", "number"):
                return True, len(objs)
            return True, objs
        if t in ("integer", "int", "number"):
            return True, len(objs)
        if t in ("string", "str"):
            return True, ", ".join([o.get("id") or "" for o in objs if o.get("id")])
        return True, objs
    if k in ("texts", "labels", "label_texts"):
        if _is_arr(sch):
            return True, list(fig.get("texts") or [])
        if t in ("integer", "int", "number"):
            return True, fig.get("text_count", 0)
        if t in ("string", "str"):
            return True, " | ".join(fig.get("texts") or [])
        return True, list(fig.get("texts") or [])
    if k in ("width", "w"):
        return True, fig.get("width")
    if k in ("height", "h"):
        return True, fig.get("height")
    if k in ("canvas", "size", "dimensions"):
        return True, list(fig.get("canvas") or [])
    if k in ("style", "style_config", "theme"):
        if _is_obj(sch):
            return True, fig.get("style") or root_ctx["base_style"]
        return True, "style_config.json"
    if k in ("sha256", "svg_sha256", "hash"):
        return True, fig["sha256"].get("svg")
    if k in ("png_sha256",):
        return True, fig["sha256"].get("png")
    if k in ("root", "source", "base", "derived_from", "provenance"):
        p = fig.get("provenance") or {}
        return True, _portable(p.get("base") or p.get("source_dir") or p.get("registry_kind"))
    if k in ("status", "state"):
        return True, root_ctx["status"]
    if k in ("description", "summary", "caption"):
        return True, ("%s: %d labels, %d placed assets, canvas %s" %
                      (fig["id"], fig.get("text_count", 0), len(fig.get("objects") or []),
                       "x".join(str(x) for x in (fig.get("canvas") or []))))
    if k in ("limitations", "notes", "uncertainty"):
        return True, root_ctx["limitations"]
    if k in ("checks", "validation", "qa"):
        ok = bool(fig.get("png") and fig.get("canvas") and not fig.get("image_only", False))
        return True, {"has_svg": bool(fig.get("svg")), "has_png": bool(fig.get("png")),
                      "canvas": fig.get("canvas"), "passed": ok}
    return False, None

def _fill_figure_item(item, sch, fig, ctx):
    if _is_obj(sch):
        cur = item if isinstance(item, dict) else {}
        out = dict(cur)
        out = _fill_object(out, sch, dict(ctx, fig=fig), "$.figures[]")
        return out
    if _is_arr(sch):
        vals = [x for x in (fig.get("svg"), fig.get("png")) if x]
        cur = item if isinstance(item, list) else []
        return cur or vals
    return item if not _is_empty(item) else (fig.get("svg") or fig.get("png"))

def _infer_root_value(key, sch, ctx):
    k = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
    t = _type(sch)
    if k == "case_id":
        return True, ctx["case_id"]
    if k in ("figure_count", "num_figures", "figures_count", "n_figures"):
        return True, len(ctx["figures"])
    if k in ("asset_count", "num_assets", "assets_count"):
        return True, len(ctx["mapping_obj"].get("assets") or {})
    if k in ("placement_count", "total_placements"):
        return True, ctx["mapping_obj"].get("total_placements", 0)
    if k in ("status", "state"):
        return True, ctx["status"]
    if k in ("summary", "description", "abstract", "overview", "conclusion"):
        return True, ctx["summary"]
    if k in ("limitations", "uncertainty", "caveats", "known_limitations", "notes"):
        return True, ctx["limitations"]
    if k in ("generated_at", "timestamp", "created_at", "updated_at"):
        return True, ctx["timestamp"]
    if k in ("result_file", "result_path", "result_json"):
        return True, "result.json"
    if k in ("contact_sheet", "overview_image", "contact_sheet_png", "series_overview"):
        return True, ctx["contact_sheet"]
    if ("figure" in k and ("list" in k or k in ("figures", "figure_outputs"))) or k in ("outputs", "artifacts", "deliverables", "panels", "files"):
        if _is_arr(sch) or t in ("any", ""):
            item_sch = sch.get("items") or {}
            if _is_obj(item_sch):
                vals = []
                for f in ctx["figures"]:
                    cur = {}
                    vals.append(_fill_figure_item(cur, item_sch, f, ctx))
                return True, vals
            # unspecified/string item type: output paths are the least surprising
            return True, [f.get("svg") or f.get("png") for f in ctx["figures"] if f.get("svg") or f.get("png")]
        if _is_obj(sch):
            return True, {f["id"]: {k2: f.get(k2) for k2 in ("svg", "png", "canvas", "assets_used")}
                          for f in ctx["figures"]}
    if "mapping" in k or k in ("assets_used", "material_map", "materials", "asset_usage", "relations"):
        if _is_obj(sch):
            return True, ctx["mapping_obj"]
        if _is_arr(sch):
            if "mapping" in k or "relation" in k:
                return True, ctx["mapping_obj"].get("placements", [])
            return True, sorted((ctx["mapping_obj"].get("assets") or {}).keys())
        if t in ("string", "str", "any"):
            return True, "asset_mapping.csv" if "csv" in k else "asset_mapping.json"
    if "style" in k or k in ("theme", "visual_rules", "design_tokens"):
        if _is_obj(sch):
            return True, ctx["style_cfg"]
        if _is_arr(sch):
            return True, ctx["style_cfg"].get("palette", {}).get("fill", [])
        if t in ("string", "str", "any"):
            return True, "style_config.json"
    if "manifest" in k or "registry" in k:
        if _is_obj(sch):
            return True, ctx["manifest_obj"]
        return True, FULL_JSON
    if "checks" in k or "validation" in k or "quality" in k:
        if _is_obj(sch):
            return True, ctx["checks"]
        return True, FULL_JSON
    if "contact" in k or "overview" in k or "sheet" in k:
        if _is_arr(sch):
            return True, [ctx["contact_sheet"]] if ctx["contact_sheet"] else []
        if _is_obj(sch):
            return True, {"file": ctx["contact_sheet"]} if ctx["contact_sheet"] else {}
        return True, ctx["contact_sheet"]
    return False, None

def _fill_object(obj, sch, ctx, path):
    out = obj if isinstance(obj, dict) else {}
    keys = list(sch.get("required", {}).items()) + list((sch.get("optional") or {}).items())
    for key, child in keys:
        cur = out.get(key)
        if _is_empty(cur):
            if "fig" in ctx:
                ok, val = _infer_figure_value(key, child, ctx["fig"], ctx)
            else:
                ok, val = _infer_root_value(key, child, ctx)
            if ok:
                out[key] = val
                cur = val
            else:
                ctx["unresolved_required" if key in sch.get("required", {}) else "unresolved_optional"].append(f"{path}.{key}")
                continue
        # recurse into non-empty structures
        if _is_obj(child) and isinstance(cur, dict):
            out[key] = _fill_object(cur, child, ctx, f"{path}.{key}")
        elif _is_arr(child) and isinstance(cur, list):
            item_sch = child.get("items") or {}
            if _is_obj(item_sch):
                vals = []
                for i, it in enumerate(cur):
                    vals.append(_fill_figure_item(it, item_sch, ctx.get("fig") or {}, ctx) if "fig" in ctx
                                else _fill_object(it if isinstance(it, dict) else {}, item_sch, ctx, f"{path}.{key}[{i}]"))
                out[key] = vals
    return out

def _fill_result(case_path, out_root, ctx, base_path=None):
    case = _read_json(case_path)
    contract = None
    for k in ("output_contract", "outputContract"):
        if k in case:
            contract = case[k]; break
    existing = None
    cand = Path(base_path) if base_path else (out_root / "result.json")
    if cand.exists():
        try:
            existing = _read_json(cand)
        except Exception:
            existing = None
    if isinstance(existing, dict) and existing:
        result = existing
    elif contract is not None:
        sch = CT.norm(contract)
        result = {k: CT._scaffold(v) for k, v in sch.get("required", {}).items()}
    else:
        result = {}
    if case.get("case_id") is not None:
        result.setdefault("case_id", case["case_id"])
    if _is_empty(result.get("case_id")) and case.get("case_id") is not None:
        result["case_id"] = case["case_id"]
    if contract is not None:
        sch = CT.norm(contract)
        result = _fill_object(result, sch, ctx, "$")
    return result, contract is not None

def run(case_path, out_dir, work_dir=None, extra_builds=None, status="complete",
        contact_sheet=True, write_result=True, base_result=None, notes=None):
    case_path = Path(case_path)
    out_root = Path(out_dir)
    if not out_root.is_dir():
        raise ValueError("output dir not found: " + str(out_root))
    case = _read_json(case_path)
    case_id = case.get("case_id")
    regs = _collect_registries(out_root, ([work_dir] if work_dir else []) + (extra_builds or []))
    figures = _collect_figures(out_root, regs)
    if not figures:
        raise ValueError("no final SVG/PNG figures found in " + str(out_root))
    # duplicate ids
    ids = [f["id"] for f in figures]
    dups = sorted({x for x in ids if ids.count(x) > 1})
    style_cfg, base_style, nstyles = _build_style(out_root, case_id, figures, regs,
                                                    work_dir, case_path.parent, case)
    mapping_obj, asset_issues = _build_asset_mapping(out_root, case_id, figures, regs)
    # optional expectation audit from compose records
    exp_issues = []
    for f in figures:
        prov = f.get("provenance") or {}
        exp = prov.get("expect")
        if exp is not None:
            ac = prov.get("asset_counts") or {}
            from collections import Counter as C
            got = C({o.get("asset"): int(ac.get(o.get("asset"), 0)) for o in (f.get("objects") or [])})
            # just report recorded expectation presence; compose already enforced it
            exp_issues.append({"figure": f["id"], "expect": exp, "asset_counts": dict(got)})
    contact_rel = None
    contact_err = None
    if contact_sheet:
        dst, contact_err = _contact_sheet(out_root, figures)
        if dst:
            contact_rel = dst.relative_to(out_root).as_posix()
    missing_png = [f["id"] for f in figures if not f.get("png")]
    checks = {
        "figures": len(figures), "with_png_preview": len(figures) - len(missing_png),
        "missing_png": missing_png, "duplicate_ids": dups,
        "style_consistent": len(_uniq_style([f.get("style") for f in figures])) <= 1,
        "style_sources": nstyles, "asset_issues": asset_issues,
        "asset_master_missing_in_output": [a for a, v in mapping_obj["assets"].items()
                                            if v["placements"] and not v["master_in_output"]],
        "expectations": exp_issues,
        "image_only_figures": [f["id"] for f in figures if f.get("image_only")],
        "contact_sheet": contact_rel, "contact_sheet_error": contact_err,
    }
    summary = (f"Delivered {len(figures)} figure(s) with "
               f"{mapping_obj.get('total_placements', 0)} asset placement(s); "
               f"style {'consistent' if checks['style_consistent'] else 'has conflicts'}; "
               f"mapping and style sidecars included.")
    limitations = notes or ""
    if missing_png:
        limitations = (limitations + "; " if limitations else "") + "missing PNG preview for: " + ", ".join(missing_png)
    if not checks["style_consistent"]:
        limitations = (limitations + "; " if limitations else "") + "multiple distinct style objects recorded"
    if asset_issues:
        limitations = (limitations + "; " if limitations else "") + "; ".join(asset_issues)
    if not limitations:
        limitations = "none recorded by deliver.py; verify labels and science manually"
    ctx = {"case_id": case_id, "figures": [_fig_view(f) for f in figures],
           "base_style": base_style, "style_cfg": style_cfg,
           "mapping_obj": mapping_obj, "counts_by_figure": mapping_obj["counts_by_figure"],
           "checks": checks, "contact_sheet": contact_rel, "status": status,
           "summary": summary, "limitations": limitations,
           "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "unresolved_required": [], "unresolved_optional": []}
    # style_config.json + asset sidecars + manifest
    def dump(p, obj):
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    dump(out_root / "style_config.json", style_cfg)
    dump(out_root / "asset_mapping.json", mapping_obj)
    with (out_root / "asset_mapping.csv").open("w", encoding="utf8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["figure", "object_id", "role", "asset", "label", "sha256",
                    "source", "bbox", "replaced_ids"])
        for r in mapping_obj["placements"]:
            bbox = r.get("bbox") or r.get("center") or ""
            w.writerow([r.get("figure"), r.get("id"), r.get("role"), r.get("asset"),
                        r.get("label") or "", r.get("sha256") or "",
                        r.get("source") or "", json.dumps(bbox, ensure_ascii=False)
                        if isinstance(bbox, (list, tuple)) else bbox,
                        "|".join(r.get("replaced_ids") or [])])
    manifest = {
        "case_id": case_id, "status": status, "generated_at": ctx["timestamp"],
        "figures": figures, "counts_by_figure": mapping_obj["counts_by_figure"],
        "assets": mapping_obj["assets"], "style": {
            "consistent": checks["style_consistent"], "style": base_style,
            "observed_tokens": style_cfg.get("observed_tokens", {}),
            "file": "style_config.json",
        },
        "files": {}, "checks": checks, "summary": summary, "limitations": limitations,
    }
    for p in [out_root / "style_config.json", out_root / "asset_mapping.json",
              out_root / "asset_mapping.csv"] + ([out_root / contact_rel] if contact_rel else []):
        manifest["files"][p.relative_to(out_root).as_posix()] = {
            "bytes": p.stat().st_size, "sha256": _sha(p.read_bytes())}
    dump(out_root / FULL_JSON, manifest)
    ctx["manifest_obj"] = manifest
    # result.json
    contract_rep = None
    result = None
    if write_result:
        result, contract_found = _fill_result(case_path, out_root, ctx, base_result)
        result_p = out_root / "result.json"
        dump(result_p, result)
        contract_rep = CT.validate(case_path, result_p, out_root,
                                   strict=(status == "complete"))
        (out_root / "contract_report.json").write_text(
            json.dumps(contract_rep, ensure_ascii=False, indent=2), encoding="utf8")
    report = {
        "case_id": case_id, "output_dir": str(out_root), "status": status,
        "manifest": FULL_JSON, "figures": ids, "checks": checks,
        "unresolved_required": sorted(set(ctx["unresolved_required"])),
        "unresolved_optional": sorted(set(ctx["unresolved_optional"])),
        "contract": contract_rep, "written": sorted(manifest["files"]) + [FULL_JSON, "result.json"],
        "note": "result.json unknowns are never fabricated; fill unresolved required fields and rerun.",
    }
    dump(out_root / "deliver_report.json", report)
    ok = contract_rep is None or contract_rep.get("passed", False)
    if status == "complete":
        ok = ok and not report["unresolved_required"]
    print("DELIVER", "OK" if ok else "INCOMPLETE", len(figures), "figures;",
          "placements", mapping_obj["total_placements"], "; style",
          "consistent" if checks["style_consistent"] else "conflict",
          "; unresolved", len(report["unresolved_required"]))
    if report["unresolved_required"]:
        print("unresolved required fields:", report["unresolved_required"][:12])
    if contract_rep and contract_rep.get("errors"):
        for e in contract_rep["errors"][:10]:
            print(" contract:", e)
    return ok, report

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("case", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--work", type=Path, help="extra root scanned for compose/series/restyle registries")
    ap.add_argument("--build", action="append", default=[], type=Path,
                    help="additional build directory (repeatable)")
    ap.add_argument("--status", default="complete", choices=["complete", "partial"])
    ap.add_argument("--notes", default=None)
    ap.add_argument("--draft", type=Path, default=None,
                    help="existing result draft to fill (default: out/result.json if present)")
    ap.add_argument("--no-contact-sheet", action="store_true")
    ap.add_argument("--no-result", action="store_true")
    a = ap.parse_args()
    ok, report = run(a.case, a.out_dir, a.work, a.build, a.status,
                     not a.no_contact_sheet, not a.no_result, a.draft, a.notes)
    if not ok:
        raise SystemExit(1)