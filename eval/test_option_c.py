"""Free checks for phase 2 option C: src/source_option_c.py (interfaces, fakes, own-site parser, run_option_c into the
e2e database) and the area frame union as option C uses it (protocol Appendix B1 to B3, B6, B7, B11, section 11; plan
section 9 cases 11 to 14, case 14 with its B11(b) outcome).

    python eval/test_option_c.py

Offline: dummy keys and a FULL network block are installed before any project or library import: socket connect,
connect_ex, create_connection, getaddrinfo and socketpair, requests.get/post and Session.request all raise, and every
attempt is recorded; the guard tests itself and the record must stay empty afterwards. No DuckDB connection is made
(Overture leads are written through e2e_db from source_overture.row_to_lead dicts). Every database is a temp file.

Fixtures are invented: names are coined words plus a generic word (git grep -c: no tracked file holds one; the R6 pair
is a generic-only name against one coined word), coined .com domains (never fetched), Place IDs "fakepid-NNNN",
phones +1 plus digits. Every discovery hit also carries planted Google-side values (name, address, phone, rating,
review count, coordinates); none may reach the database or any output, and only 'place_id' and 'website' may be read
from a hit. Output is check names and counts only.

The e2e_run run over Overture plus gpl: leads (graph_results for all of them) is in eval/test_e2e_run.py: it needs
asyncio, whose Windows event loop opens a loopback socket pair that this file's full block forbids. e2e_run's default
key list is checked here.

Mutation checks: mutated copies of source_option_c.py, e2e_db.py and source_match.py run the same scenario checks; each
mutation must fail at least one of them.
"""
import ast
import contextlib
import hashlib
import io
import json
import logging
import os
import shutil
import socket
import sqlite3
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


# ---- full network block, before any import ----------------------------------------------------------------
class NetworkBlocked(Exception):
    pass


ATTEMPTS = []


def _blocked(*a, **k):
    ATTEMPTS.append(1)
    raise NetworkBlocked("network blocked in eval/test_option_c.py")


socket.socket.connect = _blocked
socket.socket.connect_ex = _blocked
socket.create_connection = _blocked
socket.getaddrinfo = _blocked
socket.socketpair = _blocked
import requests  # noqa: E402

requests.get = _blocked
requests.post = _blocked
requests.Session.request = _blocked

failures = []
n_checks = 0


def check(label, ok):
    global n_checks
    n_checks += 1
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


def raises(fn, exc=Exception):
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


# ---- the guard tests itself -------------------------------------------------------------------------------
check("guard: socket.create_connection raises", isinstance(raises(lambda: socket.create_connection(("127.0.0.1", 9))),
                                                           NetworkBlocked))
check("guard: socket.getaddrinfo raises (loopback too)", isinstance(raises(lambda: socket.getaddrinfo("localhost", 9)),
                                                                    NetworkBlocked))
check("guard: socket.socketpair raises", isinstance(raises(socket.socketpair), NetworkBlocked))
_s = socket.socket()
check("guard: socket connect and connect_ex raise (loopback too)",
      isinstance(raises(lambda: _s.connect(("127.0.0.1", 9))), NetworkBlocked)
      and isinstance(raises(lambda: _s.connect_ex(("127.0.0.1", 9))), NetworkBlocked))
_s.close()
check("guard: requests.get, requests.post and Session.request raise",
      all(isinstance(raises(f), NetworkBlocked) for f in (lambda: requests.get("https://127.0.0.1:9/"),
                                                          lambda: requests.post("https://127.0.0.1:9/"),
                                                          lambda: requests.Session().get("https://127.0.0.1:9/"))))
check("guard: every attempt above was recorded (8)", len(ATTEMPTS) == 8)
ATTEMPTS.clear()

sys.path.insert(0, SRC)
import e2e_db  # noqa: E402
import e2e_run  # noqa: E402
import lead_state as ls  # noqa: E402
import source_areas  # noqa: E402
import source_intake as si  # noqa: E402
import source_match  # noqa: E402
import source_option_c  # noqa: E402
import source_overture as so  # noqa: E402

check("import: nothing tried the network while importing", ATTEMPTS == [])

TMP = tempfile.mkdtemp(prefix="test_option_c_")
CONNS = []
AREA_OBJ = source_areas.get_area("charlotte_dev")
AREA = AREA_OBJ.name
RELEASE = "2026-11-18.0"
TODAY = "2026-12-12"
ZIP = "28299"
OVT_RUN = "ovt-run-1"
HEAD = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

# ---- invented fixtures (git grep -c: 0 tracked files for each coined word) ---------------------------------
N_BASE = "Vexmorlin Cuts Barbershop"
N_DOM = "Throlquist Barbers"
N_SH = ("Plovandry Barbershop", "Quessarine Barbers", "Drumvelko Barber Studio")
N_LOW = "Skerravin Fade Studio"
N_AMB = "Yondrelique Barbershop"
N_HELD = "Brostemil Barbers"
N_DUP = "Fennoquist Barbershop"
N_CHAIN = "Gralmivore Barbers"
N_UNION = "Hespardine Barbershop"
N_OG = "Morvantik Barber Studio"
N_PARSE = "Cindrelaux Barbershop"
GEN_OV, GEN_FIND = "Hair Barbers Lounge", "Kelvor Barbers Lounge"     # generic-only vs one coined word (R6)
G_NAME = "Zarvenquil Barbershop"                                      # planted on the Google side only
G_ADDR = "777 Plimquor Rd, Charlotte, NC 28299, USA"
G_PHONE, G_PHONE_DIGITS = "+1 704-555-9876", "7045559876"
G_RATING, G_REVIEWS, G_LAT, G_LNG = 3.17, 98765, 35.123457, -80.987653
GOOGLE_PLANTED = [G_NAME.lower(), "zarvenquil", "plimquor", G_PHONE_DIGITS, "555-9876", "3.17", "35.123457",
                  "80.987653", "98765"]
NAMES = [N_BASE, N_DOM, *N_SH, N_LOW, N_AMB, N_HELD, N_DUP, N_CHAIN, N_UNION, N_OG, N_PARSE, GEN_FIND, G_NAME]
COINED = ["vexmorlin", "throlquist", "plovandry", "quessarine", "drumvelko", "skerravin", "yondrelique", "brostemil",
          "fennoquist", "gralmivore", "hespardine", "morvantik", "cindrelaux", "kelvor", "zarvenquil", "plimquor"]
P_BASE, P_GEN, P_AMB, P_HELD = "+17045550701", "+17045550711", "+17045550721", "+17045550731"
P_DUP, P_DUP2, P_DUP3, P_CH1, P_CH2 = "+17045550741", "+17045550742", "+17045550743", "+17045550751", "+17045550752"
P_U1, P_U2, P_PART = "+17045550761", "+17045550762", "+17045550771"
PHONES = [P_BASE, P_GEN, P_AMB, P_HELD, P_DUP, P_DUP2, P_DUP3, P_CH1, P_CH2, P_U1, P_U2, P_PART]
D_DOM, D_SH, D_GEN = "https://throlquistbarbers.com/", "https://plovandrygroup.com/", "https://kelvorlounge.com/"
D_CHAIN, D_UNION, D_OLD = "https://gralmivorecuts.com/", "https://www.hespardinebarbers.com/", "https://hespardineold.com/"
SRC_REC = [{"property": "", "dataset": "invented", "license": "CDLA-Permissive-2.0", "record_id": "1"}]
ACCESSED = set()          # every key any discovery hit was asked for


def pid(n):
    return f"fakepid-{n:04d}"


def site(tag):
    return f"https://www.vexmorlin{tag}.com/"


def raw(id_, name, street, phones=(), websites=()):
    return {"id": id_, "names": {"primary": name}, "taxonomy": {"primary": "barber", "hierarchy": ["barber"]},
            "basic_category": "barber_shop", "brand": None, "sources": SRC_REC, "phones": list(phones),
            "websites": list(websites), "socials": [], "emails": [],
            "addresses": [{"freeform": street, "locality": "Charlotte", "postcode": ZIP, "region": "NC",
                           "country": "US"}],
            "operating_status": "open", "confidence": 0.9,
            "bbox": {"xmin": -80.8, "xmax": -80.79, "ymin": 35.2, "ymax": 35.21}}


