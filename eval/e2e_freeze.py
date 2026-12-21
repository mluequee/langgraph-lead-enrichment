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

Version 2 (protocol amendment 2026-12-19, B11(d)): the same three modes with --v1-worksheet, the frozen version 1
worksheet. --worksheet (the relabeled copy) is then required. Version 1 files are only ever read.

    python eval/e2e_freeze.py --check  --area charlotte_dev --v1-worksheet V1.xlsx --worksheet V2.xlsx
    (the same with --freeze and --verify)

--check: the version 1 worksheet and sample.json must still match FREEZE.txt (else exit 2). Passes only if every rule
  above holds on version 2; its lead_keys are version 1's in the same order; the source columns are identical; and
  the L1 value and L1 evidence type differ from version 1 only on rows where version 1's L1 is unsure (ruling of
  2026-12-20: the evidence type is part of the frozen label). L2 and the notes may change on any row.
--freeze: runs --check, then writes FREEZE_v2.txt next to FREEZE.txt (never overwrites): the same lines as FREEZE.txt
  plus v1_worksheet_sha256, l1_changed and l2_changed. l2_changed counts rows whose L2 value changed; a change of the
  reason code alone is printed, not stored.
--verify: recomputes the hashes of the version 2 worksheet, sample.json and the version 1 worksheet and compares them
  with FREEZE_v2.txt.
