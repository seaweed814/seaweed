"""Check visual-token consistency across a finished figure series.

Usage:
  python stylecheck.py build_dir stylecheck.json                 # warnings only
  python stylecheck.py build_dir stylecheck.json style.json      # hard fail on off-whitelist

style.json whitelist (from the case's reference style rules):
  {"fill": ["#1F2937"], "stroke": ["#1F2937"], "font-family": ["Arial"]}
Only attributes present in the whitelist are enforced.
"""
from pathlib import Path
import re, sys, json

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def save(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")

ATTRS = [("fill", r'\bfill="([^"]+)"'), ("stroke", r'\bstroke="([^"]+)"'),
         ("stroke-width", r'\bstroke-width="([^"]+)"'), ("font-family", r'\bfont-family="([^"]+)"')]

def tokens(svg):
    t = Path(svg).read_text(encoding="utf-8", errors="replace")
    return {name: sorted({v for v in re.findall(pat, t) if v.lower() not in ("none", "")})
            for name, pat in ATTRS}

def check(d, out, style=None):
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
    issues = []
    if style:
        st = json.loads(Path(style).read_text(encoding="utf-8"))
        for a, _ in ATTRS:
            allow = set(st.get(a, []))
            if not allow:
                continue
            for f in inv:
                extra = sorted(set(f["tokens"][a]) - allow)
                if extra:
                    issues.append([f["file"], a, "off-style", extra])
        need(not issues, "off-style tokens " + str(issues[:5]))
        print("STYLE CHECK", len(inv), "figures against whitelist; off-style", len(issues))
    else:
        for a, _ in ATTRS:
            for f in inv:
                solo = [v for v in f["tokens"][a] if union[a].get(v, 0) == 1]
                if solo:
                    issues.append([f["file"], a, "single-figure value (warning)", solo])
        print("STYLE CHECK", len(inv), "figures; no whitelist, warnings only:", len(issues))
    save(out, dict(figures=inv, union=union, issues=issues, whitelist=bool(style)))

def extract(d, out):
    d = Path(d)
    files = sorted(list(d.glob("*.svg")) + list(d.glob("*.png")) +
                   list(d.glob("*.jpg")) + list(d.glob("*.jpeg")))
    need(files, "no reference images in " + str(d))
    style = {"fill": [], "stroke": [], "stroke-width": [], "font-family": []}
    for f in files:
        if f.suffix.lower() == ".svg":
            for a, vals in tokens(f).items():
                style[a].extend(vals)
        else:
            from PIL import Image
            im = Image.open(f).convert("RGB")
            im.thumbnail((256, 256))
            pixels = list(im.getdata())
            counts = {}
            for r, g, b in pixels:
                key = "#%02X%02X%02X" % (r, g, b)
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
    args = list(map(Path, sys.argv[1:]))
    cmd = sys.argv[1]
    if cmd == "extract":
        extract(args[1], args[2])
    else:
        check(args[0], args[1], *[str(x) for x in args[2:3]])
