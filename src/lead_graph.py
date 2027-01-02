"""End-to-end lead graph (phase 1; plan section 8, protocol sections 10 and 11).

    intake -> qualify -> owner -> contact -> score_route -> crm_sync -> END      (all nodes async)
    intake -- skip --------------------------> score_route
    qualify -- not_qualified ----------------> score_route

Phase 2: intake applies the Appendix B8 rules as amended by B12 (src/source_intake.py): intake = {decision, reasons,
flags}, stage status 'ok'. A skipped lead gets the skip reasons as reason codes, qualify, owner and contact
'skipped', and a conditional edge takes it to score_route (no paid stage runs). Intake reasons are not forced-review
reasons: a skipped lead ends status 'ok' with route None (its route name is Appendix E's, later). Flags (B12(c)) are
recorded in intake only: they add no reason code, set no route and do not stop a kept lead going on to qualify.

Phase 3: qualify (src/qualify_stage.py; protocol Appendix C) is the stub unless a runner is passed in; the stub is
qualify_node, a placeholder that decides nothing. Routing (C10): not_qualified carries its reason code, marks owner and
contact 'skipped' and goes to score_route like an intake skip (status 'ok', route None). unsure carries UNSURE, and
QUALIFY_READ_FAILED after a failed read (C9), goes on to owner and contact, and ends needs_review. open_not_proven (C19)
carries OPEN_NOT_PROVEN and goes on as a qualified lead does: that code alone never sends a lead to needs_review.

Phase 4: contact (src/contact_stage.py; protocol Appendix D) is the stub, contact_node, unless a runner is passed in; no
environment setting turns it on. Its result adds no reason code and sets no route: score_route does.

Phase 5: score_route is the stub, score_route_node, unless route_today is passed in; no environment setting turns the route
rule on. With it (src/route_stage.py; protocol Appendix E) every lead gets one of the four routes, its status follows E3 (a
Get Persons failure ends 'error', not 'needs_review'), and what goes with the route is in `routed`. A lead that fails in or
after score_route gets its `routed` from the error handler. What the phase 1 to 4 notes say about route None, and about what
ends needs_review, is the stub's behavior.

Phase 1: every other stage but owner is a placeholder that sets its stage status to 'placeholder'. Two of them also do
bookkeeping: score_route sends a lead that carries an error or a forced-review reason to route 'needs_review'
(status needs_review unless it is already error), and crm_sync, the last node, marks a lead still 'running' as 'ok'.
Owner wraps the frozen Get Persons graph (src/owner_node.py); its runner is the stub unless E2E_OWNER_MODE is
exactly 'live', or a runner is passed in.

Timeouts and failures (plan P3, P4): every node has a 30 s timeout, qualify 180 s, contact 300 s, owner TimeoutPolicy(run_timeout=900); no retry
policy (a paid call is never retried). A node that raises or times out goes to `on_node_error`, which sets
route=needs_review, status=error, a reason NODE_TIMEOUT:<node> or NODE_ERROR:<node>:<ExceptionType>, marks the
stages in between 'skipped', and jumps to score_route (a score_route failure goes to crm_sync; a crm_sync failure
ends the run). A failed lead is never excluded: it counts in N (protocol section 10).

What the handler does NOT catch (verified in langgraph 1.2.10, pregel/_runner.py: a one-task step catches only
`Exception`): a BaseException that is not an Exception (KeyboardInterrupt, SystemExit, a custom BaseException
such as qualify_stage.RunStop: the spend cap, an account refused by the model API or by Hunter),
GraphBubbleUp control flow, cancellation from outside, and a killed process. Those are infrastructure stops: the
run stops, and run_leads(resume=True) continues it from the checkpoint.

Checkpoints (plan P1): AsyncSqliteSaver on its own file, thread_id = lead_key, durability "sync" (each step is on disk
before the next starts; with the default "async" a killed process left no checkpoint at all, so a resume would call
owner again and pay twice).

`studio_graph` is what `langgraph dev` loads (langgraph.json): no checkpointer (the dev server supplies its own),
owner stub unless E2E_OWNER_MODE is exactly 'live' (langgraph.json pins 'stub'). E2E_QUALIFY_MODE is pinned to 'stub'
too; 'live' is refused here, because a live qualify needs a spend meter (e2e_run.py --qualify live).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                   # src/ is a plain folder; `langgraph dev` loads this file by path
    sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

from langgraph.errors import NodeError, NodeTimeoutError     # noqa: E402
from langgraph.graph import END, START, StateGraph           # noqa: E402
from langgraph.types import Command, TimeoutPolicy           # noqa: E402

import contact_stage                                         # noqa: E402
import lead_state                                            # noqa: E402
import owner_node                                            # noqa: E402
import qualify_stage                                         # noqa: E402
import route_stage                                           # noqa: E402
import source_intake                                         # noqa: E402
from lead_state import STAGES, LeadState                     # noqa: E402

DEFAULT_TIMEOUT = 30.0
OWNER_TIMEOUT = TimeoutPolicy(run_timeout=900)
QUALIFY_TIMEOUT = TimeoutPolicy(run_timeout=180)
CONTACT_TIMEOUT = TimeoutPolicy(run_timeout=300)
DURABILITY = "sync"
DEFAULT_CHECKPOINT_PATH = os.path.join(ROOT, "data", "e2e", "checkpoints", "lead_graph.sqlite")
FORCED_REVIEW_REASONS = (owner_node.OWNER_GP_ERROR, "UNSURE", qualify_stage.QUALIFY_READ_FAILED)
FORCED_REVIEW_PREFIXES = ("NODE_TIMEOUT:", "NODE_ERROR:")


def needs_review(state) -> bool:
    """Does the lead carry an error or a forced-review reason?"""
    reasons = state.get("reason_codes") or []
    return bool(state.get("errors")) or any(
        r in FORCED_REVIEW_REASONS or r.startswith(FORCED_REVIEW_PREFIXES) for r in reasons)


# ---- intake (phase 2; plan decisions 9 and 15) --------------------------------------------------------------

INTAKE_SKIPPED_STAGES = ("qualify", "owner", "contact")


async def intake_node(state):
    """Appendix B8 rules as amended by B12 (source_intake.decide). A skip marks qualify, owner and contact 'skipped'
    and records the skip reasons as reason codes; the conditional edge then sends the lead straight to score_route, so
    no paid stage runs on it. Flags go into intake only, never into reason_codes (B12(c))."""
    d = source_intake.decide(state)
    out = {"intake": {"decision": d["decision"], "reasons": list(d["reasons"]), "flags": list(d["flags"])},
           "stage_status": {"intake": "ok"}}
    if d["decision"] == "skip":
        out["reason_codes"] = list(d["reasons"])
        out["stage_status"].update({s: "skipped" for s in INTAKE_SKIPPED_STAGES})
    return out


def intake_route(state) -> str:
    """Conditional edge after intake: 'skip' -> score_route, anything else -> qualify."""
    return "skip" if (state.get("intake") or {}).get("decision") == "skip" else "keep"


INTAKE_PATH_MAP = {"keep": "qualify", "skip": "score_route"}


# ---- qualify (phase 3; protocol Appendix C, C10) -------------------------------------------------------------

async def qualify_node(state):
    """The stub: no request, no decision."""
    return {"stage_status": {"qualify": "placeholder"}}


def make_qualify_node(runner):
    if getattr(runner, "is_stub", False):
        return qualify_node

    async def qualify(state):
        q = await runner(state)
        out = {"qualify": q, "stage_status": {"qualify": "ok"}}
        if q["decision"] == "not_qualified":
            out["reason_codes"] = [q["reason_code"]]
            out["stage_status"].update({"owner": "skipped", "contact": "skipped"})
        elif q["decision"] == "unsure":
            out["reason_codes"] = ["UNSURE"] + [qualify_stage.QUALIFY_READ_FAILED] * q["read_failed"]
        elif q["decision"] == "open_not_proven":
            out["reason_codes"] = [q["reason_code"]]
        return out
    return qualify


def qualify_route(state) -> str:
    """Conditional edge after qualify: 'stop' -> score_route for a not_qualified lead, anything else -> owner."""
    return "stop" if (state.get("qualify") or {}).get("decision") == "not_qualified" else "go"


QUALIFY_PATH_MAP = {"go": "owner", "stop": "score_route"}


# ---- contact (phase 4; protocol Appendix D) ------------------------------------------------------------------

async def contact_node(state):
    """The stub: no request, nothing decided."""
    return {"stage_status": {"contact": "placeholder"}}


def make_contact_node(runner):
    if getattr(runner, "is_stub", False):
        return contact_node

    async def contact(state):
        return {"contact": await runner(state), "stage_status": {"contact": "ok"}}
    return contact


# ---- placeholders ------------------------------------------------------------------------------------------


async def score_route_node(state):
    out = {"stage_status": {"score_route": "placeholder"}}
    if needs_review(state):
        out["route"] = "needs_review"
        if state.get("status") == "running":
            out["status"] = "needs_review"
    return out


def make_score_route_node(route_today):
    """The route rule (protocol Appendix E). route_today: callable -> the route day (E5(b))."""
    if route_today is None:
        return score_route_node

    async def score_route(state):
        return {**route_stage.update(state, route_today()), "stage_status": {"score_route": "ok"}}
    return score_route


async def crm_sync_node(state):
    out = {"stage_status": {"crm_sync": "placeholder"}}
    if state.get("status") == "running":
        out["status"] = "ok"
    return out


def make_owner_node(runner):
    async def owner(state):
        res = await runner(state)
        out = {"owner": res, "stage_status": {"owner": "placeholder" if getattr(runner, "is_stub", False) else "ok"}}
        if (res or {}).get("gp_status") == "error":
            out["reason_codes"] = [owner_node.OWNER_GP_ERROR]
        return out
    return owner


# ---- failure route -----------------------------------------------------------------------------------------

async def on_node_error(state, error: NodeError) -> Command:
    """Route a failed or timed-out node to needs_review (plan P4). Never raises."""
    try:
        node, exc = error.node, error.error
        timed_out = isinstance(exc, NodeTimeoutError)
        kind = "timeout" if timed_out else "error"
        exc_type = type(exc).__name__
        reason = f"NODE_TIMEOUT:{node}" if timed_out else f"NODE_ERROR:{node}:{exc_type}"
        stage_status = {node: kind}
        if node == "crm_sync" or node not in STAGES:
            goto = END
        elif node == "score_route":
            goto = "crm_sync"
        else:
            goto = "score_route"
            for s in STAGES[STAGES.index(node) + 1:STAGES.index("score_route")]:
                stage_status[s] = "skipped"
        try:
            message = str(exc)[:300]
        except Exception:
            message = ""
        return Command(update={"route": "needs_review", "status": "error", "reason_codes": [reason],
                               "stage_status": stage_status,
                               "errors": [{"node": node, "kind": kind, "type": exc_type, "message": message}]},
                       goto=goto)
    except Exception:
        return Command(update={"route": "needs_review", "status": "error", "reason_codes": ["NODE_ERROR:handler"]},
                       goto=END)


def make_error_handler(route_today):
    """on_node_error; with the route rule on, also the stored route of a lead that will not reach score_route again."""
    if route_today is None:
        return on_node_error

    async def handler(state, error: NodeError) -> Command:
        command = await on_node_error(state, error)
        if command.goto != "score_route":
            failed = {**state, **command.update, "reason_codes": [*state["reason_codes"], *command.update["reason_codes"]],
                      "stage_status": lead_state.merge_dicts(state["stage_status"], command.update.get("stage_status"))}
            command.update["routed"] = route_stage.after_failure(failed, route_today())
        return command
    return handler


# ---- build -------------------------------------------------------------------------------------------------

def build_lead_graph(checkpointer=None, owner_runner=None, timeouts=None, qualify_runner=None, contact_runner=None,
                     route_today=None):
    """Compile the lead graph. A fresh builder every call (compile() adds the default error-handler node to its
    builder, so one builder cannot be compiled twice).

    owner_runner: async callable(state) -> OwnerOutput; None means the mode in E2E_OWNER_MODE (stub unless 'live').
    qualify_runner: async callable(state) -> QualifyResult; None means the mode in E2E_QUALIFY_MODE (stub unless 'live',
    and 'live' raises ValueError: it needs a spend meter).
    contact_runner: async callable(state) -> contact result (src/contact_stage.py); None means the stub.
    route_today: callable() -> date, the route day of a lead; it turns the route rule on. None means the stub.
    timeouts: {node name or 'default': seconds | TimeoutPolicy}, overriding 30 s, qualify's 180 s, contact's 300 s and
    owner's 900 s."""
    runner = owner_runner if owner_runner is not None else owner_node.runner_for_mode(os.environ.get("E2E_OWNER_MODE"))
    q_runner = qualify_runner if qualify_runner is not None else \
        qualify_stage.runner_for_mode(os.environ.get("E2E_QUALIFY_MODE"))
    t = {"default": DEFAULT_TIMEOUT, "qualify": QUALIFY_TIMEOUT, "owner": OWNER_TIMEOUT, "contact": CONTACT_TIMEOUT,
         **(timeouts or {})}
    nodes = {"intake": intake_node, "qualify": make_qualify_node(q_runner), "owner": make_owner_node(runner),
             "contact": make_contact_node(contact_runner or contact_stage.StubContactRunner()),
             "score_route": make_score_route_node(route_today), "crm_sync": crm_sync_node}
    b = StateGraph(LeadState)
    b.set_node_defaults(error_handler=make_error_handler(route_today), timeout=t["default"])
    for name in STAGES:
        b.add_node(name, nodes[name], timeout=t.get(name))
    b.add_edge(START, STAGES[0])
    b.add_conditional_edges("intake", intake_route, INTAKE_PATH_MAP)
    b.add_conditional_edges("qualify", qualify_route, QUALIFY_PATH_MAP)
    for a, z in zip(STAGES[2:], STAGES[3:]):
        b.add_edge(a, z)
    b.add_edge(STAGES[-1], END)
    return b.compile(checkpointer=checkpointer)


