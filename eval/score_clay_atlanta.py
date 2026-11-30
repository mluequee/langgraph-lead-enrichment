"""Score the Clay holdout run on the Atlanta 45-lead sample. COUNTS ONLY: prints no business name and no person's
name, and writes no file.

From the repo root, venv active:
    python eval/score_clay_atlanta.py "C:/Users/marvi/Downloads/<the Clay export>.csv"

The export must hold the columns business_name, address and owner (the two-line answer the v1 prompt asks for:
"Owner: ..." then "Source: ..."). Rows are joined back to Place IDs by ADDRESS: business names repeat in this sample
(42 distinct of 45), addresses do not.

Order of work (so it cannot be used to peek or to move a number):
  1. the Clay export is read and joined to the lead list first; any row that does not match exactly one lead stops
     the script before the worksheet is opened;
  2. the worksheet is checked with the same rules as the LangGraph scorers;
  3. the worksheet and lead list hashes must equal data/atlanta/score/FREEZE.txt (the same frozen truth and the
     same 45 leads LangGraph was scored on);
  4. the prompt file eval/clay_prompt_v1.txt is hashed and printed, so the line can be tied to the frozen prompt.
Grading is eval/scoring.py judge(), with the exclusion order of score_holdout.grade_all; a multi-name answer is
graded on its best name, as eval/score_clay.py does for Charlotte.
"""
import argparse
import csv
import os
import subprocess
import sys
from collections import Counter

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import holdout_common as hc                                      # noqa: E402
import score_holdout as sh                                       # noqa: E402
from score_clay import parse_owner, grade_names                  # noqa: E402

DATA = os.path.join(ROOT, "data")
DEFAULT_WORKSHEET = os.path.join(DATA, "atlanta", "verify", "Atlanta Verification Worksheet.xlsx")
DEFAULT_CLEAN = os.path.join(DATA, "atlanta", "intake", "atlanta_leads_clean.csv")
SCORE_DIR = os.path.join(DATA, "atlanta", "score")
PROMPT = os.path.join(HERE, "clay_prompt_v1.txt")
CREDITS_PER_ROW = 3                 # Claygent on Argon, confirmed 2026-11-29
LIST_PRICE_PER_CREDIT = 0.05
LANGGRAPH_LINE = "LangGraph Gemini-on (sealed 2026-11-20): delivered lenient 17/23 = 73.9% [54%-87%], named 23/45"


def addr_key(text):
    return " ".join((text or "").lower().replace(",", " ").split())


def map_export(export_rows, clean_rows):
    """{place_id: owner cell}. Raises ValueError (counts only) unless every export row matches exactly one lead and
    every lead is matched exactly once."""
    if not export_rows or not {"business_name", "address", "owner"} <= set(export_rows[0]):
        raise ValueError("the export needs the columns business_name, address and owner")
    by_addr = {}
    for c in clean_rows:
        by_addr.setdefault(addr_key(c["address"]), []).append(c["id"])
    if any(len(v) > 1 for v in by_addr.values()):
        raise ValueError("two leads in the lead list share an address; the address join is not safe")
    out, unmatched, dup = {}, 0, 0
    for r in export_rows:
        ids = by_addr.get(addr_key(r["address"]))
        if not ids:
            unmatched += 1
            continue
        if ids[0] in out:
            dup += 1
            continue
        out[ids[0]] = (r.get("owner") or "").strip()
    missing = len(clean_rows) - len(out)
    if unmatched or dup or missing:
        raise ValueError(f"export does not line up with the 45 leads: {unmatched} row(s) match no lead, {dup} lead(s) "
                         f"appear twice, {missing} lead(s) missing. Nothing was scored.")
    return out


