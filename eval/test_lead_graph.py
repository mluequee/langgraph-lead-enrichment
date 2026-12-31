"""Free checks for the phase 1 lead graph (src/lead_state.py, src/owner_node.py, src/lead_graph.py, langgraph.json).

    python eval/test_lead_graph.py

Offline: dummy keys are set before any import, sockets may only reach loopback (asyncio's own self-pipe), and
requests.get/post raise unless a test swaps in a fake. Get Persons is replaced by an injected owner runner, except
in the tests that run its real nodes with faked models and a faked Brave (the eval/test_export.py pattern).
Some checks run a child copy of this file (`--child <case> ...`) to get a clean process: module table, console
output, a killed process.

Fixtures use only invented names already used in the existing tests, bare-digit phone numbers and no street address.
"""
import ast
import asyncio
import datetime
import glob
import importlib.util
import inspect
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import zlib
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
sys.path.insert(0, HERE)

CHILD = len(sys.argv) > 1 and sys.argv[1] == "--child"

# ---- dummy keys and tracing off, before any import ----------------------------------------------------------
for _k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY"):
    os.environ[_k] = "test-key-not-real"          # load_dotenv never overrides these
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
if not CHILD:
    os.environ.pop("E2E_OWNER_MODE", None)
    os.environ.pop("E2E_QUALIFY_MODE", None)


# ---- network guard -----------------------------------------------------------------------------------------
class NetworkBlocked(Exception):
    pass


_LOOPBACK = {"127.0.0.1", "::1", "localhost", "", None}
_real_connect = socket.socket.connect
_real_getaddrinfo = socket.getaddrinfo


def _host(address):
    return address[0] if isinstance(address, tuple) else address


def _guard_connect(self, address):
    if _host(address) not in _LOOPBACK:
        raise NetworkBlocked(f"socket connect blocked")
    return _real_connect(self, address)


def _guard_create_connection(address, *a, **k):
    raise NetworkBlocked("create_connection blocked")


def _guard_getaddrinfo(host, *a, **k):
    if host not in _LOOPBACK:
        raise NetworkBlocked("getaddrinfo blocked")
    return _real_getaddrinfo(host, *a, **k)


def _guard_requests(*a, **k):
    raise NetworkBlocked("requests call blocked")


socket.socket.connect = _guard_connect
socket.create_connection = _guard_create_connection
socket.getaddrinfo = _guard_getaddrinfo
import requests                                    # noqa: E402
requests.get = _guard_requests
requests.post = _guard_requests

# ---- fixtures ----------------------------------------------------------------------------------------------
import lead_state as ls                            # noqa: E402

BIZ = "Zephyr Cuts"
OWNER_FIRST, OWNER_LAST = "Jane", "Rivera"
PHONE = "7045550100"
BBB = "https://www.bbb.org/us/nc/charlotte/profile/barber/Zephyr-Cuts-0473-1"
BRAVE_HIT = [{"url": BBB, "title": "Zephyr Cuts | BBB Business Profile", "description": "Zephyr Cuts owner Jane Rivera, Charlotte NC."}]
SHOP_ONLY = [{"url": "https://www.yelp.com/biz/zephyr-cuts-charlotte", "title": "Zephyr Cuts - Charlotte, NC - Yelp",
              "description": "Haircuts at Zephyr Cuts."}]
ABOUT_HTML = "Our founder and owner Jane Rivera started the shop in 2011."
TODAY = datetime.date(2026, 12, 10)


def make_lead(key="gpl:TEST0001", website=""):
    f = lambda v: ls.source_field(v, "fixture", "https://example.test/listing", "2026-12-10", f"listing text {v}")
    return ls.initial_state(key, "fixture", fields={
        "business_name": f(BIZ), "address": f("Charlotte, NC 28202"), "city": f("Charlotte"), "region": f("NC"),
        "postal_code": f("28202"), "phone": f(PHONE), "website": f(website)}, place_id="TESTPLACE0001")


def arun(coro):
    return asyncio.run(coro)


# ---- fakes for the real Get Persons nodes (the eval/test_export.py pattern) ----------------------------------
def owner_result(fg, first, last, title="Owner", conf="high", snippet="", url=""):
    return fg.OwnerResult(decision_maker_first_name=first, decision_maker_last_name=last, title=title,
                          confidence=conf, evidence_snippet=snippet, evidence_url=url, linkedin="Unknown",
                          instagram="Unknown", tiktok="Unknown", facebook="Unknown", why_this_person="because")


class FakeHaiku:
    def __init__(self, fg, search=None, about=None):
        self.fg, self.search, self.about = fg, search, about

    def invoke(self, prompt):
        parsed = self.about if prompt.startswith("From this About page") else self.search
        return {"raw": SimpleNamespace(usage_metadata={"input_tokens": 10, "output_tokens": 5}),
                "parsed": parsed or owner_result(self.fg, "Unknown", "Unknown", "Unknown", "low")}


class FakeSonnet:
    def invoke(self, prompt):
        return SimpleNamespace(content='{"verified_confidence":"low","verified_first_name":"Unknown",'
                                       '"verified_last_name":"Unknown","verified_evidence_snippet":"",'
                                       '"verified_evidence_url":"","alternative_first_name":"",'
                                       '"alternative_last_name":"","verification_reasoning":"none"}',
                               usage_metadata={"input_tokens": 20, "output_tokens": 8})


GEMINI_CALLS = []


