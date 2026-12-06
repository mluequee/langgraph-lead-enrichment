"""Phase 0: Overture Places coverage test against the Charlotte hand list.

Dev data only. Costs $0: reads the public Overture bucket and local files, no
Brave / Gemini / Hunter / Google calls. Console output is counts only (never
business or owner names); row-level detail goes to data/overture/ (gitignored).
No owner-name column is ever read into or written by this script.

    python eval/overture_coverage.py pull       # NC/SC places -> parquet (+ keyword flag)
    python eval/overture_coverage.py keywords   # keyword_hit counts and category values
    python eval/overture_coverage.py match      # hand list vs Overture: counts + review file

The pure helpers (phone/domain normalisation, generic-word stripping, the
auto-confirm test, one-to-one claiming) are covered offline by
eval/test_overture_coverage.py.
"""
import argparse
import csv
import json
import math
import re
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT_DIR = ROOT / "data" / "overture"
PARQUET = OUT_DIR / "nc_sc_places.parquet"
REVIEW_CSV = OUT_DIR / "review_candidates.csv"
AUTO_CSV = OUT_DIR / "auto_confirmed.csv"
HAND_WORKSHEET = ROOT / "Owner Verification Worksheet.xlsx"   # what build_ground_truth.py reads
HAND_JSON = HERE / "data" / "ground_truth.json"               # build_ground_truth.py output
SOURCE_CSV = ROOT / "MBG_-_Charlotte_Barbershops_-_Charlotte_Barbershops__7_.csv"

RELEASE = "2026-11-18.0"  # docs.overturemaps.org/release-calendar, "Current release" (schema v2.0.0)
S3_GLOB = f"s3://overturemaps-us-west-2/release/{RELEASE}/theme=places/type=place/*"
BBOX = dict(xmin_lo=-84.4, xmin_hi=-75.4, ymin_lo=32.0, ymin_hi=36.6)
PULL_MAX_SECONDS = 30 * 60
PULL_MAX_BYTES = 3 * 1024 ** 3

GENERIC_WORDS = frozenset(
    "barber barbers barbershop shop salon hair studio lounge cuts the llc inc co".split())

SHARED_PLATFORMS = frozenset("""
facebook.com instagram.com tiktok.com x.com twitter.com youtube.com yelp.com
google.com business.site linktr.ee booksy.com squareup.com square.site
vagaro.com styleseat.com fresha.com glossgenius.com schedulicity.com setmore.com
genbook.com mytime.com booker.com acuityscheduling.com thecut.co wixsite.com
godaddysites.com weebly.com wordpress.com squarespace.com
""".split())

NAME_AUTO_MIN = 60    # token_set_ratio a phone/domain hit needs to auto-confirm (or a street-number match)
NAME_CAND_MIN = 50    # token_set_ratio for a same-city/zip review candidate
MAX_CANDIDATES = 3
DOMAIN_ROW_LIMIT = 3  # a registered domain on this many Overture rows counts as shared

CLOSED_RE = re.compile(
    r"\bclosed\b|\bclosure\b|out of business|no longer (open|operating)|permanently closed|defunct",
    re.I)

REVIEW_COLUMNS = [
    "hand_row_id", "hand_business_name", "hand_street_address", "hand_city",
    "overture_id", "overture_name", "overture_street_address", "overture_city",
    "overture_phone", "overture_website", "operating_status", "name_score",
    "street_number_match", "reason",
]


# ------------------------------------------------------------------ pure helpers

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


def street_numbers_match(a, b):
    na, nb = street_number(a), street_number(b)
    return bool(na and nb and na == nb)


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


def norm_city(c):
    return re.sub(r"\s+", " ", (c or "").strip().lower())


def auto_confirm_ok(score, street_match):
    """Name/street half of the auto-confirm rule."""
    return score >= NAME_AUTO_MIN or bool(street_match)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def closed_in_cells(cells):
    """True if any text cell of a truth-set row records the shop as closed."""
    return any(isinstance(v, str) and CLOSED_RE.search(v) for v in cells)


