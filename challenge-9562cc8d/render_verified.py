#!/usr/bin/env python3
"""Render one figure and immediately run its independent verifier.

Usage:
  python3 render_verified.py <kind> <data> <config.json> <out_dir>
          [--table T | --sql "SELECT ..."] [--columns c1,c2,...]

kind is panels | heatmap | scatter | bars | draw (or inferred from config.kind).
The renderer and its verifier run as separate processes; a failing verifier
exits non-zero and leaves render/verify logs in the output directory.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAIRS = {
    "panels": ("panels.py", "verify_panels.py"),
    "heatmap": ("heatmap.py", "verify_heatmap.py"),
    "scatter": ("scatter.py", "verify_scatter.py"),
    "bars": ("bars.py", "verify_bars.py"),
    "draw": ("draw.py", "verify.py"),
    "legacy": ("draw.py", "verify.py"),
    "compare": ("draw.py", "verify.py"),
}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def attach_logs(out, log_text, payload):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "verification.log").write_text(log_text, encoding="utf8")
    (out / "verification.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    run_p = out / "run.json"
    if run_p.exists():
        try:
            run = json.loads(run_p.read_text(encoding="utf8"))
            files = run.setdefault("files", {})
            for name in ("verification.log", "verification.json"):
                f = out / name
                if f.exists():
                    files[name] = sha(f)
            run_p.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf8")
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", nargs="?")
    ap.add_argument("data")
    ap.add_argument("config")
    ap.add_argument("out")
    ap.add_argument("--table", default=None)
    ap.add_argument("--sql", default=None)
    ap.add_argument("--columns", default=None,
                    help="comma-separated names for a headerless file")
    args = ap.parse_args()
    cfg_path = Path(args.config).resolve()
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        print(f"ERROR: cannot read config {cfg_path}: {exc}", file=sys.stderr)
        return 2
    kind = (args.kind or cfg.get("kind") or "panels").lower()
    if kind not in PAIRS:
        print(f"ERROR: unknown kind {kind!r}; choose from {sorted(PAIRS)}", file=sys.stderr)
        return 2
    renderer, verifier = PAIRS[kind]
    eff_cfg = cfg
    tmp_cfg = None
    if args.table or args.sql or args.columns:
        eff_cfg = dict(cfg)
        if args.table:
            eff_cfg["table"] = args.table
            eff_cfg.pop("sql", None)
        if args.sql:
            eff_cfg["sql"] = args.sql
            eff_cfg.pop("table", None)
        if args.columns:
            eff_cfg["columns"] = [x.strip() for x in args.columns.split(",") if x.strip()]
        tmp_cfg = cfg_path.with_name("_effective_" + cfg_path.name)
        tmp_cfg.write_text(json.dumps(eff_cfg, ensure_ascii=False, indent=2), encoding="utf8")
        cfg_used = tmp_cfg
    else:
        cfg_used = cfg_path
    data = str(Path(args.data).resolve())
    out = Path(args.out).resolve()
    cmds = []
    logs = []
    rc_render = 0
    rc_verify = 0
    for label, script, rc_slot in (("render", renderer, "render"), ("verify", verifier, "verify")):
        if label == "render":
            cmd = [sys.executable, "-B", str(HERE / script), data, str(cfg_used), str(out)]
        else:
            cmd = [sys.executable, "-B", str(HERE / script), data, str(out)]
        cmds.append(cmd)
        proc = subprocess.run(cmd, cwd=str(Path.cwd()), capture_output=True, text=True)
        text = f"$ {' '.join(cmd)}\n[exit {proc.returncode}]\n{proc.stdout}{proc.stderr}\n"
        logs.append(text)
        print(text, end="")
        if proc.returncode != 0:
            if label == "render":
                rc_render = proc.returncode or 1
            else:
                rc_verify = proc.returncode or 1
            break
    if tmp_cfg and tmp_cfg.exists():
        try:
            tmp_cfg.unlink()
        except OSError:
            pass
    payload = dict(kind=kind, renderer=renderer, verifier=verifier,
                   data=Path(data).name, data_sha256=sha(data) if Path(data).exists() else None,
                   config=cfg_path.name, config_sha256=sha(cfg_path),
                   status=("passed" if rc_render == 0 and rc_verify == 0 else "failed"),
                   render_returncode=rc_render, verify_returncode=rc_verify,
                   commands=[" ".join(c) for c in cmds])
    attach_logs(out, "\n".join(logs), payload)
    if rc_render:
        print("ERROR: render failed; see verification.log", file=sys.stderr)
        return rc_render
    if rc_verify:
        print("ERROR: independent verification failed; fix config/data, do not bypass",
              file=sys.stderr)
        return rc_verify
    print("OK: rendered and independently verified ->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
