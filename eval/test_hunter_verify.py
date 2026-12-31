"""Free checks for phase 4 part 4: src/hunter_verify.py, the verifier's part of contact_rules and contact_stage, and
e2e_run.py --verifier hunter (protocol Appendix D, D3, D7, D8, D12, and D13).

    python eval/test_hunter_verify.py

Offline: Hunter, websites and mail servers are fakes, and the key is an invented one. No request leaves the computer.
Fixtures are coined words. Output is check names and counts only.
"""
import asyncio
import datetime
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
KEY = "invented-hunter-key-4417"
os.environ["HUNTER_API_KEY"] = KEY                # load_env never overwrites a variable that is set
import contact_rules                              # noqa: E402
import contact_stage                              # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import e2e_run                                    # noqa: E402
import hunter_verify as hv                        # noqa: E402
import lead_graph                                 # noqa: E402
import lead_state                                 # noqa: E402
import owner_node                                 # noqa: E402
import page_fetch                                 # noqa: E402
import qualify_stage                              # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
TMP = _tmp.name
_n = iter(range(10_000))
DAY = datetime.date(2026, 12, 30)
SHOP, SITE = "Drosvane Quellmoth Cuts", "https://drosvane.com"
PHONE = "(704) 555-0163"
INFO, GMAIL, BOOK, OTHER = "info@drosvane.com", "drosvane@gmail.com", "booking@drosvane.com", "drosvane2@gmail.com"
COINED = ("quellmoth", "drosvane", "thimbark")


def ledger():
    return os.path.join(TMP, f"hunter{next(_n)}.jsonl")


def answer(status="valid", http=200, used="0.5", headers=None, drop=(), **fields):
    """A fake Hunter answer: (HTTP status, headers, body)."""
    data = {"status": status, "result": "deliverable", "score": 90, "regexp": True, "gibberish": False, "disposable": False,
            "webmail": False, "mx_records": True, "smtp_server": True, "smtp_check": True, "accept_all": False, "block": False,
            "sources": [{"uri": "https://thimbark.example/x"}], "verification": {"date": "2026-12-28", "status": "valid"}, **fields}
    for k in drop:
        del data[k]
    return http, ({"X-Credits-Used": used} if used is not None else {}) | (headers or {}), json.dumps({"data": data})


class Hunter:
    """Stands in for the network. answers: address -> answer() or an exception; anything else is valid."""

    def __init__(self, answers=None):
        self.answers, self.calls = answers or {}, []

    def __call__(self, address, key, timeout):
        self.calls.append((address, key, timeout))
        a = self.answers.get(address, answer())
        if isinstance(a, BaseException):
            raise a
        status, headers, body = a
        d = json.loads(body) if body.startswith("{") else None
        if d and "data" in d and "email" not in d["data"]:
            body = json.dumps({"data": {**d["data"], "email": address}})
        return hv.HttpAnswer(status, headers, body.encode())


def verifier(hunter, path=None, today=DAY, **k):
    return hv.HunterVerifier(hv.CheckLog(path or ledger(), **k), KEY, send=hunter, today=today)


def html(*lines):
    return f"<html><head><title>{SHOP}</title></head><body>" + "".join(f"<p>{x}</p>" for x in (*lines, f"Call {PHONE}")) + "</body></html>"


def state(emails=None, website=SITE + "/", key="ovt:hv1"):
    values = {"business_name": SHOP, "address": "12 Qelmor St", "city": "Charlotte", "region": "NC", "postal_code": "28202",
              "phone": "+17045550163", "website": website}
    fields = {n: lead_state.source_field(v, "overture", "s3://x/#id=hv1", "2026-12-11", json.dumps([v]))
              for n, v in values.items() if v}
    if emails:
        fields["email"] = lead_state.source_field(emails[0], "overture", "s3://x/#id=hv1", "2026-12-11", json.dumps(emails))
    return lead_state.initial_state(key, "overture", fields=fields, overture_id=key[4:], overture_release="2026-11-18.0",
                                    source_license='["CDLA-Permissive-2.0"]', run_id="r", code_commit="c")


def runner(hunter, lines=(INFO,), path=None, today=DAY, v=None, claimed=None):
    def transport(url, timeout):
        ok = url == SITE + "/"
        return page_fetch.RawResponse(200 if ok else 404, url, html(*lines).encode() if ok else b"", None)
    return contact_stage.LiveContactRunner(
        transport=transport, today=today, resolve=lambda h, p, *a, **k: [(2, 1, 6, "", ("93.184.216.34", p or 0))],
        make_mail=lambda: lambda domain: "yes", verifier=v or verifier(hunter, path, today), claimed=claimed)


