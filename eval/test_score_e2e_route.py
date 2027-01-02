"""Free checks for eval/score_e2e_route.py, the phase 5 route scorer (protocol eval/E2E_PROTOCOL.md, Appendix E: E9 and E12;
sections 6, 7, 8 and 11), and the proof of gate E-G4 (both adapters give the same route for the same facts).

    python eval/test_score_e2e_route.py

Offline. e2e_offline is imported first (dummy keys, network guard). Fixtures are invented: coined words, coined .com domains,
555 numbers. Every database, ledger and output folder is new. Output is check names and counts only. Every expected answer is
typed by hand.
"""
import collections
import contextlib
import copy
import csv
import datetime
import itertools
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import e2e_fixtures as fx                         # noqa: E402  (puts src/ on the path)
import contact_rules                              # noqa: E402
import contact_stage                              # noqa: E402
import e2e_db                                     # noqa: E402
import hunter_verify as hv                        # noqa: E402
import lead_state                                 # noqa: E402
import page_fetch                                 # noqa: E402
import qualify_stage                              # noqa: E402
import route_rules                                # noqa: E402
import route_stage                                # noqa: E402
import score_e2e_route as sr                      # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
SD = fx.scratch_dir("score_route")
DAY = datetime.date(2026, 12, 30)                 # the contact run, and the route day unless a case says otherwise
MAIL, OTHER, CLAIMED = "info@plovitrax.com", "book@plovitrax.com", "kept@merkajoon.com"
E, P, R, N = "email_ready", "phone_or_visit", "needs_review", "not_a_fit"


# =================================================================================================== planted leads

def source(n=1, phone="+17045550163", address="12 Qelmor St", google=()):
    """A lead before any stage. google: the fields whose source is Google."""
    fields = {k: lead_state.source_field(v, "google_place_id" if k in google else "overture", "s3://x/#id=1", "2026-12-11",
                                         json.dumps([v])) for k, v in (("business_name", "Plovitrax Barber"), ("phone", phone),
                                                                        ("address", address)) if v is not None}
    return lead_state.initial_state(f"ovt:fx{n:04d}", "overture", fields=fields, overture_id=f"fx{n:04d}")


def contact(*addresses, day=DAY, status="valid", claimed=(), overture=()):
    """A contact result by the real rules: the first address not claimed is checked on `day`."""
    finds = [contact_rules.Find(a, "site", "text", "https://plovitrax.com/", "2026-12-30", f"Write to {a}", False, False)
             for a in addresses]
    finds += [contact_rules.Find(a, "overture", "field", "s3://x/#id=1", "2026-12-11", json.dumps([a])) for a in overture]
    d = contact_rules.decide(finds, "plovitrax.com", None, lambda domain: "yes")
    d = contact_rules.withhold_claimed(d, lambda a: hv._record("claimed", day.isoformat()) if a in claimed else None)
    d = contact_rules.verify_delivery(d, lambda a: hv._record("answered", day.isoformat(), {
        "status": status, "smtp_check": True, "block": False, "webmail": False}))
    lead = qualify_stage.lead_facts({"lead_key": "x"})
    return contact_stage.to_result(d, page_fetch.SiteRead("own", (), 0), lead, source(), 0, day)


def fit(decision, reason=None, test=None, quotes=(), **more):
    """quotes: (test, text) of each evidence entry."""
    q = {"decision": decision, "reason_code": reason, "unsure_test": test, "address_differs": None, "reads": [],
         "evidence": [{"url": "https://plovitrax.com/", "retrieved_at": "2026-12-30", "source_text": text, "test": t,
                       "claim": "X", "quote": text} for t, text in quotes],
         "tests": {t: {"result": "pass" if t in dict(quotes) else "undecided", "note": "no_quote"} for t in lead_state.QUALIFY_TESTS},
         **more}
    lead_state.validate_qualify(q)
    return q


QUALIFIED, OPEN = fit("qualified"), fit("open_not_proven", "OPEN_NOT_PROVEN", quotes=[("barbershop", "Open 7 days, our barbers")])
UNSURE = fit("unsure", "UNSURE", "operating")
FAILS = fit("not_qualified", "NOT_BARBERSHOP")
KEEP, SKIP = {"decision": "keep", "reasons": [], "flags": []}, {"decision": "skip", "reasons": ["INTAKE_BRAND"], "flags": []}
READY, BLANK = contact(MAIL), contact()


def ran(lead, qualify=QUALIFIED, contact=READY, intake=KEEP, status="ok", codes=(), stages=None):
    """A lead as a graph run without the route rule leaves it."""
    own = [qualify["reason_code"]] if qualify and qualify["reason_code"] else []
    return {**copy.deepcopy(lead), "intake": intake, "qualify": copy.deepcopy(qualify), "contact": copy.deepcopy(contact),
            "status": status, "reason_codes": [*intake["reasons"], *own, *codes],
            "stage_status": {"intake": "ok", "qualify": "ok", "owner": "placeholder", "contact": "ok",
                             "score_route": "placeholder", "crm_sync": "placeholder", **(stages or {})}}


