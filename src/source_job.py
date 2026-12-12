"""Phase 2 sourcing job (plan sections 3 to 5): pull an area's Overture frame, load it into the e2e database.

    venv\\Scripts\\python src\\source_job.py pull --area charlotte_dev --release 2026-11-18.0 --allow-network
    venv\\Scripts\\python src\\source_job.py load --area charlotte_dev --release 2026-11-18.0 [--retrieved-at YYYY-MM-DD]
    venv\\Scripts\\python src\\source_job.py run  --area charlotte_dev --release 2026-11-18.0 --allow-network

pull   the only network step (anonymous read of the public Overture bucket, $0). Refuses without --allow-network.
load   offline: reads the frame parquet through source_overture.offline_connection(), converts every row with
       source_overture.row_to_lead, and in ONE transaction writes leads and lead_fields (idempotent upserts), the
       frame members, the B6 address groups (e2e_db.recompute_address_groups: source_match.dedupe over the area's
       whole frame, which also holds the gpl: leads of every option_c run) and one source_runs row.
       Then writes the review files (lead_keys only) and runs the field evidence check.
run    pull, then load.

Files, all under the area's data folder (inside <repo>/data/, gitignored):
    frame_<area>_<release>.parquet    the pulled frame
    e2e.db                            the e2e database (never leads.db)
    review/<run_id>_numbers_differ.json, review/<run_id>_not_clique.json

Console: counts only, never a business or owner name.
STOP rules: if every lead in the frame has source_license "[]" (the license subfield may be absent from the source),
the load is rolled back (nothing written), a STOP line is printed and the exit code is non-zero. An evidence-check
failure count above 0 also exits non-zero (the load stays committed).
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import platform
import subprocess
import sys
import uuid

import e2e_db
import paths
import source_areas
import source_overture

EXIT_OK = 0
EXIT_STOP = 2
EXIT_EVIDENCE = 3
EMPTY_LICENSE = "[]"
NUMBERS_DIFFER_LABEL = "same street and ZIP, numbers differ"
NOT_CLIQUE_LABEL = "linked but not a clique"


class LoadStop(Exception):
    """A STOP rule fired inside the load transaction; everything was rolled back."""


# ------------------------------------------------------------------------------------------------- helpers

def area_data_dir(area, data_dir=None):
    """The area's data folder (checked to sit inside <repo>/data/), or the given folder (tests use a temp one)."""
    return os.path.abspath(data_dir) if data_dir is not None else area.data_path()


def frame_path(data_dir, area, release):
    return os.path.join(data_dir, f"frame_{area.name}_{source_overture.check_release(release)}.parquet")


def db_path(data_dir):
    return os.path.join(data_dir, "e2e.db")


def review_dir(data_dir):
    return os.path.join(data_dir, "review")


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit():
    """HEAD of the repo (local git only), or None."""
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=paths.ROOT, capture_output=True, text=True,
                             timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def check_date(v):
    if not isinstance(v, str):
        raise ValueError("retrieved_at must be YYYY-MM-DD")
    try:
        if _dt.date.fromisoformat(v).isoformat() != v:
            raise ValueError
    except ValueError:
        raise ValueError("retrieved_at must be YYYY-MM-DD") from None
    return v


def new_run_id(kind="overture"):
    return f"{kind}-{_dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"


def read_frame(path):
    """Rows of the frame parquet (dicts of SELECTED_COLUMNS) and the DuckDB version, through an offline connection.
    Stops before reading if a selected column is missing."""
    import duckdb
    con = source_overture.offline_connection()
    try:
        p = os.path.abspath(path).replace("\\", "/")
        source_overture.require_columns(con, p)
        rows = source_overture.fetch_rows(
            con, f"SELECT {', '.join(source_overture.SELECTED_COLUMNS)} FROM read_parquet($p)", {"p": p})
    finally:
        con.close()
    return rows, duckdb.__version__


def convert_rows(rows, release, retrieved_at):
    """(rowsets, rejected): a row the converter refuses (no id) is counted rejected."""
    rowsets, rejected = [], 0
    for r in rows:
        try:
            conv = source_overture.row_to_lead(r, release, retrieved_at)
        except ValueError:
            rejected += 1
            continue
        rowsets.append(e2e_db.rows_from_converter(conv))
    return rowsets, rejected


