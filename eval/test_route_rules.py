"""Free checks for phase 5 part 2: src/route_rules.py (protocol eval/E2E_PROTOCOL.md, Appendix E, E1 to E8).

    python eval/test_route_rules.py

Offline. e2e_offline is imported first (dummy keys, network guard). Fixtures are invented: coined words, coined .com
domains, 555 numbers. Output is check names and counts only.

TABLE is E-G2: the route of every possible combination of facts, typed by hand from E3 and never made by the code.
The planted leads go through the real lead graph with fake runners, and their contact results are shaped by the real
contact_rules and contact_stage, so the adapter is tested on the shapes that are stored. Not here, because it is not in
this part: duplicates (E10), the expected route (E9) and storage (E11).
"""
import ast
import asyncio
import copy
import dataclasses
import datetime
import itertools
import json
import os
import re
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SRC = os.path.join(os.path.dirname(HERE), "src")
sys.path.insert(0, SRC)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import contact_rules                              # noqa: E402
import contact_stage                              # noqa: E402
import e2e_db                                     # noqa: E402
import hunter_verify as hv                        # noqa: E402
import lead_graph                                 # noqa: E402
import lead_state                                 # noqa: E402
import owner_node                                 # noqa: E402
import page_fetch                                 # noqa: E402
import qualify_rules                              # noqa: E402
import qualify_stage                              # noqa: E402
import route_rules                                # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

DAY = datetime.date(2026, 12, 30)                 # the contact run, and the route day unless a case says otherwise
SHOP, SITE = "Plovanset Quarnilde Cuts", "https://plovanset.com"
OWN, GMAIL, THIRD, FAR = "info@plovanset.com", "plovanset@gmail.com", "book@plovanset.com", "hello@brimsolet.com"
COINED = ("plovanset", "quarnilde", "brimsolet", "wexhollin", "dravanko")

# ============================================================================================ the table (E-G2)
# One letter a column: E email_ready, P phone_or_visit, R needs_review, N not_a_fit. The eight columns:
#   phone               -  -  -  -  y  y  y  y
#   address             -  -  y  y  -  -  y  y
#   site shows another  -  y  -  y  -  y  -  y         (E7)
TABLE = {
    # the lead failed
    (True, "qualified", "ready"): "RRRRRRRR",
    (True, "qualified", "not_ready"): "RRRRRRRR",
    (True, "qualified", "none"): "RRRRRRRR",
    (True, "qualified", "no_result"): "RRRRRRRR",
    (True, "open_not_proven", "ready"): "RRRRRRRR",
    (True, "open_not_proven", "not_ready"): "RRRRRRRR",
    (True, "open_not_proven", "none"): "RRRRRRRR",
    (True, "open_not_proven", "no_result"): "RRRRRRRR",
    (True, "unsure", "ready"): "RRRRRRRR",
    (True, "unsure", "not_ready"): "RRRRRRRR",
    (True, "unsure", "none"): "RRRRRRRR",
    (True, "unsure", "no_result"): "RRRRRRRR",
    (True, "not_a_fit", "ready"): "RRRRRRRR",
    (True, "not_a_fit", "not_ready"): "RRRRRRRR",
    (True, "not_a_fit", "none"): "RRRRRRRR",
    (True, "not_a_fit", "no_result"): "RRRRRRRR",
    (True, "no_result", "ready"): "RRRRRRRR",
    (True, "no_result", "not_ready"): "RRRRRRRR",
    (True, "no_result", "none"): "RRRRRRRR",
    (True, "no_result", "no_result"): "RRRRRRRR",
    # it did not
    (False, "qualified", "ready"): "EEEEEEEE",
    (False, "qualified", "not_ready"): "RRPRPPPP",
    (False, "qualified", "none"): "RRPRPPPP",
    (False, "qualified", "no_result"): "RRRRRRRR",
    (False, "open_not_proven", "ready"): "EEEEEEEE",
    (False, "open_not_proven", "not_ready"): "RRPRPPPP",
    (False, "open_not_proven", "none"): "RRPRPPPP",
    (False, "open_not_proven", "no_result"): "RRRRRRRR",
    (False, "unsure", "ready"): "RRRRRRRR",
    (False, "unsure", "not_ready"): "RRRRRRRR",
    (False, "unsure", "none"): "RRRRRRRR",
    (False, "unsure", "no_result"): "RRRRRRRR",
    (False, "not_a_fit", "ready"): "NNNNNNNN",
    (False, "not_a_fit", "not_ready"): "NNNNNNNN",
    (False, "not_a_fit", "none"): "NNNNNNNN",
    (False, "not_a_fit", "no_result"): "NNNNNNNN",
    (False, "no_result", "ready"): "RRRRRRRR",
    (False, "no_result", "not_ready"): "RRRRRRRR",
    (False, "no_result", "none"): "RRRRRRRR",
    (False, "no_result", "no_result"): "RRRRRRRR",
}
COLUMNS = ((False, False, False), (False, False, True), (False, True, False), (False, True, True),
           (True, False, False), (True, False, True), (True, True, False), (True, True, True))
