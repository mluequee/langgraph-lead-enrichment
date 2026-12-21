"""Phase 2 option C (protocol Appendix B1 to B3, B7, section 11; plan sections 3, 5 and 9): discovery hits -> the
shop's own website -> fields -> B2 match against the area's Overture leads -> a Place ID link or a gpl: lead.

What Google gives (section 11). A discovery hit is read for exactly two keys, `place_id` and `website`; nothing else
in a hit is read, stored or used. The website only tells the fetcher where to look. Name, phone, address and website
of a lead come from the shop's own site: the website stored is the FINAL URL actually fetched, never the hit's value.
No latitude or longitude. The Place ID lives in leads.place_id (a gpl: lead) or option_c_links (a matched Overture
lead), never in lead_fields.

Interfaces only. Discovery (discover(area) -> iterable of hit dicts) and Fetcher (callable url -> {"final_url",
"text"} or None on any failure). FakeDiscovery and FakeFetcher are the test doubles. This module imports no network
library and holds no real client or fetcher; a live rehearsal is a later, separately approved step.

Parser (parse_site). Standard library html.parser only. It reads JSON-LD blocks (<script type="application/ld+json">:
one object, a list, or an object's @graph) whose @type is, or lists, one of BUSINESS_TYPES: name, telephone (a string
or a list), address (PostalAddress: streetAddress, addressLocality, addressRegion, postalCode); the href of tel: links
(phones); og:site_name (a name fallback). Nothing else: not <title>, not body text, not other scripts, comments or
attributes. Input over MAX_PAGE_BYTES is truncated first; bad JSON is ignored; broken HTML never raises. A value
longer than MAX_VALUE_CHARS is not a field. A phone is kept only when source_match.norm_phone reads it as a US number.
Each field carries its snippet (the source_text): for JSON-LD the canonical JSON of the business node cut to the keys
read; for a tag the tag's own text (or canonical JSON of the attribute when the raw tag does not hold the value
verbatim, e.g. after entity decoding). Page content is data only: no model, no instruction reading.

run_option_c (one transaction, all or nothing). Per hit, in discovery order:
  1. place_id must be a non-empty string without surrounding spaces (ValueError otherwise; nothing is written).
  2. a Place ID already seen in this list               -> rejected_repeat (handled once)
  3. a Place ID already in leads.place_id or option_c_links -> already_known (nothing fetched or written)
  4. B3: no website, or a website whose registered domain is a shared platform (source_match.SHARED_PLATFORMS), or a
     fetch whose final URL is on one (or has no registered domain) -> no_own_website (nothing kept but the count)
  5. fetch; fetch failed (None, or no usable final_url) or no usable field on the page -> site_unreadable (the lead is
     still matched and, unmatched, written with the fields the site gave: possibly none)
  6. B2 as amended by B11(b) (source_match.match_option_c) against the Overture leads of the area's latest overture run, with
     held = Overture leads that already hold a Place ID (updated as this run links them) and the shared-domain list
     taken from the area's frame (e2e_db.union_frame_keys) as it stands before the run:
       matched   -> option_c_links(place_id, lead key, how, run_id); the Overture lead's oc_match = 'matched'
       ambiguous -> a gpl: lead, oc_match 'ambiguous';  none -> a gpl: lead, oc_match 'none'
Then: frame_members(run_id) = the gpl: leads this run wrote; B6 over the area's frame (e2e_db.recompute_address_groups,
the Overture load's own code); schema_meta "option_c_counts:<run_id>" = canonical JSON of the counts; a source_runs
row (kind option_c, release NULL, query_sha256 = sha256 of QUERY_TEXT, rows_read = hits, inserted = leads written,
updated 0, unchanged = already_known, rejected = rejected_repeat, frame_sha256 of the area's frame at the end).
Discovery, fetching and parsing happen before the write transaction opens; the known-Place-ID check is repeated inside
it.

Counts (returned): hits = matched + ambiguous + none + no_own_website + already_known + rejected_repeat;
matched_a/b/c count the rules a match met (one match can count under several); site_unreadable is a subset of
matched + ambiguous + none; leads_written = ambiguous + none.

Matching uses every phone the site gave; a stored gpl: lead keeps its first phone only (one phone field), so B6 over
the frame sees that one. The freeform address for matching is "street, city, region postal" when the site gave a
street, else empty (no address evidence). B11(b): a phone or root domain matches only an Overture lead at the same
address key with equal (or one empty) street numbers; a find with no address key (no street or no ZIP on its site) is
matched on phone or root domain and name alone.

Nothing here prints or logs; an error message never holds a field value or a Place ID.
"""
import datetime as _dt
import hashlib
import json
import platform
from collections.abc import Callable, Iterable, Mapping
from html.parser import HTMLParser
from typing import Optional, Protocol

