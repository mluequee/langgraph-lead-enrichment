"""Offline guard and output capture for the phase 2 part 5B tests. Import this FIRST, before any project or library
module: importing it sets dummy API keys and blocks the network (sockets may reach loopback only, which asyncio's
self-pipe needs on Windows; requests.get/post raise). self_test() proves the guard works.

captured(fn) runs fn with Python- and fd-level stdout and stderr captured and keeps the text in OUT, so a test can
check at the end that no invented name or lead key was ever printed.
"""
import contextlib
import io
import os
import socket
import sys
import tempfile

for _k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY"):
    os.environ[_k] = "test-key-not-real"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ.pop("E2E_OWNER_MODE", None)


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


def _raises_blocked(fn):
    try:
        fn()
    except NetworkBlocked:
        return True
    except Exception:
        return False
    return False


def self_test():
    """[(label, ok)] for the guard's own checks."""
    s = socket.socket()
    try:
        out = [("guard: create_connection raises",
                _raises_blocked(lambda: socket.create_connection(("127.0.0.1", 9)))),
               ("guard: getaddrinfo for a public host raises",
                _raises_blocked(lambda: socket.getaddrinfo("example.com", 443))),
               ("guard: a socket connect to a public address raises",
                _raises_blocked(lambda: s.connect(("93.184.216.34", 80)))),
               ("guard: requests.get and requests.post raise",
                _raises_blocked(lambda: requests.get("https://127.0.0.1:9/"))
                and _raises_blocked(lambda: requests.post("https://x/")))]
    finally:
        s.close()
    return out


OUT = []


def captured(fn):
    """(result, text, exception). Python- and fd-level stdout and stderr are captured; text is appended to OUT."""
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
    OUT.append(text)
    return result, text, exc


class Checker:
    def __init__(self):
        self.failures, self.n = [], 0

    def __call__(self, label, ok):
        self.n += 1
        print(("PASS " if ok else "FAIL ") + label)
        if not ok:
            self.failures.append(label)

    def finish(self):
        print(f"\n{self.n} checks, {len(self.failures)} failed")
        return 1 if self.failures else 0
