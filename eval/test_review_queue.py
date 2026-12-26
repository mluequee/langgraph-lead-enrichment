"""Free checks for src/review_queue.py: the review queue and the reviewer's decisions (protocol C21, C22).

    python eval/test_review_queue.py

Offline. e2e_offline is imported first (dummy keys, network guard). Ten invented leads (e2e_fixtures; coined words, 555
phones) go through the real lead graph with a fake qualify and a fake owner runner, then through the real writers. The
databases and sheets are in a new data/_test_ folder (git-ignored, as the export demands) that is removed at the end; no
real area folder is opened. Prints check names and counts only.

Mutation checks: a changed copy of the module's source runs the same scenarios; each change must fail a named one.
"""
import asyncio
import csv
import datetime
import inspect
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import e2e_fixtures as fx                         # noqa: E402  (puts src/ on the path)
import e2e_db                                     # noqa: E402
import lead_graph                                 # noqa: E402
import lead_state as ls                           # noqa: E402
import owner_node                                 # noqa: E402
import qualify_rules                              # noqa: E402
import review_queue                               # noqa: E402
import score_e2e_qualify as sq                    # noqa: E402
import source_areas                               # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

TMP = fx.scratch_dir("review_queue")
TODAY = datetime.date(2026, 12, 23)
GID = "rq-run"
PAGE = "https://vorquelle-shop.example/about"
Q_SHOP, Q_SPACE = "We are a neighborhood barbershop", "Visit us at 31 Tormundelle Ave"
LOST_QUOTE, LOST_PERSON = "Pranquilde has left us", "Pranquilde Yorvellan"      # a dropped claim: only in qualify_json
HELD_QUOTE = "One of the top 5 shops in town"                                  # holds a test undecided: not a proof
NO_RESULT = os.path.join(TMP, "no_result.md")
T = ls.QUALIFY_TESTS


# ================================================================================================ the leads
def entry(test, quote, url=PAGE):
    return {"url": url, "retrieved_at": "2026-12-22", "source_text": f"Hi. {quote}. Bye.", "test": test,
            "claim": "IS_BARBERSHOP", "quote": quote}


def qualify(decision, results, evidence, code=None, undecided=None, notes=(), **change):
    """A stored qualify result (qualify_stage.to_result's shape). results: four letters, P, F or U."""
    notes = {**{t: {"P": "quote", "F": "quote", "U": "no_quote"}[r] for t, r in zip(T, results)}, **dict(notes)}
    return {"decision": decision, "reason_code": code, "unsure_test": undecided, "evidence": evidence,
            "tests": {t: {"result": {"P": "pass", "F": "fail", "U": "undecided"}[r], "note": notes[t]}
                      for t, r in zip(T, results)},
            "operating": "no_closing_signs", "site": "own",
            "reads": [{"page_id": "p1", "kind": "home", "url": "https://vorquelle-shop.example/", "final_url": None,
                       "outcome": "read", "detail": None, "matches_lead": False},
                      {"page_id": "p2", "kind": "team", "url": "https://vorquelle-shop.example/old", "final_url": PAGE,
                       "outcome": "read", "detail": None, "matches_lead": True}],
            "chars_cut": 0, "read_failed": False, "model_error": None, "usage": {"model": None, "usd": 0.0},
            "address_differs": None, "dropped": {"quote": 1},
            "dropped_claims": [{"type": "CLOSED", "status": "current", "person": LOST_PERSON, "page_id": "p2",
                                "quote": LOST_QUOTE, "reason": "quote"}], **change}


ALL = [entry(t, Q_SHOP) for t in T]
NO_SITE = {"reads": [], "site": "none"}


def unsure(results="UUUU", evidence=(), **k):
    first = T[results.index("U")]
    return qualify("unsure", results, list(evidence), "UNSURE", first, **k)