def lead(hunter, lines=(INFO,), emails=None, path=None, today=DAY, v=None, claimed=None):
    return asyncio.run(runner(hunter, lines, path, today, v, claimed)(state(emails)))


def report(fn):
    res, text, exc = off.captured(fn)
    check(f"{fn.__name__} ran to the end{f' ({type(exc).__name__})' if exc else ''}", exc is None)
    for label, ok in res or []:
        check(label, ok)
    return text


# ================================================================================ 1. the D7 table, row by row
def table():
    out = []

    def row(label, address, ans, result, ready=None):
        r = lead(Hunter({address: ans}), (address,))
        c = r["candidates"][0]
        if result == "withheld":
            reason = "claimed" if ans[0] == 451 else json.loads(ans[2])["data"]["status"]
            ok = r["delivered"] is None and c["status"] == "withheld" and c["reason"] == reason and r["email_ready"] is False
        else:
            ok = r["delivered"] == address and c["status"] == "delivered" and r["email_ready"] is (result == "passes") \
                and r["not_ready"] == ([] if result == "passes" else ["not_passed"])
        out.append((f"D7 {label}", ok))
    row("row 1: not webmail, valid: delivered, passes", INFO, answer("valid"), "passes")
    row("row 1: not webmail needs no mailbox check: valid passes with smtp_check false and block true",
        INFO, answer("valid", smtp_check=False, block=True), "passes")
    row("row 2: webmail, valid, mailbox check passed, not blocked: delivered, passes", GMAIL, answer("valid", webmail=True), "passes")
    row("row 3: webmail, status webmail, mailbox check passed, not blocked: delivered, passes",
        GMAIL, answer("webmail", webmail=True), "passes")
    for status in ("valid", "webmail"):
        row(f"row 4: webmail, {status}, mailbox check failed: does not pass", GMAIL, answer(status, webmail=True, smtp_check=False), "not")
        row(f"row 4: webmail, {status}, blocked: does not pass", GMAIL, answer(status, webmail=True, block=True), "not")
        row(f"row 4: webmail, {status}, smtp_check missing: does not pass", GMAIL, answer(status, webmail=True, drop=["smtp_check"]), "not")
        row(f"row 4: webmail, {status}, block missing: does not pass", GMAIL, answer(status, webmail=True, drop=["block"]), "not")
        row(f"row 4: webmail, {status}, both null: does not pass", GMAIL, answer(status, smtp_check=None, block=None), "not")
    for a in (INFO, GMAIL):
        kind = "webmail" if a == GMAIL else "not webmail"
        for status in ("accept_all", "unknown", "brand_new_status"):
            row(f"row 5: {kind}, {status}: delivered, does not pass", a, answer(status), "not")
        for name, ans in {"HTTP 202, still running": answer(http=202), "HTTP 222": answer(http=222), "HTTP 400": answer(http=400),
                          "HTTP 500": answer(http=500), "time-out": TimeoutError(),
                          "no connection": ConnectionError(), "not JSON": (200, {}, "<html>"), "no data": (200, {}, "{}"),
                          "no status": answer(drop=["status"]), "a status that is no text": answer(["valid"]),
                          "an answer about another address": answer(email="taz@thimbark.com")}.items():
            row(f"row 5: {kind}, no answer ({name}): delivered, does not pass", a, ans, "not")
        for status in ("invalid", "disposable"):
            row(f"row 6: {kind}, {status}: withheld, with the reason stored", a, answer(status), "withheld")
        row(f"D13: {kind}, HTTP 451 (the owner opted out): withheld, reason claimed, whatever the body says",
            a, answer("valid", http=451), "withheld")
    # what makes an address webmail: any one of three
    row("webmail by Hunter's status alone, mailbox check passed, not blocked: passes", INFO, answer("webmail"), "passes")
    row("webmail by Hunter's status alone needs the mailbox check", INFO, answer("webmail", smtp_check=False), "not")
    row("webmail by Hunter's field alone needs the mailbox check", INFO, answer("valid", webmail=True, smtp_check=False), "not")
    row("webmail by the committed list alone needs the mailbox check", GMAIL, answer("valid", webmail=False, smtp_check=False), "not")
    row("a text 'true' is not true", GMAIL, answer("valid", smtp_check="true"), "not")
    return out


