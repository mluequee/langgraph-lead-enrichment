"""Score the route stage (protocol eval/E2E_PROTOCOL.md, Appendix E: E9 and E12; sections 6, 7, 8 and 11). Offline and read-only:
no request, no model call, and no database is changed or migrated.

Two parts.

1. System route against expected route (section 6, E9). Functions only, no command:
     expected_route(truth, state)                  the truth adapter: the rule of E1 applied to L2, L4 and the stored phone and address
     score_agreement(keys, truth, states, routes)  agreement, the 4x4 table and the lines of their own
     second_denominator(keys, truth, states)       section 7's second denominator, for the compound scorer
     print_agreement(s)
   routes holds the stored route of each lead (E11: it is not worked out again). No Charlotte lead set can show this figure
   (E12), and no sheet with an L4 label next to L1 and L2 exists yet, so there is no file reader and no command for it.

2. The dev gate (E12) on the two stored Charlotte runs, replayed from copies:
     python eval/score_e2e_route.py --area charlotte_dev --replay <new id> --qualify-copy <copy of e2e.db>
         --contact-copy <copy of contact55.db> --ledger-copy <copy of hunter_checks.jsonl>
   E-G3  0 violations over both runs. VIOLATIONS has one code for each kind E12 names. They are found from the stored fields, not
         with the rule's own code: D8 is score_e2e_contact.d8_ready, as of the route day. An output is the route record or the
         review queue row. The queue row is built by src/review_queue.py and holds quotes from the shop's pages.
   E-G5  0 failures of the section 6 evidence check on the phone, address and delivered email that the rule reads, for every
         lead, whatever its route. This is a reading of "that a route rests on", settled by Marvin on 2027-01-02, and it needs a
         dated amendment before the replay is run. The narrow reading, only the field that decides the route, is printed beside
         it and not gated.
   The route counts that E12 writes down before the replay have their own line. Other counts fail the result, not E-G3.
   E-G1, E-G2 and E-G4 are by test.
   Claimed addresses (HTTP 451, D13) are taken from the ledger, because a contact result does not hold them. Their number is
   printed, never an address.

Exit codes: 0 the replay passes, 1 it does not, 2 stop. The area's own files are refused, only copies are opened. The route day
is the day of the replay (E5(b), E17).

Row-level output (git-ignored): <area folder>/score_route/<replay id>/ rows.csv and summary.json: lead keys, fixed codes and
counts. The console has counts, codes and hashes only. No address, name or quote is in either.
"""
import argparse
import csv
import datetime as _dt
import json
import os
import re
import sys
import urllib.parse
from collections import Counter
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402  (puts src/ on the path)
from e2e_common import e2e_db                     # noqa: E402
import hunter_verify                              # noqa: E402
import make_contact_sheets as mc                  # noqa: E402
import review_queue                               # noqa: E402
import route_rules                                # noqa: E402
import route_stage                                # noqa: E402
import score_e2e_contact as sc                    # noqa: E402
from route_rules import EMAIL_READY, NEEDS_REVIEW, NOT_A_FIT, PHONE_OR_VISIT, ROUTES             # noqa: E402
from score_e2e_qualify import counted, open_ro                    # noqa: E402
from score_e2e_source_intake import EXIT_FAIL, EXIT_PASS, EXIT_STOP, RUN_ID_RE, Stop, rate        # noqa: E402

SCORE_DIR = "score_route"
DUPLICATE = "DUPLICATE_ADDRESS"
# E12: (the file the run is in, its graph run id, the counts written down before the replay)
REPLAY = (("e2e.db", "c-charlotte-2-info", {NOT_A_FIT: 1, NEEDS_REVIEW: 44}),
          ("contact55.db", "d-charlotte-1", {NOT_A_FIT: 4, NEEDS_REVIEW: 51}))
