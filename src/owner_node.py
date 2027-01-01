"""Owner stage of the lead graph: a wrapper around the frozen Get Persons graph (phase 1; plan section 9).

Get Persons (src/graph.py, reconcile.py, gemini_path.py, evidence.py) is not changed. This module only maps a
LeadState to its input and its final state back to an OwnerOutput.

Owner modes (plan P5): the stub runner is the default and spends nothing. Only the exact mode value "live" gives the
real Get Persons runner. `graph` and `run` are imported on the FIRST LIVE CALL, never before, so stub mode never runs
graph.py's import side effects (loading the secrets file, the root langgraph_debug.log handler, the Anthropic clients,
the stdout re-wrap).

Live call:
  * input  = run.lead_to_input(db.Lead(...)): the one place the Get Persons input is built;
  * call   = graph.graph.compile(checkpointer=False) then `await ainvoke(input)`. checkpointer=False keeps Get
    Persons internals (full search text, candidate names, the LeadCost object) out of the lead graph's checkpoint
    file: without it a graph invoked inside a node inherits the parent's checkpointer. ainvoke lets a node timeout
    stop Get Persons at its next step boundary (a request already in flight still finishes, and is paid);
  * Gemini stays off: this module never touches graph.GEMINI_ENABLED or gemini_path.allow_gemini;
  * console guard: on the first live call the StreamHandlers on the `graph` logger (it prints business names at
    INFO) are removed, the root debug log is moved into data/e2e/logs/ with run.redirect_debug_log, and run.guard_log
    keeps Brave text out of it.

No Brave title or description leaves this module (protocol C24): a name found through Brave carries its URL and
retrieval date and no source_text, and an error of Get Persons is passed on as its type name only.
"""
import datetime
import json
import logging
import os
import warnings
import zlib

# LiveRunner passes durability to a graph with no checkpointer on purpose (see LiveRunner.__call__); langgraph then
# warns that it has no effect. Only that exact message is silenced.
warnings.filterwarnings("ignore", message=r"`durability` has no effect when no checkpointer is present\.")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_LOG_PATH = os.path.join(ROOT, "data", "e2e", "logs", "get_persons_debug.log")

OWNER_GP_ERROR = "OWNER_GP_ERROR"
ABOUT_EXCERPT_CHARS = 600
SOCIAL_KEYS = ("linkedin", "instagram", "tiktok", "facebook")
EVIDENCE_KEYS = ("evidence_url", "evidence_domain", "evidence_source", "evidence_url_kind", "other_evidence_urls",
                 "source_tier")
OWNER_KEYS = ("first", "last", "goes_by", "title", "confidence", *EVIDENCE_KEYS, "source_text", "retrieved_at",
              "gp_status", "gp_error_detail", "reconcile_case", "review_candidates", "gemini_status", "socials", "cost")


# ---- input -------------------------------------------------------------------------------------------------

def gp_lead_id(lead_key: str) -> int:
    """Get Persons' integer lead_id (plan P11): crc32 of lead_key. Used only for LeadCost and logs."""
    return zlib.crc32(lead_key.encode("utf-8"))


def _value(state, name):
    return ((state.get(name) or {}).get("value")) or ""


def lead_from_state(state):
    """The db.Lead Get Persons is given for one lead state."""
    import db                                  # light: no graph import
    return db.Lead(id=gp_lead_id(state["lead_key"]), business_name=_value(state, "business_name"),
                   website=_value(state, "website"), address=_value(state, "address"), phone=_value(state, "phone"),
                   city=_value(state, "city"), state=_value(state, "region"), place_id=state.get("place_id") or "")


def gp_input(state):
    """Get Persons input for a lead state, built by run.lead_to_input (imports run, and so graph: live use only)."""
    import run
    return run.lead_to_input(lead_from_state(state))


# ---- output ------------------------------------------------------------------------------------------------

def flatten_cost(cost, gemini=None) -> dict:
    """LeadCost (or None) as plain numbers. Error lists become counts; no text is kept."""
    if cost is None:
        out = {k: 0 for k in ("haiku_input_tokens", "haiku_output_tokens", "sonnet_input_tokens",
                              "sonnet_output_tokens", "brave_calls", "brave_429", "brave_429_recovered",
                              "haiku_errors", "sonnet_errors", "brave_errors", "total_tokens")}
        out["estimated_usd"] = 0.0
    else:
        out = {"haiku_input_tokens": cost.haiku_input_tokens, "haiku_output_tokens": cost.haiku_output_tokens,
               "sonnet_input_tokens": cost.sonnet_input_tokens, "sonnet_output_tokens": cost.sonnet_output_tokens,
               "brave_calls": cost.brave_calls, "brave_429": cost.brave_429,
               "brave_429_recovered": cost.brave_429_recovered, "haiku_errors": len(cost.haiku_errors or []),
               "sonnet_errors": len(cost.sonnet_errors or []), "brave_errors": len(cost.brave_errors or []),
               "total_tokens": cost.total_tokens, "estimated_usd": float(cost.estimated_cost_usd())}
    out["gemini_usd"] = float((gemini or {}).get("cost_usd") or 0.0)
    return out


