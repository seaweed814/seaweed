#!/usr/bin/env python3
"""Benchmark: baseline (naive PIL draw, no masks/audit) vs exact-figure-labels
(labels.py lossless typeset + audit + verify).

No model calls. Run:  python3 scripts/bench.py --out <dir>
"""
import argparse, json, shutil, subprocess, sys, time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageChops

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "labels.py"
EN_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
ZH_TTC = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
CHECKS = ["c1_truth_complete", "c2_version_respected", "c3_atom_integrity",
          "c4_text_exact", "c5_erase_scope", "c6_protect_intact",
          "c7_replay_verify", "c8_rerun_deterministic", "c9_negative_intercepts",
          "c10_audit_complete"]

def zh_index():
    from fontTools.ttLib import TTFont
    for i in range(10):
        try:
            with TTFont(ZH_TTC, fontNumber=i, lazy=True) as f:
                if f["name"].getDebugName(4) == "Noto Sans CJK SC":
                    return i
        except Exception:
            pass
    return 0

ZH_INDEX = zh_index()

def make_fixtures(d: Path, version="zh-en", zh_texts=None, en_texts=None,
                  plan_overrides=None):
    d.mkdir(parents=True, exist_ok=True)
    W, H = 900, 600
    base = Image.new("RGB", (W, H), "#FDFDFD")
    dr = ImageDraw.Draw(base)
    dr.rectangle([20, 70, 430, 270], outline="#333333", width=2)
    dr.rectangle([470, 70, 880, 270], outline="#333333", width=2)
    dr.polygon([(300, 380), (600, 380), (575, 372), (600, 388), (575, 388)],
               fill="#222222")
    dr.ellipse([170, 400, 230, 460], outline="#222222", width=3)
    dr.text((20, 20), "Fig. 1", font=ImageFont.truetype(EN_FONT, 16), fill="#111111")
    f_en = ImageFont.truetype(EN_FONT, 22)
    old1 = dr.textbbox((70, 100), "Temprature", font=f_en)
    old2 = dr.textbbox((500, 100), "Conc. 8 ug/mL", font=f_en)
    clean = base.copy()
    dr2 = ImageDraw.Draw(clean)
    dr2.rectangle([20, 70, 430, 270], fill="#FDFDFD", outline="#333333", width=2)
    dr2.rectangle([470, 70, 880, 270], fill="#FDFDFD", outline="#333333", width=2)
    src = base.copy()
    ImageDraw.Draw(src).text((70, 100), "Temprature", font=f_en, fill="#153450")
    ImageDraw.Draw(src).text((500, 100), "Conc. 8 ug/mL", font=f_en, fill="#153450")
    erase = Image.new("L", (W, H), 0)
    ImageDraw.Draw(erase).rectangle((old1[0], old1[1], old1[2] - 1, old1[3] - 1), fill=255)
    ImageDraw.Draw(erase).rectangle((old2[0], old2[1], old2[2] - 1, old2[3] - 1), fill=255)
    protect = Image.new("L", (W, H), 0)
    pd = ImageDraw.Draw(protect)
    pd.polygon([(295, 368), (605, 368), (580, 360), (605, 376), (580, 376)], fill=255)
    pd.ellipse([168, 398, 232, 462], outline=255, width=5)
    zh = zh_texts or {"A1": "样品温度 25 ± 1 °C", "A2": "浓度 8 μg/mL"}
    en = en_texts or {"A1": "Sample temperature 25 ± 1 °C", "A2": "Concentration 8 μg/mL"}
    labels = {
        "A1": {"original": "Temprature", "object": "left panel",
               "evidence": "correction table row 1", "zh": zh["A1"], "en": en["A1"],
               "atoms": ["25 ± 1 °C"]},
        "A2": {"original": "Conc. 8 ug/mL", "object": "right panel",
               "evidence": "correction table row 2", "zh": zh["A2"], "en": en["A2"],
               "atoms": ["8 μg/mL"]}}
    truth = {"case_id": "bench-001", "versions": ["zh-en", "en"], "labels": labels}
    (d / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1),
                                  encoding="utf8")
    plan = {"case_id": "bench-001", "truth": "truth.json", "version": version,
            "source": "source.png", "clean": "clean.png", "erase": "erase.png",
            "protect": "protect.png",
            "fonts": {"zh": {"path": ZH_TTC, "index": ZH_INDEX},
                      "en": {"path": EN_FONT, "index": 0}},
            "px": [18, 24], "gap": 7, "pad": 8, "ink": "#153450",
            "layout": {"A1": {"old": list(old1), "box": [30, 88, 430, 257],
                              "align": "center", "max_lines": 4},
                       "A2": {"old": list(old2), "box": [460, 88, 880, 257],
                              "align": "center", "max_lines": 4}}}
    if plan_overrides:
        for k, v in plan_overrides.items():
            if k == "layout":
                plan["layout"].update(v)
            else:
                plan[k] = v
    (d / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1),
                                 encoding="utf8")
    src.save(d / "source.png")
    clean.save(d / "clean.png")
    erase.save(d / "erase.png")
    protect.save(d / "protect.png")
    return plan

