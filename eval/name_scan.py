"""Name scanner: stops a push that would publish an owner name or a business name from the private name sources.

Fail closed. Output is tier, location (path:line) and counts only. NEVER the matched text.

Exit codes: 0 = no tier 1 hit (PASS), 1 = tier 1 hit (STOP), 2 = UNKNOWN. UNKNOWN means the scan could not be trusted:
config missing or unreadable, a listed source missing (or one of its fields), zero usable names in total, a git command
that failed, or malformed pre-push input. STOP and UNKNOWN both block a push; the project rule is that neither is
cleared by --no-verify (see install_pre_push_hook.py).

Name sources: data/e2e/name_sources.json (gitignored: paths and column names only, never names). Shape:

    {"sources": [
      {"path": "x.csv",   "kind": "csv",    "fields": ["business_name", ["first_name", "last_name"]]},
      {"path": "some_dir","kind": "csv",    "fields": ["business_name"]},          (a directory = every *.csv in it)
      {"path": "x.db",    "kind": "sqlite", "table": "leads", "fields": ["business_name"]},
      {"path": "x.json",  "kind": "json",   "fields": ["[].business_name",
                                                       {"path": "[].owners[]", "join": ["first", "last"]},
                                                       "[].owners[].aliases[]"]}
    ]}

A csv/sqlite field is a column name, or a list of column names that are joined with a space into one full name. A json
field is a path ("[]" walks a list, a bare word is a dict key), or {"path": ..., "join": [keys]} to join the keys of the
dicts the path ends on. Paths are relative to the repo root. To add a source (for example the Atlanta truth names), add an
entry. A missing file, column, table or key stops the scan with UNKNOWN and names the field, never a value.

Tiers
  1 (blocks)         a loaded full name or business name, case-insensitive, whole words, whitespace collapsed (curly
                     quotes folded to straight ones). Only names of 2 or more whitespace-separated tokens count; shorter
                     ones are skipped and the skipped count is printed. A name made only of Charlotte, Atlanta or
                     Nashville is never loaded (stoplist, counted and printed).
  2 (reported only)  two adjacent capitalised words, neither a common word, within 40 characters of owner / owned /
                     founder / proprietor.
  3 (reported only)  phone numbers, street addresses, email addresses (noreply and example/test domains are skipped).
                     Place IDs are allowed and not flagged.

Allowlist (eval/name_scan_allow.txt): one sha256 hex digest per line. A line is allowed when
sha256(path + "|" + normalised line) is in the file; the normalised line has whitespace collapsed and is stripped, case
kept. Add one with:  python eval\\name_scan.py --allow <path> <line>   (the file holds hashes, never text). The path of a
commit-message hit is COMMIT_MSG@<sha7>, of a tag-message hit TAG_MSG@<tag>, exactly as printed in the finding.

Modes
  manual (no flags)   the tracked tree as it sits in the index (this includes everything staged), the added lines of
                      every unpushed commit (git log -p --unified=0 refs/remotes/origin/main..HEAD, so a name added and
                      removed inside unpushed commits is still caught; with no origin/main: everything not on any remote),
                      those commits' messages, and the message of every local annotated tag.
  --pre-push R URL    reads git's pre-push lines on stdin (local ref, local sha, remote ref, remote sha). Deletions are
                      skipped. Scans the added lines and messages of remote_sha..local_sha; for a new ref (remote sha all
                      zeros, or not known locally) the commits reachable from local_sha and not from any refs/remotes/*.
                      Annotated tag messages are scanned too. The tree scan runs once per push. Merge commits show no diff
                      of their own: their parents' commits are scanned individually and the tree scan covers the result.

Other options: --repo DIR (default: the repo this script lives in), --config FILE (default data/e2e/name_sources.json).
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_REL = "data/e2e/name_sources.json"
ALLOW_REL = "eval/name_scan_allow.txt"
STOPLIST = frozenset({"charlotte", "atlanta", "nashville"})
ZERO_SHA = "0" * 40
MAX_FILE_BYTES = 5_000_000
PRINT_CAP = 100            # tier 2 and 3 findings listed per tier; the counts are always complete

EXIT_PASS, EXIT_STOP, EXIT_UNKNOWN = 0, 1, 2


class ScanUnknown(Exception):
    """The scan cannot be trusted. The message must never contain a value from a name source."""


# --------------------------------------------------------------------------- normalising

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


def norm_name(s):
    """Case-folded, whitespace-collapsed, quotes folded: the form names and scanned lines are compared in."""
    s = unicodedata.normalize("NFKC", s).translate(_QUOTES)
    return re.sub(r"\s+", " ", s).strip().casefold()


def norm_line(s):
    """The allowlist form of a line: whitespace collapsed and stripped, case kept."""
    return re.sub(r"\s+", " ", s).strip()


def line_hash(path, line):
    return hashlib.sha256((path.replace("\\", "/") + "|" + norm_line(line)).encode("utf-8")).hexdigest()


def safe_print(s):
    print(s.encode("ascii", "backslashreplace").decode("ascii"))


# --------------------------------------------------------------------------- name sources

def _field_cols(field):
    return [field] if isinstance(field, str) else list(field)


def _join(parts):
    parts = [p.strip() for p in parts if isinstance(p, str) and p.strip()]
    return " ".join(parts)


def _csv_files(full, label):
    if os.path.isdir(full):
        files = sorted(str(p) for p in Path(full).glob("*.csv"))
        if not files:
            raise ScanUnknown(f"source {label}: folder holds no csv files")
        return files
    return [full]


def _load_csv(entry, full, label):
    csv.field_size_limit(10_000_000)
    out = []
    for f in _csv_files(full, label):
        try:
            with open(f, encoding="utf-8-sig", newline="") as fh:
                rd = csv.DictReader(fh)
                header = rd.fieldnames or []
                for field in entry["fields"]:
                    for col in _field_cols(field):
                        if col not in header:
                            raise ScanUnknown(f"source {label}: column '{col}' not found in {os.path.basename(f)}")
                for row in rd:
                    for field in entry["fields"]:
                        out.append(_join([row.get(c) for c in _field_cols(field)]))
        except ScanUnknown:
            raise
        except (OSError, csv.Error, UnicodeError) as e:
            raise ScanUnknown(f"source {label}: unreadable ({type(e).__name__})")
    return out


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _load_sqlite(entry, full, label):
    table = entry.get("table")
    if not isinstance(table, str) or not _IDENT.match(table):
        raise ScanUnknown(f"source {label}: 'table' missing or not a plain identifier")
    try:
        con = sqlite3.connect(Path(full).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            cols = [r[1] for r in con.execute(f'pragma table_info("{table}")')]
            if not cols:
                raise ScanUnknown(f"source {label}: table '{table}' not found")
            for field in entry["fields"]:
                for col in _field_cols(field):
                    if col not in cols:
                        raise ScanUnknown(f"source {label}: column '{col}' not found in table '{table}'")
            out = []
            for field in entry["fields"]:
                names = _field_cols(field)
                sel = ", ".join('"' + c.replace('"', '""') + '"' for c in names)
                for row in con.execute(f'select {sel} from "{table}"'):
                    out.append(_join(list(row)) if len(names) > 1 else (row[0] if isinstance(row[0], str) else ""))
            return out
        finally:
            con.close()
    except ScanUnknown:
        raise
    except sqlite3.Error as e:
        raise ScanUnknown(f"source {label}: database unreadable ({type(e).__name__})")


_STEP = re.compile(r"\[\]|[^.\[\]]+")


def _json_field_values(data, field, label):
    spec = {"path": field} if isinstance(field, str) else dict(field)
    path = spec.get("path")
    if not isinstance(path, str) or not _STEP.findall(path):
        raise ScanUnknown(f"source {label}: json field without a usable 'path'")
    steps = _STEP.findall(path)
    joins = spec.get("join")
    if joins is not None and (not isinstance(joins, list) or not joins):
        raise ScanUnknown(f"source {label}: field '{path}': 'join' must be a non-empty list of keys")
    if (steps[0] == "[]" and not isinstance(data, list)) or (steps[0] != "[]" and not isinstance(data, dict)):
        raise ScanUnknown(f"source {label}: field '{path}': the data does not have this structure")
    tried, hit = [0] * len(steps), [0] * len(steps)
    leaves = []

    def rec(node, i):
        if i == len(steps):
            leaves.append(node)
            return
        s = steps[i]
        if s == "[]":
            if isinstance(node, list):
                for x in node:
                    rec(x, i + 1)
        elif isinstance(node, dict):
            tried[i] += 1
            if s in node:
                hit[i] += 1
                rec(node[s], i + 1)

    rec(data, 0)
    for i, s in enumerate(steps):
        if s != "[]" and tried[i] and not hit[i]:
            raise ScanUnknown(f"source {label}: field '{path}': key '{s}' not found")
    items = []
    for leaf in leaves:
        items.extend(leaf if isinstance(leaf, list) else [leaf])
    out = []
    if joins:
        seen, present = 0, {k: 0 for k in joins}
        for it in items:
            if isinstance(it, dict):
                seen += 1
                for k in joins:
                    present[k] += k in it
                out.append(_join([it.get(k) for k in joins]))
        if seen:
            for k in joins:
                if not present[k]:
                    raise ScanUnknown(f"source {label}: field '{path}': join key '{k}' not found")
    else:
        out = [it for it in items if isinstance(it, str)]
    return out


def _load_json(entry, full, label):
    try:
        with open(full, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError, UnicodeError) as e:
        raise ScanUnknown(f"source {label}: unreadable or not valid JSON ({type(e).__name__})")
    out = []
    for field in entry["fields"]:
        out.extend(_json_field_values(data, field, label))
    return out


_LOADERS = {"csv": _load_csv, "sqlite": _load_sqlite, "json": _load_json}


def read_config(path):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            cfg = json.load(fh)
    except FileNotFoundError:
        raise ScanUnknown("config missing")
    except (OSError, ValueError, UnicodeError) as e:
        raise ScanUnknown(f"config unreadable or not valid JSON ({type(e).__name__})")
    sources = cfg.get("sources") if isinstance(cfg, dict) else None
    if not isinstance(sources, list) or not sources:
        raise ScanUnknown("config has no 'sources' list")
    for i, e in enumerate(sources):
        if not isinstance(e, dict):
            raise ScanUnknown(f"config entry {i}: not an object")
        for k in ("path", "kind", "fields"):
            if k not in e:
                raise ScanUnknown(f"config entry {i}: missing '{k}'")
        if e["kind"] not in _LOADERS:
            raise ScanUnknown(f"config entry {i}: kind must be csv, json or sqlite")
        if not isinstance(e["path"], str) or not isinstance(e["fields"], list) or not e["fields"]:
            raise ScanUnknown(f"config entry {i}: 'path' must be text and 'fields' a non-empty list")
    return sources


class Names:
    def __init__(self):
        self.usable = {}            # normalised full name -> True
        self.per_source = {}        # config path -> count of usable names it contributed (distinct within the source)
        self.short = set()          # normalised values of fewer than 2 tokens (never printed)
        self.stoplisted = set()     # normalised values made only of stoplist words (never printed)


def load_names(sources, root):
    names = Names()
    for i, entry in enumerate(sources):
        label = entry["path"]
        full = label if os.path.isabs(label) else os.path.join(root, label)
        if not os.path.exists(full):
            raise ScanUnknown(f"source missing: {label}")
        mine = set()
        for raw in _LOADERS[entry["kind"]](entry, full, label):
            n = norm_name(raw) if isinstance(raw, str) else ""
            if not n:
                continue
            words = re.findall(r"\w+", n)
            if len(n.split(" ")) < 2 or not words:
                names.short.add(n)
            elif all(w in STOPLIST for w in words):
                names.stoplisted.add(n)
            else:
                mine.add(n)
        names.per_source[label] = names.per_source.get(label, 0) + len(mine)
        for n in mine:
            names.usable[n] = True
    if not names.usable:
        raise ScanUnknown("zero usable names loaded in total")
    return names


class Matcher:
    """Whole-word, case-insensitive matching of many names, with a word index so one line only tries a few of them."""

    def __init__(self, names):
        self.index = {}
        for n in names:
            words = re.findall(r"\w+", n)
            key = max(words, key=len)
            pat = re.escape(n)
            if re.match(r"\w", n[0]):
                pat = r"(?<!\w)" + pat
            if re.match(r"\w", n[-1]):
                pat = pat + r"(?!\w)"
            self.index.setdefault(key, []).append(re.compile(pat))

    def search(self, text):
        n = norm_name(text)
        if not n:
            return False
        for w in set(re.findall(r"\w+", n)):
            for rx in self.index.get(w, ()):
                if rx.search(n):
                    return True
        return False


# --------------------------------------------------------------------------- tiers 2 and 3

COMMON = frozenset("""
a an the this that these those there here when where what which who whom whose how why if then else for and but or nor so
yet not no note see use run add set get all any one two three each every only also after before during never always do does
did is are was were be been being has have had will would can could should may might must with without of in on at to from by
as it its we you he she they i my our your his her their them us me please yes none null true false
owner owners owned founder founders proprietor proprietors co co-owner cofounder
business shop shops barber barbers barbershop barbershops cuts cut hair salon studio lead leads name names first last full
title email phone address website page about contact team staff manager director president ceo cto owner's company corp inc
llc group services service customer customers client clients city state county street avenue road drive lane boulevard
north south east west carolina georgia tennessee texas florida virginia
january february march april may june july august september october november december
monday tuesday wednesday thursday friday saturday sunday
brave gemini haiku sonnet opus claude anthropic google langgraph langchain python windows powershell github git upwork
linkedin instagram facebook yelp booksy bbb tiktok clay hubspot sqlite json csv api url http https
phase stage step test tests error warning info debug fixed built done todo scan scanner tier pass stop unknown allow
verified ground truth holdout dev set data file files folder path line lines output input config source sources
""".split())

_CAP = re.compile(r"\b[A-Z][a-z]+\b")
_KEYWORD = re.compile(r"\b(?:owner|owners|owned|founder|founders|proprietor|proprietors)\b", re.I)

_PHONE = re.compile(r"(?<![\w.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?!\w)")
_ADDRESS = re.compile(
    r"\b\d{1,6}\s+(?:[NSEW]\.?\s+|North\s+|South\s+|East\s+|West\s+)?(?:[A-Z][A-Za-z.'-]*\s+){1,3}"
    r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Ln|Lane|Way|Pkwy|Parkway|Ct|Court|Hwy|Highway|Pl|Place"
    r"|Cir|Circle|Trl|Trail|Ter|Terrace)\b")
_EMAIL = re.compile(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")


def tier2(text):
    kws = [m.span() for m in _KEYWORD.finditer(text)]
    if not kws:
        return False
    caps = [m for m in _CAP.finditer(text)]
    for a, b in zip(caps, caps[1:]):
        if not re.fullmatch(r"[ \t]+", text[a.end():b.start()]):
            continue
        if a.group().lower() in COMMON or b.group().lower() in COMMON:
            continue
        for ks, ke in kws:
            if max(0, a.start() - ke, ks - b.end()) <= 40:
                return True
    return False


def _email_is_skipped(local, domain):
    local, domain = local.lower(), domain.lower()
    if re.search(r"no-?reply|do-?not-?reply", local) or local == "git":
        return True
    labels = domain.split(".")
    return ("example" in labels or labels[-1] in ("test", "invalid", "localhost", "example", "local")
            or domain.endswith("noreply.github.com"))


def tier3_kinds(text):
    kinds = []
    if _PHONE.search(text):
        kinds.append("phone")
    if _ADDRESS.search(text):
        kinds.append("address")
    if any(not _email_is_skipped(m.group(1), m.group(2)) for m in _EMAIL.finditer(text)):
        kinds.append("email")
    return kinds


# --------------------------------------------------------------------------- scanning

class Scanner:
    def __init__(self, matcher, allow):
        self.matcher, self.allow = matcher, allow
        self.findings = []          # (tier, path, lineno, where, kind)
        self.counts = {1: 0, 2: 0, 3: 0}
        self.allowed = self.files = self.files_skipped = self.commits = 0

    def line(self, path, lineno, text, where=""):
        if not text.strip():
            return
        hits = []
        if self.matcher.search(text):
            hits.append((1, ""))
        if tier2(text):
            hits.append((2, ""))
        hits.extend((3, k) for k in tier3_kinds(text))
        if not hits:
            return
        if self.allow and line_hash(path, text) in self.allow:
            self.allowed += 1
            return
        for tier, kind in hits:
            self.counts[tier] += 1
            self.findings.append((tier, path, lineno, where, kind))

    def text(self, path, text, where=""):
        for i, ln in enumerate(text.split("\n"), 1):
            self.line(path, i, ln, where)


def git(root, *args, input_bytes=None):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    try:
        p = subprocess.run(["git", "-C", root, "-c", "core.quotepath=off", *args], input=input_bytes,
                           capture_output=True, env=env)
    except OSError:
        raise ScanUnknown("git could not be run")
    if p.returncode != 0:
        raise ScanUnknown(f"git {args[0]} failed (exit {p.returncode})")
    return p.stdout


def git_ok(root, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    try:
        return subprocess.run(["git", "-C", root, *args], capture_output=True, env=env).returncode == 0
    except OSError:
        raise ScanUnknown("git could not be run")


def scan_index(root, sc):
    """The tracked tree as the index holds it (staged changes included)."""
    entries = []
    for rec in git(root, "ls-files", "-s", "-z").split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        mode, sha = meta.split()[0], meta.split()[1]
        if mode == b"160000":
            continue
        entries.append((path.decode("utf-8", "replace"), sha))
    if not entries:
        return
    out = git(root, "cat-file", "--batch", input_bytes=b"".join(sha + b"\n" for _, sha in entries))
    pos = 0
    for path, sha in entries:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        if len(header) != 3:
            raise ScanUnknown("git cat-file could not read a tracked blob")
        size = int(header[2])
        body = out[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
        if size > MAX_FILE_BYTES or b"\0" in body[:8000]:
            sc.files_skipped += 1
            continue
        sc.files += 1
        sc.text(path, body.decode("utf-8", "replace"))


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _scan_diff(diff, sc, where):
    path, lineno, in_hunk = None, 0, False
    for ln in diff.split("\n"):
        if not in_hunk:
            if ln.startswith("diff --git"):
                path = None
            elif ln.startswith("+++ "):
                p = ln[4:].rstrip("\t").strip('"')
                path = p[2:] if p.startswith("b/") else None
            elif ln.startswith("@@"):
                m = _HUNK.match(ln)
                if m:
                    lineno, in_hunk = int(m.group(1)), True
            continue
        if ln.startswith("diff --git"):
            in_hunk, path = False, None
        elif ln.startswith("@@"):
            m = _HUNK.match(ln)
            if m:
                lineno = int(m.group(1))
        elif ln.startswith("+"):
            if path is not None:
                sc.line(path, lineno, ln[1:], where)
            lineno += 1


def scan_commits(root, revargs, sc, seen):
    """Added lines and messages of the commits `git log` lists for revargs (each commit once per run)."""
    raw = git(root, "log", "-p", "--unified=0", "--no-color", "--no-ext-diff", "--no-textconv",
              "--format=%x01%H%x02%B%x03", *revargs, "--").decode("utf-8", "replace")
    records = []
    for chunk in raw.split("\x01")[1:]:
        m = re.match(r"([0-9a-f]{40,64})\x02", chunk)
        if m and "\x03" in chunk:
            records.append([m.group(1), chunk[m.end():]])
        elif records:
            records[-1][1] += "\x01" + chunk
    for sha, body in records:
        if sha in seen:
            continue
        seen.add(sha)
        sc.commits += 1
        msg, _, diff = body.partition("\x03")
        sc.text(f"COMMIT_MSG@{sha[:7]}", msg)
        _scan_diff(diff, sc, f"commit {sha[:7]}")


def scan_tag_message(root, sha, label, sc):
    for _ in range(5):                      # an annotated tag may point at another tag
        data = git(root, "cat-file", "tag", sha).decode("utf-8", "replace")
        head, _, body = data.partition("\n\n")
        sc.text(f"TAG_MSG@{label}", body)
        m = re.search(r"^object ([0-9a-f]{40})\ntype (\w+)", head, re.M)
        if not (m and m.group(2) == "tag"):
            return
        sha = m.group(1)


def run_manual(root, sc):
    seen = set()
    if git_ok(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}"):
        if git_ok(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}"):
            revargs = ["refs/remotes/origin/main..HEAD"]
        else:
            revargs = ["HEAD", "--not", "--remotes"]
        scan_commits(root, revargs, sc, seen)
    refs = git(root, "for-each-ref", "--format=%(objecttype) %(objectname) %(refname)", "refs/tags").decode("utf-8", "replace")
    for ln in refs.splitlines():
        otype, sha, ref = ln.split(" ", 2)
        if otype == "tag":
            scan_tag_message(root, sha, ref.replace("refs/tags/", "", 1), sc)


def run_pre_push(root, sc, stdin_text):
    refs = []
    for ln in stdin_text.splitlines():
        if not ln.strip():
            continue
        parts = ln.split()
        if len(parts) != 4 or not all(re.fullmatch(r"[0-9a-fA-F]{40,64}|\(delete\)", p) or i in (0, 2)
                                      for i, p in enumerate(parts)):
            raise ScanUnknown("malformed pre-push input line")
        refs.append(parts)
    seen = set()
    for lref, lsha, rref, rsha in refs:
        if set(lsha) == {"0"}:
            continue                                        # deleting a ref pushes no content
        otype = git(root, "cat-file", "-t", lsha).decode().strip()
        if otype == "tag":
            scan_tag_message(root, lsha, lref.replace("refs/tags/", "", 1) or lsha[:7], sc)
            if not git_ok(root, "rev-parse", "--verify", "--quiet", lsha + "^{commit}"):
                continue
            tip = lsha + "^{commit}"
        elif otype == "commit":
            tip = lsha
        else:
            continue
        if set(rsha) == {"0"} or not git_ok(root, "cat-file", "-e", rsha):
            revargs = [tip, "--not", "--remotes"]
        else:
            revargs = [f"{rsha}..{tip}"]
        scan_commits(root, revargs, sc, seen)


# --------------------------------------------------------------------------- allowlist

def read_allow(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return {ln.strip().lower() for ln in fh if re.fullmatch(r"[0-9a-fA-F]{64}", ln.strip())}
    except FileNotFoundError:
        return set()
    except (OSError, UnicodeError):
        raise ScanUnknown("allowlist unreadable")


def add_allow(path, file_path, line):
    h = line_hash(file_path, line)
    existing = read_allow(path)
    if h not in existing:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        need_nl = False
        if os.path.exists(path) and os.path.getsize(path) > 0:
            with open(path, "rb") as fh:
                need_nl = not fh.read().endswith(b"\n")
        with open(path, "ab") as fh:
            fh.write((b"\n" if need_nl else b"") + h.encode("ascii") + b"\n")
        existing.add(h)
    return len(existing)


# --------------------------------------------------------------------------- main

def summary(names, sc, verdict):
    per = ", ".join(f"{k}: {v}" for k, v in names.per_source.items()) if names else "none"
    short = len(names.short) if names else 0
    stop = len(names.stoplisted) if names else 0
    return (f"name_scan: names loaded {{{per}}}; short names skipped {short}; stoplist names skipped {stop}; "
            f"files scanned {sc.files} (binary/large skipped {sc.files_skipped}); commits scanned {sc.commits}; "
            f"tier1 {sc.counts[1]} tier2 {sc.counts[2]} tier3 {sc.counts[3]} (allowlisted {sc.allowed}); verdict {verdict}")


def report(sc):
    listed = {2: 0, 3: 0}
    for tier, path, lineno, where, kind in sc.findings:
        if tier in listed:
            listed[tier] += 1
            if listed[tier] > PRINT_CAP:
                continue
        safe_print(f"TIER{tier} {path}:{lineno}" + (f" [{where}]" if where else "") + (f" ({kind})" if kind else ""))
    for t in (2, 3):
        if listed[t] > PRINT_CAP:
            safe_print(f"... {listed[t] - PRINT_CAP} more tier {t} findings not listed")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scan for owner and business names before a push (never prints matched text).")
    ap.add_argument("--pre-push", nargs=2, metavar=("REMOTE", "URL"), help="pre-push hook mode: reads git's ref lines on stdin")
    ap.add_argument("--allow", nargs=2, metavar=("PATH", "LINE"), help="append the allowlist hash of this path and line")
    ap.add_argument("--repo", default=ROOT, help="repo to scan (default: the repo this script is in)")
    ap.add_argument("--config", default=None, help="name sources file (default: <repo>/data/e2e/name_sources.json)")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.repo)
    allow_path = os.path.join(root, ALLOW_REL)

    if args.allow:
        total = add_allow(allow_path, args.allow[0], args.allow[1])
        print(f"allowlist: hash added or already present ({total} entries)")
        return EXIT_PASS

    sc = Scanner(None, set())
    names = None
    try:
        names = load_names(read_config(args.config or os.path.join(root, CONFIG_REL)), root)
        sc = Scanner(Matcher(names.usable), read_allow(allow_path))
        scan_index(root, sc)
        if args.pre_push:
            run_pre_push(root, sc, sys.stdin.read())
        else:
            run_manual(root, sc)
    except ScanUnknown as e:
        report(sc)
        safe_print(f"UNKNOWN: {e}")
        safe_print(summary(names, sc, "STOP" if sc.counts[1] else "UNKNOWN"))
        return EXIT_STOP if sc.counts[1] else EXIT_UNKNOWN
    report(sc)
    verdict = "STOP" if sc.counts[1] else "PASS"
    safe_print(summary(names, sc, verdict))
    return EXIT_STOP if sc.counts[1] else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
