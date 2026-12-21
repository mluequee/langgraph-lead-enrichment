"""Free checks for eval/make_e2e_g6_review.py (--build, --summarize). Offline (e2e_offline guard, which tests itself);
synthetic area from e2e_score_fixtures (one B6 group, one numbers-differ set, one not-clique set). Workbooks go to a
scratch folder under data/ (gitignored) and are removed. Prints check names and counts only.

    python eval/test_make_e2e_g6_review.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: keys and network guard)

check = off.Checker()
for label, ok in off.self_test():
    check(label, ok)

import openpyxl                                   # noqa: E402

import e2e_score_fixtures as sf                   # noqa: E402  (puts src/ on the path)
import e2e_common as ec                           # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import make_e2e_g6_review as g6                   # noqa: E402

TMP = tempfile.mkdtemp(prefix="test_g6_")
SD = fx.scratch_dir("g6review")
GOOGLE_VALUE = f"https://tiktok.example/{sf.W[12].lower()}"        # a Google-sourced value: must never show
try:
    D = os.path.join(TMP, "area")
    area, _t, exc = off.captured(lambda: sf.build_area(D, TMP))
    check("setup: the synthetic area loaded twice (exit 0 both)",
          exc is None and [s["exit"] for s in area["summaries"]] == [0, 0])
    conn = e2e_db.connect(area["db"])
    with e2e_db.transaction(conn):
        conn.execute("INSERT INTO lead_fields(lead_key, field, value, source, source_url, retrieved_at, source_text) "
                     "VALUES (?, 'social:tiktok', ?, 'google_place_id', 'https://g.example/', '2026-12-14', ?)",
                     (sf.KEY["dup1"], GOOGLE_VALUE, GOOGLE_VALUE))
    group_id = conn.execute("SELECT address_group FROM leads WHERE lead_key = ?", (sf.KEY["dup1"],)).fetchone()[0]
    conn.close()
    check("setup: the duplicate pair holds a database group id", bool(group_id))
    # The older run's review files are garbage: the build must read the latest run's files only.
    for k, p in g6.review_paths(area["review_dir"], sf.RUN_IDS[0]).items():
        with open(p, "w", encoding="utf-8") as f:
            f.write("{not json")

    def run(*argv):
        return off.captured(lambda: g6.main(list(argv)))

    def build_args(out):
        return ["--build", "--area", "charlotte_dev", "--db", area["db"], "--review-dir", area["review_dir"],
                "--file", out]

    BOOK = os.path.join(SD, "g6_review.xlsx")
    rc, out, exc = run(*build_args(BOOK))
    check("--build: exit 0, workbook written", exc is None and rc == 0 and os.path.isfile(BOOK))
    check("--build: counts line (1 group, 1 numbers-differ set, 1 not-clique set, 7 rows)",
          "groups 1   numbers-differ sets 1   not-clique sets 1   rows 7" in out)
    check("--build: prints the file sha256", f"sha256 {ec.file_sha256(BOOK)}" in out)

    wb = openpyxl.load_workbook(BOOK)
    ws = wb[g6.SHEET]
    rows = [[("" if v is None else str(v)) for v in r] for r in ws.iter_rows(values_only=True)]
    about = {r[0].value: r[1].value for r in wb[g6.ABOUT_SHEET].iter_rows()}
    check("header is exactly kind, set id, the six source columns, the answer column, notes",
          rows[0] == ["kind", "set id", "lead_key", "name", "address", "phone", "website", "socials",
                      g6.ANSWER_COL, "notes"])
    body = rows[1:]
    check("rows grouped by set: group G01 (2), numbers_differ N01 (2), not_clique C01 (3)",
          [(r[0], r[1]) for r in body] == [("group", "G01")] * 2 + [("numbers_differ", "N01")] * 2
          + [("not_clique", "C01")] * 3)
    check("the sets hold the planted leads",
          [r[2] for r in body] == sorted([sf.KEY["dup1"], sf.KEY["dup2"]]) + sorted([sf.KEY["nd1"], sf.KEY["nd2"]])
          + sorted([sf.KEY["ncA"], sf.KEY["ncB"], sf.KEY["ncC"]]))
    conn = ec.open_db_ro(area["db"])
    import make_e2e_worksheet as mw               # noqa: E402
    check("source cells are make_e2e_worksheet.source_row exactly", all(r[2:8] == mw.source_row(conn, r[2])
                                                                         for r in body))
    conn.close()
    flat = "\n".join("\t".join(r) for r in rows)
    SYSTEM_WORDS = ["route", "status", "intake", "address_group", "oc_match", "operating", "brand", "confidence",
                    "reason", "score", "flag", "run"]
    check("no system-output column in the header", not any(w in "\t".join(rows[0]).lower() for w in SYSTEM_WORDS))
    check("no system output in any cell: no database group id, no intake code, no operating status",
          group_id not in flat and "INTAKE_" not in flat and "closed" not in flat.lower() and "addr:" not in flat)
    check("no Google-sourced value in any cell", GOOGLE_VALUE not in flat)
    dv_cells = set()
    for dv in ws.data_validations.dataValidation:
        dv_cells |= {str(c) for c in dv.sqref.ranges}
    check("the answer dropdown sits on each set's first row only (I2, I4, I6)", dv_cells == {"I2", "I4", "I6"})
    check("About: run id of the LATEST overture run and the frame sha256",
          about.get("overture_run_id") == sf.RUN_IDS[1]
          and about.get("frame_sha256") == e2e_db.frame_sha256(sf.ALL_KEYS))

    before = open(BOOK, "rb").read()
    rc, out, exc = run(*build_args(BOOK))
    check("--build refuses to overwrite (exit 2), the file unchanged", rc == 2 and open(BOOK, "rb").read() == before)
    notign = os.path.join(ec.ROOT, "eval", "_g6_test.xlsx")
    rc, out, exc = run(*build_args(notign))
    check("--build refuses a path that is not git-ignored", rc == 2 and not os.path.exists(notign))
    rc, out, exc = run("--build", "--area", "nashville_holdout", "--db", area["db"], "--file",
                       os.path.join(SD, "x.xlsx"))
    check("any other area is refused (exit 2)", rc == 2 and not os.path.exists(os.path.join(SD, "x.xlsx")))
    empty_rev = os.path.join(TMP, "empty_review")
    os.makedirs(empty_rev)
    rc, out, exc = run("--build", "--area", "charlotte_dev", "--db", area["db"], "--review-dir", empty_rev,
                       "--file", os.path.join(SD, "y.xlsx"))
    check("--build stops when the latest run's review files are missing", rc == 2
          and not os.path.exists(os.path.join(SD, "y.xlsx")))

    # ---- new file names beside existing ones (the B11 rerun)
    book_before = open(BOOK, "rb").read()
    BOOK2 = os.path.join(SD, "g6_review_v2.xlsx")
    rc, out, exc = run(*build_args(BOOK2))
    check("--build --file with a new name: written beside the first review, which is unchanged",
          rc == 0 and os.path.isfile(BOOK2) and open(BOOK, "rb").read() == book_before)
    old_res = os.path.join(SD, "G6_RESULT.txt")
    ec.write_new_text(old_res, "g6: FAIL\n")
    w2 = openpyxl.load_workbook(BOOK2)
    for r, v in ((2, "yes"), (4, "no"), (6, "no")):
        w2[g6.SHEET].cell(row=r, column=g6.COLUMNS.index(g6.ANSWER_COL) + 1, value=v)
    w2.save(BOOK2)
    res2 = os.path.join(SD, "G6_RESULT_v2.txt")
    rc, out, exc = run("--summarize", "--area", "charlotte_dev", "--file", BOOK2, "--result", res2)
    rec2 = g6.read_result(res2) if os.path.isfile(res2) else {}
    check("--summarize --file --result with new names: names and hashes the new file; the first result is unchanged",
          rc == 0 and rec2.get("review_file") == "g6_review_v2.xlsx" and rec2.get("review_sha256") == ec.file_sha256(BOOK2)
          and open(old_res, encoding="utf-8").read() == "g6: FAIL\n")

    # ---- summarize
    C = {n: i + 1 for i, n in enumerate(g6.COLUMNS)}

    def answered(name, answers, extra=None):
        """answers: {row number: value} in the Review sheet; extra(ws) may change it further."""
        p = os.path.join(SD, name)
        w = openpyxl.load_workbook(BOOK)
        s = w[g6.SHEET]
        for r, v in answers.items():
            s.cell(row=r, column=C[g6.ANSWER_COL], value=v)
        if extra:
            extra(s)
        w.save(p)
        return p

    def summ(book, result):
        return run("--summarize", "--area", "charlotte_dev", "--file", book, "--result", result)

    ok_book = answered("ok.xlsx", {2: "yes", 4: "no", 6: "no"})
    res = os.path.join(SD, "G6_ok.txt")
    rc, out, exc = summ(ok_book, res)
    check("summarize all answered, group one shop: G6 PASS, exit 0, result written",
          rc == 0 and "G6 PASS" in out and os.path.isfile(res))
    check("summarize counts lines",
          "groups 1: one shop 1   different shops (false merges) 0   unsure 0   unanswered 0" in out
          and "numbers-differ sets 1: one shop (missed merges) 0   different 1   unsure 0   unanswered 0" in out
          and "not-clique sets 1: one shop (missed merges) 0   different 1   unsure 0   unanswered 0" in out)
    rec = g6.read_result(res)
    check("G6_RESULT.txt: review file hash, frame hash, counts and g6 PASS",
          rec.get("review_sha256") == ec.file_sha256(ok_book) and rec.get("frame_sha256") == about["frame_sha256"]
          and rec.get("false_merges") == "0" and rec.get("unanswered") == "0" and rec.get("g6") == "PASS"
          and rec.get("sets") == "3")
    rtxt = open(res, encoding="utf-8").read()
    check("G6_RESULT.txt holds no lead key and no name",
          "ovt:" not in rtxt and not any(n.lower() in rtxt.lower() for n in sf.NAMES))
    before = open(res, "rb").read()
    rc, out, exc = summ(ok_book, res)
    check("a second summarize refuses to overwrite G6_RESULT.txt (exit 2), file unchanged",
          rc == 2 and open(res, "rb").read() == before)

    fm = answered("falsemerge.xlsx", {2: "no", 4: "no", 6: "no"})
    res = os.path.join(SD, "G6_fm.txt")
    rc, out, exc = summ(fm, res)
    check("a planted false merge (group judged different shops): G6 FAIL, exit 1, result written with 1",
          rc == 1 and "G6 FAIL" in out and "false merges 1" in out and g6.read_result(res).get("g6") == "FAIL")
    mm = answered("missed.xlsx", {2: "yes", 4: "yes", 6: "yes"})
    res = os.path.join(SD, "G6_mm.txt")
    rc, out, exc = summ(mm, res)
    check("missed merges are reported (2) and do not fail G6 (PASS, exit 0)",
          rc == 0 and "missed merges 2" in out and "G6 PASS" in out)
    un = answered("unanswered.xlsx", {2: "yes", 4: "no"})
    res = os.path.join(SD, "G6_un.txt")
    rc, out, exc = summ(un, res)
    check("an unanswered set: G6 OPEN, exit 1, nothing written",
          rc == 1 and "G6 OPEN" in out and "unanswered 1" in out and not os.path.exists(res))
    us = answered("unsure.xlsx", {2: "yes", 4: "unsure", 6: "no"})
    res = os.path.join(SD, "G6_us.txt")
    rc, out, exc = summ(us, res)
    check("an unsure answer: G6 OPEN, exit 1 (the result is written: every set answered)",
          rc == 1 and "G6 OPEN" in out and g6.read_result(res).get("g6") == "OPEN")
    nf = answered("notfirst.xlsx", {2: "yes", 3: "no", 4: "no", 6: "no"})
    res = os.path.join(SD, "G6_nf.txt")
    rc, out, exc = summ(nf, res)
    check("an answer on a set's second row is a problem: exit 1, nothing written",
          rc == 1 and "answer_not_on_first_row: 1" in out and not os.path.exists(res))
    bad = answered("badvalue.xlsx", {2: "maybe", 4: "no", 6: "no"})
    res = os.path.join(SD, "G6_bad.txt")
    rc, out, exc = summ(bad, res)
    check("an answer outside the list is a problem: exit 1, nothing written",
          rc == 1 and "answer_not_in_list: 1" in out and not os.path.exists(res))
    hdr = answered("hdr.xlsx", {2: "yes", 4: "no", 6: "no"},
                   lambda s: s.cell(row=1, column=len(g6.COLUMNS) + 1, value="route"))
    res = os.path.join(SD, "G6_hdr.txt")
    rc, out, exc = summ(hdr, res)
    check("an extra header column (a system output) is refused: exit 1, nothing written",
          rc == 1 and "header_mismatch: 1" in out and not os.path.exists(res))
    split = answered("split.xlsx", {2: "yes", 4: "no", 6: "no"},
                     lambda s: s.cell(row=4, column=C["set id"], value="G01"))
    res = os.path.join(SD, "G6_split.txt")
    rc, out, exc = summ(split, res)
    check("a set whose rows are not together, or of mixed kind, is a problem",
          rc == 1 and "set_kind_mixed: 1" in out and not os.path.exists(res))
    check("g6_status: PASS / FAIL / OPEN rule",
          g6.g6_status({"false_merges": 0, "unanswered": 0, "unsure": 0}) == "PASS"
          and g6.g6_status({"false_merges": 1, "unanswered": 1, "unsure": 1}) == "FAIL"
          and g6.g6_status({"false_merges": 0, "unanswered": 1, "unsure": 0}) == "OPEN"
          and g6.g6_status({"false_merges": 0, "unanswered": 0, "unsure": 1}) == "OPEN")

    everything = "\n".join(off.OUT)
    check("no invented name or coined word in any captured output",
          not any(n.lower() in everything.lower() for n in sf.NAMES))
    check("no lead key, group id or Place ID in any captured output",
          "ovt:" not in everything and "sc-" not in everything and group_id not in everything
          and sf.DENY not in everything)
finally:
    shutil.rmtree(TMP, ignore_errors=True)
    fx.cleanup(SD)
    _stray = os.path.join(ec.ROOT, "eval", "_g6_test.xlsx")     # only exists if the refusal check failed
    if os.path.exists(_stray):
        os.remove(_stray)

sys.exit(check.finish())
