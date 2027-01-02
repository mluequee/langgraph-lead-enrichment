"""Free checks for phase 5 parts 3 and 4: src/duplicate_rules.py (protocol eval/E2E_PROTOCOL.md, Appendix E, E10 (a) to (e), and
E16, point 6).

    python eval/test_duplicate_rules.py

Offline. e2e_offline is imported first (dummy keys, network guard). Fixtures are invented: coined words, coined domains,
555 numbers. Output is check names and counts only.

Most cases are records with evidence entries typed in the stored shape. "stored leads" proves that shape: the group comes from
the real B6 code over a new database file, the quotes and the decision from the real qualify stage on invented pages, and the
route from the real route rule, all read back from the database before they are compared.

Every expected answer is typed by hand. A record's answer is written (delivered, duplicate of, confirmed with, possible
duplicate of, CHECK_DUPLICATE), with one letter for each record.
"""
import ast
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
import duplicate_rules                            # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import page_fetch                                 # noqa: E402
import qualify_rules                              # noqa: E402
import qualify_stage                              # noqa: E402
import route_rules                                # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

DAY = datetime.date(2026, 12, 30)
SITE, OTHER_SITE = "https://zorbekin.com/", "https://trasmolle.com/"
HERE_ST, THERE_ST, THIRD_ST = "12 Vunderqua St", "48 Felspramont Ave", "977 Trasmolle Rd"
COINED = ("zorbekin", "trasmolle", "vunderqua", "felspramont")
EMAIL, PHONE, REVIEW, NO_FIT = "email_ready", "phone_or_visit", "needs_review", "not_a_fit"


def entry(quote, url=SITE, claim="OWN_SPACE", test="storefront"):
    """One evidence entry as qualify_rules stores it."""
    return {"url": url, "retrieved_at": "2026-12-30", "source_text": f"Hello. {quote} Bye.", "test": test, "claim": claim,
            "quote": quote}


def shows(*places, url=SITE):
    return [entry(f"Visit us at {p}", url) for p in places]


def lead(letter, evidence=(), decision="qualified", group="addr:g1", **more):
    """The parts of a stored lead that E10 may use, and some that it must not."""
    return {"lead_key": f"ovt:{letter}", "source_attrs": {"address_group": group}, "qualify": {
        "decision": decision, "evidence": list(evidence), "dropped_claims": []}, **more}


