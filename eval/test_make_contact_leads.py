"""Free checks for eval/make_contact_leads.py (protocol Appendix D, D1, D6 and D10; phase 4 plan, part 5, steps 1, 2 and 5).

    python eval/test_make_contact_leads.py

Invented files only (contact_fixtures), in a scratch folder under data/ that is removed. No network: a local parquet stands in
for the Overture bucket. Prints check names and counts only.
"""
import e2e_offline as off                         # first: blocks the network
import ast
import dataclasses
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys

import e2e_fixtures as fx                         # puts src/ on the path
import contact_fixtures as cf
import e2e_db
import evidence
import lead_state
import make_contact_leads as ml
import make_contact_sheets as mc

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)

OPENED = None                                     # a list while a call is watched
sys.addaudithook(lambda event, args: OPENED.append(str(args[0])) if event == "open" and OPENED is not None else None)
SD = fx.scratch_dir("contact_leads")
S = cf.Shop
GMAIL = "{w}@gmail.com"
SHOPS = [S(emails=(GMAIL, "info@{d}"), owner=("Tazmir", "Quendle", "Tazzo")),       # 1 in the frame file
         S("pull", emails=("info@{d}",), licences=(cf.CDLA, "Apache-2.0")),         # 2 only in the NC/SC file
         S(None, confirm=True, owner=("", "", "")),                                 # 3 its record was answered "no"
         S("pull", confirm=True, website=None, owner=("<UNKNOWN>", "", "Zimmo")),   # 4 confirmed, no website
         S("frame", twin=True),                                                     # 5 two hand lines
         S(None, hand_website="", owner=("", "", "")),                              # 6 no record, no website
         S("frame", brand="Zqbrand"), S("frame", closed=True)]                      # 7, 8


NETWORK = "--allow" + "-network"      # in two parts: test_source_job refuses a test file that holds the flag

def world(tag, shops=SHOPS, **k):
    folder = os.path.join(SD, tag)
    os.makedirs(folder)
    w, text, exc = off.captured(lambda: cf.write_world(folder, shops, plant_all=True, **k))
    if exc is not None:
        raise RuntimeError(f"the fixture {tag} could not be made: {type(exc).__name__}: {exc}")
    return w


def run(inputs, *argv, **k):
    code, text, exc = off.captured(lambda: ml.main(list(argv), inputs, **k))
    if exc is not None:
        check(f"no exception from {' '.join(argv)} ({type(exc).__name__}: {exc})", False)
    return code, text


def change(world_, **k):
    return dataclasses.replace(world_.inputs, **k)


def with_cfg(world_, **k):
    return change(world_, sheets=dataclasses.replace(world_.cfg, **k))


def edit(path, old, new):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.count(old) >= 1
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace(old, new))


def copy_of(path, tag):
    out = f"{path}.{tag}"
    shutil.copy(path, out)
    return out