def install_fakes(fg, case):
    """Swap Get Persons' models, Brave and fetches for fakes. case: brave | about | blank. Returns a restore()."""
    if case == "brave":
        haiku, brave, about_ok = FakeHaiku(fg, search=owner_result(fg, OWNER_FIRST, OWNER_LAST, conf="high",
                                                                   snippet="owner Jane Rivera", url=BBB.lower())), BRAVE_HIT, False
    elif case == "about":
        haiku, brave, about_ok = FakeHaiku(fg, about=owner_result(fg, OWNER_FIRST, OWNER_LAST, conf="high",
                                                                  snippet="founder and owner Jane Rivera")), SHOP_ONLY, True
    else:
        haiku, brave, about_ok = FakeHaiku(fg), SHOP_ONLY, False

    def fake_get(url, **kw):
        if "api.search.brave.com" in url:
            return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                                   json=lambda: {"web": {"results": brave}, "locations": {"results": []}})
        if about_ok and url.endswith("/about"):
            return SimpleNamespace(status_code=200, text=ABOUT_HTML)
        return SimpleNamespace(status_code=404, text="")

    def fake_ask_gemini(*a, **k):
        GEMINI_CALLS.append(1)
        return {"status": "error", "error": "fake", "cost_usd": 0.0, "seconds": 0.0}

    saved = (fg.structured_model, fg.reasoning_model, requests.get, fg.brave_key, fg.gemini_path.ask_gemini)
    fg.structured_model, fg.reasoning_model, requests.get, fg.brave_key = haiku, FakeSonnet(), fake_get, "k"
    fg.gemini_path.ask_gemini = fake_ask_gemini

    def restore():
        fg.structured_model, fg.reasoning_model, requests.get, fg.brave_key, fg.gemini_path.ask_gemini = saved
    return restore


WEBSITE_FOR = {"brave": "", "about": "https://zephyrcuts.example/", "blank": ""}


# ---- child processes ---------------------------------------------------------------------------------------
def child_main(args):
    case = args[0]
    if case == "studio-import":                  # import lead_graph under the mode in the environment
        import lead_graph
        print(json.dumps({"mode": lead_graph.studio_owner_runner.mode, "graph_loaded": "graph" in sys.modules,
                          "run_loaded": "run" in sys.modules, "checkpointer": lead_graph.studio_graph.checkpointer}))
        return 0
    if case in ("console", "console-noguard"):   # a live-mode call with a planted invented name
        import graph as fg
        restore = install_fakes(fg, "brave")
        try:
            if case == "console":
                import owner_node
                runner = owner_node.LiveRunner(log_path=args[1], today=TODAY)
                out = arun(runner(make_lead()))
                gl = __import__("logging").getLogger("graph")
                consoles = [h for h in gl.handlers if type(h).__name__ == "StreamHandler"]
                sys.stdout.write(json.dumps({"named": bool(out["first"]), "console_handlers": len(consoles)}) + "\n")
            else:
                import run
                fg.app.invoke(run.lead_to_input(__import__("owner_node").lead_from_state(make_lead())))
        finally:
            restore()
        sys.stdout.flush()
        return 0
    if case in ("kill", "kill-async"):           # crm_sync kills the process on its first run
        import lead_graph
        cp_path, calls_path = args[1], args[2]
        if case == "kill-async":
            lead_graph.DURABILITY = "async"

        class FileCountingStub:
            is_stub = True

            async def __call__(self, state):
                with open(calls_path, "a") as fh:
                    fh.write("owner\n")
                import owner_node
                return owner_node.blank_output("stub")

        async def crm_kill(state):
            os._exit(3)
        lead_graph.crm_sync_node = crm_kill
        arun(lead_graph.run_leads([make_lead("gpl:TESTKILL")], cp_path, owner_runner=FileCountingStub()))
        return 0
    return 2


if CHILD:
    sys.exit(child_main(sys.argv[2:]))

# ---- main test process -------------------------------------------------------------------------------------
failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


def child(*args, env_extra=None, cwd=None, drop_env=()):
    env = dict(os.environ)
    for k in drop_env:
        env.pop(k, None)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, os.path.abspath(__file__), "--child", *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=300, env=env, cwd=cwd or ROOT)


TMP = tempfile.mkdtemp(prefix="lead_graph_test_")

# ---- 0. the network guard tests itself ----------------------------------------------------------------------
def blocked(fn):
    try:
        fn()
    except NetworkBlocked:
        return True
    except Exception:
        return False
    return False


check("guard: create_connection to a public host is blocked", blocked(lambda: socket.create_connection(("example.com", 80))))
check("guard: getaddrinfo for a public host is blocked", blocked(lambda: socket.getaddrinfo("example.com", 443)))
check("guard: a raw socket connect to a public address is blocked",
      blocked(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(("93.184.216.34", 80))))
check("guard: requests.get and requests.post are blocked",
      blocked(lambda: requests.get("https://example.com")) and blocked(lambda: requests.post("https://example.com")))
check("guard: an asyncio loop still starts (its self-pipe uses loopback)", arun(asyncio.sleep(0, result=True)) is True)

import owner_node                                  # noqa: E402
import lead_graph                                  # noqa: E402
check("importing lead_graph with no owner mode does not import Get Persons", "graph" not in sys.modules)

# ---- 1. schema ---------------------------------------------------------------------------------------------
lead = make_lead()
check("schema: initial state round-trips through JSON unchanged", json.loads(json.dumps(lead)) == lead)
check("schema: six stages pending, status running, empty reason codes and errors",
      lead["stage_status"] == {s: "pending" for s in ls.STAGES} and lead["status"] == "running"
      and lead["reason_codes"] == [] and lead["errors"] == [] and lead["route"] is None)
check("schema: every source field carries value, source, source_url, retrieved_at, source_text",
      all(set(lead[n]) == {"value", "source", "source_url", "retrieved_at", "source_text"} for n in ls.SOURCE_FIELDS))
valid = [{"decision": "qualified", "reason_code": None, "unsure_test": None, "evidence": []},
         {"decision": None, "reason_code": None, "unsure_test": None, "evidence": []}]
