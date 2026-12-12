"""Phase 2 end-to-end database (plan section 5): schema, versioned migrations, idempotent loads, rows <-> LeadState,
graph results, frame queries and the field evidence check.

One SQLite file per area (`<area.data_dir>/e2e.db`; never `leads.db`). Nothing here touches the network, and nothing
here prints a business or owner name: evidence_check() prints counts only, every other function prints nothing.

Idempotency (plan section 5, rulings of 2026-12-11):
- A load runs inside one transaction (`transaction()`); an exception rolls everything back.
- leads: INSERT ... ON CONFLICT(lead_key) DO UPDATE ... WHERE excluded.content_sha256 <> leads.content_sha256.
- lead_fields: the schema exactly as written (no hash column); INSERT ... ON CONFLICT(lead_key, field) DO UPDATE ...
  WHERE excluded.value, source or source_text IS NOT the stored one (source_url and retrieved_at are not compared).
- When a lead counts as updated, its lead_fields rows that are not in the new input are deleted (same transaction).
- A lead_key repeated in one input is counted `rejected` and written once (the first occurrence).
- content_sha256 covers the field values, field sources, source_text, source_license and attrs (plus the lead's
  identity: source, overture_id, place_id). It does NOT cover retrieved_at, source_url, the release, run ids or
  timestamps, so a second pass on a later date (or a later release with the same content) is `unchanged`.
- address_group lives in the leads column only, never in attrs_json, so it is outside content_sha256; lead_to_state
  adds it to source_attrs and state_to_rows takes it back out.
- domain_frame_count (B8 input) is never stored: lead_to_state computes it from the latest overture run's frame and
  adds it to source_attrs; state_to_rows drops it. So it is outside content_sha256 too.

Departures from the plan text (reported with Part 3): column types are added where the plan gives none; the leads
CHECK is wrapped in coalesce(..., 0) and lead_key is NOT NULL, because SQLite lets a CHECK that evaluates to NULL
pass (an overture lead with a NULL overture_id would otherwise be accepted).
"""
import contextlib
import datetime as _dt
import hashlib
import json
import os
import sqlite3

import lead_state
import source_match
from source_overture import canonical_json

SCHEMA_VERSION = 1

FIELD_SOURCES = ("overture", "option_c_site", "google_place_id", "fixture")
LEAD_SOURCES = ("overture", "option_c")
RUN_KINDS = ("overture", "option_c")
SOCIAL_PREFIX = "social:"
# source_attrs keys that lead_to_state adds and that are never stored in attrs_json (so never in content_sha256).
STATE_ONLY_ATTRS = ("address_group", "domain_frame_count")