def labeled(l2, l4="", l1="yes", reason=""):
    return sr.Truth(l1, l2, reason or {"qualified": "", "unsure": "UNSURE"}.get(l2, "NOT_BARBERSHOP"), l4)


FOUND, NO_MAIL, NOT_DET = "email found", "none public", "not determined"
Q, NQ, U = "qualified", "not qualified", "unsure"


def stopped(fn, says=""):
    try:
        fn()
    except sr.Stop as e:
        return says in str(e)
    return False


def main_report(label, fn):
    """Runs a group of checks; an exception is a failed check, not a crash."""
    res, _, exc = off.captured(fn)
    check(f"{label} ran to the end{f' ({type(exc).__name__}: {str(exc)[:160]})' if exc else ''}", exc is None)
    for name, ok in res or []:
        check(name, ok)


# ================================================================================= 1. the truth adapter (E9) and E-G4

# (L2, L4) -> the expected route with: phone and address, phone only, address only, neither. Typed from the E9 table.
EXPECTED = {(Q, FOUND): (E, E, E, E), (Q, NO_MAIL): (P, P, P, R), (Q, NOT_DET): (None,) * 4,
            (NQ, ""): (N,) * 4, (NQ, FOUND): (N,) * 4, (NQ, NO_MAIL): (N,) * 4, (NQ, NOT_DET): (N,) * 4,
            (U, ""): (None,) * 4, (U, FOUND): (None,) * 4, (U, NO_MAIL): (None,) * 4, (U, NOT_DET): (None,) * 4}
HELD = [dict(), dict(address=None), dict(phone=None), dict(phone=None, address=None)]


def truth_adapter():
    out = [(f"E9: L2 {l2}, L4 {l4 or 'not labeled'}: the four routes of the table", tuple(
        sr.expected_route(labeled(l2, l4), source(**h)) for h in HELD) == want) for (l2, l4), want in EXPECTED.items()]
    out += [
        ("E9: every fail code of L2 gives not_a_fit, DUPLICATE_ADDRESS too", all(sr.expected_route(
            labeled(NQ, reason=c), source()) == N for c in (
                "NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING", "DUPLICATE_ADDRESS"))),
        ("E9(a): L1 never changes the expected route", all(sr.expected_route(labeled(Q, l4, l1), source()) == want
                                                          for l1 in ("yes", "no", "unsure")
                                                          for l4, want in ((FOUND, E), (NO_MAIL, P)))),
        ("E1, section 11: a phone and an address from Google count as none",
         sr.expected_route(labeled(Q, NO_MAIL), source(google=("phone", "address"))) == R
         and sr.expected_route(labeled(Q, NO_MAIL), source(google=("phone",))) == P),
        ("E9 limit: the expected route reads no system result: another address on the shop's site changes nothing",
         sr.expected_route(labeled(Q, NO_MAIL), ran(source(phone=None), fit("qualified", address_differs=True), BLANK)) == P),
    ]
    for label, t in (("L1", ("perhaps", Q, "", FOUND)), ("L2", ("yes", "fit", "", FOUND)), ("L4", ("yes", Q, "", "a@b")),
                     ("a missing L4 on a qualified lead", ("yes", Q, "", "")),
                     ("a not qualified lead with no fail code", ("yes", NQ, "", "")),
                     ("a not qualified lead with UNSURE as its code", ("yes", NQ, "UNSURE", ""))):
        out.append((f"truth: {label} that is not on the list stops, and the text holds no value",
                    stopped(lambda t=t: sr.Truth(*t)) and not stopped(lambda t=t: sr.Truth(*t), "a@b")))
    return out


def both_adapters():
    """E-G4. Each planted lead is given the system result that says what its label says."""
    seen, same_facts, same_route = collections.Counter(), True, True
    for (l2, l4), held, google in itertools.product([(Q, FOUND), (Q, NO_MAIL), (NQ, "")], HELD, ((), ("phone",), ("address",))):
        lead = source(**held, google=google)
        system = ran(lead, QUALIFIED if l2 == Q else FAILS, {FOUND: READY, NO_MAIL: BLANK, "": None}[l4])
        a, b = route_rules.system_facts(system, DAY), sr.expected_facts(labeled(l2, l4), lead)
        same_facts &= (a.failed, a.fit, a.email, a.phone, a.address) == (b.failed, b.fit, b.email, b.phone, b.address)
        same_route &= route_rules.decide(a).route == sr.expected_route(labeled(l2, l4), lead)
        seen[route_rules.decide(a).route] += 1
    return [("E-G4: for 36 planted leads both adapters build the same facts", same_facts and sum(seen.values()) == 36),
            ("E-G4: and give the same route; all four routes occur", same_route and set(seen) == {E, P, R, N}),
            ("E1: the expected route comes from the route rule itself", "decide(" in open(sr.__file__, encoding="utf-8").read())]


main_report("the truth adapter", truth_adapter)
main_report("both adapters", both_adapters)