valid += [{"decision": "open_not_proven", "reason_code": "OPEN_NOT_PROVEN", "unsure_test": None, "evidence": []}]    # C19
valid += [{"decision": "not_qualified", "reason_code": c, "unsure_test": None, "evidence": []} for c in ls.FAIL_CODES]
valid += [{"decision": "unsure", "reason_code": "UNSURE", "unsure_test": t,
           "evidence": [{"url": "u", "retrieved_at": "d", "source_text": "t"}]} for t in ls.QUALIFY_TESTS]


def accepted(q):
    try:
        ls.validate_qualify(q)
        return True
    except ValueError:
        return False


check(f"validate_qualify accepts all {len(valid)} valid Appendix A combinations", all(accepted(q) for q in valid))
invalid = [{"decision": "qualified", "reason_code": "NOT_OPERATING", "unsure_test": None, "evidence": []},
           {"decision": "qualified", "reason_code": None, "unsure_test": "barbershop", "evidence": []},
           {"decision": "not_qualified", "reason_code": None, "unsure_test": None, "evidence": []},
           {"decision": "not_qualified", "reason_code": "UNSURE", "unsure_test": "storefront", "evidence": []},
           {"decision": "not_qualified", "reason_code": "NOT_BARBERSHOP", "unsure_test": "barbershop", "evidence": []},
           {"decision": "unsure", "reason_code": "UNSURE", "unsure_test": None, "evidence": []},
           {"decision": "unsure", "reason_code": "NO_STOREFRONT", "unsure_test": "storefront", "evidence": []},
           {"decision": "unsure", "reason_code": "UNSURE", "unsure_test": "location", "evidence": []},
           {"decision": "open_not_proven", "reason_code": None, "unsure_test": None, "evidence": []},
           {"decision": "open_not_proven", "reason_code": "UNSURE", "unsure_test": "operating", "evidence": []},
           {"decision": "open_not_proven", "reason_code": "OPEN_NOT_PROVEN", "unsure_test": "operating", "evidence": []},
           {"decision": "not_qualified", "reason_code": "OPEN_NOT_PROVEN", "unsure_test": None, "evidence": []},
           {"decision": "unsure", "reason_code": "OPEN_NOT_PROVEN", "unsure_test": "operating", "evidence": []},
           {"decision": "qualified", "reason_code": "OPEN_NOT_PROVEN", "unsure_test": None, "evidence": []},
           {"decision": "maybe", "reason_code": None, "unsure_test": None, "evidence": []},
           {"decision": "qualified", "reason_code": None, "unsure_test": None, "evidence": "url"},
           {"decision": "qualified", "reason_code": None, "unsure_test": None},
           {"decision": None, "reason_code": "UNSURE", "unsure_test": None, "evidence": []}]
check(f"validate_qualify rejects all {len(invalid)} invalid combinations", not any(accepted(q) for q in invalid))
check("schema: the five fail codes and four tests are exactly Appendix A's",
      set(ls.FAIL_CODES) == {"NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING", "DUPLICATE_ADDRESS"}
      and ls.QUALIFY_TESTS == ("barbershop", "storefront", "independent", "operating"))
check("schema: the operating values are C19(a)'s five",
      getattr(ls, "OPERATING_VALUES", None) == ("closed", "unclear", "confirmed_open", "not_checked", "no_closing_signs"))
check("schema: OPEN_NOT_PROVEN is no forced-review reason, UNSURE is",
      "OPEN_NOT_PROVEN" in ls.QUALIFY_REASONS and not lead_graph.needs_review({"reason_codes": ["OPEN_NOT_PROVEN"]})
      and lead_graph.needs_review({"reason_codes": ["UNSURE"]}))


def raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False


check("schema: a lead_key that does not match its source is refused",
      raises(lambda: ls.initial_state("gpl:X", "overture")) and raises(lambda: ls.initial_state("ovt:", "overture"))
      and raises(lambda: ls.initial_state("abc", "fixture")) and raises(lambda: ls.initial_state("ovt:X", "web")))
check("schema: an unknown source field or field source is refused",
      raises(lambda: ls.initial_state("ovt:X", "overture", fields={"emails": ls.source_field()}))
      and raises(lambda: ls.source_field("x", "google_maps")))

# ---- 2. graph shape ----------------------------------------------------------------------------------------
g = lead_graph.build_lead_graph()
edges = g.builder.edges
check("shape: START -> intake, owner -> contact -> score_route -> crm_sync -> END (fixed edges)",
      edges == {("__start__", "intake"), ("owner", "contact"),
                ("contact", "score_route"), ("score_route", "crm_sync"), ("crm_sync", "__end__")})
branches = {k: dict(v) for k, v in g.builder.branches.items() if v}
check("shape: two conditional edges: intake keep -> qualify, skip -> score_route; qualify go -> owner, stop -> score_route",
      set(branches) == {"intake", "qualify"} and len(branches["intake"]) == len(branches["qualify"]) == 1
      and next(iter(branches["intake"].values())).ends == {"keep": "qualify", "skip": "score_route"}
      and next(iter(branches["qualify"].values())).ends == {"go": "owner", "stop": "score_route"})
check("shape: the six stages plus the error handler, nothing else",
      set(g.builder.nodes) == set(ls.STAGES) | {"__default_error_handler__"})
check("shape: every node and the error handler is async",
      all(inspect.iscoroutinefunction(f) for f in (lead_graph.intake_node, lead_graph.qualify_node,
                                                   lead_graph.contact_node, lead_graph.score_route_node,
                                                   lead_graph.crm_sync_node, lead_graph.on_node_error,
                                                   lead_graph.make_owner_node(owner_node.StubRunner()),
                                                   lead_graph.make_qualify_node(lambda state: None))))
check("shape: building twice works (a fresh builder each call)", lead_graph.build_lead_graph() is not g)
specs = g.builder.nodes
check("shape: owner timeout 900 s, qualify 180 s, contact 300 s, other nodes 30 s, no retry policy",
      {s: specs[s].timeout.run_timeout for s in ls.STAGES} == {**dict.fromkeys(ls.STAGES, 30), "owner": 900, "qualify": 180,
                                                                       "contact": 300}
      and all(specs[s].retry_policy is None for s in specs))


