"""Score one run on the contact dev set, the Charlotte 55, against the frozen label sheet (protocol Appendix D, D9 to D11 and
D13; sections 6, 8 and 11). Offline and read-only: no request, no model call, and the database is never changed.

    python eval/score_e2e_contact.py --area charlotte_dev --graph-run <id>
    python eval/score_e2e_contact.py --area charlotte_dev --check-websites

Scoring, each step a hard stop (exit 2) before the next one starts: the output folder must be new; both sheets are hashed and
compared with FREEZE.txt before any row is read; contact55.db has the current schema; both sheets have no problem; every lead's
website is the label sheet's website on file; the run's rows are exactly the shops of the hand list; no row is a stub's; every
row holds a contact result, an intake skip or a recorded error.

One shop (D9), addresses compared in lower case and trimmed:
                         email found         none public       not determined
  address delivered      correct or wrong    wrong             left out, counted
  none delivered         miss                correct blank     left out, counted
  skipped by intake      miss                correct blank     left out, counted     (own line)
  failed with an error   miss                not credited      left out, counted     (own line)

Gates (D11), exit 0 when all pass, else 1:
  D-G1  precision of delivered addresses >= 90%, with at least 10 of them scored
  D-G2  of the shops with an address labeled on their website on file, which C1 allows to be read: >= 50% have a correct address
        delivered from the site. Left out: a website C1 does not read, one that leads to a listed platform, and one whose home
        page robots.txt blocks (a robots.txt that answers with a server error blocks as well). The figure with the robots.txt
        shops counted in is shown beside it. No shop left: not computed, which is not a pass.
  D-G3  0 failures of e2e_db.contact_evidence_check over the run
  D-G4  0 addresses stored as email-ready that break D8. D8 is decided here again, from the stored fields and as of the run's
        day (d8_ready); the stored flag is what is tested.
  D-G5  by test: eval/test_score_e2e_contact.py

--check-websites compares each lead's website with the website on file, after the same hash check. Of the label sheet it keeps the
row number and that one column. Prints counts, writes nothing. Exit 0 when all are equal, else 1.

Row-level output (git-ignored): <area folder>/score_contact/<graph run id>/ rows.csv and summary.json: hand row, lead key, codes and
counts. No address and no name, there or on the console. The old pipeline's shops (D10) are a yes or no per hand row, made here
and nowhere else; its addresses are not kept.
"""
import argparse
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import sys
from collections import Counter

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402  (puts src/ on the path)
from e2e_common import e2e_db                     # noqa: E402
from e2e_freeze import read_freeze                # noqa: E402
import hunter_verify                              # noqa: E402
import lead_state                                 # noqa: E402
import make_contact_sheets as mc                  # noqa: E402
import page_fetch                                 # noqa: E402
import source_match                               # noqa: E402
from contact_rules import WEBMAIL_DOMAINS         # noqa: E402  (the list only)
from score_e2e_qualify import counted, fixed, open_ro             # noqa: E402
from score_e2e_source_intake import RUN_ID_RE, Stop, rate         # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_STOP = 0, 1, 2
DATABASE, SCORE_DIR = "contact55.db", "score_contact"
N8N_SHOPS = 15                                    # D10
CHECK_DAYS = 30                                   # D8
RAN = ("intake", "qualify", "owner", "contact")
OUTCOMES = ("correct", "wrong", "miss", "correct_blank", "not_credited", "left_out")
SOURCES = {"site": "site only", "both": "both the same", "overture": "Overture only"}
QUALIFY = "any result that depends on qualify: Q-G1 FAIL, Q-G2 FAIL (C23)"

# The fixed codes src/ stores. Anything else is printed and written as <other>, so no stored text can get out.
STATUSES = ("delivered", "alternate", "withheld", "held", "dropped")
REASONS = ("invalid", "disposable", "claimed", "other_domain", "lookup_failed", "bad_syntax", "placeholder", "designer_or_platform",
           "no_mail_server")
CHECKS = (*sorted(hunter_verify.STATUSES), "other", "in_progress", "timeout", "connection", "bad_answer", "other_address", "answer_lost",
          "credit_cap", "no_time", "claimed", "not_asked")
SITES = ("own", "none", "not_permitted")


# ------------------------------------------------------------------------------------------------------- the gates

def dg1(correct, wrong) -> bool:
    n = correct + wrong
    return n >= 10 and 10 * correct >= 9 * n


