"""Free checks for eval/make_e2e_worksheet.py (the Charlotte dev L1/L2 worksheet). Synthetic database with planted
system output and Google-sourced values; no network. Outputs go to a scratch folder under data/ and are removed.
Prints PASS/FAIL labels only; never a fixture value.

    python eval/test_make_e2e_worksheet.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import zipfile

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import make_e2e_worksheet as mw                   # noqa: E402
from e2e_common import e2e_db                     # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


OUT = []


def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = mw.main(list(argv))
    OUT.append(buf.getvalue())
    return code, buf.getvalue()


MARKS = {"route": "ZQSYSROUTEZQ", "intake": "ZQSYSINTAKEZQ", "group": "ZQSYSGROUPZQ", "attr": "ZQSYSATTRZQ",
         "google_phone": "ZQGOOGLEPHONEZQ", "google_name": "ZQGOOGLENAMEZQ", "field": "ZQSYSFIELDZQ",
         "run": "ZQRUNIDZQ"}

tmp = tempfile.mkdtemp(prefix="e2e_ws_")
sd = fx.scratch_dir("e2ews")
try:
    SPECS = [fx.spec(i) for i in range(8)] + [fx.spec(8, name=None)]
    FINDS = [("fakepid-5a11", {"phone": fx.site_field("+17045550111"),
                               "website": fx.site_field("https://site5a11.example/")}, {}),
             ("fakepid-5a12", {"business_name": fx.site_field(f"{fx.COINED[9]} Barber Room"),
                               "address": fx.site_field("12 Qelmor Ave")}, {})]
    db = fx.make_db(os.path.join(tmp, "e2e.db"), SPECS, FINDS)
    conn = e2e_db.connect(db)
    k_noname, k_gpl, k_gpl2 = "ovt:" + SPECS[8]["id"], "gpl:fakepid-5a11", "gpl:fakepid-5a12"
    k0 = "ovt:" + SPECS[0]["id"]
    # planted system output: oc_match, address_group, attrs, a graph result, a non-source field row
    conn.execute("UPDATE leads SET oc_match = 'matched', address_group = ?", (MARKS["group"],))
    conn.execute("UPDATE leads SET attrs_json = ? WHERE lead_key = ?", (json.dumps({"flag": MARKS["attr"]}), k0))
    conn.execute("INSERT INTO graph_results(graph_run_id, lead_key, status, route, intake_json) VALUES (?, ?, 'ok', ?, ?)",
                 (MARKS["run"], k0, MARKS["route"], MARKS["intake"]))
    conn.execute("INSERT INTO lead_fields(lead_key, field, value, source) VALUES (?, 'route', ?, 'overture')",
                 (k0, MARKS["field"]))
    # planted Google-sourced values in source columns
    conn.execute("INSERT INTO lead_fields(lead_key, field, value, source) VALUES (?, 'phone', ?, 'google_place_id')",
                 (k_gpl2, MARKS["google_phone"]))
    conn.execute("INSERT INTO lead_fields(lead_key, field, value, source) VALUES (?, 'business_name', ?, "
                 "'google_place_id')", (k_noname, MARKS["google_name"]))
    conn.close()

    order = [k_gpl, "ovt:" + SPECS[3]["id"], k_noname, k0, k_gpl2, "ovt:" + SPECS[5]["id"]]
    frame = e2e_db.union_frame_keys(ec.open_db_ro(db), fx.AREA)
    sample = {"area": fx.AREA, "seed": ec.CHARLOTTE_SEED, "k": ec.SAMPLE_K, "release": fx.RELEASE,
              "frame_size": len(frame), "frame_sha256": e2e_db.frame_sha256(frame), "drawn": len(order),
              "sample_sha256": ec.sample_sha256(order), "keys": order}
    sp = os.path.join(sd, "sample.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(sample, f)
    out = os.path.join(sd, "worksheet.xlsx")

    code, txt = run("--area", "charlotte_dev", "--db", db, "--sample", sp, "--out", out)
    check("the worksheet is written (exit 0)", code == 0 and os.path.isfile(out))
    wb = openpyxl.load_workbook(out)
    ws = wb[ec.LABEL_SHEET]
    header = [c.value for c in ws[1]]
    check("the header equals the allowed list exactly, in order", header == [
        "lead_key", "name", "address", "phone", "website", "socials", "L1 operating", "L1 evidence type",
        "L2 qualified", "L2 reason code", "L2 undecided test", "notes"])
    body = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
    check("one row per sampled key, in draw order", [r[0] for r in body] == order)
    col = {n: i for i, n in enumerate(header)}
    r0 = body[order.index(k0)]
    s0 = SPECS[0]
    check("name, phone and website are the stored Overture values",
          r0[col["name"]] == s0["name"] and r0[col["phone"]] == s0["phone"] and r0[col["website"]] == s0["website"])
    check("address joins the stored address, city, region and postal code",
          r0[col["address"]] == f"{s0['street']}, Charlotte, NC, 28202")
    check("socials holds the stored social value", r0[col["socials"]] == s0["socials"][0])
    check("a gpl: lead with no stored name shows 'no stored name' and its Place ID",
          body[order.index(k_gpl)][col["name"]] == "no stored name fakepid-5a11")
    check("an Overture lead with no stored name shows 'no stored name' (a Google name never fills it)",
          body[order.index(k_noname)][col["name"]] == "no stored name")
    check("a Google-sourced phone never appears (the cell stays empty)", body[order.index(k_gpl2)][col["phone"]] in (None, ""))
    check("hand columns are empty", all(v in (None, "") for r in body for v in r[len(ec.SOURCE_COLUMNS):]))

    guide = " ".join(str(c.value) for row in wb["Instructions"].iter_rows() for c in row if c.value)
    check("Instructions: Appendix A2, its proof list with the booking platform, own space, 1 or 2 locations, every code",
          all(x in guide for x in ("Appendix A2", "last 12 months", "Google review", "booking platform", "own site post",
                                   "social post", "own, lease or rent", "1 or 2 locations", "3 or more locations",
                                   "not a single barber", *ec.REASON_CODES)))
    check("Instructions: no Appendix A wording left (storefront test, independent test, sign photo, Appendix A alone)",
          not any(x in guide for x in ("storefront,", "independent,", "sign photo", "Appendix A ", "Appendix A.")))

    cells = [str(c.value) for sh in wb.worksheets for row in sh.iter_rows() for c in row if c.value is not None]
    with zipfile.ZipFile(out) as z:
        raw = b"".join(z.read(n) for n in z.namelist()).decode("utf-8", "replace")
    for k, m in MARKS.items():
        check(f"planted marker '{k}' appears in no cell and nowhere in the file",
              not any(m in c for c in cells) and m not in raw)
    check("no system-output words in any header (oc_match, route, intake, group, run, score, flag)",
          not any(w in " ".join(map(str, header)).lower()
                  for w in ("oc_match", "route", "intake", "group", "run", "score", "flag")))
    check("the query reads only lead_fields and leads.place_id",
          "graph_results" not in mw.FIELD_SQL + mw.LEAD_SQL and "oc_match" not in mw.LEAD_SQL
          and "address_group" not in mw.LEAD_SQL and "attrs_json" not in mw.LEAD_SQL)

    dvs = ws.data_validations.dataValidation
    by_col = {str(dv.sqref).split(":")[0][:1]: dv.formula1 for dv in dvs}
    check("three dropdowns: L1 operating (G), L2 qualified (I), L2 reason code (J)",
          len(dvs) == 3 and by_col.get("G") == "=Lists!$A$2:$A$4" and by_col.get("I") == "=Lists!$B$2:$B$4"
          and by_col.get("J") == "=Lists!$C$2:$C$7")
    lists = [[c.value for c in r] for r in wb["Lists"].iter_rows(min_row=2)]
    check("the Lists sheet holds L1, L2 and the six reason codes",
          [r[0] for r in lists if r[0]] == ["yes", "no", "unsure"]
          and [r[1] for r in lists if r[1]] == ["qualified", "not qualified", "unsure"]
          and [r[2] for r in lists if r[2]] == ec.REASON_CODES)

    before = open(out, "rb").read()
    code, txt = run("--area", "charlotte_dev", "--db", db, "--sample", sp, "--out", out)
    check("a second build refuses to overwrite and leaves the file byte-identical",
          code == 2 and open(out, "rb").read() == before)
    code, txt = run("--area", "other_area", "--db", db, "--sample", sp, "--out", os.path.join(sd, "o.xlsx"))
    check("any other area is refused", code == 2 and not os.path.exists(os.path.join(sd, "o.xlsx")))
    bad = os.path.join(ec.ROOT, "eval", "_e2e_ws_test.xlsx")
    code, txt = run("--area", "charlotte_dev", "--db", db, "--sample", sp, "--out", bad)
    check("a path that is not git-ignored is refused", code == 2 and not os.path.exists(bad))

    tampered = dict(sample, keys=list(reversed(order)))
    tp = os.path.join(sd, "tampered.json")
    with open(tp, "w", encoding="utf-8") as f:
        json.dump(tampered, f)
    code, txt = run("--area", "charlotte_dev", "--db", db, "--sample", tp, "--out", os.path.join(sd, "t.xlsx"))
    check("a sample.json whose keys no longer match its hash is refused", code == 2 and not os.path.exists(os.path.join(sd, "t.xlsx")))

    conn = e2e_db.connect(db)
    fx.overture_run(conn, SPECS + [fx.spec(30)], "overture-r2", "2026-12-12T00:00:00Z")
    conn.close()
    code, txt = run("--area", "charlotte_dev", "--db", db, "--sample", sp, "--out", os.path.join(sd, "f.xlsx"))
    check("a database frame that no longer matches the sample's frame hash is refused",
          code == 2 and not os.path.exists(os.path.join(sd, "f.xlsx")))

    everything = "".join(OUT)
    check("no fixture name, coined word, key or Place ID on the console",
          not any(n in everything for n in fx.all_names(SPECS))
          and not any(w.lower() in everything.lower() for w in fx.COINED)
          and "ovt:" not in everything and "fakepid" not in everything and "ZQ" not in everything)
finally:
    fx.cleanup(sd)

print(f"\n{len(failures)} failed")
sys.exit(1 if failures else 0)
