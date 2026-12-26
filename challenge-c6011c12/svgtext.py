"""Normalised visible-text extraction for SVG (text, tspan, textPath).

Scientific SVGs produced by editors often keep half a label in a child
<tspan> or <textPath>.  Comparing only ``<text>.text`` misses that text and
can let a destructive edit pass.  This helper returns one normalised string
per <text> element (the whitespace handling matches SVG's default collapsing).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET


def local(el) -> str:
    return el.tag.split("}")[-1].lower()


def norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def is_text(el) -> bool:
    return local(el) == "text"


def text_nodes(root):
    return [el for el in root.iter() if is_text(el)]


def node_text(el) -> str:
    """Full visible text of one <text> node including tspan/textPath tails."""
    if not is_text(el):
        return norm_text("".join(el.itertext()))
    return norm_text("".join(el.itertext()))


def text_runs(root) -> list[str]:
    """One normalised string per <text> element, document order."""
    return [node_text(el) for el in text_nodes(root)]


def text_signature(root) -> dict:
    runs = text_runs(root)
    return {"count": len(runs), "texts": runs}


def ancestors(el, root):
    """Return element ancestors from parent up to root (inclusive)."""
    parent = {c: p for p in root.iter() for c in p}
    out = []
    cur = parent.get(el)
    while cur is not None:
        out.append(cur)
        if cur is root:
            break
        cur = parent.get(cur)
    return out


def topmost_matches(root, container, ids):
    """Elements inside *container* whose id is in ids, without a selected ancestor."""
    ids = {str(x) for x in ids}
    selected = []
    for el in container.iter():
        if el is container:
            continue
        if el.get("id") not in ids:
            continue
        anc = ancestors(el, root)
        hidden = False
        for a in anc:
            if a is container:
                break
            if a.get("id") in ids:
                hidden = True
                break
        if not hidden:
            selected.append(el)
    return selected