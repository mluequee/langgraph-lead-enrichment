"""Free checks for eval/e2e_frozen_check.py: a temporary git repository, no network, no keys, no pipeline import.

    python eval/test_e2e_frozen_check.py

The temporary repository has the five frozen paths, one lightweight tag (like stage-e-done) and one annotated tag
(like e2e-protocol), and a core.autocrlf=true checkout with CRLF working files. The real repository is checked last.
"""
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import e2e_frozen_check as efc                    # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"test setup: git {args[0]} failed")
    return r.stdout.strip()


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _rm(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


TMP = tempfile.mkdtemp(prefix="e2e_frozen_test_")
try:
    repo = os.path.join(TMP, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for k, v in (("user.name", "Test"), ("user.email", "test@fakecompany.test"), ("core.autocrlf", "false"),
                 ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
        git(repo, "config", k, v)

    FOUR = ["src/graph.py", "src/reconcile.py", "src/gemini_path.py", "src/evidence.py"]
    for p in FOUR:
        write(repo, p, f'"""{p}"""\nX = 1\n\n\ndef f():\n    return X\n')
    write(repo, "src/intake.py", '"""intake"""\nDENY = {}\n')
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "tag", "base-light")                                  # lightweight, like stage-e-done
    write(repo, "src/intake.py", '"""intake"""\nDENY = {\n    "a": "b",\n}\n')
    write(repo, "README.txt", "x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "protocol")
    proto = git(repo, "rev-parse", "HEAD")
    git(repo, "tag", "-a", "proto-annot", "-m", "protocol tag")     # annotated, like e2e-protocol

    bases = {"base-light": base, "proto-annot": proto}
    blobs = {p: ("base-light", git(repo, "rev-parse", f"{base}:{p}")) for p in FOUR}
    blobs["src/intake.py"] = ("proto-annot", git(repo, "rev-parse", f"{proto}:src/intake.py"))

    def run(at=None, b=None):
        return efc.check(repo=repo, at=at, bases=b or bases, blobs=blobs)

    # ---- annotated tag resolution -----------------------------------------------------------------------
    bare = git(repo, "rev-parse", "proto-annot")
    check("the bare annotated tag resolves to the tag object, not the commit", bare != proto)
    st, lines = run()
    check(f"LF checkout, nothing changed: PASS (uses ^{{commit}}) {lines if st != 'PASS' else ''}", st == "PASS")

    # ---- CRLF checkout -----------------------------------------------------------------------------------
    git(repo, "config", "core.autocrlf", "true")
    for p in FOUR + ["src/intake.py"]:
        os.remove(os.path.join(repo, p))
    git(repo, "checkout", "--", ".")
    with open(os.path.join(repo, "src/graph.py"), "rb") as fh:
        crlf = b"\r\n" in fh.read()
    check("the test setup really produced CRLF working files", crlf)
    st, lines = run()
    check(f"CRLF checkout only: PASS {lines if st != 'PASS' else ''}", st == "PASS")

    # ---- edits --------------------------------------------------------------------------------------------
    for p in FOUR + ["src/intake.py"]:
        path = os.path.join(repo, p)
        with open(path, "rb") as fh:
            orig = fh.read()
        with open(path, "ab") as fh:
            fh.write(b"# one extra line\r\n")
        st, lines = run()
        check(f"an edit to {p}: FAIL and the file is named", st == "FAIL" and any(p in l and l.startswith("FAIL") for l in lines))
        with open(path, "wb") as fh:
            fh.write(orig)
    path = os.path.join(repo, "src/evidence.py")
    with open(path, "rb") as fh:
        orig = fh.read()
    with open(path, "wb") as fh:
        fh.write(orig.replace(b"X = 1", b"X = 1 "))
    check("a trailing-space-only edit: FAIL", run()[0] == "FAIL")
    with open(path, "wb") as fh:
        fh.write(orig)
    check("restored after the edits: PASS", run()[0] == "PASS")

    os.rename(os.path.join(repo, "src/reconcile.py"), os.path.join(TMP, "reconcile.bak"))
    st, lines = run()
    check("a missing frozen file: FAIL", st == "FAIL" and any("src/reconcile.py" in l for l in lines))
    os.rename(os.path.join(TMP, "reconcile.bak"), os.path.join(repo, "src/reconcile.py"))

    # ---- attributes ---------------------------------------------------------------------------------------
    for rule in ("src/graph.py eol=lf", "src/intake.py filter=x", "src/*.py text", "src/evidence.py -text"):
        write(repo, ".gitattributes", rule + "\n")
        st, lines = run()
        check(f"attribute '{rule}' on a frozen path: FAIL", st == "FAIL" and any("attribute" in l for l in lines))
    write(repo, ".gitattributes", "README.txt eol=lf\n")
    check("an attribute on an unrelated path only: PASS", run()[0] == "PASS")
    os.remove(os.path.join(repo, ".gitattributes"))

    # ---- tags -----------------------------------------------------------------------------------------------
    git(repo, "tag", "-f", "base-light", proto)                     # move the lightweight tag
    st, lines = run()
    check("moved lightweight tag: FAIL", st == "FAIL" and any("moved" in l for l in lines))
    git(repo, "tag", "-f", "base-light", base)
    git(repo, "tag", "-f", "-a", "proto-annot", "-m", "moved", base)  # move the annotated tag
    check("moved annotated tag: FAIL", run()[0] == "FAIL")
    git(repo, "tag", "-f", "-a", "proto-annot", "-m", "protocol tag", proto)
    check("annotated tag recreated on the pinned commit (new tag object): PASS", run()[0] == "PASS")
    git(repo, "tag", "-d", "base-light")
    st, lines = run()
    check("missing tag: UNKNOWN (never PASS)", st == "UNKNOWN" and any("missing" in l for l in lines))
    with open(os.path.join(repo, "src/graph.py"), "ab") as fh:
        fh.write(b"# edit\r\n")
    check("missing tag plus an edit: FAIL", run()[0] == "FAIL")
    git(repo, "checkout", "--", "src/graph.py")
    git(repo, "tag", "base-light", base)

    # ---- expected blob read from the pinned commit ----------------------------------------------------------
    wrong = dict(blobs)
    wrong["src/graph.py"] = ("base-light", "0" * 40)
    st, lines = efc.check(repo=repo, bases=bases, blobs=wrong)
    check("a pinned blob that the pinned commit does not hold: FAIL", st == "FAIL")
    st, _ = efc.check(repo=repo, bases={"base-light": "1" * 40, "proto-annot": proto}, blobs=blobs)
    check("a pinned commit id that is not the tag's commit: FAIL", st == "FAIL")

    # ---- --at ---------------------------------------------------------------------------------------------
    check("--at the protocol commit: PASS", run(at=proto)[0] == "PASS")
    check("--at the annotated tag name: PASS", run(at="proto-annot")[0] == "PASS")
    write(repo, "src/gemini_path.py", "changed\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "edit")
    st, lines = run(at="HEAD")
    check("--at a commit with an edited frozen file: FAIL", st == "FAIL" and any("src/gemini_path.py" in l for l in lines))
    check("the working tree after that commit: FAIL too", run()[0] == "FAIL")
    check("--at the protocol commit still PASSes (reads that tree, not the working tree)", run(at=proto)[0] == "PASS")
    check("--at the base commit: FAIL (intake.py there is the older blob)", run(at=base)[0] == "FAIL")
    check("--at an unknown ref: UNKNOWN", run(at="no-such-ref")[0] == "UNKNOWN")
    write(repo, ".gitattributes", "src/graph.py eol=lf\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "attr")
    check("--at a commit whose .gitattributes sets eol on a frozen path: FAIL", run(at="HEAD")[0] == "FAIL")

    check("not a git repository: UNKNOWN", efc.check(repo=TMP, bases=bases, blobs=blobs)[0] == "UNKNOWN")
finally:
    shutil.rmtree(TMP, onexc=_rm)

# ---- constants and the real repository ----------------------------------------------------------------------
HEX40 = re.compile(r"^[0-9a-f]{40}$")
check("pinned commits are 40 hex characters", all(HEX40.match(v) for v in efc.BASES.values()))
check("pinned blobs are 40 hex characters", all(HEX40.match(b) for _, b in efc.BLOBS.values()))
check("the five frozen paths are pinned, against the right tags",
      efc.BLOBS.keys() == {"src/graph.py", "src/reconcile.py", "src/gemini_path.py", "src/evidence.py", "src/intake.py"}
      and {p for p, (t, _) in efc.BLOBS.items() if t == "e2e-protocol"} == {"src/intake.py"}
      and all(t in efc.BASES for t, _ in efc.BLOBS.values()))
check("the docstring says eval/frozen_check.py covers the Atlanta protocol only",
      "frozen_check.py" in efc.__doc__ and "Atlanta holdout protocol only" in efc.__doc__)

st, lines = efc.check()
check(f"the real working tree: PASS {lines if st != 'PASS' else ''}", st == "PASS")
r = subprocess.run([sys.executable, os.path.join(HERE, "e2e_frozen_check.py")], capture_output=True, text=True, timeout=120)
check("the script on the real working tree exits 0 and prints PASS", r.returncode == 0 and "e2e frozen check: PASS" in r.stdout)
r = subprocess.run([sys.executable, os.path.join(HERE, "e2e_frozen_check.py"), "--at", "e2e-protocol"],
                   capture_output=True, text=True, timeout=120)
check("the script --at e2e-protocol exits 0 and prints PASS", r.returncode == 0 and "e2e frozen check: PASS" in r.stdout)
r = subprocess.run([sys.executable, os.path.join(HERE, "e2e_frozen_check.py"), "--at"], capture_output=True, text=True, timeout=60)
check("a bad argument exits 2 with usage", r.returncode == 2 and "usage" in r.stdout)

print("\nE2E frozen-check tests passed." if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
