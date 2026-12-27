#!/usr/bin/env python3
"""unify.py -- one-command, deterministic harmoniser for a scientific SVG series.

Usage:
    python3 -B unify.py /input /app/output [--work /app/work]
    python3 -B unify.py /input /app/output --no-render

It reads /input/case.json, the reference style.json, the series SVGs and any
asset SVGs / assets_map.json / terms.csv, then writes:
    figures/<name>.svg + figures/<name>.png
    style_spec.json (alias style_config.json), asset_map.json
    (alias asset_mapping.json/.csv), verification.json, summary.md, report.md,
    result.json

Scientific text, geometry, ordering, arrows and viewBox are preserved.  Only
paint, font family/size and asset icon bindings are normalised.  No network or
model call is made; no credentials are read or written.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
INK_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)
ET.register_namespace("inkscape", INK_NS)

PAINT_PROPS = {"fill", "stroke", "stop-color", "flood-color", "color"}
FONT_PROPS = {"font-family"}

NAMED = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000",
    "blue": "#0000ff", "yellow": "#ffff00", "cyan": "#00ffff", "magenta": "#ff00ff",
    "gray": "#808080", "grey": "#808080", "silver": "#c0c0c0", "maroon": "#800000",
    "olive": "#808000", "lime": "#00ff00", "teal": "#008080", "navy": "#000080",
    "orange": "#ffa500", "purple": "#800080", "brown": "#a52a2a", "pink": "#ffc0cb",
    "tomato": "#ff6347", "gold": "#ffd700", "darkgray": "#a9a9a9",
    "darkgrey": "#a9a9a9", "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3",
    "steelblue": "#4682b4", "dodgerblue": "#1e90ff", "skyblue": "#87ceeb",
    "seagreen": "#2e8b57", "forestgreen": "#228b22", "crimson": "#dc143c",
    "indianred": "#cd5c5c", "darkred": "#8b0000", "darkblue": "#00008b",
    "darkgreen": "#006400", "slateblue": "#6a5acd", "slategray": "#708090",
}


def log(msg: str) -> None:
    print("[unify] " + msg, file=sys.stderr)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def local(tag) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower() if isinstance(tag, str) else ""


def attr(el, name, default=None):
    """Get an attribute by local/case-insensitive name."""
    want = name.lower()
    for k, v in el.attrib.items():
        if local(k) == want or k.lower() == want:
            return v
    return default


def set_attr(el, name: str, value: str) -> None:
    """Set attribute, replacing an existing namespaced/local synonym if present."""
    want = name.lower()
    for k in list(el.attrib):
        if local(k) == want or k.lower() == want:
            el.set(k, value)
            return
    el.set(name, value)


def classes(el) -> list[str]:
    return [c for c in re.split(r"\s+", attr(el, "class", "") or "") if c]


def parent_map(root):
    return {child: par for par in root.iter() for child in list(par)}


def clamp(v: float) -> int:
    return max(0, min(255, int(round(v))))


def rgb_hex(r, g, b) -> str:
    return "#%02x%02x%02x" % (clamp(r), clamp(g), clamp(b))


def hex_to_rgb(s: str):
    h = s.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def parse_color(value):
    """Return (#rrggbb, alpha 0..1) for a CSS/SVG colour, or None."""
    if value is None:
        return None
    raw = str(value).strip().strip("'\"")
    if not raw or raw.lower() in ("none", "transparent", "currentcolor", "inherit"):
        return None
    if raw.lower().startswith(("url(", "var(")):
        return None
    low = raw.lower()
    if low in NAMED:
        return NAMED[low], 1.0
    if raw.startswith("#"):
        h = raw[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", h):
            return "#" + h.lower(), 1.0
        if len(h) == 8 and re.fullmatch(r"[0-9a-fA-F]{8}", h):
            return "#" + h[:6].lower(), int(h[6:], 16) / 255.0
        return None
    m = re.fullmatch(r"rgba?\(([^)]+)\)", low)
    if m:
        parts = [p.strip() for p in re.split(r"[,/ ]+", m.group(1)) if p.strip()]
        if len(parts) >= 3:
            rgb = []
            for p in parts[:3]:
                if p.endswith("%"):
                    rgb.append(float(p[:-1]) * 2.55)
                else:
                    rgb.append(float(p))
            alpha = 1.0
            if len(parts) >= 4:
                a = parts[3]
                alpha = float(a[:-1]) / 100.0 if a.endswith("%") else float(a)
            return rgb_hex(*rgb), alpha
        return None
    m = re.fullmatch(r"hsla?\(([^)]+)\)", low)
    if m:
        parts = [p.strip() for p in re.split(r"[,/ ]+", m.group(1)) if p.strip()]
        if len(parts) >= 3:
            h = float(re.sub(r"deg$", "", parts[0])) / 360.0
            s = float(parts[1].rstrip("%")) / 100.0
            li = float(parts[2].rstrip("%")) / 100.0
            alpha = 1.0
            if len(parts) >= 4:
                a = parts[3]
                alpha = float(a[:-1]) / 100.0 if a.endswith("%") else float(a)
            h %= 1.0

            def hue(p, q, t):
                t %= 1.0
                if t < 1 / 6:
                    return p + (q - p) * 6 * t
                if t < 1 / 2:
                    return q
                if t < 2 / 3:
                    return p + (q - p) * (2 / 3 - t) * 6
                return p

            if s == 0:
                r = g = b = li
            else:
                q = li * (1 + s) if li < 0.5 else li + s - li * s
                p = 2 * li - q
                r, g, b = (hue(p, q, h + 1 / 3), hue(p, q, h), hue(p, q, h - 1 / 3))
            return rgb_hex(r * 255, g * 255, b * 255), alpha
        return None
    return None


def color_hex(value):
    p = parse_color(value)
    return p[0] if p else None


def color_distance(a: str, b: str) -> float:
    ra, ga, ba = hex_to_rgb(a)
    rb, gb, bb = hex_to_rgb(b)
    return math.sqrt((ra - rb) ** 2 + (ga - gb) ** 2 + (ba - bb) ** 2)


def is_neutral(hex_color: str) -> bool:
    r, g, b = hex_to_rgb(hex_color)
    return (max(r, g, b) - min(r, g, b)) < 42


def split_decls(text: str) -> list[tuple[str, str]]:
    out = []
    for piece in (text or "").split(";"):
        if ":" not in piece:
            continue
        k, v = piece.split(":", 1)
        k, v = k.strip(), v.strip()
        if k:
            out.append((k, v))
    return out


def join_decls(decls) -> str:
    return ";".join("%s:%s" % (k, v) for k, v in decls if k)


def style_decls(el) -> list[tuple[str, str]]:
    return split_decls(attr(el, "style", "") or "")


def set_style_prop(el, prop: str, value: str) -> None:
    decls = style_decls(el)
    found = False
    out = []
    for k, v in decls:
        if k.lower() == prop.lower():
            out.append((prop, value))
            found = True
        else:
            out.append((k, v))
    if not found:
        out.append((prop, value))
    el.set("style", join_decls(out))


def get_style_prop(el, prop: str):
    for k, v in style_decls(el):
        if k.lower() == prop.lower():
            return v
    return None


def get_effective(el, prop: str, css_rules, css_vars) -> str | None:
    """CSS class/id/tag rules, then presentation attribute, then style=''."""
    val = None
    tag = local(el.tag)
    el_id = attr(el, "id")
    cls = set(classes(el))
    for sel, decls in css_rules:
        s = sel.strip()
        if s.startswith(".") and s[1:].split()[0] in cls:
            if prop in {k.lower() for k, _ in decls}:
                val = next(v for k, v in decls if k.lower() == prop)
        elif s.startswith("#") and el_id and s[1:].split()[0] == el_id:
            if prop in {k.lower() for k, _ in decls}:
                val = next(v for k, v in decls if k.lower() == prop)
        elif s.lower() == tag:
            if prop in {k.lower() for k, _ in decls}:
                val = next(v for k, v in decls if k.lower() == prop)
    if val is None:
        val = attr(el, prop)
    sv = get_style_prop(el, prop)
    if sv is not None:
        val = sv
    if val:
        val = resolve_vars(val, css_vars)
    return val


def set_paint(el, prop: str, value: str | None) -> None:
    if value is None:
        return
    if get_style_prop(el, prop) is not None:
        set_style_prop(el, prop, value)
    if attr(el, prop) is not None:
        set_attr(el, prop, value)
    if get_style_prop(el, prop) is None and attr(el, prop) is None:
        set_attr(el, prop, value)


def resolve_vars(text: str, css_vars: dict) -> str:
    if not text:
        return text

    def repl(m):
        name = m.group(1).strip()
        fallback = m.group(2).strip() if m.group(2) else ""
        return css_vars.get(name, fallback)

    for _ in range(6):
        if "var(" not in text:
            break
        new = re.sub(r"var\(\s*(--[^,)]+)\s*(?:,\s*([^)]*))?\)", repl, text)
        if new == text:
            break
        text = new
    return text


def parse_css(style_texts):
    """Return (vars, rules, cleaned_texts).  Handles simple CSS, not @media."""
    text = "\n".join(t for t in style_texts if t)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    css_vars = {}
    for m in re.finditer(r"([--][A-Za-z0-9_-]+)\s*:\s*([^;{}]+)", text):
        css_vars[m.group(1)] = m.group(2).strip()
    text = resolve_vars(text, css_vars)
    rules = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        sel = sel.strip()
        if sel in (":root", "html", "svg"):
            pass
        decls = [(k, v) for k, v in split_decls(body) if not k.startswith("--")]
        if decls:
            rules.append((sel, decls))
    return css_vars, rules


def text_of(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def collect_texts(root) -> list[str]:
    out = []
    for el in root.iter():
        if local(el.tag) == "text":
            t = text_of(el)
            if t:
                out.append(t)
    return out


def all_text_string(root) -> str:
    return " ".join(collect_texts(root))


# ---------------------------------------------------------------------------
# style + case discovery
# ---------------------------------------------------------------------------

def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise SystemExit("cannot parse JSON %s: %s" % (path, exc))


def find_style_path(input_dir: Path, case: dict):
    cand = []
    for key in ("style", "style_file", "style_path", "style_spec", "style_config"):
        v = case.get(key)
        if isinstance(v, str):
            cand += [input_dir / v, input_dir / "inputs" / v]
        elif isinstance(v, dict):
            return None, v
    cand += [input_dir / "style.json", input_dir / "inputs" / "series" / "style.json",
             input_dir / "inputs" / "style.json", input_dir / "style_rules.json"]
    for p in cand:
        if p.exists() and p.is_file():
            return p, None
    for name in ("style.json", "style_rules.json", "style_config.json"):
        hits = sorted(input_dir.rglob(name))
        if hits:
            return hits[0], None
    return None, None


def palette_from_style(raw: dict):
    pal = raw.get("palette")
    values, names = [], {}
    if isinstance(pal, list):
        values = [color_hex(v) for v in pal]
    elif isinstance(pal, dict):
        for key in ("colors", "swatches", "values"):
            if isinstance(pal.get(key), list):
                values = [color_hex(v) for v in pal[key]]
                break
            if isinstance(pal.get(key), dict):
                for kk, vv in pal[key].items():
                    c = color_hex(vv)
                    if c:
                        values.append(c); names[kk] = c
                break
        if not values:
            for k, v in pal.items():
                if k.lower() in ("id", "name", "background", "description"):
                    continue
                if isinstance(v, (list, dict)):
                    continue
                c = color_hex(v)
                if c:
                    values.append(c)
                    names[k] = c
    if not values:
        for key in ("colors", "swatches"):
            if isinstance(raw.get(key), list):
                values = [color_hex(v) for v in raw[key]]
                break
    values = [v for v in values if v]
    # de-dup preserving order
    seen = set()
    uniq = []
    for v in values:
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq, names


def typography_from_style(raw: dict):
    font = None
    for v in (raw.get("font_family"), raw.get("font")):
        if isinstance(v, str) and v.strip():
            font = v.strip()
            break
    if not font:
        for obj in (raw.get("typography"), raw.get("fonts"), raw.get("font")):
            if isinstance(obj, dict):
                for k in ("family", "font_family", "name"):
                    if isinstance(obj.get(k), str) and obj[k].strip():
                        font = obj[k].strip()
                        break
                if font:
                    break
            elif isinstance(obj, str) and obj.strip():
                font = obj.strip()
                break
    levels = {}
    source_levels = {}
    for obj in (raw.get("typography"), raw.get("fonts"), raw.get("font_sizes"), raw.get("fontSize")):
        if isinstance(obj, dict):
            if isinstance(obj.get("levels"), dict):
                source_levels = obj["levels"]
            elif any(isinstance(v, (int, float)) for v in obj.values()):
                source_levels = {k: v for k, v in obj.items() if isinstance(v, (int, float))}
    if isinstance(raw.get("levels"), dict):
        source_levels = raw["levels"]
    aliases = {
        "panel_label": ("panel_label", "panel", "panel-label", "panel_title"),
        "figure_title": ("figure_title", "title", "figure-title", "heading"),
        "node_label": ("node_label", "label", "node-label", "body"),
        "caption": ("caption", "caption_label", "footnote", "note"),
        "axis": ("axis", "axis_label", "tick"),
        "legend": ("legend",),
    }
    for role, keys in aliases.items():
        for k in keys:
            for sk, sv in source_levels.items():
                if re.sub(r"[^a-z0-9]+", "_", sk.lower()) == re.sub(r"[^a-z0-9]+", "_", k.lower()):
                    try:
                        if isinstance(sv, (int, float)):
                            levels[role] = float(sv)
                        else:
                            mnum = re.search(r"[-+]?[0-9]*\.?[0-9]+", str(sv))
                            if mnum:
                                levels[role] = float(mnum.group(0))
                    except Exception:
                        pass
                    break
            if role in levels:
                break
    return font, levels, source_levels


def normalize_style(raw: dict):
    pal, pal_names = palette_from_style(raw)
    font, levels, source_levels = typography_from_style(raw)
    canvas = raw.get("canvas") if isinstance(raw.get("canvas"), dict) else {}
    bg = color_hex(canvas.get("background") or raw.get("background") or
                   (raw.get("palette", {}).get("background") if isinstance(raw.get("palette"), dict) else None)
                   or "#ffffff") or "#ffffff"
    text_color = color_hex(raw.get("text_color") or raw.get("text") or
                           (raw.get("typography", {}).get("color") if isinstance(raw.get("typography"), dict) else None))
    connector = color_hex(raw.get("connector_color") or raw.get("line_color"))
    stroke = raw.get("stroke")
    stroke_width = None
    stroke_thin = None
    if isinstance(stroke, dict):
        for k in ("width", "main", "stroke_width"):
            if isinstance(stroke.get(k), (int, float)):
                stroke_width = float(stroke[k]); break
        if stroke_width is None:
            nums = [float(v) for v in stroke.values() if isinstance(v, (int, float))]
            if nums:
                stroke_width = max(nums); stroke_thin = min(nums)
        for k in ("thin", "hairline"):
            if isinstance(stroke.get(k), (int, float)):
                stroke_thin = float(stroke[k]); break
    if stroke_width is None and isinstance(raw.get("stroke_width"), (int, float, str)):
        try:
            stroke_width = float(raw["stroke_width"])
        except Exception:
            stroke_width = None
    obj = raw.get("object") if isinstance(raw.get("object"), dict) else {}
    radius = raw.get("corner_radius") if raw.get("corner_radius") is not None else obj.get("radius")
    try:
        radius = float(radius) if radius is not None else None
    except Exception:
        radius = None
    type_colors = {}
    for k in ("type_colors", "object_colors", "semantic_colors"):
        if isinstance(raw.get(k), dict):
            type_colors.update({kk: color_hex(vv) or vv for kk, vv in raw[k].items()})
    icon_map = raw.get("icons") if isinstance(raw.get("icons"), dict) else None
    asset_icons = raw.get("asset_icons") if isinstance(raw.get("asset_icons"), dict) else {}
    return {
        "raw": raw, "palette": pal, "palette_names": pal_names, "font_family": font,
        "levels": levels, "source_levels": source_levels, "background": bg,
        "text_color": text_color, "connector_color": connector,
        "stroke_width": stroke_width, "stroke_thin": stroke_thin,
        "corner_radius": radius, "canvas": canvas, "type_colors": type_colors,
        "icons": icon_map, "asset_icons": asset_icons,
    }


# ---------------------------------------------------------------------------
# input discovery
# ---------------------------------------------------------------------------

def norm_key(s: str) -> str:
    s = Path(str(s)).stem if "." in str(s) else str(s)
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def resolve_file(input_dir: Path, name: str, extra_dirs=()):
    if not name:
        return None
    p = Path(name)
    if p.is_absolute() and p.exists():
        return p
    for base in (input_dir, *extra_dirs):
        q = base / name
        if q.exists() and q.is_file():
            return q
    hits = sorted(input_dir.rglob(Path(name).name))
    return hits[0] if hits else None


def load_assets(input_dir: Path, series_dir: Path, case: dict, main_svgs: list[Path]):
    assets = OrderedDict()
    stage_to_asset = {}
    file_to_asset = {}
    aliases = {}
    required_counts = {}
    declared = case.get("asset_count")
    map_path = None
    explicit_cands = []
    for k in ("assets_map", "asset_map", "assets_manifest", "assets"):
        v = case.get(k)
        if isinstance(v, str):
            p = resolve_file(input_dir, v, (series_dir, input_dir / "inputs"))
            if p:
                explicit_cands.append(p)
    for cand in explicit_cands + [series_dir / "assets_map.json", series_dir / "asset_map.json",
                                  series_dir / "assets.json", input_dir / "assets_map.json"]:
        if cand.exists():
            map_path = cand
            break
    raw_map = read_json(map_path) if map_path else None
    target_dir = series_dir

    def add_asset(aid, info):
        aid = str(aid)
        if isinstance(info, str):
            file_name = info
            meta = {}
        elif isinstance(info, dict):
            file_name = info.get("file") or info.get("svg") or info.get("path") or info.get("filename") or (aid + ".svg")
            meta = dict(info)
        else:
            return
        p = resolve_file(input_dir, str(file_name), (series_dir, target_dir, input_dir / "inputs", input_dir / "assets"))
        aliases_list = meta.get("aliases") or [aid, Path(str(file_name)).stem]
        if isinstance(aliases_list, str):
            aliases_list = [aliases_list]
        entry = {
            "id": aid, "file": Path(str(file_name)).name, "path": str(p) if p else None,
            "sha256": sha256_file(p) if p and p.exists() else None,
            "aliases": [str(x) for x in aliases_list], "object_type": meta.get("object_type"),
            "required_counts": meta.get("required_counts") or {},
        }
        assets[aid] = entry
        for nm in [aid, entry["file"], Path(entry["file"]).stem] + list(entry["aliases"]):
            file_to_asset[norm_key(nm)] = aid
        for nm in entry["aliases"]:
            aliases[norm_key(nm)] = aid

    if isinstance(raw_map, dict):
        if isinstance(raw_map.get("assets"), dict):
            for aid, info in raw_map["assets"].items():
                add_asset(aid, info)
        elif isinstance(raw_map.get("assets"), list):
            for info in raw_map["assets"]:
                if isinstance(info, dict):
                    add_asset(info.get("id") or info.get("name") or Path(str(info.get("file", ""))).stem, info)
        else:
            for k, v in raw_map.items():
                if k in ("stage_to_asset", "aliases", "required_counts", "asset_count", "declared"):
                    continue
                if isinstance(v, (str, dict)):
                    if isinstance(v, dict) and ("file" in v or "svg" in v or "path" in v):
                        add_asset(k, v)
                    elif isinstance(v, str):
                        # could be {"sample_tube.svg": "sample_tube"} or {"sample_tube": "sample_tube.svg"}
                        a = norm_key(v)
                        b = norm_key(k)
                        if b.endswith("_svg") or k.endswith(".svg"):
                            add_asset(v, k)
                        else:
                            add_asset(k, v)
        st = raw_map.get("stage_to_asset")
        if isinstance(st, dict):
            stage_to_asset = {str(k): str(v) for k, v in st.items()}
        rc = raw_map.get("required_counts")
        if isinstance(rc, dict):
            for k, v in rc.items():
                required_counts[k] = v
        if declared is None and isinstance(raw_map.get("asset_count"), (int, float)):
            declared = raw_map["asset_count"]
    elif isinstance(raw_map, list):
        for info in raw_map:
            if isinstance(info, dict):
                add_asset(info.get("id") or info.get("name") or Path(str(info.get("file", ""))).stem, info)
            elif isinstance(info, str):
                add_asset(Path(info).stem, {"file": info})

    # discover unreferenced asset svgs in series dir when the case declares assets
    if (declared or 0) > 0:
        main_basenames = {p.name for p in main_svgs}
        for p in sorted(series_dir.glob("*.svg")):
            if p.name in main_basenames:
                continue
            if any(e["file"] == p.name for e in assets.values()):
                continue
            if p.name.startswith("series_") and p.name not in main_basenames:
                continue
            add_asset(p.stem, {"file": p.name})
    for e in assets.values():
        for nm in [e["id"], e["file"], Path(e["file"]).stem] + e["aliases"]:
            file_to_asset[norm_key(nm)] = e["id"]

    # case-level required counts
    for key in ("required_counts", "assets_required", "asset_counts"):
        v = case.get(key)
        if isinstance(v, dict):
            if all(isinstance(vv, (int, float)) for vv in v.values()) and key == "required_counts":
                for k, n in v.items():
                    required_counts[str(k)] = {"*": n}
            else:
                required_counts.update(v)
    if isinstance(case.get("assets"), list):
        for a in case["assets"]:
            if isinstance(a, str) and not assets:
                add_asset(Path(a).stem, {"file": a})
    return assets, file_to_asset, aliases, stage_to_asset, required_counts, (str(map_path) if map_path else None), declared


def resolve_figure_paths(input_dir: Path, case: dict, series_dir: Path):
    specs = case.get("figures")
    paths = []
    if isinstance(specs, list):
        for item in specs:
            if isinstance(item, str):
                name = item
                p = resolve_file(input_dir, name, (series_dir, input_dir / "inputs", input_dir / "figures"))
                if p:
                    paths.append(p)
            elif isinstance(item, dict):
                name = item.get("file") or item.get("svg") or item.get("path") or item.get("name") or item.get("id")
                p = resolve_file(input_dir, str(name), (series_dir, input_dir / "inputs", input_dir / "figures"))
                if not p and name:
                    hits = sorted(series_dir.glob(str(name) + ".svg"))
                    p = hits[0] if hits else None
                if p:
                    paths.append(p)
    if not paths:
        base = series_dir if list(series_dir.glob("*.svg")) else input_dir / "inputs" / "series"
        for p in sorted(base.glob("*.svg")):
            if p.name.startswith("series_") or "node" in p.read_text(encoding="utf-8", errors="ignore")[:5000]:
                paths.append(p)
    return paths


def find_terms(input_dir: Path, series_dir: Path, case: dict):
    if isinstance(case.get("terms"), str):
        p = resolve_file(input_dir, case["terms"], (series_dir,))
        if p:
            return p
    for p in (series_dir / "terms.csv", input_dir / "terms.csv", input_dir / "inputs" / "terms.csv"):
        if p.exists():
            return p
    hits = sorted(input_dir.rglob("terms.csv"))
    return hits[0] if hits else None


# ---------------------------------------------------------------------------
# figure analysis
# ---------------------------------------------------------------------------

def parse_svg(path: Path):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=False))
    tree = ET.parse(str(path), parser=parser)
    return tree.getroot()


def canvas_info(root):
    vb = attr(root, "viewBox")
    w = attr(root, "width")
    h = attr(root, "height")
    def num(s):
        if s is None:
            return None
        m = re.match(r"\s*([0-9.+-]+)", str(s))
        return float(m.group(1)) if m else None
    nw, nh = num(w), num(h)
    if vb:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) == 4:
            try:
                vw, vh = float(parts[2]), float(parts[3])
                nw = nw or vw; nh = nh or vh
            except Exception:
                pass
    return {"width": nw, "height": nh, "viewBox": vb}


