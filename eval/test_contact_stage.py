"""Free checks for phase 4 part 3: src/contact_stage.py, its place in the graph, the Overture email field, schema 4 and
e2e_run.py --contact (protocol Appendix D, D2, D3, D5, D6).

    python eval/test_contact_stage.py

Offline. e2e_offline is imported first (dummy keys, network guard). Websites and mail servers are fakes: no request and no
DNS question leaves the computer. Fixtures are invented: coined words, coined .com domains, 555 numbers. Output is check
names and counts only.
"""
import asyncio
import copy
import datetime
import json
import os
import re
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
import dns.resolver                               # noqa: E402
import contact_stage                              # noqa: E402
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import e2e_run                                    # noqa: E402
import lead_graph                                 # noqa: E402
import lead_state                                 # noqa: E402
import owner_node                                 # noqa: E402
import page_fetch                                 # noqa: E402
import source_overture                            # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
DNS_ASKED = []


def _no_dns(*a, **k):
    DNS_ASKED.append(1)
    raise off.NetworkBlocked("dns blocked")


dns.resolver.Resolver.resolve = _no_dns           # a real question would leave by UDP, which the socket guard does not see
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
TMP = _tmp.name

COINED = ("ormsquith", "velbrandt", "cuthrane", "wexcombe")
SHOP = "Velbrandt Ormsquith Cuts"
SITE = "https://velbrandt.com"
PHONE = "(704) 555-0163"
INFO, GMAIL, BOSS = "info@velbrandt.com", "velbrandt@gmail.com", "Cuthrane@velbrandt.com"
FAR = "Walk past the qelmor fountain"
DAY = datetime.date(2026, 12, 30)
RELEASE, LICENSE = "2026-11-18.0", '["CDLA-Permissive-2.0"]'


def raw_response(url, status, text):
    return page_fetch.RawResponse(status, url, text.encode(), None)


def public_resolver(host, port, *a, **k):
    return [(2, 1, 6, "", ("93.184.216.34", port or 0))]


def html(body, title=SHOP, footer=f"Call {PHONE}"):
    return f"<html><head><title>{title}</title></head><body>{body}<p>{footer}</p></body></html>"


def state(emails=None, website=SITE + "/", owner=None, key="ovt:cs1"):
    values = {"business_name": SHOP, "address": "12 Qelmor St", "city": "Charlotte", "region": "NC", "postal_code": "28202",
              "phone": "+17045550163", "website": website}
    fields = {n: lead_state.source_field(v, "overture", "s3://x/#id=cs1", "2026-12-11", json.dumps([v]))
              for n, v in values.items() if v}
    if emails:
        fields["email"] = lead_state.source_field(emails[0], "overture", "s3://x/#id=cs1", "2026-12-11", json.dumps(emails))
    s = lead_state.initial_state(key, "overture", fields=fields, overture_id=key[4:], overture_release=RELEASE,
                                 source_license=LICENSE, run_id="r", code_commit="c")
    s["owner"] = owner
    return s


class Mail:
    """Stands in for mail_lookup.MailLookup: one per lead."""
    made = 0

    def __init__(self, answers=None):
        self.answers = answers or {}

    def __call__(self):
        Mail.made += 1
        return lambda domain: self.answers.get(domain, "yes")


def runner(pages, mail=None, calls=None, cls=contact_stage.LiveContactRunner):
    def transport(url, timeout):
        if calls is not None:
            calls.append(url)
        page = pages.get(url.removeprefix(SITE), (404, ""))
        if isinstance(page, Exception):
            raise page
        status, text = page if isinstance(page, tuple) else (200, page)
        return raw_response(url, status, text)
    return cls(transport=transport, today=DAY, resolve=public_resolver, make_mail=Mail(mail))


def run(pages, mail=None, calls=None, **k):
    return asyncio.run(runner(pages, mail, calls)(state(**k)))


def by_status(r):
    return {s: [(c["address"], c["reason"]) for c in r["candidates"] if c["status"] == s]
            for s in ("delivered", "alternate", "held", "dropped")}


OWNER = {"first": "Cuthrane", "last": "Wexcombe", "goes_by": None}
HOME = html(f"<p>{FAR}</p>" + "<p>Walk in or call ahead.</p>" * 30 + f"<p>Write to {INFO}</p><p>{GMAIL}</p>")


