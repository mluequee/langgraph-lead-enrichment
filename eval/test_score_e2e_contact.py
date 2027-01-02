"""Free checks for eval/score_e2e_contact.py, the phase 4 contact scorer (protocol Appendix D, D9 to D11 and D13), and the
proof of gate D-G5: every planted case of contact_fixtures.CASES goes through the lead builder, the real contact stage with
fake websites, mail servers and Hunter, the database and the scorer, and must come out as the case says.

    python eval/test_score_e2e_contact.py

Offline. Output is check names and counts only.
"""
import contextlib
import csv
import dataclasses
import datetime
import json
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
os.environ["HUNTER_API_KEY"] = "invented-hunter-key-2286"      # load_env never overwrites a variable that is set
import contact_fixtures as cf                     # noqa: E402  (puts src/ on the path)
import e2e_fixtures as fx                         # noqa: E402
import e2e_run                                    # noqa: E402
import make_contact_leads as ml                   # noqa: E402
import make_contact_sheets as mc                  # noqa: E402
import score_e2e_contact as sc                    # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
SD = fx.scratch_dir("score_contact")
DAY = datetime.date(2026, 12, 30)
N8N = sum(c.shop.n8n for c in cf.CASES)
ROW = {c.what: i for i, c in enumerate(cf.CASES, 1)}


def sha(path):
    return mc.ec.file_sha256(path)


def quiet(fn):
    result, text, exc = off.captured(fn)
    if exc is not None:
        raise RuntimeError(f"a fixture step failed: {type(exc).__name__}: {exc}")
    return result, text


def score(run_id, cfg, folder, *argv, n8n=N8N):
    """(exit code, output, rows.csv by hand row, summary.json)."""
    code, text, exc = off.captured(lambda: sc.main(["--area", fx.AREA, *(argv or ("--graph-run", run_id))], cfg, folder, n8n))
    if exc is not None:
        check(f"no exception from scoring {run_id} ({type(exc).__name__}: {exc})", False)
    out, rows, summary = os.path.join(folder, "score_contact", run_id), {}, {}
    if code in (0, 1) and not argv:
        with open(os.path.join(out, "rows.csv"), encoding="utf-8", newline="") as f:
            rows = {int(r["row"]): r for r in csv.DictReader(f)}
        with open(os.path.join(out, "summary.json"), encoding="utf-8") as f:
            summary = json.load(f)
    return code, text, rows, summary


@contextlib.contextmanager
def database(folder):
    c = sqlite3.connect(os.path.join(folder, "contact55.db"))
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def replant(folder, new, changes, old="run", drop=()):
    """A copy of a run under a new id. changes: {hand row: function that changes its contact result}; drop: rows left out."""
    with database(folder) as c:
        keys = {r["lead_key"]: r["row"] for r in c.execute("SELECT * FROM hand_rows")}
        for r in c.execute("SELECT * FROM graph_results WHERE graph_run_id = ?", (old,)).fetchall():
            d, row = dict(r), keys[r["lead_key"]]
            if row in drop:
                continue
            if row in changes:
                contact = json.loads(d["contact_json"])
                new_value = changes[row](contact)
                d["contact_json"] = json.dumps(contact if new_value is None else new_value)
            d["graph_run_id"] = new
            c.execute(f"INSERT INTO graph_results({', '.join(d)}) VALUES ({', '.join('?' * len(d))})", list(d.values()))


def copy_sheets(cfg, tag):
    """The same config with its own copy of the sheets."""
    out = dataclasses.replace(cfg, folder=os.path.join(SD, tag))
    shutil.copytree(cfg.folder, out.folder)
    return out


def set_true(c):
    c["email_ready"] = True


def first(c):
    return c["candidates"][0]


