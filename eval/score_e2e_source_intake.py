"""Score the Charlotte dev source and intake stages against the frozen L1/L2 worksheet (protocol sections 6 and 8;
Appendices A and B, B8 and B9). Console: counts, percentages, Wilson 95% intervals, hashes, PASS/FAIL only; never a
business name, owner name or lead key. Row-level output (lead keys and labels, no names) goes to
<area folder>/score/<graph run id>/ (inside data/, git-ignored; never overwritten).

    python eval/score_e2e_source_intake.py --area charlotte_dev --graph-run <id> [--parquet P]

Order of work; each step is a hard stop (exit 2) before the next one starts:
  (a) FREEZE.txt is read; the worksheet and sample.json are hashed and compared with it BEFORE any worksheet row is
      read. The rows are then read from the very bytes that were hashed.
  (b) sample.json's own hashes (e2e_common.read_sample) and FREEZE.txt's sample hash and row count; the frame hash of
      the database (e2e_db.union_frame_keys) against sample.json's frame hash.
  (c) labels through e2e_freeze.read_labels (the freeze tool's own reader and validator); any problem stops.
  (d) graph_results rows for every sample key under the graph run id.

Then, over the sample: frame counts by source; L1 and L2 distributions; the qualified base rate over the sample and
over kept leads; operating_status (attrs_json) by L1; G5 source precision = L1 yes / (yes + no), unsure excluded and
counted; intake skips by reason; skipped leads by L2 and by L1; G4 = 0 skipped leads with L2 qualified, with the
Wilson upper bound over the skipped leads with a decided L2; per candidate rule its flags, L2 and L1 tables and
B8 eligibility (eligible only if it skips no lead L2 calls qualified); system reason vs L2 reason code for skipped
not-qualified leads (source_intake.appendix_a_code; informational). A candidate rule counts a lead as flagged when
its code is in intake reasons or in intake flags (protocol B12(c)). A run whose intake carries a "flags" key (made
under B12) gets G4 "not computed under B12(d), recorded as FAIL", never PASS or FAIL; runs before B12 (no "flags"
key) are scored as before.

Gates: G1 e2e_validate_frame.g1_report; G2 e2e_common.g2_compare against --parquet; G3 e2e_db.evidence_check over the
frame; G4 and G5 as above; G6 from G6_RESULT.txt (make_e2e_g6_review's rule; PENDING when the file is absent, OPEN
when a set is unsure; a frame or review-file hash that no longer matches stops); G7 by test (eval/test_option_c.py).

Exit codes: 0 every computable gate passes (G6 PENDING or OPEN and G7 are not computed here); 1 a computable gate
fails; 2 stop.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import zipfile
from collections import Counter
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
from e2e_common import e2e_db                     # noqa: E402
import e2e_freeze as fz                           # noqa: E402
import e2e_validate_frame as evf                  # noqa: E402
import lead_state                                 # noqa: E402
import make_e2e_g6_review as g6                   # noqa: E402
import source_intake                              # noqa: E402
from overture_coverage import wilson              # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_STOP = 0, 1, 2
G5_MIN = Fraction(80, 100)                         # B9 G5: observed source precision >= 80%
RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")      # e2e_run's graph run id rule
SCORE_DIR = "score"
L1, L2, REASON = "L1 operating", "L2 qualified", "L2 reason code"
L1_VALUES = ec.L1_VALUES
L2_VALUES = ec.L2_VALUES
OP_STATUSES = ["open", "temporarily_closed", "permanently_closed"]
CANDIDATES = [  # (label, intake reason codes); the existing intake.py rule is reported as one
    ("closed", (lead_state.INTAKE_CLOSED,)),
    ("brand", (lead_state.INTAKE_BRAND,)),
    ("shared domain", (lead_state.INTAKE_SHARED_DOMAIN,)),
    ("duplicate address", (lead_state.INTAKE_DUPLICATE_ADDRESS,)),
    ("at-name/denylist", (lead_state.INTAKE_AT_NAME, lead_state.INTAKE_DENYLIST)),
]
FREEZE_KEYS = ("area", "worksheet_sha256", "sample_json_sha256", "sample_sha256", "rows")
G6_COUNT_KEYS = ("frame_sha256", "review_sha256", "false_merges", "missed_merges", "unsure", "unanswered")


class Stop(Exception):
    """A hard stop; the message never holds a field value or a lead key."""


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def rate(k, n):
    """'k/n = p% (Wilson 95% lo%-hi%)', or 'k/0 = n/a'."""
    if n == 0:
        return f"{k}/0 = n/a"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.1f}% (Wilson 95% {100 * lo:.1f}%-{100 * hi:.1f}%)"


# ------------------------------------------------------------------------------------------- pure scoring

def g5(l1_counts):
    """G5 source precision: L1 yes / (yes + no); unsure excluded and counted. PASS if observed >= 80%."""
    yes, no, unsure = l1_counts["yes"], l1_counts["no"], l1_counts["unsure"]
    n = yes + no
    return {"yes": yes, "n": n, "unsure": unsure, "pass": n > 0 and Fraction(yes, n) >= G5_MIN}


def g4(skipped_l2):
    """G4: 0 skipped leads with L2 qualified. The Wilson bound is over skipped leads with a decided L2
    (qualified or not qualified); L2 unsure among skips is reported, not counted as either."""
    q, nq, u = skipped_l2[ec.L2_QUALIFIED], skipped_l2[ec.L2_NOT_QUALIFIED], skipped_l2[ec.L2_UNSURE]
    return {"qualified": q, "decided": q + nq, "unsure": u, "pass": q == 0}


G4_B12 = "not computed under B12(d), recorded as FAIL"


def g4_gate(s):
    """The G4 gate text. A run whose intake carries a "flags" key was made under B12: there G4 is never reported as
    PASS or FAIL (B12(d)), so it is not in the failure list either."""
    if s["b12"]:
        return G4_B12
    return "PASS" if s["g4"]["pass"] else "FAIL"


def score(keys, labels, results, attrs):
    """Every sample-level number. keys: sample keys; labels: {key: label dict}; results: {key: graph_results dict
    with 'intake' decoded}; attrs: {key: attrs dict}."""
    l1 = Counter({v: 0 for v in L1_VALUES})
    l2 = Counter({v: 0 for v in L2_VALUES})
    for k in keys:
        l1[labels[k][L1]] += 1
        l2[labels[k][L2]] += 1
    decision = {k: ((results[k].get("intake") or {}).get("decision") or "none") for k in keys}
    reasons = {k: list((results[k].get("intake") or {}).get("reasons") or []) for k in keys}
    flags = {k: list((results[k].get("intake") or {}).get("flags") or []) for k in keys}
    b12 = any("flags" in (results[k].get("intake") or {}) for k in keys)      # a run made under B12
    kept = [k for k in keys if decision[k] == "keep"]
    skipped = [k for k in keys if decision[k] == "skip"]

    op = {}
    for k in keys:
        s = attrs[k].get("operating_status")
        row = "<none>" if s is None else (s if s in OP_STATUSES else "<other>")
        op.setdefault(row, Counter())[labels[k][L1]] += 1

    by_reason, by_primary = Counter(), Counter()
    sk_l2, sk_l1 = Counter({v: 0 for v in L2_VALUES}), Counter({v: 0 for v in L1_VALUES})
    for k in skipped:
        by_reason.update(set(reasons[k]))
        if reasons[k]:
            by_primary[reasons[k][0]] += 1
        sk_l2[labels[k][L2]] += 1
        sk_l1[labels[k][L1]] += 1

    rules = []
    for label, codes in CANDIDATES:
        flagged = [k for k in keys if set(codes) & (set(reasons[k]) | set(flags[k]))]
        rl2 = Counter({v: 0 for v in L2_VALUES})
        rl1 = Counter({v: 0 for v in L1_VALUES})
        for k in flagged:
            rl2[labels[k][L2]] += 1
            rl1[labels[k][L1]] += 1
        rules.append({"rule": label, "flagged": len(flagged), "l2": rl2, "l1": rl1,
                      "b8_eligible": rl2[ec.L2_QUALIFIED] == 0})

    agree_primary = agree_any = n_agree = 0
    for k in skipped:
        if labels[k][L2] != ec.L2_NOT_QUALIFIED or not reasons[k]:
            continue
        n_agree += 1
        code = labels[k][REASON]
        agree_primary += source_intake.appendix_a_code(reasons[k][0]) == code
        agree_any += any(source_intake.appendix_a_code(r) == code for r in reasons[k])

    kept_q = sum(1 for k in kept if labels[k][L2] == ec.L2_QUALIFIED)
    return {"n": len(keys), "l1": l1, "l2": l2, "kept": len(kept), "skipped": len(skipped),
            "no_decision": len(keys) - len(kept) - len(skipped), "kept_qualified": kept_q, "op": op,
            "by_reason": by_reason, "by_primary": by_primary, "skipped_l2": sk_l2, "skipped_l1": sk_l1,
            "rules": rules, "agree": {"n": n_agree, "primary": agree_primary, "any": agree_any},
            "g4": g4(sk_l2), "g5": g5(l1), "b12": b12}


# --------------------------------------------------------------------------------------------- inputs

def read_inputs(freeze_path, ws_path, sample_path):
    """Step (a): hashes compared before any row is read. Returns (freeze dict, worksheet bytes)."""
    if not os.path.isfile(freeze_path):
        raise Stop("FREEZE.txt not found; freeze the worksheet first.")
    fr = fz.read_freeze(freeze_path)
    if any(not fr.get(k) for k in FREEZE_KEYS):
        raise Stop("FREEZE.txt is missing a field.")
    if fr["area"] != ec.CHARLOTTE_AREA:
        raise Stop("FREEZE.txt is for another area.")
    with open(ws_path, "rb") as f:
        ws_bytes = f.read()
    if sha256_bytes(ws_bytes) != fr["worksheet_sha256"]:
        raise Stop("the worksheet sha256 does not match FREEZE.txt. No row was read.")
    with open(sample_path, "rb") as f:
        sm_bytes = f.read()
    if sha256_bytes(sm_bytes) != fr["sample_json_sha256"]:
        raise Stop("the sample.json sha256 does not match FREEZE.txt. No row was read.")
    return fr, ws_bytes


def check_sample(fr, sample_path, conn, area_name):
    """Step (b). Returns (sample dict, frame keys)."""
    try:
        sample = ec.read_sample(sample_path)
    except (KeyError, ValueError, TypeError):
        raise Stop("sample.json does not match its own sample_sha256 or count.") from None
    if sample.get("area") != area_name or sample["sample_sha256"] != fr["sample_sha256"] \
            or str(sample["drawn"]) != fr["rows"]:
        raise Stop("sample.json does not match FREEZE.txt (area, sample sha256 or rows).")
    frame = e2e_db.union_frame_keys(conn, area_name)
    if e2e_db.frame_sha256(frame) != sample.get("frame_sha256") or len(frame) != sample.get("frame_size"):
        raise Stop("the database frame hash does not match sample.json's frame hash.")
    if not set(sample["keys"]) <= set(frame):
        raise Stop("a sample key is not in the database frame.")
    return sample, frame


def read_label_dict(ws_bytes, sample_keys):
    """Step (c): e2e_freeze.read_labels on the hashed bytes; any problem stops."""
    problems, rows = fz.read_labels(io.BytesIO(ws_bytes), sample_keys)
    if problems:
        raise Stop(f"the frozen worksheet fails the freeze check ({sum(problems.values())} problems).")
    return {r["lead_key"]: r for r in rows}


def read_results(conn, graph_run_id, sample_keys):
    """Step (d): {key: row dict with 'intake' decoded} for every sample key."""
    rows = {r["lead_key"]: dict(r) for r in conn.execute(
        "SELECT lead_key, status, route, intake_json, reason_codes_json FROM graph_results WHERE graph_run_id = ?",
        (graph_run_id,))}
    missing = sum(1 for k in sample_keys if k not in rows)
    if missing:
        raise Stop(f"{missing} sample lead(s) have no graph_results row under this graph run id.")
    out = {}
    for k in sample_keys:
        r = rows[k]
        r["intake"] = json.loads(r["intake_json"]) if r["intake_json"] else None
        out[k] = r
    return out


def read_attrs(conn, keys):
    out = {}
    for k in keys:
        row = conn.execute("SELECT attrs_json FROM leads WHERE lead_key = ?", (k,)).fetchone()
        out[k] = json.loads(row["attrs_json"]) if row and row["attrs_json"] else {}
    return out


def frame_sources(conn, frame):
    c = Counter()
    for k in frame:
        row = conn.execute("SELECT source FROM leads WHERE lead_key = ?", (k,)).fetchone()
        c[row["source"] if row else "<missing>"] += 1
    return c


def read_g6(result_path, review_path, frame_sha):
    """(status, missed merges or None). PENDING when the result file is absent; a stale file stops."""
    if not os.path.isfile(result_path):
        return "PENDING", None
    rec = g6.read_result(result_path)
    if any(k not in rec for k in G6_COUNT_KEYS):
        raise Stop("G6_RESULT.txt is missing a field.")
    if rec["frame_sha256"] != frame_sha:
        raise Stop("G6_RESULT.txt was made for another frame (frame sha256 differs).")
    if not os.path.isfile(review_path) or ec.file_sha256(review_path) != rec["review_sha256"]:
        raise Stop("g6_review.xlsx is missing or no longer matches G6_RESULT.txt.")
    try:
        counts = {k: int(rec[k]) for k in ("false_merges", "missed_merges", "unsure", "unanswered")}
    except ValueError:
        raise Stop("G6_RESULT.txt holds a count that is not a number.") from None
    return g6.g6_status(counts), counts["missed_merges"]


# ------------------------------------------------------------------------------------------------ output

def tri(c, values):
    return "/".join(str(c[v]) for v in values)


def worksheet_lines(fr):
    """The worksheet scored, from its FREEZE file: first 12 hex of its sha256 and, for a version 2 freeze, the label
    changes and the B11(d) notice."""
    lines = [f"worksheet file sha256 {fr['worksheet_sha256'][:12]}"]
    if "l1_changed" in fr and "l2_changed" in fr:
        if not (fr["l1_changed"].isdigit() and fr["l2_changed"].isdigit()):
            raise Stop("the FREEZE file holds a label-change count that is not a number.")
        lines.append(f"labels changed from version 1: L1 {fr['l1_changed']}   L2 {fr['l2_changed']}   "
                     "post-hoc, not blind (B11(d))")
    return lines


def print_report(area_name, graph_run_id, sources, s, gates, g1, g2, g3, g6_missed, ws_lines):
    print(f"area {area_name}   graph run {graph_run_id}")
    print("hashes: worksheet, sample.json and frame match FREEZE.txt and sample.json")
    for line in ws_lines:
        print(line)
    print(f"frame: {sum(sources.values())} leads   " + "   ".join(f"{k} {v}" for k, v in sorted(sources.items())))
    print(f"sample: {s['n']} leads")
    print(f"L1: yes {s['l1']['yes']}   no {s['l1']['no']}   unsure {s['l1']['unsure']}")
    print(f"L2: qualified {s['l2'][ec.L2_QUALIFIED]}   not qualified {s['l2'][ec.L2_NOT_QUALIFIED]}   "
          f"unsure {s['l2'][ec.L2_UNSURE]}")
    print(f"qualified base rate (sample, unsure in the denominator): {rate(s['l2'][ec.L2_QUALIFIED], s['n'])}")
    print(f"qualified base rate (kept leads, unsure in the denominator): {rate(s['kept_qualified'], s['kept'])}")
    print("operating_status by L1 (yes/no/unsure):")
    for row in OP_STATUSES + ["<other>", "<none>"]:
        if row in s["op"] or row in OP_STATUSES:
            print(f"  {row:<20}{tri(s['op'].get(row, Counter()), L1_VALUES)}")
    g = s["g5"]
    print(f"G5 source precision: L1 yes / (yes + no) = {rate(g['yes'], g['n'])}   unsure excluded {g['unsure']}   "
          f"{'PASS' if g['pass'] else 'FAIL'} (cut: observed >= 80%)")
    print(f"intake: keep {s['kept']}   skip {s['skipped']}   no decision {s['no_decision']}")
    print("skips by reason (a lead counts under each reason): "
          + ("   ".join(f"{r} {s['by_reason'][r]}" for r in lead_state.INTAKE_REASONS if s['by_reason'][r])
             or "none"))
    print("skips by primary reason: "
          + ("   ".join(f"{r} {s['by_primary'][r]}" for r in lead_state.INTAKE_REASONS if s['by_primary'][r])
             or "none"))
    print(f"skipped by L2: qualified {s['skipped_l2'][ec.L2_QUALIFIED]}   not qualified "
          f"{s['skipped_l2'][ec.L2_NOT_QUALIFIED]}   unsure {s['skipped_l2'][ec.L2_UNSURE]}")
    print(f"skipped by L1: yes {s['skipped_l1']['yes']}   no {s['skipped_l1']['no']}   "
          f"unsure {s['skipped_l1']['unsure']}")
    g = s["g4"]
    print(f"G4 skipped leads with L2 qualified: {g['qualified']}   {gates['G4']}   "
          f"(L2 unsure among skips: {g['unsure']})")
    if g["decided"]:
        hi = wilson(g["qualified"], g["decided"])[1]
        print(f"G4 qualified among skipped leads with a decided L2: {g['qualified']}/{g['decided']}   Wilson 95% upper "
              f"bound {100 * hi:.1f}%   (weak evidence: {g['decided']} skipped leads cannot show a low rate)")
    else:
        print("G4 qualified among skipped leads with a decided L2: 0/0   Wilson bound n/a (no decided skips)")
    print("candidate rules (sample)   flagged   L2 q/nq/unsure   L1 yes/no/unsure   B8 eligible")
    for r in s["rules"]:
        print(f"  {r['rule']:<24}{r['flagged']:>7}   {tri(r['l2'], L2_VALUES):<14}   {tri(r['l1'], L1_VALUES):<16}   "
              f"{'yes' if r['b8_eligible'] else 'no'}")
    a = s["agree"]
    print(f"reason agreement, skipped L2 not qualified (informational): primary reason {a['primary']} of {a['n']}   "
          f"any reason {a['any']} of {a['n']}")
    print("gates:")
    d = g1["duplicates"]
    print(f"  G1 {gates['G1']}   second pass inserted "
          f"{'n/a' if g1['second_inserted'] is None else g1['second_inserted']}   overture runs {g1['overture_runs']}   "
          f"duplicate groups {d['lower_lead_key']}/{d['overture_id']}/{d['place_id']}")
    print(f"  G2 {gates['G2']}   frame {len(g2['db_keys'])} vs protocol-literal {len(g2['literal_keys'])}   "
          f"sha256 equal {g2['equal']}")
    print(f"  G3 {gates['G3']}   field-evidence failures {g3}")
    print(f"  G4 {gates['G4']}")
    print(f"  G5 {gates['G5']}")
    print(f"  G6 {gates['G6']}" + ("" if g6_missed is None else f"   missed merges {g6_missed}"))
    print("  G7 by test: eval/test_option_c.py")


def write_rows(out_dir, keys, labels, results, attrs, sources_of, summary):
    """rows.csv (one row per sample lead, draw order; lead keys and labels, no names) and summary.json."""
    os.makedirs(out_dir)                          # refuses an existing folder
    with open(os.path.join(out_dir, "rows.csv"), "x", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lead_key", "source", "L1", "L2", "L2_reason_code", "L2_undecided_test", "intake_decision",
                    "intake_reasons", "primary_reason", "operating_status", "status", "route"])
        for k in keys:
            intake = results[k].get("intake") or {}
            rs = list(intake.get("reasons") or [])
            lab = labels[k]
            w.writerow([k, sources_of[k], lab[L1], lab[L2], lab[REASON], lab["L2 undecided test"],
                        intake.get("decision") or "", "|".join(rs), rs[0] if rs else "",
                        attrs[k].get("operating_status") or "", results[k].get("status") or "",
                        results[k].get("route") or ""])
    ec.write_new_text(os.path.join(out_dir, "summary.json"), json.dumps(summary, indent=1, sort_keys=True) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    ap.add_argument("--graph-run", required=True, dest="graph_run")
    ap.add_argument("--parquet", default=ec.DEFAULT_PARQUET, help="the NC/SC pull, for G2")
    ap.add_argument("--db", help="e2e database (default: the area's e2e.db)")
    ap.add_argument("--sample")
    ap.add_argument("--worksheet")
    ap.add_argument("--freeze-file")
    ap.add_argument("--g6-result")
    ap.add_argument("--g6-review")
    ap.add_argument("--out-dir", help="row-level output folder (default: <area folder>/score/<graph run id>)")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: Charlotte dev scoring only (--area {ec.CHARLOTTE_AREA}).")
        return EXIT_STOP
    if not RUN_ID_RE.fullmatch(a.graph_run):
        print("STOP: --graph-run may hold letters, digits, '.', '_' and '-' only.")
        return EXIT_STOP
    conn = None
    try:
        folder = ec.area_folder(a.area)
        out_dir = ec.require_ignored(a.out_dir or os.path.join(folder, SCORE_DIR, a.graph_run))
        if os.path.exists(out_dir):
            raise Stop("the score folder for this graph run already exists; it is never overwritten.")
        fr, ws_bytes = read_inputs(a.freeze_file or os.path.join(folder, ec.FREEZE_FILE),
                                   a.worksheet or os.path.join(folder, ec.WORKSHEET_FILE),
                                   a.sample or os.path.join(folder, ec.SAMPLE_FILE))         # (a)
        ws_lines = worksheet_lines(fr)
        conn = ec.open_db_ro(a.db or ec.default_db(a.area))
        sample, frame = check_sample(fr, a.sample or os.path.join(folder, ec.SAMPLE_FILE), conn, a.area)   # (b)
        keys = sample["keys"]
        labels = read_label_dict(ws_bytes, keys)                                                # (c)
        results = read_results(conn, a.graph_run, keys)                                         # (d)
        attrs = read_attrs(conn, keys)
        sources = frame_sources(conn, frame)
        sources_of = {k: conn.execute("SELECT source FROM leads WHERE lead_key = ?", (k,)).fetchone()["source"]
                      for k in keys}
        s = score(keys, labels, results, attrs)
        g1 = evf.g1_report(conn, a.area)
        g2 = ec.g2_compare(conn, a.area, a.parquet)
        g3 = e2e_db.evidence_check(conn, frame, quiet=True)
        g6_status, g6_missed = read_g6(a.g6_result or os.path.join(folder, g6.RESULT_FILE),
                                       a.g6_review or os.path.join(folder, g6.REVIEW_FILE),
                                       e2e_db.frame_sha256(frame))
    except Stop as e:
        print(f"STOP: {e}")
        return EXIT_STOP
    except (KeyError, ValueError, OSError, sqlite3.Error, zipfile.BadZipFile) as e:
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    except Exception as e:                        # a DuckDB read error: never echo row content
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    finally:
        if conn is not None:
            conn.close()

    gates = {"G1": "PASS" if g1["pass"] else "FAIL", "G2": "PASS" if g2["equal"] else "FAIL",
             "G3": "PASS" if g3 == 0 else "FAIL", "G4": g4_gate(s),
             "G5": "PASS" if s["g5"]["pass"] else "FAIL", "G6": g6_status, "G7": "by test"}
    print_report(a.area, a.graph_run, sources, s, gates, g1, g2, g3, g6_missed, ws_lines)
    failed = [g for g, v in gates.items() if v == "FAIL"]
    not_computed = [f"{g} {v}" for g, v in gates.items() if v not in ("PASS", "FAIL")]
    summary = {"area": a.area, "graph_run": a.graph_run, "frame_sha256": e2e_db.frame_sha256(frame),
               "sample_sha256": sample["sample_sha256"], "worksheet_sha256": fr["worksheet_sha256"],
               "gates": gates, "sample": s["n"], "l1": dict(s["l1"]), "l2": dict(s["l2"]), "kept": s["kept"],
               "skipped": s["skipped"], "kept_qualified": s["kept_qualified"], "skips_by_reason": dict(s["by_reason"]),
               "skips_by_primary": dict(s["by_primary"]), "skipped_l2": dict(s["skipped_l2"]),
               "skipped_l1": dict(s["skipped_l1"]), "g4": s["g4"], "g5": {**s["g5"]},
               "rules": [{**r, "l1": dict(r["l1"]), "l2": dict(r["l2"])} for r in s["rules"]], "agree": s["agree"],
               "frame_sources": dict(sources), "g3_failures": g3, "g6_missed_merges": g6_missed}
    try:
        write_rows(out_dir, keys, labels, results, attrs, sources_of, summary)
    except (FileExistsError, OSError) as e:
        print(f"STOP: row-level output not written ({type(e).__name__}); nothing overwritten.")
        return EXIT_STOP
    print(f"row-level output written: {s['n']} rows, summary.json")
    if failed:
        print(f"RESULT FAIL: {', '.join(failed)}" + (f"   not computed: {', '.join(not_computed)}"
                                                    if not_computed else ""))
        return EXIT_FAIL
    print("RESULT PASS: every computable gate passes" + (f"   not computed: {', '.join(not_computed)}"
                                                         if not_computed else ""))
    return EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
