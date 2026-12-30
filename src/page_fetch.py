"""Phase 3 own-site fetcher and text extraction (protocol Appendix C, C1 sources and C9 failed reads).

read_site(website, today) reads a shop's own website: the home page, then up to 4 pages of the same root domain linked
from it, one of each kind in C1 order. It returns what was read, what failed and what was not permitted. It decides
nothing about the lead: page identity (C2), the tests and the use of a failed read (C8, C9) belong to later modules.

Not read (C1): any site whose root domain is on source_match.SHARED_PLATFORMS or on NOT_READ_DOMAINS below. Such a
website gets no request at all. robots.txt is obeyed on every host a request goes to. No login, cookie or stored
credential is ever sent. No JavaScript is run.

Outcomes of one page: "read", "failed" (C9), "missing" (a linked page that answers 404 or 410) and "not_permitted" (it
redirects to a listed platform).

Email addresses (Appendix D, D4) are collected beside the page text and are never part of it, so qualify sees exactly what
it saw before. page_emails(page) gives what was read of one page: addresses in the visible text, behind mailto: links and
in the business's own structured data, in reading order, each with a short piece of the page that holds it. They are given
as published; the checks, the tag and the choice of one address belong to the contact stage. An address counts as hidden
from automated readers when it is nowhere written out in the page source (character references, percent codes, split by
tags), is replaced by a protection service, or is spelled in words or brackets. Hidden ones are only counted.

Page content is data only. Nothing here prints or logs, and no exception message is built from a URL or page text.

Limits
- Google content is dropped when it can be recognized: iframes, blocks whose class or id names Google reviews, links to
  Google, and link text about ratings. A Google review pasted into a page as plain text cannot be recognized.
- A platform on neither list is not recognized (C1 says so too).
- A host name is resolved once for the address check and again by the HTTP library. A name server that changes its
  answer in between could get past the check.
- An address that only a script writes is not on the page as read, so it is neither collected nor counted. The count of
  hidden addresses is approximate: "cuts @ example.com" in a sentence counts as one, and a protected address shown twice
  counts twice, because telling them apart would mean decoding them.
- The time budget is checked between requests and between body reads. A name lookup, or a server that sends its headers
  very slowly, can run past it.
"""
import datetime as _dt
import functools
import hashlib
import http.client
import ipaddress
import json
import re
import socket
import time
import urllib.robotparser
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import requests
import urllib3

import source_match

USER_AGENT = "Mozilla/5.0 (compatible; site-reader/1.0)"   # generic: no name, project, email or URL
# robotparser compares only the part of an agent before the first "/", which for USER_AGENT is "Mozilla".
ROBOTS_AGENT = "site-reader"
MAX_PAGE_BYTES = 1_000_000
REQUEST_TIMEOUT_S = 10.0
MAX_REDIRECTS = 5
FETCH_BUDGET_S = 60.0             # all requests of one lead
MAX_CHARS_PER_LEAD = 30_000       # C1
MAX_LINKED_PAGES = 4              # C1
MAX_VALUE_CHARS = 300             # a longer heading or structured-data value is not a short field
MAX_EMAIL_CHARS = 254             # RFC 5321
MAX_PAGE_EMAILS = 100             # one per address and place; the rest of a longer list is not looked at
EMAIL_EXCERPT_CHARS = 300         # D3

# C1, the not-read list. eval/test_page_fetch.py holds it to the committed text.
NOT_READ_DOMAINS: frozenset[str] = frozenset("""
linkedin.com threads.net threads.com pinterest.com nextdoor.com snapchat.com
fb.com fb.me instagr.am youtu.be goo.gl g.page g.co
getsquire.com as.me simplybook.me calendly.com mindbodyonline.com zenoti.com joinblvd.com resurva.com square.online
mangomint.com
linktree.com beacons.ai bio.link lnk.bio
bbb.org yellowpages.com tripadvisor.com foursquare.com mapquest.com groupon.com
wix.com wixstudio.io
""".split())

# C1, the kinds of linked page in their order. The words are C1's own, plus the singular of a plural one ("barber" is
# left out: it is usually part of the shop's name).
LINK_KINDS = ("locations", "about", "services", "news")
LINK_WORDS = {
    "locations": frozenset({"locations", "location", "contact"}),
    "about": frozenset({"about", "team", "barbers"}),
    "services": frozenset({"services", "service", "prices", "price"}),
    "news": frozenset({"blog", "news", "updates", "update"}),
}
# Links to these are files, not pages.
FILE_ENDINGS = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ics", ".vcf", ".doc", ".docx", ".zip",
                ".mp4", ".mov", ".mp3")

