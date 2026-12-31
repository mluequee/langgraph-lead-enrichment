"""Hunter's email verifier (protocol eval/E2E_PROTOCOL.md, Appendix D, D3, D7, D12 and D13): one call per address, a ledger of
every call, and the cap of 40 credits. What an answer means is contact_rules.verifier_result's; this module only asks.

HunterVerifier(log, key)(address) -> the stored form of the answer (D3): "outcome", Hunter's status and check fields, and
two dates. outcome is "answered", "claimed" (HTTP 451: the owner opted out, so the address is withheld, D13), or why there is
no answer:
  in_progress (HTTP 202), http_<code>, timeout, connection, bad_answer, other_address (an answer about another
  address), answer_lost (the process ended between request and answer), credit_cap, no_time. The last two made no call.
Never stored: the key, the sources Hunter lists, any address but the one that was asked about.

One call per address. The ledger file (<area folder>/hunter_checks.jsonl, git-ignored) holds the address, the cost and the
answer of every call and is shared by every run of the area and by the test call. An address on it is never asked again: a
later run, a resume or a second lead gets the stored answer. A 202 is not polled either.

Credits. A call holds RESERVE_CREDITS on disk before it is sent. Afterwards it counts as what Hunter's X-Credits-Used header
says, but never less than CALL_CREDITS, the documented price of a verification, so a failed or free call counts as well. With
no such header the whole reservation stays. At the cap no call is made: the address has no answer (D7: delivered, does not
pass), and the run goes on.

Stops. HTTP 401, 402, 403 and 429 are about the account: key, plan, rate or usage limit. Every further call would fail the
same way, so they stop the run (D12). Such a call counts, but the address was not checked and may be asked again.

The key is read from HUNTER_API_KEY (paths.load_env). It is sent in a header, never in a URL. The address does stand in the
request's URL, the only documented way, so the HTTP library's debug log is off. No exception leaves with either in it.

Limit: two processes on one ledger at the same time do not see each other's calls. Run one at a time.

The one test call of D7, on an address Marvin owns (a webmail address: it shows how Hunter reports one):
    venv\\Scripts\\python src\\hunter_verify.py --test-call --area charlotte_dev --i-accept-cost
The address is read from the environment variable HUNTER_TEST_ADDRESS and is never printed.
"""
import argparse
import datetime as _dt
import functools
import json
import logging
import math
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                   # run as a script from the repo root
    sys.path.insert(0, HERE)

import contact_rules                       # noqa: E402
import paths                               # noqa: E402
from qualify_stage import COST_FLAG, RunStop      # noqa: E402

logging.getLogger("urllib3").setLevel(logging.WARNING)

URL = "https://api.hunter.io/v2/email-verifier"
KEY_VAR, TEST_ADDRESS_VAR = "HUNTER_API_KEY", "HUNTER_TEST_ADDRESS"
MAX_CREDITS = 40.0                # D12, the test call included
RESERVE_CREDITS = 1.0             # held before each call
CALL_CREDITS = 0.5                # Hunter's documented price; the least a call counts
CALL_TIMEOUT_S = 30.0             # Hunter answers or gives up within 20
LEAD_BUDGET_S = 90.0              # no call starts for a lead after this
ACCOUNT_CODES = frozenset({401, 402, 403, 429})
STATUSES = frozenset({"valid", "invalid", "accept_all", "webmail", "disposable", "unknown"})
FLAGS = ("webmail", "smtp_check", "block", "accept_all", "disposable", "gibberish", "regexp", "mx_records", "smtp_server")
_CUT_OFF = " cut-off"


class HunterRefused(RunStop):
    """Hunter refused the account. The message is the HTTP status only."""


@dataclass(frozen=True)
class HttpAnswer:
    status: int
    headers: dict
    body: bytes


Send = Callable[[str, str, float], HttpAnswer]   # address, key, timeout; raises when there is no answer


def http_send(address: str, key: str, timeout: float) -> HttpAnswer:
    with requests.Session() as session:
        session.trust_env = False                # no .netrc login, no proxy settings
        r = session.get(URL, params={"email": address}, headers={"X-API-KEY": key, "Accept": "application/json"},
                        timeout=timeout, allow_redirects=False)
        return HttpAnswer(r.status_code, r.headers, r.content)


