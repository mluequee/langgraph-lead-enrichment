"""Score the Charlotte dev qualify stage against the frozen version 2 worksheet (protocol Appendix C, C13, C19(e) and C23;
sections 6, 8 and 11). Offline and read-only: no request, no model call, and the database is never created or migrated.

    python eval/score_e2e_qualify.py --area charlotte_dev --graph-run <id> --freeze-file <FREEZE_v2.txt>
        --worksheet <version 2 worksheet> [--db D --sample S --out-dir O]
    python eval/score_e2e_qualify.py --area charlotte_dev --write-keys <new file> [--freeze-file F --db D --sample S]

Scoring, each step a hard stop (exit 2) before the next one starts: the output folder must be new; the worksheet and
sample.json are hashed and compared with the freeze file before any row is read; the freeze file must be a version 2 one
(C13); the database must have the current schema; sample.json's own hash and the frame hash; the labels, through the freeze tool's
reader; 19, 21 and 5 truth labels; the run's rows are exactly the sample's leads.

System call: what the stored intake and qualify decisions say, never the lead's final status or route, which a later
stage can change. An intake skip is not_qualified. Unsure, and a failed node (section 10), is needs_review.
open_not_proven (C19) is a call of its own: not qualified for precision and recall, with its own line by truth label. A
stub run, a kept lead with neither a result nor a recorded error, or a run from before C19 (no operating value) stops.

Not gated (C23): the numbers of C13 are printed with no verdict, and the exit code is 0 when the run was scored. The phase 3
result stands as recorded, with Q-G1 and Q-G2 FAIL; its score is reproduced from tag e2e-phase3-recorded, not here.
  Q-G1  precision of "qualified"; unsure truth rows excluded and counted
  Q-G2  how many of the 19 qualified leads were called qualified
  Q-G3  0 failures of e2e_db.qualify_evidence_check over the run
  Q-G4  0 leads, whatever their truth label, called qualified after a failed required read (C9), from the stored reads
  Q-G5  by test, not computed here

Console: counts, percentages, hashes and fixed codes only. Row-level output (rows.csv with lead keys, labels and codes;
summary.json) goes to <area folder>/score_qualify/<graph run id>/, inside data/ and git-ignored.

--write-keys writes the sample's lead keys, one per line in draw order, for e2e_run.py --keys-file. It runs before the
migration, so schema 1 is fine too. It checks sample.json against the freeze file (default <area folder>/FREEZE.txt) and
the database frame, reads no worksheet and never overwrites a file.
"""
import argparse
import csv
import json
import math
import os
import re
import sqlite3
import sys
import urllib.parse
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402  (puts src/ on the path)
from e2e_common import e2e_db                     # noqa: E402
import e2e_freeze as fz                           # noqa: E402
import lead_state                                 # noqa: E402
import source_intake                              # noqa: E402
from score_e2e_source_intake import (EXIT_PASS, EXIT_STOP, L2, L2_VALUES, REASON, RUN_ID_RE, Stop,  # noqa: E402
                                     check_sample, rate, read_inputs, read_label_dict, sha256_bytes, tri,
                                     worksheet_lines)

NOT_GATED = "not gated (C23)"
PHASE3_RECORDED = "phase 3 result as recorded, not rescored (tag e2e-phase3-recorded): Q-G1 FAIL, Q-G2 FAIL"      # C23
EXPECTED_TRUTH = (19, 21, 5)                      # version 2 labels: qualified, not qualified, unsure
SCORE_DIR = "score_qualify"
SYSTEM = ("qualified", "not_qualified", "needs_review", "open_not_proven")
QUALIFIED, NOT_QUALIFIED, NEEDS_REVIEW, OPEN_NOT_PROVEN = SYSTEM
V2_FREEZE_KEYS = ("v1_worksheet_sha256", "l1_changed", "l2_changed")
DUPLICATE = "DUPLICATE_ADDRESS"

# The fixed codes src/ stores. Anything else is printed and written as <other>, so no stored text can get out.
OTHER = "<other>"
SITES = ("own", "none", "not_permitted")
DROP_REASONS = ("type", "status", "page", "not_this_site", "quote", "wording", "negated", "address", "date", "person",
                "moved_to_listed")
READ_DETAILS = ("no_response", "robots", "no_text", "off_domain", "refused", "too_large")
MODEL_ERRORS = ("timeout", "connection", "call_failed", "max_tokens", "refusal", "stop_reason", "bad_shape", "no_time",
                "overdue", "account")