LETTERS = {"E": "email_ready", "P": "phone_or_visit", "R": "needs_review", "N": "not_a_fit"}


# ================================================================================================= planted leads

def checked(outcome="answered", status="valid", age=0, **fields):
    """Hunter's stored answer, made `age` days before DAY."""
    day = (DAY - datetime.timedelta(days=age)).isoformat()
    if outcome != "answered":
        return hv._record(outcome, None if outcome in ("no_time", "credit_cap", "answer_lost") else day)
    return hv._record("answered", day, {"status": status, "smtp_check": True, "block": False, "webmail": False, **fields})


def contact(site=(), overture=(), checks=None, notice=False, evidence=True, mail=None, verified=True):
    """A stored contact result, by the real rules and the real stage. checks: address -> Hunter's answer (valid if not
    given). evidence=False: the stored excerpt does not hold the address."""
    checks = checks or {}
    finds = [contact_rules.Find(a, "site", "text", SITE + "/", "2026-12-30", f"Write to {a}" if evidence else "Write to us",
                                False, notice) for a in site]
    finds += [contact_rules.Find(a, "overture", "field", "s3://x/#id=rr1", "2026-12-11", json.dumps(list(overture)))
              for a in overture]
    d = contact_rules.decide(finds, "plovanset.com", None, lambda domain: (mail or {}).get(domain, "yes"))
    if verified:
        d = contact_rules.withhold_claimed(
            d, lambda a: checks.get(a) if checks.get(a, {}).get("outcome") == "claimed" else None)
        d = contact_rules.verify_delivery(d, lambda a: checks.get(a) or checked())
    s = source()
    return contact_stage.to_result(d, page_fetch.SiteRead("own", (), 0), qualify_stage.lead_facts(s), s, 0, DAY)


def fit(decision, reason=None, test=None, **more):
    q = {"decision": decision, "reason_code": reason, "unsure_test": test, "evidence": [], "read_failed": False,
         "address_differs": None, **more}
    lead_state.validate_qualify(q)
    return q


QUALIFIED, OPEN = fit("qualified"), fit("open_not_proven", "OPEN_NOT_PROVEN")
UNSURE = fit("unsure", "UNSURE", "operating")
ELSEWHERE = {"address_differs": True}


def source(phone="+17045550163", address="12 Wexhollin St", website=SITE + "/", google=(), **attrs):
    values = {"business_name": SHOP, "address": address, "city": "Dravanko", "region": "NC", "postal_code": "28202",
              "phone": phone, "website": website}
    fields = {n: lead_state.source_field(v, "google_place_id" if n in google else "overture", "s3://x/#id=rr1", "2026-12-11",
                                         json.dumps([v])) for n, v in values.items() if v is not None}
    return lead_state.initial_state("ovt:rr1", "overture", fields=fields, overture_id="rr1", overture_release="2026-11-18.0",
                                    source_license='["CDLA-Permissive-2.0"]', run_id="r", code_commit="c", source_attrs=attrs)


class Runner:
    """A stage's runner: it returns what it is given, or raises it."""
    is_stub = False

    def __init__(self, result):
        self.result = result

    async def __call__(self, state):
        if isinstance(self.result, BaseException):
            raise self.result
        return copy.deepcopy(self.result)


SAVED = owner_node.blank_output("saved")
READY = contact([OWN])
NOTHING = contact()
STUB = "stub"


def planted(qualify=QUALIFIED, contact=READY, owner=SAVED, timeouts=None, **fields):
    """The final state of one lead after the real graph."""
    def runner(result, stub):
        return stub if result is STUB else Runner(result)
    g = lead_graph.build_lead_graph(qualify_runner=runner(qualify, qualify_stage.StubQualifyRunner()),
                                    owner_runner=runner(owner, owner_node.StubRunner()),
                                    contact_runner=runner(contact, contact_stage.StubContactRunner()), timeouts=timeouts)
    return asyncio.run(g.ainvoke(source(**fields)))


class Slow(Runner):
    async def __call__(self, state):
        await asyncio.sleep(5)


def shape(r):
    return r.route, list(r.reason_codes), r.task, list(r.checks)


# ==================================================================================================== scenarios

