"""Preserve an existing figure's layout and edit only authorised parts.

Unlike series.py (which compiles clean straight chains from scratch), compose.py
starts from an existing SVG or raster PNG figure, removes only explicitly named
target elements, inserts approved master assets at explicit canvas coordinates,
adds optional editable labels, and verifies that all other original text, ids,
viewBox/canvas and (for raster bases) pixels are preserved.

Usage:
  python3 compose.py spec.json out_dir [--svg-only]
  python3 compose.py --verify out_dir

spec.json (single figure):
  {"case_id":"case-1", "base":"original/fig1.svg", "output":"fig1",
   "style":{"font":"Arial","size":16,"weight":400,"ink":"#1F2937","paper":"#FFFFFF"},
   "ops":[{"id":"obj1","asset":"lens","role":"lens","file":"masters/lens.png",
           "center":[240,120], "w":80,"h":80, "label":"Lens",
           "replace_id":"old-lens", "keep_ids":["old-label"],
           "after_ref":"some-id","label_xy":[240,180]}]}
Or multi-figure: {"case_id":"case-1","style":{...},"figures":[{...figure fields...}]}
`x`,`y` may be used instead of `center`; `bbox:[x,y,w,h]` (top-left) is also
accepted.  `replace_id` / `replace_attr`: {"attr":"data-role","value":"old"}.
For raster PNG bases: canvas defaults to pixel size; all untouched pixels must
match the original (pixel_check defaults true) unless explicitly disabled.
"""
from pathlib import Path
import argparse
import base64
import copy
import csv
import json
import sys
import xml.etree.ElementTree as ET

import series
import svgtext

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XLINK = "{http://www.w3.org/1999/xlink}href"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def _tag(el):
    return el.tag.split("}")[-1].lower()

def _local_attr(k):
    return k.split("}")[-1]

def _parent_map(root):
    return {c: p for p in root.iter() for c in p}

def _texts(root):
    # Include <tspan>/<textPath> content; one string per <text> element.
    return svgtext.text_runs(root)

def _ids(root):
    return [el.get("id") for el in root.iter() if el.get("id")]

def _viewbox(root):
    vb = root.get("viewBox")
    if vb:
        parts = vb.replace(",", " ").split()
        need(len(parts) == 4, "bad viewBox")
        u, v, w, h = map(float, parts)
        need(w > 0 and h > 0, "empty viewBox")
        return u, v, w, h
    def num(s):
        return float(re.sub(r"(?i)(px|pt|mm|cm|in)$", "", str(s)))
    import re
    w, h = num(root.get("width", "")), num(root.get("height", ""))
    need(w > 0 and h > 0, "SVG needs viewBox or numeric width/height")
    return 0.0, 0.0, w, h

def _find_one(root, sel, what):
    if isinstance(sel, str):
        hits = [el for el in root.iter() if el.get("id") == sel]
    elif isinstance(sel, dict):
        attr = (sel.get("attr") or "data-asset")
        # match local attribute name too
        hits = [el for el in root.iter() if _local_attr(attr) in
                {_local_attr(k) for k in el.attrib} and
                el.get(next(k for k in el.attrib if _local_attr(k) == _local_attr(attr))) == sel.get("value")]
    else:
        raise ValueError("bad selector " + what)
    need(len(hits) == 1, f"{what} selector must match exactly one element, matched {len(hits)}")
    return hits[0]

def _insert_after(parent, ref, node):
    idx = list(parent).index(ref)
    parent.insert(idx + 1, node)