def ld_page(name=None, street=None, phones=(), city="Charlotte", region="NC", postal=ZIP, ld_type="BarberShop"):
    """A page whose only fields are in one JSON-LD block (plus a title and body text that must be ignored)."""
    node = {"@context": "https://schema.org", "@type": ld_type}
    if name:
        node["name"] = name
    if phones:
        node["telephone"] = phones[0] if len(phones) == 1 else list(phones)
    addr = {k: v for k, v in (("streetAddress", street), ("addressLocality", city), ("addressRegion", region),
                              ("postalCode", postal)) if v}
    if addr:
        node["address"] = {"@type": "PostalAddress", **addr}
    return ("<!DOCTYPE html><html><head><title>Page title ignored</title>"
            f'<script type="application/ld+json">{json.dumps(node)}</script></head>'
            "<body><h1>Body heading ignored</h1><p>Body text ignored</p></body></html>")


def pg(final_url, text):
    return {"final_url": final_url, "text": text}


class RecordingHit(dict):
    """A discovery hit that records every key it is asked for (into ACCESSED)."""

    def __getitem__(self, k):
        ACCESSED.add(k)
        return super().__getitem__(k)

    def get(self, k, default=None):
        ACCESSED.add(k)
        return super().get(k, default)

    def __contains__(self, k):
        ACCESSED.add(k)
        return super().__contains__(k)

    def __iter__(self):
        ACCESSED.add("<iter>")
        return super().__iter__()

    def keys(self):
        ACCESSED.add("<keys>")
        return super().keys()

    def items(self):
        ACCESSED.add("<items>")
        return super().items()

    def values(self):
        ACCESSED.add("<values>")
        return super().values()

    def copy(self):
        ACCESSED.add("<copy>")
        return super().copy()


_NOSITE = object()


def hit(place_id, website=_NOSITE):
    """A discovery hit: place_id, website (absent when not given), plus planted Google-side values."""
    h = {"place_id": place_id, "name": G_NAME, "formatted_address": G_ADDR, "international_phone_number": G_PHONE,
         "rating": G_RATING, "user_ratings_total": G_REVIEWS, "lat": G_LAT, "lng": G_LNG,
         "geometry": {"location": {"lat": G_LAT, "lng": G_LNG}}}
    if website is not _NOSITE:
        h["website"] = website
    return RecordingHit(h)


# ---- capture: Python- and fd-level stdout/stderr plus every log record ------------------------------------
ALL_OUT = []
LOG_RECORDS = []


class _ListHandler(logging.Handler):
    def emit(self, record):
        try:
            LOG_RECORDS.append(record.getMessage())
        except Exception:
            LOG_RECORDS.append(str(record.msg))


def captured(fn):
    out_py, err_py = io.StringIO(), io.StringIO()
    fo, fe = tempfile.TemporaryFile(mode="w+b"), tempfile.TemporaryFile(mode="w+b")
    root = logging.getLogger()
    handler = _ListHandler(level=logging.DEBUG)
    old_level = root.level
    root.addHandler(handler)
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
            except BaseException as e:
                exc = e
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        os.close(saved[0])
        os.close(saved[1])
        root.removeHandler(handler)
        root.setLevel(old_level)
    fo.seek(0)
    fe.seek(0)
    text = "\n".join([out_py.getvalue(), err_py.getvalue(), fo.read().decode("utf-8", "replace"),
                      fe.read().decode("utf-8", "replace")])
    fo.close()
    fe.close()
    if exc is not None:
        text += f"\n{type(exc).__name__}: {exc}"
    ALL_OUT.append(text)
    return result, text, exc


# ---- database helpers (every scenario takes M: the oc, db and sm modules under test) ------------------------
_n_db = [0]


def new_db(M):
    _n_db[0] += 1
    c = M.db.open_db(os.path.join(TMP, f"oc{_n_db[0]}.db"))
    CONNS.append(c)
    return c


def seed(M, conn, raws, run_id=OVT_RUN, started="2026-12-12T00:00:00Z"):
    """An overture run as the sourcing job writes it (leads, frame members, B6 over the area frame, run row)."""
    rss = [M.db.rows_from_converter(so.row_to_lead(r, RELEASE, TODAY)) for r in raws]
    with M.db.transaction(conn):
        M.db.insert_run(conn, {"run_id": run_id, "area": AREA, "kind": "overture", "release": RELEASE,
                               "query_sha256": "q", "started_at": started})
        up = M.db.upsert_leads(conn, rss, AREA, run_id)
        M.db.add_frame_members(conn, run_id, up["keys"])
        M.db.recompute_address_groups(conn, AREA, run_id)
        M.db.finish_run(conn, run_id, started, len(raws), up["inserted"], 0, 0, 0, M.db.frame_sha256(up["keys"]))
    return up["keys"]


def fresh(M, raws, prelinks=()):
    """A new database with the given Overture leads; prelinks = (place id, lead key) already held."""
    conn = new_db(M)
    seed(M, conn, raws)
    for p, k in prelinks:
        conn.execute("INSERT INTO option_c_links(place_id, lead_key, how, run_id) VALUES (?, ?, 'c', 'pre-run')", (p, k))
    return conn


def run_oc(M, conn, hits, pages, run_id="oc-run-1"):
    disc, fetch = M.oc.FakeDiscovery(hits), M.oc.FakeFetcher(pages)
    counts = M.oc.run_option_c(conn, AREA_OBJ, disc, fetch, run_id=run_id, today=TODAY)
    return counts, fetch


def q(conn, sql, args=()):
    return [tuple(r) for r in conn.execute(sql, args)]


def n_rows(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def new_links(conn):
    return sorted(q(conn, "SELECT place_id, lead_key, how FROM option_c_links WHERE run_id <> 'pre-run'"))


def gpl(conn):
    """{lead_key: (place_id, oc_match, address_group)} of the option C leads."""
    return {r[0]: r[1:] for r in q(conn, "SELECT lead_key, place_id, oc_match, address_group FROM leads "
                                         "WHERE source = 'option_c'")}


def col(conn, key, column):
    r = conn.execute(f"SELECT {column} FROM leads WHERE lead_key = ?", (key,)).fetchone()
    return r[0] if r else "<missing>"


def fields_of(conn, key):
    return {r[0]: r[1] for r in q(conn, "SELECT field, value FROM lead_fields WHERE lead_key = ?", (key,))}


def text_cells(conn):
    """(table, column, text) for every non-NULL cell of every table (schema_meta included)."""
    for (t,) in q(conn, "SELECT name FROM sqlite_master WHERE type = 'table'"):
        cols = [r[1] for r in q(conn, f"PRAGMA table_info({t})")]
        for row in conn.execute(f"SELECT * FROM {t}"):
            for c, v in zip(cols, row):
                if v is not None:
                    yield t, c, str(v)


def google_hits_in_db(conn):
    return sum(1 for _, _, v in text_cells(conn) if any(p in v.lower() for p in GOOGLE_PLANTED))


PID_COLUMNS = {("leads", "place_id"), ("option_c_links", "place_id")}


def place_id_outside(conn):
    """Cells holding a Place ID outside leads.place_id and option_c_links.place_id (a lead_key column holding exactly
    'gpl:<place id>' is the key itself and allowed)."""
    bad = 0
    for t, c, v in text_cells(conn):
        if "fakepid-" not in v or (t, c) in PID_COLUMNS:
            continue
        if c == "lead_key" and v.startswith("gpl:fakepid-") and v.count("fakepid-") == 1:
            continue
        bad += 1
    return bad


def snapshot(conn):
    return {t: sorted(q(conn, f"SELECT * FROM {t}"), key=repr)
            for t in ("leads", "lead_fields", "option_c_links", "frame_members", "graph_results")}


# ================================================================================== scenarios
def sc_plan_cases(M):
    """Plan section 9 cases 11 to 14: a find against one Overture lead at 100 Example Ave, ZIP 28299."""
    R = []
    ov = raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE])
    cases = {11: ("100 Example Ave", (), "c"), 12: ("104 Example Ave", (), None), 13: ("Example Ave", (), None),
             14: ("104 Example Ave", (P_BASE,), None)}       # B11(b): a shared phone does not cross locations
    for case, (street, phones, how) in cases.items():
        conn = fresh(M, [ov])
        p, url = pid(100 + case), site(f"c{case}")
        counts, _ = run_oc(M, conn, [hit(p, url)], {url: pg(url, ld_page(N_BASE, street, phones))})
        if how:
            R.append((f"case {case}: matched by ({how}) only; Place ID in option_c_links; no gpl: lead",
                      counts["matched"] == 1 and counts[f"matched_{how}"] == 1 and counts["leads_written"] == 0
                      and new_links(conn) == [(p, "ovt:oc-base", how)] and gpl(conn) == {}
                      and col(conn, "ovt:oc-base", "oc_match") == "matched"))
        else:
            # Case 13's lead has no street number on the same address key with the same name: B6(a) (numbers equal
            # or one empty) groups it with the Overture lead. Cases 12 and 14: the numbers differ, no group (B11(a)).
            group = M.sm.group_id(["gpl:" + p, "ovt:oc-base"]) if case == 13 else None
            R.append((f"case {case}: not matched; written as a gpl: lead with oc_match none and its Place ID",
                      counts["none"] == 1 and counts["matched"] == 0 and counts["leads_written"] == 1
                      and new_links(conn) == [] and gpl(conn) == {"gpl:" + p: (p, "none", group)}
                      and col(conn, "ovt:oc-base", "oc_match") is None))
            R.append((f"case {case}: B6 over the frame then " + ("groups it with the Overture lead (one number empty)"
                                                                if case == 13 else "forms no group (numbers differ)"),
                      col(conn, "ovt:oc-base", "address_group") == group))
    parsed = M.oc.parse_site(ld_page(N_BASE, "Example Ave"), site("c13"))
    rec = M.oc.site_to_find(pid(113), parsed, site("c13"), TODAY)["record"]
    ovrec = M.sm.make_record("ovt:oc-base", N_BASE, [P_BASE], [], "100 Example Ave", ZIP)
    R.append(("case 13: the find has no street number and does not meet (c)",
              rec["number"] == "" and rec["addr_key"] == ovrec["addr_key"]
              and "c" not in M.sm.option_c_rules(rec, ovrec)))
    return R