# C2 name evidence, for part 2: the text of these tags is given apart in PageText.headings.
HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})

# JSON-LD types whose name, telephone and address are the business's own.
BUSINESS_TYPES = frozenset({"LocalBusiness", "BarberShop", "HealthAndBeautyBusiness", "HairSalon", "BeautySalon",
                            "Organization", "Store", "ProfessionalService"})

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
PAGE_TYPES = frozenset({"", "text/html", "application/xhtml+xml", "text/plain"})


@dataclass(frozen=True)
class RawResponse:
    """One answer, or why there is none. error: None, "timeout", "connection" or "too_large" from a transport;
    fetch adds "private_address", "bad_redirect", "off_domain" and "robots"."""
    status: int | None
    final_url: str | None
    body: bytes
    error: str | None
    location: str | None = None       # the redirect target, as sent
    content_type: str = ""


@dataclass(frozen=True)
class PageEmail:
    """One address as published on one page (D4). An address found in two places is given once for each."""
    address: str
    place: str                                   # "text" | "mailto" | "structured"
    at: int | None                               # where it, or its link, stands in PageText.visible
    source_text: str                             # D3: a short piece of the page that holds the address


@dataclass(frozen=True)
class PageText:
    """The parts of one page. tel_phones holds the numbers behind the page's tel: links ("Call" buttons). They are for
    the C2 phone match only and are never a quote: they are not page text under C1, so they are left out of visible,
    links, page_text() and PageRead.text."""
    title: str
    site_name: str
    sd_names: tuple[str, ...]
    sd_phones: tuple[str, ...]
    sd_addresses: tuple[str, ...]
    headings: tuple[str, ...]                    # also part of visible
    visible: str
    links: tuple[tuple[str, str], ...]           # (absolute url, link text)
    tel_phones: tuple[str, ...]                  # C2 phone match only, never a quote
    emails: tuple[PageEmail, ...] = ()           # the whole page, uncut; page_emails() applies the C1 limit
    hidden_emails: int = 0                       # D4: counted on the whole page, not decoded


@dataclass(frozen=True)
class PageRead:
    page_id: str                                 # "p1" is the home page, then "p2" onward
    kind: str                                    # "home" or one of LINK_KINDS
    url: str
    final_url: str | None
    outcome: str                                 # "read" | "failed" | "missing" | "not_permitted"
    detail: str                                  # "" | "no_response" | "http_<code>" | "robots" | "no_text"
    #                                              | "off_domain" | "refused" | "too_large"
    retrieved_at: str                            # ISO date
    text: str                                    # what the rules and the model see, after the cut
    page: PageText | None                        # uncut
    sha256: str | None                           # of the full text, before the cut


@dataclass(frozen=True)
class SiteRead:
    site: str                                    # "own" | "none" | "not_permitted"
    pages: tuple[PageRead, ...]
    chars_cut: int

    def failed_required(self) -> bool:
        """C9. True when the home page or a selected page could not be read."""
        return any(p.outcome == "failed" for p in self.pages)


Transport = Callable[[str, float], RawResponse]  # one request, no redirect following; injected in tests


# --------------------------------------------------------------------------------------------- which sites

def _is_listed_platform(domain):
    return domain in source_match.SHARED_PLATFORMS or domain in NOT_READ_DOMAINS


def is_own_site(url: str | None) -> bool:
    """C1(b). True when url has a root domain that is on neither list."""
    domain = source_match.registered_domain(url)
    return domain is not None and not _is_listed_platform(domain)


def other_domain_outcome(final_url: str | None) -> tuple[str, str]:
    """(outcome, detail) for a page that redirects to another root domain. Appendix C does not say; this is the reading
    suggested in the phase 3 plan: a listed platform is "not permitted", any other domain is a failed read."""
    if _is_listed_platform(source_match.registered_domain(final_url)):
        return "not_permitted", "off_domain"
    return "failed", "off_domain"


def _clean_url(url):
    """url rebuilt from its parts, without login details and fragment, or None when it is not a usable http(s) address.
    Rebuilding matters: what is checked is then exactly what is requested."""
    try:
        p = urlsplit(url.strip())
        host, port = p.hostname, p.port
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not host or re.search(r"[\\\s@<>]", host):
        return None
    netloc = f"[{host}]" if ":" in host else host
    return urlunsplit((p.scheme, f"{netloc}:{port}" if port else netloc, p.path or "/", p.query, ""))