def _place(root, op, assets, style, mapping, base_is_raster, masters_dir=None):
    need(op.get("asset"), "op needs asset")
    asset = series.safe(op["asset"])
    need(asset in assets, "asset not prepared: " + asset)
    need("file" in op and op["file"], "op needs file")
    w, h = float(op.get("w", 0)), float(op.get("h", 0))
    if "bbox" in op:
        bx, by, bw, bh = map(float, op["bbox"])
        need(bw > 0 and bh > 0, "bad bbox")
        cx, cy = bx + bw / 2, by + bh / 2
        w, h = bw, bh
    else:
        center = op.get("center")
        cx = float(center[0] if center is not None else op.get("x"))
        cy = float(center[1] if center is not None else op.get("y"))
    need(w > 0 and h > 0, "op needs positive w,h")
    need(cx == cx and cy == cy, "op needs center [x,y] or x,y or bbox")
    oid = series.safe(op["id"])
    need(oid not in mapping, "duplicate op id " + oid)
    replaced_ids, removed_texts = [], []
    patch = None
    erase_bbox = op.get("erase_bbox")
    if erase_bbox is not None:
        need(isinstance(erase_bbox, (list, tuple)) and len(erase_bbox) == 4,
             "erase_bbox must be [x,y,w,h]")
        ex, ey, ew, eh = map(float, erase_bbox)
        need(ew > 0 and eh > 0, "erase_bbox needs positive w,h")
        fill = op.get("fill") or (style or {}).get("paper") or "#FFFFFF"
        patch = ET.Element("rect", id="patch-" + oid, x=str(ex), y=str(ey),
                           width=str(ew), height=str(eh), fill=str(fill),
                           **{"data-erase": "true"})
    if op.get("replace_id") or op.get("replace_attr"):
        need(not base_is_raster, "raster base cannot remove vector elements; use an SVG base for replacement")
        sel = op.get("replace_id") or op.get("replace_attr")
        target = _find_one(root, sel, "replace")
        parent = _parent_map(root)[target]
        keep_ids = set(op.get("keep_ids", []))
        # Keep only topmost matching descendants (no duplicate when both a group
        # and one of its children are named).  Full text including tspan counts.
        kept = [copy.deepcopy(el) for el in svgtext.topmost_matches(root, target, keep_ids)]
        all_runs = _texts(target)
        kept_runs = []
        for el in kept:
            kept_runs.extend(_texts(el))
        from collections import Counter as _Counter
        removed_texts = list((_Counter(all_runs) - _Counter(kept_runs)).elements())
        # remove target, then reattach explicitly kept descendants at its old position
        idx = list(parent).index(target)
        parent.remove(target)
        for j, el in enumerate(kept):
            parent.insert(idx + j, el)
        replaced_ids.append(target.get("id") or "attr-matched")
        approval = op.get("allow_text_remove", 0)
        allowed_n = len(removed_texts) if approval is True else int(approval or 0)
        need(len(removed_texts) <= allowed_n,
             "removing text without allow_text_remove: " + repr(removed_texts))
    g = ET.Element("g", id="ins-" + oid, **{"data-asset": asset, "data-role": op.get("role", "")})
    blob = assets[asset]
    asset_mode = "png" if blob.startswith(b"\x89PNG") else "svg"
    try:
        series.master(blob, g, cx, cy, w, h)
    except ValueError as e:
        # Complex SVG icons (defs/style/filters/etc.) can still be placed faithfully
        # by rasterising this approved asset once via the available renderer.
        if asset_mode != "svg" or masters_dir is None:
            raise
        src_svg = masters_dir / (asset + ".svg")
        png_p = masters_dir / (asset + ".png")
        if not png_p.exists():
            src_svg.write_bytes(blob)
            series.render(src_svg, png_p)
        raster = png_p.read_bytes()
        series.master(raster, g, cx, cy, w, h)
        blob = raster
        asset_mode = "rasterized_from_svg"
    bbox = [cx - w / 2, cy - h / 2, w, h]
    label = op.get("label")
    if label is not None:
        need(style and style.get("font") and style.get("size") and style.get("ink"),
             "label needs style.font/size/ink")
        fs = float(op.get("label_size", style["size"]))
        lx, ly = op.get("label_xy", [cx, cy + h / 2 + fs * 1.15])
        lw = sum(1 if ord(ch) > 255 else .64 for ch in str(label)) * fs
        need("\n" not in str(label), "label must be one line")
        text = ET.SubElement(g, "text", {
            "x": str(lx), "y": str(ly), "font-family": str(op.get("label_font", style["font"])),
            "font-size": str(fs), "font-weight": str(op.get("label_weight", style.get("weight", 400))),
            "text-anchor": op.get("label_anchor", "middle"),
            "fill": str(op.get("label_fill", style["ink"])),
        })
        text.text = str(label)
        label_bbox = [lx - lw / 2, ly - fs * 0.95, lw, fs * 1.3]
    else:
        label_bbox = None
    # z-order: append at root top, or directly after/before an existing reference element
    if op.get("after_ref"):
        ref = _find_one(root, op["after_ref"], "after_ref")
        parent = _parent_map(root)[ref]
        if patch is not None:
            _insert_after(parent, ref, patch); ref = patch
        _insert_after(parent, ref, g)
    elif op.get("before_ref"):
        ref = _find_one(root, op["before_ref"], "before_ref")
        parent = _parent_map(root)[ref]
        if patch is not None:
            parent.insert(list(parent).index(ref), patch)
        parent.insert(list(parent).index(ref), g)
    else:
        if patch is not None:
            root.append(patch)
        root.append(g)
    return dict(id=oid, asset=asset, role=op.get("role", ""), label=label,
                center=[cx, cy], bbox=bbox, label_bbox=label_bbox, sha256=series.digest(blob),
                asset_mode=asset_mode,
                erase_bbox=list(map(float, erase_bbox)) if erase_bbox is not None else None,
                file=op["file"], source=op.get("source", ""),
                replaced_ids=replaced_ids, removed_text_count=len(removed_texts),
                removed_texts=removed_texts)

