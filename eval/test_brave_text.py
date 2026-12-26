"""Free checks for protocol C24 (eval/E2E_PROTOCOL.md): no Brave title or description is stored, and no run is traced.

    python eval/test_brave_text.py

Each of the three entry points that can run the live owner stage (src/e2e_run.py, src/run.py, eval/run_regression.py)
runs in a child process with the REAL Get Persons nodes, faked models and a faked Brave. The fake Brave results carry a
marker in every title and another in every description, and the fake models repeat both wherever a real model could:
the reason field, the evidence snippet, the verification reasoning, a parse error, an API error and a crash of the
whole graph. The child works in its own temp folder; afterwards every file in it (checkpoint, log, database, CSV) and
the console output are searched for the markers.

Failed model calls: each of the three model nodes gets the errors the Anthropic SDK builds from an answer. The log must
hold the error type and one code of ours (HTTP_<status>, or CREDIT for a credit balance that is too low), nothing else.

Tracing: with all four switches set to "true" and a key file that says the same, langsmith must read tracing as off once
an entry point is imported. A control child shows that the same switches turn it on without the entry point.

Offline: dummy keys and the network guard (eval/e2e_offline.py) come before any other import, in the children too.
Fixture names are the coined ones of eval/e2e_fixtures.py. Output is check names and counts only.
"""
import csv
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")
CHILD = sys.argv[2:] if sys.argv[1:2] == ["--child"] else None
_switches = {k: os.environ[k] for k in SWITCHES if k in os.environ}
import e2e_offline as off                          # noqa: E402  (dummy keys, network guard; it also sets two switches)
if CHILD:                                          # a child gets the switches its parent chose
    for _k in SWITCHES:
        os.environ.pop(_k, None)
    os.environ.update(_switches)

TITLE_MARK, DESC_MARK = "zqxtitlemark", "zqxdescmark"
FIRST, LAST = "Jane", "Rivera"
NAMED, NO_EVIDENCE, PARSE_ERROR, VERIFIED, CRASH, ODD_CONFIDENCE = SHOPS = (
    "Vorquelle Barber", "Brintzavo Barber", "Quessmora Barber", "Zandrufel Barber", "Plovitrax Barber", "Merkajoon Barber")
LOW_CREDIT = "Your credit balance is too low to access the Anthropic API."


def shop_url(shop):
    return f"https://www.bbb.org/us/nc/charlotte/profile/barber/{shop.replace(' ', '-')}-0473-1"


def hit(shop):
    return {"url": shop_url(shop), "title": f"{shop} | {TITLE_MARK}",
            "description": f"{shop} owner {FIRST} {LAST} {DESC_MARK}, Charlotte"}


def quoted(shop):
    """Text that repeats a Brave title and description, as a model answer or an API error can. Two lines on purpose."""
    return f"[1] {hit(shop)['title']}\n{hit(shop)['description']}"


def api_error(status, text, as_json=True):
    """The exception the Anthropic SDK raises for an error answer with this status and text."""
    import anthropic
    import httpx
    body = {"json": {"type": "error", "error": {"type": "x_error", "message": text}}} if as_json else {"text": text}
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.Anthropic(api_key="test-key-not-real")._make_status_error_from_response(
        httpx.Response(status, request=request, **body))


# ================================================================================================ child processes
SEEN = {"prompts_with_marks": 0, "searches": 0}


def shop_in(text):
    return next(s for s in SHOPS if s in text)