def stage_checks():
    out = []

    def ck(label, ok):
        out.append((label, bool(ok)))
    r = run({"/": HOME}, emails=[GMAIL])
    ck("stage: the site's address is delivered, the other is an alternate, Overture's different one marks a conflict",
       r["delivered"] == INFO and by_status(r)["alternate"] == [(GMAIL, "")] and r["conflict"] is True
       and r["not_ready"] == ["conflict", "not_verified"])
    f = r["candidates"][0]["finds"][0]
    ck("storage: a site address has its page URL, retrieval date and an excerpt that holds it",
       f["source"] == "site" and f["url"] == SITE + "/" and f["retrieved_at"] == "2026-12-30" and INFO in f["source_text"]
       and FAR not in json.dumps(r))
    f = [x for x in r["candidates"][1]["finds"] if x["source"] == "overture"][0]
    ck("storage: an Overture address has its release, license and source text",
       f["release"] == RELEASE and f["license"] == LICENSE and f["source_text"] == json.dumps([GMAIL])
       and f["url"].startswith("s3://") and f["retrieved_at"] == "2026-12-11")
    ck("overture: delivered when the site has none, with no request at all for a lead without a website",
       run({"/": html("<p>Walk in</p>")}, emails=[GMAIL])["delivered"] == GMAIL
       and (lambda c: run({}, calls=c, website=None, emails=[GMAIL])["delivered"] == GMAIL and c == [])([]))
    ck("overture: every address of the record is looked at, in its order",
       run({}, website=None, emails=["bad@", GMAIL, "taz@gmail.com"])["delivered"] == GMAIL)
    s = state(emails=[GMAIL], website=None)
    s["email"]["source"] = "option_c_site"
    ck("overture: an email field from any other source is not used",
       asyncio.run(runner({})(s))["delivered"] is None)
    r = run({"/": html(f"<p>{INFO}</p>", title="Ormsquith Bakery", footer="Call (704) 555-0999")})
    ck("C2: addresses on a page that does not show this shop are only counted",
       r["delivered"] is None and r["candidates"] == [] and r["other_shop_emails"] == 1 and r["not_ready"] == ["nothing_delivered"])
    r = run({"/": html('<p>Hi</p><a href="/contact">Contact</a>'), "/contact": html(f"<p>{INFO}</p>")})
    ck("reads: a linked page counts, and every page read is listed without its text",
       r["delivered"] == INFO and [p["outcome"] for p in r["reads"]] == ["read", "read"] and r["site"] == "own"
       and all("text" not in p for p in r["reads"]))
    ck("reads: a site that cannot be read, or is a platform page, gives no address and no error",
       run({"/": (500, "")})["delivered"] is None and run({}, website="https://velbrandt.booksy.com")["site"] == "not_permitted")
    r = run({"/": html(f"<p>{INFO}</p><p>{GMAIL}</p><p>{BOSS}</p>")}, owner=OWNER)
    ck("tag: the owner name the lead holds makes the owner's address the delivered one",
       r["delivered"] == BOSS.lower() and r["candidates"][0]["tag"] == "owner" and r["candidates"][1]["tag"] == "shop"
       and r["candidates"][0]["finds"][0]["published"] == BOSS)
    ck("tag: a name beside the address on the page counts, behind a mail link too",
       run({"/": html(f"<p>{GMAIL}</p><p>Cuthrane Wexcombe, owner: {INFO}</p>")}, owner=OWNER)["candidates"][0]["tag"] == "owner"
       and run({"/": html(f'<a href="mailto:{INFO}">Cuthrane Wexcombe</a>')}, owner=OWNER)["candidates"][0]["tag"] == "owner")
    ck("tag: a blank owner is no name", run({"/": HOME}, owner=owner_node.blank_output("stub"))["candidates"][0]["tag"] == "shop"
       and run({"/": html("<p>unknown@velbrandt.com</p>")}, owner={"first": "<UNKNOWN>", "last": None, "goes_by": None}
               )["candidates"][0]["tag"] == "shop")
    r = run({"/": html(f"<p>{INFO}</p><p>We will not sell or transfer addresses on this website to any other party.</p>")})
    ck("notice: a notice on the page is stored with the address and blocks email-ready",
       r["delivered"] == INFO and r["not_ready"] == ["notice", "not_verified"] and r["candidates"][0]["finds"][0]["notice"] is True)
    r = run({"/": HOME}, mail={"velbrandt.com": "failed", "gmail.com": "no"})
    ck("mail server: failed is held, a definite no is dropped, nothing is delivered",
       by_status(r)["held"] == [(INFO, "lookup_failed")] and by_status(r)["dropped"] == [(GMAIL, "no_mail_server")]
       and r["delivered"] is None)
    long = {"/": html(f"<p>{INFO}</p>" + "<p>Walk in or call ahead.</p>" * 2000)}
    cut = page_fetch.read_site(SITE + "/", "2026-12-30", runner(long).transport, resolve=public_resolver).chars_cut
    ck("reads: the characters cut by the C1 limit are stored, 0 when nothing was cut",
       cut > 0 and run(long).get("chars_cut") == cut and run({"/": HOME}).get("chars_cut") == 0)
    ck("hidden: counted, not decoded", run({"/": html("<p>info [at] velbrandt [dot] com</p>")})["hidden_emails"] == 1)
    before = Mail.made
    run({"/": HOME})
    ck("mail server: one lookup object for each lead", Mail.made == before + 1)
    return out


