"""Free checks for the phase 2 intake rules (src/source_intake.py, Appendix B8) and the real intake node in
src/lead_graph.py (plan decisions 9 and 15).

    python eval/test_source_intake.py

Offline: dummy keys are set and the network guard is installed before any project or library import; the guard
tests itself. Sockets may reach loopback only (asyncio's self-pipe on Windows is a loopback socket pair); every other
connect, create_connection, a non-loopback getaddrinfo and requests.get/post raise. No DuckDB connection is made.

Fixtures are invented (coined words plus a generic word; each checked against tracked files with git grep -c: none
appears there). Output is check names, counts and numbers only: no fixture name or source value is printed, also not
in a failure message. The mutation checks run a mutated copy of src/source_intake.py (one rule removed, the
shared-domain threshold changed, or, under protocol B12, a flag rule made to skip, a skip rule made a flag, or flags
dropped or merged into reasons) against the same rule checks, and a mutated copy of src/lead_graph.py (flags dropped
from the intake dict, flags added to reason_codes, a flag deciding skip) against the intake_node checks; each mutation
must fail at least one of them.
"""
import asyncio
import contextlib
import copy
import io
import logging
import os
import socket
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")

# ---- dummy keys, before any import ------------------------------------------------------------------------
for _k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY"):
    os.environ[_k] = "test-key-not-real"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ.pop("E2E_OWNER_MODE", None)


# ---- network guard, before any import ---------------------------------------------------------------------
class NetworkBlocked(Exception):
    pass


_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect
_real_getaddrinfo = socket.getaddrinfo


def _host(address):
    return address[0] if isinstance(address, tuple) else address


def _guard_connect(self, address):
    if _host(address) not in _LOOPBACK:
        raise NetworkBlocked("socket connect blocked")
    return _real_connect(self, address)


def _guard_create_connection(*a, **k):
    raise NetworkBlocked("create_connection blocked")


def _guard_getaddrinfo(host, *a, **k):
    if host not in _LOOPBACK:
        raise NetworkBlocked("getaddrinfo blocked")
    return _real_getaddrinfo(host, *a, **k)


def _blocked(*a, **k):
    raise NetworkBlocked("requests call blocked")


socket.socket.connect = _guard_connect
socket.create_connection = _guard_create_connection
socket.getaddrinfo = _guard_getaddrinfo
import requests  # noqa: E402

requests.get = _blocked
requests.post = _blocked

failures = []
n_checks = 0


def check(label, ok):
    global n_checks
    n_checks += 1
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


def raises_blocked(fn):
    try:
        fn()
    except NetworkBlocked:
        return True
    except Exception:
        return False
    return False


def raises(fn, exc=Exception):
    """The exception fn raised if it is an `exc`, else None."""
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


def arun(coro):
    return asyncio.run(coro)


# ---- the guard tests itself -------------------------------------------------------------------------------
check("guard: create_connection raises", raises_blocked(lambda: socket.create_connection(("127.0.0.1", 9))))
check("guard: getaddrinfo for a public host raises", raises_blocked(lambda: socket.getaddrinfo("example.com", 443)))
_s = socket.socket()
check("guard: a socket connect to a public address raises", raises_blocked(lambda: _s.connect(("93.184.216.34", 80))))
_s.close()
check("guard: requests.get and requests.post raise",
      raises_blocked(lambda: requests.get("https://127.0.0.1:9/")) and raises_blocked(lambda: requests.post("https://x/")))
check("guard: an asyncio loop still starts (loopback self-pipe)", arun(asyncio.sleep(0, result=True)) is True)

sys.path.insert(0, SRC)
import intake  # noqa: E402
import lead_state as ls  # noqa: E402
import source_intake as si  # noqa: E402
from lead_state import (INTAKE_AT_NAME, INTAKE_BRAND, INTAKE_CLOSED, INTAKE_DENYLIST,  # noqa: E402
                        INTAKE_DUPLICATE_ADDRESS, INTAKE_SHARED_DOMAIN)

# Invented names (git grep -c: 0 tracked files each). Never printed.
NAME_AT = "Drevmoss Barber @ Kelvadine"
NAME_PLAIN = "Quintavo Barbershop"
NAMES = [NAME_AT, NAME_PLAIN, "Drevmoss", "Kelvadine", "Quintavo"]
DENY = sorted(intake.PLACE_ID_DENYLIST)[0]          # a real denylist entry of the frozen intake.py; never printed
GROUP = "addr:0123456789abcdef"
ALL_ATTRS = {"operating_status": "permanently_closed", "brand_name": "Kelvadine Group", "brand_wikidata": "Q999999991",
             "domain_frame_count": 3, "address_group": GROUP}


def st(name=NAME_PLAIN, place_id=None, attrs=None, key="ovt:si-1", source="fixture"):
    f = ls.source_field(name, "fixture", "https://example.test/listing", "2026-12-12", f"listing text {name}")
    return ls.initial_state(key, source, fields={"business_name": f}, place_id=place_id, source_attrs=attrs)


