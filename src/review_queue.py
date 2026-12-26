"""Phase 3b review queue (protocol eval/E2E_PROTOCOL.md, C21 and C22): one row for each needs_review lead of a graph run, a
sheet to work through by hand, and the reviewer's decisions.

    venv\\Scripts\\python src\\review_queue.py --area charlotte_dev --graph-run-id <id> --export
    venv\\Scripts\\python src\\review_queue.py --area charlotte_dev --graph-run-id <id> --import <sheet.csv> --reviewer <initials>

Rows. e2e_run.py calls write_rows in the transaction that writes graph_results. A row has the tests proven (quote, URL,
retrieval date), the tests missing (a code of MISSING_CODES) and one link to check. A dropped claim is never in it (C21), and
no value whose source is Google (section 11: Place IDs only). An open_not_proven lead has a row only when something else
sends it to needs_review. A run from before schema 3 has no rows, and none are made for it afterwards.

For the reviewer: a closing statement whose claim was dropped (such as "we are now closed", C18) shows only as
"operating: no_quote", like a lead with no statement at all. So check the linked site for closing notices on every lead.

The link: the page read that shows the shop; else the stored website, a booking page included; else a stored social page;
else a map search URL for the stored name and address, or for the Place ID when nothing else is stored. It is only built.
Nothing here requests a page.

--export writes <area folder>/review_queue/<graph run id>.csv, one line per row, with empty decision cells. It refuses a path
outside data/ or one that git check-ignore does not confirm, and it never overwrites a sheet: the sheet may hold decisions.

--import reads the lines with a decision. One bad line and nothing is stored. The cells:
    decision       qualified, not_qualified or cannot_tell
    reason_code    for not_qualified only: one of the five Appendix A codes
    evidence_type  a code of EVIDENCE_TYPES, never the evidence itself; not needed for cannot_tell
    evidence_date  YYYY-MM-DD, or M/D/YYYY as Excel saves it; not in the future; not needed for cannot_tell
Decisions are appended, never changed; the same one again is not stored twice. They sit in their own table: no
label, system call or score reads it. For any area but DEV_AREAS they are refused until HOLDOUT_RESULT exists.

Neither command migrates a database. Console: counts, codes and line numbers only.
"""
import argparse
import csv
import datetime as _dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import urllib.parse
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                   # run as a script from the repo root
    sys.path.insert(0, HERE)

import e2e_db              # noqa: E402
import paths               # noqa: E402
import source_areas        # noqa: E402
import source_job          # noqa: E402
from lead_state import FAIL_CODES, QUALIFY_TESTS       # noqa: E402
from source_overture import canonical_json             # noqa: E402

EXIT_OK, EXIT_STOP = 0, 2
DEV_AREAS = ("charlotte_dev",)             # any other area is a holdout until its result is recorded
HOLDOUT_RESULT = os.path.join(paths.ROOT, "eval", "E2E_HOLDOUT_RESULT.md")
SHEET_DIR = "review_queue"
RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
REVIEWER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")

# The rules' own notes for an undecided test (qualify_rules), then the codes of a test with no result to show.
MISSING_CODES = ("no_quote", "no_site_read", "no_shop_quote", "single_barber_and_shop", "count_is_a_ranking",
                 "other_page_lists_locations", "locations_not_countable", "page_not_read",
                 "quote_undecided", "failed", "qualify_error", "qualify_timeout", "not_run")
DECISIONS = ("qualified", "not_qualified", "cannot_tell")
EVIDENCE_TYPES = ("google_review", "booking_platform", "own_site", "social_post", "phone_call", "visit", "other")
DECISION_COLUMNS = ("decision", "reason_code", "evidence_type", "evidence_date")
COLUMNS = ("lead_key", "name", "address", "reason_codes", "proven", "missing", "link", "link_kind", *DECISION_COLUMNS)
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")       # a spreadsheet would run such a cell


class Refused(ValueError):
    """The command stops and nothing is written. The text holds counts and codes only."""


# ------------------------------------------------------------------------------------------------- the rows