report(table)


# ================================================================================ 2. which address is checked, and how often
def order():
    out = []
    h = Hunter()
    r = lead(h, (INFO, GMAIL, BOOK, "hi@thimbark.com"))
    out.append(("order: only the address that would be delivered is checked", [c[0] for c in h.calls] == [INFO]
                and r["delivered"] == INFO and [c["verifier"] is None for c in r["candidates"]] == [False, True, True, True]))
    h = Hunter({INFO: answer("invalid"), BOOK: answer("disposable"), GMAIL: answer("webmail")})
    r = lead(h, (INFO, GMAIL, BOOK, OTHER))
    out.append(("next best: after a withheld address the next one gets its own single check, in D5's order",
                [c[0] for c in h.calls] == [INFO, BOOK, GMAIL] and r["delivered"] == GMAIL and r["email_ready"]
                and [(c["address"], c["status"], c["reason"]) for c in r["candidates"]] == [
                    (GMAIL, "delivered", ""), (OTHER, "alternate", ""), (INFO, "withheld", "invalid"), (BOOK, "withheld", "disposable")]))
    h = Hunter({INFO: answer("invalid"), GMAIL: answer("unknown")})
    r = lead(h, (INFO, GMAIL, OTHER))
    out.append(("next best: one that does not pass is delivered and ends the search",
                [c[0] for c in h.calls] == [INFO, GMAIL] and r["delivered"] == GMAIL and r["not_ready"] == ["not_passed"]))
    h = Hunter({INFO: answer("invalid")})
    r = lead(h, (INFO,), [GMAIL])
    out.append(("next best: Overture's address after the site's; a withheld address still counts as given, so the lead is a conflict",
                r["delivered"] == GMAIL and r["conflict"] is True and r["not_ready"] == ["conflict"] and not r["email_ready"]))
    r = lead(Hunter({INFO: answer("invalid")}), (INFO,), [INFO])
    out.append(("withheld everywhere: nothing delivered, no conflict", r["delivered"] is None and not r["conflict"]
                and r["not_ready"] == ["nothing_delivered"] and not r["email_ready"]))
    h = Hunter()
    r = lead(h, ("Walk in",))
    out.append(("nothing to deliver: no call", h.calls == [] and r["delivered"] is None))
    # ---- no address twice
    path, h = ledger(), Hunter({INFO: answer("invalid"), GMAIL: ConnectionError()})
    first, second = lead(h, (INFO, GMAIL), path=path), lead(h, (INFO.upper(), GMAIL), path=path)
    out.append(("once: a second lead or a resumed run with the same address makes no new call and gets the stored answer",
                len(h.calls) == 2 and first["candidates"][0]["verifier"] == second["candidates"][0]["verifier"]
                and [c["status"] for c in second["candidates"]] == ["delivered", "withheld"]))
    path = ledger()
    hv.CheckLog(path).reserve(INFO)                     # the process died between the request and the answer
    h = Hunter()
    r = lead(h, (INFO,), path=path)
    out.append(("once: a call whose answer was lost is not repeated: no answer, does not pass", h.calls == []
                and r["delivered"] == INFO and r["not_ready"] == ["not_passed"]
                and r["candidates"][0]["verifier"]["outcome"] == "answer_lost"))
    return out


report(order)


