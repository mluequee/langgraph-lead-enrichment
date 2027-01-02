"""Free checks for phase 5 part 4: the route rule in the lead graph, the duplicate pass over a run, schema 5 and the review
queue (protocol eval/E2E_PROTOCOL.md, Appendix E: E3, E5, E10, E11, E14 and E16).

    python eval/test_route_stage.py

Offline. e2e_offline is imported first (dummy keys, network guard). Fixtures are invented: coined words, coined .com domains,
555 numbers. Every database and checkpoint is new, in a temp folder. Output is check names and counts only.

Most cases go through src/e2e_run.py itself: a real database, the real graph, the real writers. Only the three paid or online
stages are replaced, by runners that return results in the stored shape (the contact results are made by the real
contact_rules and contact_stage). Every expected answer is typed by hand.
"""
import asyncio
import contextlib
import copy
import datetime
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import e2e_fixtures as fx                         # noqa: E402  (puts src/ on the path)
import contact_rules                              # noqa: E402
import contact_stage                              # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_run                                    # noqa: E402
import hunter_verify as hv                        # noqa: E402
import lead_graph                                 # noqa: E402
import lead_state                                 # noqa: E402
import owner_node                                 # noqa: E402
import page_fetch                                 # noqa: E402
import qualify_stage                              # noqa: E402
import route_rules                                # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
TMP = _tmp.name

DAY = datetime.date(2026, 12, 30)                 # the contact run, and the route day unless a case says otherwise
NAMES = {"drim": "Drimvossel", "quath": "Quathrenby", "ulm": "Ulmscarrow", "velt": "Veltrimmon"}
COINED = (*(n.lower() for n in NAMES.values()), *(n.lower() for n in fx.COINED), "qelmor")
PAIR_SITE, PHONE_A, PHONE_B, TRIO_SITE = (f"https://{w}.com/" for w in ("drimvossel", "quathrenby", "brackolin", "ulmscarrow"))


# ================================================================================================ the stage results

def fit(decision, reason=None, test=None, quotes=(), **more):
    q = {"decision": decision, "reason_code": reason, "unsure_test": test, "read_failed": False, "address_differs": None,
         "evidence": [{"url": url, "retrieved_at": "2026-12-30", "source_text": f"Hi. {quote}. Bye.", "test": "storefront",
                       "claim": "OWN_SPACE", "quote": quote} for url, quote in quotes],
         "tests": {t: {"result": "pass", "note": "quote"} for t in lead_state.QUALIFY_TESTS}, "reads": [], **more}
    lead_state.validate_qualify(q)
    return q


def contact(*addresses, day=DAY, status="valid"):
    """A contact result made on `day` by the real rules, for addresses on the shop's own page. The first is checked that day."""
    finds = [contact_rules.Find(a, "site", "text", "https://x.com/", "2026-12-30", f"Write to {a}", False, False) for a in addresses]
    d = contact_rules.decide(finds, addresses[0].split("@")[1] if addresses else None, None, lambda domain: "yes")
    d = contact_rules.verify_delivery(d, lambda a: hv._record("answered", day.isoformat(), {
        "status": status, "smtp_check": True, "block": False, "webmail": False}))
    lead = qualify_stage.lead_facts({"lead_key": "x"})
    return contact_stage.to_result(d, page_fetch.SiteRead("own", (), 0), lead, {}, 0, day)


def quoted(number, url):
    return [(url, f"Visit us at {100 + number} Qelmor St")]


OPEN = fit("open_not_proven", "OPEN_NOT_PROVEN")
MAIL = contact("info@drimvossel.com")
GP_ERROR = {"gp_status": "error"}

