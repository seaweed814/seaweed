"""Final delivery assembler for academic-template-transfer.

Usage:
  python3 deliver.py case.json plan.json build proof out [--status auto|complete|partial]
      [--note TEXT] [--allow-incomplete] [--no-proof]

What it does (without inventing unknown contract values):
  1. Re-verifies the built deck and inheritance audit against plan.json.
  2. Copies talk.pptx, evidence.json, inheritance.json, slides.json, notes.md,
     talk.pdf, render.json, font_report.json, slide-*.png (into previews/), a
     copy of the target template, and builds contact_sheet.png.
  3. Fills a result.json from the case's output_contract when the requested
     values have real evidence; unknown required fields stay visible as
     unresolved and are reported in deliver_manifest.json.
  4. Runs contract.py validation (strict when status is complete) and exits
     non-zero on unresolved required fields or failed checks unless
     --allow-incomplete is given.
"""
from pathlib import Path
import argparse, json, hashlib, shutil, sys, re
from datetime import datetime, timezone

import contract as C
import deck as D
import adapt as A

KINDS = ("string", "integer", "number", "boolean", "array", "object", "any")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def save(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def empt(val):
    return val is None or val == "" or val == [] or val == {}


def kind(sch):
    k = str((sch or {}).get("type", "any")).lower()
    return k if k in KINDS else "any"


def enum_pick(sch, want_complete, fallback):
    en = (sch or {}).get("enum")
    if not isinstance(en, list) or not en:
        return fallback
    prefs = (["ok", "complete", "completed", "success", "succeeded", "done", "passed", "final"]
             if want_complete else
             ["partial", "incomplete", "draft", "pending", "unverified", "failed", "error"])
    low = {str(v).casefold(): v for v in en}
    for p in prefs:
        if p in low:
            return low[p]
    if want_complete:
        for v in en:
            s = str(v).casefold()
            if "complete" in s or "success" in s:
                return v
    else:
        for v in en:
            s = str(v).casefold()
            if any(t in s for t in ("partial", "incomplete", "draft", "pending", "fail")):
                return v
    return fallback if fallback in en else en[0]


def contact_sheet(pngs, out_png, cols=2, cell_w=720):
    from PIL import Image, ImageDraw, ImageFont
    if not pngs:
        return False
    ims = []
    for i, p in enumerate(pngs, 1):
        im = Image.open(p).convert("RGB")
        h = int(im.height * cell_w / im.width)
        im = im.resize((cell_w, h), Image.Resampling.LANCZOS)
        ims.append((i, im))
    gap, bar = 18, 34
    cell_h = max(im.height for _, im in ims) + bar
    rows = (len(ims) + cols - 1) // cols
    W = cols * cell_w + (cols + 1) * gap
    H = rows * cell_h + (rows + 1) * gap
    sheet = Image.new("RGB", (W, H), (236, 239, 243))
    dr = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 22)
    except Exception:
        font = ImageFont.load_default()
    for idx, (n, im) in enumerate(ims):
        r, c = divmod(idx, cols)
        x = gap + c * (cell_w + gap)
        y = gap + r * (cell_h + gap)
        dr.rectangle([x, y, x + cell_w, y + bar], fill=(31, 41, 55))
        dr.text((x + 10, y + 5), "Slide %d" % n, fill=(255, 255, 255), font=font)
        dr.rectangle([x, y + bar, x + cell_w, y + bar + im.height], fill=(255, 255, 255))
        sheet.paste(im, (x, y + bar))
    sheet.save(out_png)
    return True


def result_context(case, plan, evidence, inheritance, render, font_audit, slides, manifest, opts):
    base = plan
    sources = []
    for s in slides:
        for src in s.get("sources", []):
            key = (str(src.get("doc")), src.get("page"), str(src.get("locator")))
            if key not in [(str(x.get("doc")), x.get("page"), str(x.get("locator"))) for x in sources]:
                sources.append(src)
    notes_rows = [dict(page=s["page"], claim=s["claim"],
                       explain=s["speaker_notes"]["explain"],
                       boundary=s["speaker_notes"]["boundary"],
                       transition=s["speaker_notes"]["transition"]) for s in slides]
    present_previews = [f for f in manifest["files"] if f.startswith("previews/") and f.endswith(".png")]
    render_view = None
    if isinstance(render, dict):
        import copy
        render_view = copy.deepcopy(render)
        for pg in render_view.get("pages", []) or []:
            if isinstance(pg, dict) and isinstance(pg.get("preview"), str):
                pg["preview"] = "previews/" + Path(pg["preview"]).name
    slide_rows = []
    zh_hint = False
    for s in slides:
        sr = dict(s)
        texts = [str(f.get("text", "")) for f in s.get("fields", [])]
        joined = " ".join(texts)
        if re.search(r"[\u4e00-\u9fff]", (s.get("claim", "") or "") + joined):
            zh_hint = True
        n = s["page"]
        sn = s.get("speaker_notes", {})
        sr.setdefault("title", s.get("claim", ""))
        sr.setdefault("slide", n)
        sr.setdefault("index", n)
        sr.setdefault("duration", s.get("seconds", 0))
        sr.setdefault("notes", "\n".join(str(sn.get(k, "")) for k in ("explain", "boundary", "transition") if sn.get(k)))
        sr.setdefault("text", joined)
        if any(f == "previews/slide-%d.png" % n for f in present_previews):
            sr.setdefault("preview", "previews/slide-%d.png" % n)
        slide_rows.append(sr)
    lang = "zh" if zh_hint else "en"
    return dict(
        case=case, plan=base, evidence=evidence, inheritance=inheritance, render=render_view,
        font_audit=font_audit, slides=slide_rows, manifest=manifest, notes_rows=notes_rows,
        sources=sources, previews=present_previews, opts=opts,
        duration=sum(int(s.get("seconds", 0)) for s in slides),
        audience=base.get("audience", ""), lang=lang,
        template="template.pptx" if (Path(opts["out"]) / "template.pptx").exists() else "",
        template_sha=evidence.get("base_sha256", ""),
        status=opts["status"], summary=opts["summary"], limitations=opts["limitations"],
        checks=opts.get("checks", {}),
    )


