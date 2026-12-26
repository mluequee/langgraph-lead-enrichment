"""Free checks for eval/make_contact_sheets.py (Appendix D: the record sheet and the blind label sheet). Invented shops,
planted email addresses and planted pipeline output; no network. Outputs go to a scratch folder under data/ and are
removed. Prints PASS/FAIL labels only; never a fixture value.

    python eval/test_make_contact_sheets.py
"""
import e2e_offline as off                         # first: blocks the network
import csv
import dataclasses
import datetime
import json
import os
import sys
import tempfile
import zipfile

import openpyxl

import e2e_common as ec
import e2e_fixtures as fx
import make_contact_sheets as mc

check = off.Checker()
for label, ok in off.self_test():
    check(label, ok)

PLANTED = {"overture_email": "zqoverture@zqplant.example", "n8n_email": "zqoldpipe@zqplant.example",
           "status": "ZQSYSSTATUSZQ", "owner": "ZQOWNERZQ", "score": "ZQREASONZQ"}


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def raw_text(path):
    with zipfile.ZipFile(path) as z:
        return "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())


def sheet(path, title):
    wb = openpyxl.load_workbook(path)
    rows = [[c.value for c in r] for r in wb[title].iter_rows()]
    return rows[0], [r for r in rows[1:] if any(v not in (None, "") for v in r)]


def fill(path, title, answers, out=None):
    """answers: {(row number in the sheet, column name): value}"""
    wb = openpyxl.load_workbook(path)
    ws = wb[title]
    col = {c.value: c.column for c in ws[1]}
    for (r, name), v in answers.items():
        ws.cell(row=r, column=col[name]).value = v
    wb.save(out or path)


def run(cfg, *argv):
    code, text, exc = off.captured(lambda: mc.main(list(argv), cfg))
    if exc is not None:
        check(f"no exception from {argv[0]} ({type(exc).__name__})", False)
    return code, text