# ================================================================================== 1. the rule checks
def rule_cases():
    """(label, state, expected decide() output). The same table runs against decide and every mutant.
    Protocol B12: rules 2 and 3 skip (reasons); rules 1, 4 and 5 are flag-only (flags, decision keep)."""
    keep = {"decision": "keep", "reasons": [], "flags": []}

    def flagged(*codes):
        return {"decision": "keep", "reasons": [], "flags": list(codes)}

    def skip(*codes, flags=()):
        return {"decision": "skip", "reasons": list(codes), "flags": list(flags)}

    c = [
        ("rule 1 (flag): '@' in the name -> keep, flag INTAKE_AT_NAME", st(NAME_AT), flagged(INTAKE_AT_NAME)),
        ("rule 1 (flag): a denylisted Place ID -> keep, flag INTAKE_DENYLIST", st(place_id=DENY),
         flagged(INTAKE_DENYLIST)),
        ("rule 1 (flag): denylist and '@' together -> flag INTAKE_DENYLIST only (skip_reason checks the denylist "
         "first)", st(NAME_AT, DENY), flagged(INTAKE_DENYLIST)),
        ("rule 1 negative: plain name, no Place ID -> keep", st(), keep),
        ("rule 1 negative: plain name, a Place ID not on the denylist -> keep", st(place_id="TESTPLACE0001"), keep),
        ("rule 1 negative: no business name at all -> keep", st(name=None), keep),
        ("rule 2: permanently_closed -> INTAKE_CLOSED", st(attrs={"operating_status": "permanently_closed"}),
         skip(INTAKE_CLOSED)),
        ("rule 2 negative: temporarily_closed is kept", st(attrs={"operating_status": "temporarily_closed"}), keep),
        ("rule 2 negative: open is kept", st(attrs={"operating_status": "open"}), keep),
        ("rule 2 negative: None is kept", st(attrs={"operating_status": None}), keep),
        ("rule 2 negative: another value ('closed') is kept", st(attrs={"operating_status": "closed"}), keep),
        ("rule 3: brand_name only -> INTAKE_BRAND", st(attrs={"brand_name": "Kelvadine Group"}), skip(INTAKE_BRAND)),
        ("rule 3: brand_wikidata only -> INTAKE_BRAND", st(attrs={"brand_wikidata": "Q999999991"}),
         skip(INTAKE_BRAND)),
        ("rule 3: both brand fields -> INTAKE_BRAND once",
         st(attrs={"brand_name": "Kelvadine Group", "brand_wikidata": "Q999999991"}), skip(INTAKE_BRAND)),
        ("rule 3 negative: both None -> keep", st(attrs={"brand_name": None, "brand_wikidata": None}), keep),
        ("rule 3 negative: empty and blank strings -> keep", st(attrs={"brand_name": "", "brand_wikidata": "   "}),
         keep),
        ("rule 4 (flag): domain_frame_count 3 -> keep, flag INTAKE_SHARED_DOMAIN (B11(c): 3 or more locations)",
         st(attrs={"domain_frame_count": 3}), flagged(INTAKE_SHARED_DOMAIN)),
        ("rule 4 (flag): domain_frame_count 4 -> keep, flag INTAKE_SHARED_DOMAIN", st(attrs={"domain_frame_count": 4}),
         flagged(INTAKE_SHARED_DOMAIN)),
        ("rule 4 (flag): domain_frame_count 5 -> keep, flag INTAKE_SHARED_DOMAIN", st(attrs={"domain_frame_count": 5}),
         flagged(INTAKE_SHARED_DOMAIN)),
        ("rule 4 negative: domain_frame_count 2 -> keep (1 or 2 locations are fine: Appendix A2 test 3)",
         st(attrs={"domain_frame_count": 2}), keep),
        ("rule 4 negative: domain_frame_count 0 -> keep", st(attrs={"domain_frame_count": 0}), keep),
        ("rule 4 negative: domain_frame_count absent -> keep", st(attrs={"operating_status": "open"}), keep),
        ("rule 5 (flag): address_group present -> keep, flag INTAKE_DUPLICATE_ADDRESS",
         st(attrs={"address_group": GROUP}), flagged(INTAKE_DUPLICATE_ADDRESS)),
        ("rule 5 negative: address_group None -> keep", st(attrs={"address_group": None}), keep),
        ("rule 5 negative: address_group empty -> keep", st(attrs={"address_group": ""}), keep),
        ("all rules: '@' plus every attribute -> skip reasons closed, brand; flags at-name, shared domain, "
         "duplicate address (fixed order)", st(NAME_AT, attrs=ALL_ATTRS),
         skip(INTAKE_CLOSED, INTAKE_BRAND, flags=(INTAKE_AT_NAME, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS))),
        ("all rules: denylist plus every attribute -> flags start with INTAKE_DENYLIST",
         st(place_id=DENY, attrs=ALL_ATTRS),
         skip(INTAKE_CLOSED, INTAKE_BRAND, flags=(INTAKE_DENYLIST, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS))),
        ("all rules: attribute key order does not change the reason or flag order",
         st(NAME_AT, attrs=dict(reversed(list(ALL_ATTRS.items())))),
         skip(INTAKE_CLOSED, INTAKE_BRAND, flags=(INTAKE_AT_NAME, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS))),
        ("all attribute rules, plain name -> reasons closed, brand (primary INTAKE_CLOSED); two flags",
         st(attrs=ALL_ATTRS), skip(INTAKE_CLOSED, INTAKE_BRAND, flags=(INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS))),
        ("closed plus a flag -> skip, reasons INTAKE_CLOSED only, flags INTAKE_DUPLICATE_ADDRESS",
         st(attrs={"operating_status": "permanently_closed", "address_group": GROUP}),
         skip(INTAKE_CLOSED, flags=(INTAKE_DUPLICATE_ADDRESS,))),
        ("closed plus '@' -> skip, reasons INTAKE_CLOSED only, flags INTAKE_AT_NAME",
         st(NAME_AT, attrs={"operating_status": "permanently_closed"}), skip(INTAKE_CLOSED, flags=(INTAKE_AT_NAME,))),
        ("brand plus shared domain -> skip, reasons INTAKE_BRAND only, flags INTAKE_SHARED_DOMAIN",
         st(attrs={"brand_wikidata": "Q999999991", "domain_frame_count": 7}),
         skip(INTAKE_BRAND, flags=(INTAKE_SHARED_DOMAIN,))),
        ("all three flag rules, no skip rule -> keep with three flags",
         st(NAME_AT, attrs={"domain_frame_count": 3, "address_group": GROUP}),
         flagged(INTAKE_AT_NAME, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS)),
        ("empty source_attrs (fixture lead) -> keep", st(attrs={}), keep),
        ("every attribute present but none firing -> keep",
         st(attrs={"operating_status": "temporarily_closed", "brand_name": " ", "brand_wikidata": None,
                   "domain_frame_count": 2, "address_group": None}), keep),
    ]
    no_attrs = st()
    del no_attrs["source_attrs"]
    c.append(("a state with no source_attrs key -> keep", no_attrs, keep))
    return c


