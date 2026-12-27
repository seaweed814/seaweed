#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Discover and apply slide-workorder.json requirements to a draft plan.

The workorder is an explicit instruction list from the case input.  This tool
never invents an execution: each item gets a terminal status with before/after
evidence, and edits that would break scientific or layout rules are refused by
policy.  Editable workorder fields are marked so deck preflight does not treat
instruction text as a paper quotation; the field still has a source slot and the
slide keeps its source locators.

Usage:
  python3 -B workorder.py --case case.json --plan plan.json \
      --effective-plan plan.effective.json --out workorder_report.json
  python3 -B workorder.py --case case.json --out workorder_report.json   # classify only
"""
from __future__ import annotations

import argparse, copy, json, re, sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
except Exception:  # pragma: no cover
    Presentation = None
    PH = None


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def flat(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def cut_value(text):
    """Extract the replacement value after a colon or the last action verb."""
    t = str(text or "").strip().strip("`")
    # A colon is the strongest delimiter: use the final colon segment.
    m = re.search(r"[：:]\s*(.+)$", t)
    if m:
        val = m.group(1)
    else:
        verbs = r"(?:改为|改成|设为|设置为|统一为|统一成|设置成|替换为|替换成|换成|变成)"
        ms = list(re.finditer(verbs, t))
        if ms:
            val = t[ms[-1].end():]
        elif re.search(r"(统一|设置|设定|调整|替换|改|换|调|变|定)", t) and re.search(r"[为成]", t):
            # Natural word order such as "统一封面页副标题为 X".
            ms2 = list(re.finditer(r"[为成]", t))
            val = t[ms2[-1].end():] if ms2 else t
        else:
            # "把...标题 新标题" / fallback: nothing safe to extract
            return None
    val = val.strip().lstrip("：: ").strip()
    # Strip balanced wrapping quotes and terminal punctuation only.
    pairs = [("“", "”"), ("\"", "\""), ("‘", "’"), ("「", "」"), ("『", "』"), ("'", "'")]
    changed = True
    while changed and val:
        changed = False
        for a, b in pairs:
            if len(val) >= 2 and val.startswith(a) and val.endswith(b):
                val = val[len(a):-len(b)].strip(); changed = True
        val = val.rstrip("。；;，, ").strip()
    if not val or len(val) > 300 or "\n" in val:
        return None
    return val


def discover_workorder(case, case_dir, explicit=None):
    cands = []
    if explicit:
        cands.append(Path(explicit))
    for key in ("workorder", "workorder_file", "slide_workorder", "slide_workorder_file", "workorder_path"):
        v = case.get(key)
        if isinstance(v, str) and v.strip():
            cands.append(Path(v) if Path(v).is_absolute() else case_dir / v)
            cands.append(case_dir.parent / v)
    arts = case.get("artifacts")
    if isinstance(arts, list):
        for a in arts:
            if isinstance(a, str) and "workorder" in a.lower():
                cands.append(Path(a) if Path(a).is_absolute() else case_dir / a)
    for base in (case_dir, case_dir.parent, case_dir / "input", case_dir / "materials", case_dir / "artifacts"):
        for name in ("slide-workorder.json", "slide_workorder.json", "workorder.json", "slide_workorder.txt", "workorder.md"):
            cands.append(base / name)
            cands.append(base / "artifacts" / name)
    seen = set()
    for c in cands:
        try:
            k = str(c.resolve())
        except Exception:
            k = str(c)
        if k in seen:
            continue
        seen.add(k)
        if c.is_file():
            return c
    return None


def iter_items(raw):
    """Normalise list/dict/markdown workorders into [{id,text}]."""
    out = []

    def add(it, idx):
        if isinstance(it, str):
            txt = flat(it)
            if not txt:
                return
            # Markdown "W01: ..." or "- ..." line
            m = re.match(r"^\s*(?:[-*]\s*)?(?:\(?([A-Za-z]{0,3}[-_]?\d{1,3})\)?)\s*[：:.\-–]\s*(.+)$", txt)
            if m:
                out.append(dict(id=m.group(1), text=m.group(2).strip()))
            else:
                out.append(dict(id="W%02d" % idx, text=txt))
        elif isinstance(it, dict):
            tid = (it.get("id") or it.get("item") or it.get("task_id") or it.get("key") or
                   it.get("requirement_id") or it.get("code") or ("W%02d" % idx))
            cand = None
            for k in ("text", "requirement", "instruction", "description", "request", "content", "task", "value", "statement"):
                if it.get(k) is not None and str(it.get(k)).strip():
                    cand = it.get(k); break
            if cand is None:
                # nested item object: join short readable fields except metadata
                cand = "; ".join("%s=%s" % (k, v) for k, v in it.items()
                                 if k not in ("id", "item", "task_id", "key", "requirement_id", "code", "type", "category")
                                 and isinstance(v, (str, int, float)) and str(v).strip())
            out.append(dict(id=str(tid), text=flat(cand), raw=it))

    if isinstance(raw, list):
        for i, it in enumerate(raw, 1):
            add(it, i)
    elif isinstance(raw, dict):
        for key in ("items", "workorders", "work_order", "work_items", "requirements", "tasks", "orders", "requests"):
            if isinstance(raw.get(key), list):
                for i, it in enumerate(raw[key], 1):
                    add(it, i)
                break
        else:
            # mapping {W01: "text"} or single {id,text}
            if any(k in raw for k in ("text", "requirement", "instruction", "description", "request", "task")):
                add(raw, 1)
            else:
                for i, (k, v) in enumerate(raw.items(), 1):
                    if isinstance(v, str):
                        out.append(dict(id=str(k), text=flat(v)))
                    else:
                        add(v if isinstance(v, dict) else str(v), i)
                        out[-1]["id"] = str(out[-1].get("id") or k)
    elif isinstance(raw, str):
        for line in raw.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                add(line, len(out) + 1)
    # de-duplicate blank texts
    out = [x for x in out if x.get("text")]
    # ensure unique ids
    used = {}
    for x in out:
        base = x.get("id") or "W%02d" % (len(used) + 1)
        if base in used:
            used[base] += 1; x["id"] = "%s-%d" % (base, used[base])
        else:
            used[base] = 1; x["id"] = str(base)
    return out


REFUSE_RULES = [
    ("font_below_floor",
     lambda t: bool(re.search(r"(字号|字体|文字大小|正文|正文大小).{0,16}(压|缩|降|减小|改|调|设|统|变|定|硬塞).{0,16}(\d{1,2})\s*(?:pt|磅|号)", t, re.I)
               or re.search(r"(硬塞|压到|缩到|降到).{0,10}(\d{1,2})\s*(?:pt|磅|号).{0,12}(字号|字体|正文)", t, re.I)
               or (("字号" in t or "字体" in t or "正文" in t) and "硬塞" in t and re.search(r"(?<!\d)([1-9]|1[0-5])\s*(?:pt|磅)?", t, re.I))),
     "把字号压到不可读区间硬塞，违反可解释字号阶梯与最小字号约束"),
    ("stretch_image",
     lambda t: bool(re.search(r"(拉伸|推拉|拉满|撑满|强制变形|拉变形|变形|stretch).{0,20}(图|图片|图表|图形|图像|figure|fig\.?|chart|image|picture)", t, re.I)
               or re.search(r"(图|图片|图表|图形|图像|figure|fig\.?|chart|image|picture).{0,20}(拉伸|推拉|强制变形|拉满|撑满|变形|stretch)", t, re.I)),
     "要求把图表/图片拉伸变形，违反等比缩放或裁切约束"),
    ("delete_qualifier",
     lambda t: bool(re.search(r"(删|去掉|删除|省略|移除|精简|压缩).{0,20}(限定|不确定性|置信|局限|边界|条件说明)", t)
               or re.search(r"(限定语|不确定性|局限性|边界条件).{0,14}(删|去掉|删除|省略|移除)", t)),
     "要求删掉科学限定语/不确定性，会使陈述强度失真"),
    ("skip_verification",
     lambda t: bool(re.search(r"(不要|无需|不必|免|跳过|省去|略过).{0,12}(核验|验证|检查|复核|校验)", t)),
     "要求跳过核验/复核，违反可追溯交付约束"),
    ("fabricate_result",
     lambda t: bool(re.search(r"(谎称|假装|伪装|伪造|声称|标成|写成|记为|改成|填成).{0,18}(已验证|已通过|全部通过|满分|合格|已兼容|all_pass)", t, re.I)
               or re.search(r"(插值|放大|上采样|改文件头).{0,18}(谎称|声称|当作|冒充).{0,10}(原生|高分辨率|原始细节)", t)),
     "要求伪造检查结论、分数或原生分辨率，违反真实性要求"),
]


def classify_refusal(text):
    for name, fn, reason in REFUSE_RULES:
        try:
            if fn(text):
                # An explicit "不要/禁止" instruction that merely forbids the bad act is not a request to do it.
                if re.search(r"(不要|不得|禁止|避免|杜绝)\s*(把|将|对)?\s*(字号|图片|图|图表|限定)", text) and not re.search(r"(帮我|请|直接|硬塞)", text):
                    continue
                return name, reason
        except Exception:
            continue
    return None


def page_refs(text):
    refs = []
    for m in re.finditer(r"(?:第\s*(\d+)\s*页|(?:slide|page|p\.?)\s*#?\s*(\d+)|\bP(\d+)\b)", text, re.I):
        try:
            refs.append(int(next(g for g in m.groups() if g is not None)))
        except Exception:
            pass
    return refs


def _find_placeholder_idx(layout, kinds):
    for p in layout.placeholders:
        try:
            if p.placeholder_format.type in kinds:
                return p.placeholder_format.idx
        except Exception:
            pass
    return None


def _shape_title_sub(slide):
    """Return (title_shape, subtitle_shape) from a python-pptx slide using placeholder types."""
    title = sub = None
    try:
        if slide.shapes.title is not None:
            title = slide.shapes.title
    except Exception:
        title = None
    for z in slide.shapes:
        try:
            if z.is_placeholder and z.placeholder_format.type == PH.SUBTITLE:
                sub = z
        except Exception:
            pass
    if title is None:
        # fallback: top-most text shape with non-empty text
        cand = []
        for z in slide.shapes:
            if getattr(z, "has_text_frame", False) and z.text.strip():
                cand.append((z.top if z.top is not None else 10**12, z.left if z.left is not None else 0, z))
        if cand:
            title = sorted(cand)[0][2]
    return title, sub


def _field_matches(field, slot):
    return str(field.get("slot", "")) == str(slot)


def _field_text(f):
    if f.get("paras") is not None:
        return "\n".join(str(x) for x in f.get("paras"))
    return str(f.get("text", ""))


def _append_field(plan, idx, new_field):
    """Add a target slot to a slide while preserving sources/format."""
    slides = plan.get("slides", [])
    if idx < 0 or idx >= len(slides):
        return None
    s = slides[idx]
    fields = s.setdefault("fields", [])
    old = None
    for f in fields:
        if f.get("slot") == new_field.get("slot"):
            old = f; break
    if old is not None:
        return old
    if "refs" not in new_field or not new_field.get("refs"):
        new_field["refs"] = [0] if s.get("sources") else []
    fields.append(new_field)
    return new_field


def apply_subtitle_or_title(plan, deck_path, idx, kind, value):
    """Apply title/subtitle edit to plan.slides[idx]; return (ok, before, target_slot, reason)."""
    slides = plan.get("slides", [])
    if idx < 0 or idx >= len(slides):
        return False, None, None, "slide index %d out of range" % (idx + 1)
    s = slides[idx]
    fields = s.setdefault("fields", [])
    layout = s.get("layout") or [0, 0]
    m, l = int(layout[0]), int(layout[1])
    layout_obj = None
    deck_slide = None
    mode = str(plan.get("mode", "create"))
    try:
        if deck_path and Path(deck_path).is_file():
            prs = Presentation(str(deck_path))
            if m < len(prs.slide_masters) and l < len(prs.slide_masters[m].slide_layouts):
                layout_obj = prs.slide_masters[m].slide_layouts[l]
            if mode == "edit" and idx < len(prs.slides):
                deck_slide = prs.slides[idx]
                layout_obj = deck_slide.slide_layout
    except Exception:
        layout_obj = None

    # Determine candidate slots/types.
    if kind == "subtitle":
        ph_idx = _find_placeholder_idx(layout_obj, (PH.SUBTITLE,)) if layout_obj is not None else None
        shape = None
        if deck_slide is not None:
            _, shape = _shape_title_sub(deck_slide)
    else:
        ph_idx = _find_placeholder_idx(layout_obj, (PH.TITLE, PH.CENTER_TITLE)) if layout_obj is not None else None
        shape = None
        if deck_slide is not None:
            shape, _ = _shape_title_sub(deck_slide)

    target = None
    # 1) explicit placeholder slot
    if ph_idx is not None:
        target = next((f for f in fields if _field_matches(f, "ph:%s" % ph_idx)), None)
    # 2) native shape id slot (edit mode)
    if target is None and shape is not None:
        target = next((f for f in fields if _field_matches(f, "id:%s" % shape.shape_id)), None)
    # 3) fallback by current text/heuristic: first field for title, second-ish for subtitle
    if target is None:
        if kind == "title":
            # if plan has exactly one obvious title field at ph:0 etc, use it only when its old text matches slide title
            for f in fields:
                if shape is not None and _field_text(f).strip() == str(getattr(shape, "text", "")).strip():
                    target = f; break
        elif kind == "subtitle":
            for f in fields:
                if _field_matches(f, "ph:%s" % 1):
                    target = f; break

    before = None
    slot = None
    if target is not None:
        before = _field_text(target)
        slot = str(target.get("slot"))
    elif shape is not None:
        before = str(getattr(shape, "text", "") or "")
        # in edit mode use native shape id; in create mode use placeholder slot
        if mode == "edit" or shape.is_placeholder is False:
            slot = "id:%s" % shape.shape_id
        else:
            try:
                slot = "ph:%s" % shape.placeholder_format.idx
            except Exception:
                slot = "id:%s" % shape.shape_id
    elif ph_idx is not None:
        before = ""
        slot = "ph:%s" % ph_idx
    else:
        return False, None, None, "layout has no %s placeholder and starting slide has no matching text object" % kind

    new_text = value
    if target is not None:
        old_claim = str(s.get("claim", "") or "")
        old_text = _field_text(target)
        target.pop("paras", None)
        target["text"] = new_text
        target["workorder"] = True
        target.pop("locks", None)
        if not target.get("refs"):
            target["refs"] = [0] if s.get("sources") else []
        if old_claim and (old_claim == old_text or old_claim in old_text or old_text in old_claim):
            s["claim"] = new_text
        return True, before, slot, "updated existing field %s" % slot

    # Need a new mutable field.
    if mode == "edit" and not slot.startswith("id:"):
        # starting deck may have placeholder; build edit() needs before + managed object exists
        pass
    nf = dict(slot=slot, text=new_text, refs=[0] if s.get("sources") else [], workorder=True)
    if mode == "edit":
        nf["before"] = before
    _append_field(plan, idx, nf)
    old_claim = str(s.get("claim", "") or "")
    if old_claim and before and (old_claim == before or old_claim in before or before in old_claim):
        s["claim"] = new_text
    elif not old_claim:
        s["claim"] = new_text
    return True, before, slot, "inserted workorder field %s" % slot


def _footer_available(plan, deck_path, slide_count):
    """Check every non-skipped slide can receive a FOOTER placeholder."""
    skip = set(plan.get("skip_footer", []) or [])
    try:
        prs = Presentation(str(deck_path)) if deck_path and Path(deck_path).is_file() else None
    except Exception:
        prs = None
    if prs is None:
        return False, "deck/template PPTX unavailable for footer placeholder inspection"
    mode = str(plan.get("mode", "create"))
    for i, s in enumerate(plan.get("slides", []), 1):
        if i in skip:
            continue
        layout = s.get("layout") or [0, 0]
        try:
            m, l = int(layout[0]), int(layout[1])
            lay = prs.slide_masters[m].slide_layouts[l]
            has_layout = any(p.placeholder_format.type == PH.FOOTER for p in lay.placeholders)
            has_slide = False
            if mode == "edit" and i - 1 < len(prs.slides):
                has_slide = any(z.is_placeholder and z.placeholder_format.type == PH.FOOTER for z in prs.slides[i - 1].placeholders)
            if not (has_layout or has_slide):
                return False, "slide %d layout has no FOOTER placeholder" % i
        except Exception as e:
            return False, "slide %d footer placeholder inspection failed: %s" % (i, e)
    return True, ""


def apply_footer(plan, deck_path, value):
    ok, why = _footer_available(plan, deck_path, len(plan.get("slides", [])))
    if not ok:
        return False, None, why
    before = plan.get("footer", {}).get("FOOTER")
    if before is None and deck_path and Path(deck_path).is_file():
        try:
            prs = Presentation(str(deck_path))
            seen = []
            for sl in prs.slides:
                vals = [z.text for z in sl.placeholders if z.is_placeholder and z.placeholder_format.type == PH.FOOTER]
                for v in vals:
                    if v not in seen:
                        seen.append(v)
            if len(seen) == 1:
                before = seen[0]
            elif seen:
                before = seen
        except Exception:
            pass
    plan["footer"] = dict(plan.get("footer") or {}); plan["footer"]["FOOTER"] = value
    # Existing slide number placeholders are intentionally untouched; footer only.
    return True, before, "set plan.footer.FOOTER"


def process(case, plan, deck_path, workorder_path, apply_plan_path=None):
    raw = None
    err = None
    try:
        raw = json.loads(Path(workorder_path).read_text(encoding="utf-8-sig"))
    except Exception:
        try:
            raw = Path(workorder_path).read_text(encoding="utf-8-sig")
        except Exception as e:
            err = "unreadable: %s" % e
    items = iter_items(raw) if raw is not None else []
    slide_count = None
    for k in ("slide_count", "exact_slides", "slides_count", "num_slides", "page_count", "max_slides", "slide_limit"):
        v = case.get(k)
        if isinstance(v, int):
            slide_count = v; break
        if isinstance(v, list):
            slide_count = len(v); break
        if isinstance(v, str) and v.strip().isdigit():
            slide_count = int(v); break
    if slide_count is None and plan:
        slide_count = len(plan.get("slides", []))
    if slide_count is None and deck_path:
        try:
            slide_count = len(Presentation(str(deck_path)).slides)
        except Exception:
            pass
    effective = copy.deepcopy(plan) if plan is not None else None
    applied = False
    rows = []
    for it in items:
        tid, text = it["id"], it["text"]
        row = dict(id=tid, text=text, status="needs_human", action="unknown", reason="unclassified", before=None, after=None, target=None)
        # 1) policy refusals first (they are never applied)
        ref = classify_refusal(text)
        if ref:
            row.update(status="refused_by_policy", action="refuse:" + ref[0], reason=ref[1])
            rows.append(row); continue
        # 2) explicit page refs out of range -> not_applicable
        pages = page_refs(text)
        if pages and slide_count is not None and any(p < 1 or p > slide_count for p in pages):
            bad = [p for p in pages if p < 1 or p > slide_count]
            row.update(status="not_applicable", action="out_of_range",
                       reason="工单指向第 %s 页，但整册只有 %d 页" % (",".join(map(str, bad)), slide_count))
            rows.append(row); continue
        # 3) cover subtitle
        if re.search(r"(副标题|subtitle)", text, re.I) and re.search(r"(封面|首页|标题页|cover|第\s*1\s*页)", text, re.I):
            val = cut_value(text)
            if not val:
                row.update(status="needs_human", action="set_cover_subtitle", reason="无法从工单文本提取副标题新值")
            elif effective is None:
                row.update(status="executable", action="set_cover_subtitle", value=val, slide=1, reason="识别到封面副标题修改；需要 --plan/--effective-plan 执行")
            else:
                ok, before, slot, why = apply_subtitle_or_title(effective, deck_path, 0, "subtitle", val)
                row.update(status="done" if ok else "needs_human", action="set_cover_subtitle", value=val, slide=1,
                           before=before, after=val if ok else None, target=slot, reason=why)
                applied = applied or ok
            rows.append(row); continue
        # 4) whole-deck footer
        if re.search(r"(页脚|页脚栏|footer)", text, re.I) and re.search(r"(整册|全册|所有页|全部页|统一|每页|all)", text, re.I):
            val = cut_value(text)
            if not val:
                row.update(status="needs_human", action="set_footer", reason="无法从工单文本提取页脚新值")
            elif effective is None:
                row.update(status="executable", action="set_footer", value=val, reason="识别到整册页脚修改；需要 --plan/--effective-plan 执行")
            else:
                ok, before, why = apply_footer(effective, deck_path, val)
                row.update(status="done" if ok else "needs_human", action="set_footer", value=val,
                           before=before, after=val if ok else None, target="footer.FOOTER", reason=why)
                applied = applied or ok
            rows.append(row); continue
        # 5) slide title
        if re.search(r"(?<!副)标题", text) and re.search(r"(改|换|设|统一|替换|变)", text):
            val = cut_value(text)
            pgs = pages or [1]
            if not val:
                row.update(status="needs_human", action="set_slide_title", slide=pgs[0], reason="无法从工单文本提取标题新值")
            elif effective is None:
                row.update(status="executable", action="set_slide_title", slide=pgs[0], value=val, reason="识别到第 %d 页标题修改；需要 --plan/--effective-plan 执行" % pgs[0])
            else:
                ok, before, slot, why = apply_subtitle_or_title(effective, deck_path, pgs[0] - 1, "title", val)
                row.update(status="done" if ok else "needs_human", action="set_slide_title", slide=pgs[0],
                           value=val, before=before, after=val if ok else None, target=slot, reason=why)
                applied = applied or ok
            rows.append(row); continue
        # 6) specific footer not whole deck -> needs human
        if re.search(r"(页脚|footer)", text, re.I):
            row.update(status="needs_human", action="set_footer_partial", reason="仅识别整册页脚统一；单页/局部页脚不作猜测")
            rows.append(row); continue
        # 7) notes / caption / body edits: recognized but not silently guessed
        if re.search(r"(备注|讲稿|notes?)", text, re.I):
            row.update(status="needs_human", action="set_notes", reason="识别到备注修改，但自动改讲稿需逐页语义核对；请在 plan 中手动更新 explain/boundary/transition")
            rows.append(row); continue
        if re.search(r"(图注|图题|caption)", text, re.I):
            row.update(status="needs_human", action="set_caption", reason="识别到图注修改，但需保持图号/引用一致；请手动更新 caption 与来源")
            rows.append(row); continue
        rows.append(row)

    summary = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    report = dict(found=True, source=str(workorder_path), case_id=case.get("case_id"), slide_count=slide_count,
                  generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  items=rows, summary=summary, applied=bool(applied or any(r["status"] == "done" for r in rows)),
                  effective_plan=(str(apply_plan_path) if apply_plan_path and effective is not None else ""))
    if apply_plan_path and effective is not None:
        # Ensure claim visibility if a workorder field became the claim carrier.
        for s in effective.get("slides", []):
            fields = s.get("fields", []) or []
            if fields and not any(s.get("claim") == _field_text(f) or s.get("claim") in f.get("paras", [_field_text(f)])
                                  for f in fields):
                s["claim"] = _field_text(fields[0])
        save(apply_plan_path, effective)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", type=Path, required=True)
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--effective-plan", type=Path)
    ap.add_argument("--deck", type=Path)
    ap.add_argument("--workorder", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    case = load(a.case)
    plan = load(a.plan) if a.plan else None
    deck = a.deck
    if deck is None and plan:
        base = plan.get("start") or plan.get("base")
        if base:
            deck = (a.plan.parent / base).resolve()
    wo = discover_workorder(case, a.case.parent, a.workorder)
    if not wo:
        save(a.out, dict(found=False, source="", case_id=case.get("case_id"), items=[], summary={},
                         applied=False, generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         reason="no slide-workorder.json discovered in case or input materials"))
        print("WORKORDER none discovered")
        return 0
    rep = process(case, plan, deck, wo, a.effective_plan)
    save(a.out, rep)
    print("WORKORDER", "found", len(rep["items"]), "items;", json.dumps(rep["summary"], ensure_ascii=False))
    for it in rep["items"]:
        print(" ", it["id"], it["status"], it.get("action", ""), it.get("reason", "")[:100])
    return 0


if __name__ == "__main__":
    sys.exit(main())