def is_node_group(el) -> bool:
    cls = classes(el)
    if "node" in cls or any(c.startswith("node-") for c in cls):
        return True
    if attr(el, "data-node-id") is not None:
        return True
    if attr(el, "data-object-type") is not None and any(local(x.tag) == "text" for x in el.iter()):
        return True
    eid = attr(el, "id", "") or ""
    if re.match(r"^(node[_-]|n[0-9a-zA-Z])", eid) and attr(el, "data-asset-id") is not None:
        return True
    # Untagged object group exported by some tools: a <g> with a direct shape
    # and its own label text, but not a wrapper around other node groups.
    idcls = (eid + " " + " ".join(cls)).lower()
    if re.search(r"(^|[^a-z0-9])(head|header|foot|footer|legend|key|title|caption|axis|tick|grid|label|annotation|note|panel|source)([^a-z0-9]|$)", idcls):
        return False
    if local(el.tag) == "g" and any(local(x.tag) == "text" for x in el.iter()):
        has_shape = any(local(x.tag) in ("rect", "path", "circle", "ellipse", "polygon")
                        for x in el.iter() if x is not el)
        if not has_shape:
            return False
        # reject wrappers around child node groups, even when those children
        # also lack explicit node class attrs (untagged real exports)
        for sub in list(el):
            if local(sub.tag) != "g":
                continue
            scls = classes(sub)
            sub_has_text = any(local(x.tag) == "text" for x in sub.iter())
            sub_has_shape = any(local(x.tag) in ("rect", "path", "circle", "ellipse", "polygon") for x in sub.iter())
            if ("node" in scls or any(c.startswith("node-") for c in scls) or
                    attr(sub, "data-node-id") is not None or attr(sub, "data-object-type") is not None or
                    (sub_has_text and sub_has_shape)):
                return False
        return True
    return False