def run_rule_checks(decide):
    """[(label, ok)] for the rule table against one decide function. Never prints."""
    out = []
    for label, state, want in rule_cases():
        try:
            got = decide(state)
            ok = got == want
        except Exception:
            ok = False
        out.append((label, ok))
    return out


RULE_RESULTS = run_rule_checks(si.decide)
for label, ok in RULE_RESULTS:
    check(label, ok)

_s0 = st(NAME_AT, DENY, ALL_ATTRS)
_s0_copy = copy.deepcopy(_s0)
_r0 = si.decide(_s0)
check("decide: output has exactly decision, reasons and flags; both are lists",
      set(_r0) == {"decision", "reasons", "flags"} and isinstance(_r0["reasons"], list)
      and isinstance(_r0["flags"], list))
check("decide: the input state is not changed", _s0 == _s0_copy)
check("decide: every reason and flag is one of lead_state.INTAKE_REASONS",
      set(_r0["reasons"]) | set(_r0["flags"]) <= set(ls.INTAKE_REASONS))
SKIP_CODES = {INTAKE_CLOSED, INTAKE_BRAND}                      # B12(a)
FLAG_CODES = set(ls.INTAKE_REASONS) - SKIP_CODES                # B12(b)
_all_out = [si.decide(s) for _, s, _ in rule_cases()]
check("decide (B12): over every rule case, reasons hold only closed/brand and flags only the other four",
      all(set(o["reasons"]) <= SKIP_CODES and set(o["flags"]) <= FLAG_CODES for o in _all_out))
check("decide (B12): decision is skip exactly when there is a skip reason, whatever the flags",
      all((o["decision"] == "skip") == bool(o["reasons"]) for o in _all_out)
      and any(o["flags"] and o["decision"] == "keep" for o in _all_out))
check("decide (B12): FLAG_ONLY_RULES is rule 1, rule 4 and rule 5",
      si.FLAG_ONLY_RULES == (si._rule_skip_reason, si._rule_shared_domain, si._rule_address_group))
e = raises(lambda: si.decide(st(attrs={"domain_frame_count": "4"})), TypeError)
check("decide: a non-int domain_frame_count raises TypeError (not silently kept)", isinstance(e, TypeError))
e = raises(lambda: si.decide(st(attrs={"domain_frame_count": True})), TypeError)
check("decide: a bool domain_frame_count raises TypeError", isinstance(e, TypeError))
check("decide: SHARED_DOMAIN_MIN is 3 (B11(c))", si.SHARED_DOMAIN_MIN == 3)

# ================================================================================== 2. frozen intake.py, unchanged
check("intake: source_intake uses the frozen src/intake.py module",
      si.intake is intake and os.path.abspath(intake.__file__) == os.path.join(SRC, "intake.py"))