def _missing_code(test, stage):
    if not test:
        return {"error": "qualify_error", "timeout": "qualify_timeout"}.get(stage, "not_run")
    if test.get("result") == "fail":
        return "failed"
    return "quote_undecided" if test.get("note") == "quote" else test.get("note")


def _stored(f):
    """The value of a stored field, unless Google is its source."""
    f = f or {}
    return f.get("value") if f.get("source") != "google_place_id" else None


def _web_url(value):
    """An http(s) address, or None. A stored address with no scheme gets one, as page_fetch does."""
    value = (value or "").strip()
    if re.match(r"https?://", value, re.I):
        return value
    return "http://" + value if value and not re.match(r"[a-z][a-z0-9+-]*:(?!\d)", value, re.I) else None


def _address(field):
    """The stored name and address parts that are there. field: name -> stored field."""
    return [v for v in (_stored(field(n)) for n in ("address", "city", "region", "postal_code")) if v]


def pick_link(state) -> tuple[str | None, str]:
    """(the one link to check, its kind)."""
    for r in (state.get("qualify") or {}).get("reads") or []:
        if r.get("matches_lead"):
            return r.get("final_url") or r["url"], "shop_page"
    if url := _web_url(_stored(state.get("website"))):
        return url, "website"
    for _, f in sorted((state.get("socials") or {}).items()):
        if url := _web_url(_stored(f)):
            return url, "social"
    name, address = _stored(state.get("business_name")), _address(state.get)
    if name or _stored(state.get("address")):
        query = {"query": ", ".join([name] * bool(name) + address)}
    elif state.get("place_id"):
        query = {"query": state["place_id"], "query_place_id": state["place_id"]}
    else:
        return None, "none"
    return "https://www.google.com/maps/search/?api=1&" + urllib.parse.urlencode(query), "map_search"


def build_row(state) -> dict:
    """The queue row of one final lead state."""
    q = state.get("qualify") or {}
    proven, missing = [], []
    for t in QUALIFY_TESTS:
        r = (q.get("tests") or {}).get(t) or {}
        quotes = [e for e in q.get("evidence") or [] if e.get("test") == t]
        if r.get("result") == "pass" and quotes:
            proven += [{"test": t, "quote": e["quote"], "url": e["url"], "date": e["retrieved_at"]} for e in quotes]
        else:
            missing.append({"test": t, "code": _missing_code(r, (state.get("stage_status") or {}).get("qualify"))})
    link, kind = pick_link(state)
    return {"lead_key": state["lead_key"], "reason_codes": list(state.get("reason_codes") or []), "proven": proven,
            "missing": missing, "link": link, "link_kind": kind}


def write_rows(conn, graph_run_id, states, now=None) -> int:
    """One row for every lead whose route is needs_review. Call inside the transaction that writes graph_results."""
    rows = [build_row(s) for s in states if s.get("route") == "needs_review"]
    conn.executemany(
        "INSERT INTO review_queue(graph_run_id, lead_key, reason_codes_json, proven_json, missing_json, link, link_kind, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(graph_run_id, r["lead_key"], *(canonical_json(r[k]) for k in ("reason_codes", "proven", "missing")), r["link"],
          r["link_kind"], now or e2e_db.now_utc()) for r in rows])
    return len(rows)


# ------------------------------------------------------------------------------------------------ the sheet

def _cell(text):
    text = text or ""
    return "'" + text if text.startswith(FORMULA_START) else text


def sheet_line(conn, row) -> dict:
    fields = {f["field"]: f for f in e2e_db.field_rows(conn, row["lead_key"])}
    line = {"lead_key": row["lead_key"], "name": _stored(fields.get("business_name")), "address": ", ".join(_address(fields.get)),
            "reason_codes": ", ".join(json.loads(row["reason_codes_json"])),
            "proven": "\n".join(f'{p["test"]}: "{p["quote"]}" ({p["url"]}, {p["date"]})' for p in json.loads(row["proven_json"])),
            "missing": "\n".join(f'{x["test"]}: {x["code"]}' for x in json.loads(row["missing_json"])),
            "link": row["link"], "link_kind": row["link_kind"]}
    return {k: _cell(v) for k, v in line.items()}