# ================================================================================ 2b. D13, an owner who opted out
def opted_out():
    out, gone = [], answer(http=451)
    h = Hunter({INFO: gone})
    r = lead(h, (INFO, BOOK, GMAIL))
    out.append(("D13: the next best candidate is then checked, and can be email-ready",
                [c[0] for c in h.calls] == [INFO, BOOK] and r["delivered"] == BOOK and r["email_ready"] is True
                and [(c["status"], c["reason"]) for c in r["candidates"]] == [("delivered", ""), ("alternate", ""), ("withheld", "claimed")]))
    h = Hunter({INFO: gone, BOOK: answer("invalid"), GMAIL: gone})
    r = lead(h, (INFO, BOOK, GMAIL))
    out.append(("D13: when every candidate is withheld nothing is delivered", len(h.calls) == 3 and r["delivered"] is None
                and [c["reason"] for c in r["candidates"]] == ["claimed", "invalid", "claimed"]
                and r["not_ready"] == ["nothing_delivered"]))
    r = lead(Hunter({INFO: gone}), (INFO,), [GMAIL])
    out.append(("D13: for conflicts it counts as given, like any withheld address", r["delivered"] == GMAIL and r["conflict"] is True
                and r["not_ready"] == ["conflict"]))
    # ---- never used later
    path, h = ledger(), Hunter({INFO: gone})
    lead(h, (INFO,), path=path)
    r = lead(h, (INFO, BOOK), path=path)
    out.append(("D13: a later lead gets it withheld again with no new call", [c[0] for c in h.calls] == [INFO, BOOK]
                and r["delivered"] == BOOK and r["candidates"][1]["reason"] == "claimed"))
    log = hv.CheckLog(path)
    out.append(("D13: the ledger names it as opted out, and no other address", log.claimed(INFO)["outcome"] == "claimed"
                and log.claimed(BOOK) is None and log.claimed(GMAIL) is None))
    path, h = ledger(), Hunter({GMAIL: gone})
    lead(h, (GMAIL,), path=path)
    v = verifier(h, path)
    r = lead(h, (INFO, GMAIL), v=v, claimed=v.log.claimed)
    out.append(("D13: known from the ledger, it is not kept as an alternate either", r["delivered"] == INFO and r["email_ready"] is True
                and [(c["status"], c["reason"]) for c in r["candidates"]] == [("delivered", ""), ("withheld", "claimed")]))
    held = "taz@thimbark.com"
    path, h = ledger(), Hunter({held: gone})
    v = verifier(h, path)
    v(held)
    r = lead(h, (INFO, held), v=v, claimed=v.log.claimed)
    out.append(("D13: nor held for review", [(c["status"], c["reason"]) for c in r["candidates"]] == [
        ("delivered", ""), ("withheld", "claimed")]))
    # ---- where it stays: the ledger, and source data already stored
    path, h = ledger(), Hunter({GMAIL: gone})
    r = lead(h, (f"Write to {GMAIL.upper()} or {OTHER}", f"x{GMAIL}"), path=path)
    text = json.dumps(r).lower()
    out.append(("D13: the lead's result holds the reason and not the address, also not in another address's excerpt",
                r["delivered"] == OTHER and not re.search(r"(?<![a-z])" + re.escape(GMAIL), text) and f"x{GMAIL}" in text
                and r["candidates"][-1]["address"] is None and r["candidates"][-1]["finds"] == []
                and r["candidates"][-1]["source"] == "site" and GMAIL in open(path, encoding="utf-8").read()))
    r2 = lead(Hunter({GMAIL: gone}), ("Walk in",), [GMAIL, INFO])
    out.append(("D13: nor in the Overture list stored with another address", r2["delivered"] == INFO and GMAIL not in json.dumps(r2)))
    cut = contact_stage._cut_out([GMAIL])
    out.append(("D13: cut out after a quote mark, dots, a slash or an equals sign, and before a full stop; longer addresses stay",
                all(GMAIL not in cut(x) for x in (f"'{GMAIL}'", f"...{GMAIL}.", f"or/{GMAIL}", f"to={GMAIL}", f"<{GMAIL}>", f"[\"{GMAIL}\"]"))
                and all(cut(x) == x for x in (f"a.{GMAIL}", f"a-{GMAIL}", f"a+{GMAIL}", f"{GMAIL}.au", f"{GMAIL}x"))))
    db = e2e_db.open_db(os.path.join(TMP, "d13.db"))
    fx.overture_run(db, [fx.spec(1)], "overture-r1", "2026-12-11T00:00:00Z")

    def failures(gid, contact):
        e2e_db.write_graph_result(db, gid, {"lead_key": "ovt:fx0001", "status": "ok", "stage_status": {"contact": "ok"}, "contact": contact})
        return e2e_db.contact_evidence_check(db, gid, quiet=True)
    bad = json.loads(json.dumps(r))
    bad["candidates"][-1]["address"] = GMAIL
    out.append(("D13: the evidence check passes such a result, and fails one that still holds the address",
                failures("a", r) == failures("b", r2) == 0 and failures("c", bad) == 1))
    db.close()
    return out


report(opted_out)