def sc_b11_location(M):
    """B11(b) end to end: a find sharing the phone of one Overture lead at 100 Example Ave, by what its site gives."""
    R = []
    for n, (label, page_args, want) in enumerate([
            ("same street, no number on the site", {"street": "Example Ave"}, "matched"),
            ("no street on the site", {}, "matched"),
            ("another street but no ZIP on the site", {"street": "900 Sample St", "postal": None}, "matched"),
            ("another number on the street", {"street": "104 Example Ave"}, "none"),
            ("another street", {"street": "100 Sample St"}, "none"),
            ("the same street in another ZIP", {"street": "100 Example Ave", "postal": "28298"}, "none")]):
        conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE])])
        p, url = pid(150 + n), site(f"loc{n}")
        counts, _ = run_oc(M, conn, [hit(p, url)], {url: pg(url, ld_page(N_BASE, phones=[P_BASE], **page_args))})
        if want == "matched":
            ok = new_links(conn) == [(p, "ovt:oc-base", "a")] and gpl(conn) == {}
        else:
            ok = new_links(conn) == [] and gpl(conn) == {"gpl:" + p: (p, "none", None)}
        R.append((f"B11(b): same phone and name, {label} -> {want}", counts[want] == 1 and ok))
    return R


def sc_b2_rules(M):
    R = []
    # (b) by root domain
    conn = fresh(M, [raw("oc-dom", N_DOM, "200 Sample St", websites=[D_DOM])])
    url = "https://www.throlquistbarbers.com/home"
    counts, _ = run_oc(M, conn, [hit(pid(201), url)], {url: pg(url, ld_page(N_DOM, "Sample St"))})
    R.append(("B2(b): same root domain (www and path differ), name agrees -> matched by (b) only",
              counts["matched_b"] == 1 and counts["matched"] == 1 and new_links(conn) == [(pid(201), "ovt:oc-dom", "b")]
              and gpl(conn) == {}))
    # (b) blocked: the domain is on 3 frame records
    sh = [raw(f"oc-sh{i}", N_SH[i], f"2{i}0 Sample St", websites=[D_SH + f"loc{i}"]) for i in range(3)]
    url = "https://www.plovandrygroup.com/"
    for n_rec, want in ((3, "none"), (2, "matched")):
        conn = fresh(M, sh[:n_rec])
        counts, _ = run_oc(M, conn, [hit(pid(210 + n_rec), url)], {url: pg(url, ld_page(N_SH[0]))})
        R.append((f"B2(b): domain on {n_rec} frame records -> {want}", counts[want] == 1
                  and (gpl(conn) != {} if want == "none" else new_links(conn) == [(pid(210 + n_rec), "ovt:oc-sh0", "b")])))
    # B7: phone only, name below 60
    conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE])])
    url = site("low")
    sc_low, fb_low = M.sm.compare_names(N_LOW, N_BASE)
    counts, _ = run_oc(M, conn, [hit(pid(220), url)], {url: pg(url, ld_page(N_LOW, "100 Example Ave", [P_BASE]))})
    R.append((f"B7: same phone, name score below 60 ({sc_low:.0f}) -> not matched, written with oc_match none",
              sc_low < 60 and not fb_low and counts["none"] == 1 and new_links(conn) == []))
    # R6: generic-only names use the unstripped fallback and need 90, for phone and for domain
    sc_gen, fb_gen = M.sm.compare_names(GEN_FIND, GEN_OV)
    R.append((f"R6: the pair uses the fallback and scores 60-89 ({sc_gen:.0f})", fb_gen and 60 <= sc_gen < 90))
    conn = fresh(M, [raw("oc-gen", GEN_OV, "300 Sample St", phones=[P_GEN])])
    url = site("genp")
    counts, _ = run_oc(M, conn, [hit(pid(230), url)], {url: pg(url, ld_page(GEN_FIND, "300 Sample St", [P_GEN]))})
    R.append(("R6: same phone, fallback score 60-89 -> not matched", counts["none"] == 1 and new_links(conn) == []))
    conn = fresh(M, [raw("oc-gen", GEN_OV, "300 Sample St", websites=[D_GEN])])
    url = "https://www.kelvorlounge.com/"
    counts, _ = run_oc(M, conn, [hit(pid(231), url)], {url: pg(url, ld_page(GEN_FIND, "300 Sample St"))})
    R.append(("R6: same root domain, fallback score 60-89 -> not matched", counts["none"] == 1 and new_links(conn) == []))
    conn = fresh(M, [raw("oc-gen", GEN_OV, "300 Sample St", phones=[P_GEN])])
    url = site("genq")
    counts, _ = run_oc(M, conn, [hit(pid(232), url)], {url: pg(url, ld_page(GEN_OV, "Sample St", [P_GEN]))})
    R.append(("R6 control: same phone, fallback score 100 -> matched by (a)",
              counts["matched_a"] == 1 and new_links(conn) == [(pid(232), "ovt:oc-gen", "a")]))
    # ambiguity: two Overture leads qualify (the site gives no street, so B11(b) does not separate them)
    conn = fresh(M, [raw("oc-amb1", N_AMB, "400 Sample St", phones=[P_AMB]),
                     raw("oc-amb2", N_AMB, "410 Sample St", phones=[P_AMB])])
    url = site("amb")
    counts, _ = run_oc(M, conn, [hit(pid(240), url)], {url: pg(url, ld_page(N_AMB, phones=[P_AMB]))})
    R.append(("ambiguity: two Overture leads qualify -> ambiguous, own gpl: lead, no link",
              counts["ambiguous"] == 1 and counts["leads_written"] == 1 and new_links(conn) == []
              and gpl(conn).get("gpl:" + pid(240), (None, None))[1] == "ambiguous"))
    # the only qualifying lead already holds a Place ID
    conn = fresh(M, [raw("oc-held", N_HELD, "500 Harbor Rd", phones=[P_HELD])], prelinks=[(pid(900), "ovt:oc-held")])
    url = site("held")
    counts, _ = run_oc(M, conn, [hit(pid(250), url)], {url: pg(url, ld_page(N_HELD, "500 Harbor Rd", [P_HELD]))})
    R.append(("held: the qualifying lead already holds a Place ID -> ambiguous, written as its own gpl: lead",
              counts["ambiguous"] == 1 and counts["matched"] == 0 and new_links(conn) == []
              and gpl(conn).get("gpl:" + pid(250), (None, None))[1] == "ambiguous"
              and n_rows(conn, "option_c_links") == 1))
    # each Overture lead takes at most one Place ID (two finds in one run)
    conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE])])
    u1, u2 = site("one1"), site("one2")
    counts, _ = run_oc(M, conn, [hit(pid(260), u1), hit(pid(261), u2)],
                       {u1: pg(u1, ld_page(N_BASE, "100 Example Ave", [P_BASE])),
                        u2: pg(u2, ld_page(N_BASE, "100 Example Ave", [P_BASE]))})
    R.append(("one Place ID per Overture lead: the first find matches, the second is ambiguous",
              counts["matched"] == 1 and counts["ambiguous"] == 1
              and q(conn, "SELECT count(*) FROM option_c_links WHERE lead_key = 'ovt:oc-base'") == [(1,)]
              and new_links(conn) == [(pid(260), "ovt:oc-base", "a,c")]))
    return R