class CountingStub:
    is_stub = True

    def __init__(self, sleep=0.0, boom=None, gp_status="stub"):
        self.calls, self.sleep, self.boom, self.gp_status = {}, sleep, boom, gp_status

    async def __call__(self, state):
        self.calls[state["lead_key"]] = self.calls.get(state["lead_key"], 0) + 1
        if self.sleep:
            await asyncio.sleep(self.sleep)
        if self.boom:
            raise self.boom
        return owner_node.blank_output(self.gp_status)


def run_one(runner=None, timeouts=None, lead=None):
    gr = lead_graph.build_lead_graph(owner_runner=runner or CountingStub(), timeouts=timeouts)
    return arun(gr.ainvoke(lead or make_lead()))


# ---- 3. placeholders ---------------------------------------------------------------------------------------
res = run_one()
check("placeholders: every source field is unchanged",
      all(res[n] == lead[n] for n in ls.SOURCE_FIELDS + ("socials", "place_id", "lead_key", "source")))
check("placeholders: intake 'ok', every other stage 'placeholder' (stub owner too), status ok, route None, no reasons",
      res["stage_status"] == {s: "ok" if s == "intake" else "placeholder" for s in ls.STAGES}
      and res["status"] == "ok" and res["route"] is None and res["reason_codes"] == [] and res["errors"] == [])
check("placeholders: the fixture lead is kept by intake with no reasons and no flags",
      res["intake"] == {"decision": "keep", "reasons": [], "flags": []})
check("placeholders: the stub owner output is a blank with gp_status 'stub'",
      res["owner"]["first"] is None and res["owner"]["gp_status"] == "stub" and set(res["owner"]) == set(owner_node.OWNER_KEYS))

# ---- 4. wrapper input --------------------------------------------------------------------------------------
sys.stdout.flush()                                 # graph re-wraps sys.stdout when it is imported
import logging                                     # noqa: E402
import graph as fg                                 # noqa: E402
import run                                         # noqa: E402
import db                                          # noqa: E402
import cost as cost_mod                            # noqa: E402
logging.disable(logging.CRITICAL)
inp = owner_node.gp_input(lead)
expected = run.lead_to_input(db.Lead(id=zlib.crc32(b"gpl:TEST0001"), business_name=BIZ, website="",
                                     address="Charlotte, NC 28202", phone=PHONE, city="Charlotte", state="NC",
                                     place_id="TESTPLACE0001"))
check("input: equals run.lead_to_input(Lead(...)) exactly", inp == expected)
check("input: exactly the seven Get Persons keys, lead_id = crc32(lead_key)",
      inp == {"business_name": BIZ, "lead_id": zlib.crc32(b"gpl:TEST0001"), "website": "",
              "address": "Charlotte, NC 28202", "phone": PHONE, "city": "Charlotte", "state": "NC"})
check("input: the Lead carries the place id; region maps to Get Persons' state",
      owner_node.lead_from_state(lead).place_id == "TESTPLACE0001" and owner_node.lead_from_state(lead).state == "NC")

# ---- 5. output mapping -------------------------------------------------------------------------------------
c = cost_mod.LeadCost(lead_id=1, business_name=BIZ, haiku_input_tokens=100, haiku_output_tokens=10, brave_calls=5)
c.brave_errors.append(f"error text naming {BIZ}")
gp_named = {"decision_maker_first_name": OWNER_FIRST, "decision_maker_last_name": OWNER_LAST, "goes_by_name": None,
            "title": "Owner", "confidence": "medium", "delivered_confidence": "high", "evidence_url": BBB,
            "evidence_domain": "bbb.org", "evidence_source": "brave_search", "evidence_url_kind": "direct",
            "other_evidence_urls": None, "source_tier": "primary", "status": "ok", "error_detail": None,
            "reconcile_case": "gemini_off", "review_candidates": '[{"first": "A", "last": "B"}]',
            "gemini": {"status": "off", "error": None}, "linkedin": None, "instagram": "https://instagram.test/z",
            "tiktok": None, "facebook": None, "cost": c, "search_results": [{"url": "x"}],
            "combined_source_text": "[1] block\nURL: " + BBB, "about_page_text": "long page"}
out = owner_node.map_output(gp_named, TODAY)
check("output: names, title, delivered confidence, evidence copied",
      (out["first"], out["last"], out["title"], out["confidence"], out["evidence_url"], out["source_tier"],
       out["evidence_source"]) == (OWNER_FIRST, OWNER_LAST, "Owner", "high", BBB, "primary", "brave_search"))
check("output: Brave path keeps the URL and the retrieval date and stores no source_text (C24)",
      out["source_text"] is None and out["evidence_url"] == BBB and out["retrieved_at"] == "2026-12-10")
check("output: review candidates parsed from JSON; socials and Gemini status copied",
      out["review_candidates"] == [{"first": "A", "last": "B"}] and out["socials"]["instagram"] == "https://instagram.test/z"
      and out["gemini_status"] == "off" and out["reconcile_case"] == "gemini_off")
check("output: cost flattened to numbers, error lists counted, no text kept",
      out["cost"]["haiku_input_tokens"] == 100 and out["cost"]["brave_calls"] == 5 and out["cost"]["brave_errors"] == 1
      and all(isinstance(v, (int, float)) for v in out["cost"].values()))
check("output: keys are exactly OwnerOutput; large fields and the cost object dropped",
      set(out) == set(owner_node.OWNER_KEYS) == set(ls.OwnerOutput.__annotations__)
      and BIZ not in json.dumps(out["cost"]))