def write_review(folder, run_id, name, sets):
    """One review file: {run_id, kind, sets: [[lead_key, ...], ...]} (lead_keys only)."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{run_id}_{name}.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"run_id": run_id, "kind": name, "sets": [sorted(s) for s in sets]}, f, indent=1, sort_keys=True)
        f.write("\n")
    return path


# ---------------------------------------------------------------------------------------------------- load

def load(area, release, frame=None, data_dir=None, retrieved_at=None, run_id=None):
    """Load one frame parquet into the area's e2e database. Returns a summary dict with 'exit' (0, EXIT_STOP or
    EXIT_EVIDENCE). Prints counts only."""
    source_overture.check_release(release)
    retrieved_at = check_date(retrieved_at or _dt.date.today().isoformat())
    folder = area_data_dir(area, data_dir)
    frame = os.path.abspath(frame or frame_path(folder, area, release))
    if not os.path.isfile(frame):
        print("STOP: frame file not found; run the pull first.")
        return {"exit": EXIT_STOP}
    run_id = run_id or new_run_id("overture")
    started = e2e_db.now_utc()
    rows, duckdb_version = read_frame(frame)
    rowsets, conv_rejected = convert_rows(rows, release, retrieved_at)
    sql, _ = source_overture.build_query(area, source_overture.s3_glob(release))

    conn = e2e_db.open_db(db_path(folder))
    try:
        try:
            with e2e_db.transaction(conn):
                e2e_db.insert_run(conn, {
                    "run_id": run_id, "area": area.name, "kind": "overture", "release": release,
                    "frame_file": os.path.basename(frame), "frame_file_sha256": file_sha256(frame),
                    "query_sha256": source_overture.query_sha256(sql), "code_commit": git_commit(),
                    "python_version": platform.python_version(), "duckdb_version": duckdb_version,
                    "started_at": started})
                up = e2e_db.upsert_leads(conn, rowsets, area.name, run_id, started)
                keys = up["keys"]
                e2e_db.add_frame_members(conn, run_id, keys)
                # B6 over the area's whole frame: this run's leads plus every option_c run's gpl: leads (the same
                # as this run's leads when the area has no option_c run).
                dd = e2e_db.recompute_address_groups(conn, area.name, run_id)["dedupe"]
                n_empty = sum(1 for rs in up["written"] if rs["lead"]["source_license"] == EMPTY_LICENSE)
                if n_empty == len(keys):           # every lead (also when there are none): roll back, STOP
                    raise LoadStop(len(keys))
                rejected = up["rejected"] + conv_rejected
                fsha = e2e_db.frame_sha256(keys)
                e2e_db.finish_run(conn, run_id, e2e_db.now_utc(), len(rows), up["inserted"], up["updated"],
                                  up["unchanged"], rejected, fsha)
        except LoadStop as stop:
            n = stop.args[0]
            print(f'rows read {len(rows)}   leads {n}   source_license "[]": {n}')
            print('STOP: every lead has source_license "[]" (the license subfield may be absent from the source). '
                  "Nothing was written. Tell Marvin.")
            return {"exit": EXIT_STOP, "run_id": run_id, "rows_read": len(rows), "stopped": "license"}

        rdir = review_dir(folder)
        nd_path = write_review(rdir, run_id, "numbers_differ", dd["numbers_differ_sets"])
        nc_path = write_review(rdir, run_id, "not_clique", dd["not_clique_sets"])
        failures = e2e_db.evidence_check(conn, keys, quiet=True)
        summary = {
            "exit": EXIT_OK, "run_id": run_id, "rows_read": len(rows), "inserted": up["inserted"],
            "updated": up["updated"], "unchanged": up["unchanged"], "rejected": rejected, "leads": len(keys),
            "groups": len(dd["groups"]), "numbers_differ_sets": len(dd["numbers_differ_sets"]),
            "not_clique_sets": len(dd["not_clique_sets"]), "empty_license": n_empty,
            "evidence_failures": failures, "frame_sha256": fsha, "review_files": [nd_path, nc_path],
        }
    finally:
        conn.close()

    print(f"area {area.name}   release {release}   run {run_id}")
    print(f"rows read {summary['rows_read']}   inserted {summary['inserted']}   updated {summary['updated']}   "
          f"unchanged {summary['unchanged']}   rejected {summary['rejected']}   leads {summary['leads']}")
    print(f"groups {summary['groups']}   {NUMBERS_DIFFER_LABEL}: {summary['numbers_differ_sets']}   "
          f"{NOT_CLIQUE_LABEL}: {summary['not_clique_sets']}")
    print(f'source_license "[]": {n_empty}   evidence failures: {failures}   frame sha256 {fsha}')
    if failures:
        print("STOP: the field evidence check failed on stored fields (must be 0). Tell Marvin.")
        summary["exit"] = EXIT_EVIDENCE
    return summary


# ----------------------------------------------------------------------------------------------------- CLI

def build_parser():
    p = argparse.ArgumentParser(description="Phase 2 sourcing job (counts only).")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("pull", "load", "run"):
        s = sub.add_parser(name)
        s.add_argument("--area", required=True)
        s.add_argument("--release", required=True, help="Overture release, e.g. 2026-11-18.0 (no default)")
        if name in ("pull", "run"):
            s.add_argument("--allow-network", dest="allow_network", action="store_true",
                           help="required: the pull reads the public Overture bucket")
        if name in ("load", "run"):
            s.add_argument("--retrieved-at", dest="retrieved_at", default=None,
                           help="ISO date stored on every field (default: today)")
        if name == "load":
            s.add_argument("--frame", default=None, help="frame parquet (default: the pulled file)")
    return p


def main(argv=None, data_dir=None):
    """CLI entry. data_dir overrides the area's data folder (tests only; the CLI has no such flag)."""
    args = build_parser().parse_args(argv)
    try:
        area = source_areas.get_area(args.area)
        source_overture.check_release(args.release)
    except (KeyError, ValueError) as e:
        print(f"STOP: {e}")
        return EXIT_STOP
    folder = area_data_dir(area, data_dir)

    if args.cmd in ("pull", "run"):
        if not args.allow_network:
            print("STOP: pull needs --allow-network (anonymous read of the public Overture bucket). Nothing was done.")
            return EXIT_STOP
        res = source_overture.pull(area, args.release, frame_path(folder, area, args.release), allow_network=True)
        if not res.get("ok"):
            return EXIT_STOP
        if args.cmd == "pull":
            return EXIT_OK

    try:
        summary = load(area, args.release, frame=getattr(args, "frame", None), data_dir=folder,
                       retrieved_at=args.retrieved_at)
    except ValueError as e:
        print(f"STOP: {type(e).__name__}: {e}")
        return EXIT_STOP
    return summary["exit"]


if __name__ == "__main__":
    sys.exit(main())