import e2e_db
import lead_state
import source_job
import source_match
from source_overture import canonical_json

RUN_KIND = "option_c"
SITE_SOURCE = "option_c_site"
QUERY_TEXT = "option_c:barber shop"
QUERY_SHA256 = hashlib.sha256(QUERY_TEXT.encode("utf-8")).hexdigest()
COUNTS_META_PREFIX = "option_c_counts:"
BUSINESS_TYPES = frozenset({"LocalBusiness", "BarberShop", "HealthAndBeautyBusiness", "HairSalon", "BeautySalon"})
LD_JSON_TYPE = "application/ld+json"
MAX_PAGE_BYTES = 1_000_000
MAX_VALUE_CHARS = 300
MAX_TAG_SNIPPET = 2_000
COUNT_KEYS = ("hits", "matched", "matched_a", "matched_b", "matched_c", "ambiguous", "none", "no_own_website",
              "site_unreadable", "already_known", "rejected_repeat", "leads_written")
PARSE_KEYS = ("name", "phones", "street", "city", "region", "postal_code")


# --------------------------------------------------------------------------------------------- interfaces

class Discovery(Protocol):
    """Finds candidate shops for an area. Each hit is a mapping; only its 'place_id' and 'website' are read."""

    def discover(self, area) -> Iterable[Mapping]:
        ...


Fetcher = Callable[[str], Optional[dict]]   # url -> {"final_url": str, "text": str} or None on any failure


class FakeDiscovery:
    """TEST DOUBLE: returns the given hits, in order, for any area. No network."""

    def __init__(self, hits):
        self._hits = list(hits)
        self.calls = 0

    def discover(self, area):
        self.calls += 1
        return list(self._hits)


class FakeFetcher:
    """TEST DOUBLE: url -> the page given for that url ({"final_url", "text"}), or None. Records the urls asked for
    (never printed). No network."""

    def __init__(self, pages):
        self._pages = dict(pages)
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        page = self._pages.get(url)
        return None if page is None else dict(page)


# ------------------------------------------------------------------------------------------------- parser

def _attr(attrs, name):
    for k, v in attrs:
        if k == name:
            return v
    return None


