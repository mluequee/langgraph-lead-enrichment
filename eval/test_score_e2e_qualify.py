"""Free checks for eval/score_e2e_qualify.py (protocol Appendix C, C13, C19(e), C23). Offline (e2e_offline guard, which tests itself).

    python eval/test_score_e2e_qualify.py

A synthetic area of 47 invented leads (e2e_fixtures), 45 of them the sample, labelled 19 qualified, 21 not qualified and
5 unsure like the version 2 worksheet, so no constant of the scorer is replaced. The version 1 and 2 worksheets are built
and frozen with the real tools. Graph runs are written with e2e_db.write_graph_result from the plan below; every expected
number was worked out by hand from it. One stub run and one live run with a dead transport go through src/e2e_run.py, to
hold the hand-made rows against the real stored shape. The database is in a temp folder, the outputs in a new
data/_test_ folder (gitignored); both are removed. Prints check names and counts only.

Mutation checks: a changed copy of the scorer's source runs a named scenario, which must then fail, and a control
scenario, which must still run to a result.
"""
import csv
import json
import os
import re
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: keys and network guard)

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

import openpyxl                                   # noqa: E402

import e2e_fixtures as fx                         # noqa: E402  (puts src/ on the path)
import e2e_common as ec                           # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_freeze as fz                           # noqa: E402
import e2e_run                                    # noqa: E402
import lead_state as ls                           # noqa: E402
import make_e2e_worksheet as mw                   # noqa: E402
import page_fetch                                 # noqa: E402
import score_e2e_qualify as sq                    # noqa: E402

TMP = tempfile.mkdtemp(prefix="test_score_qualify_")
SD = fx.scratch_dir("score_e2e_qualify")
OUT = os.path.join(SD, "score_qualify")
SPECS = [fx.spec(i, website=f"https://{fx.COINED[i % len(fx.COINED)].lower()}{i}.com") for i in range(47)]
KEY = ["ovt:" + s["id"] for s in SPECS]
ORDER = [*range(44, -1, -2), *range(43, -1, -2)]           # a draw order that is not the sorted one
SKEYS = [KEY[i] for i in ORDER]
Q, NQ, U = ec.L2_QUALIFIED, ec.L2_NOT_QUALIFIED, ec.L2_UNSURE
QUOTE = "Our barbers are here six days a week"
PAGE = "https://shown.example/"
MODEL = "claude-sonnet-5"
TESTS = ls.QUALIFY_TESTS

# ------------------------------------------------------------------------------------------------ the plan
# lead        truth (L2)               system
# 0-11        qualified                qualified
# 12, 14      qualified                unsure, operating
# 13          qualified                open_not_proven
# 15          qualified                unsure, barbershop (no website)
# 16          qualified                qualify timeout
# 17          qualified                not_qualified, NOT_OPERATING
# 18          qualified                intake skip, INTAKE_CLOSED
# 19-21       not qualified            qualified
# 22-28       not qualified            not_qualified, the same reason code
# 29          DUPLICATE_ADDRESS        not_qualified, NOT_INDEPENDENT
# 30          NOT_INDEPENDENT          intake skip, INTAKE_BRAND (the same code under Appendix A)
# 31          NO_STOREFRONT            intake skip, INTAKE_CLOSED (another code)
# 32          not qualified            unsure, home page not read
# 33          not qualified            unsure, the model call failed, cost unknown
# 34, 35      not qualified            unsure: platform website; no website
# 36, 37      not qualified            open_not_proven; truth NOT_OPERATING and NO_STOREFRONT
# 38          not qualified            unsure, independent
# 39          DUPLICATE_ADDRESS        qualify error
# 40          unsure                   qualified
# 41          unsure                   not_qualified
# 42          unsure                   open_not_proven
# 43, 44      unsure                   unsure, operating, storefront
TRUTH_CODES = {**dict.fromkeys(range(19, 40), "NOT_OPERATING"), 22: "NOT_BARBERSHOP", 23: "NOT_BARBERSHOP",
               24: "NO_STOREFRONT", 25: "NO_STOREFRONT", 26: "NOT_INDEPENDENT", 27: "NOT_INDEPENDENT",
               29: "DUPLICATE_ADDRESS", 30: "NOT_INDEPENDENT", 31: "NO_STOREFRONT", 37: "NO_STOREFRONT",
               39: "DUPLICATE_ADDRESS"}


def truth(i):
    """(L2, reason code, undecided test)"""
    if i < 19:
        return Q, None, None
    return (NQ, TRUTH_CODES[i], None) if i < 40 else (U, "UNSURE", "Operating")


FAIL_TEST = dict(zip(("NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING"), TESTS))


def page(kind="home", outcome="read", detail="", matches=True):
    return {"page_id": "p1" if kind == "home" else "p2", "kind": kind, "url": PAGE, "final_url": PAGE, "outcome": outcome,
            "detail": detail, "retrieved_at": "2026-12-23", "sha256": None, "matches_lead": matches}


def result(decision, code=None, undecided=None, **change):
    """A stored qualify result (qualify_stage.to_result's shape)."""
    if decision == "qualified":
        tests = dict.fromkeys(TESTS, "pass")
    elif decision == "not_qualified":
        tests = {t: "fail" if t == FAIL_TEST[code] else "undecided" for t in TESTS}
    elif decision == "open_not_proven":
        tests = {t: "undecided" if t == "operating" else "pass" for t in TESTS}
    else:
        tests = {t: "pass" if TESTS.index(t) < TESTS.index(undecided) else "undecided" for t in TESTS}
    operating = {"qualified": "confirmed_open", "open_not_proven": "no_closing_signs"}.get(
        decision, "closed" if code == "NOT_OPERATING" else "unclear")
    r = {"decision": decision, "reason_code": "UNSURE" if undecided else code, "unsure_test": undecided,
         "evidence": [{"url": PAGE, "retrieved_at": "2026-12-23", "source_text": f"Hi. {QUOTE}. Bye.", "test": t,
                       "claim": "SHOP_TEAM", "quote": QUOTE} for t in TESTS if tests[t] != "undecided"],
         "tests": {t: {"result": tests[t], "note": "quote"} for t in TESTS}, "operating": operating,
         "site": "own", "reads": [page()], "chars_cut": 0, "read_failed": False, "model_error": None,
         "usage": {"model": MODEL, "input_tokens": 9000, "output_tokens": 1500, "usd": 0.03,
                   "prompt_version": "qualify-1"}, "address_differs": False, "dropped": {}, "dropped_claims": []}
    return {**r, **change}


