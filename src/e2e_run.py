"""Phase 2 sourcing-fed lead graph run (plan P10): leads from the area's e2e database -> lead_graph.run_leads ->
graph_results. Counts only on the console.

    venv\\Scripts\\python src\\e2e_run.py --area charlotte_dev [--keys-file <path>] [--graph-run-id <id>] [--owner stub]
        [--qualify stub] [--contact stub] [--verifier stub] [--route stub] [--lead-set contact55]

--area          required; a registered area (source_areas.AREAS) only.
--keys-file     one lead_key per line (blank lines ignored). Default: every lead in the area's frame
                (e2e_db.union_frame_keys: the latest overture run's frame_members plus the gpl: leads of every
                option_c run; with no option_c run, the overture frame as before). A key that is not a lead of the
                area, or a repeated key, is an error.
--graph-run-id  default graph-<UTC yyyymmddThhmmssZ>-<8 hex>. Letters, digits, '.', '_' and '-' only.
--owner         stub (default, $0) or live. live refuses to start unless --i-accept-cost is also given; it is the
                real Get Persons (Brave and Anthropic spend). Gemini is never touched here. saved: the owner names stored
                in the lead set (protocol Appendix D, D6), $0; only with --lead-set.
--lead-set      contact55: the contact dev set, <area data folder>/contact55.db (eval/make_contact_leads.py), in place of
                e2e.db. Its results go there too; checkpoints and the Hunter ledger stay the area's. Default keys: every
                lead of it. e2e.db is not opened.
--qualify       stub (default, $0, no request) or live: reads each lead's own website and makes one model call for it
                (protocol Appendix C). live needs --i-accept-cost too.
--contact       stub (default, no request) or live: reads each lead's own website and asks for the mail servers of the
                domains found (protocol Appendix D). $0, no model.
--verifier      stub (default, no call) or hunter: Hunter checks the address each lead would get (D7). Needs --contact live
                and --i-accept-cost. At most 40 credits for the area, over all its runs and the test call: the ledger is
                <area data folder>/hunter_checks.jsonl. At the cap no more calls are made and the run goes on. A key or plan
                that Hunter refuses stops the run like a refused model account. An address on the ledger whose owner opted
                out (D13) is withheld in every --contact live run, also without --verifier hunter.
--route         stub (default: no route but needs_review for an error or UNSURE) or rule: every lead gets one of the four
                routes of protocol Appendix E, with its reason codes, tasks and route day, and after the last lead the
                duplicate pass (E10) marks the leads of one B6 group. $0, no request. All of it goes to route_json.
--spend-cap     USD, for --qualify live only; default 4.00 and never above it (C14). It covers the qualify model calls,
                not --owner live. The amounts go to <checkpoints>/<id>.spend.txt, so a resume keeps the total. At the
                cap the run stops with counts and exit 2 and writes no row; the one --resume continues it, and it needs
                a higher --spend-cap to get further. A model API that refuses the account (sign-in or billing) stops
                the run the same way.
--resume        continue an interrupted run (protocol section 10: one resume, logged with its reason). Needs
                --graph-run-id of a run whose checkpoint file exists and that has NO graph_results rows, and
                --resume-reason "<text>" (letters, digits, spaces, '.', ',' and '-'; 5 to 120 characters, starting with a
                letter or digit). The same key selection as the first run is required: its key count and frame hash
                (<checkpoints>/<id>.keys.txt, written when the run started) must match, and so must
                --contact, --verifier, --route, --lead-set and --owner saved. One line goes to <checkpoints>/<id>.resume.txt (created exclusively, before the run continues): a second resume of the
                same id is refused. lead_graph.run_leads(resume=True) then skips finished leads, continues unfinished
                ones from their checkpoint and runs leads with no checkpoint fresh.

Flow: with --qualify live build the model client first, and stop if that fails, before anything is written. Then open
<area data folder>/e2e.db, or the lead set's database (it must exist: the sourcing job writes it; opening migrates an
older schema), refuse a graph run id that already
has graph_results rows, refuse an existing checkpoint file <area data folder>/checkpoints/<graph run id>.sqlite, build
each lead's state with e2e_db.lead_to_state, run lead_graph.run_leads on a NEW checkpoint file, write every final
state with e2e_db.write_graph_result inside ONE transaction (a failure mid-write rolls back: 0 rows for the graph run
id, non-zero exit; the checkpoint file stays, so a rerun needs a new id), print counts. The review queue row of every
needs_review lead (C22, src/review_queue.py) is written in that same transaction. With --route rule the duplicate pass
(src/route_stage.py) runs just before it, on the leads of this run; a partner in the leads table that is not in the run counts
as a possible duplicate (E16). Every refusal happens before
anything is written. code_commit is
recorded as source_job records it (git rev-parse HEAD).

Console: counts, reason codes and the graph run id only; never a business name, an owner name or a lead key. Skip
lines count real skips only (protocol B12(a)); flag codes (B12(c)) get their own "flags by reason" line. A live qualify
adds its decisions, reason codes, operating values (C19), reads and spend. A live contact adds the D11 counts. The route rule
adds routes, codes, tasks, checks and duplicates; its email_ready count is not a count of addresses proved to be the shop's
(E5(c)), and the line says so.
"""
import argparse
import asyncio
import collections
import contextlib
import datetime as _dt
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                   # run as a script from the repo root
    sys.path.insert(0, HERE)

