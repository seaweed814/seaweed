"""Validate a data-visualization result.json against case output_contract and actual files.

Usage:
  python3 contract.py case.json result.json [--output-dir /app/output] [--report contract_report.json]
  python3 contract.py case.json --scaffold result_draft.json

Checks:
  * case_id is preserved exactly (when present in case.json);
  * every field named by output_contract exists (supports JSON-Schema
    properties/required, list-of-names, fields list/dict, required_fields,
    and plain named field maps) and basic declared types match;
  * no NaN/Infinity; empty/null placeholders in REQUIRED fields are errors;
  * required_files entries exist under --output-dir;
  * string paths that look like deliverable files exist under --output-dir.
The script exits non-zero on errors and writes a machine-readable report.
It does not invent scientific values; --scaffold only creates an explicitly
incomplete skeleton for drafting and is never a completed result.
"""
from pathlib import Path
import argparse
import json
import re
import sys

PATH_EXT = r"(?:pptx|ppt|svg|png|jpe?g|pdf|json|jsonl|csv|tsv|md|txt|ya?ml|xlsx|xlsm|docx|log|zip|db|sqlite3?|eps|tiff?|bmp|py)"
PATH_RE = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_.\- ]*(?:/[A-Za-z0-9_.\- ]+)*\." + PATH_EXT + r"$", re.I)
EMPTY_OK_KEYS = {"missing_information", "missing_info", "missing_data", "warnings", "warning",
                 "limitations", "limitation", "uncertainties", "uncertainty", "notes", "note",
                 "errors", "exceptions", "unresolved", "skipped_checks", "not_applicable"}

