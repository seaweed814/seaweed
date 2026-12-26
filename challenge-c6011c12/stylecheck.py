"""Check visual-token consistency across a finished figure series.

Usage:
  python stylecheck.py build_dir stylecheck.json                 # warnings only
  python stylecheck.py build_dir stylecheck.json style.json      # hard fail off-whitelist
  python stylecheck.py extract refdir style.json                 # draft whitelist from SVG/PNG refs

style.json whitelist (from the case's reference style rules), any subset:
  {"fill": ["#1F2937"], "stroke": ["#1F2937"], "stroke-width": ["3"],
   "font-family": ["Arial"], "font-size": ["18"], "font-weight": ["600"],
   "stroke-linecap": ["round"], "stroke-linejoin": ["round"]}
Only attributes present in the whitelist are enforced.  Colors are compared
canonicalized (#abc -> #AABBCC, rgb(170,187,204) -> #AABBCC, named CSS colors
-> #RRGGBB); values inside style="..." and <style> declarations are included,
so SVG files produced by editors/Illustrator are not silently missed.
"""
from pathlib import Path
import json
import re
import sys
import xml.etree.ElementTree as ET

ATTRS = [
    ("fill", "color"), ("stroke", "color"), ("stroke-width", "num"),
    ("font-family", "font"), ("font-size", "num"), ("font-weight", "num"),
    ("font-style", "word"), ("text-anchor", "word"),
    ("stroke-linecap", "word"), ("stroke-linejoin", "word"),
    ("opacity", "num"), ("fill-opacity", "num"), ("stroke-opacity", "num"),
]
COLOR_KEYS = {"fill", "stroke", "color", "stop-color", "flood-color"}
FONT_KEYS = {"font-family"}
NUM_KEYS = {"stroke-width", "font-size", "font-weight", "opacity",
            "fill-opacity", "stroke-opacity"}
WORD_KEYS = {"stroke-linecap", "stroke-linejoin", "font-style", "text-anchor"}
ALL_KEYS = COLOR_KEYS | FONT_KEYS | NUM_KEYS | WORD_KEYS

NAMED = {
    "black": "#000000", "white": "#FFFFFF", "red": "#FF0000", "green": "#008000",
    "blue": "#0000FF", "yellow": "#FFFF00", "gray": "#808080", "grey": "#808080",
    "silver": "#C0C0C0", "maroon": "#800000", "navy": "#000080", "teal": "#008080",
    "purple": "#800080", "orange": "#FFA500", "brown": "#A52A2A", "pink": "#FFC0CB",
    "cyan": "#00FFFF", "aqua": "#00FFFF", "magenta": "#FF00FF", "fuchsia": "#FF00FF",
    "lime": "#00FF00", "olive": "#808000", "darkgray": "#A9A9A9", "darkgrey": "#A9A9A9",
    "lightgray": "#D3D3D3", "lightgrey": "#D3D3D3", "gold": "#FFD700",
}

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False),
                       encoding="utf8")

def _rgbhex(r, g, b):
    return "#%02X%02X%02X" % (max(0, min(255, int(round(r)))),
                              max(0, min(255, int(round(g)))),
                              max(0, min(255, int(round(b)))))

def canon_color(v):
    """Return #RRGGBB or None for non-color tokens (none/url/currentColor/inherit)."""
    s = str(v).strip().strip('"\'')
    if not s:
        return None
    low = s.lower()
    if low in ("none", "transparent", "inherit", "currentcolor", "initial", "unset"):
        return None
    if low.startswith("url(") or low.startswith("var("):
        return None
    if low.startswith("#"):
        h = low[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h[:3])
        elif len(h) in (6, 8):
            h = h[:6]
        else:
            return s
        if re.fullmatch("[0-9a-f]{6}", h):
            return "#" + h.upper()
        return s
    m = re.fullmatch(r"rgba?\(([^)]+)\)", low)
    if m:
        parts = [p.strip() for p in re.split(r"[,\s/]+", m.group(1)) if p.strip()]
        if len(parts) >= 3:
            try:
                if any(p.endswith("%") for p in parts[:3]):
                    rgb = [float(p.rstrip("%")) * 2.55 for p in parts[:3]]
                else:
                    rgb = [float(p) for p in parts[:3]]
                return _rgbhex(*rgb)
            except ValueError:
                return s
    if low in NAMED:
        return NAMED[low]
    try:
        from PIL import ImageColor
        rgb = ImageColor.getrgb(low)
        return _rgbhex(*rgb[:3])
    except Exception:
        return s

def canon_font(v):
    s = re.sub(r"\s+", " ", str(v).strip())
    parts = [p.strip().strip('"\'') for p in s.split(",")]
    return ", ".join(p for p in parts if p)

def canon_num(v):
    s = str(v).strip().strip('"\'')
    s = re.sub(r"(?i)px$", "", s)
    try:
        x = float(s)
        return str(int(x)) if x.is_integer() else ("%.6g" % x)
    except ValueError:
        return s

def canon(attr, v):
    attr = attr.lower()
    if attr in COLOR_KEYS:
        return canon_color(v)
    if attr in FONT_KEYS:
        return canon_font(v) or None
    if attr in NUM_KEYS:
        return canon_num(v)
    if attr in WORD_KEYS:
        return str(v).strip().lower()
    return str(v).strip()

def _style_decls(s):
    """Yield (property, value) from a CSS declaration block or style='' value."""
    s = re.sub(r"/\*.*?\*/", "", str(s), flags=re.S)
    for m in re.finditer(r"([A-Za-z-]+)\s*:\s*([^;{}]+)", s):
        key = m.group(1).strip().lower()
        val = re.sub(r"\s*!important\s*$", "", m.group(2).strip(), flags=re.I)
        yield key, val

