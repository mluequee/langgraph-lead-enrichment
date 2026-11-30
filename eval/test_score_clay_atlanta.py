"""Free checks for eval/score_clay_atlanta.py. Synthetic leads, worksheet, FREEZE.txt and Clay export in a throwaway
temp folder outside the repo. No real Atlanta file is read, no network, no keys.

    python eval/test_score_clay_atlanta.py

Expected figures were worked out by hand from the grading rules, not copied from the script's output.
"""
import contextlib
import csv
import io
import os
import shutil
import sys
import tempfile

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import holdout_common as hc                      # noqa: E402
import score_clay_atlanta as sca                 # noqa: E402

# id, business_name, address, verdict, owner_first, owner_last, clay cell
LEADS = [
    ("P1", "Same Cuts", "1 Oak St, Atlanta, GA", hc.VERDICT_OWNER, "Ann", "Lee", "Owner: Ann Lee\nSource: http://a"),
    ("P2", "Same Cuts", "2 Elm St, Atlanta, GA", hc.VERDICT_OWNER, "Bob", "Stone", "Owner: Bob Stone\nSource: http://b"),
    ("P3", "Third Shop", "3 Pine St, Decatur, GA", hc.VERDICT_OWNER, "Cara", "Diaz", "Owner: Zed Quinn\nSource: NONE"),
    ("P4", "Fourth Shop", "4 Ash St, Atlanta, GA", hc.VERDICT_NO_OWNER, "", "", "Owner: NOT FOUND\nSource: NONE"),
    ("P5", "Fifth Shop", "5 Birch St, Atlanta, GA", hc.VERDICT_OWNER, "Dan", "Fox", "Owner: NOT FOUND\nSource: NONE"),
    ("P6", "Sixth Shop", "6 Fir St, Atlanta, GA", hc.VERDICT_AMBIGUOUS, "", "", "Owner: Gus Hill\nSource: http://g"),
    ("P7", "Seventh Shop", "7 Yew St, Atlanta, GA", hc.VERDICT_OWNER, "Eve", "Ray", ""),
]
NAMES = ["Ann", "Lee", "Bob", "Stone", "Cara", "Diaz", "Zed", "Quinn", "Dan", "Fox", "Gus", "Hill", "Eve", "Ray",
         "Same Cuts", "Third Shop"]


def clean_rows():
    return [{"business_name": n, "website": "", "address": a, "phone": "", "id": i, "google_url": "", "city": "Atlanta",
             "state": "GA", "flags": ""} for i, n, a, *_ in LEADS]


def export_rows():
    return [{"business_name": n, "website": "", "address": a, "phone": "", "owner": cell} for i, n, a, v, f, l, cell in LEADS]


def ws_rows():
    rows = []
    for k, (i, n, a, v, f, l, _) in enumerate(LEADS, 1):
        r = {c: "" for c in hc.VERIFY_COLUMNS}
        r.update({"#": str(k), "place_id": i, "business_name": n, "address": a, "verdict": v, "owner_first": f,
                  "owner_last": l, "source_type": "BBB" if v == hc.VERDICT_OWNER else "",
                  "checked": "Yes" if v == hc.VERDICT_NO_OWNER else ""})
        rows.append(r)
    return rows


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print(f"ok  {msg}")


def test_map_export():
    cells = sca.map_export(export_rows(), clean_rows())
    check(len(cells) == 7 and cells["P2"].startswith("Owner: Bob"), "address join maps the two same-name shops apart")
    for label, rows in (("extra row", export_rows() + [{"business_name": "X", "address": "9 Nowhere", "owner": "x"}]),
                        ("duplicate row", export_rows() + [export_rows()[0]]),
                        ("missing row", export_rows()[:-1])):
        try:
            sca.map_export(rows, clean_rows())
            check(False, f"{label} is refused")
        except ValueError as e:
            check(not any(n in str(e) for n in NAMES), f"{label} is refused, message carries no names")


def test_grades():
    rows = sca.grade_clay(ws_rows(), sca.map_export(export_rows(), clean_rows()), clean_rows())
    g = {r["place_id"]: r["grade"] for r in rows}
    check(g == {"P1": "full", "P2": "full", "P3": "wrong", "P4": "correct_blank", "P5": "blank", "P6": "ambiguous",
                "P7": "error"}, "each lead gets the hand-worked grade")
    text = sca.report(rows, "0" * 64, "abcdef1234", today="2026-12-04")
    check("named 3/5" in text, "named 3 of scored 5")
    check("lenient 2/3" in text and "strict 2/3" in text, "lenient and strict 2/3")
    check("wrong 1" in text and "correct blanks 1/1" in text, "wrong 1, correct blanks 1/1")
    check("ran 6; not run (excluded as errors) 1; Ambiguous 1" in text, "not-run and ambiguous rows excluded")
    check("Named rows without a source URL: 1 of 3" in text, "named row without URL counted")
    check("18 credits" in text and "$0.90" in text and "$0.45" in text, "cost 18 credits, $0.90, $0.45 per correct")
    check(not any(n in text for n in NAMES), "report carries no business or person names")


def test_co_owner():
    rows = ws_rows()[2:3]
    cells = {"P3": "Owner: Zed Quinn and Cara Diaz\nSource: http://c"}
    check(sca.grade_clay(rows, cells, clean_rows())[0]["grade"] == "full", "multi-name answer graded on its best name")


def test_main_end_to_end():
    tmp = tempfile.mkdtemp(prefix="clay_atl_test_")
    try:
        clean = os.path.join(tmp, "clean.csv")
        with open(clean, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=hc.CLEAN_COLUMNS)
            w.writeheader()
            w.writerows(clean_rows())
        exp = os.path.join(tmp, "export.csv")
        with open(exp, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["business_name", "website", "address", "phone", "owner"])
            w.writeheader()
            w.writerows(export_rows())
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Verify"
        ws.append(hc.VERIFY_COLUMNS)
        for r in ws_rows():
            ws.append([r[c] for c in hc.VERIFY_COLUMNS])
        wbp = os.path.join(tmp, "ws.xlsx")
        wb.save(wbp)
        sd = os.path.join(tmp, "score")
        os.makedirs(sd)
        with open(os.path.join(sd, "FREEZE.txt"), "w", encoding="utf-8") as f:
            f.write(f"worksheet sha256: {hc.file_sha256(wbp)}\nlead list sha256: {hc.file_sha256(clean)}\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sca.main([exp, "--worksheet", wbp, "--clean", clean, "--score-dir", sd])
        out = buf.getvalue()
        check("lenient 2/3" in out and "LangGraph" in out, "end to end prints the headline and the LangGraph line")
        check(not any(n in out for n in NAMES), "end-to-end output carries no names")
        with open(os.path.join(sd, "FREEZE.txt"), "w", encoding="utf-8") as f:
            f.write("worksheet sha256: deadbeef\nlead list sha256: deadbeef\n")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                sca.main([exp, "--worksheet", wbp, "--clean", clean, "--score-dir", sd])
            check(False, "a worksheet that differs from FREEZE.txt is refused")
        except SystemExit as e:
            check("STOP" in str(e), "a worksheet that differs from FREEZE.txt is refused")
        check(not os.listdir(tmp) == [], "temp folder used (scorer itself writes nothing)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_map_export()
    test_grades()
    test_co_owner()
    test_main_end_to_end()
    print("ALL PASS")