def ov_record(row):
    """Normalise one parquet row (dict) into the slim record the matcher uses."""
    addrs = row.get("addresses") or []
    a0 = addrs[0] if addrs else {}
    phones = [p for p in (norm_phone(x) for x in (row.get("phones") or [])) if p]
    sites = list(row.get("websites") or [])
    zips = {(a.get("postcode") or "")[:5] for a in addrs if a.get("postcode")}
    cities = {norm_city(a.get("locality")) for a in addrs if a.get("locality")}
    return {
        "id": row.get("id"), "name": row.get("name_primary") or "",
        "phones": phones, "websites": sites,
        "domains": {d for d in (registered_domain(u) for u in sites) if d},
        "street": a0.get("freeform") or "", "city": a0.get("locality") or "",
        "zips": zips, "cities": cities,
        "status": row.get("operating_status") or "",
        "conf": row.get("confidence"),
        "has_email": bool(row.get("emails")), "has_social": bool(row.get("socials")),
        "keyword_hit": bool(row.get("keyword_hit")),
        "basic_category": row.get("basic_category"),
    }


# -------------------------------------------------------------------- matching

def build_indexes(ov_rows, shared_domains):
    """phone -> [row keys], key-domain -> [row keys], city -> [..], zip -> [..]."""
    phone, domain, city, zipc = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for rk, r in ov_rows.items():
        for p in set(r["phones"]):
            phone[p].append(rk)
        for d in r["domains"]:
            if d not in SHARED_PLATFORMS and d not in shared_domains:
                domain[d].append(rk)
        for c in r["cities"]:
            city[c].append(rk)
        for z in r["zips"]:
            zipc[z].append(rk)
    return phone, domain, city, zipc


def match_hand_rows(hand, ov_rows, shared_domains):
    """Apply the fixed decision rule. Returns (auto, review).

    hand: list of dicts with id, name, street, city, zip, phone (E.164 or None),
          domain (key domain or None).
    ov_rows: {row_key: ov_record}. shared_domains: registered domains on >= 3 Overture rows.

    auto:   {hand_id: {"ov": row_key, "keys": {"phone"|"domain"}, "score": float,
                       "street_match": bool}}
    review: [{"hand_id", "ov", "reason", "score", "street_match"}]  (nothing here counts)

    Rules (step 5 of the brief):
      c. A phone or domain key AUTO-CONFIRMS only if it hits exactly one Overture row, no
         other hand-list row has a key hit on that Overture row ("claims" it), and name
         score >= NAME_AUTO_MIN or street numbers match.
      d. Rows with no auto-confirm get up to MAX_CANDIDATES same-city/zip rows scoring
         >= NAME_CAND_MIN.
      e. An otherwise-confirmed row whose operating_status is permanently_closed goes to
         review as CLOSED and is not counted.
    A claim is any key hit (phone, or non-shared domain), made before the single-hit test.
    """
    phone_idx, dom_idx, city_idx, zip_idx = build_indexes(ov_rows, shared_domains)
    hits = {}
    claims = defaultdict(set)
    for h in hand:
        ph = list(phone_idx.get(h["phone"], [])) if h.get("phone") else []
        dm = list(dom_idx.get(h["domain"], [])) if h.get("domain") else []
        hits[h["id"]] = (ph, dm)
        for rk in set(ph) | set(dm):
            claims[rk].add(h["id"])

    def pair(h, rk):
        r = ov_rows[rk]
        return name_score(h["name"], r["name"]), street_numbers_match(h["street"], r["street"])

    auto, review = {}, []
    for h in hand:
        ph, dm = hits[h["id"]]
        listed = set()          # ov rows already in review for this hand row

        def add(rk, reason):
            sc, sm = pair(h, rk)
            review.append({"hand_id": h["id"], "ov": rk, "reason": reason,
                           "score": sc, "street_match": sm})
            listed.add(rk)

        singles = {}            # key type -> row key
        if len(ph) == 1:
            singles["phone"] = ph[0]
        if len(dm) == 1:
            singles["domain"] = dm[0]
        if singles:
            targets = set(singles.values())
            if len(targets) > 1:
                for rk in sorted(targets):
                    add(rk, "KEY_CONFLICT")
            else:
                rk = next(iter(targets))
                sc, sm = pair(h, rk)
                if claims[rk] - {h["id"]}:
                    add(rk, "CLAIMED_BY_OTHER_HAND_ROW")
                elif not auto_confirm_ok(sc, sm):
                    add(rk, "NAME_AND_STREET_MISMATCH")
                elif ov_rows[rk]["status"] == "permanently_closed":
                    add(rk, "CLOSED")
                else:
                    auto[h["id"]] = {"ov": rk, "keys": set(singles), "score": sc, "street_match": sm}
                    continue
        else:
            for label, group in (("MULTI_HIT_PHONE", ph), ("MULTI_HIT_DOMAIN", dm)):
                if len(group) > 1:
                    best = sorted(group, key=lambda rk: -pair(h, rk)[0])[:MAX_CANDIDATES]
                    for rk in best:
                        if rk not in listed:
                            add(rk, label)
        # step d: same city or zip, name score >= NAME_CAND_MIN
        pool = set(zip_idx.get(h["zip"], [])) if h.get("zip") else set()
        if h.get("city"):
            pool |= set(city_idx.get(norm_city(h["city"]), []))
        scored = []
        for rk in pool - listed:
            sc = name_score(h["name"], ov_rows[rk]["name"])
            if sc >= NAME_CAND_MIN:
                scored.append((sc, rk))
        scored.sort(key=lambda t: (-t[0], str(t[1])))
        for sc, rk in scored[:MAX_CANDIDATES]:
            add(rk, "NAME_SAME_CITY_OR_ZIP")
    return auto, review