# ------------------------------------------------------------------------------------------------------- the answer

def _day(value):
    try:
        return _dt.date.fromisoformat(value[:10]).isoformat() if isinstance(value, str) else None
    except ValueError:
        return None


def _record(outcome, checked_on=None, data=None):
    """The stored form. Only true, false and numbers are taken over from Hunter's fields, and only a known status."""
    data = data or {}
    status, score, seen = data.get("status"), data.get("score"), data.get("verification")
    return {"outcome": outcome, "status": None if status is None else status if status in STATUSES else "other",
            **{k: data[k] if isinstance(data.get(k), bool) else None for k in FLAGS},
            "score": score if isinstance(score, (int, float)) and not isinstance(score, bool) else None,
            "checked_on": checked_on, "verified_on": _day(seen.get("date")) if isinstance(seen, dict) else None}


def read_answer(a: HttpAnswer, address: str, today: str) -> dict:
    if a.status != 200:
        return _record({202: "in_progress", 451: "claimed"}.get(a.status, f"http_{a.status}"), today)
    try:
        data = json.loads(a.body)["data"]
        if not isinstance(data["status"], str):
            raise TypeError
        other = data.get("email") is not None and str(data["email"]).strip().lower() != address
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return _record("bad_answer", today)
    return _record("other_address", today) if other else _record("answered", today, data)


def _credits(headers):
    """What one call counts, or None when Hunter does not say."""
    try:
        used = float(headers.get("X-Credits-Used"))
    except (TypeError, ValueError):
        return None
    return max(used, CALL_CREDITS) if math.isfinite(used) and used >= 0 else None


# ------------------------------------------------------------------------------------------------------- the ledger

def log_path(folder: str) -> str:
    return os.path.join(folder, "hunter_checks.jsonl")


