"""The route rule (protocol eval/E2E_PROTOCOL.md, Appendix E, E1 to E8). No model, no request, no clock, no database: the same
facts always give the same route.

system_facts(state, route_day) -> Facts     the adapter for a stored lead; the truth labels get their own (E9)
decide(facts)                  -> Routed    the route, its reason codes and the tasks

Not here: duplicates (E10; CHECK_DUPLICATE is in the list of checks and never set by decide), the expected route (E9), and
storage and the lead's status (E3, E11), which belong to the graph.

Settled by Marvin on 2027-01-01, where Appendix E leaves room:
- E6 names no codes. They are EMAIL_REASONS, and NO_EMAIL_FOUND stands for "no address found, or every one dropped".
- On lines 7 and 8 a lead gets the reasons of all its addresses: the delivered one and every held or withheld one. An
  alternate adds none.
- "Never checked" means that no answer of Hunter's is stored: no verifier, no call made, or a call with no answer. The
  contact stage stores the last two as "not_passed".
- A failed lead gets no MISSING_RESULT: its error says why the later stages did not run.

What a stored lead looks like. graph_results holds neither the owner's result nor the error list, so the adapter reads both
from what is always there: the stage statuses and the reason codes. An owner stage that is "placeholder" or "pending" has no
result. Every code the stages set (intake's, Appendix A2's, UNSURE, QUALIFY_READ_FAILED, the error's) is on the lead already
and is kept, in its order, before the codes of this rule.

No address, name or other text of the lead is in the facts or in the answer. An error message of this module holds codes only.
"""
import datetime as _dt
from dataclasses import dataclass

import contact_rules
import lead_state
from owner_node import OWNER_GP_ERROR

NOT_A_FIT = "not_a_fit"
ROUTES = (*lead_state.ROUTES, NOT_A_FIT)                                                       # E2
EMAIL_READY, PHONE_OR_VISIT, NEEDS_REVIEW = lead_state.ROUTES

NO_RESULT = "no_result"
QUALIFIED, OPEN_NOT_PROVEN, UNSURE = "qualified", "open_not_proven", "unsure"
FITS = (QUALIFIED, OPEN_NOT_PROVEN, UNSURE, NOT_A_FIT, NO_RESULT)                              # E1(b)
READY, NOT_READY, NONE = "ready", "not_ready", "none"
EMAILS = (READY, NOT_READY, NONE, NO_RESULT)                                                   # E1(c)

MISSING_RESULT = "MISSING_RESULT"                                                              # "MISSING_RESULT:<stage>"
NO_CONTACT_DETAILS = "NO_CONTACT_DETAILS"
EMAIL_REASONS = (                                                                              # E6, in the order they are given
    EMAIL_CONFLICT, EMAIL_NOTICE, EMAIL_EVIDENCE_FAILED, EMAIL_NOT_PASSED, EMAIL_NOT_CHECKED, EMAIL_CHECK_TOO_OLD,
    EMAIL_HELD, EMAIL_INVALID, EMAIL_DISPOSABLE, EMAIL_CLAIMED, NO_EMAIL_FOUND) = (
    "EMAIL_CONFLICT", "EMAIL_NOTICE", "EMAIL_EVIDENCE_FAILED", "EMAIL_NOT_PASSED", "EMAIL_NOT_CHECKED", "EMAIL_CHECK_TOO_OLD",
    "EMAIL_HELD", "EMAIL_INVALID", "EMAIL_DISPOSABLE", "EMAIL_CLAIMED", "NO_EMAIL_FOUND")

TASKS = ("EMAIL", "CALL", "VISIT", "REVIEW", "NONE")                                           # E8
CHECKS = ("CONFIRM_OPEN", "CONFIRM_EMAIL_OWNER", "RESOLVE_EMAIL_CONFLICT", "CHECK_HELD_EMAIL", "RECHECK_EMAIL",
          "CONFIRM_ADDRESS", "FIND_CONTACT", "CHECK_DUPLICATE")