# ------------------------------------------------------------------------ pull

def pull(con=None):
    """Step 3. Pull ALL places in the NC/SC box (no category filter)."""
    import duckdb
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con = con or duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    tmp = OUT_DIR / "nc_sc_places.partial.parquet"
    tmp.unlink(missing_ok=True)
    sql = f"""
    COPY (
      SELECT id,
             names.primary AS name_primary,
             basic_category,
             taxonomy.primary AS taxonomy_primary,
             phones, websites, emails, socials, addresses,
             operating_status, confidence,
             (regexp_matches(coalesce(names.primary,''), '(?i)barber|hair')
              OR regexp_matches(coalesce(basic_category,''), '(?i)barber|hair')
              OR regexp_matches(coalesce(taxonomy.primary,''), '(?i)barber|hair')) AS keyword_hit
      FROM read_parquet('{S3_GLOB}', hive_partitioning=1)
      WHERE bbox.xmin BETWEEN {BBOX['xmin_lo']} AND {BBOX['xmin_hi']}
        AND bbox.ymin BETWEEN {BBOX['ymin_lo']} AND {BBOX['ymin_hi']}
    ) TO '{tmp.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
    """
    err = []

    def run():
        try:
            con.execute(sql)
        except Exception as e:  # interrupted or failed
            err.append(e)

    t0 = time.time()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    while th.is_alive():
        th.join(10)
        elapsed = time.time() - t0
        size = sum(p.stat().st_size for p in OUT_DIR.glob("nc_sc_places.partial*") if p.exists())
        if elapsed > PULL_MAX_SECONDS or size > PULL_MAX_BYTES:
            con.interrupt()
            th.join(30)
            print(f"STOP: pull exceeded limit (elapsed {elapsed:.0f}s, size {size/1e9:.2f} GB). "
                  "Partial file kept for inspection; tell the user.")
            return False
    if err:
        print(f"STOP: pull failed: {type(err[0]).__name__}: {str(err[0])[:300]}")
        return False
    tmp.replace(PARQUET)
    n = duckdb.connect().execute(f"SELECT count(*) FROM read_parquet('{PARQUET.as_posix()}')").fetchone()[0]
    print(f"release: {RELEASE}")
    print(f"rows: {n:,}   file: {PARQUET.stat().st_size/1e6:.1f} MB   elapsed: {time.time()-t0:.0f}s")
    return True