PLAN = {   # lead number -> its qualify result (an exception is raised), or None for the stub's answer
    0: unsure("PPUU", [entry("barbershop", Q_SHOP), entry("storefront", Q_SPACE), entry("independent", HELD_QUOTE)],
              notes={"independent": "count_is_a_ranking"}),
    1: qualify("open_not_proven", "PPPU", ALL[:3], "OPEN_NOT_PROVEN"),
    2: qualify("open_not_proven", "PPPU", ALL[:3], "OPEN_NOT_PROVEN"),          # and an owner error
    3: RuntimeError(LOST_QUOTE),                                                # the qualify node fails
    4: qualify("qualified", "PPPP", ALL),                                       # and the owner node fails
    5: qualify("qualified", "PPPP", ALL),
    6: qualify("not_qualified", "FUUU", ALL[:1], "NOT_BARBERSHOP"),
    7: unsure(**NO_SITE), 8: unsure(**NO_SITE), 9: unsure(**NO_SITE), 10: unsure(**NO_SITE),
}
SPECS = [fx.spec(i, website=None if i in (7, 8) else "auto", socials=[] if i == 8 else None) for i in range(10)]
SPECS[9]["website"] = "krelzamo.booksy.example/shop"                             # a booking page, stored with no scheme
KEY = ["ovt:" + s["id"] for s in SPECS] + ["gpl:fakepid-rq"]                     # 10: a Place ID and nothing else
QUEUED = [KEY[i] for i in (0, 2, 3, 4, 7, 8, 9, 10)]


async def fake_qualify(state):
    q = PLAN[KEY.index(state["lead_key"])]
    if isinstance(q, Exception):
        raise q
    return json.loads(json.dumps(q))


async def fake_owner(state):
    i = KEY.index(state["lead_key"])
    if i == 4:
        raise RuntimeError(LOST_QUOTE)
    return {**owner_node.blank_output("stub"), **({"gp_status": "error"} if i == 2 else {})}


def make_area(folder, area=fx.AREA):
    """An area folder with the leads in e2e.db (schema 3); returns the open connection."""
    os.makedirs(folder)
    conn = e2e_db.open_db(os.path.join(folder, "e2e.db"))
    fx.overture_run(conn, SPECS, "overture-r1", "2026-12-11T00:00:00Z", area)
    fx.option_c_run(conn, [("fakepid-rq", {}, {})], "option_c-r1", "2026-12-11T01:00:00Z", area)
    return conn


AREA_DIR = os.path.join(TMP, "area")
_conn = make_area(AREA_DIR)
_graph = lead_graph.build_lead_graph(owner_runner=fake_owner, qualify_runner=fake_qualify)
FINAL = [asyncio.run(_graph.ainvoke(e2e_db.lead_to_state(_conn, k, GID, "c"))) for k in KEY]
check("setup: the leads end as planned: needs_review for the unsure ones, an owner error and two failed nodes",
      [k for k, s in zip(KEY, FINAL) if s["route"] == "needs_review"] == QUEUED
      and FINAL[1]["reason_codes"] == ["OPEN_NOT_PROVEN"] and FINAL[3]["status"] == FINAL[4]["status"] == "error")
_conn.close()


# ================================================================================================ scenarios
_no = itertools.count()


def fresh(m, area=fx.AREA):
    """(folder, connection) of a new area whose run is written with module m."""
    folder = os.path.join(TMP, f"a{next(_no)}")
    conn = make_area(folder, area)
    with e2e_db.transaction(conn):
        for s in FINAL:
            e2e_db.write_graph_result(conn, GID, s, own_transaction=False)
        m.write_rows(conn, GID, FINAL)
    return folder, conn


def cli(m, folder, *argv, area=fx.AREA, **k):
    return off.captured(lambda: m.main(["--area", area, "--graph-run-id", GID, *argv], data_dir=folder,
                                       **{"result_path": NO_RESULT, "today": TODAY, **k}))


def sheet_path(folder):
    return os.path.join(folder, "review_queue", f"{GID}.csv")