# lead number -> (qualify result, contact result, owner change). An exception is raised by its stage.
PLAN = {
    1: (fit("qualified"), MAIL, {}),                                                        # email_ready
    2: (OPEN, contact(), {}),                                                               # phone_or_visit, CALL
    3: (OPEN, contact(), {}),                                                               # no phone: VISIT
    4: (fit("unsure", "UNSURE", "operating"), MAIL, {}),                                    # needs_review, ready address or not
    5: (fit("not_qualified", "NOT_BARBERSHOP"), MAIL, {}),                                  # not_a_fit
    6: (RuntimeError("Drimvossel"), MAIL, {}),                                              # the qualify stage fails
    7: (fit("qualified"), MAIL, GP_ERROR),                                                  # Get Persons fails
    8: (fit("qualified"), contact(), {}),                                                   # no phone, no address: NO_CONTACT_DETAILS
    9: (fit("qualified"), MAIL, {}),                                                        # closed: intake skips it
    10: (fit("qualified"), None, {}),                                                       # contact stored nothing
    20: (fit("qualified", quotes=quoted(20, PAIR_SITE)), contact(), {}),                    # 20 and 21: one shop, confirmed
    21: (fit("qualified", quotes=quoted(20, PAIR_SITE)), MAIL, {}),
    30: (fit("qualified"), MAIL, {}),                                                       # 30 and 31: unconfirmed
    31: (fit("unsure", "UNSURE", "operating"), contact(), {}),
    40: (fit("qualified", quotes=quoted(40, TRIO_SITE)), MAIL, {}),                         # 40, 41 and 42: a group of three
    41: (fit("qualified", quotes=quoted(40, TRIO_SITE)), MAIL, {}),
    42: (fit("qualified", quotes=quoted(40, TRIO_SITE)), MAIL, {}),
}


def spec(n):
    s = fx.spec(n, name=NAMES["velt"] + f" Barber {n}")
    if n in (3, 8):
        s["phone"] = None
    if n == 8:
        s.update(locality=None, no_address=True)
    for base, name, sites in ((20, "drim", (PAIR_SITE,) * 2), (30, "quath", (PHONE_A, PHONE_B)), (40, "ulm", (TRIO_SITE,) * 3)):
        if 0 <= n - base < len(sites):
            s.update(name=NAMES[name] + " Barber", street=f"{100 + base} Qelmor St", phone=f"+17045550{base:03d}",
                     website=sites[n - base])
    return s


def key(n):
    return f"ovt:fx{n:04d}"


ALL = [key(n) for n in PLAN]


def number(state):
    return int(state["lead_key"][-4:])


class Stage:
    """A stage's runner over PLAN. stop_on: the lead at which the process 'dies' (an infrastructure stop)."""
    is_stub = False

    def __init__(self, part, stop_on=None):
        self.part, self.stop_on, self.calls = part, stop_on, []

    async def __call__(self, state):
        n = number(state)
        self.calls.append(n)
        if n == self.stop_on:
            raise qualify_stage.RunStop()
        result = PLAN[n][self.part]
        if isinstance(result, Exception):
            raise result
        return {**owner_node.blank_output("saved"), **result} if self.part == 2 else copy.deepcopy(result)


def make_area(name):
    """A new area folder whose database holds the planted leads, grouped by the real B6 code; lead 9 is closed."""
    folder = os.path.join(TMP, name)
    os.makedirs(folder)
    path = fx.make_db(os.path.join(folder, "e2e.db"), [spec(n) for n in PLAN])
    conn = e2e_db.connect(path)
    with e2e_db.transaction(conn):
        conn.execute("UPDATE leads SET attrs_json = json_set(attrs_json, '$.operating_status', 'permanently_closed') "
                     "WHERE lead_key = ?", (key(9),))
        e2e_db.recompute_address_groups(conn, fx.AREA)
    conn.close()
    return folder


@contextlib.contextmanager
def stages(qualify, contacts):
    """The stub runners that e2e_run builds are replaced by these."""
    saved = qualify_stage.StubQualifyRunner, contact_stage.StubContactRunner
    qualify_stage.StubQualifyRunner, contact_stage.StubContactRunner = (lambda: qualify), (lambda: contacts)
    try:
        yield
    finally:
        qualify_stage.StubQualifyRunner, contact_stage.StubContactRunner = saved