def _website_url(website):
    """The stored website as an address to ask: http is assumed when no scheme is stored."""
    s = website.strip()
    return s if re.match(r"[A-Za-z][A-Za-z0-9+-]*:(?!\d)", s) else "http://" + s


# ------------------------------------------------------------------------------------------------ requests

def _is_public_ip(ip):
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _host_problem(host, resolve=None):
    """"" for a host whose every address is public, else "private_address", or "connection" when it has none."""
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            found = (resolve or socket.getaddrinfo)(host, None, type=socket.SOCK_STREAM)
            ips = [ipaddress.ip_address(f[4][0].split("%")[0]) for f in found]
        except (OSError, ValueError):
            return "connection"
    if not ips:
        return "connection"
    if not all(_is_public_ip(ip) for ip in ips):
        return "private_address"
    return ""


def is_public_host(host: str, resolve=None) -> bool:
    return _host_problem(host, resolve) == ""


def _hop_problem(url, root_domain, resolve):
    """Why this address may not be requested, or "". A foreign host is refused before its name is looked up."""
    host = urlsplit(url).hostname
    domain = source_match.registered_domain(host)
    if domain is None:                                   # a bare address or a single-label name
        return _host_problem(host, resolve) or "off_domain"
    if domain != root_domain:
        return "off_domain"
    return _host_problem(host, resolve)


def http_get(url: str, timeout: float) -> RawResponse:
    """One GET over the network. Redirects are returned, not followed. The body is read as it arrives and stops at
    MAX_PAGE_BYTES (counted after decompression) or at the first read that ends after timeout seconds in all; one stalled
    read can add at most that long again. The caller checks the address first: fetch does."""
    end = time.monotonic() + timeout
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml", "Accept-Encoding": "gzip, deflate"}
    try:
        with requests.Session() as session:
            session.trust_env = False                    # no .netrc login, no proxy settings
            with session.get(url, headers=headers, timeout=timeout, stream=True, allow_redirects=False) as r:
                location = r.headers.get("Location")
                if location is not None:
                    location = location.encode("latin-1", "replace").decode("utf-8", "replace")
                answer = RawResponse(r.status_code, url, b"", None, location, r.headers.get("Content-Type") or "")
                if r.status_code in REDIRECT_STATUSES:
                    return answer
                body = bytearray()
                while chunk := r.raw.read1(65_536, decode_content=True):
                    body += chunk
                    if len(body) > MAX_PAGE_BYTES:
                        return replace(answer, error="too_large")
                    if time.monotonic() >= end:
                        return replace(answer, error="timeout")
                return replace(answer, body=bytes(body))
    except (requests.Timeout, urllib3.exceptions.TimeoutError, TimeoutError):
        return RawResponse(None, url, b"", "timeout")
    except (requests.RequestException, urllib3.exceptions.HTTPError, http.client.HTTPException, OSError, ValueError):
        return RawResponse(None, url, b"", "connection")


def fetch(url: str, transport: Transport, root_domain: str, deadline: float, *, resolve=None, clock=time.monotonic,
          refuse: Callable[[str], RawResponse | None] | None = None) -> RawResponse:
    """url, following at most MAX_REDIRECTS redirects. Every address on the way is checked before it is requested:
    http or https, the same root domain, public, time left, and refuse(address), which returns None to go ahead."""
    target = None
    for _ in range(MAX_REDIRECTS + 1):
        target = _clean_url(url)
        problem = "bad_redirect" if target is None else _hop_problem(target, root_domain, resolve)
        if problem:
            return RawResponse(None, target, b"", problem)
        refusal = refuse(target) if refuse else None
        if refusal is not None:
            return refusal
        left = deadline - clock()
        if left <= 0:
            return RawResponse(None, target, b"", "timeout")
        resp = replace(transport(target, min(REQUEST_TIMEOUT_S, left)), final_url=target)
        if resp.error or resp.status not in REDIRECT_STATUSES:
            return resp
        if not (resp.location or "").strip():
            break
        try:
            url = urljoin(target, resp.location.strip())
        except ValueError:
            break
    return RawResponse(None, target, b"", "bad_redirect")