def sc_b3(M):
    R = []
    conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE])])
    before = snapshot(conn)
    redirect_from = site("rd")
    hits = [hit(pid(301)), hit(pid(302), None), hit(pid(303), ""), hit(pid(304), "https://booksy.com/b/vexmorlinshop"),
            hit(pid(305), "https://www.instagram.com/vexmorlinshop/"), hit(pid(306), "https://vexmorlin.square.site/"),
            hit(pid(307), redirect_from)]
    pages = {redirect_from: pg("https://www.vagaro.com/vexmorlinshop", ld_page(N_LOW, "600 Sample St", [P_PART]))}
    counts, fetch = run_oc(M, conn, hits, pages)
    R.append(("B3: no website, empty website, booking, social, platform host and a redirect to a platform -> "
              "7 no_own_website", counts["no_own_website"] == 7 and counts["hits"] == 7))
    R.append(("B3: nothing written (leads, fields, links, frame members unchanged; 0 leads written)",
              counts["leads_written"] == 0 and counts["matched"] == 0 and snapshot(conn) == before))
    R.append(("B3: only the own-domain website was fetched (1 fetch)", len(fetch.calls) == 1))
    R.append(("B3: the run row records 7 hits and 0 inserted",
              q(conn, "SELECT rows_read, inserted FROM source_runs WHERE kind = 'option_c'") == [(7, 0)]))
    # unreadable sites: still leads, with the fields the site gave
    conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE])])
    u_none, u_empty, u_bad, u_part = site("un"), site("ue"), site("ub"), site("up")
    bad_ld = ('<html><head><script type="application/ld+json">{"@type": "BarberShop", "name": "'
              + N_LOW + '",,}</script></head><body>x</body></html>')
    part = ('<html><head><script type="application/ld+json">{"@type": "BarberShop", "telephone": "' + P_PART
            + '"}</script></head></html>')
    pages = {u_empty: pg(u_empty, "<html><head><title>t</title></head><body>text only</body></html>"),
             u_bad: pg(u_bad, bad_ld), u_part: pg(u_part, part)}
    counts, _ = run_oc(M, conn, [hit(pid(311), u_none), hit(pid(312), u_empty), hit(pid(313), u_bad),
                                 hit(pid(314), u_part)], pages)
    R.append(("unreadable: fetch None, no fields, bad JSON -> 3 site_unreadable; all 4 written with oc_match none",
              counts["site_unreadable"] == 3 and counts["none"] == 4 and counts["leads_written"] == 4))
    R.append(("unreadable: fetch None -> a lead with its Place ID only (no field rows)",
              gpl(conn).get("gpl:" + pid(311), (None,))[0] == pid(311) and fields_of(conn, "gpl:" + pid(311)) == {}))
    R.append(("unreadable: a page with no fields and a page with bad JSON -> the website (final URL) only",
              fields_of(conn, "gpl:" + pid(312)) == {"website": u_empty}
              and fields_of(conn, "gpl:" + pid(313)) == {"website": u_bad}))
    R.append(("partial page: only the phone the site gave, plus the website",
              fields_of(conn, "gpl:" + pid(314)) == {"phone": P_PART, "website": u_part}))
    R.append(("unreadable leads pass the evidence check (0 failures)", M.db.evidence_check(conn, quiet=True) == 0))
    return R


def sc_provenance(M):
    R = []
    conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE]),
                     raw("oc-dom", N_DOM, "200 Sample St", websites=[D_DOM])])
    u_match = site("pm")
    hits = [hit(pid(401), D_OLD), hit(pid(402), u_match), hit(pid(403), site("pn"))]
    pages = {D_OLD: pg(D_UNION, ld_page(N_UNION, "700 Sample St", [P_U1, P_U2])),     # redirect to another own domain
             u_match: pg(u_match, ld_page(N_BASE, "100 Example Ave"))}
    counts, _ = run_oc(M, conn, hits, pages)
    k1, k3 = "gpl:" + pid(401), "gpl:" + pid(403)
    rows = [dict(r) for r in conn.execute("SELECT * FROM lead_fields WHERE lead_key LIKE 'gpl:%'")]
    R.append(("provenance: counts (1 matched, 2 written, 1 unreadable)",
              counts["matched"] == 1 and counts["leads_written"] == 2 and counts["site_unreadable"] == 1))
    R.append(("provenance: every option C field has source option_c_site, the final URL, today and source text",
              len(rows) == 7 and all(r["source"] == "option_c_site" and r["source_url"] == D_UNION
                                     and r["retrieved_at"] == TODAY and r["source_text"] for r in rows)))
    R.append(("provenance: every value appears in its source text (field evidence)",
              all(M.db.field_evidence_ok(r) for r in rows)))
    R.append(("provenance: the stored fields are the site's, the website is the final URL",
              fields_of(conn, k1) == {"business_name": N_UNION, "address": "700 Sample St", "city": "Charlotte",
                                      "region": "NC", "postal_code": ZIP, "phone": P_U1, "website": D_UNION}))
    R.append(("provenance: the hit's website (before the redirect) is stored nowhere",
              not any("hespardineold" in v.lower() for _, _, v in text_cells(conn))))
    R.append(("G3: the evidence check reports 0 failures over the whole database",
              M.db.evidence_check(conn, quiet=True) == 0))
    st1 = M.db.lead_to_state(conn, k1, "g", "c")
    R.append(("state: a gpl: lead has source option_c, its lead key and its Place ID",
              st1["source"] == "option_c" and st1["lead_key"] == k1 and st1["place_id"] == pid(401)
              and st1["business_name"]["value"] == N_UNION and st1["website"]["source"] == "option_c_site"))
    sto = M.db.lead_to_state(conn, "ovt:oc-base", "g", "c")
    R.append(("state: the matched Overture lead carries the Place ID", sto["place_id"] == pid(402)
              and sto["source"] == "overture"))
    st3 = M.db.lead_to_state(conn, k3, "g", "c")
    dec = si.decide(st3)
    R.append(("intake: a gpl: lead with no business name is decided without raising (keep)",
              st3["business_name"]["value"] is None and dec == {"decision": "keep", "reasons": [], "flags": []}))
    run = [dict(r) for r in conn.execute("SELECT * FROM source_runs WHERE kind = 'option_c'")]
    r0 = run[0] if run else {}
    R.append(("run row: kind option_c, release NULL, the constant query hash, code commit, versions",
              len(run) == 1 and r0["release"] is None and r0["area"] == AREA
              and r0["query_sha256"] == hashlib.sha256(b"option_c:barber shop").hexdigest()
              and r0["code_commit"] == HEAD and bool(r0["python_version"]) and r0["frame_file"] is None))
    R.append(("run row: rows_read = hits, inserted = written, updated 0, unchanged = already_known, rejected = repeats",
              (r0.get("rows_read"), r0.get("inserted"), r0.get("updated"), r0.get("unchanged"), r0.get("rejected"))
              == (3, 2, 0, 0, 0) and bool(r0.get("finished_at"))))
    R.append(("run row: frame_sha256 is the hash of the area frame (union) at the end",
              r0.get("frame_sha256") == M.db.frame_sha256(M.db.union_frame_keys(conn, AREA))))
    R.append(("frame members: the run's members are the gpl: leads it wrote",
              M.db.frame_keys(conn, "oc-run-1") == sorted([k1, k3])))
    meta = conn.execute("SELECT value FROM schema_meta WHERE key = 'option_c_counts:oc-run-1'").fetchone()
    R.append(("schema_meta: option_c_counts:<run id> holds every counter as canonical JSON",
              meta is not None and json.loads(meta[0]) == counts and meta[0] == so.canonical_json(counts)
              and sorted(counts) == sorted(M.oc.COUNT_KEYS)))
    R.append(("counts: hits = matched + ambiguous + none + no_own_website + already_known + rejected_repeat",
              counts["hits"] == sum(counts[k] for k in ("matched", "ambiguous", "none", "no_own_website",
                                                         "already_known", "rejected_repeat"))))
    R.append(("schema: version unchanged (3)", M.db.schema_version(conn) == 3))
    R.append(("Google rule: no planted Google value anywhere in the database", google_hits_in_db(conn) == 0))
    R.append(("Place ID: only in leads.place_id or option_c_links (and the gpl: lead key)", place_id_outside(conn) == 0))
    return R


