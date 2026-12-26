"""Palette + anti-alias-edge restyle for flat-colour raster (PNG) figures.

Usage:
  python3 pngrestyle.py in_png_dir out_dir map.json [--style style.json]
          [--paper #FFFFFF] [--exact-tol 8] [--edge-tol 22]

map.json uses the same ``colors`` map as restyle.py:
  {"colors": {"#D62728": "#1F77B4", "#FF7F0E": "#FF7F0E"}, "paper": "#FFFFFF"}

For every exact/near-exact source-colour pixel the RGB value is replaced while
alpha is kept.  For pixels on the anti-aliased blend between a mapped source
colour and the paper colour, the blend ratio t is measured and the pixel is
recoloured as paper + t*(target-paper), so edges do not keep an old-colour halo.
Other colours and all geometry/alpha stay untouched.  This is intended for flat
vector-rendered scientific figures, not photographs.  It writes a report listing
changed pixels, residual top colours and a per-file sha256; it never calls a model.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil
import sys

from PIL import Image
try:
    import numpy as np
except Exception as _e:  # platform without numpy
    raise SystemExit("pngrestyle.py needs numpy and Pillow for flat-colour raster restyle: " + str(_e))

import stylecheck as SC

def _hex(v, what):
    c = SC.canon_color(v)
    if not c or not re.fullmatch(r"#[0-9A-F]{6}", c):
        raise ValueError(f"{what} is not a solid #RRGGBB colour: {v!r}")
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32), c

def _sha(b):
    return hashlib.sha256(b).hexdigest()

def _process(src_p, dst_p, src_arr, dst_arr, paper, exact_tol, edge_tol, unmapped_tol):
    """Loop over flat arrays in chunks so large figures stay memory-safe."""
    h, w, _ = src_arr.shape
    flat_s = src_arr.reshape(-1, 4).astype(np.float32)
    flat_d = dst_arr.reshape(-1, 4)
    N = flat_s.shape[0]
    chunk = 400_000
    stats = {k: 0 for k in ("changed", "exact", "edge", "unmapped")}
    for s in range(0, N, chunk):
        e = min(N, s + chunk)
        p = flat_s[s:e, :3]
        a = flat_s[s:e, 3]
        d2 = ((p[:, None, :] - src_arr_k[None, :, :]) ** 2).sum(-1)
        best = d2.argmin(1)
        bestd = d2[np.arange(e - s), best]
        visible = a > 0
        exact = (bestd <= exact_tol ** 2) & visible
        res_best = np.full(e - s, np.inf, dtype=np.float32)
        res_k = np.zeros(e - s, dtype=np.int32)
        res_t = np.zeros(e - s, dtype=np.float32)
        for k in range(len(src_arr_k)):
            if not edge_active[k]:
                continue
            v = src_arr_k[k] - paper
            den = float((v * v).sum())
            if den < 1e-6:
                continue
            t = ((p - paper) @ v) / den
            valid = (t >= -0.03) & (t <= 1.03)
            tc = np.clip(t, 0.0, 1.0)
            proj = paper + tc[:, None] * v
            res = np.sqrt(((p - proj) ** 2).sum(-1))
            better = valid & (res < res_best)
            res_best[better] = res[better]
            res_k[better] = k
            res_t[better] = tc[better]
        edge = (~exact) & (res_best <= edge_tol) & visible & (res_t >= 0.02)
        new = p.copy()
        new[exact] = dst_targets_u8[best[exact]].astype(np.float32)
        if edge.any():
            tk = res_t[edge][:, None]
            new[edge] = paper[None, :] + tk * (dst_targets_u8[res_k[edge]].astype(np.float32) - paper[None, :])
        changed = exact | edge
        out_rgb = np.clip(np.rint(new), 0, 255)
        out_a = a
        flat_d[s:e, :3] = out_rgb.astype(np.uint8)
        flat_d[s:e, 3] = out_a.astype(np.uint8)
        stats["changed"] += int(changed.sum())
        stats["exact"] += int(exact.sum())
        stats["edge"] += int(edge.sum())
        # residual: visible non-paper pixel not within tolerance of paper or a target
        vis = a > 8
        nonpaper = vis & (np.sqrt(((p - paper) ** 2).sum(-1)) > unmapped_tol)
        near_target = np.zeros(e - s, dtype=bool)
        for tgt in set(map(tuple, dst_targets_u8.tolist())):
            near_target |= np.sqrt(((out_rgb - np.array(tgt, dtype=np.float32)) ** 2).sum(-1)) <= unmapped_tol
        near_paper = np.sqrt(((out_rgb - paper) ** 2).sum(-1)) <= unmapped_tol
        stats["unmapped"] += int((nonpaper & ~near_target & ~near_paper).sum())
    return stats

# module-level prepared arrays (set by run) to avoid re-creating per chunk
src_arr_k = None
dst_targets_u8 = None
edge_active = None

def _top_colours(arr, paper, tol, targets, limit=10):
    """Top residual visible colours (not near paper or an accepted target)."""
    flat = arr.reshape(-1, 4)
    a = flat[:, 3]
    rgb = flat[:, :3].astype(np.int32)
    vis = a > 32
    pp = np.array(paper, dtype=np.int32)
    dpaper = np.sqrt(((rgb - pp) ** 2).sum(1))
    near_target = np.zeros(len(rgb), dtype=bool)
    for tgt in set(tuple(x) for x in targets.tolist()):
        near_target |= np.sqrt(((rgb - np.array(tgt, dtype=np.int32)) ** 2).sum(1)) <= tol
    sel = vis & (dpaper > tol) & ~near_target
    total = max(1, int(sel.sum()))
    if not sel.any():
        return []
    bins = (flat[sel, :3] // 8).astype(np.int32)  # 5-bit bins
    keys = bins[:, 0] * 1024 + bins[:, 1] * 32 + bins[:, 2]
    uniq, counts = np.unique(keys, return_counts=True)
    order = np.argsort(-counts)[:limit]
    out = []
    for i in order:
        k = int(uniq[i])
        b = np.array([(k // 1024) * 8 + 4, ((k // 32) % 32) * 8 + 4, (k % 32) * 8 + 4])
        out.append({"rgb": "#%02X%02X%02X" % tuple(int(x) for x in b),
                    "share": round(float(counts[i]) / total, 4),
                    "pixels": int(counts[i])})
    return out

def run(in_dir, out_dir, map_path, style_path=None, paper_arg=None,
        exact_tol=8.0, edge_tol=22.0, unmapped_tol=24.0, min_flat=4):
    global src_arr_k, dst_targets_u8
    src, dst = Path(in_dir), Path(out_dir)
    if not src.is_dir():
        raise ValueError("input dir not found: " + str(src))
    if dst.exists():
        raise ValueError("output dir already exists: " + str(dst))
    pngs = sorted(src.glob("*.png"))
    if not pngs:
        raise ValueError("no top-level PNG files in " + str(src))
    spec = json.loads(Path(map_path).read_text(encoding="utf-8-sig"))
    raw_colors = spec.get("colors") or {}
    if not isinstance(raw_colors, dict) or not raw_colors:
        raise ValueError("map.json needs a non-empty colors object for PNG restyle")
    sources, targets, pairs, seen, target_hexes = [], [], [], set(), set()
    for old, new in raw_colors.items():
        o, oc = _hex(old, "source colour")
        t, tc = _hex(new, "target colour")
        oc = "".join(c for c in oc if c != "#")
        # dedupe canonical source; conflicting targets are an error
        if oc in seen:
            raise ValueError("conflicting duplicate source colour: " + oc)
        seen.add(oc)
        target_hexes.add(tc)
        if float(((o - t) ** 2).sum()) > 0.0:
            sources.append(o); targets.append(t); pairs.append({"from": oc, "to": "#" + tc.lstrip("#")})
        else:
            # identity mappings count as valid declarations but are not applied
            pairs.append({"from": oc, "to": "#" + tc.lstrip("#"), "identity": True})
    if not sources:
        raise ValueError("all colour mappings are identity; nothing to restyle")
    paper_s = spec.get("paper") or paper_arg
    if style_path:
        st = json.loads(Path(style_path).read_text(encoding="utf-8-sig"))
        if not paper_s:
            paper_s = st.get("paper") or st.get("background")
    paper, paper_c = _hex(paper_s or "#FFFFFF", "paper colour")
    src_arr_k = np.stack(sources, axis=0).astype(np.float32)
    dst_targets_u8 = np.stack(targets, axis=0).astype(np.uint8)
    # optional audit of targets vs whitelist palette
    style = None
    if style_path:
        style = json.loads(Path(style_path).read_text(encoding="utf-8-sig"))
    allowed = set()
    if isinstance(style, dict):
        for k in ("fill", "stroke"):
            for v in style.get(k, []) or []:
                c = SC.canon_color(v)
                if c and re.fullmatch(r"#[0-9A-F]{6}", c):
                    allowed.add(c)
    dst.mkdir(parents=True)
    files, all_stats = [], []
    flat_all = None
    for p in pngs:
        im = Image.open(p).convert("RGBA")
        orig = np.array(im)
        work = orig.copy()
        # A colour needs at least min_flat exact pixels in this figure before
        # anti-alias edges of that source are mapped; otherwise dark text edges
        # could be mistaken for a colour that is not actually present.
        flat = orig.reshape(-1, 4).astype(np.float32)
        alpha = flat[:, 3] > 0
        active = []
        for source in src_arr_k:
            dist2 = ((flat[:, :3] - source[None, :]) ** 2).sum(-1)
            active.append(bool(((dist2 <= exact_tol ** 2) & alpha).sum() >= min_flat))
        global edge_active
        edge_active = np.array(active, dtype=bool)
        stats = _process(p, dst / p.name, orig, work, paper, exact_tol, edge_tol, unmapped_tol)
        stats["active_sources"] = int(edge_active.sum())
        all_stats.append(stats)
        if stats["changed"] == 0:
            # legitimate: this figure may not contain the mapped source colour.
            # copy the original bytes unchanged; fail only if no figure changed.
            shutil.copyfile(p, dst / p.name)
        else:
            Image.fromarray(work, "RGBA").save(dst / p.name)
        meta = dict(file=p.name, width=int(im.width), height=int(im.height),
                    sha256=_sha((dst / p.name).read_bytes()),
                    changed_pixels=stats["changed"], exact_pixels=stats["exact"],
                    edge_pixels=stats["edge"], unmapped_pixels=stats["unmapped"],
                    active_sources=stats["active_sources"],
                    warning=(None if stats["changed"] else "no mapped colour pixels in this figure; copied unchanged"),
                    unmapped_share=round(stats["unmapped"] / max(1, stats["changed"] + stats["unmapped"]), 4),
                    top_remaining_colours=_top_colours(work, paper.astype(np.int32),
                                                        unmapped_tol, dst_targets_u8))
        files.append(meta)
    if not any(s["changed"] for s in all_stats):
        for q in dst.iterdir():
            if q.is_file():
                q.unlink()
        raise ValueError("no pixels matched any mapping colour in " + str(src) +
                         " (no source colour reached --min-flat)")
    report = dict(mode="png_restyle", source_dir=str(src), output_dir=str(dst),
                  paper=paper_c, pairs=pairs, exact_tol=exact_tol, edge_tol=edge_tol,
                  min_flat=min_flat, alpha_preserved=True, geometry_preserved=True,
                  files=files,
                  note="flat-colour raster restyle; verify labels/details visually; not for photographs")
    missing = []
    if allowed:
        missing = sorted(target_hexes - allowed)
        report["targets_not_in_style"] = missing
    (dst / "pngrestyle_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    print("PNG RESTYLE OK", len(files), "figures;",
          sum(f["changed_pixels"] for f in files), "changed pixels;",
          "unmapped", sum(f["unmapped_pixels"] for f in files))
    if missing:
        print("PNG RESTYLE TARGETS NOT IN STYLE: " + ", ".join(missing), file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("in_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("map_json", type=Path)
    ap.add_argument("--style", type=Path)
    ap.add_argument("--paper")
    ap.add_argument("--exact-tol", type=float, default=8.0)
    ap.add_argument("--edge-tol", type=float, default=22.0)
    ap.add_argument("--min-flat", type=int, default=4,
                    help="minimum exact source-colour pixels in a figure before edge remap")
    a = ap.parse_args()
    raise SystemExit(run(a.in_dir, a.out_dir, a.map_json, a.style, a.paper,
                         a.exact_tol, a.edge_tol, 24.0, a.min_flat))