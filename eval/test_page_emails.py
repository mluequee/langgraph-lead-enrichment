"""Free checks for phase 4 part 2: the email addresses src/page_fetch.py collects (protocol Appendix D: D2(a), D3 and D4).

    python eval/test_page_emails.py

Offline. e2e_offline is imported first (dummy keys, network guard). Pages come from a fake transport and names resolve
through a fake resolver. Fixtures are invented: coined words (git grep: 0 tracked files before this one), coined .com
domains. No label sheet, record sheet or shop page was used to write them. Output is check names and counts only.

Two parts:
1. what is collected, what is counted as hidden, and what is left out;
2. qualify sees what it saw before: the reader as committed at BEFORE and the reader in the working tree read the same
   invented sites, and every request, outcome, text, hash, link and model message must be equal. A later change to page
   text that is meant (by amendment) moves BEFORE.
"""
import json
import os
import random
import re
import subprocess
import sys
import time
import types
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import page_fetch                                 # noqa: E402
import qualify_model                              # noqa: E402
import qualify_rules                              # noqa: E402

BEFORE = "95708270a220861eec95056bc971735b21db2549"      # e2e-appendix-d: the last commit before the reader collected emails

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

TODAY = "2026-12-30"
SHOP = "Vrundelka"
SITE = "https://vrundelka.com"
HOME = SITE + "/"
INFO, OWNER, THIRD = "info@vrundelka.com", "Tazqueno@vrundelka.com", "plimsorra@ogdelvine.com"
PHONE = "(704) 555-0163"
COINED = ("vrundelka", "tazqueno", "plimsorra", "ogdelvine")


def refs(s):
    """s written in character references, as a page does to hide an address from automated readers."""
    return "".join(f"&#{ord(c)};" for c in s)


def html(body, title=SHOP, head=""):
    return f"<html><head><title>{title}</title>{head}</head><body>{body}</body></html>"


def ld(node):
    return f'<script type="application/ld+json">{json.dumps(node)}</script>'


def read_site(pf, pages, website=HOME):
    """(SiteRead, the requests made). pages: path -> html or (status, html)."""
    calls = []

    def transport(url, timeout):
        calls.append(url)
        page = pages.get(url.removeprefix(SITE), (404, ""))
        status, body = page if isinstance(page, tuple) else (200, page)
        return pf.RawResponse(status, url, body.encode("utf-8", "replace"), None)
    site = pf.read_site(website, TODAY, transport, clock=lambda: 0.0,
                        resolve=lambda host, port, *a, **k: [(2, 1, 6, "", ("93.184.216.34", port or 0))])
    return site, calls


