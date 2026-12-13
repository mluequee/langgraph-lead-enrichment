"""Synthetic fixtures for the phase 2 part 5A tests (test_e2e_common, test_e2e_validate_frame, test_e2e_draw,
test_make_e2e_worksheet, test_e2e_freeze). Invented names only (coined words); no network; nothing printed.

- write_parquet(): a file shaped like the NC/SC pull (eval/overture_coverage.py pull: id, name_primary,
  basic_category, taxonomy_primary, phones, websites, emails, socials, addresses, operating_status, confidence,
  keyword_hit), written through source_overture.offline_connection().
- make_db(): an e2e database built through the real e2e_db load path (row_to_lead -> rows_from_converter ->
  upsert_leads -> frame_members -> finish_run), plus optional option C leads.
- scratch_dir(): a fresh folder under <repo>/data/ (gitignored) for outputs that must pass require_ignored.
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import e2e_db                                     # noqa: E402
import source_overture                            # noqa: E402

COINED = ["Vorquelle", "Brintzavo", "Quessmora", "Zandrufel", "Plovitrax", "Merkajoon", "Truvasko", "Glendrix",
          "Ophuvane", "Krelzamo"]
RELEASE = "2026-11-18.0"
AREA = "charlotte_dev"
RETRIEVED = "2026-12-11"
SITE = "option_c_site"


def spec(i, name="__auto__", taxonomy="barber", locality="Charlotte", phone="auto", website="auto", socials=None):
    """One synthetic Overture record. name '__auto__' -> '<Coined> Barber <i>'; None means a NULL."""
    if name == "__auto__":
        name = f"{COINED[i % len(COINED)]} Barber {i}"
    return {"id": f"fx{i:04d}", "name": name, "street": f"{100 + i} Qelmor St", "taxonomy": taxonomy, "locality": locality,
            "phone": f"+1704555{i:04d}" if phone == "auto" else phone,
            "website": f"https://{COINED[i % len(COINED)].lower()}{i}.example" if website == "auto" else website,
            "socials": socials if socials is not None else [f"https://www.instagram.com/{COINED[i % 10].lower()}{i}"]}


def _addr(s):
    if s["locality"] is None and s.get("no_address"):
        return None
    return [{"freeform": s["street"], "locality": s["locality"], "postcode": "28202",
             "region": "NC", "country": "US"}]


def write_parquet(path, specs):
    """A parquet with the NC/SC pull's flattened columns."""
    con = source_overture.offline_connection()
    try:
        con.execute("CREATE TABLE t(id VARCHAR, name_primary VARCHAR, basic_category VARCHAR, taxonomy_primary VARCHAR,"
                    " phones VARCHAR[], websites VARCHAR[], emails VARCHAR[], socials VARCHAR[],"
                    " addresses STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR,"
                    " country VARCHAR)[], operating_status VARCHAR, confidence DOUBLE, keyword_hit BOOLEAN)")
        for s in specs:
            con.execute("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [s["id"], s["name"], "barber_shop", s["taxonomy"], [s["phone"]] if s["phone"] else [],
                         [s["website"]] if s["website"] else [], [], s["socials"], _addr(s), "open", 0.9, True])
        con.execute("COPY t TO '" + os.path.abspath(path).replace("\\", "/").replace("'", "''")
                    + "' (FORMAT PARQUET)")
    finally:
        con.close()


def nested_row(s):
    """The same record as the S3 source shape row_to_lead() reads."""
    return {"id": s["id"], "names": {"primary": s["name"]} if s["name"] is not None else None,
            "taxonomy": {"primary": s["taxonomy"]}, "basic_category": "barber_shop", "brand": None,
            "sources": [{"license": "CDLA-Permissive-2.0"}], "phones": [s["phone"]] if s["phone"] else [],
            "websites": [s["website"]] if s["website"] else [], "socials": s["socials"], "addresses": _addr(s),
            "operating_status": "open", "confidence": 0.9}


def overture_run(conn, specs, run_id, started, area=AREA):
    """One overture source run over specs (all of them become the run's frame). Returns upsert counts."""
    rowsets = [e2e_db.rows_from_converter(source_overture.row_to_lead(nested_row(s), RELEASE, RETRIEVED))
               for s in specs]
    with e2e_db.transaction(conn):
        e2e_db.insert_run(conn, {"run_id": run_id, "area": area, "kind": "overture", "release": RELEASE,
                                 "query_sha256": "0" * 64, "started_at": started})
        up = e2e_db.upsert_leads(conn, rowsets, area, run_id, started)
        e2e_db.add_frame_members(conn, run_id, up["keys"])
        e2e_db.finish_run(conn, run_id, started, len(specs), up["inserted"], up["updated"], up["unchanged"],
                          up["rejected"], e2e_db.frame_sha256(up["keys"]))
    return up


def site_field(value):
    return {"value": value, "source": SITE, "source_url": "https://site.example/", "retrieved_at": RETRIEVED,
            "source_text": value}


def option_c_run(conn, finds, run_id, started, area=AREA):
    """finds: [(place_id, fields dict of SourceFields, socials dict)] written as gpl: leads of one option_c run."""
    rowsets = [e2e_db.rows_from_option_c(pid, fields, socials) for pid, fields, socials in finds]
    with e2e_db.transaction(conn):
        e2e_db.insert_run(conn, {"run_id": run_id, "area": area, "kind": "option_c", "query_sha256": "0" * 64,
                                 "started_at": started})
        up = e2e_db.upsert_leads(conn, rowsets, area, run_id, started)
        e2e_db.add_frame_members(conn, run_id, up["keys"])
        e2e_db.finish_run(conn, run_id, started, len(finds), up["inserted"], 0, 0, 0, e2e_db.frame_sha256(up["keys"]))
    return up


def make_db(path, specs, finds=None):
    """A fresh e2e database: one overture run over specs, then one option_c run over finds if given. Closed."""
    conn = e2e_db.open_db(path)
    try:
        overture_run(conn, specs, "overture-r1", "2026-12-11T00:00:00Z")
        if finds:
            option_c_run(conn, finds, "option_c-r1", "2026-12-11T01:00:00Z")
    finally:
        conn.close()
    return path


def scratch_dir(tag):
    """A fresh folder <repo>/data/_test_<tag>_<pid> (gitignored by data/). Caller removes it with cleanup()."""
    d = os.path.join(ROOT, "data", f"_test_{tag}_{os.getpid()}")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def cleanup(d):
    shutil.rmtree(d, ignore_errors=True)


def all_names(specs):
    return [s["name"] for s in specs if s["name"]]
