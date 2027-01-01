"""Invented inputs for the phase 4 part 5 tests (test_make_contact_leads, test_score_e2e_contact): a hand list, Overture
files, both hand sheets with their freeze file, an owner results file, and stand-ins for websites, mail servers and Hunter.
Coined words, coined .com domains and 555 numbers only. No network; nothing is printed here (the sheet tool prints counts).

write_world(folder, shops) writes every file the lead builder and the scorer read, in one folder under data/ (git-ignored).
Shop n of the list is hand row n. Exactly one shop is the twin: two hand-list lines hold its name, as on the real list.
"""
import csv
import dataclasses
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import e2e_fixtures as fx                         # puts src/ on the path
import make_contact_leads as ml
import make_contact_sheets as mc
import openpyxl
import page_fetch
import hunter_verify
import source_overture

WORDS = tuple(a + b for b in ("ora", "arin", "exa", "uath", "dral", "astro", "ley", "ith", "umbo", "onde")
              for a in ("drelm", "vosk", "thulv", "brimq", "ozzen", "kelv", "prux", "wendol", "yarv"))
CDLA = "CDLA-Permissive-2.0"
OLD_MAIL = "oldpipe{}@zqplant.example"            # what the hand list's unused columns hold
BANNED = "Zqbanned"                               # what the owner file's banned columns hold
OWNER_COLUMNS = ("id business_name subset first last confidence verified_confidence grade truth why_this_person cost_usd seconds "
                 "error goes_by_name delivered_confidence source_tier evidence_url evidence_domain status reconcile_case "
                 "review_candidates brave_first brave_last brave_grade gemini_first gemini_last gemini_grade gemini_status "
                 "gemini_error gemini_seconds gemini_cost_usd gemini_attempts gemini_searches").split()
HAND_COLUMNS = ("place_name id business_name address phone type website status decision_maker_first_name notes email "
                "email_status outreach_status pitch_sent_date").split()


@dataclass(frozen=True)
class Shop:
    record: str | None = "frame"                  # "frame" | "pull" (only in the NC/SC file) | None
    confirm: bool = False                         # its record stands on the record sheet: yes, or no when record is None
    twin: bool = False
    website: str | None = "own"                   # "own" -> https://<word>.com
    emails: tuple[str, ...] = ()                  # "{d}" -> its domain, "{w}" -> its word
    hand_website: str = "own"
    other_website: str = "https://zqother.com/"   # the website of the twin's other line
    brand: str | None = None
    closed: bool = False
    owner: tuple[str, str, str] | None = None     # first, last, goes_by_name
    n8n: bool = False
    licences: tuple[str, ...] = (CDLA,)


@dataclass(frozen=True)
class World:
    folder: str
    shops: tuple[Shop, ...]
    inputs: ml.Inputs

    @property
    def cfg(self):
        return self.inputs.sheets


def word(row):
    return WORDS[row - 1]


def name(row):
    return f"{word(row).capitalize()} Barbers"


def fill_in(text, row):
    return text.replace("{d}", f"{word(row)}.com").replace("{w}", word(row))


def website(row, value):
    return f"https://{word(row)}.com/" if value == "own" else fill_in(value, row) if value else None


def phone(row):
    return f"(704) 555-{row:04d}"


def record_id(row):
    return f"rec{row:03d}"


def street(row):
    return f"{100 + row} Qelmor St"


def lead_key(row, shop):
    """A twin with no record is built from its name only, and its key from its row."""
    return f"ovt:{record_id(row)}" if shop.record else f"gpl:row{row}" if shop.twin else f"gpl:plc{row:03d}"


# ------------------------------------------------------------------------------------------------------- the files

