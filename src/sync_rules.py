"""The sync rules (protocol eval/E2E_PROTOCOL.md, Appendix F, F2 to F7 and F11(b)). No request, no clock, no database: the same
stored leads, day, opt-outs and records in HubSpot always give the same plan. Nothing here talks to HubSpot.

sync_lead(state, sync_day, claimed) -> SyncLead     one stored lead on the sync day, by itself
make_plan(states, members, sync_day, claimed, already_sent) -> SyncPlan     the records of a whole run, duplicates included

state: a lead of a stored graph run, with its route record. sync_day: a date. claimed: the opted-out addresses of the Hunter
ledger, read just before (F6(c)). members: {B6 group: the lead keys the leads table has in it} (e2e_db.group_members).
already_sent: what HubSpot holds of this system now. When the local tables are lost it has to be read from HubSpot, or F7(b)
cannot hold.

Who may have a contact (F11(b)): INVENTED_LEADS, a fixed list of lead keys. It is asked in one place, and no argument, option,
setting or stored value changes it. Every other lead is treated as a Charlotte lead: a company at most.

Readings of Appendix F made here, where its text leaves room:
- F2, F6, F7(b): the duplicate rule is applied again with the routes of the sync day. The stored marks are not changed.
- A stored needs_review or not_a_fit stays what it is. The recount can only take something away (F6(a)).
- F4(c) before F3: an option C lead's key is its Place ID, so such a lead is not sent. Only leads of the Overture frame are.
- F4, description: a lead whose release or license is missing, or whose license has no known link, is not sent.
- F4(c), F11(b): a source field whose value holds an email address is left out like one that fails the evidence check.
- F6(c): every opted-out address counts as withheld. An alternate does not take its place: it was never checked.
- F7(b) with (a): when the record in HubSpot may no longer be sent, it is withdrawn and its partner is not sent instead.
- F7(d) with (e) and F2: of a pair confirmed after both were sent, the record that E10 holds back is withdrawn.

Not here: what only HubSpot can answer (EMAIL_TAKEN, F3(c)), partial failures (F8), storage (F9), the count check (F10), and
which leads a Charlotte sync may hold (F11(a) and (c), F14(a)): a lead does not say which list it is from.

No name, address or email is in the text form of an answer or in an error message.
"""
import datetime as _dt
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from urllib.parse import unquote

import duplicate_rules
import e2e_db
import route_rules
from duplicate_rules import DELIVERABLE
from route_rules import EMAIL_READY

# F11(b), F13: the coined leads of the dev gate, 1 to 17 and the 3 more of F-G4.
INVENTED_LEADS = frozenset((
    "ovt:invented-01", "ovt:invented-02", "ovt:invented-03", "ovt:invented-04", "ovt:invented-05",
    "ovt:invented-06", "ovt:invented-07", "ovt:invented-08", "ovt:invented-09", "ovt:invented-10",
    "ovt:invented-11", "ovt:invented-12", "ovt:invented-13", "ovt:invented-14", "ovt:invented-15",
    "ovt:invented-16", "ovt:invented-17", "ovt:invented-18", "ovt:invented-19", "ovt:invented-20"))

SEND, WITHDRAW, NONE = "send", "withdraw", "none"
# Why a lead is not sent, beside NEEDS_REVIEW and NOT_A_FIT.
FAILED, NO_LONGER_READY, NOT_AN_OVERTURE_LEAD, NO_LICENSE = "FAILED", "NO_LONGER_READY", "NOT_AN_OVERTURE_LEAD", "NO_LICENSE"
DUPLICATE, PAIR_NOT_QUALIFIED, PAIR_ALREADY_SENT = "DUPLICATE", "PAIR_NOT_QUALIFIED", "PAIR_ALREADY_SENT"

SOURCE_FIELDS = (("name", "business_name"), ("phone", "phone"), ("address", "address"), ("city", "city"), ("state", "region"),
                 ("zip", "postal_code"), ("website", "website"))                               # HubSpot's name, ours
LICENSES = {"CDLA-Permissive-2.0": "https://cdla.dev/permissive-2-0/",
            "Apache-2.0": "https://www.apache.org/licenses/LICENSE-2.0"}
FIT_LABELS = {"qualified": "Passed the system's four fit tests, unverified",
              "open_not_proven": "Operating status not confirmed (OPEN_NOT_PROVEN)"}            # F5
ADDRESS_SOURCES = ("own_site", "both", "overture_only")                                         # E5(c)
WITHDRAWN = "withdrawn"                                                                        # F7(e)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.\w")


@dataclass(frozen=True)
class Sent:
    """What HubSpot holds of this system, by our own keys."""
    companies: frozenset[str] = frozenset()      # lead keys, withdrawn ones included
    contacts: frozenset[str] = frozenset()       # contact keys


