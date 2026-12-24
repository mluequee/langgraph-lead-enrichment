"""Free checks for eval/score_e2e_source_intake.py. Offline (e2e_offline guard, which tests itself). The synthetic
area of e2e_score_fixtures is loaded twice, a 14-lead sample is labelled two ways (scenario A: every computable gate
passes; scenario B: G4 and G5 fail), frozen with e2e_freeze, and run through src/e2e_run.py with the stub owner.
The scenarios are scored on a pre-B12 copy of that run (intake with no "flags" key, as the code before protocol B12
wrote it) and must give the numbers they gave before B12; the run itself (intake with "flags") is scored in the B12
section. Every number below was worked out by hand from the planted labels. Outputs go to a scratch folder under data/
(gitignored) and a temp folder; both are removed. Prints check names and counts only.

    python eval/test_score_e2e_source_intake.py
"""
import os
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: keys and network guard)

check = off.Checker()
for label, ok in off.self_test():
    check(label, ok)

import json                                       # noqa: E402

import openpyxl                                   # noqa: E402

import e2e_score_fixtures as sf                   # noqa: E402  (puts src/ on the path)
import e2e_common as ec                           # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import e2e_freeze as fz                           # noqa: E402
import e2e_run                                    # noqa: E402
import lead_state as ls                           # noqa: E402
import make_e2e_g6_review as g6                  # noqa: E402
import make_e2e_worksheet as mw                   # noqa: E402
import score_e2e_source_intake as sc              # noqa: E402

check("import: the scorer did not import Get Persons", "graph" not in sys.modules)

TMP = tempfile.mkdtemp(prefix="test_score_e2e_")
SD = fx.scratch_dir("score_e2e")
SAMPLE_ROLES = ["nd2", "k1", "at", "sh2", "brand", "ncA", "closed", "k3", "dup1", "deny", "nd1", "sh1", "k2", "ncB"]
Q, NQ, U = ec.L2_QUALIFIED, ec.L2_NOT_QUALIFIED, ec.L2_UNSURE
LABELS_A = {  # role: (L1, evidence, L2, reason, undecided test)
    "k1": ("yes", "own site", Q, None, None),
    "k2": ("yes", "own site", NQ, "NOT_BARBERSHOP", None),
    "k3": ("unsure", None, U, "UNSURE", "Operating"),
    "at": ("yes", "listing", NQ, "NOT_INDEPENDENT", None),
    "deny": ("yes", "listing", NQ, "NOT_INDEPENDENT", None),
    "closed": ("no", "listing", NQ, "NOT_OPERATING", None),
    "brand": ("yes", "own site", NQ, "NOT_INDEPENDENT", None),
    "sh1": ("yes", "own site", NQ, "NO_STOREFRONT", None),
    "sh2": ("yes", "own site", U, "UNSURE", "Storefront"),
    "dup1": ("yes", "sign photo", NQ, "DUPLICATE_ADDRESS", None),
    "nd1": ("yes", "own site", Q, None, None),
    "nd2": ("no", "listing", NQ, "NOT_OPERATING", None),
    "ncA": ("yes", "social post", Q, None, None),
    "ncB": ("yes", "social post", Q, None, None),
}
LABELS_B = {**LABELS_A,
            "brand": ("yes", "own site", Q, None, None),
            "sh1": ("no", "listing", NQ, "NO_STOREFRONT", None),
            "sh2": ("no", "listing", U, "UNSURE", "Storefront"),
            "dup1": ("no", "listing", NQ, "DUPLICATE_ADDRESS", None)}
C = {n: i + 1 for i, n in enumerate(ec.WORKSHEET_COLUMNS)}


def run_scorer(*argv):
    return off.captured(lambda: sc.main(list(argv)))