def scenarios(rr):
    """[(label, ok)] for one copy of route_rules. Each expected answer is typed here."""
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    def routed(state, day=DAY):
        return rr.decide(rr.system_facts(state, day))

    def case(label, route, codes, task, checks, day=DAY, **lead):
        ck(label, shape(routed(planted(**lead), day)) == (route, codes, task, checks))

    def facts(failed=False, fit="qualified", email="none", phone=True, address=True, differs=False, **more):
        return rr.Facts(failed=failed, fit=fit, email=email, phone=phone, address=address, address_differs=differs, **more)

    # ---- E-G2
    combos = list(itertools.product((True, False), rr.FITS, rr.EMAILS))
    ck("E-G2: the hand table has every combination of failed, fit and email, and eight columns each",
       set(combos) == set(TABLE) and len(combos) == len(TABLE) == 40 and {len(v) for v in TABLE.values()} == {8}
       and set(COLUMNS) == set(itertools.product((True, False), repeat=3)))
    wrong = [(k, i) for k, row in TABLE.items() for i, c in enumerate(COLUMNS)
             if rr.decide(facts(*k, *c)).route != LETTERS[row[i]]]
    ck(f"E-G2: all 320 combinations give the route of the hand table ({len(wrong)} differ)", not wrong)
    ck("E-G2: the four routes are the ones of E2", rr.ROUTES == ("email_ready", "phone_or_visit", "needs_review", "not_a_fit"))
    every = [facts(*k, *c) for k in TABLE for c in COLUMNS]
    ck("E1: the same facts always give the same answer", all(rr.decide(f) == rr.decide(copy.deepcopy(f)) for f in every))
    ck("E1, E3: a missing owner, the codes on the lead and the details of the address never change a route",
       all(rr.decide(f).route == rr.decide(dataclasses.replace(
           f, owner_missing=True, codes=("NOT_BARBERSHOP",), email_source="both",
           email_reasons=() if f.email == "ready" else ("EMAIL_CONFLICT", "EMAIL_HELD"))).route for f in every))
    main = {"email_ready": "EMAIL", "needs_review": "REVIEW", "not_a_fit": "NONE"}
    ck("E8: one main task for each lead, by its route and, for phone_or_visit, its phone", all(
        rr.decide(f).task == (main.get(rr.decide(f).route) or ("CALL" if f.phone else "VISIT")) for f in every))
    ck("E3 line 8: NO_CONTACT_DETAILS and FIND_CONTACT come together, only on needs_review, and never without a reason",
       all(("NO_CONTACT_DETAILS" in r.reason_codes) == ("FIND_CONTACT" in r.checks)
           and ("FIND_CONTACT" not in r.checks or r.route == "needs_review") for r in map(rr.decide, every)))
    ck("E8: a lead on not_a_fit gets no check, whatever else is known", all(
        rr.decide(dataclasses.replace(f, email_reasons=("EMAIL_CONFLICT", "EMAIL_CHECK_TOO_OLD"))).checks == ()
        for f in every if rr.decide(f).route == "not_a_fit"))

    def refused(**k):
        try:
            facts(**k)
        except ValueError:
            return True
        return False
    ck("E1: a fit or an email value that is not on the list is refused, not routed",
       refused(fit="qualifed") and refused(email="maybe") and refused(fit=None) and not refused())

    # ---- line 1: failures
    review = ("needs_review", "REVIEW")
    boom = RuntimeError("x")
    case("line 1: an error in qualify, with the error's code only; the owner stage it skipped is not called missing",
         review[0], ["NODE_ERROR:qualify:QualifyStageError"], review[1], [], qualify=qualify_stage.QualifyStageError("x"))
    case("line 1: an error in owner", review[0], ["NODE_ERROR:owner:RuntimeError"], review[1], [], owner=boom)
    case("line 1: an error in contact", review[0], ["NODE_ERROR:contact:RuntimeError"], review[1], [], contact=boom)
    slow = planted(contact=READY, timeouts={"owner": 0.05}, owner=SAVED)
    ck("line 1: control, the same lead with no time-out is email_ready", routed(slow).route == "email_ready")
    g = lead_graph.build_lead_graph(qualify_runner=Runner(QUALIFIED), owner_runner=Slow(None), contact_runner=Runner(READY),
                                    timeouts={"owner": 0.05})
    ck("line 1: a time-out", shape(routed(asyncio.run(g.ainvoke(source())))) == (
        "needs_review", ["NODE_TIMEOUT:owner"], "REVIEW", []))
    case("line 1: a Get Persons error, on a lead with an email-ready address", review[0], ["OWNER_GP_ERROR"], review[1], [],
         owner={**SAVED, "gp_status": "error"})
    case("line 1: a Get Persons error keeps OPEN_NOT_PROVEN and CONFIRM_OPEN", review[0], ["OPEN_NOT_PROVEN", "OWNER_GP_ERROR"],
         review[1], ["CONFIRM_OPEN"], qualify=OPEN, owner={**SAVED, "gp_status": "error"})
    done = planted()
    late = {**done, "route": "needs_review", "status": "error", "reason_codes": ["NODE_ERROR:crm_sync:OSError"],
            "errors": [{"node": "crm_sync", "kind": "error", "type": "OSError", "message": ""}],
            "stage_status": {**done["stage_status"], "crm_sync": "error"}}
    ck("line 1: a CRM failure after a route was set", shape(routed(late)) == (
        "needs_review", ["NODE_ERROR:crm_sync:OSError"], "REVIEW", []))
    signs = {"an entry in errors": {"errors": late["errors"]}, "a stage status error": {"stage_status": late["stage_status"]},
             "a stage status timeout": {"stage_status": {**done["stage_status"], "contact": "timeout"}},
             "status error": {"status": "error"}, "a NODE_ERROR code": {"reason_codes": ["NODE_ERROR:handler"]},
             "a NODE_TIMEOUT code": {"reason_codes": ["NODE_TIMEOUT:owner"]}, "OWNER_GP_ERROR": {"reason_codes": ["OWNER_GP_ERROR"]},
             "the owner's gp_status": {"owner": {**SAVED, "gp_status": "error"}}}
    for name, change in signs.items():
        ck(f"E1(a): {name} alone is a failure", routed({**done, **change}).route == "needs_review"
           and rr.system_facts({**done, **change}, DAY).failed is True)
    skipped_late = planted(operating_status="permanently_closed")
    ck("line 1 before line 2: an intake skip that failed later goes to needs_review",
       routed({**skipped_late, "status": "error"}).route == "needs_review")

    # ---- line 2: intake
    case("line 2: permanently closed", "not_a_fit", ["INTAKE_CLOSED"], "NONE", [], operating_status="permanently_closed")
    case("line 2: brand present", "not_a_fit", ["INTAKE_BRAND"], "NONE", [], brand_name="Brimsolet")
    case("line 2: both", "not_a_fit", ["INTAKE_CLOSED", "INTAKE_BRAND"], "NONE", [], operating_status="permanently_closed",
         brand_name="Brimsolet")
    case("line 2: temporarily closed is kept", "email_ready", [], "EMAIL", ["CONFIRM_EMAIL_OWNER"],
         operating_status="temporarily_closed")
    flagged = planted(domain_frame_count=5, address_group="grp-1")
    ck("E1: intake flags change nothing", len(flagged["intake"]["flags"]) == 2
       and routed(flagged) == routed(planted()))
    old = {**planted(), "intake": {"decision": "skip", "reasons": ["INTAKE_AT_NAME"]}}
    try:
        routed(old)
        ck("line 2: a skip for neither reason (a run from before B12) is refused, not routed", False)
    except ValueError as e:
        ck("line 2: a skip for neither reason (a run from before B12) is refused, not routed", "INTAKE" not in str(e))

    # ---- line 3: not_qualified
    for code in ("NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING", "DUPLICATE_ADDRESS"):
        case(f"line 3: not_qualified, {code}", "not_a_fit", [code], "NONE", [], qualify=fit("not_qualified", code))
    case("line 3: not_qualified although another page failed to read (C9), and with another address on the site",
         "not_a_fit", ["NOT_BARBERSHOP"], "NONE", [], qualify=fit("not_qualified", "NOT_BARBERSHOP", read_failed=True, **ELSEWHERE))

    # ---- line 4: missing results
    case("line 4: no qualify result (the stub), contact done", "needs_review", ["MISSING_RESULT:qualify"], "REVIEW", [],
         qualify=STUB)
    case("line 4: no contact result (the stub), qualify done", "needs_review", ["MISSING_RESULT:contact"], "REVIEW", [],
         contact=STUB)
    case("line 4: neither, and no owner", "needs_review",
         ["MISSING_RESULT:qualify", "MISSING_RESULT:owner", "MISSING_RESULT:contact"], "REVIEW", [],
         qualify=STUB, contact=STUB, owner=STUB)
    case("line 4 before line 5: unsure with no contact result keeps UNSURE", "needs_review",
         ["UNSURE", "MISSING_RESULT:contact"], "REVIEW", [], qualify=UNSURE, contact=STUB)
    case("line 4: open_not_proven with no contact result", "needs_review", ["OPEN_NOT_PROVEN", "MISSING_RESULT:contact"],
         "REVIEW", ["CONFIRM_OPEN"], qualify=OPEN, contact=STUB)
    case("line 4: contact 'ok' with nothing stored", "needs_review", ["MISSING_RESULT:contact"], "REVIEW", [], contact=None)
    ck("line 4: qualify 'ok' with nothing stored, and a qualify result with no decision",
       shape(routed({**planted(), "qualify": None}))[:2] == ("needs_review", ["MISSING_RESULT:qualify"])
       and shape(routed({**planted(), "qualify": fit(None)}))[:2] == ("needs_review", ["MISSING_RESULT:qualify"]))
    ck("line 4: a lead that no stage has run on", shape(routed(source()))[:2] == (
        "needs_review", ["MISSING_RESULT:qualify", "MISSING_RESULT:owner", "MISSING_RESULT:contact"]))
    case("line 4: a missing owner result adds its code and keeps the route", "email_ready", ["MISSING_RESULT:owner"], "EMAIL",
         ["CONFIRM_EMAIL_OWNER"], owner=STUB)
    case("line 4: owner and contact skipped on purpose are not missing (C10)", "not_a_fit", ["NO_STOREFRONT"], "NONE", [],
         qualify=fit("not_qualified", "NO_STOREFRONT"), owner=STUB, contact=STUB)
    case("line 4: nor are they after an intake skip (B12(a))", "not_a_fit", ["INTAKE_BRAND"], "NONE", [], qualify=STUB,
         owner=STUB, contact=STUB, brand_name="Brimsolet")

    # ---- line 5: unsure
    for t in lead_state.QUALIFY_TESTS:
        case(f"line 5: unsure on {t}, with an email-ready address", "needs_review", ["UNSURE"], "REVIEW", [],
             qualify=fit("unsure", "UNSURE", t))
    case("line 5: unsure after a failed read", "needs_review", ["UNSURE", "QUALIFY_READ_FAILED"], "REVIEW", [],
         qualify=fit("unsure", "UNSURE", "operating", read_failed=True))
    case("line 5: E6 gives an unsure lead no email reason, E8 still gives it the checks", "needs_review", ["UNSURE"], "REVIEW",
         ["RESOLVE_EMAIL_CONFLICT", "CONFIRM_ADDRESS"], qualify={**UNSURE, **ELSEWHERE}, contact=contact([OWN], [GMAIL]))
    ck("line 5: the facts alone give UNSURE", rr.decide(facts(fit="unsure")).reason_codes == ("UNSURE",))

    # ---- line 6: email_ready
    owned = ["CONFIRM_EMAIL_OWNER"]
    for name, c, where in (("own site only", READY, "own_site"), ("both the same", contact([OWN], [OWN]), "both"),
                           ("Overture only", contact(overture=[OWN]), "overture_only"),
                           ("webmail that passed", contact(overture=[GMAIL], checks={GMAIL: checked(status="webmail")}),
                            "overture_only")):
        r = routed(planted(contact=c))
        ck(f"line 6, E5(c): {name}", shape(r) == ("email_ready", [], "EMAIL", owned)
           and r.email_source == where and r.not_for_email is False)
    case("line 6: a lead with no phone and no address", "email_ready", [], "EMAIL", owned, phone=None, address=None)
    tagged = copy.deepcopy(READY)
    tagged["candidates"][0]["tag"] = "owner"
    ck("line 6: an owner tag changes nothing", routed(planted(contact=tagged)) == routed(planted()))

    # ---- E4: open_not_proven
    case("E4: open_not_proven with an email-ready address", "email_ready", ["OPEN_NOT_PROVEN"], "EMAIL",
         ["CONFIRM_OPEN", "CONFIRM_EMAIL_OWNER"], qualify=OPEN)
    case("E4: open_not_proven with a phone", "phone_or_visit", ["OPEN_NOT_PROVEN", "NO_EMAIL_FOUND"], "CALL", ["CONFIRM_OPEN"],
         qualify=OPEN, contact=NOTHING)
    case("E4: open_not_proven with nothing", "needs_review", ["OPEN_NOT_PROVEN", "NO_CONTACT_DETAILS", "NO_EMAIL_FOUND"],
         "REVIEW", ["CONFIRM_OPEN", "FIND_CONTACT"], qualify=OPEN, contact=NOTHING, phone=None, address=None)
    ck("E4: CONFIRM_OPEN on every route an open_not_proven lead can take, and the code is always there", all(
        "CONFIRM_OPEN" in r.checks and "OPEN_NOT_PROVEN" in r.reason_codes
        for r in (rr.decide(f) for f in every if f.fit == "open_not_proven")))
    ck("C19(c): no answer calls such a lead qualified or open", all(
        not {"qualified", "open", "confirmed_open"} & {r.route, r.task, *r.reason_codes, *r.checks}
        for r in (rr.decide(f) for f in every if f.fit == "open_not_proven")))

    # ---- E5: the route day
    def on(days):
        return DAY + datetime.timedelta(days=days)
    ck("E5(b): a check 30 days old on the route day counts, one 31 days old does not",
       routed(planted(), on(30)).route == "email_ready" and shape(routed(planted(), on(31))) == (
           "phone_or_visit", ["EMAIL_CHECK_TOO_OLD"], "CALL", ["RECHECK_EMAIL"]))
    older = contact([OWN], checks={OWN: {**checked(), "verified_on": "2026-12-10"}})
    ck("E5(b): the older of our call and Hunter's own check counts", older["email_ready"] is True
       and routed(planted(contact=older), on(10)).route == "email_ready"
       and routed(planted(contact=older), on(11)).route == "phone_or_visit")
    ck("E5(a): a stored email_ready does not outlive its check, and the stored lead is not changed", READY["email_ready"] is True
       and routed(planted(), on(400)).not_for_email is True and READY["email_ready"] is True)
    stale = contact([OWN], checks={OWN: checked(age=31)})
    ck("E5(a): an address the contact stage did not call ready is never made ready, not even for an earlier route day",
       stale["not_ready"] == ["check_too_old"] and routed(planted(contact=stale)).route == "phone_or_visit"
       and routed(planted(contact=stale), on(-10)).route == "phone_or_visit")
    forced = {"conflict": {**contact([OWN], [GMAIL]), "email_ready": True, "not_ready": []},
              "no check": {**contact([OWN], verified=False), "email_ready": True, "not_ready": []},
              "no answer": {**contact([OWN], checks={OWN: checked("timeout")}), "email_ready": True, "not_ready": []},
              "a blocker": {**contact([OWN], notice=True), "email_ready": True}}
    ck("E5(a): a stored email_ready that its own record contradicts is not followed",
       all(routed(planted(contact=c)).route == "phone_or_visit" for c in forced.values()))

    ck("E5(a): an address stored as not ready is never made ready, also when no reason is stored with it",
       routed(planted(contact={**READY, "email_ready": False})).route == "phone_or_visit")

    # ---- E6: an address that is not email-ready. The route stays with the phone.
    def e6(label, c, codes, checks, delivered=True):
        r = routed(planted(contact=c))
        ck(f"E6: {label}", shape(r) == ("phone_or_visit", codes, "CALL", checks) and r.not_for_email is delivered
           and (r.email_source is not None) is delivered)
    e6("(a) conflict", contact([OWN], [GMAIL]), ["EMAIL_CONFLICT"], ["RESOLVE_EMAIL_CONFLICT"])
    e6("(a) a notice on its page", contact([OWN], notice=True), ["EMAIL_NOTICE"], [])
    e6("(a) failed evidence", contact([OWN], evidence=False), ["EMAIL_EVIDENCE_FAILED"], [])
    e6("(a) accept_all does not pass the verifier", contact([OWN], checks={OWN: checked(status="accept_all")}),
       ["EMAIL_NOT_PASSED"], [])
    e6("(a) Hunter's own 'unknown' is an answer", contact([OWN], checks={OWN: checked(status="unknown")}), ["EMAIL_NOT_PASSED"], [])
    e6("(a) webmail whose mailbox check is blocked", contact(overture=[GMAIL], checks={GMAIL: checked(block=True)}),
       ["EMAIL_NOT_PASSED"], [])
    e6("(a) never checked: no verifier", contact([OWN], verified=False), ["EMAIL_NOT_CHECKED"], ["RECHECK_EMAIL"])
    for outcome in ("credit_cap", "no_time", "timeout", "connection", "answer_lost", "in_progress", "http_500", "bad_answer",
                    "other_address"):
        e6(f"(a) never checked: {outcome}", contact([OWN], checks={OWN: checked(outcome)}), ["EMAIL_NOT_CHECKED"],
           ["RECHECK_EMAIL"])
    e6("(a) a check that is too old", stale, ["EMAIL_CHECK_TOO_OLD"], ["RECHECK_EMAIL"])
    e6("(a) not passed and too old: both", contact([OWN], checks={OWN: checked(status="accept_all", age=31)}),
       ["EMAIL_NOT_PASSED", "EMAIL_CHECK_TOO_OLD"], ["RECHECK_EMAIL"])
    e6("(b) held, other domain", contact([FAR]), ["EMAIL_HELD"], ["CHECK_HELD_EMAIL"], False)
    e6("(b) held, the lookup failed", contact([OWN], mail={"plovanset.com": "failed"}), ["EMAIL_HELD"], ["CHECK_HELD_EMAIL"], False)
    e6("(c) invalid", contact([OWN], checks={OWN: checked(status="invalid")}), ["EMAIL_INVALID"], [], False)
    e6("(c) disposable", contact([OWN], checks={OWN: checked(status="disposable")}), ["EMAIL_DISPOSABLE"], [], False)
    e6("(d) claimed alone", contact([OWN], checks={OWN: checked("claimed")}), ["EMAIL_CLAIMED"], [], False)
    e6("nothing found", NOTHING, ["NO_EMAIL_FOUND"], [], False)
    e6("everything dropped", contact(["info@example.com"]), ["NO_EMAIL_FOUND"], [], False)
    e6("the reasons of every address: conflict, and another one held", contact([OWN, FAR], [GMAIL]),
       ["EMAIL_CONFLICT", "EMAIL_HELD"], ["RESOLVE_EMAIL_CONFLICT"])
    e6("claimed, then the next candidate, which does not pass",
       contact([OWN, THIRD], checks={OWN: checked("claimed"), THIRD: checked(status="accept_all")}),
       ["EMAIL_NOT_PASSED", "EMAIL_CLAIMED"], [])
    e6("a claimed address in a conflict", contact([OWN], [GMAIL], checks={OWN: checked("claimed")}),
       ["EMAIL_CONFLICT", "EMAIL_CLAIMED"], ["RESOLVE_EMAIL_CONFLICT"])
    e6("nothing delivered, both given addresses withheld: no conflict to resolve",
       contact([OWN], [GMAIL], checks={OWN: checked("claimed"), GMAIL: checked(status="invalid")}),
       ["EMAIL_INVALID", "EMAIL_CLAIMED"], [], False)
    e6("two held addresses give one code", contact([FAR, "x@wexhollin.com"]), ["EMAIL_HELD"], ["CHECK_HELD_EMAIL"], False)
    case("line 6: claimed, then the next candidate, which is email-ready: no reason code", "email_ready", [], "EMAIL", owned,
         contact=contact([OWN, THIRD], checks={OWN: checked("claimed")}))
    case("line 6: an address that was not delivered adds nothing to an email-ready lead", "email_ready", [], "EMAIL", owned,
         contact=contact([OWN, FAR]))
    case("E6: an address that is not ready, and no phone or address", "needs_review", ["NO_CONTACT_DETAILS", "EMAIL_CONFLICT"],
         "REVIEW", ["RESOLVE_EMAIL_CONFLICT", "FIND_CONTACT"], contact=contact([OWN], [GMAIL]), phone=None, address=None)

    # ---- E7: phone and address
    nothing = ["NO_EMAIL_FOUND"]
    lost = ["NO_CONTACT_DETAILS", "NO_EMAIL_FOUND"]
    case("E7: phone only", "phone_or_visit", nothing, "CALL", [], contact=NOTHING, address=None)
    case("E7: address only", "phone_or_visit", nothing, "VISIT", [], contact=NOTHING, phone=None)
    case("E7: neither, only a website", "needs_review", lost, "REVIEW", ["FIND_CONTACT"], contact=NOTHING, phone=None, address=None)
    case("E7: blank values count as none", "needs_review", lost, "REVIEW", ["FIND_CONTACT"], contact=NOTHING, phone=" ", address="")
    case("E1: a phone whose source is Google counts as none", "phone_or_visit", nothing, "VISIT", [], contact=NOTHING,
         google=("phone",))
    case("E1: so does an address", "needs_review", lost, "REVIEW", ["FIND_CONTACT"], contact=NOTHING, phone=None,
         google=("address",))
    elsewhere = {**QUALIFIED, **ELSEWHERE}
    case("E7: the site shows another address, and a phone", "phone_or_visit", nothing, "CALL", ["CONFIRM_ADDRESS"],
         qualify=elsewhere, contact=NOTHING)
    case("E7: the site shows another address, and no phone", "needs_review", lost, "REVIEW", ["CONFIRM_ADDRESS", "FIND_CONTACT"],
         qualify=elsewhere, contact=NOTHING, phone=None)
    case("E7: the site shows another address, and the email is ready", "email_ready", [], "EMAIL",
         ["CONFIRM_EMAIL_OWNER", "CONFIRM_ADDRESS"], qualify=elsewhere)
    case("E7: the site shows the listed address", "phone_or_visit", nothing, "VISIT", [], contact=NOTHING, phone=None,
         qualify={**QUALIFIED, "address_differs": False})
    kept = planted(qualify=elsewhere, contact=NOTHING)
    before = copy.deepcopy(kept)
    routed(kept)
    ck("E7: the stored address is not replaced: routing changes nothing on the lead", kept == before)

    # ---- E8: tasks
    case("E8: several checks at once stand in the order of the list", "needs_review",
         ["OPEN_NOT_PROVEN", "NO_CONTACT_DETAILS", "EMAIL_CONFLICT", "EMAIL_CHECK_TOO_OLD"], "REVIEW",
         ["CONFIRM_OPEN", "RESOLVE_EMAIL_CONFLICT", "RECHECK_EMAIL", "CONFIRM_ADDRESS", "FIND_CONTACT"],
         qualify={**OPEN, **ELSEWHERE}, contact=contact([OWN], [GMAIL], checks={OWN: checked(age=31)}), phone=None)
    ck("E8: the lists hold the codes of E8, in its order; CHECK_DUPLICATE is listed and never set here",
       rr.TASKS == ("EMAIL", "CALL", "VISIT", "REVIEW", "NONE")
       and rr.CHECKS == ("CONFIRM_OPEN", "CONFIRM_EMAIL_OWNER", "RESOLVE_EMAIL_CONFLICT", "CHECK_HELD_EMAIL", "RECHECK_EMAIL",
                         "CONFIRM_ADDRESS", "FIND_CONTACT", "CHECK_DUPLICATE")
       and not any("CHECK_DUPLICATE" in rr.decide(f).checks for f in every))
    busy = planted(qualify={**OPEN, **ELSEWHERE}, contact=contact([OWN, FAR], [GMAIL], checks={OWN: checked("claimed")}),
                   owner={**SAVED, "first": "Dravanko", "last": "Wexhollin"})
    text = json.dumps(dataclasses.asdict(routed(busy)))
    ck("E6(d), E8: no address, name or other text of the lead is in the answer or the facts", not any(
        w in (text + repr(rr.system_facts(busy, DAY))).lower() for w in (*COINED, "@", "555")))

    # ---- what is never an input (E1)
    named = planted(owner={**SAVED, "first": "Dravanko", "last": "Wexhollin", "confidence": "high"})
    ck("E1: the owner's name and its confidence change nothing", routed(named) == routed(planted()))
    ck("C22: a reviewer's decision on the lead changes nothing", routed({**planted(qualify=UNSURE), "review": {
        "decision": "qualified"}}) == routed(planted(qualify=UNSURE)))

    # ---- stored rows
    stored = [planted(), planted(operating_status="permanently_closed"), planted(qualify=STUB, owner=STUB),
              planted(qualify={**UNSURE, "read_failed": True}), planted(qualify=OPEN, contact=contact([OWN], [GMAIL])),
              planted(owner={**SAVED, "gp_status": "error"}), planted(contact=boom), planted(phone=None, contact=NOTHING)]
    ck("E1: a lead read back from the database gives the same facts as the graph's own state", all(
        rr.system_facts(read_back(s, i), DAY) == rr.system_facts(s, DAY) for i, s in enumerate(stored)))
    return out