NO_CALL = {"model": None, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "prompt_version": "qualify-1"}
NO_COST = {"model": None, "input_tokens": None, "output_tokens": None, "usd": None, "prompt_version": "qualify-1"}


def unsure(test, **change):
    return result("unsure", undecided=test, **change)


def not_proven(**change):
    return result("open_not_proven", "OPEN_NOT_PROVEN", **change)


def keep(q, stage="ok", flags=()):
    return {"intake": {"decision": "keep", "reasons": [], "flags": list(flags)}, "qualify": q,
            "stage_status": {"intake": "ok", "qualify": stage}, "status": "ok", "route": None}


def skip(code):
    return {"intake": {"decision": "skip", "reasons": [code], "flags": []}, "qualify": None,
            "stage_status": {"intake": "ok", "qualify": "skipped"}, "status": "ok", "route": None}


def baseline():
    """{lead number: row} of the plan."""
    rows = {i: keep(result("qualified")) for i in (*range(12), 19, 20, 21, 40)}
    rows.update({i: keep(result("not_qualified", TRUTH_CODES[i])) for i in range(22, 29)})
    rows.update({i: keep(unsure("operating")) for i in (12, 14, 43)})
    rows.update({i: keep(not_proven()) for i in (13, 36, 37, 42)})
    none = {"site": "none", "reads": [], "usage": NO_CALL, "address_differs": None}
    rows.update({
        15: keep(unsure("barbershop", **none)), 16: keep(None, "timeout"),
        17: keep(result("not_qualified", "NOT_OPERATING")), 18: skip(ls.INTAKE_CLOSED),
        29: keep(result("not_qualified", "NOT_INDEPENDENT"), flags=[ls.INTAKE_DUPLICATE_ADDRESS]),
        30: skip(ls.INTAKE_BRAND), 31: skip(ls.INTAKE_CLOSED),
        32: keep(unsure("barbershop", reads=[page(outcome="failed", detail="no_response", matches=None)],
                        read_failed=True, usage=NO_CALL, address_differs=None)),
        33: keep(unsure("barbershop", read_failed=True, model_error="timeout", usage=NO_COST)),
        34: keep(unsure("barbershop", **{**none, "site": "not_permitted"})), 35: keep(unsure("barbershop", **none)),
        38: keep(unsure("independent")), 39: keep(None, "error", flags=[ls.INTAKE_DUPLICATE_ADDRESS]),
        41: keep(result("not_qualified", "NOT_BARBERSHOP")), 44: keep(unsure("storefront"))})
    for i in (0, 26):
        rows[i]["intake"]["flags"] = [ls.INTAKE_SHARED_DOMAIN]
    for i in (1, 2, 22, 40):
        rows[i]["qualify"]["address_differs"] = True
    rows[3]["qualify"]["chars_cut"] = 120
    rows[4]["qualify"]["dropped"] = {"quote": 2, "date": 1}
    rows[22]["qualify"]["dropped"] = {"quote": 1}
    return rows


def write_run(run_id, change=None, **states):
    """One graph run: the plan, changed by change(rows)."""
    rows = baseline()
    if change:
        change(rows)
    conn = e2e_db.connect(DB)
    try:
        with e2e_db.transaction(conn):
            for i, r in rows.items():
                e2e_db.write_graph_result(conn, run_id, {"lead_key": KEY[i], **r, **states}, own_transaction=False)
    finally:
        conn.close()


def file_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def tables(path):
    conn = e2e_db.connect(path)
    try:
        return e2e_db.schema_version(conn), [r[0] for r in conn.execute("SELECT sql FROM sqlite_master ORDER BY name")]
    finally:
        conn.close()


_n = [0]


def score(m, run_id, files=None, db=None, out=None, **replaced):
    """(exit code, text, output folder) of one scoring run of module m, each into a new folder."""
    _n[0] += 1
    f = files or V2
    out = out or os.path.join(OUT, f"r{_n[0]}")
    argv = {"--area": "charlotte_dev", "--graph-run": run_id, "--freeze-file": f["freeze"], "--worksheet": f["ws"],
            "--db": db or DB, "--sample": f["sample"], "--out-dir": out}
    argv.update({"--" + k.replace("_", "-"): v for k, v in replaced.items()})
    rc, text, _exc = off.captured(lambda: m.main([x for kv in argv.items() if kv[1] is not None for x in kv]))
    return rc, text, out


def write_keys(m, path, db=None, files=None, *more):
    f = files or V2
    return off.captured(lambda: m.main(["--area", "charlotte_dev", "--write-keys", path, "--db", db or DB, "--sample",
                                        f["sample"], "--freeze-file", f["freeze"], *more]))[:2]


class Tripwire:
    """Every worksheet read goes through e2e_freeze.load_label_rows: count them, and refuse when armed."""

    def __init__(self, refuse=True):
        self.refuse, self.calls = refuse, 0

    def __enter__(self):
        self.real = fz.load_label_rows
        fz.load_label_rows = self._read
        return self

    def _read(self, source):
        self.calls += 1
        if self.refuse:
            raise RuntimeError("a worksheet row was read")
        return self.real(source)

    def __exit__(self, *a):
        fz.load_label_rows = self.real


def stopped(rc_text_out, words):
    """A stop with these words and nothing written or reported."""
    rc, text, out = rc_text_out
    return rc == 2 and "STOP: " in text and words in text and "Q-G1" not in text and not os.path.exists(out)