LEDGER = "hunter_checks.jsonl"
SCHEMAS = range(4, e2e_db.SCHEMA_VERSION + 1)     # schema 5 only adds route_json, which the replay does not read
DEPENDS_ON = (sc.QUALIFY, "any result that depends on contact: D-G1 FAIL 17 of 21, D-G2 FAIL 3 of 13 (D15)",
              "any result that depends on the source: source precision 25/40 = 62.5% (B12(e))")


# ================================================================================================= 1. the expected route

@dataclass(frozen=True)
class Truth:
    """The labels of one lead that E9 names. Stops on a value that is not on the sheet's lists."""
    l1: str                                       # ec.L1_VALUES
    l2: str                                       # ec.L2_VALUES
    reason: str                                   # the L2 reason code
    l4: str                                       # mc.OUTCOMES; "" on a lead that gets no L4 label (section 5)

    def __post_init__(self):
        needs_l4 = self.l2 == ec.L2_QUALIFIED
        if (self.l1 not in ec.L1_VALUES or self.l2 not in ec.L2_VALUES or self.l4 not in (*mc.OUTCOMES, *([] if needs_l4 else [""]))
                or (self.l2 == ec.L2_NOT_QUALIFIED and self.reason not in ec.FAIL_CODES)):
            raise Stop("a truth label is missing or is not on its list.")


def expected_facts(truth, state) -> route_rules.Facts | None:
    """E9: the truth adapter. state: the lead with its source fields; no stage result of it is read. None: no expected route."""
    if truth.l2 == ec.L2_UNSURE or (truth.l2 == ec.L2_QUALIFIED and truth.l4 == mc.NOT_DETERMINED):
        return None
    fit, email = (route_rules.QUALIFIED, {mc.FOUND: route_rules.READY, mc.NONE_PUBLIC: route_rules.NONE}[truth.l4]) \
        if truth.l2 == ec.L2_QUALIFIED else (NOT_A_FIT, route_rules.NO_RESULT)
    return route_rules.Facts(failed=False, fit=fit, email=email, phone=_held(state, "phone"), address=_held(state, "address"))


def _held(state, name):
    """The same stored field as on the system's side (E9); a Google value counts as none (E1)."""
    return route_rules._stored(state, name)


def expected_route(truth, state) -> str | None:
    facts = expected_facts(truth, state)
    return None if facts is None else route_rules.decide(facts).route


def second_denominator(keys, truth, states) -> list[str]:
    """Section 7, "leads whose expected route is email_ready or phone_or_visit", with E9(c): a qualified lead whose L4 is not
    determined is in it when a phone or an address is stored."""
    def counts(k):
        route = expected_route(truth[k], states[k])
        if route is None:
            return truth[k].l2 == ec.L2_QUALIFIED and (_held(states[k], "phone") or _held(states[k], "address"))
        return route in (EMAIL_READY, PHONE_OR_VISIT)
    return [k for k in keys if counts(k)]


def score_agreement(keys, truth, states, routes) -> dict:
    """keys: the leads drawn. truth: {key: Truth}; states: {key: lead}; routes: {key: the stored system route}. Every lead needs
    all three: none is left out in silence."""
    if len(set(keys)) != len(keys):
        raise Stop("a lead is in the sample twice.")
    if any(k not in truth for k in keys):
        raise Stop("a lead has no label.")
    if any(routes.get(k) not in ROUTES for k in keys):
        raise Stop("a lead has no route, or one that is none of the four.")
    expected = {k: expected_route(truth[k], states[k]) for k in keys}

    def sent(members):
        n = Counter(routes[k] for k in members)
        return {r: n[r] for r in ROUTES}
    shown = [k for k in keys if expected[k] is not None]
    qualified = [k for k in keys if truth[k].l2 == ec.L2_QUALIFIED]
    unsure = [k for k in keys if truth[k].l2 == ec.L2_UNSURE]
    second = second_denominator(keys, truth, states)
    return {"n": len(keys), "table": {r: sent(k for k in shown if expected[k] == r) for r in ROUTES},
            "agreement": [sum(routes[k] == expected[k] for k in shown), len(shown)],
            "l4_not_determined": sum(expected[k] is None for k in qualified), "l2_unsure": sent(unsure),
            "duplicate_address": sent(k for k in keys if truth[k].l2 == ec.L2_NOT_QUALIFIED and truth[k].reason == DUPLICATE),
            "l1_cross": {v: sum(truth[k].l1 == v for k in qualified) for v in ("no", "unsure")},
            "second_denominator": {"n": len(second), "l4_not_determined": sum(expected[k] is None for k in second),
                                   "l2_unsure_outside": len(unsure)}}


