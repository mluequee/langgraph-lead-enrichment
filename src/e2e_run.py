"""Phase 2 sourcing-fed lead graph run (plan P10): leads from the area's e2e database -> lead_graph.run_leads ->
graph_results. Counts only on the console.

    venv\\Scripts\\python src\\e2e_run.py --area charlotte_dev [--keys-file <path>] [--graph-run-id <id>] [--owner stub]

--area          required; a registered area (source_areas.AREAS) only.
--keys-file     one lead_key per line (blank lines ignored). Default: every lead in the area's frame
                (e2e_db.union_frame_keys: the latest overture run's frame_members plus the gpl: leads of every
                option_c run; with no option_c run, the overture frame as before). A key that is not a lead of the
                area, or a repeated key, is an error.
--graph-run-id  default graph-<UTC yyyymmddThhmmssZ>-<8 hex>. Letters, digits, '.', '_' and '-' only.
--owner         stub (default, $0) or live. live refuses to start unless --i-accept-cost is also given; it is the
                real Get Persons (Brave and Anthropic spend). Gemini is never touched here.
--resume        continue an interrupted run (protocol section 10: one resume, logged with its reason). Needs
                --graph-run-id of a run whose checkpoint file exists and that has NO graph_results rows, and
                --resume-reason "<text>" (letters, digits, spaces, '.', ',' and '-'; 5 to 120 characters, starting with a
                letter or digit). The same key selection as the first run is required: its key count and frame hash
                (<checkpoints>/<id>.keys.txt, written when the run started) must match. One line goes to
                <checkpoints>/<id>.resume.txt (created exclusively, before the run continues): a second resume of the
                same id is refused. lead_graph.run_leads(resume=True) then skips finished leads, continues unfinished
                ones from their checkpoint and runs leads with no checkpoint fresh.

Flow: open <area data folder>/e2e.db (it must exist: the sourcing job writes it), refuse a graph run id that already
has graph_results rows, refuse an existing checkpoint file <area data folder>/checkpoints/<graph run id>.sqlite, build
each lead's state with e2e_db.lead_to_state, run lead_graph.run_leads on a NEW checkpoint file, write every final
state with e2e_db.write_graph_result inside ONE transaction (a failure mid-write rolls back: 0 rows for the graph run
id, non-zero exit; the checkpoint file stays, so a rerun needs a new id), print counts. Every refusal happens before
anything is written. code_commit is
recorded as source_job records it (git rev-parse HEAD).

Console: counts, reason codes and the graph run id only; never a business name, an owner name or a lead key. Skip
lines count real skips only (protocol B12(a)); flag codes (B12(c)) get their own "flags by reason" line.
"""
import argparse
import asyncio
import collections
import datetime as _dt
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                   # run as a script from the repo root
    sys.path.insert(0, HERE)

import e2e_db              # noqa: E402
import lead_graph          # noqa: E402
import lead_state          # noqa: E402
import owner_node          # noqa: E402
import source_areas        # noqa: E402
import source_job          # noqa: E402

EXIT_OK = 0
EXIT_STOP = 2
RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
RESUME_REASON_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,-]{4,119}")
COST_FLAG = "--i-accept-cost"


def new_graph_run_id():
    return f"graph-{_dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"


def checkpoint_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.sqlite")


def keys_manifest_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.keys.txt")


def resume_log_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.resume.txt")


def keys_manifest_text(keys):
    """Count and frame hash of the run's keys (no lead key in it)."""
    return f"keys: {len(keys)}\nkeys_sha256: {e2e_db.frame_sha256(keys)}\n"


def write_exclusive(path, text):
    """A new file (refuses to overwrite)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def graph_run_rows(conn, graph_run_id):
    return conn.execute("SELECT count(*) FROM graph_results WHERE graph_run_id = ?", (graph_run_id,)).fetchone()[0]


def read_keys_file(path):
    """The lead keys of a keys file, in file order (blank lines and surrounding spaces ignored)."""
    with open(path, encoding="utf-8") as fh:
        return [line.strip() for line in fh if line.strip()]


def default_keys(conn, area_name):
    """The keys run when no keys file is given: the area's whole frame (e2e_db.union_frame_keys: the latest overture
    run's frame plus the gpl: leads of every option_c run), sorted. None when the area has no overture run."""
    if e2e_db.latest_overture_run_id(conn, area_name) is None:
        return None
    return e2e_db.union_frame_keys(conn, area_name)


