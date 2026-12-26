"""Phase 3 qualify stage (protocol eval/E2E_PROTOCOL.md, Appendix C): one lead's website is read, the model makes claims
about it, the rules decide. This module ties page_fetch, qualify_model and qualify_rules together, keeps the spend cap
(C14) and shapes what is stored (C12). It holds no rule of its own.

LiveQualifyRunner(meter, client) is what the graph's qualify node calls. The order for one lead: read the site, keep the
pages that show this shop (C2), reserve, call the model on those pages, settle, decide. With no such page there is no
call and nothing is reserved. decide() always gets the whole site, also the pages the model did not see. Intake flags
never reach a rule (C11): lead_facts reads the stored fields only.

Time. Fetch and model run in threads, which cannot be cancelled. The stage gives up on a model call after what is left of
STAGE_BUDGET_S, so the lead ends as a failed model call (C9) before the node's 180 s timeout. A stage that is stopped
during the fetch never starts the model call. The limit it cannot hold: a fetch that hangs (a slow name lookup) runs
into the node timeout.

Spend. The reservation is on disk before the request is sent and is settled by the thread that made the call. A call that
outlives the stage, or a killed process, or an answer with no known cost, leaves the whole reservation spent.

Stops. SpendCapReached at the cap and AccountRefused when the model API refuses the account (sign-in or billing) stop the
run. They are RunStop, not an Exception, so the graph's error handler does not see them: the lead stays unfinished and the
one resume runs it again. Every other failed call is a failed model call of that lead (C9).

Stored: excerpts, hashes, outcomes and URLs, never a page. No error of this module holds page text. A dropped claim is stored
with its quote and drop reason (C21), in graph_results.qualify_json and the run's checkpoint only: never evidence, never shown.

Commands (Part 6; counts only on the console):
    venv\\Scripts\\python src\\qualify_stage.py --smoke --i-accept-cost        one model call on a built-in invented page
    venv\\Scripts\\python src\\qualify_stage.py --count-sites --area <area> [--keys-file <path>]
        C14: how many leads have a readable website of their own. Network, no model call. The database is opened
        read-only and never migrated.
"""
import argparse
import asyncio
import contextvars
import datetime as _dt
import functools
import math
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                   # run as a script from the repo root
    sys.path.insert(0, HERE)

import page_fetch                          # noqa: E402
import qualify_model                       # noqa: E402
import qualify_rules                       # noqa: E402
from lead_state import QUALIFY_TESTS       # noqa: E402
from page_fetch import PageRead, SiteRead  # noqa: E402
from qualify_model import NO_REQUEST, UNKNOWN_USAGE, ModelAnswer      # noqa: E402
from qualify_rules import Decision, LeadFacts                         # noqa: E402

QUALIFY_READ_FAILED = "QUALIFY_READ_FAILED"
RESERVE_USD = 0.10                # held before each call, above the $0.065 ceiling of one lead
MAX_SPEND_CAP_USD = 4.00          # C14
STAGE_BUDGET_S = 170.0            # fetch plus model; the node's timeout is 180
MIN_MODEL_S = 30.0                # with less time left the call is not made
COST_FLAG = "--i-accept-cost"
EXIT_OK, EXIT_STOP = 0, 2


# ---------------------------------------------------------------------------------------------------- spend

class RunStop(BaseException):
    """An infrastructure stop (protocol section 10). Not an Exception, so that the graph's error handler does not turn it
    into one failed lead."""


class SpendCapReached(RunStop):
    """The next call could pass the cap."""


class AccountRefused(RunStop):
    """The model API refused the account: sign-in or billing. Every further call would fail the same way."""


_MICRO = 1_000_000                # amounts are added as whole millionths of a dollar
_LEDGER_RE = re.compile(r"(reserve|settle) (\d+) (\d+\.\d{6})")
_CUT_OFF = " cut-off"


def _micros(usd):
    return math.ceil(usd * _MICRO - 1e-6)