SCENARIOS = {}


def scenario(name):
    def add(fn):
        SCENARIOS[name] = fn
        return fn
    return add


RECORDED = "phase 3 result as recorded, not rescored (tag e2e-phase3-recorded): Q-G1 FAIL, Q-G2 FAIL\n"


def not_gated(rc_text_out, g1="12 of 15", g2="12 of 19", g3=0, g4=0):
    """A scored run: exit 0, the four numbers, 'not gated (C23)' in place of each result, and no verdict of its own."""
    rc, text, _out = rc_text_out
    want = (f"\ngates:\n  Q-G1 not gated (C23)   {g1}\n  Q-G2 not gated (C23)   {g2}\n"
            f"  Q-G3 not gated (C23)   evidence failures {g3}\n"
            f"  Q-G4 not gated (C23)   qualified after a failed required read {g4}\n")
    return rc == 0 and want in text and RECORDED in text and not re.search("PASS|FAIL|RESULT", text.replace(RECORDED, ""))


# --------------------------------------------------------------------- scenarios: the numbers, not gated (C23)

@scenario("not gated: the four numbers of the plan, no verdict, exit 0")
def _(m):
    return not_gated(score(m, "base"))


@scenario("not gated: the phase 3 result is stated as recorded, both failures")
def _(m):
    return RECORDED in score(m, "base")[1]


@scenario("not gated: a low precision and a low recall give numbers and exit 0")
def _(m):
    out = score(m, "g1-under"), score(m, "g2-nine")
    return not_gated(out[0], "11 of 14", "11 of 19") and "11/14 = 78.6%" in out[0][1] \
        and not_gated(out[1], "9 of 11", "9 of 19") and "9/19 = 47.4%" in out[1][1]


@scenario("Q-G3: one evidence failure is counted")
def _(m):
    return not_gated(score(m, "g3-one"), g3=1)


@scenario("Q-G4: one lead called qualified after a failed read is counted, also on an unsure truth row")
def _(m):
    return not_gated(score(m, "g4-one"), g4=1)


@scenario("Q-G4: a linked page that answers 404 or 410 is no failed read")
def _(m):
    return not_gated(score(m, "g4-missing"))


@scenario("Q-G4: the count comes from the reads, not from the stored read_failed or a reason code")
def _(m):
    return m.score_qualify([KEY[0]], {KEY[0]: LABELS[KEY[0]]}, {KEY[0]: keep(result("qualified", read_failed=True))})["qg4"] == 0


@scenario("no qualified call at all: precision is n/a")
def _(m):
    out = score(m, "none")
    return not_gated(out, "0 of 0", "0 of 19") and "0/0 = n/a" in out[1]


# ------------------------------------------------------------------------------ scenarios: open_not_proven (C19(e))

@scenario("C19: open_not_proven counts as not qualified in precision and recall")
def _(m):
    def one(i, q):
        s = m.score_qualify([KEY[i]], {KEY[i]: LABELS[KEY[i]]}, {KEY[i]: keep(q)})
        return (s["qg1"]["correct"], s["qg1"]["n"]), (s["qg2"]["correct"], s["qg2"]["n"])
    return one(0, not_proven()) == ((0, 0), (0, 1)) and one(19, not_proven()) == ((0, 0), (0, 0)) \
        and one(0, result("qualified")) == ((1, 1), (1, 1))


@scenario("C19: relabelling every unsure lead moves neither precision nor recall")
def _(m):
    a, b = (m.score_qualify(SKEYS, LABELS, {k: keep(not_proven()) if swap and r["qualify"]
                                            and r["qualify"]["decision"] == "unsure" else r for k, r in RESULTS.items()})
            for swap in (False, True))
    return (a["qg1"], a["qg2"]) == (b["qg1"], b["qg2"]) and b["system"]["open_not_proven"] > a["system"]["open_not_proven"]


@scenario("C19: the open_not_proven line counts by truth label, the not-qualified ones by reason code")
def _(m):
    return m.score_qualify(SKEYS, LABELS, RESULTS)["open_not_proven"] == {
        "n": 4, "truth": {Q: 1, NQ: 2, U: 1}, "not_qualified_by_reason": {"NO_STOREFRONT": 1, "NOT_OPERATING": 1}}


@scenario("C19: it is no needs_review and no qualified shop called not_qualified")
def _(m):
    s = m.score_qualify([KEY[0]], {KEY[0]: LABELS[KEY[0]]}, {KEY[0]: keep(not_proven())})
    return s["system"] == {"qualified": 0, "not_qualified": 0, "needs_review": 0, "open_not_proven": 1} and s["lost"]["n"] == 0


@scenario("C9: which stored reads are failed required reads")
def _(m):
    want = [(("home", "read", ""), False), (("home", "failed", "no_response"), True), (("home", "failed", "http_404"), True),
            (("home", "missing", "http_410"), True), (("home", "failed", "robots"), True), (("home", "failed", "no_text"), True),
            (("home", "not_permitted", "off_domain"), False), (("contact", "read", ""), False),
            (("contact", "failed", "http_500"), True), (("contact", "failed", "robots"), True),
            (("contact", "missing", "http_404"), False), (("contact", "missing", "http_410"), False),
            (("contact", "missing", "http_403"), True)]
    return [m.failed_required_read(page(*a)) for a, _w in want] == [w for _a, w in want]


# ------------------------------------------------------------------------------------ scenarios: the system call

@scenario("system call: qualified, not_qualified, unsure and open_not_proven come from the stored decision")
def _(m):
    return [m.system_call(keep(q)) for q in (
        result("qualified"), result("not_qualified", "NOT_OPERATING"), unsure("operating"), not_proven())] \
        == ["qualified", "not_qualified", "needs_review", "open_not_proven"]


@scenario("system call: an intake skip is not_qualified")
def _(m):
    return m.system_call(skip(ls.INTAKE_BRAND)) == "not_qualified"