def sc_google_rule(M):
    """Every outcome in one run; afterwards no planted Google value is stored anywhere."""
    R = []
    conn = fresh(M, [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE]),
                     raw("oc-amb1", N_AMB, "400 Sample St", phones=[P_AMB]),
                     raw("oc-amb2", N_AMB, "410 Sample St", phones=[P_AMB])])
    u = {t: site(t) for t in ("gm", "ga", "gn", "gu")}
    hits = [hit(pid(501), u["gm"]), hit(pid(502), u["ga"]), hit(pid(503), u["gn"]), hit(pid(504), u["gu"]),
            hit(pid(505)), hit(pid(506), "https://www.facebook.com/vexmorlinshop"), hit(pid(503), u["gn"])]
    pages = {u["gm"]: pg(u["gm"], ld_page(N_BASE, "100 Example Ave")),
             u["ga"]: pg(u["ga"], ld_page(N_AMB, phones=[P_AMB])),
             u["gn"]: pg(u["gn"], ld_page(N_UNION, "700 Sample St", [P_U1]))}
    counts, _ = run_oc(M, conn, hits, pages)
    R.append(("Google rule: the run had every outcome (matched, ambiguous, none, unreadable, no website, repeat)",
              (counts["matched"], counts["ambiguous"], counts["none"], counts["site_unreadable"],
               counts["no_own_website"], counts["rejected_repeat"]) == (1, 1, 2, 1, 2, 1)))
    R.append(("Google rule: no planted name, address, phone, rating, review count or coordinate in any table",
              google_hits_in_db(conn) == 0))
    R.append(("Google rule: the Place ID is only in leads.place_id or option_c_links (and the gpl: lead key)",
              place_id_outside(conn) == 0))
    R.append(("Google rule: no lead_fields row has a google_place_id source",
              q(conn, "SELECT count(*) FROM lead_fields WHERE source = 'google_place_id'") == [(0,)]))
    return R