_SCHEMA_V1 = [
    """CREATE TABLE schema_meta(
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL)""",
    """CREATE TABLE source_runs(
        run_id TEXT PRIMARY KEY,
        area TEXT,
        kind TEXT CHECK(kind IN ('overture','option_c')),
        release TEXT,
        frame_file TEXT,
        frame_file_sha256 TEXT,
        query_sha256 TEXT NOT NULL,
        code_commit TEXT,
        python_version TEXT,
        duckdb_version TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        rows_read INTEGER,
        inserted INTEGER,
        updated INTEGER,
        unchanged INTEGER,
        rejected INTEGER,
        frame_sha256 TEXT)""",
    """CREATE TABLE leads(
        lead_key TEXT PRIMARY KEY NOT NULL,
        area TEXT NOT NULL,
        source TEXT NOT NULL CHECK(source IN ('overture','option_c')),
        overture_id TEXT UNIQUE,
        place_id TEXT UNIQUE,
        overture_release TEXT,
        source_license TEXT,
        attrs_json TEXT NOT NULL,
        phone_e164 TEXT,
        root_domain TEXT,
        addr_key TEXT,
        street_number TEXT,
        address_group TEXT,
        oc_match TEXT,
        content_sha256 TEXT NOT NULL,
        first_run_id TEXT NOT NULL,
        last_run_id TEXT NOT NULL,
        created_at TEXT,
        updated_at TEXT,
        CHECK(coalesce((source='overture' AND lead_key='ovt:'||overture_id)
                       OR (source='option_c' AND lead_key='gpl:'||place_id), 0)))""",
    """CREATE TABLE lead_fields(
        lead_key TEXT NOT NULL REFERENCES leads(lead_key),
        field TEXT NOT NULL,
        value TEXT,
        source TEXT CHECK(source IN ('overture','option_c_site','google_place_id','fixture') OR source IS NULL),
        source_url TEXT,
        retrieved_at TEXT,
        source_text TEXT,
        PRIMARY KEY(lead_key, field))""",
    """CREATE TABLE frame_members(
        run_id TEXT,
        lead_key TEXT,
        PRIMARY KEY(run_id, lead_key))""",
    """CREATE TABLE option_c_links(
        place_id TEXT PRIMARY KEY,
        lead_key TEXT NOT NULL REFERENCES leads(lead_key),
        how TEXT NOT NULL,
        run_id TEXT NOT NULL)""",
    """CREATE TABLE graph_results(
        graph_run_id TEXT,
        lead_key TEXT,
        status TEXT,
        route TEXT,
        intake_json TEXT,
        reason_codes_json TEXT,
        stage_status_json TEXT,
        code_commit TEXT,
        finished_at TEXT,
        PRIMARY KEY(graph_run_id, lead_key))""",
    """CREATE VIEW name_scan_business_names AS
        SELECT value AS business_name FROM lead_fields WHERE field = 'business_name'""",
    # A Place ID lives in leads.place_id (an option C lead of its own) or in option_c_links (linked to an Overture
    # lead), never in both.
    """CREATE TRIGGER leads_place_id_insert BEFORE INSERT ON leads
        WHEN NEW.place_id IS NOT NULL AND EXISTS (SELECT 1 FROM option_c_links WHERE place_id = NEW.place_id)
        BEGIN SELECT RAISE(ABORT, 'place_id is already in option_c_links'); END""",
    """CREATE TRIGGER leads_place_id_update BEFORE UPDATE OF place_id ON leads
        WHEN NEW.place_id IS NOT NULL AND EXISTS (SELECT 1 FROM option_c_links WHERE place_id = NEW.place_id)
        BEGIN SELECT RAISE(ABORT, 'place_id is already in option_c_links'); END""",
    """CREATE TRIGGER option_c_links_place_id_insert BEFORE INSERT ON option_c_links
        WHEN EXISTS (SELECT 1 FROM leads WHERE place_id = NEW.place_id)
        BEGIN SELECT RAISE(ABORT, 'place_id is already in leads.place_id'); END""",
    """CREATE TRIGGER option_c_links_place_id_update BEFORE UPDATE OF place_id ON option_c_links
        WHEN EXISTS (SELECT 1 FROM leads WHERE place_id = NEW.place_id)
        BEGIN SELECT RAISE(ABORT, 'place_id is already in leads.place_id'); END""",
]

# version -> statements that take the schema from version-1 to version. Append only; never edit a shipped entry.
MIGRATIONS = {1: _SCHEMA_V1}


class SchemaVersionError(RuntimeError):
    """The database was written by a newer schema than this code knows."""


# ---------------------------------------------------------------------------------------------- connection