def read_back(state, number):
    """The lead and its graph result, written to a new database file and read again. graph_results holds neither the
    owner's result nor the errors."""
    conn = e2e_db.open_db(os.path.join(_tmp.name, f"rr{next(_files)}.db"))
    try:
        with e2e_db.transaction(conn):
            e2e_db.upsert_lead(conn, e2e_db.state_to_rows(state), "invented", "run1")
        e2e_db.write_graph_result(conn, "g", state)
        s = e2e_db.lead_to_state(conn, state["lead_key"], "r", "c")
        row = conn.execute("SELECT * FROM graph_results").fetchone()
        for name in ("intake", "reason_codes", "stage_status", "qualify", "contact"):
            s[name] = json.loads(row[f"{name}_json"]) if row[f"{name}_json"] is not None else None
        return {**s, "status": row["status"], "route": row["route"]}
    finally:
        conn.close()


_files = itertools.count()


def report(label, fn):
    res, _, exc = off.captured(fn)
    check(f"{label} ran to the end{f' ({type(exc).__name__})' if exc else ''}", exc is None)
    for name, ok in res or []:
        check(name, ok)
    return res


SCENARIOS = report("scenarios", lambda: scenarios(route_rules))

# ============================================================================================= the module itself
SOURCE = open(os.path.join(SRC, "route_rules.py"), encoding="utf-8").read()
TREE = ast.parse(SOURCE)
imported = {a.name for n in ast.walk(TREE) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(TREE) if isinstance(n, ast.ImportFrom)}
check("E1: no model, request or database: the module imports only data types, the clock-free rules and the code lists",
      imported <= {"dataclasses", "datetime", "lead_state", "contact_rules", "owner_node"})