check("output: plain JSON", json.loads(json.dumps(out)) == out)
blank = owner_node.map_output({**gp_named, "decision_maker_first_name": None, "decision_maker_last_name": None,
                               "review_candidates": None}, TODAY)
check("output: a blank has confidence None and source_text None", blank["confidence"] is None
      and blank["source_text"] is None and blank["first"] is None and blank["review_candidates"] is None)
check("output: unparseable review candidates become None",
      owner_node.map_output({**gp_named, "review_candidates": "{not json"}, TODAY)["review_candidates"] is None)
about_out = owner_node.map_output({**gp_named, "evidence_source": "about_page", "about_page_text": "x" * 1000 + ABOUT_HTML},
                                  TODAY)
check("output: About path source_text is an excerpt of the About text around the name",
      about_out["source_text"] is not None and OWNER_LAST in about_out["source_text"]
      and len(about_out["source_text"]) <= owner_node.ABOUT_EXCERPT_CHARS)
check("output: Gemini path source_text is left None (open item)",
      owner_node.map_output({**gp_named, "evidence_source": "gemini_grounding"}, TODAY)["source_text"] is None)
res = run_one(CountingStub(gp_status="error"))
check("output: Get Persons status error -> OWNER_GP_ERROR, route needs_review, status needs_review",
      res["reason_codes"] == ["OWNER_GP_ERROR"] and res["route"] == "needs_review" and res["status"] == "needs_review"
      and res["stage_status"]["crm_sync"] == "placeholder")

# ---- 6. the real Get Persons nodes, faked models and Brave -------------------------------------------------
GEMINI_CALLS.clear()
log_path = os.path.join(TMP, "gp_debug.log")
for case in ("brave", "about", "blank"):
    lead_c = make_lead(website=WEBSITE_FOR[case])
    restore = install_fakes(fg, case)
    try:
        runner = owner_node.LiveRunner(log_path=log_path, today=TODAY)
        wrapped = arun(runner(lead_c))
        direct = owner_node.map_output(fg.app.invoke(run.lead_to_input(owner_node.lead_from_state(lead_c))), TODAY)
    finally:
        restore()
    check(f"real nodes ({case}): wrapper result equals graph.app.invoke on the same fixture", wrapped == direct)
    if case == "brave":
        check("real nodes (brave): name delivered with its URL and date and no source_text (C24)",
              (wrapped["first"], wrapped["last"], wrapped["confidence"]) == (OWNER_FIRST, OWNER_LAST, "high")
              and wrapped["source_text"] is None and (wrapped["evidence_url"], wrapped["retrieved_at"], wrapped["gp_status"])
              == (BBB, "2026-12-10", "ok"))
    elif case == "about":
        check("real nodes (about): name delivered from the About page with an excerpt as source_text",
              wrapped["first"] == OWNER_FIRST and wrapped["evidence_source"] == "about_page"
              and wrapped["source_text"] and OWNER_LAST in wrapped["source_text"])
    else:
        check("real nodes (blank): no name, no confidence, no source text, status ok",
              wrapped["first"] is None and wrapped["confidence"] is None and wrapped["source_text"] is None
              and wrapped["gp_status"] == "ok")
check("real nodes: the live runner compiled Get Persons with checkpointer=False", runner._gp.checkpointer is False)
check("real nodes: the debug log was moved to the given path", os.path.exists(log_path)
      and any(getattr(h, "baseFilename", "") == os.path.abspath(log_path) for h in logging.getLogger().handlers))

# ---- 7. Gemini off -----------------------------------------------------------------------------------------
check("Gemini off: ask_gemini was never called", GEMINI_CALLS == [])
check("Gemini off: gemini_status 'off', and the wrapper left the switches off",
      wrapped["gemini_status"] == "off" and fg.GEMINI_ENABLED is False and not fg.gemini_path.is_allowed())

# ---- 8. timeout --------------------------------------------------------------------------------------------
stub = CountingStub(sleep=3.0)
res = run_one(stub, timeouts={"owner": 0.2})
check("timeout: owner past a 0.2 s override -> needs_review, status error, NODE_TIMEOUT:owner",
      res["route"] == "needs_review" and res["status"] == "error" and res["reason_codes"] == ["NODE_TIMEOUT:owner"])
check("timeout: owner 'timeout', contact 'skipped', score_route and crm_sync still ran",
      res["stage_status"]["owner"] == "timeout" and res["stage_status"]["contact"] == "skipped"
      and res["stage_status"]["score_route"] == "placeholder" and res["stage_status"]["crm_sync"] == "placeholder")
check("timeout: one error entry of type NodeTimeoutError; owner output not set",
      [(e["node"], e["kind"], e["type"]) for e in res["errors"]] == [("owner", "timeout", "NodeTimeoutError")]
      and res["owner"] is None)



class SlowGetPersons:
    async def ainvoke(self, *a, **k):
        await asyncio.sleep(3.0)


res = run_one(owner_node.LiveRunner(gp=SlowGetPersons(), log_path=log_path), timeouts={"owner": 0.2})
check("timeout: the live runner's error wrapper lets a node timeout through (NODE_TIMEOUT:owner, not GetPersonsError)",
      res["reason_codes"] == ["NODE_TIMEOUT:owner"] and [e["type"] for e in res["errors"]] == ["NodeTimeoutError"])

# ---- 9. error handler --------------------------------------------------------------------------------------
res = run_one(CountingStub(boom=RuntimeError("owner broke")))
check("error: owner raising -> NODE_ERROR:owner:RuntimeError, contact skipped, needs_review",
      res["reason_codes"] == ["NODE_ERROR:owner:RuntimeError"] and res["stage_status"]["owner"] == "error"
      and res["stage_status"]["contact"] == "skipped" and res["route"] == "needs_review" and res["status"] == "error"
      and res["stage_status"]["crm_sync"] == "placeholder")


async def _boom(state):
    raise RuntimeError("placeholder broke")


