"""Free checks for phase 3 part 1: src/page_fetch.py (own-site fetcher and text extraction; protocol Appendix C, C1 and C9).

    python eval/test_page_fetch.py

Offline. e2e_offline is imported first (dummy keys, network guard). Pages come from a fake transport and names resolve
through a fake resolver, so no real host is asked. http_get itself is run only against a small server on 127.0.0.1,
which the guard allows. Fixtures are invented: coined words (git grep -c: 0 tracked files), coined .com domains, 555
phones. Output is check names and counts only.

Mutation checks: a changed copy of the module source runs the same scenarios; each change must alter a named one.
"""
import contextlib
import gzip
import hashlib
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import page_fetch                                 # noqa: E402
import source_match                               # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

TODAY = "2026-12-22"
SHOP = "Quolvexa"
SITE = "https://quolvexa.com"
HOME = SITE + "/"
OTHER = "drimbauk.com"
STREET = "4180 Zephtorra Ave, Wuxolane, NC 28202"
PHONE = "(704) 555-0142"
PUBLIC_IP, PRIVATE_IP = "93.184.216.34", "10.20.30.40"
COINED = ("quolvexa", "drimbauk", "zephtorra", "wuxolane", "fribbolda", "yolmaquist", "snevvarik")

PLATFORM_URLS = {"shared list": "https://quolvexa.booksy.com/", "not-read list": "https://quolvexa.square.online/"}


class Net:
    """Fake transport and resolver. pages: url -> RawResponse, or (status, html), or html. robots.txt answers 404
    unless given. Any other url not given is recorded as unexpected. step: seconds each request takes."""

    def __init__(self, pf, pages, private_hosts=(), dead_hosts=(), step=0.0):
        self.pf, self.pages, self.step = pf, pages, step
        self.private, self.dead = private_hosts, dead_hosts
        self.now, self.calls, self.timeouts, self.resolved, self.unexpected = 1000.0, [], [], [], 0

    def clock(self):
        return self.now

    def resolve(self, host, port, *a, **k):
        self.resolved.append(host)
        if host in self.dead:
            raise OSError("no such host")
        ip = PRIVATE_IP if host in self.private else PUBLIC_IP
        return [(2, 1, 6, "", (ip, port or 0))]

    def __call__(self, url, timeout):
        self.calls.append(url)
        self.timeouts.append(timeout)
        self.now += self.step
        page = self.pages.get(url)
        if page is None:
            if not url.endswith("/robots.txt"):
                self.unexpected += 1
            page = (404, "")
        if isinstance(page, str):
            page = (200, page)
        if isinstance(page, tuple):
            page = self.pf.RawResponse(page[0], url, page[1].encode("utf-8"), None)
        return page

    def read(self, website=HOME):
        return self.pf.read_site(website, TODAY, self, resolve=self.resolve, clock=self.clock)

    def page_calls(self):
        return [u for u in self.calls if not u.endswith("/robots.txt")]


def redirect(pf, url, to, status=301):
    return pf.RawResponse(status, url, b"", None, location=to)


def broken(pf, url, error):
    return pf.RawResponse(None, url, b"", error)


def html(body, title="", head=""):
    return f"<html><head><title>{title}</title>{head}</head><body>{body}</body></html>"


def outcomes(site):
    return [(p.page_id, p.kind, p.outcome, p.detail) for p in site.pages]


NAV = ('<a href="/blog">Blog</a><a href="/prices">Prices</a><a href="/about">About us</a>'
       '<a href="/contact">Contact</a>')