@dataclass(frozen=True)
class SyncLead:
    lead_key: str
    action: str                                  # SEND | WITHDRAW | NONE
    reason: str                                  # why it is not sent, or ""
    route: str                                   # of the sync day; the sync stores it beside the stored one (F6(b))
    sync_day: str
    company: dict | None = field(default=None, repr=False)     # HubSpot field -> value
    contact: dict | None = field(default=None, repr=False)     # the same; None without a contact
    left_out: tuple[str, ...] = ()               # F4(b): the source fields that are stored and may not be sent
    routed: route_rules.Routed | None = None
    checked_on: str | None = None                # the day of the check of the contact's address


@dataclass(frozen=True)
class SyncPlan:
    sync_day: str
    leads: tuple[SyncLead, ...]                  # every lead of the run, by lead key
    companies: dict[str, dict] = field(repr=False)             # lead key -> fields
    contacts: dict[str, dict] = field(repr=False)              # contact key -> fields
    links: tuple[tuple[str, str], ...] = field(repr=False)     # (contact key, lead key)
    withdrawn: dict[str, dict] = field(repr=False)             # lead key -> the key and the new route, nothing else
    delete_contacts: tuple[str, ...] = field(repr=False)       # F6(c): contact keys
    not_sent: dict[str, int]                     # reason -> leads, the withdrawn ones included
    left_out: dict[str, int]                     # field -> companies sent without it
    late_pairs: int                              # F7(d)
    contacts_not_renewed: int                    # contacts in HubSpot that this plan neither sends nor deletes


