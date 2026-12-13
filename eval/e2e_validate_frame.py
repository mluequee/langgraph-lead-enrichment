"""Validate the Charlotte dev frame in the e2e database (protocol section 4.2 step 2; Appendix B9 G1 and G2).
Read-only. Console: counts, hashes, release string, True/False and PASS/FAIL only; never a name.

    python eval/e2e_validate_frame.py --area charlotte_dev
    python eval/e2e_validate_frame.py --compare-last-two --area charlotte_dev

Mode A (default; charlotte_dev only): frame size, Overture count, option C count, release string, frame hash, and G2:
the database frame (e2e_db.union_frame_keys) against the protocol-literal frame rebuilt from the on-disk NC/SC
parquet (e2e_common.literal_frame_keys), both hashed with e2e_db.frame_sha256. Exit 0 only when equal.
If they differ, nothing is adjusted on either side: report it.

Mode B (--compare-last-two): G1 over the area's last two overture source_runs: the second run inserted 0 leads, and
no lead_key (case-folded), Overture id or Place ID appears twice in the database (e2e_db.duplicate_groups).
Exit 0 only on PASS.

Exit codes: 0 pass, 1 fail, 2 stop (missing file, unknown area, unreadable database).
"""
import argparse
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
from e2e_common import e2e_db                     # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_STOP = 0, 1, 2


def frame_report(conn, area_name, parquet):
    """Mode A numbers as a dict (no keys in it)."""
    g2 = ec.g2_compare(conn, area_name, parquet)
    keys = g2["db_keys"]
    return {"frame_size": len(keys),
            "overture": sum(1 for k in keys if k.startswith("ovt:")),
            "option_c": sum(1 for k in keys if k.startswith(e2e_db.OPTION_C_PREFIX)),
            "release": ec.frame_release(conn, area_name),
            "frame_sha256": g2["db_hash"], "literal_size": len(g2["literal_keys"]),
            "literal_sha256": g2["literal_hash"], "equal": g2["equal"]}


def g1_report(conn, area_name):
    """Mode B numbers as a dict: runs, second-run inserted, duplicate counts, pass."""
    rs = e2e_db.runs(conn, area=area_name, kind="overture")
    dup = e2e_db.duplicate_groups(conn)
    if len(rs) < 2:
        return {"overture_runs": len(rs), "second_inserted": None, "duplicates": dup, "pass": False}
    second = rs[-1]["inserted"]
    ok = second == 0 and all(v == 0 for v in dup.values())
    return {"overture_runs": len(rs), "second_inserted": second, "duplicates": dup, "pass": ok}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    ap.add_argument("--compare-last-two", action="store_true", help="G1 over the last two overture runs")
    ap.add_argument("--db", help="e2e database (default: the area's e2e.db)")
    ap.add_argument("--parquet", default=ec.DEFAULT_PARQUET, help="the NC/SC pull (mode A)")
    a = ap.parse_args(argv)
    try:
        db = a.db or ec.default_db(a.area)
        if not a.compare_last_two and a.area != ec.CHARLOTTE_AREA:
            print(f"STOP: mode A rebuilds the protocol-literal Charlotte frame; only --area {ec.CHARLOTTE_AREA}.")
            return EXIT_STOP
        conn = ec.open_db_ro(db)
    except (KeyError, ValueError, FileNotFoundError, sqlite3.Error) as e:
        print(f"STOP: {type(e).__name__}: {e}")
        return EXIT_STOP
    try:
        if a.compare_last_two:
            r = g1_report(conn, a.area)
            d = r["duplicates"]
            print(f"area {a.area}   overture runs {r['overture_runs']}")
            if r["second_inserted"] is None:
                print("second run inserted: n/a (fewer than two overture runs)")
            else:
                print(f"second run inserted {r['second_inserted']}")
            print(f"duplicate groups: lead_key {d['lower_lead_key']}   overture_id {d['overture_id']}   "
                  f"place_id {d['place_id']}")
            print("G1 " + ("PASS" if r["pass"] else "FAIL"))
            return EXIT_PASS if r["pass"] else EXIT_FAIL
        r = frame_report(conn, a.area, a.parquet)
    except (FileNotFoundError, ValueError, sqlite3.Error) as e:
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    except Exception as e:                        # a DuckDB read error: never echo row content
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    finally:
        conn.close()
    print(f"area {a.area}   release {r['release']}")
    print(f"frame size {r['frame_size']}   overture {r['overture']}   option C {r['option_c']}")
    print(f"frame sha256 {r['frame_sha256']}")
    print(f"protocol-literal frame size {r['literal_size']}   sha256 {r['literal_sha256']}")
    print(f"G2 equal {r['equal']}")
    if not r["equal"]:
        print("G2 FAIL: the database frame differs from the protocol-literal frame. Do not adjust either side; "
              "report it.")
    return EXIT_PASS if r["equal"] else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
