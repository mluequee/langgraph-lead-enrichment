"""G6 hand review of B6 dedupe on the Charlotte dev frame (protocol Appendix B6 and B9 G6). Console: counts and hashes
only; never a name or a lead key.

    python eval/make_e2e_g6_review.py --build     --area charlotte_dev
    python eval/make_e2e_g6_review.py --summarize --area charlotte_dev

--build: reads the e2e database read-only and the review files of the area's latest overture run
  (<area folder>/review/<run_id>_numbers_differ.json and _not_clique.json, the files that run wrote). Writes
  <area folder>/g6_review.xlsx (refuses to overwrite; the path must be inside data/ and git-ignored). Sheet "Review",
  one block per set, in this order: every B6 group of the frame (leads.address_group over e2e_db.union_frame_keys),
  every numbers-differ set, every linked-but-not-a-clique set. Columns: kind, set id (G01.., N01.., C01..; not the
  database group id), lead_key, then the source cells of make_e2e_worksheet.source_row (Overture or own-site values
  only: no system output, no Google value), then the hand columns "Same shop? (yes/no/unsure)" (a dropdown, on the
  FIRST row of each set only) and notes. Sheet "About": the overture run id, the frame SHA-256 and the review files'
  SHA-256. Exit 0 written, 2 stop.

--summarize: reads g6_review.xlsx and validates it: the header; every row's kind and set id; each set's rows together
  and of one kind; an answer only on a set's first row; no answer outside yes/no/unsure. Prints counts: groups judged
  one shop / different shops (false merges) / unsure; numbers-differ and not-clique sets judged one shop (missed
  merges) / different / unsure; unanswered sets; the file SHA-256. G6 = PASS only if every set is answered, 0 groups
  are judged different shops and 0 answers are unsure; FAIL if any group is judged different shops; otherwise OPEN.
  Writes <area folder>/G6_RESULT.txt (counts, the review file SHA-256 and the frame SHA-256 from About; refuses to
  overwrite) only when the file is valid and every set is answered. Exit 0 written with G6 PASS; 1 problems,
  unanswered sets or G6 not PASS; 2 stop.
"""
import argparse
import datetime
import json
import os
import sqlite3
import sys
import zipfile
from collections import Counter

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
from e2e_common import e2e_db                     # noqa: E402
import e2e_freeze as fz                           # noqa: E402
import make_e2e_worksheet as mw                   # noqa: E402
import source_job                                 # noqa: E402

EXIT_OK, EXIT_FAIL, EXIT_STOP = 0, 1, 2
REVIEW_FILE = "g6_review.xlsx"
RESULT_FILE = "G6_RESULT.txt"
SHEET, ABOUT_SHEET, LISTS_SHEET = "Review", "About", "Lists"
KINDS = ("group", "numbers_differ", "not_clique")
PREFIX = {"group": "G", "numbers_differ": "N", "not_clique": "C"}
ANSWER_COL = "Same shop? (yes/no/unsure)"
ANSWERS = ["yes", "no", "unsure"]
COLUMNS = ["kind", "set id"] + ec.SOURCE_COLUMNS + [ANSWER_COL, "notes"]
PROBLEM_KINDS = ["header_mismatch", "about_missing", "kind_not_in_list", "set_id_missing", "lead_key_missing",
                 "set_not_together", "set_kind_mixed", "set_too_small", "answer_not_in_list",
                 "answer_not_on_first_row"]


class Stop(Exception):
    """A refusal; the message never holds a field value or a lead key."""


def _s(v):
    return "" if v is None else str(v).strip()


# ------------------------------------------------------------------------------------------------------ build

def review_paths(review_dir, run_id):
    return {k: os.path.join(review_dir, f"{run_id}_{k}.json") for k in ("numbers_differ", "not_clique")}


