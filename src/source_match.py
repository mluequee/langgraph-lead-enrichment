"""Phase 2 matching keys and rules for sourced leads (Appendix B, rules B2 and B4 to B7, as amended by B11 on
2026-12-19: one lead per location).

Pure functions, no I/O, no network. Two parts:

1. A tested copy of the phase 0 helpers in eval/overture_coverage.py (norm_phone, registered_domain, key_domain,
   SHARED_PLATFORMS, GENERIC_WORDS, name_tokens, name_score, street_number, split_address). eval/test_source_match.py
   holds them to the originals; the allowed differences are listed there. src/ never imports eval/, so this is a copy,
   not an import (plan decision 2).
2. The phase 2 rules:
   - B4 venue-first parsing (`parse_street`), B5 address key and street number (`addr_key`, `make_record`).
   - B2 option C matching against Overture leads (`option_c_rules`, `match_option_c`). B11(b): a phone or root domain
     matches only at the same location (`same_location`), or when the find has no address key.
   - B6 address-level dedupe with group formation by direct pairs only (`dedupe`), the no-number rule, the
     "same street and ZIP, numbers differ" sets and the "linked but not a clique" sets. B11(a): a phone or root domain
     links two records only at the same location; records at different addresses, with no address key, or with
     differing street numbers are never linked.
   - B11(c) locations per root domain (`domain_location_counts`), the input of intake's shared-domain rule.
   - B7: a shared phone, domain or address never confirms on its own; every rule also needs name agreement.

Rulings of 2026-12-10 applied here (to be written into Appendix B before it is committed):
   R2  A record joins a "numbers differ" set only if it scores >= 90 by name against another member, or (B11(a)) it
       shares a phone or root-domain link with another member at the name score B6(b) requires; one set per address
       key; a blocked no-number record is included.
   R3  The (a)-only links of a blocked no-number record are dropped first. A connected set of records becomes a group
       only if every pair in it meets (a) or (b) directly; otherwise no group forms and the set is counted as
       "linked but not a clique".
   R4  The unstripped-name fallback applies to B2 and B6. When it is used and the evidence is address only, both
       street numbers must be present and equal.
   R5  A root domain on 3 or more frame records never links two records, in B6(b) as in B2(b). This limit counts
       records; intake's shared-domain rule counts locations (B11(c)).
   R6  When the unstripped-name fallback is used, every B2 and B6 rule needs a name score of 90 or more, the phone-
       and domain-backed ones included; 60 applies only to the generic-stripped comparison.

Thresholds: 60 for phone- or domain-backed matches on generic-stripped names (phase 0 NAME_AUTO_MIN), 90 for
address-only evidence and for every rule when the unstripped fallback is used (R6).
Record keys (lead_key values) are opaque here; no name is printed or logged by this module.
"""
import hashlib
import re
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations

# ------------------------------------------------------------------ copied from eval/overture_coverage.py

GENERIC_WORDS = frozenset(
    "barber barbers barbershop shop salon hair studio lounge cuts the llc inc co".split())

SHARED_PLATFORMS = frozenset("""
facebook.com instagram.com tiktok.com x.com twitter.com youtube.com yelp.com
google.com business.site linktr.ee booksy.com squareup.com square.site
vagaro.com styleseat.com fresha.com glossgenius.com schedulicity.com setmore.com
genbook.com mytime.com booker.com acuityscheduling.com thecut.co wixsite.com
godaddysites.com weebly.com wordpress.com squarespace.com
""".split())

NAME_KEY_MIN = 60       # phone- or domain-backed match (phase 0 NAME_AUTO_MIN)
NAME_ADDR_MIN = 90      # address-only evidence
DOMAIN_ROW_LIMIT = 3    # a registered domain on this many frame records never links two records


def norm_phone(raw, region="US"):
    """E.164 string for a US phone, or None. Fast path for numbers already in +1XXXXXXXXXX."""
    if not raw:
        return None
    s = str(raw).strip()
    if re.fullmatch(r"\+1[2-9]\d{9}", s):
        return s
    import phonenumbers
    try:
        n = phonenumbers.parse(s, region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_possible_number(n):
        return None
    e164 = phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)
    # 7-digit local numbers parse as "possible" but are not matchable keys.
    return e164 if re.fullmatch(r"\+1\d{10}", e164) else None


@lru_cache(maxsize=1)
def _extractor():
    import tldextract
    # Bundled public-suffix snapshot only: no network fetch.
    return tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


