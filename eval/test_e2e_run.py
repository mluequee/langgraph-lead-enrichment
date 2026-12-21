"""Free checks for the phase 2 sourcing-fed lead graph run: src/e2e_run.py (plan P10).

    python eval/test_e2e_run.py

Offline: dummy keys are set and the network guard is installed before any project or library import; the guard
tests itself. Sockets may reach loopback only (asyncio's self-pipe on Windows is a loopback socket pair). The e2e
database is built in a temp folder from a synthetic parquet through source_job.load (DuckDB only through
source_overture.offline_connection()). Every e2e_run call passes the temp folder; the real area folder is never
touched. The owner is a counting stub; --owner live is called only to prove it refuses, and no eval/test_*.py holds
the cost-acceptance flag.

Fixtures are invented (coined words plus a generic word; each checked with git grep -c: no tracked file holds one).
The frame plants one lead per intake rule (four for the shared domain, two for the address group). Output is check
names and counts only.
"""
import ast
import contextlib
import glob
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile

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


check("guard: create_connection raises", raises_blocked(lambda: socket.create_connection(("127.0.0.1", 9))))
check("guard: getaddrinfo for a public host raises", raises_blocked(lambda: socket.getaddrinfo("example.com", 443)))
_s = socket.socket()
check("guard: a socket connect to a public address raises", raises_blocked(lambda: _s.connect(("93.184.216.34", 80))))
_s.close()
check("guard: requests.get and requests.post raise",
      raises_blocked(lambda: requests.get("https://127.0.0.1:9/")) and raises_blocked(lambda: requests.post("https://x/")))

sys.path.insert(0, SRC)
import e2e_db  # noqa: E402
import e2e_run  # noqa: E402
import intake  # noqa: E402
import lead_state as ls  # noqa: E402
import owner_node  # noqa: E402
import source_job as sj  # noqa: E402
import source_overture as so  # noqa: E402

check("import: e2e_run did not import Get Persons", "graph" not in sys.modules)

RELEASE = "2026-11-18.0"
RETRIEVED = "2026-12-12"
TMP = tempfile.mkdtemp(prefix="test_e2e_run_")
ALL_OUT, RUN_OUT = [], []

# Invented names (git grep -c: 0 tracked files each). PLANTED is checked against every captured output.
PLANTED = "Brascovine Barbershop"
N_KEEP2 = "Vrandolet Barber"
N_TEMP = "Plimdorque Barber Studio"
N_AT = "Ksemmira Barber @ Yeshvalton"
N_DENY = "Gorvashel Barbers"
N_CLOSED = "Oxtavren Barbers"
N_BRAND = "Wimbrelique Barber"
N_SHARED = "Trelmondy Barbers"
N_DUP = "Fennrastow Barbershop"
NAMES = [PLANTED, N_KEEP2, N_TEMP, N_AT, N_DENY, N_CLOSED, N_BRAND, N_SHARED, N_DUP, "Wimbrelique Group",
         "Brascovine", "Vrandolet", "Plimdorque", "Ksemmira", "Yeshvalton", "Gorvashel", "Oxtavren", "Wimbrelique",
         "Trelmondy", "Fennrastow"]
DENY = sorted(intake.PLACE_ID_DENYLIST)[0]          # a real denylist entry of the frozen intake.py; never printed

FX_COLUMNS = ("id VARCHAR, names STRUCT(\"primary\" VARCHAR), taxonomy STRUCT(\"primary\" VARCHAR, hierarchy VARCHAR[]), "
              "basic_category VARCHAR, brand STRUCT(wikidata VARCHAR, names STRUCT(\"primary\" VARCHAR)), "
              "sources STRUCT(property VARCHAR, dataset VARCHAR, license VARCHAR, record_id VARCHAR)[], "
              "phones VARCHAR[], websites VARCHAR[], socials VARCHAR[], emails VARCHAR[], "
              "addresses STRUCT(freeform VARCHAR, locality VARCHAR, postcode VARCHAR, region VARCHAR, country VARCHAR)[], "
              "operating_status VARCHAR, confidence DOUBLE, bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)")
CLT_BOX = {"xmin": -80.8, "xmax": -80.79, "ymin": 35.2, "ymax": 35.21}      # inside charlotte_dev
SRC_REC = [{"property": "", "dataset": "invented", "license": "CDLA-Permissive-2.0", "record_id": "1"}]
SHARED_SITE = "https://www.trelmondy-example.com/"


