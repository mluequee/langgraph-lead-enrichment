"""Free checks for the phase 2 e2e database: src/e2e_db.py (plan section 5) and the lead_state additions.

    python eval/test_e2e_db.py

Offline: dummy keys are set and the network guard is installed before any project or library import; the guard
tests itself. e2e_db uses SQLite only (no DuckDB connection is made here). Every database lives in a temp folder that
is removed at the end. Fixtures are invented: names (each checked against tracked files: none appears there),
streets, ZIP 28299, phones as +1 plus digits with no separators.
"""
import ast
import contextlib
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")

# ---- dummy keys, before any import ------------------------------------------------------------------------
for _k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY"):
    os.environ[_k] = "test-key-not-real"


# ---- network guard, before any import ---------------------------------------------------------------------
class NetworkBlocked(Exception):
    pass


def _blocked(*a, **k):
    raise NetworkBlocked("network blocked in eval/test_e2e_db.py")


socket.socket.connect = _blocked
socket.create_connection = _blocked
socket.getaddrinfo = _blocked
import requests  # noqa: E402

requests.get = _blocked
requests.post = _blocked

failures = []
n_checks = 0


def check(label, ok):
    global n_checks
    n_checks += 1
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


def raises_blocked(fn):
    try:
        fn()
    except NetworkBlocked:
        return True
    except Exception:
        return False
    return False


def raises(fn, exc=Exception):
    """The exception fn raised if it is an `exc`, else None."""
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


# ---- the guard tests itself -------------------------------------------------------------------------------
check("guard: socket.create_connection raises", raises_blocked(lambda: socket.create_connection(("127.0.0.1", 9))))
check("guard: socket.getaddrinfo raises", raises_blocked(lambda: socket.getaddrinfo("localhost", 9)))
_s = socket.socket()
check("guard: socket.socket.connect raises", raises_blocked(lambda: _s.connect(("127.0.0.1", 9))))
_s.close()
check("guard: requests.get raises", raises_blocked(lambda: requests.get("https://127.0.0.1:9/")))
check("guard: requests.post raises", raises_blocked(lambda: requests.post("https://127.0.0.1:9/")))

sys.path.insert(0, SRC)
import e2e_db as db  # noqa: E402
import lead_state as ls  # noqa: E402
import source_intake  # noqa: E402
import source_match as sm  # noqa: E402
import source_overture as so  # noqa: E402

RELEASE = "2026-11-18.0"
RELEASE2 = "2026-12-17.0"
DAY1, DAY2 = "2026-12-11", "2027-01-20"
TMP = tempfile.mkdtemp(prefix="test_e2e_db_")
_conns = []

# Invented names (none appears in a tracked file). PLANTED is checked against every captured output.
PLANTED = "Halcyra Barber Works"
NAME2 = "Quorvane Cuts"
NAME3 = 'Velmarsh "V" Barbers'          # a quote: its JSON text escapes it, so only the decoded-leaf test passes it
INVENTED = [PLANTED, NAME2, NAME3, "Halcyra", "Quorvane", "Velmarsh"]
SRC_REC = [{"property": "", "dataset": "invented", "license": "CDLA-Permissive-2.0", "record_id": "1"}]


def raw(id_, name, street, phones=("+17045550401",), websites=(), socials=(), sources=SRC_REC, brand=None,
        status="open"):
    return {"id": id_, "names": {"primary": name, "common": None},
            "taxonomy": {"primary": "barber", "hierarchy": ["barber"]}, "basic_category": "barber_shop",
            "brand": brand, "sources": sources, "phones": list(phones), "websites": list(websites),
            "socials": list(socials), "emails": [],
            "addresses": [{"freeform": street, "locality": "Charlotte", "postcode": "28299", "region": "NC",
                           "country": "US"}],
            "operating_status": status, "confidence": 0.9,
            "bbox": {"xmin": -80.8, "xmax": -80.79, "ymin": 35.2, "ymax": 35.21}}


RAW = [
    raw("e2e-a", PLANTED, "Example Plaza, 100 Example Ave", phones=("17045550401", "+17045550402"),
        websites=("https://www.HalcyraExample.com/book", "https://booksy.com/halcyra-example"),
        socials=("https://www.instagram.com/halcyraexample",)),
    raw("e2e-b", NAME2, "200 Sample St", phones=("+17045550411",), sources=[]),
    raw("e2e-c", NAME3, "300A Harbor Rd", phones=("+17045550421",)),
]


def rowsets(raws=RAW, release=RELEASE, day=DAY1):
    return [db.rows_from_converter(so.row_to_lead(r, release, day)) for r in raws]


def new_db(name):
    conn = db.open_db(os.path.join(TMP, name))
    _conns.append(conn)
    return conn


def load(conn, rss, run_id, area="test_area"):
    with db.transaction(conn):
        return db.upsert_leads(conn, rss, area, run_id)


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def integrity(conn, sql, args=()):
    """The sqlite3.IntegrityError the statement raised, else None (statement runs in autocommit)."""
    return raises(lambda: conn.execute(sql, args), sqlite3.IntegrityError)


# ================================================================================== 1. lead_state additions
_st = ls.initial_state("ovt:x1", "overture")
check("lead_state: LeadState declares source_attrs", "source_attrs" in ls.LeadState.__annotations__)
check("lead_state: initial_state gives source_attrs = {} by default", _st["source_attrs"] == {})
_attrs_in = {"operating_status": "open", "venue": None}
_st2 = ls.initial_state("ovt:x1", "overture", source_attrs=_attrs_in)
check("lead_state: initial_state stores a copy of source_attrs",
      _st2["source_attrs"] == _attrs_in and _st2["source_attrs"] is not _attrs_in)
check("lead_state: every LeadState key is set by initial_state", set(_st) == set(ls.LeadState.__annotations__))
_codes = ("INTAKE_AT_NAME", "INTAKE_DENYLIST", "INTAKE_CLOSED", "INTAKE_BRAND", "INTAKE_SHARED_DOMAIN",
          "INTAKE_DUPLICATE_ADDRESS")
check("lead_state: the six intake reason codes exist, each equal to its own name",
      all(getattr(ls, c, None) == c for c in _codes) and ls.INTAKE_REASONS == _codes)