def database(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    return c


def refused(label, inputs, *argv, code=2, says="", **k):
    """The run stops, and leaves no database."""
    got, text = run(inputs, *(argv or ("--build",)), **k)
    check(f"stop: {label}", got == code and says in text and not os.path.exists(inputs.db))


try:
    # ============================================================================== 1. the build
    w = world("main")
    trap = os.path.join(w.cfg.folder, mc.LABELS_FILE)
    for f in (trap, os.path.join(w.cfg.folder, "labels_before_records.xlsx")):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("not a workbook")
    before = sorted(os.listdir(w.folder))
    OPENED = []
    code, text = run(w.inputs, "--check")
    check("--check: prints counts, writes nothing", code == 0 and sorted(os.listdir(w.folder)) == before and "leads 8" in text)
    check("--check: shops by source, licences, addresses, owner names, unknown brands and evidence failures", all(x in text for x in (
        "frame file 4", "NC/SC file 2", "hand list 2", "licences missing 0", "leads with an email 2", "owner names 2", "brand unknown 2",
        "evidence failures 0", "name only 0")))
    code, text = run(w.inputs, "--build")
    opened, OPENED = OPENED, None
    check("--build: writes the database and prints its hash", code == 0 and os.path.isfile(w.inputs.db)
          and mc.ec.file_sha256(w.inputs.db) in text and not any(n.startswith("contact55.db.") for n in os.listdir(w.folder)))
    check("a label sheet in the folder is never opened, by either mode", any(p.endswith(mc.RECORDS_FILE) for p in opened)
          and not any("labels" in os.path.basename(p) for p in opened))
    sha = mc.ec.file_sha256(w.inputs.db)
    code, _ = run(w.inputs, "--build")
    check("--build never overwrites the database", code == 2 and mc.ec.file_sha256(w.inputs.db) == sha)

    c = database(w.inputs.db)
    keys = {r["row"]: r["lead_key"] for r in c.execute("SELECT * FROM hand_rows")}
    check("one lead per hand row; key ovt:<record> or gpl:<place id>", keys == {
        i: cf.lead_key(i, s) for i, s in enumerate(SHOPS, 1)})
    leads = {r["lead_key"]: r for r in c.execute("SELECT * FROM leads")}
    fields = {}
    for r in c.execute("SELECT * FROM lead_fields"):
        fields.setdefault(r["lead_key"], {})[r["field"]] = r
    f1, f2, f3, f4 = (fields[keys[i]] for i in (1, 2, 3, 4))
    check("frame record: every field from Overture, dated as in e2e.db, with its own licence",
          all(x["source"] == "overture" and x["retrieved_at"] == "2026-12-11" for x in f1.values())
          and leads[keys[1]]["source_license"] == json.dumps([cf.CDLA]) and leads[keys[1]]["overture_release"] == "2026-11-18.0"
          and f1["email"]["value"] == cf.fill_in(GMAIL, 1) and len(json.loads(f1["email"]["source_text"])) == 2)
    check("NC/SC record: Overture's fields with the NC/SC file's date, the licence from the download",
          all(x["source"] == "overture" and x["retrieved_at"] == "2026-12-06" for x in f2.values())
          and json.loads(leads[keys[2]]["source_license"]) == ["Apache-2.0", cf.CDLA]
          and f2["business_name"]["value"] == cf.name(2) and f2["website"]["value"] == cf.website(2, "own")
          and f2["business_name"]["source_url"].endswith("#id=rec002"))
    check("no record: the hand list's name, street, city, region, ZIP, phone and website, all labelled hand_list",
          {k: x["value"] for k, x in f3.items()} == {
              "business_name": cf.name(3), "address": cf.street(3), "city": "Charlotte", "region": "NC", "postal_code": "28202",
              "phone": cf.phone(3), "website": cf.website(3, "own")}
          and leads[keys[3]]["source"] == "hand_list" and leads[keys[3]]["place_id"] == "plc003"
          and leads[keys[3]]["source_license"] is None and leads[keys[3]]["overture_release"] is None)
    check("no record: file and hand row as the source, the file's date, and only the one cell as source text",
          all(x["source"] == "hand_list" and x["source_url"] == "hand.csv#row=3" and x["retrieved_at"] == "2026-08-23" for x in f3.values())
          and json.loads(f3["city"]["source_text"]) == {"address": f"{cf.street(3)}, Charlotte, NC 28202, USA"}
          and json.loads(f3["phone"]["source_text"]) == {"phone": cf.phone(3)})
    check("a blank cell gives no field: a record with no website, a hand line with no website",
          "website" not in f4 and "website" not in fields[keys[6]] and "email" not in f3)
    check("brand and closed records keep what intake reads", json.loads(leads[keys[7]]["attrs_json"])["brand_name"] == "Zqbrand"
          and json.loads(leads[keys[8]]["attrs_json"])["operating_status"] == "permanently_closed")
    meta = dict(c.execute("SELECT key, value FROM schema_meta").fetchall())
    check("schema 5, the lead set's name and the hashes of the input files are on record", meta["schema_version"] == "5"
          and meta["lead_set"] == "contact55" and meta["records_sha256"] == mc.ec.file_sha256(os.path.join(w.cfg.folder, mc.RECORDS_FILE))
          and all(meta[f"{k}_sha256"] == mc.ec.file_sha256(p) for k, p in {
              "hand_list": w.cfg.source_csv, "truth": w.cfg.truth_json, "pull": w.cfg.parquet, "frame": w.inputs.frame,
              "licences": w.inputs.licences, "owners": w.inputs.owners_csv, "auto": w.cfg.auto_csv, "review": w.cfg.review_csv}.items()))
    check("no frame run is stored", c.execute("SELECT count(*) FROM source_runs").fetchone()[0] == 0
          and c.execute("SELECT count(*) FROM frame_members").fetchone()[0] == 0)
    check("the name scan's view holds all 8 names", c.execute("SELECT count(*) FROM name_scan_business_names").fetchone()[0] == 8)
    c.close()
    conn = e2e_db.open_db(w.inputs.db)
    st = {i: e2e_db.lead_to_state(conn, k, "r", "c") for i, k in keys.items()}
    check("every lead loads as a lead state", all(s["status"] == "running" for s in st.values()) and st[3]["source"] == "hand_list"
          and st[3]["place_id"] == "plc003" and st[3]["source_attrs"]["domain_frame_count"] == 0)

    # ============================================================================== 2. the shared schema stays as it is
    def add(conn_, source, key, place=None, oid=None, field_source=None):
        conn_.execute("INSERT INTO leads(lead_key, area, source, place_id, overture_id, attrs_json, content_sha256, first_run_id, "
                      "last_run_id) VALUES (?, 'a', ?, ?, ?, '{}', 'x', 'r', 'r')", (key, source, place, oid))
        if field_source:
            conn_.execute("INSERT INTO lead_fields(lead_key, field, value, source) VALUES (?, 'phone', 'x', ?)", (key, field_source))

    def fails(fn):
        return isinstance(off.captured(fn)[2], (sqlite3.IntegrityError, ValueError))
    e2e = e2e_db.open_db(os.path.join(SD, "e2e.db"))
    check("e2e.db: refuses a hand_list lead and a hand_list field",
          fails(lambda: add(e2e, "hand_list", "gpl:p1", "p1")) and fails(lambda: add(e2e, "option_c", "gpl:p2", "p2", None, "hand_list")))
    e2e.close()
    check("e2e_db: migrations 1 to 4 and the allowed sources are the committed ones", hashlib.sha256(json.dumps(
        {v: e2e_db.MIGRATIONS[v] for v in range(1, 5)}, sort_keys=True).encode()).hexdigest() == "a7482e2a506ced6889191963a8738455c738841bdce69cb239acab7a7a361614"
        and e2e_db.LEAD_SOURCES == ("overture", "option_c")
        and e2e_db.FIELD_SOURCES == ("overture", "option_c_site", "google_place_id", "fixture"))
    check("e2e_db.state_to_rows refuses a hand_list lead", fails(lambda: e2e_db.state_to_rows(st[3])))
    check("lead_state knows hand_list and its key", "hand_list" in lead_state.LEAD_KEY_PREFIXES
          and lead_state.source_field("x", "hand_list")["source"] == "hand_list" and fails(
              lambda: lead_state.check_lead_key("ovt:x", "hand_list")))
    check("contact55.db: a hand_list lead needs the key gpl:<its place id>; other sources are still refused",
          fails(lambda: add(conn, "hand_list", "gpl:other", "p1")) and fails(lambda: add(conn, "hand_list", "ovt:p1", None, "p1"))
          and fails(lambda: add(conn, "invented", "gpl:p1", "p1")) and off.captured(lambda: add(conn, "hand_list", "gpl:p1", "p1", None, "hand_list"))[2] is None)

    def tables(conn_):
        return {r[0]: r[1] for r in conn_.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")}
    e2e = e2e_db.open_db(os.path.join(SD, "e2e.db"))
    a, b = tables(e2e), tables(conn)
    check("contact55.db differs from e2e.db in leads, lead_fields and the two extra tables only",
          {k for k in b if a.get(k) != b[k]} == {"leads", "lead_fields", "hand_rows", "saved_owners"} and not set(a) - set(b))
    e2e.close()
    conn.close()
    real, ml.WIDER = ml.WIDER, (("this text is nowhere", "x"),)
    e = off.captured(ml.wide_schema)[2]
    ml.WIDER = real
    check("the wider list stops when a text to replace does not occur exactly once", isinstance(e, ValueError))

    # ============================================================================== 3. what may never reach a lead
    with open(w.inputs.db, "rb") as f:
        raw = f.read()
    planted = [cf.OLD_MAIL.format(i).encode() for i in range(1, 9)]
    with open(w.cfg.source_csv, "rb") as f:
        source = f.read()
    check("the hand list's email, planted in every unused column, is nowhere in the database", all(p in source for p in planted)
          and b"oldpipe" not in raw and b"zqplant" not in raw)
    check("nor any value of a banned owner column, or the verified owner", cf.BANNED.encode() in open(w.inputs.owners_csv, "rb").read()
          and cf.BANNED.lower().encode() not in raw.lower())
    with open(ml.__file__, encoding="utf-8") as f:
        code_ = f.read()
    names = {a.name for n in ast.walk(ast.parse(code_)) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names} \
        | {n.module for n in ast.walk(ast.parse(code_)) if isinstance(n, ast.ImportFrom)}
    check("the builder does not import the scorer, which holds the old pipeline's flag", not any("score" in (n or "") for n in names)
          and "pitch_sent_date" not in code_)

    # ============================================================================== 4. saved owner names (D6)
    def owners(inputs):
        d = database(inputs.db)
        try:
            return {r["lead_key"]: (r["first"], r["last"], r["goes_by"]) for r in d.execute("SELECT * FROM saved_owners")}
        finally:
            d.close()
    want = {"ovt:rec001": ("Tazmir", "Quendle", "Tazzo"), "ovt:rec004": (None, None, "Zimmo")}
    check("owner names: first, last and goes-by as delivered; <UNKNOWN> and blanks are no name; a row with none has no entry",
          owners(w.inputs) == want)
    mixed = change(w, owners_csv=os.path.join(w.folder, "mixed.csv"), db=os.path.join(w.folder, "mixed.db"))
    cf.write_csv(mixed.owners_csv, list(reversed(cf.OWNER_COLUMNS)), [cf.owner_row(i, s) for i, s in enumerate(SHOPS, 1) if s.owner])
    code, _ = run(mixed, "--build")
    check("owner names: another column order changes nothing", code == 0 and owners(mixed) == want)
    for label, row in (("a row that is not on the hand list", cf.owner_row(1, SHOPS[0], id=99)),
                       ("a name that is not the hand row's", cf.owner_row(2, SHOPS[0], business_name=cf.name(1)))):
        bad = change(w, owners_csv=os.path.join(w.folder, "bad.csv"), db=os.path.join(w.folder, "bad.db"))
        cf.write_csv(bad.owners_csv, cf.OWNER_COLUMNS, [row])
        refused(f"owner file: {label}", bad)
    cf.write_csv(bad.owners_csv, cf.OWNER_COLUMNS, [cf.owner_row(1, SHOPS[0])] * 2)
    refused("owner file: one hand row twice", bad)
    cf.write_csv(bad.owners_csv, [x for x in cf.OWNER_COLUMNS if x != "last"], [cf.owner_row(1, SHOPS[0])])
    refused("owner file: a column it needs is missing", bad)

    # ============================================================================== 5. the stops
    new = os.path.join(w.folder, "never.db")
    records = os.path.join(w.cfg.folder, mc.RECORDS_FILE)
    good = open(records, "rb").read()
    with open(records, "ab") as f:
        f.write(b"x")
    real, mc.openpyxl.load_workbook = mc.openpyxl.load_workbook, lambda *a, **k: (_ for _ in ()).throw(AssertionError("read"))
    refused("a record sheet with another hash is not read", change(w, db=new), says="does not match FREEZE.txt")
    mc.openpyxl.load_workbook = real
    with open(records, "wb") as f:
        f.write(good)
    cf.fill(records, mc.RECORDS_SHEET, {4: {mc.ANSWER: None}})
    cf.freeze(w.cfg, "0" * 64)
    refused("a record sheet with an open answer", change(w, db=new))
    with open(records, "wb") as f:
        f.write(good)
    cf.freeze(w.cfg, "0" * 64)
    os.replace(os.path.join(w.cfg.folder, mc.FREEZE_FILE), os.path.join(w.folder, "f.txt"))
    refused("no freeze file", change(w, db=new))
    os.replace(os.path.join(w.folder, "f.txt"), os.path.join(w.cfg.folder, mc.FREEZE_FILE))
    refused("not the expected number of shops", dataclasses.replace(with_cfg(w, shops=9), db=new))
    same = copy_of(w.cfg.auto_csv, "same")
    edit(same, "rec002", "rec001")
    refused("two shops with one key", dataclasses.replace(with_cfg(w, auto_csv=same), db=new), says="one key")
    gone = copy_of(w.cfg.auto_csv, "gone")
    edit(gone, "rec002", "rec777")
    refused("a record id that is not on disk", dataclasses.replace(with_cfg(w, auto_csv=gone), db=new))
    lic = os.path.join(w.folder, "lic.parquet")
    rows = [cf.nested(i, s) for i, s in cf.matched(SHOPS, "frame", "pull")]
    cf.write_licences(change(w, licences=lic), [{**r, "sources": []} if r["id"] == "rec002" else r for r in rows])
    refused("a matched record with no licence", change(w, licences=lic, db=new), says="1 matched records have no licence")
    cf.write_licences(change(w, licences=lic), rows[1:])
    refused("a matched record that is not in the licence file", change(w, licences=lic, db=new), says="missing 1")
    code, text = run(change(w, licences=os.path.join(w.folder, "none.parquet")), "--check")
    check("--check before the download: counts the missing licences, exit 1", code == 1 and "licences missing 2" in text)
    refused("no licence file at all", change(w, licences=os.path.join(w.folder, "none.parquet"), db=new), says="licence")
    refused("a database outside data/", change(w, db=os.path.join(os.path.dirname(fx.ROOT), "contact55.db")))
    twins = world("twins", [S(), S(None, twin=True, confirm=True)])
    places = copy_of(w.cfg.source_csv, "places")
    edit(places, "plc006", "plc003")
    refused("two hand-list shops with one Place ID", dataclasses.replace(with_cfg(w, source_csv=places), db=new), says="one key")
    two = copy_of(w.cfg.source_csv, "two")
    with open(two, encoding="utf-8") as f:
        third = next(x for x in f if "plc003" in x)
    with open(two, "a", encoding="utf-8", newline="") as f:
        f.write(third.replace("plc003", "plc903"))
    refused("two hand lines on any other row", dataclasses.replace(with_cfg(w, source_csv=two), db=new), says="hand-list lines")
    _, chosen = mc.read_records(twins.cfg, os.path.join(twins.cfg.folder, mc.RECORDS_FILE))
    real, mc.load_shops = mc.load_shops, lambda cfg: real(twins.cfg)           # past the sheet tool's own count of the lines
    e = off.captured(lambda: ml.make_leads(with_cfg(twins, by_name_row=1), chosen))[2]
    mc.load_shops = real
    check("stop: two possible hand lines on any other row, by the builder's own rule", isinstance(e, ml.Stop) and "hand line" in str(e))
    real, mc.label_rows = mc.label_rows, lambda *a: [[*r[:4], "https://zqother.com/"] if r[0] == 2 else r for r in real(*a)]
    refused("a website that is not the label sheet's for that row", change(w, db=new), says="website")
    mc.label_rows = real
    odd = copy_of(w.cfg.source_csv, "odd")
    edit(odd, f"{cf.street(3)}, Charlotte, NC 28202, USA", f"{cf.street(3)} Charlotte")
    refused("a hand address that cannot be split", dataclasses.replace(with_cfg(w, source_csv=odd), db=new))
    mail = copy_of(w.cfg.source_csv, "mail")
    edit(mail, cf.website(3, "own"), "mailto:zq@zqplant.example")
    refused("a used cell of the hand list that holds an email address", dataclasses.replace(with_cfg(w, source_csv=mail), db=new))

    # ============================================================================== 6. the row of two shops, built from its name only
    for tag, here, other in (("neither", "", ""), ("one", "own", ""), ("other", "", "https://zqother.com/"),
                             ("both", "own", "https://zqother.com/")):
        n = world(f"name_{tag}", [S(), S(None, twin=True, confirm=True, hand_website=here, other_website=other)])
        code, text = run(n.inputs, "--check")
        check(f"name only ({tag} line with a website): --check counts it", code == 0 and "hand list 1   of them name only 1" in text)
        code, text = run(n.inputs, "--build")
        check(f"name only ({tag}): --build counts it", code == 0 and "hand list 1   of them name only 1" in text)
        if code:
            continue
        d = database(n.inputs.db)
        lead = d.execute("SELECT l.* FROM leads l JOIN hand_rows USING(lead_key) WHERE row = 2").fetchone()
        held = [dict(r) for r in d.execute("SELECT * FROM lead_fields WHERE lead_key = ?", (lead["lead_key"],))]
        d.close()
        check(f"name only ({tag}): the shop list's name and no other field", [(r["field"], r["value"], r["source"]) for r in held] == [
            ("business_name", cf.name(2), "hand_list")] and held[0]["source_url"] == "truth.json#row=2"
            and held[0]["retrieved_at"] == "2026-10-06" and json.loads(held[0]["source_text"]) == {"business_name": cf.name(2)})
        check(f"name only ({tag}): its key comes from the row, not from a line", (lead["lead_key"], lead["place_id"], lead["source"]) == (
            "gpl:row2", "row2", "hand_list"))
        with open(n.inputs.db, "rb") as f:
            raw = f.read()
        check(f"name only ({tag}): no cell of either line is in the database", not any(x.encode() in raw for x in (
            "plc002", "twin002", cf.street(2), cf.phone(2), cf.website(2, "own"), "Tormund", "Concord", "555-9999", "zqother", "oldpipe")))

    # ============================================================================== 7. the one download, from a local file
    def fetch(tag, rows, *argv, licences=None):
        bucket = os.path.join(w.folder, f"{tag}.parquet")
        cf.write_parquet(bucket, rows)
        inputs = change(w, licences=licences or os.path.join(w.folder, f"{tag}_lic.parquet"))
        code_, text_ = run(inputs, "--fetch-licences", *argv, source_glob=bucket.replace(os.sep, "/"), connect=ml.source_overture.offline_connection)
        return code_, text_, inputs
    all_rows = {i: cf.nested(i, s) for i, s in cf.matched(SHOPS, "frame", "pull")}
    extra = cf.nested(40, S())
    code, text, _ = fetch("b0", [*all_rows.values()])
    check("download: refused without the network flag, nothing written", code == 2 and not os.path.exists(os.path.join(w.folder, "b0_lic.parquet")))
    code, text, got = fetch("b1", [*all_rows.values(), extra], NETWORK)
    con = ml.source_overture.offline_connection()
    cur = con.execute(f"SELECT * FROM read_parquet('{got.licences.replace(os.sep, '/')}')")
    cols, back = [d[0] for d in cur.description], cur.fetchall()
    con.close()
    check("download: only the matched ids, only id, names, emails and sources", code == 0 and cols == ["id", "names", "emails", "sources"]
          and sorted(r[0] for r in back) == sorted(r["id"] for r in all_rows.values()))
    code, _ = run(change(got_ := w, licences=got.licences, db=new), "--build")
    check("download: the build works from it", code == 0)
    os.remove(new)
    sha = mc.ec.file_sha256(got.licences)
    code, _, _ = fetch("b2", [*all_rows.values()], NETWORK, licences=got.licences)
    check("download: never overwrites a file", code == 2 and mc.ec.file_sha256(got.licences) == sha)
    for tag, label, row in (("d1", "an email that differs from the file on disk", {"emails": ["zq@zqplant.example"]}),
                            ("d2", "a name that differs", {"names": {"primary": "Zqother"}})):
        code, text, bad = fetch(tag, [*(r for i, r in all_rows.items() if i != 2), {**all_rows[2], **row}], NETWORK)
        check(f"download: {label} stops with a count", code == 2 and "Tell Marvin" in text and " 1" in text)
        refused(f"build: {label} in the licence file", change(w, licences=bad.licences, db=new))
    for tag, label, rows in (("d3", "a matched id that is not there", [r for i, r in all_rows.items() if i != 1]),
                             ("d4", "a matched id that is there twice", [*all_rows.values(), all_rows[1]])):
        code, text, _ = fetch(tag, rows, NETWORK)
        check(f"download: {label} stops", code == 2 and "Tell Marvin" in text)
    code, text, _ = fetch("d5", [{**all_rows[1], "emails": None}, *(r for i, r in all_rows.items() if i != 1)], NETWORK)
    check("download: a missing email list is a difference too", code == 2)
    code, text, _ = fetch("d6", [{**r, "emails": r["emails"] or None} for r in all_rows.values()], NETWORK)
    check("download: no list and an empty list are the same", code == 0)
    with open(ml.__file__, encoding="utf-8") as f:
        sql = f.read()
    check("download: release 2026-11-18.0 and no other", ml.RELEASE == "2026-11-18.0" and set(re.findall(r"20\d\d-\d\d-\d\d\.\d", sql)) == {ml.RELEASE})

    _all = "\n".join(off.OUT).lower()
    words = [cf.word(i) for i in range(1, 9)] + ["tazmir", "quendle", "zimmo", "zqplant", "oldpipe", "rec001", "plc003", "tormund", "zqother", "gpl:row"]
    check(f"output: no name, address, record id or email was printed in {len(off.OUT)} captured runs", len(off.OUT) > 30
          and not any(x in _all for x in words) and not re.search(r"\S@\S+\.\w", _all))
finally:
    fx.cleanup(SD)
sys.exit(check.finish())