OFFICIAL_FIELDS = ("editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions")


def is_official_contract(case):
    c = case.get("output_contract", case.get("outputContract"))
    if isinstance(c, list):
        return any(k in c for k in OFFICIAL_FIELDS)
    if isinstance(c, dict):
        blob = json.dumps(c, ensure_ascii=False)
        return any(k in blob for k in OFFICIAL_FIELDS)
    return False


def _locator_class(src):
    loc = str(src.get("locator", "")) + " " + str(src.get("quote", ""))
    kind = str(src.get("kind", ""))
    if re.search(r"(?i)(fig(?:ure)?\.?|图)\s*\d+", loc):
        return "figure"
    if re.search(r"(?i)(table|表)\s*\d+", loc):
        return "table"
    if re.search(r"(?i)(eq\.?|equation|公式|式)\s*\(?\d+", loc):
        return "equation"
    if kind in ("measured", "simulation"):
        return "data"
    return "section"


def _map_role(role, idx):
    r = str(role or "").lower()
    table = {
        "cover": "title", "title": "title", "title_slide": "title", "title-slide": "title",
        "background": "background", "intro": "background", "introduction": "background",
        "problem": "problem", "question": "problem", "motivation": "background",
        "method": "method", "methods": "method", "methodology": "method", "approach": "method",
        "result": "result", "results": "result", "evidence": "result", "finding": "result",
        "conclusion": "conclusion", "conclusions": "conclusion", "summary": "conclusion",
        "limitation": "limitation", "limitations": "limitation", "limits": "limitation",
        "outlook": "outlook", "future": "outlook",
    }
    if r in table:
        return table[r]
    return "title" if idx == 1 else "method"


def _content_map(ctx):
    slides = ctx["slides"]
    pages = (ctx.get("inheritance") or {}).get("pages", [])
    rows = []
    for i, s in enumerate(slides, 1):
        role = _map_role(s.get("role"), i)
        support = "main" if role in ("result", "conclusion", "limitation", "method", "problem") else "supporting"
        locators = []
        for src in s.get("sources", []):
            locators.append(dict(
                kind=_locator_class(src),
                label=str(src.get("locator", "")),
                page=int(src.get("page", 1)),
                quote=str(src.get("quote", "")),
                doc=str(src.get("doc", "")),
                evidence_kind=str(src.get("kind", "")),
            ))
        sn = s.get("speaker_notes") or {}
        notes_text = "\n".join(str(sn.get(k, "")) for k in ("explain", "boundary", "transition") if sn.get(k))
        if not notes_text:
            notes_text = str(s.get("notes", ""))
        layout_name = ""
        if i - 1 < len(pages):
            layout_name = str((pages[i - 1] or {}).get("layout_name", ""))
        if not layout_name:
            layout_name = str(s.get("layout", ""))
        row = dict(
            slide=i, page=i, role=role, support_level=support, layout=layout_name,
            claim=str(s.get("claim", "")), locators=locators,
            evidence_count=len(locators),
            notes_chars=len(re.sub(r"\s+", "", notes_text)),
            title=str(s.get("title", s.get("claim", ""))),
            fields_count=len(s.get("fields", [])),
        )
        prev = f"preview/slide-{i:02d}.png"
        if (Path(ctx["opts"]["out"]) / prev).is_file():
            row["preview"] = prev
        rows.append(row)
    return rows


def _workorder_counts(wo):
    counts = {}
    for it in (wo or {}).get("items", []) or []:
        st = str(it.get("status", "unknown"))
        counts[st] = counts.get(st, 0) + 1
    return counts


