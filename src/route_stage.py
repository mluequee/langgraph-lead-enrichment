"""Phase 5 route stage (protocol eval/E2E_PROTOCOL.md, Appendix E, E3, E11 and E16): what the graph and the run do with the
route rule and the duplicate rule. This module holds no rule of its own (src/route_rules.py, src/duplicate_rules.py).

update(state, route_day)          -> what score_route writes: route, status, the rule's own reason codes, routed
after_failure(state, route_day)   -> the same `routed` for a lead that failed in or after score_route
mark_duplicates(states, members)  -> the final states of a run with the duplicate marks, once every lead has its route

Stored, in graph_results.route_json and the run's checkpoint only (git-ignored files), as decided and never worked out again:
  route, route_day       E2, E5(b): the local date on which the rule was applied to this lead
  reason_codes           every code on the lead, each once
  task, checks           E8; CHECK_DUPLICATE comes last
  email_source           E5(c): own_site, both, overture_only, or None when no address is delivered
  not_for_email          E6(a): an address is delivered and must not be mailed
  duplicate              None for a lead of no B6 group, else E10 and E16:
      delivered            handed on to the sync and the report as a lead to work on
      duplicate_of         the lead key of the delivered record of the same shop
      possible_duplicate   it may be the same shop as another record that stays a lead
      possible             those records, partners outside the run included
      confirmed            E10(a): the records it is a confirmed pair with
The duplicate marks are not in the checkpoint: they are made after the last lead. No address, name or phone is in any of it.
"""
import dataclasses
import datetime as _dt

import duplicate_rules
import route_rules
from route_rules import NEEDS_REVIEW, NO_RESULT


def _routed(r, route_day):
    return {"route": r.route, "route_day": route_day.isoformat(), "reason_codes": list(r.reason_codes), "task": r.task,
            "checks": list(r.checks), "email_source": r.email_source, "not_for_email": r.not_for_email, "duplicate": None}


def update(state, route_day: _dt.date) -> dict:
    facts = route_rules.system_facts(state, route_day)
    r = route_rules.decide(facts)
    return {"route": r.route, "status": "ok" if r.route != NEEDS_REVIEW else "error" if facts.failed else "needs_review",     # E3
            "reason_codes": [c for c in r.reason_codes if c not in state["reason_codes"]], "routed": _routed(r, route_day)}


def after_failure(state, route_day: _dt.date) -> dict:
    """state: the lead with its error on it. Its facts may be what the rule failed on, so a lead whose facts cannot be read
    is routed on the failure alone (E3, line 1)."""
    try:
        facts = route_rules.system_facts(state, route_day)
    except Exception:
        facts = route_rules.Facts(failed=True, fit=NO_RESULT, email=NO_RESULT, phone=False, address=False,
                                  codes=tuple(state["reason_codes"]))
    return _routed(route_rules.decide(facts), route_day)


def mark_duplicates(states, members) -> list[dict]:
    """members: {B6 group: the lead keys the leads table has in it} (e2e_db.group_members)."""
    marks = duplicate_rules.mark_run([duplicate_rules.to_record(s, s["route"]) for s in states], members)
    out = []
    for s in states:
        if m := marks.get(s["lead_key"]):
            mark = dataclasses.asdict(m)
            checks = [*s["routed"]["checks"], *mark.pop("checks")]
            del mark["lead_key"]
            s = {**s, "routed": {**s["routed"], "checks": checks, "duplicate": {
                k: list(v) if isinstance(v, tuple) else v for k, v in mark.items()}}}
        out.append(s)
    return out