def sc_idempotency(M):
    R = []
    raws = [raw("oc-base", N_BASE, "100 Example Ave", phones=[P_BASE]), raw("oc-dom", N_DOM, "200 Sample St",
                                                                          websites=[D_DOM])]
    conn = fresh(M, raws)
    u1, u2, u3 = site("i1"), site("i2"), site("i3")

    def hits():
        return [hit(pid(601), u1), hit(pid(602), u2), hit(pid(603), u3), hit(pid(604)), hit(pid(602), u2)]

    pages = {u1: pg(u1, ld_page(N_BASE, "100 Example Ave")), u2: pg(u2, ld_page(N_UNION, "700 Sample St", [P_U1]))}
    c1, _ = run_oc(M, conn, hits(), pages, "oc-run-1")
    R.append(("G1 pass 1: matched 1, written 2, no website 1, repeated Place ID counted once (rejected_repeat 1)",
              (c1["matched"], c1["leads_written"], c1["no_own_website"], c1["rejected_repeat"]) == (1, 2, 1, 1)))
    s1, u_keys1 = snapshot(conn), M.db.union_frame_keys(conn, AREA)
    c2, fetch2 = run_oc(M, conn, hits(), pages, "oc-run-2")
    R.append(("G1 pass 2: inserted 0 (already_known 3, matched 0, written 0), nothing fetched",
              (c2["leads_written"], c2["already_known"], c2["matched"], c2["rejected_repeat"], c2["no_own_website"])
              == (0, 3, 0, 1, 1) and fetch2.calls == []))
    R.append(("G1 pass 2: leads, fields, links, frame members unchanged (every column, address_group included)",
              snapshot(conn) == s1))
    runs = {r["run_id"]: r for r in M.db.runs(conn, kind="option_c")}
    R.append(("G1 pass 2: its run row says inserted 0, updated 0, unchanged 3; both runs have the same frame hash",
              (runs["oc-run-2"]["inserted"], runs["oc-run-2"]["updated"], runs["oc-run-2"]["unchanged"]) == (0, 0, 3)
              and runs["oc-run-1"]["frame_sha256"] == runs["oc-run-2"]["frame_sha256"]))
    R.append(("G1 pass 2: the union frame is unchanged and the second run has no members",
              M.db.union_frame_keys(conn, AREA) == u_keys1 and M.db.frame_keys(conn, "oc-run-2") == []))
    R.append(("G1: 0 duplicate groups by lower(lead_key), overture_id or Place ID",
              M.db.duplicate_groups(conn) == {"lower_lead_key": 0, "overture_id": 0, "place_id": 0}))
    R.append(("G1: no lead_key twice and no Place ID twice across leads and option_c_links",
              q(conn, "SELECT count(*) - count(DISTINCT lead_key) FROM leads") == [(0,)]
              and q(conn, "SELECT count(*) FROM (SELECT place_id FROM leads WHERE place_id IS NOT NULL "
                          "UNION ALL SELECT place_id FROM option_c_links)") == [(3,)]))
    e1 = raises(lambda: conn.execute("INSERT INTO option_c_links VALUES (?, 'ovt:oc-dom', 'b', 'x')", (pid(602),)),
                sqlite3.IntegrityError)
    rs = M.db.rows_from_option_c(pid(601), {})
    e2 = raises(lambda: M.db.upsert_lead(conn, rs, AREA, "x"), sqlite3.IntegrityError)
    R.append(("triggers: a gpl: lead's Place ID cannot be linked, a linked Place ID cannot become a lead",
              e1 is not None and e2 is not None and snapshot(conn) == s1))

    # a crash mid-run leaves nothing (the patch is local to this scenario and restored)
    conn = fresh(M, raws)
    base = snapshot(conn)
    meta_before = q(conn, "SELECT key FROM schema_meta")
    runs_before = n_rows(conn, "source_runs")
    real = M.db.upsert_lead
    calls = []

    class Boom(Exception):
        pass

    def failing(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise Boom("planted failure on the second lead write")
        return real(*a, **k)

    ua, ub, uc = site("x1"), site("x2"), site("x3")
    M.db.upsert_lead = failing
    try:
        exc = raises(lambda: run_oc(M, conn, [hit(pid(611), ua), hit(pid(612), ub), hit(pid(613), uc)],
                                    {ua: pg(ua, ld_page(N_BASE, "100 Example Ave")),
                                     ub: pg(ub, ld_page(N_UNION, "700 Sample St")),
                                     uc: pg(uc, ld_page(N_LOW, "710 Sample St"))}, "oc-crash"), Boom)
    finally:
        M.db.upsert_lead = real
    R.append(("crash: the planted failure propagated on the second lead write", isinstance(exc, Boom)
              and len(calls) == 2))
    R.append(("crash: no rows left (the link made before the failure, leads, fields, frame, run row, counts)",
              snapshot(conn) == base and n_rows(conn, "source_runs") == runs_before
              and q(conn, "SELECT key FROM schema_meta") == meta_before))
    return R


def sc_frame_union(M):
    R = []
    ovs = [raw("oc-u1", N_DOM, "800 Sample St", websites=[D_UNION + "a"]),
           raw("oc-u2", N_SH[2], "810 Sample St", websites=[D_UNION + "b"]),
           raw("oc-dup", N_DUP, "300 Harbor Rd", phones=[P_DUP]),
           raw("oc-ch1", N_CHAIN, "10 Alder Ln", phones=[P_CH1]),
           raw("oc-ch2", N_CHAIN, "20 Alder Ln", phones=[P_CH2], websites=[D_CHAIN])]
    conn = fresh(M, ovs, prelinks=[(pid(800), "ovt:oc-dup"), (pid(801), "ovt:oc-ch1")])
    ovt_keys = M.db.frame_keys(conn, OVT_RUN)
    R.append(("no option_c run: the union frame is the overture frame (same keys)",
              M.db.union_frame_keys(conn, AREA) == ovt_keys and len(ovt_keys) == 5))
    R.append(("no option_c run: domain counts as before (the domain on 2 Overture records -> 2)",
              M.db.domain_frame_count(conn, "ovt:oc-u1") == 2 == M.db.domain_frame_count(conn, "ovt:oc-u2")))
    R.append(("no option_c run: e2e_run's default keys are the overture frame",
              e2e_run.default_keys(conn, AREA) == ovt_keys))
    groups_before = dict(q(conn, "SELECT lead_key, address_group FROM leads"))
    ud, ug1, ug2, uch = site("ud"), site("ug1"), site("ug2"), "https://www.gralmivorecuts.com/"
    hits = [hit(pid(811), ud), hit(pid(812), ug1), hit(pid(813), ug2), hit(pid(814), uch)]
    pages = {ud: pg(D_UNION, ld_page(N_UNION, "820 Sample St")),
             ug1: pg(ug1, ld_page(N_DUP, "300 Harbor Road", [P_DUP2])),
             ug2: pg(ug2, ld_page(N_DUP, "304 Harbor Rd", [P_DUP3])),
             # no number: linked to ch1 by phone and to ch2 by domain, whose own numbers differ
             uch: pg(uch, ld_page(N_CHAIN, "Alder Ln", [P_CH1]))}
    counts, _ = run_oc(M, conn, hits, pages)
    kd, kg1, kg2, kch = ("gpl:" + pid(n) for n in (811, 812, 813, 814))
    R.append(("union run: 4 gpl: leads written (none, ambiguous via a held lead, none, ambiguous via two leads)",
              counts["leads_written"] == 4 and counts["ambiguous"] == 2 and counts["none"] == 2
              and {k: v[1] for k, v in gpl(conn).items()} == {kd: "none", kg1: "ambiguous", kg2: "none",
                                                             kch: "ambiguous"}))
    union = M.db.union_frame_keys(conn, AREA)
    R.append(("union: the frame is the overture frame plus the gpl: leads", union == sorted(ovt_keys + [kd, kg1, kg2, kch])))
    R.append(("union: e2e_run's default keys include the gpl: leads", e2e_run.default_keys(conn, AREA) == union))
    R.append(("domain_frame_count counts the union (2 Overture records + 1 gpl: lead -> 3)",
              [M.db.domain_frame_count(conn, k) for k in ("ovt:oc-u1", "ovt:oc-u2", kd)] == [3, 3, 3]))
    st = M.db.lead_to_state(conn, "ovt:oc-u1", "g", "c")
    R.append(("domain_frame_count: lead_to_state carries the union count", st["source_attrs"]["domain_frame_count"] == 3))
    grp = dict(q(conn, "SELECT lead_key, address_group FROM leads"))
    R.append(("B6 over the union: the Overture lead and the gpl: lead at the same address key form one group",
              grp["ovt:oc-dup"] is not None and grp["ovt:oc-dup"] == grp[kg1]
              == M.sm.group_id(["ovt:oc-dup", kg1])))
    R.append(("B6 over the union: the numbers-differ gpl: lead stays ungrouped", grp[kg2] is None))
    R.append(("B6 over the union: a linked set that is not a clique forms no group (every pair must be direct)",
              grp["ovt:oc-ch1"] is None and grp["ovt:oc-ch2"] is None and grp[kch] is None))
    dd = M.sm.dedupe(M.db.match_records(conn, union))
    R.append(("B6 over the union: the chain is counted once as linked but not a clique",
              dd["not_clique_sets"] == [sorted(["ovt:oc-ch1", "ovt:oc-ch2", kch])] and dd["groups"] == [
                  sorted(["ovt:oc-dup", kg1])]))
    R.append(("B6 over the union: leads with no new link keep their address_group",
              all(grp[k] == groups_before[k] for k in ("ovt:oc-u1", "ovt:oc-u2", "ovt:oc-ch1", "ovt:oc-ch2"))))
    dec = {k: si.decide(M.db.lead_to_state(conn, k, "g", "c")) for k in ("ovt:oc-dup", kg1)}
    R.append(("intake: both group members are flagged INTAKE_DUPLICATE_ADDRESS and kept (B12: a flag, not a skip)",
              all(d == {"decision": "keep", "reasons": [], "flags": [ls.INTAKE_DUPLICATE_ADDRESS]}
                  for d in dec.values())))
    s1 = snapshot(conn)
    hits2 = [hit(pid(n), u) for n, u in ((811, ud), (812, ug1), (813, ug2), (814, uch))]
    c2, _ = run_oc(M, conn, hits2, pages, "oc-run-2")
    R.append(("union rerun: a second identical run writes nothing and leaves address groups and every column unchanged",
              c2["leads_written"] == 0 and c2["already_known"] == 4 and snapshot(conn) == s1
              and M.db.union_frame_keys(conn, AREA) == union))
    return R


SCENARIOS = [sc_plan_cases, sc_b11_location, sc_b2_rules, sc_b3, sc_provenance, sc_google_rule, sc_idempotency, sc_frame_union]


def run_scenarios(M):
    """Every scenario's (label, ok) results; a scenario that raises adds one failed result."""
    out = []
    for sc in SCENARIOS:
        try:
            out.extend(sc(M))
        except Exception as e:      # the type only: a message could hold a value
            out.append((f"{sc.__name__}: completed without an exception (raised {type(e).__name__})", False))
    return out


REAL = types.SimpleNamespace(oc=source_option_c, db=e2e_db, sm=source_match)

# ================================================================================== 1. scenarios on the real modules
ACCESSED.clear()
_res, _txt, _exc = captured(lambda: run_scenarios(REAL))
check("scenarios: ran without an escaping exception", _exc is None and isinstance(_res, list) and len(_res) > 50)
for _label, _ok in (_res or []):
    check(_label, _ok)
check("Google rule: only 'place_id' and 'website' were read from any discovery hit",
      ACCESSED <= {"place_id", "website"} and "place_id" in ACCESSED)
check("network: no connection was attempted by any run (0 attempts recorded)", ATTEMPTS == [])

# ================================================================================== 2. parser
P = source_option_c.parse_site
FU = "https://www.cindrelauxcuts.com/"


def ok_snippets(r):
    """Every field's snippet holds its value (the evidence rule)."""
    sn = r["snippets"]
    pairs = [(r[k], sn[k]) for k in ("name", "street", "city", "region", "postal_code") if r[k]]
    pairs += list(zip(r["phones"], sn["phones"]))
    return all(e2e_db.field_evidence_ok({"value": v, "source_url": FU, "retrieved_at": TODAY, "source_text": t})
               for v, t in pairs) and len(sn["phones"]) == len(r["phones"])


def ld(obj):
    return f'<script type="application/ld+json">{json.dumps(obj)}</script>'


BIZ = {"@type": "BarberShop", "name": N_PARSE, "telephone": "+17045550181",
       "address": {"@type": "PostalAddress", "streetAddress": "900 Example Ave", "addressLocality": "Charlotte",
                   "addressRegion": "NC", "postalCode": ZIP}}
WANT = {"name": N_PARSE, "phones": ["+17045550181"], "street": "900 Example Ave", "city": "Charlotte", "region": "NC",
        "postal_code": ZIP}


def fields(r):
    return {k: r[k] for k in source_option_c.PARSE_KEYS}


EMPTY = fields(source_option_c.empty_parse())
_parsed = {}


def parse_cases():
    out = {}
    out["object"] = P("<html><head>" + ld(BIZ) + "</head></html>", FU)
    out["list"] = P(ld([{"@type": "WebSite", "name": N_OG}, BIZ]), FU)
    out["graph"] = P(ld({"@context": "https://schema.org", "@graph": [{"@type": "WebPage", "name": N_OG}, BIZ]}), FU)
    out["typelist"] = P(ld(dict(BIZ, **{"@type": ["Organization", "HairSalon"]})), FU)
    out["types"] = [P(ld(dict(BIZ, **{"@type": t})), FU) for t in sorted(source_option_c.BUSINESS_TYPES)]
    out["othertype"] = P(ld(dict(BIZ, **{"@type": "Organization"})), FU)
    out["formats"] = [P(ld(dict(BIZ, telephone=t)), FU) for t in ("(704) 555-0182", "704.555.0183", "+1 704 555 0184",
                                                                  "17045550185", "704-555-0186")]
    out["badphone"] = P(ld(dict(BIZ, telephone="555-0187")), FU)
    out["several"] = P(ld(dict(BIZ, telephone=["+17045550181", "(704) 555-0188"]))
                       + '<a href="tel:+17045550189">call</a><a href="TEL:704-555-0181">dup</a>', FU)
    out["telonly"] = P('<html><body><a class="x" href="tel:+17045550190">Call</a></body></html>', FU)
    out["og"] = P(f'<meta property="og:site_name" content="{N_OG}">' + ld({k: v for k, v in BIZ.items() if k != "name"}),
                  FU)
    out["og_and_ld"] = P(f'<meta property="og:site_name" content="{N_OG}">' + ld(BIZ), FU)
    out["og_entity"] = P('<meta property="og:site_name" content="Morvantik &amp; Barber Studio">', FU)
    out["nothing_else"] = P(f"<html><head><title>{N_PARSE}</title><meta name=\"description\" content=\"{N_PARSE}\">"
                            "</head><body><h1>" + N_PARSE + "</h1><p>Call (704) 555-0191, 900 Example Ave</p>"
                            '<span itemprop="telephone">704-555-0192</span>'
                            '<div itemscope itemtype="https://schema.org/BarberShop"><span itemprop="name">'
                            + N_PARSE + "</span></div></body></html>", FU)
    evil = json.dumps({"@type": "BarberShop", "name": N_PARSE, "telephone": "+17045550193"})
    out["script"] = P("<script>var s = '<script type=\"application/ld+json\">" + evil + "<\\/script>'; "
                      "var t = \"tel:+17045550194\";</script><script type=\"text/javascript\">" + evil + "</script>", FU)
    out["comment"] = P("<!-- <script type=\"application/ld+json\">" + evil + "</script> "
                       "<a href=\"tel:+17045550195\">x</a> <meta property=\"og:site_name\" content=\"" + N_OG
                       + "\"> -->", FU)
    out["attrs"] = P("<div data-ld='" + evil + "' title=\"tel:+17045550196\" data-x=\"" + "y" * 300_000 + "\">"
                     "<img alt='" + evil + "'></div>", FU)
    out["longog"] = P('<meta property="og:site_name" content="' + "Morvantik " * 100 + '">', FU)
    out["deep_html"] = P("<div>" * 50_000 + "<p>" + "</div>" * 10 + "<span", FU)
    out["deep_json"] = P('<script type="application/ld+json">' + "[" * 200_000 + "]" * 200_000 + "</script>", FU)
    out["deep_node"] = P(ld(dict(BIZ, extra=json.loads("[" * 500 + "]" * 500))), FU)
    out["unclosed"] = P('<html><head><script type="application/ld+json">' + evil, FU)
    out["unclosed_tags"] = P("<html><body><div><p><a href=\"tel:+17045550181\">x<table><tr><td>" + ld(BIZ)
                             + "<b><i>", FU)
    out["nonstr_name"] = P(ld(dict(BIZ, name={"@value": N_OG}, telephone=12345)), FU)
    out["broken_markup"] = P("<<<>>></\x00><!DOCTYPE<![CDATA[x]]><?php echo 1 ?><a href=\"tel:\"></a>&#xZZ;", FU)
    big_tail = ld(dict(BIZ, name=N_OG))
    out["big_first"] = P("<html>" + ld(BIZ) + "<p>" + "x" * 2_100_000 + "</p>" + big_tail, FU)
    out["big_late"] = P("<html><p>" + "x" * 1_100_000 + "</p>" + ld(BIZ), FU)
    out["bytes"] = P(("<html>" + ld(BIZ)).encode("utf-8"), FU)
    out["none"] = P(None, FU)
    return out


_pc, _ptxt, _pexc = captured(parse_cases)
check("parser: no hostile input raised (every case returned)", _pexc is None and isinstance(_pc, dict))
_pc = _pc or {}
for _case in ("object", "list", "graph", "typelist"):
    check(f"parser: JSON-LD as {_case} -> every field read", fields(_pc.get(_case, EMPTY)) == WANT
          and ok_snippets(_pc[_case]))
check(f"parser: each of the {len(source_option_c.BUSINESS_TYPES)} business types is read",
      all(fields(r) == WANT for r in _pc.get("types", [])) and len(_pc.get("types", [])) == 5)
check("parser: a node of another type gives no field", fields(_pc.get("othertype", WANT)) == EMPTY)
_fmt = [r["phones"] for r in _pc.get("formats", [])]
check("parser: telephone formats are kept as written and normalize to E.164",
      _fmt == [["(704) 555-0182"], ["704.555.0183"], ["+1 704 555 0184"], ["17045550185"], ["704-555-0186"]]
      and [source_match.norm_phone(p[0]) for p in _fmt] == [f"+1704555018{i}" for i in range(2, 7)])
check("parser: a 7-digit number is not a phone", _pc.get("badphone", WANT)["phones"] == [])
check("parser: several phones in order (telephone list, then tel: links), duplicates by E.164 dropped",
      _pc.get("several", WANT)["phones"] == ["+17045550181", "(704) 555-0188", "+17045550189"]
      and ok_snippets(_pc["several"]))
check("parser: tel: links alone give phones, with the link tag as source text",
      _pc.get("telonly", WANT)["phones"] == ["+17045550190"] and "tel:+17045550190" in _pc["telonly"]["snippets"]["phones"][0]
      and _pc["telonly"]["name"] is None)
check("parser: og:site_name is the name fallback (JSON-LD without a name)",
      _pc.get("og", WANT)["name"] == N_OG and ok_snippets(_pc["og"]) and _pc["og"]["street"] == "900 Example Ave")
check("parser: a JSON-LD name wins over og:site_name", _pc.get("og_and_ld", WANT)["name"] == N_PARSE)
check("parser: an entity in og:site_name is decoded and its snippet still holds the value",
      _pc.get("og_entity", WANT)["name"] == "Morvantik & Barber Studio" and ok_snippets(_pc["og_entity"]))
check("parser: nothing else is read (title, meta description, headings, body text, microdata)",
      fields(_pc.get("nothing_else", WANT)) == EMPTY)
check("parser: JSON-LD and tel: text inside other scripts gives no field", fields(_pc.get("script", WANT)) == EMPTY)
check("parser: JSON-LD, tel: and og: inside a comment give no field", fields(_pc.get("comment", WANT)) == EMPTY)
check("parser: JSON-LD and tel: text inside other attributes (one 300 KB long) gives no field",
      fields(_pc.get("attrs", WANT)) == EMPTY)
check("parser: an og:site_name over the value limit is not a name", _pc.get("longog", WANT)["name"] is None)
check("parser: deep HTML nesting and deep JSON nesting give no field and do not raise",
      fields(_pc.get("deep_html", WANT)) == EMPTY and fields(_pc.get("deep_json", WANT)) == EMPTY)
check("parser: a business node with a deep unrelated property still gives its fields",
      fields(_pc.get("deep_node", EMPTY)) == WANT)
check("parser: an unclosed JSON-LD script gives no field", fields(_pc.get("unclosed", WANT)) == EMPTY)
check("parser: unclosed ordinary tags do not stop JSON-LD and tel: reading", fields(_pc.get("unclosed_tags", EMPTY)) == WANT)
check("parser: a name that is not a string and a numeric telephone are ignored",
      _pc.get("nonstr_name", WANT)["name"] is None and _pc["nonstr_name"]["phones"] == []
      and _pc["nonstr_name"]["street"] == "900 Example Ave")
check("parser: broken markup gives no field", fields(_pc.get("broken_markup", WANT)) == EMPTY)
check("parser: input over 1 MB is truncated (a block after the cut is not read; one before it is)",
      _pc.get("big_first", EMPTY)["name"] == N_PARSE and fields(_pc.get("big_late", WANT)) == EMPTY)
check("parser: page text is cut to 1,000,000 bytes",
      len(source_option_c._page_text("é" * 2_000_000).encode("utf-8")) <= 1_000_000)
check("parser: bytes input is read; None input gives no field",
      fields(_pc.get("bytes", EMPTY)) == WANT and fields(_pc.get("none", WANT)) == EMPTY)
check("parser: printed nothing and logged nothing", _ptxt.strip() == "" and LOG_RECORDS == [])

# ================================================================================== 3. B3 helper and interfaces
check("B3: own_domain gives the registered domain of an own site, None for platforms and junk",
      source_option_c.own_domain("https://www.vexmorlinab.com/x") == "vexmorlinab.com"
      and all(source_option_c.own_domain(u) is None for u in (None, "", "  ", 5, "https://booksy.com/a",
                                                               "https://x.square.site/", "https://www.yelp.com/b",
                                                               "http://127.0.0.1/", "not a url")))
check("interfaces: Discovery protocol, FakeDiscovery and FakeFetcher exist; fakes are named as fakes",
      hasattr(source_option_c, "Discovery") and source_option_c.FakeDiscovery.__name__.startswith("Fake")
      and source_option_c.FakeFetcher.__name__.startswith("Fake")
      and source_option_c.FakeFetcher({})("https://www.vexmorlinab.com/") is None)
_bad_hits = [{"website": site("bp")}, {"place_id": "", "website": site("bp")}, {"place_id": " fakepid-0999"},
             {"place_id": 42}, "not a mapping"]
_bad = []
for _h in _bad_hits:
    _c = fresh(REAL, [])
    _r, _t, _e = captured(lambda: run_oc(REAL, _c, [_h], {}))
    _bad.append(isinstance(_e, ValueError) and n_rows(_c, "source_runs") == 1 and n_rows(_c, "leads") == 0)
check(f"a hit without a usable Place ID raises ValueError before anything is written ({len(_bad_hits)} shapes)",
      all(_bad))
_c = new_db(REAL)
_r, _t, _e = captured(lambda: run_oc(REAL, _c, [hit(pid(950), site("na"))], {site("na"): pg(site("na"),
                                                                                      ld_page(N_LOW, "1 Sample St"))}))
check("no overture run: a find has nothing to match and is written with oc_match none",
      _e is None and _r[0]["none"] == 1 and gpl(_c) == {"gpl:" + pid(950): (pid(950), "none", None)})
check("today: retrieved_at must be an ISO date (a bad value raises before anything is written)",
      isinstance(captured(lambda: source_option_c.run_option_c(fresh(REAL, []), AREA, source_option_c.FakeDiscovery([]),
                                                               source_option_c.FakeFetcher({}), today="12/12/2026"))[2],
                 ValueError))

# ================================================================================== 4. network
_tree = ast.parse(open(os.path.join(SRC, "source_option_c.py"), encoding="utf-8").read())
_mods = {a.name for n in ast.walk(_tree) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(_tree) if isinstance(n, ast.ImportFrom) and n.module}
_roots = {m.split(".")[0] for m in _mods}
FORBIDDEN = {"requests", "urllib", "urllib3", "http", "socket", "httpx", "aiohttp", "ssl", "ftplib", "smtplib",
             "asyncio", "websocket", "websockets", "selenium", "playwright"}
check("network: source_option_c imports no network library (ast)", not (_roots & FORBIDDEN) and "html.parser" in _mods)
check("network: source_option_c has no dynamic import (__import__, importlib)",
      not any(isinstance(n, ast.Name) and n.id == "__import__" for n in ast.walk(_tree)) and "importlib" not in _roots)
_probe = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import source_option_c; "
                         "print(sorted(m for m in ('requests', 'httpx', 'aiohttp', 'http.client', 'urllib.request', "
                         "'urllib3') if m in sys.modules))", SRC], capture_output=True, text=True, timeout=120)
