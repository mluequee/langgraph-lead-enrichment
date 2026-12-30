"""Free checks for phase 4 part 3: src/contact_rules.py and src/mail_lookup.py (protocol Appendix D, D4 to D6 and D8).

    python eval/test_contact_rules.py

Offline. e2e_offline is imported first (dummy keys, network guard). Mail servers are answered by a fake: no DNS request is
made. Fixtures are invented: coined words, coined .com domains. No label sheet, record sheet or shop page was used to write
them. Output is check names and counts only.
"""
import os
import re
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import dns.exception                              # noqa: E402
import dns.resolver                               # noqa: E402
import contact_rules                              # noqa: E402
import mail_lookup                                # noqa: E402
import page_fetch                                 # noqa: E402
import source_match                               # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

DNS_ASKED = []


def _no_dns(*a, **k):
    DNS_ASKED.append(1)
    raise off.NetworkBlocked("dns blocked")


dns.resolver.Resolver.resolve = _no_dns           # a real question would leave by UDP, which the socket guard does not see
OWN = "velbrandt.com"
OWNER = {"first": "Cuthrane", "last": "Wexcombe", "goes_by": "Jess"}
COINED = ("ormsquith", "velbrandt", "cuthrane", "jessamund", "wexcombe")
YES = lambda domain: "yes"                        # noqa: E731


# D8: a notice is about the page's own addresses. The first of each group are Marvin's, the rest are invented here.
NOTICES = (
    "The email addresses on this site may not be collected or shared.",
    "Harvesting email addresses from this website is prohibited.",
    "Do not add our email address to any mailing list.",
    "You may not collect or distribute addresses shown on this page without our permission.",
    # ---- invented
    "We will not give, sell, or otherwise transfer addresses maintained by this website to any other party.",
    "Email addresses on this site may not be collected.",
    "Do not harvest the email addresses shown here",
    "Hours\nNo one may sell or rent our address list\nCall us",
    "Our emails must not be scraped",
    "No harvesting of email addresses.",
    "Unauthorized collection of the addresses listed here is forbidden.",
    "Our contact emails are for customers only. They may not be copied or sold.",
    "You may not copy information from this page, including email addresses.",
    "Our email address\nmay not be shared with third parties.",
    "If you collect our email addresses without permission, we will take action.",
    "You may not use your software to collect our email addresses.",
    "Our email address may not be used for marketing.",
    "We never share email addresses.",             # whose? ambiguous, so a notice
)
NOT_NOTICES = (
    "Don't hesitate to email us or give us a call.",
    "We will never share your email.",
    "We do not sell or share your email address with anyone.",
    "Can't make it? Email us and we'll give your spot to someone else.",
    "No walk-ins without an email. Gift cards cannot be sold or transferred.",
    # ---- invented
    "We never share your e-mail with anyone",
    "We will never sell your name, email address, or phone number.",
    "We never share our customers' email addresses.",
    "Don't forget to share our email address with a friend.",
    "We do not collect email addresses.",
    "If you can't call, we will share our address by text.",
    "This email address is being protected from spambots. You need JavaScript enabled to view it.",
    "You cannot book without an email address, and deposits are never transferred.",
    "We don't give discounts by email, so check our address before you come.",
    "We will not add you to any mailing list.",
    "Email us to book. We share cuts on Instagram.",
    "Do not miss our sale. Email info@velbrandt.com",
    "We sell gift cards. Never wait again.",
    "Share this page by email",
    "No appointment needed\nOur address: 12 Orm Rd",
    "",
)

HOSTILE = [x + " not" for x in ("share " + "a " * 15000 + "email", "our address " * 3000, "your, " * 6000, "if " * 10000,
                                "email addresses " * 2500, "copy including " * 2500, "use our email used " * 1600,
                                "add us added " * 2500, "without a " * 3000, "without permission " * 1600, " " * 30000)]


