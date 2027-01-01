"""Phase 2 Overture source: the frozen source query, the pull, an offline DuckDB connection, and the raw row -> lead
fields converter with provenance (plan sections 4 and 5, protocol sections 3 and 11).

Source query (protocol section 3, frozen): keep a record if taxonomy.primary = 'barber' or names.primary contains
"barber" (case-insensitive), inside the area's box, plus the area's locality and region when it has them. Every area
value and the source glob are BOUND parameters, never formatted into the SQL text; query_sha256() hashes that text.

Network: only pull(), and only with allow_network=True. Every other DuckDB connection in phase 2 code and tests comes
from offline_connection(): extension autoload and autoinstall off, the HTTP, S3 and Hugging Face file systems
disabled, configuration locked.

Converter (row_to_lead): one raw Overture row -> lead_key 'ovt:<id>', SourceFields in lead_state shape (value,
source 'overture', source_url, retrieved_at, source_text) for business_name, address, city, region, postal_code,
phone, website, email, and socials by platform. A delivered value is the raw source value (lists: element 0 in Overture's
order); source_text is the canonical JSON of the raw sub-record it came from (for lists, the whole list). Normalized
forms appear only in `keys` (phone_e164 and root_domain from EVERY list item, via source_match). The email
value is the first one that is not blank; the contact stage reads all of them from its source text (Appendix D, D2(b)).
Rulings of 2026-12-11.

Nothing in this module prints a business name; pull() prints counts only.
"""
import datetime as _dt
import decimal
import hashlib
import json
import math
import os
import re
import threading
import time
from pathlib import Path

import paths
import source_match
from source_areas import Area

OVERTURE_BUCKET = "s3://overturemaps-us-west-2"
SOURCE = "overture"
RELEASE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\.\d+")

# Plan section 4 SELECT list, in its order. DESCRIBE must find every one before the COPY runs.
SELECTED_COLUMNS = ("id", "names", "taxonomy", "basic_category", "brand", "sources", "phones", "websites", "socials",
                    "emails", "addresses", "operating_status", "confidence", "bbox")

PULL_MAX_SECONDS = 30 * 60          # as eval/overture_coverage.pull
PULL_MAX_BYTES = 3 * 1024 ** 3

OFFLINE_CONFIG = {"autoload_known_extensions": False, "autoinstall_known_extensions": False,
                  "allow_community_extensions": False}
# Every remote file system the httpfs extension registers in DuckDB 2.0.1 (http/https, s3, hf).
DISABLED_FILESYSTEMS = ("HTTPFileSystem", "S3FileSystem", "HuggingFaceFileSystem")


class SourceSchemaError(ValueError):
    """The source lacks a column the query selects. Raised before any COPY."""


# ------------------------------------------------------------------------------------------- connections

def offline_connection(database=":memory:"):
    """A DuckDB connection that cannot reach the network and cannot be reconfigured.

    Autoload/autoinstall of extensions off (so httpfs never loads by itself), the remote file systems disabled (so
    even an explicit LOAD httpfs gives no remote read), then lock_configuration, after which no SET or RESET works."""
    import duckdb
    con = duckdb.connect(database, config=dict(OFFLINE_CONFIG))
    con.execute(f"SET disabled_filesystems = '{','.join(DISABLED_FILESYSTEMS)}'")   # constant, not user data
    con.execute("SET lock_configuration = true")
    return con


# ----------------------------------------------------------------------------------------------- query

def check_release(release):
    if not isinstance(release, str) or not RELEASE_RE.fullmatch(release):
        raise ValueError("release must look like 2026-11-18.0 (required, no default)")
    return release


def s3_glob(release):
    """The default source glob: every place file of one Overture release on the public bucket."""
    return f"{OVERTURE_BUCKET}/release/{check_release(release)}/theme=places/type=place/*"


def build_query(area, source_glob):
    """(sql, params) for the source query on one area. Every value is a bound $parameter; the SQL text holds only
    column names, the frozen 'barber' rule, and parameter names. addresses[1] is DuckDB's 1-based first element."""
    if not isinstance(area, Area):
        raise TypeError("area must be a source_areas.Area")
    if not isinstance(source_glob, str) or not source_glob:
        raise ValueError("source_glob must be a non-empty string")
    sql = ("SELECT " + ", ".join(SELECTED_COLUMNS) + "\n"
           "FROM read_parquet($source_glob, hive_partitioning = true)\n"
           "WHERE bbox.xmin BETWEEN $lon_lo AND $lon_hi\n"
           "  AND bbox.ymin BETWEEN $lat_lo AND $lat_hi\n"
           "  AND (taxonomy.primary = 'barber' OR names.primary ILIKE '%barber%')")
    params = {"source_glob": source_glob, "lon_lo": area.lon_lo, "lon_hi": area.lon_hi,
              "lat_lo": area.lat_lo, "lat_hi": area.lat_hi}
    if area.locality is not None:
        sql += "\n  AND lower(addresses[1].locality) = lower($locality)"
        params["locality"] = area.locality
    if area.region is not None:
        # Appendix B10: both sides trimmed, uppercased, one leading "US-" stripped ("TN" and "US-TN" both match).
        sql += "\n  AND regexp_replace(upper(trim(addresses[1].region)), '^US-', '') = $region"
        params["region"] = norm_region(area.region)
    return sql, params