@lru_cache(maxsize=500_000)
def registered_domain(url):
    """Registered domain (example.com) of a URL or bare host, or None."""
    if not url:
        return None
    e = _extractor()(str(url).strip())
    if not e.domain or not e.suffix:
        return None
    return f"{e.domain}.{e.suffix}".lower()


def key_domain(url, shared=frozenset()):
    """Registered domain usable as a match key: None for shared platforms or shared domains."""
    d = registered_domain(url)
    if d is None or d in SHARED_PLATFORMS or d in shared:
        return None
    return d


def name_tokens(name):
    """Lowercase alphanumeric tokens with the generic words dropped (apostrophes joined)."""
    s = re.sub(r"['’`]", "", (name or "").lower())
    return [t for t in re.split(r"[^a-z0-9]+", s) if t and t not in GENERIC_WORDS]


def name_score(a, b):
    """rapidfuzz token_set_ratio (0-100) on generic-stripped names; 0 if either is empty."""
    from rapidfuzz import fuzz
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return 0.0
    return float(fuzz.token_set_ratio(" ".join(ta), " ".join(tb)))


def street_number(street):
    m = re.match(r"\s*(\d+)", street or "")
    return m.group(1) if m else None


def split_address(addr):
    """'123 Main St, Charlotte, NC 28202, USA' -> street/city/state/zip (blank when absent)."""
    parts = [p.strip() for p in (addr or "").split(",")]
    if parts and parts[-1].upper() in ("USA", "US", "UNITED STATES"):
        parts = parts[:-1]
    out = {"street": parts[0] if parts else "", "city": "", "state": "", "zip": ""}
    if len(parts) >= 3:
        out["city"] = parts[-2]
    if len(parts) >= 2:
        m = re.match(r"([A-Za-z]{2})\s+(\d{5})", parts[-1])
        if m:
            out["state"], out["zip"] = m.group(1).upper(), m.group(2)
    return out


# ------------------------------------------------------------------ names (unstripped fallback, R4)

def raw_name_tokens(name):
    """name_tokens without dropping the generic words."""
    s = re.sub(r"['’`]", "", (name or "").lower())
    return [t for t in re.split(r"[^a-z0-9]+", s) if t]


def key_min(fallback):
    """R6. Name score a phone- or domain-backed rule needs: 60 on generic-stripped names, 90 under the fallback."""
    return NAME_ADDR_MIN if fallback else NAME_KEY_MIN


def compare_names(a, b):
    """(score, fallback). The generic-stripped score; when stripping leaves either name empty, the unstripped
    names are compared instead and fallback is True (B6, R4). 0.0 if a name is empty even unstripped."""
    if name_tokens(a) and name_tokens(b):
        return name_score(a, b), False
    from rapidfuzz import fuzz
    ra, rb = raw_name_tokens(a), raw_name_tokens(b)
    if not ra or not rb:
        return 0.0, True
    return float(fuzz.token_set_ratio(" ".join(ra), " ".join(rb))), True


# ------------------------------------------------------------------ addresses (B4, B5)

# A comma part "begins with a house number" when it starts with digits (optionally one letter, a range such as
# 100-102, or a hyphen and one letter: C20(b)) followed by whitespace and more text. A part that is only digits (a
# bare ZIP) is not a street line.
_HOUSE_RE = re.compile(r"\s*\d+[A-Za-z]?(?:-(?:\d+[A-Za-z]?|[A-Za-z]))?\s+\S")
_LEADING_NUMBER_RE = re.compile(r"^\s*\d+[A-Za-z]?(?:-(?:\d+[A-Za-z]?|[A-Za-z]))?\s+")