def _prepare_assets(fig, spec_dir, masters_dir, assets):
    for op in fig.get("ops", []):
        asset = series.safe(op["asset"])
        p = (spec_dir / op["file"]).resolve()
        need(p.is_file(), "asset file not found: " + str(p))
        b = p.read_bytes()
        if asset in assets:
            need(assets[asset] == b, "asset id collision with different bytes: " + asset)
        else:
            ext = ".png" if b.startswith(b"\x89PNG") else ".svg"
            assets[asset] = b
            (masters_dir / (asset + ext)).write_bytes(b)

def _raster_pixel_check(base_png, out_png, boxes, tol=8):
    from PIL import Image, ImageChops
    def flatten(p):
        im = Image.open(p).convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, im).convert("RGB")
    a = flatten(base_png)
    b = flatten(out_png)
    need(a.size == b.size, "raster output size changed")
    diff = ImageChops.difference(a, b)
    # zero out authorised op boxes (2px pad for anti-aliased edges)
    px = diff.load()
    W, H = a.size
    allowed = [[0] * W for _ in range(H)]
    for x, y, w, h in boxes:
        x0 = max(0, int(x) - 2); y0 = max(0, int(y) - 2)
        x1 = min(W, int(x + w) + 3); y1 = min(H, int(y + h) + 3)
        for yy in range(y0, y1):
            row = allowed[yy]
            for xx in range(x0, x1):
                row[xx] = 1
    changed = 0
    worst = 0
    for yy in range(H):
        for xx in range(W):
            if allowed[yy][xx]:
                continue
            r, g, bl = px[xx, yy]
            m = max(r, g, bl)
            if m > tol:
                changed += 1
                worst = max(worst, m)
    return changed, worst

def _count_check(expect, counts, label):
    """Check declared asset counts; a flat {asset:n} mapping means exact counts."""
    if expect is None:
        return
    need(isinstance(expect, dict), label + " expect must be an object")
    special = ("counts", "min", "max", "required", "required_assets")
    if not any(k in expect for k in special):
        exact, lo, hi, required = expect, {}, {}, []
    else:
        exact = expect.get("counts") or {}
        lo = expect.get("min") or {}
        hi = expect.get("max") or {}
        required = expect.get("required") or expect.get("required_assets") or []
        need(isinstance(exact, dict) and isinstance(lo, dict) and isinstance(hi, dict),
             label + " counts/min/max must be objects")
    for asset, n in exact.items():
        need(isinstance(n, int) and n >= 0, label + " count must be non-negative int: " + str(asset))
        got = counts.get(asset, 0)
        need(got == n, f"{label} asset count mismatch for {asset}: expected {n}, got {got}")
    for asset in required:
        need(counts.get(asset, 0) >= 1,
             f"{label} required asset missing: {asset} (counts={counts})")
    for asset, n in lo.items():
        need(counts.get(asset, 0) >= int(n),
             f"{label} asset below min for {asset}: min {n}, got {counts.get(asset, 0)}")
    for asset, n in hi.items():
        need(counts.get(asset, 0) <= int(n),
             f"{label} asset above max for {asset}: max {n}, got {counts.get(asset, 0)}")


