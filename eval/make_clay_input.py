"""Build the Clay input file for the Charlotte development set: the hand-verified AUDIT shops.

Writes ONLY business_name, website, address and phone. The truth file is read to pick which shops to
include; no owner name, no truth value and no pipeline answer is written or printed. Prints counts only.
Standard library plus eval/score_clay.py (which imports eval/scoring.py and src/intake.py).

From the repo root:
    python eval/make_clay_input.py "<the MBG - Charlotte Barbershops csv>"
Output: Desktop\\charlotte_audit_clay_input.csv (outside the repo).
"""
import csv
import json
import os
import sys

from score_clay import GT, excluded_rows, key   # noqa: E402  (score_clay puts eval/ and src/ on sys.path)

FIELDS = ["business_name", "website", "address", "phone"]


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python eval/make_clay_input.py "<path to the MBG Charlotte csv>"')
    with open(sys.argv[1], newline="", encoding="utf-8-sig") as f:
        src = list(csv.DictReader(f))
    missing = [c for c in FIELDS if c not in (src[0] if src else {})]
    if missing:
        raise SystemExit(f"The source file is missing columns: {missing}")
    with open(GT, encoding="utf-8") as f:
        gt = json.load(f)

    excluded = excluded_rows(gt)
    wanted = {}
    for g in gt:
        if g["subset"] == "audit" and g["id"] not in excluded and g["kind"] != "ambiguous":
            wanted[g.get("key") or key(g["business_name"])] = g
    by_key = {}
    for r in src:
        by_key.setdefault(key(r["business_name"]), r)

    out_rows = [{c: (by_key[k][c] or "").strip() for c in FIELDS} for k in wanted if k in by_key]
    out_rows.sort(key=lambda r: key(r["business_name"]))
    unmatched = len(wanted) - len(out_rows)

    out = os.path.join(os.path.expanduser("~"), "Desktop", "charlotte_audit_clay_input.csv")
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(out_rows)

    print(f"Audit truth shops after the intake rule: {len(wanted)}")
    print(f"Found in the source file and written: {len(out_rows)} | not found in the source file: {unmatched}")
    print(f"Blank website: {sum(1 for r in out_rows if not r['website'])} | blank phone: {sum(1 for r in out_rows if not r['phone'])}")
    print(f"Clay's table cap is 50 rows: {'fits' if len(out_rows) <= 50 else 'TOO MANY, do not import yet'}")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