def scenarios(dr):
    """[(label, ok)] for one copy of duplicate_rules."""
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    def compare(rows):
        """rows: (route, lead). {letter: answer}"""
        def letters(keys):
            return "".join(k.removeprefix("ovt:") for k in keys)
        return {letters([m.lead_key]): (m.delivered, m.duplicate_of and letters([m.duplicate_of]), letters(m.confirmed),
                                        letters(m.possible), m.checks == ("CHECK_DUPLICATE",))
                for m in dr.compare([dr.to_record(s, route) for route, s in rows])}

    def case(label, rows, want):
        """Every order of the same records has to give the same answer."""
        ck(label, all(compare(p) == want for p in itertools.permutations(rows)))

    def refused(fn):
        try:
            fn()
        except ValueError as e:
            return not any(w in str(e).lower() for w in (*COINED, "ovt:"))
        return False

    twins = {"a": (True, None, "b", "", False), "b": (False, "a", "a", "", False)}         # confirmed, a is delivered
    apart = {"a": (True, None, "", "b", True), "b": (True, None, "", "a", True)}           # unconfirmed, both delivered

    def pair(a, b, routes=(EMAIL, EMAIL)):
        return [(routes[0], lead("a", a)), (routes[1], lead("b", b))]

    # ---- (a) what confirms a pair
    case("(a) confirmed: the same address, quoted from pages of the same own domain", pair(shows(HERE_ST), shows(HERE_ST)), twins)
    case("(a) another page and another subdomain of the same root domain",
         pair(shows(HERE_ST), shows(HERE_ST, url="http://www.zorbekin.com/contact?x=1")), twins)
    case("(a) the same address as C5 compares it: suffix and unit", pair(
        shows("12 Vunderqua Street, Suite 4"), shows("12 vunderqua st")), twins)
    case("(a) a ZIP on one side only still is the same address (C5)", pair(
        shows(HERE_ST + ", Dravanko, NC 28202"), shows(HERE_ST)), twins)
    case("(a) two different ZIPs are two addresses (C5)", pair(
        shows(HERE_ST + ", Dravanko, NC 28202"), shows(HERE_ST + ", Dravanko, NC 28205")), apart)
    case("(a) one of several quoted addresses is enough", pair(shows(THERE_ST, HERE_ST), shows(THIRD_ST, HERE_ST)), twins)
    case("(a) two addresses in one quote", pair([entry(f"Visit {THERE_ST}, or {HERE_ST}")], shows(HERE_ST)), twins)
    case("(a) a quote for any test counts when it holds the address", pair(
        [entry(f"We closed our doors at {HERE_ST}", claim="CLOSED", test="operating")], shows(HERE_ST)), twins)
    phone = "Call (704) 555-0163. "
    case("(a) the same address but only a shared phone", pair(
        [entry(phone + "Visit us at " + HERE_ST)], [entry(phone + "Visit us at " + HERE_ST, OTHER_SITE)]), apart)
    case("(a) a phone is never a quote: shared on one domain, with no address", pair([entry(phone)], [entry(phone)]), apart)
    case("(a) different addresses on one domain", pair(shows(HERE_ST), shows(THERE_ST)), apart)
    case("(a) another house number on the same street", pair(shows(HERE_ST), shows("14 Vunderqua St")), apart)
    case("(a) a street with no house number is no location (C20(a))", pair(
        shows("Vunderqua St at Trasmolle Ave"), shows("Vunderqua St at Trasmolle Ave")), apart)
    case("(a) quotes missing on one side: none stored", pair(shows(HERE_ST), ()), apart)
    case("(a) quotes missing on one side: none with an address", pair(shows(HERE_ST), [entry("a neighborhood barbershop")]), apart)
    case("(a) a listed platform is not an own domain", pair(
        shows(HERE_ST, url="https://booksy.com/zorbekin"), shows(HERE_ST, url="https://booksy.com/zorbekin")), apart)
    case("(a) the address quote itself has to come from the shared domain", pair(
        shows(HERE_ST), [*shows(HERE_ST, url=OTHER_SITE), entry("a neighborhood barbershop")]), apart)
    case("(a) the address and the domain have to match in the same quotes", pair(
        [*shows(HERE_ST), *shows(THERE_ST, url=OTHER_SITE)], [*shows(THERE_ST), *shows(HERE_ST, url=OTHER_SITE)]), apart)
    case("(a) a quote with no URL confirms nothing", pair(shows(HERE_ST), shows(HERE_ST, url=None)), apart)
    dropped = lead("b")
    dropped["qualify"]["dropped_claims"] = [{"type": "OWN_SPACE", "status": "current", "person": None, "page_id": "p1",
                                             "quote": f"Visit us at {HERE_ST}", "reason": "status"}]
    case("(a) a dropped claim is never evidence (C21)", [(EMAIL, lead("a", shows(HERE_ST))), (EMAIL, dropped)], apart)
    fields = {"address": {"value": HERE_ST}, "website": {"value": SITE}, "phone": {"value": "+17045550163"}}
    case("(a) the stored address, website and phone are no quote", [(EMAIL, lead("a", **fields)), (EMAIL, lead("b", **fields))],
         apart)
    case("(a) a lead with no qualify result has no quote", [
        (EMAIL, lead("a", shows(HERE_ST))), (REVIEW, {**lead("b"), "qualify": None})],
        {"a": (True, None, "", "b", True), "b": (False, None, "", "a", True)})

    # ---- (b) which one is delivered
    def same(*routes, decisions=("qualified",) * 4):
        """Records a, b, c... of one fully confirmed group."""
        return [(r, lead(x, shows(HERE_ST), decision=d)) for x, r, d in zip("abcd", routes, decisions)]
    first = {"a": (False, "b", "b", "", False), "b": (True, None, "a", "", False)}
    nobody = {"a": (False, None, "b", "", False), "b": (False, None, "a", "", False)}
    case("(b) both email_ready: the lower lead_key", same(EMAIL, EMAIL), twins)
    case("(b) both phone_or_visit: the lower lead_key", same(PHONE, PHONE), twins)
    case("(b) email_ready before phone_or_visit, with the lower key", same(EMAIL, PHONE), twins)
    case("(b) email_ready before phone_or_visit, against the lower key", same(PHONE, EMAIL), first)
    case("(b) needs_review is never the one delivered, against the lower key", same(REVIEW, PHONE), first)
    case("(b) one needs_review, one email_ready", same(EMAIL, REVIEW), twins)
    case("(b) neither deliverable: neither is delivered, and there is no first to be a duplicate of", same(REVIEW, REVIEW), nobody)
    keys = [dr.to_record({**lead("x", shows(HERE_ST)), "lead_key": k}, EMAIL) for k in ("ovt:a", "ovt:B", "gpl:z")]
    ck("(b) lower lead_key is plain string order, as in section 4.2",
       [m.lead_key for m in dr.compare(keys) if m.delivered] == ["gpl:z"]
       and [m.lead_key for m in dr.compare(keys[:2]) if m.delivered] == ["ovt:B"])

    # ---- (c) one record is not_qualified
    stopped = {"a": (False, None, "b", "", True), "b": (False, None, "a", "", True)}
    no = ("not_qualified", "qualified")
    case("(c) not_qualified and email_ready: neither, and both are checked", same(NO_FIT, EMAIL, decisions=no), stopped)
    case("(c) not_qualified and phone_or_visit: the same", same(NO_FIT, PHONE, decisions=no), stopped)
    case("(c) the other one is open_not_proven: the same", same(NO_FIT, PHONE, decisions=("not_qualified", "open_not_proven")),
         stopped)
    case("(c) not_qualified that failed later and went to needs_review: the same", same(REVIEW, EMAIL, decisions=no), stopped)
    case("(c) not_qualified and needs_review: neither, and (c) asks for no check", same(NO_FIT, REVIEW, decisions=(
        "not_qualified", "unsure")), nobody)
    case("(c) both not_qualified: neither, no check", same(NO_FIT, NO_FIT, decisions=("not_qualified",) * 2), nobody)
    case("(c) only for a confirmed pair: not_qualified elsewhere does not stop a lead", [
        (NO_FIT, lead("a", shows(THERE_ST), "not_qualified")), (EMAIL, lead("b", shows(HERE_ST)))],
        {"a": (False, None, "", "b", True), "b": (True, None, "", "a", True)})
    case("(c) an intake skip is not_a_fit but not not_qualified: it has no quote, so the pair is unconfirmed", [
        (NO_FIT, {**lead("a"), "qualify": None}), (EMAIL, lead("b", shows(HERE_ST)))],
        {"a": (False, None, "", "b", True), "b": (True, None, "", "a", True)})

    # ---- (d) unconfirmed pairs
    for ra, rb in itertools.combinations_with_replacement((EMAIL, PHONE, REVIEW, NO_FIT), 2):
        case(f"(d) unconfirmed, {ra} and {rb}: both are marked and checked, each is delivered by its own route",
             [(ra, lead("a")), (rb, lead("b"))], {"a": (ra in (EMAIL, PHONE), None, "", "b", True),
                                                 "b": (rb in (EMAIL, PHONE), None, "", "a", True)})

    # ---- (e) three and more
    case("(e) three, every pair confirmed: one delivery", same(PHONE, EMAIL, EMAIL), {
        "a": (False, "b", "bc", "", False), "b": (True, None, "ac", "", False), "c": (False, "b", "ab", "", False)})
    case("(e) four, every pair confirmed: one delivery", same(EMAIL, EMAIL, PHONE, REVIEW), {
        "a": (True, None, "bcd", "", False), "b": (False, "a", "acd", "", False), "c": (False, "a", "abd", "", False),
        "d": (False, "a", "abc", "", False)})
    case("(e) three confirmed, one not_qualified: none is delivered, every deliverable one is checked with it",
         same(EMAIL, NO_FIT, PHONE, decisions=("qualified", "not_qualified", "qualified")), {
             "a": (False, None, "bc", "", True), "b": (False, None, "ac", "", True), "c": (False, None, "ab", "", True)})
    case("(e) three confirmed, not_qualified, email_ready and needs_review: (c) marks the first two only",
         same(EMAIL, NO_FIT, REVIEW, decisions=("qualified", "not_qualified", "unsure")), {
             "a": (False, None, "bc", "", True), "b": (False, None, "ac", "", True), "c": (False, None, "ab", "", False)})

    def linked(routes, edges, decisions=("qualified",) * 3):
        """Three records; each confirmed pair in edges ("ab") shares an address of its own."""
        street = dict(zip(("ab", "ac", "bc"), (HERE_ST, THERE_ST, THIRD_ST)))
        return [(r, lead(x, shows(*(street[e] for e in edges if x in e)), d)) for x, r, d in zip("abc", routes, decisions)]
    case("(e) partly confirmed, a pair and one apart: the pair is one shop, the third stays a lead, all are checked",
         linked((EMAIL,) * 3, ("ab",)), {
             "a": (True, None, "b", "c", True), "b": (False, "a", "a", "c", True), "c": (True, None, "", "ab", True)})
    case("(e) partly confirmed: the third one's better route does not count in the pair",
         linked((PHONE, PHONE, EMAIL), ("ab",)), {
             "a": (True, None, "b", "c", True), "b": (False, "a", "a", "c", True), "c": (True, None, "", "ab", True)})
    case("(e) partly confirmed: not_qualified stops its own pair only",
         linked((EMAIL, NO_FIT, EMAIL), ("ab",), ("qualified", "not_qualified", "qualified")), {
             "a": (False, None, "b", "c", True), "b": (False, None, "a", "c", True), "c": (True, None, "", "ab", True)})
    case("(e) none confirmed: three leads", linked((EMAIL,) * 3, ()), {
        "a": (True, None, "", "bc", True), "b": (True, None, "", "ac", True), "c": (True, None, "", "ab", True)})
    case("(e) a chain, an end comes first: both ends are delivered, the middle is a duplicate of the first",
         linked((EMAIL,) * 3, ("ab", "bc")), {
             "a": (True, None, "b", "c", True), "b": (False, "a", "ac", "", False), "c": (True, None, "b", "a", True)})
    case("(e) a chain, the middle comes first: it alone is delivered",
         linked((PHONE, EMAIL, PHONE), ("ab", "bc")), {
             "a": (False, "b", "b", "c", True), "b": (True, None, "ac", "", False), "c": (False, "b", "b", "a", True)})
    case("(e) a chain with not_qualified at one end: the middle is stopped, the other end is delivered",
         linked((NO_FIT, EMAIL, PHONE), ("ab", "bc"), ("not_qualified", "qualified", "qualified")), {
             "a": (False, None, "b", "c", True), "b": (False, "c", "ac", "", True), "c": (True, None, "b", "a", True)})

    # ---- what holds for every group of three
    kinds = ((EMAIL, "qualified"), (PHONE, "open_not_proven"), (REVIEW, "unsure"), (NO_FIT, "not_qualified"))
    broken, seen = [], 0
    for ks in itertools.product(kinds, repeat=3):
        for n in range(4):
            for edges in itertools.combinations(("ab", "ac", "bc"), n):
                seen += 1
                got = compare(linked([k[0] for k in ks], edges, [k[1] for k in ks]))
                kind = dict(zip("abc", ks))
                for x, y in ("ab", "ac", "bc"):
                    sure = x + y in edges
                    gone = {kind[x][1], kind[y][1]} >= {"not_qualified"} and {kind[x][0], kind[y][0]} & {EMAIL, PHONE}
                    ok = ((y in got[x][2]) == (x in got[y][2]) == sure and (y in got[x][3]) == (x in got[y][3]) == (not sure)
                          and not (sure and got[x][0] and got[y][0])
                          and (sure or got[x][4] and got[y][4])
                          and not (sure and gone and (got[x][0] or got[y][0] or not got[x][4] or not got[y][4])))
                    broken += [] if ok else [(ks, edges)]
                for x, (delivered, of, sure, _, _) in got.items():
                    if (delivered and (kind[x][0] not in (EMAIL, PHONE) or of)) or (of and (of not in sure or not got[of][0])):
                        broken.append((ks, edges))
    ck(f"(b) to (e): over {seen} groups of three, no confirmed pair is delivered twice, no needs_review or not_a_fit lead is "
       f"delivered, every unconfirmed pair is checked, and a duplicate points to a delivered partner ({len(broken)} broken)",
       seen == 512 and not broken)

    # ---- all leads of one run (E16, point 6): members = every lead key of a group, as the leads table has it
    def run(rows, members):
        """{letter: (delivered, duplicate of, confirmed with, possible duplicate of, marked possible, CHECK_DUPLICATE)}"""
        def letters(keys):
            return "".join(k.removeprefix("ovt:") for k in keys)
        marks = dr.mark_run([dr.to_record(s, r) for r, s in rows], {g: [f"ovt:{x}" for x in m] for g, m in members.items()})
        return {letters([k]): (m.delivered, m.duplicate_of and letters([m.duplicate_of]), letters(m.confirmed), letters(m.possible),
                               m.possible_duplicate, m.checks == ("CHECK_DUPLICATE",)) for k, m in marks.items()}
    g1 = {"addr:g1": "ab"}
    for r in (EMAIL, PHONE, REVIEW, NO_FIT):
        ck(f"E16(6) the partner is not in the run, {r}: marked and checked, delivered only by its own route",
           run([(r, lead("a", shows(HERE_ST)))], g1) == {"a": (r in (EMAIL, PHONE), None, "", "b", True, True)})
    ck("E16(6) both partners are in the run: the answer of compare, and a confirmed pair is not marked possible",
       run(same(EMAIL, PHONE), g1) == {"a": (True, None, "b", "", False, False), "b": (False, "a", "a", "", False, False)})
    ck("E10(d) both are in the run and unconfirmed: both are marked possible",
       run([(EMAIL, lead("a")), (EMAIL, lead("b"))], g1)
       == {"a": (True, None, "", "b", True, True), "b": (True, None, "", "a", True, True)})
    ck("E16(6) a confirmed pair whose third partner is not in the run: delivered once, both marked and checked for the third",
       run(same(EMAIL, PHONE), {"addr:g1": "abc"})
       == {"a": (True, None, "b", "c", True, True), "b": (False, "a", "a", "c", True, True)})
    ck("E16(6) an unconfirmed pair and a third outside the run: each is a possible duplicate of both others, in key order",
       run([(EMAIL, lead("a")), (EMAIL, lead("c"))], {"addr:g1": "abc"})
       == {"a": (True, None, "", "bc", True, True), "c": (True, None, "", "ab", True, True)})
    ck("E16(6) a lead alone in its stored group (its partners were regrouped by a later load) is still marked and checked",
       run([(EMAIL, lead("a"))], {"addr:g1": "a"}) == {"a": (True, None, "", "", True, True)})
    ck("E10: a lead of no group gets no mark, and groups are kept apart",
       run([(EMAIL, lead("a", shows(HERE_ST))), (EMAIL, lead("b", shows(HERE_ST), group=None)),
            (EMAIL, lead("c", shows(HERE_ST), group="addr:g2"))], {"addr:g1": "ax", "addr:g2": "cy"})
       == {"a": (True, None, "", "x", True, True), "c": (True, None, "", "y", True, True)})

    # ---- the frame of the function
    two = same(EMAIL, PHONE)
    before = copy.deepcopy(two)
    answer = dr.compare([dr.to_record(s, r) for r, s in two])
    ck("E10: it changes no route: the leads are as before, and the answer has no route", two == before
       and not {"route", "reason_codes", "task"} & {f.name for m in answer for f in dataclasses.fields(m)})
    ck("E8, E10: the only check it sets is the last one of E8's list, so it can be put after the lead's own",
       route_rules.CHECKS[-1] == "CHECK_DUPLICATE" and dr.CHECK_DUPLICATE == "CHECK_DUPLICATE")
    text = json.dumps([dataclasses.asdict(m) for m in answer]) + repr([dr.to_record(s, r) for r, s in two])
    ck("no address or domain is in the answer, or in the text form of a record", len(answer) == 2
       and not any(w in text.lower() for w in COINED))

    def records(**change):
        return [dr.to_record(lead("a"), EMAIL), dr.to_record({**lead("b"), **change}, EMAIL)]
    ck("E10: only records of one B6 group are compared: two groups are refused",
       refused(lambda: dr.compare(records(source_attrs={"address_group": "addr:g2"}))) and len(dr.compare(records())) == 2)
    ck("E10: records in no group are refused", refused(lambda: dr.compare(
        [dr.to_record(lead(x, group=None), EMAIL) for x in "ab"])))
    ck("E10: fewer than two records are refused", refused(lambda: dr.compare([])) and refused(
        lambda: dr.compare(records()[:1])))
    ck("E10: the same record twice is refused", refused(lambda: dr.compare([*records(), records()[0]])))
    ck("E10: a record has to have a route", refused(lambda: dr.to_record(lead("a"), None)) and refused(
        lambda: dr.to_record(lead("a"), "email")))
    return out