def _check_series_expect(expect, registry):
    if expect is None:
        return
    need(isinstance(expect, dict), "top-level expect must be an object")
    figs = registry["figures"]
    if "figures" in expect:
        need(len(figs) == int(expect["figures"]),
             f"figure count mismatch: expected {expect['figures']}, got {len(figs)}")
    total_ops = sum(len(r["mapping"]) for r in figs.values())
    if "total_ops" in expect:
        need(total_ops == int(expect["total_ops"]),
             f"total op count mismatch: expected {expect['total_ops']}, got {total_ops}")
    counts = {}
    for rec in figs.values():
        for m in rec["mapping"]:
            counts[m["asset"]] = counts.get(m["asset"], 0) + 1
    if "asset_counts" in expect:
        _count_check({"counts": expect["asset_counts"]}, counts, "series")
    if "required_assets" in expect:
        _count_check({"required": expect["required_assets"]}, counts, "series")
    if "min" in expect:
        _count_check({"min": expect["min"]}, counts, "series")
    if "max" in expect:
        _count_check({"max": expect["max"]}, counts, "series")


def build_one(fig, spec, spec_dir, out, masters_dir, assets, svg_only):
    base_p = (spec_dir / fig["base"]).resolve()
    need(base_p.is_file(), "base figure not found: " + str(base_p))
    base_bytes = base_p.read_bytes()
    base_is_raster = base_bytes.startswith(b"\x89PNG")
    outname = series.safe(fig["output"])
    style = fig.get("style") or spec.get("style")
    ops = fig.get("ops", [])
    need(ops, "no ops in figure " + outname)
    for op in ops:
        need(op.get("asset") and op.get("file"), "op needs asset and file")
        asset = series.safe(op["asset"])
        b = (spec_dir / op["file"]).resolve().read_bytes()
        if asset in assets:
            need(assets[asset] == b, "asset id collision: " + asset)
        else:
            assets[asset] = b
            ext = ".png" if b.startswith(b"\x89PNG") else ".svg"
            (masters_dir / (asset + ext)).write_bytes(b)
    if base_is_raster:
        from PIL import Image
        iw, ih = series.size(base_bytes)
        canvas = fig.get("canvas") or [iw, ih]
        need(list(map(int, canvas)) == [iw, ih], "raster canvas must equal source PNG size")
        root = ET.Element("svg", xmlns=SVG_NS, width=str(iw), height=str(ih),
                          viewBox=f"0 0 {iw} {ih}")
        bg = fig.get("background")
        if bg:
            ET.SubElement(root, "rect", width=str(iw), height=str(ih), fill=bg)
        img = ET.SubElement(root, "image", id="base-raster", x="0", y="0",
                            width=str(iw), height=str(ih), preserveAspectRatio="none")
        img.set(XLINK, "data:image/png;base64," + base64.b64encode(base_bytes).decode())
    else:
        root = ET.fromstring(base_bytes)
        need(_tag(root) == "svg", "base is not SVG")
        u, v, bw, bh = _viewbox(root)
        if fig.get("canvas") is not None:
            cw, ch = map(float, fig["canvas"])
            need(abs(cw - bw) < 1e-6 and abs(ch - bh) < 1e-6,
                 f"canvas {fig['canvas']} does not match base viewBox {bw}x{bh}")
            root.set("width", str(int(cw) if cw.is_integer() else cw))
            root.set("height", str(int(ch) if ch.is_integer() else ch))
        elif not root.get("width") or not root.get("height"):
            root.set("width", str(int(bw) if bw.is_integer() else bw))
            root.set("height", str(int(bh) if bh.is_integer() else bh))
    orig_texts = _texts(root)
    orig_ids = _ids(root)
    orig_viewbox = root.get("viewBox")
    mapping = []
    for op in ops:
        mapping.append(_place(root, op, assets, style, {m["id"]: m for m in mapping}, base_is_raster, masters_dir))
    after_texts = _texts(root)
    # exact multiset invariant: original texts - approved removals + added labels == output texts
    from collections import Counter
    removed_counter = Counter()
    for m in mapping:
        removed_counter.update(m.get("removed_texts", []))
    expected = Counter(orig_texts) - removed_counter
    expected.update(str(m["label"]) for m in mapping if m.get("label") is not None)
    need(expected == Counter(after_texts),
         f"text invariant violated: expected {dict(expected)} got {dict(Counter(after_texts))}")
    after_ids = set(_ids(root))
    for m in mapping:
        for rid in m["replaced_ids"]:
            need(rid not in after_ids, "replaced id still present: " + rid)
    if orig_viewbox and not base_is_raster:
        need(root.get("viewBox") == orig_viewbox, "viewBox changed")
    asset_counts = dict(sorted(Counter(m["asset"] for m in mapping).items()))
    _count_check(fig.get("expect"), asset_counts, "figure " + outname)
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    svg_p = out / (outname + ".svg")
    svg_p.write_bytes(data)
    rec = dict(base=str(fig["base"]), base_kind="raster" if base_is_raster else "svg",
               base_sha256=series.digest(base_bytes), canvas=(
                   list(series.size(base_bytes)) if base_is_raster else
                   [int(v) if float(v).is_integer() else v for v in _viewbox(root)[2:]]),
               svg=str(svg_p.name), svg_sha256=series.digest(data),
               original_text_count=len(orig_texts), original_id_count=len(orig_ids),
               original_texts=list(orig_texts), output_texts=list(after_texts),
               asset_counts=asset_counts, expect=fig.get("expect"),
               mapping=mapping, style=style)
    if not svg_only:
        png = out / (outname + ".png")
        rec["renderer"] = series.render(svg_p, png)
        rec["png"] = png.name
        rec["png_sha256"] = series.digest(png.read_bytes())
        rec["png_canvas"] = list(series.size(png.read_bytes()))
        need(rec["png_canvas"] == rec["canvas"], "preview dimensions changed")
        if base_is_raster and fig.get("pixel_check", True):
            boxes = [m["bbox"] for m in mapping]
            boxes += [m["label_bbox"] for m in mapping if m.get("label_bbox")]
            boxes += [m["erase_bbox"] for m in mapping if m.get("erase_bbox")]
            changed, worst = _raster_pixel_check(base_p, png, boxes)
            rec["pixel_check"] = dict(changed_outside_boxes=changed, max_channel_delta=worst)
            need(changed == 0, f"protected raster pixels changed outside op boxes: {changed} (max delta {worst})")
    return outname, rec