def with_node(name, fn, runner=None):
    saved = getattr(lead_graph, name)
    setattr(lead_graph, name, fn)
    try:
        return run_one(runner)
    finally:
        setattr(lead_graph, name, saved)


stub = CountingStub()
res = with_node("qualify_node", _boom, stub)
check("error: qualify raising -> NODE_ERROR:qualify:RuntimeError; owner and contact skipped; owner never called",
      res["reason_codes"] == ["NODE_ERROR:qualify:RuntimeError"] and res["stage_status"]["qualify"] == "error"
      and res["stage_status"]["owner"] == "skipped" and res["stage_status"]["contact"] == "skipped"
      and stub.calls == {} and res["stage_status"]["score_route"] == "placeholder")
res = with_node("intake_node", _boom)
check("error: intake raising -> qualify, owner, contact skipped",
      [res["stage_status"][s] for s in ls.STAGES] == ["error", "skipped", "skipped", "skipped", "placeholder", "placeholder"])
res = with_node("score_route_node", _boom)
check("error: score_route raising -> goes on to crm_sync, route needs_review",
      res["stage_status"]["score_route"] == "error" and res["stage_status"]["crm_sync"] == "placeholder"
      and res["route"] == "needs_review" and res["status"] == "error")
res = with_node("crm_sync_node", _boom)
check("error: crm_sync raising -> the run ends with status error (nothing left to resume)",
      res["stage_status"]["crm_sync"] == "error" and res["status"] == "error"
      and res["reason_codes"] == ["NODE_ERROR:crm_sync:RuntimeError"])


class BadStr(Exception):
    def __str__(self):
        raise ValueError("no str")


from langgraph.errors import NodeError            # noqa: E402
from langgraph.types import Command               # noqa: E402
cmd = arun(lead_graph.on_node_error(lead, NodeError(node="owner", error=BadStr())))
check("error: the handler does not raise on an exception whose str() raises",
      isinstance(cmd, Command) and cmd.update["errors"][0]["message"] == "" and cmd.goto == "score_route")
cmd = arun(lead_graph.on_node_error(lead, None))
check("error: the handler does not raise even on a broken NodeError (falls back to END)",
      isinstance(cmd, Command) and cmd.update["status"] == "error")

# ---- 10. checkpointer --------------------------------------------------------------------------------------
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver   # noqa: E402


def db_rows(path, sql):
    con = sqlite3.connect(path)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


cp = os.path.join(TMP, "cp10", "lead_graph.sqlite")
keys10 = ["gpl:TEST0010", "ovt:TEST0011", "gpl:TEST0012"]
out10 = arun(lead_graph.run_leads([make_lead(k) for k in keys10], cp, owner_runner=CountingStub()))
check("checkpoints: one thread per lead_key",
      {r[0] for r in db_rows(cp, "SELECT DISTINCT thread_id FROM checkpoints")} == set(keys10))
check("checkpoints: run_leads returns final states and counts (3 fresh, 3 ok)",
      out10["counts"]["fresh"] == 3 and out10["counts"]["status_ok"] == 3 and set(out10["states"]) == set(keys10))


async def read_back(path, key):
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        gr = lead_graph.build_lead_graph(checkpointer=saver)
        return await gr.aget_state({"configurable": {"thread_id": key}})


snap = arun(read_back(cp, keys10[1]))
check("checkpoints: the final state is readable from a new connection", snap.next == ()
      and snap.values["lead_key"] == keys10[1] and snap.values["status"] == "ok")
check("checkpoints: no pickle in checkpoints or writes",
      not db_rows(cp, "SELECT 1 FROM checkpoints WHERE type = 'pickle'")
      and not db_rows(cp, "SELECT 1 FROM writes WHERE type = 'pickle'"))

# with the REAL Get Persons nodes inside owner (faked models): no inner checkpoints stored
cp_live = os.path.join(TMP, "cp10live", "lead_graph.sqlite")
restore = install_fakes(fg, "brave")
try:
    live_out = arun(lead_graph.run_leads([make_lead("gpl:TEST0013")], cp_live,
                                         owner_runner=owner_node.LiveRunner(log_path=log_path, today=TODAY)))
    cp_ctrl = os.path.join(TMP, "cp10ctrl", "lead_graph.sqlite")
    arun(lead_graph.run_leads([make_lead("gpl:TEST0014")], cp_ctrl,
                              owner_runner=owner_node.LiveRunner(gp=fg.graph.compile(), log_path=log_path, today=TODAY)))
finally:
    restore()
check("checkpoints: real Get Persons inside owner delivered a name (the run really went through it)",
      live_out["states"]["gpl:TEST0013"]["owner"]["first"] == OWNER_FIRST)
check("checkpoints: no checkpoint with a non-empty namespace (no Get Persons internals stored)",
      not db_rows(cp_live, "SELECT 1 FROM checkpoints WHERE checkpoint_ns != ''")
      and not db_rows(cp_live, "SELECT 1 FROM writes WHERE checkpoint_ns != ''"))
check("checkpoints: control - Get Persons compiled WITHOUT checkpointer=False does store inner checkpoints",
      bool(db_rows(cp_ctrl, "SELECT 1 FROM checkpoints WHERE checkpoint_ns != ''")))
check("checkpoints: no pickle with the real nodes either",
      not db_rows(cp_live, "SELECT 1 FROM checkpoints WHERE type = 'pickle'")
      and not db_rows(cp_live, "SELECT 1 FROM writes WHERE type = 'pickle'"))

# ---- 11. resume after an infrastructure stop ---------------------------------------------------------------
class InfraStop(BaseException):
    """Stands in for an infrastructure stop. A BaseException that is not an Exception: langgraph's runner catches
    only Exception in a one-task step, so the error handler never sees it (KeyboardInterrupt and SystemExit behave
    the same but tear down the asyncio loop, so they are not used in-process)."""


