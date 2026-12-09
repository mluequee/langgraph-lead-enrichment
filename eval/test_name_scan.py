"""Name scanner + pre-push hook checks, free: offline, temp repos only, fake names built in this file (no real name source is
read). Every scan runs as a subprocess against a throwaway repo (--repo), and every captured output is checked for the fake
names: the scanner must never print matched text."""
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCAN = os.path.join(HERE, "name_scan.py")
INSTALL = os.path.join(HERE, "install_pre_push_hook.py")
sys.path.insert(0, HERE)
import install_pre_push_hook as installer                        # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


# Fake names, invented here. Nothing below is a real person or shop.
OWNER = "Zywick Quartermain"
OWNER_ALIAS = "Zy Quartermain"
BIZ = "Plinkerton Fadeworks"
BIZ_JSON = "Gorblewhip Cutters"
BIZ_DB = "Frobnitz Clipjoint"
OWNER_DB = "Nimbus Okonkwo-Blatt"
BIZ_DIR_A = "Snorfle Trimhaus"
BIZ_DIR_B = "Wumpus Barberia"
LEAK_WORDS = ["zywick", "quartermain", "plinkerton", "fadeworks", "gorblewhip", "cutters", "frobnitz", "clipjoint", "nimbus",
              "okonkwo", "snorfle", "trimhaus", "wumpus", "barberia", "qwerty", "zxcvbn"]

TMP = tempfile.mkdtemp(prefix="name_scan_test_")