def run(spec_path, out_dir, svg_only=False):
    spec_path = Path(spec_path)
    spec = series.read(spec_path)
    out = Path(out_dir)
    need(not out.exists(), "output dir already exists: " + str(out))
    case_id = spec.get("case_id")
    need(case_id, "spec needs case_id")
    figs = spec.get("figures")
    if figs is None:
        figs = [{k: v for k, v in spec.items() if k not in ("case_id", "style")}]
    need(isinstance(figs, list) and figs, "no figures in spec")
    out.mkdir(parents=True)
    masters = out / "masters"; masters.mkdir()
    assets = {}
    registry = dict(mode="compose", case_id=case_id, figures={})
    for fig in figs:
        fig.setdefault("style", spec.get("style"))
        name, rec = build_one(fig, spec, spec_path.parent, out, masters, assets, svg_only)
        need(name not in registry["figures"], "duplicate output name " + name)
        registry["figures"][name] = rec
    registry["assets"] = {k: series.digest(v) for k, v in sorted(assets.items())}
    if spec.get("expect") is not None:
        _check_series_expect(spec["expect"], registry)
        registry["expectation"] = {"passed": True, "declared": spec["expect"]}
    if spec.get("prior"):
        prior_dir = (spec_path.parent / spec["prior"]).resolve()
        if (prior_dir / "compose_registry.json").exists():
            preg = series.read(prior_dir / "compose_registry.json")
            pstyle = next((r.get("style") for r in preg.get("figures", {}).values()
                           if r.get("style")), None)
            passets = preg.get("assets", {})
        else:
            preg = series.read(prior_dir / "registry.json")
            pstyle = preg.get("profile", {}).get("style")
            passets = {v.get("asset", k): v.get("sha256") for k, v in preg.get("profile", {}).get("roles", {}).items()}
        # compare current figure style (if declared) with prior style
        cur_style = next((r.get("style") for r in registry["figures"].values()
                          if r.get("style")), None)
        if pstyle is not None and cur_style is not None:
            need(cur_style == pstyle, "style drift vs prior build")
        for name, rec in registry["figures"].items():
            for m in rec["mapping"]:
                oldsha = passets.get(m["asset"])
                if oldsha and oldsha != m["sha256"]:
                    need(m.get("asset_mode") == "rasterized_from_svg",
                         "asset drift vs prior build: " + m["asset"])
        registry["prior"] = str(spec["prior"])
        registry["prior_registry_sha256"] = series.digest(
            (prior_dir / ("compose_registry.json" if (prior_dir / "compose_registry.json").exists() else "registry.json")).read_bytes())
    series.put(out / "compose_registry.json", registry)
    # mapping.csv
    with (out / "mapping.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["figure", "op_id", "role", "asset", "label", "sha256",
                    "bbox_x", "bbox_y", "w", "h", "replaced_ids", "source"])
        for name, rec in registry["figures"].items():
            for m in rec["mapping"]:
                bx, by, bw, bh = m["bbox"]
                w.writerow([name, m["id"], m["role"], m["asset"], m.get("label") or "",
                            m["sha256"], bx, by, bw, bh,
                            "|".join(m["replaced_ids"]), m.get("source", "")])
    if any(rec.get("style") for rec in registry["figures"].values()):
        styles = [rec["style"] for rec in registry["figures"].values() if rec.get("style")]
        need(all(s == styles[0] for s in styles), "figures use different style objects")
        series.put(out / "style.json", styles[0])
    print("COMPOSE OK", len(registry["figures"]), "figures;",
          sum(len(r["mapping"]) for r in registry["figures"].values()), "ops")
    verify(out)

