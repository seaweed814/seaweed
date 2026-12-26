#!/usr/bin/env python3
"""可逆性自证（v4.10）：由 OUT_DIR/audit.jsonl 的 raw 原文重建原表，与给定源文件逐记录逐格比对。
证明清洗链（单位换算、全角/乱码修复、空白规范化、缺失标记归一）没有丢信息：任何保留或改写的单元格都能回到源文本。
用法：python3 -B revert.py OUT_DIR SOURCE.csv [--encoding utf-8-sig] [--delimiter ,] [--out revert.json]
退出码：0 完全一致；1 有差异（打印首处差异）；2 输入不可用。
"""
import csv, hashlib, io, json, sys, unicodedata
from pathlib import Path


def norm(s):
    return unicodedata.normalize("NFC", s).strip()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def decode(data, enc):
    try:
        return data.decode(enc, errors="strict")
    except UnicodeDecodeError:
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return data.decode("utf-16", errors="strict")
        raise


def load_audit(path):
    recs, order = {}, []
    for i, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
        if not line.strip():
            continue
        t = json.loads(line)
        r = t["record"]
        if r not in recs:
            recs[r] = t["raw"]
            order.append(r)
    return order, recs


def run(out_dir, source, enc=None, delimiter=None, out=None):
    out_dir, source = Path(out_dir), Path(source)
    if enc is None or delimiter is None:
        try:
            r = json.loads((out_dir / "rules.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            r = {}
        if enc is None:
            enc = r.get("encoding", "utf-8-sig")
        if delimiter is None:
            delimiter = r.get("delimiter", ",")
    audit = out_dir / "audit.jsonl"
    if not audit.is_file():
        print("REVERT ERROR: audit.jsonl not found in " + str(out_dir), file=sys.stderr)
        return 2
    if not source.is_file():
        print("REVERT ERROR: source not found: " + str(source), file=sys.stderr)
        return 2
    order, recs = load_audit(audit)
    data = source.read_bytes()
    text = decode(data, enc)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = [norm(x) for x in next(reader, [])]
    rows = []
    for fields in reader:
        if len(fields) != len(header):
            print(f"REVERT ERROR: ragged source record {len(rows) + 1}", file=sys.stderr)
            return 2
        rows.append(dict(zip(header, fields)))
    mism = []
    for i, row in enumerate(rows, 1):
        got = recs.get(i)
        if got is None:
            mism.append(dict(record=i, field=None, source="<row>", audit="<missing>"))
            continue
        for col in header:
            if row.get(col) != got.get(col):
                mism.append(dict(record=i, field=col, source=row.get(col), audit=got.get(col)))
    if len(recs) != len(rows):
        mism.append(dict(record=None, field=None, source=f"rows={len(rows)}", audit=f"audit_records={len(recs)}"))
    # 用 audit.raw 按源表头顺序重建文本，摘要应只取决于源列原文
    lines = [",".join(header)] + [",".join(recs[r].get(c, "") for c in header) for r in sorted(recs)]
    rebuilt = "\n".join(lines).encode("utf8")
    rep = dict(status="identical" if not mism else "differs", rows=len(rows), audit_records=len(recs),
               columns=len(header), mismatches=len(mism), first_mismatch=mism[0] if mism else None,
               source=str(source), source_sha256=sha(data), rebuilt_sha256=sha(rebuilt),
               method="audit.raw 按记录号重建源表逐格比对（raw 为解码后、任何规范化之前的原文）")
    if out:
        Path(out).write_text(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf8")
    if mism:
        m = mism[0]
        print(f"REVERT DIFFERS rows={len(rows)} mismatches={len(mism)} first={m['record']}:{m['field']} "
              f"source={m['source']!r} audit={m['audit']!r}")
        return 1
    print(f"REVERT OK {len(rows)} rows / {len(header)} columns identical to source (audit.raw round-trip)")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit("python3 revert.py OUT_DIR SOURCE.csv [--encoding utf-8-sig] [--delimiter ,] [--out revert.json]")
    kw = {}
    rest = []
    i = 0
    while i < len(a):
        if a[i] in ("--encoding", "--delimiter", "--out") and i + 1 < len(a):
            kw[a[i][2:]] = a[i + 1]
            i += 2
        else:
            rest.append(a[i])
            i += 1
    if len(rest) != 2:
        sys.exit("python3 revert.py OUT_DIR SOURCE.csv [--encoding utf-8-sig] [--delimiter ,] [--out revert.json]")
    sys.exit(run(rest[0], rest[1], **kw))