check("network: importing source_option_c in a fresh interpreter loads no HTTP client",
      _probe.returncode == 0 and _probe.stdout.strip() == "[]")
check("network: still 0 connection attempts after every run above", ATTEMPTS == [])

# ================================================================================== 5. mutation checks
with open(os.path.join(SRC, "source_option_c.py"), encoding="utf-8") as _fh:
    OC_SRC = _fh.read()
with open(os.path.join(SRC, "e2e_db.py"), encoding="utf-8") as _fh:
    DB_SRC = _fh.read()
with open(os.path.join(SRC, "source_match.py"), encoding="utf-8") as _fh:
    SM_SRC = _fh.read()
_GOOGLE_NAME = ('parsed = parse_site(text, final_url) if final_url is not None else empty_parse()')
MUTATIONS = [
    ("B3 check removed", "oc", "if own_domain(website) is None:", "if False:", 1),
    ("held check removed", "oc", "held=frozenset(held)", "held=frozenset()", 1),
    ("already_known check removed", "oc", "if pid in known:", "if False:", 2),
    ("Place ID also written into lead_fields", "oc", "socials = {}",
     'socials = {"google": lead_state.source_field(pid, "google_place_id", final_url, today, pid)}', 1),
    ("Google-side name stored", "oc", _GOOGLE_NAME,
     _GOOGLE_NAME + '\n        parsed = dict(parsed, name=hit.get("name"), '
                    'snippets=dict(parsed["snippets"], name=str(hit.get("name"))))', 1),
    ("union replaced by Overture-only frame in domain_frame_count", "db",
     'frame = set(union_frame_keys(conn, row["area"]))',
     'frame = set(frame_keys(conn, latest_overture_run_id(conn, row["area"])))', 1),
    ("fallback R6 threshold 90 -> 60 for phone matches", "sm",
     'if "phone" in lk and place_ok and score >= key_min(fallback):',
     'if "phone" in lk and place_ok and score >= NAME_KEY_MIN:', 1),
    ("B11(b) location condition removed", "sm", 'place_ok = not find["addr_key"] or same_location(find, ov)',
     'place_ok = True', 1),
    ("B11(b) a find with no address key no longer matches", "sm",
     'place_ok = not find["addr_key"] or same_location(find, ov)', 'place_ok = same_location(find, ov)', 1),
]
_SOURCES = {"oc": OC_SRC, "db": DB_SRC, "sm": SM_SRC}
_FILES = {"oc": "source_option_c.py", "db": "e2e_db.py", "sm": "source_match.py"}


