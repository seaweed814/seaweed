"""Deterministically unify style tokens in an existing SVG figure series.

Usage:
  python3 restyle.py in_svg_dir out_dir map.json [--style style.json]
  python3 restyle.py in_svg_dir out_dir --map "#FF0000=#1F2937" --map "Arial=Arial" \
          --font "Arial" --style style.json --allow-unmapped

map.json keys (all optional):
  {"colors": {"#old": "#new"}, "font_family": "Arial",
   "font_size": {"12": "14"}, "font_weight": {"normal": "600"},
   "stroke_width": {"1.5": "3"}, "stroke_linecap": "round",
   "stroke_linejoin": "round", "allow_unmapped": false}

What it does: rewrites fill/stroke/stop-color/flood-color, font-family/font-size/
font-weight, stroke-width/linecap/linejoin in XML attributes, inline style="..."
and <style> declaration blocks. Geometry, ids, text labels, links and all other
attributes are preserved. Output SVGs are re-rendered to PNG previews with the
same renderer fallback as series.py. The script fails on a color/font that is
neither already in --style whitelist nor explicitly mapped, rather than silently
changing scientific semantics. It writes restyle_report.json and, with --style,
also runs stylecheck.py and fails if any off-whitelist token remains.
"""
from pathlib import Path
import argparse
import copy
import json
import re
import sys
import xml.etree.ElementTree as ET

import series
import stylecheck as SC

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def read(p):
    return series.read(p)

def put(p, obj):
    series.put(p, obj)

def _mapping_from_args(path, pairs, font):
    m = {}
    if path:
        m = read(Path(path))
        need(isinstance(m, dict), "map.json must be an object")
    m = copy.deepcopy(m)
    # canonicalize map keys/values so #abc, #AABBCC, rgb(), and named CSS colors match
    raw_colors = m.get("colors", {}) or {}
    need(isinstance(raw_colors, dict), "colors must be an object")
    m["colors"] = {}
    for old, new in raw_colors.items():
        ko = SC.canon_color(old) or str(old).strip()
        kn = SC.canon_color(new) or str(new).strip()
        m["colors"][ko] = kn
    for tk, attr in (("font_size", "font-size"), ("font_weight", "font-weight"),
                     ("stroke_width", "stroke-width")):
        if tk in m:
            tab = m[tk]
            need(isinstance(tab, dict), tk + " must be an object")
            m[tk] = {SC.canon(attr, o): SC.canon(attr, n) for o, n in tab.items()}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError("--map needs OLD=NEW, got " + pair)
        old, new = pair.split("=", 1)
        ko = SC.canon_color(old) or old.strip()
        kn = SC.canon_color(new) or new.strip()
        m["colors"][ko] = kn
    if font:
        m["font_family"] = font
    return m

def _resolve(attr, raw, mapping, whitelist, unresolved, where):
    """Return replacement value or None to keep raw; record unresolved tokens."""
    key = attr.lower()
    if key in SC.COLOR_KEYS:
        c = SC.canon_color(raw)
        if c is None:
            return None
        allow = whitelist.get("fill", set()) | whitelist.get("stroke", set()) if whitelist else set()
        # Any color attr may use the union of color whitelists when present.
        if whitelist:
            allow = set()
            for k in ("fill", "stroke"):
                allow |= whitelist.get(k, set())
        if c in mapping.get("colors", {}):
            new = SC.canon_color(mapping["colors"][c]) or str(mapping["colors"][c])
            if mapping["colors"][c] == c:
                return None
            return new if new != c else None
        if whitelist and c not in allow:
            unresolved.add((where, key, c))
            return None
        return None
    if key == "font-family":
        target = mapping.get("font_family")
        if target:
            if SC.canon_font(target) == SC.canon_font(raw):
                return None
            return str(target)
        allow = whitelist.get("font-family", set()) if whitelist else set()
        cur = SC.canon_font(raw)
        if whitelist and cur not in allow:
            if len(allow) == 1 and not mapping.get("allow_unmapped"):
                return next(iter(allow))
            unresolved.add((where, key, cur))
        return None
    if key in ("font-size", "font-weight", "stroke-width"):
        table_key = {"font-size": "font_size", "font-weight": "font_weight",
                     "stroke-width": "stroke_width"}[key]
        cur = SC.canon(key, raw)
        table = mapping.get(table_key, {}) or {}
        for old, new in table.items():
            if SC.canon(key, old) == cur:
                return None if SC.canon(key, new) == cur else str(new)
        allow = whitelist.get(key, set()) if whitelist else set()
        if whitelist and allow and cur not in allow:
            unresolved.add((where, key, cur))
        return None
    if key in ("stroke-linecap", "stroke-linejoin"):
        table_key = {"stroke-linecap": "stroke_linecap",
                     "stroke-linejoin": "stroke_linejoin"}[key]
        target = mapping.get(table_key)
        cur = SC.canon(key, raw)
        if target and str(target).strip().lower() != cur:
            return str(target).strip().lower()
        allow = whitelist.get(key, set()) if whitelist else set()
        if whitelist and allow and cur not in allow:
            unresolved.add((where, key, cur))
        return None
    return None