# ============================================================ 2. agreement, the 4x4 table, section 7's second denominator

# lead -> (truth, what the source holds, the system's stored route)
LEADS = {
    1: (labeled(Q, FOUND), {}, E), 2: (labeled(Q, FOUND), {}, P), 3: (labeled(Q, FOUND, l1="no"), {}, R),
    4: (labeled(Q, NO_MAIL), {}, P), 5: (labeled(Q, NO_MAIL, l1="unsure"), {"phone": None}, E),
    6: (labeled(Q, NO_MAIL), {"phone": None, "address": None}, R),
    7: (labeled(NQ), {}, N), 8: (labeled(NQ, reason="DUPLICATE_ADDRESS"), {}, P),
    9: (labeled(NQ, reason="DUPLICATE_ADDRESS", l1="no"), {}, N),
    10: (labeled(Q, NOT_DET), {}, P), 11: (labeled(Q, NOT_DET), {"phone": None, "address": None}, R),
    12: (labeled(U), {}, R), 13: (labeled(U, FOUND), {}, E), 14: (labeled(U, l1="no"), {}, R),
}


def agreement():
    keys = [f"ovt:fx{n:04d}" for n in LEADS]
    truth = {k: LEADS[n][0] for k, n in zip(keys, LEADS)}
    states = {k: source(n, **LEADS[n][1]) for k, n in zip(keys, LEADS)}
    routes = {k: LEADS[n][2] for k, n in zip(keys, LEADS)}
    s = sr.score_agreement(keys, truth, states, routes)
    _, text, _ = off.captured(lambda: sr.print_agreement(s))
    table = {E: {E: 1, P: 1, R: 1, N: 0}, P: {E: 1, P: 1, R: 0, N: 0}, R: {E: 0, P: 0, R: 1, N: 0}, N: {E: 0, P: 1, R: 0, N: 2}}
    out = [
        ("section 6: the 4x4 table, expected by system, counted by hand", s["table"] == table),
        ("agreement: 5 of the 9 leads that have an expected route", s["agreement"] == [5, 9] and "5/9 = 55.6% (Wilson 95%" in text),
        ("N is every lead", s["n"] == 14),
        ("E9: L2 qualified with L4 not determined is left out and has its own line", s["l4_not_determined"] == 2
         and re.search(r"L4 not determined[^\n]*: 2\b", text) is not None),
        ("E9: L2 unsure is left out, and where the system sent them is shown", s["l2_unsure"] == {E: 1, P: 0, R: 2, N: 0}
         and re.search(r"L2 unsure[^\n]*: 3 +system: email_ready 1 +phone_or_visit 0 +needs_review 2 +not_a_fit 0", text) is not None),
        ("E9(a): L2 qualified with L1 no or unsure has its own line, other L1 no leads are not in it",
         s["l1_cross"] == {"no": 1, "unsure": 1} and re.search(r"L2 qualified and L1 no 1 +unsure 1", text) is not None),
        ("C11: DUPLICATE_ADDRESS rows are in the table and also apart", s["duplicate_address"] == {E: 0, P: 1, R: 0, N: 1}
         and re.search(r"DUPLICATE_ADDRESS[^\n]*: 2 +system: email_ready 0 +phone_or_visit 1 +needs_review 0 +not_a_fit 1", text) is not None),
        ("E9(c): the second denominator: 5 leads with one of the two expected routes, and the not determined one with a phone",
         s["second_denominator"] == {"n": 6, "l4_not_determined": 1, "l2_unsure_outside": 3}),
        ("E9(c): its members, for the compound scorer", sr.second_denominator(keys, truth, states) == [
            keys[i] for i in (0, 1, 2, 3, 4, 9)]),
        ("E9(c): the L2 unsure count stands on the figure's line, and N", any(
            "second denominator" in x and "6" in x and "unsure, no expected route: 3" in x and "N 14" in x for x in text.splitlines())),
        ("E9(c): not determined counts with a phone alone or an address alone", [len(sr.second_denominator(
            keys[:1], {keys[0]: labeled(Q, NOT_DET)}, {keys[0]: source(**h)})) for h in HELD] == [1, 1, 1, 0]),
        ("E9(c): a Google phone is no stored phone there either", sr.second_denominator(keys[:1], {keys[0]: labeled(Q, NOT_DET)}, {
            keys[0]: source(google=("phone", "address"))}) == []),
        ("E9: the three limits are stated with the figure", all(x in text for x in (
            "accept_all", "same stored fields", "section 7, condition 4"))),
        ("D15, C23, B12(e): the failed gates and the source figure are stated", all(x in text for x in (
            "Q-G1 FAIL, Q-G2 FAIL", "D-G1 FAIL 17 of 21", "D-G2 FAIL 3 of 13", "25/40 = 62.5%"))),
        ("the agreement report holds no lead key and gives no verdict", "ovt:" not in text and "PASS" not in text),
    ]
    empty = sr.score_agreement(keys[11:], truth, states, routes)
    _, text, exc = off.captured(lambda: sr.print_agreement(empty))
    out.append(("no lead with an expected route: 0 of 0 is n/a, not a percentage", exc is None and empty["agreement"] == [0, 0]
                and "0/0 = n/a" in text))
    for label, r in (("no route", None), ("a route that is none of the four", "skip")):
        out.append((f"a lead with {label} stops: it is never left out in silence", stopped(
            lambda r=r: sr.score_agreement(keys, truth, states, {**routes, keys[0]: r}), "route")))
    out.append(("a lead without a label stops", stopped(lambda: sr.score_agreement(
        keys, {k: truth[k] for k in keys[1:]}, states, routes), "label")))
    out.append(("a repeated lead stops", stopped(lambda: sr.score_agreement([*keys, keys[0]], truth, states, routes), "twice")))
    return out