def install_fakes(fg):
    import requests

    def saw(prompt):
        SEEN["prompts_with_marks"] += TITLE_MARK in prompt and DESC_MARK in prompt

    class Haiku:
        def invoke(self, prompt):
            saw(prompt)
            shop = shop_in(prompt)
            raw = SimpleNamespace(usage_metadata={"input_tokens": 1, "output_tokens": 1})
            if shop == PARSE_ERROR:
                return {"raw": raw, "parsed": None, "parsing_error": ValueError(quoted(shop))}
            return {"raw": raw, "parsed": fg.OwnerResult(
                decision_maker_first_name=FIRST, decision_maker_last_name=LAST, title="Owner", linkedin="Unknown",
                instagram="Unknown", tiktok="Unknown", facebook="Unknown", why_this_person=quoted(shop),
                confidence="medium" if shop in (VERIFIED, ODD_CONFIDENCE) else "high", evidence_snippet=quoted(shop),
                evidence_url="https://not-a-source.example/" if shop == NO_EVIDENCE else shop_url(shop))}

    class Sonnet:
        def invoke(self, prompt):
            saw(prompt)
            shop = shop_in(prompt)
            if shop == NO_EVIDENCE:
                raise api_error(400, f"{LOW_CREDIT} {quoted(shop)}")
            ok = shop in (VERIFIED, ODD_CONFIDENCE)
            return SimpleNamespace(usage_metadata={"input_tokens": 1, "output_tokens": 1}, content=json.dumps({
                "verified_confidence": quoted(shop) if shop == ODD_CONFIDENCE else "medium" if ok else "low", "verified_first_name": FIRST if ok else "Unknown",
                "verified_last_name": LAST if ok else "Unknown", "verified_evidence_snippet": quoted(shop) if ok else "",
                "verified_evidence_url": shop_url(shop) if ok else "", "alternative_first_name": "",
                "alternative_last_name": "", "verification_reasoning": quoted(shop)}))

    def fake_get(url, params=None, **kw):
        if "api.search.brave.com" not in url:
            return SimpleNamespace(status_code=404, text="")
        SEEN["searches"] += 1
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {
            "web": {"results": [hit(shop_in(params["q"]))]}, "locations": {"results": []}})

    fg.structured_model, fg.reasoning_model, fg.brave_key, requests.get = Haiku(), Sonnet(), "k", fake_get


class Crashing:
    """The compiled Get Persons graph, except that one shop's call raises an error that repeats Brave text."""
    def __init__(self, app):
        self.app = app

    def invoke(self, lead_input, *a, **k):
        if lead_input["business_name"] == CRASH:
            raise ValueError(quoted(CRASH))
        return self.app.invoke(lead_input, *a, **k)

    async def ainvoke(self, lead_input, *a, **k):
        if lead_input["business_name"] == CRASH:
            raise ValueError(quoted(CRASH))
        return await self.app.ainvoke(lead_input, *a, **k)


def make_leads_db(path):
    import setup_database
    setup_database.init_database(reset=False, db_path=path)
    conn = sqlite3.connect(path)
    conn.executemany("INSERT INTO leads(place_id, business_name, website, address, phone, city, state) "
                     "VALUES (?, ?, '', '', '', 'Charlotte', 'NC')", [(f"FAKEPID-{i}", s) for i, s in enumerate(SHOPS)])
    conn.commit()
    conn.close()


def child_e2e():
    import e2e_run
    import e2e_fixtures as fx
    import owner_node
    os.makedirs("area")
    fx.make_db(os.path.join("area", "e2e.db"),
               [fx.spec(i, name=s, website=None, socials=[]) for i, s in enumerate(SHOPS)])
    import graph as fg
    install_fakes(fg)
    runner = owner_node.LiveRunner(gp=Crashing(fg.graph.compile(checkpointer=False)),
                                   log_path=os.path.abspath("get_persons_debug.log"))
    return e2e_run.main(["--area", fx.AREA, "--graph-run-id", "brave-text"], data_dir=os.path.abspath("area"),
                        owner_runner=runner)


def child_run():
    import run
    import graph as fg
    install_fakes(fg)
    run.app = Crashing(fg.app)
    make_leads_db("leads.db")
    files = {k: os.path.abspath(v) for k, v in {
        "db": "leads.db", "export": "enriched_leads.csv", "batch_stats": "batch_stats.csv",
        "skipped": "skipped_leads.csv", "log": "folder_debug.log"}.items()}
    run.paths.data_paths = lambda data_dir=None: files
    run.process_leads_batch(workers=1, data_dir="here")
    return 0


def child_regression():
    import run_regression as rr
    make_leads_db("leads.db")
    os.makedirs("data")
    rr.EVAL, rr.GT, rr.DB = os.getcwd(), os.path.abspath("truth.json"), os.path.abspath("leads.db")
    with open(rr.GT, "w", encoding="utf-8") as fh:
        json.dump([{"id": i, "business_name": s, "key": rr.key(s), "subset": "audit", "kind": "owner",
                    "owners": [{"first": FIRST, "last": LAST, "aliases": []}]} for i, s in enumerate(SHOPS)], fh)
    import graph as fg
    install_fakes(fg)
    fg.app = Crashing(fg.app)
    real_db = fg.LeadDatabase
    fg.LeadDatabase = lambda: real_db(rr.DB)
    sys.argv = ["run_regression.py", "--yes", "--verbose", "--workers", "1", "--ref"]
    rr.main()
    return 0