def read_sheet(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def fill(path, **decisions):
    """A copy of the sheet with cells filled in; decisions: k<lead number> -> dict of cells."""
    rows = read_sheet(path)
    for r in rows:
        r.update(decisions.get(f"k{KEY.index(r['lead_key'])}", {}))
    out = path.replace(".csv", f"_filled{next(_no)}.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, rows[0])
        w.writeheader()
        w.writerows(rows)
    return out


def decisions(conn):
    return [tuple(r)[1:8] for r in conn.execute("SELECT * FROM review_decisions ORDER BY id")]


def queue_rows(conn):
    return {r["lead_key"]: r for r in conn.execute("SELECT * FROM review_queue WHERE graph_run_id = ?", (GID,))}


def results_dump(conn):
    return [tuple(r) for r in conn.execute("SELECT * FROM graph_results ORDER BY lead_key")]


def scored(conn):
    """Every number of the qualify scorer over the run, for invented truth labels."""
    labels = {k: {sq.L2: v, sq.REASON: None} for k, v in zip(KEY, itertools.cycle(sq.L2_VALUES))}
    return sq.score_qualify(KEY, labels, sq.read_rows(conn, GID, KEY))


YES = {"decision": "qualified", "evidence_type": "google_review", "evidence_date": "2026-12-01"}
NO = {"decision": "not_qualified", "reason_code": "NOT_OPERATING", "evidence_type": "phone_call", "evidence_date": "12/5/2026"}
SKIP = {"decision": "cannot_tell"}


def queue_scenarios(m):
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    folder, conn = fresh(m)
    rows = queue_rows(conn)
    ck("queue: every needs_review lead has one row, and no other lead", sorted(rows) == sorted(QUEUED))
    ck("queue: an open_not_proven lead has no row for that alone, and one after an owner error", KEY[1] not in rows
       and json.loads(rows[KEY[2]]["reason_codes_json"]) == ["OPEN_NOT_PROVEN", owner_node.OWNER_GP_ERROR])
    ck("queue: a tests-proven entry is the test, quote, URL and date, for passed tests only",
       json.loads(rows[KEY[0]]["proven_json"]) == [
           {"test": "barbershop", "quote": Q_SHOP, "url": PAGE, "date": "2026-12-22"},
           {"test": "storefront", "quote": Q_SPACE, "url": PAGE, "date": "2026-12-22"}])
    ck("queue: the missing tests carry a fixed code", json.loads(rows[KEY[0]]["missing_json"]) == [
        {"test": "independent", "code": "count_is_a_ranking"}, {"test": "operating", "code": "no_quote"}])
    ck("queue: after a failed qualify node all four tests are missing, with that code",
       json.loads(rows[KEY[3]]["proven_json"]) == []
       and json.loads(rows[KEY[3]]["missing_json"]) == [{"test": t, "code": "qualify_error"} for t in T])
    ck("queue: a lead that passed every test but failed later has nothing missing",
       json.loads(rows[KEY[4]]["missing_json"]) == [] and len(json.loads(rows[KEY[4]]["proven_json"])) == 4)
    held = m.build_row({**FINAL[0], "qualify": unsure("UUUU", [entry("barbershop", Q_SHOP)], notes={"barbershop": "quote"})})
    ck("queue: a quote that leaves a test undecided is not a proof", held["proven"] == []
       and held["missing"][0] == {"test": "barbershop", "code": "quote_undecided"})
    late = m.build_row({**FINAL[6], "route": "needs_review"})
    ck("queue: a failed test is not proven; its code says so", late["proven"] == []
       and late["missing"][0] == {"test": "barbershop", "code": "failed"})
    ck("queue: a lead whose qualify stage did not run (stub) has the code not_run",
       {x["code"] for x in m.build_row({**FINAL[0], "qualify": None, "stage_status": {"qualify": "placeholder"}})["missing"]}
       == {"not_run"})

    # ---- the link
    link = {i: (rows[KEY[i]]["link_kind"], rows[KEY[i]]["link"]) for i in (0, 3, 7, 8, 9, 10)}
    ck("link: first the page that shows the shop, where it ended up", link[0] == ("shop_page", PAGE))
    ck("link: else the stored website", link[3] == ("website", SPECS[3]["website"]))
    ck("link: a booking page counts as the website, and gets a scheme", link[9] == ("website", "http://" + SPECS[9]["website"]))
    ck("link: else a stored social page", link[7] == ("social", SPECS[7]["socials"][0]))
    kind, url = link[8]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url or "").query))
    ck("link: else a map search for the stored name and address", kind == "map_search"
       and url.startswith("https://www.google.com/maps/search/?api=1&query=")
       and query.get("query") == f"{SPECS[8]['name']}, {SPECS[8]['street']}, Charlotte, NC, 28202")
    kind, url = link[10]
    ck("link: a lead that is only a Place ID gets a map link to that ID", kind == "map_search"
       and dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url or "").query)).get("query_place_id") == "fakepid-rq")
    google = ls.source_field("https://quessmora.example/", "google_place_id")
    state = {**FINAL[8], "website": google, "socials": {"x": google}, "business_name": ls.source_field("Quessmora", "google_place_id")}
    ck("link: no value from a Google source is used", "uessmora" not in json.dumps(m.build_row(state)))
    bad = {**FINAL[8], "website": ls.source_field("javascript:alert(1)", "overture")}
    ck("link: a stored website that is no web address is passed over", m.build_row(bad)["link_kind"] == "map_search")

    # ---- the sheet
    rc, text, exc = cli(m, folder, "--export")
    sheet = read_sheet(sheet_path(folder)) if rc == 0 else []
    ck("export: exit 0, one line per queue row, the count printed", exc is None and rc == 0
       and [r["lead_key"] for r in sheet] == sorted(QUEUED) and f"rows {len(QUEUED)}" in text)
    ck("export: the sheet sits in review_queue under the area folder", os.listdir(os.path.join(folder, "review_queue"))
       == [f"{GID}.csv"])
    one = {r["lead_key"]: r for r in sheet}.get(KEY[0], {})
    ck("export: a line has the shop, the proofs, the missing tests and the link, and empty decision cells",
       one.get("name") == SPECS[0]["name"] and SPECS[0]["street"] in one["address"] and one["link"] == PAGE
       and one["proven"].split("\n")[0] == f'barbershop: "{Q_SHOP}" ({PAGE}, 2026-12-22)'
       and one["missing"].split("\n") == ["independent: count_is_a_ranking", "operating: no_quote"]
       and [one[c] for c in ("decision", "reason_code", "evidence_type", "evidence_date")] == [""] * 4)
    before = open(sheet_path(folder), "rb").read() if sheet else b""
    rc, text, exc = cli(m, folder, "--export")
    ck("export: an existing sheet is never overwritten", exc is None and rc == 2 and "already exists" in text
       and open(sheet_path(folder), "rb").read() == before)

    # ---- the sheet only goes where git ignores it
    def refused(path, **k):
        try:
            m.export_sheet(conn, GID, path, **k)
        except m.Refused:
            return not os.path.exists(os.path.dirname(path))
        return False
    with tempfile.TemporaryDirectory(prefix="test_review_queue_") as other:
        ck("export: a path outside data/ is refused, no folder made", refused(os.path.join(other, "q", "s.csv"))
           and refused(os.path.join(ROOT, "eval", "_never_made", "s.csv")))
        subprocess.run(["git", "init", "-q", other], check=True, capture_output=True)
        inside = os.path.join(other, "data", "area", "s.csv")
        ck("export: a path in data/ that git does not ignore is refused, no folder made", refused(inside, root=other))
        with open(os.path.join(other, ".gitignore"), "w") as fh:
            fh.write("data/\n")
        ignored = os.path.join(other, "data", "area", "s2.csv")
        ck("export: a path there is written once git ignores it", m.export_sheet(conn, GID, ignored, root=other) == len(QUEUED)
           and os.path.isfile(ignored))

    # ---- dropped claims (C21)
    queue_text = json.dumps([tuple(r) for r in rows.values()])
    ck("dropped: neither quote nor person is in a queue row or the sheet", not any(
        x in queue_text or x.encode() in before for x in (LOST_QUOTE, LOST_PERSON)) and before)
    ck("dropped: they are in the graph result, where C21 puts them", LOST_QUOTE in json.dumps(results_dump(conn)))

    conn.execute("UPDATE lead_fields SET value = '=1+1' WHERE lead_key = ? AND field = 'business_name'", (KEY[0],))
    conn.execute("UPDATE lead_fields SET source = 'google_place_id' WHERE lead_key = ? AND field = 'business_name'", (KEY[2],))
    os.remove(sheet_path(folder))
    cli(m, folder, "--export")
    names = {r["lead_key"]: r["name"] for r in read_sheet(sheet_path(folder))}
    ck("export: a cell that starts like a formula is written as text", names[KEY[0]] == "'=1+1")
    ck("export: a value from a Google source is left out", names[KEY[2]] == "")
    conn.close()
    return out


