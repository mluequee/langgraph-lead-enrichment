"""Free checks for phase 6 part 1: src/sync_rules.py (protocol eval/E2E_PROTOCOL.md, Appendix F: F2 to F7, F11(b), and the table
of F13 at rules level).

    python eval/test_sync_rules.py

Offline, $0. e2e_offline is imported first (dummy keys, network guard). Fixtures are invented: coined words, 555 numbers and
example.com addresses. Output is check names and counts only.

Every planted lead goes through the real route stage and the real duplicate marks, and then through JSON, so it has the shape
that is stored. Its contact result is shaped by the real contact stage from a decision typed here: contact_rules.decide itself
would drop an example.com address as a placeholder (D4(a)).

The leads of F13 are typed in BATCH and its expected counts in TABLE, both by hand. F-G6's planted case is `elsewhere`: a coined
lead that is not on the invented list.
"""
import ast
import copy
import dataclasses
import datetime
import hashlib
import inspect
import itertools
import json
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SRC = os.path.join(os.path.dirname(HERE), "src")
sys.path.insert(0, SRC)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import contact_rules                              # noqa: E402
import contact_stage                              # noqa: E402
import duplicate_rules                            # noqa: E402
import hunter_verify as hv                        # noqa: E402
import lead_state                                 # noqa: E402
import page_fetch                                 # noqa: E402
import qualify_stage                              # noqa: E402
import route_stage                                # noqa: E402
import sync_rules                                 # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

ROUTED, SYNC = datetime.date(2027, 1, 2), datetime.date(2027, 1, 20)
COINED = ("zorbekin", "trasmolle", "vunderqua", "felspramont", "plovanset", "quarnilde", "brimsolet", "wexhollin", "dravanko")
OWN_SITE, OVERTURE = ("site",), ("overture",)
COMPANY_FIELDS = {"name", "phone", "address", "city", "state", "zip", "website", "description", "e2e_lead_key", "e2e_route",
                  "e2e_fit", "e2e_tasks"}
LICENSE = "CDLA-Permissive-2.0"


# ================================================================================================= planted leads

def answered(day="2027-01-01", **fields):
    """Hunter's stored answer, made on this day."""
    return hv._record("answered", day, {"status": "valid", "smtp_check": True, "block": False, "webmail": False, **fields})


def candidate(address, sources=OWN_SITE, status="delivered", reason="", verifier=None, evidence=True):
    finds = []
    if "site" in sources:
        finds.append(contact_rules.Find(address, "site", "text", "https://shop.example.com/", "2027-01-01",
                                        f"Write to {address}" if evidence else "Write to us"))
    if "overture" in sources:
        finds.append(contact_rules.Find(address, "overture", "field", "s3://x/#id=1", "2026-12-11", json.dumps([address])))
    return contact_rules.Candidate(address, tuple(finds), "shop", status, reason, verifier)


def contact(*candidates, conflict=False):
    """A function of the lead: the stored result for these candidates, decided on ROUTED."""
    return lambda s: contact_stage.to_result(contact_rules.Decision(tuple(candidates), conflict), page_fetch.SiteRead("own", (), 0),
                                             qualify_stage.lead_facts(s), s, 0, ROUTED)


def mail(address, sources=OWN_SITE, **check):
    return contact(candidate(address, sources, verifier=answered(**check)))


NOTHING = contact()


def quote(street, url="https://shop.example.com/"):
    return {"url": url, "retrieved_at": "2027-01-01", "source_text": f"Hello. Visit us at {street}. Bye.", "test": "storefront",
            "claim": "OWN_SPACE", "quote": f"Visit us at {street}"}


def lead(key, name="Zorbekin Barbers", phone="+17045550101", address="12 Vunderqua St", website="https://shop.example.com/",
         emails=NOTHING, fit="qualified", group=None, shows=(), differs=None, source="overture", fields=None, licenses=(LICENSE,),
         release="2026-11-18.0", reason=None, intake=None):
    """A lead as it is stored after its run, before the duplicate marks. fields: {name: changes to its SourceField}."""
    values = {"business_name": name, "address": address, "city": "Dravanko", "region": "NC", "postal_code": "28202", "phone": phone,
              "website": website}
    sf = {n: {**lead_state.source_field(v, "overture", "s3://x/#id=1", "2026-12-11", json.dumps([v])), **(fields or {}).get(n, {})}
          for n, v in values.items() if v is not None}
    s = lead_state.initial_state(key, source, fields=sf, overture_id=key.partition(":")[2], overture_release=release,
                                 source_license=None if licenses is None else json.dumps(list(licenses)), run_id="r", code_commit="c",
                                 source_attrs={"address_group": group})
    s["intake"] = intake or {"decision": "keep", "reasons": [], "flags": []}
    code = {"qualified": None, "open_not_proven": "OPEN_NOT_PROVEN", "unsure": "UNSURE", "not_qualified": reason or "NOT_OPERATING"}[fit]
    s["qualify"] = {"decision": fit, "reason_code": code, "unsure_test": "operating" if fit == "unsure" else None,
                    "evidence": [quote(x) for x in shows], "address_differs": differs, "dropped_claims": []}
    lead_state.validate_qualify(s["qualify"])
    s["reason_codes"] = [code] if code else []
    s["stage_status"] = {"intake": "ok", "qualify": "ok", "owner": "placeholder", "contact": "ok", "score_route": "ok",
                         "crm_sync": "placeholder"}
    s["contact"] = emails(s)
    return s


def members_of(states):
    out = {}
    for s in states:
        if g := s["source_attrs"]["address_group"]:
            out.setdefault(g, []).append(s["lead_key"])
    return out