# ================================================================================ 1. what is collected
def scenarios(pf):
    """[(label, ok)] for one copy of the module."""
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    def ex(body, head=""):
        return pf.extract_text(html(body, head=head).encode("utf-8", "replace"), HOME)

    def got(body, head=""):
        return [(e.address, e.place) for e in ex(body, head).emails]

    def hidden(body, head=""):
        p = ex(body, head)
        return [e.address for e in p.emails], p.hidden_emails

    # ---- the three places (D4)
    ck("text: an address in the visible text is collected as published",
       got(f"<p>Write to {OWNER} today</p>") == [(OWNER, "text")])
    ck("text: punctuation around an address is not part of it",
       all(got(f"<p>{a}{INFO}{b}</p>") == [(INFO, "text")] for a, b in
           (("Email:", "."), ("(", ")"), ("'", "'"), ("&lt;", "&gt;"), ("Email/", ","), ("", "!"), ("", " - call"), ('"', '"'))))
    ck("text: dots, plus, dash, underscore, ampersand and apostrophe stay in an address, never cut to a shorter one",
       all(got(f"<p>{a}</p>") == [(a, "text")] for a in
           ("taz.queno+cuts@vrundelka.com", "taz_queno-1@cuts.vrundelka.co.uk", "o'taz@vrundelka.com")))
    ck("text: what is not a whole address gives none, and no part of one",
       not any(got(f"<p>{s}</p>") for s in ("@vrundelka", "find @vrundelka.com", "info@vrundelka", "a@b@vrundelka.com",
                                            "x" * 80 + "@vrundelka.com", "Cuts @ 5", "info@ vrundelka.com")))
    ck("mailto: the address behind a link is collected when the page shows only a word",
       got(f'<a href="mailto:{INFO}">Email us</a>') == [(INFO, "mailto")])
    ck("mailto: scheme in any case, spaces, a query and a display name are handled",
       all(got(f'<a href="{h}">Mail</a>') == [(INFO, "mailto")] for h in
           (f"MAILTO:{INFO}", f" mailto: {INFO} ", f"mailto:{INFO}?subject=Hi&amp;cc={THIRD}", f"mailto:%20{INFO}",
            f"mailto:Shop &lt;{INFO}&gt;", f"mailto://{INFO}")))
    ck("mailto: two recipients are two addresses", got(f'<a href="mailto:{INFO},{THIRD}">Mail</a>')
       == [(INFO, "mailto"), (THIRD, "mailto")])
    ck("mailto: a malformed address is handed on as published, so that the free checks can count it",
       got('<a href="mailto:info@vrundelka">Mail</a>') == [("info@vrundelka", "mailto")])
    ck("mailto: empty, endless and non-address links do not raise and give none",
       not any(got(f'<a href="{h}">x</a>') for h in ("mailto:", "mailto: ", "mailto:?subject=Hi", "mailto:info", "mailto:%",
                                                     "mailto:%ff%00", "mailto:" + "a" * 5000 + "@vrundelka.com", "mailto:@", "")))
    shop = {"@type": "BarberShop", "name": SHOP, "email": INFO}
    ck("structured: the business's own email is collected, with or without mailto:",
       got("<p>Hi</p>", ld(shop)) == got("<p>Hi</p>", ld({**shop, "email": "mailto:" + INFO})) == [(INFO, "structured")])
    ck("structured: a contact point of the business counts, one or several",
       got("<p>Hi</p>", ld({"@graph": [{"@type": "BarberShop", "contactPoint": {"email": INFO}}]})) == [(INFO, "structured")]
       and got("<p>Hi</p>", ld({"@type": "HairSalon", "contactPoint": [{"email": [INFO]}, 7, None, {"email": THIRD}]}))
       == [(INFO, "structured"), (THIRD, "structured")])
    ck("structured: an email of anything else (a person, a site builder, a review) is left out",
       got("<p>Hi</p>", ld({"@graph": [{"@type": "Person", "email": THIRD}, {"@type": "WebSite", "email": THIRD},
                                      {"@type": "BarberShop", "review": {"author": {"email": THIRD}}}]})) == [])
    ck("structured: malformed values do not raise and give none",
       not any(got("<p>Hi</p>", h) for h in (ld({**shop, "email": {"a": 1}}), ld({**shop, "email": [None, 7, "none"]}),
                                             ld({**shop, "email": "", "contactPoint": "x"}), ld([1, None]),
                                             '<script type="application/ld+json">{"email":</script>')))

    # ---- order, repeats, evidence (D3, D5)
    page = ex(f'<p>First {THIRD}</p><a href="mailto:{INFO}">Email us</a><p>Then {OWNER} and again {OWNER.lower()}</p>',
              ld({**shop, "email": "z@vrundelka.com"}))
    ck("order: reading order across text and links; structured data, which nobody sees, comes last",
       [(e.address, e.place) for e in page.emails]
       == [(THIRD, "text"), (INFO, "mailto"), (OWNER, "text"), ("z@vrundelka.com", "structured")])
    ck("order: at is the place in the visible text, and None for structured data",
       page.visible[page.emails[0].at:].startswith(THIRD) and page.visible[page.emails[1].at:].startswith("Email us")
       and page.visible[page.emails[2].at:].startswith(OWNER) and page.emails[3].at is None)
    page = ex('<p>A&#8203;b  c\u00ad</p> <a href="mailto:%s"><img src=x></a><h2>\u200b Next</h2>' % INFO)
    ck("order: spaces and invisible characters do not shift the place of a link",
       page.visible[page.emails[0].at:] == "Next")
    ck("order: a link at the end of the page has the end of the text as its place",
       (lambda p: p.emails[0].at == len(p.visible))(ex(f'<p>Hi</p><a href="mailto:{INFO}"></a>')))
    ck("repeats: an address is given once per place, in any case; a link that shows its address gives both places",
       got(f'<a href="mailto:{INFO}">{INFO}</a><p>{INFO.upper()}</p><a href="mailto:{INFO.upper()}">x</a>')
       == [(INFO, "text"), (INFO, "mailto")])

    def emails_of(pages):
        return [[e for e in pf.page_emails(p)] for p in read_site(pf, pages)[0].pages]

    long_text = "Zz " * 400
    es = emails_of({"/": html(f'{long_text}{INFO} {long_text}<a href="mailto:{THIRD}">{long_text}</a>', head=ld(shop))})[0]
    ck("evidence: every address stands in its own source text, which is short",
       len(es) == 3 and all(e.address in e.source_text and len(e.source_text) <= 400 for e in es))
    ck("evidence: the source text of a text address is a piece of the page text",
       es[0].source_text in ex(f"{long_text}{INFO} {long_text}").visible)
    ck("evidence: the source text of a link holds its words and its address",
       [e.source_text for e in ex(f'<a href="mailto:{INFO}?subject=x">Email  <b>us</b></a>').emails] == [f"Email us <mailto:{INFO}>"])

    # ---- hidden from automated readers: counted, never decoded (D4)
    cf = '<a href="/cdn-cgi/l/email-protection" class="__cf_email__" data-cfemail="543d3a323b">[email&#160;protected]</a>'
    ck("hidden: a protected address is counted and not decoded", hidden(f"<p>Hi {cf}</p>") == ([], 1))
    ck("hidden: a protected link around a protected word is one, two links are two",
       hidden('<a href="/cdn-cgi/l/email-protection#ab12"><span class="__cf_email__" data-cfemail="cd34">[email protected]'
              '</span></a>') == ([], 1)
       and hidden(f'{cf}<p><span data-cfemail="cd34">[email protected]</span></p>') == ([], 2))
    ck("hidden: an address in character references is counted, in the text, behind a link, whole or in part",
       hidden(f"<p>{refs(INFO)}</p>") == ([], 1) and hidden(f'<a href="{refs("mailto:" + INFO)}">Mail</a>') == ([], 1)
       and hidden(f'<p>info{refs("@")}vrundelka.com</p>') == ([], 1)
       and hidden(f'<a href="mailto:{refs(INFO)}">{refs(INFO)}</a>') == ([], 1))
    ck("hidden: an address in percent codes or script escapes is counted",
       hidden('<a href="mailto:info%40vrundelka.com">Mail</a>') == ([], 1)
       and hidden("<p>Hi</p>", ld(shop).replace("@vrundelka", "\\u0040vrundelka")) == ([], 1))
    ck("hidden: an address split by tags or invisible characters is counted, and no part of it is taken",
       hidden("<p>in<b>fo</b>@vrundelka.com</p>") == ([], 1) and hidden("<p>in\u200bfo@vrundelka.com</p>") == ([], 1)
       and hidden("<p>info@vrundelka.com<b>Call</b></p>") == ([], 1))
    ck("hidden: an address that is also written out plainly on the page is read, not counted",
       hidden(f'<a href="mailto:{refs(INFO)}">{INFO}</a>') == ([INFO, INFO], 0))
    ck("hidden: an address spelled in words or brackets is counted, never put together",
       all(hidden(f"<p>Write {s} now</p>") == ([], 1) for s in
           ("info [at] vrundelka [dot] com", "info(at)vrundelka.com", "info AT vrundelka DOT com", "info@vrundelka dot com",
            "info @ vrundelka.com", "info {@} vrundelka.co.uk")))
    ck("hidden: ordinary sentences are not counted",
       all(hidden(f"<p>{s}</p>") == ([], 0) for s in
           ("Find us at vrundelka.com", "Open at 9. Come in", "We are at Main St. Call", "Cuts (at the shop) daily", "Dot at work")))
    ck("hidden: the same spelled address twice is one", hidden("<p>info [at] vrundelka.com</p><p>Info [at] vrundelka.com</p>") == ([], 1))

    # ---- left out
    ck("left out: script, style, noscript, template, iframe, comment and svg",
       hidden(f"<script>var a='{INFO}'</script><style>/*{INFO}*/</style><noscript><a href='mailto:{INFO}'>{INFO}</a></noscript>"
              f"<template>{INFO}</template><iframe>{INFO}</iframe><!-- {INFO} --><svg><text>{INFO}</text></svg><p>Hi</p>") == ([], 0))
    ck("left out: what a visitor cannot see, a link that is itself hidden included",
       hidden(f'<div style="display:none">{INFO}<a href="mailto:{INFO}">x</a></div><a hidden href="mailto:{INFO}">x</a><p>Hi</p>') == ([], 0))
    ck("left out: Google review blocks",
       hidden(f'<div class="wp-google-reviews">{INFO}<a href="mailto:{INFO}">x</a>{cf}</div><p>Hi</p>') == ([], 0))
    ck("left out: title, form placeholders, image text and meta tags",
       pf.extract_text(html(f'<input placeholder="{INFO}"><img alt="{INFO}"><p>Hi</p>', title=INFO,
                            head=f'<meta name="author" content="{INFO}">').encode(), HOME).emails == ())
    ck("left out: an address is never built from a name or the domain",
       hidden("<p>Tazqueno, owner. vrundelka.com. Email: info</p>") == ([], 0))

    # ---- the pages and limits of C1 (D2(a))
    pages = {"/": html(f'<p>{INFO}</p><a href="/about">About</a><a href="/privacy">Privacy</a>'),
             "/about": html(f"<p>{OWNER}</p>"), "/privacy": html(f"<p>{THIRD}</p>")}
    site, calls = read_site(pf, pages)
    ck("pages: only the pages C1 selects are asked, and each gives its own addresses",
       [[e.address for e in pf.page_emails(p)] for p in site.pages] == [[INFO], [OWNER]] and not any("privacy" in u for u in calls))
    robots = {**pages, "/robots.txt": "User-agent: *\nDisallow: /about"}
    ck("pages: a page robots.txt blocks, a failed page and a missing page give none",
       [len(x) for x in emails_of(robots)] == [1, 0] and [len(x) for x in emails_of({**pages, "/about": (500, INFO)})] == [1, 0]
       and [len(x) for x in emails_of({"/": pages["/"]})] == [1, 0])
    ck("pages: a platform website gives no page at all", read_site(pf, {}, "https://vrundelka.booksy.com/")[0].pages == ())
    title = len(SHOP) + 1
    room = pf.MAX_CHARS_PER_LEAD - title

    def cut_at(chars, tail, **k):
        return emails_of({"/": html("<p>" + "z" * (chars - 1) + "</p>" + tail, **k)})[0]
    ck("limit: a text address that ends on the last character read counts, one character later it does not",
       [e.address for e in cut_at(room - len(INFO), f"<p>{INFO}</p>")] == [INFO]
       and cut_at(room - len(INFO) + 1, f"<p>{INFO}</p>") == [])
    ck("limit: a link past the characters read does not count, one before does",
       cut_at(room, f'<a href="mailto:{INFO}">Mail</a>') == []
       and [e.place for e in cut_at(room - 50, f'<a href="mailto:{INFO}">Mail</a><p>{"y" * 99}</p>')] == ["mailto"])
    ck("limit: the source text never holds text past the limit",
       (lambda e: e.source_text.endswith(INFO))(cut_at(room - len(INFO), f"<p>{INFO}</p><p>past</p>")[0]))
    spent = {"/": html("<p>" + "z" * 40_000 + '</p><a href="/about">About</a>'),
             "/about": html(f'<p>{OWNER}</p><a href="mailto:{INFO}">x</a>', head=ld(shop))}
    ck("limit: a page cut to nothing gives none, from any place", emails_of(spent)[1] == [])
    ck("limit: structured data of a page that was read in part counts",
       [e.place for e in cut_at(room + 500, "", head=ld(shop))] == ["structured"])

    # ---- hostile pages
    t0 = time.perf_counter()
    many = ex("".join(f'<a href="mailto:a{i}@vrundelka.com">b{i}@vrundelka.com</a>' for i in range(12_000)))
    for s in ("a" * 900_000, "a." * 450_000, "a@" * 450_000, "a [at] " * 130_000, "a@b." * 220_000, "a dot " * 150_000):
        ex(s)
    ex('<a href="mailto:' + "a@b.co," * 120_000 + '">x</a>')
    ck("hostile: seven pages near 1 MB together take under 20 seconds", time.perf_counter() - t0 < 20)
    ck("hostile: the number of addresses kept from one page is capped, the first ones stay",
       len(many.emails) <= pf.MAX_PAGE_EMAILS and many.emails[0].address == "b0@vrundelka.com")
    return out