def collect_sets(conn, area_name, review_dir):
    """{'group': [[keys]], 'numbers_differ': [...], 'not_clique': [...], 'run_id', 'frame_sha256', 'review_sha256'}.
    Groups from leads.address_group over the frame; the other two from the latest overture run's review files."""
    frame = e2e_db.union_frame_keys(conn, area_name)
    fset = set(frame)
    by_group = {}
    for k, g in conn.execute("SELECT lead_key, address_group FROM leads WHERE area = ? AND address_group IS NOT NULL",
                             (area_name,)):
        if k in fset:
            by_group.setdefault(g, []).append(k)
    out = {"group": sorted(sorted(v) for v in by_group.values())}
    run_id = e2e_db.latest_overture_run_id(conn, area_name)
    if run_id is None:
        raise Stop("the area has no overture run")
    out["review_sha256"] = {}
    for kind, path in review_paths(review_dir, run_id).items():
        if not os.path.isfile(path):
            raise Stop(f"the {kind} review file of the latest overture run was not found")
        with open(path, encoding="utf-8") as f:
            j = json.load(f)
        if j.get("run_id") != run_id or j.get("kind") != kind or not isinstance(j.get("sets"), list):
            raise Stop(f"the {kind} review file does not belong to the latest overture run")
        sets = [sorted(s) for s in j["sets"]]
        if any(len(s) < 2 or len(set(s)) != len(s) or not set(s) <= fset for s in sets):
            raise Stop(f"a {kind} set is too small, repeats a key, or holds a key outside the frame")
        out[kind] = sorted(sets)
        out["review_sha256"][kind] = ec.file_sha256(path)
    for g in out["group"]:
        if len(g) < 2:
            raise Stop("an address group has fewer than two frame leads")
    out["run_id"] = run_id
    out["frame_sha256"] = e2e_db.frame_sha256(frame)
    return out


def build(conn, sets, out_path):
    """Write the review workbook (exclusive create). Returns (rows, sets)."""
    rows, first_rows = [], []
    for kind in KINDS:
        for i, members in enumerate(sets[kind], 1):
            first_rows.append(len(rows) + 2)
            for key in members:
                rows.append([kind, f"{PREFIX[kind]}{i:02d}"] + mw.source_row(conn, key) + [None, None])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(COLUMNS)
    for j in range(1, len(COLUMNS) + 1):
        c = ws.cell(row=1, column=j)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="FFF4CC" if COLUMNS[j - 1] in (ANSWER_COL, "notes") else "DDDDDD")
    for r in rows:
        ws.append(r)
    ans_col = COLUMNS.index(ANSWER_COL) + 1
    grey = PatternFill("solid", fgColor="BBBBBB")
    first = set(first_rows)
    for i in range(2, len(rows) + 2):
        for cell in ws[i]:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        if i not in first:
            ws.cell(row=i, column=ans_col).fill = grey
    for j, w in enumerate([16, 8, 24, 34, 44, 16, 32, 40, 24, 40], 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
    ws.freeze_panes = "D2"
    lists = wb.create_sheet(LISTS_SHEET)
    lists.append([ANSWER_COL])
    for v in ANSWERS:
        lists.append([v])
    if first_rows:
        dv = DataValidation(type="list", formula1=f"=Lists!$A$2:$A${len(ANSWERS) + 1}", allow_blank=True,
                            showErrorMessage=True, errorTitle="Not in the list", error="Pick yes, no or unsure.")
        ws.add_data_validation(dv)
        col = openpyxl.utils.get_column_letter(ans_col)
        for r in first_rows:
            dv.add(f"{col}{r}")
    about = wb.create_sheet(ABOUT_SHEET)
    for k, v in (("what", "G6 hand review (Appendix B6, B9 G6). Answer on the first row of each set only."),
                 ("group", "B6 merged these records. 'no' (different shops) is a false merge; G6 fails."),
                 ("numbers_differ", "Same street and ZIP, numbers differ: not merged. 'yes' is a missed merge."),
                 ("not_clique", "Linked but not a clique: not merged. 'yes' is a missed merge."),
                 ("never", "Never paste Google names, addresses or review text."),
                 ("built_at", datetime.datetime.now().isoformat(timespec="seconds")),
                 ("overture_run_id", sets["run_id"]),
                 ("frame_sha256", sets["frame_sha256"]),
                 ("numbers_differ_file_sha256", sets["review_sha256"]["numbers_differ"]),
                 ("not_clique_file_sha256", sets["review_sha256"]["not_clique"])):
        about.append([k, v])
    about.column_dimensions["A"].width = 28
    about.column_dimensions["B"].width = 100
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "xb") as f:
        wb.save(f)
    return len(rows), len(first_rows)