def row(id_, name, street, phone, website=None, status="open", brand=None):
    return (id_, {"primary": name}, {"primary": "barber", "hierarchy": ["barber"]}, "barber_shop", brand, SRC_REC,
            [phone], [website] if website else None, None, [],
            [{"freeform": street, "locality": "Charlotte", "postcode": "28299", "region": "NC", "country": "US"}],
            status, 0.9, CLT_BOX)


ROWS = [
    row("er-k1", PLANTED, "101 Alder Ln", "+17045550601", "https://brascovine-example.com/"),
    row("er-k2", N_KEEP2, "102 Birch Ln", "+17045550602"),
    row("er-temp", N_TEMP, "103 Cedar Ln", "+17045550603", status="temporarily_closed"),
    row("er-at", N_AT, "104 Dogwood Dr", "+17045550604"),
    row("er-deny", N_DENY, "105 Elm Ct", "+17045550605"),          # gets the denylisted Place ID through a link
    row("er-closed", N_CLOSED, "106 Fir Pl", "+17045550606", status="permanently_closed"),
    row("er-brand", N_BRAND, "107 Gum St", "+17045550607",
        brand={"wikidata": None, "names": {"primary": "Wimbrelique Group"}}),
    *[row(f"er-sh{i}", N_SHARED, f"20{i} {st} St", f"+1704555061{i}", SHARED_SITE)
      for i, st in ((1, "Holly"), (2, "Ivy"), (3, "Laurel"), (4, "Maple"))],   # one domain at 4 locations
    row("er-dup1", N_DUP, "300 Harbor Rd", "+17045550621"),        # B6(a): one address group of two
    row("er-dup2", N_DUP, "300 Harbor Road", "+17045550622"),
]
KEYS = sorted("ovt:" + r[0] for r in ROWS)
# Protocol B12: only closed and brand skip; at-name, denylist, shared domain and duplicate address are flags only.
WANT_REASONS = {"ovt:er-closed": [ls.INTAKE_CLOSED], "ovt:er-brand": [ls.INTAKE_BRAND]}
WANT_FLAGS = {"ovt:er-at": [ls.INTAKE_AT_NAME], "ovt:er-deny": [ls.INTAKE_DENYLIST],
              **{f"ovt:er-sh{i}": [ls.INTAKE_SHARED_DOMAIN] for i in range(1, 5)},
              "ovt:er-dup1": [ls.INTAKE_DUPLICATE_ADDRESS], "ovt:er-dup2": [ls.INTAKE_DUPLICATE_ADDRESS]}
KEEP = set(KEYS) - set(WANT_REASONS)                 # 11: the 3 plain leads and the 8 flagged ones
WANT_REASONS = {k: WANT_REASONS.get(k, []) for k in KEYS}
WANT_FLAGS = {k: WANT_FLAGS.get(k, []) for k in KEYS}


def captured(fn, keep=ALL_OUT):
    """(result, text, exception) with Python- and fd-level stdout and stderr captured; the text is kept for the
    name check at the end."""
    out_py, err_py = io.StringIO(), io.StringIO()
    fo, fe = tempfile.TemporaryFile(mode="w+b"), tempfile.TemporaryFile(mode="w+b")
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
            except BaseException as e:      # argparse exits with SystemExit; reported to the caller
                exc = e
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        os.close(saved[0])
        os.close(saved[1])
    fo.seek(0)
    fe.seek(0)
    text = "\n".join([out_py.getvalue(), err_py.getvalue(), fo.read().decode("utf-8", "replace"),
                      fe.read().decode("utf-8", "replace")])
    fo.close()
    fe.close()
    if exc is not None:
        text += f"\n{type(exc).__name__}: {exc}"
    keep.append(text)
    return result, text, exc


class CountingStub:
    is_stub = True

    def __init__(self):
        self.calls = {}

    async def __call__(self, state):
        self.calls[state["lead_key"]] = self.calls.get(state["lead_key"], 0) + 1
        return owner_node.blank_output("stub")


def run(argv, data_dir, runner=None):
    """e2e_run.main with the temp folder; its output also goes to RUN_OUT (checked for lead keys)."""
    res, text, exc = captured(lambda: e2e_run.main(argv, data_dir=data_dir, owner_runner=runner))
    RUN_OUT.append(text)
    return res, text, exc