def build_compliance(ctx):
    slides = ctx["slides"]
    checks = ctx.get("checks") or {}
    inh = ctx.get("inheritance") or {}
    render = ctx.get("render") or {}
    fa = ctx.get("font_audit")
    wo = ctx.get("workorder") or {}
    rows = []

    def add(name, ok, severity, detail):
        rows.append(dict(check=name, status="pass" if ok else "fail", severity=severity, detail=detail))

    add("plan:structure_verified", bool(checks.get("structural")), "hard",
        "deck.py verify passed for %d slides; structural=%s" % (len(slides), bool(checks.get("structural"))))
    pages = inh.get("pages", []) or []
    chain_ok = len(pages) == len(slides) and all(bool(p.get("chain")) for p in pages)
    add("template:master_layout_theme_inherited", chain_ok, "hard",
        "%d/%d slides have an audited slideLayout→slideMaster→theme chain" % (len(pages), len(slides)))
    slots = [sl for p in pages for sl in (p.get("slots") or [])]
    free = [sl for sl in slots if sl.get("binding") == "free"]
    native = [sl for sl in slots if sl.get("binding") == "native_object"]
    add("layout:placeholder_binding_and_bounds", bool(checks.get("inheritance")), "hard",
        "adapt.audit passed: %d bound slots (%d placeholder, %d free with fallback, %d native); slide bounds and overlap checked"
        % (len(slots), len(slots) - len(free) - len(native), len(free), len(native)))
    src_counts = [len(s.get("sources", []) or []) for s in slides]
    cov = sum(1 for n in src_counts if n > 0)
    add("evidence:per_slide_source_locators", cov == len(slides), "hard",
        "%d/%d slides carry ≥1 source locator; total locators=%d" % (cov, len(slides), sum(src_counts)))
    render_ok = bool(checks.get("render") and checks.get("pdf_present") and checks.get("deck_hash_match")
                     and checks.get("page_count_match") and checks.get("render_flags", 0) == 0
                     and checks.get("text_not_found", 0) == 0)
    add("export:pptx_pdf_hash_and_page_count", render_ok, "hard",
        "render=%s pdf=%s deck_hash_match=%s page_count_match=%s flags=%s text_not_found=%s"
        % (checks.get("render"), checks.get("pdf_present"), checks.get("deck_hash_match"),
           checks.get("page_count_match"), checks.get("render_flags"), checks.get("text_not_found")))
    pics = sum(len(s.get("pictures", []) or []) for s in slides)
    add("images:proportional_crop_free", bool(checks.get("inheritance")), "hard",
        "%d picture objects; aspect ratio/crop and placeholder/free-box geometry checked by adapt.audit" % pics)
    if isinstance(fa, dict):
        unemb = list(fa.get("unembedded_fonts", []) or [])
        subs = list(fa.get("substituted_fonts", []) or [])
        add("fonts:pdf_embedding_checked", not unemb, "soft",
            "font_report.json present; observed=%d substituted=%d unembedded=%d"
            % (len(fa.get("observed_fonts", []) or []), len(subs), len(unemb)))
        if subs:
            rows.append(dict(check="fonts:declared_theme_substitution", status="fail", severity="soft",
                             detail="exported PDF uses fonts outside declared theme/rule list: " + ", ".join(subs[:10])))
    else:
        add("fonts:pdf_embedding_checked", False, "soft", "font_report.json absent; font embedding was not verified")
    if ctx.get("contract") is not None:
        c = ctx["contract"]
        add("contract:result_fields_and_paths", bool(c.get("passed")), "hard",
            "contract.py passed=%s; errors=%d; warnings=%d" % (bool(c.get("passed")), len(c.get("errors", []) or []), len(c.get("warnings", []) or [])))
    if wo.get("found"):
        items = wo.get("items", []) or []
        counts = _workorder_counts(wo)
        terminal = all(it.get("status") in ("done", "not_applicable", "refused_by_policy") for it in items)
        add("workorder:all_items_terminal", terminal, "hard",
            "workorder items=%d; statuses=%s" % (len(items), json.dumps(counts, ensure_ascii=False, sort_keys=True)))
        blocked = [str(it.get("id")) for it in items if it.get("status") not in ("done", "not_applicable", "refused_by_policy")]
        add("workorder:no_unresolved_automated_items", not blocked, "hard" if blocked else "soft",
            ("unresolved workorder ids: " + ", ".join(blocked)) if blocked else "no unresolved workorder items")
    return rows


def build_exceptions(ctx):
    rows = []
    def add(item, reason, impact="see the delivery manifest and related artifact"):
        r = dict(item=str(item), reason=str(reason), impact=str(impact))
        if r not in rows:
            rows.append(r)
    for e in ctx.get("errors", []) or []:
        add("delivery_error", e, "delivery validation failed or incomplete")
    for w in ctx.get("warnings", []) or []:
        if str(w).startswith("font audit:"):
            continue  # represented by structured font_substitution / font_not_embedded items
        add("delivery_warning", w, "recorded limitation of delivery")
    render = ctx.get("render") or {}
    for pg in render.get("pages", []) or []:
        for fl in pg.get("flags", []) or []:
            add("render:slide-%s" % pg.get("slide"), fl, "rendered page has a static flag")
    fa = ctx.get("font_audit") or {}
    for name in fa.get("substituted_fonts", []) or []:
        add("font_substitution:" + str(name),
            "exported PDF used a font outside the declared theme/rule list", "theme/fallback substitution is recorded in the font audit report")
    for name in fa.get("unembedded_fonts", []) or []:
        add("font_not_embedded:" + str(name), "pdffonts did not report embedding", "PDF portability risk")
    for it in (ctx.get("workorder") or {}).get("items", []) or []:
        if it.get("status") in ("refused_by_policy", "not_applicable", "needs_human", "failed", "executable", "planned", "unreadable"):
            add("workorder:" + str(it.get("id")), "%s: %s" % (it.get("status"), it.get("reason", "")),
                "workorder item not applied to the deck" if it.get("status") != "not_applicable" else "no applicable target on this deck")
    for path in ctx.get("unresolved_contract", []) or []:
        add("contract:" + str(path), "required contract field unresolved", "result.json incomplete for this field")
    if ctx.get("status") == "partial":
        add("status_partial", "not all structural/render/contract checks passed", "deliver as partial; see compliance_checks")
    return rows