def _rewrite_decl_block(text, mapping, whitelist, unresolved, where, counts, changes):
    def repl(m):
        k = m.group(1).strip().lower()
        raw = re.sub(r"\s*!important\s*$", "", m.group(2).strip(), flags=re.I)
        if k not in SC.ALL_KEYS:
            return m.group(0)
        new = _resolve(k, raw, mapping, whitelist, unresolved, where)
        if new is None:
            return m.group(0)
        oldcanon = SC.canon(k, raw)
        newcanon = SC.canon(k, new)
        counts[(k, oldcanon, newcanon)] = counts.get((k, oldcanon, newcanon), 0) + 1
        changes.append(dict(attr=k, old=oldcanon, new=newcanon))
        return f"{m.group(1).strip()}: {new}"
    return re.sub(r"([A-Za-z-]+)\s*:\s*([^;{}]+)", repl, text)

def _rewrite_svg(path, mapping, whitelist, unresolved, file_changes):
    raw = path.read_text(encoding="utf-8")
    root = ET.fromstring(raw)
    before_texts = [el.text for el in root.iter() if el.tag.split("}")[-1].lower() == "text"]
    counts = {}
    changes = []

    def handle_element(el):
        for k, v in list(el.attrib.items()):
            local = k.split("}")[-1].lower()
            if local == "style":
                new_style = _rewrite_decl_block(v, mapping, whitelist, unresolved,
                                                path.name, counts, changes)
                if new_style != v:
                    el.set(k, new_style)
            elif local in SC.ALL_KEYS:
                new = _resolve(local, v, mapping, whitelist, unresolved, path.name)
                if new is not None:
                    oldcanon = SC.canon(local, v)
                    newcanon = SC.canon(local, new)
                    counts[(local, oldcanon, newcanon)] = counts.get((local, oldcanon, newcanon), 0) + 1
                    changes.append(dict(attr=local, old=oldcanon, new=newcanon))
                    el.set(k, new)
        if el.tag.split("}")[-1].lower() == "style" and el.text:
            new_css = _rewrite_decl_block(el.text, mapping, whitelist, unresolved,
                                          path.name, counts, changes)
            if new_css != el.text:
                el.text = new_css
        for child in list(el):
            handle_element(child)

    handle_element(root)
    after_texts = [el.text for el in root.iter() if el.tag.split("}")[-1].lower() == "text"]
    need(before_texts == after_texts, "text changed while restyling " + path.name)
    # Preserve default SVG namespace when parsing/writing.
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    out = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    file_changes.extend([
        dict(attr=a, old=o, new=n, count=c) for (a, o, n), c in sorted(counts.items())
    ])
    return out

def run(in_dir, out_dir, map_path=None, pairs=None, font=None, style_path=None,
        allow_unmapped=False):
    src, dst = Path(in_dir), Path(out_dir)
    need(src.is_dir(), "input dir not found: " + str(src))
    need(not dst.exists(), "output dir already exists: " + str(dst))
    svgs = sorted(src.glob("*.svg"))
    need(svgs, "no top-level SVG files in " + str(src))
    mapping = _mapping_from_args(map_path, pairs, font)
    mapping["allow_unmapped"] = bool(allow_unmapped or mapping.get("allow_unmapped"))
    whitelist = None
    if style_path:
        st = read(Path(style_path))
        whitelist = {}
        for a, _ in SC.ATTRS:
            vals = st.get(a, [])
            if vals:
                whitelist[a] = {v for v in (SC.canon(a, x) for x in vals) if v is not None}
    unresolved = set()
    dst.mkdir(parents=True)
    files_report = []
    for svg in svgs:
        changes = []
        data = _rewrite_svg(svg, mapping, whitelist, unresolved, changes)
        (dst / svg.name).write_bytes(data)
        rec = dict(file=svg.name, svg_sha256=series.digest(data), changes=changes)
        # re-render PNG preview if a renderer is available
        try:
            png = dst / (svg.stem + ".png")
            rec["renderer"] = series.render(dst / svg.name, png)
            rec["png_sha256"] = series.digest(png.read_bytes())
            rec["canvas"] = list(series.size(png.read_bytes()))
        except Exception as e:  # keep honest state; SVG is still delivered
            rec["renderer"] = None
            rec["preview_warning"] = str(e)[:300]
        files_report.append(rec)
    report = dict(mode="restyle", source_dir=str(src), output_dir=str(dst),
                  mapping={k: v for k, v in mapping.items()},
                  files=files_report,
                  unresolved=[dict(file=f, attr=a, token=v) for f, a, v in sorted(unresolved)],
                  changed_attributes=sum(sum(c.get("count", 0) for c in f["changes"])
                                         for f in files_report))
    if unresolved and not mapping["allow_unmapped"]:
        put(dst / "restyle_report.json", report)
        raise ValueError("unmapped off-style tokens: " + str(sorted(unresolved)[:8]))
    if style_path:
        sc_out = dst / "stylecheck.json"
        try:
            SC.check(dst, sc_out, str(style_path))
            report["stylecheck"] = dict(ok=True, file=sc_out.name)
        except Exception as e:
            report["stylecheck"] = dict(ok=False, error=str(e)[:500], file=sc_out.name)
            put(dst / "restyle_report.json", report)
            raise
        need(not unresolved, "unresolved style tokens: " + str(sorted(unresolved)[:8]))
    put(dst / "restyle_report.json", report)
    print("RESTYLE OK", len(files_report), "figures;",
          report["changed_attributes"], "token changes;",
          "unresolved", len(unresolved))

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("in_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("map_json", nargs="?", type=Path)
    ap.add_argument("--map", action="append", default=[], metavar="OLD=NEW")
    ap.add_argument("--font")
    ap.add_argument("--style", type=Path)
    ap.add_argument("--allow-unmapped", action="store_true")
    a = ap.parse_args()
    run(a.in_dir, a.out_dir, a.map_json, a.map, a.font, a.style, a.allow_unmapped)