def now_utc():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path):
    """A connection in autocommit mode (transactions are explicit) with foreign keys on. No migration."""
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextlib.contextmanager
def transaction(conn):
    """BEGIN IMMEDIATE ... COMMIT; any exception rolls back and is re-raised."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def schema_version(conn):
    """The stored schema version, 0 for a database with no schema_meta table."""
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'").fetchone()
    if not has:
        return 0
    row = conn.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'").fetchone()
    return int(row[0]) if row else 0


def migrate(conn, target=SCHEMA_VERSION):
    """Apply every migration above the stored version up to `target`, each in its own transaction. Returns the
    version afterwards. Refuses a database whose version is above what this code knows."""
    current = schema_version(conn)
    if current > SCHEMA_VERSION:
        raise SchemaVersionError(f"database schema version {current} is newer than this code ({SCHEMA_VERSION})")
    for v in range(current + 1, target + 1):
        with transaction(conn):
            for stmt in MIGRATIONS[v]:
                conn.execute(stmt)
            conn.execute("INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(v),))
    return schema_version(conn)


def open_db(path):
    """Connect and bring the schema to SCHEMA_VERSION. Creates the parent folder."""
    if path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = connect(path)
    migrate(conn)
    return conn


# ------------------------------------------------------------------------------------------- row building

def check_field_name(name):
    if name in lead_state.SOURCE_FIELDS:
        return name
    if isinstance(name, str) and name.startswith(SOCIAL_PREFIX) and len(name) > len(SOCIAL_PREFIX):
        return name
    raise ValueError("unknown lead field (SOURCE_FIELDS or 'social:<platform>' only)")   # never echoes the value


def _field_row(lead_key, name, sf):
    return {"lead_key": lead_key, "field": check_field_name(name), "value": sf.get("value"),
            "source": sf.get("source"), "source_url": sf.get("source_url"),
            "retrieved_at": sf.get("retrieved_at"), "source_text": sf.get("source_text")}


def _list_from_field(row):
    """The raw list a field came from (its source_text when that is a JSON list of strings), else [value]."""
    if row is None or row.get("value") is None:
        return []
    try:
        decoded = json.loads(row["source_text"]) if row.get("source_text") else None
    except (TypeError, ValueError):
        decoded = None
    if isinstance(decoded, list) and all(isinstance(x, str) for x in decoded):
        return decoded
    return [row["value"]]


def match_record(lead_key, field_rows):
    """source_match.make_record() for one lead, from its field rows (every phone and website in the raw lists)."""
    by = {r["field"]: r for r in field_rows}

    def val(name):
        r = by.get(name)
        return r["value"] if r else None

    return source_match.make_record(lead_key, val("business_name") or "", _list_from_field(by.get("phone")),
                                    _list_from_field(by.get("website")), val("address") or "",
                                    val("postal_code") or "")


def derived_keys(lead_key, field_rows):
    """The derived match-key columns: phone_e164 and root_domain as sorted JSON arrays, addr_key, street_number."""
    rec = match_record(lead_key, field_rows)
    return {"phone_e164": canonical_json(sorted(rec["phones"])),
            "root_domain": canonical_json(sorted(rec["domains"])),
            "addr_key": rec["addr_key"],
            "street_number": rec["number"] or None}


def content_sha256(lead, field_rows):
    """SHA-256 of what the source says about a lead: identity, license, attrs and each field's value, source and
    source_text. Never retrieved_at, source_url, release, run ids or timestamps."""
    attrs = json.loads(lead["attrs_json"]) if isinstance(lead["attrs_json"], str) else lead["attrs_json"]
    doc = {"source": lead["source"], "overture_id": lead.get("overture_id"), "place_id": lead.get("place_id"),
           "source_license": lead.get("source_license"), "attrs": attrs,
           "fields": {r["field"]: [r["value"], r["source"], r["source_text"]]
                      for r in sorted(field_rows, key=lambda r: r["field"])}}
    return hashlib.sha256(canonical_json(doc).encode("utf-8")).hexdigest()


def _rowset(lead_key, source, overture_id, place_id, overture_release, source_license, attrs, fields, socials):
    field_rows = [_field_row(lead_key, n, sf) for n, sf in sorted((fields or {}).items())
                  if any(v is not None for v in sf.values())]
    field_rows += [_field_row(lead_key, SOCIAL_PREFIX + p, sf) for p, sf in sorted((socials or {}).items())
                   if any(v is not None for v in sf.values())]
    attrs = {k: v for k, v in dict(attrs or {}).items() if k not in STATE_ONLY_ATTRS}
    lead = {"lead_key": lead_key, "source": source, "overture_id": overture_id, "place_id": place_id,
            "overture_release": overture_release, "source_license": source_license,
            "attrs_json": canonical_json(attrs)}
    lead.update(derived_keys(lead_key, field_rows))
    lead["content_sha256"] = content_sha256(lead, field_rows)
    return {"lead": lead, "fields": field_rows}


def rows_from_converter(conv):
    """A source_overture.row_to_lead() result -> {'lead': leads columns, 'fields': lead_fields rows}."""
    return _rowset(conv["lead_key"], "overture", conv["overture_id"], None, conv["overture_release"],
                   conv["source_license"], conv["source_attrs"], conv["fields"], conv["socials"])


# ------------------------------------------------------------------------------------------------- upserts

_LEAD_UPDATE_COLS = ("area", "overture_release", "source_license", "attrs_json", "phone_e164", "root_domain",
                     "addr_key", "street_number", "content_sha256", "last_run_id", "updated_at")
_LEAD_COLS = ("lead_key", "area", "source", "overture_id", "place_id", "overture_release", "source_license",
              "attrs_json", "phone_e164", "root_domain", "addr_key", "street_number", "content_sha256",
              "first_run_id", "last_run_id", "created_at", "updated_at")
_FIELD_COLS = ("lead_key", "field", "value", "source", "source_url", "retrieved_at", "source_text")

_UPSERT_LEAD = (f"INSERT INTO leads({', '.join(_LEAD_COLS)}) VALUES ({', '.join('?' * len(_LEAD_COLS))}) "
                f"ON CONFLICT(lead_key) DO UPDATE SET "
                + ", ".join(f"{c} = excluded.{c}" for c in _LEAD_UPDATE_COLS)
                + " WHERE excluded.content_sha256 <> leads.content_sha256")
_UPSERT_FIELD = (f"INSERT INTO lead_fields({', '.join(_FIELD_COLS)}) VALUES ({', '.join('?' * len(_FIELD_COLS))}) "
                 "ON CONFLICT(lead_key, field) DO UPDATE SET value = excluded.value, source = excluded.source, "
                 "source_url = excluded.source_url, retrieved_at = excluded.retrieved_at, "
                 "source_text = excluded.source_text "
                 "WHERE excluded.value IS NOT lead_fields.value OR excluded.source IS NOT lead_fields.source "
                 "OR excluded.source_text IS NOT lead_fields.source_text")


def upsert_lead(conn, rowset, area, run_id, now=None):
    """Write one lead and its fields; 'inserted', 'updated' or 'unchanged'. Call inside transaction()."""
    lead, field_rows = rowset["lead"], rowset["fields"]
    now = now or now_utc()
    old = conn.execute("SELECT content_sha256 FROM leads WHERE lead_key = ?", (lead["lead_key"],)).fetchone()
    vals = {**lead, "area": area, "first_run_id": run_id, "last_run_id": run_id, "created_at": now,
            "updated_at": now}
    conn.execute(_UPSERT_LEAD, [vals[c] for c in _LEAD_COLS])
    for r in field_rows:
        conn.execute(_UPSERT_FIELD, [r[c] for c in _FIELD_COLS])
    if old is None:
        return "inserted"
    if old[0] == lead["content_sha256"]:
        return "unchanged"
    names = [r["field"] for r in field_rows]
    conn.execute(f"DELETE FROM lead_fields WHERE lead_key = ? AND field NOT IN ({', '.join('?' * len(names))})",
                 [lead["lead_key"], *names])
    return "updated"


def upsert_leads(conn, rowsets, area, run_id, now=None):
    """Write a frame's leads. A lead_key repeated in the input is counted rejected and written once (the first).
    Returns {'inserted', 'updated', 'unchanged', 'rejected', 'keys', 'written'} (keys in input order, distinct;
    written: the rowsets actually written). Call inside transaction()."""
    counts = {"inserted": 0, "updated": 0, "unchanged": 0, "rejected": 0}
    seen, keys, written = set(), [], []
    for rs in rowsets:
        k = rs["lead"]["lead_key"]
        if k in seen:
            counts["rejected"] += 1
            continue
        seen.add(k)
        counts[upsert_lead(conn, rs, area, run_id, now)] += 1
        keys.append(k)
        written.append(rs)
    return {**counts, "keys": keys, "written": written}


def insert_run(conn, run):
    """A new source_runs row (run_id, area, kind, release, frame_file, frame_file_sha256, query_sha256, code_commit,
    python_version, duckdb_version, started_at); the counts come later with finish_run()."""
    cols = ("run_id", "area", "kind", "release", "frame_file", "frame_file_sha256", "query_sha256", "code_commit",
            "python_version", "duckdb_version", "started_at")
    conn.execute(f"INSERT INTO source_runs({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                 [run.get(c) for c in cols])


def finish_run(conn, run_id, finished_at, rows_read, inserted, updated, unchanged, rejected, frame_sha):
    conn.execute("UPDATE source_runs SET finished_at = ?, rows_read = ?, inserted = ?, updated = ?, unchanged = ?, "
                 "rejected = ?, frame_sha256 = ? WHERE run_id = ?",
                 (finished_at, rows_read, inserted, updated, unchanged, rejected, frame_sha, run_id))


def add_frame_members(conn, run_id, lead_keys):
    conn.executemany("INSERT INTO frame_members(run_id, lead_key) VALUES (?, ?)", [(run_id, k) for k in lead_keys])


def set_address_groups(conn, lead_keys, group_of):
    """leads.address_group = the B6 group id, or NULL, for each of lead_keys."""
    conn.executemany("UPDATE leads SET address_group = ? WHERE lead_key = ?",
                     [(group_of.get(k), k) for k in lead_keys])


# ------------------------------------------------------------------------------------------ rows <-> state

def read_rows(conn, lead_key):
    """The stored rows of one lead in the shape state_to_rows() returns."""
    row = conn.execute("SELECT * FROM leads WHERE lead_key = ?", (lead_key,)).fetchone()
    if row is None:
        raise KeyError("lead not found")
    lead = {c: row[c] for c in ("lead_key", "source", "overture_id", "place_id", "overture_release",
                                "source_license", "attrs_json", "phone_e164", "root_domain", "addr_key",
                                "street_number", "content_sha256", "address_group")}
    links = conn.execute("SELECT place_id FROM option_c_links WHERE lead_key = ? ORDER BY place_id",
                         (lead_key,)).fetchall()
    if len(links) > 1:
        raise ValueError("lead has more than one option C link")
    lead["linked_place_id"] = links[0][0] if links else None
    fields = [dict(r) for r in conn.execute(
        f"SELECT {', '.join(_FIELD_COLS)} FROM lead_fields WHERE lead_key = ? ORDER BY field", (lead_key,))]
    return {"lead": lead, "fields": fields}


def lead_to_state(conn, lead_key, run_id, code_commit):
    """The stored lead as a new lead_state.LeadState (no stage run yet)."""
    rows = read_rows(conn, lead_key)
    lead = rows["lead"]
    fields, socials = {}, {}
    for r in rows["fields"]:
        sf = lead_state.source_field(r["value"], r["source"], r["source_url"], r["retrieved_at"], r["source_text"])
        name = check_field_name(r["field"])
        if name.startswith(SOCIAL_PREFIX):
            socials[name[len(SOCIAL_PREFIX):]] = sf
        else:
            fields[name] = sf
    attrs = json.loads(lead["attrs_json"])
    attrs["address_group"] = lead["address_group"]
    attrs["domain_frame_count"] = domain_frame_count(conn, lead_key)
    place_id =lead["place_id"] if lead["place_id"] is not None else lead["linked_place_id"]
    return lead_state.initial_state(lead_key, lead["source"], fields=fields, socials=socials, place_id=place_id,
                                    overture_id=lead["overture_id"], overture_release=lead["overture_release"],
                                    source_license=lead["source_license"], run_id=run_id, code_commit=code_commit,
                                    source_attrs=attrs)


def state_to_rows(state):
    """The inverse of lead_to_state(): {'lead': leads columns, 'fields': lead_fields rows}, plus the address group
    and an option C link (an Overture lead's Place ID) as they would be stored."""
    source = state["source"]
    if source not in LEAD_SOURCES:
        raise ValueError(f"lead source {source!r} is not stored in the e2e database")
    attrs = dict(state.get("source_attrs") or {})
    group = attrs.pop("address_group", None)
    attrs.pop("domain_frame_count", None)          # derived from the frame on every load, never stored
    fields = {n: state[n] for n in lead_state.SOURCE_FIELDS}
    rs = _rowset(state["lead_key"], source, state["overture_id"],
                 state["place_id"] if source == "option_c" else None, state["overture_release"],
                 state["source_license"], attrs, fields, state["socials"])
    rs["lead"]["address_group"] = group
    rs["lead"]["linked_place_id"] = state["place_id"] if source == "overture" else None
    rs["fields"].sort(key=lambda r: r["field"])
    return rs


def write_graph_result(conn, graph_run_id, state, finished_at=None, own_transaction=True):
    """Store a lead's final graph state under (graph_run_id, lead_key). A repeat of the same pair is refused
    (sqlite3.IntegrityError). own_transaction=False writes inside the caller's transaction() (e2e_run writes a
    whole graph run in one transaction)."""
    with transaction(conn) if own_transaction else contextlib.nullcontext():
        conn.execute(
            "INSERT INTO graph_results(graph_run_id, lead_key, status, route, intake_json, reason_codes_json, "
            "stage_status_json, code_commit, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (graph_run_id, state["lead_key"], state.get("status"), state.get("route"),
             canonical_json(state.get("intake")), canonical_json(list(state.get("reason_codes") or [])),
             canonical_json(dict(state.get("stage_status") or {})), state.get("code_commit"),
             finished_at or now_utc()))