# ---- build the database: synthetic parquet -> source_job.load (offline) ---------------------------------------
_c = so.offline_connection()
_c.execute(f"CREATE TABLE t ({FX_COLUMNS})")
_c.executemany("INSERT INTO t VALUES (" + ", ".join(["?"] * 14) + ")", ROWS)
P = os.path.join(TMP, "frame.parquet").replace("\\", "/")
_c.execute("COPY t TO $p (FORMAT PARQUET)", {"p": P})
_c.close()
D = os.path.join(TMP, "area")
AREA = "charlotte_dev"
summary, _t, exc = captured(lambda: sj.load(sj.source_areas.get_area(AREA), RELEASE, frame=P, data_dir=D,
                                            retrieved_at=RETRIEVED))
check("setup: source_job.load wrote the 13-lead frame (one address group, exit 0)", exc is None
      and summary["exit"] == 0 and summary["leads"] == len(ROWS) == 13 and summary["groups"] == 1)
DB = os.path.join(D, "e2e.db")
conn = e2e_db.connect(DB)
conn.execute("INSERT INTO option_c_links(place_id, lead_key, how, run_id) VALUES (?, 'ovt:er-deny', 'c', 'test-oc')",
             (DENY,))
check("setup: the shared domain counts 4 and the plain website 1 (domain_frame_count)",
      e2e_db.domain_frame_count(conn, "ovt:er-sh1") == 4 and e2e_db.domain_frame_count(conn, "ovt:er-k1") == 1)


def rows_for(gid):
    return {r["lead_key"]: r for r in conn.execute("SELECT * FROM graph_results WHERE graph_run_id = ?", (gid,))}


def total_rows():
    return conn.execute("SELECT count(*) FROM graph_results").fetchone()[0]


HEAD = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

# ================================================================================== 1. full run, stub owner
stub = CountingStub()
rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-full"], D, stub)
gr = rows_for("graph-test-full")
check("full run: exit 0", exc is None and rc == 0)
check("full run: graph_results rows equal the lead count (13), one per frame lead", len(gr) == 13
      and sorted(gr) == KEYS)
check("full run: the stub owner was called once per kept lead (flagged ones included) and never for a skipped one",
      stub.calls == {k: 1 for k in KEEP} and len(KEEP) == 11)
check("full run: the checkpoint file is <data folder>/checkpoints/<graph run id>.sqlite",
      os.path.isfile(os.path.join(D, "checkpoints", "graph-test-full.sqlite")))
_ok = True
for k, r in gr.items():
    it = json.loads(r["intake_json"])
    want = WANT_REASONS[k]
    _ok &= it == {"decision": "skip" if want else "keep", "reasons": want, "flags": WANT_FLAGS[k]}
    _ok &= json.loads(r["reason_codes_json"]) == want
check("full run: every lead's stored intake (decision, reasons, flags) and reason codes are the planted ones; "
      "flags are never reason codes", _ok)
check("full run: every lead ends status ok with route None",
      all(r["status"] == "ok" and r["route"] is None for r in gr.values()))
check("full run: skipped leads have qualify, owner and contact 'skipped'; kept leads ran them",
      all([json.loads(r["stage_status_json"])[s] for s in ("intake", "qualify", "owner", "contact")]
          == (["ok", "placeholder", "placeholder", "placeholder"] if k in KEEP else ["ok", "skipped", "skipped", "skipped"])
          for k, r in gr.items()))
check("full run: code_commit is git rev-parse HEAD (as source_job records it)",
      bool(HEAD) and {r["code_commit"] for r in gr.values()} == {HEAD})
check("full run: counts line (13 leads, keep 11, skip 2, no decision 0)",
      "leads 13   intake keep 11   skip 2   no decision 0" in out)
check("full run: skips by reason counts real skips only (closed 1, brand 1)",
      "skips by reason (a lead counts under each of its reasons): INTAKE_CLOSED 1   INTAKE_BRAND 1\n" in out)
check("full run: skips by primary reason counted the same (one reason each here)",
      "skips by primary reason: INTAKE_CLOSED 1   INTAKE_BRAND 1\n" in out)
check("full run: flags by reason on their own line (1, 1, 4, 2)",
      "flags by reason (B12: flags never skip; a lead counts under each of its flags): INTAKE_AT_NAME 1   "
      "INTAKE_DENYLIST 1   INTAKE_SHARED_DOMAIN 4   INTAKE_DUPLICATE_ADDRESS 2\n" in out)