def write_csv(path, columns, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def nested(row, shop):
    """One record in the shape of the Overture bucket."""
    site = website(row, shop.website)
    return {"id": record_id(row), "names": {"primary": name(row)}, "taxonomy": {"primary": "barber"}, "basic_category": "barber_shop",
            "brand": {"wikidata": None, "names": {"primary": shop.brand}} if shop.brand else None,
            "sources": [{"dataset": "zq", "license": x} for x in shop.licences],
            "phones": [phone(row)], "websites": [site] if site else [], "socials": [], "emails": [fill_in(e, row) for e in shop.emails],
            "addresses": [{"freeform": street(row), "locality": "Charlotte", "postcode": "28202", "region": "NC", "country": "US"}],
            "operating_status": "permanently_closed" if shop.closed else "open", "confidence": 0.9,
            "bbox": {"xmin": -80.8, "xmax": -80.8, "ymin": 35.2, "ymax": 35.2}}


NESTED = {"id": "VARCHAR", "names": 'STRUCT("primary" VARCHAR)', "taxonomy": 'STRUCT("primary" VARCHAR)', "basic_category": "VARCHAR",
          "brand": 'STRUCT(wikidata VARCHAR, names STRUCT("primary" VARCHAR))',
          "sources": "STRUCT(dataset VARCHAR, license VARCHAR)[]", "phones": "VARCHAR[]", "websites": "VARCHAR[]",
          "socials": "VARCHAR[]", "emails": "VARCHAR[]",
          "addresses": "STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR, country VARCHAR)[]",
          "operating_status": "VARCHAR", "confidence": "DOUBLE", "bbox": "STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"}
FLAT = ('id, names."primary" AS name_primary, basic_category, taxonomy."primary" AS taxonomy_primary, phones, websites, emails, '
        "socials, addresses, operating_status, confidence, true AS keyword_hit")


def write_parquet(path, rows, select="*"):
    con = source_overture.offline_connection()
    try:
        con.execute("CREATE TABLE t(" + ", ".join(f"{k} {v}" for k, v in NESTED.items()) + ")")
        for r in rows:
            con.execute(f"INSERT INTO t VALUES ({', '.join('?' * len(NESTED))})", [r[k] for k in NESTED])
        con.execute(f"COPY (SELECT {select} FROM t) TO '{os.path.abspath(path).replace(os.sep, '/')}' (FORMAT PARQUET)")
    finally:
        con.close()


def write_licences(world_or_inputs, rows):
    """The download, as --fetch-licences leaves it."""
    write_parquet(world_or_inputs.licences, rows, "id, names, emails, sources")


def matched(shops, *kinds):
    return [(i, s) for i, s in enumerate(shops, 1) if s.record in kinds]


def owner_row(row, shop, **change):
    first, last, goes_by = shop.owner or ("", "", "")
    banned = {c: f"{BANNED}{c.replace('_', '')}" for c in OWNER_COLUMNS if c not in ("id", "business_name", "first", "last", "goes_by_name")}
    return {**banned, "id": row, "business_name": name(row), "first": first, "last": last, "goes_by_name": goes_by, **change}


def hand_row(row, shop, plant_all=False):
    old = OLD_MAIL.format(row)
    line = {c: old for c in HAND_COLUMNS}
    line.update(id=f"plc{row:03d}", business_name=name(row), address=f"{street(row)}, Charlotte, NC 28202, USA", phone=phone(row),
                website=website(row, shop.hand_website) or "")
    if not plant_all:
        line.update({"email": old if shop.n8n else "", "pitch_sent_date": "2026-09-01" if shop.n8n else ""})
    return line


def write_world(folder, shops: Sequence[Shop], labels: Mapping[int, dict] | None = None, plant_all=False) -> World:
    """labels: {row: {label sheet column: value}}; with none the label sheet is not made and FREEZE.txt holds a made-up hash
    for it."""
    shops = tuple(shops)
    twin = next(i for i, s in enumerate(shops, 1) if s.twin)
    at = {n: os.path.join(folder, n) for n in ("truth.json", "hand.csv", "pull.parquet", "frame.parquet", "auto.csv", "review.csv",
                                               "owners.csv", "licences.parquet", "contact55.db")}
    cfg = mc.Config(folder=os.path.join(folder, "contact"), parquet=at["pull.parquet"], auto_csv=at["auto.csv"],
                    review_csv=at["review.csv"], source_csv=at["hand.csv"], truth_json=at["truth.json"],
                    confirm_rows=tuple(i for i, s in enumerate(shops, 1) if s.confirm and not s.twin), by_name_row=twin,
                    not_matched=(), shops=len(shops))
    inputs = ml.Inputs(sheets=cfg, frame=at["frame.parquet"], licences=at["licences.parquet"], owners_csv=at["owners.csv"],
                       db=at["contact55.db"])
    os.makedirs(cfg.folder)
    with open(cfg.truth_json, "w", encoding="utf-8") as f:
        json.dump([{"id": i, "business_name": name(i), "key": mc.name_key(name(i)), "owners": [{"first": BANNED}]}
                   for i in range(1, len(shops) + 1)], f)
    lines = []
    for i, s in enumerate(shops, 1):
        lines.append(hand_row(i, s, plant_all))
        if s.twin:                                # its other line: another place, listed first
            lines.insert(-1, {**lines[-1], "id": f"twin{i:03d}", "address": "7 Tormund Rd, Concord, NC 28025, USA",
                              "phone": "(704) 555-9999", "website": s.other_website})
    write_csv(cfg.source_csv, HAND_COLUMNS, lines)
    offered = [(i, dataclasses.replace(s, record="pull")) for i, s in enumerate(shops, 1) if s.confirm and not s.record]
    records = [nested(i, s) for i, s in matched(shops, "frame", "pull") + offered]
    write_parquet(cfg.parquet, records, FLAT)
    write_parquet(inputs.frame, [nested(i, s) for i, s in matched(shops, "frame")])
    write_licences(inputs, [nested(i, s) for i, s in matched(shops, "frame", "pull")])
    write_csv(cfg.auto_csv, ["hand_row_id", "overture_id"], [{"hand_row_id": i, "overture_id": record_id(i)}
              for i, s in matched(shops, "frame", "pull") if not s.confirm and not s.twin])
    write_csv(cfg.review_csv, ["hand_row_id", "overture_id"], [{"hand_row_id": i, "overture_id": record_id(i)} for i in cfg.confirm_rows])
    write_csv(inputs.owners_csv, OWNER_COLUMNS, [owner_row(i, s) for i, s in enumerate(shops, 1) if s.owner is not None])
    sheet = os.path.join(cfg.folder, mc.RECORDS_FILE)
    mc.write_records(cfg, sheet)
    fill(sheet, mc.RECORDS_SHEET, {i: {mc.ANSWER: "yes" if shops[i - 1].record else "no"} for i in (*cfg.confirm_rows, twin)})
    if labels is None:
        freeze(cfg, "0" * 64)
    else:
        write_label_sheet(cfg, labels)
    return World(folder, shops, inputs)


def fill(path, title, by_row):
    """by_row: {hand row: {column: value}}, on every line of that hand row."""
    wb = openpyxl.load_workbook(path)
    ws = wb[title]
    col = {c.value: c.column for c in ws[1]}
    for line in ws.iter_rows(min_row=2):
        for k, v in by_row.get(line[0].value, {}).items():
            ws.cell(row=line[0].row, column=col[k]).value = v
    wb.save(path)
    wb.close()


def freeze(cfg, labels_sha=None):
    path = os.path.join(cfg.folder, mc.FREEZE_FILE)
    records, labels = (os.path.join(cfg.folder, f) for f in (mc.RECORDS_FILE, mc.LABELS_FILE))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"frozen_at: 2026-12-30T05:00:00\nrecords_sha256: {mc.ec.file_sha256(records)}\n"
                f"labels_sha256: {labels_sha or mc.ec.file_sha256(labels)}\nrows: {cfg.shops}\n")