# ================================================================================ 3. the 40 credits
def credits():
    out = []

    def used(ans, **k):
        log = hv.CheckLog(ledger())
        hv.HunterVerifier(log, KEY, send=Hunter({INFO: ans}), today=DAY)(INFO)
        return log.used
    out.append(("credits: the cap is 40 and cannot be raised", hv.MAX_CREDITS == 40.0 and raises(lambda: hv.CheckLog(ledger(), 40.5))
                and raises(lambda: hv.CheckLog(ledger(), float("nan")))))
    out.append(("credits: a call costs what Hunter says it cost", used(answer(used="0.5")) == 0.5 and used(answer(used="1")) == 1.0
                and used(answer(used="3")) == 3.0))
    out.append(("credits: failed calls count too, even when Hunter says they were free",
                used(answer(http=500, used="0")) == 0.5 and used(answer(http=451, used="0")) == 0.5 and used(answer("unknown", used="0")) == 0.5))
    out.append(("credits: a cost that is not known counts as a whole credit", all(used(a) == 1.0 for a in (
        TimeoutError(), ConnectionError(), answer(used=None), answer(used="free"), answer(used="-1"), answer(used="nan")))))
    log, h = hv.CheckLog(ledger()), Hunter()
    v = hv.HunterVerifier(log, KEY, send=h, today=DAY)
    got = [v(f"a{i}@thimbark.com") for i in range(100)]
    out.append(("cap: calls stop before the credits could pass 40, and the rest are not called",
                len(h.calls) == log.calls == 79 and log.used == 39.5 and got[78]["outcome"] == "answered"
                and all(g["outcome"] == "credit_cap" for g in got[79:])))
    log2 = hv.CheckLog(log.path)
    out.append(("cap: a new process on the same file goes on with the same total", (log2.used, log2.calls) == (39.5, 79)
                and not log2.has_room()))
    h = Hunter()
    r = lead(h, (INFO,), v=hv.HunterVerifier(log2, KEY, send=h, today=DAY))
    out.append(("cap: an address that cannot be checked is delivered and does not pass", h.calls == [] and r["delivered"] == INFO
                and r["not_ready"] == ["not_passed"] and r["candidates"][0]["verifier"]["outcome"] == "credit_cap"))
    log = hv.CheckLog(ledger())
    v = hv.HunterVerifier(log, KEY, send=Hunter({f"b{i}@thimbark.com": TimeoutError() for i in range(60)}), today=DAY)
    [v(f"b{i}@thimbark.com") for i in range(60)]
    out.append(("cap: with no cost known at most 40 calls are made", log.calls == 40 and log.used == 40.0))

    class Looks:
        def __call__(self, address, key, timeout):
            self.seen = open(self.path, encoding="utf-8").read()
            raise ConnectionError
    look, path = Looks(), ledger()
    look.path = path
    hv.HunterVerifier(hv.CheckLog(path), KEY, send=look, today=DAY)(INFO)
    out.append(("ledger: the call is on disk before it is sent", INFO in look.seen))
    with open(path, "a", encoding="utf-8") as f:
        f.write('{"call": 2, "addr')                     # a power cut inside a line
    log = hv.CheckLog(path)
    log.reserve(GMAIL)
    again = hv.CheckLog(path)
    out.append(("ledger: a line cut off by a power cut does not count and does not spoil the file", log.calls == again.calls == 2
                and again.used == 2.0))
    with open(path, "a", encoding="utf-8") as f:
        f.write("something else\n")
    out.append(("ledger: a file with a line that is not its own is refused", raises(lambda: hv.CheckLog(path))))
    return out


def raises(fn, kind=ValueError):
    try:
        fn()
    except kind:
        return True
    return False


report(credits)