# ============================================================================================ scenarios
def scenarios(pf):
    """[(label, ok)] for one copy of the module."""
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))

    # ---- own site or platform (C1(b))
    listed = sorted(source_match.SHARED_PLATFORMS | page_fetch.NOT_READ_DOMAINS)
    ck("platform: no domain of either list is an own site, bare or as a subdomain",
       not any(pf.is_own_site(f"https://{d}/x") or pf.is_own_site(f"http://www.shop.{d}") for d in listed))
    ck("platform: an ordinary domain is an own site, with or without a scheme",
       pf.is_own_site(HOME) and pf.is_own_site("www.quolvexa.com/home"))
    ck("platform: no website, a blank one and a non-address are not own sites",
       not any(pf.is_own_site(u) for u in (None, "", "   ", "n/a")))
    for which, url in PLATFORM_URLS.items():
        n = Net(pf, {})
        s = n.read(url)
        ck(f"platform website ({which}): site not_permitted, zero requests, zero lookups, no failed read",
           s.site == "not_permitted" and s.pages == () and n.calls == [] and n.resolved == []
           and not s.failed_required())
    for label, url in (("none", None), ("blank", "  "), ("not an address", "n/a")):
        n = Net(pf, {})
        s = n.read(url)
        ck(f"no website ({label}): site none, zero requests, no failed read",
           s.site == "none" and s.pages == () and n.calls == [] and not s.failed_required())

    # ---- reads (C9)
    n = Net(pf, {HOME: html(f"<h1>{SHOP}</h1><p>Walk in today</p>", SHOP)})
    s = n.read()
    p = s.pages[0]
    ck("read: home 200 is page p1, kind home, read, dated, hashed, nothing cut",
       s.site == "own" and outcomes(s) == [("p1", "home", "read", "")] and p.retrieved_at == TODAY
       and re.fullmatch(r"[0-9a-f]{64}", p.sha256 or "") and s.chars_cut == 0 and not s.failed_required())
    ck("read: the text is the title, then the visible text", p.text.split("\n") == [SHOP, SHOP, "Walk in today"])
    n = Net(pf, {"http://quolvexa.com/": html("Open")})
    ck("read: a website stored without a scheme is asked over http",
       n.read("quolvexa.com").pages[0].outcome == "read" and n.page_calls() == ["http://quolvexa.com/"])
    n = Net(pf, {HOME: html("Open")})
    n.read("https://user:secret@quolvexa.com/#top")
    ck("read: login details and fragments in a stored website are never sent", n.page_calls() == [HOME])

    for status in (404, 410):
        n = Net(pf, {HOME: html("Hello" + NAV), SITE + "/contact": (status, "gone"), SITE + "/about": html("Us"),
                     SITE + "/prices": html("List"), SITE + "/blog": html("Posts")})
        s = n.read()
        ck(f"read: a linked page answering {status} is missing, not a failed read",
           outcomes(s)[1] == ("p2", "locations", "missing", f"http_{status}") and not s.failed_required())
        s = Net(pf, {HOME: (status, "gone")}).read()
        ck(f"read: a home page answering {status} is a failed read",
           outcomes(s) == [("p1", "home", "failed", f"http_{status}")] and s.failed_required())
    fails = {"http_500": lambda u: (500, "Server says hello"), "http_403": lambda u: (403, "Forbidden"),
             "no_response": lambda u: broken(pf, u, "timeout"), "too_large": lambda u: broken(pf, u, "too_large"),
             "no_text": lambda u: html("")}
    for detail, make in fails.items():
        s = Net(pf, {HOME: make(HOME)}).read()
        ck(f"read: home {detail} is a failed read with no page kept",
           outcomes(s) == [("p1", "home", "failed", detail)] and s.pages[0].page is None and s.pages[0].text == ""
           and s.pages[0].sha256 is None and s.failed_required())
        s = Net(pf, {HOME: html('Hi <a href="/about">About</a>'), SITE + "/about": make(SITE + "/about")}).read()
        ck(f"read: linked page {detail} is a failed read",
           outcomes(s)[1:] == [("p2", "about", "failed", detail)] and s.failed_required())
    s = Net(pf, {HOME: broken(pf, HOME, "connection")}).read()
    ck("read: a refused connection is a failed read", outcomes(s) == [("p1", "home", "failed", "no_response")])
    s = Net(pf, {}, dead_hosts=("quolvexa.com",)).read()
    ck("read: a host name that does not resolve is no_response", outcomes(s) == [("p1", "home", "failed", "no_response")])
    s = Net(pf, {HOME: html('<script>var a = "Fade 20 dollars";</script><noscript>Turn on scripts</noscript>'
                            '<div id="root"></div>', SHOP)}).read()
    ck("read: a script-only page is no_text even when it has a title", outcomes(s) == [("p1", "home", "failed", "no_text")])
    s = Net(pf, {HOME: pf.RawResponse(200, HOME, b"%PDF-1.7 price list", None, content_type="application/pdf")}).read()
    ck("read: a file that is not a web page is no_text", outcomes(s) == [("p1", "home", "failed", "no_text")])

    # ---- robots.txt
    robots = SITE + "/robots.txt"
    page = {HOME: html("Hello" + '<a href="/about">About</a>'), SITE + "/about": html("Us")}
    n = Net(pf, {**page, robots: "User-agent: *\nDisallow: /"})
    s = n.read()
    ck("robots: a full block is a failed read and the page is never requested",
       outcomes(s) == [("p1", "home", "failed", "robots")] and n.page_calls() == [])
    n = Net(pf, {**page, robots: "User-agent: *\nDisallow: /about"})
    s = n.read()
    ck("robots: a block on one path fails that page only",
       outcomes(s)[0][2] == "read" and outcomes(s)[1:] == [("p2", "about", "failed", "robots")]
       and n.page_calls() == [HOME])
    ck("robots: asked once per host", n.calls.count(robots) == 1)
    n = Net(pf, {**page, robots: "User-agent: site-reader\nDisallow: /\n\nUser-agent: *\nAllow: /"})
    ck("robots: a rule for our own reader name is obeyed", outcomes(n.read())[0][3] == "robots")
    n = Net(pf, {**page, robots: "\ufeffUser-agent: *\nDisallow: /"})
    ck("robots: a byte order mark does not hide the first rule", outcomes(n.read())[0][3] == "robots")
    n = Net(pf, {**page, robots: (403, "")})
    ck("robots: a 4xx answer allows", n.read().pages[0].outcome == "read")
    n = Net(pf, {**page, robots: (503, "")})
    ck("robots: a 5xx answer blocks",
       outcomes(n.read()) == [("p1", "home", "failed", "robots")] and n.page_calls() == [])
    n = Net(pf, {**page, robots: broken(pf, robots, "timeout")})
    ck("robots: no answer blocks and is no_response",
       outcomes(n.read()) == [("p1", "home", "failed", "no_response")] and n.page_calls() == [])
    www = "https://www.quolvexa.com"
    n = Net(pf, {HOME: redirect(pf, HOME, www + "/private/"), www + "/robots.txt": "User-agent: *\nDisallow: /private/"})
    ck("robots: the host a redirect leads to is checked too",
       outcomes(n.read()) == [("p1", "home", "failed", "robots")] and n.page_calls() == [HOME])

    # ---- redirects and safety
    n = Net(pf, {"http://quolvexa.com/": redirect(pf, "http://quolvexa.com/", www + "/"),
                 www + "/": html('Hi <a href="/about">About</a>'), www + "/about": html("Us")})
    s = n.read("http://quolvexa.com/")
    ck("redirect: followed within the root domain; the final address is kept and links are read from it",
       s.pages[0].outcome == "read" and s.pages[0].url == "http://quolvexa.com/" and s.pages[0].final_url == www + "/"
       and s.pages[1].url == www + "/about" and not s.failed_required())
    for which, url in PLATFORM_URLS.items():
        n = Net(pf, {HOME: redirect(pf, HOME, url)})
        s = n.read()
        ck(f"redirect: home to a listed platform ({which}) is not_permitted, not failed, never requested",
           s.site == "not_permitted" and outcomes(s) == [("p1", "home", "not_permitted", "off_domain")]
           and not s.failed_required() and n.page_calls() == [HOME] and n.resolved == ["quolvexa.com"] * len(n.resolved))
        n = Net(pf, {HOME: html('Hi <a href="/about">About</a>'),
                     SITE + "/about": redirect(pf, SITE + "/about", url)})
        s = n.read()
        ck(f"redirect: a linked page to a listed platform ({which}) is not_permitted; the site stays own",
           s.site == "own" and outcomes(s)[1:] == [("p2", "about", "not_permitted", "off_domain")]
           and not s.failed_required())
        n = Net(pf, {robots: redirect(pf, robots, url + "robots.txt"), HOME: redirect(pf, HOME, url)})
        s = n.read()
        ck(f"redirect: a whole site, robots.txt included, sent to a platform ({which}) is not_permitted",
           s.site == "not_permitted" and not s.failed_required() and n.calls == [robots])
    n = Net(pf, {HOME: redirect(pf, HOME, f"https://{OTHER}/"), f"https://{OTHER}/": html("Another shop")})
    s = n.read()
    ck("redirect: to any other root domain is a failed read and that site is never requested",
       s.site == "own" and outcomes(s) == [("p1", "home", "failed", "off_domain")] and s.failed_required()
       and n.page_calls() == [HOME])
    inner = "http://office.quolvexa.com/"
    n = Net(pf, {HOME: redirect(pf, HOME, inner), inner: html("Router login")}, private_hosts=("office.quolvexa.com",))
    ck("safety: a redirect to a host with a private address is refused",
       outcomes(n.read()) == [("p1", "home", "failed", "refused")] and n.page_calls() == [HOME])
    n = Net(pf, {HOME: redirect(pf, HOME, "http://127.0.0.1/admin")})
    ck("safety: a redirect to a loopback address is refused",
       outcomes(n.read()) == [("p1", "home", "failed", "refused")] and n.page_calls() == [HOME])
    n = Net(pf, {HOME: html("Hello")}, private_hosts=("quolvexa.com",))
    ck("safety: a website that resolves to a private address gets zero requests",
       outcomes(n.read()) == [("p1", "home", "failed", "refused")] and n.calls == [])
    for to in ("ftp://quolvexa.com/x", "file:///c:/x", "javascript:alert(1)", ""):
        n = Net(pf, {HOME: redirect(pf, HOME, to)})
        ck(f"safety: a redirect with the scheme '{to.split(':')[0]}' is refused",
           outcomes(n.read()) == [("p1", "home", "failed", "refused")] and n.page_calls() == [HOME])
    n = Net(pf, {})
    ck("safety: a website with a scheme other than http and https is refused with zero requests",
       outcomes(n.read("ftp://quolvexa.com/")) == [("p1", "home", "failed", "refused")] and n.calls == [])
    loop = {f"{SITE}/{i}": redirect(pf, f"{SITE}/{i}", f"/{i + 1}") for i in range(20)}
    n = Net(pf, {HOME: redirect(pf, HOME, "/0"), **loop})
    ck("safety: at most 5 redirects are followed",
       outcomes(n.read()) == [("p1", "home", "failed", "refused")] and len(n.page_calls()) == 6)

    # ---- deadline
    n = Net(pf, {HOME: html("Hello" + NAV), SITE + "/contact": html("Here"), SITE + "/about": html("Us")}, step=16.0)
    s = n.read()
    ck("deadline: after 60 seconds no request starts; pages not reached are failed reads",
       len(n.calls) == 4 and [o[2:] for o in outcomes(s)] == [("read", ""), ("read", ""), ("read", ""),
                                                             ("failed", "no_response"), ("failed", "no_response")])
    ck("deadline: a request never gets more than 10 seconds or the time left", n.timeouts == [10.0] * 4
       and Net_last_timeout(pf) == 5.0)

    # ---- link choice (C1 order)
    n = Net(pf, {HOME: html("Hello" + NAV), SITE + "/contact": html("Here"), SITE + "/about": html("Us"),
                 SITE + "/prices": html("List"), SITE + "/blog": html("Posts")})
    s = n.read()
    ck("links: one page of each kind, in C1 order whatever the page order",
       [(p.page_id, p.kind, p.url) for p in s.pages] ==
       [("p1", "home", HOME), ("p2", "locations", SITE + "/contact"), ("p3", "about", SITE + "/about"),
        ("p4", "services", SITE + "/prices"), ("p5", "news", SITE + "/blog")])

    def chosen(body, root="quolvexa.com"):
        return pf.select_links(pf.extract_text(html(body).encode(), HOME), root, (HOME,))

    ck("links: the first link of a kind wins, and there are never more than 4",
       chosen('<a href="/locations">Locations</a><a href="/contact">Contact</a><a href="/team">Team</a>'
              '<a href="/barbers">Barbers</a><a href="/services">Services</a><a href="/news">News</a>'
              '<a href="/updates">Updates</a>')
       == [("locations", SITE + "/locations"), ("about", SITE + "/team"), ("services", SITE + "/services"),
           ("news", SITE + "/news")])
    ck("links: other root domains are left out, subdomains of this one are not",
       chosen(f'<a href="https://{OTHER}/contact">Contact</a><a href="https://quolvexa.booksy.com/services">Services</a>'
              '<a href="https://blog.quolvexa.com/">Blog</a>') == [("news", "https://blog.quolvexa.com/")])
    ck("links: links back to the home page are left out",
       chosen('<a href="#contact">Contact</a><a href="/">About</a><a href="http://www.quolvexa.com/#team">Team</a>'
              '<a href="/index.html">News</a><a href="">Services</a>') == [])
    ck("links: a page is used for one kind only",
       chosen('<a href="/info">Locations and services</a><a href="/info#b">Services</a><a href="/cuts">Our prices</a>')
       == [("locations", SITE + "/info"), ("services", SITE + "/cuts")])
    ck("links: mail, phone and script links, and files, are not pages",
       chosen('<a href="mailto:contact@quolvexa.com">Contact</a><a href="tel:7045550142">Contact</a>'
              '<a href="javascript:about()">About</a><a href="/prices.pdf">Prices</a>') == [])
    ck("links: words match whole words, never parts, and never the host name",
       chosen('<a href="/newsletter">Newsletter</a><a href="/teamwork">Steam</a><a href="/book">Book</a>') == []
       and pf.select_links(pf.extract_text(b'<a href="/book">Book</a>', "https://barbers.com/"), "barbers.com",
                               ("https://barbers.com/",)) == [])
    ck("links: a singular form counts", chosen('<a href="/l">Our Location</a>') == [("locations", SITE + "/l")])

    # ---- extraction
    ld = ('<script type="application/ld+json">{"@graph":[{"@type":"WebSite","name":"Snevvarik Pages"},'
          '{"@type":["BarberShop"],"name":"Fribbolda Barbers","telephone":["%s"],"review":{"author":{"name":"Yolmaquist"}},'
          '"address":{"@type":"PostalAddress","streetAddress":"4180 Zephtorra Ave","addressLocality":"Wuxolane",'
          '"addressRegion":"NC","postalCode":28202}}]}</script>' % PHONE)
    og = '<meta property="og:site_name" content="Quolvexa &amp; Co">'
    n = Net(pf, {HOME: html("<h2>Our  <b>chairs</b></h2><p>Fades&nbsp;daily</p>", "Quolvexa Home", og + ld)})
    p = n.read().pages[0]
    ck("extract: title, site name, structured name, phone and address, then the visible text",
       p.text.split("\n") == ["Quolvexa Home", "Quolvexa & Co", "Fribbolda Barbers", PHONE, STREET, "Our chairs",
                              "Fades daily"])
    ck("extract: only business name, phone and address come out of structured data",
       p.page.sd_names == ("Fribbolda Barbers",) and p.page.sd_phones == (PHONE,) and p.page.sd_addresses == (STREET,))
    ck("extract: headings are given apart from the text", p.page.headings == ("Our chairs",))

    def ex(body, **k):
        return pf.extract_text(body.encode("utf-8") if isinstance(body, str) else body, HOME, **k)

    ck("extract: an unclosed heading never turns the whole page into a heading",
       ex("<h1>" + "Fades daily. " * 100).headings == () and ex("<h1>A shop<h2>Hours</h2>").headings == ("A shop", "Hours"))
    ck("extract: script, style, noscript, template, iframe, comment and svg text is dropped",
       ex("<script>s1</script><style>s2</style><noscript>s3</noscript><template><p>s4</p></template>"
          "<iframe>s5</iframe><!-- s6 --><svg><title>s7</title><text>s8</text></svg><p>Kept</p>")
       == pf.PageText("", "", (), (), (), (), "Kept", (), ()))
    ck("extract: text a visitor cannot see is dropped",
       ex('<p hidden>a</p><div style="color:red; display : none">b<p>c</p></div><p>Kept</p>').visible == "Kept")
    ck("extract: a hidden item with no end tag does not hide the next one",
       ex("<ul><li hidden>a<li>Kept</ul><p hidden>b<p>Too").visible == "Kept\nToo")
    ck("extract: neighbouring links and blocks do not run together, split words do",
       ex("<a href=/a>About</a><a href=/b>Team</a><p>Bar<b>ber</b>shop</p><p>Open</p>").visible
       == "About Team\nBarbershop\nOpen")
    google = ex('<div class="wp-google-reviews"><p>Yolmaquist: great fade</p><a href="/about">About</a></div>'
                '<p>Kept</p><a href="https://www.google.com/maps?q=x">4180 Zephtorra Ave</a>'
                '<a href="https://g.page/x/review">4.9 stars, 210 reviews</a>')
    ck("extract: Google review blocks, Google links and their ratings are dropped; the shop's own address text stays",
       google.visible == "Kept\n4180 Zephtorra Ave" and google.links == ())
    ck("extract: an unclosed Google block does not swallow what follows its parent",
       ex('<section><div class="google-reviews">Great<span></section><p>Kept</p>').visible == "Kept")
    ck("extract: links are absolute, follow a base tag and carry their text",
       ex('<base href="https://quolvexa.com/en/"><a href="team#x">Our <b>team</b></a>').links
       == ((SITE + "/en/team", "Our team"),))
    call = ex('<p>Kept</p><a href="tel:+1%20704-555-0142"><b>Call</b></a><a href=" TEL:7045550142">Call us</a>'
              '<a href="tel:704-555-0177">Text</a><div class="google-reviews"><a href="tel:7045550188">Call</a></div>'
              '<noscript><a href="tel:7045550199">Call</a></noscript>')
    ck("tel: numbers behind Call links are decoded, in page order, each once; those in dropped blocks are left out",
       call.tel_phones == ("+1 704-555-0142", "704-555-0177"))
    ck("tel: the numbers are in neither the text nor the links",
       call.visible == "Kept\nCall Call us Text" and call.links == () and "555" not in pf.page_text(call))
    p = Net(pf, {HOME: html('Hi <a href="tel:7045550142">Contact</a>')}).read()
    ck("tel: a number behind a Call link is on the page record, not in its text, and is never chosen as a page",
       p.pages[0].page.tel_phones == ("7045550142",) and p.pages[0].text == "Hi Contact" and len(p.pages) == 1)
    ck("tel: empty and malformed links do not raise and give no number",
       ex('<a href="tel:">a</a><a href="tel:  ">b</a><a href="tel:%">c</a><a href="tel:call-us">d</a>'
          '<a href="tel:%ff%00">e</a><a href="tel://[">f</a><a href="tel:' + "7" * 400 + '">g</a><a href>h</a>').tel_phones
       == ())
    ck("extract: the declared character set is used, and cp1252 is the fallback",
       ex("Café".encode("latin-1"), content_type="text/html; charset=ISO-8859-1").visible == "Café"
       and ex(b'<meta charset="windows-1252"><p>we\x92ve moved</p>').visible == "we\u2019ve moved"
       and ex(b"<p>we\x92ve moved</p>").visible == "we\u2019ve moved" and ex("<p>Café</p>").visible == "Café")
    bad = ["<p>Kept<div <a href='x><b", "</p></p></div><p>Kept", "<p>Kept</p><![CDATA[ x", "<p>Kept</p><a href='http://[bad'>x</a>",
           '<p>Kept</p><script type="application/ld+json">{"@type":"BarberShop","name":</script>',
           '<p>Kept</p><script type="application/ld+json">' + "[" * 100_000 + "</script>",
           '<p>Kept</p><script type="application/ld+json">[1,null,{"@type":"BarberShop","name":7,"address":[3],'
           '"telephone":{"a":1},"@graph":5}]</script>']
    ck(f"extract: {len(bad)} malformed pages do not raise and keep their text", all("Kept" in ex(b).visible for b in bad))
    s = Net(pf, {HOME: html("Kept", head='<script type="application/ld+json">{"@type":"BarberShop","name":"\\ud800 x"}'
                            "</script>")}).read()
    ck("extract: a broken character in structured data does not raise", s.pages[0].outcome == "read")
    ck("extract: an empty body gives empty text", ex("") == pf.PageText("", "", (), (), (), (), "", (), ()))
    t0 = time.perf_counter()
    ex("<b>" * 300_000)
    ex("<b></i>" * 140_000)
    ck("extract: a hostile page of open tags takes under 20 seconds", time.perf_counter() - t0 < 20)

    # ---- the 30,000 character cut (C1)
    n = Net(pf, {HOME: html("h" * 20_000 + '<a href="/about">About</a><a href="/contact">Contact</a>'),
                 SITE + "/contact": html("c" * 15_000), SITE + "/about": html("a" * 500)})
    s = n.read()
    lens = [len(p.text) for p in s.pages]
    full = 20_000 + len("About Contact")
    ck("cut: 30,000 characters per lead, in page order, and the rest is counted",
       lens == [full, 30_000 - full, 0] and s.chars_cut == full + 15_000 + 500 - 30_000)
    ck("cut: a cut page is still a read page and its hash covers the full text",
       [p.outcome for p in s.pages] == ["read"] * 3 and s.pages[1].text == "c" * lens[1]
       and s.pages[2].sha256 == hashlib.sha256(b"a" * 500).hexdigest())
    return out