def _require_ignored(path, root):
    """Stop unless path is inside <root>/data/ and git confirms that it is ignored (protocol section 11)."""
    try:
        paths.resolve_data_dir(os.path.dirname(path), root)
    except ValueError:
        raise Refused("the sheet must be inside the repo's data/ folder.") from None
    git = subprocess.run(["git", "-C", root, "check-ignore", "-q", "--", path], capture_output=True)
    if git.returncode != 0:
        raise Refused("git does not confirm that the sheet's path is ignored.")


def export_sheet(conn, graph_run_id, path, root=paths.ROOT) -> int:
    """The review sheet of a run, in a new file that git ignores."""
    path = os.path.realpath(path)
    _require_ignored(path, root)
    rows = conn.execute("SELECT * FROM review_queue WHERE graph_run_id = ? ORDER BY lead_key", (graph_run_id,)).fetchall()
    if not rows:
        raise Refused("this graph run has no queue row.")
    lines = [sheet_line(conn, r) for r in rows]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8-sig", newline="") as fh:       # the mark makes Excel read UTF-8
            w = csv.DictWriter(fh, COLUMNS)
            w.writeheader()
            w.writerows(lines)
    except FileExistsError:
        raise Refused("the sheet already exists. It may hold decisions, so it is never overwritten.") from None
    return len(lines)


# -------------------------------------------------------------------------------------------- the decisions

def _date(text):
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    try:
        return _dt.date(int(m[3]), int(m[1]), int(m[2])) if m else _dt.date.fromisoformat(text)
    except ValueError:
        return None


def _check_line(cells, today):
    """((decision, reason_code, evidence_type, evidence_date), None), or (None, the column that is wrong)."""
    decision, reason, kind, date = cells
    decision, reason, kind = decision.lower(), reason.upper(), kind.lower()
    if decision not in DECISIONS:
        return None, "decision"
    if reason not in (FAIL_CODES if decision == "not_qualified" else ("",)):
        return None, "reason_code"
    optional = ("",) if decision == "cannot_tell" else ()
    if kind not in (*EVIDENCE_TYPES, *optional):
        return None, "evidence_type"
    day = _date(date)
    if date not in optional and (day is None or day > today):
        return None, "evidence_date"
    return (decision, reason or None, kind or None, day.isoformat() if day else None), None


