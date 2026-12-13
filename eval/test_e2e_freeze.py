"""Free checks for eval/e2e_freeze.py (--check, --freeze, --verify). Synthetic worksheet built by
make_e2e_worksheet.build on a synthetic database, labels filled in by the test. Outputs go to a scratch folder under
data/ and are removed. Prints PASS/FAIL labels only; never a fixture value.

    python eval/test_e2e_freeze.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import e2e_freeze as fz                           # noqa: E402
import make_e2e_worksheet as mw                   # noqa: E402
from e2e_common import e2e_db                     # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


OUT = []


def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fz.main(list(argv))
    OUT.append(buf.getvalue())
    return code, buf.getvalue()


C = {n: i + 1 for i, n in enumerate(ec.WORKSHEET_COLUMNS)}
GOOD = [  # L1, evidence, L2, reason, undecided test
    ("yes", "own site post", "qualified", None, None),
    ("no", "listing closed", "not qualified", "NOT_OPERATING", None),
    ("unsure", None, "unsure", "UNSURE", "Storefront"),
    ("yes", "sign photo", "not qualified", "NO_STOREFRONT", None),
    ("yes", "recent reviews", "not qualified", "DUPLICATE_ADDRESS", None),
    ("unsure", None, "qualified", None, None),
]

tmp = tempfile.mkdtemp(prefix="e2e_freeze_")
sd = fx.scratch_dir("e2efreeze")
try:
    SPECS = [fx.spec(i) for i in range(6)]
    db = fx.make_db(os.path.join(tmp, "e2e.db"), SPECS)
    keys = sorted("ovt:" + s["id"] for s in SPECS)
    order = [keys[i] for i in (4, 1, 5, 0, 3, 2)]
    sample = {"area": fx.AREA, "seed": ec.CHARLOTTE_SEED, "k": ec.SAMPLE_K, "release": fx.RELEASE,
              "frame_size": 6, "frame_sha256": e2e_db.frame_sha256(keys), "drawn": 6,
              "sample_sha256": ec.sample_sha256(order), "keys": order}
    sp = os.path.join(sd, "sample.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(sample, f)
    blank = os.path.join(sd, "blank.xlsx")
    conn = ec.open_db_ro(db)
    mw.build(conn, sample, blank)
    conn.close()

    def filled(name, labels=GOOD, edit=None):
        """A copy of the blank worksheet with labels; edit(ws) may change it further."""
        p = os.path.join(sd, name)
        wb = openpyxl.load_workbook(blank)
        ws = wb[ec.LABEL_SHEET]
        for i, (l1, ev, l2, code, test) in enumerate(labels, 2):
            for c, v in (("L1 operating", l1), ("L1 evidence type", ev), ("L2 qualified", l2),
                         ("L2 reason code", code), ("L2 undecided test", test)):
                ws.cell(row=i, column=C[c], value=v)
        if edit:
            edit(ws)
        wb.save(p)
        return p

    def args(ws, mode, freeze=None):
        return [mode, "--area", "charlotte_dev", "--worksheet", ws, "--sample", sp,
                "--freeze-file", freeze or os.path.join(sd, "FREEZE.txt")]

    good = filled("good.xlsx")
    code, txt = run(*args(good, "--check"))
    check("--check passes a complete, valid worksheet (exit 0)", code == 0 and "CHECK PASS" in txt and "problems 0" in txt)
    code, txt = run(*args(blank, "--check"))
    check("--check fails the blank worksheet: every row lacks L1 and L2",
          code == 1 and "l1_missing: 6" in txt and "l2_missing: 6" in txt)

    def with_row(i, row):
        lab = list(GOOD)
        lab[i] = row
        return lab

    CASES = [
        ("L1 yes without an evidence type", with_row(0, ("yes", None, "qualified", None, None)), "l1_evidence_missing: 1"),
        ("L1 no without an evidence type", with_row(1, ("no", None, "not qualified", "NOT_OPERATING", None)), "l1_evidence_missing: 1"),
        ("L1 outside the list", with_row(0, ("maybe", "x", "qualified", None, None)), "l1_not_in_list: 1"),
        ("L2 missing", with_row(0, ("yes", "x", None, None, None)), "l2_missing: 1"),
        ("L2 outside the list", with_row(0, ("yes", "x", "Qualified!", None, None)), "l2_not_in_list: 1"),
        ("L2 qualified with a reason code", with_row(0, ("yes", "x", "qualified", "NOT_BARBERSHOP", None)), "qualified_has_reason: 1"),
        ("L2 not qualified without a reason code", with_row(1, ("no", "x", "not qualified", None, None)), "not_qualified_bad_reason: 1"),
        ("L2 not qualified with UNSURE", with_row(1, ("no", "x", "not qualified", "UNSURE", None)), "not_qualified_bad_reason: 1"),
        ("L2 unsure without a reason code", with_row(2, ("unsure", None, "unsure", None, "Storefront")), "unsure_reason_not_unsure: 1"),
        ("L2 unsure with a failing code", with_row(2, ("unsure", None, "unsure", "NO_STOREFRONT", "Storefront")), "unsure_reason_not_unsure: 1"),
        ("L2 unsure without an undecided test", with_row(2, ("unsure", None, "unsure", "UNSURE", None)), "unsure_test_missing: 1"),
        ("a reason code outside the list", with_row(1, ("no", "x", "not qualified", "CLOSED", None)), "reason_not_in_list: 1"),
    ]
    for n, (label, labs, want) in enumerate(CASES):
        p = filled(f"case{n}.xlsx", labs)
        code, txt = run(*args(p, "--check"))
        check(f"--check catches: {label}", code == 1 and want in txt and "problems 1" in txt.split("\n")[0])

    p = filled("hdr.xlsx", edit=lambda ws: ws.cell(row=1, column=len(ec.WORKSHEET_COLUMNS) + 1, value="route"))
    code, txt = run(*args(p, "--check"))
    check("--check catches an extra header column", code == 1 and "header_mismatch: 1" in txt)
    p = filled("swap.xlsx", edit=lambda ws: (ws.cell(row=2, column=1, value=order[1]), ws.cell(row=3, column=1, value=order[0])))
    code, txt = run(*args(p, "--check"))
    check("--check catches rows that are not sample.json's keys in draw order", code == 1 and "rows_not_sample: 1" in txt)

    # --freeze
    bad = filled("bad.xlsx", CASES[0][1])
    fbad = os.path.join(sd, "FREEZE_bad.txt")
    code, txt = run(*args(bad, "--freeze", fbad))
    check("--freeze refuses a worksheet with problems and writes nothing", code == 1 and not os.path.exists(fbad))
    ftxt = os.path.join(sd, "FREEZE.txt")
    code, txt = run(*args(good, "--freeze", ftxt))
    check("--freeze writes FREEZE.txt for a clean worksheet (exit 0)", code == 0 and os.path.isfile(ftxt))
    rec = fz.read_freeze(ftxt)
    check("FREEZE.txt holds the worksheet and sample.json SHA-256",
          rec.get("worksheet_sha256") == ec.file_sha256(good) and rec.get("sample_json_sha256") == ec.file_sha256(sp)
          and rec.get("sample_sha256") == sample["sample_sha256"] and rec.get("rows") == "6")
    before = open(ftxt, "rb").read()
    code, txt = run(*args(good, "--freeze", ftxt))
    check("a second --freeze refuses to overwrite (exit 2) and leaves FREEZE.txt unchanged",
          code == 2 and open(ftxt, "rb").read() == before)
    notign = os.path.join(ec.ROOT, "eval", "_e2e_FREEZE_test.txt")
    code, txt = run(*args(good, "--freeze", notign))
    check("--freeze refuses a path that is not git-ignored", code == 2 and not os.path.exists(notign))

    # --verify
    code, txt = run(*args(good, "--verify", ftxt))
    check("--verify passes right after freezing (exit 0)", code == 0 and "VERIFY PASS" in txt)
    changed = os.path.join(sd, "changed.xlsx")
    shutil.copyfile(good, changed)
    b = bytearray(open(changed, "rb").read())
    b[len(b) // 2] ^= 0x01
    open(changed, "wb").write(bytes(b))
    code, txt = run(*args(changed, "--verify", ftxt))
    check("--verify fails (exit 1) after a one-byte change to the worksheet",
          code == 1 and "worksheet sha256 matches FREEZE.txt: False" in txt and "VERIFY FAIL" in txt)
    sp_saved = open(sp, "rb").read()
    open(sp, "wb").write(sp_saved + b" ")
    code, txt = run(*args(good, "--verify", ftxt))
    check("--verify fails (exit 1) after a one-byte change to sample.json",
          code == 1 and "sample.json sha256 matches FREEZE.txt: False" in txt)
    open(sp, "wb").write(sp_saved)
    code, txt = run(*args(good, "--verify", os.path.join(sd, "absent.txt")))
    check("--verify without FREEZE.txt stops (exit 2)", code == 2)
    code, txt = run(*args(good, "--check")[:1], "--area", "other_area")
    check("any other area is refused", code == 2)

    everything = "".join(OUT)
    check("no fixture name, coined word, key or label value on the console",
          not any(n in everything for n in fx.all_names(SPECS))
          and not any(w.lower() in everything.lower() for w in fx.COINED) and "ovt:" not in everything
          and "own site post" not in everything and "Storefront" not in everything and "CLOSED" not in everything)
finally:
    fx.cleanup(sd)

print(f"\n{len(failures)} failed")
sys.exit(1 if failures else 0)