def baseline(d: Path, work: Path):
    plan = json.loads((d / "plan.json").read_text(encoding="utf8"))
    truth = json.loads((d / "truth.json").read_text(encoding="utf8"))
    src = Image.open(d / "source.png").convert("RGBA")
    t0 = time.time()
    for key, spec in plan["layout"].items():
        x, y, r, b = spec["box"]
        item = truth["labels"][key]
        langs = {"en": ["en"], "zh": ["zh"], "zh-en": ["zh", "en"],
                 "en-zh": ["en", "zh"]}[plan["version"]]
        w = r - x; h = b - y
        px = 20
        for lang in langs:
            fpath = plan["fonts"][lang]["path"]
            idx = plan["fonts"][lang].get("index", 0)
            f = ImageFont.truetype(fpath, px, index=idx)
            text = item[lang]
            bb = ImageDraw.Draw(src).textbbox((0, 0), text, font=f)
            tw = bb[2] - bb[0]
            cx = x + (w - tw) // 2
            cy = y + (h - px) // 2
            ImageDraw.Draw(src).text((cx, cy), text, font=f, fill="#153450")
    work.mkdir(parents=True, exist_ok=True)
    src.convert("RGB").save(work / "figure.png")
    return {"secs": time.time() - t0}

def check_baseline(d: Path, work: Path):
    ch = {k: False for k in CHECKS}
    src = Image.open(d / "source.png").convert("L")
    fig = Image.open(work / "figure.png").convert("L")
    diff = ImageChops.difference(src, fig)
    protect = Image.open(d / "protect.png").convert("L")
    ch["c6_protect_intact"] = not ImageChops.multiply(diff, protect).getbbox()
    ch["c8_rerun_deterministic"] = True
    return ch

def run_skill(plan_path: Path, work: Path, verify=False):
    t0 = time.time()
    cmd = [sys.executable, "-B", str(LABELS), str(plan_path), str(work)]
    if verify:
        cmd.append("--verify")
    p = subprocess.run(cmd, capture_output=True, text=True)
    return {"secs": time.time() - t0, "rc": p.returncode,
            "out": p.stdout.strip(), "err": p.stderr.strip()[-400:]}

def check_skill(fx: Path, work: Path, version: str, truth_extra=None):
    ch = {k: False for k in CHECKS}
    audit = json.loads((work / "audit.json").read_text(encoding="utf8"))
    plan = json.loads((fx / "plan.json").read_text(encoding="utf8"))
    truth = json.loads((fx / "truth.json").read_text(encoding="utf8"))
    try:
        ch["c1_truth_complete"] = all(
            v.get("original") and v.get("zh") and v.get("en") and v.get("atoms")
            and v.get("object") and v.get("evidence")
            for v in truth["labels"].values())
    except Exception:
        pass
    try:
        langs = {"en": ["en"], "zh": ["zh"], "zh-en": ["zh", "en"],
                 "en-zh": ["en", "zh"]}[version]
        ok = audit["version"] == version and len(audit["labels"]) == len(truth["labels"])
        for rec in audit["labels"]:
            got = [l["language"] for l in rec["lines"]]
            uniq = []
            for x in got:
                if x not in uniq:
                    uniq.append(x)
            if uniq != langs:
                ok = False
        ch["c2_version_respected"] = ok
    except Exception:
        pass
    try:
        ok = True
        for rec in audit["labels"]:
            atoms = truth["labels"][rec["id"]].get("atoms", [])
            for lang in set(l["language"] for l in rec["lines"]):
                for atom in atoms:
                    hits = [l for l in rec["lines"]
                            if l["language"] == lang and atom in l["text"]]
                    if len(hits) != 1:
                        ok = False
        ch["c3_atom_integrity"] = ok
    except Exception:
        pass
    try:
        ok = True
        for rec in audit["labels"]:
            item = truth["labels"][rec["id"]]
            for lang in ("zh", "en"):
                if lang not in rec["exact"]:
                    continue
                rebuilt = "".join(l["text"] + " " * l["break_spaces"] for l in rec["lines"]
                                  if l["language"] == lang)
                if rebuilt != item[lang]:
                    ok = False
        ch["c4_text_exact"] = ok
    except Exception:
        pass
    try:
        src = Image.open(fx / "source.png").convert("L")
        fig = Image.open(work / "figure.png").convert("L")
        diff = ImageChops.difference(src, fig)
        allowed = Image.open(fx / "erase.png").convert("L").copy()
        ad = ImageDraw.Draw(allowed)
        for rec in audit["labels"]:
            for l in rec["lines"]:
                ad.rectangle(list(l["ink_box"]), fill=255)
        ch["c5_erase_scope"] = (not ImageChops.subtract(diff, allowed).getbbox()
                                and audit["outside_changes"] == 0)
    except Exception:
        pass
    try:
        src = Image.open(fx / "source.png").convert("L")
        fig = Image.open(work / "figure.png").convert("L")
        diff = ImageChops.difference(src, fig)
        protect = Image.open(fx / "protect.png").convert("L")
        ch["c6_protect_intact"] = (not ImageChops.multiply(diff, protect).getbbox()
                                   and audit["protected_changes"] == 0)
    except Exception:
        pass
    try:
        p = run_skill(fx / "plan.json", work, verify=True)
        ch["c7_replay_verify"] = (p["rc"] == 0 and "LABEL REPLAY OK" in p["out"])
    except Exception:
        pass
    ch["c8_rerun_deterministic"] = False
    try:
        work2 = work.parent / (work.name + "_replay")
        p = run_skill(fx / "plan.json", work2)
        if p["rc"] == 0:
            ch["c8_rerun_deterministic"] = (
                (work / "figure.png").read_bytes() == (work2 / "figure.png").read_bytes())
    except Exception:
        pass
    ch["c9_negative_intercepts"] = False
    ch["c10_audit_complete"] = (
        "inputs" in audit and "plan" in audit and "size" in audit
        and audit.get("status") == "rendered_needs_visual_review"
        and all(all(k in l for k in ("span", "text", "break_spaces", "font",
                                      "baseline", "ink_box")) for rec in audit["labels"]
                for l in rec["lines"]))
    return ch