def stored(*leads):
    """The leads of one run as they are read back: routed on ROUTED, marked, and once through JSON."""
    done = []
    for s in leads:
        u = route_stage.update(s, ROUTED)
        done.append({**s, **u, "reason_codes": [*s["reason_codes"], *u["reason_codes"]]})
    return json.loads(json.dumps(route_stage.mark_duplicates(done, members_of(done))))


def inv(n):
    return f"ovt:invented-{n:02d}"


def batch():
    """F13's leads 1 to 17, in its order, and 18 to 20 of F-G4."""
    pair = {"group": "g67", "shows": ["48 Felspramont Ave"], "address": "48 Felspramont Ave"}
    gone = {"group": "g1617", "shows": ["977 Trasmolle Rd"], "address": "977 Trasmolle Rd"}
    return [
        lead(inv(1), emails=mail("one@example.com")),
        lead(inv(2), emails=mail("two@example.com", OVERTURE)),
        lead(inv(3)),
        lead(inv(4), phone=None),
        lead(inv(5), emails=mail("five@example.com"), fit="open_not_proven"),
        lead(inv(6), emails=mail("six@example.com"), **pair),
        lead(inv(7), emails=mail("seven@example.com"), **pair),
        lead(inv(8), address=None, group="g89"),
        lead(inv(9), address=None, group="g89"),
        lead(inv(10), emails=mail("shared@example.com")),
        lead(inv(11), emails=mail("shared@example.com", OVERTURE)),
        lead(inv(12), emails=mail("twelve@example.com"), fit="unsure"),
        lead(inv(13), emails=mail("thirteen@example.com"), fit="not_qualified"),
        lead(inv(14), emails=mail("fourteen@example.com", day="2026-12-20")),
        lead(inv(15), emails=mail("fifteen@example.com")),
        lead(inv(16), emails=mail("sixteen@example.com"), **gone),
        lead(inv(17), fit="not_qualified", **gone),
        *(lead(inv(n), emails=mail(f"more{n}@example.com")) for n in (18, 19, 20))]


OPTED_OUT = {"fifteen@example.com"}
TABLE = {(1,): (1, 1, 1), (2,): (1, 1, 1), (3,): (1, 0, 0), (4,): (1, 0, 0), (5,): (1, 1, 1), (6, 7): (1, 1, 1), (8, 9): (2, 0, 0),
         (10, 11): (2, 1, 2), (12,): (0, 0, 0), (13,): (0, 0, 0), (14,): (1, 0, 0), (15,): (1, 0, 0), (16, 17): (0, 0, 0)}
ELSEWHERE, ELSEWHERE_MAIL = "ovt:coined-not-listed", "quarnilde@example.com"


def elsewhere(**change):
    return lead(ELSEWHERE, name="Quarnilde Cuts", **{"emails": mail(ELSEWHERE_MAIL), **change})


def key_of(address):
    return hashlib.sha256(address.encode()).hexdigest()


BATCH = stored(*batch())


# ==================================================================================================== scenarios