class SpendMeter:
    """Append-only ledger of one run: "reserve <n> <usd>" before a call, "settle <n> <usd>" after it. Amounts only. A
    new meter on the same file goes on with the same total. Safe to use from several threads of one process."""

    def __init__(self, path: str, cap_usd: float):
        self.path, self._cap = path, _micros(cap_usd)
        self._open, self._settled, self._last = {}, 0, 0
        self._lock, self._cut_off = threading.Lock(), False
        self.calls = 0
        if os.path.exists(path):
            self._load()

    def _load(self):
        with open(self.path, encoding="utf-8", newline="\n") as fh:
            *lines, rest = fh.read().split("\n")
        self._cut_off = bool(rest)                       # a power cut inside the last line: it does not count
        for line in lines:
            if line.endswith(_CUT_OFF):
                continue
            m = _LEDGER_RE.fullmatch(line)
            if m is None or (m[1] == "settle") != (int(m[2]) in self._open):
                raise ValueError("the spend ledger holds a line that is not its own")
            self._apply(m[1], int(m[2]), _micros(float(m[3])))

    def _apply(self, what, number, amount):
        if what == "reserve":
            self._open[number] = amount
            self._last = max(self._last, number)
            self.calls += 1
        else:
            del self._open[number]
            self._settled += amount

    def _write(self, what, number, amount):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write((_CUT_OFF + "\n" if self._cut_off else "") + f"{what} {number} {amount / _MICRO:.6f}\n")
            fh.flush()
            os.fsync(fh.fileno())
        self._cut_off = False
        self._apply(what, number, amount)

    def _total(self):
        return self._settled + sum(self._open.values())

    def has_room(self) -> bool:
        return self._total() + _micros(RESERVE_USD) <= self._cap

    def reserve(self) -> int:
        """Hold RESERVE_USD for one call, on disk before this returns. The number goes to settle."""
        with self._lock:
            if not self.has_room():
                raise SpendCapReached("the spend cap does not leave room for another model call")
            number = self._last + 1
            self._write("reserve", number, _micros(RESERVE_USD))
            return number

    def settle(self, number: int, usd: float | None) -> None:
        """Replace a reservation by the call's cost. A cost that is not known leaves the whole reservation spent."""
        with self._lock:
            if number not in self._open:
                raise ValueError("no open reservation with this number")
            if usd is not None and math.isfinite(usd) and usd >= 0:
                self._write("settle", number, _micros(usd))

    @property
    def spent(self) -> float:
        """An unsettled reservation counts in full."""
        with self._lock:
            return self._total() / _MICRO

    @property
    def unsettled(self) -> int:
        return len(self._open)