# -------------------------------------------------------------------------------------------------- summarize

def read_review(path):
    """(rows of the Review sheet as lists, {About key: value})."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = [list(r) for r in wb[SHEET].iter_rows(values_only=True)]
        about = {_s(r[0]): _s(r[1]) for r in wb[ABOUT_SHEET].iter_rows(values_only=True)
                 if r and len(r) > 1 and _s(r[0])} if ABOUT_SHEET in wb.sheetnames else {}
    finally:
        wb.close()
    return rows, about


def summarize_rows(rows, about):
    """(problems Counter, counts dict). counts per kind: sets, yes, no, unsure, unanswered; plus false_merges,
    missed_merges, unsure, unanswered, sets."""
    p = Counter()
    counts = {f"{k}_{x}": 0 for k in KINDS for x in ("sets", "yes", "no", "unsure", "unanswered")}
    counts.update({"sets": 0, "false_merges": 0, "missed_merges": 0, "unsure": 0, "unanswered": 0})
    if not rows or [_s(v) for v in rows[0][:len(COLUMNS)]] != COLUMNS or any(_s(v) for v in rows[0][len(COLUMNS):]):
        p["header_mismatch"] += 1
        return p, counts
    if len(about.get("frame_sha256", "")) != 64:
        p["about_missing"] += 1
    col = {n: i for i, n in enumerate(COLUMNS)}
    body = [r + [None] * (len(COLUMNS) - len(r)) for r in rows[1:] if any(_s(v) for v in r)]
    sets, order = {}, []
    prev = None
    for r in body:
        kind, sid, key, ans = _s(r[col["kind"]]), _s(r[col["set id"]]), _s(r[col["lead_key"]]), _s(r[col[ANSWER_COL]])
        if kind not in KINDS:
            p["kind_not_in_list"] += 1
        if not sid:
            p["set_id_missing"] += 1
            continue
        if not key:
            p["lead_key_missing"] += 1
        if sid not in sets:
            sets[sid] = {"kind": kind, "rows": 0, "answer": ans}
            order.append(sid)
        else:
            if sid != prev:
                p["set_not_together"] += 1
            if sets[sid]["kind"] != kind:
                p["set_kind_mixed"] += 1
            if ans:
                p["answer_not_on_first_row"] += 1
        sets[sid]["rows"] += 1
        if ans and ans not in ANSWERS:
            p["answer_not_in_list"] += 1
        prev = sid
    for sid in order:
        s = sets[sid]
        if s["rows"] < 2:
            p["set_too_small"] += 1
        if s["kind"] not in KINDS:
            continue
        counts[f"{s['kind']}_sets"] += 1
        a = s["answer"]
        if a in ANSWERS:
            counts[f"{s['kind']}_{a}"] += 1
        elif not a:
            counts[f"{s['kind']}_unanswered"] += 1
    counts["sets"] = sum(counts[f"{k}_sets"] for k in KINDS)
    counts["false_merges"] = counts["group_no"]
    counts["missed_merges"] = counts["numbers_differ_yes"] + counts["not_clique_yes"]
    counts["unsure"] = sum(counts[f"{k}_unsure"] for k in KINDS)
    counts["unanswered"] = sum(counts[f"{k}_unanswered"] for k in KINDS)
    return p, counts


def g6_status(counts):
    """The G6 rule (B9): PASS only if every set is answered, 0 groups judged different shops and 0 unsure.
    FAIL when a group is judged different shops (a false merge); otherwise OPEN."""
    if int(counts["false_merges"]) > 0:
        return "FAIL"
    if int(counts["unanswered"]) > 0 or int(counts["unsure"]) > 0:
        return "OPEN"
    return "PASS"


RESULT_KEYS = (["review_file", "review_sha256", "frame_sha256"]
               + [f"{k}_{x}" for k in KINDS for x in ("sets", "yes", "no", "unsure", "unanswered")]
               + ["sets", "false_merges", "missed_merges", "unsure", "unanswered", "g6"])


def result_text(area_name, review_path, review_sha, about, counts):
    vals = {"review_file": os.path.basename(review_path), "review_sha256": review_sha,
            "frame_sha256": about.get("frame_sha256", ""), **counts, "g6": g6_status(counts)}
    lines = [f"written_at: {datetime.datetime.now().isoformat(timespec='seconds')}", f"area: {area_name}"]
    return "\n".join(lines + [f"{k}: {vals[k]}" for k in RESULT_KEYS]) + "\n"


def read_result(path):
    """G6_RESULT.txt as a dict (the FREEZE.txt line format, read by e2e_freeze.read_freeze)."""
    return fz.read_freeze(path)


def print_counts(c):
    print(f"groups {c['group_sets']}: one shop {c['group_yes']}   different shops (false merges) {c['group_no']}   "
          f"unsure {c['group_unsure']}   unanswered {c['group_unanswered']}")
    for k, label in (("numbers_differ", "numbers-differ sets"), ("not_clique", "not-clique sets")):
        print(f"{label} {c[k + '_sets']}: one shop (missed merges) {c[k + '_yes']}   different {c[k + '_no']}   "
              f"unsure {c[k + '_unsure']}   unanswered {c[k + '_unanswered']}")


# ------------------------------------------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--summarize", action="store_true")
    ap.add_argument("--area", required=True)
    ap.add_argument("--db", help="e2e database (default: the area's e2e.db)")
    ap.add_argument("--review-dir", help="review files folder (default: <area folder>/review)")
    ap.add_argument("--file", help="the review workbook (default: <area folder>/g6_review.xlsx)")
    ap.add_argument("--result", help="G6_RESULT.txt path (default: <area folder>/G6_RESULT.txt)")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: Charlotte dev frame only (--area {ec.CHARLOTTE_AREA}).")
        return EXIT_STOP
    try:
        folder = ec.area_folder(a.area)
        review_file = a.file or os.path.join(folder, REVIEW_FILE)
        if a.build:
            out = ec.require_ignored(review_file)
            if os.path.exists(out):
                raise Stop("g6_review.xlsx already exists. It may hold answers, so it is never overwritten.")
            conn = ec.open_db_ro(a.db or ec.default_db(a.area))
            try:
                sets = collect_sets(conn, a.area, a.review_dir or source_job.review_dir(folder))
                n_rows, n_sets = build(conn, sets, out)
            finally:
                conn.close()
            print(f"groups {len(sets['group'])}   numbers-differ sets {len(sets['numbers_differ'])}   "
                  f"not-clique sets {len(sets['not_clique'])}   rows {n_rows}")
            print(f"g6_review.xlsx written   sha256 {ec.file_sha256(out)}")
            return EXIT_OK
        result = ec.require_ignored(a.result or os.path.join(folder, RESULT_FILE))
        if os.path.exists(result):
            raise Stop("G6_RESULT.txt already exists; it is never overwritten.")
        if not os.path.isfile(review_file):
            raise Stop("g6_review.xlsx was not found.")
        review_sha = ec.file_sha256(review_file)
        rows, about = read_review(review_file)
    except FileExistsError:
        print("STOP: the output already exists; it is never overwritten.")
        return EXIT_STOP
    except Stop as e:
        print(f"STOP: {e}")
        return EXIT_STOP
    except (KeyError, ValueError, OSError, sqlite3.Error, zipfile.BadZipFile) as e:
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP

    problems, counts = summarize_rows(rows, about)
    print(f"review file sha256 {review_sha}")
    print(f"sets {counts['sets']}   problems {sum(problems.values())}")
    for k in PROBLEM_KINDS:
        if problems.get(k):
            print(f"  {k}: {problems[k]}")
    if problems:
        print("STOP: the review file has problems; G6_RESULT.txt not written.")
        return EXIT_FAIL
    print_counts(counts)
    print(f"false merges {counts['false_merges']}   missed merges {counts['missed_merges']}   "
          f"unsure {counts['unsure']}   unanswered {counts['unanswered']}")
    status = g6_status(counts)
    print(f"G6 {status}")
    if counts["unanswered"]:
        print("G6_RESULT.txt not written: every set needs an answer first.")
        return EXIT_FAIL
    try:
        ec.write_new_text(result, result_text(a.area, review_file, review_sha, about, counts))
    except FileExistsError:
        print("STOP: G6_RESULT.txt already exists; it is never overwritten.")
        return EXIT_STOP
    print("G6_RESULT.txt written")
    return EXIT_OK if status == "PASS" else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