Console in version 2: counts and PASS or STOP only. Exit codes as above.
"""
import argparse
import datetime
import hashlib
import io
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
FREEZE_V2_FILE = "FREEZE_v2.txt"
V2_PROBLEM_KINDS = ["v1_header_mismatch", "lead_keys_not_v1", "source_changed", "l1_changed_not_unsure"]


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


def compare_v2(v1_rows, v2_rows):
    """(problems Counter, changes dict) of version 2 against version 1 (B11(d)). Rows are compared one by one only when
    the lead_keys are the same in the same order. changes: l1_changed and l2_changed (rows whose L1 or L2 value
    changed), reason_only_changed (rows whose L2 value is unchanged but whose reason code is not)."""
    p, ch = Counter(), {"l1_changed": 0, "l2_changed": 0, "reason_only_changed": 0}
    for rows, kind in ((v1_rows, "v1_header_mismatch"), (v2_rows, "header_mismatch")):
        if not rows or [_s(v) for v in rows[0][:len(ec.WORKSHEET_COLUMNS)]] != ec.WORKSHEET_COLUMNS:
            p[kind] += 1
    if p:
        return p, ch
    col = {n: i for i, n in enumerate(ec.WORKSHEET_COLUMNS)}
    b1, b2 = _body(v1_rows), _body(v2_rows)
    if [_s(r[col["lead_key"]]) for r in b1] != [_s(r[col["lead_key"]]) for r in b2]:
        p["lead_keys_not_v1"] += 1
        return p, ch
    for r1, r2 in zip(b1, b2):
        def changed(name):
            return _s(r1[col[name]]) != _s(r2[col[name]])

        # Source cells are compared as written (no strip): only an empty cell and an empty string are the same.
        if any(("" if r1[col[n]] is None else str(r1[col[n]])) != ("" if r2[col[n]] is None else str(r2[col[n]]))
               for n in ec.SOURCE_COLUMNS):
            p["source_changed"] += 1
        if _s(r1[col["L1 operating"]]) != "unsure" and (changed("L1 operating") or changed("L1 evidence type")):
            p["l1_changed_not_unsure"] += 1
        ch["l1_changed"] += changed("L1 operating")
        ch["l2_changed"] += changed("L2 qualified")
        ch["reason_only_changed"] += changed("L2 reason code") and not changed("L2 qualified")
    return p, ch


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


def _read(path):
    """(bytes, sha256) from one read, so the rows checked are the rows hashed."""
    with open(path, "rb") as f:
        b = f.read()
    return b, hashlib.sha256(b).hexdigest()


def main_v2(a):
    """--check, --freeze and --verify on a version 2 worksheet (B11(d)). Reads version 1 files, never writes them."""
    if not a.worksheet:
        print("STOP: version 2 needs --worksheet (the relabeled copy) as well as --v1-worksheet.")
        return 2
    try:
        folder = ec.area_folder(a.area)
        sample_path = a.sample or os.path.join(folder, ec.SAMPLE_FILE)
        v1_freeze_path = a.v1_freeze_file or os.path.join(folder, ec.FREEZE_FILE)
        freeze_path = a.freeze_file or os.path.join(os.path.dirname(os.path.abspath(v1_freeze_path)), FREEZE_V2_FILE)
        (v2_bytes, v2_sha), (v1_bytes, v1_sha) = _read(a.worksheet), _read(a.v1_worksheet)
        _, sm_sha = _read(sample_path)
        if a.verify:
            if not os.path.isfile(freeze_path):
                print("STOP: FREEZE_v2.txt not found.")
                return 2
            rec = read_freeze(freeze_path)
            bad = [k for k, sha in (("worksheet_sha256", v2_sha), ("sample_json_sha256", sm_sha),
                                    ("v1_worksheet_sha256", v1_sha)) if rec.get(k) != sha]
            print(f"version 2: hashes 3   mismatches {len(bad)}")
            for k in bad:
                print(f"  {k}: 1")
            print("VERIFY " + ("STOP" if bad else "PASS"))
            return 1 if bad else 0
        if not os.path.isfile(v1_freeze_path):
            print("STOP: FREEZE.txt not found; version 2 is compared with a frozen version 1.")
            return 2
        v1_rec = read_freeze(v1_freeze_path)
        if v1_rec.get("worksheet_sha256") != v1_sha or v1_rec.get("sample_json_sha256") != sm_sha:
            print("STOP: the version 1 worksheet or sample.json does not match FREEZE.txt. No row was read.")
            return 2
        sample = ec.read_sample(sample_path)
        v2_rows = load_label_rows(io.BytesIO(v2_bytes))
        problems = check_rows(v2_rows, sample["keys"])
        more, ch = compare_v2(load_label_rows(io.BytesIO(v1_bytes)), v2_rows)
        problems.update({k: n for k, n in more.items() if k in V2_PROBLEM_KINDS})
    except (KeyError, ValueError, OSError, zipfile.BadZipFile) as e:
        print(f"STOP: {type(e).__name__}")
        return 2
    print_problems(problems, sample["drawn"])
    for k in V2_PROBLEM_KINDS:
        if problems.get(k):
            print(f"  {k}: {problems[k]}")
    print(f"version 2: L1 changed {ch['l1_changed']}   L2 changed {ch['l2_changed']}   "
          f"L2 reason code only {ch['reason_only_changed']}")
    if a.check or problems:
        print(("CHECK " if a.check else "FREEZE ") + ("PASS" if not problems else "STOP"))
        return 0 if not problems else 1
    try:
        ec.write_new_text(ec.require_ignored(freeze_path), "\n".join([
            f"frozen_at: {datetime.datetime.now().isoformat(timespec='seconds')}",
            f"area: {a.area}",
            f"worksheet_file: {os.path.basename(a.worksheet)}",
            f"worksheet_sha256: {v2_sha}",
            f"sample_json_sha256: {sm_sha}",
            f"sample_sha256: {sample['sample_sha256']}",
            f"rows: {sample['drawn']}",
            f"v1_worksheet_sha256: {v1_sha}",
            f"l1_changed: {ch['l1_changed']}",
            f"l2_changed: {ch['l2_changed']}"]) + "\n")
    except FileExistsError:
        print("STOP: FREEZE_v2.txt already exists. A worksheet is frozen once; it is never overwritten.")
        return 2
    except (ValueError, OSError) as e:
        print(f"STOP: {type(e).__name__}")
        return 2
    print("FREEZE PASS")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--freeze", action="store_true")
    mode.add_argument("--verify", action="store_true")
    ap.add_argument("--area", required=True)
    ap.add_argument("--worksheet")
    ap.add_argument("--sample")
    ap.add_argument("--freeze-file", help="default: <area folder>/FREEZE.txt; version 2: FREEZE_v2.txt next to it")
    ap.add_argument("--v1-worksheet", help="version 2 mode: the frozen version 1 worksheet to compare with")
    ap.add_argument("--v1-freeze-file", help="version 2 mode: version 1's FREEZE.txt (default: <area folder>/FREEZE.txt)")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: Charlotte dev worksheet only (--area {ec.CHARLOTTE_AREA}).")
        return 2
    if a.v1_worksheet:
        return main_v2(a)
    if a.v1_freeze_file:
        print("STOP: --v1-freeze-file is for version 2; give --v1-worksheet too.")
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