def failing_calls():
    """name -> (error, the type and code the log must show). Every text repeats Brave text."""
    q = quoted(NAMED)
    return {
        "HTTP 429": (api_error(429, q), "RateLimitError HTTP_429"),
        "HTTP 400": (api_error(400, q), "BadRequestError HTTP_400"),
        "HTTP 529": (api_error(529, q), "OverloadedError HTTP_529"),
        "HTTP 500, not JSON (its text does not name the status)": (api_error(500, q, as_json=False),
                                                                   "InternalServerError HTTP_500"),
        "HTTP 400, no credit": (api_error(400, f"{q} {LOW_CREDIT}"), "BadRequestError CREDIT"),
        "HTTP 400, no credit, not JSON": (api_error(400, f"{LOW_CREDIT.upper()} {q}", as_json=False),
                                          "BadRequestError CREDIT"),
        "no answer": (ConnectionError(q), "ConnectionError"),
        "no answer, a text that names a status": (RuntimeError(f"Error code: 429 - {q}"), "RuntimeError"),
        "a status that is no number": (type("OddError", (Exception,), {"status_code": q})(q), "OddError"),
    }


def child_codes():
    """Every failing call through each of the three model nodes, with the log guard on."""
    import run
    import graph as fg
    from cost import LeadCost
    run.guard_log()
    state = {"business_name": NAMED, "combined_source_text": quoted(NAMED), "about_page_text": quoted(NAMED),
             "decision_maker_first_name": FIRST, "decision_maker_last_name": LAST, "website": ""}

    class Raises:
        def __init__(self, error):
            self.error = error

        def invoke(self, _prompt):
            raise self.error
    for error, _expected in failing_calls().values():
        fg.structured_model = fg.reasoning_model = Raises(error)
        for node in (fg.extract_owner, fg.verify_owner, fg.extract_owner_from_about):
            node({**state, "cost": LeadCost(1, NAMED)})
    fg.reasoning_model = SimpleNamespace(invoke=lambda _p: SimpleNamespace(usage_metadata=None, content="{" + quoted(NAMED)))
    fg.verify_owner({**state, "cost": LeadCost(1, NAMED)})
    return 0


def child_tracing(module):
    """Import the entry point, then the keys and the graph as a run does, and report what langsmith reads."""
    if module != "control":
        __import__(module)
    import paths
    paths.load_env()
    if module != "control":
        import graph                               # noqa: F401
    from langsmith.utils import tracing_is_enabled
    sys.stdout.write("\nTRACING " + json.dumps({"on": bool(tracing_is_enabled()),
                                                "switches": [os.environ.get(k) for k in SWITCHES]}) + "\n")
    return 0


if CHILD:
    rc = {"e2e": child_e2e, "run": child_run, "regression": child_regression, "codes": child_codes,
          "tracing": lambda: child_tracing(CHILD[1])}[CHILD[0]]()
    sys.stdout.write("\nSEEN " + json.dumps(SEEN) + "\n")
    sys.stdout.flush()
    sys.exit(rc)

# =================================================================================================== the checks
check = off.Checker()
for label, ok in off.self_test():
    check(label, ok)
TMP = tempfile.TemporaryDirectory(prefix="test_brave_text_", ignore_cleanup_errors=True)
KEY_FILE = os.path.join(TMP.name, "keys.env")
with open(KEY_FILE, "w", encoding="utf-8") as _fh:
    _fh.write("".join(f"{k}=true\n" for k in SWITCHES) + "LANGSMITH_API_KEY=test-key-not-real\n")


def child(name, *args, switches="false"):
    """(return code, output, working folder) of one child. switches: value for all four, or None for unset (then the
    key file's "true" is the only one). "false" keeps tracing out of the stored-text checks."""
    folder = os.path.join(TMP.name, name)
    os.makedirs(folder)
    env = {k: v for k, v in os.environ.items() if k not in SWITCHES}
    env.update({"LANGGRAPH_ENV_FILE": KEY_FILE, "LANGSMITH_API_KEY": "test-key-not-real", "PYTHONIOENCODING": "utf-8"})
    env.update({k: switches for k in SWITCHES} if switches else {})
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", *args], cwd=folder, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return r.returncode, r.stdout + r.stderr, folder


def tail_json(out, tag):
    line = [x for x in out.splitlines() if x.startswith(tag + " ")]
    return json.loads(line[-1][len(tag) + 1:]) if line else {}