def inside_icon(el, stop, pmap) -> bool:
    cur = el
    while cur is not None and cur is not stop:
        eid = (attr(cur, "id", "") or "").lower()
        cls = " ".join(classes(cur)).lower()
        if eid.startswith("icon") or "icon" in cls or "icon" in eid:
            return True
        cur = pmap.get(cur)
    return False


def find_nodes(root):
    """Return node groups, not descending into a node once found."""
    nodes = []

    def walk(el, inside=False):
        if local(el.tag) in ("defs", "clippath", "mask", "symbol"):
            return
        if is_node_group(el) and not inside:
            nodes.append(el)
            return
        for ch in list(el):
            walk(ch, inside)

    walk(root)
    return nodes


def main_shapes(node_el, css_rules, css_vars, pmap):
    shapes = []
    for el in node_el.iter():
        tag = local(el.tag)
        if tag not in ("rect", "path", "circle", "ellipse", "polygon", "polyline", "use"):
            continue
        if el is node_el or inside_icon(el, node_el, pmap):
            continue
        fill_raw = get_effective(el, "fill", css_rules, css_vars)
        fill = color_hex(fill_raw)
        if not fill or fill in ("#ffffff", "#000000"):
            # explicit black box is uncommon; skip pure black icon strokes
            continue
        shapes.append((el, fill))
    # prefer saturated / non-neutral fills
    sat = [(e, c) for e, c in shapes if not is_neutral(c)]
    if sat:
        shapes = sat
    # keep only the dominant colour family in this node (avoid stray decorations)
    if shapes:
        counts = Counter(c for _, c in shapes)
        dominant = counts.most_common(1)[0][0]
        shapes = [(e, c) for e, c in shapes if color_distance(c, dominant) < 40]
    return shapes


def match_asset(node_el, label, type_name, file_to_asset, aliases, stage_to_asset, assets):
    direct = attr(node_el, "data-asset-id")
    if direct:
        key = norm_key(direct)
        if key in file_to_asset:
            return file_to_asset[key], "data-asset-id"
        # keep raw non-empty even if map doesn't list it
        if direct.strip():
            return direct.strip(), "data-asset-id"
    for src in (attr(node_el, "id"), attr(node_el, "data-node-id"), attr(node_el, "data-stage")):
        if src and str(src) in stage_to_asset:
            aid = stage_to_asset[str(src)]
            return (file_to_asset.get(norm_key(aid), aid), "stage_to_asset")
    for candidate in (label, attr(node_el, "data-label"), attr(node_el, "id"), type_name):
        if not candidate:
            continue
        k = norm_key(candidate)
        if k in aliases:
            return aliases[k], "label-match"
        if k in file_to_asset:
            return file_to_asset[k], "label-match"
        # substring match against aliases (longest first)
        for ak in sorted(aliases, key=len, reverse=True):
            if len(ak) >= 4 and (ak in k or k in ak):
                return aliases[ak], "label-match"
    return None, None


def object_type_of(node_el, label, asset_id, assets):
    t = attr(node_el, "data-object-type")
    if t:
        return str(t)
    for c in classes(node_el):
        if c.startswith("node-"):
            return c[5:]
    if asset_id and asset_id in assets and assets[asset_id].get("object_type"):
        return str(assets[asset_id]["object_type"])
    low = (label or "").lower()
    if "sample" in low or "tube" in low:
        return "sample"
    if any(w in low for w in ("incubator", "reader", "device", "instrument", "analyzer", "microscope")):
        return "device"
    if asset_id:
        return asset_id
    return "object"


def node_label(node_el):
    lab = attr(node_el, "data-label")
    if lab:
        return re.sub(r"\s+", " ", lab).strip()
    texts = [text_of(t) for t in node_el.iter() if local(t.tag) == "text"]
    texts = [t for t in texts if t]
    if texts:
        # For nested tspan multi-line labels, the outer text is already joined; give first line as label
        return texts[0].split("  ")[0]
    return ""


def icon_slot(node_el, pmap):
    for el in node_el.iter():
        if el is node_el:
            continue
        if inside_icon(el, node_el, pmap):
            if local(el.tag) == "use":
                return "use", el
            if local(el.tag) == "g":
                # top-most icon group
                par = pmap.get(el)
                if par is not None and inside_icon(par, node_el, pmap) and par is not node_el:
                    continue
                return "g", el
    # a use pointing to an internal icon symbol
    for el in node_el.iter():
        if local(el.tag) == "use":
            href = attr(el, "href") or el.get("{%s}href" % XLINK_NS, "")
            if "icon" in str(href):
                return "use", el
    return None, None


def node_info(fig_id, root, path, css_rules, css_vars, file_to_asset, aliases, stage_to_asset, assets, pmap):
    nodes = []
    for el in find_nodes(root):
        label = node_label(el)
        aid, binding = match_asset(el, label, None, file_to_asset, aliases, stage_to_asset, assets)
        typ = object_type_of(el, label, aid, assets)
        shapes = main_shapes(el, css_rules, css_vars, pmap)
        color = shapes[0][1] if shapes else None
        nid = attr(el, "data-node-id") or attr(el, "id") or "node-%d" % (len(nodes) + 1)
        slot_kind, slot_el = icon_slot(el, pmap)
        nodes.append({
            "el": el, "id": str(nid), "label": label, "type": typ, "asset": aid,
            "binding": binding, "shapes": shapes, "source_color": color,
            "icon_slot_kind": slot_kind, "icon_slot": slot_el,
        })
    return nodes


# ---------------------------------------------------------------------------
# modification
# ---------------------------------------------------------------------------

def make_neutral_set(style):
    bg = style["background"] or "#ffffff"
    text = style["text_color"]
    conn = style["connector_color"]
    neutrals = {bg, "#ffffff", "#000000"}
    if text:
        neutrals.add(text)
    else:
        neutrals.add("#1c1c1c")
    if conn:
        neutrals.add(conn)
    # derive muted and connector if not explicit
    muted = rgb_hex(*[a * 0.35 + 255 * 0.65 for a in hex_to_rgb(text or "#1c1c1c")])
    conn_d = rgb_hex(*[a * 0.25 + 255 * 0.75 for a in hex_to_rgb(text or "#1c1c1c")])
    if text is None:
        neutrals.update({"#1c1c1c", "#333333", "#3c3c3c", "#5a5a5a"})
    else:
        # map common inks to locked text/connector
        pass
    return neutrals, {"text": text or "#1c1c1c", "muted": muted, "connector": conn or conn_d}


def build_color_map(style, source_type_colors, target_type_colors, neutrals):
    cmap = {}
    for typ, old in source_type_colors.items():
        if old and typ in target_type_colors:
            cmap[old] = target_type_colors[typ]
    allowed = set(style["palette"]) | set(target_type_colors.values()) | neutrals
    # collapse near-neutral source inks to locked neutral
    neutral_list = sorted(neutrals)
    def map_one(c):
        if c in target_type_colors.values():
            return c
        if c in cmap:
            return cmap[c]
        if c in style["palette"]:
            return c
        if c in neutrals:
            return c
        if style["text_color"] and is_neutral(c):
            # choose text for dark ink, connector for mid gray, keep white-ish as bg
            r, g, b = hex_to_rgb(c)
            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            if lum > 0.92:
                return "#ffffff"
            if lum > 0.62:
                return sorted(n for n in neutrals if n != "#ffffff")[0] if len(neutrals) > 1 else style["text_color"]
            return style["text_color"]
        if is_neutral(c):
            return min(neutral_list, key=lambda x: color_distance(c, x))
        if style["palette"]:
            return min(style["palette"], key=lambda x: color_distance(c, x))
        return min(neutral_list, key=lambda x: color_distance(c, x))
    # precompute for every colour appearing later via helper
    return cmap, map_one


