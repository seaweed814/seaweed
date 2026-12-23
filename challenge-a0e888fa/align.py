"""Cross-table primary-key alignment (stdlib only).

python3 align.py SPEC.json OUT_DIR

SPEC keys: source, left, right (paths relative to SPEC), on (list of key columns),
how ("left" | "inner", default left), trim (default true), fold (default false),
dup_right ("error" | "first", default error), encoding (default utf-8-sig), delimiter (default ",").

Writes OUT_DIR/joined.csv and OUT_DIR/align.json (cardinality, matched/unmatched keys, duplicates).
"""
import csv, hashlib, io, json, sys
from collections import Counter
from pathlib import Path

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def read_csv(p, spec):
    text = p.read_bytes().decode(spec.get("encoding", "utf-8-sig"), errors="strict")
    r = csv.reader(io.StringIO(text, newline=""), delimiter=spec.get("delimiter", ","), strict=True)
    h = next(r, [])
    rows = []
    for i, v in enumerate(r, 1):
        require(len(v) == len(h), f"{p.name}: ragged record {i}")
        rows.append(dict(zip(h, v)))
    require(h and len(set(h)) == len(h), f"{p.name}: empty or duplicate header")
    return h, rows

def nk(v, spec):
    v = v.strip() if spec.get("trim", True) else v
    return v.casefold() if spec.get("fold") else v

def run(spec_path, out):
    spec_path, out = Path(spec_path), Path(out)
    s = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    require(s.get("source", "").strip(), "source required")
    on = s.get("on")
    require(isinstance(on, list) and on and all(isinstance(x, str) and x for x in on), "on must be a list of columns")
    how = s.get("how", "left")
    require(how in ("left", "inner"), "how must be left or inner")
    base = spec_path.parent
    lh, lrows = read_csv(base / s["left"], s)
    rh, rrows = read_csv(base / s["right"], s)
    for name, h in (("left", lh), ("right", rh)):
        require(set(on) <= set(h), f"{name} missing key column(s): {sorted(set(on) - set(h))}")

    def keyof(r):
        return tuple(nk(r[k], s) for k in on)

    rindex, dups = {}, []
    for i, r in enumerate(rrows, 1):
        k = keyof(r)
        require(all(x != "" for x in k), f"right blank key at row {i}")
        if k in rindex:
            dups.append((k, rindex[k][0], i))
        else:
            rindex[k] = (i, r)
    if dups and s.get("dup_right", "error") == "error":
        k, a, b = dups[0]
        raise ValueError("duplicate right key " + json.dumps(list(k), ensure_ascii=False) + f" rows {a},{b}")
    require(not dups or s.get("dup_right") == "first", "unknown dup_right policy")

    lkeys, ldups = Counter(), 0
    for r in lrows:
        k = keyof(r)
        lkeys[k] += 1
    ldups = sum(1 for v in lkeys.values() if v > 1)

    lcols = [c for c in lh if c not in on]
    rcols = [c for c in rh if c not in on]
    l_new = {c: (c if c not in rcols else c + "_left") for c in lcols}
    r_new = {c: (c if c not in lcols else c + "_right") for c in rcols}
    header = list(on) + [l_new[c] for c in lcols] + [r_new[c] for c in rcols]

    joined, matched, unmatched_left = [], 0, []
    for r in lrows:
        k = keyof(r)
        hit = rindex.get(k)
        if hit is not None:
            matched += 1
        else:
            unmatched_left.append(list(k))
            if how == "inner":
                continue
        row = [r[c] for c in on] + [r[c] for c in lcols]
        row += [hit[1][c] for c in rcols] if hit is not None else [""] * len(rcols)
        joined.append(row)
    unmatched_right = [list(k) for k in rindex if k not in lkeys]

    luniq = len(lkeys) == len(lrows)
    runiq = len(rkeys := rindex) == len(rrows)
    card = "one_to_one" if luniq and runiq else "many_to_one" if runiq else "one_to_many" if luniq else "many_to_many"
    require(len(joined) == (len(lrows) if how == "left" else matched), "join cardinality self-check")

    out.mkdir(parents=True, exist_ok=False)
    with (out / "joined.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(joined)
    rep = dict(source=s["source"], how=how, on=on, key_norm=dict(trim=s.get("trim", True), fold=bool(s.get("fold"))),
               left=dict(file=s["left"], rows=len(lrows), unique_keys=len(lkeys), duplicate_key_rows=ldups, sha256=sha(base / s["left"])),
               right=dict(file=s["right"], rows=len(rrows), unique_keys=len(rkeys), duplicate_key_rows=len(dups), sha256=sha(base / s["right"])),
               matched_left_rows=matched, unmatched_left=unmatched_left, unmatched_right=unmatched_right,
               duplicate_right_keys=[dict(key=list(k), rows=[a, b]) for k, a, b in dups],
               cardinality=card, joined_rows=len(joined), columns=dict(left=l_new, right=r_new, renamed={**{"left:" + c: l_new[c] for c in lcols if l_new[c] != c}, **{"right:" + c: r_new[c] for c in rcols if r_new[c] != c}}))
    (out / "align.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf8")
    print("ALIGNED", len(joined), "rows;", card, "; matched", matched, "; unmatched_left", len(unmatched_left), "; unmatched_right", len(unmatched_right))

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("python3 align.py SPEC.json OUT_DIR")
    run(sys.argv[1], sys.argv[2])