def marked_files(folder):
    """(files searched, the files that hold a marker: base name with the lead or stamp part left out)."""
    n, bad = 0, set()
    for base, _dirs, files in os.walk(folder):
        for f in files:
            n += 1
            with open(os.path.join(base, f), "rb") as fh:
                body = fh.read().lower()
            if TITLE_MARK.encode() in body or DESC_MARK.encode() in body:
                bad.add(f)
    return n, sorted(bad)


def read(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as fh:
        return fh.read()


def query(path, sql):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql)]
    finally:
        conn.close()


def common(name, folder, rc, out, log):
    seen = tail_json(out, "SEEN")
    check(f"{name}: the run finished (exit 0)", rc == 0)
    check(f"{name}: control - the fake Brave was searched 5 times for each of 5 shops, and both markers reached the "
          "models", seen.get("searches") == 25 and seen.get("prompts_with_marks", 0) >= 9)
    n, bad = marked_files(folder)
    check(f"{name}: no file holds a Brave title or description ({n} searched; with one: {', '.join(bad) or 'none'})",
          n >= 4 and not bad)
    check(f"{name}: the console shows none either", TITLE_MARK not in out and DESC_MARK not in out)
    text = read(folder, log)
    lines = text.splitlines()
    check(f"{name}: the log keeps each failed model call with its error type, CREDIT when the credit is used up, and "
          "nothing after it", "ERROR - Haiku extraction failed: ValueError" in lines
          and "ERROR - Sonnet verification failed: BadRequestError CREDIT" in lines)
    check(f"{name}: the log holds the pipeline's INFO lines and none of its DEBUG lines",
          any(x.startswith("INFO - Processing lead") for x in lines) and "Haiku extracted" not in text
          and "Evidence check failed" not in text)


# ---- 1. src/e2e_run.py ------------------------------------------------------------------------------------------
rc, out, D = child("e2e", "e2e")
common("e2e_run", D, rc, out, "get_persons_debug.log")


def final_states():
    """The final checkpointed state of every lead, by business name."""
    import asyncio
    import lead_graph
    import owner_node
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    cp = os.path.join(D, "area", "checkpoints", "brave-text.sqlite")

    async def go():
        async with AsyncSqliteSaver.from_conn_string(cp) as saver:
            g = lead_graph.build_lead_graph(checkpointer=saver, owner_runner=owner_node.StubRunner())
            snaps = [await g.aget_state({"configurable": {"thread_id": f"ovt:fx{i:04d}"}}) for i in range(len(SHOPS))]
            return {s.values["business_name"]["value"]: s.values for s in snaps}
    return asyncio.run(go())


ST = final_states()
for shop in (NAMED, VERIFIED):
    o = ST[shop]["owner"]
    check(f"e2e_run: a name delivered by {'Haiku' if shop == NAMED else 'Sonnet'} keeps its URL and retrieval date and "
          "stores no source text", (o["first"], o["last"], o["evidence_url"], o["source_text"])
          == (FIRST, LAST, shop_url(shop), None) and len(o["retrieved_at"] or "") == 10)
o = ST[ODD_CONFIDENCE]["owner"]
check("e2e_run: a verification whose confidence is no known level delivers no name and no confidence",
      (o["first"], o["last"], o["confidence"]) == (None, None, None))
err = ST[CRASH]["errors"]
check("e2e_run: a crash of Get Persons still sends the lead to needs_review, with the error type as its message",
      ST[CRASH]["status"] == "error" and ST[CRASH]["route"] == "needs_review" and len(err) == 1
      and (err[0]["node"], err[0]["kind"], err[0]["message"]) == ("owner", "error", "ValueError"))

# ---- 2. src/run.py ----------------------------------------------------------------------------------------------
rc, out, D = child("run", "run")
common("run", D, rc, out, "folder_debug.log")
rows = {r["business_name"]: r for r in query(os.path.join(D, "leads.db"),
                                              "SELECT l.business_name, r.* FROM results r JOIN leads l ON l.id = r.lead_id")}
check("run: one result per lead, and why_this_person is empty in all of them",
      set(rows) == set(SHOPS) and all(r["why_this_person"] is None for r in rows.values()))
check("run: a delivered name keeps its URL and the date of the run",
      all(rows[s]["decision_maker_last_name"] == LAST and rows[s]["evidence_url"] == shop_url(s)
          and rows[s]["processed_at"] for s in (NAMED, VERIFIED)))