def grade_clay(ws_rows, cells, clean_rows):
    """One dict per lead, same exclusion order as score_holdout.grade_all: not run (error), ambiguous, not determined."""
    clean = {c["id"]: c for c in clean_rows}
    rows = []
    for w in ws_rows:
        pid = w["place_id"]
        cell = cells[pid]
        names, url = parse_owner(cell)
        row = {"place_id": pid, "kind": None, "named": bool(names), "url": bool(url),
               "chain_overlap": "chain_overlap" in (clean[pid].get("flags") or ""), "ran": bool(cell)}
        if not cell:
            row["grade"] = "error"
        elif w["verdict"] == hc.VERDICT_AMBIGUOUS:
            row["grade"] = "ambiguous"
        elif w["verdict"] == hc.VERDICT_UNDETERMINED:
            row["grade"] = "undetermined"
        else:
            truth = sh.truth_of(w)
            row["kind"] = truth["kind"]
            row["grade"] = grade_names(names, truth)
        rows.append(row)
    return rows


def git_head():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def report(rows, prompt_sha, head, today=None):
    import datetime
    today = today or datetime.date.today().isoformat()
    main_line, s, O, N = sh.headline(rows, head, today, label="Atlanta holdout, Clay Claygent Argon, prompt v1")
    cnt = Counter(r["grade"] for r in rows)
    scored = [r for r in rows if r["grade"] in sh.SCORED]
    named = [r for r in scored if r["grade"] in ("full", "partial", "wrong")]
    ran = sum(r["ran"] for r in rows)
    credits = ran * CREDITS_PER_ROW
    cost = credits * LIST_PRICE_PER_CREDIT
    L = [main_line, LANGGRAPH_LINE, ""]
    L.append(f"Leads {len(rows)}; ran {ran}; not run (excluded as errors) {cnt['error']}; Ambiguous {cnt['ambiguous']}; "
             f"Not determined {cnt['undetermined']}")
    L.append(f"Scored set S = {s['rows']} (owner-bearing O = {O}, no-owner N = {N}); named {s['named']}; missed {s['missed']}")
    L.append(f"Grades: full {cnt['full']}, partial {cnt['partial']}, wrong {cnt['wrong']}, blank {cnt['blank']}, "
             f"correct blank {cnt['correct_blank']}")
    L.append(f"Named rows without a source URL: {sum(not r['url'] for r in named)} of {len(named)}")
    no_chain = [r for r in rows if not r["chain_overlap"]]
    if len(no_chain) != len(rows):
        line2, _, _, _ = sh.headline(no_chain, head, today, label=f"WITHOUT the {len(rows) - len(no_chain)} chain-overlap lead(s)")
        L.append(line2)
    per = f"${cost / s['correct_lenient']:.2f}" if s["correct_lenient"] else "n/a"
    L.append(f"Cost: {credits} credits ({CREDITS_PER_ROW}/row ran) = ${cost:.2f} at list ${LIST_PRICE_PER_CREDIT}/credit; "
             f"per correct lenient name {per} (LangGraph about $0.12, derived)")
    L.append(f"Prompt file sha256 (first 16): {prompt_sha[:16]}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export_csv")
    ap.add_argument("--worksheet", default=DEFAULT_WORKSHEET)
    ap.add_argument("--clean", default=DEFAULT_CLEAN)
    ap.add_argument("--score-dir", default=SCORE_DIR)
    a = ap.parse_args(argv)
    try:
        clean_rows = hc.read_clean_csv(a.clean)
        with open(a.export_csv, newline="", encoding="utf-8-sig") as f:
            cells = map_export(list(csv.DictReader(f)), clean_rows)            # 1. export first
        ws_rows = sh.read_worksheet(a.worksheet)                                # 2. worksheet
        sh.check_worksheet(ws_rows)
        if {w["place_id"] for w in ws_rows} != {c["id"] for c in clean_rows}:
            raise ValueError("the worksheet and the lead list hold different Place IDs")
        from score_holdout_c2 import check_against_brave_freeze                # 3. same frozen truth
        check_against_brave_freeze(a.worksheet, a.clean, a.score_dir)
        print(report(grade_clay(ws_rows, cells, clean_rows), hc.file_sha256(PROMPT), git_head()))
    except ValueError as e:
        raise SystemExit(f"STOP: {e}")


if __name__ == "__main__":
    main()