# USPS Publication 28, appendix C1 (street suffixes) and C2/B (directionals): common forms only.
STREET_SUFFIXES = {
    "alley": "aly", "aly": "aly", "avenue": "ave", "ave": "ave", "av": "ave", "aven": "ave", "avn": "ave",
    "boulevard": "blvd", "blvd": "blvd", "boul": "blvd", "bypass": "byp", "byp": "byp",
    "center": "ctr", "centre": "ctr", "ctr": "ctr", "circle": "cir", "cir": "cir", "circ": "cir",
    "court": "ct", "ct": "ct", "cove": "cv", "cv": "cv", "crossing": "xing", "xing": "xing",
    "drive": "dr", "dr": "dr", "drv": "dr", "expressway": "expy", "expy": "expy", "freeway": "fwy", "fwy": "fwy",
    "highway": "hwy", "hwy": "hwy", "hiway": "hwy", "lane": "ln", "ln": "ln", "loop": "loop",
    "parkway": "pkwy", "pkwy": "pkwy", "pky": "pkwy", "pike": "pike", "place": "pl", "pl": "pl",
    "plaza": "plz", "plz": "plz", "road": "rd", "rd": "rd", "route": "rte", "rte": "rte",
    "square": "sq", "sq": "sq", "street": "st", "st": "st", "str": "st", "terrace": "ter", "ter": "ter",
    "trail": "trl", "trl": "trl", "turnpike": "tpke", "tpke": "tpke", "way": "way", "wy": "way",
}
DIRECTIONS = {
    "north": "n", "n": "n", "south": "s", "s": "s", "east": "e", "e": "e", "west": "w", "w": "w",
    "northeast": "ne", "ne": "ne", "northwest": "nw", "nw": "nw",
    "southeast": "se", "se": "se", "southwest": "sw", "sw": "sw",
}
# Unit designators: everything from the first one onward is dropped (never at the first position).
UNIT_WORDS = frozenset(
    "suite ste unit apt apartment rm room bldg building fl floor lot spc space trlr dept #".split())


def parse_street(freeform):
    """B4. {'venue', 'street', 'number'} from a freeform address.

    The street line is the first comma-separated part that begins with a house number; parts before it are the venue
    (stored, never part of the address key). If no part begins with a number, the first part is the street and the
    number is empty. The number is the leading run of digits of the chosen street line (B5): '100A' -> '100'.
    """
    parts = [p.strip() for p in (freeform or "").split(",") if p.strip()]
    for i, p in enumerate(parts):
        if _HOUSE_RE.match(p):
            return {"venue": ", ".join(parts[:i]), "street": p, "number": street_number(p) or ""}
    return {"venue": "", "street": parts[0] if parts else "", "number": ""}


def norm_street_name(street_line):
    """B5. Street name without the house number: lowercase, suffix and direction words standardized, unit dropped."""
    s = _LEADING_NUMBER_RE.sub("", street_line or "", count=1).lower()
    s = s.replace("#", " # ")
    s = re.sub(r"[.'’`]", "", s)
    toks = [t for t in re.split(r"[^a-z0-9#]+", s) if t]
    for i, t in enumerate(toks):
        if i > 0 and t in UNIT_WORDS:
            toks = toks[:i]
            break
    return " ".join(STREET_SUFFIXES.get(t, DIRECTIONS.get(t, t)) for t in toks)


def zip5(postcode):
    m = re.match(r"\s*(\d{5})", str(postcode or ""))
    return m.group(1) if m else ""


def addr_key(street_line, postcode):
    """B5. 'normalized street name|ZIP5', or None when either part is missing (no address evidence then)."""
    name, z = norm_street_name(street_line), zip5(postcode)
    if not name or not z:
        return None
    return f"{name}|{z}"


def make_record(key, name, phones=(), websites=(), freeform="", postcode=""):
    """The slim record the B2/B6 rules compare. key is the lead_key (opaque); websites are raw URLs."""
    p = parse_street(freeform)
    return {
        "key": key,
        "name": name or "",
        "phones": frozenset(e for e in (norm_phone(x) for x in phones or ()) if e),
        "domains": frozenset(d for d in (registered_domain(u) for u in websites or ()) if d),
        "venue": p["venue"],
        "street": p["street"],
        "number": p["number"],
        "addr_key": addr_key(p["street"], postcode),
    }


def domain_record_counts(records):
    """Counter {registered domain: number of records carrying it}, each domain counted once per record. The counting
    rule of the B2(b)/B6(b) linking limit (frame_shared_domains, limit 3). Intake's shared-domain rule counts
    locations, not records: domain_location_counts (B11(c))."""
    c = Counter()
    for r in records:
        c.update(frozenset(r["domains"]))
    return c


def domain_location_counts(records):
    """B11(c). Counter {registered domain: number of distinct locations carrying it}. A location is an address key plus
    a street number, so duplicate records of one location count once. A record with no address key adds none; a record
    with no street number adds none when a numbered record with that domain has the same address key (two no-number
    records alone on one key are one location: ruling of 2026-12-20). The input of intake's shared-domain rule
    (e2e_db.domain_frame_count); the threshold is intake's."""
    numbers = defaultdict(set)                                 # (domain, address key) -> street numbers ('' for none)
    for r in records:
        if r["addr_key"]:
            for d in frozenset(r["domains"]):
                numbers[(d, r["addr_key"])].add(r["number"] or "")
    c = Counter()
    for (d, _), nums in numbers.items():
        c[d] += len(nums - {""}) or 1
    return c


