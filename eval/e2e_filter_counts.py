"""Count what each intake rule flags on the Charlotte dev frame (plan section 7, step 1; protocol Appendix B8).
Read-only. Console: counts, reason codes and region codes only; never a name or a lead key.

    python eval/e2e_filter_counts.py --area charlotte_dev

charlotte_dev only. For every lead of the area's frame (e2e_db.union_frame_keys), the lead state is built exactly as
e2e_run builds it (e2e_db.lead_to_state) and decided by source_intake.decide, the function the graph's intake node
calls. No rule is written here: the counts are whatever decide() returns.

Printed: frame size by source; per rule (at-name, denylist, closed, brand, shared domain, duplicate address) how many
frame leads it fires on as a skip reason, how many as a flag (protocol B12: closed and brand skip, the other four
are flag-only) and how many have it as their primary skip reason (a lead counts under every code it carries); leads
skipped overall and kept; the distinct addresses[1].region values of the Overture leads with counts (the stored
region field, which the Overture converter takes from the first address). A region value longer than 6 characters
prints as <long>; no value prints as <none>.

Exit codes: 0 printed, 2 stop (other area, missing or unreadable database, no frame).
"""
import argparse
import os
import sqlite3
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
from e2e_common import e2e_db                     # noqa: E402
import lead_state                                 # noqa: E402
import source_intake                              # noqa: E402

EXIT_OK, EXIT_STOP = 0, 2
RULE_LABELS = [  # (reason code, console label), in source_intake's fixed order
    (lead_state.INTAKE_AT_NAME, "at-name"),
    (lead_state.INTAKE_DENYLIST, "denylist"),
    (lead_state.INTAKE_CLOSED, "closed"),
    (lead_state.INTAKE_BRAND, "brand"),
    (lead_state.INTAKE_SHARED_DOMAIN, "shared domain"),
    (lead_state.INTAKE_DUPLICATE_ADDRESS, "duplicate address"),
]
REGION_MAX = 6
RUN_ID = "filter-counts"                          # lead_to_state needs a run id; nothing is written


def region_label(value):
    if value is None or str(value).strip() == "":
        return "<none>"
    v = str(value)
    return "<long>" if len(v) > REGION_MAX else v


def count(conn, area_name):
    """Counts over the area's frame; every decision comes from source_intake.decide on e2e_db.lead_to_state."""
    keys = e2e_db.union_frame_keys(conn, area_name)
    skips, flags, primary, regions = Counter(), Counter(), Counter(), Counter()
    skipped = 0
    for k in keys:
        state = e2e_db.lead_to_state(conn, k, RUN_ID, None)
        d = source_intake.decide(state)
        reasons = list(d["reasons"])
        skips.update(set(reasons))
        flags.update(set(d["flags"]))
        if d["decision"] == "skip":
            skipped += 1
            primary[reasons[0]] += 1
        if k.startswith("ovt:"):
            regions[region_label((state.get("region") or {}).get("value"))] += 1
    return {"frame": len(keys), "overture": sum(1 for k in keys if k.startswith("ovt:")),
            "option_c": sum(1 for k in keys if k.startswith(e2e_db.OPTION_C_PREFIX)),
            "skips": skips, "flags": flags, "primary": primary, "skipped": skipped, "kept": len(keys) - skipped,
            "regions": regions}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    ap.add_argument("--db", help="e2e database (default: the area's e2e.db)")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: Charlotte dev frame only (--area {ec.CHARLOTTE_AREA}).")
        return EXIT_STOP
    try:
        conn = ec.open_db_ro(a.db or ec.default_db(a.area))
    except (KeyError, ValueError, OSError, sqlite3.Error) as e:
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    try:
        r = count(conn, a.area)
    except Exception as e:                        # never echo a field value
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    finally:
        conn.close()
    if not r["frame"]:
        print("STOP: the area has no frame (no overture run).")
        return EXIT_STOP
    print(f"area {a.area}   frame {r['frame']}   overture {r['overture']}   option C {r['option_c']}")
    print("rule                skips   flags   primary")
    for code, label in RULE_LABELS:
        print(f"  {label:<18}{r['skips'][code]:>5}   {r['flags'][code]:>5}   {r['primary'][code]:>7}")
    print(f"skipped {r['skipped']}   kept {r['kept']}")
    print("addresses[1].region values (Overture leads): "
          + "   ".join(f"{v} {n}" for v, n in sorted(r["regions"].items())))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
