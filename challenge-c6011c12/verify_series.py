#!/usr/bin/env python3
"""verify_series.py -- independent post-build audit for a unified SVG series.

Usage:
    python3 -B verify_series.py /input /app/output [--json independent_verification.json]

This script does not import unify.py.  It re-reads the source figures in /input
and the delivered files in /app/output and checks that the delivery is complete,
scientifically faithful, style-consistent and asset-consistent.  Exit 0 = all
hard checks pass; 2 = at least one hard check failed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

PAINT = ("fill", "stroke")


def lname(tag):
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower() if isinstance(tag, str) else ""


def attr(el, name, default=None):
    want = name.lower()
    for k, v in el.attrib.items():
        if lname(k) == want or k.lower() == want:
            return v
    return default


def parse(p: Path):
    return ET.parse(str(p)).getroot()


def text_list(root):
    out = []
    for el in root.iter():
        if lname(el.tag) == "text":
            s = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            if s:
                out.append(s)
    return out


def canvas(root):
    vb = attr(root, "viewBox")
    w = attr(root, "width")
    h = attr(root, "height")
    def n(x):
        m = re.match(r"\s*([0-9.]+)", str(x or ""))
        return float(m.group(1)) if m else None
    cw, ch = n(w), n(h)
    if vb:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) == 4:
            cw = cw or float(parts[2]); ch = ch or float(parts[3])
    return (cw, ch)


def node_els(root):
    out = []
    def walk(el, inside=False):
        if lname(el.tag) in ("defs", "symbol", "clippath", "mask"):
            return
        cls = (attr(el, "class", "") or "").split()
        is_node = ("node" in cls or any(c.startswith("node-") for c in cls) or
                   attr(el, "data-node-id") is not None or
                   (attr(el, "data-object-type") is not None and any(lname(x.tag) == "text" for x in el.iter())))
        if not is_node and lname(el.tag) == "g":
            role_hint = re.compile(r"(^|[^a-z0-9])(head|header|foot|footer|legend|key|title|caption|axis|tick|grid|label|annotation|note|panel|source)([^a-z0-9]|$)")
            idcls = ((attr(el, "id", "") or "") + " " + " ".join(cls)).lower()
            if role_hint.search(idcls):
                walk_children = list(el)
                for ch in walk_children:
                    walk(ch, inside)
                return
            direct_shape = any(lname(c.tag) in ("rect", "path", "circle", "ellipse", "polygon") for c in list(el))
            has_text = any(lname(x.tag) == "text" for x in el.iter())
            nested_node = any(("node" in (attr(s, "class", "") or "").split() or
                               attr(s, "data-node-id") is not None or attr(s, "data-object-type") is not None)
                              for s in el.iter() if s is not el and lname(s.tag) == "g")
            is_node = direct_shape and has_text and not nested_node and not (
                any(lname(c.tag) == "g" and any(lname(x.tag) == "text" for x in c.iter())
                    and any(lname(x.tag) in ("rect", "path", "circle", "ellipse", "polygon") for x in c.iter())
                    for c in list(el)))
        if is_node and not inside:
            out.append(el); return
        for ch in el:
            walk(ch, inside)
    walk(root)
    return out


def class_decls(root):
    rules = {}
    css = "\n".join((e.text or "") for e in root.iter() if lname(e.tag) == "style")
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sel = sel.strip()
        dd = {}
        for part in body.split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                dd[k.strip().lower()] = v.strip()
        rules[sel] = dd
    return rules


def eff(el, root, prop):
    tag = lname(el.tag)
    cls = "." + ".".join((attr(el, "class", "") or "").split()) if attr(el, "class") else ""
    val = attr(el, prop)
    rules = class_decls(root)
    for sel, dd in rules.items():
        if prop in dd:
            if sel == tag or sel == cls or (attr(el, "id") and sel == "#" + attr(el, "id")):
                val = dd[prop]
    # inline style wins
    st = attr(el, "style", "") or ""
    for part in st.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip().lower() == prop:
                val = v.strip()
    return val


def color(v):
    if not v:
        return None
    s = str(v).strip().strip("'\"")
    if s.lower() in ("none", "transparent", "currentcolor") or s.startswith("url("):
        return None
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) >= 6:
            return "#" + h[:6].lower()
    m = re.fullmatch(r"rgba?\(([^)]+)\)", s.lower())
    if m:
        ps = [x.strip() for x in re.split(r"[,/ ]+", m.group(1)) if x.strip()]
        if len(ps) >= 3:
            rgb = [int(round(float(x[:-1]) * 2.55 if x.endswith("%") else float(x))) for x in ps[:3]]
            return "#%02x%02x%02x" % tuple(max(0, min(255, x)) for x in rgb)
    m = re.fullmatch(r"hsla?\(([^)]+)\)", s.lower())
    if m:
        # hsl support via colorsys
        import colorsys
        ps = [x.strip() for x in re.split(r"[,/ ]+", m.group(1)) if x.strip()]
        if len(ps) >= 3:
            hh = float(ps[0].replace("deg", "")) / 360.0
            ss = float(ps[1].rstrip("%")) / 100.0
            ll = float(ps[2].rstrip("%")) / 100.0
            r, g, b = colorsys.hls_to_rgb(hh % 1.0, ll, ss)
            return "#%02x%02x%02x" % (int(r * 255 + .5), int(g * 255 + .5), int(b * 255 + .5))
    named = {"white": "#ffffff", "black": "#000000", "gray": "#808080", "grey": "#808080",
             "red": "#ff0000", "blue": "#0000ff", "green": "#008000"}
    return named.get(s.lower())


def family(v):
    if not v:
        return None
    return re.sub(r"['\"]", "", str(v)).split(",")[0].strip()


def px(v):
    if v is None:
        return None
    m = re.match(r"\s*([0-9.]+)", str(v))
    return float(m.group(1)) if m else None


def sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("input_dir")
    ap.add_argument("output_dir")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    inp, out = Path(args.input_dir).resolve(), Path(args.output_dir).resolve()
    case_p = inp / "case.json"
    if not case_p.exists():
        hits = list(inp.rglob("case.json"))
        if hits:
            case_p = hits[0]; inp = case_p.parent
    case = json.loads(case_p.read_text(encoding="utf-8-sig"))
    checks = []

    def add(cid, ok, detail, hard=True):
        checks.append({"id": cid, "hard": hard, "status": "pass" if ok else "fail", "detail": detail})

    # source figures ordered from case.json / style dir
    style_hint = case.get("style")
    src_figs = []
    if isinstance(case.get("figures"), list):
        for f in case["figures"]:
            nm = f if isinstance(f, str) else (f.get("file") or f.get("svg") or f.get("name") or f.get("id") if isinstance(f, dict) else None)
            if not nm:
                continue
            cand = [inp / nm, inp / "inputs" / nm]
            hit = next((x for x in cand if x.exists()), None)
            if not hit:
                hits = list(inp.rglob(Path(str(nm)).name))
                hit = hits[0] if hits else None
            if hit:
                src_figs.append(hit)
    if not src_figs:
        d = (inp / (Path(style_hint).parent if isinstance(style_hint, str) else "inputs/series"))
        if not d.exists():
            d = inp / "inputs" / "series"
        src_figs = sorted(d.glob("series_*.svg"))

    out_names = []
    for p in src_figs:
        out_names.append(p.stem)
    fig_paths = [out / "figures" / (n + ".svg") for n in out_names]
    add("figures_exist", bool(fig_paths) and all(p.exists() for p in fig_paths),
        {"expected": [p.name for p in fig_paths], "present": [p.exists() for p in fig_paths]})

    src_roots = [parse(p) for p in src_figs if p.exists()]
    out_roots = [parse(p) for p in fig_paths if p.exists()]

    # case id + contract + result
    result = None
    if (out / "result.json").exists():
        result = json.loads((out / "result.json").read_text(encoding="utf-8-sig"))
    add("result_case_id", bool(result) and result.get("case_id") == (case.get("case_id") or case.get("id")),
        {"expected": case.get("case_id") or case.get("id"), "got": (result or {}).get("case_id")})
    oc = case.get("output_contract")
    keys = []
    if isinstance(oc, list):
        keys = [str(x) for x in oc]
    elif isinstance(oc, dict):
        keys = [str(x) for x in (oc.get("required_fields") or oc.get("fields") or oc.get("required") or [])]
    missing_keys = [k for k in keys if not result or k not in result or result.get(k) in (None, "", [], {})]
    add("output_contract_fields", len(missing_keys) == 0,
        {"required": keys, "missing_or_empty": missing_keys})

    add("json_artifacts", all((out / n).exists() and (out / n).stat().st_size > 2
                              for n in ("style_spec.json", "asset_map.json", "verification.json")),
        {"files": ["style_spec.json", "asset_map.json", "verification.json"]})

    # source content preservation
    text_ok, tdet = True, []
    for sp, op in zip(src_figs, fig_paths):
        if not op.exists():
            text_ok = False; continue
        st, ot = text_list(parse(sp)), text_list(parse(op))
        ok = st == ot
        text_ok &= ok
        tdet.append({"figure": sp.stem, "source_texts": len(st), "output_texts": len(ot),
                     "identical": ok})
    add("text_verbatim", text_ok, tdet)

    # object counts and labels
    obj_ok, odet = True, []
    for sp, op in zip(src_figs, fig_paths):
        if not op.exists():
            obj_ok = False; continue
        sn, on = node_els(parse(sp)), node_els(parse(op))
        slab = [attr(x, "data-label") for x in sn if attr(x, "data-label")]
        olab = [attr(x, "data-label") for x in on if attr(x, "data-label")]
        ok = len(sn) == len(on) and (not slab or sorted(slab) == sorted(olab))
        obj_ok &= ok
        odet.append({"figure": sp.stem, "source_objects": len(sn), "output_objects": len(on),
                     "labels_match": sorted(slab) == sorted(olab)})
    add("objects_preserved", obj_ok, odet)

    # preserved measures from case.json
    preserve = case.get("preserve") or []
    vals = [p.get("value") if isinstance(p, dict) else str(p) for p in preserve]
    src_all = " ".join(" ".join(text_list(r)) for r in src_roots)
    out_all = " ".join(" ".join(text_list(r)) for r in out_roots)
    pdet = [{"value": v, "in_source": str(v) in src_all, "in_output": str(v) in out_all}
            for v in vals if v is not None]
    p_ok = all((not d["in_source"]) or d["in_output"] for d in pdet)
    add("preserve_values", p_ok, pdet)

    # canvas preserved / consistent
    sc = [canvas(r) for r in src_roots]
    ocv = [canvas(r) for r in out_roots]
    add("canvas_preserved", sc == ocv, {"source": sc, "output": ocv})
    add("canvas_consistent", len(set(ocv)) <= 1, {"output": ocv})

    # type colour consistency and palette membership
    style = {}
    for cand in (out / "style_spec.json", inp / "style.json", inp / "inputs" / "series" / "style.json"):
        if cand.exists():
            style = json.loads(cand.read_text(encoding="utf-8-sig")); break
    pal = set()
    pal_obj = style.get("palette") if isinstance(style, dict) else {}
    if isinstance(pal_obj, dict):
        cols = pal_obj.get("colors")
        if isinstance(cols, list):
            pal = {color(x) for x in cols if color(x)}
        else:
            pal = {color(v) for v in pal_obj.values() if color(v)}
    elif isinstance(pal_obj, list):
        pal = {color(x) for x in pal_obj if color(x)}
    tmap = {}
    offpal = []
    for r in out_roots:
        for nd in node_els(r):
            typ = attr(nd, "data-object-type") or "object"
            cols = []
            p = {ch: par for par in r.iter() for ch in par}
            for el in nd.iter():
                if lname(el.tag) not in ("rect", "path", "circle", "ellipse", "polygon", "use"):
                    continue
                cur, icon = el, False
                while cur is not None and cur is not nd:
                    eid = (attr(cur, "id", "") or "").lower()
                    if eid.startswith("icon") or "icon" in eid:
                        icon = True; break
                    cur = p.get(cur)
                if icon:
                    continue
                c = color(eff(el, r, "fill"))
                if c and max(int(c[i:i+2], 16) for i in (1,3,5)) - min(int(c[i:i+2], 16) for i in (1,3,5)) > 40:
                    cols.append(c)
            if cols:
                dom = Counter(cols).most_common(1)[0][0]
                tmap.setdefault(typ, set()).add(dom)
                if pal and dom not in pal:
                    offpal.append({"type": typ, "color": dom})
    type_ok = all(len(v) == 1 for v in tmap.values())
    add("type_colour_consistent", type_ok, {k: sorted(v) for k, v in tmap.items()})
    add("palette_consistent", len(offpal) == 0, {"allowed": sorted(pal), "off_palette": offpal[:10]})

    # fonts
    fam_sets, size_sets = {}, {}
    for op in fig_paths:
        if not op.exists():
            continue
        r = parse(op)
        fs, ss = set(), set()
        for el in r.iter():
            if lname(el.tag) == "text":
                f = family(eff(el, r, "font-family"))
                z = px(eff(el, r, "font-size"))
                if f: fs.add(f)
                if z: ss.add(z)
                for sp in el:
                    if lname(sp.tag) == "tspan":
                        f2 = family(eff(sp, r, "font-family"))
                        z2 = px(eff(sp, r, "font-size"))
                        if f2: fs.add(f2)
                        if z2: ss.add(z2)
        fam_sets[op.stem] = sorted(fs)
        size_sets[op.stem] = sorted(ss)
    add("font_family_consistent", len({tuple(v) for v in fam_sets.values()}) <= 1, fam_sets)
    union_sizes = set()
    for v in size_sets.values():
        union_sizes.update(v)
    # Every figure must use the same locked scale; a figure may legitimately
    # omit a role (e.g. no caption), so require subset of the union rather than
    # identical sets, and require every used size to appear in the style spec.
    allowed = set()
    if isinstance(style, dict):
        for key in ("typography", "font_sizes"):
            obj = style.get(key)
            if isinstance(obj, dict):
                lv = obj.get("levels") if isinstance(obj.get("levels"), dict) else obj
                for v in (lv or {}).values():
                    if isinstance(v, (int, float)):
                        allowed.add(float(v))
    size_ok = bool(size_sets) and all(v and set(v) <= union_sizes and (not allowed or set(v) <= allowed)
                                     for v in size_sets.values())
    add("font_sizes_consistent", size_ok, {"by_figure": size_sets, "allowed_levels": sorted(allowed)})

    # assets: manifest vs output
    amap = {}
    for cand in (out / "asset_map.json", out / "asset_mapping.json"):
        if cand.exists():
            amap = json.loads(cand.read_text(encoding="utf-8-sig")); break
    declared = case.get("asset_count")
    available = amap.get("available_assets") or []
    used = set()
    for r in out_roots:
        for nd in node_els(r):
            aid = attr(nd, "data-asset-id")
            if aid:
                used.add(aid)
    if declared:
        add("asset_count_matches_declared", len(available) == declared and len(used) == declared,
            {"declared": declared, "available": len(available), "used": sorted(used)})
        # every bound asset has <symbol id="icon-..."> in output and a matching <use>
        icons_ok = True
        for r in out_roots:
            symbols = {attr(s, "id") for s in r.iter() if lname(s.tag) == "symbol"}
            for nd in node_els(r):
                aid = attr(nd, "data-asset-id")
                if not aid:
                    continue
                hrefs = []
                for u in nd.iter():
                    if lname(u.tag) == "use":
                        h = attr(u, "href") or u.get("{http://www.w3.org/1999/xlink}href", "")
                        if "icon-" in str(h):
                            hrefs.append(str(h).lstrip("#"))
                if not any(h in symbols for h in hrefs):
                    icons_ok = False
        add("asset_symbol_use", icons_ok, {"asset_use_symbol_present": icons_ok})
        rows = amap.get("rows") or []
        add("asset_rows_complete", len(rows) > 0 and all(r.get("asset_sha256") for r in rows if r.get("asset")),
            {"rows": len(rows), "asset_rows": sum(1 for r in rows if r.get("asset"))})
    else:
        add("asset_count_matches_declared", True, "no asset_count declared (not applicable)", hard=False)

    # PNG previews
    pngs = []
    for n in out_names:
        pp = out / "figures" / (n + ".png")
        pngs.append({"name": pp.name, "present": pp.exists(), "bytes": pp.stat().st_size if pp.exists() else 0})
    add("png_previews", all(x["present"] and x["bytes"] > 0 for x in pngs), pngs, hard=False)

    failed = [c for c in checks if c["hard"] and c["status"] == "fail"]
    report = {
        "status": "ok" if not failed else "failed",
        "hard_failed": [c["id"] for c in failed],
        "checks": checks,
        "summary": {"total": len(checks),
                    "passed": sum(1 for c in checks if c["status"] == "pass"),
                    "failed": len(failed)},
        "evidence": {
            "input": str(inp), "output": str(out),
            "figures": {n: {"svg_sha256": sha(p) if p.exists() else None} for n, p in zip(out_names, fig_paths)},
        },
    }
    dest = Path(args.json) if args.json else out / "independent_verification.json"
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "hard_failed": report["hard_failed"],
                      "summary": report["summary"], "file": str(dest)}, ensure_ascii=False))
    return 0 if not failed else 2


if __name__ == "__main__":
    sys.exit(main())