def scenarios(sr):
    """[(label, ok)] for one copy of sync_rules. Each expected answer is typed here."""
    out = []

    def ck(label, ok):
        """ok: a value, or a function of no argument, so that one failure does not hide the next."""
        try:
            out.append((label, bool(ok() if callable(ok) else ok)))
        except Exception:
            out.append((label, False))

    def one(s, day=SYNC, claimed=()):
        return sr.sync_lead(stored(s)[0], day, claimed)

    def plan(states, claimed=(), companies=(), contacts=(), day=SYNC, members=None):
        return sr.make_plan(states, members_of(states) if members is None else members, day, claimed,
                            sr.Sent(frozenset(companies), frozenset(contacts)))

    def refused(fn):
        try:
            fn()
        except ValueError as e:
            return not any(w in str(e).lower() for w in (*COINED, "ovt:", "@"))
        return False

    def sent(p):
        return sorted(k.removeprefix("ovt:") for k in p.companies)

    def text(p):
        """Everything that a plan could put into a request."""
        return json.dumps([p.companies, p.contacts, p.links, p.withdrawn, p.delete_contacts]).lower()

    # ---- F13, the table
    p = plan(BATCH[:17], OPTED_OUT)
    for numbers, want in TABLE.items():
        keys = {inv(n) for n in numbers}
        links = [x for x in p.links if x[1] in keys]
        ck(f"F13, lead {' and '.join(map(str, numbers))}: companies, contacts and links as in the table",
           (len(keys & set(p.companies)), len({c for c, _ in links}), len(links)) == want)
    ck("F13: the 17 leads give 12 companies, 5 contacts and 6 links", (len(p.companies), len(p.contacts), len(p.links)) == (12, 5, 6))
    ck("F13: the five contacts are the five expected addresses", sorted(c["email"] for c in p.contacts.values()) == [
        "five@example.com", "one@example.com", "shared@example.com", "six@example.com", "two@example.com"])
    ck("F13: what is not sent is counted by reason", p.not_sent == {
        "DUPLICATE": 1, "NEEDS_REVIEW": 1, "NOT_A_FIT": 2, "PAIR_NOT_QUALIFIED": 1})
    full = plan(BATCH, OPTED_OUT)
    ck("F-G4: with the 3 more leads it is 15, 8 and 9", (len(full.companies), len(full.contacts), len(full.links)) == (15, 8, 9))
    ck("F13: the order of the leads changes nothing", plan(BATCH[::-1], OPTED_OUT) == full)
    ck("F-G2 at rules level: planned again with all of it in HubSpot, the same records and nothing else",
       plan(BATCH, OPTED_OUT, full.companies, full.contacts) == full and not full.withdrawn and not full.delete_contacts)
    again = copy.deepcopy(BATCH)
    plan(again, OPTED_OUT)
    ck("F6(b): the stored leads are not changed", again == BATCH)

    # ---- F11(b) and F-G6: the fixed list
    far = plan(stored(elsewhere()))
    ck("F-G6: the planted case is what it must be: not on the list, email_ready on the sync day, an address of its own",
       lambda: ELSEWHERE not in sr.INVENTED_LEADS and one(elsewhere()).route == "email_ready" and ELSEWHERE_MAIL not in text(full))
    ck("F-G6: its company is in the plan, and no contact and no link", list(far.companies) == [ELSEWHERE] and not far.contacts
       and far.links == ())
    ck("F-G6: its address is nowhere in the plan, neither as text nor as a contact key",
       far.companies and ELSEWHERE_MAIL not in text(far) and key_of(ELSEWHERE_MAIL) not in text(far))
    ck("F11(b): its description carries the note, and its route still names the source of the address",
       "address kept in the local database" in far.companies[ELSEWHERE]["description"]
       and "own_site" in far.companies[ELSEWHERE]["e2e_route"])
    mixed = plan(stored(*batch(), elsewhere()), OPTED_OUT)
    ck("F-G6: the same beside the invented batch: one more company, the same contacts and links",
       set(mixed.companies) - set(full.companies) == {ELSEWHERE} and (mixed.contacts, mixed.links) == (full.contacts, full.links)
       and ELSEWHERE_MAIL not in text(mixed) and key_of(ELSEWHERE_MAIL) not in text(mixed))
    ck("F-G6, control: the very same lead under a key on the list gets its contact and its link", lambda: (
        lambda q: [c["email"] for c in q.contacts.values()] == [ELSEWHERE_MAIL] and q.links == ((key_of(ELSEWHERE_MAIL), inv(1)),))(
            plan(stored({**elsewhere(), "lead_key": inv(1)}))))
    both = plan(stored(lead(inv(10), emails=mail("shared@example.com")), elsewhere(emails=mail("shared@example.com"))))
    ck("F11(b): an address shared with an invented lead links the invented lead only",
       len(both.companies) == 2 and both.links == ((key_of("shared@example.com"), inv(10)),))
    ck("F11(b): the note is on no invented company, and on no Charlotte company off email_ready",
       not any("local database" in c["description"] for c in full.companies.values())
       and "local database" not in one(elsewhere(emails=NOTHING)).company["description"])
    ck("F11(b): the list is fixed: 20 typed keys in a frozenset", type(sr.INVENTED_LEADS) is frozenset
       and sr.INVENTED_LEADS == {inv(n) for n in range(1, 21)})
    ck("F11(b): no argument can widen it", list(inspect.signature(sr.sync_lead).parameters) == ["state", "sync_day", "claimed"]
       and list(inspect.signature(sr.make_plan).parameters) == ["states", "members", "sync_day", "claimed", "already_sent"])
    ck("F11(b): a key that only looks like one on the list is not on it", lambda: all(
        not plan(stored({**elsewhere(), "lead_key": k})).contacts for k in (
            "ovt:invented-01 ", "ovt:INVENTED-01", "ovt:invented-1", "ovt:invented-21", "ovt:invented-010")))
    told = stored(elsewhere())[0]
    told.update(invented=True, run_id="invented")
    told["source_attrs"].update(invented=True, lead_set="invented", area="invented")
    ck("F11(b): nothing on the lead itself can put it on the list", not plan([told]).contacts)
    ck("F11(b): what HubSpot already holds cannot either", not plan(
        stored(elsewhere()), (), [ELSEWHERE], [key_of(ELSEWHERE_MAIL)]).contacts)

    # ---- F3, F4: the records and their fields, in full
    ck("F4: every field of a company", lambda: full.companies[inv(1)] == {
        "name": "Zorbekin Barbers", "phone": "+17045550101", "address": "12 Vunderqua St", "city": "Dravanko", "state": "NC",
        "zip": "28202", "website": "https://shop.example.com/",
        "description": "Unverified, demo, not for outreach. Sync day: 2027-01-20. Source: Overture Maps, release 2026-11-18.0. "
                       "License: CDLA-Permissive-2.0 (https://cdla.dev/permissive-2-0/).",
        "e2e_lead_key": inv(1), "e2e_route": "email_ready; sync day 2027-01-20; address source own_site",
        "e2e_fit": "Passed the system's four fit tests, unverified",
        "e2e_tasks": "task: EMAIL; checks: CONFIRM_EMAIL_OWNER; reasons: MISSING_RESULT:owner"})
    ck("F4: every field of a contact", lambda: full.contacts[key_of("one@example.com")] == {
        "email": "one@example.com", "e2e_contact_key": key_of("one@example.com"),
        "e2e_address_note": "address source own_site; checked 2027-01-01; takes mail; not proven to be the shop's"})
    ck("F4: a phone_or_visit lead: no address source, and its task, checks and reasons", lambda: (
        full.companies[inv(8)]["e2e_route"], full.companies[inv(8)]["e2e_tasks"]) == (
            "phone_or_visit; sync day 2027-01-20",
            "task: CALL; checks: CHECK_DUPLICATE; reasons: MISSING_RESULT:owner, NO_EMAIL_FOUND"))
    ck("F4: a lead with nothing to check says so", lambda: full.companies[inv(4)]["e2e_tasks"].startswith("task: VISIT; checks: none; "))
    ck("F4(a), (d): no other field on any record", all(set(c) <= COMPANY_FIELDS for c in full.companies.values()) and all(
        set(c) == {"email", "e2e_contact_key", "e2e_address_note"} for c in full.contacts.values()))
    shared = full.contacts.get(key_of("shared@example.com"), {})
    ck("F3(b): two shops with one address: one contact, two links, and its note names both sources",
       [k for c, k in full.links if c == key_of("shared@example.com")] == [inv(10), inv(11)]
       and "address source own_site, overture_only;" in shared.get("e2e_address_note", ""))
    two_days = plan(stored(lead(inv(10), emails=mail("shared@example.com")),
                           lead(inv(11), emails=mail("shared@example.com", verified_on=None, day="2026-12-28"))))
    ck("F3(b): with two days of a check the note gives the older one",
       "checked 2026-12-28;" in two_days.contacts[key_of("shared@example.com")]["e2e_address_note"])
    ck("F3: the contact key is the SHA-256 of the address in lower case", lambda: sr.contact_key("One@Example.COM") == key_of("one@example.com"))
    both_licenses = one(lead(inv(1), licenses=("Apache-2.0", LICENSE))).company
    ck("F4: a record under two licenses names both, each with its link", both_licenses and
       "License: Apache-2.0 (https://www.apache.org/licenses/LICENSE-2.0), CDLA-Permissive-2.0 (https://cdla.dev/permissive-2-0/)."
       in both_licenses["description"])
    for label, change in (("an unknown license", {"licenses": ("ODbL-1.0",)}), ("one known and one unknown license", {
            "licenses": (LICENSE, "ODbL-1.0")}), ("an empty license list", {"licenses": ()}), ("no license", {"licenses": None}),
                          ("no release", {"release": None})):
        ck(f"F4: with {label} the description cannot be written, so the lead is not sent and is counted",
           lambda change=change: plan(stored(lead(inv(1), **change))).not_sent == {"NO_LICENSE": 1})

    # ---- F4(b): the source and the evidence of each field
    def left(s):
        r = one(s)
        return r.action, sorted(r.left_out), sorted(COMPANY_FIELDS - set(r.company or ()))
    ck("F4(b), F-G7: a field whose value is not in its source text is left out and counted", lambda: left(
        lead(inv(1), fields={"website": {"source_text": "[]"}})) == ("send", ["website"], ["website"]))
    for what in ("source_url", "retrieved_at", "source_text"):
        ck(f"F4(b), F-G7: so is one with no {what}", lambda what=what: left(
            lead(inv(1), fields={"city": {what: None}})) == ("send", ["city"], ["city"]))
    for src in ("google_place_id", "hand_list", "fixture", None):
        ck(f"F4(b), (c): a value from {src} is left out and counted, whatever the field", lambda src=src: left(
            lead(inv(1), emails=mail("one@example.com"), fields={n: {"source": src} for n in (
                "business_name", "phone", "address", "city", "region", "postal_code", "website")}))
            == ("send", sorted(("name", "phone", "address", "city", "state", "zip", "website")),
                sorted(("name", "phone", "address", "city", "state", "zip", "website"))))
    site = {"phone": {"source": "option_c_site"}}
    ck("F4(b), F11(a): a field read from the shop's site is sent for an invented lead and not for a Charlotte lead", lambda: (
        left(lead(inv(1), fields=site)), left(elsewhere(fields=site))) == (("send", [], []), ("send", ["phone"], ["phone"])))
    ck("F4: a field that is not stored or is blank is not sent, and is not a failure", lambda: left(
        lead(inv(1), website=None, fields={"city": {"value": " "}})) == ("send", [], ["city", "website"]))
    ck("F4(b): the plan counts the fields left out over the companies it sends", lambda: plan(stored(
        lead(inv(1), fields={"website": {"source_text": "[]"}, "city": {"source": "hand_list"}}),
        lead(inv(2), fields={"website": {"source_text": "[]"}}),
        lead(inv(3), fit="unsure", fields={"website": {"source_text": "[]"}}))).left_out == {"city": 1, "website": 2})
    for value in ("https://shop.example.com/?to=quarnilde@example.com", "https://shop.example.com/?to=quarnilde%40example.com"):
        ck("F4(c), F11(b): a source field that holds an email address is left out" + (", encoded" if "%40" in value else ""),
           lambda value=value: left(elsewhere(website=value)) == ("send", ["website"], ["website"]))
    ck("F4: an @ that is no email address stays", lambda: one(lead(
        inv(1), name="Zorbekin @ Trasmolle", website="https://shop.example.com/@zorbekin.cuts")).left_out == ())

    # ---- F4(c): never sent
    secret = stored(lead(inv(1), emails=contact(
        candidate("one@example.com", verifier=answered()), candidate("zqalternate@example.com", status="alternate"),
        candidate("zqheld@example.com", status="held", reason="other_domain"),
        candidate("zqinvalid@example.com", status="withheld", reason="invalid", verifier=answered(status="invalid")),
        candidate("zqdropped@example.com", status="dropped", reason="placeholder")), shows=["12 Zqquote St"]))[0]
    secret["place_id"] = "zqplaceid"
    secret["owner"] = {"first": "Zqfirst", "last": "Zqlast", "goes_by": "Zqgoes", "source_text": "zqbrave"}
    secret["qualify"]["dropped_claims"] = [{"quote": "zqdroppedclaim"}]
    secret["review"] = {"decision": "zqreviewed", "reviewer": "zqreviewer"}
    secret["email"] = lead_state.source_field("zqfield@example.com", "overture", "s3://x/#id=1", "2026-12-11", '["zqfield@example.com"]')
    secret["socials"] = {"instagram": lead_state.source_field("https://x.example.com/zqsocial", "overture", "u", "d", "zqsocial")}
    secret["source_attrs"].update(taxonomy_primary="zqtaxonomy", venue="zqvenue")
    secret["routed"]["duplicate"] = None
    ck("F4(c): nothing of the never-sent list is in the plan: Place ID, owner, review, dropped claim, quote, Brave text, other "
       "addresses, socials, attributes", lambda: (lambda t: "one@example.com" in t and "zq" not in t)(text(plan([secret]))))
    for label, c in (("held", contact(candidate("one@example.com", status="held", reason="other_domain"))),
                     ("withheld as invalid", contact(candidate("one@example.com", status="withheld", reason="invalid",
                                                               verifier=answered(status="invalid")))),
                     ("delivered with a conflict", contact(candidate("one@example.com", verifier=answered()), conflict=True)),
                     ("never checked", contact(candidate("one@example.com"))),
                     ("credit_cap (F14(e))", contact(candidate("one@example.com", verifier=hv._record("credit_cap")))),
                     ("accept_all", mail("one@example.com", status="accept_all")),
                     ("with failed evidence", contact(candidate("one@example.com", verifier=answered(), evidence=False)))):
        ck(f"F4(c): an address that is {label} is not sent; the company is, by its phone", lambda c=c: (
            lambda q: sent(q) == ["invented-01"] and not q.contacts and not q.links and "example.com" not in text(q).replace(
                "shop.example.com", ""))(plan(stored(lead(inv(1), emails=c)))))

    # ---- F2: what is never sent
    failed = stored(lead(inv(1), emails=mail("one@example.com")))[0]
    failed.update(status="error", route="needs_review", reason_codes=["NODE_ERROR:crm_sync:OSError"])
    failed["routed"]["route"] = "needs_review"
    ck("F2: a failed lead is not sent and has a reason of its own", plan([failed]).not_sent == {"FAILED": 1}
       and not plan([failed]).companies)
    ck("F2: an intake skip is not sent", plan(stored(lead(inv(1), intake={
        "decision": "skip", "reasons": ["INTAKE_BRAND"], "flags": []}))).not_sent == {"NOT_A_FIT": 1})
    for source, key in (("option_c", "gpl:zqplace"), ("hand_list", "gpl:zqplace"), ("fixture", "gpl:zqplace"), ("fixture", inv(1))):
        s = stored(lead(inv(1), emails=mail("one@example.com")))[0]
        s.update(source=source, lead_key=key)
        ck(f"F4(c), F11(a), (c): a lead from {source} with a {key[:3]} key is not sent: its key may be a Place ID, and it is no "
           "Overture record", lambda s=s: (lambda q: q.not_sent == {"NOT_AN_OVERTURE_LEAD": 1} and "zqplace" not in text(q)
                                           and not q.companies)(plan([s])))
    ck("a stored lead without a route is refused", refused(lambda: plan([{**BATCH[0], "routed": None}])))
    ck("the same lead twice is refused", refused(lambda: plan([BATCH[0], BATCH[0]])))

    # ---- F5: the label of fit
    ck("F5: the two labels", (full.companies[inv(5)]["e2e_fit"], full.companies[inv(1)]["e2e_fit"]) == (
        "Operating status not confirmed (OPEN_NOT_PROVEN)", "Passed the system's four fit tests, unverified"))

    def clean(p):
        said = [str(v) for c in p.companies.values() for k, v in c.items() if k == "description" or k.startswith("e2e_")]
        said += [c["e2e_address_note"] for c in p.contacts.values()]
        said = [v.replace("OPEN_NOT_PROVEN", "").replace("CONFIRM_OPEN", "").lower() for v in said]
        return bool(said) and not any("qualified" in v or "open" in v for v in said)
    half = {"fit": "open_not_proven", "name": "Open Qualified Barbers", "licenses": ("Apache-2.0", LICENSE)}
    for label, key, c in (("email_ready", inv(1), mail("one@example.com")), ("phone_or_visit", inv(1), NOTHING),
                          ("email_ready, Charlotte", ELSEWHERE, mail("one@example.com")), ("phone_or_visit, Charlotte", ELSEWHERE, NOTHING),
                          ("an old check", inv(1), mail("one@example.com", day="2026-12-20"))):
        ck(f"F5: no value written for an open_not_proven lead says qualified or open: {label}",
           lambda key=key, c=c: clean(plan(stored(lead(key, emails=c, **half)))))
    ck("F5: a shop's own name is not such a value and is sent as it is", lambda: plan(stored(lead(
        inv(1), **half))).companies[inv(1)]["name"] == "Open Qualified Barbers")
    ck("F5: CONFIRM_OPEN and OPEN_NOT_PROVEN are among its codes", all(
        c in full.companies[inv(5)]["e2e_tasks"] for c in ("CONFIRM_OPEN", "OPEN_NOT_PROVEN")))

    # ---- F6: the sync day
    def on(day, **change):
        return one(lead(inv(1), **{"emails": mail("one@example.com", day="2026-12-20"), **change}), datetime.date.fromisoformat(day))
    ck("F6(a): a check 30 days old on the sync day counts", lambda: (on("2027-01-19").route, on("2027-01-19").contact is not None)
       == ("email_ready", True))
    old = on("2027-01-20")
    ck("F6(a), (d), (e): one 31 days old does not: no contact, and the lead goes by its phone with RECHECK_EMAIL",
       (old.action, old.route, old.contact) == ("send", "phone_or_visit", None) and old.company["e2e_tasks"] ==
       "task: CALL; checks: RECHECK_EMAIL; reasons: MISSING_RESULT:owner, EMAIL_CHECK_TOO_OLD")
    ck("F6(a): the older day counts when Hunter had made the check itself before our call", lambda: [
        on(d, emails=contact(candidate("one@example.com", verifier={**answered(), "verified_on": "2026-12-15"}))).route
        for d in ("2027-01-14", "2027-01-15")] == ["email_ready", "phone_or_visit"])
    ck("F6(e): with a street address only it becomes a visit", lambda: on("2027-01-20", phone=None).company["e2e_tasks"].startswith(
        "task: VISIT;"))
    ck("F6(e): with neither phone nor address it is not sent", lambda: (lambda r: (r.action, r.reason, r.company, r.contact))(
        on("2027-01-20", phone=None, address=None)) == ("none", "NO_LONGER_READY", None, None))
    ck("F6(e), E7: an address that the shop's own site contradicts does not count", lambda: on(
        "2027-01-20", phone=None, differs=True).reason == "NO_LONGER_READY")
    ck("F6(b): the lead's own route of the sync day and that day are in the answer, for the sync to store",
       (old.route, old.sync_day) == ("phone_or_visit", "2027-01-20"))
    early = refused(lambda: one(lead(inv(1)), datetime.date(2027, 1, 1)))
    ck("F6(a): a sync day before the route day is refused, the route day itself is not", early
       and one(lead(inv(1)), ROUTED).action == "send")
    better = stored(lead(inv(1), emails=mail("one@example.com")))[0]
    better["route"] = better["routed"]["route"] = "phone_or_visit"
    ck("F6(a): the sync day never gives email-ready: a stored phone_or_visit whose facts say more is refused",
       refused(lambda: plan([better])))
    held = stored(lead(inv(1), emails=mail("one@example.com")))[0]
    held["route"] = held["routed"]["route"] = "needs_review"
    ck("F6(a): a stored needs_review stays one, whatever its facts say", plan([held]).not_sent == {"NEEDS_REVIEW": 1})

    # ---- F6(c): opted out since the route was set
    gone = one(lead(inv(1), emails=mail("one@example.com")), claimed={"one@example.com"})
    ck("F6(c): an opted-out address is not sent, and the lead goes by its phone with EMAIL_CLAIMED and no check that points to "
       "the address", (gone.route, gone.contact) == ("phone_or_visit", None) and gone.company["e2e_tasks"] ==
       "task: CALL; checks: none; reasons: MISSING_RESULT:owner, EMAIL_CLAIMED")
    ck("F6(c): it is matched in any case and with blanks around it", lambda: one(
        lead(inv(1), emails=mail("one@example.com")), claimed=[" One@Example.com "]).contact is None)
    ck("F6(c), (e): with no phone and no address the lead is not sent", lambda: one(
        lead(inv(1), emails=mail("one@example.com"), phone=None, address=None), claimed={"one@example.com"}).action == "none")
    ck("F6(c): an opted-out address that was held asks for no look at it", lambda: one(lead(inv(1), emails=contact(
        candidate("one@example.com", status="held", reason="other_domain"))), claimed={"one@example.com"}).company["e2e_tasks"]
        == "task: CALL; checks: none; reasons: MISSING_RESULT:owner, EMAIL_HELD, EMAIL_CLAIMED")
    ck("F6(c): an opted-out alternate changes nothing for the delivered address", lambda: one(lead(inv(1), emails=contact(
        candidate("one@example.com", verifier=answered()), candidate("alt@example.com", status="alternate"))),
        claimed={"alt@example.com"}).contact is not None)
    both = plan(BATCH, OPTED_OUT | {"shared@example.com"}, full.companies, full.contacts)
    ck("F6(c): an address of two shops that opts out is gone for both, and its contact in HubSpot is to be deleted",
       both.delete_contacts == (key_of("shared@example.com"),) and key_of("shared@example.com") not in both.contacts
       and {inv(10), inv(11)} <= set(both.companies) and "shared@example.com" not in text(both))
    ck("F6(c): a contact in HubSpot is deleted also when its lead is not in this run", lambda: plan(
        BATCH[:1], {"far@example.com"}, (), [key_of("far@example.com")]).delete_contacts == (key_of("far@example.com"),))
    ck("F6(c): an opted-out address that is not in HubSpot asks for no deletion", full.delete_contacts == ())
    late = plan(stored(lead(inv(1), emails=mail("one@example.com", day="2026-12-20"))), (), [inv(1)], [key_of("one@example.com")])
    ck("F6(d): a contact in HubSpot whose check got too old is not sent again, not deleted, and counted", (
        late.contacts, late.delete_contacts, late.contacts_not_renewed) == ({}, (), 1) and full.contacts_not_renewed == 0)

    # ---- F7: duplicates
    def group(**kinds):
        """One fully confirmed group. kinds: letter -> 'E' email_ready, 'P' phone, 'V' none left without an address, 'R' needs_review,
        'N' not_qualified, 'O' email_ready on ROUTED and nothing on SYNC."""
        made = []
        for x, kind in kinds.items():
            address = f"{x}@example.com"
            made.append(lead(f"ovt:{x}", group="g", shows=["48 Felspramont Ave"], **{
                "E": {"emails": mail(address)}, "P": {}, "R": {"fit": "unsure"}, "N": {"fit": "not_qualified"},
                "O": {"emails": mail(address, day="2026-12-20"), "phone": None, "address": None},
                "L": {"emails": mail(address, day="2026-12-20")}}[kind]))
        return stored(*made)
    ck("F7(a): email_ready before phone_or_visit", sent(plan(group(a="P", b="E"))) == ["b"])
    ck("F7(a): then the lower key", sent(plan(group(a="P", b="P"))) == ["a"])
    ck("F7(a), F6: the choice is made on the routes of the sync day", sent(plan(group(a="L", b="E"))) == ["b"]
       and sent(plan(group(a="O", b="P"))) == ["b"])
    ck("F7(a): under E10(c) neither is sent, and the one that could be is counted", (
        lambda q: sent(q) == [] and q.not_sent == {"PAIR_NOT_QUALIFIED": 1, "NOT_A_FIT": 1})(plan(group(a="E", b="N"))))
    ck("F7(b): the record in HubSpot stays the one when E10(b) would now choose the other", (
        lambda q: sent(q) == ["b"] and q.not_sent == {"DUPLICATE": 1} and not q.withdrawn)(
            plan(group(a="E", b="P"), companies=["ovt:b"])))
    ck("F7(b): also when it may no longer be sent itself: it is withdrawn and the other is not sent in its place", (
        lambda q: sent(q) == [] and q.not_sent == {"NO_LONGER_READY": 1, "PAIR_ALREADY_SENT": 1} and list(q.withdrawn) == ["ovt:a"])(
            plan(group(a="O", b="P"), companies=["ovt:a"])))
    ck("F7(e): under E10(c) the record in HubSpot is withdrawn too", (
        lambda q: sent(q) == [] and list(q.withdrawn) == ["ovt:a"])(plan(group(a="E", b="N"), companies=["ovt:a"])))
    ck("F7(c): an unconfirmed pair: two companies, each with CHECK_DUPLICATE last", all(
        full.companies[inv(n)]["e2e_tasks"].startswith("task: CALL; checks: CHECK_DUPLICATE;") for n in (8, 9)))
    alone = stored(lead(inv(1), emails=mail("one@example.com"), group="g"))
    ck("F7(c), E16(6): a partner outside the run: sent, with CHECK_DUPLICATE after the lead's own checks", (
        lambda q: "checks: CONFIRM_EMAIL_OWNER, CHECK_DUPLICATE;" in q.companies[inv(1)]["e2e_tasks"])(
            plan(alone, members={"g": [inv(1), "ovt:zq"]})))
    ck("F7(c): a lead of no group gets no CHECK_DUPLICATE", "CHECK_DUPLICATE" not in full.companies[inv(1)]["e2e_tasks"])
    ck("F7: no partner's key is in a company's fields (codes only)", lambda: "ovt:zq" not in text(
        plan(alone, members={"g": [inv(1), "ovt:zq"]})))
    twice = plan(group(a="P", b="E"), companies=["ovt:a", "ovt:b"])
    ck("F7(d): a pair confirmed after both were sent is counted once; nothing is deleted or merged",
       twice.late_pairs == 1 and twice.delete_contacts == () and full.late_pairs == 0)
    ck("F7(d), (e), F2: of such a pair E10(b) picks the one that goes on, and the other is withdrawn",
       sent(twice) == ["b"] and list(twice.withdrawn) == ["ovt:a"])
    ck("F7(e): a withdrawn company: its route becomes 'withdrawn' and no other field is touched", twice.withdrawn == {
        "ovt:a": {"e2e_lead_key": "ovt:a", "e2e_route": "withdrawn"}})
    back = plan(stored(lead(inv(1), fit="unsure")), companies=[inv(1)])
    ck("F7(e): a sent lead that is on needs_review in a later run is withdrawn", list(back.withdrawn) == [inv(1)]
       and not back.companies and {x.lead_key: x.action for x in back.leads} == {inv(1): "withdraw"})
    ck("F7(e): a lead that was never sent is not withdrawn", not plan(stored(lead(inv(1), fit="unsure"))).withdrawn)
    ck("F7(e): a company in HubSpot that this run does not hold is left alone", lambda: (
        lambda q: not q.withdrawn and "zqother" not in text(q))(plan(BATCH[:1], companies=["ovt:zqother"])))
    change = plan([*BATCH[:2], *stored(lead(inv(3), fit="unsure")), *BATCH[3:]], OPTED_OUT, [inv(3)])
    actions = [x.action for x in change.leads]
    ck("F2: every lead has one action, and send, withdraw and none add up", (
        len(actions), actions.count("send"), actions.count("withdraw"), actions.count("none")) == (20, 14, 1, 5)
        and len(change.companies) == 14 and list(change.withdrawn) == [inv(3)] and sum(change.not_sent.values()) == 6)

    # ---- F7 over every group of three
    broken, seen = [], 0
    for kinds in itertools.product("EPRNO", repeat=3):
        for n in range(4):
            for edges in itertools.combinations(("ab", "ac", "bc"), n):
                streets = dict(zip(("ab", "ac", "bc"), ("12 Vunderqua St", "48 Felspramont Ave", "977 Trasmolle Rd")))
                states = group(**dict(zip("abc", kinds)))
                for s, x in zip(states, "abc"):
                    s["qualify"]["evidence"] = [quote(streets[e]) for e in edges if x in e]
                fresh = plan(states)
                marks = duplicate_rules.mark_run([duplicate_rules.to_record(s, r.route) for s, r in zip(states, fresh.leads)],
                                                 members_of(states))
                if set(fresh.companies) != {k for k, m in marks.items() if m.delivered}:
                    broken.append(("E10", kinds, edges))
                for before in itertools.chain.from_iterable(itertools.combinations("abc", i) for i in range(4)):
                    seen += 1
                    have = {f"ovt:{x}" for x in before}
                    q = plan(states, companies=have)
                    there = have | set(q.companies)
                    for x, y in edges:
                        pair = {f"ovt:{x}", f"ovt:{y}"}
                        if (pair <= there and not pair <= have) or pair <= set(q.companies):
                            broken.append(("pair", kinds, edges, before))
                    if set(q.withdrawn) != have - set(q.companies) or (q.late_pairs != sum(
                            {f"ovt:{x}", f"ovt:{y}"} <= have for x, y in edges)):
                        broken.append(("withdrawn", kinds, edges, before))
    ck(f"F7: over {seen} groups of three with every history: with nothing in HubSpot the sync sends what E10 delivers, a confirmed "
       f"pair never gets a second company, and every record that is in HubSpot and not sent is withdrawn ({len(broken)} broken)",
       seen == 8000 and not broken)

    # ---- the form of the answers
    shown = repr(full) + repr(full.leads[0]) + str(old)
    ck("no name, address or email is in the text form of a plan or a lead", "email_ready" in shown
       and not any(w in shown.lower() for w in (*COINED, "@", "555", key_of("one@example.com"))))
    ck("a plan can be stored as it is", lambda: json.loads(json.dumps([full.companies, full.contacts, full.links])) and all(
        isinstance(v, str) and v for c in (*full.companies.values(), *full.contacts.values()) for v in c.values()))
    ck("a lead's answer cannot be changed afterwards", dataclasses.is_dataclass(full) and full.__dataclass_params__.frozen
       and full.leads[0].__dataclass_params__.frozen)
    return out


