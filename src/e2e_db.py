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
- domain_frame_count (B8 input; distinct locations, B11(c)) is never stored: lead_to_state computes it from the area's
  frame and adds it to source_attrs; state_to_rows drops it. So it is outside content_sha256 too.

The area's frame (ruling of 2026-12-12, part 4B): the latest overture run's frame_members plus the frame_members of
EVERY option_c run of the area (an option C run's members are the gpl: leads that run wrote; a run that writes none has
none), so it only grows with option C runs. union_frame_keys() is the one definition; B6 dedupe
(recompute_address_groups), domain_frame_count and e2e_run's default keys all use it. With no option_c run it is the
latest overture run's frame, exactly as before.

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

SCHEMA_VERSION = 5

FIELD_SOURCES = ("overture", "option_c_site", "google_place_id", "fixture")
LEAD_SOURCES = ("overture", "option_c")
RUN_KINDS = ("overture", "option_c")
SOCIAL_PREFIX = "social:"
OPTION_C_PREFIX = "gpl:"
OC_MATCH_VALUES = ("matched", "ambiguous", "none")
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

# Phase 3b (C22): the review queue, one row per run and needs_review lead, and the reviewer's decisions, append only and
# apart from graph_results. src/review_queue.py reads and writes both.
_SCHEMA_V3 = [
    """CREATE TABLE review_queue(
        graph_run_id TEXT NOT NULL,
        lead_key TEXT NOT NULL,
        reason_codes_json TEXT NOT NULL,
        proven_json TEXT NOT NULL,
        missing_json TEXT NOT NULL,
        link TEXT,
        link_kind TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY(graph_run_id, lead_key),
        FOREIGN KEY(graph_run_id, lead_key) REFERENCES graph_results(graph_run_id, lead_key))""",
    """CREATE TABLE review_decisions(
        id INTEGER PRIMARY KEY,
        graph_run_id TEXT NOT NULL,
        lead_key TEXT NOT NULL,
        decision TEXT NOT NULL CHECK(decision IN ('qualified','not_qualified','cannot_tell')),
        reason_code TEXT,
        evidence_type TEXT,
        evidence_date TEXT,
        reviewer TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        FOREIGN KEY(graph_run_id, lead_key) REFERENCES review_queue(graph_run_id, lead_key))""",
    """CREATE TRIGGER review_decisions_no_update BEFORE UPDATE ON review_decisions
        BEGIN SELECT RAISE(ABORT, 'review_decisions is append-only'); END""",
    """CREATE TRIGGER review_decisions_no_delete BEFORE DELETE ON review_decisions
        BEGIN SELECT RAISE(ABORT, 'review_decisions is append-only'); END""",
]

# version -> statements that take the schema from version-1 to version. Append only; never edit a shipped entry.
MIGRATIONS = {1: _SCHEMA_V1,
              2: ["ALTER TABLE graph_results ADD COLUMN qualify_json TEXT"],       # phase 3: the qualify result
              3: _SCHEMA_V3,
              4: ["ALTER TABLE graph_results ADD COLUMN contact_json TEXT"],       # phase 4: the contact result
              5: ["ALTER TABLE graph_results ADD COLUMN route_json TEXT"]}         # phase 5: the route and what goes with it (E11)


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


def rows_from_option_c(place_id, fields, socials=None, attrs=None):
    """An option C lead (lead_key 'gpl:<place id>', source 'option_c', place_id set, no release, no license) from
    SourceFields read off the shop's own site -> {'lead', 'fields'}. The Place ID goes in leads.place_id only."""
    if not isinstance(place_id, str) or not place_id:
        raise ValueError("an option C lead needs a Place ID")
    return _rowset(OPTION_C_PREFIX + place_id, "option_c", None, place_id, None, None, attrs or {}, fields,
                   socials or {})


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


def group_members(conn):
    """{B6 group id: its lead keys}, as the last load of each lead left leads.address_group."""
    out = {}
    for group, key in conn.execute("SELECT address_group, lead_key FROM leads WHERE address_group IS NOT NULL ORDER BY lead_key"):
        out.setdefault(group, []).append(key)
    return out