# ================================================================================ 4. refused accounts, time
def stops():
    out = []
    for code in (401, 402, 403, 429):
        log, h = hv.CheckLog(ledger()), Hunter({INFO: answer(http=code)})
        v = hv.HunterVerifier(log, KEY, send=h, today=DAY)
        out.append((f"stop: HTTP {code} (key, plan or limit) stops the run and is counted (D12)",
                    raises(lambda: lead(h, v=v), hv.HunterRefused) and log.calls == 1 and log.used > 0))
        h.answers.clear()
        out.append((f"stop: after HTTP {code} the address was not checked, so a resume may still check it",
                    lead(h, v=hv.HunterVerifier(hv.CheckLog(log.path), KEY, send=h, today=DAY))["email_ready"]))
    out.append(("stop: it is a RunStop, so the graph does not turn it into one failed lead",
                issubclass(hv.HunterRefused, qualify_stage.RunStop) and raises(lambda: asyncio.run(
                    lead_graph.build_lead_graph(owner_runner=owner_node.StubRunner(), contact_runner=runner(
                        Hunter({INFO: answer(http=401)}))).ainvoke(state())), hv.HunterRefused)))
    out.append(("stop: no key means no verifier", raises(lambda: hv.HunterVerifier(hv.CheckLog(ledger()), " ", send=Hunter()), RuntimeError)))
    now = [0.0]

    def slow(address, key, timeout):
        now[0] += 50.0
        return Hunter({a: answer("invalid") for a in (INFO, BOOK, GMAIL, OTHER)})(address, key, timeout)
    v = hv.HunterVerifier(hv.CheckLog(ledger()), KEY, send=slow, today=DAY, clock=lambda: now[0])
    r = lead(None, (INFO, BOOK, GMAIL, OTHER), v=v)
    out.append(("time: with the lead's time used up no further call starts; the next address is delivered and does not pass",
                r["delivered"] == GMAIL and v.log.calls == 2 and r["candidates"][0]["verifier"]["outcome"] == "no_time"))
    out.append(("time: the node's limit is longer than all budgets together", lead_graph.CONTACT_TIMEOUT.run_timeout
                > page_fetch.FETCH_BUDGET_S + page_fetch.REQUEST_TIMEOUT_S + contact_stage.mail_lookup.BUDGET_S
                + hv.LEAD_BUDGET_S + 2 * hv.CALL_TIMEOUT_S))
    return out


report(stops)


# ================================================================================ 5. D8 and what is stored
def ready():
    out = []
    r = lead(Hunter(), (INFO,), [INFO])
    c = r["candidates"][0]["verifier"]
    out.append(("ready: all conditions hold", r["email_ready"] is True and r["not_ready"] == []))
    out.append(("ready: each other condition blocks on its own",
                lead(Hunter(), (INFO,), [GMAIL])["not_ready"] == ["conflict"]
                and lead(Hunter(), (INFO, "Email addresses on this site may not be collected."))["not_ready"] == ["notice"]
                and lead(Hunter({INFO: answer("accept_all")}))["not_ready"] == ["not_passed"]))
    s = state([GMAIL], website=None)
    s["email"]["source_url"] = None
    out.append(("ready: an address whose evidence fails section 6 is not ready",
                asyncio.run(runner(Hunter())(s))["not_ready"] == ["evidence"]))
    path = ledger()
    lead(Hunter({INFO: answer(verification=None)}), path=path, today=DAY)
    after = [lead(Hunter(), path=path, today=DAY + datetime.timedelta(days=n))["not_ready"] for n in (30, 31)]
    out.append(("ready: a check counts for 30 days, then the lead is not ready and the address is not checked again",
                after == [[], ["check_too_old"]]))
    out.append(("ready: Hunter's own older check date counts, not the day of our call",
                lead(Hunter({INFO: answer(verification={"date": "2026-11-29"})}))["not_ready"] == ["check_too_old"]
                and lead(Hunter({INFO: answer(verification={"date": "2026-11-30 10:00:00 UTC"})}))["not_ready"] == []
                and lead(Hunter({INFO: answer(verification={"date": "soon"})}))["not_ready"] == []))
    out.append(("stored: Hunter's status, its check fields and the date, and nothing else of its answer",
                set(c) == {"outcome", "status", "webmail", "smtp_check", "block", "accept_all", "disposable", "gibberish", "regexp",
                           "mx_records", "smtp_server", "score", "checked_on", "verified_on"}
                and c["checked_on"] == "2026-12-30" and c["verified_on"] == "2026-12-28" and "thimbark" not in json.dumps(r)))
    r = lead(Hunter({INFO: answer("valid", score="x@thimbark.com", block={"a": "x@thimbark.com"}, gibberish="x@thimbark.com")}))
    r2 = lead(Hunter({INFO: answer("taz@thimbark.com")}))
    out.append(("stored: a field that is not a number, true or false is dropped, and an unknown status only by code",
                "thimbark" not in json.dumps([r, r2]) and r2["candidates"][0]["verifier"]["status"] == "other"))
    stub = asyncio.run(contact_stage.LiveContactRunner(
        transport=runner(None, v=1).transport, today=DAY, resolve=runner(None, v=1).resolve, make_mail=lambda: lambda d: "yes")(state()))
    out.append(("no verifier: nothing is called email-ready", stub["not_ready"] == ["not_verified"] and stub["email_ready"] is False
                and stub["candidates"][0]["verifier"] is None))
    db = e2e_db.open_db(os.path.join(TMP, "ev.db"))
    fx.overture_run(db, [fx.spec(1)], "overture-r1", "2026-12-11T00:00:00Z")
    r = lead(Hunter({INFO: answer("invalid")}), (INFO, BOOK), [GMAIL])
    e2e_db.write_graph_result(db, "g", {"lead_key": "ovt:fx0001", "status": "ok", "stage_status": {"contact": "ok"}, "contact": r})
    out.append(("stored: the evidence check passes on a result with a withheld address", e2e_db.contact_evidence_check(db, "g", quiet=True) == 0))
    db.close()
    return out