def live_client(make=None):
    """The model client of a live run. Raises when there is none, or no key: ChatAnthropic itself accepts an empty key,
    and every call would then fail."""
    client = (make or qualify_model.make_client)()
    if not (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
        raise RuntimeError("no API key is loaded")
    return client


# -------------------------------------------------------------------------------------------------- one lead

class QualifyStageError(Exception):
    """An unexpected error of the stage. Its text is the type of the first error only: that one's own text may hold page
    text, and the graph stores error texts."""


def _value(state, name):
    return (state.get(name) or {}).get("value")


def lead_facts(state) -> LeadFacts:
    """C1(a): the stored fields, and nothing else of the lead."""
    return LeadFacts(_value(state, "business_name") or "", *(_value(state, n) for n in ("phone", "address", "city",
                                                                                      "postal_code")))


def _page_record(page: PageRead, lead):
    return {"page_id": page.page_id, "kind": page.kind, "url": page.url, "final_url": page.final_url,
            "outcome": page.outcome, "detail": page.detail, "retrieved_at": page.retrieved_at, "sha256": page.sha256,
            "matches_lead": qualify_rules.page_matches_lead(page, lead) if qualify_rules.was_read(page) else None}


def to_result(d: Decision, site: SiteRead, answer: ModelAnswer, lead: LeadFacts) -> dict:
    """lead_state.QualifyResult: the decision with what it rests on. No page text beyond the excerpts."""
    u = answer.usage
    return {**d.result,
            "tests": {t: {"result": d.tests[t].result, "note": d.tests[t].note} for t in QUALIFY_TESTS},
            "operating": d.operating,
            "site": site.site, "reads": [_page_record(p, lead) for p in site.pages], "chars_cut": site.chars_cut,
            "read_failed": d.read_failed, "model_error": answer.error,
            "usage": {"model": u.model, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "usd": u.usd,
                      "prompt_version": qualify_model.PROMPT_VERSION},
            "address_differs": d.address_differs, "dropped": dict(d.dropped),
            "dropped_claims": [{"type": c.type, "status": c.status, "person": c.person, "page_id": c.page_id, "quote": c.quote,
                                "reason": why} for c, why in d.dropped_claims]}


def _in_thread(fn, *args):
    """fn in a worker thread with an empty context: the graph's run config, with any tracer in it, stays behind, so page
    text goes to the model only."""
    return asyncio.get_running_loop().run_in_executor(None, contextvars.Context().run, functools.partial(fn, *args))


class StubQualifyRunner:
    """The default: no request, no spend, no decision."""
    mode = "stub"
    is_stub = True

    async def __call__(self, state):
        return None


class LiveQualifyRunner:
    """Reads the lead's website and spends money on a model call for it, within the meter's cap."""
    mode = "live"
    is_stub = False
    budget_s, min_model_s = STAGE_BUDGET_S, MIN_MODEL_S

    def __init__(self, meter: SpendMeter, client, transport=None, today: _dt.date | None = None, resolve=None):
        self.meter, self.client, self.today = meter, client, today
        self.transport, self.resolve = transport or page_fetch.http_get, resolve

    async def __call__(self, state) -> dict:
        end = time.monotonic() + self.budget_s
        try:
            lead, today = lead_facts(state), self.today or _dt.date.today()
            site, pages = await _in_thread(self._read, _value(state, "website"), lead, today)
            answer = await self._ask(pages, end)
            return await _in_thread(self._decide, lead, site, answer, today)
        except Exception as e:
            raise QualifyStageError(type(e).__name__) from None

    def _read(self, website, lead, today):
        site = page_fetch.read_site(website, today.isoformat(), self.transport, resolve=self.resolve)
        return site, [p for p in site.pages if qualify_rules.page_matches_lead(p, lead)]

    async def _ask(self, pages, end):
        if not pages:
            return qualify_model.ask((), self.client)    # no request: empty claims, not a failed read
        left = end - time.monotonic()
        if left < self.min_model_s:
            return ModelAnswer(None, "no_time", NO_REQUEST)
        number = self.meter.reserve()
        try:
            answer = await asyncio.wait_for(_in_thread(self._call, pages, number), left)
        except TimeoutError:                             # the thread goes on and settles by itself
            return ModelAnswer(None, "overdue", UNKNOWN_USAGE)
        if answer.error == qualify_model.ACCOUNT:
            raise AccountRefused("the model API refused the account")
        return answer

    def _call(self, pages, number):
        answer = qualify_model.ask(pages, self.client)
        self.meter.settle(number, answer.usage.usd)
        return answer

    @staticmethod
    def _decide(lead, site, answer, today):
        failed = answer.error is not None
        d = qualify_rules.decide(lead, site, None if failed else answer.claims, today, model_failed=failed)
        return to_result(d, site, answer, lead)


def runner_for_mode(mode: str | None, meter: SpendMeter | None = None, client=None):
    """'live' (exactly) -> LiveQualifyRunner; anything else -> the stub. Live without a meter or a client is refused, so
    an environment variable alone never starts spending."""
    if mode != "live":
        return StubQualifyRunner()
    if meter is None or client is None:
        raise ValueError("qualify mode live needs a spend meter and a model client: use e2e_run.py --qualify live")
    return LiveQualifyRunner(meter, client)


# ------------------------------------------------------------------------------------ the C14 count and the smoke call

def count_own_sites(states, transport=None, today: str | None = None, resolve=None) -> dict[str, int]:
    """C14, no model call. own: a website of its own. readable: at least one page of it was read. this_shop: at least one
    of those pages shows the lead (C2)."""
    n = dict.fromkeys(("leads", "own", "readable", "this_shop", "none", "not_permitted", "error"), 0)
    for state in states:
        n["leads"] += 1
        try:
            site = page_fetch.read_site(_value(state, "website"), today or _dt.date.today().isoformat(),
                                        transport or page_fetch.http_get, resolve=resolve)
            this_shop = any(qualify_rules.page_matches_lead(p, lead_facts(state)) for p in site.pages)
        except Exception:
            n["error"] += 1
            continue
        n[site.site] += 1
        n["readable"] += any(qualify_rules.was_read(p) for p in site.pages)
        n["this_shop"] += this_shop
    return n


SMOKE_LEAD = LeadFacts("Brelquavis", "+17045550186", "31 Tormundelle Ave", "Wexolund", "28202")     # invented


def smoke_site(today: _dt.date) -> SiteRead:
    """The built-in invented page. Nothing is requested."""
    posted = today - _dt.timedelta(days=20)
    page = f"""<title>Brelquavis</title><h1>Brelquavis</h1><p>We are a neighborhood barbershop.</p>
<p>Visit us at 31 Tormundelle Ave, Suite 4, Wexolund, NC 28202. Call (704) 555-0186.</p>
<p>Our barbers are here six days a week.</p><h2>News</h2><p>{posted:%B} {posted.day}, {posted.year}: two new chairs are in.</p>"""

    def transport(url, timeout):
        robots = url.endswith("/robots.txt")
        return page_fetch.RawResponse(404 if robots else 200, url, b"" if robots else page.encode(), None)
    return page_fetch.read_site("https://brelquavis.com/", today.isoformat(), transport,
                                resolve=lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])