# ----------------------------------------------------------------------------------------------- frames

def frame_sha256(lead_keys):
    """SHA-256 of the sorted lead_keys, one per line, with a trailing newline."""
    return hashlib.sha256("".join(k + "\n" for k in sorted(lead_keys)).encode("utf-8")).hexdigest()


def frame_keys(conn, run_id):
    return [r[0] for r in conn.execute("SELECT lead_key FROM frame_members WHERE run_id = ? ORDER BY lead_key",
                                       (run_id,))]


def runs(conn, area=None, kind=None):
    """source_runs rows (dicts), oldest first."""
    sql, args = "SELECT * FROM source_runs WHERE 1 = 1", []
    if area is not None:
        sql += " AND area = ?"
        args.append(area)
    if kind is not None:
        sql += " AND kind = ?"
        args.append(kind)
    return [dict(r) for r in conn.execute(sql + " ORDER BY started_at, run_id", args)]


def latest_overture_run_id(conn, area):
    """run_id of the area's latest overture source run (runs() order: started_at, then run_id), or None."""
    rs = runs(conn, area=area, kind="overture")
    return rs[-1]["run_id"] if rs else None


def domain_frame_count(conn, lead_key):
    """B8 input: how many leads of the lead's area in the latest overture run's frame (frame_members) carry the
    lead's key domain. All of the lead's key domains are counted and the maximum is returned. Shared platforms are
    not key domains; a lead with no key domain, or an area with no overture run, gives 0. The count uses
    source_match.domain_record_counts (the same counting as frame_shared_domains); the threshold is intake's."""
    row = conn.execute("SELECT area, root_domain FROM leads WHERE lead_key = ?", (lead_key,)).fetchone()
    if row is None:
        raise KeyError("lead not found")
    keys = {d for d in (source_match.key_domain(x) for x in json.loads(row["root_domain"] or "[]")) if d}
    run_id = latest_overture_run_id(conn, row["area"]) if keys else None
    if run_id is None:
        return 0
    records = [{"domains": json.loads(r[0] or "[]")} for r in conn.execute(
        "SELECT l.root_domain FROM frame_members f JOIN leads l ON l.lead_key = f.lead_key "
        "WHERE f.run_id = ? AND l.area = ?", (run_id, row["area"]))]
    counts = source_match.domain_record_counts(records)
    return max(counts.get(d, 0) for d in keys)