def area_lead_keys(conn, area_name):
    return {r[0] for r in conn.execute("SELECT lead_key FROM leads WHERE area = ?", (area_name,))}


def summarize(states):
    """Counts of the final states: intake keep/skip/none, skips by reason (every skip reason, and the primary one),
    flags by code (B12(c): every lead's flags, kept or skipped; a flag never skips), status counts."""
    intake = collections.Counter()
    by_reason, by_primary, by_flag = collections.Counter(), collections.Counter(), collections.Counter()
    status = collections.Counter()
    for s in states:
        d = (s.get("intake") or {}).get("decision")
        intake[d if d in ("keep", "skip") else "none"] += 1
        if d == "skip":
            reasons = list((s.get("intake") or {}).get("reasons") or [])
            by_reason.update(reasons)
            if reasons:
                by_primary[reasons[0]] += 1
        by_flag.update(set((s.get("intake") or {}).get("flags") or []))
        status[s.get("status")] += 1
    return {"leads": len(states), "keep": intake["keep"], "skip": intake["skip"], "intake_none": intake["none"],
            "skips_by_reason": {r: by_reason[r] for r in lead_state.INTAKE_REASONS if by_reason[r]},
            "skips_by_primary": {r: by_primary[r] for r in lead_state.INTAKE_REASONS if by_primary[r]},
            "flags_by_reason": {r: by_flag[r] for r in lead_state.INTAKE_REASONS if by_flag[r]},
            "status": {k: status[k] for k in ("ok", "needs_review", "error", "running") if status[k]}}


def build_parser():
    p = argparse.ArgumentParser(description="Phase 2 lead graph run from the e2e database (counts only).")
    p.add_argument("--area", required=True)
    p.add_argument("--keys-file", dest="keys_file", default=None)
    p.add_argument("--graph-run-id", dest="graph_run_id", default=None)
    p.add_argument("--owner", choices=("stub", "live"), default="stub")
    p.add_argument(COST_FLAG, dest="accept_cost", action="store_true",
                   help="required with --owner live: the real owner stage spends money on every lead")
    p.add_argument("--resume", action="store_true",
                   help="continue an interrupted run from its checkpoint (one resume per graph run id)")
    p.add_argument("--resume-reason", dest="resume_reason", default=None,
                   help="required with --resume: why the run stopped (logged)")
    return p


def stop(msg):
    print(f"STOP: {msg}")
    return EXIT_STOP