def norm_region(s):
    """Appendix B10: trim, uppercase, strip ONE leading 'US-' ('us-tn ' -> 'TN', 'US-US-TN' -> 'US-TN')."""
    if not isinstance(s, str):
        raise TypeError("region must be a string")
    s = s.strip().upper()
    return s[3:] if s.startswith("US-") else s


def query_sha256(sql):
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def missing_columns(con, source_glob):
    """Selected columns the source does not have, from DESCRIBE (in SELECTED_COLUMNS order)."""
    rows = con.execute("DESCRIBE SELECT * FROM read_parquet($source_glob, hive_partitioning = true)",
                       {"source_glob": source_glob}).fetchall()
    have = {r[0] for r in rows}
    return [c for c in SELECTED_COLUMNS if c not in have]


def require_columns(con, source_glob):
    missing = missing_columns(con, source_glob)
    if missing:
        raise SourceSchemaError(f"source is missing selected column(s): {', '.join(missing)}; nothing was copied")


def fetch_rows(con, sql, params):
    """Run a query and return its rows as dicts (column name -> value)."""
    cur = con.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


# ------------------------------------------------------------------------------------------------ pull

def copy_frame(con, area, source_glob, out, max_seconds=PULL_MAX_SECONDS, max_bytes=PULL_MAX_BYTES):
    """DESCRIBE, then COPY the source query's rows to <out> (parquet, zstd) through a .partial file, with time and size
    limits as eval/overture_coverage.pull. Network-free when `con` is offline_connection() and the glob is local.

    Returns copy_query's result; never prints."""
    sql, params = build_query(area, source_glob)
    require_columns(con, source_glob)                       # stop before the COPY on a missing column
    return copy_query(con, sql, params, out, max_seconds, max_bytes)


def copy_query(con, sql, params, out, max_seconds=PULL_MAX_SECONDS, max_bytes=PULL_MAX_BYTES):
    """COPY any query's rows to <out>, as copy_frame does. Returns {"ok", "rows", "bytes", "elapsed_s", "query_sha256",
    "reason"}; never prints."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".partial")
    tmp.unlink(missing_ok=True)
    copy_sql = f"COPY (\n{sql}\n) TO $out_path (FORMAT PARQUET, COMPRESSION ZSTD)"
    err = []

    def run():
        try:
            con.execute(copy_sql, {**params, "out_path": tmp.as_posix()})
        except Exception as e:  # interrupted or failed
            err.append(e)

    result = {"ok": False, "rows": None, "bytes": None, "elapsed_s": None, "query_sha256": query_sha256(sql),
              "reason": None}
    t0 = time.time()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    while th.is_alive():
        th.join(10)
        elapsed = time.time() - t0
        size = sum(p.stat().st_size for p in out.parent.glob(tmp.name + "*") if p.exists())
        if elapsed > max_seconds or size > max_bytes:
            con.interrupt()
            th.join(30)
            result.update(elapsed_s=round(elapsed), bytes=size,
                          reason=f"limit exceeded (elapsed {elapsed:.0f}s, size {size / 1e9:.2f} GB); partial file kept")
            return result
    result["elapsed_s"] = round(time.time() - t0)
    if err:
        result["reason"] = f"copy failed: {type(err[0]).__name__}"
        return result
    os.replace(tmp, out)
    result.update(ok=True, bytes=out.stat().st_size,
                  rows=con.execute("SELECT count(*) FROM read_parquet($p)", {"p": out.as_posix()}).fetchone()[0])
    return result


def pull(area, release, out, allow_network=False):
    """Pull one area's frame from the public Overture bucket (anonymous read, $0) to <out>.

    Refuses unless allow_network is True (the only network path in phase 2). `release` is required. `out` must be a
    .parquet file inside a folder under <repo>/data/ (gitignored). Prints counts only."""
    if allow_network is not True:
        raise PermissionError("pull() refused: network use needs allow_network=True (Marvin runs the pull himself)")
    if not isinstance(area, Area):
        raise TypeError("area must be a source_areas.Area")
    glob = s3_glob(release)
    out = Path(out)
    if out.suffix != ".parquet":
        raise ValueError("out must be a .parquet file")
    paths.resolve_data_dir(str(out.resolve().parent))      # raises unless inside <repo>/data/<folder>
    import duckdb
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    res = copy_frame(con, area, glob, out)
    if not res["ok"]:
        print(f"STOP: pull did not finish: {res['reason']}. Tell Marvin.")
        return res
    print(f"area: {area.name}   release: {release}   rows: {res['rows']:,}   "
          f"file: {res['bytes'] / 1e6:.1f} MB   elapsed: {res['elapsed_s']}s   query sha256: {res['query_sha256']}")
    return res


# ------------------------------------------------------------------------------------------- converter

def _json_default(o):
    if isinstance(o, decimal.Decimal):
        f = float(o)
        if math.isfinite(f):
            return f
        return str(o)
    if isinstance(o, (_dt.datetime, _dt.date, _dt.time)):
        return o.isoformat()
    if isinstance(o, (bytes, bytearray)):
        return o.hex()
    raise TypeError(f"not JSON-serializable: {type(o).__name__}")


def canonical_json(obj):
    """Canonical JSON: sorted keys, ensure_ascii=False, compact separators. Same text whatever the key order."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default)