try:
    D = os.path.join(TMP, "area")
    area, _t, exc = off.captured(lambda: sf.build_area(D, TMP))
    check("setup: the synthetic area loaded twice (exit 0 both)",
          exc is None and [s["exit"] for s in area["summaries"]] == [0, 0])
    DB, LIT = area["db"], area["literal"]
    SKEYS = [sf.KEY[r] for r in SAMPLE_ROLES]
    sample = {"area": sf.AREA, "seed": ec.CHARLOTTE_SEED, "k": ec.SAMPLE_K, "release": sf.RELEASE,
              "frame_size": len(sf.ALL_KEYS), "frame_sha256": e2e_db.frame_sha256(sf.ALL_KEYS),
              "drawn": len(SKEYS), "sample_sha256": ec.sample_sha256(SKEYS), "keys": SKEYS}

    # The graph run (stub owner) over the sample keys, and a partial run over 3 of them.
    kf = os.path.join(TMP, "keys.txt")
    with open(kf, "w", encoding="utf-8") as f:
        f.write("\n".join(SKEYS) + "\n")
    rc, out, exc = off.captured(lambda: e2e_run.main(["--area", sf.AREA, "--keys-file", kf, "--graph-run-id",
                                                      "gr-score"], data_dir=D))
    check("setup: e2e_run (stub owner) wrote graph_results for the 14 sample leads", exc is None and rc == 0
          and "graph_results rows written 14" in out)
    kf3 = os.path.join(TMP, "keys3.txt")
    with open(kf3, "w", encoding="utf-8") as f:
        f.write("\n".join(SKEYS[:3]) + "\n")
    rc, out, exc = off.captured(lambda: e2e_run.main(["--area", sf.AREA, "--keys-file", kf3, "--graph-run-id",
                                                      "gr-partial"], data_dir=D))
    check("setup: a partial graph run over 3 sample leads", exc is None and rc == 0)

    # A pre-B12 copy of gr-score, "gr-pre": what the code before protocol B12 wrote (every fired rule a skip reason
    # in the fixed order, no "flags" key). The scenario checks below score it and must give the numbers they gave
    # before B12; the B12 run gr-score is checked in its own section.
    def pre_b12(intake):
        codes = [c for c in ls.INTAKE_REASONS if c in intake["reasons"] or c in intake["flags"]]
        return {"decision": "skip" if codes else "keep", "reasons": codes}

    cx = sqlite3.connect(DB)
    n_pre = 0
    for lk, st_, ro, ij, ss, cc, fa in cx.execute(
            "SELECT lead_key, status, route, intake_json, stage_status_json, code_commit, finished_at "
            "FROM graph_results WHERE graph_run_id = 'gr-score'").fetchall():
        old = pre_b12(json.loads(ij))
        cx.execute("INSERT INTO graph_results(graph_run_id, lead_key, status, route, intake_json, reason_codes_json, "
                   "stage_status_json, code_commit, finished_at) VALUES ('gr-pre', ?, ?, ?, ?, ?, ?, ?, ?)",
                   (lk, st_, ro, e2e_db.canonical_json(old), e2e_db.canonical_json(old["reasons"]), ss, cc, fa))
        n_pre += 1
    cx.commit()
    cx.close()
    check("setup: gr-pre holds 14 pre-B12 rows (no flags key)", n_pre == 14)

    def scenario(name, labels):
        """A folder with sample.json, a labelled worksheet and FREEZE.txt (written by e2e_freeze --freeze)."""
        d = os.path.join(SD, name)
        os.makedirs(d)
        sp = os.path.join(d, "sample.json")
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(sample, f)
        ws = os.path.join(d, "worksheet.xlsx")
        conn = ec.open_db_ro(DB)
        try:
            mw.build(conn, sample, ws)
        finally:
            conn.close()
        wb = openpyxl.load_workbook(ws)
        sh = wb[ec.LABEL_SHEET]
        for i, role in enumerate(SAMPLE_ROLES, 2):
            l1, ev, l2, code, test = labels[role]
            for col, v in (("L1 operating", l1), ("L1 evidence type", ev), ("L2 qualified", l2),
                           ("L2 reason code", code), ("L2 undecided test", test)):
                sh.cell(row=i, column=C[col], value=v)
        wb.save(ws)
        fzp = os.path.join(d, "FREEZE.txt")
        rc, out, exc = off.captured(lambda: fz.main(["--freeze", "--area", "charlotte_dev", "--worksheet", ws,
                                                     "--sample", sp, "--freeze-file", fzp]))
        return {"dir": d, "sample": sp, "ws": ws, "freeze": fzp, "frozen": rc == 0}

    def args(sc_, out, graph_run="gr-pre", db=None, lit=None, g6res=None, g6book=None):
        return ["--area", "charlotte_dev", "--graph-run", graph_run, "--parquet", lit or LIT, "--db", db or DB,
                "--sample", sc_["sample"], "--worksheet", sc_["ws"], "--freeze-file", sc_["freeze"],
                "--g6-result", g6res or os.path.join(sc_["dir"], "G6_RESULT.txt"),
                "--g6-review", g6book or os.path.join(sc_["dir"], "g6_review.xlsx"),
                "--out-dir", os.path.join(SD, "out", out)]

    A = scenario("A", LABELS_A)
    B = scenario("B", LABELS_B)
    check("setup: both scenarios froze (e2e_freeze --freeze exit 0)", A["frozen"] and B["frozen"])

    # ======================================================================== scenario A: every gate passes
    rc, out, exc = run_scorer(*args(A, "A"))
    check("A: exit 0 (every computable gate passes; G6 pending)", exc is None and rc == 0)
    out_a = out
    W = [
        ("frame counts by source", "frame: 18 leads   overture 18"),
        ("sample size", "sample: 14 leads"),
        ("L1 distribution", "L1: yes 11   no 2   unsure 1"),
        ("L2 distribution", "L2: qualified 4   not qualified 8   unsure 2"),
        ("qualified base rate over the sample (Wilson)",
         "qualified base rate (sample, unsure in the denominator): 4/14 = 28.6% (Wilson 95% 11.7%-54.6%)"),
        ("qualified base rate over kept leads (Wilson)",
         "qualified base rate (kept leads, unsure in the denominator): 4/7 = 57.1% (Wilson 95% 25.0%-84.2%)"),
        ("operating_status x L1: open", "  open                11/1/0"),
        ("operating_status x L1: temporarily_closed", "  temporarily_closed  0/0/1"),
        ("operating_status x L1: permanently_closed", "  permanently_closed  0/1/0"),
        ("G5: 11 of 13, unsure excluded and counted, PASS",
         "G5 source precision: L1 yes / (yes + no) = 11/13 = 84.6% (Wilson 95% 57.8%-95.7%)   unsure excluded 1   "
         "PASS (cut: observed >= 80%)"),
        ("intake keep / skip", "intake: keep 7   skip 7   no decision 0"),
        ("skips by reason", "skips by reason (a lead counts under each reason): INTAKE_AT_NAME 1   INTAKE_DENYLIST 1"
                            "   INTAKE_CLOSED 1   INTAKE_BRAND 1   INTAKE_SHARED_DOMAIN 2   INTAKE_DUPLICATE_ADDRESS 1"),
        ("skipped by L2", "skipped by L2: qualified 0   not qualified 6   unsure 1"),
        ("skipped by L1", "skipped by L1: yes 6   no 1   unsure 0"),
        ("G4 PASS with L2 unsure among skips", "G4 skipped leads with L2 qualified: 0   PASS   (L2 unsure among skips: 1)"),
        ("G4 Wilson upper bound for 0 of 6", "0/6   Wilson 95% upper bound 39.0%   (weak evidence"),
        ("rule closed", "  closed                        1   0/1/0            0/1/0              yes"),
        ("rule brand", "  brand                         1   0/1/0            1/0/0              yes"),
        ("rule shared domain", "  shared domain                 2   0/1/1            2/0/0              yes"),
        ("rule duplicate address", "  duplicate address             1   0/1/0            1/0/0              yes"),
        ("rule at-name/denylist", "  at-name/denylist              2   0/2/0            2/0/0              yes"),
        ("reason agreement", "primary reason 5 of 6   any reason 5 of 6"),
        ("G1 PASS", "  G1 PASS   second pass inserted 0   overture runs 2   duplicate groups 0/0/0"),
        ("G2 PASS", "  G2 PASS   frame 18 vs protocol-literal 18   sha256 equal True"),
        ("G3 PASS", "  G3 PASS   field-evidence failures 0"),
        ("G4 / G5 in the gate table", "  G4 PASS\n  G5 PASS"),
        ("G6 PENDING without a result file", "  G6 PENDING"),
        ("G7 by test", "  G7 by test: eval/test_option_c.py"),
        ("final line", "RESULT PASS: every computable gate passes   not computed: G6 PENDING, G7 by test"),
    ]
    for label, want in W:
        check(f"A: {label}", want in out)
    outA = os.path.join(SD, "out", "A")
    rows = open(os.path.join(outA, "rows.csv"), encoding="utf-8").read().splitlines()
    check("A: rows.csv has a header and 14 rows in draw order, lead keys allowed there",
          len(rows) == 15 and [r.split(",")[0] for r in rows[1:]] == SKEYS)
    rtxt = "\n".join(rows) + open(os.path.join(outA, "summary.json"), encoding="utf-8").read()
    check("A: row-level output holds no name", not any(n.lower() in rtxt.lower() for n in sf.NAMES))
    summ = json.load(open(os.path.join(outA, "summary.json"), encoding="utf-8"))
    check("A: summary.json gates", summ["gates"] == {"G1": "PASS", "G2": "PASS", "G3": "PASS", "G4": "PASS",
                                                     "G5": "PASS", "G6": "PENDING", "G7": "by test"})
    rc, out, exc = run_scorer(*args(A, "A"))
    check("A: a second score into the same folder is refused (exit 2), nothing overwritten",
          rc == 2 and "STOP" in out and len(open(os.path.join(outA, "rows.csv"), encoding="utf-8").read()
                                             .splitlines()) == 15)

    sha_a = ec.file_sha256(A["ws"])
    check("A: prints the first 12 hex of the worksheet sha256, never the whole hash",
          f"worksheet file sha256 {sha_a[:12]}\n" in out_a and sha_a not in out_a)
    check("A: a version 1 FREEZE.txt gives no label-change line", "post-hoc" not in out_a and "labels changed" not in out_a)

    # ======================================================================== version 2 files (B11(d))
    ws2, fz2 = os.path.join(A["dir"], "worksheet_v2.xlsx"), os.path.join(A["dir"], "FREEZE_v2.txt")
    wb = openpyxl.load_workbook(A["ws"])
    for role, col, v in (("k3", "L1 operating", "yes"), ("k3", "L1 evidence type", "booking platform"),
                         ("k2", "L2 qualified", Q), ("k2", "L2 reason code", None)):
        wb[ec.LABEL_SHEET].cell(row=SAMPLE_ROLES.index(role) + 2, column=C[col]).value = v
    wb.save(ws2)
    rc, out, exc = off.captured(lambda: fz.main(["--freeze", "--area", "charlotte_dev", "--worksheet", ws2, "--sample",
                                                 A["sample"], "--v1-worksheet", A["ws"], "--v1-freeze-file",
                                                 A["freeze"]]))
    check("v2 setup: FREEZE_v2.txt written", rc == 0 and os.path.isfile(fz2))
    V2 = {**A, "ws": ws2, "freeze": fz2}
    rc, out, exc = run_scorer(*args(V2, "A_v2"))
    sha2 = ec.file_sha256(ws2)
    check("v2: the scorer runs through --worksheet and --freeze-file (exit 0)", exc is None and rc == 0)
    check("v2: prints the v2 worksheet's first 12 hex", f"worksheet file sha256 {sha2[:12]}\n" in out)
    check("v2: prints the label changes and the notice",
          "labels changed from version 1: L1 1   L2 1   post-hoc, not blind (B11(d))" in out)
    check("v2: scores the v2 labels", "L1: yes 12   no 2   unsure 0" in out
          and "L2: qualified 5   not qualified 7   unsure 2" in out)
    rc, out, exc = run_scorer(*args({**A, "freeze": fz2}, "A_mix"))
    check("v2: the v1 worksheet with FREEZE_v2.txt stops (exit 2)", rc == 2 and "does not match" in out)
    bad2 = os.path.join(A["dir"], "FREEZE_v2_bad.txt")
    with open(bad2, "w", encoding="utf-8") as f:
        f.write(open(fz2, encoding="utf-8").read().replace("l1_changed: 1", "l1_changed: one"))
    rc, out, exc = run_scorer(*args({**V2, "freeze": bad2}, "A_bad"))
    check("v2: a label-change count that is not a number stops (exit 2)", rc == 2 and "STOP" in out)

    # ======================================================================== scenario B: G4 and G5 fail
    rc, out, exc = run_scorer(*args(B, "B"))
    check("B: exit 1", rc == 1)
    for label, want in [
        ("L1 distribution", "L1: yes 8   no 5   unsure 1"),
        ("G5 FAIL at 8 of 13", "G5 source precision: L1 yes / (yes + no) = 8/13 = 61.5%"),
        ("G5 FAIL line", "unsure excluded 1   FAIL (cut: observed >= 80%)"),
        ("skipped by L2", "skipped by L2: qualified 1   not qualified 5   unsure 1"),
        ("G4 FAIL", "G4 skipped leads with L2 qualified: 1   FAIL   (L2 unsure among skips: 1)"),
        ("brand not B8 eligible", "  brand                         1   1/0/0            1/0/0              no"),
        ("closed still eligible", "  closed                        1   0/1/0            0/1/0              yes"),
        ("reason agreement over 5", "primary reason 4 of 5   any reason 4 of 5"),
        ("final line", "RESULT FAIL: G4, G5   not computed: G6 PENDING, G7 by test"),
    ]:
        check(f"B: {label}", want in out)

    # ======================================================================== the B12 run (intake has "flags")
    # gr-score was made by the current code: only closed and brand skip; at, deny, sh1, sh2 and dup1 are flagged and
    # kept. G4 is never PASS or FAIL for such a run (B12(d)) and is left out of the failure list.
    G4_B12 = "not computed under B12(d), recorded as FAIL"
    check("B12: the scorer's G4 text is the protocol's", sc.G4_B12 == G4_B12)
    rc, out, exc = run_scorer(*args(A, "A_b12", graph_run="gr-score"))
    check("B12 A: exit 0 (G4 not computed, every other computable gate passes)", exc is None and rc == 0)
    for label, want in [
        ("intake keep / skip", "intake: keep 12   skip 2   no decision 0"),
        ("qualified base rate over kept leads",
         "qualified base rate (kept leads, unsure in the denominator): 4/12 = 33.3%"),
        ("skips by reason: real skips only", "skips by reason (a lead counts under each reason): INTAKE_CLOSED 1   "
                                             "INTAKE_BRAND 1\n"),
        ("skips by primary reason", "skips by primary reason: INTAKE_CLOSED 1   INTAKE_BRAND 1\n"),
        ("skipped by L2", "skipped by L2: qualified 0   not qualified 2   unsure 0"),
        ("G4 line says not computed", f"G4 skipped leads with L2 qualified: 0   {G4_B12}   (L2 unsure among skips: 0)"),
        ("rule shared domain counted from flags", "  shared domain                 2   0/1/1            2/0/0"),
        ("rule duplicate address counted from flags", "  duplicate address             1   0/1/0            1/0/0"),
        ("rule at-name/denylist counted from flags", "  at-name/denylist              2   0/2/0            2/0/0"),
        ("rule closed counted from reasons", "  closed                        1   0/1/0            0/1/0"),
        ("reason agreement over the 2 real skips", "primary reason 2 of 2   any reason 2 of 2"),
        ("G4 in the gate table", f"  G4 {G4_B12}\n  G5 PASS"),
        ("final line", f"RESULT PASS: every computable gate passes   not computed: G4 {G4_B12}, G6 PENDING, "
                       "G7 by test"),
    ]:
        check(f"B12 A: {label}", want in out)
    check("B12 A: G4 never printed as PASS or FAIL", "  G4 PASS" not in out and "  G4 FAIL" not in out
          and "qualified: 0   PASS" not in out)
    summ = json.load(open(os.path.join(SD, "out", "A_b12", "summary.json"), encoding="utf-8"))
    check("B12 A: summary.json records G4 as not computed", summ["gates"]["G4"] == G4_B12)
    rc, out, exc = run_scorer(*args(B, "B_b12", graph_run="gr-score"))
    check("B12 B: exit 1 on G5 only; G4 (one qualified skip) is not in the failure list",
          rc == 1 and f"RESULT FAIL: G5   not computed: G4 {G4_B12}, G6 PENDING, G7 by test" in out
          and f"G4 skipped leads with L2 qualified: 1   {G4_B12}" in out)
    check("pre-B12 run: G4 still PASS or FAIL (A and B above), never the B12 text",
          G4_B12 not in out_a)

    # ======================================================================== pure gate functions
    check("G5 cut: exactly 80% passes, 79% fails, n=0 fails",
          sc.g5({"yes": 8, "no": 2, "unsure": 5})["pass"] and sc.g5({"yes": 4, "no": 1, "unsure": 0})["pass"]
          and not sc.g5({"yes": 79, "no": 21, "unsure": 0})["pass"]
          and not sc.g5({"yes": 0, "no": 0, "unsure": 3})["pass"])
    check("G5: unsure never in the denominator", sc.g5({"yes": 8, "no": 2, "unsure": 40})["n"] == 10)
    check("G4: unsure skips do not fail it and are not decided",
          sc.g4({Q: 0, NQ: 3, U: 2}) == {"qualified": 0, "decided": 3, "unsure": 2, "pass": True}
          and not sc.g4({Q: 1, NQ: 0, U: 0})["pass"])
    check("g4_gate: B12 run -> not computed whatever the count; pre-B12 run -> PASS / FAIL",
          sc.g4_gate({"b12": True, "g4": {"pass": True}}) == sc.G4_B12
          and sc.g4_gate({"b12": True, "g4": {"pass": False}}) == sc.G4_B12
          and sc.g4_gate({"b12": False, "g4": {"pass": True}}) == "PASS"
          and sc.g4_gate({"b12": False, "g4": {"pass": False}}) == "FAIL")
    _lab = {"x": {sc.L1: "yes", sc.L2: Q, sc.REASON: None}, "y": {sc.L1: "yes", sc.L2: NQ, sc.REASON: "NOT_OPERATING"}}
    _att = {"x": {}, "y": {}}
    _old = {"x": {"intake": {"decision": "skip", "reasons": [ls.INTAKE_SHARED_DOMAIN]}},
            "y": {"intake": {"decision": "skip", "reasons": [ls.INTAKE_CLOSED]}}}
    _new = {"x": {"intake": {"decision": "keep", "reasons": [], "flags": [ls.INTAKE_SHARED_DOMAIN]}},
            "y": {"intake": {"decision": "skip", "reasons": [ls.INTAKE_CLOSED], "flags": []}}}
    so, sn = sc.score(["x", "y"], _lab, _old, _att), sc.score(["x", "y"], _lab, _new, _att)
    _rule = {r["rule"]: r for r in so["rules"]}, {r["rule"]: r for r in sn["rules"]}
    check("score: an old-format intake (no flags key) is read as before: 2 skips, G4 fails, not a B12 run",
          so["skipped"] == 2 and so["g4"]["qualified"] == 1 and not so["b12"])
    check("score: a flags intake: 1 skip, the flagged lead kept, a B12 run",
          sn["skipped"] == 1 and sn["kept"] == 1 and sn["g4"]["qualified"] == 0 and sn["b12"])
    check("score: the candidate rule counts a code in reasons (old) or in flags (new) alike",
          _rule[0]["shared domain"]["flagged"] == _rule[1]["shared domain"]["flagged"] == 1
          and not _rule[0]["shared domain"]["b8_eligible"] and not _rule[1]["shared domain"]["b8_eligible"])

    # ======================================================================== G6 states
    gb = os.path.join(A["dir"], "g6_review.xlsx")
    rc, out, exc = off.captured(lambda: g6.main(["--build", "--area", "charlotte_dev", "--db", DB, "--review-dir",
                                                 area["review_dir"], "--file", gb]))
    check("G6 setup: review workbook built", rc == 0)
    CC = {n: i + 1 for i, n in enumerate(g6.COLUMNS)}

    def g6_result(name, answers):
        book = os.path.join(SD, f"g6_{name}.xlsx")
        wb = openpyxl.load_workbook(gb)
        for r, v in answers.items():
            wb[g6.SHEET].cell(row=r, column=CC[g6.ANSWER_COL], value=v)
        wb.save(book)
        res = os.path.join(SD, f"G6_{name}.txt")
        off.captured(lambda: g6.main(["--summarize", "--area", "charlotte_dev", "--file", book, "--result", res]))
        return book, res

    book, res = g6_result("pass", {2: "yes", 4: "no", 6: "yes"})
    rc, out, exc = run_scorer(*args(A, "g6pass", g6res=res, g6book=book))
    check("G6 PASS from the result file (missed merges reported), exit 0",
          rc == 0 and "  G6 PASS   missed merges 1" in out and "RESULT PASS: every computable gate passes   "
                                                                  "not computed: G7 by test" in out)
    book, res = g6_result("fail", {2: "no", 4: "no", 6: "no"})
    rc, out, exc = run_scorer(*args(A, "g6fail", g6res=res, g6book=book))
    check("G6 FAIL on a false merge: exit 1", rc == 1 and "  G6 FAIL" in out and "RESULT FAIL: G6" in out)
    book, res = g6_result("open", {2: "yes", 4: "unsure", 6: "no"})
    rc, out, exc = run_scorer(*args(A, "g6open", g6res=res, g6book=book))
    check("G6 OPEN on an unsure set: not computed, exit 0",
          rc == 0 and "  G6 OPEN" in out and "not computed: G6 OPEN, G7 by test" in out)
    fake = os.path.join(SD, "G6_unanswered.txt")
    txt = open(os.path.join(SD, "G6_pass.txt"), encoding="utf-8").read().replace("unanswered: 0", "unanswered: 1")
    open(fake, "w", encoding="utf-8").write(txt)
    rc, out, exc = run_scorer(*args(A, "g6un", g6res=fake, g6book=os.path.join(SD, "g6_pass.xlsx")))
    check("G6 OPEN when the result records an unanswered set", rc == 0 and "  G6 OPEN" in out)
    stale = os.path.join(SD, "g6_stale.xlsx")
    shutil.copyfile(os.path.join(SD, "g6_pass.xlsx"), stale)
    open(stale, "ab").write(b" ")
    rc, out, exc = run_scorer(*args(A, "g6stale", g6res=os.path.join(SD, "G6_pass.txt"), g6book=stale))
    check("G6: a review workbook changed after its result stops (exit 2)", rc == 2 and "STOP" in out)

    # ======================================================================== hard stops, in order
    def copy_scenario(src, name):
        d = os.path.join(SD, name)
        shutil.copytree(src["dir"], d)
        return {"dir": d, "sample": os.path.join(d, "sample.json"), "ws": os.path.join(d, "worksheet.xlsx"),
                "freeze": os.path.join(d, "FREEZE.txt")}

    calls = []
    real_loader = fz.load_label_rows

    def tripwire(src):
        calls.append(1)
        raise RuntimeError("a worksheet row was read")

    garbage = copy_scenario(A, "garbage")
    open(garbage["ws"], "wb").write(b"this is not a workbook; opening it as xlsx would raise\n")
    fz.load_label_rows = tripwire
    try:
        rc, out, exc = run_scorer(*args(garbage, "garbage"))
        check("(a) worksheet hash mismatch: stop (exit 2) before any row is read (a file that raises if opened; "
              "the row reader was never called)",
              rc == 2 and "worksheet sha256 does not match FREEZE.txt. No row was read." in out and calls == [])
        rc, out, exc = run_scorer(*args(A, "tripwire"))
        check("(control) with matching hashes the row reader IS called (so the tripwire is live)",
              rc == 2 and calls == [1])
    finally:
        fz.load_label_rows = real_loader
    calls.clear()
    onebyte = copy_scenario(A, "onebyte")
    b = bytearray(open(onebyte["ws"], "rb").read())
    b[len(b) // 2] ^= 0x01
    open(onebyte["ws"], "wb").write(bytes(b))
    rc, out, exc = run_scorer(*args(onebyte, "onebyte"))
    check("(a) a one-byte change to the worksheet after the freeze is refused (exit 2)",
          rc == 2 and "worksheet sha256 does not match" in out and not os.path.exists(os.path.join(SD, "out",
                                                                                                    "onebyte")))
    smp = copy_scenario(A, "samplebyte")
    open(smp["sample"], "ab").write(b" ")
    rc, out, exc = run_scorer(*args(smp, "samplebyte"))
    check("(a) a one-byte change to sample.json is refused (exit 2)",
          rc == 2 and "sample.json sha256 does not match FREEZE.txt" in out)
    nofz = copy_scenario(A, "nofreeze")
    os.remove(nofz["freeze"])
    rc, out, exc = run_scorer(*args(nofz, "nofreeze"))
    check("(a) no FREEZE.txt: stop (exit 2)", rc == 2 and "FREEZE.txt not found" in out)
    sh = copy_scenario(A, "selfhash")
    s2 = dict(sample, keys=list(reversed(SKEYS)))
    open(sh["sample"], "w", encoding="utf-8").write(json.dumps(s2))
    fr = open(sh["freeze"], encoding="utf-8").read()
    old = fz.read_freeze(sh["freeze"])["sample_json_sha256"]
    open(sh["freeze"], "w", encoding="utf-8").write(fr.replace(old, ec.file_sha256(sh["sample"])))
    rc, out, exc = run_scorer(*args(sh, "selfhash"))
    check("(b) a sample.json that fails its own sample_sha256 stops (exit 2), even when FREEZE.txt agrees",
          rc == 2 and "sample.json does not match its own sample_sha256" in out)
    dbx = os.path.join(TMP, "frame_changed.db")
    shutil.copyfile(DB, dbx)
    cx = sqlite3.connect(dbx)
    cx.execute("DELETE FROM frame_members WHERE run_id = ? AND lead_key = ?", (sf.RUN_IDS[1], sf.KEY["ncC"]))
    cx.commit()
    cx.close()
    rc, out, exc = run_scorer(*args(A, "framechanged", db=dbx))
    check("(b) the database frame hash differs from sample.json's: stop (exit 2)",
          rc == 2 and "database frame hash does not match" in out)
    rc, out, exc = run_scorer(*args(A, "partial", graph_run="gr-partial"))
    check("(d) a graph run without rows for every sample key: stop (exit 2), count of missing leads only",
          rc == 2 and "11 sample lead(s) have no graph_results row" in out)
    rc, out, exc = run_scorer(*args(A, "absentrun", graph_run="gr-absent"))
    check("(d) an unknown graph run id: stop (exit 2)", rc == 2 and "14 sample lead(s)" in out)
    rc, out, exc = run_scorer(*args(A, "badid", graph_run="../x"))
    check("a graph run id with a path in it is refused (exit 2)", rc == 2 and "STOP" in out)
    argv = args(A, "x")
    argv[argv.index("--out-dir") + 1] = os.path.join(ec.ROOT, "eval", "_score_test_out")
    rc, out, exc = run_scorer(*argv)
    check("an output folder that is not git-ignored is refused (exit 2), nothing written",
          rc == 2 and not os.path.exists(os.path.join(ec.ROOT, "eval", "_score_test_out")))
    argv = args(A, "y")
    argv[1] = "nashville_holdout"
    rc, out, exc = run_scorer(*argv)
    check("any other area is refused (exit 2)", rc == 2 and "STOP" in out)

    # ======================================================================== gates that fail on the data
    dbg1 = os.path.join(TMP, "one_run.db")
    shutil.copyfile(DB, dbg1)
    cx = sqlite3.connect(dbg1)
    cx.execute("DELETE FROM source_runs WHERE run_id = ?", (sf.RUN_IDS[1],))
    cx.commit()
    cx.close()
    rc, out, exc = run_scorer(*args(A, "g1fail", db=dbg1))
    check("G1 FAIL with one overture run (recomputed by g1_report): exit 1",
          rc == 1 and "  G1 FAIL   second pass inserted n/a   overture runs 1" in out and "RESULT FAIL: G1" in out)
    lit2 = sf.write_literal(os.path.join(TMP, "literal_short.parquet"), drop=("ncC",))
    rc, out, exc = run_scorer(*args(A, "g2fail", lit=lit2))
    check("G2 FAIL when the protocol-literal frame lacks a key: exit 1",
          rc == 1 and "  G2 FAIL   frame 18 vs protocol-literal 17   sha256 equal False" in out)
    rc, out, exc = run_scorer(*args(A, "g2missing", lit=os.path.join(TMP, "absent.parquet")))
    check("G2: a missing parquet stops (exit 2)", rc == 2 and "STOP" in out)
    dbg3 = os.path.join(TMP, "evidence.db")
    shutil.copyfile(DB, dbg3)
    cx = sqlite3.connect(dbg3)
    cx.execute("UPDATE lead_fields SET source_text = '{}' WHERE lead_key = ? AND field = 'phone'", (sf.KEY["k1"],))
    cx.commit()
    cx.close()
    rc, out, exc = run_scorer(*args(A, "g3fail", db=dbg3))
    check("G3 FAIL with one field-evidence failure: exit 1", rc == 1 and "  G3 FAIL   field-evidence failures 1" in out)

    everything = "\n".join(off.OUT)
    check("the planted name never appears in captured stdout or stderr", sf.PLANTED.lower() not in everything.lower())
    check("no invented name or coined word in any captured output",
          not any(n.lower() in everything.lower() for n in sf.NAMES))
    check("no lead key and no Place ID in any captured output",
          "ovt:" not in everything and "sc-" not in everything and sf.DENY not in everything)
finally:
    shutil.rmtree(TMP, ignore_errors=True)
    fx.cleanup(SD)
    shutil.rmtree(os.path.join(ec.ROOT, "eval", "_score_test_out"), ignore_errors=True)  # only if a refusal failed

sys.exit(check.finish())
