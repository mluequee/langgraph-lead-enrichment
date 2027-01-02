"""The duplicate rule (protocol eval/E2E_PROTOCOL.md, Appendix E, E10 (a) to (e)). No model, no request, no clock, no
database. It runs after the route rule and changes no route.

to_record(state, route) -> Record          what E10 may use of one stored lead
compare(records)        -> (Mark, ...)     the records of one B6 group, in the order of their lead keys

Not here: which leads are compared (the caller passes the records of one group that have a route), storage (E11) and the
count of possible duplicates (C11).

Where the facts are stored:
- the B6 group: leads.address_group, which e2e_db.lead_to_state puts in source_attrs. It is the group of the last source or
  option C load, not of the graph run.
- the quotes and the qualify decision: graph_results.qualify_json. Dropped claims are in it too and are never evidence (C21).
The decision is read apart from the route, because a not_qualified lead that failed later is on needs_review.

Settled by Marvin on 2027-01-01, where E10(e) leaves room:
- "Every pair among them" means the records that are compared, not the whole group: two confirmed records of a group of three
  count as one shop also when the third is confirmed with neither.
- A chain (A-B and B-C confirmed, A-C not) is worked down the order of E10(b): a record is held back only by a confirmed
  partner that is itself delivered.

Limit: qualify stores only the quotes that its tests rest on. A lead whose test 2 failed, or stayed undecided, on suite or
home wording has no address quote, so its pair is not confirmed.

No address, name or domain is in a Mark, in the text form of a Record or in an error message.
"""
from dataclasses import dataclass, field
from itertools import combinations

import page_fetch
import qualify_rules
import source_match
from route_rules import EMAIL_READY, PHONE_OR_VISIT, ROUTES

CHECK_DUPLICATE = "CHECK_DUPLICATE"                                                             # E8
DELIVERABLE = (EMAIL_READY, PHONE_OR_VISIT)                                                    # E10(b), in this order


@dataclass(frozen=True)
class Record:
    lead_key: str
    group: str | None                            # the B6 group id
    route: str                                   # one of ROUTES
    not_qualified: bool                          # the qualify decision, not the route
    shown: tuple[tuple[str, qualify_rules.Place], ...] = field(repr=False)     # (own root domain, street address) of each quote


@dataclass(frozen=True)
class Mark:
    lead_key: str
    delivered: bool                              # handed on to the sync and the report as a lead to work on
    duplicate_of: str | None                     # the lead key of the delivered record of the same shop
    confirmed: tuple[str, ...]                   # E10(a): the lead keys it is a confirmed pair with
    possible: tuple[str, ...]                    # E10(d): the lead keys it may be a duplicate of
    checks: tuple[str, ...]                      # CHECK_DUPLICATE or nothing; it goes after the lead's own checks


def to_record(state, route: str) -> Record:
    """A lead as the graph leaves it, or as it is read back from the database, with the route it was given."""
    if route not in ROUTES:
        raise ValueError("a record is compared after it has one of the four routes (E10)")
    qualify = state.get("qualify") or {}
    shown = tuple((source_match.registered_domain(e["url"]), place) for e in qualify.get("evidence") or ()
                  if page_fetch.is_own_site(e["url"]) for place in qualify_rules.extract_places(e["quote"]))
    return Record(state["lead_key"], (state.get("source_attrs") or {}).get("address_group"), route,
                  qualify.get("decision") == "not_qualified", shown)


def _confirmed(a, b):
    """E10(a): one street address (C5), quoted on both from pages of one own root domain."""
    return any(a_domain == b_domain and qualify_rules.same_place(a_place, b_place)
               for a_domain, a_place in a.shown for b_domain, b_place in b.shown)


def compare(records) -> tuple[Mark, ...]:
    """E10 for the records of one B6 group."""
    records = sorted(records, key=lambda r: r.lead_key)
    if len(records) < 2 or len({r.lead_key for r in records}) != len(records):
        raise ValueError("two or more different records are compared (E10)")
    if not records[0].group or len({r.group for r in records}) != 1:
        raise ValueError("only records of one B6 group are compared (E10)")
    sure, maybe = ({r.lead_key: [] for r in records} for _ in range(2))
    stopped, to_check = set(), set()
    for a, b in combinations(records, 2):
        pair = {a.lead_key, b.lead_key}
        if not _confirmed(a, b):                                                               # (d)
            maybe[a.lead_key].append(b.lead_key)
            maybe[b.lead_key].append(a.lead_key)
            to_check |= pair
            continue
        sure[a.lead_key].append(b.lead_key)
        sure[b.lead_key].append(a.lead_key)
        if a.not_qualified != b.not_qualified and (b if a.not_qualified else a).route in DELIVERABLE:     # (c)
            stopped |= pair
            to_check |= pair
    delivered = []                                                                             # (b), (e)
    for r in sorted((r for r in records if r.route in DELIVERABLE and r.lead_key not in stopped),
                    key=lambda r: (DELIVERABLE.index(r.route), r.lead_key)):
        if not any(k in delivered for k in sure[r.lead_key]):
            delivered.append(r.lead_key)
    return tuple(Mark(k, k in delivered, next((d for d in delivered if d in sure[k]), None), tuple(sure[k]), tuple(maybe[k]),
                      (CHECK_DUPLICATE,) if k in to_check else ()) for k in sure)