# ================================================================================== 2. schema and migrations
conn = new_db("schema.db")
check("schema: version is 5 after open_db", db.schema_version(conn) == 5 == db.SCHEMA_VERSION)
check("schema: MIGRATIONS hold versions 1..SCHEMA_VERSION", sorted(db.MIGRATIONS) == list(range(1, db.SCHEMA_VERSION + 1)))
_objs = {(r[0], r[1]) for r in conn.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
_tables = {n for t, n in _objs if t == "table"}
check("schema: the nine tables exist",
      _tables == {"schema_meta", "source_runs", "leads", "lead_fields", "frame_members", "option_c_links",
                  "graph_results", "review_queue", "review_decisions"})
check("schema: view name_scan_business_names exists", ("view", "name_scan_business_names") in _objs)
check("schema: four Place ID triggers and the two that keep review_decisions append-only exist",
      sorted(n for t, n in _objs if t == "trigger") == [
          "leads_place_id_insert", "leads_place_id_update", "option_c_links_place_id_insert",
          "option_c_links_place_id_update", "review_decisions_no_delete", "review_decisions_no_update"])


def cols(table):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


check("schema: leads has the plan section 5 columns, in order",
      cols("leads") == ["lead_key", "area", "source", "overture_id", "place_id", "overture_release", "source_license",
                        "attrs_json", "phone_e164", "root_domain", "addr_key", "street_number", "address_group",
                        "oc_match", "content_sha256", "first_run_id", "last_run_id", "created_at", "updated_at"])
check("schema: lead_fields is exactly as written (no hash column)",
      cols("lead_fields") == ["lead_key", "field", "value", "source", "source_url", "retrieved_at", "source_text"])
check("schema: source_runs has the plan section 5 columns",
      cols("source_runs") == ["run_id", "area", "kind", "release", "frame_file", "frame_file_sha256", "query_sha256",
                              "code_commit", "python_version", "duckdb_version", "started_at", "finished_at",
                              "rows_read", "inserted", "updated", "unchanged", "rejected", "frame_sha256"])
check("schema: frame_members, option_c_links, graph_results columns",
      cols("frame_members") == ["run_id", "lead_key"]
      and cols("option_c_links") == ["place_id", "lead_key", "how", "run_id"]
      and cols("graph_results") == ["graph_run_id", "lead_key", "status", "route", "intake_json",
                                    "reason_codes_json", "stage_status_json", "code_commit", "finished_at",
                                    "qualify_json", "contact_json", "route_json"])
check("schema: review_queue and review_decisions columns",
      cols("review_queue") == ["graph_run_id", "lead_key", "reason_codes_json", "proven_json", "missing_json", "link",
                               "link_kind", "created_at"]
      and cols("review_decisions") == ["id", "graph_run_id", "lead_key", "decision", "reason_code", "evidence_type",
                                       "evidence_date", "reviewer", "decided_at"])
check("schema: foreign keys are on", conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
check("schema: migrate again is a no-op at version 5", db.migrate(conn) == 5 and count(conn, "schema_meta") == 1)
_raw_conn = db.connect(os.path.join(TMP, "empty.db"))
_conns.append(_raw_conn)
check("schema: a new file has version 0 before migrate", db.schema_version(_raw_conn) == 0)
check("schema: migrate takes it from 0 to 5", db.migrate(_raw_conn) == 5)
_raw_conn.execute("UPDATE schema_meta SET value = '99' WHERE key = 'schema_version'")
check("schema: a newer schema version is refused",
      isinstance(raises(lambda: db.migrate(_raw_conn), db.SchemaVersionError), db.SchemaVersionError))
check("schema: reopening a version 4 file keeps the data",
      db.schema_version(db.open_db(os.path.join(TMP, "schema.db"))) == 5)

# ================================================================================== 3. rows from the converter
RS = rowsets()
a = RS[0]["lead"]
check("rows: lead columns for an Overture lead", a["lead_key"] == "ovt:e2e-a" and a["source"] == "overture"
      and a["overture_id"] == "e2e-a" and a["place_id"] is None and a["overture_release"] == RELEASE)
check("rows: phone_e164 is a sorted JSON array of every normalized phone",
      json.loads(a["phone_e164"]) == ["+17045550401", "+17045550402"] and a["phone_e164"] == '["+17045550401","+17045550402"]')
check("rows: root_domain is a sorted JSON array of every registered domain",
      json.loads(a["root_domain"]) == ["booksy.com", "halcyraexample.com"])
_rec = sm.make_record("ovt:e2e-a", PLANTED, ["17045550401", "+17045550402"],
                      ["https://www.HalcyraExample.com/book", "https://booksy.com/halcyra-example"],
                      "Example Plaza, 100 Example Ave", "28299")
check("rows: addr_key and street_number come from source_match.make_record",
      a["addr_key"] == _rec["addr_key"] == "example ave|28299" and a["street_number"] == _rec["number"] == "100")
check("rows: street number '300A' is stored as its digit run",
      RS[2]["lead"]["street_number"] == "300")
check("rows: source_license is the converter's JSON string; '[]' when no license",
      a["source_license"] == '["CDLA-Permissive-2.0"]' and RS[1]["lead"]["source_license"] == "[]")
check("rows: attrs_json is canonical JSON of the converter's source_attrs, no address_group",
      json.loads(a["attrs_json"]) == so.row_to_lead(RAW[0], RELEASE, DAY1)["source_attrs"]
      and "address_group" not in json.loads(a["attrs_json"]))
check("rows: one field row per value, socials as social:<platform>",
      sorted(r["field"] for r in RS[0]["fields"]) == sorted(
          ["business_name", "address", "city", "region", "postal_code", "phone", "website", "social:instagram"]))
check("rows: content_sha256 is a SHA-256 hex", len(a["content_sha256"]) == 64)
check("hash: same content on a later retrieved_at date -> same content_sha256",
      [r["lead"]["content_sha256"] for r in rowsets(day=DAY2)] == [r["lead"]["content_sha256"] for r in RS])
check("hash: same content in a later release (source_url differs) -> same content_sha256",
      [r["lead"]["content_sha256"] for r in rowsets(release=RELEASE2)] == [r["lead"]["content_sha256"] for r in RS])
_chg = [dict(r) for r in RAW]
_chg[0] = {**RAW[0], "phones": ["+17045550499"]}
check("hash: a changed phone changes content_sha256",
      rowsets(_chg)[0]["lead"]["content_sha256"] != a["content_sha256"])
_chg_lic = {**RAW[0], "sources": []}
_chg_attr = {**RAW[0], "operating_status": "permanently_closed"}
check("hash: a changed license or attribute changes content_sha256",
      rowsets([_chg_lic])[0]["lead"]["content_sha256"] != a["content_sha256"]
      and rowsets([_chg_attr])[0]["lead"]["content_sha256"] != a["content_sha256"])

# ================================================================================== 4. loads and idempotency
conn = new_db("load.db")
r1 = load(conn, RS, "run-1")
check("load 1: inserted 3, updated 0, unchanged 0, rejected 0",
      (r1["inserted"], r1["updated"], r1["unchanged"], r1["rejected"]) == (3, 0, 0, 0))
check("load 1: 3 leads, field rows as built", count(conn, "leads") == 3
      and count(conn, "lead_fields") == sum(len(r["fields"]) for r in RS))
fsha1 = db.frame_sha256(r1["keys"])
r2 = load(conn, rowsets(), "run-2")
check("load 2 (same input): inserted 0, updated 0, unchanged 3",
      (r2["inserted"], r2["updated"], r2["unchanged"], r2["rejected"]) == (0, 0, 3, 0))
check("load 2: same lead count, same frame hash", count(conn, "leads") == 3 and db.frame_sha256(r2["keys"]) == fsha1)
_sha_before = [r[0] for r in conn.execute("SELECT content_sha256 FROM leads ORDER BY lead_key")]
r3 = load(conn, rowsets(day=DAY2), "run-3")
check("load 3 (later retrieved_at date): inserted 0, updated 0, unchanged 3",
      (r3["inserted"], r3["updated"], r3["unchanged"]) == (0, 0, 3))
check("load 3: stored hashes, retrieved_at and last_run_id unchanged",
      [r[0] for r in conn.execute("SELECT content_sha256 FROM leads ORDER BY lead_key")] == _sha_before
      and {r[0] for r in conn.execute("SELECT retrieved_at FROM lead_fields")} == {DAY1}
      and {r[0] for r in conn.execute("SELECT last_run_id FROM leads")} == {"run-1"})
check("load 3: 0 groups on lower(lead_key), overture_id, place_id",
      db.duplicate_groups(conn) == {"lower_lead_key": 0, "overture_id": 0, "place_id": 0})

r4 = load(conn, rowsets(_chg, day=DAY2), "run-4")
check("load 4 (changed phone): updated 1, inserted 0, unchanged 2",
      (r4["inserted"], r4["updated"], r4["unchanged"]) == (0, 1, 2))
_ra = conn.execute("SELECT * FROM leads WHERE lead_key = 'ovt:e2e-a'").fetchone()
_ph = conn.execute("SELECT * FROM lead_fields WHERE lead_key = 'ovt:e2e-a' AND field = 'phone'").fetchone()
check("load 4: the stored phone, phone_e164 and hash are the new ones",
      _ph["value"] == "+17045550499" and _ph["retrieved_at"] == DAY2 and _ra["phone_e164"] == '["+17045550499"]'
      and _ra["content_sha256"] == rowsets(_chg)[0]["lead"]["content_sha256"])
check("load 4: last_run_id moves, first_run_id and created_at stay",
      _ra["last_run_id"] == "run-4" and _ra["first_run_id"] == "run-1")
check("load 4: an unchanged field of the updated lead keeps its first retrieved_at",
      conn.execute("SELECT retrieved_at FROM lead_fields WHERE lead_key = 'ovt:e2e-a' AND field = 'address'")
      .fetchone()[0] == DAY1)
check("load 4: the other leads keep last_run_id run-1",
      {r[0] for r in conn.execute("SELECT last_run_id FROM leads WHERE lead_key <> 'ovt:e2e-a'")} == {"run-1"})

_noweb = [{**_chg[0], "websites": []}] + list(RAW[1:])
r5 = load(conn, rowsets(_noweb), "run-5")
check("load 5 (website removed): updated 1, and the stale website row is deleted",
      r5["updated"] == 1 and r5["inserted"] == 0 and conn.execute(
          "SELECT count(*) FROM lead_fields WHERE lead_key = 'ovt:e2e-a' AND field = 'website'").fetchone()[0] == 0)

conn_rep = new_db("repeat.db")
r6 = load(conn_rep, rowsets(RAW + [RAW[1], {**RAW[1], "phones": ["+17045550488"]}]), "run-r")
check("repeat: a lead_key repeated in one input -> rejected 2, written once (first occurrence)",
      r6["rejected"] == 2 and r6["inserted"] == 3 and count(conn_rep, "leads") == 3
      and conn_rep.execute("SELECT value FROM lead_fields WHERE lead_key = 'ovt:e2e-b' AND field = 'phone'")
      .fetchone()[0] == "+17045550411")

conn_crash = new_db("crash.db")


class Boom(Exception):
    pass


def _crash():
    with db.transaction(conn_crash):
        db.insert_run(conn_crash, {"run_id": "run-c", "kind": "overture", "query_sha256": "x", "started_at": "t"})
        db.upsert_leads(conn_crash, RS[:2], "test_area", "run-c")
        db.add_frame_members(conn_crash, "run-c", ["ovt:e2e-a", "ovt:e2e-b"])
        raise Boom()


check("crash: an exception mid-load is re-raised", isinstance(raises(_crash, Boom), Boom))
check("crash: nothing was written (leads, fields, frame, runs all 0)",
      [count(conn_crash, t) for t in ("leads", "lead_fields", "frame_members", "source_runs")] == [0, 0, 0, 0])

# ================================================================================== 5. constraints
cc = new_db("constraints.db")
load(cc, RS, "run-1")
_ins = ("INSERT INTO leads(lead_key, area, source, overture_id, place_id, attrs_json, content_sha256, first_run_id, "
        "last_run_id) VALUES (?, 'x', ?, ?, ?, '{}', 'h', 'r', 'r')")
check("check: a source outside overture/option_c is refused", integrity(cc, _ins, ("ovt:z1", "web", "z1", None)))
check("check: an overture lead_key that is not 'ovt:'||overture_id is refused",
      integrity(cc, _ins, ("ovt:z1", "overture", "z2", None)))
check("check: an overture lead with a NULL overture_id is refused",
      integrity(cc, _ins, ("ovt:z1", "overture", None, None)))
check("check: an option_c lead_key that is not 'gpl:'||place_id is refused",
      integrity(cc, _ins, ("gpl:P9", "option_c", None, "P8")))
check("check: a NULL attrs_json is refused", integrity(
    cc, "INSERT INTO leads(lead_key, area, source, overture_id, attrs_json, content_sha256, first_run_id, "
        "last_run_id) VALUES ('ovt:z3', 'x', 'overture', 'z3', NULL, 'h', 'r', 'r')"))
check("check: a correct option_c lead is accepted", integrity(cc, _ins, ("gpl:P1", "option_c", None, "P1")) is None)
check("unique: overture_id is UNIQUE (an option_c lead reusing one is refused)",
      integrity(cc, _ins, ("gpl:P2", "option_c", "e2e-a", "P2")))
check("unique: place_id is UNIQUE (an overture lead reusing one is refused)",
      integrity(cc, _ins, ("ovt:z4", "overture", "z4", "P1")))
check("unique: a second lead with the same lead_key is refused", integrity(cc, _ins, ("ovt:e2e-a", "overture", "e2e-a", None)))
check("check: source_runs.kind outside overture/option_c is refused", integrity(
    cc, "INSERT INTO source_runs(run_id, kind, query_sha256, started_at) VALUES ('r1', 'web', 'q', 't')"))
check("check: source_runs.query_sha256 and started_at are NOT NULL",
      integrity(cc, "INSERT INTO source_runs(run_id, kind, started_at) VALUES ('r2', 'overture', 't')")
      and integrity(cc, "INSERT INTO source_runs(run_id, kind, query_sha256) VALUES ('r3', 'overture', 'q')"))
check("check: lead_fields.source outside the four sources is refused", integrity(
    cc, "INSERT INTO lead_fields(lead_key, field, value, source) VALUES ('ovt:e2e-a', 'x1', 'v', 'web')"))
check("check: lead_fields.source NULL is accepted", integrity(
    cc, "INSERT INTO lead_fields(lead_key, field, value, source) VALUES ('ovt:e2e-a', 'x2', 'v', NULL)") is None)
check("fk: a lead_fields row for an unknown lead is refused", integrity(
    cc, "INSERT INTO lead_fields(lead_key, field, value) VALUES ('ovt:nobody', 'phone', 'v')"))
check("pk: a repeated (lead_key, field) is refused", integrity(
    cc, "INSERT INTO lead_fields(lead_key, field, value) VALUES ('ovt:e2e-a', 'phone', 'v')"))
cc.execute("INSERT INTO frame_members VALUES ('run-1', 'ovt:e2e-a')")
check("pk: a repeated (run_id, lead_key) in frame_members is refused",
      integrity(cc, "INSERT INTO frame_members VALUES ('run-1', 'ovt:e2e-a')"))
check("fk: an option_c_links row for an unknown lead is refused", integrity(
    cc, "INSERT INTO option_c_links VALUES ('P7', 'ovt:nobody', 'a', 'r')"))

# ---- the Place ID trigger
check("trigger: a Place ID already in leads.place_id cannot go into option_c_links",
      integrity(cc, "INSERT INTO option_c_links VALUES ('P1', 'ovt:e2e-a', 'a', 'r')"))
check("trigger: a new Place ID can be linked", integrity(
    cc, "INSERT INTO option_c_links VALUES ('P5', 'ovt:e2e-a', 'c', 'r')") is None)
check("trigger: a Place ID already linked cannot become an option_c lead",
      integrity(cc, _ins, ("gpl:P5", "option_c", None, "P5")))
check("trigger: an update of leads.place_id to a linked Place ID is refused",
      integrity(cc, "UPDATE leads SET place_id = 'P5' WHERE lead_key = 'ovt:e2e-b'"))
check("trigger: an update of option_c_links.place_id to a lead's Place ID is refused",
      integrity(cc, "UPDATE option_c_links SET place_id = 'P1' WHERE place_id = 'P5'"))
check("trigger: 0 Place ID groups across the two tables after the refusals",
      db.duplicate_groups(cc) == {"lower_lead_key": 0, "overture_id": 0, "place_id": 0})
cc.execute("PRAGMA ignore_check_constraints = ON")
cc.execute("INSERT INTO leads(lead_key, area, source, overture_id, attrs_json, content_sha256, first_run_id, "
           "last_run_id) VALUES ('ovt:E2E-A', 'x', 'overture', 'E2E-A', '{}', 'h', 'r', 'r')")
check("dup query: a lead_key differing only in case is counted as a lower(lead_key) group",
      db.duplicate_groups(cc)["lower_lead_key"] == 1)

# ================================================================================== 6. rows <-> state
conn = new_db("roundtrip.db")
load(conn, RS, "run-1")
with db.transaction(conn):
    db.set_address_groups(conn, ["ovt:e2e-a", "ovt:e2e-b", "ovt:e2e-c"], {"ovt:e2e-a": "addr:0123456789abcdef"})
conn.execute("INSERT INTO option_c_links VALUES ('PLACE-X', 'ovt:e2e-c', 'c', 'run-oc')")
_ok_rt, _ok_init = True, True
for rs in RS:
    k = rs["lead"]["lead_key"]
    st = db.lead_to_state(conn, k, "graph-1", "abc123")
    back = db.state_to_rows(st)
    _ok_rt &= back == db.read_rows(conn, k)
    conv = so.row_to_lead(next(r for r in RAW if "ovt:" + r["id"] == k), RELEASE, DAY1)
    want = ls.initial_state(k, "overture", fields=conv["fields"], socials=conv["socials"],
                            place_id="PLACE-X" if k == "ovt:e2e-c" else None, overture_id=conv["overture_id"],
                            overture_release=RELEASE, source_license=conv["source_license"], run_id="graph-1",
                            code_commit="abc123",
                            source_attrs={**conv["source_attrs"],
                                          "address_group": "addr:0123456789abcdef" if k == "ovt:e2e-a" else None,
                                          "domain_frame_count": 0})     # no overture run in this database
    _ok_init &= st == want
check("round trip: state_to_rows(lead_to_state(rows)) == the stored rows, for every lead", _ok_rt)
check("round trip: lead_to_state equals initial_state built from the converter output", _ok_init)
_sta = db.lead_to_state(conn, "ovt:e2e-a", "g", "c")
check("round trip: address_group is in source_attrs, not in attrs_json",
      _sta["source_attrs"]["address_group"] == "addr:0123456789abcdef"
      and "address_group" not in json.loads(db.read_rows(conn, "ovt:e2e-a")["lead"]["attrs_json"]))
_stc = db.lead_to_state(conn, "ovt:e2e-c", "g", "c")
check("round trip: an Overture lead's place_id comes from option_c_links",
      _stc["place_id"] == "PLACE-X" and db.state_to_rows(_stc)["lead"]["linked_place_id"] == "PLACE-X"
      and db.state_to_rows(_stc)["lead"]["place_id"] is None)
check("round trip: socials come back by platform", set(_sta["socials"]) == {"instagram"})
check("round trip: the recomputed content_sha256 equals the stored one",
      all(db.state_to_rows(db.lead_to_state(conn, k, "g", "c"))["lead"]["content_sha256"]
          == db.read_rows(conn, k)["lead"]["content_sha256"] for k in ("ovt:e2e-a", "ovt:e2e-b", "ovt:e2e-c")))
_opt = ls.initial_state("gpl:PLACE-Y", "option_c", place_id="PLACE-Y", fields={
    "business_name": ls.source_field(NAME2, "option_c_site", "https://quorvane.example/", DAY1,
                                     '{"name": "' + NAME2 + '"}')})
_opt_rows = db.state_to_rows(_opt)
check("state_to_rows: an option_c lead keeps its own place_id, no link",
      _opt_rows["lead"]["place_id"] == "PLACE-Y" and _opt_rows["lead"]["linked_place_id"] is None
      and [r["field"] for r in _opt_rows["fields"]] == ["business_name"])
check("state_to_rows: a fixture-source state is refused (not stored in the e2e database)",
      isinstance(raises(lambda: db.state_to_rows(ls.initial_state("ovt:f1", "fixture")), ValueError), ValueError))
check("rows: an unknown field name is refused",
      isinstance(raises(lambda: db.check_field_name("emails"), ValueError), ValueError)
      and isinstance(raises(lambda: db.check_field_name("social:"), ValueError), ValueError))

# ---- graph results
_fin = dict(_sta, status="ok", route="phone_or_visit", intake={"decision": "keep", "reasons": []},
            reason_codes=["X"], stage_status={**_sta["stage_status"], "intake": "ok"})
db.write_graph_result(conn, "graph-1", _fin, finished_at="2026-12-11T00:00:00Z")
_gr = conn.execute("SELECT * FROM graph_results").fetchone()
check("graph_results: one row with the state's JSON fields",
      _gr["graph_run_id"] == "graph-1" and _gr["lead_key"] == "ovt:e2e-a" and _gr["status"] == "ok"
      and _gr["route"] == "phone_or_visit" and json.loads(_gr["intake_json"]) == {"decision": "keep", "reasons": []}
      and json.loads(_gr["reason_codes_json"]) == ["X"] and json.loads(_gr["stage_status_json"])["intake"] == "ok"
      and _gr["code_commit"] == "c" and _gr["finished_at"] == "2026-12-11T00:00:00Z")
check("graph_results: the same (graph_run_id, lead_key) again is refused",
      isinstance(raises(lambda: db.write_graph_result(conn, "graph-1", _fin), sqlite3.IntegrityError),
                 sqlite3.IntegrityError) and count(conn, "graph_results") == 1)
db.write_graph_result(conn, "graph-2", _fin)
check("graph_results: another graph run id is stored", count(conn, "graph_results") == 2)

# ================================================================================== 7. evidence check
conn = new_db("evidence.db")
load(conn, RS, "run-1")
check("evidence: every converter field passes (0 failures)", db.evidence_check(conn, quiet=True) == 0)
_q = conn.execute("SELECT * FROM lead_fields WHERE lead_key = 'ovt:e2e-c' AND field = 'business_name'").fetchone()
check("evidence: a value with a quote is not a raw substring of its JSON text, but passes as a decoded leaf",
      _q["value"] not in _q["source_text"] and db.field_evidence_ok(_q))
check("evidence: 0 failures for a subset of leads too", db.evidence_check(conn, ["ovt:e2e-a"], quiet=True) == 0)
conn.execute("UPDATE lead_fields SET value = '+17045550999' WHERE lead_key = 'ovt:e2e-a' AND field = 'phone'")
check("evidence: a tampered value fails (1 failure)", db.evidence_check(conn, quiet=True) == 1)
check("evidence: the failure is not counted for another lead", db.evidence_check(conn, ["ovt:e2e-b"], quiet=True) == 0)
conn.execute("UPDATE lead_fields SET source_url = NULL WHERE lead_key = 'ovt:e2e-b' AND field = 'address'")
conn.execute("UPDATE lead_fields SET retrieved_at = NULL WHERE lead_key = 'ovt:e2e-b' AND field = 'city'")
check("evidence: a missing source URL or retrieval date fails too (3 failures)", db.evidence_check(conn, quiet=True) == 3)
check("evidence: a field with no value is not delivered and passes",
      db.field_evidence_ok({"value": None, "source_text": None, "source_url": None, "retrieved_at": None}))
check("evidence: a value absent from non-JSON text fails",
      not db.field_evidence_ok({"value": "abc", "source_text": "xyz", "source_url": "u", "retrieved_at": DAY1}))

# ================================================================================== 8. frames
check("frame_sha256: SHA-256 of the sorted keys, one per line, trailing newline",
      db.frame_sha256(["ovt:b", "ovt:a", "gpl:c"]) == hashlib.sha256(b"gpl:c\novt:a\novt:b\n").hexdigest()
      == "6f870f14242e31becc833b1dbce32460f65b7a20a218a8f59afb63a490ec04e8")
check("frame_sha256: order of the input does not matter",
      db.frame_sha256(["gpl:c", "ovt:a", "ovt:b"]) == db.frame_sha256(["ovt:b", "gpl:c", "ovt:a"]))
check("frame_sha256: the empty frame is the SHA-256 of nothing", db.frame_sha256([]) == hashlib.sha256(b"").hexdigest())
fm = new_db("frames.db")
with db.transaction(fm):
    db.insert_run(fm, {"run_id": "run-1", "area": "test_area", "kind": "overture", "query_sha256": "q",
                       "started_at": "2026-12-11T00:00:00Z"})
    up = db.upsert_leads(fm, RS, "test_area", "run-1")
    db.add_frame_members(fm, "run-1", up["keys"])
    db.finish_run(fm, "run-1", "2026-12-11T00:01:00Z", 3, 3, 0, 0, 0, db.frame_sha256(up["keys"]))
check("frames: frame_keys returns the run's keys sorted", db.frame_keys(fm, "run-1") == sorted(up["keys"]))
_run = db.runs(fm, area="test_area", kind="overture")
check("frames: runs() returns the run with its counts and frame hash",
      len(_run) == 1 and _run[0]["inserted"] == 3 and _run[0]["frame_sha256"] == db.frame_sha256(up["keys"])
      and _run[0]["finished_at"] == "2026-12-11T00:01:00Z")
check("view: name_scan_business_names holds one row per stored business name",
      fm.execute("SELECT count(*) FROM name_scan_business_names").fetchone()[0] == 3)

# ================================================================================== 8b. domain_frame_count (B8 input)
W, B, S, Y, Z = ("https://www.wexadorn-example.com/", "https://brivatto-example.com/", "https://selmuric-example.com/",
                 "https://yorvantel-example.com/", "https://zanquiver-example.com/")
BOOKSY = "https://booksy.com/a-example"
DOM = [  # (id, websites, street); every lead has the same invented name, only domains and locations matter here
    *[(f"dw{i}", (W, BOOKSY), f"40{i} Example Ave") for i in range(1, 5)],   # W at 4 locations (booksy on them too)
    ("db1", (B,), "411 Example Ave"),                        # B on 3 records at 2 locations (db3 repeats db1's)
    ("db2", (B,), "412 Example Ave"),
    ("db3", (B,), "411 Example Avenue"),
    ("ds1", (S,), "421 Example Ave"),                        # S at 1
    ("dy1", (Y,), "431 Example Ave"),                        # Y at 2 (dy1 and dtwo)
    ("dtwo", (Y, Z), "432 Example Ave"),                     # two key domains: Y at 2, Z at 1 -> max 2 (not 3)
    ("dp1", (BOOKSY,), "441 Example Ave"),                   # a shared platform only -> 0 (booksy is at 5 locations)
    ("dn1", (), "451 Example Ave"),                          # no website -> 0
]
DOM_OUT = ("dout", (W,), "461 Example Ave")                  # same area, not in the latest frame
DOM_OTHER = ("dother", (W,), "471 Example Ave")              # another area with its own run
dm = new_db("domains.db")
_dom_rs = rowsets([raw(i, NAME2, s, websites=w) for i, w, s in DOM])
_dom_keys = [rs["lead"]["lead_key"] for rs in _dom_rs]
load(dm, _dom_rs + rowsets([raw(DOM_OUT[0], NAME2, DOM_OUT[2], websites=DOM_OUT[1])]), "run-d1", "dom_area")
load(dm, rowsets([raw(DOM_OTHER[0], NAME2, DOM_OTHER[2], websites=DOM_OTHER[1])]), "run-o1", "other_area")
check("domain count: before any overture run every lead counts 0",
      all(db.domain_frame_count(dm, k) == 0 for k in _dom_keys))


def _frame_run(conn, run_id, area, keys, started):
    with db.transaction(conn):
        db.insert_run(conn, {"run_id": run_id, "area": area, "kind": "overture", "query_sha256": "q",
                             "started_at": started})
        db.add_frame_members(conn, run_id, keys)


_frame_run(dm, "run-old", "dom_area", _dom_keys + ["ovt:dout"], "2026-12-10T00:00:00Z")   # older frame holds dout
_frame_run(dm, "run-d1", "dom_area", _dom_keys, "2026-12-11T00:00:00Z")                   # latest frame: not dout
_frame_run(dm, "run-o1", "other_area", ["ovt:dother"], "2026-12-12T00:00:00Z")
check("domain count: latest_overture_run_id picks the area's latest run",
      db.latest_overture_run_id(dm, "dom_area") == "run-d1" and db.latest_overture_run_id(dm, "other_area") == "run-o1"
      and db.latest_overture_run_id(dm, "no_area") is None)
_dc = {k[4:]: db.domain_frame_count(dm, k) for k in _dom_keys + ["ovt:dout", "ovt:dother"]}
check("domain count: 4 locations carry the domain -> 4", all(_dc[f"dw{i}"] == 4 for i in range(1, 5)))
check("domain count: 3 records at 2 locations -> 2 (B11(c): a duplicate record counts once)",
      all(_dc[f"db{i}"] == 2 for i in range(1, 4)))
check("domain count: 1 record -> 1", _dc["ds1"] == 1)
check("domain count: two key domains -> the maximum (2), not the sum", _dc["dtwo"] == 2 and _dc["dy1"] == 2)
check("domain count: a shared platform only -> 0 (though at 5 locations)", _dc["dp1"] == 0)
check("domain count: no website -> 0", _dc["dn1"] == 0)
check("domain count: only the latest frame counts; a non-member is counted against it (4, not 5)", _dc["dout"] == 4)
check("domain count: another area's frame is separate (1)", _dc["dother"] == 1)
check("domain count: counting is source_match.domain_location_counts over the frame's match records",
      all(_dc[k[4:]] == max([sm.domain_location_counts(db.match_records(dm, _dom_keys))[sm.registered_domain(u)]
                             for u in w if u != BOOKSY] or [0]) for k, (_, w, _s) in zip(_dom_keys, DOM)))
check("domain count: the B2(b)/B6(b) linking limit is separate and still counts records (db* is on 3)",
      sm.frame_shared_domains([{"domains": json.loads(db.read_rows(dm, k)["lead"]["root_domain"])} for k in _dom_keys])
      == frozenset({"wexadorn-example.com", "brivatto-example.com", "booksy.com"}))
_stw = db.lead_to_state(dm, "ovt:dw1", "g", "c")
check("domain count: lead_to_state puts the int in source_attrs next to address_group",
      _stw["source_attrs"]["domain_frame_count"] == 4 and type(_stw["source_attrs"]["domain_frame_count"]) is int
      and "address_group" in _stw["source_attrs"])
check("domain count: state round trip still equals the stored rows (count dropped, never stored)",
      all(db.state_to_rows(db.lead_to_state(dm, k, "g", "c")) == db.read_rows(dm, k) for k in _dom_keys))
check("domain count: never in attrs_json", all("domain_frame_count" not in json.loads(r[0])
                                               for r in dm.execute("SELECT attrs_json FROM leads")))
_hash_before = dict(dm.execute("SELECT lead_key, content_sha256 FROM leads").fetchall())
_frame_run(dm, "run-d2", "dom_area", [k for k in _dom_keys if k != "ovt:dw4"], "2026-12-12T00:00:00Z")
_stw2 = db.lead_to_state(dm, "ovt:dw1", "g", "c")
check("domain count: a new frame without one W location -> 3", _stw2["source_attrs"]["domain_frame_count"] == 3)
check("domain count: changing the frame leaves every stored content_sha256 unchanged",
      dict(dm.execute("SELECT lead_key, content_sha256 FROM leads").fetchall()) == _hash_before)
check("domain count: the recomputed hash from the state equals the stored one with either count",
      db.state_to_rows(_stw)["lead"]["content_sha256"] == db.state_to_rows(_stw2)["lead"]["content_sha256"]
      == _hash_before["ovt:dw1"])
_again = load(dm, rowsets([raw(i, NAME2, s, websites=w) for i, w, s in DOM]), "run-d3", "dom_area")
check(f"domain count: a second load is unchanged {len(DOM)}, updated 0, inserted 0",
      (_again["unchanged"], _again["updated"], _again["inserted"]) == (len(DOM), 0, 0)
      and dict(dm.execute("SELECT lead_key, content_sha256 FROM leads").fetchall()) == _hash_before)
check("domain count: a missing lead raises KeyError", isinstance(raises(lambda: db.domain_frame_count(dm, "ovt:nope"),
                                                                        KeyError), KeyError))


# ================================================================================== 8c. the area frame (union)
def _overture_only_count(conn, lead_key):
    """domain_frame_count over the latest overture frame only (no option C members): the Charlotte reference."""
    row = conn.execute("SELECT area, root_domain FROM leads WHERE lead_key = ?", (lead_key,)).fetchone()
    keys = {d for d in (sm.key_domain(x) for x in json.loads(row["root_domain"] or "[]")) if d}
    run_id = db.latest_overture_run_id(conn, row["area"]) if keys else None
    if run_id is None:
        return 0
    recs = db.match_records(conn, [r[0] for r in conn.execute(
        "SELECT l.lead_key FROM frame_members f JOIN leads l ON l.lead_key = f.lead_key "
        "WHERE f.run_id = ? AND l.area = ?", (run_id, row["area"]))])
    c = sm.domain_location_counts(recs)
    return max(c.get(d, 0) for d in keys)


_all_dm = [r[0] for r in dm.execute("SELECT lead_key FROM leads WHERE area = 'dom_area'")]
check("union, no option_c run: the frame is the latest overture run's frame (same keys)",
      db.union_frame_keys(dm, "dom_area") == db.frame_keys(dm, db.latest_overture_run_id(dm, "dom_area"))
      and db.option_c_run_ids(dm, "dom_area") == [])
check("union, no option_c run: every domain count equals the overture-only count (Charlotte unchanged)",
      all(db.domain_frame_count(dm, k) == _overture_only_count(dm, k) for k in _all_dm + ["ovt:dother"]))
check("union: an area with no run at all has an empty frame", db.union_frame_keys(dm, "no_area") == [])
check("union: overture_run_id picks that run's frame instead of the latest",
      db.union_frame_keys(dm, "dom_area", "run-old") == sorted(_dom_keys + ["ovt:dout"]))

un = new_db("union.db")
_u_rs = rowsets([raw(i, NAME2, f"{n} Example Ave", phones=(f"+170455505{n - 500:02d}",), websites=w)
                 for n, (i, w) in enumerate(
    (("un1", (W,)), ("un2", (W,)), ("un3", (B,))), start=500)])


def _gpl_fields(w, street):
    return {n: ls.source_field(v, "option_c_site", w, DAY1, v) for n, v in (
        ("business_name", NAME3), ("website", w), ("address", street), ("postal_code", "28299"))}


_g1 = db.rows_from_option_c("fakepid-0001", _gpl_fields(W, "510 Example Ave"), attrs={"venue": None})
_g2 = db.rows_from_option_c("fakepid-0002", _gpl_fields(S, "512 Example Ave"))
check("rows_from_option_c: lead key gpl:<id>, source option_c, place_id set, no release or license",
      (_g1["lead"]["lead_key"], _g1["lead"]["source"], _g1["lead"]["place_id"], _g1["lead"]["overture_release"],
       _g1["lead"]["source_license"]) == ("gpl:fakepid-0001", "option_c", "fakepid-0001", None, None)
      and json.loads(_g1["lead"]["root_domain"]) == ["wexadorn-example.com"])
check("rows_from_option_c: an empty Place ID raises", isinstance(raises(lambda: db.rows_from_option_c("", {}),
                                                                       ValueError), ValueError))
with db.transaction(un):
    db.insert_run(un, {"run_id": "u-ovt", "area": "ua", "kind": "overture", "query_sha256": "q",
                       "started_at": "2026-12-11T00:00:00Z"})
    _up = db.upsert_leads(un, _u_rs, "ua", "u-ovt")
    db.add_frame_members(un, "u-ovt", _up["keys"])
_ovt_only = db.union_frame_keys(un, "ua")
with db.transaction(un):
    for _rid, _st in (("u-oc1", "2026-12-12T00:00:00Z"), ("u-oc2", "2026-12-12T00:01:00Z"),
                      ("u-oc3", "2026-12-12T00:02:00Z")):
        db.insert_run(un, {"run_id": _rid, "area": "ua", "kind": "option_c", "query_sha256": "q", "started_at": _st})
    db.upsert_lead(un, _g1, "ua", "u-oc1")
    db.upsert_lead(un, _g2, "ua", "u-oc3")
    db.add_frame_members(un, "u-oc1", ["gpl:fakepid-0001"])       # u-oc2 wrote nothing: no members
    db.add_frame_members(un, "u-oc3", ["gpl:fakepid-0002"])
    db.insert_run(un, {"run_id": "u-ocx", "area": "other", "kind": "option_c", "query_sha256": "q",
                       "started_at": "2026-12-12T00:03:00Z"})
    db.add_frame_members(un, "u-ocx", ["ovt:dother-x"])
check("union: the overture frame plus the members of EVERY option_c run of the area (one with none included)",
      db.union_frame_keys(un, "ua") == sorted(_ovt_only + ["gpl:fakepid-0001", "gpl:fakepid-0002"])
      and db.option_c_run_ids(un, "ua") == ["u-oc1", "u-oc2", "u-oc3"])
check("union: another area's option_c run is not in the frame", "ovt:dother-x" not in db.union_frame_keys(un, "ua"))
check("domain count over the union: 2 Overture locations + 1 gpl: location -> 3 (overture-only would say 2)",
      db.domain_frame_count(un, "ovt:un1") == 3 == db.domain_frame_count(un, "gpl:fakepid-0001")
      and _overture_only_count(un, "ovt:un1") == 2)
check("overture_match_records: the Overture leads of the latest overture frame only, as match records",
      [r["key"] for r in db.overture_match_records(un, "ua")] == sorted(_up["keys"])
      and db.overture_match_records(un, "no_area") == [])
check("match_records: the same record as match_record over the stored rows",
      db.match_records(un, ["gpl:fakepid-0001"]) == [db.match_record("gpl:fakepid-0001",
                                                                     db.read_rows(un, "gpl:fakepid-0001")["fields"])])
_g3 = db.rows_from_option_c("fakepid-0003", {"business_name": ls.source_field(NAME2, "option_c_site", B, DAY1, NAME2),
                                              "address": ls.source_field("502 Example Avenue", "option_c_site", B,
                                                                         DAY1, "502 Example Avenue"),
                                              "postal_code": ls.source_field("28299", "option_c_site", B, DAY1,
                                                                             "28299")})
with db.transaction(un):
    db.upsert_lead(un, _g3, "ua", "u-oc3")
    db.add_frame_members(un, "u-oc3", ["gpl:fakepid-0003"])
    _rg = db.recompute_address_groups(un, "ua")
_grp = dict(un.execute("SELECT lead_key, address_group FROM leads").fetchall())
check("recompute_address_groups: B6 over the union groups an Overture lead with a gpl: lead (same address, name)",
      _grp["ovt:un3"] == _grp["gpl:fakepid-0003"] == sm.group_id(["ovt:un3", "gpl:fakepid-0003"])
      and _rg["keys"] == db.union_frame_keys(un, "ua") and _rg["dedupe"]["groups"] == [["gpl:fakepid-0003", "ovt:un3"]])
check("recompute_address_groups: every other frame lead is NULL", all(
    v is None for k, v in _grp.items() if k not in ("ovt:un3", "gpl:fakepid-0003")))
_hashes = dict(un.execute("SELECT lead_key, content_sha256 FROM leads").fetchall())
with db.transaction(un):
    db.recompute_address_groups(un, "ua")
check("recompute_address_groups: a second pass changes nothing (groups and content hashes)",
      dict(un.execute("SELECT lead_key, address_group FROM leads").fetchall()) == _grp
      and dict(un.execute("SELECT lead_key, content_sha256 FROM leads").fetchall()) == _hashes)
with db.transaction(un):
    db.add_option_c_link(un, "fakepid-0009", "ovt:un1", ("a", "c"), "u-oc3")
    db.set_oc_match(un, "ovt:un1", "matched")
    db.insert_meta(un, "option_c_counts:u-oc3", '{"hits":1}')
check("add_option_c_link: how is stored as the joined rule letters; set_oc_match writes the column",
      un.execute("SELECT how, run_id FROM option_c_links WHERE place_id = 'fakepid-0009'").fetchone()[:] == ("a,c", "u-oc3")
      and un.execute("SELECT oc_match FROM leads WHERE lead_key = 'ovt:un1'").fetchone()[0] == "matched")
check("set_oc_match: only matched, ambiguous or none", isinstance(raises(lambda: db.set_oc_match(un, "ovt:un1", "yes"),
                                                                         ValueError), ValueError))
check("insert_meta: a repeated key raises", isinstance(raises(lambda: db.insert_meta(un, "option_c_counts:u-oc3", "x"),
                                                              sqlite3.IntegrityError), sqlite3.IntegrityError))
check("known_place_ids and held_lead_keys: leads.place_id plus option_c_links; the linked lead keys",
      db.known_place_ids(un) == {"fakepid-0001", "fakepid-0002", "fakepid-0003", "fakepid-0009"}
      and db.held_lead_keys(un) == {"ovt:un1"})
check("union: the schema version is unchanged (5)", db.schema_version(un) == 5 == db.SCHEMA_VERSION)

# ================================================================================== 8d. B11(c): locations, not records
LOC = [  # (id, domain word, street, postcode); the words are coined (git grep -ic: 0 tracked files each)
    ("la1", "tavrisketh", "600 Example Ave", "28299"),       # two locations plus one duplicate record -> 2
    ("la2", "tavrisketh", "600 Example Avenue, Suite 4", "28299"),
    ("la3", "tavrisketh", "610 Example Ave", "28299"),
    ("lb1", "plondvarrow", "620 Example Ave", "28299"),      # three distinct locations -> 3
    ("lb2", "plondvarrow", "630 Example Ave", "28299"),
    ("lb3", "plondvarrow", "620 Sample St", "28299"),
    ("lc1", "grenquivash", "640 Example Ave", "28299"),      # two locations, a no-number record beside one -> 2
    ("lc2", "grenquivash", "650 Sample St", "28299"),
    ("lc3", "grenquivash", "Example Ave", "28299"),
    ("ld1", "velmoricant", "660 Example Ave", "28299"),      # two locations, a no-number record on its own street -> 3
    ("ld2", "velmoricant", "670 Example Ave", "28299"),
    ("ld3", "velmoricant", "Sample St", "28299"),
    ("le1", "dostraphine", "680 Example Ave", "28299"),      # two locations, a record with no ZIP (no key) -> 2
    ("le2", "dostraphine", "690 Example Ave", "28299"),
    ("le3", "dostraphine", "700 Sample St", None),
    ("lf1", "skarvelund", "Harbor Rd", "28299"),             # two no-number records alone on one street -> 1
    ("lf2", "skarvelund", "Harbor Road", "28299"),
    *[(f"lp{i}", None, f"7{i}0 Example Ave", "28299") for i in range(1, 5)],     # a shared platform at 4 locations
]


def _loc_raw(id_, word, street, zip_):
    r = raw(id_, NAME2, street, websites=(f"https://{word}-example.com/" if word else BOOKSY,))
    r["addresses"][0]["postcode"] = zip_
    return r


lc = new_db("locations.db")
_loc_rs = rowsets([_loc_raw(*x) for x in LOC])
load(lc, _loc_rs, "run-l1", "loc_area")
_frame_run(lc, "run-l1", "loc_area", [rs["lead"]["lead_key"] for rs in _loc_rs], "2026-12-19T00:00:00Z")
_lk = {x[0]: "ovt:" + x[0] for x in LOC}
_lcount = {i: db.domain_frame_count(lc, k) for i, k in _lk.items()}
# Protocol B12: the shared-domain rule is flag-only, so it is looked for in the flags and never in the reasons.
_lsd = {i: source_intake.decide(db.lead_to_state(lc, k, "g", "c")) for i, k in _lk.items()}
_shared_flag = {i: ls.INTAKE_SHARED_DOMAIN in d["flags"] and ls.INTAKE_SHARED_DOMAIN not in d["reasons"]
                for i, d in _lsd.items()}
check("B12: the shared-domain code never appears as a skip reason in the location cases",
      not any(ls.INTAKE_SHARED_DOMAIN in d["reasons"] for d in _lsd.values()))


def _loc_case(label, prefix, want, flagged):
    ids = [i for i in _lk if i.startswith(prefix)]
    check(f"B11(c): {label} -> {want}, shared-domain flag {flagged}",
          all(_lcount[i] == want and _shared_flag[i] is flagged for i in ids) and len(ids) >= 2)


_loc_case("two locations plus one duplicate record", "la", 2, False)
_loc_case("three distinct locations", "lb", 3, True)
_loc_case("two locations plus a no-number record on one of their streets", "lc", 2, False)
_loc_case("two locations plus a no-number record on another street", "ld", 3, True)
_loc_case("two locations plus a record with no address key", "le", 2, False)
_loc_case("two no-number records alone on one street (ruling 2026-12-20)", "lf", 1, False)
_loc_case("a shared platform at four locations", "lp", 0, False)

# ================================================================================== 9. no names in output, no DuckDB
_tree = ast.parse(open(os.path.join(SRC, "e2e_db.py"), encoding="utf-8").read())
_imports = {a.name for n in ast.walk(_tree) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(_tree) if isinstance(n, ast.ImportFrom)}
check("e2e_db imports no DuckDB and no network library",
      not ({"duckdb", "requests", "urllib", "socket", "http"} & {m.split(".")[0] for m in _imports if m}))

_out_py, _err_py = io.StringIO(), io.StringIO()
_msgs = []
_fd_out = tempfile.TemporaryFile(mode="w+b")
_fd_err = tempfile.TemporaryFile(mode="w+b")
sys.stdout.flush()
sys.stderr.flush()
_saved = (os.dup(1), os.dup(2))
os.dup2(_fd_out.fileno(), 1)
os.dup2(_fd_err.fileno(), 2)
try:
    with contextlib.redirect_stdout(_out_py), contextlib.redirect_stderr(_err_py):
        c = db.open_db(os.path.join(TMP, "capture.db"))
        rss = rowsets()
        load(c, rss, "run-1")
        load(c, rowsets(_chg), "run-2")
        for rs in rss:
            st = db.lead_to_state(c, rs["lead"]["lead_key"], "g", "c")
            db.state_to_rows(st)
            db.read_rows(c, rs["lead"]["lead_key"])
            db.write_graph_result(c, "g", st)
        db.evidence_check(c)
        c.execute("UPDATE lead_fields SET value = 'tampered' WHERE field = 'business_name'")
        db.evidence_check(c)
        db.duplicate_groups(c)
        for fn in (lambda: db.write_graph_result(c, "g", st),
                   lambda: db.check_field_name("bad field " + PLANTED),
                   lambda: db.read_rows(c, "ovt:missing"),
                   lambda: c.execute(_ins, ("ovt:q1", "overture", "q2", None))):
            try:
                fn()
            except Exception as ex:
                _msgs.append(f"{type(ex).__name__}: {ex}")
        c.close()
finally:
    sys.stdout.flush()
    sys.stderr.flush()
    os.dup2(_saved[0], 1)
    os.dup2(_saved[1], 2)
    os.close(_saved[0])
    os.close(_saved[1])
_fd_out.seek(0)
_fd_err.seek(0)
_captured = "\n".join([_out_py.getvalue(), _err_py.getvalue(), _fd_out.read().decode("utf-8", "replace"),
                       _fd_err.read().decode("utf-8", "replace")])
_fd_out.close()
_fd_err.close()
check("output: the capture saw the evidence counts lines", _captured.count("evidence check:") == 2
      and "failures 0" in _captured and "failures 3" in _captured)
check("output: 4 error messages were raised (checked separately below)", len(_msgs) == 4)
_lc = _captured.lower()
check("output: the planted name never appears in captured stdout or stderr",
      PLANTED.lower() not in _lc and "halcyra" not in _lc)
check("output: no invented name appears in captured stdout or stderr", not any(n.lower() in _lc for n in INVENTED))
check("output: no error message holds an invented name (check_field_name does not echo its argument)",
      not any(n.lower() in m.lower() for m in _msgs for n in INVENTED))

# ---- cleanup ----------------------------------------------------------------------------------------------
for c in _conns:
    try:
        c.close()
    except Exception:
        pass
shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{n_checks} checks")
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