def robots_refusal(url: str, transport: Transport, root_domain: str, deadline: float, cache: dict, *, resolve=None,
                   clock=time.monotonic) -> RawResponse | None:
    """None when robots.txt of url's host allows it, else the answer that ends the read. A 4xx allows. A 5xx blocks. No
    answer blocks and keeps its own reason, and so does a robots.txt that redirects to another domain, because then the
    whole site does. cache holds one entry per host for one lead."""
    p = urlsplit(url)
    origin = f"{p.scheme}://{p.netloc}"
    if origin not in cache:
        cache[origin] = fetch(origin + "/robots.txt", transport, root_domain, deadline, resolve=resolve, clock=clock)
    resp = cache[origin]
    blocked = RawResponse(None, url, b"", "robots")
    if resp.error in ("timeout", "connection", "private_address", "off_domain"):
        return resp
    if resp.error or resp.status is None:
        return blocked
    if 400 <= resp.status < 500:
        return None
    if not 200 <= resp.status < 300:
        return blocked
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(resp.body.decode("utf-8-sig", "replace").splitlines())
    if not rules.can_fetch(ROBOTS_AGENT, url):
        return blocked
    return None


# ---------------------------------------------------------------------------------------------- extraction

_DROP_TAGS = frozenset({"script", "style", "noscript", "template", "iframe", "object", "svg", "canvas"})
_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                        "track", "wbr"})
_INLINE_TAGS = frozenset({"a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "data", "del", "dfn", "em", "font", "i",
                          "ins", "kbd", "label", "mark", "q", "s", "samp", "small", "span", "strike", "strong", "sub",
                          "sup", "time", "tt", "u", "var"})
_IMPLIED_END_TAGS = frozenset({"p", "li", "dt", "dd", "td", "th", "tr", "option"})   # end when the same tag starts again
_WRAPPER_TAGS = frozenset({"html", "body", "main"})      # never dropped for a class or a style
_HIDDEN_STYLE_RE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
# Class or id of a block that shows Google reviews: the plain wording, and the prefixes of common review plugins.
_GOOGLE_BLOCK_RE = re.compile(r"google[-_ ]?(?:business[-_ ]?)?(?:review|rating|testimonial|badge)"
                              r"|(?:review|rating)s?[-_]?(?:from[-_]|by[-_])?google"
                              r"|\bwp-gr\b|\bgrw-|\bti-widget\b|trustindex", re.I)
_GOOGLE_DOMAINS = frozenset({"goo.gl", "g.page", "g.co", "googleusercontent.com", "googleapis.com"})
_RATING_TEXT_RE = re.compile(r"\b(?:reviews?|ratings?|rated|stars|google)\b", re.I)
_INVISIBLE_RE = re.compile("[\x00\u00ad\u200b-\u200d\u2060\ufeff]")
_META_CHARSET_RE = re.compile(rb"<meta[^>]{0,500}?charset\s*=\s*[\"']?\s*([\w-]+)", re.I)
_CHARSETS = {"utf-8": "utf-8", "utf8": "utf-8", "iso-8859-1": "cp1252", "latin1": "cp1252", "us-ascii": "cp1252",
             "ascii": "cp1252", "windows-1252": "cp1252", "cp1252": "cp1252"}     # as browsers read them


def _is_google(url):
    domain = source_match.registered_domain(url) or ""
    return domain.startswith("google.") or domain in _GOOGLE_DOMAINS


def _lines(text):
    """text with invisible characters removed, spaces collapsed and blank lines dropped."""
    text = _INVISIBLE_RE.sub("", text).encode("utf-8", "replace").decode("utf-8")
    return "\n".join(x for x in (" ".join(line.split()) for line in text.split("\n")) if x)


def _one_line(text):
    return " ".join(_lines(text).split())


