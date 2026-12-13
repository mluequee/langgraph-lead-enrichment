"""Draw the Charlotte dev sample (protocol sections 2.1, 4.2 and 4.3). Console: counts and hashes only.

    python eval/e2e_draw.py --area charlotte_dev

charlotte_dev only: any other area is refused (the holdout draw is a later, separate step with its own seed).
Steps, in order:
1. The output path (default <area folder>/sample.json) must be inside data/ and git-ignored (git check-ignore), and
   must not exist yet. Nothing is ever overwritten.
2. The area's frame keys come from the database (e2e_db.union_frame_keys), opened read-only.
3. Their hash must equal the protocol-literal frame hash (e2e_common.g2_compare, the same code as G2). If not:
   STOP, nothing written, nothing adjusted.
4. e2e_common.draw(keys, CHARLOTTE_SEED, SAMPLE_K).
5. sample.json: keys in draw order, seed, k, area, release, frame size, frame sha256, drawn count, sample sha256.

Exit codes: 0 written, 1 frame hash mismatch, 2 stop (refused area, existing file, path not ignored, missing input).
"""
import argparse
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402

EXIT_OK, EXIT_MISMATCH, EXIT_STOP = 0, 1, 2


def build_sample(conn, area_name, parquet):
    """(sample dict, g2 dict). sample is None when the frame differs from the protocol-literal frame."""
    g2 = ec.g2_compare(conn, area_name, parquet)
    if not g2["equal"]:
        return None, g2
    keys = ec.draw(g2["db_keys"], ec.CHARLOTTE_SEED, ec.SAMPLE_K)
    return {"area": area_name, "seed": ec.CHARLOTTE_SEED, "k": ec.SAMPLE_K,
            "release": ec.frame_release(conn, area_name), "frame_size": len(g2["db_keys"]),
            "frame_sha256": g2["db_hash"], "drawn": len(keys), "sample_sha256": ec.sample_sha256(keys),
            "keys": keys}, g2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", required=True)
    ap.add_argument("--db", help="e2e database (default: the area's e2e.db)")
    ap.add_argument("--parquet", default=ec.DEFAULT_PARQUET, help="the NC/SC pull, for the protocol-literal frame")
    ap.add_argument("--out", help="sample.json path (default: <area folder>/sample.json)")
    a = ap.parse_args(argv)
    if a.area != ec.CHARLOTTE_AREA:
        print(f"STOP: this script draws the Charlotte dev sample only (--area {ec.CHARLOTTE_AREA}). "
              "The holdout draw is a later, separate step.")
        return EXIT_STOP
    try:
        out = a.out or os.path.join(ec.area_folder(a.area), ec.SAMPLE_FILE)
        out = ec.require_ignored(out)
        if os.path.exists(out):
            print("STOP: sample.json already exists. A sample is drawn once; it is never overwritten.")
            return EXIT_STOP
        conn = ec.open_db_ro(a.db or ec.default_db(a.area))
    except (KeyError, ValueError, FileNotFoundError, sqlite3.Error) as e:
        print(f"STOP: {type(e).__name__}: {e}")
        return EXIT_STOP
    try:
        sample, g2 = build_sample(conn, a.area, a.parquet)
    except Exception as e:                        # a DuckDB read error or a missing parquet: never echo row content
        print(f"STOP: {type(e).__name__}")
        return EXIT_STOP
    finally:
        conn.close()
    print(f"frame size {len(g2['db_keys'])}   frame sha256 {g2['db_hash']}")
    print(f"protocol-literal frame size {len(g2['literal_keys'])}   sha256 {g2['literal_hash']}")
    if sample is None:
        print("STOP: the frame hash differs from the protocol-literal frame hash. Nothing was drawn or written. "
              "Do not adjust either side; report it.")
        return EXIT_MISMATCH
    try:
        ec.write_new_text(out, json.dumps(sample, indent=2) + "\n")
    except FileExistsError:
        print("STOP: sample.json already exists. A sample is drawn once; it is never overwritten.")
        return EXIT_STOP
    print(f"seed {sample['seed']}   k {sample['k']}   drawn {sample['drawn']}   release {sample['release']}")
    print(f"sample sha256 {sample['sample_sha256']}")
    print(f"sample.json written   file sha256 {ec.file_sha256(out)}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