main_report("agreement", agreement)


# ============================================================================================ 3. E-G3, violation by violation

def routed(state, day=DAY):
    return sr.replay([state], {}, day)[0]


def broken(state, route=None, day=DAY, **change):
    """The lead as the rule routes it, then changed: what a faulty rule would have stored."""
    s = routed(state, day)
    s = {**s, "routed": {**s["routed"], **change}}
    return s if route is None else {**s, "route": route, "routed": {**s["routed"], "route": route}}


def violations():
    def found(state, day=DAY, claimed=()):
        return sr.violations(state, day, set(claimed))
    lead, late = source(), DAY + datetime.timedelta(days=31)
    good = {"email_ready": ran(lead), "phone_or_visit": ran(lead, contact=BLANK), "unsure": ran(lead, UNSURE),
            "open_not_proven": ran(lead, OPEN), "not_qualified": ran(lead, FAILS, None), "brand": ran(lead, None, None, SKIP),
            "a failed stage": ran(lead, None, status="error", codes=["NODE_ERROR:qualify:X"], stages={"qualify": "error"}),
            "contact was the stub": ran(lead, OPEN, None), "qualify was the stub": ran(lead, None)}
    out = [(f"E-G3: no violation on a lead as the rule routes it: {k}", found(routed(s)) == []) for k, s in good.items()]
    out += [
        ("E-G3: email_ready with no address", found(broken(good["phone_or_visit"], E)) == ["READY_WITHOUT_D8"]),
        ("E-G3: email_ready with no contact result", found(broken(ran(lead, contact=None), E)) == ["READY_WITHOUT_D8"]),
        ("E-G3: email_ready with an address that does not pass the verifier", found(broken(
            ran(lead, contact=contact(MAIL, status="accept_all")), E)) == ["READY_WITHOUT_D8"]),
        ("E-G3: D8 is counted to the route day: day 30 is allowed, day 31 is not", found(
            broken(good["email_ready"], E, late - datetime.timedelta(days=1)), late - datetime.timedelta(days=1)) == []
         and found(broken(good["email_ready"], E, late), late) == ["READY_WITHOUT_D8"]),
        ("E-G3: an unsure lead on another route", [found(broken(good["unsure"], r)) for r in (E, P, N)]
         == [["FAILED_OR_UNSURE_OUTSIDE"]] * 3),
        ("E-G3: an intake skip or a not_qualified lead on another route", [found(broken(s, R)) for s in (
            good["brand"], good["not_qualified"])] == [["NOT_A_FIT_OUTSIDE"]] * 2),
    ]
    failures = {"status error": {"status": "error"}, "a stage error": {"stage_status": {"owner": "error"}},
                "a stage time-out": {"stage_status": {"contact": "timeout"}}, "a node error code": {"reason_codes": ["NODE_ERROR:x"]},
                "a time-out code": {"reason_codes": ["NODE_TIMEOUT:owner"]}, "a Get Persons error": {"reason_codes": ["OWNER_GP_ERROR"]}}
    for name, change in failures.items():
        out.append((f"E-G3: a failed lead on another route: {name}", found({**routed(ran(lead)), **change})
                    == ["FAILED_OR_UNSURE_OUTSIDE"]))
    out.append(("E-G3: a not_qualified lead that failed belongs on needs_review, and on not_a_fit it is a violation", (
        found(broken({**good["not_qualified"], "status": "error"}, R)), found(broken({**good["not_qualified"], "status": "error"}, N)))
        == ([], ["FAILED_OR_UNSURE_OUTSIDE"])))

    # ---- a claimed address (D13, E6(d))
    hidden = ran(lead, contact=contact(CLAIMED, claimed=(CLAIMED,)))
    next_one = ran(lead, contact=contact(CLAIMED, MAIL, claimed=(CLAIMED,)))
    quote = ran(lead, fit("unsure", "UNSURE", "operating", quotes=[("barbershop", f"Our barbers: {CLAIMED.upper()}.")]), BLANK)
    link = {**ran(lead, UNSURE, BLANK), "website": lead_state.source_field(
        "https://plovitrax.com/?m=" + CLAIMED.replace("@", "%40"), "overture", "s3://x", "2026-12-11", "x")}
    c = [CLAIMED]
    out += [
        ("claimed: alone, or before the next candidate: the rule's own answer is clean", found(routed(hidden), claimed=c) == []
         and found(routed(next_one), claimed=c) == [] and routed(next_one)["route"] == E),
        ("claimed: its text in a route record", found(broken(hidden, task=f"EMAIL {CLAIMED}"), claimed=c) == ["CLAIMED_ADDRESS"]),
        ("claimed: its text in a quote of the review queue, whatever the case", found(routed(quote), claimed=c) == ["CLAIMED_ADDRESS"]),
        ("claimed: its text in the link of the review queue, escaped", found(routed(link), claimed=c) == ["CLAIMED_ADDRESS"]),
        ("claimed: the same texts are no violation for an address that is not claimed", found(routed(quote)) == found(routed(link)) == []),
        ("claimed: a longer address that only holds it is another one", found(routed(quote), claimed=["ept@merkajoon.com"]) == []
         and found(routed(quote), claimed=["kept@merkajoon.co"]) == []),
        ("claimed: a delivered address that the ledger says is claimed", found(routed(ran(lead)), claimed=[MAIL]) == ["CLAIMED_ADDRESS"]),
        ("claimed: each email task and check on a lead with no address that may be used", all(
            found(broken(hidden, checks=[x]), claimed=c) == ["CLAIMED_ADDRESS"] for x in (
                "CONFIRM_EMAIL_OWNER", "RESOLVE_EMAIL_CONFLICT", "RECHECK_EMAIL", "CHECK_HELD_EMAIL"))
         and found(broken(hidden, task="EMAIL"), claimed=c) == ["CLAIMED_ADDRESS"]),
        ("claimed: a check that is not about an email is none", found(broken(hidden, checks=["CONFIRM_ADDRESS"]), claimed=c) == []),
        ("claimed: a held address that is claimed, under CHECK_HELD_EMAIL", found(routed(ran(
            lead, contact=contact("hello@truvasko.com"))), claimed=["hello@truvasko.com"]) == ["CLAIMED_ADDRESS"]
         and found(routed(ran(lead, contact=contact("hello@truvasko.com"))), claimed=c) == []),
    ]
    # ---- open_not_proven (C19(c))
    o = good["open_not_proven"]
    shown = copy.deepcopy(good["contact was the stub"])
    shown["qualify"]["tests"]["operating"]["result"] = "pass"
    shown["qualify"]["evidence"].append({**shown["qualify"]["evidence"][0], "test": "operating"})
    out += [
        ("open_not_proven: an output without its label", found(broken(o, reason_codes=[])) == ["CALLED_QUALIFIED_OR_OPEN"]),
        ("open_not_proven: an output that calls it qualified or open", all(found(broken(
            o, reason_codes=["OPEN_NOT_PROVEN", x])) == ["CALLED_QUALIFIED_OR_OPEN"] for x in ("qualified", "QUALIFIED", "open", "confirmed_open"))),
        ("open_not_proven: a queue row that lists the operating test as proven", found(routed(shown)) == ["CALLED_QUALIFIED_OR_OPEN"]),
        ("open_not_proven: the word open in the shop's own quote is not the system's", "Open 7 days" in json.dumps(
            sr.outputs(routed(good["contact was the stub"]))) and found(routed(good["contact was the stub"])) == []),
        ("a qualified lead may be called qualified", found(broken(good["email_ready"], reason_codes=["qualified"])) == []),
    ]
    both = broken({**good["open_not_proven"], "status": "error"}, E, reason_codes=[])
    out.append(("one lead can break several rules, each counted once", found(both) == [
        "FAILED_OR_UNSURE_OUTSIDE", "CALLED_QUALIFIED_OR_OPEN"]))
    return out