@scenario("system call: a qualify node error or timeout is needs_review")
def _(m):
    return [m.system_call(keep(None, s)) for s in ("error", "timeout")] == ["needs_review"] * 2


@scenario("system call: a failed intake node is needs_review")
def _(m):
    return m.system_call({"intake": None, "qualify": None, "stage_status": {"intake": "error", "qualify": "skipped"}}) \
        == "needs_review"


@scenario("system call: the final status and route change nothing")
def _(m):
    if m.system_call({**keep(result("qualified")), "status": "error", "route": "needs_review"}) != "qualified":
        return False
    a, b = score(m, "base"), score(m, "later-stage")
    return a[0] == b[0] == 0 and a[1].replace("base", "X") == b[1].replace("later-stage", "X")


def refuses(m, row):
    try:
        m.system_call(row)
    except m.Stop:
        return True
    return False


@scenario("stop: a stub run (placeholder), also with a result beside it")
def _(m):
    return refuses(m, keep(None, "placeholder")) and refuses(m, keep(result("qualified"), "placeholder")) \
        and stopped(score(m, "one-stub"), "stub")


@scenario("stop: a kept lead with neither a result nor a recorded error")
def _(m):
    return all(refuses(m, keep(None, s)) for s in ("ok", "pending", "skipped")) and stopped(score(m, "one-empty"), "neither")


@scenario("stop: a stored decision that is no Appendix A combination, or no decision")
def _(m):
    return refuses(m, keep({**result("qualified"), "reason_code": "UNSURE"})) and refuses(m, keep(
        {**result("qualified"), "decision": None})) and refuses(m, {**keep(None), "intake": None})


@scenario("stop: a result with no operating value, a run from before C19")
def _(m):
    old = {k: v for k, v in result("qualified").items() if k != "operating"}
    return refuses(m, keep(old)) and refuses(m, keep({**old, "operating": "odd"})) \
        and stopped(score(m, "before-c19"), "before C19")


@scenario("stop: a stored result with no list of reads, or a read outcome that is not known")
def _(m):
    out = []
    for q in ({k: v for k, v in result("qualified").items() if k != "reads"}, result("qualified", reads=[page(outcome="odd")])):
        try:
            m.score_qualify([KEY[0]], {KEY[0]: LABELS[KEY[0]]}, {KEY[0]: keep(q)})
            out.append(False)
        except m.Stop:
            out.append(True)
    return all(out)


# --------------------------------------------------------------------------------------- scenarios: the report

BASE_LINES = [
    ("truth counts", "sample: 45 leads   truth: qualified 19   not qualified 21   unsure 5"),
    ("system counts", "system: qualified 16   not_qualified 13 (intake skips 3)   needs_review 12 (stage errors 2)   "
                      "open_not_proven 4\n"),
    ("table, its header", "\ntruth by system call qualified not_qualified needs_review open_not_proven\n"),
    ("table, truth qualified", "\n  qualified               12              2             4             1\n"),
    ("table, truth not qualified", "\n  not qualified            3             10             6             2\n"),
    ("table, truth unsure", "\n  unsure                   1              1             2             1\n"),
    ("open_not_proven on its own line (C19(e))", "\nopen_not_proven: leads 4   truth qualified 1   not qualified 2   unsure 1   "
     "not qualified by reason: NO_STOREFRONT 1   NOT_OPERATING 1\n"),
    ("precision with its interval, unsure truth rows excluded and counted",
     'Q-G1 precision of "qualified": 12/15 = 80.0% (Wilson 95% 54.8%-93.0%)   unsure truth rows excluded 1'),
    ("recall with its interval", 'Q-G2 recall of "qualified": 12/19 = 63.2% (Wilson 95% 41.0%-80.9%)'),
    ("unsure truth rows by system call", "unsure truth rows by system call: qualified 1   not_qualified 1   needs_review 2   "
                                        "open_not_proven 1\n"),
    ("needs_review by undecided test", "needs_review by first undecided test: barbershop 5   storefront 1   independent 1   "
                                       "operating 3   stage error 2"),
    ("qualified shops called not_qualified", "qualified shops called not_qualified: 2   by qualify 1   by an intake skip 1"),
    ("reason-code agreement", "reason-code agreement, truth and system both not qualified: 8 of 10"),
    ("group: shared-domain flag", "  flag INTAKE_SHARED_DOMAIN           2   1/1/0           1/1/0/0\n"),
    ("group: duplicate-address flag", "  flag INTAKE_DUPLICATE_ADDRESS       2   0/2/0           0/1/1/0\n"),
    ("group: no flag", "  no flag                            41   18/18/5         15/11/11/4\n"),
    ("group: readable site", "  site own, readable                 36   16/15/5         16/10/6/4\n"),
    ("group: own site not readable", "  site own, not readable              1   0/1/0           0/0/1/0\n"),
    ("group: no website", "  site none                           2   1/1/0           0/0/2/0\n"),
    ("group: platform website", "  site not_permitted                  1   0/1/0           0/0/1/0\n"),
    ("group: no qualify result", "  no qualify result                   5   2/3/0           0/3/2/0\n"),
    ("group: DUPLICATE_ADDRESS truth rows", "  truth DUPLICATE_ADDRESS             2   0/2/0           0/1/1/0\n"),
    ("group: a different address, by truth label", "  site shows a different address      4   2/1/1           3/1/0/0\n"),
    ("claims dropped", "claims dropped: quote 3   date 1\n"),
    ("read failures", "failed required reads: leads 1   pages: no_response 1\n"),
    ("model errors", "model errors: timeout 1   called qualified after one 0\n"),
    ("text cuts", "page text cut: leads 1   characters 120\n"),
    ("cost, an unknown one never counted as 0",
     "cost: known total $1.0500 over 39 leads   unknown costs 1   stage errors with no cost record 2\n"),
    ("model version returned", f"model versions returned: {MODEL} 35   none 5\n"),
    ("Q-G5 by test, never PASS", "\n  Q-G5 by test: "),
    ("version 2 worksheet named", "labels changed from version 1: L1 0   L2 1   post-hoc, not blind (B11(d))"),
]