try:
    # ============================================================================ 1. the pure rules at their limits
    check("D-G1: 9 of 10 passes, 17 of 19 fails, 9 of 9 fails (fewer than 10)", (sc.dg1(9, 1), sc.dg1(17, 2), sc.dg1(9, 0),
          sc.dg1(10, 0), sc.dg1(0, 0)) == (True, False, False, True, False))
    check("D-G2: 5 of 10 passes, 4 of 9 fails, an empty group is not computed", (sc.dg2(5, 10), sc.dg2(4, 9), sc.dg2(0, 0))
          == (True, False, None))
    check("Overture rule: 4 of 5 keeps, 3 of 4 holds (fewer than 5), 7 of 9 holds, 0 holds",
          [sc.overture_holds(k, n) for k, n in ((4, 5), (3, 4), (4, 4), (7, 9), (8, 10), (0, 0))] == [False, True, True, True, False, True])

    # ============================================================================ 2. the planted cases
    folder = os.path.join(SD, "world")
    os.makedirs(folder)
    (w, web, hunter, mail), _ = quiet(lambda: cf.case_world(folder))
    quiet(lambda: ml.main(["--build"], w.inputs))
    code, run_text = quiet(lambda: e2e_run.main(
        ["--area", fx.AREA, "--lead-set", "contact55", "--graph-run-id", "run", "--owner", "saved", "--contact", "live", "--verifier",
         "hunter", e2e_run.COST_FLAG], data_dir=folder, contact_options=cf.contact_options(web, DAY, mail), hunter_send=hunter))
    check("the planted run finished", code == 0)
    db_sha = sha(w.inputs.db)
    code, text, rows, s = score("run", w.cfg, folder)
    check(f"{len(cf.CASES)} rows scored", len(rows) == len(cf.CASES) and code in (0, 1))
    for i, c in enumerate(cf.CASES, 1):
        got = rows.get(i, {})
        want = {"outcome": c.outcome, **c.expect}
        want["d8"] = want.get("email_ready", got.get("email_ready"))        # the stage and the scorer agree on every case
        wrong = {k: got.get(k) for k, v in want.items() if got.get(k) != v}
        check(f"case {i}: {c.what}" + (f" (got {wrong})" if wrong else ""), not wrong)
    check("the scorer changes nothing in the database", sha(w.inputs.db) == db_sha)

    # ============================================================================ 3. the numbers, counted here from the cases
    outcome = Counter(c.outcome for c in cf.CASES)
    found = [i for i, c in enumerate(cf.CASES, 1) if c.label["outcome"] == mc.FOUND]
    scored = [i for i in rows if rows[i]["outcome"] in ("correct", "wrong")]

    def of(members):
        members = list(members)
        return [sum(rows[i]["outcome"] == "correct" for i in members), len(members)]
    check("precision over all delivered", s["precision"]["all"] == [outcome["correct"], outcome["correct"] + outcome["wrong"]])
    check("precision of the email-ready ones", s["precision"]["email_ready"] == of(i for i in scored if rows[i]["email_ready"] == "yes"))
    check("precision by source", all(s["precision"][k] == of(i for i in scored if rows[i]["source"] == k) for k in ("site", "both", "overture"))
          and sum(s["precision"][k][1] for k in ("site", "both", "overture")) == s["precision"]["all"][1])
    check("coverage and correct blanks", s["coverage"] == [outcome["correct"], len(found)] and s["correct_blanks"] == [
        outcome["correct_blank"], sum(c.label["outcome"] == mc.NONE_PUBLIC for c in cf.CASES)])
    check("not determined: left out of every rate, counted, and how many got an address",
          s["not_determined"] == {"shops": 6, "with_address": 3})
    check("intake skips and errors have their own lines", s["intake_skip"] == {"miss": 1, "correct_blank": 1, "left_out": 1}
          and s["error"] == {"miss": 1, "not_credited": 1, "left_out": 1} and s["intake_reasons"] == {"INTAKE_BRAND": 2, "INTAKE_CLOSED": 1}
          and s["errors"] == {"contact": 3})
    agree = Counter(r["tag_agrees"] for r in rows.values())
    check("tag agreement on correct deliveries only, more emails apart", s["tag_agreement"] == [agree["yes"], agree["yes"] + agree["no"]]
          and s["tag_more_emails"] == agree["more emails"] == 1 and agree["yes"] + agree["no"] + 1 == outcome["correct"])
    check("addresses held, dropped and withheld by reason", s["withheld"] == {"invalid": 1, "disposable": 1, "claimed": 3}
          and s["held"] == {"other_domain": 1, "lookup_failed": 1}
          and s["dropped"] == {"bad_syntax": 1, "placeholder": 1, "designer_or_platform": 1, "no_mail_server": 1})
    check("verifier statuses of the delivered ones", s["verifier"] == dict(Counter(r["verifier"] for r in rows.values() if r["verifier"])))
    check("hidden addresses, conflicts, Instagram not opened", (s["hidden_emails"], s["conflicts"], s["instagram_not_opened"]) == (1, 2, 1))
    check("the old pipeline's shops are apart", s["n8n"] == {"shops": 3, "outcomes": {"left_out": 1, "wrong": 1, "correct": 1}})
    check("Hunter credits come from the ledger", s["hunter"]["calls"] == len(hunter.calls) and s["hunter"]["credits"] > 30)
    g = s["gates"]
    dg2 = Counter(r["dg2"] for r in rows.values())
    check("D-G2 leaves out a listed platform and a robots.txt block, and shows the figure with the blocked one counted in",
          g["D-G2"]["correct"] == dg2["yes"] and g["D-G2"]["n"] == dg2["yes"] + dg2["no"]
          and g["D-G2"]["left_out"] == {"website": 1, "not_permitted": 1, "robots": 1}
          and g["D-G2"]["with_robots"] == [dg2["yes"], dg2["yes"] + dg2["no"] + 1])
    check("gates of the planted run: D-G1 fails (wrong ones are planted), D-G2, D-G3 and D-G4 pass; exit 1", code == 1 and [
        g[k]["pass"] for k in ("D-G1", "D-G2", "D-G3", "D-G4")] == [False, True, True, True] and g["D-G5"] == "by test")
    check("the report has Wilson intervals, the limits, and qualify's failures", all(x in text for x in (
        "Wilson 95%", "D-G5 by test", "Q-G1 FAIL, Q-G2 FAIL (C23)", "could not find", "robots.txt")))

    # ============================================================================ 4. every gate just passing
    def cells(i, c):
        r = rows[i]
        with database(folder) as conn:
            row = conn.execute("SELECT contact_json FROM graph_results JOIN hand_rows USING(lead_key) WHERE row = ? AND graph_run_id = 'run'",
                               (i,)).fetchone()
        d = json.loads(row[0] or "null") if row else None
        if not d or not d["delivered"]:
            return cf.none_public()
        return cf.found((d["delivered"], r["tag"], mc.ON_FILE if r["source"] != "overture" else cf.LISTING))
    good = copy_sheets(w.cfg, "good")
    quiet(lambda: cf.write_label_sheet(good, {i: cells(i, c) for i, c in enumerate(cf.CASES, 1)}))
    replant(folder, "good", {})
    code, text, _, s = score("good", good, folder)
    check("labels that agree with every delivery: every gate passes, exit 0", code == 0 and all(
        s["gates"][k]["pass"] for k in ("D-G1", "D-G2", "D-G3", "D-G4")) and s["tag_agreement"][0] == s["tag_agreement"][1])
    empty = copy_sheets(w.cfg, "empty")
    quiet(lambda: cf.write_label_sheet(empty, {i: {k: cf.LISTING if v == mc.ON_FILE else v for k, v in cells(i, c).items()}
                                               for i, c in enumerate(cf.CASES, 1)}))
    replant(folder, "empty", {})
    code, text, _, s = score("empty", empty, folder)
    check("no address labeled on a website on file: D-G2 is not computed, which is not a pass", code == 1
          and s["gates"]["D-G2"]["pass"] is None and "D-G2 not computed" in text)

    # ============================================================================ 5. D-G4 and D-G3 catch planted faults
    held_back = [i for i, r in rows.items() if r["source"] and r["email_ready"] == "no"]
    replant(folder, "true", {i: set_true for i in held_back})
    code, _, planted, s = score("true", w.cfg, folder)
    check(f"D-G4 counts each of {len(held_back)} deliveries wrongly called email-ready", len(held_back) >= 15
          and s["gates"]["D-G4"] == {"pass": False, "wrong_true": len(held_back), "allowed_but_false": 0}
          and all(planted[i]["d8"] == "no" and planted[i]["email_ready"] == "yes" for i in held_back))
    blank = [i for i, r in rows.items() if r["from"] == "result" and not r["source"]]
    replant(folder, "blank", {blank[0]: set_true})
    check("D-G4: email-ready with no address", score("blank", w.cfg, folder)[3]["gates"]["D-G4"]["wrong_true"] == 1)

    def broken(field_, value):
        def change(c):
            for f in first(c)["finds"]:
                f[field_] = value
        return change

    def checked(**k):
        return lambda c: first(c)["verifier"].update(k)

    def add(status, reason, sources):
        def change(c):
            c["candidates"].append({**first(c), "address": None, "status": status, "reason": reason, "source": sources[0],
                                    "sources": sources, "finds": []})
        return change
    one, webmail = ROW["behind a mail link"], ROW["webmail, valid"]
    faults = {"evidence: the address is not in the source text": (one, broken("source_text", "zq")),
              "evidence: no source URL": (one, broken("url", "")), "evidence: no retrieval date": (one, broken("retrieved_at", None)),
              "evidence: another address was published": (one, broken("published", "zq@zqother.com")),
              "evidence: nothing found": (one, lambda c: first(c).update(finds=[])),
              "a notice": (one, broken("notice", True)), "not known whether there is a notice": (one, broken("notice", None)),
              "a conflict with a claimed address": (one, add("withheld", "claimed", ["overture"])),
              "not asked": (one, lambda c: first(c).update(verifier=None)), "status": (one, checked(status="accept_all")),
              "no answer": (one, checked(outcome="http_500")), "claimed": (one, checked(outcome="claimed", status=None)),
              "webmail, mailbox check": (webmail, checked(smtp_check=False)), "webmail, no mailbox check": (webmail, checked(smtp_check=None)),
              "webmail, blocked": (webmail, checked(block=True)), "webmail, no block": (webmail, checked(block=None)),
              "webmail by the field only": (one, checked(webmail=True, block=True)),
              "the call is 31 days old": (one, checked(checked_on="2026-11-29")),
              "Hunter's check is 31 days old": (one, checked(verified_on="2026-11-29")),
              "the call was after the run": (one, checked(checked_on="2026-12-31", verified_on=None)),
              "no date": (one, checked(checked_on=None, verified_on=None))}
    with database(folder) as conn:
        stored = {i: conn.execute("SELECT contact_json FROM graph_results JOIN hand_rows USING(lead_key) WHERE row = ? AND "
                                  "graph_run_id = 'run'", (i,)).fetchone()[0] for i in (one, webmail)}
    check("D8: both results used below are email-ready", all(sc.d8_ready(json.loads(x)) for x in stored.values()))
    for label, (i, change) in faults.items():
        c = json.loads(stored[i])
        change(c)
        check(f"D8 refuses: {label}", sc.d8_ready(c) is False)
    for label, change, want in (("Hunter gives no date of its own", checked(verified_on=None), True),
                                ("30 days", checked(checked_on="2026-11-30"), True),
                                ("a dropped address of the other source is no conflict", add("dropped", "bad_syntax", ["overture"]), True)):
        c = json.loads(stored[one])
        change(c)
        check(f"D8 allows: {label}", sc.d8_ready(c) is want)
    replant(folder, "false", {one: lambda c: c.update(email_ready=False)})
    _, _, _, s = score("false", w.cfg, folder)
    check("a stored false that D8 allows is counted apart and does not fail D-G4", s["gates"]["D-G4"] == {
        "pass": True, "wrong_true": 0, "allowed_but_false": 1})
    claimed = ROW["claimed, and no other address"]
    replant(folder, "holds", {claimed: lambda c: first(c).update(address=cf.fill_in(cf.INFO, claimed))})
    code, _, _, s = score("holds", w.cfg, folder)
    check("D-G3 fails when an opted-out address is still stored (D13)", code == 1 and s["gates"]["D-G3"] == {"pass": False, "failures": 1})

    # ============================================================================ 6. stops
    def stops(label, says, run_id="run2", cfg=w.cfg, where=folder, argv=(), **k):
        code, text, _, _ = score(run_id, cfg, where, *argv, **k)
        out = os.path.join(where, "score_contact", run_id)
        check(f"stop: {label}", code == 2 and says in text and (run_id == "run" or not os.path.exists(out)))
    stops("the output folder exists", "never overwritten", "run")
    stops("a run id that is not one", "--graph-run", "x", argv=("--graph-run", "../x"))
    stops("another area", "Charlotte dev only", argv=("--area", "nashville", "--graph-run", "run2"))
    stops("a run that is not there", "missing " + str(len(cf.CASES)))
    replant(folder, "run2", {}, drop=(3,))
    stops("a run with a lead missing", "missing 1")
    replant(folder, "run3", {blank[0]: lambda c: "null"})
    with database(folder) as conn:
        conn.execute("UPDATE graph_results SET contact_json = NULL WHERE graph_run_id = 'run3' AND contact_json = '\"null\"'")
    stops("a lead with no result, no skip and no error", "neither", "run3")
    replant(folder, "run4", {one: lambda c: c.pop("run_day") and None})
    stops("a result with no run day", "day", "run4")
    quiet(lambda: e2e_run.main(["--area", fx.AREA, "--lead-set", "contact55", "--graph-run-id", "stub"], data_dir=folder))
    stops("a stub run", "stub", "stub")
    replant(folder, "run5", {})
    stops("the n8n flag does not count as expected", "old pipeline", "run5", n8n=N8N + 1)
    for name in (mc.RECORDS_FILE, mc.LABELS_FILE):
        other = copy_sheets(w.cfg, "hash_" + name[:-5])
        with open(os.path.join(other.folder, name), "ab") as f:
            f.write(b"x")
        stops(f"{name} changed after the freeze", "does not match FREEZE.txt", "run5", other)
    other = copy_sheets(w.cfg, "nofreeze")
    os.remove(os.path.join(other.folder, mc.FREEZE_FILE))
    stops("no freeze file", "FREEZE.txt not found", "run5", other)
    other = copy_sheets(w.cfg, "tag")
    cf.fill(os.path.join(other.folder, mc.LABELS_FILE), mc.LABELS_SHEET, {1: {"tag 1": "zq"}})
    cf.freeze(other)
    stops("a frozen label sheet with a problem", "label sheet has 1 problem", "run5", other)
    other = copy_sheets(w.cfg, "answer")
    cf.fill(os.path.join(other.folder, mc.RECORDS_FILE), mc.RECORDS_SHEET, {1: {mc.ANSWER: "zq"}})
    cf.freeze(other)
    stops("a frozen record sheet with a problem", "record sheet has", "run5", other)
    for tag, sql, says in (("website", "UPDATE lead_fields SET value = 'https://zqother.com/' WHERE field = 'website' AND lead_key = "
                            "(SELECT lead_key FROM hand_rows WHERE row = 1)", "website"),
                           ("version", "UPDATE schema_meta SET value = '3' WHERE key = 'schema_version'", "schema version 3")):
        where = os.path.join(SD, "db_" + tag)
        os.makedirs(where)
        shutil.copy(w.inputs.db, where)
        with database(where) as conn:
            conn.execute(sql)
        stops(f"the database's {tag} is not the expected one", says, "run5", where=where)
    where = os.path.join(SD, "db_website")
    os.makedirs(os.path.join(SD, "db_none"))
    stops("no database", "not found", "run5", where=os.path.join(SD, "db_none"))

    # ============================================================================ 7. --check-websites
    marked = copy_sheets(w.cfg, "marked")
    cf.fill(os.path.join(marked.folder, mc.LABELS_FILE), mc.LABELS_SHEET, {
        i: {k: "Zqhandcell" for k in mc.HAND_COLUMNS} for i in range(1, len(cf.CASES) + 1)})
    cf.freeze(marked)
    with open(os.path.join(marked.folder, mc.LABELS_FILE), "rb") as f:
        kept = sc.websites_on_file(f.read())
    check("only the row number and the website on file are kept of the label sheet", list(kept) == list(range(1, len(cf.CASES) + 1))
          and kept == {r[0]: r[4] for r in mc.label_rows(w.cfg, mc.read_records(w.cfg, os.path.join(w.cfg.folder, mc.RECORDS_FILE))[1])}
          and "Zqhandcell" not in repr(kept))

    def tree():
        return sorted(os.path.join(d, n) for d, _, ns in os.walk(SD) for n in ns)
    before, n = tree(), len(cf.CASES)
    code, text, _, _ = score("web", marked, folder, "--check-websites")
    check("--check-websites: all equal, exit 0, nothing written, no hand cell printed", code == 0 and tree() == before
          and f"equal {n}   different 0   missing 0" in text and "Zqhandcell" not in text)
    code, text, _, _ = score("web", marked, where, "--check-websites")
    check("--check-websites: a difference gives exit 1", code == 1 and f"equal {n - 1}   different 1   missing 0" in text)
    changed = copy_sheets(w.cfg, "web_hash")
    with open(os.path.join(changed.folder, mc.LABELS_FILE), "ab") as f:
        f.write(b"x")
    code, text, _, _ = score("web", changed, folder, "--check-websites")
    check("--check-websites refuses a changed sheet", code == 2 and "does not match FREEZE.txt" in text)

    # ============================================================================ 8. the row of two shops, built from its name only
    alone = os.path.join(SD, "name_only")
    os.makedirs(alone)
    shops = [cf.Shop(), cf.Shop(None, twin=True, confirm=True, n8n=True)]        # row 2: both of its lines have a website
    LABELS = {"none public": cf.none_public(), "email found": cf.found(cf.INFO, place=cf.LISTING), "not determined": cf.NOT_DETERMINED}
    nw, _ = quiet(lambda: cf.write_world(alone, shops, {1: cf.found(cf.fill_in(cf.INFO, 1)), 2: LABELS["none public"]}))
    built, _, _ = off.captured(lambda: ml.main(["--build"], nw.inputs))
    check("name only: the lead is built", built == 0)
    if built == 0:
        nweb, nhunter = cf.Web({1: {"/": cf.page(1, cf.INFO)}, 2: {"/": cf.page(2, cf.INFO)}}), cf.Hunter()
        code, _ = quiet(lambda: e2e_run.main(
            ["--area", fx.AREA, "--lead-set", "contact55", "--graph-run-id", "run", "--owner", "saved", "--contact", "live", "--verifier",
             "hunter", e2e_run.COST_FLAG], data_dir=alone, contact_options=cf.contact_options(nweb, DAY), hunter_send=nhunter))
        with database(alone) as conn:
            row2 = conn.execute("SELECT g.* FROM graph_results g JOIN hand_rows USING(lead_key) WHERE row = 2").fetchone()
        stored = json.loads(row2["contact_json"])
        check("name only: the run finishes, with a blank result for it", code == 0 and stored["delivered"] is None
              and stored["candidates"] == [] and stored["site"] == "none" and stored["reads"] == [] and stored["email_ready"] is False
              and json.loads(row2["intake_json"])["decision"] == "keep" and json.loads(row2["stage_status_json"])["contact"] == "ok")
        check("name only: no page is read for it and no Hunter check is made", nhunter.calls == [cf.fill_in(cf.INFO, 1)]
              and not any(x in u for u in nweb.asked for x in (cf.word(2), "zqother")))
        gates = {}
        for n, (label, outcome) in enumerate((("none public", "correct_blank"), ("email found", "miss"), ("not determined", "left_out"))):
            sheets = copy_sheets(nw.cfg, f"name_only_{n}")
            quiet(lambda: cf.write_label_sheet(sheets, {1: cf.found(cf.fill_in(cf.INFO, 1)), 2: {
                k: cf.fill_in(v, 2) if isinstance(v, str) else v for k, v in LABELS[label].items()}}))
            replant(alone, f"label{n}", {})
            code, _, got, s = score(f"label{n}", sheets, alone, n8n=1)
            gates[label] = s.get("gates")
            check(f"name only, labeled {label}: scored as {outcome}, outside D-G2, no stop", code in (0, 1)
                  and (got[2]["outcome"], got[2]["from"], got[2]["dg2"], got[2]["email_ready"], got[2]["d8"]) == (outcome, "result", "", "no", "no"))
            code, text, _, _ = score("web", sheets, alone, "--check-websites")
            check(f"name only, labeled {label}: --check-websites finds both equal", code == 0 and "equal 2   different 0   missing 0" in text)
        check("name only: the gates are the same whatever its label", gates["none public"] is not None
              and gates["none public"] == gates["email found"] == gates["not determined"])
        g = gates["none public"] or {}
        check("name only: every gate counts the other shop only", g and (g["D-G1"]["n"], g["D-G2"]["n"], g["D-G2"]["left_out"],
              g["D-G3"]["failures"], g["D-G4"]["wrong_true"], g["D-G4"]["allowed_but_false"]) == (1, 1, {}, 0, 0, 0))

    # ============================================================================ 9. what gets out
    out = ""
    for d, _, names in os.walk(os.path.join(folder, "score_contact")):
        for name in names:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                out += f.read()
    printed = "\n".join(off.OUT)
    words = [cf.word(i) for i in range(1, len(cf.CASES) + 1)]
    check("the output files hold no address, name or website", len(out) > 1000 and "@" not in out
          and not any(x in out.lower() for x in (*words, "zaspeth", "://", "zqplant")))
    check("the console shows counts only", "@" not in printed.replace("--", "") and not any(
        x in printed.lower() for x in (*words, "zaspeth", "zqplant", "ovt:", "gpl:")))
    with open(os.path.join(HERE, "score_e2e_contact.py"), encoding="utf-8") as f:
        source = f.read()
    check("the scorer decides D8 with its own code", not re.search(r"import contact_(stage|rules)|ready_blockers|verifier_result|has_notice", source)
          and re.findall(r"from contact_rules import (.*?) +#", source) == ["WEBMAIL_DOMAINS"])
    users = [n for d in (HERE, os.path.join(os.path.dirname(HERE), "src")) for n in os.listdir(d) if n.endswith(".py")
             and n not in ("score_e2e_contact.py", "test_score_e2e_contact.py", "score_e2e_route.py") and re.search(r"(import|from) +score_e2e_contact", open(os.path.join(d, n), encoding="utf-8").read())]
    check("neither the lead builder nor the run imports the scorer", users == [])
finally:
    fx.cleanup(SD)
sys.exit(check.finish())