def _about_excerpt(about_text, first, last):
    """A window of the About page text around the delivered name (or its start if the name is not found)."""
    if not about_text:
        return None
    low = about_text.lower()
    pos = -1
    for part in (last, first):
        if part:
            pos = low.find(part.lower())
            if pos >= 0:
                break
    half = ABOUT_EXCERPT_CHARS // 2
    start = max(0, pos - half) if pos >= 0 else 0
    return about_text[start:start + ABOUT_EXCERPT_CHARS]


def _parse_candidates(raw):
    if raw is None or isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, list) else None


def map_output(res: dict, today=None) -> dict:
    """Get Persons final state -> OwnerOutput. Fields not copied (search_results, combined_source_text, why_this_person,
    about_page_text, the cost object) are dropped."""
    first, last = res.get("decision_maker_first_name"), res.get("decision_maker_last_name")
    named = bool(first or last)
    src = res.get("evidence_source")
    source_text = None
    if named and src == "about_page":
        source_text = _about_excerpt(res.get("about_page_text"), first, last)
    # brave_search: None. The source block is a Brave title and description, which are not stored (C24).
    # gemini_grounding: source text is an open item for phases 4 and 7 (left None).
    gemini = res.get("gemini") or {}
    out = {
        "first": first, "last": last, "goes_by": res.get("goes_by_name"), "title": res.get("title"),
        "confidence": (res.get("delivered_confidence") or res.get("confidence")) if named else None,
        **{k: res.get(k) for k in EVIDENCE_KEYS},
        "source_text": source_text,
        "retrieved_at": (today or datetime.date.today()).isoformat(),
        "gp_status": res.get("status"), "gp_error_detail": res.get("error_detail"),
        "reconcile_case": res.get("reconcile_case"),
        "review_candidates": _parse_candidates(res.get("review_candidates")),
        "gemini_status": gemini.get("status"),
        "socials": {k: res.get(k) for k in SOCIAL_KEYS},
        "cost": flatten_cost(res.get("cost"), gemini),
    }
    return out


def blank_output(gp_status, today=None) -> dict:
    """An OwnerOutput with no name (the stub's answer)."""
    out = {k: None for k in OWNER_KEYS}
    out.update({"gp_status": gp_status, "retrieved_at": (today or datetime.date.today()).isoformat(),
                "socials": {k: None for k in SOCIAL_KEYS}, "cost": flatten_cost(None)})
    return out


# ---- runners -----------------------------------------------------------------------------------------------

class StubRunner:
    """Default owner runner: no import of graph, no network, no spend. Returns a blank with gp_status 'stub'."""
    mode = "stub"
    is_stub = True

    async def __call__(self, state):
        return blank_output("stub")


class SavedRunner:
    """Owner names of an earlier Get Persons run (protocol Appendix D, D6): no import of graph, no network, no spend.
    owners: {lead_key: {"first", "last", "goes_by"}}; a lead that is not in it gets a blank."""
    mode = "saved"
    is_stub = False

    def __init__(self, owners):
        self.owners = owners

    async def __call__(self, state):
        return {**blank_output("saved"), **self.owners.get(state["lead_key"], {})}


def guard_console(log_path=DEFAULT_LOG_PATH):
    """Remove console handlers from the `graph` logger, move the root debug log to log_path and keep Brave text out of it
    (run.guard_log). Safe to repeat.
    A FileHandler is a StreamHandler subclass: only plain console handlers are removed here."""
    import run
    gl = logging.getLogger("graph")
    for h in list(gl.handlers):
        if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
            gl.removeHandler(h)
    run.guard_log()
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    return run.redirect_debug_log(log_path)


class GetPersonsError(Exception):
    """An error raised by Get Persons. Its message is the original type name: the original text could repeat Brave text,
    and the lead graph stores both the message and the exception in its checkpoint."""


class LiveRunner:
    """The real Get Persons. Spends money on every call (Brave, Anthropic). Imports graph on the first call."""
    mode = "live"
    is_stub = False

    def __init__(self, gp=None, log_path=DEFAULT_LOG_PATH, today=None):
        self._gp, self.log_path, self.today = gp, log_path, today
        self._graph = None

    def _ensure(self):
        if self._graph is None:
            import graph                       # first live call only
            guard_console(self.log_path)
            self._graph = graph
            if self._gp is None:
                self._gp = graph.graph.compile(checkpointer=False)

    async def __call__(self, state):
        self._ensure()
        # durability is passed explicitly: otherwise the inner graph inherits the lead graph's durability="sync" from
        # the run config and, having no checkpointer, waits on a checkpoint save that never started (langgraph
        # 1.2.10, pregel/main.py:2603 and 3462: AttributeError '_put_checkpoint_fut'). With no checkpointer the
        # value changes nothing else.
        try:
            res = await self._gp.ainvoke(gp_input(state), durability="async")
            return map_output(res, self.today)
        except Exception as e:                 # a node timeout is a cancellation, not an Exception: it passes through
            raise GetPersonsError(type(e).__name__) from None


def runner_for_mode(mode):
    """'live' (exactly) -> LiveRunner; anything else, including None, 'LIVE', '1' or 'true' -> StubRunner."""
    return LiveRunner() if mode == "live" else StubRunner()