def add_option_c_link(conn, place_id, lead_key, how, run_id):
    """Store a matched find's Place ID against an Overture lead (B2). how: the rule letters met, e.g. ('a', 'c')
    -> 'a,c'. The triggers refuse a Place ID that is already a lead's own."""
    conn.execute("INSERT INTO option_c_links(place_id, lead_key, how, run_id) VALUES (?, ?, ?, ?)",
                 (place_id, lead_key, ",".join(how), run_id))


def set_oc_match(conn, lead_key, status):
    """leads.oc_match: 'matched' on an Overture lead that took a Place ID; 'ambiguous' or 'none' on a gpl: lead."""
    if status not in OC_MATCH_VALUES:
        raise ValueError("oc_match must be matched, ambiguous or none")
    conn.execute("UPDATE leads SET oc_match = ? WHERE lead_key = ?", (status, lead_key))


def insert_meta(conn, key, value):
    """A new schema_meta row (a repeated key raises sqlite3.IntegrityError)."""
    conn.execute("INSERT INTO schema_meta(key, value) VALUES (?, ?)", (key, value))


def known_place_ids(conn):
    """Every Place ID already stored: leads.place_id and option_c_links.place_id."""
    return {r[0] for r in conn.execute("SELECT place_id FROM leads WHERE place_id IS NOT NULL "
                                       "UNION SELECT place_id FROM option_c_links")}


def held_lead_keys(conn):
    """Lead keys that already hold a Place ID through option_c_links (B2: each Overture lead takes at most one)."""
    return {r[0] for r in conn.execute("SELECT lead_key FROM option_c_links")}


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
    """Store a lead's final graph state under (graph_run_id, lead_key). qualify_json and contact_json are NULL for a
    lead with no such result (the stub, an intake skip, a failed node), route_json for a run without the route rule. A
    repeat of the same pair is refused (sqlite3.IntegrityError). own_transaction=False writes inside the caller's transaction() (e2e_run writes a
    whole graph run in one transaction)."""
    with transaction(conn) if own_transaction else contextlib.nullcontext():
        conn.execute(
            "INSERT INTO graph_results(graph_run_id, lead_key, status, route, intake_json, reason_codes_json, "
            "stage_status_json, code_commit, finished_at, qualify_json, contact_json, route_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (graph_run_id, state["lead_key"], state.get("status"), state.get("route"),
             canonical_json(state.get("intake")), canonical_json(list(state.get("reason_codes") or [])),
             canonical_json(dict(state.get("stage_status") or {})), state.get("code_commit"),
             finished_at or now_utc(),
             *(None if state.get(k) is None else canonical_json(state[k]) for k in ("qualify", "contact", "routed"))))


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


_UNION_FRAME_SQL = ("SELECT lead_key FROM frame_members WHERE run_id = ? "
                    "UNION SELECT f.lead_key FROM frame_members f JOIN source_runs r ON r.run_id = f.run_id "
                    "WHERE r.kind = 'option_c' AND r.area = ?")


def option_c_run_ids(conn, area):
    """run_ids of the area's option_c source runs, oldest first."""
    return [r["run_id"] for r in runs(conn, area=area, kind="option_c")]


def union_frame_keys(conn, area, overture_run_id=None):
    """The area's frame as sorted distinct lead keys: the overture run's frame_members (the latest overture run of the
    area unless overture_run_id is given) plus the frame_members of every option_c run of the area (ruling of
    2026-12-12). With no option_c run this is the overture run's frame; with neither run it is empty."""
    ovt = overture_run_id if overture_run_id is not None else latest_overture_run_id(conn, area)
    return sorted({r[0] for r in conn.execute(_UNION_FRAME_SQL, (ovt, area))})