def report(label, fn):
    res, _, exc = off.captured(fn)
    check(f"{label} ran to the end{f' ({type(exc).__name__})' if exc else ''}", exc is None)
    for name, ok in res or []:
        check(name, ok)
    return res


SCENARIOS = report("scenarios", lambda: scenarios(sync_rules))
check("F-G6: the planted case ran (F-G6 fails when it did not)",
      sum(label.startswith("F-G6") and ok for label, ok in SCENARIOS or []) == 5)

# ============================================================================================= the module itself
SOURCE = open(os.path.join(SRC, "sync_rules.py"), encoding="utf-8").read()
TREE = ast.parse(SOURCE)
imported = {a.name for n in ast.walk(TREE) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(TREE) if isinstance(n, ast.ImportFrom)}
check("F1: the module imports only data types, text helpers and the rules; nothing of eval/",
      imported <= {"collections", "dataclasses", "datetime", "hashlib", "json", "re", "urllib.parse", "duplicate_rules", "e2e_db",
                   "route_rules"})
used = {n.attr for n in ast.walk(TREE) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(TREE) if isinstance(n, ast.Name)}
check("F1: no clock, file, request, environment or database is used", not used & {
    "today", "now", "utcnow", "time", "open", "environ", "getenv", "connect", "open_db", "transaction", "print", "requests", "argv",
    "globals", "setattr", "__import__"})