def decision_scenarios(m):
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    folder, conn = fresh(m)
    cli(m, folder, "--export")
    path = sheet_path(folder)
    results, queue, score = results_dump(conn), [tuple(r) for r in queue_rows(conn).values()], scored(conn)
    good = fill(path, k0=YES, k2=NO, k7=SKIP)
    rc, text, exc = cli(m, folder, "--import", good, "--reviewer", "ML")
    ck("import: the filled lines are stored, the empty ones left out", exc is None and rc == 0 and decisions(conn) == [
        (GID, KEY[0], "qualified", None, "google_review", "2026-12-01", "ML"),
        (GID, KEY[2], "not_qualified", "NOT_OPERATING", "phone_call", "2026-12-05", "ML"),
        (GID, KEY[7], "cannot_tell", None, None, None, "ML")]
        and "stored 3   unchanged 0" in text)
    ck("import: a decision changes no graph result, no queue row and no score", results_dump(conn) == results
       and [tuple(r) for r in queue_rows(conn).values()] == queue and scored(conn) == score)
    rc, text, exc = cli(m, folder, "--import", good, "--reviewer", "ML")
    ck("import: the same sheet again stores nothing", rc == 0 and len(decisions(conn)) == 3
       and "stored 0   unchanged 3" in text)
    rc, text, exc = cli(m, folder, "--import", fill(path, k0=NO), "--reviewer", "ML")
    ck("import: a changed decision is added and the first one stays", rc == 0 and [d[2] for d in decisions(conn)
                                                                                   if d[1] == KEY[0]] == ["qualified", "not_qualified"])
    n = len(decisions(conn))
    for sql in ("UPDATE review_decisions SET decision = 'qualified'", "DELETE FROM review_decisions"):
        try:
            conn.execute(sql)
            refused = False
        except Exception:
            refused = True
        ck(f"decisions: append-only, {sql.split()[0]} is refused by the database", refused and len(decisions(conn)) == n)

    def bad(label, code, **cells):
        rc, text, exc = cli(m, folder, "--import", fill(path, k0=cells, k7=SKIP), "--reviewer", "ML")
        ck(f"import: refused, and nothing of the sheet stored: {label}", exc is None and rc == 2 and code in text
           and len(decisions(conn)) == n)
    bad("an unknown decision", "decision 1", **{**YES, "decision": "maybe"})
    bad("cells filled in but no decision", "decision 1", **{**YES, "decision": ""})
    bad("not_qualified with no reason code", "reason_code 1", **{**NO, "reason_code": ""})
    bad("not_qualified with UNSURE as its reason", "reason_code 1", **{**NO, "reason_code": "UNSURE"})
    bad("qualified with a reason code", "reason_code 1", **{**YES, "reason_code": "NOT_OPERATING"})
    bad("no evidence type", "evidence_type 1", **{**YES, "evidence_type": ""})
    bad("free text as evidence type (it could hold Google text)", "evidence_type 1",
        **{**YES, "evidence_type": "Google says: great cuts"})
    bad("no evidence date", "evidence_date 1", **{**YES, "evidence_date": ""})
    bad("a date that is not a date", "evidence_date 1", **{**YES, "evidence_date": "last week"})
    bad("a date in the future", "evidence_date 1", **{**YES, "evidence_date": "2026-12-24"})
    twice, rows = fill(path, k0=YES), None
    rows = [r for r in read_sheet(twice) if r["lead_key"] == KEY[0]]
    for label, code, change in (("a lead listed twice", "repeated 1", {}),
                                ("a lead that is not in this run's queue", "not_in_queue 1", {"lead_key": KEY[5]})):
        with open(twice, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, rows[0])
            w.writeheader()
            w.writerows([rows[0], {**rows[0], **change}])
        rc, text, exc = cli(m, folder, "--import", twice, "--reviewer", "ML")
        ck(f"import: refused, and nothing of the sheet stored: {label}", exc is None and rc == 2 and code in text
           and len(decisions(conn)) == n)
    with open(twice, "w", encoding="utf-8") as fh:
        fh.write("a,b\n1,2\n")
    ck("import: a file that is not the sheet is refused", cli(m, folder, "--import", twice, "--reviewer", "ML")[0] == 2)
    ck("import: a missing file, and a missing or odd reviewer, are refused", [cli(m, folder, *a)[0] for a in (
        ("--import", path + "x", "--reviewer", "ML"), ("--import", good), ("--import", good, "--reviewer", "M\nL"))] == [2] * 3)
    conn.close()

    # ---- no Nashville decision before the Nashville result (C22)
    source_areas.AREAS["nashville_test"] = source_areas.Area(
        name="nashville_test", lon_lo=-87.1, lon_hi=-86.5, lat_lo=35.9, lat_hi=36.4, data_dir="data/_never_made")
    try:
        folder, conn = fresh(m, "nashville_test")
        cli(m, folder, "--export", area="nashville_test")
        filled = fill(sheet_path(folder), k0=YES)
        rc, text, exc = cli(m, folder, "--import", filled, "--reviewer", "ML", area="nashville_test")
        ck("holdout: a decision is refused while the result file does not exist", exc is None and rc == 2
           and "E2E_HOLDOUT_RESULT.md" in text and decisions(conn) == [])
        rc, text, exc = cli(m, folder, "--import", filled, "--reviewer", "ML")
        ck("holdout: naming the dev area does not get around it: the leads' own area counts", exc is None and rc == 2
           and decisions(conn) == [])
        recorded = os.path.join(TMP, "recorded.md")
        with open(recorded, "w", encoding="utf-8") as fh:
            fh.write("recorded\n")
        rc, text, exc = cli(m, folder, "--import", filled, "--reviewer", "ML", area="nashville_test", result_path=recorded)
        ck("holdout: with the result recorded the decision is stored", rc == 0 and len(decisions(conn)) == 1)
        conn.close()
    finally:
        del source_areas.AREAS["nashville_test"]
    return out