class _PageParser(HTMLParser):
    """Collects visible text, title, og:site_name, headings, links, tel: numbers, mailto: links and raw JSON-LD blocks. Open
    tags are kept on a stack, so a dropped block that is never closed ends with its parent."""

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base, self.title, self.site_name = base_url, None, ""
        self.parts, self.headings, self.links, self.blocks = [], [], [], []
        self.tels = {}                                   # number in E.164, or as given when it has none -> as given
        self.mails, self.protected = [], 0               # [href, first part, end part] of visible mailto: links
        self._stack, self._open = [], Counter()          # stack of (tag, "drop" | "hide" | "")
        self._skips = Counter()                          # how many open tags drop or hide their content
        self._after_end = False                          # an inline tag has just ended, with no text since
        self._title = self._ld = self._heading = self._link = None

    def _skip_kind(self, tag, attrs):
        if tag in _DROP_TAGS:
            return "drop"
        if tag in _WRAPPER_TAGS:
            return ""
        if _GOOGLE_BLOCK_RE.search(f"{attrs.get('class') or ''} {attrs.get('id') or ''}"):
            return "drop"
        if "hidden" in attrs or _HIDDEN_STYLE_RE.search(attrs.get("style") or ""):
            return "hide"
        return ""

    def _absolute(self, href):
        try:
            return _clean_url(urljoin(self.base, href.strip()))
        except ValueError:
            return None

    def handle_starttag(self, tag, attrs):
        attrs = dict(reversed(attrs))                    # the first of a repeated attribute counts
        if tag in _VOID_TAGS:
            if tag in ("br", "hr"):
                self.parts.append("\n")
            elif tag == "base" and attrs.get("href"):
                self.base = self._absolute(attrs["href"]) or self.base
            elif tag == "meta" and not self.site_name \
                    and (attrs.get("property") or attrs.get("name") or "").strip().lower() == "og:site_name":
                self.site_name = _one_line(attrs.get("content") or "")
            return
        if tag in _IMPLIED_END_TAGS and self._stack and self._stack[-1][0] == tag:
            self._pop()
        if tag not in _INLINE_TAGS and tag not in _DROP_TAGS:
            self.parts.append("\n")
        elif self._after_end and tag in _INLINE_TAGS:
            self.parts.append(" ")                       # "</a><a>": separate on screen, so separate here
        if tag == "a":
            self._close_link()
        if tag in HEADING_TAGS:
            self._close_heading()
        if not self._skips["drop"]:
            if tag == "script" and (attrs.get("type") or "").strip().lower() == "application/ld+json":
                self._ld = []
            elif tag == "title" and self.title is None:
                self._title = []
            elif tag == "a" and attrs.get("href"):
                self._link = (attrs["href"], len(self.parts))
                self._add_tel(attrs["href"].strip())
            elif tag in HEADING_TAGS:
                self._heading = len(self.parts)
        kind = self._skip_kind(tag, attrs)
        if not kind and not self._skips["hide"] and not self._skips["drop"]:
            self._add_mail(tag, attrs)
        self._stack.append((tag, kind))
        self._open[tag] += 1
        self._skips[kind] += 1

    def handle_endtag(self, tag):
        if self._open[tag]:                              # an end tag that closes nothing is ignored
            while self._pop() != tag:
                pass
        if tag in _INLINE_TAGS:
            self._after_end = True
        elif tag not in _DROP_TAGS:
            self.parts.append("\n")

    def _pop(self):
        tag, kind = self._stack.pop()
        self._open[tag] -= 1
        self._skips[kind] -= 1
        if tag == "script" and self._ld is not None:
            self.blocks.append("".join(self._ld))
            self._ld = None
        elif tag == "title" and self._title is not None:
            self.title, self._title = _one_line("".join(self._title)), None
        elif tag == "a":
            self._close_link()
        elif tag in HEADING_TAGS:
            self._close_heading()
        return tag

    def _add_tel(self, href):
        if href[:4].lower() != "tel:":
            return
        number = _one_line(unquote(href[4:])).lstrip("/")
        if re.search(r"[0-9]", number) and len(number) <= MAX_VALUE_CHARS:
            self.tels.setdefault(source_match.norm_phone(number) or number, number)

    def _add_mail(self, tag, attrs):
        """A mailto: link, or an address a protection service has replaced. A protected word inside a protected link is
        the same address."""
        href = (attrs.get("href") or "").strip() if tag == "a" else ""
        if href[:7].lower() == "mailto:":
            self.mails.append([href, len(self.parts), None])
        elif _PROTECTED_LINK in href or ("data-cfemail" in attrs and _PROTECTED_LINK not in (self._link or ("",))[0]):
            self.protected += 1

    def _close_link(self):
        if self._link is None:
            return
        if self.mails and self.mails[-1][2] is None:
            self.mails[-1][2] = len(self.parts)
        (href, start), self._link = self._link, None
        url, text = self._absolute(href), _one_line("".join(self.parts[start:]))
        if url is None:
            return
        if not _is_google(url):
            self.links.append((url, text))
        elif _RATING_TEXT_RE.search(text):               # a rating is Google's; a street address is the shop's own
            self.parts[start:] = [" "] * (len(self.parts) - start)

    def _close_heading(self):
        if self._heading is not None:
            self.headings.append((self._heading, len(self.parts)))
            self._heading = None

    def handle_data(self, data):
        self._after_end = False
        if self._ld is not None:
            self._ld.append(data)
        elif self._title is not None:
            self._title.append(data)
        elif not self._skips["drop"] and not self._skips["hide"]:
            self.parts.append(re.sub(r"\s+", " ", data))

    def finish(self):
        while self._stack:
            self._pop()

    def heading_texts(self):
        texts = (_one_line("".join(self.parts[a:b])) for a, b in self.headings)
        return tuple(t for t in texts if t and len(t) <= MAX_VALUE_CHARS)