_sm = e2e_run.summarize([
    {"intake": {"decision": "skip", "reasons": [ls.INTAKE_CLOSED], "flags": [ls.INTAKE_AT_NAME]}, "status": "ok"},
    {"intake": {"decision": "keep", "reasons": [], "flags": [ls.INTAKE_AT_NAME, ls.INTAKE_SHARED_DOMAIN]},
     "status": "ok"},
    {"intake": {"decision": "skip", "reasons": [ls.INTAKE_BRAND]}, "status": "ok"},        # no flags key
    {"intake": None, "status": "error"}])
check("summarize: flags counted on kept and skipped leads alike, skips only from reasons, a missing flags key is 0",
      _sm["keep"] == 1 and _sm["skip"] == 2 and _sm["intake_none"] == 1
      and _sm["skips_by_reason"] == {ls.INTAKE_CLOSED: 1, ls.INTAKE_BRAND: 1}
      and _sm["flags_by_reason"] == {ls.INTAKE_AT_NAME: 2, ls.INTAKE_SHARED_DOMAIN: 1})
check("full run: status counts and rows written printed", "status: ok 13" in out
      and "graph_results rows written 13" in out and "graph run id graph-test-full" in out)

# ================================================================================== 2. refusals
_cp_full = os.path.join(D, "checkpoints", "graph-test-full.sqlite")
_mt = os.path.getmtime(_cp_full)
_before = total_rows()
stub2 = CountingStub()
rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-full"], D, stub2)
check("rerun same id: refused (non-zero, STOP) and nothing written",
      exc is None and rc not in (0, None) and "STOP" in out and total_rows() == _before and stub2.calls == {}
      and os.path.getmtime(_cp_full) == _mt)

_cp_pre = os.path.join(D, "checkpoints", "graph-test-precp.sqlite")
open(_cp_pre, "wb").close()
rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-precp"], D, stub2)
check("existing checkpoint file for a new id: refused, nothing written, the file untouched",
      rc not in (0, None) and "STOP" in out and not rows_for("graph-test-precp") and os.path.getsize(_cp_pre) == 0
      and stub2.calls == {})

KF = os.path.join(TMP, "keys_unknown.txt")
with open(KF, "w", encoding="utf-8") as fh:
    fh.write("ovt:er-k1\novt:er-nope\n")
rc, out, exc = run(["--area", AREA, "--keys-file", KF, "--graph-run-id", "graph-test-unknown"], D, stub2)
check("unknown key in the keys file: an error (non-zero, STOP), not a skip; nothing written, no checkpoint",
      rc not in (0, None) and "STOP" in out and "1 lead key(s)" in out and not rows_for("graph-test-unknown")
      and not os.path.exists(os.path.join(D, "checkpoints", "graph-test-unknown.sqlite")) and stub2.calls == {})
KF2 = os.path.join(TMP, "keys_repeat.txt")
with open(KF2, "w", encoding="utf-8") as fh:
    fh.write("ovt:er-k1\novt:er-k1\n")
rc, out, exc = run(["--area", AREA, "--keys-file", KF2, "--graph-run-id", "graph-test-repeat"], D, stub2)
check("repeated key in the keys file: an error, nothing written", rc not in (0, None) and "STOP" in out
      and not rows_for("graph-test-repeat"))

_live_made = []
_RealLive = owner_node.LiveRunner


class _LiveRecorder:
    def __init__(self, *a, **k):
        _live_made.append(1)


owner_node.LiveRunner = _LiveRecorder
try:
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-live", "--owner", "live"], D, stub2)
finally:
    owner_node.LiveRunner = _RealLive
check("--owner live without the cost flag: refused (non-zero, STOP), no live runner made, nothing written",
      rc not in (0, None) and "STOP" in out and _live_made == [] and not rows_for("graph-test-live")
      and not os.path.exists(os.path.join(D, "checkpoints", "graph-test-live.sqlite")) and stub2.calls == {})
check("--owner live refusal: Get Persons was never imported", "graph" not in sys.modules)
_FLAG = "i-accept" + "-cost"            # built from two parts so this file holds no string constant with the flag
_flag_hits = []
for _p in glob.glob(os.path.join(HERE, "test_*.py")):
    for _n in ast.walk(ast.parse(open(_p, encoding="utf-8").read())):
        if isinstance(_n, ast.Constant) and isinstance(_n.value, str) and _FLAG in _n.value:
            _flag_hits.append(os.path.basename(_p))