def write_label_sheet(cfg, labels):
    path = os.path.join(cfg.folder, mc.LABELS_FILE)
    _, chosen = mc.read_records(cfg, os.path.join(cfg.folder, mc.RECORDS_FILE))
    rows = mc.write_labels(cfg, path, chosen)
    fill(path, mc.LABELS_SHEET, {r[0]: {"website check": mc.NO_WEBSITE if r[4] == mc.NO_WEBSITE else "this shop",
                                        "instagram opened": "yes", "date checked": "2026-12-28", **labels[r[0]]} for r in rows})
    problems, _ = mc.read_labels(cfg, path, chosen)
    if problems:
        raise ValueError(f"fixture label sheet: {dict(problems)}")
    freeze(cfg)


# ------------------------------------------------------------------------------- websites, mail servers and Hunter

class Web:
    """One website per hand row. pages: {row: {path: html | (status, html) | "-> url" (a redirect) | exception}}."""

    def __init__(self, pages):
        self.pages, self.asked = {f"{word(r)}.com": p for r, p in pages.items()}, []

    def __call__(self, url, timeout):
        self.asked.append(url)
        host, _, path = url.split("://", 1)[1].partition("/")
        page = self.pages.get(host, {}).get("/" + path, (404, ""))
        if isinstance(page, Exception):
            raise page
        if isinstance(page, str) and page.startswith("-> "):
            return page_fetch.RawResponse(302, url, b"", None, page[3:])
        status, body = page if isinstance(page, tuple) else (200, page)
        if status is None:
            return page_fetch.RawResponse(None, url, b"", "timeout")
        return page_fetch.RawResponse(status, url, body.encode(), None)