def dg2(correct, n) -> bool | None:
    return 2 * correct >= n if n else None


def overture_holds(correct, n) -> bool:
    """D11: later runs hold Overture-only addresses for review."""
    return n < 5 or 10 * correct < 8 * n


# ----------------------------------------------------------------------------------------- D8, decided a second time

def delivered_candidate(contact):
    """The stored candidate of the delivered address, or None. Stops when the two do not say the same."""
    found = [c for c in contact["candidates"] if c["status"] == "delivered"]
    if [c["address"] for c in found] != ([] if contact["delivered"] is None else [contact["delivered"]]):
        raise Stop("a stored contact result does not hold its delivered address as its one delivered candidate.")
    return found[0] if found else None


def _shown(find, address):
    """Section 6, for one place where the address was found."""
    return (find["published"] or "").strip().lower() == address and e2e_db.field_evidence_ok(
        {"value": find["published"], "source_url": find["url"], "retrieved_at": find["retrieved_at"], "source_text": find["source_text"]})


def in_conflict(contact):
    """D5: the site and Overture both give an address, and the delivered one is not given by both. A withheld or held one still
    counts as given, a claimed one (no address stored) too; a dropped one does not."""
    given = [c for c in contact["candidates"] if c["status"] != "dropped"]
    if any(c["status"] == "delivered" and {"site", "overture"} <= set(c["sources"]) for c in given):
        return False
    return {"site", "overture"} <= {s for c in given for s in c["sources"]}


def passes_check(address, check):
    """The D7 table's "passes the verifier"."""
    if not check or check["outcome"] != "answered":
        return False
    webmail = (check["status"] == "webmail" or check["webmail"] is True
               or source_match.registered_domain(address.rpartition("@")[2]) in WEBMAIL_DOMAINS)
    if webmail:
        return check["status"] in ("valid", "webmail") and check["smtp_check"] is True and check["block"] is False
    return check["status"] == "valid"


def d8_ready(contact) -> bool:
    """D8 from the stored fields, as of the day of the run."""
    c = delivered_candidate(contact)
    if c is None or not c["finds"] or not all(_shown(f, c["address"]) for f in c["finds"]) or in_conflict(contact):
        return False
    if any(f["source"] == "site" and f["notice"] is not False for f in c["finds"]) or not passes_check(c["address"], c["verifier"]):
        return False
    days = [_dt.date.fromisoformat(d) for d in (c["verifier"]["checked_on"], c["verifier"]["verified_on"]) if d]
    return bool(days) and 0 <= (_dt.date.fromisoformat(contact["run_day"]) - min(days)).days <= CHECK_DAYS


# -------------------------------------------------------------------------------------------------------- one shop

def label_of(line):
    """One line of the label sheet: {outcome, website, instagram, emails: {address: (tag, place)}}; tag None for more emails."""
    def cell(k):
        return mc._s(line[k])
    emails = {cell(f"email {n}").lower(): (cell(f"tag {n}"), cell(f"place {n}")) for n in mc.SLOTS if cell(f"email {n}")}
    emails.update({e.strip().lower(): (None, "") for e in cell("more emails").split(";") if e.strip()})
    return {"outcome": cell("outcome"), "website": cell(mc.ON_FILE), "instagram": cell("instagram opened"), "emails": emails}


def origin(row):
    """"result", "intake_skip" or "error". Stops on a row that holds no answer of a live run."""
    stages = row["stage_status"] or {}
    if stages.get("contact") == "placeholder":
        raise Stop("a lead's contact stage is a placeholder: this is a stub run.")
    if row["contact"] is not None:
        return "result"
    if (row["intake"] or {}).get("decision") == "skip":
        return "intake_skip"
    if any(stages.get(s) in ("error", "timeout") for s in RAN):
        return "error"
    raise Stop("a lead has neither a contact result, an intake skip nor a recorded error.")


def outcome_of(label, where, address):
    if label["outcome"] == mc.NOT_DETERMINED:
        return "left_out"
    if address is not None:
        return "correct" if address.strip().lower() in label["emails"] else "wrong"
    if label["outcome"] == mc.FOUND:
        return "miss"
    return "not_credited" if where == "error" else "correct_blank"


