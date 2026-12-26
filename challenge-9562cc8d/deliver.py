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
  * starts from an existing result.json or a contract scaffold, then fills
    only fields that can be proven from actual files/summary.json:
    case_id, status, main figure/caption paths, file lists, scalar summary
    fields, verification report;
  * applies --set values (JSON literals allowed) and runs contract.py.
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
        if target.exists() and target.resolve() != p.resolve() and not force:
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
    ap.add_argument("--status", default=None, choices=["complete", "partial", "failed"])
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
    if case_id is None and args.case and Path(args.case).is_file():
        print("warning: case.json has no case_id")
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
    for p in sorted(out.rglob("run.json")):
        r = load_json(p, None)
        if isinstance(r, dict):
            run_info = r
            break

    result = load_json(out / "result.json", None)
    scaffold_values = {}
    if not isinstance(result, dict):
        result = {"case_id": case_id} if case_id is not None else {}
        for name, child in schema.get("required", {}).items():
            if name == "case_id":
                continue
            result[name] = contract_mod._scaffold(child, name)
            scaffold_values[name] = result[name]
    if case_id is not None:
        result["case_id"] = case_id
    # Make sure every contract-required key exists, even if an old partial result lacked it.
    for name, child in schema.get("required", {}).items():
        if name not in result:
            result[name] = contract_mod._scaffold(child, name)
            scaffold_values[name] = result[name]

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
              "n_significant", "n_comparisons"):
        if k in summary and isinstance(summary[k], (str, int, float, bool)):
            pieces.append(f"{k}={summary[k]}")
    summary_line = "; ".join(pieces) if pieces else f"delivered {len(rel_files)} file(s)"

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
    else:
        fill("status", "complete" if not contract or not schema.get("required") else "partial")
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
    if contract is None:
        result.setdefault("case_id", case_id)
        result.setdefault("status", args.status or "partial")
        result.setdefault("summary", summary_line)
        result.setdefault("files", [r for r in rel_files if r != "result.json"])

    # Write manifest and result, then validate with contract.py.
    manifest = dict(case_id=case_id, created_utc=datetime.now(timezone.utc).isoformat(),
                    status=result.get("status", args.status or "partial"),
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