def page(row, *lines, title=None, call=None):
    body = "".join(x if x.startswith("<") else f"<p>{x}</p>" for x in (*lines, f"Call {call or phone(row)}"))
    return fill_in(f"<html><head><title>{title or name(row)}</title></head><body>{body}</body></html>", row)


def hunter_answer(status="valid", http=200, used="0.5", drop=(), **data):
    d = {"status": status, "score": 90, "webmail": False, "smtp_check": True, "block": False, "accept_all": False, "disposable": False,
         "gibberish": False, "regexp": True, "mx_records": True, "smtp_server": True, "verification": {"date": "2026-12-28"}, **data}
    for k in drop:
        del d[k]
    return hunter_verify.HttpAnswer(http, {"X-Credits-Used": used}, json.dumps({"data": d}).encode())


@dataclass
class Hunter:
    """answers: {address: hunter_answer(...) | exception}; any other address is valid."""
    answers: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)

    def __call__(self, address, key, timeout):
        self.calls.append(address)
        a = self.answers.get(address, hunter_answer())
        if isinstance(a, BaseException):
            raise a
        return a


def contact_options(web, today, mail=None):
    """The test hooks of e2e_run.py --contact live."""
    return {"transport": web, "today": today, "resolve": lambda h, p, *a, **k: [(2, 1, 6, "", ("93.184.216.34", p or 0))],
            "make_mail": lambda: lambda domain: (mail or {}).get(domain, "yes")}


# --------------------------------------------------------------------------------------------- the planted cases

INFO, BOOKING, GMAIL = "info@{d}", "booking@{d}", "{w}@gmail.com"
LISTING = "listing"
OWNER = ("Orlin", "Zaspeth", "")


def found(*emails, place=mc.ON_FILE, more=None):
    """The label cells of "email found". An email is an address, or (address, tag, place)."""
    cells = {"outcome": mc.FOUND, "more emails": more}
    for n, e in enumerate(emails, 1):
        address, tag, where = e if isinstance(e, tuple) else (e, "shop", place)
        cells |= {f"email {n}": address, f"tag {n}": tag, f"place {n}": where, f"link {n}": "https://zqlink.com/"}
    return cells


def none_public(instagram="yes"):
    return {"outcome": mc.NONE_PUBLIC, "instagram opened": instagram}


NOT_DETERMINED = {"outcome": mc.NOT_DETERMINED, "notes": "zq"}


@dataclass(frozen=True)
class Lines:
    """Lines of a page, inside a {path: answer}."""
    lines: tuple


@dataclass(frozen=True)
class Case:
    """One planted shop and what the scorer must say about it. Addresses may hold {d} and {w}."""
    what: str
    label: dict
    outcome: str                                  # rows.csv
    lines: tuple | dict = ("Walk in",)            # of its home page; or {path: answer}, as Web takes it
    shop: Shop = Shop()
    hunter: dict = field(default_factory=dict)    # {address: answer}
    mail: str = "yes"                             # what the lookup says about its own domain
    expect: dict = field(default_factory=dict)    # other columns of rows.csv


BRAND, CLOSED, FAILS = Shop(brand="Zqbrand"), Shop(closed=True), {"/": RuntimeError("zq")}
IN_OVERTURE, SAME = Shop(emails=(GMAIL,)), Shop(emails=(INFO,))
READY = {"email_ready": "yes"}
NOT_READY = {"email_ready": "no"}
HIDDEN = '<a href="/cdn-cgi/l/email-protection" class="__cf_email__" data-cfemail="543d3a323b">[email&#160;protected]</a>'
STRUCTURED = '<script type="application/ld+json">{"@type": "BarberShop", "email": "info@{d}"}</script>'