@scenario("cost: an unknown cost is counted, not added")
def _(m):
    s = m.score_qualify(SKEYS, LABELS, RESULTS)
    return (s["cost"]["known"], s["cost"]["unknown"], s["cost"]["no_record"]) == (39, 1, 2) \
        and abs(s["cost"]["usd"] - 1.05) < 1e-9


@scenario("a qualified call after a failed model call is reported, and is not Q-G4's")
def _(m):
    s = m.score_qualify([KEY[0]], {KEY[0]: LABELS[KEY[0]]}, {KEY[0]: keep(result("qualified", model_error="http_529"))})
    return s["qualified_after_model_error"] == 1 and s["model_errors"] == {"http_529": 1} and s["qg4"] == 0


@scenario("unsure truth rows stay out of precision and recall")
def _(m):
    s = m.score_qualify(SKEYS, LABELS, RESULTS)
    return (s["qg1"]["n"], s["qg1"]["unsure"], s["qg2"]["n"]) == (15, 1, 19)


@scenario("output: a code that is not known is printed as <other>")
def _(m):
    rc, text, out = score(m, "odd-codes")
    summary = open(os.path.join(out, "summary.json"), encoding="utf-8").read()
    rows = open(os.path.join(out, "rows.csv"), encoding="utf-8").read()
    return rc == 0 and "claims dropped: quote 1   date 1   <other> 2\n" in text and "<other> 1" in \
        text.split("model versions returned:")[1].splitlines()[0] and not any("Vorquelle" in t for t in (text, summary, rows))


# ----------------------------------------------------------------------------------------- scenarios: hard stops

@scenario("stop: the worksheet hash differs, before any row is read")
def _(m):
    with Tripwire() as t:
        return stopped(score(m, "base", files=GARBAGE), "worksheet sha256 does not match") and t.calls == 0


@scenario("stop: sample.json's hash differs, before any row is read")
def _(m):
    with Tripwire() as t:
        return stopped(score(m, "base", files=SAMPLE_BYTE), "sample.json sha256 does not match") and t.calls == 0


@scenario("stop: a version 1 freeze file, before any row is read")
def _(m):
    with Tripwire() as t:
        return stopped(score(m, "base", files=V1), "version 2") and t.calls == 0


@scenario("stop: truth counts that are not 19, 21 and 5")
def _(m):
    return stopped(score(m, "base", files=WRONG_TRUTH), "18/22/5")


@scenario("stop: a sample lead with no row")
def _(m):
    return stopped(score(m, "missing-one"), "missing 1") and stopped(score(m, "no-such-run"), "missing 45")


@scenario("stop: a row that is not a sample lead")
def _(m):
    return stopped(score(m, "extra-one"), "not in the sample 1")


@scenario("stop: an existing output folder, before anything is read or scored")
def _(m):
    out = os.path.join(OUT, "taken")
    os.makedirs(out, exist_ok=True)
    with Tripwire() as t:
        rc, text, _out = score(m, "base", out=out)
    return rc == 2 and "already exists" in text and "Q-G1" not in text and os.listdir(out) == [] and t.calls == 0


@scenario("stop: an output folder outside score_qualify, or not ignored by git")
def _(m):
    other, tracked = os.path.join(SD, "elsewhere", "x"), os.path.join(ec.ROOT, "eval", "score_qualify", "x")
    return stopped(score(m, "base", out=other), "score_qualify") and stopped(score(m, "base", out=tracked), "ValueError")


@scenario("stop: scoring needs the current schema, and a version 1 file is not migrated")
def _(m):
    before = file_bytes(DB1)
    return stopped(score(m, "base", db=DB1), "schema version 1") and file_bytes(DB1) == before


@scenario("stop: a missing database is not created")
def _(m):
    path = os.path.join(TMP, "absent.db")
    return stopped(score(m, "base", db=path), "not found") and not os.path.exists(path)


@scenario("stop: the frame hash of the database differs")
def _(m):
    return stopped(score(m, "base", db=DB_FRAME), "frame hash")


@scenario("stop: another area, a bad run id, a missing argument")
def _(m):
    return stopped(score(m, "base", area="nashville_holdout"), "Charlotte dev") and stopped(score(m, "../x"), "--graph-run") \
        and stopped(score(m, "base", worksheet=None), "--worksheet") \
        and stopped(score(m, "base", freeze_file=None), "--freeze-file")


@scenario("the database is opened read-only: its bytes do not change")
def _(m):
    before = file_bytes(DB)
    return score(m, "base")[0] == 0 and file_bytes(DB) == before


# --------------------------------------------------------------------------------------- scenarios: --write-keys

_k = [0]


def new_keys_path():
    _k[0] += 1
    return os.path.join(SD, f"keys{_k[0]}.txt")


@scenario("write-keys: the 45 sample keys in draw order, from a version 1 and a version 3 file, neither changed")
def _(m):
    ok = []
    for db in (DB1, DB):
        path, before = new_keys_path(), file_bytes(db)
        rc, text = write_keys(m, path, db)
        ok.append(rc == 0 and "keys written 45" in text and e2e_run.read_keys_file(path) == SKEYS and file_bytes(db) == before)
    return ok == [True, True] and tables(DB1)[0] == 1


@scenario("write-keys: no label is read, and no worksheet is needed")
def _(m):
    with Tripwire() as t:
        rc, _text = write_keys(m, new_keys_path())
        return rc == 0 and t.calls == 0 and "--worksheet" not in _text


@scenario("write-keys: an existing file is never overwritten")
def _(m):
    path = new_keys_path()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("mine\n")
    rc, text = write_keys(m, path)
    return rc == 2 and "already exists" in text and file_bytes(path).strip() == b"mine"