def _by_route(counts):
    return "   ".join(f"{r} {counts.get(r, 0)}" for r in ROUTES)


def print_agreement(s):
    second = s["second_denominator"]
    print(f"leads, N {s['n']}")
    print("expected route (down) by system route" + "".join(f"{r:>16}" for r in ROUTES))
    for r in ROUTES:
        print(f"  {r:<35}" + "".join(f"{s['table'][r][c]:>16}" for c in ROUTES))
    print(f"agreement, system route = expected route: {rate(*s['agreement'])}")
    print("  limits (E9): a right address that Hunter answers with accept_all counts as a disagreement")
    print("               the phone and the address are the same stored fields on both sides, so a wrong one is not caught")
    print("               a wrong address on email_ready agrees here; section 7, condition 4, catches it")
    print(f"left out, L2 qualified with L4 not determined: {s['l4_not_determined']}")
    print(f"left out, L2 unsure: {sum(s['l2_unsure'].values())}   system: {_by_route(s['l2_unsure'])}")
    print(f"labeled {DUPLICATE}, also in the table: {sum(s['duplicate_address'].values())}   system: {_by_route(s['duplicate_address'])}")
    print(f"L2 qualified and L1 no {s['l1_cross']['no']}   unsure {s['l1_cross']['unsure']}")
    print(f"section 7, second denominator: {second['n']}   of them L4 not determined {second['l4_not_determined']}   "
          f"L2 unsure, no expected route: {second['l2_unsure_outside']}   the headline keeps N {s['n']}")
    print("\n".join(DEPENDS_ON))


# ============================================================================================================ 2. the replay

VIOLATIONS = (READY_WITHOUT_D8, FAILED_OR_UNSURE, NOT_A_FIT_OUTSIDE, CLAIMED, CALLED_OPEN) = (
    "READY_WITHOUT_D8", "FAILED_OR_UNSURE_OUTSIDE", "NOT_A_FIT_OUTSIDE", "CLAIMED_ADDRESS", "CALLED_QUALIFIED_OR_OPEN")
_DELIVERED_TASKS = {"EMAIL", "CONFIRM_EMAIL_OWNER", "RESOLVE_EMAIL_CONFLICT", "RECHECK_EMAIL"}    # E8: about the delivered address
_NOT_ALLOWED = {"qualified", "open", "confirmed_open"}                                          # C19(c)


def replay(states, members, route_day) -> list[dict]:
    """The leads of one run as a run with the route rule would store them: the route stage, then the duplicate pass."""
    out = []
    for s in states:
        u = route_stage.update(s, route_day)
        out.append({**s, **u, "reason_codes": [*s["reason_codes"], *u["reason_codes"]]})
    return route_stage.mark_duplicates(out, members)


def outputs(state) -> dict:
    """What a run puts out about a routed lead: the route record and, on needs_review, its review queue row (C22)."""
    return {"record": state["routed"], **({"queue": review_queue.build_row(state)} if state["route"] == NEEDS_REVIEW else {})}


def _failed(state):
    """E1(a), from what graph_results stores."""
    return (state["status"] == "error" or any(v in ("error", "timeout") for v in state["stage_status"].values())
            or any(c.startswith(("NODE_ERROR", "NODE_TIMEOUT", "OWNER_GP_ERROR")) for c in state["reason_codes"]))