tmp = tempfile.mkdtemp(prefix="contact_")
sd = fx.scratch_dir("contact")
try:
    # shops 1 and 2: record known; 3: known but listed as not matched; 4: to confirm (3 candidates); 5: two hand-list
    # shops of this name; 6: no record at all
    N = [f"{fx.COINED[i]} Barbers" for i in range(6)]
    truth = [{"id": i + 1, "business_name": N[i], "key": mc.name_key(N[i]), "owners": [{"first": PLANTED["owner"]}]}
             for i in range(6)]
    with open(os.path.join(tmp, "truth.json"), "w", encoding="utf-8") as f:
        json.dump(truth, f)

    def hand(i, street, phone, website):
        return {"business_name": N[i], "address": f"{street}, Charlotte, NC 28202, USA", "phone": phone, "website": website,
                "email": PLANTED["n8n_email"], "email_status": PLANTED["status"], "why_this_person": PLANTED["score"]}
    write_csv(os.path.join(tmp, "src.csv"), [
        hand(0, "10 Qelmor St", "(704) 555-0110", "https://hand0.example"),
        hand(1, "11 Qelmor St", "(704) 555-0111", "https://hand1.example"),
        hand(2, "12 Qelmor St", "(704) 555-0112", "https://hand2.example"),
        hand(3, "13 Qelmor St", "(704) 555-0113", "https://hand3.example"),
        hand(4, "14 Qelmor St", "(704) 555-0114", "https://hand4a.example"),
        hand(4, "94 Tormund Rd", "(704) 555-0194", "https://hand4b.example"),
        hand(5, "15 Qelmor St", "", "https://hand5.example")])
    specs = [dict(fx.spec(0, name=N[0]), id="r1", website="https://record1.example"),
             dict(fx.spec(1, name=N[1]), id="r2", website=None),
             dict(fx.spec(2, name="Other Place"), id="r3", website="https://record3.example"),
             dict(fx.spec(3, name=N[3]), id="r4c", website="https://record4c.example"),
             dict(fx.spec(3, name=N[3]), id="r4a", website="https://record4a.example"),
             dict(fx.spec(3, name=N[3]), id="r4b", website="https://record4b.example"),
             dict(fx.spec(4, name=N[4]), id="r5", website="https://record5.example", phone="+17045550194"),
             dict(fx.spec(4, name=N[4]), id="r5far"), dict(fx.spec(7), id="r9")]
    plain, pq = os.path.join(tmp, "plain.parquet"), os.path.join(tmp, "places.parquet")
    fx.write_parquet(plain, specs)
    con = fx.source_overture.offline_connection()
    con.execute(f"COPY (SELECT * REPLACE (['{PLANTED['overture_email']}'] AS emails) FROM read_parquet("
                f"'{plain.replace(os.sep, '/')}') WHERE id <> 'r5far' UNION ALL SELECT * REPLACE ("
                f"[struct_pack(freeform := '1 Far Rd', locality := 'Elsewhere', postcode := '30303', region := 'GA', "
                f"country := 'US')] AS addresses) FROM read_parquet('{plain.replace(os.sep, '/')}') WHERE id = 'r5far') TO '{pq.replace(os.sep, '/')}' (FORMAT PARQUET)")
    con.close()
    write_csv(os.path.join(tmp, "auto.csv"), [{"hand_row_id": i, "overture_id": r} for i, r in ((1, "r1"), (2, "r2"), (3, "r3"))])
    write_csv(os.path.join(tmp, "review.csv"), [
        {"hand_row_id": 4, "overture_id": r, "name_score": PLANTED["score"]} for r in ("r4c", "r4a", "r4b", "r4a")]
        + [{"hand_row_id": 6, "overture_id": "r9", "name_score": 1}])
    cfg = mc.Config(folder=sd, parquet=pq, auto_csv=os.path.join(tmp, "auto.csv"), review_csv=os.path.join(tmp, "review.csv"),
                    source_csv=os.path.join(tmp, "src.csv"), truth_json=os.path.join(tmp, "truth.json"),
                    confirm_rows=(4,), by_name_row=5, not_matched=(3,), shops=6)
    rec, lab, frz = (os.path.join(sd, f) for f in (mc.RECORDS_FILE, mc.LABELS_FILE, mc.FREEZE_FILE))

    # ---- the record sheet
    code, _ = run(cfg, "--records")
    check("the record sheet is written", code == 0 and os.path.isfile(rec))
    head, body = sheet(rec, mc.RECORDS_SHEET)
    check("record sheet: exactly these columns", head == [
        "row", "shop", "shop address", "shop phone", "shop website", "record id", "record name", "record address",
        "record phone", "record website", "same shop?"])
    check("record sheet: only the shops to confirm, one line per distinct record, in record id order",
          [(r[0], r[5]) for r in body] == [(4, "r4a"), (4, "r4b"), (4, "r4c"), (5, "r5")])
    check("record sheet: a shop name held twice shows both hand-list addresses",
          "14 Qelmor St" in body[3][2] and "94 Tormund Rd" in body[3][2])
    check("record sheet: the answer column is empty", all(r[10] in (None, "") for r in body))
    text = raw_text(rec)
    check("record sheet: no email column, no planted value and no address anywhere in the file",
          not any(v in text for v in PLANTED.values()) and "email" not in text.lower() and not mc.EMAIL_RE.search(
              " ".join(str(v) for r in body for v in r)))
    code, _ = run(cfg, "--records")
    check("the record sheet is never overwritten", code == 2)

    # ---- the label sheet before the records are confirmed
    code, out = run(cfg, "--labels")
    head, body = sheet(lab, mc.LABELS_SHEET)
    check("the label sheet is written before the confirmations, and says 2 shops wait", code == 0 and "waiting 2" in out)
    check("label sheet: source columns are row, shop, address, phone and website on file only",
          head[:5] == ["row", "shop", "address", "phone", "website on file"] and head[5:] == mc.HAND_COLUMNS)
    check("label sheet: one line per shop, in row order", [r[0] for r in body] == [1, 2, 3, 4, 5, 6])
    check("label sheet: every hand cell is empty", all(v in (None, "") for r in body for v in r[5:]))
    check("website on file: the record's; none when the record has none; the hand list's when there is no match",
          [r[4] for r in body[:3]] == ["https://record1.example", mc.NO_WEBSITE, "https://hand2.example"]
          and body[5][4] == "https://hand5.example")
    check("a shop with no confirmation yet shows the waiting text, not a website",
          [r[4] for r in body[3:5]] == [mc.WAITING, mc.WAITING])
    code, out = run(cfg, "--check")
    check("--check stops while the record sheet is not filled", code == 1 and "records_open" in out)
    code, _ = run(cfg, "--freeze")
    check("--freeze refuses while the record sheet is not filled", code == 1 and not os.path.exists(frz))

    # ---- record answers
    good = {(2, "same shop?"): "no", (3, "same shop?"): "yes", (4, "same shop?"): "duplicate", (5, "same shop?"): "yes"}
    for label, change, kind in (
            ("an empty answer", {(2, "same shop?"): None}, "answer_missing"),
            ("an answer off the list", {(2, "same shop?"): "maybe"}, "answer_not_in_list"),
            ("two records marked yes", {(2, "same shop?"): "yes"}, "two_yes"),
            ("a duplicate with no yes", {(3, "same shop?"): "no"}, "duplicate_without_yes"),
            ("a changed record id", {(2, "record id"): "r9"}, "source_changed")):
        bad = os.path.join(sd, "bad.xlsx")
        fill(rec, mc.RECORDS_SHEET, {**good, **change}, bad)
        problems, _ = mc.read_records(cfg, bad)
        check(f"record sheet: {label} is a problem", problems.get(kind, 0) >= 1)
    fill(rec, mc.RECORDS_SHEET, good)
    problems, chosen = mc.read_records(cfg, rec)
    check("record sheet: a complete one gives the confirmed records", not problems and chosen == {4: "r4b", 5: "r5"})
    nofile = dict(good)
    nofile[(3, "same shop?")] = nofile[(4, "same shop?")] = "no"
    alt = os.path.join(sd, "none.xlsx")
    fill(rec, mc.RECORDS_SHEET, nofile, alt)
    problems, chosen = mc.read_records(cfg, alt)
    check("record sheet: 'no' on every record of a shop is allowed, and the hand list is used",
          not problems and chosen == {4: None, 5: "r5"} and mc.label_rows(cfg, chosen)[3][4] == "https://hand3.example")

    # ---- the label sheet after the confirmations
    code, out = run(cfg, "--labels")
    head, body = sheet(lab, mc.LABELS_SHEET)
    check("a label sheet with no label in it is rebuilt with the confirmed websites",
          code == 0 and "waiting 0" in out and body[3][4] == "https://record4b.example" and body[4][4] == "https://record5.example")
    check("a shop name held twice takes the hand-list line of the confirmed record",
          body[4][2].startswith("94 Tormund Rd") and body[4][3] == "(704) 555-0194")

    # ---- blindness
    wb = openpyxl.load_workbook(lab)
    text = raw_text(lab)
    check("label sheet: no planted email, old pipeline value, owner or score anywhere in the file",
          not any(v in text for v in PLANTED.values()))
    check("label sheet: no cell of the shop columns holds an email address",
          not mc.EMAIL_RE.search(" ".join(str(v) for r in body for v in r)))
    guide = " ".join(str(c.value) for r in wb["Instructions"].iter_rows() for c in r if c.value)
    check("label sheet: the instructions say to go through all five places and write down every address (D9(a))",
          "Go through all five for every shop, even after you find an address, and write down every address you see." in guide)
    words = (guide + " " + " ".join(head) + " " + mc.WAITING + " " + mc.NO_WEBSITE).lower()
    check("label sheet: the instructions name no source of addresses and no earlier or system output",
          not any(w in words for w in ("overture", "n8n", "hunter", "pipeline", "system", "csv", "database", "candidate",
                                       "earlier", "previous", "old email", "already found", "we found", "score", "gate")))
    check("label sheet: no comments, no hidden rows, columns or sheets",
          all(s.sheet_state == "visible" for s in wb.worksheets)
          and not any(c.comment for s in wb.worksheets for r in s.iter_rows() for c in r)
          and not any(d.hidden for s in wb.worksheets for d in [*s.row_dimensions.values(), *s.column_dimensions.values()]))
    check("both sheets look the same for a shop with and without a stored address: only the columns above differ",
          all(len(r) == len(head) for r in body))
    check("the parquet query and the hand-list reader name no email column",
          "email" not in mc.RECORD_SQL.lower() and "email" not in " ".join(mc.HAND_FIELDS).lower())
    leak = mc.no_address
    check("a shown cell holding an address stops the build", isinstance(off.captured(
        lambda: leak([["a", "b " + PLANTED["n8n_email"]]]))[2], ValueError))
    check("a name such as 'X @ Y' is not taken for an address",
          off.captured(lambda: leak([["Vorquelle @ Brintzavo Barbershop"]]))[2] is None)

    # ---- label answers
    today = "2026-12-28"
    none = {"website check": "this shop", "outcome": "none public", "instagram opened": "no", "date checked": today}
    found = {**none, "outcome": "email found", "instagram opened": "yes", "email 1": "a@zq.example", "tag 1": "shop",
             "place 1": "website on file", "link 1": "https://record1.example/contact"}
    nd = {**none, "outcome": "not determined", "notes": "page behind a login"}
    base = {1: found, 2: {**none, "website check": "none on file"}, 3: none, 4: nd,
            5: {**found, "date checked": datetime.datetime(2026, 12, 28), "email 2": "b@zq.example", "tag 2": "owner",
                "place 2": "facebook", "link 2": "https://zq.example/b", "more emails": "c@zq.example; d@zq.example"}, 6: none}

    def problems_with(row, change, slot=None):
        rows = {**base, row: {**base[row], **change}}
        p = os.path.join(sd, "try.xlsx")
        fill(lab, mc.LABELS_SHEET, {(r + 1, k): v for r, d in rows.items() for k, v in d.items()}, p)
        return mc.read_labels(cfg, p, chosen5)[0]
    chosen5 = mc.read_records(cfg, rec)[1]
    check("a complete label sheet has no problems (a date cell or a text date)", not problems_with(1, {}))
    for label, row, change, kind in (
            ("no outcome", 3, {"outcome": None}, "outcome_missing"),
            ("an outcome off the list", 3, {"outcome": "maybe"}, "outcome_not_in_list"),
            ("no website check", 3, {"website check": None}, "website_check_missing"),
            ("a website check off the list", 3, {"website check": "ok"}, "website_check_not_in_list"),
            ("'none on file' for a shop with a website", 3, {"website check": "none on file"}, "website_check_wrong"),
            ("'this shop' for a shop with no website", 2, {"website check": "this shop"}, "website_check_wrong"),
            ("email found with no email", 1, {"email 1": None, "tag 1": None, "place 1": None, "link 1": None}, "found_without_email"),
            ("none public with an email", 3, {"email 1": "a@zq.example", "tag 1": "shop", "place 1": "listing",
                                              "link 1": "https://zq.example"}, "email_without_found"),
            ("an email that is not an address", 1, {"email 1": "a at zq"}, "email_bad"),
            ("a bad address under more emails", 5, {"more emails": "c@zq.example; zq"}, "email_bad"),
            ("the same address twice", 5, {"email 2": " A@ZQ.example"}, "email_repeated"),
            ("no tag", 1, {"tag 1": None}, "tag_missing"),
            ("a tag off the list", 1, {"tag 1": "boss"}, "tag_not_in_list"),
            ("no place", 1, {"place 1": None}, "place_missing"),
            ("a place off the list", 1, {"place 1": "phone call"}, "place_not_in_list"),
            ("no link", 1, {"link 1": None}, "link_missing"),
            ("a tag with no email", 1, {"tag 2": "shop"}, "slot_without_email"),
            ("email 3 used before email 2", 1, {"email 3": "e@zq.example", "tag 3": "shop", "place 3": "listing",
                                                "link 3": "https://zq.example"}, "slot_skipped"),
            ("an address on a website that is another business's", 1, {"website check": "another business"}, "place_wrong"),
            ("no date", 3, {"date checked": None}, "date_missing"),
            ("a date that is not YYYY-MM-DD", 3, {"date checked": "12/28"}, "date_bad"),
            ("no Instagram answer", 3, {"instagram opened": None}, "instagram_missing"),
            ("not determined with no note", 4, {"notes": None}, "note_missing"),
            ("a changed shop name", 1, {"shop": "Someone Else"}, "source_changed"),
            ("a changed website", 1, {"website on file": "https://other.example"}, "source_changed")):
        got = problems_with(row, change)
        check(f"label sheet: {label} is a problem, and the only one", dict(got) == {kind: 1})
    check("every problem kind has a test", set(mc.LABEL_PROBLEMS) - {"header_mismatch", "rows_not_shops", "records_open"} ==
          {"outcome_missing", "outcome_not_in_list", "website_check_missing", "website_check_not_in_list",
           "website_check_wrong", "found_without_email", "email_without_found", "email_bad", "email_repeated", "tag_missing",
           "tag_not_in_list", "place_missing", "place_not_in_list", "link_missing", "slot_without_email", "slot_skipped",
           "place_wrong", "date_missing", "date_bad", "instagram_missing", "note_missing", "source_changed"})

    # ---- never overwritten, check, freeze, verify
    fill(lab, mc.LABELS_SHEET, {(2, "notes"): "one word"})
    before = ec.file_sha256(lab)
    code, _ = run(cfg, "--labels")
    check("a label sheet with one filled hand cell is never overwritten", code == 2 and ec.file_sha256(lab) == before)
    code, out = run(cfg, "--check")
    check("--check fails on an unfinished label sheet, with counts", code == 1 and "outcome_missing: 6" in out)
    code, _ = run(cfg, "--freeze")
    check("--freeze refuses an unfinished label sheet", code == 1 and not os.path.exists(frz))
    fill(lab, mc.LABELS_SHEET, {(r + 1, k): v for r, d in base.items() for k, v in d.items()})
    code, out = run(cfg, "--check")
    check("--check passes on a complete one", code == 0 and "CHECK PASS" in out)
    code, _ = run(cfg, "--freeze")
    frozen = open(frz, encoding="utf-8").read() if os.path.exists(frz) else ""
    check("--freeze writes both hashes", code == 0 and ec.file_sha256(lab) in frozen and ec.file_sha256(rec) in frozen)
    code, _ = run(cfg, "--freeze")
    check("a second --freeze is refused", code == 2)
    check("--verify passes on the frozen files", run(cfg, "--verify")[0] == 0)
    check("after the freeze neither sheet can be rebuilt", run(cfg, "--labels")[0] == 2 and run(cfg, "--records")[0] == 2)
    os.rename(rec, rec + ".bak")
    check("after the freeze a missing record sheet is not rebuilt", run(cfg, "--records")[0] == 2 and not os.path.exists(rec))
    os.rename(rec + ".bak", rec)
    fill(lab, mc.LABELS_SHEET, {(2, "notes"): "changed"})
    check("--verify fails when a label changes", run(cfg, "--verify")[0] == 1)

    # ---- refusals
    outside = dataclasses.replace(cfg, folder=tmp)
    check("a folder that is not under data/ and git-ignored is refused",
          run(outside, "--records")[0] == 2 and not os.path.exists(os.path.join(tmp, mc.RECORDS_FILE)))
    short = dataclasses.replace(cfg, shops=55)
    check("a hand list of another length is refused", run(short, "--records")[0] == 2)

    everything = "".join(off.OUT)
    check("no shop name, planted value, website or record id on the console",
          not any(w.lower() in everything.lower() for w in (*fx.COINED, *PLANTED.values(), ".example", "r4a", "Qelmor")))
finally:
    fx.cleanup(sd)

sys.exit(check.finish())