def run(folder, gid, *argv, keys=None, day=DAY, stop_on=None, real_stubs=False):
    """e2e_run.main on the planted leads: (exit code, its text, {lead number: stored row})."""
    argv = ["--area", fx.AREA, "--graph-run-id", gid, *argv]
    if keys is not None:
        path = os.path.join(TMP, f"{gid}_keys.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(key(n) + "\n" for n in keys))
        argv += ["--keys-file", path]

    def call():
        if real_stubs:
            return e2e_run.main(argv, data_dir=folder, route_options={"today": day})
        with stages(Stage(0, stop_on), Stage(1)):
            return e2e_run.main(argv, data_dir=folder, owner_runner=Stage(2), route_options={"today": day})
    rc, text, exc = off.captured(call)
    if exc is not None:
        raise exc
    return rc, text, rows(folder, gid)


def rows(folder, gid):
    conn = e2e_db.connect(os.path.join(folder, "e2e.db"))
    try:
        out = {}
        for r in conn.execute("SELECT * FROM graph_results WHERE graph_run_id = ?", (gid,)):
            row = dict(r)
            row.update({k[:-5]: json.loads(v) if v is not None else None for k, v in row.items() if k.endswith("_json")},
                       route=r["route"], routed=json.loads(r["route_json"]) if r["route_json"] else None)
            out[int(r["lead_key"][-4:])] = row
        return out
    finally:
        conn.close()


def queue(folder, gid):
    conn = e2e_db.connect(os.path.join(folder, "e2e.db"))
    try:
        return {int(r["lead_key"][-4:]): {k: json.loads(r[f"{k}_json"]) for k in ("reason_codes", "proven", "missing")}
                | {"link_kind": r["link_kind"]} for r in conn.execute("SELECT * FROM review_queue WHERE graph_run_id = ?", (gid,))}
    finally:
        conn.close()


def read(folder, *parts):
    with open(os.path.join(folder, "checkpoints", *parts), encoding="utf-8") as fh:
        return fh.read()


def report(label, fn):
    res, _, exc = off.captured(fn)
    check(f"{label} ran to the end{f' ({type(exc).__name__}: {str(exc)[:120]})' if exc else ''}", exc is None)
    for name, ok in res or []:
        check(name, ok)


SINGLE = [n for n in PLAN if n < 20]


# ================================================================================================= 1. without --route rule

def without_the_rule():
    folder = make_area("stub")
    rc, text, got = run(folder, "s1", keys=SINGLE)
    rc2, text2, got2 = run(folder, "s2", "--route", "stub", keys=SINGLE)
    return [
        ("stub: the run is as before: needs_review for an error or UNSURE, no route for the rest", rc == 0 and {
            n: (r["status"], r["route"]) for n, r in got.items()} == {
                1: ("ok", None), 2: ("ok", None), 3: ("ok", None), 4: ("needs_review", "needs_review"), 5: ("ok", None),
                6: ("error", "needs_review"), 7: ("needs_review", "needs_review"), 8: ("ok", None), 9: ("ok", None),
                10: ("ok", None)}),
        ("stub: route_json stays empty and score_route stays a placeholder", all(
            r["routed"] is None and r["stage_status"]["score_route"] == "placeholder" for r in got.values())),
        ("stub: the rule adds no reason code", got[8]["reason_codes"] == got[10]["reason_codes"] == []),
        ("stub: the console has no line of the route rule", "route rule" not in text and "duplicates" not in text),
        ("stub: nothing about the route is in the run's manifest", "route" not in read(folder, "s1.keys.txt")),
        ("stub is the default: naming it gives the same rows and manifest", rc2 == 0 and read(folder, "s2.keys.txt") == read(
            folder, "s1.keys.txt") and [(r["route"], r["status"], r["reason_codes"]) for r in got2.values()]
            == [(r["route"], r["status"], r["reason_codes"]) for r in got.values()]),
    ]


report("without the rule", without_the_rule)


# ================================================================================================= 2. the rule in a run

def routed(route, codes, task, checks=(), source=None, not_for_email=False, duplicate=None, day="2026-12-30"):
    return {"route": route, "route_day": day, "reason_codes": codes, "task": task, "checks": list(checks),
            "email_source": source, "not_for_email": not_for_email, "duplicate": duplicate}


WANT = {   # lead -> (status, route_json), typed from E3, E5, E7 and E8
    1: ("ok", routed("email_ready", [], "EMAIL", ["CONFIRM_EMAIL_OWNER"], "own_site")),
    2: ("ok", routed("phone_or_visit", ["OPEN_NOT_PROVEN", "NO_EMAIL_FOUND"], "CALL", ["CONFIRM_OPEN"])),
    3: ("ok", routed("phone_or_visit", ["OPEN_NOT_PROVEN", "NO_EMAIL_FOUND"], "VISIT", ["CONFIRM_OPEN"])),
    4: ("needs_review", routed("needs_review", ["UNSURE"], "REVIEW", source="own_site")),
    5: ("ok", routed("not_a_fit", ["NOT_BARBERSHOP"], "NONE")),
    6: ("error", routed("needs_review", ["NODE_ERROR:qualify:RuntimeError"], "REVIEW")),
    7: ("error", routed("needs_review", ["OWNER_GP_ERROR"], "REVIEW", source="own_site")),
    8: ("needs_review", routed("needs_review", ["NO_CONTACT_DETAILS", "NO_EMAIL_FOUND"], "REVIEW", ["FIND_CONTACT"])),
    9: ("ok", routed("not_a_fit", ["INTAKE_CLOSED"], "NONE")),
    10: ("needs_review", routed("needs_review", ["MISSING_RESULT:contact"], "REVIEW")),
}
LINE = {1: "line 6, email-ready", 2: "line 7, a phone", 3: "line 7, an address only", 4: "line 5, unsure with a ready address",
        5: "line 3, not_qualified", 6: "line 1, a failed stage ends error", 7: "line 1, a Get Persons failure ends error",
        8: "line 8, no contact details", 9: "line 2, an intake skip", 10: "line 4, no contact result"}


def with_the_rule():
    folder = make_area("rule")
    rc, text, got = run(folder, "r1", "--route", "rule", keys=SINGLE)
    out = [("rule: the run ends with exit 0 and a row for each lead", rc == 0 and sorted(got) == SINGLE)]
    for n, (status, want) in WANT.items():
        out.append((f"E3 {LINE[n]}: status, route and everything stored with it",
                    (got[n]["status"], got[n]["route"], got[n]["routed"]) == (status, want["route"], want)))
    out += [
        ("E3: the lead's reason codes are the stored ones, each once", all(
            r["reason_codes"] == r["routed"]["reason_codes"] for r in got.values())),
        ("rule: score_route is a stage that ran", {r["stage_status"]["score_route"] for r in got.values()} == {"ok"}),
        ("E11, E6(d): route_json holds no address, name or phone", not any(
            w in json.dumps(r["routed"]).lower() for r in got.values() for w in (*COINED, "@", "555"))),
        ("rule: the mode is on the run's manifest, as its last line", read(folder, "r1.keys.txt").endswith("route: rule\n")),
    ]
    # ---- the review queue (C22, E13)
    q = queue(folder, "r1")
    out += [
        ("C22: a queue row for every needs_review lead and no other", sorted(q) == [4, 6, 7, 8, 10]
         and "review queue rows written 5" in text),
        ("C22: no contact details: the row names the reason and has a link to check",
         q[8]["reason_codes"] == ["NO_CONTACT_DETAILS", "NO_EMAIL_FOUND"] and q[8]["link_kind"] == "website"),
        ("C22: a missing contact result: the row names the stage", q[10]["reason_codes"] == ["MISSING_RESULT:contact"]),
    ]
    # ---- the console
    out += [
        ("console: the routes are counted", "route rule: email_ready 1   phone_or_visit 2   needs_review 5   not_a_fit 2" in text),
        ("console: the route day is shown", "route day 2026-12-30" in text),
        ("E5(c): beside the email_ready count stand the sources, and that it is no proof of who owns the address",
         "email_ready by source: own_site 1   (the mailbox takes mail; this does not prove that the address is the shop's)" in text),
        ("C19(c): open_not_proven leads are counted under their own code", "OPEN_NOT_PROVEN 2" in text),
        ("console: the tasks and checks are counted", "route tasks: EMAIL 1   CALL 1   VISIT 1   REVIEW 5   NONE 2" in text
         and "route checks: CONFIRM_OPEN 2   CONFIRM_EMAIL_OWNER 1   FIND_CONTACT 1" in text),
        ("console: no lead key", "ovt:" not in text),
    ]
    return out


report("with the rule", with_the_rule)


def stubs_with_the_rule():
    """What E12 writes down for a run whose stages were stubs, and the owner's own missing result."""
    folder = make_area("rule_stubs")
    rc, _, got = run(folder, "r2", "--route", "rule", keys=[1, 9], real_stubs=True)
    q = queue(folder, "r2")
    return [
        ("E3 line 4: qualify, owner and contact are stubs: each missing result is named and the lead is for review",
         rc == 0 and (got[1]["status"], got[1]["routed"]) == ("needs_review", routed("needs_review", [
             "MISSING_RESULT:qualify", "MISSING_RESULT:owner", "MISSING_RESULT:contact"], "REVIEW"))),
        ("E3 line 2: an intake skip is not_a_fit there too, with no missing result", (got[9]["status"], got[9]["routed"])
         == ("ok", routed("not_a_fit", ["INTAKE_CLOSED"], "NONE"))),
        ("C22: a lead with missing results gets a queue row that names the stages, with every test not_run", sorted(q) == [1]
         and q[1]["reason_codes"] == ["MISSING_RESULT:qualify", "MISSING_RESULT:owner", "MISSING_RESULT:contact"]
         and q[1]["proven"] == [] and [m["code"] for m in q[1]["missing"]] == ["not_run"] * 4),
    ]


report("the rule over stub stages", stubs_with_the_rule)


def route_day():
    folder = make_area("day")
    day30, day31 = DAY + datetime.timedelta(days=30), DAY + datetime.timedelta(days=31)
    _, _, a = run(folder, "d30", "--route", "rule", keys=[1], day=day30)
    _, _, b = run(folder, "d31", "--route", "rule", keys=[1], day=day31)
    return [
        ("E5(b): a check 30 days old on the route day counts, and that day is stored", a[1]["routed"] == routed(
            "email_ready", [], "EMAIL", ["CONFIRM_EMAIL_OWNER"], "own_site", day="2027-01-29")),
        ("E5(b), E6(a): a check 31 days old does not: a call, and the address is marked not for email", b[1]["routed"] == routed(
            "phone_or_visit", ["EMAIL_CHECK_TOO_OLD"], "CALL", ["RECHECK_EMAIL"], "own_site", True, day="2027-01-30")),
    ]


report("the route day", route_day)


# ================================================================================================= 3. duplicates over a run

def mark(delivered, of=None, confirmed=(), possible=()):
    return {"delivered": delivered, "duplicate_of": of and key(of), "possible_duplicate": bool(possible),
            "possible": [key(n) for n in possible], "confirmed": [key(n) for n in confirmed]}


def duplicates():
    folder = make_area("dup")
    rc, text, got = run(folder, "all", "--route", "rule")
    checks = {n: r["routed"]["checks"] for n, r in got.items()}
    marks = {n: r["routed"]["duplicate"] for n, r in got.items()}
    out = [
        ("E10: a lead of no B6 group has no duplicate mark", rc == 0 and len(got) == len(PLAN)
         and all(marks[n] is None for n in SINGLE)),
        ("E10(b): a confirmed pair keeps both routes; email_ready is delivered, the other is its duplicate", [
            (got[n]["route"], marks[n]) for n in (20, 21)] == [("phone_or_visit", mark(False, 21, [21])),
                                                             ("email_ready", mark(True, None, [20]))]),
        ("E16(5): a confirmed pair gets no CHECK_DUPLICATE", "CHECK_DUPLICATE" not in checks[20] + checks[21]),
        ("E10(d): an unconfirmed pair: both marked, and CHECK_DUPLICATE stands after the lead's own checks", [
            (marks[n], checks[n]) for n in (30, 31)] == [(mark(True, None, (), [31]), ["CONFIRM_EMAIL_OWNER", "CHECK_DUPLICATE"]),
                                                       (mark(False, None, (), [30]), ["CHECK_DUPLICATE"])]),
        ("E10(e): a confirmed group of three is delivered once", [marks[n] for n in (40, 41, 42)] == [
            mark(True, None, [41, 42]), mark(False, 40, [40, 42]), mark(False, 40, [40, 41])]),
        ("E10: the duplicate pass changes no route, status or reason code", all(
            (got[n]["status"], got[n]["route"], got[n]["reason_codes"]) == w for n, w in {
                20: ("ok", "phone_or_visit", ["NO_EMAIL_FOUND"]), 21: ("ok", "email_ready", []), 30: ("ok", "email_ready", []),
                31: ("needs_review", "needs_review", ["UNSURE"])}.items())),
        ("C11: possible duplicates, confirmed records and the ones held back are counted",
         "duplicates: possible 2   confirmed 5   held back 3" in text),
    ]
    _, text, got = run(folder, "part", "--route", "rule", keys=[1, 30, 31 + 9, 41])
    out += [
        ("E16(6): the only partner is not in the run: marked, checked and delivered", (
            got[30]["routed"]["duplicate"], got[30]["routed"]["checks"]) == (
                mark(True, None, (), [31]), ["CONFIRM_EMAIL_OWNER", "CHECK_DUPLICATE"])),
        ("E16(6): a confirmed pair with a third partner outside the run: delivered once, both marked for the third", [
            (got[n]["routed"]["duplicate"], got[n]["routed"]["checks"]) for n in (40, 41)] == [
                (mark(True, None, [41], [42]), ["CONFIRM_EMAIL_OWNER", "CHECK_DUPLICATE"]),
                (mark(False, 40, [40], [42]), ["CONFIRM_EMAIL_OWNER", "CHECK_DUPLICATE"])]),
        ("C11: they are counted there too", "duplicates: possible 3   confirmed 2   held back 1" in text),
    ]
    _, _, got = run(folder, "off", keys=[30, 31])
    out.append(("stub: no duplicate pass without the rule", all(r["routed"] is None for r in got.values())))
    return out


report("duplicates", duplicates)


# ================================================================================================= 4. a stopped run

def resumed():
    folder = make_area("resume")
    later = DAY + datetime.timedelta(days=1)
    again = ["--resume", "--resume-reason", "Stopped by a test"]
    keys = [1, 2, 4]
    rc, _, got = run(folder, "x", "--route", "rule", keys=keys, stop_on=2)
    out = [("resume: setup, the run stopped at its second lead with no row", rc == 2 and got == {})]
    rc, text, got = run(folder, "x", *again, keys=keys, day=later)
    out.append(("resume: without the interrupted run's --route rule it is refused before anything runs",
                rc == 2 and "--route" in text and got == {} and not os.path.exists(os.path.join(folder, "checkpoints", "x.resume.txt"))))
    rc, _, got = run(folder, "x", "--route", "rule", *again, keys=keys, day=later)
    out.append(("resume: with it the run ends; a lead routed before the stop keeps its route day, the others get the new one",
                rc == 0 and {n: (r["route"], r["routed"]["route_day"]) for n, r in got.items()} == {
                    1: ("email_ready", "2026-12-30"), 2: ("phone_or_visit", "2026-12-31"), 4: ("needs_review", "2026-12-31")}))
    rc, _, _ = run(folder, "y", keys=keys, stop_on=2)
    rc2, text, got = run(folder, "y", "--route", "rule", *again, keys=keys)
    out.append(("resume: a run started without the rule cannot take it up", rc == rc2 == 2 and "--route" in text and got == {}))
    return out


report("a stopped run", resumed)


# ================================================================================================= 5. a failure in or after the stage

@contextlib.contextmanager
def swapped(module, name, value):
    saved = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, saved)


