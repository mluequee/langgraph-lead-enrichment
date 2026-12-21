"""Build the Charlotte dev L1/L2 labeling worksheet from sample.json and the e2e database (protocol section 5;
Appendix A2). Console: counts and hashes only.

    python eval/make_e2e_worksheet.py --area charlotte_dev

Source fields only, exactly these columns: lead_key, name, address, phone, website, socials; then the empty hand
columns L1 operating, L1 evidence type, L2 qualified, L2 reason code, L2 undecided test, notes. No system output of
any kind (no intake decision, route, address group, oc_match, run id, score or flag): the query reads an allowlist
of lead_fields rows and leads.place_id, nothing else. A value shows only when its field source is the Overture
record or the shop's own site (option_c_site); a Google-sourced value never does (section 11: Place IDs only).

- name: the stored business_name; with none, "no stored name", followed by the Place ID for a gpl: lead.
- address: the stored address, city, region and postal code, joined with ", " (the non-empty ones).
- socials: every stored social:<platform> value, by platform, joined with " | ".
Rows in draw order (sample.json). Dropdowns on L1 operating, L2 qualified and L2 reason code.

Refuses: an area other than charlotte_dev; an output path that is not inside data/ and git-ignored; an existing
worksheet (never overwritten); a sample.json whose hash or frame hash no longer matches.
Exit codes: 0 written, 2 stop.
"""
import argparse
import datetime
import os
import sqlite3
import sys

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
from e2e_common import e2e_db                     # noqa: E402

ALLOWED_SOURCES = ("overture", "option_c_site")
ADDRESS_FIELDS = ("address", "city", "region", "postal_code")
FIELD_SQL = ("SELECT field, value FROM lead_fields WHERE lead_key = ? AND source IN (?, ?) "
             "AND (field IN ('business_name', 'address', 'city', 'region', 'postal_code', 'phone', 'website') "
             "OR field LIKE 'social:%') ORDER BY field")
LEAD_SQL = "SELECT source, place_id FROM leads WHERE lead_key = ?"

INSTRUCTIONS = [
    ("Charlotte dev sample: L1 and L2 labels", None),
    ("Rules: eval/E2E_PROTOCOL.md section 5 and Appendix A2 are the authority; this is the short version.", None),
    ("", None),
    ("L1 operating", "yes / no / unsure. Is the business open now at the listed address? One piece of proof dated within "
                     "the last 12 months is enough: a Google review; a booking-platform page (such as Booksy, StyleSeat "
                     "or Square Appointments) showing a review or open booking slots; a post on its own site; a social "
                     "post. If its own pages show it moved, the answer is no."),
    ("L1 evidence type", "Required for yes and no: write which kind of evidence decided it. For yes: Google review, "
                         "booking platform, own site post or social post. For no: what showed it closed or moved."),
    ("L2 qualified", "qualified / not qualified / unsure. Go through the four tests below in order. qualified: it passes "
                     "all four. not qualified: it clearly fails one; the first failure gives the reason code. unsure: a "
                     "test cannot be decided from public evidence. Do not guess."),
    ("Test 1: barbershop", "Is it a barbershop? Not a hair salon (a place that also offers women's styling or color is a "
                           "salon), a barber school, a supply store, or a business named after a person called Barber. "
                           "Fails: NOT_BARBERSHOP."),
    ("Test 2: own space", "Does it work from its own space for walk-in or booked customers? The shop may own, lease or "
                          "rent it. A street front, a plaza or strip-center unit (a suite number is fine) and a space "
                          "inside a big-box store all count. A room in a salon-suite building, a home or a vehicle does "
                          "not. Fails: NO_STOREFRONT."),
    ("Test 3: a shop, not a chain", "Is the business a shop, not a single barber (a booth renter, or a 'Name @ Shop' "
                                    "listing)? Its owner may have 1 or 2 locations, and each location is its own lead. "
                                    "An owner with 3 or more locations, a franchise or a national chain is a chain. "
                                    "Fails: NOT_INDEPENDENT."),
    ("Test 4: operating", "Is it open at the listed address now? Same proof as L1. Fails: NOT_OPERATING."),
    ("Two records, one shop", "Two records at one address for one shop: neither counts. not qualified, "
                              "DUPLICATE_ADDRESS."),
    ("L2 reason code", "qualified: leave empty. not qualified: one of NOT_BARBERSHOP, NO_STOREFRONT, NOT_INDEPENDENT, "
                       "NOT_OPERATING, DUPLICATE_ADDRESS. unsure: UNSURE."),
    ("L2 undecided test", "For unsure only: which of the four tests could not be decided from public evidence."),
    ("notes", "Anything else."),
    ("", None),
    ("FREEZE", "When every row is done, run eval/e2e_freeze.py --check, then --freeze. Any later change breaks "
               "the frozen hash."),
]