def _names(text, address):
    """The address stands in the text as a whole address."""
    return re.search(rf"(?<![\w.+%-]){re.escape(address)}(?![\w-]|\.\w)", text) is not None


def _points_to_claimed(state, out, claimed):
    texts = [urllib.parse.unquote(x).lower() for x in e2e_db._json_leaves(out) if isinstance(x, str)]
    if any(_names(t, a) for t in texts for a in claimed):
        return True
    contact, record = state["contact"] or {"candidates": [], "delivered": None}, out["record"]
    if contact["delivered"] in claimed:
        return True
    asked = {record["task"], *record["checks"]}
    held = [c["address"] for c in contact["candidates"] if c["status"] == "held"]
    opted_out = any(c["reason"] == "claimed" for c in contact["candidates"])
    return bool((opted_out and contact["delivered"] is None and asked & _DELIVERED_TASKS)
                or ("CHECK_HELD_EMAIL" in asked and ((opted_out and not held) or any(a in claimed for a in held))))


def _called_open(out):
    record, queue = out["record"], out.get("queue") or {"reason_codes": [], "proven": []}
    said = {str(x).lower() for x in (*record["reason_codes"], record["task"], *record["checks"], *queue["reason_codes"])}
    return ("OPEN_NOT_PROVEN" not in record["reason_codes"] or bool(said & _NOT_ALLOWED)
            or any(p["test"] == "operating" for p in queue["proven"]))


def violations(state, route_day, claimed) -> list[str]:
    """E-G3 for one routed lead: the codes of VIOLATIONS that it breaks. claimed: the opted-out addresses, in lower case."""
    route, failed, out = state["route"], _failed(state), outputs(state)
    decision, contact = (state["qualify"] or {}).get("decision"), state["contact"]
    stopped = (state["intake"] or {}).get("decision") == "skip" or decision == "not_qualified"
    found = {
        READY_WITHOUT_D8: route == EMAIL_READY and not (contact and sc.d8_ready({**contact, "run_day": route_day.isoformat()})),
        FAILED_OR_UNSURE: (failed or decision == "unsure") and route != NEEDS_REVIEW,
        NOT_A_FIT_OUTSIDE: stopped and not failed and route != NOT_A_FIT,
        CLAIMED: _points_to_claimed(state, out, claimed),
        CALLED_OPEN: decision == "open_not_proven" and _called_open(out)}
    return [v for v in VIOLATIONS if found[v]]


def evidence(state, wide) -> list[int]:
    """E-G5 for one routed lead: [failures, fields checked]. wide: every phone, address and delivered email the rule reads; else
    the one field that decides the route."""
    fields = {n: e2e_db.field_evidence_ok(state[n]) for n in ("phone", "address") if _held(state, n)}
    if state["contact"] and (c := sc.delivered_candidate(state["contact"])):
        fields["email"] = bool(c["finds"]) and all(sc._shown(f, c["address"]) for f in c["finds"])
    if not wide:
        decides = {EMAIL_READY: "email", PHONE_OR_VISIT: "phone" if "phone" in fields else "address"}.get(state["route"])
        fields = {n: ok for n, ok in fields.items() if n == decides}
    return [sum(not ok for ok in fields.values()), len(fields)]


# ------------------------------------------------------------------------------------------------------- the copies

def copies(a, folder, runs):
    """[path] of the two databases and the ledger, each a file that is not the area's own."""
    own = [os.path.join(folder, name) for name in (*(name for name, _, _ in runs), LEDGER)]
    given = [a.qualify_copy, a.contact_copy, a.ledger_copy]
    for path, name in zip(given, ("--qualify-copy", "--contact-copy", "--ledger-copy")):
        if not path or not os.path.isfile(path):
            raise Stop(f"{name} was not found.")
        if any(os.path.exists(o) and os.path.samefile(path, o) for o in own):
            raise Stop(f"{name} is the area's own file. Give a copy; nothing was opened.")
    return given