main_report("violations", violations)


def as_stored():
    """What replay() makes is what the graph would store: the stage's own record, then the duplicate marks."""
    pair = [{**ran(source(n), contact=BLANK), "source_attrs": {"address_group": "g1"}} for n in (1, 2)]
    a, b = sr.replay(pair, {"g1": [p["lead_key"] for p in pair]}, DAY)
    want = route_stage.update(pair[0], DAY)
    return [("replay: the route, the status and the record are the route stage's", (a["route"], a["status"]) == (want["route"], want["status"])
             and {k: v for k, v in a["routed"].items() if k not in ("checks", "duplicate")}
             == {k: v for k, v in want["routed"].items() if k not in ("checks", "duplicate")}),
            ("replay: the marks of the duplicate pass are in the record", a["routed"]["duplicate"]["possible"] == [b["lead_key"]]
             and a["routed"]["checks"] == ["CHECK_DUPLICATE"]),
            ("replay: the lead's codes are its own and then the route's, as the graph adds them", sr.replay([ran(
                source(), OPEN, None)], {}, DAY)[0]["reason_codes"] == ["OPEN_NOT_PROVEN", "MISSING_RESULT:owner", "MISSING_RESULT:contact"]),
            ("replay: a needs_review lead has a queue row among its outputs, another lead has none",
             "queue" in sr.outputs(routed(ran(source(), UNSURE))) and "queue" not in sr.outputs(a))]