for _label, _ok in queue_scenarios(review_queue) + decision_scenarios(review_queue):
    check(_label, _ok)

check("holdout: the default result file is the protocol's eval/E2E_HOLDOUT_RESULT.md",
      inspect.signature(review_queue.main).parameters["result_path"].default
      == os.path.join(ROOT, "eval", "E2E_HOLDOUT_RESULT.md") == review_queue.HOLDOUT_RESULT)
_src = open(os.path.join(ROOT, "src", "qualify_rules.py"), encoding="utf-8").read()
_notes = set(re.findall(r'TestResult\("undecided", [^"\n]*"(\w+)"\)', _src))
check(f"codes: every note the rules give an undecided test has its queue code ({len(_notes)} found)", len(_notes) >= 7
      and _notes <= set(review_queue.MISSING_CODES) and hasattr(qualify_rules, "decide"))

# ---- commands that must not touch a file
_dir, _c = fresh(review_queue)
_c.close()
_rc, _text, _exc = off.captured(lambda: review_queue.main(["--area", "charlotte_dev", "--graph-run-id", "other", "--export"],
                                                          data_dir=_dir))
check("export: a run with no queue row is refused, no file made", _rc == 2 and not os.path.exists(os.path.join(_dir, "review_queue")))
check("cli: a run id that is no file name is refused", off.captured(lambda: review_queue.main(
    ["--area", "charlotte_dev", "--graph-run-id", "../x", "--export"], data_dir=_dir))[0] == 2)