def _value(key, sch, ctx, path=""):
    """Return (known, value) for a schema field using only verified artifacts."""
    k = key.lower()
    t = kind(sch)
    c = ctx["case"]
    if k == "case_id":
        return True, c.get("case_id", ctx["plan"].get("case_id", ""))
    if k in ("deck", "pptx", "presentation", "talk", "editable_deck", "pptx_file", "deck_file"):
        v = "talk.pptx"
    elif k in ("pdf", "export_pdf", "rendered_pdf", "pdf_file", "preview_pdf"):
        if not (Path(ctx["opts"]["out"]) / "talk.pdf").exists():
            return False, None
        v = "talk.pdf"
    elif k in ("slides",):
        if t == "string":
            return True, "slides.json"
        if t == "array":
            it = (sch or {}).get("items", {})
            if kind(it) == "string":
                return True, ctx["previews"] or ["slides.json"]
            return True, ctx["slides"]
        if t == "object":
            return True, dict(file="slides.json", count=len(ctx["slides"]), pages=ctx["slides"])
        return True, ctx["slides"]
    elif k in ("slides_json", "slide_manifest", "slide_evidence", "page_evidence"):
        return True, "slides.json" if t == "string" else ctx["slides"]
    elif k in ("slide_count", "page_count", "slides_count", "num_slides", "num_pages", "pages"):
        v = len(ctx["slides"])
    elif k in ("seconds", "duration", "duration_seconds", "total_seconds"):
        v = ctx["duration"]
    elif k in ("min_pt", "min_font_pt"):
        v = ctx["plan"].get("min_pt", 16)
    elif k in ("audience", "target_audience"):
        v = ctx["audience"]
    elif k in ("layout", "layouts", "template_layout", "master"):
        return _fit(ctx["inheritance"].get("pages") or [{}], t)
    elif k in ("notes", "speaker_notes", "note_file", "notes_file"):
        if t == "array":
            return True, ctx["notes_rows"]
        if t == "object":
            return True, dict(file="notes.md", slides=ctx["notes_rows"])
        return True, "notes.md"
    elif k in ("evidence", "evidence_file", "evidence_json", "evidence_table"):
        if t == "string":
            return True, "evidence.json"
        if t == "array":
            return True, ctx["evidence"].get("slides", [])
        return True, ctx["evidence"]
    elif k in ("inheritance", "inheritance_json", "inheritance_audit"):
        if t == "string":
            return True, "inheritance.json"
        return True, ctx["inheritance"]
    elif k in ("render", "render_report", "render_json", "render_audit"):
        if t == "string":
            return ((Path(ctx["opts"]["out"]) / "render.json").exists(), "render.json" if ctx["render"] is not None else None)
        if ctx["render"] is None:
            return False, None
        return True, ctx["render"]
    elif k in ("font_report", "font_audit", "fonts_report", "font_check"):
        if t == "array":
            return True, (ctx["font_audit"] or {}).get("observed_fonts", [])
        if t == "string":
            exists = (Path(ctx["opts"]["out"]) / "font_report.json").exists()
            return (exists, "font_report.json" if exists else None)
        if ctx["font_audit"] is None:
            return False, None
        return True, ctx["font_audit"]
    elif k in ("fonts", "observed_fonts"):
        return True, (ctx["font_audit"] or {}).get("observed_fonts", [])
    elif k in ("replacements", "substitutions", "font_substitutions"):
        return True, (ctx["font_audit"] or {}).get("substituted_fonts", [])
    elif k in ("previews", "preview_files", "preview_images", "images", "page_images", "pngs"):
        if t == "string":
            return True, ctx["previews"][0] if ctx["previews"] else ""
        if t == "object":
            return True, dict(dir="previews", count=len(ctx["previews"]), files=ctx["previews"])
        return True, ctx["previews"]
    elif k in ("preview", "rendered_preview", "contact_sheet", "contact_sheet_file", "overview_image"):
        if k in ("contact_sheet", "contact_sheet_file", "overview_image"):
            exists = (Path(ctx["opts"]["out"]) / "contact_sheet.png").exists()
            return (exists, "contact_sheet.png" if exists else None)
        if t == "array":
            return True, ctx["previews"]
        if t == "object":
            return True, dict(pdf="talk.pdf", previews=ctx["previews"], contact_sheet="contact_sheet.png")
        return True, ("previews/slide-1.png" if ctx["previews"] else "talk.pdf")
    elif k in ("manifest", "deliver_manifest", "delivery_manifest"):
        if t == "string":
            return True, "deliver_manifest.json"
        if t == "object":
            return True, ctx["manifest"]
        return True, "deliver_manifest.json"
    elif k in ("template", "template_file", "base_template"):
        if t == "string":
            return (bool(ctx["template"]), ctx["template"] or None)
        if t == "object":
            return True, dict(file=ctx["template"], sha256=ctx["template_sha"])
        return True, ctx["template"]
    elif k in ("template_sha256", "base_sha256"):
        return True, ctx["template_sha"]
    elif k in ("sources", "references", "evidence_sources", "source_evidence"):
        if t == "string":
            return True, "evidence.json"
        if t == "array":
            it = (sch or {}).get("items", {})
            if kind(it) == "string":
                return True, [f"{s.get('doc')} p.{s.get('page')} {s.get('locator')}" for s in ctx["sources"]]
            return True, ctx["sources"]
        return True, ctx["sources"]
    elif k == "editable_source":
        pptx = Path(ctx["opts"]["out"]) / "presentation.pptx"
        if not pptx.is_file():
            return False, None
        return True, dict(path="presentation.pptx", bytes=pptx.stat().st_size, sha256=sha(pptx),
                          format="pptx", editable=True, slides=len(ctx["slides"]),
                          editable_note="native text boxes, tables, placeholders and speaker notes remain editable in PowerPoint/WPS; no slide is flattened to an image")
    elif k == "export_artifact":
        out = Path(ctx["opts"]["out"])
        pdf = out / "presentation.pdf"
        art = dict(pdf=None, previews=list(ctx.get("canonical_previews", []) or []),
                   contact_sheet=("contact_sheet.png" if (out / "contact_sheet.png").is_file() else None),
                   renderer=str((ctx.get("render") or {}).get("renderer", "")),
                   render_status=("native_export" if (ctx.get("render") and pdf.is_file()) else "unrendered"),
                   render_report=("render.json" if (out / "render.json").is_file() else None))
        if pdf.is_file():
            art["pdf"] = dict(path="presentation.pdf", bytes=pdf.stat().st_size, sha256=sha(pdf),
                              pages=len(ctx["slides"]), matches_pptx_hash=bool((ctx.get("manifest") or {}).get("checks", {}).get("deck_hash_match") and (ctx.get("manifest") or {}).get("checks", {}).get("page_count_match")))
        fa = ctx.get("font_audit")
        if isinstance(fa, dict):
            art["font_embedding_ok"] = not bool(fa.get("unembedded_fonts"))
            art["fonts_not_embedded"] = list(fa.get("unembedded_fonts", []) or [])
            art["font_report"] = "font_report.json"
        else:
            art["font_embedding_ok"] = None
            art["fonts_not_embedded"] = []
        return True, art
    elif k in ("content_map", "slide_content_map", "page_content_map"):
        return True, _content_map(ctx)
    elif k in ("compliance_checks", "compliance", "quality_checks_report"):
        return True, build_compliance(ctx)
    elif k == "exceptions":
        return True, build_exceptions(ctx)
    elif k in ("workorder", "workorder_report", "slide_workorder"):
        if ctx.get("workorder") is None:
            return False, None
        if t == "string":
            return ((Path(ctx["opts"]["out"]) / "workorder_report.json").is_file(), "workorder_report.json")
        return True, ctx["workorder"]
    elif k in ("status", "state", "result_status"):
        want_complete = ctx["opts"]["status"] == "complete"
        fallback = ("ok" if want_complete else "partial") if ctx.get("official") else ctx["opts"]["status"]
        return True, enum_pick(sch, want_complete, fallback)
    elif k in ("summary", "abstract", "overview", "description"):
        return True, ctx["summary"]
    elif k in ("limitations", "limitation", "caveats", "uncertainty", "notes_on_limits"):
        if t == "array":
            return True, [x for x in ctx["limitations"].split("\n") if x.strip()]
        return True, ctx["limitations"]
    elif k in ("checks", "validation", "quality_checks", "deliver_checks"):
        return True, ctx["opts"]["checks"]
    elif k in ("output_files", "files", "artifacts", "deliverables", "delivered_files"):
        return True, ctx["manifest"]["files"]
    elif k in ("fonts_embedded", "font_embedding"):
        fa = ctx["font_audit"] or {}
        return True, dict(observed=fa.get("observed_fonts", []), unembedded=fa.get("unembedded_fonts", []),
                          report="font_report.json")
    elif k in ("generated_at", "created_at", "timestamp"):
        return True, ctx["opts"]["generated_at"]
    elif k in ("version", "skill_version"):
        return True, "academic-template-transfer-v4"
    elif k in ("review", "review_report"):
        exists = (Path(ctx["opts"]["out"]) / "review.json").exists()
        return (exists, "review.json" if exists else None)
    elif k in ("changes", "change_log", "revisions"):
        return True, ctx["manifest"].get("revision", [])
    elif k in ("warnings", "render_warnings"):
        return True, (ctx["render"] or {}).get("warnings", [])
    elif k in ("renderer", "render_engine"):
        return True, (ctx["render"] or {}).get("renderer", "")
    elif k in ("rendered", "render_ok", "pdf_ok", "exported", "has_pdf", "has_render"):
        return True, bool(ctx["render"] is not None and (Path(ctx["opts"]["out"]) / "talk.pdf").exists())
    elif k in ("language", "lang"):
        return True, ctx["lang"]
    elif k in ("locale", "language_code"):
        return True, "zh-CN" if ctx["lang"] == "zh" else "en-US"
    elif k in ("export_format", "formats", "delivered_formats"):
        fmts = ["pptx"] + (["pdf"] if (Path(ctx["opts"]["out"]) / "talk.pdf").exists() else [])
        if t == "array":
            return True, fmts
        return True, "+".join(fmts)
    elif t in ("string", "array", "any") and (
            k.startswith(("output_", "rendered_", "delivery_", "deliverable_")) or
            k.endswith(("_pptx", "_pdf", "_png", "_md", "_json", "_path", "_file", "_preview", "_previews", "_notes", "_slides"))):
        # Conservative alias layer for common custom contract names; never guesses scientific values.
        if "template" in k:
            v = ctx["template"] or None
        elif "pptx" in k or "deck" in k or "presentation" in k:
            v = "talk.pptx"
        elif "pdf" in k:
            v = "talk.pdf" if (Path(ctx["opts"]["out"]) / "talk.pdf").exists() else None
        elif "contact" in k:
            v = "contact_sheet.png" if (Path(ctx["opts"]["out"]) / "contact_sheet.png").exists() else None
        elif "png" in k or "preview" in k:
            v = ctx["previews"] if (t == "array" or k.endswith("s")) else (ctx["previews"][0] if ctx["previews"] else None)
        elif "font" in k:
            if t == "array":
                v = (ctx["font_audit"] or {}).get("observed_fonts", [])
            else:
                v = "font_report.json" if (Path(ctx["opts"]["out"]) / "font_report.json").exists() else None
        elif "slide" in k or "page" in k:
            v = "slides.json"
        elif "note" in k or "script" in k:
            v = "notes.md"
        elif "inherit" in k or "lineage" in k:
            v = "inheritance.json"
        elif "render" in k:
            v = "render.json" if (Path(ctx["opts"]["out"]) / "render.json").exists() else None
        elif "manifest" in k:
            v = "deliver_manifest.json"
        elif "evidence" in k or "source" in k:
            v = "evidence.json"
        elif "audit" in k:
            v = "inheritance.json"
        else:
            v = None
        if v is None:
            return False, None
        return _fit(v, t)
    else:
        return False, None
    return _fit(v, t)