def dg2_code(label, contact, correct_from_site):
    """"" when no address is labeled on the website on file, "out:<why>" when the shop is left out, else "yes" or "no"."""
    if all(place != mc.ON_FILE for _, place in label["emails"].values()):
        return ""
    if not page_fetch.is_own_site(label["website"]):
        return "out:website"
    if contact and contact["site"] == "not_permitted":
        return "out:not_permitted"
    if contact and any(r["kind"] == "home" and r["detail"] == "robots" for r in contact["reads"]):
        return "out:robots"
    return "yes" if correct_from_site else "no"


def score_shop(label, row) -> dict:
    """The codes of one shop: the columns of rows.csv after row and lead_key."""
    where, contact = origin(row), row["contact"]
    if contact and not contact.get("run_day"):
        raise Stop("a stored contact result does not hold the day of its run.")
    c = delivered_candidate(contact) if contact else None
    outcome = outcome_of(label, where, c and c["address"])
    given = {f["source"] for f in c["finds"]} if c else set()
    tag = label["emails"][c["address"].strip().lower()][0] if outcome == "correct" else None
    check = c and c["verifier"]
    return {
        "label": label["outcome"], "outcome": outcome, "from": where,
        "source": "both" if len(given) == 2 else next(iter(given), "") if c else "",
        "tag": fixed(c["tag"], mc.TAGS) if c else "",
        "tag_agrees": "" if outcome != "correct" else "more emails" if tag is None else "yes" if tag == c["tag"] else "no",
        "email_ready": "yes" if contact and contact["email_ready"] is True else "no",
        "d8": "yes" if contact and d8_ready(contact) else "no",
        "conflict": "yes" if contact and contact["conflict"] else "no",
        "verifier": "" if not c else "not_asked" if not check else
                    fixed(check["status"] if check["outcome"] == "answered" else check["outcome"], CHECKS),
        "candidates": "|".join(fixed(x["status"], STATUSES) + (f":{fixed(x['reason'], REASONS)}" if x["reason"] else "")
                               for x in (contact or {}).get("candidates", [])),
        "site": fixed(contact["site"], SITES) if contact else "",
        "dg2": dg2_code(label, contact, outcome == "correct" and "site" in given),
        "hidden": contact["hidden_emails"] if contact else 0,
        "instagram_opened": label["instagram"],
        "intake_reasons": "|".join(fixed(r, lead_state.INTAKE_REASONS) for r in (row["intake"] or {}).get("reasons") or []),
        "error_stage": next((s for s in RAN if (row["stage_status"] or {}).get(s) in ("error", "timeout")), "") if where == "error" else ""}


# ----------------------------------------------------------------------------------------------------- all the shops

def summarize(rows, n8n, evidence_failures) -> dict:
    """Every number of the report. rows: {hand row: score_shop's dict}; n8n: the hand rows of the old pipeline's shops."""
    def outcomes(members):
        n = Counter(r["outcome"] for r in members)
        return {k: n[k] for k in OUTCOMES if n[k]}

    def precision(keep=lambda r: True):
        n = Counter(r["outcome"] for r in rows.values() if keep(r))
        return [n["correct"], n["correct"] + n["wrong"]]
    rs = list(rows.values())
    total, by_label, agrees = outcomes(rs), Counter(r["label"] for r in rs), Counter(r["tag_agrees"] for r in rs)
    group = Counter(r["dg2"] for r in rs)
    correct, wrong = precision()[0], total.get("wrong", 0)
    in_group = group["yes"] + group["no"]
    wrong_true = sum(r["email_ready"] == "yes" and r["d8"] == "no" for r in rs)
    reasons = {s: Counter() for s in ("withheld", "held", "dropped")}
    for r in rs:
        for status, _, reason in (x.partition(":") for x in r["candidates"].split("|")):
            if status in reasons:
                reasons[status][reason] += 1
    return {
        "shops": len(rs), "labels": {k: by_label[k] for k in mc.OUTCOMES}, "outcomes": total,
        "precision": {"all": precision(), "email_ready": precision(lambda r: r["email_ready"] == "yes"),
                      **{s: precision(lambda r, s=s: r["source"] == s) for s in SOURCES}},
        "coverage": [correct, by_label[mc.FOUND]], "correct_blanks": [total.get("correct_blank", 0), by_label[mc.NONE_PUBLIC]],
        "not_determined": {"shops": by_label[mc.NOT_DETERMINED],
                           "with_address": sum(r["label"] == mc.NOT_DETERMINED and bool(r["source"]) for r in rs)},
        "intake_skip": outcomes(r for r in rs if r["from"] == "intake_skip"),
        "intake_reasons": dict(Counter(x for r in rs if r["from"] == "intake_skip" for x in r["intake_reasons"].split("|") if x)),
        "error": outcomes(r for r in rs if r["from"] == "error"), "errors": dict(Counter(r["error_stage"] for r in rs if r["error_stage"])),
        "tag_agreement": [agrees["yes"], agrees["yes"] + agrees["no"]], "tag_more_emails": agrees["more emails"],
        "verifier": dict(Counter(r["verifier"] for r in rs if r["verifier"])), **{s: dict(n) for s, n in reasons.items()},
        "conflicts": sum(r["conflict"] == "yes" for r in rs), "hidden_emails": sum(r["hidden"] for r in rs),
        "instagram_not_opened": sum(r["label"] == mc.NONE_PUBLIC and r["instagram_opened"] == "no" for r in rs),
        "n8n": {"shops": len(n8n), "outcomes": outcomes(rows[i] for i in n8n)},
        "overture_only_held_later": overture_holds(*precision(lambda r: r["source"] == "overture")),
        "gates": {"D-G1": {"pass": dg1(correct, wrong), "correct": correct, "n": correct + wrong},
                  "D-G2": {"pass": dg2(group["yes"], in_group), "correct": group["yes"], "n": in_group,
                           "left_out": {k[4:]: n for k, n in group.items() if k.startswith("out:")},
                           "with_robots": [group["yes"], in_group + group["out:robots"]]},
                  "D-G3": {"pass": evidence_failures == 0, "failures": evidence_failures},
                  "D-G4": {"pass": wrong_true == 0, "wrong_true": wrong_true,
                           "allowed_but_false": sum(r["email_ready"] == "no" and r["d8"] == "yes" for r in rs)},
                  "D-G5": "by test"}}