@dataclass(frozen=True)
class Facts:
    """E1. The route depends on failed, fit, email, phone, address and address_differs, and on nothing below them."""
    failed: bool
    fit: str                                     # one of FITS
    email: str                                   # one of EMAILS, on the route day
    phone: bool
    address: bool
    address_differs: bool = False                # E7: the shop's own pages show addresses and none is the listed one
    owner_missing: bool = False                  # E3, line 4: no owner result, and the stage was not skipped
    email_reasons: tuple[str, ...] = ()          # of EMAIL_REASONS
    email_source: str | None = None              # E5(c), of the delivered address: own_site | both | overture_only
    codes: tuple[str, ...] = ()                  # the reason codes on the lead

    def __post_init__(self):
        if self.fit not in FITS or self.email not in EMAILS:
            raise ValueError("not a fit or email value of Appendix E")


@dataclass(frozen=True)
class Routed:
    route: str                                   # one of ROUTES
    reason_codes: tuple[str, ...]                # the lead's own first, each code once
    task: str                                    # one of TASKS
    checks: tuple[str, ...]                      # of CHECKS, in that order
    email_source: str | None                     # as in Facts
    not_for_email: bool                          # E6(a): an address is delivered and must not be mailed


# ------------------------------------------------------------------------------------------------------------ the rule

def _line(f):
    """E3, the first line that applies: (route, the codes it gives)."""
    if f.failed:
        return NEEDS_REVIEW, ()
    if f.fit == NOT_A_FIT:                                                                     # lines 2 and 3
        return NOT_A_FIT, ()
    missing = [f"{MISSING_RESULT}:{stage}" for stage, value in (("qualify", f.fit), ("contact", f.email)) if value == NO_RESULT]
    if missing:
        return NEEDS_REVIEW, missing
    if f.fit == UNSURE:
        return NEEDS_REVIEW, ("UNSURE",)
    if f.email == READY:
        return EMAIL_READY, ()
    why = f.email_reasons or ((NO_EMAIL_FOUND,) if f.email == NONE else ())
    if f.phone or (f.address and not f.address_differs):
        return PHONE_OR_VISIT, why
    return NEEDS_REVIEW, (NO_CONTACT_DETAILS, *why)


def _codes(f, given):
    """The lead's codes, then the rule's. Missing results stand in the order of the stages."""
    if f.owner_missing:
        owner = f"{MISSING_RESULT}:owner"
        at = 1 if f"{MISSING_RESULT}:qualify" in given else 0
        given = (*given[:at], owner, *given[at:])
    label = ("OPEN_NOT_PROVEN",) if f.fit == OPEN_NOT_PROVEN else ()                           # E4
    return tuple(dict.fromkeys((*f.codes, *label, *given)))


def decide(f: Facts) -> Routed:
    route, given = _line(f)
    reasons = f.email_reasons
    task = {EMAIL_READY: "EMAIL", PHONE_OR_VISIT: "CALL" if f.phone else "VISIT", NEEDS_REVIEW: "REVIEW", NOT_A_FIT: "NONE"}[route]
    when = {"CONFIRM_OPEN": f.fit == OPEN_NOT_PROVEN,
            "CONFIRM_EMAIL_OWNER": route == EMAIL_READY,
            "RESOLVE_EMAIL_CONFLICT": EMAIL_CONFLICT in reasons,
            "CHECK_HELD_EMAIL": f.email == NONE and EMAIL_HELD in reasons,
            "RECHECK_EMAIL": EMAIL_NOT_CHECKED in reasons or EMAIL_CHECK_TOO_OLD in reasons,
            "CONFIRM_ADDRESS": f.address_differs,
            "FIND_CONTACT": NO_CONTACT_DETAILS in given}
    checks = () if route == NOT_A_FIT else tuple(c for c in CHECKS if when.get(c))
    return Routed(route, _codes(f, given), task, checks, f.email_source, f.email == NOT_READY)


# --------------------------------------------------------------------------------------------------- the system adapter