def field_rows(conn, lead_key):
    """A lead's stored lead_fields rows (dicts), ordered by field."""
    return [dict(r) for r in conn.execute(
        f"SELECT {', '.join(_FIELD_COLS)} FROM lead_fields WHERE lead_key = ? ORDER BY field", (lead_key,))]


def match_records(conn, lead_keys):
    """source_match.make_record() for each stored lead (match_record over its stored field rows), in key order."""
    return [match_record(k, field_rows(conn, k)) for k in lead_keys]


def overture_match_records(conn, area):
    """Match records of the area's Overture leads in the latest overture run's frame (what an option C find is
    compared with under B2). Empty when the area has no overture run."""
    run_id = latest_overture_run_id(conn, area)
    if run_id is None:
        return []
    keys = [r[0] for r in conn.execute(
        "SELECT l.lead_key FROM frame_members f JOIN leads l ON l.lead_key = f.lead_key "
        "WHERE f.run_id = ? AND l.area = ? AND l.source = 'overture' ORDER BY l.lead_key", (run_id, area))]
    return match_records(conn, keys)


def recompute_address_groups(conn, area, overture_run_id=None):
    """B6 over the area's whole frame (union_frame_keys): source_match.dedupe on the stored records, then
    leads.address_group set for every frame lead (the group id, or NULL). The one B6 write path, used by the Overture
    load and by option C runs. Call inside transaction(). Returns {'keys', 'dedupe'}."""
    keys = union_frame_keys(conn, area, overture_run_id)
    dd = source_match.dedupe(match_records(conn, keys))
    set_address_groups(conn, keys, dd["group_of"])
    return {"keys": keys, "dedupe": dd}


def domain_frame_count(conn, lead_key):
    """B8 input, as amended by B11(c): how many distinct locations in the lead's area's frame (union_frame_keys: the
    latest overture run's frame plus every option_c run's members) carry the lead's key domain. A location is an
    address key plus a street number (source_match.domain_location_counts): duplicate records of one location count
    once, and a record with no address key adds none. All of the lead's key domains are counted and the maximum is
    returned. Shared platforms are not key domains; a lead with no key domain, or an area with an empty frame, gives 0.
    The B2(b)/B6(b) linking limit still counts records (source_match.domain_record_counts); the threshold is
    intake's."""
    row = conn.execute("SELECT area, root_domain FROM leads WHERE lead_key = ?", (lead_key,)).fetchone()
    if row is None:
        raise KeyError("lead not found")
    keys = {d for d in (source_match.key_domain(x) for x in json.loads(row["root_domain"] or "[]")) if d}
    if not keys:
        return 0
    frame = set(union_frame_keys(conn, row["area"]))
    records = [{"domains": json.loads(rd or "[]"), "addr_key": ak, "number": num or ""}
               for k, rd, ak, num in conn.execute(
                   "SELECT lead_key, root_domain, addr_key, street_number FROM leads WHERE area = ?", (row["area"],))
               if k in frame]
    counts = source_match.domain_location_counts(records)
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


def _qualify_failures(qualify_json, stage_status_json):
    """Appendix C12 for one lead: how many things in its stored qualify result cannot be shown."""
    if qualify_json is None:                             # only a stage that ran has something to show
        return 1 if json.loads(stage_status_json or "{}").get("qualify") == "ok" else 0
    q = json.loads(qualify_json)
    evidence, tests = q.get("evidence") or [], q.get("tests") or {}
    failures = sum(1 for e in evidence if not e.get("quote") or not field_evidence_ok(
        {"value": e["quote"], "source_url": e.get("url"), "retrieved_at": e.get("retrieved_at"),
         "source_text": e.get("source_text")}))
    if set(tests) != set(lead_state.QUALIFY_TESTS):      # without them a missing quote would not show
        failures += 1
    shown = {e.get("test") for e in evidence}
    needed = {name for name, t in tests.items() if t.get("result") in ("pass", "fail")}
    labelled = q.get("decision") == "open_not_proven"
    if labelled:                                         # C19(b): it rests on tests 1 to 3, whatever is stored for them
        needed |= set(lead_state.QUALIFY_TESTS[:3])
    failures += len(needed - shown)
    if (labelled or (tests.get("independent") or {}).get("result") == "pass") \
            and not any(r.get("outcome") == "read" for r in q.get("reads") or []):
        failures += 1                                    # C5: a pass by absence lists the pages read; C19: so does the label
    return failures