def _seen(day):
    return hunter_answer(verification={"date": day})


def _answers(label, address, answer, **expect):
    """A case on what one Hunter answer makes of the only address of a site."""
    return Case(label, found(address), "correct", (address,), hunter={address: answer}, expect=expect)


CASES = (
    # D9: every cell of the outcome table, for each source
    Case("site only, correct", found(INFO), "correct", (INFO,), Shop(twin=True), expect={
        "source": "site", "tag": "shop", "tag_agrees": "yes", "dg2": "yes", "candidates": "delivered", "verifier": "valid", **READY}),
    Case("site only, the label has another address", found(BOOKING), "wrong", (INFO,), Shop("pull"),
         expect={"source": "site", "dg2": "no", "tag_agrees": ""}),
    Case("site only, none public", none_public(), "wrong", (INFO,), Shop(None), expect={"source": "site", "dg2": ""}),
    Case("site only, not determined", NOT_DETERMINED, "left_out", (INFO,), Shop(n8n=True), expect={"source": "site"}),
    Case("both the same, correct", found(INFO), "correct", (INFO,), SAME, expect={
        "source": "both", "conflict": "no", "dg2": "yes", **READY}),
    Case("both the same, the label has another address", found(BOOKING), "wrong", (INFO,), SAME, expect={"source": "both"}),
    Case("both the same, none public", none_public(), "wrong", (INFO,), SAME, expect={"source": "both"}),
    Case("both the same, not determined", NOT_DETERMINED, "left_out", (INFO,), SAME, expect={"source": "both"}),
    Case("Overture only, correct", found(GMAIL, place=LISTING), "correct", shop=Shop("pull", emails=(GMAIL,), website=None),
         expect={"source": "overture", "dg2": "", "site": "none", **READY}),
    Case("Overture only, the label has another address", found(BOOKING, place=LISTING), "wrong",
         shop=Shop(emails=(GMAIL,), n8n=True), expect={"source": "overture"}),
    Case("Overture only, none public", none_public(), "wrong", shop=IN_OVERTURE, expect={"source": "overture"}),
    Case("Overture only, not determined", NOT_DETERMINED, "left_out", shop=IN_OVERTURE, expect={"source": "overture"}),
    Case("no address, email found", found(INFO, place=LISTING), "miss", expect={"source": "", "tag": "", "dg2": "", **NOT_READY}),
    Case("no address, none public", none_public(), "correct_blank", shop=Shop(None, website=None, hand_website=""),
         expect={"site": "none"}),
    Case("no address, not determined", NOT_DETERMINED, "left_out"),
    Case("skipped for a brand, email found", found(INFO), "miss", (INFO,), BRAND, expect={
        "from": "intake_skip", "dg2": "no", "intake_reasons": "INTAKE_BRAND", "source": ""}),
    Case("skipped as closed, none public", none_public(), "correct_blank", (INFO,), CLOSED, expect={
        "from": "intake_skip", "intake_reasons": "INTAKE_CLOSED"}),
    Case("skipped for a brand, not determined", NOT_DETERMINED, "left_out", (INFO,), BRAND, expect={"from": "intake_skip"}),
    Case("failed, email found", found(INFO), "miss", FAILS, expect={"from": "error", "dg2": "no"}),
    Case("failed, none public", none_public(), "not_credited", FAILS, expect={"from": "error"}),
    Case("failed, not determined", NOT_DETERMINED, "left_out", FAILS, expect={"from": "error"}),
    Case("equal to an address under more emails", found(BOOKING, more="zq@{d}; info@{d}"), "correct", (INFO,), Shop(n8n=True),
         expect={"tag_agrees": "more emails", "dg2": "yes"}),
    Case("upper case and spaces", found("  INFO@{d} "), "correct", ("Info@{d}",)),
    Case("none public, Instagram not opened", none_public("no"), "correct_blank", expect={"instagram_opened": "no"}),
    # D4
    Case("behind a mail link", found(INFO), "correct", ('<a href="mailto:info@{d}">Write to us</a>',), expect=READY),
    Case("in structured data", found(INFO), "correct", (STRUCTURED,), expect=READY),
    Case("hidden from automated readers", found(INFO), "miss", (HIDDEN,), expect={"hidden": "1", "candidates": "", "dg2": "no"}),
    Case("bad syntax", none_public(), "correct_blank", shop=Shop(emails=("info..x@{d}",)), expect={"candidates": "dropped:bad_syntax"}),
    Case("a placeholder", none_public(), "correct_blank", ("youremail@{d}",), expect={"candidates": "dropped:placeholder"}),
    Case("a website builder", none_public(), "correct_blank", ("help@wixpress.com",),
         expect={"candidates": "dropped:designer_or_platform"}),
    Case("no mail server", found(INFO), "miss", (INFO,), mail="no", expect={"candidates": "dropped:no_mail_server", "dg2": "no"}),
    Case("another domain", none_public(), "correct_blank", ("info@zqother.com",), expect={"candidates": "held:other_domain"}),
    Case("the mail-server lookup fails", found(INFO), "miss", (INFO,), mail="failed", expect={"candidates": "held:lookup_failed"}),
    # D5
    Case("site and Overture differ", found(INFO), "correct", (INFO,), IN_OVERTURE, expect={
        "source": "site", "conflict": "yes", "candidates": "delivered|alternate", **NOT_READY}),
    Case("the owner's address goes first", found(INFO, ("zaspeth@{d}", "owner", mc.ON_FILE)), "correct", (INFO, "zaspeth@{d}"),
         Shop(owner=OWNER), expect={"tag": "owner", "tag_agrees": "yes", "candidates": "delivered|alternate"}),
    Case("the shop's own domain goes before webmail", found(INFO), "correct", (GMAIL, INFO), expect={"candidates": "delivered|alternate"}),
    Case("else the first one on the page", found(BOOKING), "correct", (BOOKING, INFO), expect={"candidates": "delivered|alternate"}),
    # D6
    Case("the owner's name beside it", found("cut@{d}"), "correct", ("Orlin Zaspeth, owner: cut@{d}",), Shop(owner=OWNER),
         expect={"tag": "owner", "tag_agrees": "no"}),
    Case("the owner's name is nowhere", found(INFO), "correct", (INFO,), Shop(owner=OWNER), expect={"tag": "shop", "tag_agrees": "yes"}),
    Case("no saved name", found(("zaspeth@{d}", "owner", mc.ON_FILE)), "correct", ("Orlin Zaspeth: zaspeth@{d}",),
         expect={"tag": "shop", "tag_agrees": "no"}),
    # D7
    _answers("accept_all", INFO, hunter_answer("accept_all"), verifier="accept_all", **NOT_READY),
    _answers("unknown", INFO, hunter_answer("unknown"), verifier="unknown", **NOT_READY),
    _answers("a status that is not in the table", INFO, hunter_answer("zqnew"), verifier="other", **NOT_READY),
    _answers("no answer in time", INFO, TimeoutError(), verifier="timeout", **NOT_READY),
    _answers("HTTP 202", INFO, hunter_answer(http=202), verifier="in_progress", **NOT_READY),
    _answers("HTTP 500", INFO, hunter_answer(http=500), verifier="http_500", **NOT_READY),
    _answers("webmail, valid", GMAIL, hunter_answer(webmail=True), verifier="valid", **READY),
    _answers("webmail, status webmail", GMAIL, hunter_answer("webmail", webmail=True), verifier="webmail", **READY),
    _answers("webmail, accept_all", GMAIL, hunter_answer("accept_all"), verifier="accept_all", **NOT_READY),
    _answers("webmail, mailbox check failed", GMAIL, hunter_answer(smtp_check=False), verifier="valid", **NOT_READY),
    _answers("webmail, no mailbox check in the answer", GMAIL, hunter_answer(drop=("smtp_check",)), **NOT_READY),
    _answers("webmail, blocked", GMAIL, hunter_answer("webmail", block=True), **NOT_READY),
    _answers("webmail, no block in the answer", GMAIL, hunter_answer("webmail", drop=("block",)), **NOT_READY),
    _answers("webmail by Hunter's field only", INFO, hunter_answer(webmail=True, smtp_check=False), **NOT_READY),
    Case("invalid, and no other address", found(INFO), "miss", (INFO,), hunter={INFO: hunter_answer("invalid")},
         expect={"candidates": "withheld:invalid", "dg2": "no"}),
    Case("disposable, then the next one", found(BOOKING), "correct", (INFO, BOOKING), hunter={INFO: hunter_answer("disposable")},
         expect={"candidates": "delivered|withheld:disposable", **READY}),
    # D8
    Case("a notice on the page", found(INFO), "correct", (INFO, "Do not add our email address to any mailing list."), expect=NOT_READY),
    _answers("Hunter's own check is 30 days old", INFO, _seen("2026-11-30"), **READY),
    _answers("Hunter's own check is 31 days old", INFO, _seen("2026-11-29"), **NOT_READY),
    # D11: who is in the D-G2 group
    Case("the website is a listed platform", found(GMAIL), "correct", shop=Shop(website="https://booksy.com/{w}", emails=(GMAIL,)),
         expect={"dg2": "out:website", "site": "not_permitted"}),
    Case("the website leads to a listed platform", found(INFO), "miss", {"/": "-> https://www.facebook.com/{w}"},
         expect={"dg2": "out:not_permitted"}),
    Case("robots.txt blocks the home page", found(INFO), "miss", {"/robots.txt": "User-agent: *\nDisallow: /", "/": INFO},
         expect={"dg2": "out:robots"}),
    Case("robots.txt blocks another page only", found(INFO), "correct", {"/robots.txt": "User-agent: *\nDisallow: /zq", "/": Lines((INFO,))},
         expect={"dg2": "yes"}),
    Case("the website does not answer", found(INFO), "miss", {"/": (None, "")}, expect={"dg2": "no"}),
    Case("the website answers with an error", found(INFO), "miss", {"/": (500, "")}, expect={"dg2": "no"}),
    Case("the website needs scripts", found(INFO), "miss", {"/": "<html><body><script>zq()</script></body></html>"}, expect={"dg2": "no"}),
    Case("the website leads to an unlisted domain", found(INFO), "miss", {"/": "-> https://zqother.com/"}, expect={"dg2": "no"}),
    Case("the page does not show the shop", found(INFO), "miss", {"/": "<html><title>Zq</title><body><p>info@{d}</p></body></html>"},
         expect={"dg2": "no", "candidates": ""}),
    Case("the address on the site comes from Overture", found(GMAIL), "correct", shop=IN_OVERTURE,
         expect={"dg2": "no", "source": "overture"}),
    # D13
    Case("claimed, then the next one", found(BOOKING), "correct", (INFO, BOOKING), hunter={INFO: hunter_answer(http=451)},
         expect={"candidates": "delivered|withheld:claimed", **READY}),
    Case("claimed, and no other address", found(INFO), "miss", (INFO,), hunter={INFO: hunter_answer(http=451)},
         expect={"candidates": "withheld:claimed", "verifier": ""}),
    Case("claimed on the site, Overture has another", found(GMAIL, place=LISTING), "correct", (INFO,), IN_OVERTURE,
         {INFO: hunter_answer(http=451)}, expect={"source": "overture", "conflict": "yes", **NOT_READY}),
    # D12: the leads run in key order, so these two are last. The first one's price leaves no room for the second.
    _answers("a call that costs 30 credits", INFO, hunter_answer(used="30"), **READY),
    Case("no credits left", found(INFO), "correct", (INFO,), expect={"verifier": "credit_cap", **NOT_READY}))


def case_world(folder):
    """(World, Web, Hunter, mail answers) of CASES: case n is hand row n."""
    def at(row, value):
        return fill_in(value, row) if isinstance(value, str) else value

    def site(row, lines):
        if isinstance(lines, tuple):
            return {"/": page(row, *lines)}
        return {path: page(row, *a.lines) if isinstance(a, Lines) else at(row, a) for path, a in lines.items()}
    rows = list(enumerate(CASES, 1))
    w = write_world(folder, [c.shop for _, c in rows], {i: {k: at(i, v) for k, v in c.label.items()} for i, c in rows})
    return (w, Web({i: site(i, c.lines) for i, c in rows}),
            Hunter({at(i, a): answer for i, c in rows for a, answer in c.hunter.items()}),
            {f"{word(i)}.com": c.mail for i, c in rows})