class _SiteParser(HTMLParser):
    """Collects raw JSON-LD block texts, tel: hrefs and og:site_name contents. Everything else is dropped: text
    outside a JSON-LD script, other scripts and styles (CDATA content), comments, and every other attribute."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.tels = []                  # (href, raw start tag)
        self.og_names = []              # (content, raw start tag)
        self._ld = None

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            t = _attr(attrs, "type")
            self._ld = [] if isinstance(t, str) and t.strip().lower() == LD_JSON_TYPE else None
        elif tag == "a":
            href = _attr(attrs, "href")
            if isinstance(href, str) and href.strip().lower().startswith("tel:"):
                self.tels.append((href.strip(), self.get_starttag_text() or ""))
        elif tag == "meta":
            prop = _attr(attrs, "property") or _attr(attrs, "name")
            content = _attr(attrs, "content")
            if isinstance(prop, str) and prop.strip().lower() == "og:site_name" and isinstance(content, str):
                self.og_names.append((content, self.get_starttag_text() or ""))

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            if self._ld is not None:
                self.blocks.append("".join(self._ld))
            self._ld = None


def _page_text(text):
    """str (at most MAX_PAGE_BYTES of UTF-8) from str or bytes; '' for anything else."""
    if isinstance(text, (bytes, bytearray)):
        raw = bytes(text[:MAX_PAGE_BYTES])
    elif isinstance(text, str):
        raw = text.encode("utf-8", "replace")[:MAX_PAGE_BYTES]
    else:
        return ""
    return raw.decode("utf-8", "ignore")


def _value(v):
    """A usable field value: a non-blank string of at most MAX_VALUE_CHARS (kept as given), else None."""
    return v if isinstance(v, str) and v.strip() and len(v) <= MAX_VALUE_CHARS else None


def _types(node):
    t = node.get("@type")
    return [t] if isinstance(t, str) else [x for x in t if isinstance(x, str)] if isinstance(t, list) else []


def _is_business(node):
    return any(t in BUSINESS_TYPES for t in _types(node))


def _scalar_or_strings(v):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, list):
        return [x for x in v if isinstance(x, str)]
    return None


def _address_of(node):
    a = node.get("address")
    if isinstance(a, list):
        a = next((x for x in a if isinstance(x, dict)), None)
    if not isinstance(a, dict):
        return None
    t = a.get("@type")
    if t is not None and not (t == "PostalAddress" or (isinstance(t, list) and "PostalAddress" in t)):
        return None
    return a


def _projection(node):
    """The business node cut to the keys read (scalars and lists of strings only): the JSON-LD snippet."""
    out = {}
    for k in ("@type", "name", "telephone"):
        if k in node:
            v = _scalar_or_strings(node[k])
            if v is not None:
                out[k] = v
    a = _address_of(node)
    if a is not None:
        out["address"] = {k: _scalar_or_strings(a[k]) for k in
                          ("@type", "streetAddress", "addressLocality", "addressRegion", "postalCode")
                          if k in a and _scalar_or_strings(a[k]) is not None}
    return canonical_json(out)


def _business_nodes(block):
    try:
        doc = json.loads(block)
    except (ValueError, RecursionError):
        return []
    tops = doc if isinstance(doc, list) else [doc]
    nodes = []
    for t in tops:
        if not isinstance(t, dict):
            continue
        nodes.append(t)
        g = t.get("@graph")
        if isinstance(g, list):
            nodes.extend(x for x in g if isinstance(x, dict))
        elif isinstance(g, dict):
            nodes.append(g)
    return [n for n in nodes if _is_business(n)]


def _tag_snippet(raw_tag, value, attr_doc):
    if raw_tag and len(raw_tag) <= MAX_TAG_SNIPPET and value in raw_tag:
        return raw_tag
    return canonical_json(attr_doc)


def empty_parse():
    return {"name": None, "phones": [], "street": None, "city": None, "region": None, "postal_code": None,
            "snippets": {"name": None, "phones": [], "street": None, "city": None, "region": None,
                         "postal_code": None}}


def parse_site(text, final_url=None):
    """Fields from one page of the shop's own site (see the module docstring for what is read). final_url is the
    page's address; it is not a field source here. Never raises on page content."""
    out = empty_parse()
    p = _SiteParser()
    try:
        p.feed(_page_text(text))
        p.close()
    except Exception:              # html.parser on hostile input: keep what was collected before the failure
        pass
    nodes = []
    for block in p.blocks:
        try:
            nodes.extend((n, _projection(n)) for n in _business_nodes(block))
        except (RecursionError, TypeError, ValueError):
            continue
    sn = out["snippets"]

    for n, proj in nodes:                                       # name: first business node with one
        v = _value(n.get("name"))
        if v:
            out["name"], sn["name"] = v, proj
            break
    if out["name"] is None:                                     # og:site_name fallback
        for content, raw in p.og_names:
            v = _value(content)
            if v:
                out["name"] = v
                sn["name"] = _tag_snippet(raw, v, {"meta": {"property": "og:site_name", "content": v}})
                break

    for n, proj in nodes:                                       # address: first business node with a PostalAddress
        a = _address_of(n)
        if a is None:
            continue
        pc = a.get("postalCode")
        if isinstance(pc, int) and not isinstance(pc, bool):
            pc = str(pc)
        got = {"street": _value(a.get("streetAddress")), "city": _value(a.get("addressLocality")),
               "region": _value(a.get("addressRegion")), "postal_code": _value(pc)}
        if any(got.values()):
            for k, v in got.items():
                if v:
                    out[k], sn[k] = v, proj
            break

    seen = set()

    def add_phone(raw, snippet):
        v = _value(raw)
        e = source_match.norm_phone(v) if v else None
        if e and e not in seen:
            seen.add(e)
            out["phones"].append(v)
            sn["phones"].append(snippet)

    for n, proj in nodes:                                       # phones: JSON-LD telephone(s), then tel: links
        tel = n.get("telephone")
        for raw in ([tel] if isinstance(tel, str) else tel if isinstance(tel, list) else []):
            add_phone(raw, proj)
    for href, raw_tag in p.tels:
        v = href[4:].strip()
        if v:
            add_phone(v, _tag_snippet(raw_tag, v, {"a": {"href": href}}))
    return out


