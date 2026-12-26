"""Build, check and freeze the two phase 4 hand sheets for the Charlotte 55 (protocol Appendix D: D1, D9 and D10).
Console: counts and hashes only; never a cell value, a name or a record id.

    python eval/make_contact_sheets.py --records     # 1. the record sheet: confirm 13 Overture records (no email field)
    python eval/make_contact_sheets.py --labels      # 2. the label sheet; run again once the record sheet is filled
    python eval/make_contact_sheets.py --check       # both sheets complete and unchanged where they must be
    python eval/make_contact_sheets.py --freeze      # --check, then FREEZE.txt with both hashes
    python eval/make_contact_sheets.py --verify      # both files still match FREEZE.txt

Files: data/e2e/charlotte/contact/ records.xlsx, labels.xlsx and FREEZE.txt (git-ignored).

Blindness (D10). The label sheet shows a shop's row number, name, address, phone and website on file, and nothing else.
No query or reader here touches an email column: RECORD_SQL and HAND_FIELDS name every column that is read. A cell that
would show an address stops the build (no_address). The instructions name no source of addresses.

Website on file (D1): the first website of the shop's Overture record (the one the converter keeps), also when that is
none; the hand list's website for a shop with no confirmed record. Address and phone are always the hand list's, so that
the right shop is looked up. Until the record sheet is filled, its shops show WAITING in place of a website.

--records never overwrites. --labels replaces a label sheet only while every hand cell in it is empty. After the freeze
neither is rebuilt. Exit codes: 0 done or PASS, 1 problems or FAIL, 2 stop.
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass

import duckdb
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
import source_match as sm                         # noqa: E402
import source_overture                            # noqa: E402
from e2e_freeze import read_freeze                # noqa: E402
from overture_coverage import _ckey as name_key   # noqa: E402  (the key ground_truth.json was built with)

EXIT_OK, EXIT_FAIL, EXIT_STOP = 0, 1, 2
RECORDS_FILE, LABELS_FILE, FREEZE_FILE = "records.xlsx", "labels.xlsx", "FREEZE.txt"
RECORDS_SHEET, LABELS_SHEET = "Records", "Label"
DATA = os.path.join(ec.ROOT, "data")


@dataclass(frozen=True)
class Config:
    """Where the inputs are. The row numbers are hand-list row numbers (section 2.3, reviewed 2026-12-08)."""
    folder: str = os.path.join(DATA, "e2e", "charlotte", "contact")
    parquet: str = ec.DEFAULT_PARQUET
    auto_csv: str = os.path.join(DATA, "overture", "auto_confirmed.csv")
    review_csv: str = os.path.join(DATA, "overture", "review_candidates.csv")
    source_csv: str = os.path.join(ec.ROOT, "MBG_-_Charlotte_Barbershops_-_Charlotte_Barbershops__7_.csv")
    truth_json: str = os.path.join(HERE, "data", "ground_truth.json")
    confirm_rows: tuple = (6, 7, 17, 22, 25, 27, 29, 37, 41, 42, 46, 49)    # confirmed by hand, record id not saved
    by_name_row: int = 31                         # two hand-list shops have its name; confirmed by address and name
    not_matched: tuple = (32,)                    # removed from the automatic matches on review
    shops: int = 55


HAND_FIELDS = ("address", "phone", "website")
RECORD_SQL = "SELECT id, name_primary, addresses, phones, websites FROM read_parquet($parquet) WHERE "
BY_NAME_MIN = 80                                  # name score of a record offered for by_name_row; NC and SC only

SHOP_COLUMNS = ["row", "shop", "shop address", "shop phone", "shop website"]
RECORD_COLUMNS = SHOP_COLUMNS + ["record id", "record name", "record address", "record phone", "record website"]
ANSWER = "same shop?"
ANSWERS = ["yes", "duplicate", "no"]

SOURCE_COLUMNS = ["row", "shop", "address", "phone", "website on file"]
SLOTS = (1, 2, 3)
SLOT_COLUMNS = ("email", "tag", "place", "link")
HAND_COLUMNS = ["website check", "outcome", *(f"{c} {n}" for n in SLOTS for c in SLOT_COLUMNS), "more emails",
                "instagram opened", "date checked", "notes"]
LABEL_COLUMNS = SOURCE_COLUMNS + HAND_COLUMNS

NO_WEBSITE = "none on file"
WAITING = "fill records.xlsx first"
WEBSITE_CHECKS = ["this shop", "another business", "does not open", NO_WEBSITE]
FOUND, NONE_PUBLIC, NOT_DETERMINED = "email found", "none public", "not determined"
OUTCOMES = [FOUND, NONE_PUBLIC, NOT_DETERMINED]
TAGS = ["owner", "shop"]
ON_FILE = "website on file"
PLACES = [ON_FILE, "other website of the shop", "facebook", "instagram", "listing"]
YES_NO = ["yes", "no"]

EMAIL_RE = re.compile(r"[^\s@<>;,]+@[^\s@<>;,]+\.[^\s@<>;,]+")

RECORD_PROBLEMS = ["header_mismatch", "source_changed", "answer_missing", "answer_not_in_list", "two_yes",
                   "duplicate_without_yes"]
LABEL_PROBLEMS = ["header_mismatch", "rows_not_shops", "records_open", "source_changed", "website_check_missing",
                  "website_check_not_in_list", "website_check_wrong", "outcome_missing", "outcome_not_in_list",
                  "found_without_email", "email_without_found", "email_bad", "email_repeated", "slot_without_email",
                  "slot_skipped", "tag_missing", "tag_not_in_list", "place_missing", "place_not_in_list", "place_wrong",
                  "link_missing", "instagram_missing", "date_missing", "date_bad", "note_missing"]

RECORDS_GUIDE = [
    ("Which record is this shop?", None),
    ("What to do", "Each block of lines is one shop from the list (left) with the records that may be it (right). Fill the "
                   "last column on every line."),
    ("yes", "This record is the shop. At most one per shop."),
    ("duplicate", "This record is the same shop as the one you marked yes. When two records are the shop, put yes on the "
                  "one whose address and phone fit better, or on the upper one when they fit equally."),
    ("no", "Not this shop. If no record is the shop, put no on every line."),
    ("How to decide", "Same rule as your review of 2026-12-08: street number, street name and name agree, or the shop's own "
                      "pages show the record's address or name. The same address with a different name is not a match."),
    ("When done", "Save, close Excel, and run: python eval/make_contact_sheets.py --labels"),
]

LABELS_GUIDE = [
    ("Published email address of each shop", None),
    ("What to do", "One line per shop, about 4 minutes each. Fill the yellow columns. Work from what you can see today. Write "
                   "an address only when you can see it published by the shop or its owner, not from memory and not a guess."),
    ("Where to look, in order", "1. The website on file.  2. Any other website of the shop's own.  3. Its Facebook page.  "
                                "4. Its Instagram page.  5. Its listings, such as booking pages, Google and Yelp.  "
                                "Go through all five for every shop, even after you find an address, and write down every "
                                "address you see."),
    ("website check", "this shop / another business / does not open / none on file. What the website on file is. A booking or "
                      "social page of the shop counts as this shop."),
    ("outcome", "email found: you saw at least one address. none public: you looked everywhere above and there is none. not "
                "determined: you could not look everywhere, or could not tell; say why in the notes."),
    ("Instagram", "If Instagram does not open for you, none public is still allowed when you checked the rest. Put no under "
                  "instagram opened. If the shop has no Instagram page, put yes."),
    ("email 1 to 3", "One address per cell, exactly as published. In text, behind a link or button, and in a picture all "
                     "count. An address of a web designer, a booking company or another business does not count."),
    ("tag", "owner: the address has the owner's name in it, or is shown as the owner's. shop: everything else."),
    ("place", "The first place, in the order above, where you saw this address."),
    ("link", "The page where you saw it."),
    ("more emails", "A fourth address and on, separated by semicolons. Usually empty."),
    ("date checked", "The day you looked, as YYYY-MM-DD."),
    ("notes", "Anything else. Needed for not determined."),
    ("When done", "Save, close Excel, and run: python eval/make_contact_sheets.py --check"),
]


def _s(v):
    return "" if v is None else str(v).strip()


# ----------------------------------------------------------------------------------------------------- inputs

def _csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_shops(cfg):
    """[{row, shop, lines}] in row order. lines: the hand-list lines of that name, HAND_FIELDS only."""
    with open(cfg.truth_json, encoding="utf-8") as f:
        truth = [(g["id"], g["business_name"], g["key"]) for g in json.load(f)]
    by_key = defaultdict(list)
    for r in _csv(cfg.source_csv):
        by_key[name_key(r["business_name"])].append({k: _s(r[k]) for k in HAND_FIELDS})
    shops = [{"row": i, "shop": name, "lines": by_key[key]} for i, name, key in sorted(truth)]
    if len(shops) != cfg.shops:
        raise ValueError(f"the hand list has {len(shops)} shops, expected {cfg.shops}")
    if any(len(s["lines"]) != (2 if s["row"] == cfg.by_name_row else 1) for s in shops):
        raise ValueError("a shop does not have the expected number of hand-list lines")
    return shops


def _record(row):
    rid, name, addresses, phones, websites = row
    a = (addresses or [None])[0] or {}
    tail = f"{_s(a.get('region'))} {_s(a.get('postcode'))}".strip()
    return {"id": rid, "name": _s(name), "phone": _s((phones or [None])[0]), "website": _s((websites or [None])[0]),
            "address": ", ".join(x for x in (_s(a.get("freeform")), _s(a.get("locality")), tail) if x)}


def _query(cfg, where, params):
    con = source_overture.offline_connection()
    try:
        rows = con.execute(RECORD_SQL + where, {"parquet": os.path.abspath(cfg.parquet).replace("\\", "/"), **params}).fetchall()
    finally:
        con.close()
    return {r[0]: _record(r) for r in rows}


def records_by_id(cfg, ids):
    found = _query(cfg, "list_contains($ids, id)", {"ids": sorted(ids)}) if ids else {}
    if set(found) != set(ids):
        raise ValueError("a record id is not in the Overture pull")
    return found


def known_records(cfg):
    """{row: record id} of the automatic matches that stood on review."""
    return {int(r["hand_row_id"]): r["overture_id"] for r in _csv(cfg.auto_csv)
            if int(r["hand_row_id"]) not in cfg.not_matched}


def offered_records(cfg, shops):
    """{row: [record, ...]} for the shops to confirm, each list in record id order."""
    ids = {row: set() for row in cfg.confirm_rows}
    for r in _csv(cfg.review_csv):
        if int(r["hand_row_id"]) in ids:
            ids[int(r["hand_row_id"])].add(r["overture_id"])
    records = records_by_id(cfg, set().union(*ids.values()))
    out = {row: [records[i] for i in sorted(found)] for row, found in ids.items()}
    name = next(s["shop"] for s in shops if s["row"] == cfg.by_name_row)
    words = sm.name_tokens(name) or sm.raw_name_tokens(name)
    near = _query(cfg, "upper(coalesce(addresses[1].region, '')) IN ('NC', 'SC') AND len(list_filter($words, lambda w: contains(lower(coalesce(name_primary, '')), w))) > 0", {"words": words})
    out[cfg.by_name_row] = [near[i] for i in sorted(near) if sm.compare_names(name, near[i]["name"])[0] >= BY_NAME_MIN]
    if not all(out.values()):
        raise ValueError("a shop to confirm has no record to offer")
    return dict(sorted(out.items()))


# ------------------------------------------------------------------------------------------------- sheet rows

def _both(lines, field):
    return " OR ".join(dict.fromkeys(x[field] for x in lines if x[field]))


def record_rows(cfg):
    shops = load_shops(cfg)
    by_row = {s["row"]: s for s in shops}
    rows = []
    for row, records in offered_records(cfg, shops).items():
        s = by_row[row]
        left = [row, s["shop"], *(_both(s["lines"], f) for f in HAND_FIELDS)]
        rows += [left + [r["id"], r["name"], r["address"], r["phone"], r["website"]] for r in records]
    return rows


def _hand_line(lines, record):
    """The hand-list line of the shop: the only one, or the only one that shares the record's phone or street address."""
    if len(lines) == 1:
        return lines[0]

    def place(address):
        street = address.split(",")[0]
        return sm.street_number(street), sm.norm_street_name(street)
    same = [x for x in lines if record and (
        (sm.norm_phone(x["phone"]) and sm.norm_phone(x["phone"]) == sm.norm_phone(record["phone"]))
        or (place(x["address"])[0] and place(x["address"]) == place(record["address"])))]
    return same[0] if len(same) == 1 else None