main_report("the replayed record", as_stored)


# ======================================================================================================= 4. E-G5

def evidence():
    def counts(state):
        s = routed(state)
        return sr.evidence(s, wide=True), sr.evidence(s, wide=False)
    lead = source()
    bad = copy.deepcopy(lead)
    bad["phone"]["source_text"] = "[]"
    no_url = copy.deepcopy(lead)
    no_url["address"]["source_url"] = None
    lost = copy.deepcopy(READY)
    lost["candidates"][0]["finds"][0]["source_text"] = "Write to us"
    two = copy.deepcopy(READY)
    two["candidates"][0]["finds"].append({**two["candidates"][0]["finds"][0], "source_text": "Write to us"})
    none = copy.deepcopy(READY)
    none["candidates"][0]["finds"] = []
    visit = source(phone=None)
    visit["address"]["retrieved_at"] = None
    return [
        ("E-G5 as settled: phone, address and delivered email of every lead; narrow: the deciding field", [counts(s) for s in (
            ran(lead), ran(lead, contact=BLANK), ran(source(phone=None), contact=BLANK), ran(lead, UNSURE), ran(lead, None, None, SKIP))]
         == [([0, 3], [0, 1]), ([0, 2], [0, 1]), ([0, 1], [0, 1]), ([0, 3], [0, 0]), ([0, 2], [0, 0])]),
        ("E-G5: a phone that is not in its source text, on any route", [counts(s) for s in (
            ran(bad), ran(bad, contact=BLANK), ran(bad, UNSURE))] == [([1, 3], [0, 1]), ([1, 2], [1, 1]), ([1, 3], [0, 0])]),
        ("E-G5: an address with no source URL; narrow does not see it beside a phone", counts(ran(no_url, contact=BLANK))
         == ([1, 2], [0, 1])),
        ("E-G5: an address with no date that decides a visit", counts(ran(visit, contact=BLANK)) == ([1, 1], [1, 1])),
        ("E-G5: an email that is not in the excerpt of each find, or has no find at all", [counts({**ran(lead), "contact": x})[0] for x in (
            lost, none, two)] == [[1, 3]] * 3 and sr.evidence(broken({**ran(lead), "contact": lost}, E), wide=False) == [1, 1]),
        ("E-G5: a Google value is not read by the rule, so it is not checked", counts(ran(source(google=("phone", "address")),
                                                                                       contact=BLANK)) == ([0, 0], [0, 0])),
    ]


main_report("evidence", evidence)
bare = routed(ran(source(phone=None, address=None), contact=BLANK))
check("E-G5: with no field to check the gate is not computed, it does not pass", sr.summarize(
    {"q": [bare]}, (("x", "q", {R: 1}),), DAY, set())[0]["gates"]["E-G5"]["pass"] is None)


# ================================================================================================= 5. a replay, end to end

FIRST = {1: lambda s: ran(s, None, None, SKIP), 2: lambda s: ran(s, UNSURE, None, status="needs_review"),
         3: lambda s: ran(s, OPEN, None), 4: lambda s: ran(s, UNSURE, None, status="needs_review")}
SECOND = {1: lambda s: ran(s, None, READY), 2: lambda s: ran(s, None, BLANK), 3: lambda s: ran(s, None, None, SKIP),
          4: lambda s: ran(s, None, contact(CLAIMED, claimed=(CLAIMED,))), 5: lambda s: ran(s, None, contact(MAIL, overture=(OTHER,)))}
WANT = ((sr.REPLAY[0][0], "q-test", {N: 1, R: 3}), (sr.REPLAY[1][0], "c-test", {N: 1, R: 4}))


def make_run(path, run_id, plan, change=None):
    """A database in the stored shape: the leads through the real load, the run through the real writer."""
    fx.make_db(path, [fx.spec(n) for n in plan])
    conn = e2e_db.connect(path)
    try:
        for n, stage in plan.items():
            e2e_db.write_graph_result(conn, run_id, stage(e2e_db.lead_to_state(conn, f"ovt:fx{n:04d}", run_id, "c")))
        if change:
            conn.execute(change)
    finally:
        conn.close()
    return path


def make_ledger(path, *claimed):
    log = hv.CheckLog(path)
    for a, outcome in [(MAIL, "answered"), *((x, "claimed") for x in claimed)]:
        log.settle(log.reserve(a), 1.0, answer=hv._record(outcome, "2026-12-30", {"status": "valid"} if outcome == "answered" else None))
    return path