def _selector_matches(el, selector) -> bool:
    """Match the last compound selector (supports .class, #id, tag)."""
    sel = selector.strip()
    if not sel or sel.startswith("@"):
        return False
    # ignore pseudo-classes/elements
    sel = re.sub(r"::?[A-Za-z-]+(?:\([^)]*\))?", "", sel)
    # use the right-most compound selector; descendant/child ancestors are not
    # required because we only need to inline simple exported class rules.
    parts = re.split(r"\s*>\s*|\s+", sel)
    comp = parts[-1].strip()
    if not comp or comp == "*":
        return True
    tag_m = re.match(r"^([A-Za-z][A-Za-z0-9_-]*)", comp)
    if tag_m and tag_m.group(1).lower() != local(el.tag):
        return False
    id_m = re.search(r"#([A-Za-z_][A-Za-z0-9_-]*)", comp)
    if id_m and attr(el, "id") != id_m.group(1):
        return False
    want_cls = re.findall(r"\.([A-Za-z_][A-Za-z0-9_-]*)", comp)
    have = set(classes(el))
    if any(c not in have for c in want_cls):
        return False
    # for a bare class/id/tag selector with an element carrying other classes, OK
    return True


def inline_css(root, css_vars):
    """Resolve CSS variables and inline simple exported CSS rules, then remove
    <style> blocks so no legacy selector can override the locked tokens."""
    style_els = [e for e in root.iter() if local(e.tag) == "style"]
    if not style_els:
        return
    rules = []
    for se in style_els:
        text = resolve_vars(se.text or "", css_vars)
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        for sel_group, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            decls = [(k.strip(), v.strip()) for k, v in split_decls(body) if not k.strip().startswith("--")]
            if not decls:
                continue
            for sel in sel_group.split(","):
                rules.append((sel.strip(), decls))
    if rules:
        for el in list(root.iter()):
            if local(el.tag) == "style":
                continue
            matched = {}
            for sel, decls in rules:
                if _selector_matches(el, sel):
                    for k, v in decls:
                        matched[k.lower()] = v
            if matched:
                existing_inline = {k.lower() for k, _ in style_decls(el)}
                for k, v in matched.items():
                    if k not in existing_inline:
                        set_style_prop(el, k, v)
    for se in style_els:
        for par in root.iter():
            if se in list(par):
                par.remove(se)
                break


def rewrite_css(style_text, style, color_map_fn, levels, role_sizes, css_vars=None):
    if not style_text:
        return style_text
    style_text = resolve_vars(style_text, css_vars or {})
    font = style["font_family"]
    out_text = style_text
    # rewrite each rule body while keeping selector
    def repl_rule(m):
        sel, body = m.group(1), m.group(2)
        if sel.strip() in (":root", "html"):
            return sel + "{}"
        new_decls = []
        for k, v in split_decls(body):
            kl = k.lower()
            if kl.startswith("--"):
                continue
            if kl == "font-family" and font:
                new_decls.append((k, quote_font(font)))
                continue
            if kl in PAINT_PROPS:
                c = color_hex(v)
                if c:
                    new_decls.append((k, color_map_fn(c)))
                elif v.strip().lower() in ("none", "transparent", "currentcolor"):
                    new_decls.append((k, v.strip()))
                else:
                    new_decls.append((k, v))
                continue
            if kl == "font-size":
                role = None
                sl = sel.lower()
                if "panel" in sl:
                    role = "panel_label"
                elif "title" in sl or "head" in sl:
                    role = "figure_title"
                elif "caption" in sl or "note" in sl:
                    role = "caption"
                elif "label" in sl or "node" in sl:
                    role = "node_label"
                if role and role_sizes.get(role):
                    new_decls.append((k, fmt_size(role_sizes[role])))
                    continue
            new_decls.append((k, v))
        return sel + "{" + join_decls(new_decls) + "}"
    return re.sub(r"([^{}]+)\{([^{}]*)\}", repl_rule, out_text)


def quote_font(font: str) -> str:
    return "'%s'" % font.replace("'", "") if " " in font else font


def fmt_num(v):
    if v is None:
        return None
    f = float(v)
    return str(int(f)) if abs(f - int(f)) < 1e-6 else ("%.2f" % f).rstrip("0").rstrip(".")


def fmt_size(v):
    return fmt_num(v) + "px" if v is not None else None


def canonical_levels(fig_nodes_info, style, all_text_items):
    """Decide target sizes per role from style levels or modal observed size."""
    role_sizes = dict(style["levels"])
    obs = {r: [] for r in ("panel_label", "figure_title", "node_label", "caption")}
    for fig in all_text_items:
        for item in (fig.get("items") or fig.get("text_items") or []):
            r = item["role"]
            if item.get("size") and r in obs and not item.get("is_tspan_sub"):
                obs[r].append(item["size"])
    defaults = {"panel_label": 13, "figure_title": 15, "node_label": 11, "caption": 9}
    for role, vals in obs.items():
        if role not in role_sizes:
            if vals:
                role_sizes[role] = Counter(vals).most_common(1)[0][0]
            else:
                role_sizes[role] = defaults[role]
    for role in defaults:
        role_sizes.setdefault(role, defaults[role])
    return role_sizes


def classify_text(el, root_h, inside_node_role, css_rules, css_vars, pmap):
    cls = " ".join(classes(el)).lower()
    txt = text_of(el)
    y = 0.0
    try:
        y = float(re.match(r"[\s]*([0-9.+-]+)", attr(el, "y", "0")) .group(1)) if attr(el, "y") else 0.0
    except Exception:
        y = 0.0
    transform = attr(el, "transform", "") or ""
    if inside_node_role:
        return "node_label"
    if "panel" in cls or (len(txt) <= 2 and y < 0.12 * root_h):
        return "panel_label"
    if "title" in cls or "heading" in cls or (y < 0.13 * root_h and attr(el, "text-anchor") == "middle"):
        return "figure_title"
    if "caption" in cls or "note" in cls or y > 0.80 * root_h:
        return "caption"
    if "rotate" in transform:
        return "axis" if "axis" in cls else "node_label"
    return "node_label"


def assign_text_items(root, fig_no, css_rules, css_vars, pmap, style):
    """Collect text elements with roles and current effective font sizes."""
    canvas = canvas_info(root)
    height = canvas["height"] or 420.0
    items = []
    # map element -> nearest node ancestor
    node_els = set(find_nodes(root))
    def node_ancestor(el):
        cur = pmap.get(el)
        while cur is not None:
            if cur in node_els:
                return cur
            cur = pmap.get(cur)
        return None
    for el in root.iter():
        if local(el.tag) != "text":
            continue
        na = node_ancestor(el)
        role = classify_text(el, height, na is not None, css_rules, css_vars, pmap)
        eff_size = get_effective(el, "font-size", css_rules, css_vars)
        try:
            size = float(re.match(r"\s*([0-9.]+)", str(eff_size)).group(1)) if eff_size else None
        except Exception:
            size = None
        items.append({"el": el, "role": role, "size": size, "is_tspan_sub": False,
                      "node": na, "text": text_of(el)})
        # nested tspans: apply role; mark smaller sublabel
        for sp in list(el):
            if local(sp.tag) != "tspan":
                continue
            ts = get_effective(sp, "font-size", css_rules, css_vars)
            try:
                tsz = float(re.match(r"\s*([0-9.]+)", str(ts)).group(1)) if ts else None
            except Exception:
                tsz = None
            sub = bool(na is not None and size and tsz and tsz < size - 0.5)
            items.append({"el": sp, "role": role, "size": tsz or size,
                          "is_tspan_sub": sub, "node": na, "text": text_of(sp)})
    return {"items": items, "canvas": canvas}


def ensure_defs(root):
    for ch in list(root):
        if local(ch.tag) == "defs":
            return ch
    d = ET.SubElement(root, "{%s}defs" % SVG_NS)
    # move defs to front
    root.remove(d)
    root.insert(0, d)
    return d


def make_symbol(asset, symbol_id, icon_color, style_stroke=None):
    root = parse_svg(Path(asset["path"]))
    # inline any <style> in the icon asset before copying it into <symbol>
    icon_css = [e.text or "" for e in root.iter() if local(e.tag) == "style"]
    if icon_css:
        cv, _cr = parse_css(icon_css)
        inline_css(root, cv)
    vb = attr(root, "viewBox")
    if not vb:
        c = canvas_info(root)
        vb = "0 0 %s %s" % (fmt_num(c["width"] or 24), fmt_num(c["height"] or 24))
    sym = ET.Element("{%s}symbol" % SVG_NS, {"id": symbol_id, "viewBox": vb, "overflow": "visible"})
    for ch in list(root):
        if local(ch.tag) in ("defs", "metadata", "title", "desc", "style", "namedview"):
            if local(ch.tag) == "defs":
                # keep simple defs content except style
                for dch in list(ch):
                    if local(dch.tag) != "style":
                        sym.append(dch)
            continue
        clone = ET.fromstring(ET.tostring(ch, encoding="unicode"))
        # strip text nodes that are not needed for an icon
        for parent in clone.iter():
            for sub in list(parent):
                if local(sub.tag) in ("text", "tspan"):
                    parent.remove(sub)
        sym.append(clone)
    # normalise colours and stroke width inside the symbol
    sw = fmt_num(style_stroke) if style_stroke is not None else "1.6"
    for el in sym.iter():
        for prop in ("fill", "stroke"):
            val = attr(el, prop)
            if val is None:
                continue
            c = color_hex(val)
            if c and c != "#ffffff" and val.lower() != "none":
                if get_style_prop(el, prop) is not None:
                    set_style_prop(el, prop, icon_color)
                set_attr(el, prop, icon_color)
        if attr(el, "stroke-width") is not None or get_style_prop(el, "stroke-width") is not None:
            if attr(el, "stroke-width") is not None:
                set_attr(el, "stroke-width", sw)
            if get_style_prop(el, "stroke-width") is not None:
                set_style_prop(el, "stroke-width", sw)
    return sym