SCENARIOS, _text, _exc = off.captured(lambda: scenarios(page_fetch))
if _exc is not None:
    check(f"scenarios ran to the end ({type(_exc).__name__}: {getattr(_exc, 'name', '') or ''})", False)
for _label, _ok in SCENARIOS or []:
    check(_label, _ok)


# ================================================================================ 2. qualify sees what it saw before
def module_from(source, name):
    m = types.ModuleType(name)
    m.__file__ = page_fetch.__file__
    sys.modules[name] = m                         # dataclasses look their module up by name
    exec(compile(source, name, "exec"), m.__dict__)
    return m


with open(page_fetch.__file__, encoding="utf-8") as f:
    SOURCE = f.read()
_git = subprocess.run(["git", "show", f"{BEFORE}:src/page_fetch.py"], cwd=ROOT, capture_output=True)
OLD_SOURCE = _git.stdout.decode("utf-8").replace("\r\n", "\n")
check("before: the committed reader was loaded and it collects no address",
      _git.returncode == 0 and "def read_site(" in OLD_SOURCE and "page_emails" not in OLD_SOURCE)

PIECES = [
    f'<a href="mailto:{INFO}">Email us</a>', f'<a href="mailto:{INFO}">{INFO}</a>', f"<p>Write to {OWNER}</p>", f"{THIRD}",
    f'<a href="{refs("mailto:" + INFO)}">{refs(INFO)}</a>', '<a href="mailto:contact@vrundelka.com">Contact</a>',
    '<a href="/cdn-cgi/l/email-protection#ab12"><span class="__cf_email__" data-cfemail="cd34">[email&#160;protected]</span></a>',
    "<p>info [at] vrundelka [dot] com</p>", f'<div hidden><a href="mailto:{INFO}">x</a>', "</div>", "<b>", "</b>", "<i>in\u200bfo",
    f'<div class="google-reviews"><a href="mailto:{INFO}">x</a>', '<a href="https://www.google.com/x">4.9 stars</a>',
    ld({"@type": "BarberShop", "name": SHOP, "telephone": PHONE, "email": INFO, "contactPoint": {"email": THIRD},
        "address": {"streetAddress": "12 Plimsorra Rd", "addressLocality": "Ogdelvine", "addressRegion": "NC"}}),
    ld([{"@type": "Person", "name": "Tazqueno", "email": OWNER}, 3]), '<script type="application/ld+json">{"email":',
    "<script>var m='mailto:'</script>", f"<h1>{SHOP}</h1>", f"<h2>Mail <a href='mailto:{INFO}'>us</a></h2>", "<h3>Open",
    '<a href="/about">About us</a>', '<a href="/contact">Contact</a>', '<a href="/prices">Prices</a>', '<a href="/blog">News</a>',
    f'<a href="tel:{PHONE}">Call</a>', f"<p>{PHONE} 12 Plimsorra Rd, Ogdelvine, NC</p>", "<p>We have 4 chairs. Walk in</p>",
    "<ul><li>Fade<li hidden>x<li>Shave</ul>", "<br>", "<title>Second</title>", "</a>", "<a href='mailto:", "&amp; &lt;b&gt;",
    "<table><tr><td>Mon<td>9 to 5</table>", '<base href="https://vrundelka.com/en/">', "<p>" + "Fades daily. " * 900 + "</p>",
]