@scenario("write-keys: stops on another sample.json, another frame, a path git does not ignore, and scoring arguments")
def _(m):
    path, tracked = new_keys_path(), os.path.join(ec.ROOT, "eval", "_keys_test.txt")
    rcs = [write_keys(m, path, files=SAMPLE_BYTE)[0], write_keys(m, path, DB_FRAME)[0], write_keys(m, tracked)[0],
           write_keys(m, path, None, None, "--worksheet", V2["ws"])[0]]
    return rcs == [2] * 4 and not os.path.exists(path) and not os.path.exists(tracked)


# ==================================================================================================== the run
try:
    AREA_DIR = os.path.join(TMP, "area")
    os.makedirs(AREA_DIR)
    DB = fx.make_db(os.path.join(AREA_DIR, "e2e.db"), SPECS)
    DB1 = os.path.join(TMP, "schema1.db")
    _c = e2e_db.connect(DB1)
    e2e_db.migrate(_c, target=1)
    fx.overture_run(_c, SPECS, "overture-r1", "2026-12-11T00:00:00Z")
    _c.close()
    check("setup: a version 5 and a version 1 database", tables(DB)[0] == 5 and tables(DB1)[0] == 1)
    DB_FRAME = os.path.join(TMP, "frame.db")
    shutil.copyfile(DB, DB_FRAME)
    _c = e2e_db.connect(DB_FRAME)
    _c.execute("DELETE FROM frame_members WHERE lead_key = ?", (KEY[46],))
    _c.close()

    SAMPLE = {"area": fx.AREA, "seed": ec.CHARLOTTE_SEED, "k": ec.SAMPLE_K, "release": fx.RELEASE, "frame_size": 47,
              "frame_sha256": e2e_db.frame_sha256(KEY), "drawn": 45, "sample_sha256": ec.sample_sha256(SKEYS), "keys": SKEYS}
    COL = {n: i + 1 for i, n in enumerate(ec.WORKSHEET_COLUMNS)}

    def label(path, truth_of):
        wb = openpyxl.load_workbook(path)
        for r, i in enumerate(ORDER, 2):
            l2, code, test = truth_of(i)
            for name, v in (("L1 operating", "yes"), ("L1 evidence type", "own site"), ("L2 qualified", l2),
                            ("L2 reason code", code), ("L2 undecided test", test)):
                wb[ec.LABEL_SHEET].cell(row=r, column=COL[name]).value = v
        wb.save(path)

    def freeze(folder, truth_v1, truth_v2):
        """Both worksheets of a folder, frozen with the real tool. (v1 files, v2 files)"""
        d = os.path.join(SD, folder)
        os.makedirs(d)
        sp, ws1, ws2 = (os.path.join(d, n) for n in ("sample.json", "worksheet.xlsx", "worksheet_v2.xlsx"))
        with open(sp, "w", encoding="utf-8") as fh:
            json.dump(SAMPLE, fh)
        conn = ec.open_db_ro(DB)
        try:
            mw.build(conn, SAMPLE, ws1)
        finally:
            conn.close()
        label(ws1, truth_v1)
        shutil.copyfile(ws1, ws2)
        label(ws2, truth_v2)
        f1, f2 = os.path.join(d, "FREEZE.txt"), os.path.join(d, "FREEZE_v2.txt")
        common = ["--freeze", "--area", "charlotte_dev", "--sample", sp]
        rcs = [off.captured(lambda a=a: fz.main(common + a))[0] for a in (
            ["--worksheet", ws1, "--freeze-file", f1], ["--worksheet", ws2, "--v1-worksheet", ws1, "--v1-freeze-file", f1])]
        check(f"setup: {folder}: both worksheets frozen", rcs == [0, 0] and os.path.isfile(f2))
        return {"sample": sp, "ws": ws1, "freeze": f1}, {"sample": sp, "ws": ws2, "freeze": f2}

    V1, V2 = freeze("files", lambda i: truth(0) if i == 36 else truth(i), truth)
    _, WRONG_TRUTH = freeze("wrong_truth", truth, lambda i: (NQ, "NOT_OPERATING", None) if i == 18 else truth(i))

    def changed_file(name, which, data):
        path = os.path.join(SD, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return {**V2, which: path}

    GARBAGE = changed_file("garbage.xlsx", "ws", b"not a workbook")
    SAMPLE_BYTE = changed_file("sample_byte.json", "sample", file_bytes(V2["sample"]) + b" ")

    LABELS = {KEY[i]: dict(zip(("L2 qualified", "L2 reason code", "L2 undecided test"), (x or "" for x in truth(i))))
              for i in range(45)}
    RESULTS = {KEY[i]: r for i, r in baseline().items()}

    def unqualify(*leads):
        return lambda rows: rows.update({i: keep(unsure("operating")) for i in leads})

    def reads(i, *pages):
        return lambda rows: rows[i]["qualify"].update(reads=list(pages))

    def odd(rows):
        rows[4]["qualify"]["dropped"] = {"quote": 1, "date": 1, "Vorquelle": 1}
        rows[22]["qualify"]["dropped"] = {"another": 1}
        rows[5]["qualify"]["usage"] = {**rows[5]["qualify"]["usage"], "model": "Vorquelle Barber"}

    write_run("base")
    write_run("later-stage", status="error", route="needs_review", reason_codes=["NODE_ERROR:contact:ValueError"])
    write_run("g1-under", unqualify(11))
    write_run("g2-nine", unqualify(9, 10, 11, 21))
    write_run("g3-one", lambda rows: rows[0]["qualify"]["evidence"][0].update(source_text="Something else"))
    write_run("g4-one", reads(40, page(), page("contact", "failed", "http_500", None)))
    write_run("g4-missing", reads(0, page(), page("contact", "missing", "http_404", None)))
    write_run("none", unqualify(*range(12), 19, 20, 21, 40))
    write_run("one-stub", lambda rows: rows.update({7: keep(None, "placeholder")}))
    write_run("one-empty", lambda rows: rows.update({7: keep(None, "ok")}))
    write_run("missing-one", lambda rows: rows.pop(7) and None)
    write_run("extra-one", lambda rows: rows.update({45: keep(result("qualified"))}))
    write_run("odd-codes", odd)
    write_run("before-c19", lambda rows: [r["qualify"].pop("operating") for r in rows.values() if r["qualify"]] and None)

    for _name, _fn in SCENARIOS.items():
        check(_name, _fn(sq) is True)

    # ================================================================================ the report on the plan
    rc, REPORT, out_dir = score(sq, "base")
    for _label, _want in BASE_LINES:                            # column padding is not compared
        check(f"report: {_label}", re.sub(" +", " ", _want) in re.sub(" +", " ", REPORT))
    check("report: only the first 12 hex of the worksheet hash",
          f"worksheet file sha256 {ec.file_sha256(V2['ws'])[:12]}\n" in REPORT and ec.file_sha256(V2["ws"]) not in REPORT)

    # ================================================================================ row-level output
    check("rows: exactly rows.csv and summary.json", sorted(os.listdir(out_dir)) == ["rows.csv", "summary.json"])
    with open(os.path.join(out_dir, "rows.csv"), encoding="utf-8", newline="") as fh:
        ROWS = list(csv.DictReader(fh))
    check("rows: 45 rows in draw order", [r["lead_key"] for r in ROWS] == SKEYS)
    _by = {r["lead_key"]: r for r in ROWS}
    check("rows: truth and system call of each lead",
          all(_by[KEY[i]]["truth"] == truth(i)[0] for i in range(45))
          and [_by[KEY[i]]["system"] for i in (0, 12, 13, 16, 17, 18, 39)]
          == ["qualified", "needs_review", "open_not_proven", "needs_review", "not_qualified", "not_qualified",
              "needs_review"])
    check("rows: an open_not_proven lead has its reason code, and no value but its truth label says qualified or open",
          all(_by[KEY[i]]["reason_code"] == "OPEN_NOT_PROVEN" and not re.search("qualified|open", "|".join(
              v for k, v in _by[KEY[i]].items() if k != "truth").lower().replace("open_not_proven", ""))
              for i in (13, 36, 37, 42)))
    check("report: beyond the label no line says 'open' (C19(c))", "open" not in REPORT.lower().replace("open_not_proven", ""))
    check("rows: an unknown cost is 'unknown', a lead with no record is empty, no request is 0",
          [_by[KEY[i]]["usd"] for i in (33, 16, 15)] == ["unknown", "", "0.0"])
    with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as fh:
        SUMMARY = json.load(fh)
    check("summary: no gate result, and the counts", SUMMARY["gates"] == "not gated (C23)"
          and SUMMARY["table"][Q] == {"qualified": 12, "not_qualified": 2, "needs_review": 4, "open_not_proven": 1}
          and SUMMARY["open_not_proven"]["n"] == 4
          and SUMMARY["cost"]["unknown"] == 1)
    _files = "".join(file_bytes(os.path.join(out_dir, n)).decode() for n in os.listdir(out_dir)).lower()
    check("rows and summary: no name, address, URL or quote", not any(
        w in _files for w in (*(c.lower() for c in fx.COINED), "qelmor", "http://", "https://", "shown.example", QUOTE.lower())))
    check("summary: no lead key", "ovt:" not in json.dumps(SUMMARY))

    # ================================================================================ the real stored shape
    _keys = new_keys_path()
    write_keys(sq, _keys)
    _run = ["--area", "charlotte_dev", "--keys-file", _keys, "--graph-run-id"]
    rc, _t, _e = off.captured(lambda: e2e_run.main([*_run, "real-stub"], data_dir=AREA_DIR))
    check("real run: a stub run over the written keys", rc == 0 and "graph_results rows written 45" in _t)
    check("real run: the scorer refuses the stub run", stopped(score(sq, "real-stub"), "stub"))

    def dead(url, timeout):
        return page_fetch.RawResponse(None, None, b"", "connection")

    rc, _t, _e = off.captured(lambda: e2e_run.main(
        [*_run, "real-live", "--qualify", "live", e2e_run.COST_FLAG], data_dir=AREA_DIR, make_client=object,
        qualify_options={"transport": dead, "resolve": lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))]}))
    check("real run: live code on a dead transport, no model call", rc == 0 and "calls 0" in _t)
    _scored = score(sq, "real-live")
    check("real run: 45 needs_review after a failed read, no evidence failure", not_gated(_scored, "0 of 0", "0 of 19")
          and "failed required reads: leads 45" in _scored[1] and "needs_review 45" in _scored[1])
    _c = e2e_db.connect(DB)
    _real = json.loads(_c.execute("SELECT qualify_json FROM graph_results WHERE graph_run_id = 'real-live'").fetchone()[0])
    _c.close()
    check("real run: the hand-made results have the stored keys", set(_real) == set(result("qualified"))
          and set(_real["reads"][0]) == set(page()) and set(_real["usage"]) == set(NO_CALL))

    # ================================================================================ mutations
    SOURCE = os.path.join(HERE, "score_e2e_qualify.py")

    def mutant(old, new):
        """A copy of the scorer with one text replaced; the text must occur exactly once."""
        with open(SOURCE, encoding="utf-8") as fh:
            text = fh.read()
        if text.count(old) != 1:
            return None
        mod = types.ModuleType("score_e2e_qualify_mutant")
        mod.__file__ = SOURCE
        exec(compile(text.replace(old, new), "score_e2e_qualify_mutant", "exec"), mod.__dict__)
        return mod

    MUTATIONS = [   # (name, old text, new text, start of the scenario that must fail)
        ("needs_review counted as qualified", 'return NEEDS_REVIEW if decision == "unsure" else decision',
         'return QUALIFIED if decision == "unsure" else decision', "system call: qualified, not_qualified"),
        ("open_not_proven counted as qualified", 'return NEEDS_REVIEW if decision == "unsure" else decision',
         'return {"unsure": NEEDS_REVIEW, "open_not_proven": QUALIFIED}.get(decision, decision)',
         "C19: open_not_proven counts as not qualified"),
        ("open_not_proven counted as needs_review", 'return NEEDS_REVIEW if decision == "unsure" else decision',
         'return NEEDS_REVIEW if decision in ("unsure", "open_not_proven") else decision', "C19: it is no needs_review"),
        ("a run from before C19 scored", 'if row["qualify"].get("operating") not in lead_state.OPERATING_VALUES:', "if False:",
         "stop: a result with no operating value"),
        ("a gate verdict printed", 'print(f"  Q-G2 {NOT_GATED} ', 'print(f"  Q-G2 PASS ', "not gated: the four numbers"),
        ("the recorded failures left out", "    print(PHASE3_RECORDED)\n", "", "not gated: the phase 3 result"),
        ("unsure truth rows included", '"n": correct + table[ec.L2_NOT_QUALIFIED][QUALIFIED],',
         '"n": correct + table[ec.L2_NOT_QUALIFIED][QUALIFIED] + table[ec.L2_UNSURE][QUALIFIED],', "unsure truth rows stay out"),
        ("Q-G4 on decided truth rows only", "call[k] == QUALIFIED and bool(failed[k])",
         "call[k] == QUALIFIED and truth[k] != ec.L2_UNSURE and bool(failed[k])", "Q-G4: one lead"),
        ("Q-G4 from the stored read_failed", "call[k] == QUALIFIED and bool(failed[k])",
         'call[k] == QUALIFIED and bool(q[k]["read_failed"])', "Q-G4: the count comes from"),
        ("a missing linked page is a failed read", 'read.get("detail") in ("http_404", "http_410")',
         'read.get("detail") in ()', "Q-G4: a linked page"),
        ("a missing home page is no failed read", 'read.get("kind") != "home" and read.get("detail")', 'read.get("detail")',
         "C9: which stored reads"),
        ("the final status decides", "    where = origin(row)\n    if where ==",
         '    where = "qualify_error" if row.get("status") == "error" else origin(row)\n    if where ==',
         "system call: the final status"),
        ("an intake skip is needs_review", 'if where == "intake_skip":\n        return NOT_QUALIFIED',
         'if where == "intake_skip":\n        return NEEDS_REVIEW', "system call: an intake skip"),
        ("a node error is not_qualified", 'if where != "qualify":\n        return NEEDS_REVIEW',
         'if where != "qualify":\n        return NOT_QUALIFIED', "system call: a qualify node error"),
        ("a stub run accepted", 'if stages.get("qualify") == "placeholder":', "if False:", "stop: a stub run"),
        ("a lead with no result taken as an error", '    if row.get("qualify") is None:\n',
         '    if row.get("qualify") is None:\n        return "qualify_error"\n    if False:\n', "stop: a kept lead with neither"),
        ("an extra row accepted", "if missing or extra:", "if missing:", "stop: a row that is not"),
        ("a missing row not named", "if missing or extra:", "if extra:", "stop: a sample lead with no row"),
        ("other truth counts accepted", "if counts != EXPECTED_TRUTH:", "if False:", "stop: truth counts"),
        ("a version 1 freeze accepted", "if any(not fr.get(k) for k in V2_FREEZE_KEYS):", "if False:", "stop: a version 1 freeze"),
        ("an existing folder found too late", "    if os.path.exists(out_dir):", "    if False:", "stop: an existing output folder"),
        ("an unknown cost counted as 0", "return usd if isinstance(usd, (int, float)) and math.isfinite(usd) and usd >= 0 else None",
         "return usd or 0.0", "cost: an unknown cost"),
        ("a stored text passed on", "return value if value in known or (isinstance(value, str) and pattern.fullmatch(value)) else OTHER",
         "return value", "output: a code that is not known"),
        ("any schema version accepted", "if version not in versions:", "if False:", "stop: scoring needs the current schema"),
        ("the database migrated",       # last: it changes the version 1 file
         'conn = sqlite3.connect("file:" + urllib.parse.quote(os.path.abspath(path).replace("\\\\", "/")) + "?mode=ro", uri=True)',
         "conn = e2e_db.open_db(path)", "write-keys: the 45 sample keys"),
    ]
    _mark = len(off.OUT)
    for _name, _old, _new, _want in MUTATIONS:
        _m = mutant(_old, _new)
        _hit = [fn for n, fn in SCENARIOS.items() if n.startswith(_want)]
        if _m is None or len(_hit) != 1:
            check(f"mutation '{_name}': one replaced text and one named scenario", False)
            continue
        _rc, _t, _o = score(_m, "base")
        check(f"mutation '{_name}': caught by '{_want}'", _hit[0](_m) is False and _rc == 0 and "\ngates:\n" in _t)

    del off.OUT[_mark:]                                        # a broken copy may print what the scorer must not

    # ================================================================================ output and layout
    _all = "\n".join(off.OUT).lower()
    check("output: no invented name, address, lead key, URL, quote or key in any captured output", not any(
        w in _all for w in (*(c.lower() for c in fx.COINED), "qelmor", "ovt:", "http://", "https://", "shown.example",
                            QUOTE.lower(), "test-key")))
    check("layout: neither Get Persons nor a model client was loaded by the scorer",
          not {"graph", "run", "langchain_anthropic"} & set(sys.modules))
finally:
    shutil.rmtree(TMP, ignore_errors=True)
    fx.cleanup(SD)
    for _p in (os.path.join(ec.ROOT, "eval", "score_qualify"), os.path.join(ec.ROOT, "eval", "_keys_test.txt")):
        if os.path.isdir(_p):                                   # only if a refusal failed
            shutil.rmtree(_p, ignore_errors=True)
        elif os.path.exists(_p):
            os.remove(_p)
check("cleanup: the data/_test_ folder and the temp folder are gone", not os.path.exists(SD) and not os.path.exists(TMP))

sys.exit(check.finish())