def frame_shared_domains(records, limit=DOMAIN_ROW_LIMIT):
    """Registered domains on `limit` or more records (counted once per record)."""
    return frozenset(d for d, n in domain_record_counts(records).items() if n >= limit)


def _key_domains(r, shared):
    return {d for d in r["domains"] if d not in SHARED_PLATFORMS and d not in shared}


def links(r1, r2, shared=frozenset()):
    """Key links between two records: subset of {'phone', 'domain'} (B2(a)(b), B6(b)). Never enough alone (B7)."""
    out = set()
    if r1["phones"] & r2["phones"]:
        out.add("phone")
    if _key_domains(r1, shared) & _key_domains(r2, shared):
        out.add("domain")
    return out


def same_location(r1, r2):
    """B11(a)(b). True when both records have the same address key and their street numbers are equal or one is empty.
    False when either has no address key."""
    n1, n2 = r1["number"], r2["number"]
    return bool(r1["addr_key"]) and r1["addr_key"] == r2["addr_key"] and (n1 == n2 or not n1 or not n2)


# ------------------------------------------------------------------ B2: option C find vs Overture leads

def option_c_rules(find, ov, shared=frozenset()):
    """Which of B2 (a), (b), (c) a find meets against one Overture record, as a tuple of letters. B11(b): (a) and (b)
    also need the same location, or a find with no address key (its site gave no street or no ZIP). An Overture record
    with no address key is never matched by (a) or (b) to a find that has one."""
    score, fallback = compare_names(find["name"], ov["name"])
    lk = links(find, ov, shared)
    place_ok = not find["addr_key"] or same_location(find, ov)
    met = []
    if "phone" in lk and place_ok and score >= key_min(fallback):
        met.append("a")
    if "domain" in lk and place_ok and score >= key_min(fallback):
        met.append("b")
    # (c) already needs both numbers present and equal, so R4's fallback condition adds nothing here.
    if (find["addr_key"] and find["addr_key"] == ov["addr_key"]
            and find["number"] and find["number"] == ov["number"] and score >= NAME_ADDR_MIN):
        met.append("c")
    return tuple(met)


def match_option_c(find, overture_records, shared_domains=None, held=frozenset()):
    """B2. Match one option C find (fields from the shop's own site) against the area's Overture leads.

    shared_domains: domains on 3 or more frame records (computed from overture_records when None).
    held: lead keys that already hold a Place ID.
    Returns {'status': 'matched'|'ambiguous'|'none', 'lead_key', 'how', 'candidates'}: matched only when exactly one
    Overture lead meets (a), (b) or (c) and it holds no Place ID yet; two or more, or a holder, is ambiguous.
    """
    shared = frame_shared_domains(overture_records) if shared_domains is None else frozenset(shared_domains)
    qual = []
    for ov in overture_records:
        met = option_c_rules(find, ov, shared)
        if met:
            qual.append((ov["key"], met))
    qual.sort()
    candidates = [k for k, _ in qual]
    if not qual:
        return {"status": "none", "lead_key": None, "how": (), "candidates": []}
    if len(qual) > 1 or qual[0][0] in held:
        return {"status": "ambiguous", "lead_key": None, "how": (), "candidates": candidates}
    return {"status": "matched", "lead_key": qual[0][0], "how": qual[0][1], "candidates": candidates}


# ------------------------------------------------------------------ B6: address-level dedupe

def dedupe_pair(r1, r2, shared=frozenset()):
    """B6 for one pair: {'score', 'fallback', 'links', 'a', 'b', 'numbers_differ', 'numbers_differ_set'}. B11(a): 'b'
    also needs the same location. 'numbers_differ_set': same address key, differing non-empty numbers, and either a name
    score >= 90 (R2) or a phone or root-domain link at the name score (b) requires; such a pair is never merged."""
    score, fallback = compare_names(r1["name"], r2["name"])
    lk = links(r1, r2, shared)
    n1, n2 = r1["number"], r2["number"]
    if fallback:
        numbers_ok = bool(n1 and n2 and n1 == n2)              # R4: address only + fallback needs both, equal
    else:
        numbers_ok = n1 == n2 or not n1 or not n2              # B5: equal or one empty
    same_key = bool(r1["addr_key"]) and r1["addr_key"] == r2["addr_key"]
    linked = bool(lk) and score >= key_min(fallback)             # R6
    numbers_differ = bool(n1 and n2 and n1 != n2)
    return {
        "score": score,
        "fallback": fallback,
        "links": lk,
        "a": same_key and numbers_ok and score >= NAME_ADDR_MIN,
        "b": linked and same_location(r1, r2),                   # B11(a)
        "numbers_differ": numbers_differ,
        "numbers_differ_set": same_key and numbers_differ and (score >= NAME_ADDR_MIN or linked),
    }