NAV = '<a href="/about">About us</a> <a href="/contact">Contact</a> <a href="/prices">Prices</a> <a href="/blog">News</a>'


def random_sites(n, seed):
    """Pieces in random order, unclosed tags included. Half of the pages start with links to the others."""
    rng = random.Random(seed)
    for _ in range(n):
        yield {path: html(rng.choice((NAV, "")) + "".join(rng.choices(PIECES, k=rng.randint(1, 14))),
                          title=rng.choice((SHOP, "", "Home")))
               for path in ("/", "/about", "/contact", "/prices", "/blog", "/en/about") if path == "/" or rng.random() < 0.8}


SITES = [{"/": html("".join(PIECES))}, {"/": (500, INFO)}, *({"/": html(p)} for p in PIECES), *random_sites(400, 20261230)]
LEAD = qualify_rules.LeadFacts(SHOP, PHONE, "12 Plimsorra Rd", "Ogdelvine", "28202")
READ_FIELDS = ("page_id", "kind", "url", "final_url", "outcome", "detail", "retrieved_at", "text", "sha256")
TEXT_FIELDS = ("title", "site_name", "sd_names", "sd_phones", "sd_addresses", "headings", "visible", "links", "tel_phones")


def seen_by_qualify(pf, pages):
    """Everything the qualify stage takes from the reader for one site."""
    site, calls = read_site(pf, pages)
    shown = [p for p in site.pages if qualify_rules.page_matches_lead(p, LEAD)]
    claims_free = qualify_rules.decide(LEAD, site, [], date.fromisoformat(TODAY))
    return (site.site, site.chars_cut, site.failed_required(), calls,
            [[getattr(p, f) for f in READ_FIELDS] + [p.page and [getattr(p.page, f) for f in TEXT_FIELDS]] for p in site.pages],
            [p.page_id for p in shown], qualify_model.build_messages(shown), repr(claims_free))