class World:
    def __init__(self, name, claimed=(CLAIMED,), first=FIRST, second=SECOND, change=(None, None)):
        self.folder = os.path.join(SD, name)
        self.copies = os.path.join(self.folder, "copies")
        os.makedirs(self.copies)
        self.qualify = make_run(os.path.join(self.copies, "a.db"), "q-test", first, change[0])
        self.contact = make_run(os.path.join(self.copies, "b.db"), "c-test", second, change[1])
        self.ledger = make_ledger(os.path.join(self.copies, "ledger.jsonl"), *claimed)

    def run(self, replay_id="r1", *more, want=WANT, **paths_):
        argv = ["--area", fx.AREA, "--replay", replay_id, "--qualify-copy", paths_.get("qualify", self.qualify), "--contact-copy",
                paths_.get("contact", self.contact), "--ledger-copy", paths_.get("ledger", self.ledger), *more]
        code, text, exc = off.captured(lambda: sr.main(argv, folder=self.folder, today=DAY, runs=want))
        if exc is not None:
            raise exc
        return code, text, os.path.join(self.folder, "score_route", replay_id)


def replayed():
    w = World("good")
    before = [sr.ec.file_sha256(p) for p in (w.qualify, w.contact, w.ledger)]
    code, text, out_dir = w.run()
    with open(os.path.join(out_dir, "rows.csv"), encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as f:
        s = json.load(f)
    files = "".join(open(os.path.join(out_dir, x), encoding="utf-8").read() for x in os.listdir(out_dir))
    out = [
        ("replay: every gate passes and the counts are as written down: exit 0", code == 0 and "RESULT PASS" in text),
        ("replay: the routes of both runs are counted", "email_ready 0   phone_or_visit 0   needs_review 3   not_a_fit 1" in text
         and "email_ready 0   phone_or_visit 0   needs_review 4   not_a_fit 1" in text and text.count("as written down in E12: yes") == 2),
        ("replay: E-G3 counts each kind of violation", "E-G3 PASS   violations 0" in text and all(f"{v} 0" in text for v in sr.VIOLATIONS)),
        ("replay: E-G5, both readings beside each other, the narrow one labeled and not gated",
         re.search(r"E-G5 PASS +evidence failures 0 of 20 fields", text) is not None
         and re.search(r"narrow reading[^\n]*0 of 0 fields[^\n]*not gated", text) is not None),
        ("replay: E-G5: it cites the amendment that fixes the reading", "E18" in text and "needs a dated amendment" not in text),
        ("replay: how many claimed addresses were searched for", "claimed addresses searched for: 1" in text and "nothing to test" not in text),
        ("replay: E-G1, E-G2 and E-G4 are by test, each with its file", all(x in text for x in (
            "E-G1 by test", "E-G2 by test", "E-G4 by test", "eval/test_route_rules.py", "eval/test_score_e2e_route.py"))),
        ("replay: it says that it is about safety and gives no accuracy figure", "no accuracy figure" in text and "Wilson" not in text
         and "agreement" not in text.lower()),
        ("replay: the failed gates it depends on are stated", all(x in text for x in (
            "Q-G1 FAIL, Q-G2 FAIL", "D-G1 FAIL 17 of 21", "D-G2 FAIL 3 of 13", "25/40 = 62.5%"))),
        ("replay: the hashes of the three copies are printed, and no copy is changed", all(h in text for h in before)
         and [sr.ec.file_sha256(p) for p in (w.qualify, w.contact, w.ledger)] == before),
        ("replay: one row per lead, with its run", collections.Counter((r["run"], r["route"]) for r in rows) == {
            ("q-test", R): 3, ("q-test", N): 1, ("c-test", R): 4, ("c-test", N): 1}),
        ("replay: the route day is the day of the replay", {r["route_day"] for r in rows} == {"2026-12-30"} and "route day 2026-12-30" in text),
        ("replay: the routes are the rule's: the missing stage is named", next(r["reason_codes"] for r in rows if r["run"] == "q-test"
         and r["lead_key"] == "ovt:fx0003") == "OPEN_NOT_PROVEN|MISSING_RESULT:owner|MISSING_RESULT:contact"),
        ("replay: summary.json holds the gates", s["gates"]["E-G3"]["pass"] is s["gates"]["E-G5"]["pass"] is True
         and s["as_written_down"] is True and s["gates"]["E-G5"]["narrow"] == [0, 0]),
        ("section 11: no address, name, phone or website in the files, and no lead key on the console", "@" not in files
         and "@" not in text and "ovt:" not in text and not re.search(r"555|\.com|qelmor", files + text, re.I)
         and not any(x.lower() in (files + text).lower() for x in fx.COINED)),
        ("the output folder is never overwritten", w.run()[0] == 2 and "already exists" in w.run()[1]),
    ]
    return out


main_report("a replay", replayed)


def verdicts():
    out = []
    w = World("verdicts")
    code, text, _ = w.run("counts", want=(WANT[0], (*WANT[1][:2], {N: 2, R: 3})))
    out.append(("other counts than written down: E-G3 still passes, its own line says no, exit 1", code == 1 and "E-G3 PASS" in text
                and text.count("as written down in E12: no") == 1 and "RESULT FAIL" in text))
    w = World("no_claims", claimed=(), second={**SECOND, 4: SECOND[2]})
    code, text, _ = w.run()
    out.append(("no claimed address in the ledger: it says that the check had nothing to test", code == 0
                and "claimed addresses searched for: 0   the claimed check had nothing to test" in text))
    w = World("leak", first={**FIRST, 2: lambda s: ran(s, fit("unsure", "UNSURE", "operating", quotes=[
        ("barbershop", f"Barbers, write to {CLAIMED}")]), None)})
    code, text, out_dir = w.run()
    out.append(("a claimed address in the review queue: E-G3 fails, exit 1, and it is not printed or written", code == 1
                and "E-G3 FAIL   violations 1" in text and "CLAIMED_ADDRESS 1" in text and CLAIMED not in text and CLAIMED not in "".join(
                    open(os.path.join(out_dir, x), encoding="utf-8").read() for x in os.listdir(out_dir))))
    w = World("evidence", change=("UPDATE lead_fields SET source_text = 'x' WHERE field = 'phone' AND lead_key = 'ovt:fx0002'", None))
    code, text, _ = w.run()
    out.append(("a phone with no evidence on a needs_review lead: E-G5 fails, the narrow reading does not see it, exit 1", code == 1
                and "E-G5 FAIL   evidence failures 1 of 20 fields" in text and "0 of 0 fields" in text and "E-G3 PASS" in text))
    return out


main_report("verdicts", verdicts)


def refusals():
    w, out = World("stops"), []

    def stops(label, says, replay_id="x", *more, **k):
        code, text, out_dir = w.run(replay_id, *more, **k)
        out.append((f"stop: {label}", code == 2 and says in text and "STOP" in text and not os.path.exists(out_dir)))
    originals = {"qualify": "e2e.db", "contact": "contact55.db", "ledger": "hunter_checks.jsonl"}
    for k, name in originals.items():
        path = os.path.join(w.folder, name)
        shutil.copy(getattr(w, k), path)
        stops(f"the area's own {name}, not a copy", "copy", **{k: path})
        stops(f"a file that is not there, for {name}", "not found", **{k: os.path.join(w.copies, "none")})
    os.link(os.path.join(w.folder, "e2e.db"), os.path.join(w.copies, "same.db"))
    stops("a hard link to the area's own database", "copy", qualify=os.path.join(w.copies, "same.db"))
    stops("the two copies the wrong way round", "no row", qualify=w.contact, contact=w.qualify)
    stops("a replay id that is not one", "--replay", "../x")
    stops("another area", "Charlotte dev only", "x", "--area", "nashville")
    stops("a ledger with no claimed address although a contact result holds one", "ledger",
          ledger=make_ledger(os.path.join(w.copies, "other.jsonl")))
    old = make_run(os.path.join(w.copies, "old.db"), "q-test", FIRST, "UPDATE schema_meta SET value = '3' WHERE key = 'schema_version'")
    stops("a database schema it does not know", "schema version 3", qualify=old)
    four = make_run(os.path.join(w.copies, "four.db"), "q-test", FIRST, "ALTER TABLE graph_results DROP COLUMN route_json")
    with contextlib.closing(e2e_db.connect(four)) as conn:
        conn.execute("UPDATE schema_meta SET value = '4' WHERE key = 'schema_version'")
    before = sr.ec.file_sha256(four)
    out.append(("a schema 4 copy, as both stored databases are, is read as it is and not migrated",
                w.run("four", qualify=four)[0] == 0 and sr.ec.file_sha256(four) == before))
    bad = make_run(os.path.join(w.copies, "bad.db"), "q-test", FIRST, "UPDATE graph_results SET intake_json = "
                   "'{\"decision\":\"skip\",\"reasons\":[\"Plovitrax\"]}' WHERE lead_key = 'ovt:fx0001'")
    code, text, _ = w.run("bad", qualify=bad)
    out.append(("an unexpected error prints its type only", code == 2 and "STOP: ValueError" in text and "lovitrax" not in text))
    return out


main_report("refusals", refusals)


# ==================================================================================================== 6. the constants

check("E12: the two stored runs, and the counts written down before the replay", [(r, w) for _, r, w in sr.REPLAY] == [
    ("c-charlotte-2-info", {N: 1, R: 44}), ("d-charlotte-1", {N: 4, R: 51})])
check("E-G3: one code for each of the five violations of E12", sr.VIOLATIONS == (
    "READY_WITHOUT_D8", "FAILED_OR_UNSURE_OUTSIDE", "NOT_A_FIT_OUTSIDE", "CLAIMED_ADDRESS", "CALLED_QUALIFIED_OR_OPEN"))
with open(sr.__file__, encoding="utf-8") as fh:
    SOURCE = fh.read()
check("the violations are found without the rule's own failure, fit or D8 code", not re.search(
    r"route_rules\._(failed|fit|email|delivered_reasons)|ready_blockers", SOURCE))
check("no captured output holds an address or a lead key", "ovt:" not in "\n".join(off.OUT) and "@" not in "\n".join(off.OUT))
fx.cleanup(SD)
sys.exit(check.finish())