def source_url(release, overture_id):
    return f"{OVERTURE_BUCKET}/release/{check_release(release)}/theme=places/type=place/#id={overture_id}"


def _check_retrieved_at(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ValueError("retrieved_at must be an ISO date string, YYYY-MM-DD")
    _dt.date.fromisoformat(v)
    return v


def _text(v):
    """A non-empty string value, else None."""
    return v if isinstance(v, str) and v.strip() else None


def _first(lst):
    return _text(lst[0]) if isinstance(lst, (list, tuple)) and lst else None


def _sub(d, key):
    return d.get(key) if isinstance(d, dict) else None


def _distinct(items):
    seen, out = set(), []
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def social_platform(url):
    """'facebook' for a facebook.com URL: the registered domain's first label, or None if it has none."""
    d = source_match.registered_domain(url)
    return d.split(".")[0] if d else None


def row_to_lead(row, release, retrieved_at):
    """One raw Overture row (dict of the SELECTED_COLUMNS) -> lead fields with provenance.

    Returns {lead_key, overture_id, overture_release, fields, socials, source_license, source_attrs, keys}.
    `fields` and `socials` hold lead_state SourceFields and fit lead_state.initial_state(); a field appears only when
    the record has a value for it. source_license is ONE JSON string (canonical) of the sorted distinct licenses in
    sources[] ('[]' when none)."""
    oid = _text(row.get("id"))
    if oid is None:
        raise ValueError("row has no id")
    _check_retrieved_at(retrieved_at)
    url = source_url(release, oid)

    def field(value, sub_record):
        return {"value": value, "source": SOURCE, "source_url": url, "retrieved_at": retrieved_at,
                "source_text": canonical_json(sub_record)}

    fields = {}
    names = row.get("names")
    if _text(_sub(names, "primary")):
        fields["business_name"] = field(names["primary"], names)

    addresses = row.get("addresses")
    addr = addresses[0] if isinstance(addresses, (list, tuple)) and addresses else None   # SQL addresses[1]
    for fname, key in (("address", "freeform"), ("city", "locality"), ("region", "region"),
                       ("postal_code", "postcode")):
        if _text(_sub(addr, key)):
            fields[fname] = field(addr[key], addr)

    phones, websites, socials_raw = (row.get(k) or [] for k in ("phones", "websites", "socials"))
    if _first(phones):
        fields["phone"] = field(phones[0], list(phones))
    if _first(websites):
        fields["website"] = field(websites[0], list(websites))
    emails = row.get("emails") or []
    first_email = next((e for e in emails if _text(e)), None)
    if first_email:                                      # Appendix D, D2(b): the contact stage checks every one of them
        fields["email"] = field(first_email, list(emails))

    socials = {}
    for u in socials_raw:
        if not _text(u):
            continue
        platform = social_platform(u)
        if platform and platform not in socials:
            socials[platform] = field(u, list(socials_raw))

    licenses = sorted({s["license"] for s in (row.get("sources") or [])
                       if isinstance(s, dict) and _text(s.get("license"))})
    brand = row.get("brand")
    taxonomy = row.get("taxonomy")
    venue = source_match.parse_street(_sub(addr, "freeform") or "")["venue"]
    attrs = {
        "operating_status": row.get("operating_status"),
        "overture_confidence": row.get("confidence"),
        "taxonomy_primary": _sub(taxonomy, "primary"),
        "basic_category": row.get("basic_category"),
        "brand_name": _sub(_sub(brand, "names"), "primary"),
        "brand_wikidata": _sub(brand, "wikidata"),
        "venue": venue or None,
    }
    if isinstance(attrs["overture_confidence"], decimal.Decimal):
        attrs["overture_confidence"] = float(attrs["overture_confidence"])
    keys = {
        "phone_e164": _distinct(source_match.norm_phone(p) for p in phones if _text(p)),
        "root_domain": _distinct(source_match.registered_domain(w) for w in websites if _text(w)),
    }
    return {"lead_key": f"ovt:{oid}", "overture_id": oid, "overture_release": release, "fields": fields,
            "socials": socials, "source_license": canonical_json(licenses), "source_attrs": attrs, "keys": keys}