def _decl_tokens(decls):
    out = {}
    for k, v in decls:
        if k not in ALL_KEYS:
            continue
        c = canon(k, v)
        if c:
            out.setdefault(k, set()).add(c)
    return out

def _merge(dst, src):
    for k, vals in src.items():
        dst.setdefault(k, set()).update(vals)

def tokens(svg):
    """Canonical token sets from attributes, style="" and <style> text."""
    text = Path(svg).read_text(encoding="utf-8", errors="replace")
    found = {}
    try:
        root = ET.fromstring(text)
        for el in root.iter():
            # drop namespace on tag/attributes
            for k, v in list(el.attrib.items()):
                key = k.split("}")[-1].lower()
                if key == "style":
                    _merge(found, _decl_tokens(_style_decls(v)))
                elif key in ALL_KEYS:
                    c = canon(key, v)
                    if c:
                        found.setdefault(key, set()).add(c)
            if el.tag.split("}")[-1].lower() == "style" and el.text:
                _merge(found, _decl_tokens(_style_decls(el.text)))
    except ET.ParseError:
        # fallback: declaration attributes and style blocks without XML parser
        for key in ALL_KEYS:
            for m in re.finditer(r'(?<![\w-])' + re.escape(key) + r'\s*=\s*"([^"]+)"', text):
                c = canon(key, m.group(1))
                if c:
                    found.setdefault(key, set()).add(c)
        for m in re.finditer(r"<style[^>]*>(.*?)</style>", text, flags=re.S | re.I):
            _merge(found, _decl_tokens(_style_decls(m.group(1))))
        for m in re.finditer(r'style\s*=\s*"([^"]*)"', text):
            _merge(found, _decl_tokens(_style_decls(m.group(1))))
    return {name: sorted(found.get(name, set())) for name, _ in ATTRS}

def _inventory(d):
    d = Path(d)
    svg = sorted(d.glob("*.svg"))
    need(svg, "no top-level SVGs in " + str(d))
    inv = [dict(file=f.name, tokens=tokens(f)) for f in svg]
    union = {}
    for a, _ in ATTRS:
        counts = {}
        for f in inv:
            for v in f["tokens"][a]:
                counts[v] = counts.get(v, 0) + 1
        union[a] = {v: c for v, c in sorted(counts.items())}
    return inv, union

def check(d, out, style=None):
    inv, union = _inventory(d)
    issues = []
    if style:
        st = json.loads(Path(style).read_text(encoding="utf-8-sig"))
        checked = []
        for a, kind in ATTRS:
            raw_allow = st.get(a, [])
            if not raw_allow:
                continue
            checked.append(a)
            allow = {canon(a, v) for v in raw_allow}
            allow.discard(None)
            for f in inv:
                extra = sorted(set(f["tokens"][a]) - allow)
                if extra:
                    issues.append([f["file"], a, "off-style", extra])
        save(out, dict(figures=inv, union=union, issues=issues,
                       whitelist=True, checked=checked,
                       canonical="colors=#RRGGBB; style attr and <style> included"))
        need(not issues, "off-style tokens " + str(issues[:5]))
        print("STYLE CHECK", len(inv), "figures against whitelist; off-style", len(issues))
    else:
        for a, _ in ATTRS:
            for f in inv:
                solo = [v for v in f["tokens"][a] if union[a].get(v, 0) == 1]
                if solo:
                    issues.append([f["file"], a, "single-figure value (warning)", solo])
        save(out, dict(figures=inv, union=union, issues=issues, whitelist=False,
                       canonical="colors=#RRGGBB; style attr and <style> included"))
        print("STYLE CHECK", len(inv), "figures; no whitelist, warnings only:", len(issues))

def extract(d, out):
    d = Path(d)
    files = sorted(list(d.glob("*.svg")) + list(d.glob("*.png")) +
                   list(d.glob("*.jpg")) + list(d.glob("*.jpeg")))
    need(files, "no reference images in " + str(d))
    style = {a: [] for a, _ in ATTRS}
    for f in files:
        if f.suffix.lower() == ".svg":
            for a, vals in tokens(f).items():
                style[a].extend(vals)
        else:
            from PIL import Image
            im = Image.open(f).convert("RGBA")
            # composite transparent pixels on white, so alpha backgrounds do not become black
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im).convert("RGB")
            im.thumbnail((256, 256))
            pixels = list(im.getdata())
            counts = {}
            for r, g, b in pixels:
                key = _rgbhex(r, g, b)
                counts[key] = counts.get(key, 0) + 1
            total = len(pixels)
            for k, v in counts.items():
                r, g, b = int(k[1:3], 16), int(k[3:5], 16), int(k[5:7], 16)
                if v * 100 >= total * 0.5 and not (r > 245 and g > 245 and b > 245):
                    style["fill"].append(k)
    for k in style:
        style[k] = sorted(set(style[k]))
    save(out, dict(style=style, source=[f.name for f in files],
                   note="draft whitelist: confirm semantic mapping before hard-gating"))
    print("STYLE EXTRACT", len(files), "references ->",
          {k: len(v) for k, v in style.items()})

if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("usage: stylecheck.py build stylecheck.json [style.json] | extract refdir style.json")
    cmd = sys.argv[1]
    if cmd == "extract":
        extract(sys.argv[2], sys.argv[3])
    else:
        check(sys.argv[1], sys.argv[2], *(sys.argv[3:4]))