def differences(new, old):
    return sum(seen_by_qualify(new, s) != seen_by_qualify(old, s) for s in SITES)


def compare():
    """[(label, ok)]"""
    out = []
    old = module_from(OLD_SOURCE, "page_fetch_before")
    out.append(("before: the field lists here are all the fields the committed reader has",
                set(READ_FIELDS) | {"page"} == set(old.PageRead.__dataclass_fields__)
                and set(TEXT_FIELDS) == set(old.PageText.__dataclass_fields__)))
    seen = [seen_by_qualify(old, s) for s in SITES]
    out.append((f"before: the invented sites exercise the reader ({len(SITES)} sites, {sum(len(s[4]) for s in seen)} pages)",
                sum(len(s[4]) for s in seen) > 900 and sum(bool(s[5]) for s in seen) > 60 and any(s[1] for s in seen)))
    collected = [e for s in SITES for p in read_site(page_fetch, s)[0].pages for e in page_fetch.page_emails(p)]
    out.append(("before: the same sites hold addresses for the new reader in all three places",
                {e.place for e in collected} == {"text", "mailto", "structured"} and len(collected) > 500))
    n = differences(page_fetch, old)
    out.append((f"same: requests, outcomes, text, hashes, links, C2 pages, model messages and decisions ({n} of {len(SITES)} differ)",
                n == 0))
    leak = SOURCE.replace("self.links.append((url, text))", "self.links.append((url, text + ' '))")
    out.append(("same, control: a one-space change to a link's text is noticed",
                leak != SOURCE and differences(module_from(leak, "page_fetch_leak"), old) > 0))
    leak = SOURCE.replace("page.visible) if x)", "page.visible, *(e.address for e in page.emails)) if x)")
    out.append(("same, control: collected addresses put into the page text are noticed",
                leak != SOURCE and differences(module_from(leak, "page_fetch_leak2"), old) > 0))
    return out