def final_state(n):
    conn = e2e_db.connect(os.path.join(TMP, "rule", "e2e.db"))
    try:
        lead = e2e_db.lead_to_state(conn, key(n), "g", "c")
    finally:
        conn.close()
    g = lead_graph.build_lead_graph(qualify_runner=Stage(0), contact_runner=Stage(1), owner_runner=Stage(2), route_today=lambda: DAY)
    return asyncio.run(g.ainvoke(lead))


def late_failures():
    async def broken(state):
        raise RuntimeError("Drimvossel")

    def refuses(state, day):
        raise ValueError("Drimvossel")
    with swapped(lead_graph, "crm_sync_node", broken):
        after = final_state(1)
    with swapped(route_rules, "system_facts", refuses):
        inside = final_state(2)
    return [
        ("E3 line 1: a lead that was email_ready and fails in the last stage is for review, and what is stored says so",
         (after["status"], after["route"], after["routed"]) == ("error", "needs_review", routed(
             "needs_review", ["NODE_ERROR:crm_sync:RuntimeError"], "REVIEW", source="own_site"))),
        ("E3 line 1: a lead whose route rule fails is for review too, and its route is stored", (
            inside["status"], inside["route"], inside["routed"]) == ("error", "needs_review", routed("needs_review", [
                "OPEN_NOT_PROVEN", "NODE_ERROR:score_route:ValueError"], "REVIEW"))
         and inside["stage_status"]["crm_sync"] == "placeholder"),
    ]