# ---- batch helper ------------------------------------------------------------------------------------------

async def run_leads(leads, checkpoint_path=DEFAULT_CHECKPOINT_PATH, resume=False, owner_runner=None, timeouts=None,
                    qualify_runner=None, contact_runner=None, route_today=None):
    """Run each lead through the graph with a checkpoint per lead (thread_id = lead_key). Prints counts only.

    resume=False: the checkpoint file must not exist (protocol section 10: a new, empty file for a run).
    resume=True:  the file must exist. Each thread's state is read first:
                  finished (no next step) -> skipped; unfinished -> ainvoke(None) continues it;
                  no checkpoint -> fresh input. Fresh input is never sent to an existing thread: that would restart
                  it at intake, call owner again and add the reason codes a second time.
    An exception that escapes a lead (an infrastructure stop) stops the run; resume continues it.
    Returns {"counts": {...}, "states": {lead_key: final state}}."""
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    keys = [l.get("lead_key") for l in leads]
    for l in leads:
        lead_state.check_lead_key(l.get("lead_key"), l.get("source"))
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate lead_key in the batch")
    exists = os.path.exists(checkpoint_path)
    if exists and not resume:
        raise FileExistsError("checkpoint file already exists; a new run needs a new file (pass resume=True only "
                              "to continue an interrupted run)")
    if resume and not exists:
        raise FileNotFoundError("resume=True but there is no checkpoint file to resume from")
    os.makedirs(os.path.dirname(os.path.abspath(checkpoint_path)), exist_ok=True)

    counts = {"leads": len(leads), "fresh": 0, "resumed": 0, "already_finished": 0}
    states = {}
    async with AsyncSqliteSaver.from_conn_string(checkpoint_path) as saver:
        g = build_lead_graph(checkpointer=saver, owner_runner=owner_runner, timeouts=timeouts,
                             qualify_runner=qualify_runner, contact_runner=contact_runner, route_today=route_today)
        for lead in leads:
            config = {"configurable": {"thread_id": lead["lead_key"]}}
            if resume:
                snap = await g.aget_state(config)
                if snap.created_at is None:
                    counts["fresh"] += 1
                    states[lead["lead_key"]] = await g.ainvoke(lead, config, durability=DURABILITY)
                elif snap.next:
                    counts["resumed"] += 1
                    states[lead["lead_key"]] = await g.ainvoke(None, config, durability=DURABILITY)
                else:
                    counts["already_finished"] += 1
                    states[lead["lead_key"]] = snap.values
            else:
                counts["fresh"] += 1
                states[lead["lead_key"]] = await g.ainvoke(lead, config, durability=DURABILITY)
    for st in ("ok", "needs_review", "error", "running"):
        counts[f"status_{st}"] = sum(1 for s in states.values() if s.get("status") == st)
    print(f"leads {counts['leads']}: fresh {counts['fresh']}, resumed {counts['resumed']}, "
          f"already finished {counts['already_finished']}; status ok {counts['status_ok']}, "
          f"needs_review {counts['status_needs_review']}, error {counts['status_error']}, "
          f"running {counts['status_running']}")
    return {"counts": counts, "states": states}


async def checkpoint_counts(lead_keys, checkpoint_path):
    """How far a stopped run got, read from its checkpoint file: {"finished", "unfinished", "not_started"}. Runs no
    lead."""
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    n = {"finished": 0, "unfinished": 0, "not_started": 0}
    async with AsyncSqliteSaver.from_conn_string(checkpoint_path) as saver:
        g = build_lead_graph(checkpointer=saver, owner_runner=owner_node.StubRunner(),
                             qualify_runner=qualify_stage.StubQualifyRunner())
        for key in lead_keys:
            snap = await g.aget_state({"configurable": {"thread_id": key}})
            n["not_started" if snap.created_at is None else "unfinished" if snap.next else "finished"] += 1
    return n


# ---- Studio ------------------------------------------------------------------------------------------------

STUDIO_OWNER_MODE = os.environ.get("E2E_OWNER_MODE")
studio_owner_runner = owner_node.runner_for_mode(STUDIO_OWNER_MODE)
studio_graph = build_lead_graph(checkpointer=None, owner_runner=studio_owner_runner)