if _git.returncode == 0 and hasattr(page_fetch, "page_emails"):
    _res, _text, _exc = off.captured(compare)
    check(f"comparison ran to the end{f' ({type(_exc).__name__})' if _exc else ''}", _exc is None)
    for _label, _ok in _res or []:
        check(_label, _ok)
else:
    check("comparison ran to the end (nothing to compare)", False)

# ================================================================================ mutation checks
MUTATIONS = [   # (name, old, new, a scenario label that must change)
    ("hidden addresses are read", "if address.lower() in source:", "if True:", "hidden: an address in character references"),
    ("protected addresses not counted", "self.protected += 1", "pass", "hidden: a protected address"),
    ("hidden links collected", 'if not kind and not self._skips["hide"] and not self._skips["drop"]:', "if True:", "left out: what a visitor cannot see"),
    ("character limit ignored", "if len(page.text) < full:", "if False:", "limit: a text address"),
    ("cut-away pages give addresses", 'if page.outcome != "read" or not page.text:', "if page.page is None:", "limit: a page cut to nothing"),
    ("any structured node counts", "for node in _business_nodes(blocks):\n        points", "for node in _nodes(blocks):\n        points",
     "structured: an email of anything else"),
]


def mutations():
    out = []
    ctrl = scenarios(module_from(SOURCE, "page_fetch_copy"))
    out.append(("mutation control: an unchanged copy gives the same results", ctrl == SCENARIOS))
    for i, (name, old, new, want) in enumerate(MUTATIONS):
        n = SOURCE.count(old)
        failed = [label for label, ok in scenarios(module_from(SOURCE.replace(old, new), f"page_fetch_m{i}")) if not ok] if n == 1 else []
        out.append((f"mutation '{name}': one place to change ({n}), caught by its named scenario ({len(failed)} fail)",
                    any(label.startswith(want) for label in failed)))
    return out


_res, _text, _exc = off.captured(mutations)
check(f"mutations ran to the end{f' ({type(_exc).__name__})' if _exc else ''}", _exc is None)
for _label, _ok in _res or []:
    check(_label, _ok)

# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 3 and not any(w in _all for w in COINED) and not re.search(r"\S@\S+\.com", _all))
sys.exit(check.finish())