_HTTP_RE = re.compile(r"http_\d{3}")
_MODEL_RE = re.compile(r"claude-[a-z0-9.-]{1,60}")


def fixed(value, known, pattern=_HTTP_RE):
    """value when it is a known code, else <other>."""
    return value if value in known or (isinstance(value, str) and pattern.fullmatch(value)) else OTHER


# ------------------------------------------------------------------------------------------------ one lead

def origin(row):
    """Where a lead's system call comes from: 'intake_skip', 'intake_error', 'qualify_error' or 'qualify' (a stored
    result). Stops on a row that holds no answer of a live run."""
    stages, decision = row.get("stage_status") or {}, (row.get("intake") or {}).get("decision")
    if decision == "skip":
        return "intake_skip"
    if decision != "keep":
        if stages.get("intake") in ("error", "timeout"):
            return "intake_error"
        raise Stop("a lead has neither an intake decision nor a recorded intake error.")
    if stages.get("qualify") == "placeholder":
        raise Stop("a lead's qualify stage is a placeholder: this is a stub run.")
    if stages.get("qualify") in ("error", "timeout"):
        return "qualify_error"
    if row.get("qualify") is None:
        raise Stop("a kept lead has neither a qualify result nor a recorded qualify error.")
    return "qualify"


def system_call(row: dict) -> str:
    """'qualified', 'not_qualified', 'needs_review' or 'open_not_proven', from the stored intake and qualify decisions
    only."""
    where = origin(row)
    if where == "intake_skip":
        return NOT_QUALIFIED
    if where != "qualify":
        return NEEDS_REVIEW
    try:
        lead_state.validate_qualify(row["qualify"])
    except ValueError:                            # its text holds the stored values
        raise Stop("a stored qualify result is not an Appendix A combination.") from None
    decision = row["qualify"]["decision"]
    if decision is None:
        raise Stop("a stored qualify result holds no decision.")
    if row["qualify"].get("operating") not in lead_state.OPERATING_VALUES:
        raise Stop("a stored qualify result has no operating value: a run from before C19 is not rescored (C23).")
    return NEEDS_REVIEW if decision == "unsure" else decision


def failed_required_read(read: dict) -> bool:
    """C9, for one stored page: every page but a linked one that answers 404 or 410 is a required read."""
    if read.get("kind") != "home" and read.get("detail") in ("http_404", "http_410"):
        return False
    if read.get("outcome") not in ("read", "failed", "missing", "not_permitted"):
        raise Stop("a stored page read has an outcome that is not known.")
    return read["outcome"] in ("failed", "missing")


def failed_reads(q):
    if not isinstance(q.get("reads"), list):      # without them Q-G4 would pass unseen
        raise Stop("a stored qualify result has no list of page reads.")
    return [r for r in q["reads"] if failed_required_read(r)]


def lead_cost(q):
    """USD, or None when it is not known."""
    usd = (q.get("usage") or {}).get("usd")
    return usd if isinstance(usd, (int, float)) and math.isfinite(usd) and usd >= 0 else None


def model_version(q):
    model = (q.get("usage") or {}).get("model")
    return "none" if model is None else fixed(model, (), _MODEL_RE)


def site_readable(q):
    """C14's 'readable': a page of the site was read (qualify_stage stores matches_lead only for such a page)."""
    return any(r.get("outcome") == "read" and r.get("matches_lead") is not None for r in q["reads"])


# --------------------------------------------------------------------------------------------- pure scoring

def truth_counts(keys, labels):
    n = Counter(labels[k][L2] for k in keys)
    return tuple(n[v] for v in L2_VALUES)


def _reason_code(row):
    """The stored code of a not_qualified or open_not_proven call; an intake skip gives the one its primary reason maps to."""
    if origin(row) == "qualify":
        return row["qualify"]["reason_code"]
    reasons = row["intake"].get("reasons")
    return source_intake.appendix_a_code(reasons[0]) if reasons else None