def read_decisions(path, queued, today) -> dict:
    """{lead_key: (decision, reason_code, evidence_type, evidence_date)} of the lines that have one. queued: the run's keys."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            if not {"lead_key", *DECISION_COLUMNS} <= set(reader.fieldnames or ()):
                raise Refused("the file does not have the columns of the review sheet.")
            lines = list(reader)
    except (OSError, csv.Error):
        raise Refused("the sheet could not be read.") from None
    found, errors = {}, []
    for number, line in enumerate(lines, 1):
        cells = [(line[c] or "").strip() for c in DECISION_COLUMNS]
        if not any(cells):
            continue
        key = (line["lead_key"] or "").strip()
        values, wrong = _check_line(cells, today)
        wrong = "not_in_queue" if key not in queued else "repeated" if key in found else wrong
        if wrong:
            errors.append((number, wrong))
        else:
            found[key] = values
    if errors:
        raise Refused("wrong lines: " + "   ".join(f"{c} {n}" for c, n in sorted(Counter(c for _, c in errors).items()))
                      + "   (sheet lines, without the header: " + ", ".join(str(n) for n, _ in errors) + ").")
    return found


def store_decisions(conn, graph_run_id, decisions, area_name, reviewer, result_path=HOLDOUT_RESULT, now=None) -> dict:
    """Append the decisions, all or none. Refused for a holdout area, by its name or by a lead's own area, until the
    holdout result file exists (C22)."""
    counts = {"stored": 0, "unchanged": 0}
    with e2e_db.transaction(conn):
        areas = {area_name}
        for key in decisions:
            row = conn.execute("SELECT area FROM leads WHERE lead_key = ?", (key,)).fetchone()
            areas.add(row[0] if row else None)
        if areas - set(DEV_AREAS) and not os.path.isfile(result_path):
            raise Refused("no decision for a holdout area before its result is recorded in eval/E2E_HOLDOUT_RESULT.md (C22).")
        for key, decision in decisions.items():
            values = (*decision, reviewer)
            last = conn.execute("SELECT decision, reason_code, evidence_type, evidence_date, reviewer FROM review_decisions "
                                "WHERE graph_run_id = ? AND lead_key = ? ORDER BY id DESC LIMIT 1", (graph_run_id, key)).fetchone()
            if last is not None and tuple(last) == values:
                counts["unchanged"] += 1
                continue
            conn.execute("INSERT INTO review_decisions(graph_run_id, lead_key, decision, reason_code, evidence_type, "
                         "evidence_date, reviewer, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (graph_run_id, key, *values, now or e2e_db.now_utc()))
            counts["stored"] += 1
    return counts


# ------------------------------------------------------------------------------------------------- commands

def _open(path):
    """The area database at this code's schema version. Never created, never migrated."""
    if not os.path.isfile(path):
        raise Refused("no e2e database for this area.")
    conn = e2e_db.connect(path)
    version = e2e_db.schema_version(conn)
    if version != e2e_db.SCHEMA_VERSION:
        conn.close()
        raise Refused(f"the database has schema version {version}; this needs {e2e_db.SCHEMA_VERSION}.")
    return conn


def _run(args, data_dir, result_path, today):
    try:
        area = source_areas.get_area(args.area)
    except KeyError as e:
        raise Refused(str(e)) from None
    if not RUN_ID_RE.fullmatch(args.graph_run_id):
        raise Refused("--graph-run-id may hold letters, digits, '.', '_' and '-' only.")
    if args.sheet and not REVIEWER_RE.fullmatch(args.reviewer or ""):
        raise Refused("--import needs --reviewer: letters, digits, spaces, '.', '_' and '-', up to 40 characters.")
    folder = source_job.area_data_dir(area, data_dir)
    conn = _open(source_job.db_path(folder))
    try:
        if args.export:
            n = export_sheet(conn, args.graph_run_id, os.path.join(folder, SHEET_DIR, f"{args.graph_run_id}.csv"))
            print(f"review sheet written: rows {n}")
            return
        queued = {r[0] for r in conn.execute("SELECT lead_key FROM review_queue WHERE graph_run_id = ?", (args.graph_run_id,))}
        found = read_decisions(args.sheet, queued, today or _dt.date.today())
        n = store_decisions(conn, args.graph_run_id, found, area.name, args.reviewer, result_path)
        print(f"review decisions: stored {n['stored']}   unchanged {n['unchanged']}   queue rows with no decision in the sheet "
              f"{len(queued) - len(found)}")
    finally:
        conn.close()


def main(argv=None, data_dir=None, result_path=HOLDOUT_RESULT, today=None) -> int:
    """CLI entry. The other arguments are test hooks (the CLI has none of them)."""
    p = argparse.ArgumentParser(description="Review queue of a graph run: export the sheet, import decisions (counts only).")
    p.add_argument("--area", required=True)
    p.add_argument("--graph-run-id", dest="graph_run_id", required=True)
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--export", action="store_true", help="write the review sheet to the area's data folder")
    what.add_argument("--import", dest="sheet", metavar="SHEET", help="store the decisions of a filled sheet")
    p.add_argument("--reviewer", help="initials, required with --import")
    try:
        _run(p.parse_args(argv), data_dir, result_path, today)
    except Refused as e:
        print(f"STOP: {e} Nothing was written.")
        return EXIT_STOP
    except (sqlite3.Error, OSError) as e:
        print(f"STOP: {type(e).__name__}. Nothing was stored.")
        return EXIT_STOP
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
