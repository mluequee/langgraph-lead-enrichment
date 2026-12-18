"""Check, freeze and verify the filled Charlotte dev L1/L2 worksheet (protocol section 5 "Freeze"; Appendix A).
Console: counts of problems per kind, hashes and exit codes only; never a cell value or a name.

    python eval/e2e_freeze.py --check  --area charlotte_dev
    python eval/e2e_freeze.py --freeze --area charlotte_dev
    python eval/e2e_freeze.py --verify --area charlotte_dev

--check: every row has L1 and L2; L1 yes/no has an evidence type; L2 qualified has an empty reason code; L2 not
  qualified has one of the five failing codes (not UNSURE); L2 unsure has reason code UNSURE and an undecided test;
  no value outside the lists; the header is exactly the worksheet's; the rows are sample.json's keys in draw order.
  Exit 0 with no problems, 1 otherwise.
--freeze: runs --check and refuses on any problem; writes FREEZE.txt (worksheet SHA-256 and sample.json SHA-256) in
  a git-ignored folder under data/; refuses to overwrite. Exit 0 written, 1 problems, 2 stop.
--verify: recomputes both hashes and compares them with FREEZE.txt. Exit 0 on a match, 1 on a mismatch, 2 stop.
"""
import argparse
import datetime
import os
import sys
import zipfile
from collections import Counter

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402

PROBLEM_KINDS = ["header_mismatch", "rows_not_sample", "l1_missing", "l1_not_in_list", "l1_evidence_missing",
                 "l2_missing", "l2_not_in_list", "reason_not_in_list", "qualified_has_reason",
                 "not_qualified_bad_reason", "unsure_reason_not_unsure", "unsure_test_missing"]


def _s(v):
    return "" if v is None else str(v).strip()


def load_label_rows(ws_source):
    """Every row of the Label sheet as a list of cell values. ws_source: a path, or a binary file object (the scorer
    passes the very bytes it hashed)."""
    wb = openpyxl.load_workbook(ws_source, read_only=True, data_only=True)
    try:
        ws = wb[ec.LABEL_SHEET]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def _body(rows):
    """The non-empty rows after the header, padded to the worksheet's width."""
    return [r + [None] * (len(ec.WORKSHEET_COLUMNS) - len(r)) for r in rows[1:] if any(_s(v) for v in r)]


def check_worksheet(ws_path, sample_keys):
    """Counter of problems by kind (only kinds that occurred)."""
    return check_rows(load_label_rows(ws_path), sample_keys)


def read_labels(ws_source, sample_keys):
    """(problems, labels) from ONE read of the worksheet: problems exactly as check_worksheet counts them; labels a
    list of {column: stripped string} for the body rows, in sheet order (lead_key and the hand columns included)."""
    rows = load_label_rows(ws_source)
    problems = check_rows(rows, sample_keys)
    labels = [] if problems.get("header_mismatch") else \
        [{n: _s(r[i]) for i, n in enumerate(ec.WORKSHEET_COLUMNS)} for r in _body(rows)]
    return problems, labels


def check_rows(rows, sample_keys):
    """check_worksheet on rows already read by load_label_rows."""
    p = Counter()
    if not rows or [_s(v) for v in rows[0][:len(ec.WORKSHEET_COLUMNS)]] != ec.WORKSHEET_COLUMNS \
            or any(_s(v) for v in rows[0][len(ec.WORKSHEET_COLUMNS):]):
        p["header_mismatch"] += 1
        return p
    col = {n: i for i, n in enumerate(ec.WORKSHEET_COLUMNS)}
    body = _body(rows)
    if [_s(r[col["lead_key"]]) for r in body] != list(sample_keys):
        p["rows_not_sample"] += 1
    for r in body:
        l1, ev = _s(r[col["L1 operating"]]), _s(r[col["L1 evidence type"]])
        l2, code, test = _s(r[col["L2 qualified"]]), _s(r[col["L2 reason code"]]), _s(r[col["L2 undecided test"]])
        if not l1:
            p["l1_missing"] += 1
        elif l1 not in ec.L1_VALUES:
            p["l1_not_in_list"] += 1
        elif l1 in ("yes", "no") and not ev:
            p["l1_evidence_missing"] += 1
        code_ok = not code or code in ec.REASON_CODES       # an off-list code is counted once, as reason_not_in_list
        if not code_ok:
            p["reason_not_in_list"] += 1
        if not l2:
            p["l2_missing"] += 1
        elif l2 not in ec.L2_VALUES:
            p["l2_not_in_list"] += 1
        elif l2 == ec.L2_QUALIFIED and code and code_ok:
            p["qualified_has_reason"] += 1
        elif l2 == ec.L2_NOT_QUALIFIED and code_ok and code not in ec.FAIL_CODES:
            p["not_qualified_bad_reason"] += 1
        elif l2 == ec.L2_UNSURE:
            if code_ok and code != ec.UNSURE:
                p["unsure_reason_not_unsure"] += 1
            if not test:
                p["unsure_test_missing"] += 1
    return p