def failing():
    async def go(r):
        try:
            await r(state())
        except Exception as e:
            return e

    class Broken:
        def __call__(self):
            raise RuntimeError(INFO)
    r = contact_stage.LiveContactRunner(transport=lambda u, t: raw_response(u, 200, HOME), today=DAY,
                                        resolve=public_resolver, make_mail=Broken())
    e = asyncio.run(go(r))
    return [("errors: a failure carries the error's type and no address",
             isinstance(e, contact_stage.ContactStageError) and str(e) == "RuntimeError" and e.__suppress_context__)]


def report(fn, *a):
    res, _text, exc = off.captured(lambda: fn(*a))
    check(f"{fn.__name__} ran to the end{f' ({type(exc).__name__})' if exc else ''}", exc is None)
    for label, ok in res or []:
        check(label, ok)


report(stage_checks)
report(failing)


# ================================================================================ the graph
class Owner:
    is_stub = False

    def __init__(self, **k):
        self.k = k

    async def __call__(self, s):
        return {**owner_node.blank_output("ok"), **self.k}


def graph_checks():
    out = []

    def go(contact, **k):
        g = lead_graph.build_lead_graph(owner_runner=Owner(first="Cuthrane", last="Wexcombe"), contact_runner=contact, **k)
        return asyncio.run(g.ainvoke(state()))
    s = go(None)
    out.append(("graph: the stub is the default: placeholder, nothing stored", s["contact"] is None
                and s["stage_status"]["contact"] == "placeholder" and s["status"] == "ok"))
    s = go(runner({"/": html(f"<p>{INFO}</p><p>{BOSS}</p>")}))
    out.append(("graph: contact runs after owner and uses its name", s["contact"]["delivered"] == BOSS.lower()
                and s["stage_status"]["contact"] == "ok"))
    out.append(("graph: contact sets no route and no reason code (Appendix E will)",
                s["route"] is None and s["reason_codes"] == [] and s["status"] == "ok"))

    class Fails:
        async def __call__(self, s):
            raise contact_stage.ContactStageError("RuntimeError")
    s = go(Fails())
    out.append(("graph: a failed contact stage is needs_review with its error, nothing stored",
                s["contact"] is None and s["route"] == "needs_review" and s["stage_status"]["contact"] == "error"
                and s["reason_codes"] == ["NODE_ERROR:contact:ContactStageError"]))
    out.append(("graph: the node's time limit is longer than the site and mail budgets together",
                lead_graph.CONTACT_TIMEOUT.run_timeout > contact_stage.page_fetch.FETCH_BUDGET_S
                + contact_stage.mail_lookup.BUDGET_S + contact_stage.page_fetch.REQUEST_TIMEOUT_S))
    return out


report(graph_checks)