# ---------------------------------------------------------------------------------------------------------- inputs

def frozen_sheets(cfg):
    """(bytes of the record sheet, bytes of the label sheet, the freeze file's lines), after both hashes matched. No row is
    read here."""
    path = os.path.join(cfg.folder, mc.FREEZE_FILE)
    if not os.path.isfile(path):
        raise Stop("FREEZE.txt not found.")
    freeze, sheets = read_freeze(path), []
    for name, key in ((mc.RECORDS_FILE, "records_sha256"), (mc.LABELS_FILE, "labels_sha256")):
        with open(os.path.join(cfg.folder, name), "rb") as f:
            sheets.append(f.read())
        if hashlib.sha256(sheets[-1]).hexdigest() != freeze.get(key):
            raise Stop(f"{name} does not match FREEZE.txt. No row was read.")
    return *sheets, freeze


def websites_on_file(sheet):
    """{hand row: website on file} of the label sheet's bytes. No other cell is kept."""
    wb = openpyxl.load_workbook(io.BytesIO(sheet), read_only=True, data_only=True)
    try:
        lines = wb[mc.LABELS_SHEET].iter_rows(values_only=True)
        head = [mc._s(v) for v in next(lines)]
        row, website = head.index("row"), head.index(mc.ON_FILE)
        return {int(line[row]): mc._s(line[website]) for line in lines if mc._s(line[row])}
    finally:
        wb.close()


def compare_websites(conn, on_file):
    """(equal, different, missing) between the leads' websites and the websites on file."""
    held = {r["row"]: (r["value"] or "").strip() or mc.NO_WEBSITE for r in conn.execute(
        "SELECT h.row, f.value FROM hand_rows h LEFT JOIN lead_fields f ON f.lead_key = h.lead_key AND f.field = 'website'")}
    both = held.keys() & on_file.keys()
    equal = sum(held[i] == on_file[i] for i in both)
    return equal, len(both) - equal, len(held.keys() ^ on_file.keys())


def read_run(conn, graph_run_id):
    """{hand row: stored row} of the run, which must be exactly the leads of the set."""
    keys = {r["lead_key"]: r["row"] for r in conn.execute("SELECT row, lead_key FROM hand_rows")}
    rows = {r["lead_key"]: {"lead_key": r["lead_key"], **{k: json.loads(r[k + "_json"] or "null") for k in ("intake", "stage_status", "contact")}}
            for r in conn.execute("SELECT lead_key, intake_json, stage_status_json, contact_json FROM graph_results WHERE graph_run_id = ?",
                                  (graph_run_id,))}
    missing, extra = len(keys.keys() - rows.keys()), len(rows.keys() - keys.keys())
    if missing or extra:
        raise Stop(f"the run's rows are not the leads of the set: missing {missing}   not in the set {extra}.")
    return {keys[k]: rows[k] for k in sorted(rows, key=keys.get)}