def score_qualify(keys, labels, results) -> dict:
    """Every number of the report. keys: the sample; labels: {key: label dict}; results: {key: {'intake', 'qualify',
    'stage_status'}}."""
    truth = {k: labels[k][L2] for k in keys}
    call = {k: system_call(results[k]) for k in keys}
    where = {k: origin(results[k]) for k in keys}
    table = {t: {c: sum(truth[k] == t and call[k] == c for k in keys) for c in SYSTEM} for t in L2_VALUES}
    q = {k: results[k]["qualify"] for k in keys if where[k] == "qualify"}
    failed = {k: failed_reads(q[k]) for k in q}
    correct = table[ec.L2_QUALIFIED][QUALIFIED]
    not_proven = [k for k in keys if call[k] == OPEN_NOT_PROVEN]                 # C19(e)

    def group(name, members):
        members = list(members)
        t, c = Counter(truth[k] for k in members), Counter(call[k] for k in members)
        return {"group": name, "n": len(members), "truth": {v: t[v] for v in L2_VALUES}, "system": {v: c[v] for v in SYSTEM}}

    flags = {k: set((results[k].get("intake") or {}).get("flags") or []) for k in keys}
    site = {k: fixed(q[k].get("site"), SITES) for k in q}
    groups = [group(f"flag {code}", (k for k in keys if code in flags[k])) for code in lead_state.INTAKE_REASONS
              if any(code in flags[k] for k in keys)]
    groups += [group("no flag", (k for k in keys if not flags[k])),
               group("site own, readable", (k for k in q if site[k] == "own" and site_readable(q[k]))),
               group("site own, not readable", (k for k in q if site[k] == "own" and not site_readable(q[k]))),
               *(group(f"site {s}", (k for k in q if site[k] == s)) for s in ("none", "not_permitted")),
               group("no qualify result", (k for k in keys if k not in q)),
               group(f"truth {DUPLICATE}", (k for k in keys if labels[k][REASON] == DUPLICATE)),
               group("site shows a different address", (k for k in q if q[k].get("address_differs") is True))]

    both = [k for k in keys if truth[k] == ec.L2_NOT_QUALIFIED and call[k] == NOT_QUALIFIED]
    lost = [k for k in keys if truth[k] == ec.L2_QUALIFIED and call[k] == NOT_QUALIFIED]
    dropped = Counter()
    for k in q:
        for reason, n in (q[k].get("dropped") or {}).items():
            dropped[fixed(reason, DROP_REASONS)] += n
    costs = [lead_cost(q[k]) for k in q]
    errors = [k for k in keys if where[k] in ("qualify_error", "intake_error")]
    return {
        "n": len(keys), "truth": dict(zip(L2_VALUES, truth_counts(keys, labels))), "table": table,
        "system": {c: sum(call[k] == c for k in keys) for c in SYSTEM},
        "intake_skips": sum(w == "intake_skip" for w in where.values()), "stage_errors": len(errors),
        "qg1": {"correct": correct, "n": correct + table[ec.L2_NOT_QUALIFIED][QUALIFIED],
                "unsure": table[ec.L2_UNSURE][QUALIFIED]},
        "qg2": {"correct": correct, "n": sum(table[ec.L2_QUALIFIED].values())},
        "qg4": sum(call[k] == QUALIFIED and bool(failed[k]) for k in q),
        "open_not_proven": {"n": len(not_proven), "truth": {v: table[v][OPEN_NOT_PROVEN] for v in L2_VALUES},
                            "not_qualified_by_reason": dict(Counter(
                                labels[k][REASON] for k in not_proven if truth[k] == ec.L2_NOT_QUALIFIED))},
        "undecided": {t: sum(q[k]["unsure_test"] == t for k in q) for t in lead_state.QUALIFY_TESTS},
        "lost": {"n": len(lost), "intake": sum(where[k] == "intake_skip" for k in lost)},
        "reason_agreement": {"n": len(both), "agree": sum(_reason_code(results[k]) == labels[k][REASON] for k in both)},
        "groups": groups, "dropped": dict(dropped),
        "failed_reads": {"leads": sum(bool(r) for r in failed.values()),
                         "pages": dict(Counter(fixed(r.get("detail"), READ_DETAILS) for rs in failed.values() for r in rs))},
        "model_errors": dict(Counter(fixed(q[k]["model_error"], MODEL_ERRORS) for k in q if q[k].get("model_error"))),
        "qualified_after_model_error": sum(call[k] == QUALIFIED and bool(q[k].get("model_error")) for k in q),
        "text_cut": {"leads": sum((q[k].get("chars_cut") or 0) > 0 for k in q),
                     "characters": sum(q[k].get("chars_cut") or 0 for k in q)},
        "cost": {"usd": math.fsum(c for c in costs if c is not None), "known": sum(c is not None for c in costs),
                 "unknown": sum(c is None for c in costs), "no_record": len(errors)},
        "models": dict(Counter(model_version(q[k]) for k in q)),
    }