def contact_key(address: str) -> str:
    """F3."""
    return hashlib.sha256(address.strip().lower().encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------------- one lead

def _normal(claimed):
    return frozenset(a.strip().lower() for a in claimed)


def _without_claimed(contact, claimed):
    """F6(c): the contact result with every opted-out address withheld, in the form D13 stores it."""
    if contact is None:
        return None
    return {**contact, "delivered": None if contact["delivered"] in claimed else contact["delivered"], "candidates": [
        {**c, "address": None, "status": "withheld", "reason": "claimed", "finds": []} if c["address"] in claimed else c
        for c in contact["candidates"]]}


def _source_fields(state, invented):
    """F4(b), F11(a): ({HubSpot field: value}, the fields left out). A field with no value is neither."""
    allowed = ("overture", "option_c_site") if invented else ("overture",)
    out, left = {}, []
    for theirs, ours in SOURCE_FIELDS:
        field = state[ours]
        value = field["value"]
        if not (value or "").strip():
            continue
        if field["source"] not in allowed or not e2e_db.field_evidence_ok(field) or _EMAIL_RE.search(unquote(value)):
            left.append(theirs)
        else:
            out[theirs] = value
    return out, tuple(left)


def _description(state, route, invented, day):
    """F4, or None when the release, a license or its link is not known."""
    release, names = state["overture_release"], json.loads(state["source_license"] or "[]")
    if not release or not names or any(n not in LICENSES for n in names):
        return None
    licenses = ", ".join(f"{n} ({LICENSES[n]})" for n in names)
    text = (f"Unverified, demo, not for outreach. Sync day: {day}. Source: Overture Maps, release {release}. "
            f"License: {licenses}.")
    if route == EMAIL_READY and not invented:                                                  # F11(b)
        text += " Note: address kept in the local database."
    return text


def _tasks(routed, more=()):
    """The E8 task, the checks and the reason codes. more: the checks of the duplicate rule, which come last."""
    return (f"task: {routed.task}; checks: {', '.join((*routed.checks, *more)) or 'none'}; "
            f"reasons: {', '.join(routed.reason_codes) or 'none'}")


def _contact(address, sources, checked_on):
    return {"email": address, "e2e_contact_key": contact_key(address),
            "e2e_address_note": f"address source {', '.join(sources)}; checked {checked_on}; takes mail; not proven to be the shop's"}


def sync_lead(state, sync_day: _dt.date, claimed) -> SyncLead:
    """F2 to F6 for one lead. Duplicates are make_plan's."""
    lead_key, routed, day = state["lead_key"], state["routed"], sync_day.isoformat()
    if not routed:
        raise ValueError("only a lead that has been given a route can be synced (F1)")
    if sync_day < _dt.date.fromisoformat(routed["route_day"]):
        raise ValueError("the sync day is before the route day")
    before = routed["route"]
    if before not in DELIVERABLE:
        return SyncLead(lead_key, NONE, FAILED if state["status"] == "error" else before.upper(), before, day)
    contact = _without_claimed(state["contact"], _normal(claimed))
    recount = route_rules.decide(route_rules.system_facts({**state, "contact": contact}, sync_day))
    route = recount.route
    if route not in DELIVERABLE:                                                               # F6(e)
        return SyncLead(lead_key, NONE, NO_LONGER_READY, route, day)
    if DELIVERABLE.index(route) < DELIVERABLE.index(before):                                   # F6(a)
        raise ValueError("the recount gives a better route than the stored one")
    if state["source"] != "overture":
        return SyncLead(lead_key, NONE, NOT_AN_OVERTURE_LEAD, route, day)
    invented = lead_key in INVENTED_LEADS
    description = _description(state, route, invented, day)
    if description is None:
        return SyncLead(lead_key, NONE, NO_LICENSE, route, day)
    fields, left_out = _source_fields(state, invented)
    ready = route == EMAIL_READY
    company = {**fields, "description": description, "e2e_lead_key": lead_key,
               "e2e_route": f"{route}; sync day {day}" + (f"; address source {recount.email_source}" if ready else ""),
               "e2e_fit": FIT_LABELS[state["qualify"]["decision"]], "e2e_tasks": _tasks(recount)}
    person, checked_on = None, None
    if ready and invented:
        check = next(c["verifier"] for c in contact["candidates"] if c["status"] == "delivered")
        checked_on = min(d for d in (check["checked_on"], check["verified_on"]) if d)          # the day that E5(b) counts from
        person = _contact(contact["delivered"], (recount.email_source,), checked_on)
    return SyncLead(lead_key, SEND, "", route, day, company, person, left_out, recount, checked_on)


# ------------------------------------------------------------------------------------------------------- the run

def _held_back(records, marks, sent_before):
    """F7(a), (b): {lead key: why} for every lead whose route allows it and that is not delivered. With nothing in HubSpot
    the others are exactly the leads that E10 delivers. What is in HubSpot goes first."""
    by_key = {r.lead_key: r for r in records}
    delivered, why = set(), {}
    for r in sorted((r for r in records if r.route in DELIVERABLE),
                    key=lambda r: (r.lead_key not in sent_before, DELIVERABLE.index(r.route), r.lead_key)):
        partners = marks[r.lead_key].confirmed if r.lead_key in marks else ()
        if any(by_key[k].not_qualified for k in partners):                                     # E10(c)
            why[r.lead_key] = PAIR_NOT_QUALIFIED
        elif delivered & set(partners):
            why[r.lead_key] = DUPLICATE
        elif r.lead_key not in sent_before and any(k in sent_before for k in partners):
            why[r.lead_key] = PAIR_ALREADY_SENT
        else:
            delivered.add(r.lead_key)
    return why


def _contacts(leads):
    """F3(b): one contact for each address, with a link to each of its companies."""
    by_address = {}
    for x in leads:
        if x.contact:
            by_address.setdefault(x.contact["email"], []).append(x)
    contacts = {contact_key(a): _contact(a, [s for s in ADDRESS_SOURCES if any(x.routed.email_source == s for x in xs)],
                                         min(x.checked_on for x in xs)) for a, xs in by_address.items()}
    return contacts, tuple(sorted((contact_key(a), x.lead_key) for a, xs in by_address.items() for x in xs))


def make_plan(states, members, sync_day: _dt.date, claimed, already_sent: Sent) -> SyncPlan:
    """What a sync of this run would do today."""
    states = sorted(states, key=lambda s: s["lead_key"])
    if len({s["lead_key"] for s in states}) != len(states):
        raise ValueError("a lead is in the run twice")
    leads = [sync_lead(s, sync_day, claimed) for s in states]
    records = [duplicate_rules.to_record(s, x.route) for s, x in zip(states, leads, strict=True)]
    marks = duplicate_rules.mark_run(records, members)
    sent_before = already_sent.companies
    why = _held_back(records, marks, sent_before)
    final = []
    for x in leads:
        if x.action == SEND and x.lead_key in why:
            x = replace(x, action=NONE, reason=why[x.lead_key], company=None, contact=None, left_out=())
        if x.action == SEND and x.lead_key in marks:                                           # F7(c)
            x = replace(x, company={**x.company, "e2e_tasks": _tasks(x.routed, marks[x.lead_key].checks)})
        if x.action == NONE and x.lead_key in sent_before:                                     # F7(e)
            x = replace(x, action=WITHDRAW)
        final.append(x)
    sending = [x for x in final if x.action == SEND]
    contacts, links = _contacts(sending)
    opted_out = already_sent.contacts & {contact_key(a) for a in claimed}
    return SyncPlan(
        sync_day=sync_day.isoformat(), leads=tuple(final), companies={x.lead_key: x.company for x in sending}, contacts=contacts,
        links=links, withdrawn={x.lead_key: {"e2e_lead_key": x.lead_key, "e2e_route": WITHDRAWN} for x in final
                                if x.action == WITHDRAW},
        delete_contacts=tuple(sorted(opted_out)), not_sent=dict(Counter(x.reason for x in final if x.action != SEND)),
        left_out=dict(Counter(f for x in sending for f in x.left_out)),
        late_pairs=sum(k in sent_before and k < other and other in sent_before for k, m in marks.items() for other in m.confirmed),
        contacts_not_renewed=len(already_sent.contacts - opted_out - set(contacts)))