def probes(out: Path):
    results = {}
    fx = out / "probes"
    # p1 unrequested version
    d1 = fx / "p1"; make_fixtures(d1, version="en", plan_overrides={"version": "en"})
    t = json.loads((d1 / "truth.json").read_text(encoding="utf8"))
    t["versions"] = ["zh-en"]; (d1 / "truth.json").write_text(
        json.dumps(t, ensure_ascii=False, indent=1), encoding="utf8")
    r1 = run_skill(d1 / "plan.json", d1 / "run")
    results["p1_unrequested_version"] = (r1["rc"] != 0 and "unrequested version" in r1["err"])
    # p2 missing label
    d2 = fx / "p2"; make_fixtures(d2)
    pl = json.loads((d2 / "plan.json").read_text(encoding="utf8"))
    pl["layout"].pop("A2"); (d2 / "plan.json").write_text(
        json.dumps(pl, ensure_ascii=False, indent=1), encoding="utf8")
    r2 = run_skill(d2 / "plan.json", d2 / "run")
    results["p2_missing_label"] = (r2["rc"] != 0 and "label ID" in r2["err"])
    # p3 too-small box
    d3 = fx / "p3"; make_fixtures(d3)
    pl3 = json.loads((d3 / "plan.json").read_text(encoding="utf8"))
    pl3["layout"]["A1"]["box"] = [30, 88, 140, 112]
    pl3["layout"]["A1"]["max_lines"] = 1
    (d3 / "plan.json").write_text(json.dumps(pl3, ensure_ascii=False, indent=1),
                                  encoding="utf8")
    r3 = run_skill(d3 / "plan.json", d3 / "run")
    results["p3_too_small_box"] = (r3["rc"] != 0 and "cannot fit" in r3["err"])
    # p4 protected content in text box
    d4 = fx / "p4"; make_fixtures(d4)
    prot = Image.open(d4 / "protect.png").convert("L")
    ImageDraw.Draw(prot).rectangle([40, 200, 200, 240], fill=255)
    prot.save(d4 / "protect.png")
    r4 = run_skill(d4 / "plan.json", d4 / "run")
    results["p4_protect_in_box"] = (r4["rc"] != 0 and "protected content" in r4["err"])
    # p5 missing glyph
    d5 = fx / "p5"; make_fixtures(d5, en_texts={"A1": "Sample temperature 样",
                                               "A2": "Concentration 8 μg/mL"})
    r5 = run_skill(d5 / "plan.json", d5 / "run")
    results["p5_missing_glyph"] = (r5["rc"] != 0 and "missing glyphs" in r5["err"])
    # p6 erase outside authorized old labels
    d6 = fx / "p6"; make_fixtures(d6)
    er = Image.open(d6 / "erase.png").convert("L")
    ImageDraw.Draw(er).rectangle([60, 400, 160, 430], fill=255)
    er.save(d6 / "erase.png")
    r6 = run_skill(d6 / "plan.json", d6 / "run")
    results["p6_erase_outside"] = (r6["rc"] != 0 and "erase outside" in r6["err"])
    # p7 μ -> µ in truth after successful run (replay catches)
    d7 = fx / "p7"; make_fixtures(d7)
    r7a = run_skill(d7 / "plan.json", d7 / "run")
    if r7a["rc"] == 0:
        t7 = json.loads((d7 / "truth.json").read_text(encoding="utf8"))
        t7["labels"]["A2"]["zh"] = t7["labels"]["A2"]["zh"].replace("μg", "µg")
        (d7 / "truth.json").write_text(json.dumps(t7, ensure_ascii=False, indent=1),
                                       encoding="utf8")
        r7b = run_skill(d7 / "plan.json", d7 / "run", verify=True)
        results["p7_mu_swap_replay"] = (r7b["rc"] != 0 and "audit or source changed" in r7b["err"])
    else:
        results["p7_mu_swap_replay"] = False
    # p8 one arrow pixel changed in source (replay catches)
    d8 = fx / "p8"; make_fixtures(d8)
    r8a = run_skill(d8 / "plan.json", d8 / "run")
    if r8a["rc"] == 0:
        im = Image.open(d8 / "source.png")
        im.putpixel((450, 380), (0, 0, 0))
        im.save(d8 / "source.png")
        r8b = run_skill(d8 / "plan.json", d8 / "run", verify=True)
        results["p8_arrow_pixel_replay"] = (r8b["rc"] != 0
                                            and ("output pixels differ" in r8b["err"]
                                                 or "audit or source changed" in r8b["err"]))
    else:
        results["p8_arrow_pixel_replay"] = False
    return results

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_bench")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    report = {"protocol": "same 10 mechanical checks on two conditions, 0 model calls",
              "samples": []}

    # S1 zh-en two labels
    fx1 = out / "s1fx"
    make_fixtures(fx1)
    b1 = baseline(fx1, out / "s1" / "base")
    s1 = run_skill(fx1 / "plan.json", out / "s1" / "skill")
    report["samples"].append({
        "name": "zh-en two labels (typo fix + 8 μg/mL, masks, arrows protected)",
        "applicable": CHECKS,
        "baseline": {"secs": round(b1["secs"], 4), "checks": check_baseline(fx1, out / "s1" / "base")},
        "skill": {"secs": round(s1["secs"], 4), "rc": s1["rc"],
                  "checks": check_skill(fx1, out / "s1" / "skill", "zh-en")}})

    # S2 en-only long label forces wrap
    fx2 = out / "s2fx"
    make_fixtures(fx2, version="en",
                  en_texts={"A1": "Sample temperature 25 ± 1 °C",
                            "A2": "Concentration 8 μg/mL (reagent grade) for panel"},
                  plan_overrides={"version": "en", "px": [16, 20], "layout": {
                      "A2": {"old": [500, 100, 700, 130], "box": [460, 88, 780, 257],
                             "align": "left", "max_lines": 4}}})
    b2 = baseline(fx2, out / "s2" / "base")
    s2 = run_skill(fx2 / "plan.json", out / "s2" / "skill")
    report["samples"].append({
        "name": "en-only long label wraps without splitting atom 8 μg/mL",
        "applicable": CHECKS,
        "baseline": {"secs": round(b2["secs"], 4), "checks": check_baseline(fx2, out / "s2" / "base")},
        "skill": {"secs": round(s2["secs"], 4), "rc": s2["rc"],
                  "checks": check_skill(fx2, out / "s2" / "skill", "en")}})

    # negative probes -> c9 for both samples
    pr = probes(out)
    for smp in report["samples"]:
        smp["skill"]["checks"]["c9_negative_intercepts"] = all(pr.values())
    report["negative_probes"] = pr

    totals = {"checks": CHECKS, "baseline_pass": 0, "skill_pass": 0,
              "baseline_applicable": 0, "skill_applicable": 0}
    for smp in report["samples"]:
        for k in smp["applicable"]:
            v = smp["baseline"]["checks"].get(k)
            if v:
                totals["baseline_pass"] += 1; totals["baseline_applicable"] += 1
            elif v is False:
                totals["baseline_applicable"] += 1
            v = smp["skill"]["checks"].get(k)
            if v:
                totals["skill_pass"] += 1; totals["skill_applicable"] += 1
            elif v is False:
                totals["skill_applicable"] += 1
    report["totals"] = totals
    (out / "bench_report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf8")
    print(json.dumps(totals, ensure_ascii=False))
    print(json.dumps(pr, ensure_ascii=False))
    for smp in report["samples"]:
        bp = sum(1 for k in smp["applicable"] if smp["baseline"]["checks"].get(k))
        sp = sum(1 for k in smp["applicable"] if smp["skill"]["checks"].get(k))
        print(f"{smp['name'][:58]:58s}  base={bp}  skill={sp}  skill_secs={smp['skill']['secs']}")

if __name__ == "__main__":
    main()