def keyword_summary():
    import duckdb
    con = duckdb.connect()
    p = PARQUET.as_posix()
    n = con.execute(f"SELECT count(*) FROM read_parquet('{p}') WHERE keyword_hit").fetchone()[0]
    print(f"keyword_hit rows: {n:,}")
    for col in ("basic_category", "taxonomy_primary"):
        print(f"distinct {col} among keyword_hit rows:")
        for v, c in con.execute(
                f"SELECT {col}, count(*) c FROM read_parquet('{p}') WHERE keyword_hit "
                f"GROUP BY 1 ORDER BY c DESC").fetchall():
            print(f"  {v}: {c:,}")


# ------------------------------------------------------------------- hand list

def _ckey(name):
    sys.path.insert(0, str(HERE))
    from scoring import norm_tokens
    return " ".join(t for t in norm_tokens(name) if not t.isdigit())


def load_hand_rows():
    """Hand list = the worksheet rows behind eval/data/ground_truth.json (same row ids).

    The worksheet / truth JSON carry no phone, website or street address, so those come
    from the Charlotte source CSV, joined on the normalised business name (the same key
    build_ground_truth.py uses). A name that maps to more than one CSV row cannot be told
    apart without a website in the worksheet and is left unjoined. Only id, business name
    and key are read from the truth JSON; owner fields are never loaded.
    """
    sys.path.insert(0, str(ROOT / "src"))
    import intake
    gt = [{"id": g["id"], "name": g["business_name"], "key": g["key"]}
          for g in json.load(open(HAND_JSON, encoding="utf-8"))]
    with open(SOURCE_CSV, encoding="utf-8-sig", newline="") as f:
        src = list(csv.DictReader(f))
    by = defaultdict(list)
    for r in src:
        by[_ckey(r["business_name"])].append(r)

    closed_ids = truth_closed_ids()
    hand, joined, ambiguous = [], 0, 0
    for g in gt:
        m = by.get(g["key"], [])
        row = {"id": g["id"], "name": g["name"], "street": "", "city": "", "zip": "",
               "state": "", "phone": None, "website": "", "domain": None,
               "joined": False, "closed_in_truth": g["id"] in closed_ids,
               "intake_excluded": False}
        if len(m) == 1:
            r = m[0]
            a = split_address(r["address"])
            row.update(street=a["street"], city=a["city"], zip=a["zip"], state=a["state"],
                       phone=norm_phone(r["phone"]), website=(r["website"] or "").strip(),
                       joined=True)
            row["intake_excluded"] = bool(intake.skip_reason(g["name"], r.get("id", "")))
            joined += 1
        elif len(m) > 1:
            ambiguous += 1
            row["intake_excluded"] = bool(intake.skip_reason(g["name"]))
        else:
            row["intake_excluded"] = bool(intake.skip_reason(g["name"]))
        hand.append(row)
    return hand, {"joined": joined, "ambiguous": ambiguous, "unmatched": len(gt) - joined - ambiguous}


def truth_closed_ids():
    """Ids of worksheet rows whose text records the shop as closed (all cells scanned)."""
    ids = set()
    if HAND_WORKSHEET.exists():
        import openpyxl
        ws = openpyxl.load_workbook(HAND_WORKSHEET, data_only=True)["Verification"]
        for r in ws.iter_rows(min_row=3, values_only=True):
            if r[0] is not None and closed_in_cells(r):
                ids.add(int(float(r[0])))
    return ids


# ----------------------------------------------------------------------- match