check("--owner live: no eval/test_*.py holds the cost-acceptance flag string", _flag_hits == [])
check("--owner: stub is the default, live is the only other choice",
      e2e_run.build_parser().parse_args(["--area", AREA]).owner == "stub"
      and e2e_run.build_parser().parse_args(["--area", AREA]).accept_cost is False)

rc, out, exc = run(["--area", "no_such_area", "--graph-run-id", "graph-test-x"], D, stub2)
check("unknown area: refused (non-zero, STOP)", rc not in (0, None) and "STOP" in out)
rc, out, exc = run(["--area", AREA, "--graph-run-id", "../escape"], D, stub2)
check("a graph run id with a path in it: refused, nothing written", rc not in (0, None) and "STOP" in out
      and not os.path.exists(os.path.join(D, "escape.sqlite")))
_empty = os.path.join(TMP, "no_db_here")
rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-nodb"], _empty, stub2)
check("no e2e database: refused, and no database file was created",
      rc not in (0, None) and "STOP" in out and not os.path.exists(os.path.join(_empty, "e2e.db")))
_ex = captured(lambda: e2e_run.main(["--graph-run-id", "x"], data_dir=D))[2]
check("--area is required (argparse refuses)", isinstance(_ex, SystemExit) and _ex.code not in (0, None))

# ================================================================================== 3. keys-file subset, default id
KF3 = os.path.join(TMP, "keys_subset.txt")
with open(KF3, "w", encoding="utf-8") as fh:
    fh.write("ovt:er-k1\n\n  ovt:er-at  \novt:er-closed\n")
stub3 = CountingStub()
rc, out, exc = run(["--area", AREA, "--keys-file", KF3, "--graph-run-id", "graph-test-subset"], D, stub3)
gs = rows_for("graph-test-subset")
check("keys file: only its 3 leads run and are written (blank line and spaces ignored)",
      rc == 0 and sorted(gs) == ["ovt:er-at", "ovt:er-closed", "ovt:er-k1"])
check("keys file: the stub owner ran for the kept leads only (the flagged '@' lead is kept)",
      stub3.calls == {"ovt:er-k1": 1, "ovt:er-at": 1})
check("keys file: counts line (3 leads, keep 2, skip 1)", "leads 3   intake keep 2   skip 1" in out)

KF4 = os.path.join(TMP, "keys_one.txt")
with open(KF4, "w", encoding="utf-8") as fh:
    fh.write("ovt:er-k2\n")
rc, out, exc = run(["--area", AREA, "--keys-file", KF4], D, CountingStub())
_m = re.search(r"graph run id (graph-\d{8}T\d{6}Z-[0-9a-f]{8})\b", out)
check("default graph run id: graph-<UTC yyyymmddThhmmssZ>-<8 hex>, its row written",
      rc == 0 and _m is not None and list(rows_for(_m.group(1))) == ["ovt:er-k2"]
      and os.path.isfile(os.path.join(D, "checkpoints", _m.group(1) + ".sqlite")))
check("default graph run ids differ between calls", e2e_run.new_graph_run_id() != e2e_run.new_graph_run_id())

# ================================================================================== 3b. one transaction per run
_real_write = e2e_db.write_graph_result
_writes = []


class PlantedWriteFailure(Exception):
    pass


def _fail_third(*a, **k):
    _writes.append(1)
    if len(_writes) == 3:
        raise PlantedWriteFailure("planted failure on the 3rd graph_results write")
    return _real_write(*a, **k)


_before_fail = total_rows()
e2e_db.write_graph_result = _fail_third          # in this test only; restored below
try:
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-midfail"], D, CountingStub())
finally:
    e2e_db.write_graph_result = _real_write
check("mid-write failure: the 3rd write raised (2 rows were written before it, inside the transaction)",
      len(_writes) == 3)
check("mid-write failure: exit non-zero with a STOP line, no exception escaped",
      exc is None and rc not in (0, None) and "STOP" in out and "rolled back" in out)
check("mid-write failure: 0 graph_results rows remain for that graph run id, none added anywhere",
      not rows_for("graph-test-midfail") and total_rows() == _before_fail)
check("mid-write failure: the restore worked (write_graph_result is the real one again)",
      e2e_db.write_graph_result is _real_write)
stub_new = CountingStub()
rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-afterfail"], D, stub_new)
check("after the failure: a rerun with a NEW graph run id succeeds and writes all 13 rows",
      exc is None and rc == 0 and len(rows_for("graph-test-afterfail")) == 13
      and "graph_results rows written 13" in out and stub_new.calls == {k: 1 for k in KEEP})