def scenarios(cr):
    """[(label, ok)] for one copy of the module."""
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    def find(address, source="site", place="text", beside=False, notice=False, url="https://velbrandt.com/"):
        return cr.Find(address, source, place, url, "2026-12-30", f"see {address}", beside, notice)

    def one(address, own=OWN, mail=YES, owner=None):
        c = cr.decide([find(address)], own, owner, mail).candidates[0]
        return c.status, c.reason

    # ---- dropped (D4(a))
    ck("syntax: ordinary addresses pass", all(cr.syntax_ok(a) for a in (
        "info@velbrandt.com", "a.b+c_d-e@shop.velbrandt.co.uk", "O'Taz@velbrandt.com", "1@velbrandt.com")))
    ck("syntax: malformed addresses are dropped as bad_syntax", all(one(a) == ("dropped", "bad_syntax") for a in (
        "info@velbrandt", "info velbrandt.com", "a@b@velbrandt.com", ".info@velbrandt.com", "in..fo@velbrandt.com",
        "info.@velbrandt.com", "info@-velbrandt.com", "info@velbrandt-.com", "info@velbrandt.com.Call", "in fo@velbrandt.com",
        "x" * 65 + "@velbrandt.com", "info@" + "y" * 64 + ".com", "inf\u00f6@velbrandt.com", "@velbrandt.com", "info@")))
    ck("placeholder: template addresses are dropped", all(one(a) == ("dropped", "placeholder") for a in (
        "you@example.com", "name@yourdomain.com", "info@mysite.com", "Your.Email@gmail.com", "yourname@velbrandt.com",
        "john.doe@velbrandt.com", "email@email.com", "someone@mail.example.org")))
    ck("placeholder: real working words are not placeholders",
       all(one(a)[0] == "delivered" for a in ("email@velbrandt.com", "info@velbrandt.com", "contact@velbrandt.com",
                                                 "name.taz@velbrandt.com", "jess@email.com")))
    ck("designer or platform: dropped, subdomains included", all(one(a) == ("dropped", "designer_or_platform") for a in (
        "support@squarespace.com", "x@o1.ingest.sentry.io", "help@booksy.com", "a@mail.wix.com", "shop@getsquire.com")))
    ck("mail server: a definite no is dropped", one("info@velbrandt.com", mail=lambda d: "no") == ("dropped", "no_mail_server"))
    ck("mail server: a failed lookup is held for review, never dropped and never delivered",
       one("info@velbrandt.com", mail=lambda d: "failed") == ("held", "lookup_failed")
       and one("taz@gmail.com", mail=lambda d: "failed") == ("held", "lookup_failed")
       and cr.decide([find("info@velbrandt.com")], OWN, None, lambda d: "failed").delivered is None)
    try:
        one("info@velbrandt.com", mail=lambda d: "maybe")
        unknown = False
    except ValueError:
        unknown = True
    ck("mail server: an answer that is not one of the three is an error, not a pass", unknown)
    asked = []
    cr.decide([find("a@example.com"), find("b@wix.com"), find("bad@"), find("Info@VELBRANDT.com")], OWN, None,
              lambda d: asked.append(d) or "yes")
    ck("mail server: asked only for what the other checks let through, in lower case", asked == [OWN])

    # ---- held (D4(b))
    ck("domain: the shop's own domain and its subdomains pass",
       one("info@velbrandt.com") == one("info@mail.velbrandt.com") == ("delivered", ""))
    ck("domain: a webmail provider passes, regional mailboxes included",
       all(one(a) == ("delivered", "") for a in ("taz@gmail.com", "taz@GMAIL.com", "taz@carolina.rr.com", "taz@icloud.com")))
    ck("domain: any other domain is held", one("info@ormsquith.com") == ("held", "other_domain"))
    ck("domain: without a website of its own, only webmail passes",
       one("info@velbrandt.com", own=None) == ("held", "other_domain") and one("taz@gmail.com", own=None) == ("delivered", ""))
    ck("domain: a look-alike of the own domain or of a provider is held",
       one("info@myvelbrandt.com")[0] == one("info@velbrandt.com.co")[0] == one("taz@gmail.co")[0] == "held")
    ck("order: a definite no comes before the domain check, a failed lookup after it",
       one("info@ormsquith.com", mail=lambda d: "no") == ("dropped", "no_mail_server")
       and one("info@ormsquith.com", mail=lambda d: "failed") == ("held", "other_domain"))
    ck("own domain: a website of its own gives it, a platform page or no website does not",
       cr.own_domain("https://www.velbrandt.com/x") == cr.own_domain("velbrandt.com") == OWN
       and cr.own_domain("https://velbrandt.booksy.com") is None and cr.own_domain(None) is None and cr.own_domain("  ") is None)

    # ---- tag (D6)
    def tag(address, owner=OWNER, **k):
        return cr.decide([find(address, **k)], OWN, owner, YES).candidates[0].tag
    ck("tag: the owner's first, last or goes-by name as a word of the address",
       all(tag(a) == "owner" for a in ("cuthrane@velbrandt.com", "Wexcombe99@gmail.com", "jess.cuts@gmail.com", "hey-jess@gmail.com")))
    ck("tag: the usual joined forms of the name",
       all(tag(a) == "owner" for a in ("cuthranewexcombe@gmail.com", "cwexcombe@gmail.com", "wexcombec@gmail.com",
                                       "cuthranew@gmail.com", "wexcombecuthrane1@gmail.com", "thecuthranewexcombe@gmail.com")))
    ck("tag: info, booking and everything else is shop",
       all(tag(a) == "shop" for a in ("info@velbrandt.com", "booking@velbrandt.com", "velbrandt@gmail.com", "cw@gmail.com")))
    ck("tag: part of a longer word is not the name",
       tag("jessamundcuts@gmail.com") == "shop" and tag("marketing@velbrandt.com", {"first": "Mark", "last": None}) == "shop"
       and tag("billing@velbrandt.com", {"first": "Bill", "last": "Orm"}) == "shop")
    ck("tag: the name in the domain alone is not enough", tag("info@wexcombe.com") == "shop")
    ck("tag: accents, apostrophes, hyphens and capitals do not matter",
       tag("oceallaigh@gmail.com", {"first": "S\u00e9", "last": "O'C\u00e9allaigh"}) == "owner"
       and tag("orm@gmail.com", {"first": "Taz", "last": "Orm-Squith"}) == "owner")
    ck("tag: no owner name held, only shop",
       all(tag("cuthrane@velbrandt.com", o) == "shop" for o in (None, {}, {"first": None, "last": None}, {"first": "", "last": " "})))
    ck("tag: shown beside the name on the page makes it owner, in any of its places",
       tag("info@velbrandt.com", beside=True) == "owner"
       and cr.decide([find("info@velbrandt.com"), find("INFO@velbrandt.com", beside=True)], OWN, OWNER, YES).candidates[0].tag == "owner")

    def beside(text, owner=OWNER, address="info@velbrandt.com"):
        return cr.beside_owner(text, text.index(address), len(address), owner)
    ck("beside: the full name on the same line, or on the line right before or after",
       beside("Cuthrane Wexcombe, owner: info@velbrandt.com") and beside("Cuthrane Wexcombe\ninfo@velbrandt.com")
       and beside("info@velbrandt.com\nCUTHRANE T. WEXCOMBE") and beside("Jess Wexcombe info@velbrandt.com"))
    ck("beside: two lines away, over 100 characters away, or only half of a full name is not beside",
       not beside("Cuthrane Wexcombe\nBarber\ninfo@velbrandt.com") and not beside("Cuthrane Wexcombe " + "z " * 60 + "info@velbrandt.com")
       and not beside("Cuthrane info@velbrandt.com") and not beside("Wexcombe info@velbrandt.com"))
    ck("beside: whole words only, and the address itself is not the name",
       not beside("Cuthranes Wexcombes info@velbrandt.com")
       and not beside("cuthrane.wexcombe@velbrandt.com", address="cuthrane.wexcombe@velbrandt.com"))
    ck("beside: a saved name with one part is looked for as that word", beside("Ask Cuthrane: info@velbrandt.com", {"first": "Cuthrane", "last": None})
       and not beside("Ask us: info@velbrandt.com", {"first": "Cuthrane", "last": None}))
    ck("beside: no name held is never beside", not beside("info@velbrandt.com", None) and not beside("info@velbrandt.com", {"first": "", "last": None}))

    # ---- delivery (D5)
    def run(*finds, own=OWN, owner=OWNER, mail=YES):
        return cr.decide(list(finds), own, owner, mail)
    gm, info, boss, else_ = "velbrandt@gmail.com", "info@velbrandt.com", "cuthrane@gmail.com", "hi@ormsquith.com"
    d = run(find(gm), find(info), find(boss), find(else_))
    ck("delivery: within the site an owner address goes first, then the own domain, then reading order",
       d.delivered.address == boss and run(find(gm), find(info)).delivered.address == info
       and run(find(gm), find("second@gmail.com")).delivered.address == gm)
    ck("delivery: one address is delivered, the other good ones are alternates in delivery order, the rest keep their reason",
       [(c.address, c.status) for c in d.candidates] == [(boss, "delivered"), (info, "alternate"), (gm, "alternate"), (else_, "held")])
    ck("delivery: a site address goes before an Overture address, whatever its tag",
       run(find(boss, "overture", "field"), find(gm)).delivered.address == gm)
    ck("delivery: Overture's own order decides among its addresses",
       run(find(gm, "overture", "field"), find(boss, "overture", "field")).delivered.address == gm)
    ck("delivery: an Overture address is delivered when the site gives none that passes",
       run(find(gm, "overture", "field")).delivered.address == gm
       and run(find(else_), find(gm, "overture", "field")).delivered.address == gm)
    ck("delivery: nothing passes, nothing is delivered", run().delivered is None and run(find(else_), find("bad@")).delivered is None)
    d = run(find("Info@velbrandt.com", place="mailto"), find(info, place="text", url="https://velbrandt.com/contact"),
            find("INFO@velbrandt.com", "overture", "field"))
    ck("delivery: one address in several places is one candidate, compared in lower case, with all its sources",
       len(d.candidates) == 1 and d.delivered.sources == ("site", "overture") and d.delivered.source == "site")
    ck("evidence: the page's own words are preferred to an excerpt written by the code",
       d.delivered.evidence.place == "text" and d.delivered.evidence.address == info and d.delivered.address == info)

    # ---- conflict (D5)
    ov = lambda a: find(a, "overture", "field")                  # noqa: E731
    ck("conflict: the site and Overture give different addresses", run(find(info), ov(gm)).conflict)
    ck("conflict: the same address, or one source only, is none",
       not run(find(info), ov(info.upper())).conflict and not run(find(info)).conflict and not run(ov(gm)).conflict)
    ck("conflict: the delivered address must be the one both give",
       run(find(info), find(gm), ov(gm)).conflict and not run(find(info), find(gm), ov(info), ov(gm)).conflict)
    ck("conflict: a held address still counts as given, a dropped one does not",
       run(find(info), ov(else_)).conflict and run(find(else_), ov(gm)).conflict
       and not run(find(info), ov("bad@")).conflict and not run(find(info), ov("you@example.com")).conflict)

    # ---- the notice of D8, and what blocks email-ready before the verifier
    for text in NOTICES:
        ck(f"notice: {text!r}", cr.has_notice(text))
    for text in NOT_NOTICES:
        ck(f"not a notice: {text!r}", not cr.has_notice(text))
    start = time.process_time()
    for text in HOSTILE:
        cr.has_notice(text)
    ck("notice: a page built to be slow to read is read in seconds", time.process_time() - start < 10)
    ck("ready: conflict, notice and a missing check each block; nothing is ready before the verifier has run",
       cr.ready_blockers(run(find(info))) == ["not_verified"]
       and cr.ready_blockers(run(find(info), ov(gm))) == ["conflict", "not_verified"]
       and cr.ready_blockers(run(find(info, notice=True))) == ["notice", "not_verified"]
       and cr.ready_blockers(run()) == ["nothing_delivered"])
    ck("ready: a notice on any page that shows the address blocks",
       cr.ready_blockers(run(find(info), find(info, notice=True))) == ["notice", "not_verified"])
    return out