def label_rows(cfg, chosen):
    """The five shown cells of every shop. chosen: {row: record id or None} from the record sheet, or None before it is
    filled."""
    ids = known_records(cfg)
    ids.update({row: i for row, i in (chosen or {}).items() if i})
    records = records_by_id(cfg, set(ids.values()))
    rows = []
    for s in load_shops(cfg):
        row, record = s["row"], records.get(ids.get(s["row"]))
        line = _hand_line(s["lines"], record)
        address, phone = (line["address"], line["phone"]) if line else (_both(s["lines"], f) for f in ("address", "phone"))
        if chosen is None and (row in cfg.confirm_rows or row == cfg.by_name_row):
            website = WAITING
        elif record:
            website = record["website"] or NO_WEBSITE
        else:
            website = (line or {}).get("website") or NO_WEBSITE
        rows.append([row, s["shop"], address, phone, website])
    return rows


def no_address(rows):
    """D10: stop when a cell that would be shown holds an email address. The message never holds the cell."""
    n = sum(1 for r in rows for v in r if EMAIL_RE.search(str(v)))
    if n:
        raise ValueError(f"{n} cells to show hold an email address; nothing was written")


# ------------------------------------------------------------------------------------------------------ write

def _write(path, title, columns, rows, hand, widths, lists, guide):
    """hand: the hand columns (empty, yellow). lists: {column: allowed values}."""
    no_address(rows)
    wb = openpyxl.Workbook()
    info = wb.active
    info.title = "Instructions"
    for text, detail in guide:
        info.append([text, detail])
    for r in info.iter_rows():
        r[0].font = Font(bold=True, size=14 if r[0].row == 1 else 11)
        for c in r:
            c.alignment = Alignment(wrap_text=c.row > 1, vertical="top")
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 28, 110
    ws = wb.create_sheet(title)
    ws.append(columns)
    for r in rows:
        ws.append([v if v != "" else None for v in r] + [None] * len(hand))
    grey, yellow = PatternFill("solid", fgColor="DDDDDD"), PatternFill("solid", fgColor="FFF4CC")
    for j, name in enumerate(columns, 1):
        ws.cell(row=1, column=j).font = Font(bold=True)
        ws.column_dimensions[get_column_letter(j)].width = widths.get(name.rstrip(" 123"), 16)
        for i in range(1, len(rows) + 2):
            c = ws.cell(row=i, column=j)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if name in hand:
                c.fill = yellow
            elif i == 1:
                c.fill = grey
    for name, values in lists.items():
        dv = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=True, showErrorMessage=True,
                            errorTitle="Not in the list", error="Pick a value from the list.")
        ws.add_data_validation(dv)
        letter = get_column_letter(columns.index(name) + 1)
        dv.add(f"{letter}2:{letter}{len(rows) + 1}")
    ws.freeze_panes = "C2"
    wb.active = 1
    os.makedirs(os.path.dirname(path), exist_ok=True)
    wb.save(path)