def has_fields(parsed):
    """True when the page gave at least one usable field."""
    return bool(parsed["name"] or parsed["phones"] or parsed["street"] or parsed["city"] or parsed["region"]
                or parsed["postal_code"])


# ---------------------------------------------------------------------------------------------- find, B3

def own_domain(url):
    """B3. The registered domain of url when it is a website on the shop's own domain; None for no URL, no
    registered domain, or a shared (booking or social) platform."""
    if not isinstance(url, str) or not url.strip():
        return None
    d = source_match.registered_domain(url)
    if d is None or d in source_match.SHARED_PLATFORMS:
        return None
    return d


def site_to_find(place_id, parsed, final_url, today):
    """One find from what the own site gave: {'key', 'fields', 'record', 'venue'}.

    fields: lead_state SourceFields (source option_c_site, source_url = final_url, retrieved_at = today, source_text =
    the snippet); website = final_url when there is one. record: source_match.make_record (key 'gpl:<place id>',
    every phone, websites [final_url], freeform 'street, city, region postal' when the site gave a street)."""
    key = e2e_db.OPTION_C_PREFIX + place_id
    sn = parsed["snippets"]

    def sf(value, text):
        return lead_state.source_field(value, SITE_SOURCE, final_url, today, text)

    fields = {}
    if parsed["name"]:
        fields["business_name"] = sf(parsed["name"], sn["name"])
    for fname, pkey in (("address", "street"), ("city", "city"), ("region", "region"),
                        ("postal_code", "postal_code")):
        if parsed[pkey]:
            fields[fname] = sf(parsed[pkey], sn[pkey])
    if parsed["phones"]:
        fields["phone"] = sf(parsed["phones"][0], sn["phones"][0])
    if final_url:
        fields["website"] = sf(final_url, final_url)
    street = parsed["street"] or ""
    tail = " ".join(x for x in (parsed["region"], parsed["postal_code"]) if x)
    freeform = ", ".join(x for x in (street, parsed["city"], tail) if x) if street else ""
    record = source_match.make_record(key, parsed["name"] or "", parsed["phones"], [final_url] if final_url else [],
                                      freeform, parsed["postal_code"] or "")
    return {"key": key, "fields": fields, "record": record, "venue": source_match.parse_street(street)["venue"]}


def _place_id(hit):
    pid = hit["place_id"] if isinstance(hit, Mapping) and "place_id" in hit else None
    if not isinstance(pid, str) or not pid or pid.strip() != pid:
        raise ValueError("a discovery hit has no usable Place ID")
    return pid


def _page_parts(page):
    """(final_url, text) of a fetch result; (None, None) when the fetch failed or gave no usable final URL."""
    if not isinstance(page, Mapping):
        return None, None
    final_url = page.get("final_url")
    if not isinstance(final_url, str) or not final_url.strip():
        return None, None
    return final_url, page.get("text")