def n8n_rows(cfg) -> set[int]:
    """The hand rows whose shop was mailed by the old pipeline: both columns are filled on a line of it. Nothing else of those
    columns leaves this function."""
    with open(cfg.source_csv, encoding="utf-8-sig", newline="") as f:
        mailed = {mc.name_key(r["business_name"]) for r in csv.DictReader(f) if mc._s(r["email"]) and mc._s(r["pitch_sent_date"])}
    return {s["row"] for s in mc.load_shops(cfg) if mc.name_key(s["shop"]) in mailed}


# ---------------------------------------------------------------------------------------------------------- output

def print_report(run_id, s):
    p, g = s["precision"], s["gates"]

    def verdict(k):
        return {True: "PASS", False: "FAIL", None: "not computed"}[g[k]["pass"]]
    print(f"graph run {run_id}   run days {s['run_days']}   both sheets match FREEZE.txt")
    print(f"shops {s['shops']}   labels: " + "   ".join(f"{k} {n}" for k, n in s["labels"].items()))
    print("outcomes: " + counted(s["outcomes"], OUTCOMES))
    print(f"precision, all delivered: {rate(*p['all'])}")
    print(f"precision, email-ready: {rate(*p['email_ready'])}")
    for k, name in SOURCES.items():
        print(f"precision, {name}: {rate(*p[k])}")
    print("  limit (D9(f)): a real address that the labeler could not find published counts as wrong, most of all for Overture only")
    print(f"coverage over email found: {rate(*s['coverage'])}")
    print(f"correct blanks over none public: {rate(*s['correct_blanks'])}   none public with Instagram not opened {s['instagram_not_opened']}")
    print(f"not determined, left out: shops {s['not_determined']['shops']}   of them with an address {s['not_determined']['with_address']}")
    print(f"skipped by intake: {counted(s['intake_skip'], OUTCOMES)}   reasons: {counted(s['intake_reasons'], lead_state.INTAKE_REASONS)}")
    print(f"failed with an error: {counted(s['error'], OUTCOMES)}   stages: {counted(s['errors'], RAN)}")
    print(f"tag agreement on correct ones: {rate(*s['tag_agreement'])}   under more emails, no tag {s['tag_more_emails']}")
    print("verifier, delivered ones: " + counted(s["verifier"], CHECKS))
    for k in ("withheld", "held", "dropped"):
        print(f"{k}: " + counted(s[k], REASONS))
    print(f"conflicts {s['conflicts']}   hidden addresses {s['hidden_emails']}")
    print(f"the old pipeline's shops (also counted above): {s['n8n']['shops']}   " + counted(s["n8n"]["outcomes"], OUTCOMES))
    print(f"Hunter credits, the area's ledger: {s['hunter']['credits']:g}   calls {s['hunter']['calls']}")
    print("gates:")
    print(f"  D-G1 {verdict('D-G1')}   {g['D-G1']['correct']} of {g['D-G1']['n']}   needs 90% and 10 scored")
    k, n = g["D-G2"]["with_robots"]
    print(f"  D-G2 {verdict('D-G2')}   {rate(g['D-G2']['correct'], g['D-G2']['n'])}   needs 50%   left out: "
          + counted(g["D-G2"]["left_out"], ("website", "not_permitted", "robots")) + f"   with the robots.txt shops {rate(k, n)}")
    print(f"  D-G3 {verdict('D-G3')}   evidence failures {g['D-G3']['failures']}")
    print(f"  D-G4 {verdict('D-G4')}   email-ready against D8 {g['D-G4']['wrong_true']}   not called ready though D8 allows it "
          f"{g['D-G4']['allowed_but_false']}")
    print("  D-G5 by test: eval/test_score_e2e_contact.py")
    print("Overture rule: " + ("below 80% or fewer than 5 scored, so later runs hold Overture-only addresses for review"
                               if s["overture_only_held_later"] else "later runs go on delivering Overture-only addresses"))
    print(QUALIFY)