def _fit(v, t, sch=None):
    if t == "any":
        return True, v
    if t == "string":
        if isinstance(v, (dict, list)):
            return True, json.dumps(v, ensure_ascii=False)
        return True, str(v)
    if t in ("integer", "number"):
        if isinstance(v, bool):
            return True, int(v)
        if isinstance(v, (int, float)):
            return True, int(v) if t == "integer" else v
        return False, None
    if t == "boolean":
        return True, bool(v)
    if t == "array":
        return True, v if isinstance(v, list) else [v]
    if t == "object":
        return True, v if isinstance(v, dict) else {"value": v}
    return True, v


def fill_obj(obj, sch, ctx, path="$"):
    """Fill known values while preserving existing verified/custom values. Return unresolved required paths."""
    unresolved = []
    req = (sch or {}).get("required", {}) or {}
    opt = (sch or {}).get("optional", {}) or {}
    for key, child in req.items():
        known, val = _value(key, child, ctx, path + "." + key)
        t = kind(child)
        if known:
            ok, fitted = _fit(val, t, child)
            if ok:
                obj[key] = fitted
            else:
                unresolved.append(path + "." + key)
        elif empt(obj.get(key)):
            # nested object: start with an empty dict and recurse so known subfields can be filled
            if t == "object":
                obj[key] = obj.get(key) if isinstance(obj.get(key), dict) else {}
            else:
                unresolved.append(path + "." + key)
    for key, child in opt.items():
        if key in obj and not empt(obj.get(key)):
            continue
        known, val = _value(key, child, ctx, path + "." + key)
        if known:
            t = kind(child)
            ok, fitted = _fit(val, t, child)
            if ok and not (isinstance(fitted, str) and fitted == ""):
                obj[key] = fitted
    # recurse into declared object fields present as dicts (e.g. checks, evidence object)
    for key, child in list(req.items()) + list(opt.items()):
        if kind(child) == "object" and isinstance(obj.get(key), dict) and child.get("required"):
            unresolved += fill_obj(obj[key], child, ctx, path + "." + key)
    return unresolved