def read_run(path, graph_run_id):
    """(the leads of a stored run as the graph left them, the B6 groups of the leads table)."""
    conn = open_ro(path, SCHEMAS)
    try:
        states = []
        for r in conn.execute("SELECT lead_key, status, intake_json, reason_codes_json, stage_status_json, qualify_json, contact_json, "
                              "code_commit FROM graph_results WHERE graph_run_id = ? ORDER BY lead_key", (graph_run_id,)).fetchall():
            stored = {k: json.loads(r[k + "_json"] or "null") for k in ("intake", "qualify", "contact", "reason_codes", "stage_status")}
            states.append({**e2e_db.lead_to_state(conn, r["lead_key"], graph_run_id, r["code_commit"]), **stored, "status": r["status"],
                           "reason_codes": stored["reason_codes"] or [], "stage_status": stored["stage_status"] or {}})
        if not states:
            raise Stop("a copy holds no row of its graph run.")
        return states, e2e_db.group_members(conn)
    finally:
        conn.close()


def claimed_addresses(path, states) -> set[str]:
    """The opted-out addresses of the ledger (read only: CheckLog writes on a call, and none is made)."""
    claimed = {a for a, answer in hunter_verify.CheckLog(path)._answers.items() if answer.get("outcome") == "claimed"}
    if not claimed and any(c["reason"] == "claimed" for s in states if s["contact"] for c in s["contact"]["candidates"]):
        raise Stop("a contact result has a claimed address and the ledger copy has none: it is not the ledger of this run.")
    return claimed


# ------------------------------------------------------------------------------------------------------- the report

def summarize(finals, runs, route_day, claimed) -> tuple[dict, list[dict]]:
    """(summary, the lines of rows.csv). finals: {graph run id: routed leads}."""
    rows, per_run = [], {}
    wide, narrow = [0, 0], [0, 0]
    for _, run, written in runs:
        for s in finals[run]:
            codes, checked = violations(s, route_day, claimed), evidence(s, True)
            wide = [x + y for x, y in zip(wide, checked)]
            narrow = [x + y for x, y in zip(narrow, evidence(s, False))]
            r = s["routed"]
            rows.append({"run": run, "lead_key": s["lead_key"], "route": s["route"], "route_day": r["route_day"], "status": s["status"],
                         "task": r["task"], "reason_codes": "|".join(r["reason_codes"]), "checks": "|".join(r["checks"]),
                         "violations": "|".join(codes), "evidence_checked": checked[1], "evidence_failures": checked[0]})
        routes = Counter(s["route"] for s in finals[run])
        per_run[run] = {"leads": len(finals[run]), "routes": dict(routes), "written_down": written, "as_written_down": dict(routes) == written}
    broken = Counter(v for row in rows for v in row["violations"].split("|") if v)
    return {"route_day": route_day.isoformat(), "runs": per_run, "as_written_down": all(r["as_written_down"] for r in per_run.values()),
            "claimed_addresses": len(claimed),
            "gates": {"E-G3": {"pass": not broken, "violations": {v: broken[v] for v in VIOLATIONS}},
                      "E-G5": {"pass": wide[0] == 0 if wide[1] else None, "failures": wide[0], "fields": wide[1], "narrow": narrow},
                      "E-G1": "by test", "E-G2": "by test", "E-G4": "by test"}}, rows