KA, KB, KC = "gpl:TESTA", "gpl:TESTB", "gpl:TESTC"
cp11 = os.path.join(TMP, "cp11", "lead_graph.sqlite")
intake_calls = {}
orig_intake, orig_crm = lead_graph.intake_node, lead_graph.crm_sync_node
fired = []


async def counting_intake(state):
    intake_calls[state["lead_key"]] = intake_calls.get(state["lead_key"], 0) + 1
    return await orig_intake(state)


async def crm_stop_once_for_b(state):
    if state["lead_key"] == KB and not fired:
        fired.append(1)
        raise InfraStop()
    return await orig_crm(state)


stub11 = CountingStub()
lead_graph.intake_node, lead_graph.crm_sync_node = counting_intake, crm_stop_once_for_b
try:
    try:
        arun(lead_graph.run_leads([make_lead(KA), make_lead(KB)], cp11, owner_runner=stub11))
        stopped = False
    except InfraStop:
        stopped = True
    check("resume: the infrastructure stop bypassed the error handler and stopped the run", stopped)
    snap_b = arun(read_back(cp11, KB))
    check("resume: lead B is unfinished at crm_sync with no error recorded (the handler never ran)",
          snap_b.next == ("crm_sync",) and snap_b.values["errors"] == [] and snap_b.values["status"] == "running")
    check("resume: lead A finished before the stop", arun(read_back(cp11, KA)).next == ())
    out11 = arun(lead_graph.run_leads([make_lead(KA), make_lead(KB), make_lead(KC)], cp11, resume=True,
                                      owner_runner=stub11))
    check("resume: counts - A already finished (skipped), B resumed, C fresh",
          (out11["counts"]["already_finished"], out11["counts"]["resumed"], out11["counts"]["fresh"]) == (1, 1, 1))
    check("resume: owner called exactly once per lead across both runs", stub11.calls == {KA: 1, KB: 1, KC: 1})
    check("resume: intake ran exactly once per lead (B continued, not restarted)", intake_calls == {KA: 1, KB: 1, KC: 1})
    sb = out11["states"][KB]
    check("resume: B finished cleanly: crm_sync placeholder, status ok, no duplicated reason codes",
          sb["stage_status"]["crm_sync"] == "placeholder" and sb["status"] == "ok" and sb["reason_codes"] == []
          and sb["stage_status"]["owner"] == "placeholder")
    check("resume: every thread is finished afterwards", all(arun(read_back(cp11, k)).next == () for k in (KA, KB, KC)))

    # Why fresh input must never go to an existing thread: it restarts at intake and calls owner again.
    async def fresh_into_existing():
        async with AsyncSqliteSaver.from_conn_string(cp11) as saver:
            gr = lead_graph.build_lead_graph(checkpointer=saver, owner_runner=stub11)
            return await gr.ainvoke(make_lead(KA), {"configurable": {"thread_id": KA}})
    arun(fresh_into_existing())
    check("resume: (the hazard run_leads avoids) fresh input to a finished thread reruns intake and owner",
          intake_calls[KA] == 2 and stub11.calls[KA] == 2)
finally:
    lead_graph.intake_node, lead_graph.crm_sync_node = orig_intake, orig_crm

# a real process kill inside crm_sync, durability sync
cp_kill = os.path.join(TMP, "cpkill", "lead_graph.sqlite")
calls_file = os.path.join(TMP, "kill_owner_calls.txt")
r = child("kill", cp_kill, calls_file)
check("resume: the child process was killed inside crm_sync (exit 3)", r.returncode == 3)
snap_k = arun(read_back(cp_kill, "gpl:TESTKILL"))
check("resume: after the kill the checkpoint is on disk, unfinished at crm_sync", snap_k.next == ("crm_sync",))
stub_k = CountingStub()
outk = arun(lead_graph.run_leads([make_lead("gpl:TESTKILL")], cp_kill, resume=True, owner_runner=stub_k))
check("resume: the killed lead resumed without calling owner again",
      outk["counts"]["resumed"] == 1 and stub_k.calls == {} and outk["states"]["gpl:TESTKILL"]["status"] == "ok"
      and open(calls_file).read().count("owner") == 1)
cp_kill_a = os.path.join(TMP, "cpkilla", "lead_graph.sqlite")
r = child("kill-async", cp_kill_a, os.path.join(TMP, "kill_async_calls.txt"))
snap_ka = arun(read_back(cp_kill_a, "gpl:TESTKILL"))
print(f"INFO with durability 'async' a killed run left "
      f"{'no checkpoint' if snap_ka.created_at is None else 'next=' + str(snap_ka.next)} (why run_leads uses 'sync')")

# ---- 12. existing checkpoint file ----------------------------------------------------------------------------
before = os.path.getmtime(cp)
check("refuse: an existing checkpoint file without resume raises FileExistsError",
      raises(lambda: arun(lead_graph.run_leads([make_lead("gpl:TEST0099")], cp, owner_runner=CountingStub())), FileExistsError))
check("refuse: the existing file was not touched", os.path.getmtime(cp) == before
      and "gpl:TEST0099" not in {r[0] for r in db_rows(cp, "SELECT DISTINCT thread_id FROM checkpoints")})
check("refuse: resume with no checkpoint file raises FileNotFoundError",
      raises(lambda: arun(lead_graph.run_leads([make_lead()], os.path.join(TMP, "none", "x.sqlite"), resume=True)),
             FileNotFoundError))
check("refuse: duplicate lead_keys in one batch",
      raises(lambda: arun(lead_graph.run_leads([make_lead(), make_lead()], os.path.join(TMP, "dup", "x.sqlite")))))
rel = os.path.relpath(lead_graph.DEFAULT_CHECKPOINT_PATH, ROOT).replace("\\", "/")
ig = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", rel], capture_output=True)
check(f"refuse: the default checkpoint path {rel} is git-ignored", rel == "data/e2e/checkpoints/lead_graph.sqlite"
      and ig.returncode == 0)