def write_output(out_dir, lead_keys, rows, n8n, summary):
    os.makedirs(out_dir)                          # refuses an existing folder
    with open(os.path.join(out_dir, "rows.csv"), "x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["row", "lead_key", *next(iter(rows.values())), "n8n"])
        w.writeheader()
        w.writerows({"row": i, "lead_key": lead_keys[i], **r, "n8n": "yes" if i in n8n else "no"} for i, r in rows.items())
    ec.write_new_text(os.path.join(out_dir, "summary.json"), json.dumps(summary, indent=1, sort_keys=True) + "\n")


# -------------------------------------------------------------------------------------------------------- commands

def check_websites(cfg, folder):
    _, labels, _ = frozen_sheets(cfg)
    conn = open_ro(os.path.join(folder, DATABASE), (e2e_db.SCHEMA_VERSION,))
    try:
        equal, different, missing = compare_websites(conn, websites_on_file(labels))
    finally:
        conn.close()
    print(f"websites, leads against the label sheet: equal {equal}   different {different}   missing {missing}")
    return EXIT_PASS if (equal, different, missing) == (cfg.shops, 0, 0) else EXIT_FAIL


def score_run(run_id, cfg, folder, n8n_shops):
    if not RUN_ID_RE.fullmatch(run_id):
        raise Stop("--graph-run may hold letters, digits, '.', '_' and '-' only.")
    out_dir = ec.require_ignored(os.path.join(folder, SCORE_DIR, run_id))
    if os.path.exists(out_dir):
        raise Stop("the output folder already exists; it is never overwritten. Nothing was scored.")
    records, labels, freeze = frozen_sheets(cfg)
    conn = open_ro(os.path.join(folder, DATABASE), (e2e_db.SCHEMA_VERSION,))
    try:
        problems, chosen = mc.read_records(cfg, io.BytesIO(records))
        if problems:
            raise Stop(f"the record sheet has {sum(problems.values())} problems.")
        problems, lines = mc.read_labels(cfg, io.BytesIO(labels), chosen)
        if problems:
            raise Stop(f"the label sheet has {sum(problems.values())} problems.")
        by_row = {int(line["row"]): label_of(line) for line in lines}
        equal, different, missing = compare_websites(conn, {i: x["website"] for i, x in by_row.items()})
        if different or missing or equal != cfg.shops:
            raise Stop(f"the leads' websites are not the websites on file: different {different}   missing {missing}.")
        run = read_run(conn, run_id)
        n8n = n8n_rows(cfg)
        if len(n8n) != n8n_shops:
            raise Stop(f"the old pipeline's shops are {len(n8n)}, expected {n8n_shops}.")
        rows = {i: score_shop(by_row[i], r) for i, r in run.items()}
        summary = summarize(rows, n8n, e2e_db.contact_evidence_check(conn, run_id, quiet=True))
    finally:
        conn.close()
    ledger = hunter_verify.CheckLog(hunter_verify.log_path(folder))
    summary |= {"graph_run": run_id, "hunter": {"credits": ledger.used, "calls": ledger.calls},
                "run_days": len({r["contact"]["run_day"] for r in run.values() if r["contact"]}),
                "records_sha256": freeze["records_sha256"], "labels_sha256": freeze["labels_sha256"]}
    write_output(out_dir, {i: r["lead_key"] for i, r in run.items()}, rows, n8n, summary)
    print_report(run_id, summary)
    print(f"row-level output written: {len(rows)} rows, summary.json")
    return EXIT_PASS if all(summary["gates"][g]["pass"] for g in ("D-G1", "D-G2", "D-G3", "D-G4")) else EXIT_FAIL


def main(argv=None, cfg=mc.Config(), folder=None, n8n_shops=N8N_SHOPS) -> int:
    """CLI entry. The other arguments are test hooks: other sheets, another area folder, another number of old shops."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--graph-run", dest="graph_run", help="score this graph run")
    what.add_argument("--check-websites", dest="check_websites", action="store_true",
                      help="only compare the leads' websites with the label sheet's (counts)")
    a = ap.parse_args(argv)
    try:
        if a.area != ec.CHARLOTTE_AREA:
            raise Stop(f"Charlotte dev only (--area {ec.CHARLOTTE_AREA}); D11 is never applied to another area.")
        folder = folder or ec.area_folder(a.area)
        return check_websites(cfg, folder) if a.check_websites else score_run(a.graph_run, cfg, folder, n8n_shops)
    except Stop as e:
        print(f"STOP: {e}")
    except Exception as e:                        # its text may hold a stored value
        print(f"STOP: {type(e).__name__}")
    return EXIT_STOP


if __name__ == "__main__":
    sys.exit(main())