check("run: a crashed lead is stored as an error with the error type only",
      (rows[CRASH]["status"], rows[CRASH]["error_detail"]) == ("error", "graph crashed: ValueError"))

# ---- 3. eval/run_regression.py -------------------------------------------------------------------------------------
_day = datetime.date.today().isoformat()
rc, out, D = child("regression", "regression")
_days = {_day, datetime.date.today().isoformat()}          # two only when midnight passes during the run
common("run_regression", D, rc, out, "langgraph_debug.log")
_csvs = [f for f in os.listdir(os.path.join(D, "data")) if f.startswith("results_")]
with open(os.path.join(D, "data", _csvs[0]), encoding="utf-8", newline="") as _fh:
    rows = {r["business_name"]: r for r in csv.DictReader(_fh)}
check("run_regression: the results CSV keeps the why_this_person column, empty in every row",
      len(_csvs) == 1 and set(rows) == set(SHOPS) and all(r["why_this_person"] == "" for r in rows.values()))
check("run_regression: a delivered name keeps its URL and its grade",
      all(rows[s]["evidence_url"] == shop_url(s) and rows[s]["grade"] == "full" for s in (NAMED, VERIFIED)))
check("run_regression: a crashed lead is an error row with the error type only",
      (rows[CRASH]["grade"], rows[CRASH]["error"]) == ("error", "ValueError"))

check("run_regression: verified_confidence keeps a known level and turns any other answer into 'invalid'",
      (rows[VERIFIED].get("verified_confidence"), rows[ODD_CONFIDENCE].get("verified_confidence")) == ("medium", "invalid"))
check("run_regression: a crashed lead has no verified_confidence (nothing was answered)",
      rows[CRASH].get("verified_confidence") == "")
check("run_regression: retrieved_at is the run date in every row, a crashed lead included",
      len({r.get("retrieved_at") for r in rows.values()}) == 1 and rows[CRASH].get("retrieved_at") in _days)
import run_regression                                  # noqa: E402
known = getattr(run_regression, "known_confidence", lambda v: v)
check("run_regression: only the exact words high, medium and low are kept",
      [known(v) for v in ("high", "medium", "low")] == ["high", "medium", "low"]
      and all(known(v) == "invalid" for v in ("High", "low ", "", None, 1, ["high"], {"high": 1}, "medium-high", "invalid")))

# ---- 4. the code of a failed model call --------------------------------------------------------------------------------
rc, out, D = child("codes", "codes")
_lines = read(D, "langgraph_debug.log").splitlines() if rc == 0 else []
for step in ("Haiku extraction", "Sonnet verification", "About-page extraction"):
    got = [x for x in _lines if x.startswith(f"ERROR - {step} failed")]
    want = [f"ERROR - {step} failed: {code}" for _e, code in failing_calls().values()]
    for i, name in enumerate(failing_calls()):
        check(f"codes: {step}, {name}: the type and code only", got[i:i + 1] == [want[i]] and len(got) == len(want))
check("codes: an answer of Sonnet that is no JSON is logged with the error type only",
      "WARNING - Sonnet JSON parse failed: JSONDecodeError" in _lines)
check("codes: no line of the log is anything else", rc == 0 and len(_lines) == 3 * len(failing_calls()) + 1)
n, bad = marked_files(D)
check("codes: neither the log nor the console holds any of the original text",
      rc == 0 and n >= 1 and not bad and TITLE_MARK not in out and DESC_MARK not in out)

# ---- 5. tracing -----------------------------------------------------------------------------------------------------
rc, out, _ = child("tr-control", "tracing", "control", switches="true")
check("tracing: control - with the switches set to true and no entry point, langsmith reads tracing as on",
      rc == 0 and tail_json(out, "TRACING").get("on") is True)
rc, out, _ = child("tr-control-file", "tracing", "control", switches=None)
check("tracing: control - switches in the key file alone turn it on too",
      rc == 0 and tail_json(out, "TRACING").get("on") is True)
for module in ("e2e_run", "run", "run_regression"):
    for where, value in (("set to true beforehand", "true"), ("only in the key file", None)):
        rc, out, _ = child(f"tr-{module}-{value}", "tracing", module, switches=value)
        got = tail_json(out, "TRACING")
        check(f"tracing: off in {module} with the switches {where}",
              rc == 0 and got.get("on") is False and got.get("switches") == ["false"] * 4)

TMP.cleanup()
sys.exit(check.finish())