def group_id(keys):
    """Stable id of a B6 group, from its sorted lead keys."""
    return "addr:" + hashlib.sha256("\n".join(sorted(keys)).encode("utf-8")).hexdigest()[:16]


def dedupe(records, shared_domains=None):
    """B6 over the whole frame. records: make_record() dicts with unique keys.

    Returns:
      groups               sorted lists of keys; each member is DUPLICATE_ADDRESS (intake skips all)
      group_of             {key: group_id}
      numbers_differ_sets  one sorted key list per address key (R2, B11(a)), blocked no-number records included
      not_clique_sets      connected sets that are not cliques (R3): no group, every record stays a lead
      blocked_no_number    keys of no-number records blocked by the no-number rule
      pairs                {(k1, k2): dedupe_pair(...)} for every candidate pair (same address key, phone or domain)
    """
    by_key = {}
    for r in records:
        if r["key"] in by_key:
            raise ValueError("duplicate record key")
        by_key[r["key"]] = r
    shared = frame_shared_domains(records) if shared_domains is None else frozenset(shared_domains)

    # Candidate pairs: records sharing an address key, a phone or a key domain. Only an address-key pair can meet (a) or
    # (b) (B11(a)); the others are kept in `pairs` so a caller can see what they share.
    buckets = defaultdict(set)
    for k, r in by_key.items():
        if r["addr_key"]:
            buckets[("addr", r["addr_key"])].add(k)
        for p in r["phones"]:
            buckets[("phone", p)].add(k)
        for d in _key_domains(r, shared):
            buckets[("domain", d)].add(k)
    cand = set()
    for ks in buckets.values():
        cand.update(combinations(sorted(ks), 2))
    pairs = {pk: dedupe_pair(by_key[pk[0]], by_key[pk[1]], shared) for pk in sorted(cand)}

    edges = {}
    for pk, pr in pairs.items():
        kinds = {x for x in ("a", "b") if pr[x]}
        if kinds:
            edges[pk] = kinds

    # No-number rule (B6, R3): a no-number record that meets (a) with records whose non-empty numbers differ merges
    # with none of them through (a); only its (b) links stay.
    blocked = []
    for k, r in sorted(by_key.items()):
        if r["number"]:
            continue
        nums = {by_key[o]["number"] for pk, kinds in edges.items() if "a" in kinds and k in pk
                for o in pk if o != k and by_key[o]["number"]}
        if len(nums) >= 2:
            blocked.append(k)
    for k in blocked:
        for pk in [pk for pk in edges if k in pk]:
            edges[pk] = edges[pk] - {"a"}
            if not edges[pk]:
                del edges[pk]

    # Connected sets; a set is a group only if every pair in it is linked directly (no chaining).
    parent = {k: k for k in by_key}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    comps = defaultdict(list)
    for k in by_key:
        comps[find(k)].append(k)
    groups, not_clique = [], []
    for members in comps.values():
        if len(members) < 2:
            continue
        members = sorted(members)
        if all(pk in edges for pk in combinations(members, 2)):
            groups.append(members)
        else:
            not_clique.append(members)
    groups.sort()
    not_clique.sort()
    group_of = {k: group_id(g) for g in groups for k in g}

    # "Same street and ZIP, numbers differ" sets (B6, R2, B11(a)): per address key, pairs with different non-empty
    # numbers and either a name score >= 90 or a phone or domain link at the (b) name score (dedupe_pair's
    # 'numbers_differ_set'); plus blocked no-number records there and their numbered partners.
    per_key = defaultdict(set)
    for (k1, k2), pr in pairs.items():
        if pr["numbers_differ_set"]:
            per_key[by_key[k1]["addr_key"]].update((k1, k2))
    for k in blocked:
        ak = by_key[k]["addr_key"]
        per_key[ak].add(k)
        for (k1, k2), pr in pairs.items():
            if k in (k1, k2) and pr["a"]:
                other = k2 if k1 == k else k1
                if by_key[other]["number"]:
                    per_key[ak].add(other)
    numbers_differ_sets = sorted(sorted(v) for v in per_key.values())

    return {
        "groups": groups,
        "group_of": group_of,
        "numbers_differ_sets": numbers_differ_sets,
        "not_clique_sets": not_clique,
        "blocked_no_number": blocked,
        "pairs": pairs,
    }