def report(label, fn):
    res, _, exc = off.captured(fn)
    check(f"{label} ran to the end{f' ({type(exc).__name__})' if exc else ''}", exc is None)
    for name, ok in res or []:
        check(name, ok)
    return res


SCENARIOS = report("scenarios", lambda: scenarios(duplicate_rules))


# ======================================================================================================= stored leads
PAGE = {"IS_BARBERSHOP": "a neighborhood barbershop", "OWN_SPACE": "12 Vunderqua St, Charlotte, NC 28202",
        "SHOP_TEAM": "Our barbers are here six days a week", "CLOSED": "We are permanently closed",
        "SALON_SUITE": "Salon suites for rent"}
STAY, CLOSED, SUITE = ("IS_BARBERSHOP", "OWN_SPACE", "SHOP_TEAM"), ("IS_BARBERSHOP", "OWN_SPACE", "SHOP_TEAM", "CLOSED"), (
    "IS_BARBERSHOP", "OWN_SPACE", "SHOP_TEAM", "SALON_SUITE")


def qualified_by_stage(state, claims):
    """The stored qualify result of the real stage, on an invented page that holds these claims."""
    body = ("<title>Zorbekin</title><h1>Zorbekin</h1>" + "".join(f"<p>{PAGE[c]}.</p>" for c in claims)).encode()

    def transport(url, timeout):
        robots = url.endswith("/robots.txt")
        return page_fetch.RawResponse(404 if robots else 200, url, b"" if robots else body, None)
    site = page_fetch.read_site(state["website"]["value"], DAY.isoformat(), transport,
                                resolve=lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    answer = types.SimpleNamespace(
        error=None, claims=tuple(qualify_rules.Claim(c, "p1", PAGE[c], "current", None) for c in claims),
        usage=types.SimpleNamespace(model=None, input_tokens=0, output_tokens=0, usd=0.0))
    return qualify_stage.LiveQualifyRunner._decide(qualify_stage.lead_facts(state), site, answer, DAY)


def stored_group(name, websites, claims):
    """Records of one shop, loaded, grouped, qualified, routed, stored and read back. [(state, route)]"""
    specs = [{**fx.spec(i, name="Zorbekin", phone="+17045550163", website=w), "street": "12 Vunderqua St"}
             for i, w in enumerate(websites)]
    path = fx.make_db(os.path.join(_tmp.name, f"{name}.db"), specs)
    conn = e2e_db.open_db(path)
    try:
        with e2e_db.transaction(conn):
            keys = e2e_db.recompute_address_groups(conn, fx.AREA)["keys"]
        out = []
        for key, c in zip(keys, claims, strict=True):
            s = e2e_db.lead_to_state(conn, key, "g", "c")
            nothing = contact_rules.decide([], "zorbekin.com", None, lambda domain: "yes")
            s["intake"] = {"decision": "keep", "reasons": [], "flags": []}
            s["qualify"] = qualified_by_stage(s, c)
            s["contact"] = contact_stage.to_result(nothing, page_fetch.SiteRead("own", (), 0), qualify_stage.lead_facts(s), s,
                                                   0, DAY)
            s["route"] = route_rules.decide(route_rules.system_facts(s, DAY)).route
            e2e_db.write_graph_result(conn, "g", s)
            back = e2e_db.lead_to_state(conn, key, "g", "c")
            row = conn.execute("SELECT route, qualify_json FROM graph_results WHERE lead_key = ?", (key,)).fetchone()
            out.append(({**back, "qualify": json.loads(row["qualify_json"])}, row["route"]))
        return out
    finally:
        conn.close()


def stored_leads():
    def answer(name, websites, claims):
        rows = stored_group(name, websites, claims)
        marks = duplicate_rules.compare([duplicate_rules.to_record(s, r) for s, r in rows])
        return [(s["qualify"]["decision"], r) for s, r in rows], [
            (m.delivered, m.duplicate_of is not None, len(m.confirmed), len(m.possible), bool(m.checks)) for m in marks]
    go, stop = ("open_not_proven", PHONE), ("not_qualified", NO_FIT)
    return [
        ("stored leads: one shop on one domain is confirmed and delivered once",
         answer("same", [SITE, SITE + "contact"], [STAY, STAY]) == (
             [go, go], [(True, False, 1, 0, False), (False, True, 1, 0, False)])),
        ("stored leads: one phone, two domains: unconfirmed, both delivered and checked",
         answer("phone", [SITE, OTHER_SITE], [STAY, STAY]) == ([go, go], [(True, False, 0, 1, True)] * 2)),
        ("stored leads: a record with no website has no quote: unconfirmed",
         answer("none", [SITE, None], [STAY, ()]) == (
             [go, ("unsure", REVIEW)], [(True, False, 0, 1, True), (False, False, 0, 1, True)])),
        ("stored leads: one closed: confirmed by the address it still quotes, and neither is delivered",
         answer("closed", [SITE, SITE], [STAY, CLOSED]) == ([go, stop], [(False, False, 1, 0, True)] * 2)),
        ("stored leads, a known limit: a lead that fails test 2 on suite wording stores no address quote, so (c) does not stop "
         "the other one; the pair is unconfirmed and checked",
         answer("suite", [SITE, SITE], [STAY, SUITE]) == (
             [go, stop], [(True, False, 0, 1, True), (False, False, 0, 1, True)])),
    ]


report("stored leads", stored_leads)

# ============================================================================================= the module itself
SOURCE = open(os.path.join(SRC, "duplicate_rules.py"), encoding="utf-8").read()
TREE = ast.parse(SOURCE)
imported = {a.name for n in ast.walk(TREE) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(TREE) if isinstance(n, ast.ImportFrom)}
check("E10: a pure function: the module imports only data types, the rules and the domain helpers",
      imported <= {"dataclasses", "itertools", "page_fetch", "qualify_rules", "route_rules", "source_match"})
used = {n.attr for n in ast.walk(TREE) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(TREE) if isinstance(n, ast.Name)}
check("E10: no clock, file, request or environment is used", not used & {
    "today", "now", "utcnow", "time", "open", "environ", "connect", "print", "fetch", "read_site", "http_get"})

# ========================================================================================================== mutations
MUTATIONS = [
    ("the domain does not count", "a_domain == b_domain and ", "", "(a) the same address but only a shared phone"),
    ("the address does not count", " and qualify_rules.same_place(a_place, b_place)", "", "(a) different addresses"),
    ("a platform is an own domain", 'if page_fetch.is_own_site(e["url"])', 'if e["url"]', "(a) a listed platform"),
    ("the order of the routes is turned", "DELIVERABLE = (EMAIL_READY, PHONE_OR_VISIT)", "DELIVERABLE = (PHONE_OR_VISIT, EMAIL_READY)",
     "(b) email_ready before phone_or_visit, against"),
    ("the higher key wins", "(DELIVERABLE.index(r.route), r.lead_key)", "(DELIVERABLE.index(r.route), [-ord(c) for c in r.lead_key])",
     "(b) both email_ready"),
    ("not_qualified stops nothing", "if a.not_qualified != b.not_qualified and", "if False and", "(c) not_qualified and email_ready"),
    ("a partner outside the run is not seen", "if missing or len(group) == 1:", "if len(group) == 1:",
     "E16(6) a confirmed pair whose third"),
    ("a lead alone in the run is delivered whatever its route", "Mark(group[0].lead_key, group[0].route in DELIVERABLE,",
     "Mark(group[0].lead_key, True,", "E16(6) the partner is not in the run, needs_review"),
    ("a duplicate is delivered too", "if not any(k in delivered for k in sure[r.lead_key])", "if True", "(b) both email_ready"),
]


def copy_of(text, name):
    m = types.ModuleType(name)
    m.__file__ = duplicate_rules.__file__
    sys.modules[name] = m                         # dataclasses look their module up by name
    exec(compile(text, name, "exec"), m.__dict__)
    return m


def mutations():
    out = [("mutation control: an unchanged copy gives the same results", scenarios(copy_of(SOURCE, "dr_copy")) == SCENARIOS)]
    for i, (name, old, new, want) in enumerate(MUTATIONS):
        n = SOURCE.count(old)
        failed = [label for label, ok in scenarios(copy_of(SOURCE.replace(old, new), f"dr_m{i}")) if not ok] if n == 1 else []
        out.append((f"mutation '{name}': one place to change ({n}), caught by its named scenario ({len(failed)} fail)",
                    any(label.startswith(want) for label in failed)))
    return out


report("mutations", mutations)
# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 3 and not any(w in _all for w in COINED) and not re.search(r"ovt:\w|gpl:\w", _all))
sys.exit(check.finish())
