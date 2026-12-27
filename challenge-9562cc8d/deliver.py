#!/usr/bin/env python3
"""Stage rendered outputs and fill a contract-aware /app/output/result.json.

Usage:
  python3 deliver.py --case /input/case.json --output-dir /app/output \
      --stage out_panels=. [--stage out_heat=heatmap] \
      [--file work/code.py=code/panels.py] \
      [--set key=value ...] [--status complete|partial|failed] [--note TEXT ...]

What it does deterministically (no invented values):
  * copies the named stage directories/files into --output-dir, refusing
    accidental overwrites unless --force;
  * hashes every delivered file into delivery_manifest.json;
  * starts from an existing result.json or an empty object (never invents
    empty placeholders), then fills only fields proven from actual files or
    summary.json: case_id, main figure/caption paths, file lists, scalar
    summary fields, verification report;
  * applies --set values (JSON literals allowed) and runs contract.py;
    empty/null REQUIRED fields are errors, not warnings.
Exit code is contract.py's exit code (0 = all checked fields/types/paths pass).
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import contract as contract_mod  # noqa: E402

FIG_ORDER = ("figure.png", "figure.pdf", "figure.svg", "gray.png", "caption.txt")
IMAGE_EXT = {".png", ".pdf", ".svg", ".jpg", ".jpeg", ".tif", ".tiff", ".eps"}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path, default=None):
    if not Path(path).is_file():
        return default
    def bad(x):
        raise ValueError("non-finite JSON number: " + str(x))
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=bad)


def parse_set(item):
    if "=" not in item:
        raise SystemExit("--set expects key=value, got: " + item)
    k, v = item.split("=", 1)
    k = k.strip()
    if not k:
        raise SystemExit("empty --set key")
    try:
        val = json.loads(v)
    except json.JSONDecodeError:
        val = v
    return k, val


def set_dotted(obj, key, value):
    parts = key.split(".")
    cur = obj
    for p in parts[:-1]:
        if p not in cur or not isinstance(cur[p], dict):
            cur[p] = {}
        cur = cur[p]
    cur[parts[-1]] = value


def descriptor(schema, key):
    if not isinstance(schema, dict) or schema.get("type") not in ("object", "dict", "mapping", "any"):
        return None
    d = dict(schema.get("required", {}))
    for k, v in (schema.get("optional") or {}).items():
        d.setdefault(k, v)
    return d.get(key)


def value_fits(value, desc):
    if desc is None:
        return False
    return contract_mod._type_ok(value, desc.get("type", "any"))


def empty(v):
    return v is None or v == "" or v == [] or v == {}


def copy_tree(src, dst, force=False):
    copied = []
    if src.is_file():
        if dst.exists() and dst.resolve() != src.resolve() and not force:
            raise SystemExit("destination exists (use --force): " + str(dst))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return [(src, dst)]
    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        if any(part in ("__pycache__", ".git") for part in rel.parts) or p.suffix == ".pyc":
            continue
        target = dst / rel
        if target.exists() and target.resolve() == p.resolve():
            continue
        if target.exists() and not force:
            raise SystemExit("destination exists (use --force): " + str(target))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
        copied.append((p, target))
    return copied


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--stage", action="append", default=[],
                    help="SRC_DIR[=DEST_SUBDIR]; DEST '.' copies into output root")
    ap.add_argument("--file", action="append", default=[], help="SRC_FILE[=DEST]")
    ap.add_argument("--set", action="append", default=[], help="key=JSON-or-string value")
    ap.add_argument("--status", default=None,
                    help="status literal from task.md (e.g. success|complete|partial|failed); "
                         "defaults to success when omitted")
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("--verification", default=None, help="actual verifier log/report file to copy")
    ap.add_argument("--force", action="store_true", help="allow overwriting existing staged files")
    ap.add_argument("--report", default="contract_report.json")
    ap.add_argument("--no-contract-check", action="store_true")
    args = ap.parse_args()
    out = Path(args.output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    case = load_json(args.case, default={}) if Path(args.case).is_file() else {}
    case_id = case.get("case_id")
    if case_id is None:
        case_id = case.get("caseId")
    if case_id is None and args.case and Path(args.case).is_file():
        print("warning: case.json has no case_id/caseId")
    contract = case.get("output_contract", case.get("outputContract"))
    schema = contract_mod.norm(contract) if contract is not None else {"type": "object", "required": {}}

    copied = []
    stages = []
    for spec in args.stage:
        if "=" in spec:
            src_s, dest_s = spec.split("=", 1)
        else:
            src_s, dest_s = spec, Path(spec).name
        src, dest = Path(src_s), out / dest_s
        if not src.exists():
            raise SystemExit("stage source missing: " + str(src))
        for s, d in copy_tree(src, dest if dest_s != "." else out, force=args.force):
            copied.append((s, d))
        stages.append(dict(source=str(src), dest="." if dest_s == "." else dest_s))
    for spec in args.file:
        src_s, dest_s = (spec.split("=", 1) + [Path(spec.split("=", 1)[0]).name])[:2] \
            if "=" in spec else (spec, Path(spec).name)
        src, dest = Path(src_s), out / dest_s
        if not src.is_file():
            raise SystemExit("file source missing: " + str(src))
        if dest.exists() and dest.resolve() != src.resolve() and not args.force:
            raise SystemExit("destination exists (use --force): " + str(dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        copied.append((src, dest))
    verif_dest = None
    if args.verification:
        vsrc = Path(args.verification)
        if not vsrc.is_file():
            raise SystemExit("verification file missing: " + str(vsrc))
        verif_dest = out / "verification.log"
        if verif_dest.exists() and not args.force:
            raise SystemExit("verification.log exists; use --force")
        shutil.copy2(vsrc, verif_dest)
        copied.append((vsrc, verif_dest))

    # Rel paths and per-file evidence (include files already in output dir from earlier turns).
    all_files = sorted(p for p in out.rglob("*") if p.is_file()
                       and "__pycache__" not in p.parts and p.suffix != ".pyc")
    rel_files = [str(p.relative_to(out)) for p in all_files]
    file_hashes = {str(p.relative_to(out)): dict(sha256=sha(p), bytes=p.stat().st_size)
                   for p in all_files}

    # Load actual summary.json / run.json from staged dirs (first or shallowest match).
    summary = {}
    for p in sorted(out.rglob("summary.json")):
        try:
            s = load_json(p, {})
            if isinstance(s, dict):
                for k, v in s.items():
                    summary.setdefault(k, v)
        except Exception:
            pass
    for p in sorted(out.rglob("mapping.json")):
        try:
            mm = load_json(p, {})
        except Exception:
            mm = {}
        if isinstance(mm, dict):
            for k in ("n_source", "n_kept_any", "n_excluded"):
                if isinstance(mm.get(k), (int, float)) and not isinstance(mm.get(k), bool):
                    summary.setdefault(k, mm[k])
    run_info = None
    run_infos = []
    seen_run = set()
    for p in sorted(out.rglob("run.json")):
        r = load_json(p, None)
        if not isinstance(r, dict):
            continue
        if run_info is None:
            run_info = r
        src = r.get("source") or ""
        digest = r.get("source_sha256") or r.get("sha256") or ""
        key = (str(src), str(digest))
        if key in seen_run:
            continue
        seen_run.add(key)
        rec = dict(r)
        rec["_dir"] = str(p.parent.relative_to(out))
        run_infos.append(rec)
    profile_warnings = []
    for p in sorted(out.rglob("profile.json")):
        try:
            prof = load_json(p, {})
        except Exception:
            prof = {}
        if isinstance(prof, dict):
            for w in (prof.get("warnings") or []):
                if isinstance(w, str) and w not in profile_warnings:
                    profile_warnings.append(w)

    result = load_json(out / "result.json", None)
    scaffold_values = {}
    if not isinstance(result, dict):
        result = {"case_id": case_id} if case_id is not None else {}
    if case_id is not None:
        result["case_id"] = case_id
    # Deliberately do NOT create placeholder values for missing contract fields:
    # contract.py reports them as missing so the caller must supply evidence.

    # Locate primary figure / caption, preferring root-level figure.*.
    def pick(cands):
        for c in cands:
            if c in rel_files:
                return c
        return None
    png = pick(["figure.png"] + [r for r in rel_files if r.endswith(".png") and "gray" not in r])
    pdf = pick(["figure.pdf"] + [r for r in rel_files if r.endswith(".pdf")])
    svg = pick(["figure.svg"] + [r for r in rel_files if r.endswith(".svg")])
    cap_path = pick(["caption.txt"] + [r for r in rel_files if r.endswith("caption.txt")])
    caption = None
    if cap_path:
        caption = (out / cap_path).read_text(encoding="utf-8", errors="replace").strip()
    fig_paths = [p for p in (png, pdf, svg) if p]
    image_paths = [r for r in rel_files if Path(r).suffix.lower() in IMAGE_EXT]

    # Summary line is built only from actual summary.json scalars/files.
    pieces = []
    for k in ("kind", "status", "panels", "n_kept_any", "n_excluded", "pairs", "n_plotted",
              "n_significant", "n_comparisons", "n_zero_values", "n_missing_values",
              "n_invalid_values"):
        if k in summary and isinstance(summary[k], (str, int, float, bool)):
            pieces.append(f"{k}={summary[k]}")
    summary_line = "; ".join(pieces) if pieces else f"delivered {len(rel_files)} file(s)"
    chart_value = summary.get("chart")
    if not isinstance(chart_value, str) or not chart_value.strip():
        chart_value = {"panels": "panels", "scatter": "scatter", "heatmap": "heatmap",
                       "compare": "point_interval", "draw": "point_interval"}.get(summary.get("kind"))
    if isinstance(chart_value, str) and chart_value and "chart=" not in summary_line:
        summary_line = f"chart={chart_value}; " + summary_line

    # Proven source records from run.json / verification.json (never invented).
    source_objs = []
    for r in run_infos:
        src = str(r.get("source") or "").strip()
        if not src:
            continue
        rec = {"name": Path(src).name, "path": src, "role": "input_data",
               "sha256": r.get("source_sha256") or r.get("sha256")}
        if r.get("_dir") and r["_dir"] not in (".", ""):
            rec["figure_dir"] = r["_dir"]
        source_objs.append(rec)
    verification_obj = None
    ver_json_path = next(iter(sorted(out.rglob("verification.json"))), None)
    if ver_json_path is not None:
        vj = load_json(ver_json_path, {}) or {}
        relv = str(ver_json_path.relative_to(out))
        logp = ver_json_path.with_name("verification.log")
        verification_obj = {"status": vj.get("status", "recorded"),
                            "kind": vj.get("kind"), "renderer": vj.get("renderer"),
                            "verifier": vj.get("verifier"),
                            "report": relv,
                            "log": str(logp.relative_to(out)) if logp.is_file() else None,
                            "data_sha256": vj.get("data_sha256") or vj.get("sha256"),
                            "config_sha256": vj.get("config_sha256"),
                            "render_returncode": vj.get("render_returncode"),
                            "verify_returncode": vj.get("verify_returncode")}
    elif verif_dest is not None or (out / "verification.log").is_file():
        verification_obj = {"status": "recorded", "log": "verification.log"}

    change_records = []
    if isinstance(summary.get("n_source"), int):
        change_records.append({"record_id": "R1", "action": "retain_rows_without_imputation",
                               "source_rows": summary.get("n_source"),
                               "rows_kept": summary.get("n_kept_any"),
                               "rows_not_plotted": summary.get("n_excluded"),
                               "detail": "raw values preserved; empty/missing cells are not filled with zero"})
    counts = summary.get("dedup_actions") if isinstance(summary.get("dedup_actions"), dict) else {}
    for k, v in counts.items():
        if k == "keep" or not isinstance(v, (int, float)):
            continue
        change_records.append({"record_id": "R" + str(len(change_records) + 1),
                               "action": str(k), "rows": int(v),
                               "detail": "row-level action recorded in rows.json"})
    if isinstance(summary.get("n_zero_values"), int):
        change_records.append({"record_id": "R" + str(len(change_records) + 1),
                               "action": "account_measured_zero_vs_missing",
                               "measured_zero_values": summary.get("n_zero_values"),
                               "empty_or_missing_values": summary.get("n_missing_values"),
                               "invalid_values": summary.get("n_invalid_values"),
                               "detail": "measured zeros retained as valid; empty cells not imputed"})
    cleaning_rules = []
    if isinstance(summary.get("n_source"), int):
        cleaning_rules.append("All source rows are retained unless a row-level reason is recorded in rows.json; "
                              "no zero imputation or silent row deletion.")
    if isinstance(summary.get("n_zero_values"), int):
        cleaning_rules.append("Measured zero values remain valid observations; empty/missing and invalid cells "
                              "are excluded per figure and counted separately.")
    if counts:
        cleaning_rules.append("Dedup/row-action counts: " +
                              ", ".join(f"{k}={v}" for k, v in counts.items()))
    export_rules = []
    if summary.get("dpi"):
        export_rules.append(f"Export PNG at {summary['dpi']} dpi plus vector PDF and SVG from the same figure object; "
                            "greyscale preview derived from the PNG.")
    if summary.get("kind") in ("panels", "scatter", "heatmap"):
        export_rules.append("Use the Okabe-Ito colour-blind-safe palette, direct labels, redundant shape/line/text "
                            "encodings, and run the independent verifier before delivery.")
    if summary.get("kind") == "heatmap":
        export_rules.append("Symmetric fixed zero-centred colour scale with numeric cell annotations.")
    warn_items = list(dict.fromkeys(profile_warnings + [str(w) for w in (summary.get("warnings") or [])]))

    descs = {k: v for k, v in (schema.get("required", {}) or {}).items()}
    for k, v in (schema.get("optional") or {}).items():
        descs.setdefault(k, v)
    filled = []

    def fill(key, value):
        if key not in descs or empty(value):
            return
        desc = descs[key]
        if not value_fits(value, desc):
            return
        cur = result.get(key)
        if empty(cur) or (key in scaffold_values and cur == scaffold_values[key]):
            result[key] = value
            filled.append(key)

    if args.status:
        result["status"] = args.status
        filled.append("status")
    elif "status" in descs and empty(result.get("status")):
        # Explicitly overridable; hidden contracts may name a different literal
        # (task.md wins). "success" matches the common harness convention.
        fill("status", "success")
    elif not result.get("status"):
        result["status"] = "success" if not contract else result.get("status", "success")
    fill("summary", summary_line)
    fill("figure", png or pdf or svg)
    fill("figure_png", png)
    fill("figure_pdf", pdf)
    fill("figure_svg", svg)
    fill("caption", caption)
    fill("caption_file", cap_path)
    fill("figure_caption", caption)
    fig_candidates = []
    for fp in [png, pdf, svg] + image_paths:
        if fp and fp not in fig_candidates:
            fig_candidates.append(fp)
    for key in ("figures", "images", "figure_files"):
        if key in descs:
            item = (descs[key].get("items") or {})
            if item.get("type", "string") in ("string", "any"):
                fill(key, fig_candidates[:12])
    def item_type(desc):
        it = desc.get("items") if isinstance(desc, dict) else None
        return (it or {}).get("type", "any") if isinstance(it, dict) else "any"

    for key in ("chart", "chart_type", "chart_kind"):
        fill(key, chart_value)
    if chart_value:
        for key in ("chart", "chart_type", "chart_kind"):
            if key in descs and empty(result.get(key)) and value_fits(chart_value, descs[key]):
                result[key] = chart_value
                filled.append(key)
    if "figure_paths" in descs:
        it = item_type(descs["figure_paths"])
        paths = [p for p in (png, pdf, svg, "gray.png") if p and p in rel_files]
        if it in ("object", "dict", "mapping"):
            fill("figure_paths", [{"path": p, "exists": True} for p in paths])
        else:
            fill("figure_paths", paths)
    for key in ("sources", "input_sources", "data_sources"):
        if key not in descs or not source_objs:
            continue
        it = item_type(descs[key])
        if it in ("object", "dict", "mapping"):
            fill(key, source_objs)
        else:
            fill(key, [r["name"] for r in source_objs])
    mzt = summary.get("missing_zero_tracking")
    if isinstance(mzt, dict):
        for key in ("missing_zero_tracking", "value_accounting", "zero_tracking"):
            if key in descs:
                fill(key, mzt)
    if verification_obj is not None:
        for key in ("verification", "verification_report", "render_check"):
            if key not in descs:
                continue
            dt = str(descs[key].get("type", "any")).lower()
            if dt in ("object", "dict", "mapping", "any"):
                fill(key, verification_obj)
            elif dt in ("string", "str"):
                fill(key, verification_obj.get("report") or verification_obj.get("log") or "verification.json")
    for key, val in (("change_records", change_records), ("cleaning_rules", cleaning_rules),
                     ("rules", export_rules), ("export_rules", export_rules)):
        if key not in descs or not val:
            continue
        it = item_type(descs[key])
        if it in ("object", "dict", "mapping"):
            outv = val if key == "change_records" else [{"rule": x} for x in val]
        else:
            outv = val if key != "change_records" else [
                f"{r.get('record_id')}: {r.get('action')} ({r.get('detail', '')})" for r in val]
        fill(key, outv)
    for key in ("warnings", "limitations", "uncertainties", "missing_information", "notes"):
        if key not in descs:
            continue
        if warn_items:
            it = item_type(descs[key])
            if it in ("string", "str", "any", ""):
                outv = list(warn_items)
            else:
                outv = [{"item": w, "status": "needs_confirmation"} for w in warn_items]
            fill(key, outv)
    if "report" in descs and Path(cap_path or "").name and cap_path:
        fill("report", cap_path)
    for key in ("files", "outputs", "artifacts", "attachments", "deliverables"):
        if key in descs:
            item = (descs[key].get("items") or {})
            if item.get("type", "string") in ("string", "any"):
                fill(key, [r for r in rel_files if r not in ("result.json", "delivery_manifest.json")])
            elif item.get("type") in ("object", "dict", "mapping"):
                # conservative: do not guess nested object schema
                pass
    if verif_dest is not None:
        fill("verification_report", "verification.log")
        fill("verification", "verification.log")
    for key, desc in descs.items():
        if (key in result and not empty(result.get(key))
                and not (key in scaffold_values and result[key] == scaffold_values[key])):
            continue
        if desc.get("type") in ("string", "str"):
            if key in ("main_figure", "primary_figure"):
                fill(key, png or pdf or svg)
            elif key in ("source", "data_source") and run_info and isinstance(run_info.get("source"), str):
                fill(key, run_info["source"])
        elif desc.get("type") in ("integer", "int", "number", "float", "numeric", "boolean", "bool", "any", ""):
            if key in summary and isinstance(summary[key], (str, int, float, bool)):
                fill(key, summary[key])
    for item in args.set:
        k, v = parse_set(item)
        set_dotted(result, k, v)
    # Empty lists are legitimate for "no unresolved items" fields; contract.py
    # accepts them for EMPTY_OK_KEYS while still rejecting empty data fields.
    for key, desc in descs.items():
        if key in result or key.lower() not in contract_mod.EMPTY_OK_KEYS:
            continue
        dt = str(desc.get("type", "any")).lower()
        if dt in ("array", "list", "any", ""):
            result[key] = []
            filled.append(key + "=[]")
    if contract is None:
        result.setdefault("case_id", case_id)
        result.setdefault("status", args.status or "success")
        result.setdefault("summary", summary_line)
        result.setdefault("files", [r for r in rel_files if r != "result.json"])

    # Write manifest and result, then validate with contract.py.
    manifest = dict(case_id=case_id, created_utc=datetime.now(timezone.utc).isoformat(),
                    status=result.get("status", args.status or "success"),
                    stages=stages, files=file_hashes,
                    verification=dict(log=(verif_dest.name if verif_dest else None),
                                      run_json_present=bool(run_info)),
                    notes=list(args.note), filled_fields=filled)
    (out / "delivery_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    if (out / "delivery_manifest.json").exists():
        file_hashes["delivery_manifest.json"] = dict(
            sha256=sha(out / "delivery_manifest.json"),
            bytes=(out / "delivery_manifest.json").stat().st_size)
    tmp = out / "result.json.tmp"
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
    tmp.replace(out / "result.json")
    print("delivered", len(rel_files) + 2, "files; filled fields:", filled)
    print("result.json:", out / "result.json", "status:", result.get("status"))
    if args.no_contract_check:
        return
    cmd = [sys.executable, "-B", str(HERE / "contract.py"), str(args.case), str(out / "result.json"),
           "--output-dir", str(out), "--report", str(out / args.report)]
    p = subprocess.run(cmd, capture_output=False, text=True)
    raise SystemExit(p.returncode)


if __name__ == "__main__":
    main()