# ---------------------------------------------------------------------------------------------------- run

def run_option_c(conn, area, discovery, fetcher, run_id=None, today=None):
    """One option C run for an area (an Area or its name). Returns the counts dict (COUNT_KEYS). Prints nothing."""
    area_name = getattr(area, "name", area)
    if not isinstance(area_name, str) or not area_name:
        raise ValueError("area must be an Area or an area name")
    today = source_job.check_date(today or _dt.date.today().isoformat())
    run_id = run_id or source_job.new_run_id(RUN_KIND)
    counts = dict.fromkeys(COUNT_KEYS, 0)

    # ---- before the transaction: discovery, B3, fetch, parse (no writes)
    known = e2e_db.known_place_ids(conn)
    seen, prepared = set(), []
    for hit in discovery.discover(area):
        counts["hits"] += 1
        pid = _place_id(hit)
        if pid in seen:
            counts["rejected_repeat"] += 1
            continue
        seen.add(pid)
        if pid in known:
            counts["already_known"] += 1
            continue
        website = hit.get("website")
        if own_domain(website) is None:
            counts["no_own_website"] += 1
            continue
        final_url, text = _page_parts(fetcher(website))
        if final_url is not None and own_domain(final_url) is None:
            counts["no_own_website"] += 1                   # redirected to a platform (or to no registered domain)
            continue
        parsed = parse_site(text, final_url) if final_url is not None else empty_parse()
        prepared.append((pid, final_url, parsed, final_url is None or not has_fields(parsed)))

    # ---- one transaction: match, write, frame, B6, counts, run row
    started = e2e_db.now_utc()
    with e2e_db.transaction(conn):
        e2e_db.insert_run(conn, {"run_id": run_id, "area": area_name, "kind": RUN_KIND, "release": None,
                                 "query_sha256": QUERY_SHA256, "code_commit": source_job.git_commit(),
                                 "python_version": platform.python_version(), "started_at": started})
        known = e2e_db.known_place_ids(conn)
        ov_records = e2e_db.overture_match_records(conn, area_name)
        shared = source_match.frame_shared_domains(
            e2e_db.match_records(conn, e2e_db.union_frame_keys(conn, area_name)))
        held = set(e2e_db.held_lead_keys(conn))
        written = []
        for pid, final_url, parsed, unreadable in prepared:
            if pid in known:                                # stored since the check above
                counts["already_known"] += 1
                continue
            built = site_to_find(pid, parsed, final_url, today)
            if unreadable:
                counts["site_unreadable"] += 1
            m = source_match.match_option_c(built["record"], ov_records, shared_domains=shared, held=frozenset(held))
            if m["status"] == "matched":
                e2e_db.add_option_c_link(conn, pid, m["lead_key"], m["how"], run_id)
                e2e_db.set_oc_match(conn, m["lead_key"], "matched")
                held.add(m["lead_key"])
                counts["matched"] += 1
                for rule in m["how"]:
                    counts["matched_" + rule] += 1
                continue
            socials = {}
            rs = e2e_db.rows_from_option_c(pid, built["fields"], socials, {"venue": built["venue"] or None})
            if e2e_db.upsert_lead(conn, rs, area_name, run_id, started) != "inserted":
                raise RuntimeError("an option C lead already existed for a Place ID that was not known")
            e2e_db.set_oc_match(conn, built["key"], m["status"])
            counts[m["status"]] += 1
            written.append(built["key"])
        counts["leads_written"] = len(written)
        e2e_db.add_frame_members(conn, run_id, written)
        e2e_db.recompute_address_groups(conn, area_name)
        e2e_db.insert_meta(conn, COUNTS_META_PREFIX + run_id, canonical_json(counts))
        e2e_db.finish_run(conn, run_id, e2e_db.now_utc(), counts["hits"], len(written), 0, counts["already_known"],
                          counts["rejected_repeat"], e2e_db.frame_sha256(e2e_db.union_frame_keys(conn, area_name)))
    return counts