def load_overture(hand):
    """One pass over the parquet. Keeps only rows that could matter for this hand list
    (phone, domain, city or zip in common) plus a registered-domain row count for ALL rows."""
    import duckdb
    want_phone = {h["phone"] for h in hand if h["phone"]}
    want_dom = {registered_domain(h["website"]) for h in hand if h["website"]} - {None} - SHARED_PLATFORMS
    want_city = {norm_city(h["city"]) for h in hand if h["city"]}
    want_zip = {h["zip"] for h in hand if h["zip"]}
    cols = ("id, name_primary, basic_category, phones, websites, emails, socials, addresses, "
            "operating_status, confidence, keyword_hit")
    cur = duckdb.connect().execute(f"SELECT {cols} FROM read_parquet('{PARQUET.as_posix()}')")
    names = [d[0] for d in cur.description]
    dom_rows, kept, total = Counter(), {}, 0
    while True:
        chunk = cur.fetchmany(50_000)
        if not chunk:
            break
        for tup in chunk:
            total += 1
            row = dict(zip(names, tup))
            doms = {d for d in (registered_domain(u) for u in (row["websites"] or [])) if d}
            dom_rows.update(doms)          # once per row
            phones = {p for p in (norm_phone(x) for x in (row["phones"] or [])) if p}
            addrs = row["addresses"] or []
            cities = {norm_city(a.get("locality")) for a in addrs if a.get("locality")}
            zips = {(a.get("postcode") or "")[:5] for a in addrs if a.get("postcode")}
            if (phones & want_phone) or (doms & want_dom) or (cities & want_city) or (zips & want_zip):
                kept[total] = ov_record(row)
    return kept, dom_rows, total


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def run_match():
    hand, jstat = load_hand_rows()
    print(f"release: {RELEASE}")
    print(f"hand list: {HAND_WORKSHEET.name} (sheet Verification), via {HAND_JSON.relative_to(ROOT).as_posix()}")
    print(f"hand-list rows: {len(hand)}")
    print("worksheet columns carrying phone / website / street address: none "
          "(name, owner and verdict fields only)")
    print(f"source CSV: {SOURCE_CSV.name}; joined on normalised business name: "
          f"{jstat['joined']} of {len(hand)} (name maps to >1 source row, left unjoined: "
          f"{jstat['ambiguous']}; no source row: {jstat['unmatched']})")
    print(f"  of joined rows: phone {sum(1 for h in hand if h['phone'])}, "
          f"website {sum(1 for h in hand if h['website'])}, "
          f"street address {sum(1 for h in hand if h['street'])}")

    closed = [h for h in hand if h["closed_in_truth"]]
    hand_in = [h for h in hand if not h["closed_in_truth"]]
    print(f"excluded as closed in truth set: {len(closed)}")
    print(f"denominator: {len(hand_in)}")

    kept, dom_rows, total = load_overture(hand_in)
    shared_added = {d for d, c in dom_rows.items() if c >= DOMAIN_ROW_LIMIT and d not in SHARED_PLATFORMS}
    print(f"overture rows scanned: {total:,}; rows kept for matching: {len(kept):,}")
    print(f"registered domains on >= {DOMAIN_ROW_LIMIT} Overture rows added to the shared list: {len(shared_added):,}")

    empty = sum(1 for h in hand_in if not name_tokens(h["name"]))
    for h in hand_in:
        h["domain"] = key_domain(h["website"], shared_added) if h["website"] else None
    print(f"hand rows with a usable domain key (not a shared platform): {sum(1 for h in hand_in if h['domain'])}; "
          f"with a phone key: {sum(1 for h in hand_in if h['phone'])}; "
          f"name empty after generic-word drop: {empty}")

    auto, review = match_hand_rows(hand_in, kept, shared_added)
    by_id = {h["id"]: h for h in hand_in}

    # ---- files (row-level detail; no owner names)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(REVIEW_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, REVIEW_COLUMNS)
        w.writeheader()
        for r in review:
            h, o = by_id[r["hand_id"]], kept[r["ov"]]
            w.writerow({
                "hand_row_id": h["id"], "hand_business_name": h["name"],
                "hand_street_address": h["street"], "hand_city": h["city"],
                "overture_id": o["id"], "overture_name": o["name"],
                "overture_street_address": o["street"], "overture_city": o["city"],
                "overture_phone": ";".join(o["phones"]), "overture_website": ";".join(o["websites"]),
                "operating_status": o["status"], "name_score": f"{r['score']:.0f}",
                "street_number_match": r["street_match"], "reason": r["reason"]})
    with open(AUTO_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["hand_row_id", "hand_business_name", "overture_id", "overture_name",
                    "matched_on", "name_score", "street_number_match", "operating_status"])
        for hid, a in sorted(auto.items()):
            o = kept[a["ov"]]
            w.writerow([hid, by_id[hid]["name"], o["id"], o["name"], "+".join(sorted(a["keys"])),
                        f"{a['score']:.0f}", a["street_match"], o["status"]])

    # ---- step 6 counts
    n_phone = sum(1 for a in auto.values() if a["keys"] == {"phone"})
    n_dom = sum(1 for a in auto.values() if a["keys"] == {"domain"})
    n_both = sum(1 for a in auto.values() if a["keys"] == {"phone", "domain"})
    print(f"auto-confirmed: {len(auto)}  (phone only {n_phone}, domain only {n_dom}, both {n_both})")
    rc = Counter(r["reason"] for r in review)
    print("review rows by reason: " + ", ".join(f"{k} {v}" for k, v in sorted(rc.items())) if rc
          else "review rows by reason: none")
    rev_hand = {r["hand_id"] for r in review}
    print(f"review rows total: {len(review)}; distinct hand-list rows in review: {len(rev_hand)}")
    no_cand = [h for h in hand_in if h["id"] not in auto and h["id"] not in rev_hand]
    print(f"hand-list rows with no candidate at all: {len(no_cand)}")
    lo, hi = wilson(len(auto), len(hand_in))
    print(f"auto-confirmed coverage (a FLOOR, not the result): {len(auto)}/{len(hand_in)} = "
          f"{pct(len(auto), len(hand_in))}, Wilson 95% [{100*lo:.1f}%, {100*hi:.1f}%]")
    exc = {h["id"] for h in hand_in if h["intake_excluded"]}
    a_exc = len(exc & set(auto))
    print(f"memo: intake-excluded non-shop records in the hand list: {len(exc)}; "
          f"auto-confirmed among them: {a_exc}; floor without them: "
          f"{len(auto) - a_exc}/{len(hand_in) - len(exc)} = {pct(len(auto) - a_exc, len(hand_in) - len(exc))}")

    ov_a = [kept[a["ov"]] for a in auto.values()]
    if ov_a:
        print("auto-confirmed rows carrying in Overture: "
              f"phone {sum(1 for o in ov_a if o['phones'])}, website {sum(1 for o in ov_a if o['websites'])}, "
              f"email {sum(1 for o in ov_a if o['has_email'])}, social {sum(1 for o in ov_a if o['has_social'])}")
        print("operating_status: " + ", ".join(f"{k or 'None'} {v}" for k, v in
                                               Counter(o["status"] for o in ov_a).most_common()))
        confs = sorted(o["conf"] for o in ov_a if o["conf"] is not None)
        if len(confs) >= 2:
            q = statistics.quantiles(confs, n=4, method="inclusive")
            print(f"confidence (n={len(confs)}): min {confs[0]:.2f}, Q1 {q[0]:.2f}, median {q[1]:.2f}, "
                  f"Q3 {q[2]:.2f}, max {confs[-1]:.2f}")
        kh = sum(1 for o in ov_a if o["keyword_hit"])
        print(f"keyword_hit: {kh} of {len(ov_a)}")
        nk = Counter(o["basic_category"] for o in ov_a if not o["keyword_hit"])
        print("basic_category of the non-keyword_hit rows: " +
              (", ".join(f"{k or 'None'} {v}" for k, v in nk.most_common()) or "none"))
    print(f"files: {REVIEW_CSV.relative_to(ROOT).as_posix()}, {AUTO_CSV.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pull", "keywords", "match"])
    a = ap.parse_args()
    if a.cmd == "pull":
        ok = pull()
        if ok:
            keyword_summary()
        sys.exit(0 if ok else 1)
    if a.cmd == "keywords":
        keyword_summary()
    if a.cmd == "match":
        run_match()