# --------------------------------------------------------------------------------------------------- inputs

def open_ro(path, versions):
    """The area database, read-only: never created, never migrated."""
    if not os.path.isfile(path):
        raise Stop("the e2e database was not found.")
    conn = sqlite3.connect("file:" + urllib.parse.quote(os.path.abspath(path).replace("\\", "/")) + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        version = e2e_db.schema_version(conn)
        if version not in versions:
            raise Stop(f"the database has schema version {version}; this needs {' or '.join(map(str, versions))}.")
    except BaseException:
        conn.close()
        raise
    return conn


def read_rows(conn, graph_run_id, sample_keys):
    """{key: row} of the run, which must be exactly the sample's leads. Status and route are not even read."""
    rows = {r["lead_key"]: {"intake": json.loads(r["intake_json"] or "null"),
                            "stage_status": json.loads(r["stage_status_json"] or "null"),
                            "qualify": json.loads(r["qualify_json"] or "null")}
            for r in conn.execute("SELECT lead_key, intake_json, stage_status_json, qualify_json FROM graph_results "
                                  "WHERE graph_run_id = ?", (graph_run_id,))}
    missing, extra = len(set(sample_keys) - set(rows)), len(set(rows) - set(sample_keys))
    if missing or extra:
        raise Stop(f"the run's rows are not the sample's leads: missing {missing}   not in the sample {extra}.")
    return rows


# --------------------------------------------------------------------------------------------------- output

def counted(counts, order):
    """'code n   code n' in the given order, other codes after it."""
    names = [c for c in order if counts.get(c)] + sorted(c for c in counts if c not in order and counts[c])
    return "   ".join(f"{c} {counts[c]}" for c in names) or "none"


def print_report(area_name, graph_run_id, s, evidence_failures, ws_lines):
    g1, g2, cost, onp = s["qg1"], s["qg2"], s["cost"], s["open_not_proven"]
    t, c = s["truth"], s["system"]
    print(f"area {area_name}   graph run {graph_run_id}")
    print("hashes: worksheet, sample.json and frame match the freeze file and sample.json")
    for line in ws_lines:
        print(line)
    print(f"sample: {s['n']} leads   truth: " + "   ".join(f"{v} {t[v]}" for v in L2_VALUES))
    print(f"system: qualified {c[QUALIFIED]}   not_qualified {c[NOT_QUALIFIED]} (intake skips {s['intake_skips']})   "
          f"needs_review {c[NEEDS_REVIEW]} (stage errors {s['stage_errors']})   open_not_proven {c[OPEN_NOT_PROVEN]}")
    print("truth by system call" + "".join(f"{x:>17}" for x in SYSTEM))
    for v in L2_VALUES:
        print(f"  {v:<18}" + "".join(f"{s['table'][v][x]:>17}" for x in SYSTEM))
    print(f"open_not_proven: leads {onp['n']}   truth " + "   ".join(f"{v} {onp['truth'][v]}" for v in L2_VALUES)
          + "   not qualified by reason: " + counted(onp["not_qualified_by_reason"], lead_state.FAIL_CODES))
    print(f"Q-G1 precision of \"qualified\": {rate(g1['correct'], g1['n'])}   unsure truth rows excluded {g1['unsure']}")
    print(f"Q-G2 recall of \"qualified\": {rate(g2['correct'], g2['n'])}")
    print("unsure truth rows by system call: " + "   ".join(f"{x} {s['table'][ec.L2_UNSURE][x]}" for x in SYSTEM))
    print("needs_review by first undecided test: "
          + "   ".join(f"{x} {n}" for x, n in s["undecided"].items()) + f"   stage error {s['stage_errors']}")
    print(f"qualified shops called not_qualified: {s['lost']['n']}   by qualify {s['lost']['n'] - s['lost']['intake']}   "
          f"by an intake skip {s['lost']['intake']}")
    print(f"reason-code agreement, truth and system both not qualified: {s['reason_agreement']['agree']} of "
          f"{s['reason_agreement']['n']}")
    print(f"group{'leads':>34}   truth q/nq/unsure   system q/nq/review/open_not_proven")
    for x in s["groups"]:
        print(f"  {x['group']:<33}{x['n']:>4}   {tri(x['truth'], L2_VALUES):<17}   {tri(x['system'], SYSTEM)}")
    print("claims dropped: " + counted(s["dropped"], DROP_REASONS))
    print(f"failed required reads: leads {s['failed_reads']['leads']}   pages: "
          + counted(s["failed_reads"]["pages"], READ_DETAILS))
    print(f"model errors: {counted(s['model_errors'], MODEL_ERRORS)}   called qualified after one "
          f"{s['qualified_after_model_error']}")
    print(f"page text cut: leads {s['text_cut']['leads']}   characters {s['text_cut']['characters']}")
    print(f"cost: known total ${cost['usd']:.4f} over {cost['known']} leads   unknown costs {cost['unknown']}   stage errors "
          f"with no cost record {cost['no_record']}")
    print("model versions returned: " + counted({**s["models"]}, sorted(m for m in s["models"] if m.startswith("claude-"))))
    print("gates:")
    print(f"  Q-G1 {NOT_GATED}   {g1['correct']} of {g1['n']}")
    print(f"  Q-G2 {NOT_GATED}   {g2['correct']} of {g2['n']}")
    print(f"  Q-G3 {NOT_GATED}   evidence failures {evidence_failures}")
    print(f"  Q-G4 {NOT_GATED}   qualified after a failed required read {s['qg4']}")
    print("  Q-G5 by test: eval/test_qualify_rules.py, eval/test_qualify_stage.py")
    print(PHASE3_RECORDED)


ROW_COLUMNS = ("lead_key", "truth", "truth_reason_code", "system", "from", "reason_code", "unsure_test",
               *lead_state.QUALIFY_TESTS, "intake_reasons", "flags", "site", "site_readable", "failed_required_reads",
               "model_error", "address_differs", "chars_cut", "claims_dropped", "evidence_entries", "usd")


def output_row(key, label, row):
    """One line of rows.csv: the lead key, labels, counts and fixed codes."""
    where, call, intake = origin(row), system_call(row), row.get("intake") or {}
    out = {"lead_key": key, "truth": label[L2], "truth_reason_code": label[REASON], "system": call, "from": where,
           **{name: "|".join(fixed(c, lead_state.INTAKE_REASONS) for c in intake.get(k) or [])
              for name, k in (("intake_reasons", "reasons"), ("flags", "flags"))}}
    if call in (NOT_QUALIFIED, OPEN_NOT_PROVEN):
        out["reason_code"] = _reason_code(row)
    if where == "qualify":
        q, usd = row["qualify"], lead_cost(row["qualify"])
        out.update({t: fixed((q.get("tests") or {}).get(t, {}).get("result"), ("pass", "fail", "undecided"))
                    for t in lead_state.QUALIFY_TESTS})
        out.update({"unsure_test": q["unsure_test"], "site": fixed(q.get("site"), SITES), "site_readable": site_readable(q),
                    "failed_required_reads": len(failed_reads(q)),
                    "model_error": fixed(q["model_error"], MODEL_ERRORS) if q.get("model_error") else "",
                    "address_differs": {True: "yes", False: "no"}.get(q.get("address_differs"), "not known"),
                    "chars_cut": q.get("chars_cut"), "claims_dropped": sum((q.get("dropped") or {}).values()),
                    "evidence_entries": len(q["evidence"]), "usd": "unknown" if usd is None else usd})
    return out


def write_output(out_dir, keys, labels, results, summary):
    """rows.csv (draw order) and summary.json in a new folder."""
    os.makedirs(out_dir)                          # refuses an existing folder
    with open(os.path.join(out_dir, "rows.csv"), "x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ROW_COLUMNS)
        w.writeheader()
        w.writerows(output_row(k, labels[k], results[k]) for k in keys)
    ec.write_new_text(os.path.join(out_dir, "summary.json"), json.dumps(summary, indent=1, sort_keys=True) + "\n")


# ------------------------------------------------------------------------------------------------- commands

def write_keys(a, folder):
    """--write-keys: the sample's lead keys in a new file."""
    if a.worksheet or a.out_dir:
        raise Stop("--write-keys takes no --worksheet and no --out-dir.")
    path = ec.require_ignored(a.write_keys)
    if os.path.exists(path):
        raise Stop("the keys file already exists; it is never overwritten.")
    freeze_path, sample_path = a.freeze_file or os.path.join(folder, ec.FREEZE_FILE), a.sample
    if not os.path.isfile(freeze_path):
        raise Stop("the freeze file was not found.")
    fr = fz.read_freeze(freeze_path)
    with open(sample_path, "rb") as f:
        if sha256_bytes(f.read()) != fr.get("sample_json_sha256"):
            raise Stop("the sample.json sha256 does not match the freeze file.")
    conn = open_ro(a.db, range(1, e2e_db.SCHEMA_VERSION + 1))
    try:
        keys = check_sample(fr, sample_path, conn, a.area)[0]["keys"]
    finally:
        conn.close()
    ec.write_new_text(path, "".join(k + "\n" for k in keys))
    print(f"keys written {len(keys)}   keys sha256 {e2e_db.frame_sha256(keys)}")
    return EXIT_PASS


def score_run(a, folder):
    for name, value in (("--freeze-file", a.freeze_file), ("--worksheet", a.worksheet)):
        if not value:
            raise Stop(f"scoring needs {name}.")
    if not RUN_ID_RE.fullmatch(a.graph_run or ""):
        raise Stop("--graph-run is needed and may hold letters, digits, '.', '_' and '-' only.")
    out_dir = os.path.abspath(a.out_dir or os.path.join(folder, SCORE_DIR, a.graph_run))
    if os.path.basename(os.path.dirname(out_dir)) != SCORE_DIR:
        raise Stop(f"the output folder must sit directly in a folder named {SCORE_DIR}.")
    out_dir = ec.require_ignored(out_dir)
    if os.path.exists(out_dir):
        raise Stop("the output folder already exists; it is never overwritten. Nothing was scored.")

    fr, ws_bytes = read_inputs(a.freeze_file, a.worksheet, a.sample)             # hashes before any row
    if any(not fr.get(k) for k in V2_FREEZE_KEYS):
        raise Stop("the freeze file is not a version 2 one (C13). No row was read.")
    ws_lines = worksheet_lines(fr)
    conn = open_ro(a.db, (e2e_db.SCHEMA_VERSION,))
    try:
        sample, frame = check_sample(fr, a.sample, conn, a.area)
        keys = sample["keys"]
        labels = read_label_dict(ws_bytes, keys)
        counts = truth_counts(keys, labels)
        if counts != EXPECTED_TRUTH:
            raise Stop(f"the truth counts are {'/'.join(map(str, counts))}, expected {'/'.join(map(str, EXPECTED_TRUTH))}.")
        results = read_rows(conn, a.graph_run, keys)
        s = score_qualify(keys, labels, results)
        evidence_failures = e2e_db.qualify_evidence_check(conn, a.graph_run, quiet=True)
    finally:
        conn.close()
    write_output(out_dir, keys, labels, results, {
        **s, "area": a.area, "graph_run": a.graph_run, "gates": NOT_GATED,
        "evidence_failures": evidence_failures, "worksheet_sha256": fr["worksheet_sha256"],
        "sample_sha256": sample["sample_sha256"], "frame_sha256": e2e_db.frame_sha256(frame)})
    print_report(a.area, a.graph_run, s, evidence_failures, ws_lines)
    print(f"row-level output written: {s['n']} rows, summary.json")
    return EXIT_PASS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--graph-run", dest="graph_run", help="score this graph run")
    what.add_argument("--write-keys", dest="write_keys", metavar="PATH", help="write the sample's lead keys to a new file")
    ap.add_argument("--freeze-file", dest="freeze_file")
    ap.add_argument("--worksheet")
    ap.add_argument("--db", help="default: the area's e2e.db")
    ap.add_argument("--sample", help="default: the area's sample.json")
    ap.add_argument("--out-dir", dest="out_dir", help=f"default: <area folder>/{SCORE_DIR}/<graph run id>")
    a = ap.parse_args(argv)
    try:
        if a.area != ec.CHARLOTTE_AREA:
            raise Stop(f"Charlotte dev only (--area {ec.CHARLOTTE_AREA}); C13 is never applied to another area.")
        folder = ec.area_folder(a.area)
        a.db, a.sample = a.db or ec.default_db(a.area), a.sample or os.path.join(folder, ec.SAMPLE_FILE)
        return write_keys(a, folder) if a.write_keys else score_run(a, folder)
    except Stop as e:
        print(f"STOP: {e}")
    except Exception as e:                        # its text may hold a stored value
        print(f"STOP: {type(e).__name__}")
    return EXIT_STOP


if __name__ == "__main__":
    sys.exit(main())
