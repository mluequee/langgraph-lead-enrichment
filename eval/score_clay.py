"""Score a Clay owner-column export against the Charlotte development truth.

Counts and grades only. Prints no truth names and no names from the export.
Standard library plus eval/scoring.py and src/intake.py. No network, no keys.

From the repo root, venv active:
    python eval/score_clay.py "C:/Users/marvi/Downloads/<the Clay export>.csv"

The export needs two columns: business_name and owner. The owner cell is the
two-line answer the Clay prompt asks for ("Owner: ..." then "Source: ...").
A row whose owner cell is empty did not run and is not scored.
"""
import csv
import json
import os
import re
import sqlite3
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EVAL = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(EVAL)
sys.path.insert(0, EVAL)
sys.path.insert(0, os.path.join(ROOT, "src"))
from scoring import judge, summarize, fmt, norm_tokens   # noqa: E402

INTAKE_NOTE = ""
try:
    import intake                                          # noqa: E402
except Exception as e:                                     # scored without the intake rule, and says so
    intake = None
    INTAKE_NOTE = f"WARNING: src/intake.py did not import ({str(e)[:100]}). The intake exclusion rule was NOT applied."

GT = os.path.join(EVAL, "data", "ground_truth.json")
DB = os.path.join(ROOT, "leads.db")
RANK = {"full": 0, "partial": 1, "wrong": 2, "blank": 3, "correct_blank": 3}


def key(name):
    return " ".join(t for t in norm_tokens(name) if not t.isdigit())


def parse_owner(cell):
    """Clay's two-line answer -> (list of names, evidence url). 'NOT FOUND' -> ([], '')."""
    owner_line, url = "", ""
    for line in str(cell or "").splitlines():
        s = line.strip()
        low = s.lower()
        if low.startswith("owner:"):
            owner_line = s[6:].strip()
        elif low.startswith("source:"):
            url = s[7:].strip()
    if url.upper() == "NONE":
        url = ""
    if not owner_line or owner_line.upper().startswith("NOT FOUND"):
        return [], ""
    parts = re.split(r"\s+and\s+|\s*&\s*|\s*;\s*|\s*/\s*|\s*,\s*", owner_line)
    return [p.strip() for p in parts if p.strip()], url


def grade_names(names, truth):
    """Best grade over every name the answer lists (a co-owner answer is graded on its best name)."""
    if not names:
        return judge("", "", truth)
    grades = [judge(n, "", truth) for n in names]
    if "excluded" in grades:
        return "excluded"
    return min(grades, key=lambda g: RANK.get(g, 9))


def excluded_rows(gt):
    """Truth rows the pipeline's intake rule would skip: {row id: reason}. Same rule as run_regression.py."""
    if intake is None:
        return {}
    place_ids = {}
    if os.path.exists(DB):
        conn = sqlite3.connect(DB)
        for pid, name in conn.execute("SELECT place_id, business_name FROM leads"):
            place_ids.setdefault(key(name), []).append(pid or "")
        conn.close()
    out = {}
    for r in gt:
        k = r.get("key") or key(r["business_name"])
        reason = intake.skip_reason(r["business_name"])
        for pid in place_ids.get(k, []):
            reason = reason or intake.skip_reason(r["business_name"], pid)
        if reason:
            out[r["id"]] = reason
    return out


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python eval/score_clay.py "<path to the Clay export CSV>"')
    path = sys.argv[1]
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "business_name" not in rows[0] or "owner" not in rows[0]:
        raise SystemExit("The export needs the columns business_name and owner.")
    with open(GT, encoding="utf-8") as f:
        gt = json.load(f)

    excluded = excluded_rows(gt)
    by_key = {}
    for g in gt:
        by_key.setdefault(g.get("key") or key(g["business_name"]), []).append(g)

    live = [g for g in gt if g["id"] not in excluded]
    in_table = {key(r["business_name"]) for r in rows}
    present = [g for g in live if (g.get("key") or key(g["business_name"])) in in_table]
    print(f"Export rows: {len(rows)} | ran (owner cell filled): {sum(1 for r in rows if (r['owner'] or '').strip())}")
    print(f"Truth rows after the intake rule: {len(live)} | present anywhere in this export: {len(present)}")
    if INTAKE_NOTE:
        print(INTAKE_NOTE)

    scored, not_in_truth, ambiguous, dup_keys, no_url = [], 0, 0, 0, []
    for r in rows:
        cell = (r["owner"] or "").strip()
        if not cell:
            continue
        k = key(r["business_name"])
        cands = by_key.get(k)
        if not cands:
            not_in_truth += 1
            continue
        if len(cands) > 1:
            dup_keys += 1
        g = cands[0]
        if g["id"] in excluded:
            continue
        names, url = parse_owner(cell)
        grade = grade_names(names, g)
        if grade == "excluded":
            ambiguous += 1
            continue
        if names and not url:
            no_url.append(r["business_name"])
        scored.append({"name": r["business_name"], "subset": g["subset"], "kind": g["kind"], "grade": grade,
                       "named": bool(names), "url": bool(url)})

    print(f"Ran but not in the truth set: {not_in_truth} | ambiguous in truth (excluded): {ambiguous}"
          + (f" | duplicate name keys: {dup_keys}" if dup_keys else ""))
    kinds = {}
    for s in scored:
        kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    print(f"Scored: {len(scored)} (by truth kind: {kinds})")
    print("=" * 78)
    for label, pick in (("audit  ", lambda s: s["subset"] == "audit"),
                        ("partial", lambda s: s["subset"] == "partial"),
                        ("all    ", lambda s: True)):
        grades = [s["grade"] for s in scored if pick(s)]
        if grades:
            print(fmt(summarize(grades), label))
    print(f"Named rows without an evidence URL: {len(no_url)} of {sum(s['named'] for s in scored)}")
    print("\nPer row (business name and grade only):")
    for s in scored:
        print(f"  {s['name'][:40]:40} {s['grade']:14} {'url' if s['url'] else '-'}")


if __name__ == "__main__":
    main()