# ================================================================================ the Overture email field
ROW = {"id": "cs-9", "names": {"primary": SHOP}, "emails": ["", GMAIL, INFO], "sources": [{"license": "CDLA-Permissive-2.0"}]}
_lead = source_overture.row_to_lead(ROW, RELEASE, "2026-12-11")
check("overture field: the first address, with the record's whole list as its source text",
      _lead["fields"]["email"]["value"] == GMAIL and json.loads(_lead["fields"]["email"]["source_text"]) == ROW["emails"]
      and _lead["fields"]["email"]["source"] == "overture")
check("overture field: none when the record has none", all("email" not in source_overture.row_to_lead(
    {**ROW, "emails": e}, RELEASE, "2026-12-11")["fields"] for e in (None, [], [""])))

# ================================================================================ schema 4 and the evidence check
_conns = []


def database(name, target=None):
    c = e2e_db.connect(os.path.join(TMP, name))
    _conns.append(c)
    e2e_db.migrate(c, **({"target": target} if target else {}))
    return c


def everything(c, columns):
    return {t: [tuple(r) for r in c.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY 1, 2")] for t, cols in columns.items()}


check("schema: entry 4 adds one column and nothing else", e2e_db.SCHEMA_VERSION == 4
      and e2e_db.MIGRATIONS[4] == ["ALTER TABLE graph_results ADD COLUMN contact_json TEXT"])
_c = database("v3.db", 3)
fx.overture_run(_c, [fx.spec(1), fx.spec(2)], "overture-r1", "2026-12-11T00:00:00Z")
_c.execute("INSERT INTO graph_results(graph_run_id, lead_key, status, intake_json, reason_codes_json, stage_status_json, "
           "finished_at) VALUES ('g3', 'ovt:fx0001', 'ok', 'null', '[]', '{}', 'd')")
_columns = {t: [r[1] for r in _c.execute(f"PRAGMA table_info({t})")] for (t,) in _c.execute(
    "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() if t != "schema_meta"}
_before = everything(_c, _columns)
_c.close()
_c = e2e_db.open_db(os.path.join(TMP, "v3.db"))
_conns.append(_c)
check("schema: opening a version 3 file takes it to 4 and keeps every row of every table",
      e2e_db.schema_version(_c) == 4 and everything(_c, _columns) == _before and len(_before["graph_results"]) == 1
      and _c.execute("SELECT contact_json FROM graph_results").fetchone()[0] is None)


def stored(contact, status="ok"):
    """A database with one graph result that holds this contact result."""
    c = database(f"r{len(_conns)}.db")
    fx.overture_run(c, [fx.spec(1)], "overture-r1", "2026-12-11T00:00:00Z")
    e2e_db.write_graph_result(c, "g", {"lead_key": "ovt:fx0001", "status": "ok", "stage_status": {"contact": status},
                                       "contact": contact})
    return c


def evidence_checks():
    out = []
    good = run({"/": html(f"<p>{INFO}</p><p>{BOSS}</p><p>bad@@velbrandt</p>"
                          f'<a href="mailto:{GMAIL}?subject=Hi">Mail us</a>')}, emails=[GMAIL, "x@"], owner=OWNER)

    def failures(change=None, contact=good, **k):
        contact = copy.deepcopy(contact)
        if change:
            change(contact)
        return e2e_db.contact_evidence_check(stored(contact, **k), "g", quiet=True)
    c = stored(good)
    out.append(("evidence: a real result is stored whole and has 0 failures",
                json.loads(c.execute("SELECT contact_json FROM graph_results").fetchone()[0]) == good
                and e2e_db.contact_evidence_check(c, "g", quiet=True) == 0 and len(good["candidates"]) >= 4))
    out.append(("evidence: nothing found is no failure", failures(contact=run({"/": html("<p>Walk in</p>")})) == 0))
    out.append(("evidence: a stage that ran and stored nothing is a failure, a stub is not",
                failures(contact=None) == 1 and failures(contact=None, status="placeholder") == 0))
    bad = {"no URL": lambda r: r["candidates"][0]["finds"][0].update(url=None),
           "no date": lambda r: r["candidates"][0]["finds"][0].update(retrieved_at=""),
           "a text without the address": lambda r: r["candidates"][0]["finds"][0].update(source_text="Walk in"),
           "another address than the one shown": lambda r: r["candidates"][0].update(address="taz@gmail.com"),
           "a find on a page that does not show the shop": lambda r: r["reads"][0].update(matches_lead=False),
           "a find on a page that was not read": lambda r: r["reads"][0].update(outcome="failed"),
           "an Overture address with no release": lambda r: [f for c in r["candidates"] for f in c["finds"]
                                                             if f["source"] == "overture"][0].update(release=None),
           "a delivered address that is not a delivered candidate": lambda r: r.update(delivered=GMAIL),
           "a candidate with no find": lambda r: r["candidates"][-1].update(finds=[])}
    for name, change in bad.items():
        out.append((f"evidence: {name} is a failure", failures(change) >= 1))
    return out


report(evidence_checks)

# ================================================================================ e2e_run --contact
D = os.path.join(TMP, "area")
os.makedirs(D)
fx.make_db(os.path.join(D, "e2e.db"), [fx.spec(1, name=SHOP, website=SITE + "/", phone="+17045550163", socials=[]), fx.spec(2, website=None)])


def cli(*argv, calls=None):
    pages = {"/": html(f"<p>{INFO}</p>")}
    calls = [] if calls is None else calls

    def transport(url, timeout):
        calls.append(url)
        return raw_response(url, 200, pages["/"]) if url == SITE + "/" else raw_response(url, 404, "")
    options = {"transport": transport, "today": DAY, "resolve": public_resolver, "make_mail": Mail()}
    return e2e_run.main(["--area", fx.AREA, *argv], data_dir=D, contact_options=options)


def rows(gid):
    c = sqlite3.connect(os.path.join(D, "e2e.db"))
    try:
        return [json.loads(r[0]) if r[0] else None for r in c.execute(
            "SELECT contact_json FROM graph_results WHERE graph_run_id = ? ORDER BY lead_key", (gid,))]
    finally:
        c.close()


def run_checks():
    out, calls = [], []
    rc = cli("--graph-run-id", "stub1", calls=calls)
    out.append(("run: the default asks nothing and stores no contact result", rc == 0 and calls == [] and rows("stub1") == [None] * 2))
    rc = cli("--graph-run-id", "live1", "--contact", "live", calls=calls)
    got = rows("live1")
    out.append(("run: --contact live needs no cost flag, reads the site and stores a result for each lead",
                rc == 0 and SITE + "/" in calls and [r["delivered"] for r in got] == [INFO, None]))
    with open(os.path.join(D, "checkpoints", "live1.keys.txt"), encoding="utf-8") as f:
        live = f.read()
    with open(os.path.join(D, "checkpoints", "stub1.keys.txt"), encoding="utf-8") as f:
        stub = f.read()
    out.append(("run: the contact mode is on record, so a resume cannot switch it", live == stub + "contact: live\n"))
    return out


_res, _text, _exc = off.captured(run_checks)
check(f"run_checks ran to the end{f' ({type(_exc).__name__})' if _exc else ''}", _exc is None)
for _label, _ok in _res or []:
    check(_label, _ok)
check("run: the console shows contact counts: delivered by source, tags, held, dropped, hidden",
      "contact live: delivered 1" in _text and "contact held:" in _text and "contact dropped:" in _text and "hidden" in _text)
for _n in ("live1",):
    os.replace(os.path.join(D, "checkpoints", f"{_n}.sqlite"), os.path.join(D, "checkpoints", "res1.sqlite"))
    with open(os.path.join(D, "checkpoints", "res1.keys.txt"), "w", encoding="utf-8", newline="\n") as _f:
        _f.write(open(os.path.join(D, "checkpoints", f"{_n}.keys.txt"), encoding="utf-8").read())
_res, _text, _exc = off.captured(lambda: cli("--graph-run-id", "res1", "--resume", "--resume-reason", "Stopped by a test"))
check("run: a resume without the interrupted run's --contact is refused before anything runs",
      _exc is None and _res == 2 and "--contact" in _text and rows("res1") == [])

for _c in _conns:
    _c.close()
check("dns: no real question was asked in this file", DNS_ASKED == [])
_all = "\n".join(off.OUT).lower()
check(f"output: nothing planted was printed in {len(off.OUT)} captured runs",
      len(off.OUT) >= 5 and not any(w in _all for w in COINED) and not re.search(r"\S@\S+\.com", _all))
sys.exit(check.finish())