class CheckLog:
    """Append-only: {"call", "address", "credits"} before a call, then {"call", "credits", "answer"} or {"call", "credits",
    "refused"}. A new object on the same file goes on with the same total."""

    def __init__(self, path: str, cap: float = MAX_CREDITS):
        if not 0 < cap <= MAX_CREDITS:                   # NaN fails this too
            raise ValueError("the cap is above 40 credits")
        self.path, self.cap = path, cap
        self.calls, self._cost, self._open, self._answers = 0, {}, {}, {}
        self._lock, self._cut_off = threading.Lock(), False
        if os.path.exists(path):
            with open(path, encoding="utf-8", newline="\n") as fh:
                *lines, rest = fh.read().split("\n")
            self._cut_off = bool(rest)                   # a power cut inside the last line: it does not count
            for line in lines:
                if not line.endswith(_CUT_OFF):
                    self._load(line)

    def _load(self, line):
        try:
            entry = json.loads(line)
            new = "address" in entry
            if (entry["call"] != self.calls + 1) if new else (entry["call"] not in self._open):
                raise ValueError
            if not (math.isfinite(entry["credits"]) and entry["credits"] >= CALL_CREDITS):
                raise ValueError
            if not new and "refused" not in entry and not isinstance(entry["answer"], dict):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ValueError("the Hunter ledger holds a line that is not its own") from None
        self._apply(entry)

    def _apply(self, entry):
        n = entry["call"]
        self._cost[n] = entry["credits"]
        if "address" in entry:
            self.calls, self._open[n] = n, entry["address"]
            self._answers[entry["address"]] = _record("answer_lost")
        elif "refused" in entry:
            del self._answers[self._open.pop(n)]
        else:
            self._answers[self._open.pop(n)] = entry["answer"]

    def _write(self, entry):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write((_CUT_OFF + "\n" if self._cut_off else "") + json.dumps(entry) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        self._cut_off = False
        self._apply(entry)

    @property
    def used(self) -> float:
        """A call with no known cost counts in full."""
        return round(sum(self._cost.values()), 6)

    def has_room(self) -> bool:
        return self.used + RESERVE_CREDITS <= self.cap

    def answer(self, address: str) -> dict | None:
        return self._answers.get(address)

    def claimed(self, address: str) -> dict | None:
        """D13: the stored answer when the owner of this address opted out, else None."""
        known = self._answers.get(address)
        return known if known and known.get("outcome") == "claimed" else None

    def reserve(self, address: str) -> int | None:
        """The number of a new call, on disk before this returns, or None at the cap."""
        with self._lock:
            if self._answers.get(address) is not None:
                raise ValueError("this address was checked before")
            if not self.has_room():
                return None
            self._write({"call": self.calls + 1, "address": address, "credits": RESERVE_CREDITS})
            return self.calls

    def settle(self, number: int, credits: float | None, **what) -> None:
        """what: answer=<record> or refused=<HTTP status>."""
        with self._lock:
            self._write({"call": number, "credits": RESERVE_CREDITS if credits is None else credits, **what})


# ----------------------------------------------------------------------------------------------------- the verifier

def load_key() -> str:
    """The key, from the environment or the keys file. Empty when there is none."""
    paths.load_env()
    return (os.environ.get(KEY_VAR) or "").strip()


class HunterVerifier:
    def __init__(self, log: CheckLog, key: str, send: Send | None = None, today: _dt.date | None = None,
                 clock=time.monotonic):
        if not key.strip():
            raise RuntimeError("no Hunter key is loaded")
        self.log, self._key, self._send = log, key, send or http_send
        self._today, self._clock = today, clock

    def start(self):
        """The check for one lead: its time budget starts now."""
        return functools.partial(self.__call__, end=self._clock() + LEAD_BUDGET_S)

    def __call__(self, address: str, end: float = math.inf) -> dict:
        address = address.strip().lower()
        known = self.log.answer(address)
        if known is not None:
            return known
        if self._clock() >= end:
            return _record("no_time")
        number = self.log.reserve(address)
        if number is None:
            return _record("credit_cap")
        today, credits = (self._today or _dt.date.today()).isoformat(), None
        try:
            a = self._send(address, self._key, CALL_TIMEOUT_S)
        except (requests.Timeout, TimeoutError):
            record = _record("timeout", today)
        except (requests.RequestException, OSError, ValueError):
            record = _record("connection", today)
        else:
            credits = _credits(a.headers)
            if a.status in ACCOUNT_CODES:
                self.log.settle(number, credits, refused=a.status)
                raise HunterRefused(f"HTTP {a.status}")
            record = read_answer(a, address, today)
        self.log.settle(number, credits, answer=record)
        return record


def credit_line(log: CheckLog) -> str:
    return f"Hunter credits: {log.used:g} of {log.cap:g}   calls {log.calls}"


# ---------------------------------------------------------------------------------------------------- the test call

def stop(msg):
    print(f"STOP: {msg}")
    return 2


def main(argv=None, data_dir=None, send=None) -> int:
    """CLI entry. data_dir and send are test hooks."""
    import source_areas
    import source_job
    p = argparse.ArgumentParser(description="The one Hunter test call of protocol D7 (prints no address).")
    p.add_argument("--test-call", dest="test_call", action="store_true", required=True)
    p.add_argument("--area", required=True)
    p.add_argument(COST_FLAG, dest="accept_cost", action="store_true")
    args = p.parse_args(argv)
    if not args.accept_cost:
        return stop(f"the test call needs {COST_FLAG}: it uses Hunter credits. No call was made.")
    key = load_key()
    address = (os.environ.get(TEST_ADDRESS_VAR) or "").strip().lower()
    if not key or not contact_rules.syntax_ok(address):
        return stop(f"{KEY_VAR if not key else TEST_ADDRESS_VAR} is not set to a usable value. No call was made.")
    try:
        folder = source_job.area_data_dir(source_areas.get_area(args.area), data_dir)
        log = CheckLog(log_path(folder))
    except KeyError:
        return stop("unknown area. No call was made.")
    except ValueError:
        return stop("the Hunter ledger could not be read. No call was made.")
    known = log.answer(address) is not None
    try:
        check = HunterVerifier(log, key, send)(address)
    except HunterRefused as e:
        print(credit_line(log))
        return stop(f"Hunter refused the account ({e}).")
    print(f"test call: {'stored answer, no call made' if known else check['outcome']}   status {check['status']}   "
          + "   ".join(f"{k} {check[k]}" for k in ("webmail", "smtp_check", "block"))
          + f"   on the webmail list {contact_rules.is_webmail(address)}   D7 result {contact_rules.verifier_result(address, check)}")
    print(credit_line(log))
    return 0


if __name__ == "__main__":
    paths.disable_tracing()
    sys.exit(main())