def _rm(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def leaks(out):
    low = out.lower()
    return [w for w in LEAK_WORDS if w in low]


def run(cmd, cwd=None, stdin=None):
    p = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    return p.returncode, p.stdout + p.stderr


def git(repo, *args):
    code, out = run(["git", "-C", repo, *args])
    if code != 0:
        raise RuntimeError(f"test setup: git {args[0]} failed")
    return out.strip()


def scan(repo, *extra, stdin=None):
    return run([sys.executable, SCAN, "--repo", repo, *extra], stdin=stdin)


def counts(out):
    m = re.search(r"tier1 (\d+) tier2 (\d+) tier3 (\d+)", out)
    return tuple(int(x) for x in m.groups()) if m else None


def commits_scanned(out):
    m = re.search(r"commits scanned (\d+)", out)
    return int(m.group(1)) if m else None


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_config(repo, sources):
    write(os.path.join(repo, "data", "e2e", "name_sources.json"), json.dumps({"sources": sources}))


def make_repo(name, rows=((BIZ, "", ""), ("Bizzle Shop", OWNER.split()[0], OWNER.split()[1]))):
    repo = os.path.join(TMP, name)
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    for k, v in (("user.name", "Test"), ("user.email", "test@fakecompany.test"), ("core.autocrlf", "false"),
                 ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
        git(repo, "config", k, v)
    write(os.path.join(repo, "names.csv"), "business_name,first,last\n" + "".join(f"{b},{f},{l}\n" for b, f, l in rows))
    write_config(repo, [{"path": "names.csv", "kind": "csv", "fields": ["business_name", ["first", "last"]]}])
    return repo


def commit_file(repo, relpath, text, msg="c"):
    write(os.path.join(repo, relpath), text)
    git(repo, "add", relpath)
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def remote_fixture(name):
    """A work repo with a clean base commit already pushed to a local bare remote (so refs/remotes/origin/main exists)."""
    repo = make_repo(name)
    bare = os.path.join(TMP, name + "_remote.git")
    git(TMP, "init", "-q", "--bare", "-b", "main", bare)
    base = commit_file(repo, "base.txt", "clean base\n", "base")
    git(repo, "remote", "add", "origin", bare)
    git(repo, "push", "-q", "origin", "main")
    return repo, bare, base


# 1. A planted full name in a tracked file: tier 1, path and line, exit 1, never the text -------------------------------------
repo = make_repo("t1")
write(os.path.join(repo, "a.txt"), f"one\ntwo\nvisited by {OWNER} today\nfour\n")
write(os.path.join(repo, "b.txt"), "ZYWICK   quartermain was here\nZywickx Quartermain is a different word\n")
git(repo, "add", "a.txt", "b.txt")
code, out = scan(repo)
check("1: a planted owner name in a tracked file is tier 1, exit 1", code == 1 and re.search(r"TIER1 a\.txt:3(\s|$)", out) is not None)
check("1: case-insensitive and whitespace-collapsed (b.txt line 1 hits)", re.search(r"TIER1 b\.txt:1(\s|$)", out) is not None)
check("1: whole words only (b.txt line 2 does not hit)", re.search(r"b\.txt:2", out) is None)
check("1: verdict STOP on the summary line", "verdict STOP" in out)
check("1: the planted name never appears in the output", leaks(out) == [])
write(os.path.join(repo, "c.txt"), f"our shop {BIZ.upper()} opened\n")
git(repo, "add", "c.txt")
code, out = scan(repo)
check("1: a business name is tier 1 (c.txt:1)", re.search(r"TIER1 c\.txt:1(\s|$)", out) is not None and leaks(out) == [])

# 2. Added in one unpushed commit, removed in the next: still caught, manual and pre-push -------------------------------------
repo, bare, base = remote_fixture("t2")
code, out = scan(repo)
check("2: control: clean repo at origin/main passes with 0 commits scanned", code == 0 and commits_scanned(out) == 0 and "verdict PASS" in out)
git(repo, "checkout", "-q", "-b", "feat")
commit_file(repo, "leak.txt", f"the owner is {OWNER}\n", "add")
git(repo, "rm", "-q", "leak.txt")
git(repo, "commit", "-q", "-m", "remove")
head = git(repo, "rev-parse", "HEAD")
code, out = scan(repo)
check("2: manual mode catches a name added then removed inside unpushed commits",
      code == 1 and re.search(r"TIER1 leak\.txt:1 \[commit [0-9a-f]{7}\]", out) is not None and leaks(out) == [])
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/heads/feat {head} refs/heads/feat {'0' * 40}\n")
check("2: pre-push (new branch) catches it too", code == 1 and re.search(r"TIER1 leak\.txt:1 \[commit", out) is not None and leaks(out) == [])
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/heads/feat {head} refs/heads/feat {base}\n")
check("2: pre-push (existing branch, remote_sha..local_sha) catches it", code == 1 and leaks(out) == [])

# 3. Commit message and annotated tag message ---------------------------------------------------------------------------------
repo = make_repo("t3")
commit_file(repo, "x.txt", "nothing here\n", f"notes about {OWNER}")
code, out = scan(repo)
check("3: a planted name in a commit message is tier 1 (COMMIT_MSG@sha:1)",
      code == 1 and re.search(r"TIER1 COMMIT_MSG@[0-9a-f]{7}:1", out) is not None and leaks(out) == [])
repo, bare, base = remote_fixture("t3b")
git(repo, "tag", "-a", "v1", "-m", f"release for {OWNER}")
code, out = scan(repo)
check("3: a planted name in an annotated tag message is tier 1 (TAG_MSG@v1:1), manual mode",
      code == 1 and re.search(r"TIER1 TAG_MSG@v1:1", out) is not None and leaks(out) == [])
tag_obj = git(repo, "rev-parse", "v1")
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/tags/v1 {tag_obj} refs/tags/v1 {'0' * 40}\n")
check("3: pre-push of that new tag catches the tag message", code == 1 and "TAG_MSG@v1" in out and leaks(out) == [])
git(repo, "tag", "light")
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/tags/light {base} refs/tags/light {'0' * 40}\n")
check("3: a lightweight tag on an already-pushed commit passes (nothing new to push)", code == 0 and commits_scanned(out) == 0)

# 4. Single-token names and stoplisted city names are never tier 1 ------------------------------------------------------------
rows = [(BIZ, "", ""), ("Quorbl", "", ""), ("Nashville", "", ""), ("Charlotte Atlanta", "", ""), ("Atlanta Cuts", "", "")]
repo = make_repo("t4", rows)
write(os.path.join(repo, "s.txt"), "Quorbl Nashville Quorbl\nCharlotte Atlanta\nCharlotte and Atlanta\n")
git(repo, "add", "s.txt")
code, out = scan(repo)
check("4: single-token and stoplisted names are never tier 1", code == 0 and counts(out)[0] == 0)
check("4: the skipped counts are printed (2 short, 1 stoplist)", "short names skipped 2" in out and "stoplist names skipped 1" in out)
write(os.path.join(repo, "s2.txt"), "see Atlanta Cuts\n")
git(repo, "add", "s2.txt")
code, out = scan(repo)
check("4: a name that only contains a stoplist word plus others still counts (Atlanta + a real word)",
      code == 1 and re.search(r"TIER1 s2\.txt:1", out) is not None)
repo = make_repo("t4b")
write(os.path.join(repo, "o.txt"), f"{OWNER.split()[0]} alone and {OWNER.split()[1]} alone\n")
git(repo, "add", "o.txt")
code, out = scan(repo)
check("4: the first or last name alone is not a hit", code == 0 and counts(out)[0] == 0)

# 5. Tier 2 and 3 are reported with exit 0 ------------------------------------------------------------------------------------
repo = make_repo("t5")
write(os.path.join(repo, "t.txt"), "\n".join([
    "The owner of the shop is Qwerty Zxcvbn, so ask.",                      # 1 tier 2
    "Reach us at 704-555-0142 anytime",                                     # 2 phone
    "Visit 4321 Fake Oak Street today",                                     # 3 address
    "write to jane@fakecompany.io now",                                     # 4 email
    "noreply@fakecompany.io and a@example.com are skipped",                 # 5 nothing
    "place id ChIJN1t_tacTf4gRn0bDyW1xsMs is allowed",                      # 6 nothing
    "Qwerty Zxcvbn lives somewhere with no keyword at all",                 # 7 nothing
    "owner " + "x" * 60 + " Qwerty Zxcvbn",                                 # 8 too far from the keyword
    "",
]))
git(repo, "add", "t.txt")
code, out = scan(repo)
c = counts(out)
check("5: tier 2 and tier 3 plants are reported and do not block (exit 0, verdict PASS)", code == 0 and "verdict PASS" in out)
check("5: tier 2 on line 1", re.search(r"TIER2 t\.txt:1(\s|$)", out) is not None)
check("5: tier 3 phone, address, email on lines 2, 3, 4",
      all(re.search(p, out) for p in (r"TIER3 t\.txt:2 .*\(phone\)", r"TIER3 t\.txt:3 .*\(address\)", r"TIER3 t\.txt:4 .*\(email\)")))
check("5: noreply, example domains, Place IDs, no-keyword and far-away lines are not flagged",
      all(re.search(rf"t\.txt:{n}(\s|$)", out) is None for n in (5, 6, 7, 8)) and c == (0, 1, 3))
check("5: nothing printed from the matched text", leaks(out) == [] and "jane@" not in out and "704-555" not in out)

# 6. The allowlist: one hash, no text, suppresses exactly one line --------------------------------------------------------------
repo = make_repo("t6")
write(os.path.join(repo, "f1.txt"), f"intro\nsee {OWNER} here\nalso {OWNER} there\n")
write(os.path.join(repo, "f2.txt"), f"see {OWNER} here\n")
git(repo, "add", "f1.txt", "f2.txt")
code, out = scan(repo)
check("6: before allowlisting: three tier 1 lines", code == 1 and counts(out)[0] == 3)
code, out = scan(repo, "--allow", "f1.txt", f"  see {OWNER}   here ")
allow = os.path.join(repo, "eval", "name_scan_allow.txt")
body = open(allow, encoding="utf-8").read()
check("6: --allow writes one 64-hex hash and echoes nothing of the line",
      code == 0 and re.fullmatch(r"[0-9a-f]{64}\n", body) is not None and leaks(out) == [] and leaks(body) == [])
code, out = scan(repo)
check("6: exactly that path+line is suppressed (f1.txt:2 gone; f1.txt:3 and f2.txt:1 remain; allowlisted 1)",
      code == 1 and counts(out)[0] == 2 and "f1.txt:2" not in out and "f1.txt:3" in out and "f2.txt:1" in out and "allowlisted 1" in out)
scan(repo, "--allow", "f1.txt", f"see {OWNER} here")
check("6: adding the same line again does not grow the allowlist", len(open(allow).read().split()) == 1)

# 7. UNKNOWN (exit 2): missing config, missing source, missing field, zero names, bad JSON ------------------------------------
repo = make_repo("t7")
write(os.path.join(repo, "p.txt"), "plain\n")
git(repo, "add", "p.txt")
code, out = scan(repo, "--config", os.path.join(repo, "nope.json"))
check("7: missing config -> exit 2, verdict UNKNOWN", code == 2 and "UNKNOWN" in out and "verdict UNKNOWN" in out)
write_config(repo, [{"path": "names.csv", "kind": "csv", "fields": ["business_name"]},
                    {"path": "no_such_file.csv", "kind": "csv", "fields": ["business_name"]}])
code, out = scan(repo)
check("7: a listed source that is missing -> exit 2 (names the path)", code == 2 and "source missing: no_such_file.csv" in out)
write_config(repo, [{"path": "names.csv", "kind": "csv", "fields": ["business_name", "owner_full_name"]}])
code, out = scan(repo)
check("7: a missing column -> exit 2, names the column, prints no value",
      code == 2 and "column 'owner_full_name' not found" in out and leaks(out) == [])
write(os.path.join(repo, "single.csv"), "business_name\nQuorbl\nWhizzle\n")
write_config(repo, [{"path": "single.csv", "kind": "csv", "fields": ["business_name"]}])
code, out = scan(repo)
check("7: zero usable names in total -> exit 2", code == 2 and "zero usable names" in out)
write(os.path.join(repo, "cfg_bad.json"), "{not json")
code, out = scan(repo, "--config", os.path.join(repo, "cfg_bad.json"))
check("7: unreadable (invalid) config -> exit 2", code == 2)
write(os.path.join(repo, "d.json"), json.dumps([{"business_name": BIZ_JSON, "owners": []}]))
write_config(repo, [{"path": "d.json", "kind": "json", "fields": ["[].business_name", "[].nickname"]}])
code, out = scan(repo)
check("7: a missing json key -> exit 2, names the key", code == 2 and "key 'nickname' not found" in out and leaks(out) == [])
write_config(repo, [{"path": "names.csv", "kind": "csv", "fields": ["business_name"]}])
code, _ = scan(repo, "--pre-push", "origin", "url", stdin="not four fields\n")
check("7: malformed pre-push input -> exit 2 (fail closed)", code == 2)
code, _ = scan(os.path.join(TMP, "not_a_repo_dir_that_exists"))
check("7: a repo path that does not exist -> exit 2", code == 2)

# Source kinds: json (path, join, aliases), sqlite (two tables, joined columns), csv folder -----------------------------------
repo = make_repo("src")
write(os.path.join(repo, "d.json"), json.dumps([{"business_name": BIZ_JSON, "key": "k", "owners": [
    {"first": OWNER.split()[0], "last": OWNER.split()[1], "aliases": [OWNER_ALIAS]}]},
    {"business_name": "Solo", "key": "s", "owners": []}]))
con = sqlite3.connect(os.path.join(repo, "l.db"))
con.execute("create table leads (business_name text)")
con.execute("create table results (f text, l text)")
con.execute("insert into leads values (?)", (BIZ_DB,))
con.execute("insert into results values (?, ?)", tuple(OWNER_DB.split()))
con.commit()
con.close()
write(os.path.join(repo, "dir", "a.csv"), f"business_name\n{BIZ_DIR_A}\n")
write(os.path.join(repo, "dir", "b.csv"), f"business_name\n{BIZ_DIR_B}\n")
write_config(repo, [
    {"path": "d.json", "kind": "json", "fields": ["[].business_name", {"path": "[].owners[]", "join": ["first", "last"]}, "[].owners[].aliases[]"]},
    {"path": "l.db", "kind": "sqlite", "table": "leads", "fields": ["business_name"]},
    {"path": "l.db", "kind": "sqlite", "table": "results", "fields": [["f", "l"]]},
    {"path": "dir", "kind": "csv", "fields": ["business_name"]}])
planted = [BIZ_JSON, OWNER, OWNER_ALIAS, BIZ_DB, OWNER_DB, BIZ_DIR_A, BIZ_DIR_B]
write(os.path.join(repo, "p.txt"), "".join(f"x {n} y\n" for n in planted))
git(repo, "add", "p.txt")
code, out = scan(repo)
check("sources: json path/join/aliases, sqlite (both tables) and a csv folder all load and match (7 lines)",
      code == 1 and counts(out)[0] == 7 and all(re.search(rf"TIER1 p\.txt:{i}(\s|$)", out) for i in range(1, 8)) and leaks(out) == [])
check("sources: per-source counts are printed", "d.json: 3" in out and "dir: 2" in out and "l.db: 2" in out)   # l.db has two entries, one name each

# 8. Pre-push stdin: new branch, new tag, deletion, existing branch, unknown remote sha ------------------------------------
repo, bare, base = remote_fixture("t8")
git(repo, "checkout", "-q", "-b", "clean-feat")
clean_head = commit_file(repo, "ok.txt", "fine\n", "ok")
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/heads/clean-feat {clean_head} refs/heads/clean-feat {'0' * 40}\n")
check("8: new branch with only clean commits passes, scanning exactly its 1 new commit", code == 0 and commits_scanned(out) == 1)
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/heads/clean-feat {clean_head} refs/heads/clean-feat {base}\n")
check("8: existing branch (remote_sha..local_sha) scans only the new commit", code == 0 and commits_scanned(out) == 1)
git(repo, "checkout", "-q", "-b", "leaky")
commit_file(repo, "l.txt", f"{BIZ}\n", "add")
git(repo, "rm", "-q", "l.txt")
git(repo, "commit", "-q", "-m", "remove")
leaky_head = git(repo, "rev-parse", "HEAD")
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/heads/leaky {leaky_head} refs/heads/leaky {'0' * 40}\n")
check("8: new branch: a business name added then removed is caught (tree is clean)", code == 1 and "l.txt:1 [commit" in out and leaks(out) == [])
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"refs/heads/leaky {leaky_head} refs/heads/leaky {'1' * 40}\n")
check("8: a remote sha unknown locally is treated as a new ref (still caught)", code == 1 and "l.txt:1 [commit" in out)
code, out = scan(repo, "--pre-push", "origin", bare, stdin=f"(delete) {'0' * 40} refs/heads/leaky {leaky_head}\n")
check("8: a deletion is skipped (0 commits scanned, exit 0)", code == 0 and commits_scanned(out) == 0)
code, out = scan(repo, "--pre-push", "origin", bare,
                 stdin=f"(delete) {'0' * 40} refs/heads/gone {leaky_head}\nrefs/heads/leaky {leaky_head} refs/heads/leaky {'0' * 40}\n")
check("8: a deletion line does not hide a real ref on the next line", code == 1)
code, out = scan(repo, "--pre-push", "origin", bare, stdin="")
check("8: no ref lines at all -> tree scan only, exit 0", code == 0 and commits_scanned(out) == 0)

# 9. The installer ----------------------------------------------------------------------------------------------------------
repo, bare, base = remote_fixture("t9")
code, out = run([sys.executable, INSTALL, "--repo", repo])
hook = os.path.join(repo, ".git", "hooks", "pre-push")
check("9: the installer prints the path written and nothing else", code == 0 and os.path.isfile(hook) and os.path.samefile(out.strip(), hook) and len(out.strip().splitlines()) == 1)
raw = open(hook, "rb").read()
check("9: the hook is LF-only bytes and equals the documented body", b"\r" not in raw and raw.endswith(b"\n") and raw == installer.HOOK_BODY)
second_line = installer.HOOK_BODY.decode().splitlines()[1]
check("9: the documented command is in the installer docstring and starts with exec, keeps stdin, passes \"$@\"",
      second_line in installer.__doc__ and second_line.startswith("exec ") and second_line.endswith('--pre-push "$@"')
      and "venv/Scripts/python.exe" in second_line and "eval/name_scan.py" in second_line and raw.startswith(b"#!/bin/sh\n"))
check("9: the docstring says --no-verify bypasses it and never to use it on a STOP or UNKNOWN",
      "--no-verify" in installer.__doc__ and "never use --no-verify on a STOP or UNKNOWN" in installer.__doc__)
code, _ = run([sys.executable, INSTALL, "--repo", repo])
check("9: installing again over the identical hook is fine", code == 0)
with open(hook, "wb") as fh:
    fh.write(b"#!/bin/sh\necho other\n")
code, out = run([sys.executable, INSTALL, "--repo", repo])
check("9: refuses to overwrite a different hook (file unchanged, non-zero exit)", code != 0 and open(hook, "rb").read() == b"#!/bin/sh\necho other\n")
code, out = run([sys.executable, INSTALL, "--repo", repo, "--force"])
check("9: --force overwrites it", code == 0 and open(hook, "rb").read() == installer.HOOK_BODY)
git(repo, "checkout", "-q", "-b", "pushme")
commit_file(repo, "n.txt", "harmless\n", "harmless")
code, out = run(["git", "-C", repo, "push", "origin", "pushme"])
remote_heads = git(repo, "ls-remote", "--heads", "origin")
check("9: with the venv python missing (this temp repo has none) the hook blocks the push, never skips",
      code != 0 and "pushme" not in remote_heads)

# 10. src/ untouched; only the listed files differ from main (checked on the build branch only) ------------------------------
EXPECTED = {"eval/name_scan.py", "eval/test_name_scan.py", "eval/install_pre_push_hook.py", "eval/name_scan_allow.txt"}
branch = subprocess.run(["git", "-C", ROOT, "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
if branch == "name-scan-hook":
    changed = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "main"], capture_output=True, text=True).stdout.split()
    untracked = subprocess.run(["git", "-C", ROOT, "ls-files", "--others", "--exclude-standard"], capture_output=True, text=True).stdout.split()
    check("10: nothing under src/ changed against main", not [p for p in changed + untracked if p.startswith("src/")])
    check("10: only the four listed files differ from main", set(changed + untracked) <= EXPECTED)
else:
    print(f"SKIP 10: build-branch check (on '{branch}', not 'name-scan-hook')")

shutil.rmtree(TMP, onerror=_rm)
print()
print("FAILED: " + "; ".join(failures) if failures else "Name scanner trusted.")
sys.exit(1 if failures else 0)