used = {n.attr for n in ast.walk(TREE) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(TREE) if isinstance(n, ast.Name)}
check("E1: no clock, file or environment is read", not used & {"today", "now", "utcnow", "time", "open", "environ", "connect", "print"})


# ================================================================================================== the real site rule
def real_difference():
    """address_differs as qualify itself stores it, on its own invented page."""
    site = qualify_stage.smoke_site(DAY)
    answer = types.SimpleNamespace(error=None, claims=(), usage=types.SimpleNamespace(
        model=None, input_tokens=0, output_tokens=0, usd=0.0))
    other = dataclasses.replace(qualify_stage.SMOKE_LEAD, address="977 Wexhollin St")
    stored = [qualify_stage.LiveQualifyRunner._decide(lead, site, answer, DAY) for lead in (qualify_stage.SMOKE_LEAD, other)]
    base = planted(contact=NOTHING)
    return [("E7: the difference qualify stores is the one the adapter reads",
             [q["address_differs"] for q in stored] == [False, True]
             and [route_rules.system_facts({**base, "qualify": q}, DAY).address_differs for q in stored] == [False, True])]


report("the stored difference", real_difference)

# ========================================================================================================== mutations
MUTATIONS = [
    ("failures do not come first", "if f.failed:", "if False:", "E-G2: all 320"),
    ("30 days becomes 31", "> contact_rules.CHECK_DAYS", "> contact_rules.CHECK_DAYS + 1", "E5(b): a check 30 days"),
    ("the address counts although the site shows another", "f.address and not f.address_differs", "f.address", "E-G2: all 320"),
    ("a Google value counts", '!= "google_place_id"', '!= "nothing"', "E1: a phone whose source is Google"),
    ("no answer counts as not passed", "out.add(EMAIL_NOT_CHECKED)", "out.add(EMAIL_NOT_PASSED)", "E6: (a) never checked: timeout"),
    ("a missing owner is not recorded", "if f.owner_missing:", "if False:", "line 4: a missing owner result"),
    ("held is checked although an address is delivered", "f.email == NONE and EMAIL_HELD in reasons", "EMAIL_HELD in reasons",
     "E6: the reasons of every address"),
    ("the stored answer on readiness is ignored", 'contact["email_ready"] and not blockers', "not blockers",
     "E5(a): an address stored as not ready"),
    ("another address takes readiness away", "and not blockers else", "and not blockers | others else", "line 6: claimed, then"),
    ("a stop on purpose is not seen before a missing result", "if f.fit == NOT_A_FIT:", "if f.fit == NOT_A_FIT and f.email != NO_RESULT:",
     "line 4: owner and contact skipped"),
    ("unsure goes on", "if f.fit == UNSURE:", "if False:", "line 5: unsure on barbershop"),
]


def copy_of(text, name):
    m = types.ModuleType(name)
    m.__file__ = route_rules.__file__
    sys.modules[name] = m                         # dataclasses look their module up by name
    exec(compile(text, name, "exec"), m.__dict__)
    return m


def mutations():
    out = [("mutation control: an unchanged copy gives the same results", scenarios(copy_of(SOURCE, "rr_copy")) == SCENARIOS)]
    for i, (name, old, new, want) in enumerate(MUTATIONS):
        n = SOURCE.count(old)
        failed = [label for label, ok in scenarios(copy_of(SOURCE.replace(old, new), f"rr_m{i}")) if not ok] if n == 1 else []
        out.append((f"mutation '{name}': one place to change ({n}), caught by its named scenario ({len(failed)} fail)",
                    any(label.startswith(want) for label in failed)))
    return out


report("mutations", mutations)
# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 3 and not any(w in _all for w in COINED) and not re.search(r"\S@\S+\.com", _all))
sys.exit(check.finish())