report(ready)


# ================================================================================ 6. the request itself
def request():
    out, sent, records = [], [], []

    class Session:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **k):
            sent.append((url, k, self.trust_env))
            if self.fail:
                raise self.fail
            return types.SimpleNamespace(status_code=200, headers={"X-Credits-Used": "0.5"}, content=b"{}")
    Session.fail = None
    real, hv.requests.Session = hv.requests.Session, Session
    try:
        a = hv.http_send(INFO, KEY, 5.0)
        Session.fail = hv.requests.ConnectionError(f"https://x/?email={INFO} {KEY}")
        log = hv.CheckLog(ledger())
        c = hv.HunterVerifier(log, KEY, today=DAY)(INFO)
    finally:
        hv.requests.Session = real
    url, k, trust = sent[0]
    out.append(("request: the documented address, the key in the header and never in the URL, no redirect, no proxy or saved login",
                url == "https://api.hunter.io/v2/email-verifier" and k["params"] == {"email": INFO} and k["headers"]["X-API-KEY"] == KEY
                and KEY not in url + json.dumps(k["params"]) and k["allow_redirects"] is False and k["timeout"] == 5.0 and trust is False
                and a.status == 200))
    raw = open(log.path, encoding="utf-8").read()
    out.append(("request: a failed one leaves no key and no error text in the file or the answer", c["outcome"] == "connection"
                and KEY not in raw + json.dumps(c) and "https" not in raw))

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())
    root, handler, level = logging.getLogger(), Keep(), logging.getLogger().level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    logging.getLogger("urllib3.connectionpool").debug("GET /v2/email-verifier?email=%s", INFO)
    root.removeHandler(handler)
    root.setLevel(level)
    out.append(("log: the HTTP library's debug line, which holds the address, is off", records == []))
    e = asyncio.run(_error())
    out.append(("errors: a broken verifier fails the stage with the error's type only", str(e) == "KeyError"))
    return out


async def _error():
    def broken(address):
        raise KeyError(address + KEY)
    broken.start = lambda: broken
    try:
        await runner(None, v=broken)(state())
    except contact_stage.ContactStageError as e:
        return e


report(request)

# ================================================================================ 7. e2e_run --verifier hunter
D = os.path.join(TMP, "area")
os.makedirs(D)
fx.make_db(os.path.join(D, "e2e.db"), [fx.spec(1, name=SHOP, website=SITE + "/", phone="+17045550163", socials=[]), fx.spec(2, website=None)])
LIVE = ["--contact", "live", "--verifier", "hunter", e2e_run.COST_FLAG]


def cli(hunter, *argv, lines=(INFO,)):
    r = runner(None, lines, v=1)
    return e2e_run.main(["--area", fx.AREA, *argv], data_dir=D, contact_options={
        "transport": r.transport, "resolve": r.resolve, "today": DAY, "make_mail": r.make_mail}, hunter_send=hunter)


def rows(gid):
    c = sqlite3.connect(os.path.join(D, "e2e.db"))
    try:
        return [json.loads(x[0]) if x[0] else None for x in c.execute(
            "SELECT contact_json FROM graph_results WHERE graph_run_id = ? ORDER BY lead_key", (gid,))]
    finally:
        c.close()