def Net_last_timeout(pf):
    """The timeout of a request that starts with 5 seconds of the budget left."""
    n = Net(pf, {HOME: html("Hello")})
    pf.fetch(HOME, n, "quolvexa.com", n.now + 5.0, resolve=n.resolve, clock=n.clock)
    return n.timeouts[-1]


SCENARIOS, _text, _exc = off.captured(lambda: scenarios(page_fetch))
if _exc is not None:
    check(f"scenarios ran to the end ({type(_exc).__name__})", False)
for _label, _ok in SCENARIOS or []:
    check(_label, _ok)

# ================================================================================ the lists against Appendix C
with open(os.path.join(HERE, "E2E_PROTOCOL.md"), encoding="utf-8") as f:
    C1 = f.read().split("\nC1. Sources.", 1)[1].split("\nC2. Page identity.", 1)[0]
_listed = C1.split("The not-read list adds", 1)[1].split("Limit: a platform on neither", 1)[0]
C1_DOMAINS = set(re.findall(r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)+\b", _listed))
check(f"C1: the not-read list equals the committed text, both ways ({len(C1_DOMAINS)} domains)",
      len(C1_DOMAINS) > 30 and C1_DOMAINS == set(page_fetch.NOT_READ_DOMAINS))
check("C1: no not-read domain is on the shared-platform list",
      not page_fetch.NOT_READ_DOMAINS & source_match.SHARED_PLATFORMS)
check("C1: every listed domain is its own root domain, so subdomains are caught",
      all(source_match.registered_domain("x." + d) == d for d in C1_DOMAINS))
_kinds = C1.split("in this order:", 1)[1].split("\n", 1)[0].rstrip(".").split(";")
_kind_words = [set(re.findall(r"[a-z]+", k)) - {"or"} for k in _kinds]
check("C1: the kinds of linked page have the committed words, in the committed order",
      len(_kind_words) == len(page_fetch.LINK_KINDS) == 4
      and all(w <= page_fetch.LINK_WORDS[k] for w, k in zip(_kind_words, page_fetch.LINK_KINDS)))
check("C1: any other link word is only the singular of a committed one",
      all(x + "s" in w for w, k in zip(_kind_words, page_fetch.LINK_KINDS) for x in page_fetch.LINK_WORDS[k] - w))

# ================================================================================ public addresses
_no_lookup = lambda *a, **k: (_ for _ in ()).throw(AssertionError("lookup"))      # noqa: E731
check("address: private, loopback, link-local, reserved, shared and mapped addresses are not public",
      not any(page_fetch.is_public_host(h, _no_lookup) for h in
              ("10.0.0.1", "192.168.1.1", "172.16.0.9", "127.0.0.1", "169.254.169.254", "0.0.0.0", "100.64.0.1",
               "240.0.0.1", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:10.0.0.1", "64:ff9b::a00:1")))
check("address: a public address is public", page_fetch.is_public_host(PUBLIC_IP, _no_lookup))
check("address: one private address among several is enough to refuse",
      not page_fetch.is_public_host("quolvexa.com", lambda *a, **k: [(2, 1, 6, "", (PUBLIC_IP, 0)),
                                                                     (2, 1, 6, "", (PRIVATE_IP, 0))]))


# ================================================================================ http_get on 127.0.0.1
class Handler(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Handler.seen.append((self.path, dict(self.headers)))
        with contextlib.suppress(OSError):
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/ok")
                self.send_header("Set-Cookie", "a=b")
                self.end_headers()
            elif self.path == "/slow":
                self.send_response(200)
                self.end_headers()
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.1)
            elif self.path == "/big":
                self.send_response(200)
                self.end_headers()
                for _ in range(3000):
                    self.wfile.write(b"x" * 1000)
            else:
                body = gzip.compress(b"<p>Hello</p>" if self.path == "/ok" else b"x" * 5_000_000)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)


PLAIN = "".join(f"<p>Line {i}</p>" for i in range(12_000)).encode()          # over 65,536 bytes: several reads
PACKED = gzip.compress(PLAIN)


class ChunkedHandler(BaseHTTPRequestHandler):
    """HTTP/1.1 with Transfer-Encoding: chunked. The path says what is sent: /plain or /gzip, then how it ends."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        _, kind, ending = self.path.split("/")
        body = PACKED if kind == "gzip" else PLAIN
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Transfer-Encoding", "chunked")
        if kind == "gzip":
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        size = len(body) // 5 + 1
        chunks = [body[i:i + size] for i in range(0, len(body), size)]
        if ending != "whole":
            chunks = chunks[:3]
        with contextlib.suppress(OSError):
            for i, c in enumerate(chunks):
                sent = c[:len(c) // 2] if ending == "mid-chunk" and i == 2 else c + b"\r\n"
                self.wfile.write(b"%x\r\n" % len(c) + sent)
                self.wfile.flush()
                time.sleep(0.02)
            if ending == "whole":
                self.wfile.write(b"0\r\n\r\n")


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False


def chunked():
    out = []
    with Server(("127.0.0.1", 0), ChunkedHandler) as srv:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            for kind in ("plain", "gzip"):
                r = page_fetch.http_get(f"{base}/{kind}/whole", 5.0)
                out.append((f"http_get: a chunked {kind} body in 5 chunks comes back whole",
                            (r.status, r.error, r.body == PLAIN) == (200, None, True)))
                for ending in ("mid-chunk", "between-chunks"):
                    r = page_fetch.http_get(f"{base}/{kind}/{ending}", 5.0)
                    out.append((f"http_get: a chunked {kind} body cut off {ending} is an error value with no body",
                                (r.error, r.body) == ("connection", b"")))
        finally:
            srv.shutdown()
    return out


def loopback():
    out = []
    with Server(("127.0.0.1", 0), Handler) as srv:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            r = page_fetch.http_get(base + "/ok", 5.0)
            out.append(("http_get: a page comes back decompressed with its type",
                        (r.status, r.body, r.error, r.content_type) ==
                        (200, b"<p>Hello</p>", None, "text/html; charset=utf-8")))
            r = page_fetch.http_get(base + "/moved", 5.0)
            out.append(("http_get: a redirect is returned, not followed",
                        r.status == 302 and r.location == "/ok" and [p for p, _ in Handler.seen] == ["/ok", "/moved"]))
            page_fetch.http_get(base + "/ok", 5.0)
            heads = [{k.lower(): v for k, v in h.items()} for _, h in Handler.seen]
            out.append(("http_get: sends our User-Agent, and no cookie or login",
                        all(h["user-agent"] == page_fetch.USER_AGENT and "cookie" not in h and "authorization" not in h
                            for h in heads)))
            for path, what in (("/big", "a body over 1 MB"), ("/bomb", "a small body that unpacks to over 1 MB")):
                r = page_fetch.http_get(base + path, 5.0)
                out.append((f"http_get: {what} is stopped and not kept", r.error == "too_large" and r.body == b""))
            t0 = time.monotonic()
            r = page_fetch.http_get(base + "/slow", 0.6)
            out.append(("http_get: the timeout covers the whole body, not each read",
                        r.error == "timeout" and time.monotonic() - t0 < 3))
        finally:
            srv.shutdown()
    r = page_fetch.http_get(base + "/ok", 3.0)
    out.append(("http_get: a refused connection is an error value, not an exception", r.error in ("connection", "timeout")))
    return out


for _run in (loopback, chunked):
    _res, _text, _exc = off.captured(_run)
    if _exc is not None:
        check(f"http_get {_run.__name__} checks ran to the end ({type(_exc).__name__})", False)
    for _label, _ok in _res or []:
        check(_label, _ok)


def _git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()


_private = {w for s in (_git("config", "user.name"), _git("config", "user.email"), os.environ.get("USERNAME", ""),
                        os.path.basename(ROOT)) for w in re.split(r"[^a-z0-9]+", s.lower()) if len(w) > 3 and w != "com"}
check("User-Agent: no name, project, email or address in it",
      len(_private) >= 2 and not any(w in page_fetch.USER_AGENT.lower() for w in _private)
      and not re.search(r"@|://|www\.|\.com", page_fetch.USER_AGENT))

# ================================================================================ mutation checks
with open(page_fetch.__file__, encoding="utf-8") as f:
    SOURCE = f.read()

MUTATIONS = [   # (name, old, new, a scenario label that must change)
    ("not-read list ignored", " or domain in NOT_READ_DOMAINS", "", "platform website (not-read list)"),
    ("robots ignored", "if not rules.can_fetch(ROBOTS_AGENT, url):", "if False:", "robots: a full block"),
    ("private-address check removed", 'return "private_address"', 'return ""',
     "safety: a redirect to a host with a private address"),
    ("root-domain check removed", "if domain != root_domain:", "if False:",
     "redirect: to any other root domain"),
    ("a missing home page not a failed read", 'if kind != "home" and resp.status in (404, 410):',
     "if resp.status in (404, 410):", "read: a home page answering 404"),
]


def copy_of(source):
    m = types.ModuleType("page_fetch_copy")
    m.__file__ = page_fetch.__file__
    sys.modules[m.__name__] = m                   # dataclasses look their module up by name
    exec(compile(source, "page_fetch_copy", "exec"), m.__dict__)
    return m


_ctrl, _text, _exc = off.captured(lambda: scenarios(copy_of(SOURCE)))
check("mutation control: an unchanged copy gives the same results", _exc is None and _ctrl == SCENARIOS)
for _name, _old, _new, _want in MUTATIONS:
    _n = SOURCE.count(_old)
    check(f"mutation '{_name}': the text to replace occurs exactly once ({_n})", _n == 1)
    _mres, _text, _exc = off.captured(lambda: scenarios(copy_of(SOURCE.replace(_old, _new))))
    _failed = [label for label, ok in _mres or [] if not ok]
    check(f"mutation '{_name}': caught by its named scenario ({len(_failed)} fail)",
          _exc is None and any(label.startswith(_want) for label in _failed))

# ================================================================================ output hygiene (last)
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 7 and not any(w in _all for w in COINED + ("555-0142", "test-key-not-real")))
sys.exit(check.finish())