_ERROR_CODES = ("NODE_ERROR:", "NODE_TIMEOUT:")                                                # lead_graph.on_node_error
_SKIPS = {lead_state.INTAKE_CLOSED, lead_state.INTAKE_BRAND}                                   # B12(a)
_BLOCKERS = {"notice": EMAIL_NOTICE, "evidence": EMAIL_EVIDENCE_FAILED, "check_too_old": EMAIL_CHECK_TOO_OLD}
_WITHHELD = {"invalid": EMAIL_INVALID, "disposable": EMAIL_DISPOSABLE, "claimed": EMAIL_CLAIMED}
_SOURCES = {("site",): "own_site", ("site", "overture"): "both", ("overture",): "overture_only"}


def _failed(state):
    """E1(a)."""
    codes = state.get("reason_codes") or []
    return (bool(state.get("errors")) or state.get("status") == "error"
            or any(s in ("error", "timeout") for s in (state.get("stage_status") or {}).values())
            or any(c == OWNER_GP_ERROR or c.startswith(_ERROR_CODES) for c in codes)
            or (state.get("owner") or {}).get("gp_status") == "error")


def _fit(state):
    """E1(b)."""
    intake = state.get("intake") or {}
    if intake.get("decision") == "skip":
        if not _SKIPS & set(intake.get("reasons") or ()):
            raise ValueError("an intake skip that is neither closed nor brand (a run from before B12)")
        return NOT_A_FIT
    decision = (state.get("qualify") or {}).get("decision")
    return {None: NO_RESULT, "not_qualified": NOT_A_FIT}.get(decision, decision)


def _stored(state, name):
    """A stored source value that is there. Google's counts as none (section 11)."""
    field = state.get(name) or {}
    return bool((field.get("value") or "").strip()) and field.get("source") != "google_place_id"


def _delivered_reasons(contact, check, route_day):
    """E5 and E6(a): what keeps the delivered address from being email-ready on the route day. check: Hunter's stored
    record or None."""
    answered = check is not None and check["outcome"] == "answered"
    out = {_BLOCKERS[b] for b in contact["not_ready"] if b in _BLOCKERS}
    if contact["conflict"]:
        out.add(EMAIL_CONFLICT)
    if not answered:
        out.add(EMAIL_NOT_CHECKED)
    else:
        if "not_passed" in contact["not_ready"]:
            out.add(EMAIL_NOT_PASSED)
        day = min(d for d in (check["checked_on"], check["verified_on"]) if d)                 # as ready_blockers counts
        if (route_day - _dt.date.fromisoformat(day)).days > contact_rules.CHECK_DAYS:
            out.add(EMAIL_CHECK_TOO_OLD)
    return out


def _email(contact, route_day):
    """E1(c): (one of EMAILS, the reasons, the source of the delivered address). D8 decides what is email-ready; the route day
    can only take it away (E5(a))."""
    if contact is None:
        return NO_RESULT, (), None
    delivered, blockers, others = None, set(), set()
    for c in contact["candidates"]:
        if c["status"] == "delivered":
            delivered, blockers = c, _delivered_reasons(contact, c["verifier"], route_day)
        elif c["status"] == "held":
            others.add(EMAIL_HELD)
        elif c["status"] == "withheld":
            others.add(_WITHHELD[c["reason"]])
    reasons = tuple(r for r in EMAIL_REASONS if r in blockers | others)
    if delivered is None:
        return NONE, reasons, None
    source = _SOURCES[tuple(delivered["sources"])]
    return (READY, (), source) if contact["email_ready"] and not blockers else (NOT_READY, reasons, source)


def system_facts(state, route_day: _dt.date) -> Facts:
    """The facts of a lead as the graph leaves it, or as it is read back from the database. route_day: E5(b)."""
    failed = _failed(state)
    email, reasons, source = _email(state.get("contact"), route_day)
    return Facts(failed=failed, fit=_fit(state), email=email, phone=_stored(state, "phone"), address=_stored(state, "address"),
                 address_differs=(state.get("qualify") or {}).get("address_differs") is True,
                 owner_missing=not failed and (state.get("stage_status") or {}).get("owner") in (None, "pending", "placeholder"),
                 email_reasons=reasons, email_source=source, codes=tuple(state.get("reason_codes") or ()))