def run_cli():
    out, h = [], Hunter()
    out.append(("run: refused without --contact live, or without the cost flag, before anything is written",
                cli(h, "--graph-run-id", "x1", "--verifier", "hunter", e2e_run.COST_FLAG) == 2
                and cli(h, "--graph-run-id", "x1", "--contact", "live", "--verifier", "hunter") == 2
                and not os.path.exists(os.path.join(D, "checkpoints"))))
    out.append(("run: --contact live alone never calls Hunter", cli(h, "--graph-run-id", "c1", "--contact", "live") == 0 and h.calls == []
                and rows("c1")[0]["email_ready"] is False))
    os.environ["HUNTER_API_KEY"] = ""
    out.append(("run: refused when no key is loaded", cli(h, "--graph-run-id", "x2", *LIVE) == 2 and rows("x2") == []))
    os.environ["HUNTER_API_KEY"] = KEY
    refuse = Hunter({INFO: answer(http=401)})
    out.append(("run: an account that Hunter refuses stops the run, writes no row and leaves the one resume",
                cli(refuse, "--graph-run-id", "h1", *LIVE) == 2 and rows("h1") == []))
    out.append(("run: a resume without --verifier hunter is refused",
                cli(h, "--graph-run-id", "h1", "--resume", "--resume-reason", "Key was refused", "--contact", "live") == 2))
    out.append(("run: the resume checks the address and stores the result", cli(h, "--graph-run-id", "h1", "--resume",
                "--resume-reason", "Key was refused", *LIVE) == 0 and rows("h1")[0]["email_ready"] is True and len(h.calls) == 1))
    out.append(("run: a later run of the area shares the ledger: no address twice",
                cli(h, "--graph-run-id", "h2", *LIVE) == 0 and len(h.calls) == 1 and rows("h2")[0]["email_ready"] is True))
    ask = Hunter({BOOK: answer(http=451)})
    ledger_file = hv.log_path(D)
    hv.HunterVerifier(hv.CheckLog(ledger_file), KEY, send=ask, today=DAY)(BOOK)
    out.append(("D13 run: without --verifier hunter an address known to be opted out is withheld too, with no call",
                cli(h, "--graph-run-id", "c2", "--contact", "live", lines=(BOOK, INFO)) == 0 and rows("c2")[0]["delivered"] == INFO
                and [c["reason"] for c in rows("c2")[0]["candidates"]] == ["", "claimed"] and len(h.calls) == 1))
    with open(ledger_file, "rb") as f:
        good = f.read()
    with open(ledger_file, "ab") as f:
        f.write(b"something else\n")
    out.append(("D13 run: a ledger that cannot be read stops --contact live, because opt-outs could not be seen",
                cli(h, "--graph-run-id", "c3", "--contact", "live") == 2 and rows("c3") == []))
    with open(ledger_file, "wb") as f:
        f.write(good)
    files = [os.path.join(b, f) for b, _, fs in os.walk(D) for f in fs]
    out.append(("key: in no file the run wrote", len(files) > 5 and not any(KEY.encode() in open(p, "rb").read() for p in files)))
    return out


_text = report(run_cli)
check("run: the console shows the email-ready count, statuses, withheld and credits", all(x in _text for x in (
    "email-ready 1", "contact verifier: valid 1", "contact withheld: none", "Hunter credits: ", " of 40")))


# ================================================================================ 8. the one test call (D7), never made here
def one_call():
    out, h = [], Hunter({GMAIL: answer("webmail", webmail=True)})
    base = ["--test-call", "--area", fx.AREA]
    d = os.path.join(TMP, "t")
    os.makedirs(d)
    os.environ[hv.TEST_ADDRESS_VAR] = ""
    out.append(("test call: refused without the cost flag or without an address", hv.main(base, data_dir=d, send=h) == 2
                and hv.main([*base, hv.COST_FLAG], data_dir=d, send=h) == 2 and h.calls == [] and os.listdir(d) == []))
    os.environ[hv.TEST_ADDRESS_VAR] = GMAIL
    out.append(("test call: one call, on the area's ledger", hv.main([*base, hv.COST_FLAG], data_dir=d, send=h) == 0
                and len(h.calls) == 1 and hv.CheckLog(hv.log_path(d)).used == 0.5))
    out.append(("test call: repeated, it shows the stored answer and makes no call", hv.main([*base, hv.COST_FLAG], data_dir=d, send=h) == 0
                and len(h.calls) == 1))
    os.environ[hv.TEST_ADDRESS_VAR] = ""
    return out


_text = report(one_call)
check("test call: prints the status, the three fields and the table's result", "status webmail" in _text and "smtp_check True" in _text
      and "block False" in _text and "passes" in _text)

_all = "\n".join(off.OUT).lower()
check(f"output: no key, address or name was printed in {len(off.OUT)} captured runs", len(off.OUT) >= 8 and KEY not in _all
      and not any(w in _all for w in COINED) and not re.search(r"\S@\S+\.com", _all))
sys.exit(check.finish())
