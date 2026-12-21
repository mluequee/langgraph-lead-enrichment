"""Free checks for eval/e2e_filter_counts.py. Offline (e2e_offline guard, which tests itself); synthetic area from
e2e_score_fixtures (one planted lead per intake rule) in a temp folder. Prints check names and counts only.

    python eval/test_e2e_filter_counts.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: keys and network guard)

check = off.Checker()
for label, ok in off.self_test():
    check(label, ok)

import e2e_score_fixtures as sf                   # noqa: E402  (puts src/ on the path)
import e2e_db                                     # noqa: E402
import e2e_filter_counts as efc                   # noqa: E402
import source_intake                              # noqa: E402

TMP = tempfile.mkdtemp(prefix="test_e2e_filter_counts_")
try:
    D = os.path.join(TMP, "area")
    area, _t, exc = off.captured(lambda: sf.build_area(D, TMP))
    check("setup: the synthetic area loaded twice (exit 0 both)",
          exc is None and [s["exit"] for s in area["summaries"]] == [0, 0])

    def run(*argv):
        return off.captured(lambda: efc.main(list(argv)))

    rc, out, exc = run("--area", "charlotte_dev", "--db", area["db"])
    check("exit 0 on the synthetic frame", exc is None and rc == 0)
    check("frame line: 18 leads, 18 Overture, 0 option C", "frame 18   overture 18   option C 0" in out)
    def line(label, sk, fl, pr):
        return f"  {label:<18}{sk:>5}   {fl:>5}   {pr:>7}"

    check("header: skips, flags and primary columns", "rule                skips   flags   primary" in out)
    # Protocol B12: closed and brand skip; at-name, denylist, shared domain and duplicate address are flags only.
    WANT = {"at-name": (0, 1, 0), "denylist": (0, 1, 0), "closed": (1, 0, 1), "brand": (1, 0, 1),
            "shared domain": (0, 4, 0), "duplicate address": (0, 2, 0)}
    for label, (sk, fl, pr) in WANT.items():
        check(f"rule {label}: skips {sk}, flags {fl}, primary {pr}", line(label, sk, fl, pr) in out)
    check("skipped 2, kept 16 (flagged leads are kept)", "skipped 2   kept 16" in out)
    check("region values: NC 16, US-NC 1, a long value masked as <long> 1",
          "addresses[1].region values (Overture leads): <long> 1   NC 16   US-NC 1" in out)
    check("the long region value itself is never printed", "SOUTHCAROLINA" not in out)

    # Two reasons on one lead: brand + closed on the same record counts under both, primary once.
    saved = source_intake.decide

    def two(state):
        d = saved(state)
        if state["lead_key"] == sf.KEY["brand"]:
            return {"decision": "skip", "reasons": [source_intake.INTAKE_CLOSED, source_intake.INTAKE_BRAND],
                    "flags": [source_intake.INTAKE_DUPLICATE_ADDRESS]}
        return d

    source_intake.decide = two
    try:
        rc, out2, exc = run("--area", "charlotte_dev", "--db", area["db"])
    finally:
        source_intake.decide = saved
    check("a lead with two reasons counts under both rules; primary counts once; its flag counts as a flag",
          rc == 0 and line("closed", 2, 0, 2) in out2 and line("brand", 1, 0, 0) in out2
          and line("duplicate address", 0, 3, 0) in out2 and "skipped 2   kept 16" in out2)

    # Delegation: every decision comes from source_intake.decide (no copy of a rule in the script).
    calls = []

    def stub(state):
        calls.append(state["lead_key"])
        return {"decision": "skip", "reasons": [source_intake.INTAKE_BRAND], "flags": []}

    source_intake.decide = stub
    try:
        rc, out3, exc = run("--area", "charlotte_dev", "--db", area["db"])
    finally:
        source_intake.decide = saved
    check("delegation: source_intake.decide is called once per frame lead",
          rc == 0 and sorted(calls) == sf.ALL_KEYS)
    check("delegation: the counts follow decide() alone (stub skips every lead as brand, nothing else)",
          line("brand", 18, 0, 18) in out3 and line("closed", 0, 0, 0) in out3
          and line("duplicate address", 0, 0, 0) in out3 and "skipped 18   kept 0" in out3)

    def stub_flag(state):
        return {"decision": "keep", "reasons": [], "flags": [source_intake.INTAKE_AT_NAME]}

    source_intake.decide = stub_flag
    try:
        rc, out5, exc = run("--area", "charlotte_dev", "--db", area["db"])
    finally:
        source_intake.decide = saved
    check("delegation: flags follow decide() alone and never count as skips (stub flags every lead at-name)",
          rc == 0 and line("at-name", 0, 18, 0) in out5 and line("closed", 0, 0, 0) in out5
          and "skipped 0   kept 18" in out5)
    old_min = source_intake.SHARED_DOMAIN_MIN
    source_intake.SHARED_DOMAIN_MIN = 5
    try:
        rc, out4, exc = run("--area", "charlotte_dev", "--db", area["db"])
    finally:
        source_intake.SHARED_DOMAIN_MIN = old_min
    check("delegation: moving source_intake's shared-domain threshold to 5 moves the flag count to 0",
          rc == 0 and line("shared domain", 0, 0, 0) in out4 and "skipped 2   kept 16" in out4)

    # The state is the one e2e_run builds: domain_frame_count and address_group come from e2e_db.lead_to_state.
    conn = e2e_db.connect(area["db"])
    st = e2e_db.lead_to_state(conn, sf.KEY["sh1"], "x", None)
    conn.close()
    check("the shared-domain lead's state carries domain_frame_count 4 (lead_to_state)",
          st["source_attrs"].get("domain_frame_count") == 4)

    before = open(area["db"], "rb").read()
    run("--area", "charlotte_dev", "--db", area["db"])
    check("read-only: the database file is byte-identical after a run", open(area["db"], "rb").read() == before)

    rc, out, exc = run("--area", "nashville_holdout", "--db", area["db"])
    check("any other area is refused (exit 2)", rc == 2 and "STOP" in out)
    rc, out, exc = run("--area", "charlotte_dev", "--db", os.path.join(TMP, "absent.db"))
    check("a missing database stops (exit 2) and is not created",
          rc == 2 and not os.path.exists(os.path.join(TMP, "absent.db")))

    everything = "\n".join(off.OUT)
    check("no invented name or coined word in any captured output",
          not any(n.lower() in everything.lower() for n in sf.NAMES))
    check("no lead key and no Place ID in any captured output",
          "ovt:" not in everything and "sc-" not in everything and sf.DENY not in everything)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

sys.exit(check.finish())