import paths               # noqa: E402
paths.disable_tracing()                    # before anything loads the keys or imports graph (protocol C24)
import contact_stage       # noqa: E402
import duplicate_rules     # noqa: E402
import e2e_db              # noqa: E402
import hunter_verify       # noqa: E402
import lead_graph          # noqa: E402
import lead_state          # noqa: E402
import owner_node          # noqa: E402
import qualify_stage       # noqa: E402
import review_queue        # noqa: E402
import route_rules         # noqa: E402
import route_stage         # noqa: E402
import source_areas        # noqa: E402
import source_job          # noqa: E402

EXIT_OK = 0
EXIT_STOP = 2
RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
RESUME_REASON_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,-]{4,119}")
COST_FLAG = qualify_stage.COST_FLAG
LEAD_SETS = ("contact55",)


def new_graph_run_id():
    return f"graph-{_dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"


def checkpoint_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.sqlite")


def keys_manifest_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.keys.txt")


def resume_log_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.resume.txt")


def spend_ledger_path(data_dir, graph_run_id):
    return os.path.join(data_dir, "checkpoints", f"{graph_run_id}.spend.txt")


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


def saved_owners(conn):
    """{lead_key: owner name} stored in a lead set."""
    return {r["lead_key"]: {k: r[k] for k in ("first", "last", "goes_by")}
            for r in conn.execute("SELECT lead_key, first, last, goes_by FROM saved_owners")}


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


def _counted(counter, order=None):
    names = [k for k in order if counter[k]] if order else sorted(counter)
    return "   ".join(f"{k} {counter[k]}" for k in names) or "none"


def qualify_lines(states):
    """The console lines of a live qualify: counts and fixed codes only."""
    results = [s["qualify"] for s in states if s.get("qualify")]
    decisions = collections.Counter(q["decision"] for q in results)
    codes = collections.Counter(q["reason_code"] for q in results if q["reason_code"])
    codes.update(c for s in states for c in s.get("reason_codes") or [] if c == qualify_stage.QUALIFY_READ_FAILED)
    sites = collections.Counter(q["site"] for q in results)
    dropped = collections.Counter()
    for q in results:
        dropped.update(q["dropped"])
    return [
        "qualify live: " + "   ".join(f"{d} {decisions[d]}" for d in lead_state.QUALIFY_DECISIONS)
        + f"   no decision {len(states) - len(results)}",
        "qualify reason codes: " + _counted(codes, (*lead_state.QUALIFY_REASONS, qualify_stage.QUALIFY_READ_FAILED)),
        "qualify first undecided test: " + _counted(collections.Counter(
            q["unsure_test"] for q in results if q["unsure_test"]), lead_state.QUALIFY_TESTS),
        "qualify operating: " + _counted(collections.Counter(q["operating"] for q in results if q.get("operating")),
                                         lead_state.OPERATING_VALUES),
        f"qualify sites: own {sites['own']}   none {sites['none']}   not permitted {sites['not_permitted']}   text cut "
        f"{sum(q['chars_cut'] > 0 for q in results)}   shows a different address "
        f"{sum(q['address_differs'] is True for q in results)}   pages not this shop's "
        f"{sum(r['matches_lead'] is False for q in results for r in q['reads'])}",
        "qualify claims dropped: " + _counted(dropped),
        "qualify model errors: " + _counted(collections.Counter(q["model_error"] for q in results if q["model_error"])),
    ]