SCENARIOS, _text, _exc = off.captured(lambda: scenarios(contact_rules))
check(f"scenarios ran to the end{f' ({type(_exc).__name__})' if _exc else ''}", _exc is None)
for _label, _ok in SCENARIOS or []:
    check(_label, _ok)

# ================================================================================ the lists
LISTS = {n: getattr(contact_rules, n) for n in ("WEBMAIL_DOMAINS", "PLACEHOLDER_DOMAINS", "DESIGNER_DOMAINS", "PLATFORM_DOMAINS")}
check("lists: every entry is a lower-case root domain, so subdomains are caught",
      all(source_match.registered_domain("x." + d) == d for s in LISTS.values() for d in s))
check("lists: no domain is on two lists", sum(map(len, LISTS.values())) == len(frozenset().union(*LISTS.values())))
check("lists: every platform C1 does not read is a platform here, by reference to the committed lists",
      contact_rules.NO_SHOP_DOMAINS >= (source_match.SHARED_PLATFORMS | page_fetch.NOT_READ_DOMAINS)
      and not contact_rules.WEBMAIL_DOMAINS & contact_rules.NO_SHOP_DOMAINS)


# ================================================================================ the mail-server lookup
class FakeResolver:
    """answers: (name, type) -> list of records, or an exception to raise. Anything else has no such record."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def resolve(self, name, rdtype, lifetime=None, search=None):
        self.asked.append((str(name), rdtype, lifetime, search))
        a = self.answers.get(rdtype, dns.resolver.NoAnswer)
        if isinstance(a, type) or isinstance(a, Exception):
            raise a
        return a


def mx(host):
    return types.SimpleNamespace(exchange=types.SimpleNamespace(to_text=lambda: host))


def lookups():
    out = []

    def ask(answers, **k):
        r = FakeResolver(answers)
        return mail_lookup.MailLookup(r, **k)("velbrandt.com"), r
    NX, NA = dns.resolver.NXDOMAIN, dns.resolver.NoAnswer
    out.append(("lookup: a mail server is yes", ask({"MX": [mx("mx1.velbrandt.com.")]})[0] == "yes"))
    out.append(("lookup: a domain that does not exist is a definite no", ask({"MX": NX})[0] == "no"))
    out.append(("lookup: a null MX record (the domain says it takes no mail) is a definite no", ask({"MX": [mx(".")]})[0] == "no"))
    out.append(("lookup: no mail record but an address record is yes (RFC 5321 5.1)",
                ask({"A": ["192.0.2.1"]})[0] == ask({"AAAA": ["2001:db8::1"]})[0] == "yes"))
    out.append(("lookup: neither a mail nor an address record is a definite no", ask({"MX": NA, "A": NA, "AAAA": NA})[0] == "no"))
    fails = [dns.resolver.NoNameservers(), dns.resolver.LifetimeTimeout(timeout=5, errors=[]), dns.exception.Timeout(),
             dns.resolver.YXDOMAIN(), dns.exception.FormError(), dns.exception.DNSException(), OSError(), TimeoutError(), ConnectionError()]
    out.append((f"lookup: {len(fails)} kinds of failure are failed, never no", all(ask({"MX": e})[0] == "failed" for e in fails)))
    out.append(("lookup: a failure on the second question is failed too, unless the other address record answers",
                ask({"A": fails[0]})[0] == ask({"A": NA, "AAAA": fails[1]})[0] == "failed"
                and ask({"A": fails[0], "AAAA": ["2001:db8::1"]})[0] == "yes"))
    got, r = ask({"MX": [mx("mx.")]})
    out.append(("lookup: asks for the full name with a time limit and never appends a local search domain",
                r.asked == [("velbrandt.com.", "MX", mail_lookup.LOOKUP_S, False)]))
    r = FakeResolver({"MX": NX})
    m = mail_lookup.MailLookup(r)
    out.append(("lookup: a definite answer is asked once per domain", [m("velbrandt.com"), m("velbrandt.com")] == ["no", "no"] and len(r.asked) == 1))
    now = [0.0]
    r = FakeResolver({"MX": [mx("mx.")]})
    m = mail_lookup.MailLookup(r, budget_s=10.0, clock=lambda: now[0])
    first = m("velbrandt.com")
    now[0] = 8.0
    second = m("ormsquith.com")
    now[0] = 10.0
    out.append(("lookup: with the time used up nothing is asked and the answer is failed; known answers stay",
                [first, second, m("wexcombe.com"), m("velbrandt.com")] == ["yes", "yes", "failed", "yes"]
                and [a[2] for a in r.asked] == [mail_lookup.LOOKUP_S, 2.0]))

    def no_config():
        raise dns.resolver.NoResolverConfiguration
    out.append(("lookup: a computer with no name server set up gives failed, not an exception",
                mail_lookup.MailLookup(make_resolver=no_config)("velbrandt.com") == "failed"))
    return out


_res, _text, _exc = off.captured(lookups)
check(f"lookups ran to the end{f' ({type(_exc).__name__})' if _exc else ''}", _exc is None)
for _label, _ok in _res or []:
    check(_label, _ok)

# ================================================================================ mutation checks
with open(contact_rules.__file__, encoding="utf-8") as f:
    SOURCE = f.read()
MUTATIONS = [   # (name, old, new, a scenario label that must change)
    ("a failed lookup passes", 'if answer == "failed":', "if False:", "mail server: a failed lookup"),
    ("a failed lookup drops", 'return "held", "lookup_failed"', 'return "dropped", "lookup_failed"', "mail server: a failed lookup"),
    ("other domains pass", 'return "held", "other_domain"', 'return "deliverable", ""', "domain: any other domain"),
    ("Overture first", "0 if c.source == SITE else 1", "0 if c.source != SITE else 1", "delivery: a site address goes before"),
    ("conflict ignored", "conflict = bool(site and overture)", "conflict = False", "conflict: the site and Overture"),
    ("notice ignored", "any(f.notice for f in d.delivered.finds)", "False", "ready: conflict, notice"),
]


def copy_of(source, name):
    m = types.ModuleType(name)
    m.__file__ = contact_rules.__file__
    sys.modules[name] = m                         # dataclasses look their module up by name
    exec(compile(source, name, "exec"), m.__dict__)
    return m


def mutations():
    out = [("mutation control: an unchanged copy gives the same results", scenarios(copy_of(SOURCE, "cr_copy")) == SCENARIOS)]
    for i, (name, old, new, want) in enumerate(MUTATIONS):
        n = SOURCE.count(old)
        failed = [label for label, ok in scenarios(copy_of(SOURCE.replace(old, new), f"cr_m{i}")) if not ok] if n == 1 else []
        out.append((f"mutation '{name}': one place to change ({n}), caught by its named scenario ({len(failed)} fail)",
                    any(label.startswith(want) for label in failed)))
    return out


_res, _text, _exc = off.captured(mutations)
check(f"mutations ran to the end{f' ({type(_exc).__name__})' if _exc else ''}", _exc is None)
for _label, _ok in _res or []:
    check(_label, _ok)

check("dns: no real question was asked in this file", DNS_ASKED == [])
# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 3 and not any(w in _all for w in COINED) and not re.search(r"\S@\S+\.com", _all))
sys.exit(check.finish())