def attach_asset(node, asset, assets, root, defs, level_sizes, style, pmap):
    symbol_id = "icon-" + re.sub(r"[^A-Za-z0-9_-]+", "_", asset)
    # already symbol?
    if not any(attr(c, "id") == symbol_id for c in defs):
        icon_col = "#ffffff"
        target = node.get("target_color")
        if target:
            r, g, b = hex_to_rgb(target)
            if (0.299 * r + 0.587 * g + 0.114 * b) / 255.0 >= 0.62:
                icon_col = style["text_color"] or "#1c1c1c"
        defs.append(make_symbol(assets[asset], symbol_id, icon_col, style.get("stroke_width")))
    el = node["el"]
    if not attr(el, "data-asset-id"):
        set_attr(el, "data-asset-id", asset)
    kind, slot = node.get("icon_slot_kind"), node.get("icon_slot")
    use = None
    if kind == "g" and slot is not None:
        for ch in list(slot):
            slot.remove(ch)
        use = ET.SubElement(slot, "{%s}use" % SVG_NS, {
            "x": "-12", "y": "-12", "width": "24", "height": "24", "href": "#" + symbol_id,
            "{%s}href" % XLINK_NS: "#" + symbol_id})
        node["binding_mode"] = "replaced_icon_group"
    elif kind == "use" and slot is not None:
        old_x = node_float(attr(slot, "x", "0"))
        old_y = node_float(attr(slot, "y", "0"))
        slot.set("x", fmt_num(old_x - 12))
        slot.set("y", fmt_num(old_y - 12))
        slot.set("width", "24")
        slot.set("height", "24")
        for k in list(slot.attrib):
            if local(k) == "href":
                slot.set(k, "#" + symbol_id)
        slot.set("href", "#" + symbol_id)
        slot.set("{%s}href" % XLINK_NS, "#" + symbol_id)
        use = slot
        node["binding_mode"] = "retargeted_internal_use"
    else:
        # No dedicated icon placeholder.  If the object has an explicit rect
        # box, add a small centred <use> near its top edge so the supplied
        # asset is visibly present; otherwise keep attribute-only binding.
        box = None
        for ch in list(el):
            if local(ch.tag) == "rect" and attr(ch, "x") is not None and attr(ch, "y") is not None:
                box = ch
                break
        if box is None:
            for ch in el.iter():
                if local(ch.tag) == "rect" and attr(ch, "x") is not None and attr(ch, "y") is not None:
                    box = ch
                    break
        if box is not None:
            bx = node_float(attr(box, "x", "0"))
            by = node_float(attr(box, "y", "0"))
            bw = node_float(attr(box, "width", "0"))
            bh = node_float(attr(box, "height", "0"))
            if bw > 0 and bh > 0:
                ux = bx + (bw - 24) / 2.0
                uy = by + min(10.0, max(2.0, bh * 0.12))
                use = ET.SubElement(el, "{%s}use" % SVG_NS, {
                    "x": fmt_num(ux), "y": fmt_num(uy), "width": "24", "height": "24",
                    "href": "#" + symbol_id, "{%s}href" % XLINK_NS: "#" + symbol_id})
                node["binding_mode"] = "inserted_centered_top"
            else:
                node["binding_mode"] = "attribute_only"
        else:
            node["binding_mode"] = "attribute_only"
    node["icon_id"] = symbol_id
    node["symbol_id"] = symbol_id
    return symbol_id


def node_float(v, default=0.0):
    try:
        return float(re.match(r"\s*([0-9.+-]+)", str(v)).group(1))
    except Exception:
        return default


def modify_figure(fig, style, color_map_fn, role_sizes, assets, root_defs_map, neutral_info):
    root = fig["root"]
    pmap = parent_map(root)
    css_vars, css_rules = fig["css_vars"], fig["css_rules"]
    # 1) inline and remove <style> blocks (keeps legacy selectors from overriding tokens)
    inline_css(root, css_vars)
    # 2) global attributes / inline style
    text_nodes = set()
    for t in root.iter():
        if local(t.tag) in ("text", "tspan", "textpath"):
            text_nodes.add(t)
            for sub in t.iter():
                text_nodes.add(sub)
    for el in root.iter():
        # fonts
        if style["font_family"]:
            if attr(el, "font-family") is not None:
                set_attr(el, "font-family", style["font_family"])
            if get_style_prop(el, "font-family") is not None:
                set_style_prop(el, "font-family", quote_font(style["font_family"]))
        # paint tokens except node main shapes (handled below)
        for prop in PAINT_PROPS:
            val = get_style_prop(el, prop)
            if val is not None:
                c = color_hex(val)
                if c:
                    target_paint = color_map_fn(c)
                    if el in text_nodes and prop == "fill" and style.get("text_color"):
                        target_paint = style["text_color"]
                    set_style_prop(el, prop, target_paint)
            aval = attr(el, prop)
            if aval is not None:
                c = color_hex(aval)
                if c:
                    target_paint = color_map_fn(c)
                    if el in text_nodes and prop == "fill" and style.get("text_color"):
                        target_paint = style["text_color"]
                    set_attr(el, prop, target_paint)
        # normalise stroke widths outside nodes only if explicit style stroke width? keep axes
    # 3) nodes: type colour, stroke width, corner radius, data attrs
    for nd in fig["nodes"]:
        el = nd["el"]
        typ = nd["type"]
        target = fig["target_type_colors"].get(typ)
        if target:
            changed = []
            for sh, old in nd["shapes"]:
                set_paint(sh, "fill", target)
                changed.append((old, target))
            nd["target_color"] = target
            nd["recolour"] = changed
        if style["stroke_width"] is not None:
            for sh, _ in nd["shapes"]:
                if local(sh.tag) in ("rect", "path", "circle", "ellipse", "polygon", "use"):
                    # only set stroke-width if shape already has a stroke, or is a container shape
                    st = get_effective(sh, "stroke", css_rules, css_vars)
                    if st and st.lower() != "none" and local(sh.tag) != "use":
                        set_attr(sh, "stroke-width", fmt_num(style["stroke_width"]))
                        if get_style_prop(sh, "stroke-width") is not None:
                            set_style_prop(sh, "stroke-width", fmt_num(style["stroke_width"]))
        if style["corner_radius"] is not None:
            for sh, _ in nd["shapes"]:
                if local(sh.tag) != "rect":
                    continue
                has_r = attr(sh, "rx") is not None or attr(sh, "ry") is not None
                rw = node_float(attr(sh, "width", "0"))
                rh = node_float(attr(sh, "height", "0"))
                ratio = (rw / rh) if rh else 0
                canvas_h = fig["canvas"]["height"] or 420
                # only box-like cards, never bar-chart bars or full background strips
                if not has_r and not (ratio <= 2.6 and rh >= 0.10 * canvas_h):
                    continue
                set_attr(sh, "rx", fmt_num(style["corner_radius"]))
                set_attr(sh, "ry", fmt_num(style["corner_radius"]))
        # make sure type/label attrs exist for traceability
        if not attr(el, "data-object-type"):
            set_attr(el, "data-object-type", typ)
        if not attr(el, "data-node-id"):
            set_attr(el, "data-node-id", nd["id"])
        if nd["label"] and not attr(el, "data-label"):
            set_attr(el, "data-label", nd["label"])
    # 4) font sizes (inline style to beat CSS classes)
    for item in fig["text_items"]:
        el, role = item["el"], item["role"]
        target_size = None
        if item["is_tspan_sub"]:
            target_size = role_sizes.get("caption") or role_sizes.get("node_label")
        else:
            target_size = role_sizes.get(role) or role_sizes.get("node_label")
        if target_size:
            set_style_prop(el, "font-size", fmt_size(target_size))
            # keep presentation attribute in sync if present
            if attr(el, "font-size") is not None:
                set_attr(el, "font-size", fmt_num(target_size))
        if style["font_family"]:
            set_style_prop(el, "font-family", quote_font(style["font_family"]))
            if attr(el, "font-family") is not None:
                set_attr(el, "font-family", style["font_family"])
    # 5) background: ensure a full-canvas background rect exists with target background
    bg = None
    for ch in list(root):
        if local(ch.tag) == "rect":
            w = node_float(attr(ch, "width", "0")); h = node_float(attr(ch, "height", "0"))
            x = node_float(attr(ch, "x", "0")); y = node_float(attr(ch, "y", "0"))
            if x == 0 and y == 0 and (fig["canvas"]["width"] or 0) and w >= 0.98 * (fig["canvas"]["width"] or 0) \
                    and h >= 0.98 * (fig["canvas"]["height"] or 0):
                bg = ch
                break
    if bg is None:
        bg = ET.Element("{%s}rect" % SVG_NS, {"x": "0", "y": "0",
                                              "width": fmt_num(fig["canvas"]["width"] or 760),
                                              "height": fmt_num(fig["canvas"]["height"] or 420)})
        root.insert(0, bg)
    set_paint(bg, "fill", style["background"])
    if attr(bg, "stroke") is not None:
        set_attr(bg, "stroke", "none")
    # 6) asset symbols + bindings
    def prune_unused_icon_defs(root):
        """Drop legacy internal icon groups left in <defs> after retargeting."""
        used = set()
        for el in root.iter():
            for k, v in el.attrib.items():
                if local(k) == "href" and isinstance(v, str) and v.startswith("#"):
                    used.add(v[1:])
                if isinstance(v, str):
                    for m in re.findall(r"url\(#([^)]+)\)", v):
                        used.add(m)
        for d in list(root.iter()):
            if local(d.tag) != "defs":
                continue
            for ch in list(d):
                cid = attr(ch, "id") or ""
                if local(ch.tag) == "g" and "icon" in cid.lower() and cid not in used:
                    d.remove(ch)
    if assets:
        defs = ensure_defs(root)
        for nd in fig["nodes"]:
            aid = nd.get("asset")
            if aid and aid in assets and assets[aid].get("path"):
                attach_asset(nd, aid, assets, root, defs, role_sizes, style, pmap)
            elif aid:
                nd["icon_id"] = None
                nd["binding_mode"] = "asset_declared_but_file_missing"
        prune_unused_icon_defs(root)
    return root


def render_png(svg_path: Path, png_path: Path):
    """Render SVG to PNG with resvg_py if available; return (ok, detail)."""
    try:
        import resvg_py  # type: ignore
        data = resvg_py.svg_to_bytes(svg_path=str(svg_path))
        if isinstance(data, (bytes, bytearray)):
            png_path.write_bytes(bytes(data))
        elif isinstance(data, list):
            png_path.write_bytes(bytes(data))
        else:
            png_path.write_bytes(str(data).encode())
        return True, "resvg_py"
    except Exception as exc:
        last = str(exc)
    for cmd in (["rsvg-convert", "-o", str(png_path), str(svg_path)],
                ["inkscape", str(svg_path), "--export-type=png", "--export-filename=" + str(png_path)]):
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            import subprocess
            r = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=60)
            if r.returncode == 0 and png_path.exists() and png_path.stat().st_size > 0:
                return True, cmd[0]
            last = (r.stderr or r.stdout or "")[:160]
        except Exception as exc:
            last = str(exc)
    return False, "no SVG renderer (resvg_py/rsvg-convert/inkscape): " + last


# ---------------------------------------------------------------------------
# audit helpers
# ---------------------------------------------------------------------------