ig = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "data/e2e/logs/get_persons_debug.log"], capture_output=True)
check("refuse: the default Get Persons debug log path is git-ignored", ig.returncode == 0)

# ---- 13. no names on the console ---------------------------------------------------------------------------
cwd13 = os.path.join(TMP, "cwd13")
os.makedirs(cwd13)
log13 = os.path.join(TMP, "console_debug.log")
r = child("console", log13, cwd=cwd13)
both = (r.stdout + r.stderr).lower()
check("console: the live-mode child ran and delivered the planted name", r.returncode == 0 and '"named": true' in r.stdout)
check("console: the planted business and owner names never appear in stdout/stderr",
      all(w not in both for w in ("zephyr", "rivera")))
check("console: the graph logger has no console handler after a live-mode call", '"console_handlers": 0' in r.stdout)
check("console: the debug output went to the redirected log, not the folder's langgraph_debug.log",
      os.path.exists(log13) and "Zephyr Cuts" in open(log13, encoding="utf-8").read()
      and "Zephyr" not in (open(os.path.join(cwd13, "langgraph_debug.log"), encoding="utf-8").read()
                           if os.path.exists(os.path.join(cwd13, "langgraph_debug.log")) else ""))
cwd13b = os.path.join(TMP, "cwd13b")
os.makedirs(cwd13b)
r = child("console-noguard", cwd=cwd13b)
check("console: control - without the guard Get Persons does print the name (the capture works)",
      "zephyr" in (r.stdout + r.stderr).lower())
gl = logging.getLogger("graph")
check("console: in this process too, no console handler on the graph logger after the live calls",
      not [h for h in gl.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)])

# ---- 14. langgraph.json ------------------------------------------------------------------------------------
cfg = json.load(open(os.path.join(ROOT, "langgraph.json"), encoding="utf-8"))
check("langgraph.json: graphs entry and dependencies", cfg.get("graphs") == {"lead_graph": "./src/lead_graph.py:studio_graph"}
      and cfg.get("dependencies") == ["."])
check("langgraph.json: env holds exactly LANGSMITH_TRACING=false, E2E_OWNER_MODE=stub and E2E_QUALIFY_MODE=stub (no key, no path)",
      cfg.get("env") == {"LANGSMITH_TRACING": "false", "E2E_OWNER_MODE": "stub", "E2E_QUALIFY_MODE": "stub"})
check("langgraph.json: no other top-level keys", set(cfg) == {"dependencies", "graphs", "env"})
file_part, attr = cfg["graphs"]["lead_graph"].split(":")
spec = importlib.util.spec_from_file_location("lead_graph_studio_check", os.path.join(ROOT, file_part))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
sg = getattr(mod, attr)
from langgraph.graph.state import CompiledStateGraph   # noqa: E402
check("langgraph.json: the graph path imports to a compiled graph with no checkpointer",
      isinstance(sg, CompiledStateGraph) and sg.checkpointer is None)

# ---- 15. owner mode ----------------------------------------------------------------------------------------
for label, env_extra, drop in (("unset", {}, ("E2E_OWNER_MODE",)), ("LIVE", {"E2E_OWNER_MODE": "LIVE"}, ()),
                               ("1", {"E2E_OWNER_MODE": "1"}, ()), ("true", {"E2E_OWNER_MODE": "true"}, ()),
                               ("stub", {"E2E_OWNER_MODE": "stub"}, ()), ("live ", {"E2E_OWNER_MODE": "live "}, ())):
    r = child("studio-import", env_extra=env_extra, drop_env=drop)
    try:
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        info = {}
    check(f"owner mode {label!r}: studio graph uses the stub, Get Persons and run not imported",
          info.get("mode") == "stub" and info.get("graph_loaded") is False and info.get("run_loaded") is False
          and info.get("checkpointer") is None)
r = child("studio-import", env_extra={"E2E_OWNER_MODE": "live"})
try:
    info = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    info = {}
check("owner mode 'live' (exactly): studio graph uses the real Get Persons runner, still imported lazily",
      info.get("mode") == "live" and info.get("graph_loaded") is False)
check("owner mode: runner_for_mode is stub for everything but 'live'",
      [owner_node.runner_for_mode(m).mode for m in (None, "", "LIVE", "Live", "1", "true", "yes", "live")]
      == ["stub"] * 7 + ["live"])

# ---- 16. layout and frozen check ---------------------------------------------------------------------------
EVAL_MODULES = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(HERE, "*.py"))}
bad = []
for path in glob.glob(os.path.join(SRC, "*.py")):
    for n in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        names = [a.name.split(".")[0] for a in n.names] if isinstance(n, ast.Import) else \
                [(n.module or "").split(".")[0]] if isinstance(n, ast.ImportFrom) else []
        bad += [(os.path.basename(path), x) for x in names if x in EVAL_MODULES]
check(f"layout: no src/ module imports from eval/ (found {bad})", not bad)
import e2e_frozen_check as efc                    # noqa: E402
st, lines = efc.check()
check(f"layout: the e2e frozen check passes {lines if st != 'PASS' else ''}", st == "PASS")

# ---- 17. fixture text --------------------------------------------------------------------------------------
import name_scan                                  # noqa: E402
own_text = open(os.path.abspath(__file__), encoding="utf-8").read()
check("fixtures: no separator-formatted phone number in this file", not name_scan._PHONE.search(own_text))

# ---- cleanup: close the debug log handler that points into the temp folder, then remove it ------------------
for h in list(logging.getLogger().handlers):
    if getattr(h, "baseFilename", "").startswith(os.path.abspath(TMP)):
        logging.getLogger().removeHandler(h)
        h.close()
import shutil                                     # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)

print("\nLead graph tests passed." if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