def write_records(cfg, path):
    rows = record_rows(cfg)
    _write(path, RECORDS_SHEET, RECORD_COLUMNS + [ANSWER], rows, [ANSWER],
           {"row": 6, "shop": 30, "shop address": 38, "shop website": 32, "record id": 14, "record name": 30,
            "record address": 38, "record website": 32}, {ANSWER: ANSWERS}, RECORDS_GUIDE)
    return rows


def write_labels(cfg, path, chosen):
    rows = label_rows(cfg, chosen)
    lists = {"website check": WEBSITE_CHECKS, "outcome": OUTCOMES, "instagram opened": YES_NO,
             **{f"tag {n}": TAGS for n in SLOTS}, **{f"place {n}": PLACES for n in SLOTS}}
    _write(path, LABELS_SHEET, LABEL_COLUMNS, rows, HAND_COLUMNS,
           {"row": 6, "shop": 30, "address": 38, "website on file": 34, "email": 30, "tag": 9, "place": 22, "link": 34,
            "more emails": 30, "notes": 40}, lists, LABELS_GUIDE)
    return rows


# ------------------------------------------------------------------------------------------------------- read

def _load(path, title, columns):
    """The non-empty lines of a sheet as {column: value}, or None when the header is not the sheet's own."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = [list(r) for r in wb[title].iter_rows(values_only=True)]
    finally:
        wb.close()
    if not rows or [_s(v) for v in rows[0] if _s(v)] != columns:
        return None
    return [dict(zip(columns, r + [None] * len(columns))) for r in rows[1:] if any(_s(v) for v in r)]


def _same_source(line, columns, expected):
    return [_s(line[c]) for c in columns] == [_s(v) for v in expected]


def read_records(cfg, path):
    """(Counter of problems, {row: confirmed record id, or None when every answer is no})."""
    lines, p, chosen = _load(path, RECORDS_SHEET, RECORD_COLUMNS + [ANSWER]), Counter(), {}
    if lines is None:
        p["header_mismatch"] += 1
        return p, chosen
    expected = record_rows(cfg)
    if len(lines) != len(expected):
        p["source_changed"] += 1
        return p, chosen
    answers = defaultdict(list)
    for line, want in zip(lines, expected):
        p["source_changed"] += not _same_source(line, RECORD_COLUMNS, want)
        a = _s(line[ANSWER]).lower()
        p["answer_missing"] += not a
        p["answer_not_in_list"] += bool(a) and a not in ANSWERS
        answers[want[0]].append((a, want[5]))
    for row, given in answers.items():
        yes = [i for a, i in given if a == "yes"]
        p["two_yes"] += len(yes) > 1
        p["duplicate_without_yes"] += not yes and any(a == "duplicate" for a, _ in given)
        chosen[row] = yes[0] if yes else None
    return +p, chosen


def _date_problem(v):
    if not _s(v):
        return "date_missing"
    if isinstance(v, (datetime.date, datetime.datetime)):
        return ""
    try:
        ok = datetime.date.fromisoformat(_s(v)).isoformat() == _s(v)
    except ValueError:
        ok = False
    return "" if ok else "date_bad"


def _listed(p, value, values, kind):
    """One problem for a cell that must hold one of values. True when it does."""
    p[f"{kind}_missing"] += not value
    p[f"{kind}_not_in_list"] += bool(value) and value not in values
    return value in values


def check_label(line):
    """Counter of problems of one line, its source cells aside."""
    p = Counter()
    v = {k: _s(line[k]) for k in HAND_COLUMNS}
    site, outcome = v["website check"], v["outcome"]
    if _listed(p, site, WEBSITE_CHECKS, "website_check"):
        p["website_check_wrong"] += (site == NO_WEBSITE) != (_s(line[ON_FILE]) == NO_WEBSITE)
    outcome_ok = _listed(p, outcome, OUTCOMES, "outcome")
    used = []
    for n in SLOTS:
        email, tag, place, link = (v[f"{c} {n}"] for c in SLOT_COLUMNS)
        if not email:
            p["slot_without_email"] += bool(tag or place or link)
            continue
        used.append(n)
        _listed(p, tag, TAGS, "tag")
        if _listed(p, place, PLACES, "place"):
            p["place_wrong"] += place == ON_FILE and site in WEBSITE_CHECKS and site != "this shop"
        p["link_missing"] += not link
    p["slot_skipped"] += used != list(SLOTS[:len(used)])
    emails = [v[f"email {n}"].lower() for n in used] + [x.strip().lower() for x in v["more emails"].split(";") if x.strip()]
    p["email_bad"] += sum(1 for e in emails if not EMAIL_RE.fullmatch(e))
    p["email_repeated"] += len(emails) - len(set(emails))
    if outcome_ok:
        p["found_without_email"] += outcome == FOUND and not used
        p["email_without_found"] += outcome != FOUND and bool(emails)
        p["note_missing"] += outcome == NOT_DETERMINED and not v["notes"]
    p["instagram_missing"] += v["instagram opened"] not in YES_NO
    if problem := _date_problem(line["date checked"]):
        p[problem] += 1
    return +p


def read_labels(cfg, path, chosen):
    """(Counter of problems, the lines as dicts)."""
    lines, p = _load(path, LABELS_SHEET, LABEL_COLUMNS), Counter()
    if lines is None:
        p["header_mismatch"] += 1
        return p, []
    expected = label_rows(cfg, chosen)
    if len(lines) != len(expected):
        p["rows_not_shops"] += 1
        return p, []
    for line, want in zip(lines, expected):
        p["source_changed"] += not _same_source(line, SOURCE_COLUMNS, want)
        p.update(check_label(line))
    return +p, lines


def has_labels(path):
    """True when a hand cell is filled, or when the file cannot be read as a label sheet."""
    lines = _load(path, LABELS_SHEET, LABEL_COLUMNS)
    return lines is None or any(_s(line[c]) for line in lines for c in HAND_COLUMNS)


# -------------------------------------------------------------------------------------------------------- CLI

def stop(msg):
    print(f"STOP: {msg}")
    return EXIT_STOP


def _print_problems(title, p, order):
    print(f"{title}: problems {sum(p.values())}")
    for k in order:
        if p[k]:
            print(f"  {k}: {p[k]}")


def _confirmed(cfg, path):
    """(problems, chosen or None). chosen is None until every answer is there and valid."""
    if not os.path.isfile(path):
        return Counter(answer_missing=1), None
    p, chosen = read_records(cfg, path)
    return p, None if p else chosen


def _build(cfg, a, records, labels, freeze):
    if os.path.exists(freeze):
        return stop("the sheets are frozen. Nothing was written.")
    if a.records:
        if os.path.exists(records):
            return stop("the record sheet already exists. It may hold answers, so it is never overwritten.")
        rows = write_records(cfg, records)
        print(f"record sheet written: {len({r[0] for r in rows})} shops, {len(rows)} records   sha256 {ec.file_sha256(records)}")
        return EXIT_OK
    if os.path.exists(labels) and has_labels(labels):
        return stop("the label sheet holds labels or cannot be read. It is never overwritten.")
    _, chosen = _confirmed(cfg, records)
    rows = write_labels(cfg, labels, chosen)
    print(f"label sheet written: {len(rows)} shops   waiting {sum(r[4] == WAITING for r in rows)}   "
          f"sha256 {ec.file_sha256(labels)}")
    return EXIT_OK


def _check(cfg, a, records, labels, freeze):
    p_records, chosen = _confirmed(cfg, records)
    _print_problems("record sheet", p_records, RECORD_PROBLEMS)
    if chosen is None:
        p_labels = Counter(records_open=1)
    else:
        p_labels, _ = read_labels(cfg, labels, chosen)
    _print_problems("label sheet", p_labels, LABEL_PROBLEMS)
    bad = bool(p_records or p_labels)
    if a.check or bad:
        print(("CHECK " if a.check else "FREEZE ") + ("FAIL" if bad else "PASS"))
        return EXIT_FAIL if bad else EXIT_OK
    ec.write_new_text(freeze, "\n".join([
        f"frozen_at: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"records_sha256: {ec.file_sha256(records)}",
        f"labels_sha256: {ec.file_sha256(labels)}",
        f"rows: {cfg.shops}"]) + "\n")
    print("FREEZE PASS")
    return EXIT_OK


def main(argv=None, cfg=Config()):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    for m in ("records", "labels", "check", "freeze", "verify"):
        mode.add_argument("--" + m, action="store_true")
    a = ap.parse_args(argv)
    try:
        records, labels, freeze = (ec.require_ignored(os.path.join(cfg.folder, f))
                                   for f in (RECORDS_FILE, LABELS_FILE, FREEZE_FILE))
        if a.records or a.labels:
            return _build(cfg, a, records, labels, freeze)
        if a.verify:
            if not os.path.isfile(freeze):
                return stop("FREEZE.txt not found.")
            fz = read_freeze(freeze)
            same = [ec.file_sha256(f) == fz.get(k) for f, k in ((records, "records_sha256"), (labels, "labels_sha256"))]
            print(f"record sheet matches: {same[0]}   label sheet matches: {same[1]}\nVERIFY " + ("PASS" if all(same) else "FAIL"))
            return EXIT_OK if all(same) else EXIT_FAIL
        if a.freeze and os.path.exists(freeze):
            return stop("FREEZE.txt already exists. The sheets are frozen once.")
        return _check(cfg, a, records, labels, freeze)
    except PermissionError:
        return stop("a sheet could not be opened. Close it in Excel and try again.")
    except (KeyError, OSError, zipfile.BadZipFile, duckdb.Error) as e:
        return stop(type(e).__name__)
    except ValueError as e:                        # raised here with counts only; a library's own message is not printed
        return stop(str(e) if _own(e) else type(e).__name__)


def _own(e):
    """True when the error was raised in this file or in e2e_common, whose messages hold no value."""
    tb = e.__traceback__
    while tb.tb_next:
        tb = tb.tb_next
    return os.path.basename(tb.tb_frame.f_code.co_filename) in ("make_contact_sheets.py", "e2e_common.py")


if __name__ == "__main__":
    sys.exit(main())