def print_replay(replay_id, s):
    g3, g5 = s["gates"]["E-G3"], s["gates"]["E-G5"]

    def verdict(g):
        return {True: "PASS", False: "FAIL", None: "not computed"}[g["pass"]]
    print(f"replay {replay_id}   route day {s['route_day']}   a test of safety: no accuracy figure comes from it (E12)")
    for name, digest in s["copies"].items():
        print(f"copy of {name}: sha256 {digest}")
    for run, r in s["runs"].items():
        print(f"graph run {run}: leads {r['leads']}   {_by_route(r['routes'])}")
        print(f"  as written down in E12: {'yes' if r['as_written_down'] else 'no'}   ({counted(r['written_down'], ROUTES)})")
    print(f"claimed addresses searched for: {s['claimed_addresses']}"
          + ("" if s["claimed_addresses"] else "   the claimed check had nothing to test"))
    print("gates:")
    print("  E-G1 by test: eval/test_route_rules.py, eval/test_duplicate_rules.py, eval/test_route_stage.py")
    print("  E-G2 by test: eval/test_route_rules.py")
    print(f"  E-G3 {verdict(g3)}   violations {sum(g3['violations'].values())}   " + "   ".join(f"{v} {n}" for v, n in g3["violations"].items()))
    print("  E-G4 by test: eval/test_score_e2e_route.py")
    print(f"  E-G5 {verdict(g5)}   evidence failures {g5['failures']} of {g5['fields']} fields: the phone, address and delivered email of "
          "every lead")
    print("       this reading needs a dated amendment before the replay")
    print(f"       narrow reading, the deciding field only: failures {g5['narrow'][0]} of {g5['narrow'][1]} fields   not gated")
    print("\n".join(DEPENDS_ON))


def write_output(out_dir, rows, summary):
    os.makedirs(out_dir)                          # refuses an existing folder
    with open(os.path.join(out_dir, "rows.csv"), "x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    ec.write_new_text(os.path.join(out_dir, "summary.json"), json.dumps(summary, indent=1, sort_keys=True) + "\n")


def run_replay(a, folder, today, runs):
    if not RUN_ID_RE.fullmatch(a.replay):
        raise Stop("--replay may hold letters, digits, '.', '_' and '-' only.")
    out_dir = ec.require_ignored(os.path.join(folder, SCORE_DIR, a.replay))
    if os.path.exists(out_dir):
        raise Stop("the output folder already exists; it is never overwritten. Nothing was replayed.")
    *databases, ledger = copies(a, folder, runs)
    stored = {run: read_run(path, run) for path, (_, run, _) in zip(databases, runs)}
    claimed = claimed_addresses(ledger, [s for states, _ in stored.values() for s in states])
    finals = {run: replay(states, members, today) for run, (states, members) in stored.items()}
    summary, rows = summarize(finals, runs, today, claimed)
    summary["copies"] = {name: ec.file_sha256(path) for name, path in zip([*(name for name, _, _ in runs), LEDGER], [*databases, ledger])}
    write_output(out_dir, rows, summary)
    print_replay(a.replay, summary)
    print(f"row-level output written: {len(rows)} rows, summary.json")
    passed = summary["as_written_down"] and all(summary["gates"][g]["pass"] for g in ("E-G3", "E-G5"))
    print("RESULT " + ("PASS" if passed else "FAIL"))
    return EXIT_PASS if passed else EXIT_FAIL


def main(argv=None, folder=None, today=None, runs=REPLAY) -> int:
    """CLI entry. The other arguments are test hooks: another area folder, a fixed route day, other runs."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    ap.add_argument("--replay", required=True, metavar="ID", help="a new id for this replay")
    ap.add_argument("--qualify-copy", dest="qualify_copy", required=True, help="a copy of the area's e2e.db")
    ap.add_argument("--contact-copy", dest="contact_copy", required=True, help="a copy of the area's contact55.db")
    ap.add_argument("--ledger-copy", dest="ledger_copy", required=True, help="a copy of the area's hunter_checks.jsonl")
    a = ap.parse_args(argv)
    try:
        if a.area != ec.CHARLOTTE_AREA:
            raise Stop(f"Charlotte dev only (--area {ec.CHARLOTTE_AREA}); E12 is never applied to another area.")
        return run_replay(a, folder or ec.area_folder(a.area), today or _dt.date.today(), runs)
    except Stop as e:
        print(f"STOP: {e}")
    except Exception as e:                        # its text may hold a stored value
        print(f"STOP: {type(e).__name__}")
    return EXIT_STOP


if __name__ == "__main__":
    sys.exit(main())