def source_row(conn, key):
    """The six source cells of one lead (strings; empty string for none)."""
    lead = conn.execute(LEAD_SQL, (key,)).fetchone()
    if lead is None:
        raise KeyError("a sample key is not in the database")
    vals = {}
    socials = []
    for field, value in conn.execute(FIELD_SQL, (key, *ALLOWED_SOURCES)):
        if value is None or str(value).strip() == "":
            continue
        if field.startswith(e2e_db.SOCIAL_PREFIX):
            socials.append(str(value))
        else:
            vals[field] = str(value)
    name = vals.get("business_name")
    if not name:
        name = ec.NO_STORED_NAME
        if key.startswith(e2e_db.OPTION_C_PREFIX) and lead["place_id"]:
            name += " " + lead["place_id"]
    address = ", ".join(vals[f] for f in ADDRESS_FIELDS if vals.get(f))
    return [key, name, address, vals.get("phone", ""), vals.get("website", ""), " | ".join(socials)]


def build(conn, sample, out_path):
    """Write the worksheet. Returns the number of rows. Raises ValueError/KeyError on a refusal."""
    frame_hash = e2e_db.frame_sha256(e2e_db.union_frame_keys(conn, sample["area"]))
    if frame_hash != sample["frame_sha256"]:
        raise ValueError("the database frame no longer matches sample.json's frame hash")
    rows = [source_row(conn, k) for k in sample["keys"]]
    if os.path.exists(out_path):
        raise FileExistsError
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = ec.LABEL_SHEET
    lists = wb.create_sheet("Lists")
    guide = wb.create_sheet("Instructions", 0)

    head_fill, hand_fill = PatternFill("solid", fgColor="DDDDDD"), PatternFill("solid", fgColor="FFF4CC")
    ws.append(ec.WORKSHEET_COLUMNS)
    for j in range(1, len(ec.WORKSHEET_COLUMNS) + 1):
        c = ws.cell(row=1, column=j)
        c.font = Font(bold=True)
        c.fill = hand_fill if j > len(ec.SOURCE_COLUMNS) else head_fill
    for r in rows:
        ws.append(r + [None] * len(ec.HAND_COLUMNS))
    last = len(rows) + 1
    for j, w in enumerate([24, 34, 44, 16, 32, 40, 12, 24, 14, 20, 24, 40], 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
    ws.freeze_panes = "C2"
    for row in ws.iter_rows(min_row=2, max_row=last):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    lists.append(["L1 operating", "L2 qualified", "L2 reason code"])
    for i in range(max(len(ec.L1_VALUES), len(ec.L2_VALUES), len(ec.REASON_CODES))):
        lists.append([ec.L1_VALUES[i] if i < len(ec.L1_VALUES) else None,
                      ec.L2_VALUES[i] if i < len(ec.L2_VALUES) else None,
                      ec.REASON_CODES[i] if i < len(ec.REASON_CODES) else None])

    def add_list(col_name, src_col, n):
        col = openpyxl.utils.get_column_letter(ec.WORKSHEET_COLUMNS.index(col_name) + 1)
        dv = DataValidation(type="list", formula1=f"=Lists!${src_col}$2:${src_col}${n + 1}", allow_blank=True,
                            showErrorMessage=True, errorTitle="Not in the list",
                            error=f"Pick a value from the list ({col_name}).")
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{max(last, 2)}")

    add_list("L1 operating", "A", len(ec.L1_VALUES))
    add_list("L2 qualified", "B", len(ec.L2_VALUES))
    add_list("L2 reason code", "C", len(ec.REASON_CODES))

    for text, detail in INSTRUCTIONS:
        guide.append([text, detail])
    guide["A1"].font = Font(bold=True, size=14)
    guide.column_dimensions["A"].width = 30
    guide.column_dimensions["B"].width = 110
    for row in guide.iter_rows(min_row=3):
        row[0].font = Font(bold=True)
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    guide.append([])
    guide.append(["Built from", f"sample sha256 {sample['sample_sha256'][:16]}..., {len(rows)} leads, seed "
                                f"{sample['seed']}, {datetime.date.today().isoformat()}. Source fields only."])
    wb.save(out_path)
    return len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    ap.add_argument("--db", help="e2e database (default: the area's e2e.db)")
    ap.add_argument("--sample", help="sample.json (default: <area folder>/sample.json)")
    ap.add_argument("--out", help="worksheet path (default: <area folder>/worksheet.xlsx)")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: this script builds the Charlotte dev worksheet only (--area {ec.CHARLOTTE_AREA}).")
        return 2
    try:
        folder = ec.area_folder(a.area)
        out = ec.require_ignored(a.out or os.path.join(folder, ec.WORKSHEET_FILE))
        if os.path.exists(out):
            print("STOP: the worksheet already exists. It may hold labels, so it is never overwritten.")
            return 2
        sample = ec.read_sample(a.sample or os.path.join(folder, ec.SAMPLE_FILE))
        if sample.get("area") != a.area:
            print("STOP: sample.json is for another area.")
            return 2
        conn = ec.open_db_ro(a.db or ec.default_db(a.area))
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            n = build(conn, sample, out)
        finally:
            conn.close()
    except FileExistsError:
        print("STOP: the worksheet already exists. It may hold labels, so it is never overwritten.")
        return 2
    except (KeyError, ValueError, OSError, sqlite3.Error) as e:
        print(f"STOP: {type(e).__name__}: {e}")
        return 2
    print(f"worksheet written: {n} rows   sample sha256 {sample['sample_sha256']}")
    print(f"worksheet file sha256 {ec.file_sha256(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