def _decode(body, content_type):
    if body.startswith((b"\xff\xfe", b"\xfe\xff")):
        return body.decode("utf-16", "replace")
    if body.startswith(b"\xef\xbb\xbf"):
        return body.decode("utf-8-sig", "replace")
    m = re.search(r"charset\s*=\s*[\"']?\s*([\w-]+)", content_type, re.I)
    if not m:
        m = _META_CHARSET_RE.search(body[:4096])
    name = m.group(1) if m else ""
    declared = _CHARSETS.get((name.decode("ascii", "replace") if isinstance(name, bytes) else name).lower())
    if declared:
        return body.decode(declared, "replace")
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1252", "replace")


def _strings(v):
    """The usable strings of a JSON-LD value: a string, a number or a list of them."""
    out = []
    for x in v if isinstance(v, list) else [v]:
        if isinstance(x, int) and not isinstance(x, bool):
            x = str(x)
        x = _one_line(x) if isinstance(x, str) else ""
        if x and len(x) <= MAX_VALUE_CHARS:
            out.append(x)
    return out


def _addresses(v):
    """One line per address of a JSON-LD address value: 'street, city, region postal'."""
    out = []
    for a in v if isinstance(v, list) else [v]:
        if isinstance(a, dict):
            street, city, region, postal = (" ".join(_strings(a.get(k))) for k in
                                            ("streetAddress", "addressLocality", "addressRegion", "postalCode"))
            a = ", ".join(x for x in (street, city, f"{region} {postal}".strip()) if x)
        out += _strings(a)
    return out


def _nodes(blocks):
    """The nodes of the JSON-LD blocks. Read like source_option_c: a top-level object, a list, or an @graph; nothing nested
    deeper."""
    for block in blocks:
        try:
            doc = json.loads(block, strict=False)
        except (ValueError, RecursionError):
            continue
        for top in doc if isinstance(doc, list) else [doc]:
            if isinstance(top, dict):
                graph = top.get("@graph")
                yield from (n for n in (top, *(graph if isinstance(graph, list) else [graph])) if isinstance(n, dict))


def _business_nodes(blocks):
    for node in _nodes(blocks):
        if {re.sub(r"^https?://schema\.org/", "", t) for t in _strings(node.get("@type"))} & BUSINESS_TYPES:
            yield node


def _structured(blocks):
    """(names, phones, addresses) of the business nodes, without repeats."""
    names, phones, addresses = {}, {}, {}
    for node in _business_nodes(blocks):
        names.update(dict.fromkeys(_strings(node.get("name"))))
        phones.update(dict.fromkeys(_strings(node.get("telephone"))))
        addresses.update(dict.fromkeys(_addresses(node.get("address"))))
    return tuple(names), tuple(phones), tuple(addresses)


# ------------------------------------------------------------------------------------ email addresses (D4)

_PROTECTED_LINK = "/cdn-cgi/l/email-protection"          # Cloudflare's; the word shown in its place has data-cfemail
# Every repeat is bounded and no address starts inside a longer run of address characters: a hostile page stays cheap,
# and an address is never cut to a shorter one that belongs to someone else.
_LOCAL = r"(?<![\w.+%&@-])\w[\w.+%&'-]{0,63}"
_LABEL = r"[\w-]{1,63}"
_EMAIL_RE = re.compile(rf"{_LOCAL}@(?:{_LABEL}\.){{1,8}}[^\W\d_]{{2,63}}(?!\w)")
_AT = r"(?: ?[\[({<] ?(?:at|@) ?[\])}>] ?| @ |@)"
_DOT = r"(?: ?[\[({<] ?(?:dot|\.) ?[\])}>] ?| dot |\.)"
_SPELLED_RE = re.compile(rf"{_LOCAL}(?:{_AT}{_LABEL}(?:{_DOT}{_LABEL}){{1,7}}| at {_LABEL}(?: dot {_LABEL}){{1,7}})(?!\w)",
                         re.I)