def contact_lines(states):
    """The console lines of a live contact: the counts of D11 that need no label. Counts and fixed codes only."""
    results = [s["contact"] for s in states if s.get("contact")]
    first = [r["candidates"][0] for r in results if r["delivered"] is not None]
    reasons = {status: collections.Counter(c["reason"] for r in results for c in r["candidates"] if c["status"] == status)
               for status in ("withheld", "held", "dropped")}
    checks = [c["verifier"] for r in results for c in r["candidates"] if c["verifier"]]
    sites = collections.Counter(r["site"] for r in results)
    return [
        f"contact live: delivered {len(first)}   none {len(results) - len(first)}   no result {len(states) - len(results)}",
        "contact delivered by source: " + _counted(collections.Counter("+".join(c["sources"]) for c in first)),
        "contact delivered by tag: " + _counted(collections.Counter(c["tag"] for c in first)),
        f"contact conflicts {sum(r['conflict'] for r in results)}   alternates "
        f"{sum(c['status'] == 'alternate' for r in results for c in r['candidates'])}   notices "
        f"{sum('notice' in r['not_ready'] for r in results)}   email-ready {sum(r['email_ready'] for r in results)}",
        "contact not email-ready: " + _counted(collections.Counter(x for r in results for x in r["not_ready"])),
        "contact verifier: " + _counted(collections.Counter(
            c["status"] if c["outcome"] == "answered" else c["outcome"] for c in checks)),
        "contact withheld: " + _counted(reasons["withheld"]),
        "contact held: " + _counted(reasons["held"]),
        "contact dropped: " + _counted(reasons["dropped"]),
        f"contact sites: own {sites['own']}   none {sites['none']}   not permitted {sites['not_permitted']}   hidden "
        f"addresses {sum(r['hidden_emails'] for r in results)}   on pages not this shop's "
        f"{sum(r['other_shop_emails'] for r in results)}",
    ]


def route_lines(states):
    """The console lines of the route rule: counts, fixed codes and the route days only."""
    routed = [s["routed"] for s in states]
    ready = [r for r in routed if r["route"] == route_rules.EMAIL_READY]
    marks = [(r["route"], r["duplicate"]) for r in routed if r["duplicate"]]
    return [
        "route rule: " + "   ".join(f"{name} {sum(r['route'] == name for r in routed)}" for name in route_rules.ROUTES)
        + "   route day " + ", ".join(sorted({r["route_day"] for r in routed})),
        "email_ready by source: " + _counted(collections.Counter(r["email_source"] for r in ready))
        + "   (the mailbox takes mail; this does not prove that the address is the shop's)",
        "route reason codes: " + _counted(collections.Counter(c for r in routed for c in r["reason_codes"])),
        "route tasks: " + _counted(collections.Counter(r["task"] for r in routed), route_rules.TASKS),
        "route checks: " + _counted(collections.Counter(c for r in routed for c in r["checks"]), route_rules.CHECKS),
        f"duplicates: possible {sum(m['possible_duplicate'] for _, m in marks)}   confirmed {sum(bool(m['confirmed']) for _, m in marks)}"
        f"   held back {sum(route in duplicate_rules.DELIVERABLE and not m['delivered'] for route, m in marks)}",
    ]


def spend_line(meter, cap):
    return f"qualify spend: ${meter.spent:.4f} of cap ${cap:.2f}   calls {meter.calls}   not settled {meter.unsettled}"


def build_parser():
    p = argparse.ArgumentParser(description="Phase 2 lead graph run from the e2e database (counts only).")
    p.add_argument("--area", required=True)
    p.add_argument("--keys-file", dest="keys_file", default=None)
    p.add_argument("--graph-run-id", dest="graph_run_id", default=None)
    p.add_argument("--owner", choices=("stub", "live", "saved"), default="stub")
    p.add_argument("--lead-set", dest="lead_set", choices=LEAD_SETS, default=None)
    p.add_argument(COST_FLAG, dest="accept_cost", action="store_true",
                   help="required with --owner live, --qualify live and --verifier hunter: each spends money or credits")
    p.add_argument("--qualify", choices=("stub", "live"), default="stub")
    p.add_argument("--contact", choices=("stub", "live"), default="stub")
    p.add_argument("--verifier", choices=("stub", "hunter"), default="stub")
    p.add_argument("--route", choices=("stub", "rule"), default="stub",
                   help="rule: routes, tasks and duplicate marks of protocol Appendix E ($0)")
    p.add_argument("--spend-cap", dest="spend_cap", type=float, default=qualify_stage.MAX_SPEND_CAP_USD,
                   help="USD for the model calls of --qualify live (default and maximum 4.00); not for --owner live")
    p.add_argument("--resume", action="store_true",
                   help="continue an interrupted run from its checkpoint (one resume per graph run id)")
    p.add_argument("--resume-reason", dest="resume_reason", default=None,
                   help="required with --resume: why the run stopped (logged)")
    return p


def stop(msg):
    print(f"STOP: {msg}")
    return EXIT_STOP