def run(case_p, plan_p, build_p, proof_p, out_p, status_arg="auto", note="", allow_incomplete=False, no_proof=False, review_p=None, workorder_p=None):
    case_p, plan_p, build_p, out_p = Path(case_p), Path(plan_p), Path(build_p), Path(out_p)
    proof_p = None if no_proof else (Path(proof_p) if proof_p and str(proof_p).lower() not in ("-", "none") else None)
    review_p = Path(review_p) if review_p else None
    case = load(case_p)
    plan = load(plan_p)
    if out_p.resolve() in (build_p.resolve(), proof_p.resolve() if proof_p else None):
        raise ValueError("out directory must differ from build and proof directories")
    out_p.mkdir(parents=True, exist_ok=True)
    # Clean only our known generated render/delivery files; keep result.json for custom-field preservation.
    for stale in ("talk.pdf", "render.json", "font_report.json", "review.json", "speaker.md", "contact_sheet.png"):
        if (out_p / stale).is_file():
            (out_p / stale).unlink()

    errors, warnings = [], []
    D.verify(plan_p, build_p)                       # structural + evidence binding re-check
    A.audit(plan_p, build_p)                        # inheritance / layout / styles re-check
    evidence = load(build_p / "evidence.json")
    inheritance = load(build_p / "inheritance.json")

    # 1. Copy deck artifacts through the canonical exporter (also writes slides.json + notes.md).
    D.export(plan_p, build_p, out_p, None, None)
    slides = load(out_p / "slides.json")
    if len(slides) != len(plan["slides"]):
        errors.append("slides.json count differs from plan")

    # 2. Copy rendered artifacts.
    proof_ok = proof_p is not None and proof_p.is_dir()
    pdf_ok = proof_ok and (proof_p / "talk.pdf").is_file()
    render = None
    font_audit = None
    pngs = []
    if proof_ok:
        pp = out_p / "previews"
        if pp.exists():
            shutil.rmtree(pp)
        for src in sorted(proof_p.glob("slide-*.png"), key=lambda q: int(re.findall(r"\d+", q.stem)[-1]) if re.findall(r"\d+", q.stem) else 0):
            pp.mkdir(parents=True, exist_ok=True)
            dst = pp / src.name
            shutil.copy2(src, dst)
            pngs.append(dst)
        if (proof_p / "talk.pdf").is_file():
            shutil.copy2(proof_p / "talk.pdf", out_p / "talk.pdf")
        for name in ("render.json", "font_report.json", "review.json"):
            if (proof_p / name).is_file():
                shutil.copy2(proof_p / name, out_p / name)
        if (proof_p / "review.json").is_file():
            shutil.copy2(proof_p / "review.json", out_p / "review.json")
        if (out_p / "render.json").is_file():
            render = load(out_p / "render.json")
        if (out_p / "font_report.json").is_file():
            font_audit = load(out_p / "font_report.json")
    if review_p and review_p.is_dir():
        for name in ("review.json", "speaker.md"):
            if (review_p / name).is_file():
                shutil.copy2(review_p / name, out_p / name)
        if not (out_p / "review.json").exists():
            warnings.append("review directory provided but review.json not found")
    if not proof_ok and not no_proof:
        warnings.append("proof directory missing: PDF/PNG render artifacts not copied")
    if pngs:
        try:
            if not contact_sheet(pngs, out_p / "contact_sheet.png"):
                warnings.append("contact sheet not built: no slide PNGs")
        except Exception as e:
            warnings.append("contact sheet failed: " + str(e))
    elif proof_ok:
        warnings.append("contact sheet not built: no slide PNGs")

    # 2b. Canonical interface names (presentation.pptx/pdf + preview/slide-XX.png).
    canonical_previews = []
    if (out_p / "talk.pptx").is_file():
        shutil.copy2(out_p / "talk.pptx", out_p / "presentation.pptx")
    if pdf_ok and (out_p / "talk.pdf").is_file():
        shutil.copy2(out_p / "talk.pdf", out_p / "presentation.pdf")
    if pngs:
        pvdir = out_p / "preview"
        if pvdir.exists():
            shutil.rmtree(pvdir)
        pvdir.mkdir(parents=True, exist_ok=True)
        for idx, src in enumerate(pngs, 1):
            name = "slide-%02d.png" % idx
            shutil.copy2(src, pvdir / name)
            canonical_previews.append("preview/" + name)

    # 2c. Slide workorder report (only when explicitly supplied or produced in the plan directory).
    workorder = None
    wo_src = Path(workorder_p) if workorder_p else None
    if wo_src is None and (plan_p.parent / "workorder_report.json").is_file():
        wo_src = plan_p.parent / "workorder_report.json"
    if wo_src is not None:
        if wo_src.is_file():
            try:
                workorder = load(wo_src)
                shutil.copy2(wo_src, out_p / "workorder_report.json")
            except Exception as e:
                warnings.append("workorder_report unreadable: " + str(e))
        else:
            warnings.append("workorder_report not found: " + str(wo_src))

    # 3. Copy immutable target template for traceability (never modify it).
    base_template = (plan_p.parent / plan["base"]).resolve()
    if base_template.is_file() and base_template.suffix.lower() == ".pptx":
        shutil.copy2(base_template, out_p / "template.pptx")
    else:
        warnings.append("template file not available for output copy: " + str(base_template))

    # 4. Check render evidence.
    render_checks = dict(present=render is not None, pdf_present=pdf_ok, deck_hash_match=False,
                         page_count_match=False, flags=[], text_not_found=[])
    if render is not None:
        render_checks["deck_hash_match"] = (render.get("deck") == evidence.get("deck_sha256"))
        pages = render.get("pages", [])
        render_checks["page_count_match"] = (len(pages) == len(slides))
        fl = []
        for pg in pages:
            for f in pg.get("flags", []):
                fl.append("slide %s: %s" % (pg.get("slide"), f))
        render_checks["flags"] = fl
        render_checks["text_not_found"] = [pg.get("slide") for pg in pages if pg.get("text_not_found")]
        if not render_checks["deck_hash_match"]:
            errors.append("render.json deck hash does not match current talk.pptx")
        if not render_checks["page_count_match"]:
            errors.append("render.json page count does not match deck")
        if fl:
            errors.append("render flags remain: " + "; ".join(fl[:8]))
        if render_checks["text_not_found"]:
            errors.append("render text not found on slides: " + str(render_checks["text_not_found"]))
        if pdf_ok:
            rr = render.get("pdf")
            if rr and rr != sha(out_p / "talk.pdf"):
                errors.append("render.json pdf hash differs from copied talk.pdf")
        elif not no_proof:
            errors.append("talk.pdf missing from proof directory")
        if render.get("warnings"):
            warnings += list(render["warnings"])
    else:
        if not no_proof:
            warnings.append("render.json missing: deck is structurally checked but not rendered")

    # 5. Assemble manifest and status.
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out_files = []
    for p in sorted(out_p.rglob("*")):
        if p.is_file() and p.name not in ("deliver_manifest.json",):
            out_files.append(str(p.relative_to(out_p)).replace("\\", "/"))
    strict_ok = (render is not None and pdf_ok and render_checks["deck_hash_match"]
                 and render_checks["page_count_match"] and not render_checks["flags"]
                 and not render_checks["text_not_found"] and not errors)
    review_present = (out_p / "review.json").exists()
    status = "complete" if strict_ok else "partial"
    if status_arg == "complete" and status != "complete":
        warnings.append("complete status requested but render/structural checks are not all complete; recorded partial")
    if status_arg == "partial":
        status = "partial"
    limitation_parts = []
    if status != "complete":
        limitation_parts.append("Render or structural checks are incomplete; see checks/errors and warnings.")
    if render and render.get("warnings"):
        limitation_parts.append("Render warnings: " + "; ".join(render["warnings"]))
    limitation_parts.append("Visual and scientific accuracy review still requires opening contact_sheet.png / previews/slide-*.png and recording review.json; automated checks do not replace it.")
    if note.strip():
        limitation_parts.append(note.strip())
    limitations = "\n".join(limitation_parts)
    renderer = (render or {}).get("renderer", "")
    summary = ("%d slides, %d s, audience: %s. Template master/layout/theme inheritance and evidence bindings verified; "
               "rendered preview: %s; PDF/PNG export checked with %s. Contract unresolved fields: see deliver_manifest.json." % (
                   len(slides), sum(int(s.get("seconds", 0)) for s in slides), plan.get("audience", ""),
                   "present" if pdf_ok else "absent", renderer or "no renderer"))
    checks = dict(structural=True, inheritance=True, render=render is not None,
                  pdf_present=pdf_ok, deck_hash_match=render_checks["deck_hash_match"],
                  page_count_match=render_checks["page_count_match"],
                  render_flags=len(render_checks["flags"]), text_not_found=len(render_checks["text_not_found"]),
                  proof_ok=proof_ok or no_proof, review_present=review_present,
                  contract=None, strict_status=strict_ok)
    manifest = dict(case_id=case.get("case_id", plan.get("case_id")), generated_at=generated_at,
                    skill="academic-template-transfer", version="v5", status=status,
                    deck_sha256=sha(out_p / "talk.pptx"), pdf_sha256=(sha(out_p / "talk.pdf") if pdf_ok else ""),
                    template_sha256=evidence.get("base_sha256", ""), files=out_files,
                    slides=len(slides), seconds=sum(int(s.get("seconds", 0)) for s in slides),
                    checks=checks, render_flags=render_checks["flags"], warnings=warnings, errors=errors,
                    revision=[dict(version="v5", change="official 7-field result contract, canonical presentation.pptx/pdf + preview/slide-XX.png, workorder audit integration")])
    save(out_p / "deliver_manifest.json", manifest)
    manifest["files"] = sorted(out_files + ["deliver_manifest.json"])

    # 6. Fill result.json against output_contract (or a rich standard result when absent).
    contract = case.get("output_contract", case.get("outputContract"))
    schema = C.norm(contract) if contract is not None else None
    existing = {}
    if (out_p / "result.json").is_file():
        try:
            existing = load(out_p / "result.json")
        except Exception:
            existing = {}
    official = is_official_contract(case)
    ctx = result_context(case, plan, evidence, inheritance, render, font_audit, slides, manifest,
                         dict(out=str(out_p), status=status, summary=summary, limitations=limitations,
                              checks=checks, generated_at=generated_at))
    ctx.update(official=official, canonical_previews=canonical_previews, workorder=workorder,
               errors=list(errors), warnings=list(warnings), unresolved_contract=[])
    unresolved = []
    if schema is None:
        result = existing if isinstance(existing, dict) else {}
        standard = dict(case_id=case.get("case_id", plan.get("case_id")), deck="talk.pptx",
                        pptx="talk.pptx", presentation="talk.pptx",
                        pdf="talk.pdf" if pdf_ok else "", slides=slides, notes="notes.md",
                        speaker_notes="notes.md", evidence="evidence.json", inheritance="inheritance.json",
                        render="render.json" if render is not None else "",
                        font_report="font_report.json" if font_audit is not None else "",
                        previews=ctx["previews"],
                        preview=(ctx["previews"][0] if ctx["previews"] else ("talk.pdf" if pdf_ok else "")),
                        contact_sheet="contact_sheet.png" if (out_p / "contact_sheet.png").exists() else "",
                        template=ctx["template"], template_sha256=ctx["template_sha"],
                        slides_count=len(slides), page_count=len(slides), duration_seconds=ctx["duration"],
                        language=ctx["lang"], status=status, summary=summary, limitations=limitations,
                        checks=checks, output_files=manifest["files"], manifest="deliver_manifest.json",
                        generated_at=generated_at)
        result.update(standard)
        warnings.append("no output_contract in case.json; filled standard fields plus existing custom fields")
    else:
        result = existing if isinstance(existing, dict) else {}
        if case.get("case_id") is not None:
            result.setdefault("case_id", case.get("case_id"))
        unresolved = fill_obj(result, schema, ctx)
        if case.get("case_id") is not None:
            result["case_id"] = case.get("case_id")
        if unresolved:
            warnings.append("unknown required contract fields were not invented; fill them from verified artifacts and rerun deliver.py")
    save(out_p / "result.json", result)

    rep = C.validate(case_p, out_p / "result.json", out_p, strict=(status == "complete"))
    if official:
        ctx["contract"] = rep
        ctx["unresolved_contract"] = list(unresolved)
        result["compliance_checks"] = build_compliance(ctx)
        result["exceptions"] = build_exceptions(ctx)
        save(out_p / "result.json", result)
        rep = C.validate(case_p, out_p / "result.json", out_p, strict=(status == "complete"))
    # Keep an embedded checks object in sync with the actual contract result.
    if isinstance(result.get("checks"), dict) and result["checks"].get("contract") is None:
        result["checks"]["contract"] = bool(rep.get("passed"))
        save(out_p / "result.json", result)
        rep = C.validate(case_p, out_p / "result.json", out_p, strict=(status == "complete"))
    unresolved_all = sorted(set(unresolved + rep.get("errors", [])))
    final_status = "complete" if (rep.get("passed") and not unresolved_all and strict_ok) else "partial"
    # Keep result.json status in sync with verified final state, using the contract's own vocabulary.
    sch_status = None
    if schema:
        sch_status = (schema.get("required", {}).get("status")
                      or schema.get("optional", {}).get("status"))
    desired = enum_pick(sch_status, final_status == "complete",
                        ("ok" if final_status == "complete" else "partial") if official else final_status)
    changed = result.get("status") != desired
    if changed:
        result["status"] = desired
    if isinstance(result.get("checks"), dict):
        result["checks"]["contract"] = bool(rep.get("passed"))
    if official:
        ctx["status"] = final_status
        ctx["contract"] = rep
        ctx["unresolved_contract"] = list(unresolved_all)
        result["compliance_checks"] = build_compliance(ctx)
        result["exceptions"] = build_exceptions(ctx)
        changed = True
    if changed:
        save(out_p / "result.json", result)
        rep = C.validate(case_p, out_p / "result.json", out_p, strict=(final_status == "complete"))
        unresolved_all = sorted(set(unresolved + rep.get("errors", [])))
        final_status = "complete" if (rep.get("passed") and not unresolved_all and strict_ok) else "partial"
    checks["contract"] = bool(rep.get("passed"))
    manifest["checks"] = checks
    manifest["contract"] = dict(passed=rep.get("passed"), errors=rep.get("errors", []),
                                warnings=rep.get("warnings", []), checked_fields=rep.get("checked_fields", []))
    manifest["unresolved_required"] = unresolved_all
    manifest["warnings"] = warnings
    manifest["status"] = final_status
    manifest["errors"] = errors + rep.get("errors", [])
    manifest["files"] = out_files
    save(out_p / "deliver_manifest.json", manifest)

    ok = rep.get("passed") and not manifest["unresolved_required"] and strict_ok and final_status == "complete"
    print("DELIVER", "OK" if ok else "INCOMPLETE", "status=%s" % manifest["status"],
          "slides=%d" % len(slides), "pdf=%s" % ("yes" if pdf_ok else "no"),
          "contract=%s" % ("pass" if rep.get("passed") else "fail"),
          "unresolved=%d" % len(manifest["unresolved_required"]))
    for e in manifest["unresolved_required"][:8]:
        print(" unresolved:", e)
    for w in warnings[:8]:
        print(" warning:", w)
    print(" manifest:", out_p / "deliver_manifest.json")
    if not ok and not allow_incomplete:
        raise SystemExit(1)
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case", type=Path)
    ap.add_argument("plan", type=Path)
    ap.add_argument("build", type=Path)
    ap.add_argument("proof", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--status", choices=["auto", "complete", "partial"], default="auto")
    ap.add_argument("--note", default="")
    ap.add_argument("--allow-incomplete", action="store_true")
    ap.add_argument("--no-proof", action="store_true")
    ap.add_argument("--review", type=Path, default=None, help="review directory containing review.json/speaker.md")
    ap.add_argument("--workorder-report", type=Path, default=None, help="workorder_report.json produced by workorder.py")
    a = ap.parse_args()
    run(a.case, a.plan, a.build, None if a.no_proof else a.proof, a.out,
        a.status, a.note, a.allow_incomplete, a.no_proof, a.review, a.workorder_report)


if __name__ == "__main__":
    main()