def _recipients(value):
    """The addresses of a mailto: link or an email value, as published. Bad syntax is kept for the free checks to count."""
    out = []
    for part in re.split("[,;]", unquote(re.sub(r"^\s*mailto:/*", "", value, flags=re.I).split("?")[0])):
        named = re.search("<([^<>]*)>", part)
        part = _one_line(named[1] if named else part)
        if part.strip("@") and "@" in part and len(part) <= MAX_EMAIL_CHARS:
            out.append(part)
    return out


def _structured_emails(blocks):
    """The email values of the business nodes and of their contact points."""
    out = []
    for node in _business_nodes(blocks):
        points = node.get("contactPoint")
        for holder in (node, *(points if isinstance(points, list) else [points])):
            if isinstance(holder, dict):
                out += [a for v in _strings(holder.get("email")) for a in _recipients(v)]
    return out


def _places_in_text(parts, starts, visible):
    """For each start (an index into parts, rising): the index in visible of the first character shown from there on.
    Counted in characters that are not spaces, the only ones _lines keeps one for one."""
    wanted, shown, i = [], 0, 0
    for start in starts:
        for part in parts[i:start]:
            shown += len("".join(_INVISIBLE_RE.sub("", part).split()))
        i = start
        wanted.append(shown)
    solid = [k for k, c in enumerate(visible) if not c.isspace()] if wanted else []
    return [solid[n] if n < len(solid) else len(visible) for n in wanted]


def _around(text, start, length):
    """A piece of text of at most EMAIL_EXCERPT_CHARS with the address in the middle."""
    side = (EMAIL_EXCERPT_CHARS - length) // 2
    return text[max(0, start - side):start + length + side].strip()


def _emails(p, visible, source):
    """(addresses in reading order, number of hidden ones). source is the page as sent, in lower case: an address that is
    not written out in it was hidden, whatever the parser made of it."""
    found = [(m.start(), 0, m[0], None) for m in _EMAIL_RE.finditer(visible) if len(m[0]) <= MAX_EMAIL_CHARS]
    places = _places_in_text(p.parts, [m[1] for m in p.mails], visible)
    found += [(at, 1, a, mail) for at, mail in zip(places, p.mails) for a in _recipients(mail[0])]
    found.sort(key=lambda x: x[:2])
    found += [(None, 2, a, None) for a in _structured_emails(p.blocks)]
    first = {}
    for at, rank, address, mail in found:
        first.setdefault((address.lower(), rank), (at, address, mail))
    emails, hidden = [], set()
    for (_, rank), (at, address, mail) in list(first.items())[:MAX_PAGE_EMAILS]:
        if address.lower() in source:
            if rank == 0:
                text = _around(visible, at, len(address))
            elif rank == 1:
                text = f'{_one_line("".join(p.parts[mail[1]:mail[2]]))[:120]} <mailto:{address}>'.strip()
            else:
                text = f'"email": "{address}"'
            emails.append(PageEmail(address, ("text", "mailto", "structured")[rank], at, text))
        else:
            hidden.add(address.lower())
    spelled = {m[0].lower() for m in _SPELLED_RE.finditer(visible) if re.search(r"[ \[({<]", m[0])}
    return tuple(emails), len(hidden) + len(spelled) + p.protected


def page_emails(page: "PageRead") -> tuple[PageEmail, ...]:
    """The addresses on what was read of a page (D2(a)): none for a page that was not read or was cut to nothing, and none
    that stands past the C1 character limit. Page identity (C2) is the caller's to check."""
    if page.outcome != "read" or not page.text:
        return ()
    visible, full = page.page.visible, len(page_text(page.page))
    if len(page.text) < full:
        limit = len(page.text) - (full - len(visible))
        kept = []
        for e in page.page.emails:
            if e.place == "text" and e.at + len(e.address) <= limit:
                kept.append(replace(e, source_text=_around(visible[:limit], e.at, len(e.address))))
            elif e.place == "structured" or (e.place == "mailto" and e.at < limit):
                kept.append(e)
        return tuple(kept)
    return page.page.emails


def extract_text(body: bytes, base_url: str, content_type: str = "") -> PageText:
    """The parts of one page that C1 allows. Never raises on page content."""
    p, source = _PageParser(base_url), _decode(body, content_type)
    try:
        p.feed(source)
        p.close()
    except (AssertionError, ValueError, IndexError):     # hostile markup: keep what came before it
        pass
    p.finish()
    names, phones, addresses = _structured(p.blocks)
    visible = _lines("".join(p.parts))
    return PageText(p.title or "", p.site_name, names, phones, addresses, p.heading_texts(), visible, tuple(p.links),
                    tuple(p.tels.values()), *_emails(p, visible, source.lower()))