_old = os.path.join(TMP, "v2")
os.makedirs(_old)
_c = e2e_db.connect(os.path.join(_old, "e2e.db"))
e2e_db.migrate(_c, target=2)
_c.close()
_bytes = open(os.path.join(_old, "e2e.db"), "rb").read()
_sheet = os.path.join(TMP, "any.csv")
open(_sheet, "w").close()
_rcs = [cli(review_queue, _old, *a)[0] for a in (("--export",), ("--import", _sheet, "--reviewer", "ML"))]
check("cli: a version 2 database is refused and not migrated", _rcs == [2, 2]
      and open(os.path.join(_old, "e2e.db"), "rb").read() == _bytes)
check("cli: no database is refused and none is made", cli(review_queue, os.path.join(TMP, "none"), "--export")[0] == 2
      and not os.path.exists(os.path.join(TMP, "none")))

# ---- the scorer's files (C21)
_dir, _c = fresh(review_queue)
_labels = {k: {sq.L2: v, sq.REASON: None} for k, v in zip(KEY, itertools.cycle(sq.L2_VALUES))}
_rows = sq.read_rows(_c, GID, KEY)
_out = os.path.join(TMP, "score")
sq.write_output(_out, KEY, _labels, _rows, sq.score_qualify(KEY, _labels, _rows))
_files = "".join(open(os.path.join(_out, f), encoding="utf-8").read() for f in sorted(os.listdir(_out)))
check("dropped: neither quote nor person is in the scorer's files; the count is", LOST_QUOTE not in _files
      and LOST_PERSON not in _files and '"dropped"' in _files and "claims_dropped" in _files)