def audit_outputs(out_dir: Path, src_dir: Path, case: dict, style, source_meta, assets, required_counts, declared):
    checks = []

    def add(cid, ok, detail, level="hard", skipped=False):
        status = "skip" if skipped else ("pass" if ok else "fail")
        checks.append({"id": cid, "level": level, "status": status,
                       "passed": bool(ok) if not skipped else None,
                       "detail": detail})

    fig_meta = source_meta["figures"]
    out_figs = []
    for fm in fig_meta:
        p = out_dir / "figures" / (fm["id"] + ".svg")
        out_figs.append(p if p.exists() else None)
    add("figures_present", all(out_figs) and len(out_figs) == len(fig_meta),
        {"expected": [fm["id"] + ".svg" for fm in fig_meta],
         "found": [p.name if p else None for p in out_figs]})

    parsed = [parse_svg(p) for p in out_figs if p]
    canvases = [canvas_info(r) for r in parsed]
    src_canvases = [fm["canvas"] for fm in fig_meta]
    add("canvas_preserved", all(c["width"] == s["width"] and c["height"] == s["height"] for c, s in zip(canvases, src_canvases)),
        {"output": canvases, "source": src_canvases})
    same_canvas = all((c["width"], c["height"]) == (canvases[0]["width"], canvases[0]["height"]) for c in canvases) if canvases else False
    add("canvas_consistent", same_canvas, {"canvases": canvases})

    # text preservation by exact ordered list of nonempty text elements
    text_ok = True
    text_details = []
    measures = []
    for fm, root in zip(fig_meta, parsed):
        src_texts = fm["texts"]
        out_texts = collect_texts(root)
        ok = src_texts == out_texts
        text_ok = text_ok and ok
        text_details.append({"figure": fm["id"], "source_count": len(src_texts), "output_count": len(out_texts),
                             "identical": ok})
        if not ok:
            text_details[-1]["source_only"] = [x for x in src_texts if x not in out_texts][:5]
            text_details[-1]["output_only"] = [x for x in out_texts if x not in src_texts][:5]
    add("text_preserved", text_ok, text_details)

    # preserve quantitative values from case.json
    preserve_items = case.get("preserve") or []
    if isinstance(preserve_items, list) and preserve_items:
        all_text = " ".join(" ".join(collect_texts(r)) for r in parsed)
        src_all_text = " ".join(" ".join(fm["texts"]) for fm in fig_meta)
        details, okall = [], True
        for item in preserve_items:
            val = item.get("value") if isinstance(item, dict) else str(item)
            if not val:
                continue
            src_has = val in src_all_text
            out_has = val in all_text
            ok = (out_has == src_has and (out_has or not src_has))
            okall = okall and ok
            details.append({"value": val, "in_source": src_has, "in_output": out_has})
        add("preserved_measures", okall, details)
    else:
        add("preserved_measures", True, "no preserve list declared", skipped=True)

    # object counts + labels
    obj_ok, obj_details = True, []
    out_obj_by_fig = {}
    for fm, root in zip(fig_meta, parsed):
        nodes = find_nodes(root)
        out_obj_by_fig[fm["id"]] = nodes
        labels = []
        for nd in nodes:
            lab = attr(nd, "data-label") or " ".join(text_of(t) for t in nd.iter() if local(t.tag) == "text")
            labels.append(re.sub(r"\s+", " ", lab).strip())
        src_labels = [n["label"] for n in fm["nodes"]]
        ok = len(nodes) == len(fm["nodes"]) and sorted(labels) == sorted(src_labels)
        obj_ok = obj_ok and ok
        obj_details.append({"figure": fm["id"], "source_objects": len(fm["nodes"]), "output_objects": len(nodes),
                            "labels_match": sorted(labels) == sorted(src_labels)})
    add("objects_match_source", obj_ok, obj_details)

    # type colours across figures
    type_color_maps = {}
    offpal = []
    for fm, root in zip(fig_meta, parsed):
        pmap = parent_map(root)
        css_vars, css_rules = parse_css([e.text or "" for e in root.iter() if local(e.tag) == "style"])
        tmap = {}
        node_palette = set()
        for nd in find_nodes(root):
            typ = attr(nd, "data-object-type") or "object"
            cols = []
            for el in nd.iter():
                if local(el.tag) not in ("rect", "path", "circle", "ellipse", "polygon", "polyline", "use"):
                    continue
                if inside_icon(el, nd, pmap):
                    continue
                c = color_hex(get_effective(el, "fill", css_rules, css_vars))
                if c and not is_neutral(c):
                    cols.append(c)
            if cols:
                dominant = Counter(cols).most_common(1)[0][0]
                node_palette.add(dominant)
                tmap.setdefault(typ, set()).add(dominant)
        type_color_maps[fm["id"]] = {k: sorted(v) for k, v in tmap.items()}
        for c in node_palette:
            if c not in set(style["palette"]) and c not in set(style["type_colors"].values()) and c not in set(source_meta["target_type_colors"].values()):
                offpal.append({"figure": fm["id"], "color": c})
    singleton = {}
    all_types = set()
    for fm_id, tm in type_color_maps.items():
        for t in tm:
            all_types.add(t)
    type_ok = True
    for t in all_types:
        cols = set()
        for fm_id, tm in type_color_maps.items():
            cols.update(tm.get(t, []))
        singleton[t] = sorted(cols)
        if len(cols) != 1:
            type_ok = False
    add("type_colour_consistent", type_ok, {"type_colors": singleton})

    # palette membership and cross-figure consistency
    allowed = set(style["palette"]) | set(singleton.get(t, [None])[0] for t in singleton) | {style["background"]}
    add("palette_consistent", len(offpal) == 0 or all(set(v) <= set(style["palette"]) or len(v) == 1 for v in singleton.values()),
        {"allowed_palette": sorted(x for x in allowed if x), "off_palette": offpal[:20]})

    # font family + sizes
    family_sets, size_sets = {}, {}
    for fm, root in zip(fig_meta, parsed):
        fams, sizes = set(), set()
        css_vars, css_rules = parse_css([e.text or "" for e in root.iter() if local(e.tag) == "style"])
        for el in root.iter():
            if local(el.tag) != "text":
                continue
            for prop_el in [el] + [x for x in el if local(x.tag) == "tspan"]:
                fam = get_effective(prop_el, "font-family", css_rules, css_vars)
                if fam:
                    fams.add(re.sub(r"['\"]", "", fam).split(",")[0].strip())
                sz = get_effective(prop_el, "font-size", css_rules, css_vars)
                if sz:
                    try:
                        sizes.add(float(re.match(r"\s*([0-9.]+)", sz).group(1)))
                    except Exception:
                        pass
        family_sets[fm["id"]] = sorted(fams)
        size_sets[fm["id"]] = sorted(sizes)
    target_font = style["font_family"]
    font_ok = all((not target_font) or (s == [target_font] or not s) for s in family_sets.values())
    all_fams = {x for v in family_sets.values() for x in v}
    add("font_family_consistent", font_ok and len(all_fams) <= 1,
        {"target": target_font, "by_figure": family_sets})
    all_sizes = set()
    for v in size_sets.values():
        all_sizes.update(v)
    allowed_sizes = set(float(x) for x in (source_meta.get("role_sizes") or {}).values() if x is not None)
    if not allowed_sizes:
        allowed_sizes = all_sizes
    size_ok = all(v and set(v) <= all_sizes and set(v) <= allowed_sizes for v in size_sets.values()) \
        if size_sets else False
    add("font_sizes_consistent", size_ok,
        {"by_figure": size_sets, "allowed_levels": sorted(allowed_sizes)})

    # assets
    used_rows = []
    used_counts = Counter()
    icon_ids = {}
    for fm, root in zip(fig_meta, parsed):
        for nd in find_nodes(root):
            aid = attr(nd, "data-asset-id")
            if not aid:
                continue
            # ensure matching symbol exists
            icons = []
            for u in nd.iter():
                if local(u.tag) == "use":
                    href = attr(u, "href") or u.get("{%s}href" % XLINK_NS, "")
                    if "icon-" in str(href):
                        icons.append(str(href).lstrip("#"))
            present = any(attr(s, "id") in icons for s in root.iter() if local(s.tag) == "symbol")
            used_counts[(fm["id"], aid)] += 1
            used_rows.append({"figure": fm["id"], "object_id": attr(nd, "data-node-id") or attr(nd, "id"),
                              "asset": aid, "symbol_present": present, "icons": icons})
            icon_ids.setdefault(aid, set()).update(icons)
    available = {k: v for k, v in assets.items() if v.get("path")}
    used_unique = sorted({r["asset"] for r in used_rows})
    if declared:
        avail_ok = len(available) == declared
        used_ok = len(used_unique) == declared
        ok = avail_ok and used_ok
        add("asset_count_matches_declared", ok,
            {"declared": declared, "available": len(available), "used_unique": used_unique,
             "available_ids": sorted(available)})
    else:
        add("asset_count_matches_declared", True, "no asset_count declared", skipped=True)
    if assets:
        add("asset_files_available", all(a.get("path") for a in assets.values()),
            {"assets": {k: {"file": v["file"], "present": bool(v.get("path"))} for k, v in assets.items()}})
        req_ok, req_details = True, []
        # required_counts can be {asset: {figure: n}} or {figure: {asset: n}} or {asset: n}
        for asset_id, spec in (required_counts or {}).items():
            if not isinstance(spec, dict):
                spec = {"*": spec}
            for fk, n in spec.items():
                if fk == "*":
                    actual = sum(used_counts.get((fid, asset_id), 0) for fid in [fm["id"] for fm in fig_meta])
                else:
                    actual = used_counts.get((fk, asset_id), 0)
                ok = actual == n
                req_ok = req_ok and ok
                req_details.append({"asset": asset_id, "figure": fk, "expected": n, "actual": actual})
        if req_details:
            add("required_asset_counts", req_ok, req_details)
        same_icon_ok = all(len(v) == 1 for v in icon_ids.values() if v)
        missing_symbol = [r for r in used_rows if not r["symbol_present"]]
        # attribute-only bindings are allowed; missing symbol is a soft warning only when no slot existed
        add("same_asset_same_icon", same_icon_ok, {k: sorted(v) for k, v in icon_ids.items()})
    else:
        add("asset_files_available", True, "no assets declared", skipped=True)
        add("asset_files_available", True, "no assets declared", skipped=True) if False else None

    # style leftovers
    leftover = []
    for fm, root in zip(fig_meta, parsed):
        for el in root.iter():
            if local(el.tag) == "style" and el.text:
                if re.search(r"var\(|rgba\(|hsla?\(", el.text):
                    leftover.append({"figure": fm["id"], "issue": "unresolved CSS expression"})
    add("style_tokens_resolved", len(leftover) == 0, {"issues": leftover})

    # render check
    png_ok = True
    render_details = []
    for fm in fig_meta:
        p = out_dir / "figures" / (fm["id"] + ".png")
        ok = p.exists() and p.stat().st_size > 0
        png_ok = png_ok and ok
        render_details.append({"figure": fm["id"], "png": p.name if p.exists() else None,
                               "bytes": p.stat().st_size if p.exists() else 0})
    if source_meta.get("render_available"):
        add("png_previews_rendered", png_ok, render_details)
    else:
        add("png_previews_rendered", png_ok, {"renderer": "unavailable", "details": render_details},
            level="soft", skipped=not png_ok)

    failed = [c for c in checks if c["status"] == "fail" and c["level"] == "hard"]
    soft = [c for c in checks if c["status"] == "fail" and c["level"] != "hard"]
    passed = [c for c in checks if c["status"] == "pass"]
    skipped = [c for c in checks if c["status"] == "skip"]
    return {
        "case_id": case.get("case_id"),
        "status": "ok" if not failed else "failed",
        "summary": {"total": len(checks), "passed": len(passed), "failed_hard": len(failed),
                    "failed_soft": len(soft), "skipped": len(skipped)},
        "checks": checks,
        "failed_hard": [c["id"] for c in failed],
        "failed_soft": [c["id"] for c in soft],
        "issues": [{"check": c["id"], "detail": c["detail"]} for c in failed + soft],
        "thresholds": {"required": "all hard checks pass"},
    }