def load(p):
    def bad(x):
        raise ValueError("non-finite JSON number: " + str(x))
    return json.loads(Path(p).read_text(encoding="utf-8-sig"), parse_constant=bad)

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def _type_of(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__

def _type_ok(value, t):
    if value is None:
        return True
    if not isinstance(t, str):
        return True
    t = t.lower()
    if t in ("string", "str"):
        return isinstance(value, str)
    if t in ("integer", "int"):
        return isinstance(value, int) and not isinstance(value, bool)
    if t in ("number", "float", "numeric"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t in ("boolean", "bool"):
        return isinstance(value, bool)
    if t in ("array", "list"):
        return isinstance(value, list)
    if t in ("object", "dict", "mapping"):
        return isinstance(value, dict)
    if t == "null":
        return value is None
    return True

def norm(schema):
    """Normalise common output_contract shapes to {type, required, items, names}."""
    if schema is None:
        return {"type": "any", "required": {}}
    if isinstance(schema, str):
        # e.g. "string" or a field name; descriptor strings are treated as types
        return {"type": schema, "required": {}}
    if isinstance(schema, list):
        # list of required field names or node descriptors
        req = {}
        for item in schema:
            if isinstance(item, str):
                req[item] = {"type": "any", "name": item}
                continue
            ns = norm(item)
            name = ns.get("name")
            if not name and isinstance(item, dict):
                name = item.get("key") or item.get("field") or item.get("id")
            if name:
                ns["name"] = str(name)
                req[str(name)] = ns
        return {"type": "object", "required": req}
    if not isinstance(schema, dict):
        return {"type": "any", "required": {}, "name": str(schema)}
    out = {"type": schema.get("type", "any"), "required": {}}
    if "name" in schema:
        out["name"] = schema["name"]
    props = None
    required_names = None
    # JSON-schema: properties + required
    if isinstance(schema.get("properties"), dict):
        props = schema["properties"]
        if isinstance(schema.get("required"), list):
            required_names = [str(x) for x in schema["required"]]
        else:
            required_names = list(props)
    # fields list or dict
    elif "fields" in schema:
        f = schema["fields"]
        if isinstance(f, dict):
            props = f
            required_names = [str(x) for x in schema.get("required", list(f))]
        elif isinstance(f, list):
            props = {}
            for item in f:
                if isinstance(item, str):
                    props[item] = {"type": "any"}
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("key") or item.get("field") or item.get("id")
                    if name:
                        props[str(name)] = item
            required_names = [str(x) for x in schema.get("required", list(props))]
    elif "required_fields" in schema:
        rf = schema["required_fields"]
        if isinstance(rf, dict):
            props = rf; required_names = list(rf)
        elif isinstance(rf, list):
            props = {}
            for item in rf:
                if isinstance(item, str):
                    props[item] = {"type": "any"}
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("key") or item.get("field") or item.get("id")
                    if name:
                        props[str(name)] = item
            required_names = list(props)
    elif isinstance(schema.get("required"), dict):
        # required mapping: name -> descriptor/type
        props = schema["required"]
        required_names = list(props)
    elif isinstance(schema.get("required"), list):
        # required list + top-level type/description; sibling field descriptors not known
        required_names = [str(x) for x in schema["required"]]
        props = {k: v for k, v in schema.items()
                 if k not in ("type", "required", "description", "title", "name")}
        if not props:
            props = {x: {"type": "any"} for x in required_names}
    else:
        # plain mapping field -> descriptor/type, e.g. {"figures": {"type":"array"}}
        skip = {"type", "description", "title", "name", "required", "items", "additionalProperties"}
        cand = {k: v for k, v in schema.items() if k not in skip}
        if cand and out["type"] in ("any", "object", "dict", "mapping"):
            out["type"] = "object"
            props = cand
            required_names = list(cand)
    if props is not None:
        if out["type"] == "any":
            out["type"] = "object"
        for name in required_names or []:
            child = props.get(name, {"type": "any"})
            out["required"][name] = norm(child)
        # nested property descriptors not required are still validated if present
        out["optional"] = {k: norm(v) for k, v in props.items() if k not in out["required"]}
    if "items" in schema:
        out["items"] = norm(schema["items"])
    if "additionalProperties" in schema and isinstance(schema["additionalProperties"], dict):
        out["additional"] = norm(schema["additionalProperties"])
    if "enum" in schema:
        out["enum"] = schema["enum"]
    if "required_files" in schema:
        rf = schema["required_files"]
        files = []
        if isinstance(rf, str):
            files = [rf]
        elif isinstance(rf, list):
            for x in rf:
                if isinstance(x, str):
                    files.append(x)
                elif isinstance(x, dict):
                    v = x.get("path") or x.get("name") or x.get("file")
                    if v:
                        files.append(str(v))
        elif isinstance(rf, dict):
            files = [str(k) for k in rf]
        if files:
            out["required_files"] = files
    return out

def _validate(value, sch, path, errors, warnings, present, required=False):
    t = sch.get("type", "any")
    if value is not None and not _type_ok(value, t):
        errors.append(f"{path}: type {_type_of(value)} does not match {t}")
        return
    if value is None:
        (errors if required else warnings).append(
            f"{path}: {'null placeholder in required field' if required else 'null placeholder'}")
        return
    if isinstance(value, str) and value.strip() == "":
        (errors if required else warnings).append(
            f"{path}: {'empty string in required field' if required else 'empty string placeholder'}")
        return
    if "enum" in sch and value not in sch["enum"]:
        errors.append(f"{path}: value not in enum {sch['enum']!r}")
    leaf = re.sub(r"\[\d+\]$", "", path.rsplit(".", 1)[-1]).lower()
    empty_ok = leaf in EMPTY_OK_KEYS
    if isinstance(value, list) and len(value) == 0:
        if empty_ok:
            warnings.append(f"{path}: empty list accepted for '{leaf}' (no unresolved items)")
        else:
            (errors if required else warnings).append(
                f"{path}: {'empty list in required field' if required else 'empty list'}")
    if isinstance(value, dict) and len(value) == 0:
        if empty_ok:
            warnings.append(f"{path}: empty object accepted for '{leaf}' (no unresolved items)")
        else:
            (errors if required else warnings).append(
                f"{path}: {'empty object in required field' if required else 'empty object'}")
    if isinstance(value, dict):
        for name, child in sch.get("required", {}).items():
            p = f"{path}.{name}"
            if name not in value:
                errors.append(f"{p}: missing required field")
            else:
                present.add(p)
                _validate(value[name], child, p, errors, warnings, present, required=True)
        for name, child in (sch.get("optional") or {}).items():
            p = f"{path}.{name}"
            if name in value:
                present.add(p)
                _validate(value[name], child, p, errors, warnings, present, required=False)
        extra = sch.get("additional")
        if extra:
            known = set(sch.get("required", {})) | set(sch.get("optional") or {})
            for k, v in value.items():
                if k not in known:
                    _validate(v, extra, f"{path}.{k}", errors, warnings, present, required=False)
    if isinstance(value, list) and sch.get("items"):
        for i, v in enumerate(value):
            _validate(v, sch["items"], f"{path}[{i}]", errors, warnings, present, required=required)

def _scan_paths(value, out_dir, path, errors, warnings, input_dir=None):
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("case_id", "status"):
                continue
            _scan_paths(v, out_dir, f"{path}.{k}", errors, warnings, input_dir)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _scan_paths(v, out_dir, f"{path}[{i}]", errors, warnings, input_dir)
    elif isinstance(value, str):
        s = value.strip()
        if not s or len(s) > 400 or "\n" in s or s.startswith(("http://", "https://", "data:", "#")):
            return
        rel = None
        if s.startswith("/app/output/"):
            rel = s[len("/app/output/"):].lstrip("/")
        elif not any(ch.isspace() for ch in s) and PATH_RE.fullmatch(s):
            rel = s
        if rel:
            p = out_dir / rel
            if not p.exists():
                # allow an existing absolute path when caller points at a real output root
                if Path(s).is_absolute() and Path(s).exists():
                    return
                # a relative name that exists beside case.json is an input reference, not a missing deliverable
                if input_dir is not None and ((input_dir / rel).exists() or (input_dir / Path(rel).name).exists()):
                    warnings.append(f"{path}: input reference (not copied to output): {s}")
                    return
                errors.append(f"{path}: referenced file does not exist: {s}")

def _scaffold(sch, name=None):
    t = str(sch.get("type", "any")).lower()
    if t in ("array", "list"):
        return []
    if t in ("object", "dict", "mapping"):
        return {k: _scaffold(v, k) for k, v in sch.get("required", {}).items()}
    if t in ("integer", "int", "number", "float", "numeric"):
        return 0
    if t in ("boolean", "bool"):
        return False
    if t in ("string", "str", "any"):
        return ""
    return None

def check(case_p, result_p, out_dir=None, report_p=None):
    case = load(case_p)
    try:
        result = load(result_p)
    except FileNotFoundError:
        result = {}
    errors, warnings, present = [], [], set()
    case_id = case.get("case_id")
    if case_id is None:
        case_id = case.get("caseId")
    if case_id is not None:
        if not isinstance(result, dict) or "case_id" not in result:
            errors.append("$.case_id: missing required field")
        elif str(result.get("case_id")) != str(case_id):
            errors.append(f"$.case_id: {result.get('case_id')!r} != case {case_id!r}")
        present.add("$.case_id")
    contract = None
    for k in ("output_contract", "outputContract"):
        if k in case:
            contract = case[k]; break
    schema = norm(contract) if contract is not None else None
    if schema is None:
        warnings.append("no output_contract found in case.json; only case_id/paths checked")
    else:
        _validate(result, schema, "$", errors, warnings, present)
    od = Path(out_dir) if out_dir else Path("/app/output")
    if not od.exists() and not out_dir:
        warnings.append(f"output dir {od} does not exist; path existence checks skipped or may fail")
    _scan_paths(result, od, "$", errors, warnings, input_dir=Path(case_p).resolve().parent)
    if schema is not None:
        for rf in schema.get("required_files", []):
            rel = str(rf).strip()
            if rel.startswith("/app/output/"):
                rel = rel[len("/app/output/"):].lstrip("/")
            elif Path(rel).is_absolute():
                rel = Path(rel).name
            for cand in (od / rel, od / Path(rel).name):
                if cand.is_file():
                    present.add("$required_files:" + str(rf))
                    break
            else:
                errors.append(f"$required_files: file does not exist: {rf}")
    # result may explicitly name an alternate output root
    rep = dict(case_id=case_id, result_file=str(result_p), output_dir=str(od),
               contract_found=contract is not None,
               checked_fields=sorted(present), errors=errors,
               warnings=warnings, passed=not errors)
    if report_p:
        Path(report_p).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf8")
    if errors:
        print("CONTRACT FAIL", len(errors), "errors;", len(warnings), "warnings")
        for e in errors[:15]:
            print(" -", e)
        raise SystemExit(1)
    print("CONTRACT OK", len(present), "contract fields;", len(warnings), "warnings")
    for w in warnings[:8]:
        print(" warning:", w)

def scaffold(case_p, out_p):
    case = load(case_p)
    contract = case.get("output_contract", case.get("outputContract"))
    need(contract is not None, "case.json has no output_contract")
    sch = norm(contract)
    result = {"case_id": case.get("case_id")}
    for name, child in sch.get("required", {}).items():
        result[name] = _scaffold(child, name)
    if case.get("case_id") is not None:
        result["case_id"] = case["case_id"]
    Path(out_p).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print("SCAFFOLD WRITTEN (incomplete placeholders):", out_p)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("case", type=Path)
    ap.add_argument("result", nargs="?", type=Path)
    ap.add_argument("--output-dir", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--scaffold", type=Path)
    a = ap.parse_args()
    if a.scaffold:
        scaffold(a.case, a.scaffold)
    else:
        need(a.result is not None, "need result.json (or --scaffold out.json)")
        check(a.case, a.result, a.output_dir, a.report)