_c.close()


# ================================================================================================ mutations
def mutant(*changes):
    """A copy of src/review_queue.py with each (old, new) applied; every old text must occur exactly once."""
    path = os.path.join(ROOT, "src", "review_queue.py")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    for old, new in changes:
        if text.count(old) != 1:
            return None
        text = text.replace(old, new)
    mod = types.ModuleType("review_queue_mutant")
    mod.__file__ = path
    exec(compile(text, "review_queue_mutant", "exec"), mod.__dict__)
    return mod


MUTATIONS = [   # (name, scenarios, changes, start of a check that must fail)
    ("every lead queued", queue_scenarios, [('if s.get("route") == "needs_review"', "if True")], "queue: every needs_review lead"),
    ("a quote of an undecided test shown as proof", queue_scenarios,
     [('if r.get("result") == "pass" and quotes:', "if quotes:")], "queue: a tests-proven entry"),
    ("dropped claims shown in the queue", queue_scenarios,
     [('"reason_codes": list(state.get("reason_codes") or [])', '"reason_codes": list(state.get("reason_codes") or []) '
       '+ [c["quote"] for c in q.get("dropped_claims") or []]')], "dropped: neither quote nor person"),
    ("a page of another shop linked", queue_scenarios, [('if r.get("matches_lead"):', "if True:")], "link: first the page"),
    ("Google values used", queue_scenarios, [(' if f.get("source") != "google_place_id" else None', "")],
     "link: no value from a Google source"),
    ("a formula cell written as it is", queue_scenarios, [('text.startswith(FORMULA_START)', "False")],
     "export: a cell that starts like a formula"),
    ("the sheet written without asking git", queue_scenarios, [("if git.returncode != 0:", "if False:")],
     "export: a path in data/ that git does not ignore"),
    ("the holdout rule trusts the area name given", decision_scenarios,
     [("if areas - set(DEV_AREAS) and", "if False and")], "holdout: a decision is refused"),
    ("the same decision stored twice", decision_scenarios, [("if last is not None and tuple(last) == values:", "if False:")],
     "import: the same sheet again"),
    ("a bad line skipped and the rest stored", decision_scenarios, [("if errors:", "if False:")],
     "import: refused, and nothing of the sheet stored"),
]
for _name, _run, _changes, _want in MUTATIONS:
    _mod = mutant(*_changes)
    if _mod is None:
        check(f"mutation '{_name}': each replaced text occurs exactly once", False)
        continue
    _bad = [label for label, ok in _run(_mod) if not ok]
    check(f"mutation '{_name}': caught by its named check ({len(_bad)} fail)", any(x.startswith(_want) for x in _bad))

# ================================================================================================ output
_all = "\n".join(off.OUT)
check("output: no name, quote, person, address word, URL or lead key in any captured output",
      not any(w.lower() in _all.lower() for w in (*fx.COINED, LOST_QUOTE, LOST_PERSON, Q_SHOP, "tormundelle", "qelmor",
                                                  "http", "ovt:", "gpl:", "fakepid")))
_imports = set(re.findall(r"^\s*(?:import|from) (\w+)", open(os.path.join(ROOT, "src", "review_queue.py"),
                                                              encoding="utf-8").read(), re.M))
check("layout: review_queue has no network, model or Get Persons import", not _imports & {
    "requests", "httpx", "anthropic", "graph", "run", "page_fetch", "qualify_model", "qualify_stage"})

fx.cleanup(TMP)
check("cleanup: the data/_test_ folder is gone", not os.path.exists(TMP))
sys.exit(check.finish())