def qualify_evidence_check(conn, graph_run_id, lead_keys=None, quiet=False):
    """The field evidence check over every qualify evidence entry of a graph run (all its leads, or lead_keys). Also a
    failure: a passed or failed test with no entry, a passed test 3 with no page listed as read, a result without its
    four tests, a stage that ran with nothing stored, and an open_not_proven lead (C19) with no entry for test 1, 2 or 3
    or with no page listed as read. Returns the failure count; prints one counts-only line unless quiet."""
    rows = conn.execute("SELECT lead_key, stage_status_json, qualify_json FROM graph_results WHERE graph_run_id = ?",
                        (graph_run_id,)).fetchall()
    if lead_keys is not None:
        wanted = set(lead_keys)
        rows = [r for r in rows if r["lead_key"] in wanted]
    failures = sum(_qualify_failures(r["qualify_json"], r["stage_status_json"]) for r in rows)
    if not quiet:
        stored = [json.loads(r["qualify_json"]) for r in rows if r["qualify_json"] is not None]
        print(f"qualify evidence check: leads {len(rows)}   with a result {len(stored)}   entries checked "
              f"{sum(len(q.get('evidence') or []) for q in stored)}   failures {failures}")
    return failures


def _contact_failures(contact_json, stage_status_json):
    """Appendix D, D3 and D-G3 for one lead: how many things in its stored contact result cannot be shown."""
    if contact_json is None:
        return 1 if json.loads(stage_status_json or "{}").get("contact") == "ok" else 0
    c = json.loads(contact_json)
    pages = {r.get("final_url") or r.get("url") for r in c["reads"] if r.get("outcome") == "read" and r.get("matches_lead")}
    failures = int([x["address"] for x in c["candidates"] if x["status"] == "delivered"]
                   != ([] if c["delivered"] is None else [c["delivered"]]))
    for x in c["candidates"]:
        if x["reason"] == "claimed":                     # D13: the address must not be here
            failures += x["address"] is not None or bool(x["finds"])
            continue
        failures += not x["finds"]
        for f in x["finds"]:
            ok = field_evidence_ok({"value": f["published"], "source_url": f["url"], "retrieved_at": f["retrieved_at"],
                                    "source_text": f["source_text"]}) and f["published"].strip().lower() == x["address"]
            ok = ok and (f["url"] in pages if f["source"] == "site" else bool(f["release"] and f["license"]))
            failures += not ok
    return failures


def contact_evidence_check(conn, graph_run_id, lead_keys=None, quiet=False):
    """The field evidence check over every address stored by the contact stage in a graph run, whatever its status. Also a
    failure: an address shown under another one, a site address from a page that was not read or does not show the shop,
    an Overture address without release or license, an opted-out address (D13) that is still held, a delivered address that is not the one delivered candidate, a stage
    that ran with nothing stored. Returns the failure count; prints one counts-only line unless quiet."""
    rows = conn.execute("SELECT lead_key, stage_status_json, contact_json FROM graph_results WHERE graph_run_id = ?",
                        (graph_run_id,)).fetchall()
    if lead_keys is not None:
        wanted = set(lead_keys)
        rows = [r for r in rows if r["lead_key"] in wanted]
    failures = sum(_contact_failures(r["contact_json"], r["stage_status_json"]) for r in rows)
    if not quiet:
        stored = [json.loads(r["contact_json"]) for r in rows if r["contact_json"] is not None]
        print(f"contact evidence check: leads {len(rows)}   with a result {len(stored)}   addresses checked "
              f"{sum(len(c['candidates']) for c in stored)}   failures {failures}")
    return failures