def main(argv=None, data_dir=None, owner_runner=None):
    """CLI entry. data_dir and owner_runner are test hooks (the CLI has neither): data_dir replaces the area's data
    folder, owner_runner replaces the stub runner (it is never used with --owner live)."""
    args = build_parser().parse_args(argv)
    if args.owner == "live" and not args.accept_cost:
        return stop(f"--owner live needs {COST_FLAG} (the real owner stage spends money on every lead). "
                    "Nothing was done.")
    if args.resume_reason is not None and not args.resume:
        return stop("--resume-reason goes with --resume only. Nothing was done.")
    if args.resume:
        if args.graph_run_id is None:
            return stop("--resume needs the --graph-run-id of the interrupted run. Nothing was done.")
        if args.resume_reason is None or not RESUME_REASON_RE.fullmatch(args.resume_reason):
            return stop("--resume needs --resume-reason \"<text>\": letters, digits, spaces, '.', ',' and '-', "
                        "5 to 120 characters, starting with a letter or digit. Nothing was done.")
    try:
        area = source_areas.get_area(args.area)
    except KeyError as e:
        return stop(str(e))
    graph_run_id = args.graph_run_id or new_graph_run_id()
    if not RUN_ID_RE.fullmatch(graph_run_id):
        return stop("--graph-run-id may hold letters, digits, '.', '_' and '-' only (up to 128 characters)")

    folder = source_job.area_data_dir(area, data_dir)
    path = source_job.db_path(folder)
    if not os.path.isfile(path):
        return stop("no e2e database for this area; run the sourcing job load first. Nothing was written.")
    cp = checkpoint_path(folder, graph_run_id)

    conn = e2e_db.open_db(path)
    try:
        if graph_run_rows(conn, graph_run_id):
            return stop("this graph run id already has graph_results rows; use a new id. Nothing was written.")
        if args.resume:
            if not os.path.exists(cp):
                return stop("--resume: no checkpoint file for this graph run id. Nothing was written.")
            if os.path.exists(resume_log_path(folder, graph_run_id)):
                return stop("--resume: this graph run id was already resumed once (protocol section 10 allows one "
                            "resume). Nothing was written.")
        elif os.path.exists(cp):
            return stop("the checkpoint file for this graph run id already exists; use a new id. Nothing was written.")

        if args.keys_file is not None:
            try:
                keys = read_keys_file(args.keys_file)
            except OSError:
                return stop("the keys file could not be read. Nothing was written.")
            dupes = len(keys) - len(set(keys))
            if dupes:
                return stop(f"{dupes} repeated lead key(s) in the keys file. Nothing was written.")
            missing = len(set(keys) - area_lead_keys(conn, area.name))
            if missing:
                return stop(f"{missing} lead key(s) in the keys file are not leads of area {area.name}. "
                            "Nothing was written.")
        else:
            keys = default_keys(conn, area.name)
            if keys is None:
                return stop(f"area {area.name} has no overture source run; run the sourcing job load first. "
                            "Nothing was written.")
        if not keys:
            return stop("no leads to run. Nothing was written.")
        manifest, mp = keys_manifest_text(keys), keys_manifest_path(folder, graph_run_id)
        if args.resume:
            try:
                with open(mp, encoding="utf-8") as fh:
                    stored = fh.read()
            except OSError:
                return stop("--resume: the interrupted run's key manifest is missing, so its key selection cannot be "
                            "checked. Nothing was written.")
            if stored != manifest:
                return stop("--resume: the key selection differs from the interrupted run's (key count or frame "
                            "hash). Nothing was written.")
        elif os.path.exists(mp):
            return stop("a key manifest for this graph run id already exists; use a new id. Nothing was written.")

        if args.owner == "live":
            runner = owner_node.LiveRunner()
        else:
            runner = owner_runner if owner_runner is not None else owner_node.StubRunner()
        code_commit = source_job.git_commit()
        states = [e2e_db.lead_to_state(conn, k, graph_run_id, code_commit) for k in keys]
        try:
            if args.resume:
                write_exclusive(resume_log_path(folder, graph_run_id),
                                f"{e2e_db.now_utc()} resume of {graph_run_id}: keys {len(keys)} keys_sha256 "
                                f"{e2e_db.frame_sha256(keys)} code_commit {code_commit} reason: {args.resume_reason}\n")
            else:
                write_exclusive(mp, manifest)
        except FileExistsError:
            return stop("the resume log or key manifest for this graph run id appeared meanwhile. Nothing was run.")
        res = asyncio.run(lead_graph.run_leads(states, cp, resume=args.resume, owner_runner=runner))
        finals = [res["states"][k] for k in keys]
        try:
            with e2e_db.transaction(conn):          # all rows of the run or none
                for s in finals:
                    e2e_db.write_graph_result(conn, graph_run_id, s, own_transaction=False)
        except Exception as e:
            return stop(f"writing graph_results failed ({type(e).__name__}); rolled back, 0 rows stored for this "
                        "graph run id. Rerun with a new graph run id.")
        written = graph_run_rows(conn, graph_run_id)
    finally:
        conn.close()

    sm = summarize(finals)
    print(f"area {area.name}   graph run id {graph_run_id}   owner {args.owner}"
          + ("   resumed (reason logged)" if args.resume else ""))
    print(f"leads {sm['leads']}   intake keep {sm['keep']}   skip {sm['skip']}   no decision {sm['intake_none']}")
    print("skips by reason (a lead counts under each of its reasons): "
          + ("   ".join(f"{r} {n}" for r, n in sm["skips_by_reason"].items()) or "none"))
    print("skips by primary reason: " + ("   ".join(f"{r} {n}" for r, n in sm["skips_by_primary"].items()) or "none"))
    print("flags by reason (B12: flags never skip; a lead counts under each of its flags): "
          + ("   ".join(f"{r} {n}" for r, n in sm["flags_by_reason"].items()) or "none"))
    print("status: " + "   ".join(f"{k} {n}" for k, n in sm["status"].items()))
    print(f"graph_results rows written {written}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