def _not_traced():
    """Page text goes to the model only: no tracing of a live run, whatever the environment or the key file says."""
    from langsmith import tracing_context
    return tracing_context(enabled=False)


def main(argv=None, data_dir=None, owner_runner=None, make_client=None, qualify_options=None,
         contact_options=None, hunter_send=None, route_options=None):
    """CLI entry. The other arguments are test hooks (the CLI has none of them): data_dir replaces the area's data
    folder, owner_runner replaces the stub runner (it is never used with --owner live), make_client builds the model
    client of --qualify live, qualify_options are extra arguments of its runner (transport, resolve, today),
    contact_options the same for --contact live (and make_mail),
    hunter_send replaces the request to Hunter, route_options {"today": date} fixes the route day of --route rule."""
    args = build_parser().parse_args(argv)
    if args.owner == "live" and not args.accept_cost:
        return stop(f"--owner live needs {COST_FLAG} (the real owner stage spends money on every lead). "
                    "Nothing was done.")
    if args.owner == "saved" and not args.lead_set:
        return stop("--owner saved needs --lead-set: the names are stored there. Nothing was done.")
    live = args.qualify == "live"
    if live and not args.accept_cost:
        return stop(f"--qualify live needs {COST_FLAG} (one paid model call for each lead with a website). "
                    "Nothing was done.")
    if not qualify_stage.RESERVE_USD <= args.spend_cap <= qualify_stage.MAX_SPEND_CAP_USD:      # NaN fails this too
        return stop(f"--spend-cap must be between {qualify_stage.RESERVE_USD:.2f} (one call) and "
                    f"{qualify_stage.MAX_SPEND_CAP_USD:.2f}. Nothing was done.")
    verify, key = args.verifier == "hunter", None
    if verify and not (args.contact == "live" and args.accept_cost):
        return stop(f"--verifier hunter needs --contact live and {COST_FLAG} (it uses Hunter credits). Nothing was done.")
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
    path = os.path.join(folder, f"{args.lead_set}.db") if args.lead_set else source_job.db_path(folder)
    if not os.path.isfile(path):
        if args.lead_set:
            return stop("no database for this lead set; build it with eval/make_contact_leads.py. Nothing was written.")
        return stop("no e2e database for this area; run the sourcing job load first. Nothing was written.")
    cp, ledger = checkpoint_path(folder, graph_run_id), spend_ledger_path(folder, graph_run_id)
    client = None
    if live:                                     # before open_db: opening an older file writes to it
        try:
            client = qualify_stage.live_client(make_client)
        except Exception:
            return stop("the model client could not be built. Leads run 0, model calls 0. Nothing was written.")

    if verify:
        key = hunter_verify.load_key()
        if not key:
            return stop(f"{hunter_verify.KEY_VAR} is not set. No call was made. Nothing was written.")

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
            if os.path.exists(ledger) != live:
                return stop("--resume: --qualify must be the interrupted run's (its spend ledger is "
                            + ("missing" if live else "there") + "). Nothing was written.")
        elif os.path.exists(ledger):
            return stop("a spend ledger for this graph run id already exists; use a new id. Nothing was written.")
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
        elif args.lead_set:
            keys = sorted(area_lead_keys(conn, area.name))
        else:
            keys = default_keys(conn, area.name)
            if keys is None:
                return stop(f"area {area.name} has no overture source run; run the sourcing job load first. "
                            "Nothing was written.")
        if not keys:
            return stop("no leads to run. Nothing was written.")
        manifest, mp = keys_manifest_text(keys), keys_manifest_path(folder, graph_run_id)
        if args.contact == "live":
            manifest += "contact: live\n" + "verifier: hunter\n" * verify
        if args.route == "rule":
            manifest += "route: rule\n"
        if args.lead_set:
            manifest += f"lead_set: {args.lead_set}\n" + "owner: saved\n" * (args.owner == "saved")
        if args.resume:
            try:
                with open(mp, encoding="utf-8") as fh:
                    stored = fh.read()
            except OSError:
                return stop("--resume: the interrupted run's key manifest is missing, so its key selection cannot be "
                            "checked. Nothing was written.")
            if stored != manifest:
                return stop("--resume: the key selection (key count or frame hash) or --contact, --verifier, --route, --lead-set "
                            "or --owner saved differs from the interrupted run's. Nothing was written.")
        elif os.path.exists(mp):
            return stop("a key manifest for this graph run id already exists; use a new id. Nothing was written.")

        if args.owner == "live":
            runner = owner_node.LiveRunner()
        elif args.owner == "saved":
            runner = owner_node.SavedRunner(saved_owners(conn))
        else:
            runner = owner_runner if owner_runner is not None else owner_node.StubRunner()
        meter, q_runner = None, qualify_stage.StubQualifyRunner()
        if live:
            try:
                meter = qualify_stage.SpendMeter(ledger, args.spend_cap)
            except ValueError:
                return stop("the spend ledger of this graph run id could not be read. Nothing was written.")
            if not meter.has_room() and args.spend_cap < qualify_stage.MAX_SPEND_CAP_USD:
                return stop(f"{spend_line(meter, args.spend_cap)}: no room for another call. Give a higher --spend-cap "
                            f"(never above {qualify_stage.MAX_SPEND_CAP_USD:.2f}). Nothing was written.")
            q_runner = qualify_stage.LiveQualifyRunner(meter, client, **(qualify_options or {}))
        verifier, c_runner = None, contact_stage.StubContactRunner()
        if args.contact == "live":               # the ledger is read without a verifier too: it knows who opted out (D13)
            try:
                checks = hunter_verify.CheckLog(hunter_verify.log_path(folder))
            except ValueError:
                return stop("the Hunter ledger of this area could not be read. Nothing was written.")
            if verify:
                verifier = hunter_verify.HunterVerifier(checks, key, hunter_send, (contact_options or {}).get("today"))
            c_runner = contact_stage.LiveContactRunner(verifier=verifier, claimed=checks.claimed, **(contact_options or {}))
        route_today = None
        if args.route == "rule":                 # asked for each lead: the day the rule is applied to it (E5(b))
            day = (route_options or {}).get("today")
            route_today = (lambda: day) if day else _dt.date.today
        code_commit = source_job.git_commit()
        states = [e2e_db.lead_to_state(conn, k, graph_run_id, code_commit) for k in keys]
        try:
            if args.resume:
                write_exclusive(resume_log_path(folder, graph_run_id),
                                f"{e2e_db.now_utc()} resume of {graph_run_id}: keys {len(keys)} keys_sha256 "
                                f"{e2e_db.frame_sha256(keys)} code_commit {code_commit} reason: {args.resume_reason}\n")
            else:
                write_exclusive(mp, manifest)
                if live:
                    write_exclusive(ledger, "")
        except FileExistsError:
            return stop("the resume log or key manifest for this graph run id appeared meanwhile. Nothing was run.")
        try:
            with _not_traced() if live or args.contact == "live" else contextlib.nullcontext():
                res = asyncio.run(lead_graph.run_leads(states, cp, resume=args.resume, owner_runner=runner,
                                                       qualify_runner=q_runner, contact_runner=c_runner,
                                                       route_today=route_today))
        except qualify_stage.RunStop as e:
            n = asyncio.run(lead_graph.checkpoint_counts(keys, cp))
            print(f"leads {len(keys)}   finished {n['finished']}   unfinished {n['unfinished']}   not started "
                  f"{n['not_started']}")
            if live:
                print(spend_line(meter, args.spend_cap))
            if verify:
                print(hunter_verify.credit_line(verifier.log))
            return stop(("the spend cap was reached" if isinstance(e, qualify_stage.SpendCapReached) else
                         f"Hunter refused the account ({e})" if isinstance(e, hunter_verify.HunterRefused) else
                         "the model API refused the account (sign-in or billing)")
                        + ". 0 graph_results rows were written; "
                        + ("this was the one resume, no resume is left." if args.resume else
                           "one --resume may continue this run."))
        finals = [res["states"][k] for k in keys]
        try:
            if route_today is not None:
                finals = route_stage.mark_duplicates(finals, e2e_db.group_members(conn))
            with e2e_db.transaction(conn):          # all rows of the run or none
                for s in finals:
                    e2e_db.write_graph_result(conn, graph_run_id, s, own_transaction=False)
                queued = review_queue.write_rows(conn, graph_run_id, finals)
        except Exception as e:
            return stop(f"writing graph_results failed ({type(e).__name__}); rolled back, 0 rows stored for this "
                        "graph run id. " + ("One --resume writes them from the checkpoint with no new model call."
                                            if live and not args.resume else "Rerun with a new graph run id."))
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
    if live:
        print("\n".join([*qualify_lines(finals), spend_line(meter, args.spend_cap)]))
    if args.contact == "live":
        print("\n".join([*contact_lines(finals), *([hunter_verify.credit_line(verifier.log)] if verify else [])]))
    if args.route == "rule":
        print("\n".join(route_lines(finals)))
    print("status: " + "   ".join(f"{k} {n}" for k, n in sm["status"].items()))
    print(f"graph_results rows written {written}")
    print(f"review queue rows written {queued}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