check("intake: skip_reason gives AT_SIGN_REASON for the '@' name and a 'Place ID denylist' reason for DENY",
      intake.skip_reason(NAME_AT) == intake.AT_SIGN_REASON
      and intake.skip_reason(NAME_PLAIN, DENY).startswith("Place ID denylist")
      and intake.skip_reason(NAME_PLAIN) is None)
_h_work = subprocess.run(["git", "-C", ROOT, "hash-object", "src/intake.py"], capture_output=True, text=True).stdout.strip()
_h_tag = subprocess.run(["git", "-C", ROOT, "rev-parse", "e2e-protocol:src/intake.py"], capture_output=True,
                        text=True).stdout.strip()
check("intake: src/intake.py is the e2e-protocol blob (unchanged)", bool(_h_work) and _h_work == _h_tag)
import ast  # noqa: E402

_tree = ast.parse(open(os.path.join(SRC, "source_intake.py"), encoding="utf-8").read())
_attrs_used = {n.attr for n in ast.walk(_tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
               and n.value.id == "intake"}
check("intake: source_intake calls intake.skip_reason only (never filter_leads or write_skipped_file)",
      "skip_reason" in _attrs_used and not ({"filter_leads", "write_skipped_file"} & _attrs_used))
_imports = {a.name.split(".")[0] for n in ast.walk(_tree) if isinstance(n, ast.Import) for a in n.names} | {
    (n.module or "").split(".")[0] for n in ast.walk(_tree) if isinstance(n, ast.ImportFrom)}
check("intake: source_intake imports no database, network or logging module",
      not ({"sqlite3", "duckdb", "requests", "socket", "urllib", "http", "logging", "e2e_db"} & _imports))

# ================================================================================== 3. appendix_a_code
_TABLE = {INTAKE_AT_NAME: "NOT_INDEPENDENT", INTAKE_DENYLIST: "NOT_INDEPENDENT", INTAKE_BRAND: "NOT_INDEPENDENT",
          INTAKE_SHARED_DOMAIN: "NOT_INDEPENDENT", INTAKE_CLOSED: "NOT_OPERATING",
          INTAKE_DUPLICATE_ADDRESS: "DUPLICATE_ADDRESS"}
for code, want in _TABLE.items():
    check(f"appendix_a_code: {code} -> {want}", si.appendix_a_code(code) == want)
check("appendix_a_code: the table covers every intake reason and only Appendix A fail codes",
      set(_TABLE) == set(ls.INTAKE_REASONS) and set(_TABLE.values()) <= set(ls.FAIL_CODES))
for bad in ("INTAKE_UNKNOWN", "", None, "NOT_INDEPENDENT", ["INTAKE_BRAND"]):
    check(f"appendix_a_code: unknown reason of type {type(bad).__name__} raises ValueError",
          isinstance(raises(lambda b=bad: si.appendix_a_code(b), ValueError), ValueError))

# ================================================================================== 4. no name printed or logged
_records = []


class _Grab(logging.Handler):
    def emit(self, record):
        _records.append(record.getMessage())


def captured(fn):
    """(result, text, exception): Python- and fd-level stdout and stderr captured, plus every log record."""
    out_py, err_py = io.StringIO(), io.StringIO()
    fo, fe = tempfile.TemporaryFile(mode="w+b"), tempfile.TemporaryFile(mode="w+b")
    root = logging.getLogger()
    grab, old_level = _Grab(level=logging.DEBUG), root.level
    root.addHandler(grab)
    root.setLevel(logging.DEBUG)
    sys.stdout.flush()
    sys.stderr.flush()
    saved = (os.dup(1), os.dup(2))
    os.dup2(fo.fileno(), 1)
    os.dup2(fe.fileno(), 2)
    result, exc = None, None
    try:
        with contextlib.redirect_stdout(out_py), contextlib.redirect_stderr(err_py):
            try:
                result = fn()
            except Exception as ex:
                exc = ex
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        os.close(saved[0])
        os.close(saved[1])
        root.removeHandler(grab)
        root.setLevel(old_level)
    fo.seek(0)
    fe.seek(0)
    text = "\n".join([out_py.getvalue(), err_py.getvalue(), fo.read().decode("utf-8", "replace"),
                      fe.read().decode("utf-8", "replace")])
    fo.close()
    fe.close()
    if exc is not None:
        text += f"\n{type(exc).__name__}: {exc}"
    return result, text, exc


_records.clear()
_res, _txt, _exc = captured(lambda: [si.decide(s) for _, s, _ in rule_cases()])
check("no output: decide over every rule case printed nothing and logged nothing",
      _exc is None and _txt.strip() == "" and _records == [])
_res, _txt, _exc = captured(lambda: si.decide(st(NAME_AT, attrs={"domain_frame_count": "x"})))
check("no output: an error from decide carries no name", isinstance(_exc, TypeError)
      and not any(n.lower() in _txt.lower() for n in NAMES))

# ================================================================================== 5. mutation checks
with open(os.path.join(SRC, "source_intake.py"), encoding="utf-8") as fh:
    SI_SRC = fh.read()
RULES_LINE = "RULES = (_rule_skip_reason, _rule_closed, _rule_brand, _rule_shared_domain, _rule_address_group)"
FLAG_LINE = "FLAG_ONLY_RULES = (_rule_skip_reason, _rule_shared_domain, _rule_address_group)"
MUTATIONS = [
    ("B12: rule 1 made to skip again (at-name/denylist)", FLAG_LINE,
     "FLAG_ONLY_RULES = (_rule_shared_domain, _rule_address_group)"),
    ("B12: rule 4 made to skip again (shared domain)", FLAG_LINE,
     "FLAG_ONLY_RULES = (_rule_skip_reason, _rule_address_group)"),
    ("B12: rule 5 made to skip again (address group)", FLAG_LINE,
     "FLAG_ONLY_RULES = (_rule_skip_reason, _rule_shared_domain)"),
    ("B12: rule 2 made a flag (closed)", FLAG_LINE,
     "FLAG_ONLY_RULES = (_rule_skip_reason, _rule_closed, _rule_shared_domain, _rule_address_group)"),
    ("B12: rule 3 made a flag (brand)", FLAG_LINE,
     "FLAG_ONLY_RULES = (_rule_skip_reason, _rule_brand, _rule_shared_domain, _rule_address_group)"),
    ("B12: a flag also makes the decision skip", '"skip" if reasons else "keep"',
     '"skip" if reasons or flags else "keep"'),
    ("B12: flags dropped from decide's output", '"reasons": reasons, "flags": flags}',
     '"reasons": reasons, "flags": []}'),
    ("B12: flags merged into reasons", '"reasons": reasons, "flags": flags}',
     '"reasons": reasons + flags, "flags": flags}'),
    ("rule 1 removed (intake.skip_reason)", RULES_LINE,
     "RULES = (_rule_closed, _rule_brand, _rule_shared_domain, _rule_address_group)"),
    ("rule 2 removed (permanently_closed)", RULES_LINE,
     "RULES = (_rule_skip_reason, _rule_brand, _rule_shared_domain, _rule_address_group)"),
    ("rule 3 removed (brand)", RULES_LINE,
     "RULES = (_rule_skip_reason, _rule_closed, _rule_shared_domain, _rule_address_group)"),
    ("rule 4 removed (shared domain)", RULES_LINE,
     "RULES = (_rule_skip_reason, _rule_closed, _rule_brand, _rule_address_group)"),
    ("rule 5 removed (address group)", RULES_LINE,
     "RULES = (_rule_skip_reason, _rule_closed, _rule_brand, _rule_shared_domain)"),
    ("rule 4 threshold 3 -> 4 (the old B8 value)", "SHARED_DOMAIN_MIN = 3\n", "SHARED_DOMAIN_MIN = 4\n"),
    ("rule 4 threshold 3 -> 2", "SHARED_DOMAIN_MIN = 3\n", "SHARED_DOMAIN_MIN = 2\n"),
    ("rule 4 '>=' -> '>'", "n >= SHARED_DOMAIN_MIN", "n > SHARED_DOMAIN_MIN"),
    ("rule 3 brand_wikidata ignored", '_present(attrs.get("brand_name")) or _present(attrs.get("brand_wikidata"))',
     '_present(attrs.get("brand_name"))'),
    ("rule 2 temporarily_closed also skipped", 'attrs.get("operating_status") == CLOSED_STATUS',
     'attrs.get("operating_status") in (CLOSED_STATUS, "temporarily_closed")'),
    ("order: brand before closed", "_rule_closed, _rule_brand,", "_rule_brand, _rule_closed,"),
    ("order: address group before shared domain (flags)", "_rule_shared_domain, _rule_address_group)\n#",
     "_rule_address_group, _rule_shared_domain)\n#"),
]
for label, old, new in MUTATIONS:
    if SI_SRC.count(old) != 1:
        check(f"mutation {label}: the target text occurs exactly once (could not apply)", False)
        continue
    mod = types.ModuleType("source_intake_mutant")
    mod.__file__ = os.path.join(SRC, "source_intake.py")
    exec(compile(SI_SRC.replace(old, new), "source_intake_mutant", "exec"), mod.__dict__)
    n_fail = sum(1 for _, ok in run_rule_checks(mod.decide) if not ok)
    print(f"INFO mutation {label}: {n_fail} of {len(RULE_RESULTS)} rule checks fail")
    check(f"mutation {label}: caught by at least one rule check ({n_fail} fail)", n_fail >= 1)
check("mutation control: the unmutated source passes every rule check",
      all(ok for ok in (o for _, o in RULE_RESULTS)))

# ================================================================================== 6. the intake node in the graph
import lead_graph  # noqa: E402
import owner_node  # noqa: E402

check("graph: importing lead_graph did not import Get Persons", "graph" not in sys.modules)
check("graph: needs_review ignores intake reasons (not forced-review reasons)",
      lead_graph.needs_review({"reason_codes": list(ls.INTAKE_REASONS), "errors": []}) is False)


class CountingStub:
    is_stub = True

    def __init__(self):
        self.calls = {}

    async def __call__(self, state):
        self.calls[state["lead_key"]] = self.calls.get(state["lead_key"], 0) + 1
        return owner_node.blank_output("stub")


STAGE_CALLS = {"qualify": {}, "contact": {}}
_orig = {n: getattr(lead_graph, n) for n in ("qualify_node", "contact_node", "score_route_node", "crm_sync_node")}


def _counting(stage, fn):
    async def node(state):
        STAGE_CALLS[stage][state["lead_key"]] = STAGE_CALLS[stage].get(state["lead_key"], 0) + 1
        return await fn(state)
    return node


lead_graph.qualify_node = _counting("qualify", _orig["qualify_node"])
lead_graph.contact_node = _counting("contact", _orig["contact_node"])

SKIP_STATUS = {"intake": "ok", "qualify": "skipped", "owner": "skipped", "contact": "skipped",
               "score_route": "placeholder", "crm_sync": "placeholder"}
KEEP_STATUS = {s: "ok" if s == "intake" else "placeholder" for s in ls.STAGES}
TMP = tempfile.mkdtemp(prefix="test_source_intake_")
ALL_GRAPH_OUT = []
try:
    stub = CountingStub()
    g = lead_graph.build_lead_graph(owner_runner=stub)
    k_skip, k_multi, k_keep, k_flag = "ovt:si-skip", "ovt:si-multi", "ovt:si-keep", "ovt:si-flag"
    r_skip = arun(g.ainvoke(st(key=k_skip, attrs={"operating_status": "permanently_closed"})))
    r_multi = arun(g.ainvoke(st(NAME_AT, key=k_multi, attrs=ALL_ATTRS)))
    r_keep = arun(g.ainvoke(st(key=k_keep, attrs={"operating_status": "open", "domain_frame_count": 2})))
    r_flag = arun(g.ainvoke(st(NAME_AT, key=k_flag, attrs={"domain_frame_count": 3, "address_group": GROUP})))
    check("graph skip: owner runner called 0 times for skipped leads (counter)",
          k_skip not in stub.calls and k_multi not in stub.calls)
    check("graph skip: qualify and contact never ran for skipped leads",
          not ({k_skip, k_multi} & (set(STAGE_CALLS["qualify"]) | set(STAGE_CALLS["contact"]))))
    check("graph skip: stage_status intake ok; qualify, owner, contact skipped; score_route and crm_sync ran",
          r_skip["stage_status"] == SKIP_STATUS and r_multi["stage_status"] == SKIP_STATUS)
    check("graph skip: intake = {decision skip, reasons, flags}",
          r_skip["intake"] == {"decision": "skip", "reasons": [INTAKE_CLOSED], "flags": []}
          and r_multi["intake"] == {"decision": "skip", "reasons": [INTAKE_CLOSED, INTAKE_BRAND],
                                    "flags": [INTAKE_AT_NAME, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS]})
    check("graph skip: reason_codes are the skip reasons only, in order (flags are not reason codes)",
          r_skip["reason_codes"] == [INTAKE_CLOSED] and r_multi["reason_codes"] == [INTAKE_CLOSED, INTAKE_BRAND])
    check("graph skip: status ok, route None, no errors, owner and qualify outputs unset",
          all(r["status"] == "ok" and r["route"] is None and r["errors"] == [] and r["owner"] is None
              and r["qualify"] is None and r["contact"] is None for r in (r_skip, r_multi)))
    check("graph keep: runs as before (intake ok, the rest placeholder, owner, qualify and contact once each)",
          r_keep["stage_status"] == KEEP_STATUS and stub.calls.get(k_keep) == 1
          and STAGE_CALLS["qualify"].get(k_keep) == 1 and STAGE_CALLS["contact"].get(k_keep) == 1
          and r_keep["intake"] == {"decision": "keep", "reasons": [], "flags": []} and r_keep["reason_codes"] == []
          and r_keep["status"] == "ok" and r_keep["route"] is None and r_keep["owner"]["gp_status"] == "stub")
    check("graph flag (B12): a lead with three flags and no skip rule reaches qualify, owner and contact once each",
          r_flag["stage_status"] == KEEP_STATUS and STAGE_CALLS["qualify"].get(k_flag) == 1
          and stub.calls.get(k_flag) == 1 and STAGE_CALLS["contact"].get(k_flag) == 1)
    check("graph flag (B12): intake keep with the flags recorded; no reason code, route None, status ok",
          r_flag["intake"] == {"decision": "keep", "reasons": [],
                               "flags": [INTAKE_AT_NAME, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS]}
          and r_flag["reason_codes"] == [] and r_flag["route"] is None and r_flag["status"] == "ok"
          and r_flag["errors"] == [])

    # ---- a mixed batch through run_leads
    stub_b = CountingStub()
    batch = [st(key="ovt:si-b1"), st(key="ovt:si-b2", attrs={"brand_name": "Kelvadine Group"}),
             st(NAME_AT, key="ovt:si-b3"), st(key="ovt:si-b4", attrs={"address_group": GROUP}),
             st(key="ovt:si-b5", attrs={"operating_status": "temporarily_closed"})]
    out_b, txt_b, exc_b = captured(lambda: arun(lead_graph.run_leads(batch, os.path.join(TMP, "mix.sqlite"),
                                                                     owner_runner=stub_b)))
    ALL_GRAPH_OUT.append(txt_b)
    sb = (out_b or {}).get("states", {})
    check("graph batch: 5 leads, all status ok", exc_b is None and out_b["counts"]["leads"] == 5
          and out_b["counts"]["status_ok"] == 5)
    check("graph batch: owner called once for each kept lead (flagged ones included) and never for a skipped one",
          stub_b.calls == {"ovt:si-b1": 1, "ovt:si-b3": 1, "ovt:si-b4": 1, "ovt:si-b5": 1})
    check("graph batch: decisions keep, skip, keep (flag), keep (flag), keep",
          [sb[f"ovt:si-b{i}"]["intake"]["decision"] for i in range(1, 6)] == ["keep", "skip", "keep", "keep", "keep"])
    check("graph batch: reason codes only on the skipped lead; flags only in intake",
          [sb[f"ovt:si-b{i}"]["reason_codes"] for i in (2, 3, 4)] == [[INTAKE_BRAND], [], []]
          and [sb[f"ovt:si-b{i}"]["intake"]["flags"] for i in (2, 3, 4)]
          == [[], [INTAKE_AT_NAME], [INTAKE_DUPLICATE_ADDRESS]])

    # ---- resume an unfinished skip lead: it stops at score_route (an infrastructure stop), then resumes
    class InfraStop(BaseException):
        """A BaseException that is not an Exception: the error handler never sees it (as in test_lead_graph)."""

    fired = []

    async def score_stop_once(state):
        if state["lead_key"] == "ovt:si-r1" and not fired:
            fired.append(1)
            raise InfraStop()
        return await _orig["score_route_node"](state)

    lead_graph.score_route_node = score_stop_once
    cp_r = os.path.join(TMP, "resume.sqlite")
    stub_r1 = CountingStub()
    rlead = st(key="ovt:si-r1", attrs={"operating_status": "permanently_closed"})
    try:
        arun(lead_graph.run_leads([rlead], cp_r, owner_runner=stub_r1))
        stopped = False
    except InfraStop:
        stopped = True
    check("graph resume: the skip lead stopped before score_route finished", stopped and stub_r1.calls == {})

    async def _snap():
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
        async with AsyncSqliteSaver.from_conn_string(cp_r) as saver:
            return await lead_graph.build_lead_graph(checkpointer=saver).aget_state(
                {"configurable": {"thread_id": "ovt:si-r1"}})
    snap = arun(_snap())
    check("graph resume: the checkpoint is unfinished at score_route, intake already recorded skip",
          snap.next == ("score_route",) and snap.values["intake"]["decision"] == "skip")
    stub_r2 = CountingStub()
    out_r, txt_r, exc_r = captured(lambda: arun(lead_graph.run_leads([rlead], cp_r, resume=True, owner_runner=stub_r2)))
    ALL_GRAPH_OUT.append(txt_r)
    rr = (out_r or {}).get("states", {}).get("ovt:si-r1", {})
    check("graph resume: resumed (not restarted), owner never called in either run",
          exc_r is None and out_r["counts"]["resumed"] == 1 and stub_r1.calls == {} and stub_r2.calls == {}
          and "ovt:si-r1" not in STAGE_CALLS["qualify"])
    check("graph resume: the lead ends ok, route None, skipped stages still skipped, reasons not duplicated",
          rr.get("status") == "ok" and rr.get("route") is None and rr.get("stage_status") == SKIP_STATUS
          and rr.get("reason_codes") == [INTAKE_CLOSED])
finally:
    for n, fn in _orig.items():
        setattr(lead_graph, n, fn)

# ---- intake raising still goes through the error handler (unchanged)
_orig_decide = si.decide


def _boom(state):
    raise RuntimeError("planted intake failure")


si.decide = _boom
try:
    r_err = arun(lead_graph.build_lead_graph(owner_runner=CountingStub()).ainvoke(st(key="ovt:si-err")))
finally:
    si.decide = _orig_decide
check("graph error: intake raising -> NODE_ERROR:intake:RuntimeError, qualify/owner/contact skipped, needs_review",
      r_err["reason_codes"] == ["NODE_ERROR:intake:RuntimeError"] and r_err["status"] == "error"
      and r_err["route"] == "needs_review"
      and [r_err["stage_status"][s] for s in ls.STAGES] == ["error", "skipped", "skipped", "skipped", "placeholder",
                                                             "placeholder"])

# ---- intake_node checks (B12), run against lead_graph.intake_node and against mutated copies of src/lead_graph.py
def node_cases():
    """(label, state, expected intake_node output)."""
    flags3 = [INTAKE_AT_NAME, INTAKE_SHARED_DOMAIN, INTAKE_DUPLICATE_ADDRESS]
    skipped = {"intake": "ok", "qualify": "skipped", "owner": "skipped", "contact": "skipped"}
    return [
        ("node: flags only -> keep, flags in intake, no reason_codes, only intake's stage status",
         st(NAME_AT, attrs={"domain_frame_count": 3, "address_group": GROUP}),
         {"intake": {"decision": "keep", "reasons": [], "flags": flags3}, "stage_status": {"intake": "ok"}}),
        ("node: closed plus flags -> skip, reason_codes the skip reason only, flags in intake",
         st(NAME_AT, attrs={"operating_status": "permanently_closed", "domain_frame_count": 3,
                            "address_group": GROUP}),
         {"intake": {"decision": "skip", "reasons": [INTAKE_CLOSED], "flags": flags3},
          "reason_codes": [INTAKE_CLOSED], "stage_status": skipped}),
        ("node: no rule -> keep, empty reasons and flags", st(),
         {"intake": {"decision": "keep", "reasons": [], "flags": []}, "stage_status": {"intake": "ok"}}),
    ]


def run_node_checks(node):
    out = []
    for label, state, want in node_cases():
        try:
            ok = arun(node(state)) == want
        except Exception:
            ok = False
        out.append((label, ok))
    return out


NODE_RESULTS = run_node_checks(lead_graph.intake_node)
for label, ok in NODE_RESULTS:
    check(label, ok)
with open(os.path.join(SRC, "lead_graph.py"), encoding="utf-8") as fh:
    LG_SRC = fh.read()
LG_MUTATIONS = [
    ("lead_graph: flags dropped from the intake dict", '"reasons": list(d["reasons"]), "flags": list(d["flags"])}',
     '"reasons": list(d["reasons"])}'),
    ("lead_graph: flags added to reason_codes on a skip", 'out["reason_codes"] = list(d["reasons"])',
     'out["reason_codes"] = list(d["reasons"]) + list(d["flags"])'),
    ("lead_graph: flags added to reason_codes on every lead", "    return out\n\n\ndef intake_route",
     '    out["reason_codes"] = list(d["reasons"]) + list(d["flags"])\n    return out\n\n\ndef intake_route'),
    ("lead_graph: a flag makes the node's decision skip", '{"decision": d["decision"], ',
     '{"decision": "skip" if d["reasons"] or d["flags"] else "keep", '),
]
for label, old, new in LG_MUTATIONS:
    if LG_SRC.count(old) != 1:
        check(f"mutation {label}: the target text occurs exactly once (could not apply)", False)
        continue
    mod = types.ModuleType("lead_graph_mutant")
    mod.__file__ = os.path.join(SRC, "lead_graph.py")
    exec(compile(LG_SRC.replace(old, new), "lead_graph_mutant", "exec"), mod.__dict__)
    n_fail = sum(1 for _, ok in run_node_checks(mod.intake_node) if not ok)
    print(f"INFO mutation {label}: {n_fail} of {len(NODE_RESULTS)} node checks fail")
    check(f"mutation {label}: caught by at least one node check ({n_fail} fail)", n_fail >= 1)
check("mutation control: the unmutated intake_node passes every node check", all(ok for _, ok in NODE_RESULTS))

# ---- Studio graph and langgraph.json
from langgraph.graph.state import CompiledStateGraph  # noqa: E402

check("studio: studio_graph is compiled with no checkpointer and holds the intake branch",
      isinstance(lead_graph.studio_graph, CompiledStateGraph) and lead_graph.studio_graph.checkpointer is None
      and "intake" in lead_graph.studio_graph.builder.branches)
_lj_work = subprocess.run(["git", "-C", ROOT, "hash-object", "langgraph.json"], capture_output=True,
                          text=True).stdout.strip()
_lj_head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD:langgraph.json"], capture_output=True,
                          text=True).stdout.strip()
_lj_diff = subprocess.run(["git", "-C", ROOT, "diff", "--quiet", "HEAD", "--", "langgraph.json"]).returncode
check("studio: langgraph.json is unchanged against git HEAD (same blob, no diff)",
      bool(_lj_work) and _lj_work == _lj_head and _lj_diff == 0)

# ---- no name in any captured graph output
_all = "\n".join(ALL_GRAPH_OUT).lower()
check("output: the run_leads calls printed their counts line", _all.count("leads ") >= 2)
check("output: no invented name in captured graph output", not any(n.lower() in _all for n in NAMES))

import shutil  # noqa: E402

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{n_checks} checks")
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