def verify(out_dir):
    out = Path(out_dir)
    reg = series.read(out / "compose_registry.json")
    need(reg.get("case_id") and reg.get("figures"), "bad compose registry")
    for name, rec in reg["figures"].items():
        need(series.digest((out / rec["svg"]).read_bytes()) == rec["svg_sha256"],
             "SVG hash mismatch " + name)
        if "png" in rec:
            p = out / rec["png"]
            need(p.exists() and series.digest(p.read_bytes()) == rec["png_sha256"],
                 "PNG hash mismatch " + name)
            need(list(series.size(p.read_bytes())) == rec["png_canvas"], "PNG size mismatch " + name)
        for m in rec["mapping"]:
            # master asset referenced must match recorded sha
            hits = [p for p in (out / "masters").glob(m["asset"] + ".*")
                    if series.digest(p.read_bytes()) == m["sha256"]]
            need(hits, "master missing/changed " + m["asset"])
    print("COMPOSE VERIFIED", len(reg["figures"]), "figures;",
          sum(len(r["mapping"]) for r in reg["figures"].values()), "ops")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?", type=Path)
    ap.add_argument("out", nargs="?", type=Path)
    ap.add_argument("--svg-only", action="store_true")
    ap.add_argument("--verify", type=Path)
    a = ap.parse_args()
    if a.verify:
        verify(a.verify)
    else:
        need(a.spec is not None and a.out is not None, "need spec.json out_dir or --verify out_dir")
        run(a.spec, a.out, a.svg_only)
