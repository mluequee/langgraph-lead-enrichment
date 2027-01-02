"""Build contact55.db, the leads of the phase 4 dev run: the Charlotte 55, one lead per hand row (protocol Appendix D, D1 and D6;
phase 4 plan, part 5). Console: counts and hashes only; never a name, an address, a record id or an email.

    python eval/make_contact_leads.py --check                             # offline, writes nothing
    python eval/make_contact_leads.py --fetch-licences --allow-network    # the one download, $0
    python eval/make_contact_leads.py --build                             # writes contact55.db, never over an old one

A shop with an Overture record holds that record's fields, through the usual converter: from the area's frame file when the
record is in it, else from the NC/SC file, which has no licence and no brand. Its licence then comes from the download, whose
names and emails are only compared with the files on disk; any difference stops. A shop with no confirmed record holds the
hand list's name, address, phone and website (source hand_list) and no email.

One row is built from its name only (Marvin, 2027-01-01): Config.by_name_row, whose name two hand lines hold, when no record
was confirmed for it. Neither line is chosen and no cell of either is used. Any other shop in that case is a stop.

Never read: the label sheets, the hand list's other columns (its email among them), and every column of the owner file but
OWNER_COLUMNS. The record sheet is read by code, for the confirmations only, after its hash matched FREEZE.txt.

contact55.db has the schema of e2e.db (the version of src/e2e_db.py when it is built), with one more allowed source (WIDER), plus hand_rows (hand row -> lead) and
saved_owners (the owner names of the 2026-10-07 run). e2e.db and e2e_db.MIGRATIONS are not touched.

Limits: the brand of a record outside the frame file is not known, so intake cannot skip it for a brand; it is counted. No
frame run is stored, so the shared-domain and address-group flags are never set. Flags skip nothing (B12(c)).
The name-only lead has no address, city, region, ZIP, phone, website or email, also when its hand lines hold them. So no page is
read for it, no address can be found, and its result is always blank. The database needs a place_id for a hand_list lead: it is
"row<hand row>", made up here and not a Google Place ID, so the Place ID denylist (a flag only) cannot know this shop.

Exit codes: 0 done, 1 licences are missing (--check), 2 stop.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from dataclasses import dataclass

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402  (puts src/ on the path)
import e2e_db                                     # noqa: E402
import evidence                                   # noqa: E402
import make_contact_sheets as mc                  # noqa: E402
import source_areas                               # noqa: E402
import source_job                                 # noqa: E402
import source_overture                            # noqa: E402
from e2e_freeze import read_freeze                # noqa: E402

EXIT_OK, EXIT_MISSING, EXIT_STOP = 0, 1, 2
RELEASE = "2026-11-18.0"
LEAD_SET = "contact55"
FOLDER = os.path.join(mc.DATA, "e2e", "charlotte")
HAND_LIST = "hand_list"


@dataclass(frozen=True)
class Inputs:
    """The files, and the day each source was read (its fields' retrieved_at)."""
    sheets: mc.Config = mc.Config()
    frame: str = os.path.join(FOLDER, f"frame_{ec.CHARLOTTE_AREA}_{RELEASE}.parquet")
    licences: str = os.path.join(FOLDER, f"{LEAD_SET}_licences_{RELEASE}.parquet")
    owners_csv: str = os.path.join(HERE, "data", "results_20261007_115531.csv")
    db: str = os.path.join(FOLDER, f"{LEAD_SET}.db")
    frame_day: str = "2026-12-11"                 # as in e2e.db
    pull_day: str = "2026-12-06"
    hand_day: str = "2026-08-23"
    truth_day: str = "2026-10-06"                 # the shop list's file date


HAND_COLUMNS = ("id", "business_name", "address", "phone", "website")          # id is the Place ID
OWNER_COLUMNS = ("id", "business_name", "first", "last", "goes_by_name")       # id is the hand row
PULL_SQL = ("SELECT id, name_primary, taxonomy_primary, basic_category, phones, websites, socials, emails, addresses, "
            "operating_status, confidence FROM read_parquet($parquet) WHERE list_contains($ids, id)")
ADDRESS_RE = re.compile(r"(?P<street>.+), (?P<city>[^,]+), (?P<region>[A-Z]{2}) (?P<postal_code>\d{5}(?:-\d{4})?)(?:, USA)?")

# (text of schema version 1, the text contact55.db has in its place). Each must occur exactly once.
WIDER = (
    ("source TEXT NOT NULL CHECK(source IN ('overture','option_c'))",
     "source TEXT NOT NULL CHECK(source IN ('overture','option_c','hand_list'))"),
    ("OR (source='option_c' AND lead_key='gpl:'||place_id)",
     "OR (source='option_c' AND lead_key='gpl:'||place_id)\n                       "
     "OR (source='hand_list' AND lead_key='gpl:'||place_id)"),
    ("source TEXT CHECK(source IN ('overture','option_c_site','google_place_id','fixture') OR source IS NULL)",
     "source TEXT CHECK(source IN ('overture','option_c_site','google_place_id','fixture','hand_list') OR source IS NULL)"),
)
EXTRA_TABLES = ("CREATE TABLE hand_rows(row INTEGER PRIMARY KEY, lead_key TEXT NOT NULL UNIQUE REFERENCES leads(lead_key))",
                "CREATE TABLE saved_owners(lead_key TEXT PRIMARY KEY REFERENCES leads(lead_key), first TEXT, last TEXT, "
                "goes_by TEXT)")


class Stop(Exception):
    """A hard stop. The message holds counts and fixed text only."""


# ------------------------------------------------------------------------------------------------------- the sheets

def confirmed_records(cfg):
    """{hand row: record id or None} of the record sheet, read from the very bytes whose hash matched FREEZE.txt."""
    freeze = os.path.join(cfg.folder, mc.FREEZE_FILE)
    if not os.path.isfile(freeze):
        raise Stop("FREEZE.txt not found.")
    with open(os.path.join(cfg.folder, mc.RECORDS_FILE), "rb") as f:
        sheet = f.read()
    if hashlib.sha256(sheet).hexdigest() != read_freeze(freeze).get("records_sha256"):
        raise Stop("the record sheet does not match FREEZE.txt. It was not read.")
    problems, chosen = mc.read_records(cfg, io.BytesIO(sheet))
    if problems:
        raise Stop(f"the record sheet has {sum(problems.values())} problems.")
    return chosen


def record_ids(cfg, chosen):
    """{hand row: record id} of every shop with a record."""
    return {**mc.known_records(cfg), **{row: i for row, i in chosen.items() if i}}


# ------------------------------------------------------------------------------------------------- the two readers

def _columns(path, wanted):
    """The lines of a CSV as {column: cell}, wanted columns only. Every other cell is dropped as its line is read."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        lines = csv.reader(f)
        head = next(lines, [])
        if any(head.count(c) != 1 for c in wanted):
            raise Stop("a column that is needed is not there exactly once.")
        at = [head.index(c) for c in wanted]
        return [{c: line[i].strip() if i < len(line) else "" for c, i in zip(wanted, at)} for line in lines if any(line)]


def hand_lines(path):
    return _columns(path, HAND_COLUMNS)


def saved_owners(path, shops):
    """{hand row: {first, last, goes_by}} as delivered by the saved run (D6). A row with no name at all has no entry."""
    names, seen, out = {s["row"]: s["shop"] for s in shops}, set(), {}
    for line in _columns(path, OWNER_COLUMNS):
        row = int(line["id"]) if line["id"].isdigit() else None
        if row in seen or names.get(row) != line["business_name"]:
            raise Stop("a row of the owner file does not join to one hand row.")
        seen.add(row)
        owner = {k: evidence.none_if_empty(line[c]) for k, c in (("first", "first"), ("last", "last"), ("goes_by", "goes_by_name"))}
        if any(owner.values()):
            out[row] = owner
    return out


# ------------------------------------------------------------------------------------------------- Overture records

def _query(path, sql, params):
    con = source_overture.offline_connection()
    try:
        return source_overture.fetch_rows(con, sql, {"parquet": os.path.abspath(path).replace("\\", "/"), **params})
    finally:
        con.close()


def _by_id(rows):
    out = {r["id"]: r for r in rows}
    if len(out) != len(rows):
        raise Stop("a record id stands in one file twice.")
    return out


def records_on_disk(inputs, ids):
    """({id: raw row} from the frame file, {id: raw row} of the other ids from the NC/SC file)."""
    ids = set(ids)
    frame = _by_id([r for r in source_job.read_frame(inputs.frame)[0] if r["id"] in ids])
    pull = _by_id(_query(inputs.sheets.parquet, PULL_SQL, {"ids": sorted(ids - set(frame))}) if ids - set(frame) else [])
    if missing := len(ids - set(frame) - set(pull)):
        raise Stop(f"{missing} record ids are not on disk.")
    for r in pull.values():
        r["names"], r["taxonomy"] = {"primary": r.pop("name_primary")}, {"primary": r.pop("taxonomy_primary")}
    return frame, pull


def read_licences(inputs, on_disk):
    """{id: sources} from the download, or None when there is no download yet. Its names and emails are only compared."""
    if not os.path.isfile(inputs.licences):
        return None
    rows = _query(inputs.licences, "SELECT id, names, emails, sources FROM read_parquet($parquet)", {})
    ids = [r["id"] for r in rows]
    missing, repeated, unknown = len(set(on_disk) - set(ids)), len(ids) - len(set(ids)), len(set(ids) - set(on_disk))
    different = sum(1 for r in rows if r["id"] in on_disk and _shown(r) != _shown(on_disk[r["id"]]))
    if missing or repeated or unknown or different:
        raise Stop(f"the downloaded records are not the ones on disk: missing {missing}   repeated {repeated}   not asked for "
                   f"{unknown}   another name or email {different}. Tell Marvin.")
    return {r["id"]: r["sources"] for r in rows}


def _shown(record):
    return (record["names"] or {}).get("primary"), list(record["emails"] or [])


def has_licence(record):
    return any((s or {}).get("license") for s in record.get("sources") or [])


# ------------------------------------------------------------------------------------------------------- the leads

def hand_lead(line, row, inputs):
    """The rows of a shop with no Overture record, from its hand-list line."""
    mc.no_address([list(line.values())])
    place = ADDRESS_RE.fullmatch(line["address"])
    if place is None or not line["id"]:
        raise Stop("a hand-list line has no Place ID, or its address is not in the usual form.")
    url = f"{os.path.basename(inputs.sheets.source_csv)}#row={row}"

    def field(value, cell):
        return {"value": value, "source": HAND_LIST, "source_url": url, "retrieved_at": inputs.hand_day,
                "source_text": source_overture.canonical_json({cell: line[cell]})}
    fields = {k: field(line[k], k) for k in ("business_name", "phone", "website") if line[k]}
    fields.update({k: field(place[v], "address") for k, v in (("address", "street"), ("city", "city"), ("region", "region"),
                                                              ("postal_code", "postal_code"))})
    return e2e_db._rowset(e2e_db.OPTION_C_PREFIX + line["id"], HAND_LIST, None, line["id"], None, None, {}, fields, {})


def name_only_lead(shop, inputs):
    """The rows of the by_name_row shop with no confirmed record: its name from the shop list, and nothing else."""
    mc.no_address([[shop["shop"]]])
    place = f"row{shop['row']}"
    name = {"value": shop["shop"], "source": HAND_LIST, "retrieved_at": inputs.truth_day,
            "source_url": f"{os.path.basename(inputs.sheets.truth_json)}#row={shop['row']}",
            "source_text": source_overture.canonical_json({"business_name": shop["shop"]})}
    return e2e_db._rowset(e2e_db.OPTION_C_PREFIX + place, HAND_LIST, None, place, None, None, {}, {"business_name": name}, {})


def _website(rowset):
    return next((f["value"].strip() for f in rowset["fields"] if f["field"] == "website"), "") or mc.NO_WEBSITE


def make_leads(inputs, chosen):
    """({hand row: rows of the lead}, {hand row: owner name}, counts)."""
    cfg = inputs.sheets
    shops = mc.load_shops(cfg)                    # stops when it is not the expected number
    ids = record_ids(cfg, chosen)
    if len(set(ids.values())) != len(ids):
        raise Stop("two shops have one key.")
    frame, pull = records_on_disk(inputs, ids.values())
    licences = read_licences(inputs, {**frame, **pull})
    for i, r in pull.items():
        r["sources"] = (licences or {}).get(i)
    lines = {}
    for line in hand_lines(cfg.source_csv):
        lines.setdefault(mc.name_key(line["business_name"]), []).append(line)
    leads, name_only = {}, 0
    for s in shops:
        row, i = s["row"], ids.get(s["row"])
        if i:
            record, day = (frame[i], inputs.frame_day) if i in frame else (pull[i], inputs.pull_day)
            leads[row] = e2e_db.rows_from_converter(source_overture.row_to_lead(record, RELEASE, day))
            continue
        mine = lines.get(mc.name_key(s["shop"]), [])
        if row == cfg.by_name_row and len(mine) == 2:
            leads[row], name_only = name_only_lead(s, inputs), name_only + 1
            continue
        line = mc._hand_line(mine, None) if mine else None
        if line is None:
            raise Stop("a shop with no record has no hand line, or two possible ones.")
        leads[row] = hand_lead(line, row, inputs)
    if len({x["lead"]["lead_key"] for x in leads.values()}) != len(shops):
        raise Stop("two shops have one key.")
    on_file = {r[0]: r[4] for r in mc.label_rows(cfg, chosen)}
    if wrong := sum(_website(x) != on_file[row] for row, x in leads.items()):
        raise Stop(f"{wrong} leads have a website that is not the label sheet's website on file.")
    owners = saved_owners(inputs.owners_csv, shops)
    return leads, owners, {
        "leads": len(leads), "frame": len(frame), "pull": len(pull), "hand": len(leads) - len(ids), "name_only": name_only,
        "no_licence": sum(not has_licence(r) for r in (*frame.values(), *pull.values())),
        "emails": sum(any(f["field"] == "email" for f in x["fields"]) for x in leads.values()), "owners": len(owners)}


# ----------------------------------------------------------------------------------------------------- the database

def wide_schema():
    """Schema version 1 with the wider lists of WIDER."""
    out = list(e2e_db.MIGRATIONS[1])
    for old, new in WIDER:
        if sum(s.count(old) for s in out) != 1:
            raise ValueError("a text of schema version 1 to replace does not occur exactly once")
        out = [s.replace(old, new) for s in out]
    return out


def create_schema(conn):
    with e2e_db.transaction(conn):
        for statement in wide_schema():
            conn.execute(statement)
        e2e_db.insert_meta(conn, "schema_version", "1")
    e2e_db.migrate(conn)
    with e2e_db.transaction(conn):
        for statement in EXTRA_TABLES:
            conn.execute(statement)


def write_database(path, inputs, leads, owners, meta):
    """Every table filled. Returns the failures of the field evidence check."""
    conn = e2e_db.connect(path)
    try:
        create_schema(conn)
        with e2e_db.transaction(conn):
            e2e_db.upsert_leads(conn, leads.values(), ec.CHARLOTTE_AREA, LEAD_SET)
            key = {row: x["lead"]["lead_key"] for row, x in leads.items()}
            conn.executemany("INSERT INTO hand_rows(row, lead_key) VALUES (?, ?)", sorted(key.items()))
            conn.executemany("INSERT INTO saved_owners(lead_key, first, last, goes_by) VALUES (?, ?, ?, ?)",
                             [(key[row], o["first"], o["last"], o["goes_by"]) for row, o in sorted(owners.items())])
            for k, v in meta.items():
                e2e_db.insert_meta(conn, k, v)
        return e2e_db.evidence_check(conn, quiet=True)
    finally:
        conn.close()


def input_hashes(inputs):
    cfg = inputs.sheets
    files = {"records": os.path.join(cfg.folder, mc.RECORDS_FILE), "hand_list": cfg.source_csv, "truth": cfg.truth_json,
             "pull": cfg.parquet, "frame": inputs.frame, "licences": inputs.licences, "owners": inputs.owners_csv,
             "auto": cfg.auto_csv, "review": cfg.review_csv}
    return {f"{k}_sha256": ec.file_sha256(p) for k, p in files.items()}


# --------------------------------------------------------------------------------------------------- the download

def licence_query(area, source_glob, ids):
    """(sql, params): id, names, emails and sources of these ids, inside the area's box so that little is read."""
    ids = sorted(ids)
    sql = ("SELECT id, names, emails, sources\nFROM read_parquet($source_glob, hive_partitioning = true)\n"
           "WHERE bbox.xmin BETWEEN $lon_lo AND $lon_hi\n  AND bbox.ymin BETWEEN $lat_lo AND $lat_hi\n"
           f"  AND id IN ({', '.join(f'$id{n}' for n in range(len(ids)))})")
    return sql, {"source_glob": source_glob, "lon_lo": area.lon_lo, "lon_hi": area.lon_hi, "lat_lo": area.lat_lo,
                 "lat_hi": area.lat_hi, **{f"id{n}": i for n, i in enumerate(ids)}}


def bucket_connection():
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    return con


def fetch_licences(inputs, source_glob, connect):
    out = ec.require_ignored(inputs.licences)
    if os.path.exists(out):
        raise Stop("the licence file already exists; it is never overwritten.")
    ids = set(record_ids(inputs.sheets, confirmed_records(inputs.sheets)).values())
    frame, pull = records_on_disk(inputs, ids)
    sql, params = licence_query(source_areas.get_area(ec.CHARLOTTE_AREA), source_glob, ids)
    con = connect()
    try:
        res = source_overture.copy_query(con, sql, params, out)
    finally:
        con.close()
    if not res["ok"]:
        raise Stop(f"the download did not finish: {res['reason']}. Tell Marvin.")
    print(f"release {RELEASE}   records asked for {len(ids)}   rows {res['rows']}   file {res['bytes']} bytes   elapsed "
          f"{res['elapsed_s']}s   sha256 {ec.file_sha256(out)}")
    read_licences(inputs, {**frame, **pull})
    print("names and emails equal the files on disk")
    return EXIT_OK


# -------------------------------------------------------------------------------------------------------------- CLI

def print_counts(n, failures):
    print(f"leads {n['leads']}   frame file {n['frame']}   NC/SC file {n['pull']}   hand list {n['hand']}   "
          f"of them name only {n['name_only']}")
    print(f"licences missing {n['no_licence']}   leads with an email {n['emails']}   owner names {n['owners']}   brand unknown "
          f"{n['pull']}   evidence failures {failures}")


def check(inputs):
    leads, owners, n = make_leads(inputs, confirmed_records(inputs.sheets))
    failures = write_database(":memory:", inputs, leads, owners, {})
    print_counts(n, failures)
    if failures:
        raise Stop("the field evidence check failed on stored fields (must be 0).")
    return EXIT_MISSING if n["no_licence"] else EXIT_OK


def build(inputs):
    out = ec.require_ignored(inputs.db)
    if os.path.exists(out):
        raise Stop("the database already exists; it is never overwritten.")
    leads, owners, n = make_leads(inputs, confirmed_records(inputs.sheets))
    if n["no_licence"]:
        raise Stop(f"{n['no_licence']} matched records have no licence. Nothing was written.")
    partial = out + ".partial"
    if os.path.exists(partial):                   # left by a build that was cut off
        os.remove(partial)
    try:
        failures = write_database(partial, inputs, leads, owners,
                                  {"lead_set": LEAD_SET, "overture_release": RELEASE, **input_hashes(inputs)})
        if failures:
            raise Stop(f"the field evidence check failed on {failures} stored fields (must be 0). Nothing was written.")
        os.rename(partial, out)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    print_counts(n, failures)
    print(f"database written   sha256 {ec.file_sha256(out)}")
    return EXIT_OK


def main(argv=None, inputs=Inputs(), source_glob=None, connect=bucket_connection) -> int:
    """CLI entry. The other arguments are test hooks: other files, and a local file in place of the Overture bucket."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    for m in ("check", "fetch-licences", "build"):
        mode.add_argument("--" + m, action="store_true")
    ap.add_argument("--allow-network", action="store_true", help="needed for --fetch-licences (public Overture bucket, $0)")
    a = ap.parse_args(argv)
    try:
        if a.fetch_licences:
            if not a.allow_network:
                raise Stop("--fetch-licences needs --allow-network. Nothing was done.")
            return fetch_licences(inputs, source_glob or source_overture.s3_glob(RELEASE), connect)
        return build(inputs) if a.build else check(inputs)
    except Stop as e:
        print(f"STOP: {e}")
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, duckdb.Error) as e:     # a library's text may hold a value
        print(f"STOP: {e if isinstance(e, ValueError) and mc._own(e) else type(e).__name__}")
    return EXIT_STOP


if __name__ == "__main__":
    sys.exit(main())