def page_text(page: PageText) -> str:
    """C1 page text: title, site name, structured-data name, phone and address, then the visible text."""
    return "\n".join(x for x in (page.title, page.site_name, *page.sd_names, *page.sd_phones, *page.sd_addresses,
                                 page.visible) if x)


# ----------------------------------------------------------------------------------------------- the site

def _page_key(url):
    """What makes two addresses the same page: scheme, "www.", a trailing slash and an index file do not count."""
    p = urlsplit(url)
    host = (p.hostname or "").removeprefix("www.")
    path = re.sub(r"/(?:index\.(?:html?|php))?$", "", p.path, flags=re.I)
    return host, path, p.query


def _words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def select_links(page: PageText, root_domain: str, home_urls: tuple[str, ...]) -> list[tuple[str, str]]:
    """C1. [(kind, url)]: the first link of each kind, in LINK_KINDS order, on the same root domain. A link is of a kind
    when its text or its path holds one of the kind's words. The home page (home_urls: as asked and as
    answered) is never chosen, and a page chosen for one kind is not chosen again for another."""
    taken = {_page_key(u) for u in home_urls}
    candidates = []
    for url, text in page.links:
        path = urlsplit(url).path
        if source_match.registered_domain(url) == root_domain and not path.lower().endswith(FILE_ENDINGS):
            candidates.append((url, _words(text) | _words(unquote(path))))
    chosen = []
    for kind in LINK_KINDS:
        for url, words in candidates:
            if words & LINK_WORDS[kind] and _page_key(url) not in taken:
                taken.add(_page_key(url))
                chosen.append((kind, url))
                break
    return chosen[:MAX_LINKED_PAGES]


_ERROR_DETAILS = {"timeout": "no_response", "connection": "no_response", "private_address": "refused",
                  "bad_redirect": "refused", "too_large": "too_large", "robots": "robots"}


def _judge(kind, resp):
    """(outcome, detail, PageText or None) of one answer (C9)."""
    if resp.error == "off_domain":
        return *other_domain_outcome(resp.final_url), None
    if resp.error or resp.status is None:
        return "failed", _ERROR_DETAILS.get(resp.error, "no_response"), None
    if kind != "home" and resp.status in (404, 410):
        return "missing", f"http_{resp.status}", None
    if not 200 <= resp.status < 300:
        return "failed", f"http_{resp.status}", None
    if resp.content_type.split(";")[0].strip().lower() not in PAGE_TYPES:
        return "failed", "no_text", None
    page = extract_text(resp.body, resp.final_url, resp.content_type)
    if not page.visible:                                 # a title alone is the shell of a page that needs scripts
        return "failed", "no_text", None
    return "read", "", page


def read_site(website: str | None, today: str, transport: Transport = http_get, *, resolve=None,
              clock=time.monotonic) -> SiteRead:
    """Read a lead's own website (C1). today is the ISO date recorded on every page."""
    _dt.date.fromisoformat(today)
    root_domain = source_match.registered_domain(website)
    if root_domain is None:
        return SiteRead("none", (), 0)
    if not is_own_site(website):
        return SiteRead("not_permitted", (), 0)
    deadline = clock() + FETCH_BUDGET_S
    refuse = functools.partial(robots_refusal, transport=transport, root_domain=root_domain, deadline=deadline, cache={},
                               resolve=resolve, clock=clock)
    pages, left, cut = [], MAX_CHARS_PER_LEAD, 0

    def read(kind, url):
        nonlocal left, cut
        resp = fetch(url, transport, root_domain, deadline, resolve=resolve, clock=clock, refuse=refuse)
        outcome, detail, page = _judge(kind, resp)
        full = page_text(page) if page else ""
        text = full[:left]
        left -= len(text)
        cut += len(full) - len(text)
        pages.append(PageRead(f"p{len(pages) + 1}", kind, url, resp.final_url, outcome, detail, today, text, page,
                              hashlib.sha256(full.encode("utf-8")).hexdigest() if page else None))
        return pages[-1]

    url = _website_url(website)
    home = read("home", _clean_url(url) or url)
    if home.outcome == "not_permitted":
        return SiteRead("not_permitted", tuple(pages), cut)
    if home.page:
        for kind, link in select_links(home.page, root_domain, (home.url, home.final_url)):
            read(kind, link)
    return SiteRead("own", tuple(pages), cut)