def module_from(text, name, which):
    mod = types.ModuleType(name)
    mod.__file__ = os.path.join(SRC, _FILES[which])
    exec(compile(text, name, "exec"), mod.__dict__)
    return mod


def build(which=None, old=None, new=None):
    """A fresh namespace: a copy of source_option_c wired to e2e_db and source_match (one of the three mutated)."""
    texts = dict(_SOURCES)
    if which is not None:
        texts[which] = texts[which].replace(old, new)
    db_m = module_from(texts["db"], "e2e_db_mutant", "db") if which == "db" else e2e_db
    sm_m = module_from(texts["sm"], "source_match_mutant", "sm") if which == "sm" else source_match
    oc_m = module_from(texts["oc"], "source_option_c_copy", "oc")
    oc_m.e2e_db, oc_m.source_match = db_m, sm_m
    return types.SimpleNamespace(oc=oc_m, db=db_m, sm=sm_m)


_ctrl, _t, _e = captured(lambda: run_scenarios(build()))
check(f"mutation control: an unmutated copy passes every scenario check ({len(_ctrl or [])} checks)",
      _e is None and bool(_ctrl) and all(ok for _, ok in _ctrl) and len(_ctrl) == len(_res or []))
for _label, _which, _old, _new, _times in MUTATIONS:
    if _SOURCES[_which].count(_old) != _times:
        check(f"mutation {_label}: the target text occurs {_times} time(s) (could not apply)", False)
        continue
    _mres, _t, _e = captured(lambda: run_scenarios(build(_which, _old, _new)))
    _nf = sum(1 for _, ok in (_mres or []) if not ok)
    print(f"INFO mutation {_label}: {_nf} of {len(_mres or [])} scenario checks fail")
    check(f"mutation {_label}: caught by at least one scenario check ({_nf} fail)", _e is None and _nf >= 1)
check("mutation: the real modules were never modified (fresh copies only)",
      source_option_c.e2e_db is e2e_db and source_option_c.source_match is source_match
      and e2e_db.upsert_lead.__module__ == "e2e_db")
check("network: 0 connection attempts after the mutation runs", ATTEMPTS == [])

# ================================================================================== 6. output hygiene
_all = "\n".join(ALL_OUT).lower()
check(f"output: {len(ALL_OUT)} captured calls; no fixture or planted Google name in any of them",
      len(ALL_OUT) >= 10 and not any(n.lower() in _all for n in NAMES) and not any(w in _all for w in COINED))
check("output: no fixture phone, planted Google value or street in any captured output",
      not any(p in _all for p in PHONES) and not any(p in _all for p in GOOGLE_PLANTED)
      and "example ave" not in _all and "sample st" not in _all and "harbor r" not in _all)
check("output: no Place ID in any captured output", "fakepid" not in _all)
check("output: no log record was emitted by any run", LOG_RECORDS == [])

# ---- cleanup ----------------------------------------------------------------------------------------------
for _c in CONNS:
    try:
        _c.close()
    except Exception:
        pass
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{n_checks} checks")
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("All checks passed.")