check("after the failure: the failed id still has 0 rows", not rows_for("graph-test-midfail"))
check("write_graph_result on its own still uses its own transaction (default)",
      __import__("inspect").signature(e2e_db.write_graph_result).parameters["own_transaction"].default is True)

# ================================================================================== 3c. Overture plus gpl: leads
import source_option_c as oc  # noqa: E402

N_OC = "Tavendrique Barbershop"          # invented (git grep -c: 0 tracked files)
NAMES += [N_OC, "Tavendrique"]
OC_SITE, OC_DEAD = "https://www.tavendriquecuts.com/", "https://www.tavendriqueold.com/"
OC_PAGE = ('<html><head><script type="application/ld+json">' + json.dumps(
    {"@type": "BarberShop", "name": N_OC, "telephone": "+17045550631",
     "address": {"@type": "PostalAddress", "streetAddress": "400 Juniper Ln", "addressLocality": "Charlotte",
                 "addressRegion": "NC", "postalCode": "28299"}}) + "</script></head><body></body></html>")
OC_HITS = [{"place_id": "fakepid-er01", "website": OC_SITE}, {"place_id": "fakepid-er02", "website": OC_DEAD}]
GPL_KEYS = ["gpl:fakepid-er01", "gpl:fakepid-er02"]
_occ, _t, exc = captured(lambda: oc.run_option_c(conn, AREA, oc.FakeDiscovery(OC_HITS),
                                                 oc.FakeFetcher({OC_SITE: {"final_url": OC_SITE, "text": OC_PAGE}}),
                                                 run_id="oc-test-1", today=RETRIEVED))
check("option C: two gpl: leads written (one read from its site, one unreadable with its Place ID only)",
      exc is None and _occ["leads_written"] == 2 and _occ["site_unreadable"] == 1
      and e2e_db.union_frame_keys(conn, AREA) == sorted(KEYS + GPL_KEYS))
check("option C: e2e_run's default keys are the union (13 Overture leads + 2 gpl: leads)",
      e2e_run.default_keys(conn, AREA) == sorted(KEYS + GPL_KEYS))
stub_oc = CountingStub()
rc, out, exc = run(["--area", AREA, "--graph-run-id", "graph-test-union"], D, stub_oc)
gu = rows_for("graph-test-union")
check("union run: exit 0, graph_results for all 15 leads (Overture and gpl:)",
      exc is None and rc == 0 and sorted(gu) == sorted(KEYS + GPL_KEYS) and "graph_results rows written 15" in out)
check("union run: both gpl: leads kept by intake (the one with no business name too) and run through the owner stub",
      all(json.loads(gu[k]["intake_json"]) == {"decision": "keep", "reasons": [], "flags": []} for k in GPL_KEYS)
      and stub_oc.calls == {k: 1 for k in sorted(KEEP) + GPL_KEYS})
check("union run: the Overture leads' stored decisions are unchanged by the gpl: leads",
      all(json.loads(gu[k]["intake_json"])["reasons"] == WANT_REASONS[k]
          and json.loads(gu[k]["intake_json"])["flags"] == WANT_FLAGS[k] for k in KEYS))
check("union run: counts line (15 leads, keep 13, skip 2)", "leads 15   intake keep 13   skip 2   no decision 0" in out)

# ================================================================================== 4. output: counts only
_all = "\n".join(ALL_OUT).lower()
check("output: every call above was captured (14 e2e_run calls, the argparse refusal, the load, the option C run)",
      len(RUN_OUT) == 14 and len(ALL_OUT) == 17)
check("output: the planted name never appears in captured stdout or stderr",
      PLANTED.lower() not in _all and "brascovine" not in _all)
check("output: no invented fixture name appears in any captured output", not any(n.lower() in _all for n in NAMES))
_run_all = "\n".join(RUN_OUT)
check("output: e2e_run never printed a lead key", "ovt:er-" not in _run_all and "er-k1" not in _run_all
      and "gpl:" not in _run_all)
check("output: no Place ID of a gpl: lead in any captured output", "fakepid" not in "\n".join(ALL_OUT))
check("output: e2e_run never printed the denylisted Place ID", DENY not in "\n".join(ALL_OUT))

# ---- cleanup ----------------------------------------------------------------------------------------------
conn.close()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{n_checks} checks")
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