def paths_for(a):
    folder = ec.area_folder(a.area)
    return (a.worksheet or os.path.join(folder, ec.WORKSHEET_FILE), a.sample or os.path.join(folder, ec.SAMPLE_FILE),
            a.freeze_file or os.path.join(folder, ec.FREEZE_FILE))


def read_freeze(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if ": " in line:
                k, v = line.rstrip("\n").split(": ", 1)
                out[k] = v
    return out


def print_problems(p, rows):
    print(f"rows {rows}   problems {sum(p.values())}")
    for k in PROBLEM_KINDS:
        if p.get(k):
            print(f"  {k}: {p[k]}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--freeze", action="store_true")
    mode.add_argument("--verify", action="store_true")
    ap.add_argument("--area", required=True)
    ap.add_argument("--worksheet")
    ap.add_argument("--sample")
    ap.add_argument("--freeze-file")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: Charlotte dev worksheet only (--area {ec.CHARLOTTE_AREA}).")
        return 2
    try:
        ws_path, sample_path, freeze_path = paths_for(a)
        if a.verify:
            if not os.path.isfile(freeze_path):
                print("STOP: FREEZE.txt not found.")
                return 2
            fz = read_freeze(freeze_path)
            ws_ok = ec.file_sha256(ws_path) == fz.get("worksheet_sha256")
            sm_ok = ec.file_sha256(sample_path) == fz.get("sample_json_sha256")
            print(f"worksheet sha256 matches FREEZE.txt: {ws_ok}")
            print(f"sample.json sha256 matches FREEZE.txt: {sm_ok}")
            print("VERIFY " + ("PASS" if ws_ok and sm_ok else "FAIL"))
            return 0 if ws_ok and sm_ok else 1
        sample = ec.read_sample(sample_path)
        problems = check_worksheet(ws_path, sample["keys"])
    except (KeyError, ValueError, OSError, zipfile.BadZipFile) as e:
        print(f"STOP: {type(e).__name__}")
        return 2
    print_problems(problems, sample["drawn"])
    if a.check:
        print("CHECK " + ("PASS" if not problems else "FAIL"))
        return 0 if not problems else 1
    if problems:
        print("STOP: the worksheet has problems; nothing frozen.")
        return 1
    try:
        freeze_path = ec.require_ignored(freeze_path)
        if os.path.exists(freeze_path):
            print("STOP: FREEZE.txt already exists. A worksheet is frozen once; it is never overwritten.")
            return 2
        ws_sha, sm_sha = ec.file_sha256(ws_path), ec.file_sha256(sample_path)
        ec.write_new_text(freeze_path, "\n".join([
            f"frozen_at: {datetime.datetime.now().isoformat(timespec='seconds')}",
            f"area: {a.area}",
            f"worksheet_file: {os.path.basename(ws_path)}",
            f"worksheet_sha256: {ws_sha}",
            f"sample_json_sha256: {sm_sha}",
            f"sample_sha256: {sample['sample_sha256']}",
            f"rows: {sample['drawn']}"]) + "\n")
    except FileExistsError:
        print("STOP: FREEZE.txt already exists. A worksheet is frozen once; it is never overwritten.")
        return 2
    except (ValueError, OSError) as e:
        print(f"STOP: {type(e).__name__}: {e}")
        return 2
    print(f"FREEZE.txt written   worksheet sha256 {ws_sha}   sample.json sha256 {sm_sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