report("late failures", late_failures)


# ================================================================================================= 6. schema 5

def schema():
    path = os.path.join(TMP, "v4.db")
    conn = e2e_db.connect(path)
    e2e_db.migrate(conn, target=4)
    fx.overture_run(conn, [fx.spec(1), fx.spec(2)], "overture-r1", "2026-12-11T00:00:00Z")
    conn.execute("INSERT INTO graph_results(graph_run_id, lead_key, status, route, contact_json) VALUES ('g4', ?, 'ok', NULL, '{}')",
                 (key(1),))
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name <> 'schema_meta'")]
    columns = {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in tables}

    def dump(c):
        return {t: [tuple(r) for r in c.execute(f"SELECT {', '.join(cs)} FROM {t} ORDER BY 1, 2")] for t, cs in columns.items()}
    before = dump(conn)
    conn.close()
    conn = e2e_db.open_db(path)
    try:
        after = {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in tables}
        return [
            ("E11: version 5 adds one column and nothing else", e2e_db.SCHEMA_VERSION == 5
             and e2e_db.MIGRATIONS[5] == ["ALTER TABLE graph_results ADD COLUMN route_json TEXT"]),
            ("E11: opening a version 4 file takes it to 5 and keeps every row of every table",
             e2e_db.schema_version(conn) == 5 and dump(conn) == before and len(before["leads"]) == 2
             and len(before["graph_results"]) == 1),
            ("E11: the new column is the last one, and empty on every older row", after == {
                **columns, "graph_results": [*columns["graph_results"], "route_json"]}
             and conn.execute("SELECT route_json FROM graph_results").fetchone()[0] is None),
        ]
    finally:
        conn.close()


report("schema", schema)

# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 15 and not any(w in _all for w in COINED) and not re.search(r"\S@\S+\.com|ovt:fx", _all))
sys.exit(check.finish())