named = [n for n in ast.walk(TREE) if isinstance(n, ast.Name) and n.id == "INVENTED_LEADS"]
literal = [n.value for n in TREE.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "INVENTED_LEADS" for t in n.targets)]
check("F11(b): the list is written once, as a literal, and otherwise only asked", len(literal) == 1
      and all(isinstance(e, ast.Constant) for e in literal[0].args[0].elts)
      and sum(isinstance(n.ctx, ast.Store) for n in named) == 1 and len(named) == 2)

# ========================================================================================================== mutations
MUTATIONS = [
    ("every lead may have a contact", "invented = lead_key in INVENTED_LEADS", "invented = True", "F-G6: its company is in the plan"),
    ("the note is left out", 'if route == EMAIL_READY and not invented', "if False", "F11(b): its description carries"),
    ("the stored route is used", "route_rules.system_facts({**state, \"contact\": contact}, sync_day)",
     "route_rules.system_facts({**state, \"contact\": contact}, _dt.date.fromisoformat(routed[\"route_day\"]))", "F6(a), (d), (e)"),
    ("opt-outs are not looked at", '_without_claimed(state["contact"], _normal(claimed))', 'state["contact"]', "F6(c): an opted-out address is not sent"),
    ("no field is checked for evidence", "not e2e_db.field_evidence_ok(field)", "False", "F4(b), F-G7: a field whose value"),
    ("every source is good", 'field["source"] not in allowed', "False", "F4(b), (c): a value from google_place_id"),
    ("a second record is sent", "any(k in sent_before for k in partners)", "False", "F7(b): also when it may no longer"),
    ("the record in HubSpot does not come first", "(r.lead_key not in sent_before, ", "(", "F7(b): the record in HubSpot stays"),
    ("E10(c) stops nothing", "any(by_key[k].not_qualified for k in partners)", "False", "F7(a): under E10(c)"),
    ("any license will do", "if not release or not names or any(n not in LICENSES for n in names)", "if not names",
     "F4: with an unknown license"),
    ("option C leads are sent", 'if state["source"] != "overture"', "if False", "F4(c), F11(a), (c): a lead from option_c"),
]


def copy_of(source, name):
    m = types.ModuleType(name)
    m.__file__ = sync_rules.__file__
    sys.modules[name] = m                         # dataclasses look their module up by name
    exec(compile(source, name, "exec"), m.__dict__)
    return m


def mutations():
    out = [("mutation control: an unchanged copy gives the same results", scenarios(copy_of(SOURCE, "sr_copy")) == SCENARIOS)]
    for i, (name, old, new, want) in enumerate(MUTATIONS):
        n = SOURCE.count(old)
        failed = [label for label, ok in scenarios(copy_of(SOURCE.replace(old, new), f"sr_m{i}")) if not ok] if n == 1 else []
        out.append((f"mutation '{name}': one place to change ({n}), caught by its named scenario ({len(failed)} fail)",
                    any(label.startswith(want) for label in failed)))
    return out


report("mutations", mutations)
# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 2 and not any(w in _all for w in (*COINED, "@example")) and not re.search(r"ovt:\w|gpl:\w", _all))
sys.exit(check.finish())