def stop(msg):
    print(f"STOP: {msg}")
    return EXIT_STOP


def _smoke(make_client):
    try:
        client = live_client(make_client)
    except Exception as e:
        return stop(f"the model client could not be built ({type(e).__name__}). No call was made.")
    today = _dt.date.today()
    site = smoke_site(today)
    answer = qualify_model.ask(site.pages, client)
    r = LiveQualifyRunner._decide(SMOKE_LEAD, site, answer, today)
    u = answer.usage
    print(f"smoke: model error {answer.error or 'none'}   claims {len(answer.claims or ())}   dropped "
          f"{sum(r['dropped'].values())}   decision {r['decision']}   "
          + "   ".join(f"{t} {x['result']}" for t, x in r["tests"].items()))
    print(f"model version {u.model}   tokens in {u.input_tokens}   out {u.output_tokens}   cost "
          + ("unknown" if u.usd is None else f"${u.usd:.4f}"))
    return EXIT_STOP if answer.error else EXIT_OK


def _open_read_only(path):
    """The area database, never created and never migrated. The count runs before the migration, so schema 1 is fine."""
    import e2e_db
    conn = sqlite3.connect("file:" + urllib.parse.quote(os.path.abspath(path).replace("\\", "/")) + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    if not 1 <= e2e_db.schema_version(conn) <= e2e_db.SCHEMA_VERSION:
        conn.close()
        raise ValueError("schema version")
    return conn


def _count_sites(args, data_dir, transport, resolve):
    import e2e_db
    import e2e_run
    import source_areas
    import source_job
    try:
        area = source_areas.get_area(args.area)
    except KeyError as e:
        return stop(str(e))
    path = source_job.db_path(source_job.area_data_dir(area, data_dir))
    if not os.path.isfile(path):
        return stop("no e2e database for this area.")
    try:
        conn = _open_read_only(path)
    except (ValueError, sqlite3.Error):
        return stop("the e2e database could not be read, or its schema version is not known.")
    try:
        try:
            keys = e2e_run.read_keys_file(args.keys_file) if args.keys_file else e2e_run.default_keys(conn, area.name)
        except OSError:
            return stop("the keys file could not be read.")
        if not keys or len(set(keys)) != len(keys) or set(keys) - e2e_run.area_lead_keys(conn, area.name):
            return stop("the keys are missing, repeated or not leads of this area.")
        states = [e2e_db.lead_to_state(conn, k, None, None) for k in keys]
    finally:
        conn.close()
    n = count_own_sites(states, transport, resolve=resolve)
    print(f"leads {n['leads']}   own site {n['own']}   readable {n['readable']}   shows this shop {n['this_shop']}   "
          f"no website {n['none']}   not permitted {n['not_permitted']}   error {n['error']}")
    return EXIT_OK


def main(argv=None, data_dir=None, make_client=None, transport=None, resolve=None) -> int:
    """CLI entry. The other arguments are test hooks: a data folder, a client builder, a transport and a resolver."""
    p = argparse.ArgumentParser(description="Qualify stage tools (counts only).")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--smoke", action="store_true", help="one model call on a built-in invented page; costs money")
    what.add_argument("--count-sites", dest="count_sites", action="store_true",
                      help="count leads with a readable website of their own; network, no model call")
    p.add_argument(COST_FLAG, dest="accept_cost", action="store_true", help="required with --smoke")
    p.add_argument("--area")
    p.add_argument("--keys-file", dest="keys_file")
    args = p.parse_args(argv)
    if args.smoke:
        if not args.accept_cost:
            return stop(f"--smoke needs {COST_FLAG}: it makes one paid model call. Nothing was done.")
        return _smoke(make_client)
    if not args.area:
        return stop("--count-sites needs --area. Nothing was done.")
    return _count_sites(args, data_dir, transport, resolve)


if __name__ == "__main__":
    sys.exit(main())