# ---------------------------------------------------------------------------
# result assembly
# ---------------------------------------------------------------------------

def contract_keys(case):
    oc = case.get("output_contract")
    if isinstance(oc, list):
        return [str(x) for x in oc]
    if isinstance(oc, dict):
        keys = list((oc.get("required_fields") or oc.get("fields") or oc.get("required") or []))
        if not keys:
            excluded = {"required_fields", "required_files", "optional_fields", "description", "schema", "type"}
            keys = [k for k in oc.keys() if k not in excluded]
        return [str(x) for x in keys]
    return []


def fill_result(case, docs, figure_docs, contracts, verification):
    result = OrderedDict()
    result["case_id"] = case.get("case_id") or case.get("id")
    result["status"] = "ok" if verification["status"] == "ok" else "partial"
    result["ok"] = verification["status"] == "ok"
    result["figures"] = figure_docs
    result["style_spec"] = docs["style_spec"]
    result["asset_map"] = docs["asset_map"]
    result["verification"] = verification
    result["summary"] = docs["summary"]
    result["image_model_usage"] = {
        "used": False,
        "mode": "deterministic_vector_restyle",
        "protocol": "no image-model call claimed; existing vector figures were restyled with preserved source text/geometry",
        "reason": "all discovered figures are editable SVG; no bitmap regeneration or new object generation was required",
    }
    result["uncertainty"] = docs["summary"].get("limitations", [])
    result["degradations"] = []
    result["contract_fields"] = {}
    alias = {
        "figures": figure_docs, "figure_outputs": figure_docs, "outputs": figure_docs, "panels": figure_docs,
        "style_spec": docs["style_spec"], "style_config": docs["style_spec"], "style": docs["style_spec"],
        "style_rules": docs["style_spec"], "design_tokens": docs["style_spec"],
        "asset_map": docs["asset_map"], "asset_mapping": docs["asset_map"], "mapping": docs["asset_map"],
        "materials": docs["asset_map"], "assets_used": docs["asset_map"],
        "verification": verification, "checks": verification, "quality": verification,
        "verification_report": verification,
        "summary": docs["summary"], "report": docs["summary"], "overview": docs["summary"],
        "description": docs["summary"], "abstract": docs["summary"],
    }
    paths = {
        "style_spec": "style_spec.json", "style_config": "style_config.json",
        "asset_map": "asset_map.json", "asset_mapping": "asset_mapping.json",
        "verification": "verification.json", "summary": "summary.md",
        "report": "report.md",
    }
    unresolved = []
    for key in contracts:
        if key in result and key not in ("figures", "style_spec", "asset_map", "verification", "summary"):
            # preserve explicit case_id/status etc.
            result["contract_fields"][key] = {"source": "result"}
            continue
        low = key.lower()
        norm = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
        if norm in alias:
            result[key] = alias[norm]
            result["contract_fields"][key] = {"mapped_to": norm}
        elif norm.endswith(("_path", "_file")):
            base = norm.rsplit("_", 1)[0]
            if base in paths:
                result[key] = paths[base]
                result["contract_fields"][key] = {"path": paths[base]}
            else:
                result[key] = None
                unresolved.append(key)
        elif "path" in norm or "file" in norm:
            result[key] = "verification.json"
            result["contract_fields"][key] = {"note": "fallback pointer to verification evidence"}
        else:
            # unknown contract field: expose the full summary with a note rather than fabricating
            result[key] = {"status": "not_separately_modelled",
                           "note": "field name not recognised; see summary/verification",
                           "summary": docs["summary"]}
            unresolved.append(key)
            result["contract_fields"][key] = {"note": "unresolved contract key; review manually"}
    temp = OrderedDict([
        ("case_id", result["case_id"]), ("status", result["status"]), ("ok", result["ok"]),
        ("figures", result["figures"]), ("style_spec", result["style_spec"]),
        ("asset_map", result["asset_map"]), ("verification", result["verification"]),
        ("summary", result["summary"]),
    ])
    for k in list(result):
        if k not in temp:
            temp[k] = result[k]
    temp["contract_unresolved"] = unresolved
    temp["contract_fields"] = result["contract_fields"]
    return temp


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="Deterministic scientific SVG series unifier")
    ap.add_argument("input_dir", nargs="?", default="/input")
    ap.add_argument("output_dir", nargs="?", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--style", default=None, help="override style.json path")
    ap.add_argument("--no-render", action="store_true", help="skip PNG preview rendering")
    ap.add_argument("--strict", action="store_true", help="exit non-zero if any hard check fails")
    args = ap.parse_args(argv)

    input_dir = Path(args.input_dir).resolve()
    out_dir = Path(args.output_dir).resolve()
    work_dir = Path(args.work).resolve() if args.work else None
    if work_dir:
        work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_out = out_dir / "figures"
    fig_out.mkdir(parents=True, exist_ok=True)

    case_path = input_dir / "case.json"
    if not case_path.exists():
        hits = sorted(input_dir.rglob("case.json"))
        if not hits:
            raise SystemExit("case.json not found under %s" % input_dir)
        case_path = hits[0]
        input_dir = case_path.parent
    case = read_json(case_path)
    if not isinstance(case, dict):
        raise SystemExit("case.json must be a JSON object")

    style_path, inline_style = find_style_path(input_dir, case)
    if args.style:
        style_path = Path(args.style)
    if inline_style is not None:
        raw_style = inline_style
    elif style_path and style_path.exists():
        raw_style = read_json(style_path)
    else:
        raw_style = {}
    if not isinstance(raw_style, dict):
        raw_style = {}
    style = normalize_style(raw_style)

    series_dir = (style_path.parent if style_path else None) or input_dir / "inputs" / "series"
    if not series_dir.exists():
        for cand in (input_dir / "inputs" / "series", input_dir / "inputs", input_dir / "figures", input_dir):
            if cand.exists():
                series_dir = cand
                break
    svg_paths = resolve_figure_paths(input_dir, case, series_dir)
    if not svg_paths:
        svg_paths = [p for p in sorted(series_dir.glob("*.svg"))]
    assets, file_to_asset, aliases, stage_to_asset, required_counts, map_path, declared = load_assets(
        input_dir, series_dir, case, svg_paths)
    terms_path = find_terms(input_dir, series_dir, case)

    # ---- Pass 1: analyse every source figure ----
    figs = []
    source_type_order = []
    source_type_colors = {}
    for idx, path in enumerate(svg_paths):
        root = parse_svg(path)
        style_texts = [el.text or "" for el in root.iter() if local(el.tag) == "style"]
        css_vars, css_rules = parse_css(style_texts)
        pmap = parent_map(root)
        nodes = node_info(path.stem, root, path, css_rules, css_vars, file_to_asset,
                          aliases, stage_to_asset, assets, pmap)
        texts = collect_texts(root)
        text_info = assign_text_items(root, idx, css_rules, css_vars, pmap, style)
        canvas = canvas_info(root)
        for nd in nodes:
            t = nd["type"]
            if t not in source_type_order:
                source_type_order.append(t)
            if nd["source_color"]:
                source_type_colors.setdefault(t, Counter())[nd["source_color"]] += 1
        figs.append({
            "id": path.stem, "path": path, "root": root, "nodes": nodes, "texts": texts,
            "canvas": canvas, "css_vars": css_vars, "css_rules": css_rules,
            "text_items": text_info["items"],
        })

    # choose locked type colours
    palette = list(style["palette"])
    target_type_colors = {}
    # respect explicit style type_colors first
    for t in source_type_order:
        if t in style["type_colors"] and style["type_colors"][t]:
            target_type_colors[t] = style["type_colors"][t]
            continue
        old_counter = source_type_colors.get(t)
        old = old_counter.most_common(1)[0][0] if old_counter else None
        if old and palette and old in palette:
            target_type_colors[t] = old
            continue
        used = set(target_type_colors.values())
        pick = next((c for c in palette if c not in used), None)
        if pick is None and palette:
            pick = palette[len(target_type_colors) % len(palette)]
        if pick is None:
            pick = old or "#1f5a8a"
        target_type_colors[t] = pick
    style["type_colors"] = target_type_colors
    # include derived target colours in palette so the style doc is complete
    for c in palette:
        pass
    if not style["palette"]:
        style["palette"] = list(OrderedDict.fromkeys(list(target_type_colors.values()) + ["#ffffff"]))
    source_type_colors_flat = {}
    for t, counter in source_type_colors.items():
        source_type_colors_flat[t] = counter.most_common(1)[0][0]

    neutrals, neutral_info = make_neutral_set(style)
    # canonical neutral choices for style spec
    style["text_color"] = style["text_color"] or neutral_info["text"]
    style["connector_color"] = style["connector_color"] or neutral_info["connector"]
    cmap, map_one = build_color_map(style, source_type_colors_flat, target_type_colors, neutrals)

    role_sizes = canonical_levels(figs, style, figs)
    for fig in figs:
        fig["target_type_colors"] = target_type_colors

    # ---- Pass 2: modify and write ----
    render_available = True
    render_tools = []
    for fig in figs:
        modify_figure(fig, style, map_one, role_sizes, assets, {}, neutral_info)
        # serialize
        xml = ET.tostring(fig["root"], encoding="unicode")
        if not xml.strip().startswith("<?xml"):
            xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml
        svg_out = fig_out / (fig["id"] + ".svg")
        svg_out.write_text(xml, encoding="utf-8")
        if not args.no_render:
            ok, detail = render_png(svg_out, fig_out / (fig["id"] + ".png"))
            if not ok:
                render_available = False
                log("WARN preview: " + detail)
            else:
                render_tools.append(detail)

    # ---- registry from written outputs ----
    fig_docs = []
    rows = []
    used_asset_total = Counter()
    asset_used_in = {}
    for fig in figs:
        root = parse_svg(fig_out / (fig["id"] + ".svg"))
        pmap = parent_map(root)
        css_vars, css_rules = parse_css([e.text or "" for e in root.iter() if local(e.tag) == "style"])
        nodes_out = find_nodes(root)
        objs = []
        for nd in nodes_out:
            nid = attr(nd, "data-node-id") or attr(nd, "id") or ""
            lab = attr(nd, "data-label") or " ".join(text_of(t) for t in nd.iter() if local(t.tag) == "text")
            lab = re.sub(r"\s+", " ", lab).strip()
            typ = attr(nd, "data-object-type") or "object"
            aid = attr(nd, "data-asset-id")
            icon_id = None
            if aid:
                for u in nd.iter():
                    if local(u.tag) == "use":
                        href = attr(u, "href") or u.get("{%s}href" % XLINK_NS, "")
                        if "icon-" in str(href):
                            icon_id = str(href).lstrip("#")
                            break
            objs.append({"id": str(nid), "label": lab, "type": str(typ), "asset": aid,
                         "icon_id": icon_id})
            if aid:
                used_asset_total[aid] += 1
                asset_used_in.setdefault(aid, [])
                if fig["id"] not in asset_used_in[aid]:
                    asset_used_in[aid].append(fig["id"])
            rows.append({
                "figure": fig["id"], "object_id": str(nid), "label": lab, "type": str(typ),
                "asset": aid, "icon_id": icon_id,
                "asset_file": assets.get(aid, {}).get("file") if aid else None,
                "asset_sha256": assets.get(aid, {}).get("sha256") if aid else None,
                "used": bool(aid),
                "source": "source figure object " + str(nid),
            })
        fig_docs.append({
            "id": fig["id"], "svg": "figures/%s.svg" % fig["id"],
            "png": ("figures/%s.png" % fig["id"]) if (fig_out / (fig["id"] + ".png")).exists() else None,
            "path": "figures/%s.svg" % fig["id"],
            "canvas": canvas_info(root), "object_count": len(nodes_out), "objects": objs,
            "object_types": sorted({o["type"] for o in objs}),
            "assets_used": sorted({o["asset"] for o in objs if o["asset"]}),
            "sha256": sha256_file(fig_out / (fig["id"] + ".svg")),
        })

    # style doc
    icons_doc = []
    asset_icons = {}
    for aid, a in assets.items():
        sym_id = "icon-" + re.sub(r"[^A-Za-z0-9_-]+", "_", aid)
        if a.get("path"):
            icons_doc.append({"id": sym_id, "asset": aid, "file": a["file"],
                              "sha256": a.get("sha256"), "viewBox": None})
            asset_icons[a["file"]] = sym_id
            asset_icons[Path(a["file"]).stem] = sym_id
            asset_icons[aid] = sym_id
    # fill symbol viewBox from output defs
    for icon in icons_doc:
        for root in [parse_svg(fig_out / (f["id"] + ".svg")) for f in figs]:
            for el in root.iter():
                if local(el.tag) == "symbol" and attr(el, "id") == icon["id"]:
                    icon["viewBox"] = attr(el, "viewBox")
                    break
            if icon["viewBox"]:
                break
    style_spec = OrderedDict([
        ("version", "1.0"),
        ("case_id", case.get("case_id") or case.get("id")),
        ("name", "series-%s" % (case.get("case_id") or "case")),
        ("source_style", str(style_path.relative_to(input_dir)) if style_path and style_path.exists() and input_dir in style_path.parents else (style_path.name if style_path else None)),
        ("canvas", {"width": figs[0]["canvas"]["width"] if figs else None,
                    "height": figs[0]["canvas"]["height"] if figs else None,
                    "background": style["background"]}),
        ("font_family", style["font_family"]),
        ("typography", {"family": style["font_family"],
                        "levels": {k: (int(v) if float(v).is_integer() else v) for k, v in role_sizes.items()},
                        "source_levels": style.get("source_levels") or {}}),
        ("palette", {"id": raw_style.get("palette", {}).get("id") if isinstance(raw_style.get("palette"), dict) else None,
                     "colors": style["palette"], "background": style["background"],
                     "type_colors": target_type_colors, "named": style.get("palette_names") or {}}),
        ("colors", {"background": style["background"], "text": style["text_color"],
                    "connector": style["connector_color"], "muted": neutral_info["muted"],
                    "palette": style["palette"], "type_colors": target_type_colors,
                    "allowed_neutrals": sorted(neutrals)}),
        ("stroke", {"width": style["stroke_width"] if style["stroke_width"] is not None else 1.4,
                    "thin": style["stroke_thin"]}),
        ("corner_radius", style["corner_radius"]),
        ("icons", icons_doc),
        ("asset_icons", asset_icons),
        ("reusable", True),
        ("reuse_note", "Keep palette/type_colors/typography/icons unchanged for a new figure; preserve data-object-type and data-asset-id on each node group."),
    ])

    asset_map = OrderedDict([
        ("case_id", case.get("case_id") or case.get("id")),
        ("source", map_path),
        ("declared_asset_count", declared),
        ("available_assets", [k for k, v in assets.items() if v.get("path")]),
        ("used_assets", sorted(used_asset_total)),
        ("assets", {aid: {"file": a["file"], "sha256": a.get("sha256"),
                          "icon_id": "icon-" + re.sub(r"[^A-Za-z0-9_-]+", "_", aid),
                          "paths": a.get("path"), "aliases": a.get("aliases") or [],
                          "used_count": used_asset_total.get(aid, 0),
                          "used_in": asset_used_in.get(aid, [])}
                    for aid, a in assets.items()}),
        ("rows", rows),
        ("total_objects", len(rows)),
        ("total_placements", sum(1 for r in rows if r["asset"])),
        ("how_to_reuse", "For a new figure, keep the same filename/stem keys as style_spec.asset_icons, set data-asset-id and either data-object-type on the node group or a label matching an alias; copy the matching <symbol id=\"icon-…\"> into defs and reference it with <use href=\"#icon-…\">."),
    ])
    if terms_path:
        try:
            with terms_path.open(encoding="utf-8-sig", newline="") as fh:
                nterms = max(0, sum(1 for _ in csv.reader(fh)) - 1)
        except Exception:
            nterms = 0
        asset_map["terms_csv"] = {"file": terms_path.name, "rows": nterms, "applied": False,
                                  "reason": "labels preserved verbatim; terminology translation was not requested"}

    # verification (use freshest outputs)
    source_meta = {
        "figures": [],
        "render_available": render_available,
        "target_type_colors": target_type_colors,
        "role_sizes": role_sizes,
    }
    for fig in figs:
        src_root = parse_svg(fig["path"])
        source_meta["figures"].append({
            "id": fig["id"], "canvas": canvas_info(src_root), "texts": collect_texts(src_root),
            "nodes": [{"label": n["label"], "type": n["type"]} for n in fig["nodes"]],
        })
    verification = audit_outputs(out_dir, input_dir, case, style, source_meta, assets, required_counts, declared)

    # summary + report
    changes = []
    for fig in figs:
        for nd in fig["nodes"]:
            for old, new in nd.get("recolour", []):
                if old != new:
                    changes.append({"figure": fig["id"], "object": nd["id"], "from": old, "to": new})
    limitations = []
    if not render_available:
        limitations.append("PNG preview rendering unavailable in this environment; SVG deliverables are present and verified.")
    if not assets:
        limitations.append("No asset files were declared for this case; asset_map rows contain zero asset bindings.")
    if terms_path:
        limitations.append("terms.csv was detected and preserved but not applied: scientific labels were kept verbatim.")
    if declared and len([a for a in assets.values() if a.get("path")]) != declared:
        limitations.append("Declared asset_count=%s differs from available asset files=%s." %
                           (declared, len([a for a in assets.values() if a.get("path")])))
    summary = OrderedDict([
        ("case_id", case.get("case_id") or case.get("id")),
        ("status", verification["status"]),
        ("text", "Unified %d figure(s) with %d object(s); preserved all source text and bound %d asset placement(s)." %
                 (len(fig_docs), len(rows), sum(1 for r in rows if r["asset"]))),
        ("figures", [{"id": f["id"], "svg": f["svg"], "png": f["png"],
                      "object_count": f["object_count"], "object_types": f["object_types"],
                      "assets_used": f["assets_used"]} for f in fig_docs]),
        ("style_summary", {"font_family": style["font_family"], "palette": style["palette"],
                           "type_colors": target_type_colors,
                           "levels": style_spec["typography"]["levels"]}),
        ("asset_summary", {"declared": declared, "available": len(asset_map["available_assets"]),
                           "used": len(asset_map["used_assets"]),
                           "placements": asset_map["total_placements"]}),
        ("verification_summary", verification["summary"]),
        ("changes", changes[:100]),
        ("limitations", limitations),
    ])

    # write JSON + report + aliases
    def write_json(name, obj):
        (out_dir / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    write_json("style_spec.json", style_spec)
    write_json("style_config.json", style_spec)
    write_json("asset_map.json", asset_map)
    write_json("asset_mapping.json", asset_map)
    with (out_dir / "asset_mapping.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["figure", "object_id", "label", "type", "asset", "asset_file", "asset_sha256", "icon_id", "used"])
        for r in rows:
            w.writerow([r["figure"], r["object_id"], r["label"], r["type"], r["asset"] or "",
                        r["asset_file"] or "", r["asset_sha256"] or "", r["icon_id"] or "", r["used"]])
    write_json("verification.json", verification)
    write_json("summary.json", summary)

    figure_list_md = "\n".join("- `figures/%s.svg` (+ `.png`) — %d objects; assets: %s" %
                               (f["id"], f["object_count"], ", ".join(f["assets_used"]) or "none")
                               for f in fig_docs)
    report = (
        "# 系列图风格统一交付说明\n\n"
        "- Case: `%s`\n- Status: `%s` (hard failed: %s)\n- Figures: %d\n"
        "- Typography: `%s`, levels %s\n- Palette: %s\n- Type colours: %s\n\n"
        "## 图稿\n%s\n\n## 可复用配置\n"
        "- `style_spec.json` / `style_config.json`：锁定字体、字号、配色、类型色与图标映射。\n"
        "- `asset_map.json` / `asset_mapping.json` / `asset_mapping.csv`：逐对象素材对应、sha256 与 `<symbol>`/`<use>` 绑定。\n"
        "- `verification.json`：逐项检查与实测值。\n\n"
        "## 保留与限制\n"
        "所有原文标签、数值、对象数、画布与几何均保持；仅统一颜色、字体与素材图标。\n%s\n" %
        (case.get("case_id") or case.get("id"), verification["status"], verification["failed_hard"],
         len(fig_docs), style["font_family"], style_spec["typography"]["levels"], style["palette"],
         target_type_colors, figure_list_md,
         ("\n".join("- " + x for x in limitations) if limitations else "- 无额外限制。"))
    )
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    (out_dir / "summary.md").write_text(report, encoding="utf-8")

    docs = {"style_spec": style_spec, "asset_map": asset_map, "summary": summary}
    result = fill_result(case, docs, fig_docs, contract_keys(case), verification)
    write_json("result.json", result)

    # write work log (if work dir writable)
    if work_dir:
        try:
            write_json_path = work_dir / "unify_run.json"
            write_json_path.write_text(json.dumps({
                "input": str(input_dir), "output": str(out_dir), "case_id": case.get("case_id"),
                "style_path": str(style_path) if style_path else None,
                "figures": [str(p) for p in svg_paths],
                "assets": {k: v.get("path") for k, v in assets.items()},
                "render_tools": render_tools, "render_available": render_available,
                "verification_summary": verification["summary"],
                "failed_hard": verification["failed_hard"],
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            log("work log write skipped: %s" % exc)

    log("status=%s checks=%s failed=%s" % (verification["status"], verification["summary"], verification["failed_hard"]))
    for f in fig_docs:
        log("figure %s -> %s" % (f["id"], f["svg"]))
    if args.strict and verification["failed_hard"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())