def duplicate_groups(conn):
    """Groups of more than one row on lower(lead_key), on overture_id, and on a Place ID across leads and
    option_c_links (the second-pass proof needs 0 of each)."""
    q = {
        "lower_lead_key": "SELECT count(*) FROM (SELECT lower(lead_key) FROM leads GROUP BY lower(lead_key) "
                          "HAVING count(*) > 1)",
        "overture_id": "SELECT count(*) FROM (SELECT overture_id FROM leads WHERE overture_id IS NOT NULL "
                       "GROUP BY overture_id HAVING count(*) > 1)",
        "place_id": "SELECT count(*) FROM (SELECT place_id FROM (SELECT place_id FROM leads WHERE place_id IS NOT NULL "
                    "UNION ALL SELECT place_id FROM option_c_links) GROUP BY place_id HAVING count(*) > 1)",
    }
    return {k: conn.execute(v).fetchone()[0] for k, v in q.items()}


def lead_count(conn):
    return conn.execute("SELECT count(*) FROM leads").fetchone()[0]


# ------------------------------------------------------------------------------------------ evidence check

def _json_leaves(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _json_leaves(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _json_leaves(v)
    else:
        yield obj


def field_evidence_ok(row):
    """Protocol section 6: a stored value carries a source URL, a retrieval date and source text, and appears in that
    text (as a substring, or as a decoded JSON leaf of it). A field with no value is not delivered and passes."""
    value = row["value"]
    if value is None:
        return True
    text = row["source_text"]
    if not row["source_url"] or not row["retrieved_at"] or not text:
        return False
    if value in text:
        return True
    try:
        decoded = json.loads(text)
    except ValueError:
        return False
    return any(isinstance(leaf, str) and leaf == value for leaf in _json_leaves(decoded))


def evidence_check(conn, lead_keys=None, quiet=False):
    """Run the field evidence check over lead_fields (all leads, or lead_keys). Returns the failure count; prints one
    counts-only line unless quiet."""
    rows = conn.execute(f"SELECT {', '.join(_FIELD_COLS)} FROM lead_fields").fetchall()
    if lead_keys is not None:
        wanted = set(lead_keys)
        rows = [r for r in rows if r["lead_key"] in wanted]
    checked = sum(1 for r in rows if r["value"] is not None)
    failures = sum(1 for r in rows if not field_evidence_ok(r))
    if not quiet:
        print(f"evidence check: fields checked {checked}   failures {failures}")
    return failures
