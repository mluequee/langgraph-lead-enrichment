"""Frozen Get Persons check for the end-to-end build (protocol eval/E2E_PROTOCOL.md section 9, decision D8).

    python eval/e2e_frozen_check.py                 # the working tree
    python eval/e2e_frozen_check.py --at <ref>      # a committed tree (a tag or commit) instead

The rule: src/graph.py, src/reconcile.py, src/gemini_path.py and src/evidence.py are byte-identical to stage-e-done,
and src/intake.py to e2e-protocol. "Byte-identical" means the same git blob id, so a CRLF checkout of an unchanged
file passes (git hash-object applies the same autocrlf conversion as git add) and any edit fails.

How it decides, all against ids pinned below in full:
  1. Each tag: `git rev-parse --verify "<tag>^{commit}"` must equal the pinned commit. ^{commit} peels an annotated
     tag (e2e-protocol is annotated: the bare tag names the tag object, not the commit). Moved tag: FAIL.
     Missing tag: UNKNOWN.
  2. Each expected blob: `git rev-parse <pinned commit>:<path>` must equal the pinned blob. It is read from the
     pinned commit, not the tag, so a moved tag cannot change what is expected.
  3. Each current blob: `git hash-object <path>` on the working file (default), or `git rev-parse <ref>:<path>`
     with --at. It must equal the pinned blob. A missing file: FAIL.
  4. No line-ending or filter attribute (text, eol, crlf, filter, ident, working-tree-encoding) may be set on the
     five paths (`git check-attr`; with --at, read from that ref with --source). Set: FAIL.
Status: FAIL if any check fails, else UNKNOWN if any could not be made, else PASS. Exit 0 PASS, 1 FAIL, 2 UNKNOWN
(also 2 for a usage error). Output: paths and short ids only. Standard library plus git; no network, no keys, no
pipeline import.

eval/frozen_check.py is a different check and stays untouched: it covers the Atlanta holdout protocol only
(eval/HOLDOUT_PROTOCOL.md: graph/reconcile/gemini_path/evidence vs stage-e-done, intake.py allowed added denylist
entries). This file is the check for the end-to-end protocol.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

BASES = {"stage-e-done": "b140b7371ac3a684715cb7a2096c25d69aad6caf",
         "e2e-protocol": "ac52af5354b9d00b771d4bb1427f19b7027d0ba5"}
BLOBS = {"src/graph.py":       ("stage-e-done", "7d2ce9f88a5ceaa7c116afbde0df5af5f5f2212c"),
         "src/reconcile.py":   ("stage-e-done", "737086bf32418d7e6a6df50df11a714c6470de74"),
         "src/gemini_path.py": ("stage-e-done", "668f6d89873e1c450582ef63e8fd84925318a8a5"),
         "src/evidence.py":    ("stage-e-done", "7ec23bf2c37750441e5cfdcd4d3c4e4737c780ff"),
         "src/intake.py":      ("e2e-protocol", "aacd60a654a439eba376ebce96096b85d1a94ac2")}

CONVERSION_ATTRS = ("text", "eol", "crlf", "filter", "ident", "working-tree-encoding")


def _short(oid):
    return (oid or "none")[:10]


def _git(repo, *args):
    """(returncode, stdout stripped). Returncode None if git could not run."""
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=60)
    except Exception:
        return None, ""
    return r.returncode, r.stdout.strip()


def check(repo=ROOT, at=None, bases=BASES, blobs=BLOBS):
    """Returns (status, lines): status PASS, FAIL or UNKNOWN; lines are the report (paths and short ids only)."""
    fails, unknowns, lines = [], [], []

    code, _ = _git(repo, "rev-parse", "--git-dir")
    if code != 0:
        return "UNKNOWN", [f"not a git repository or git not available: {repo}"]

    for tag, pinned in bases.items():
        code, got = _git(repo, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}")
        if code != 0 or not got:
            unknowns.append(f"tag {tag}: missing (pinned {_short(pinned)})")
        elif got != pinned:
            fails.append(f"tag {tag}: moved to {_short(got)} (pinned {_short(pinned)})")
        else:
            lines.append(f"ok   tag {tag} -> {_short(pinned)}")

    if at is not None:
        code, _ = _git(repo, "rev-parse", "--verify", "--quiet", f"{at}^{{commit}}")
        if code != 0:
            unknowns.append(f"--at {at}: not a commit in this repository")
            at_ok = False
        else:
            at_ok = True

    for path, (base, pinned_blob) in blobs.items():
        code, expected = _git(repo, "rev-parse", "--verify", "--quiet", f"{bases[base]}:{path}")
        if code != 0 or not expected:
            unknowns.append(f"{path}: cannot read it from pinned commit {_short(bases[base])} ({base})")
            continue
        if expected != pinned_blob:
            fails.append(f"{path}: pinned commit holds {_short(expected)}, pinned blob is {_short(pinned_blob)}")
            continue
        if at is None:
            if not os.path.isfile(os.path.join(repo, path)):
                fails.append(f"{path}: missing from the working tree")
                continue
            code, current = _git(repo, "hash-object", "--", path)
            if code != 0 or not current:
                unknowns.append(f"{path}: git hash-object failed")
                continue
        else:
            if not at_ok:
                continue
            code, current = _git(repo, "rev-parse", "--verify", "--quiet", f"{at}:{path}")
            if code != 0 or not current:
                fails.append(f"{path}: missing from {at}")
                continue
        if current != pinned_blob:
            fails.append(f"{path}: {_short(current)} differs from {base} {_short(pinned_blob)}")
        else:
            lines.append(f"ok   {path} = {base} {_short(pinned_blob)}")

    if at is None or at_ok:
        src = ["--source", at] if at is not None else []
        code, out = _git(repo, "check-attr", *src, *CONVERSION_ATTRS, "--", *blobs)
        if code != 0:
            unknowns.append("git check-attr failed")
        else:
            for row in out.splitlines():
                # "<path>: <attr>: <value>"
                parts = row.rsplit(": ", 2)
                if len(parts) == 3 and parts[2] != "unspecified":
                    fails.append(f"{parts[0]}: attribute {parts[1]}={parts[2]} (line-ending or filter attributes "
                                 f"are not allowed on frozen files)")

    status = "FAIL" if fails else ("UNKNOWN" if unknowns else "PASS")
    return status, [f"FAIL {x}" for x in fails] + [f"???? {x}" for x in unknowns] + lines


def main(argv=None):
    argv = list(argv or [])
    at = None
    if argv:
        if len(argv) != 2 or argv[0] != "--at":
            print("usage: python eval/e2e_frozen_check.py [--at <tag or commit>]")
            return 2
        at = argv[1]
    status, lines = check(at=at)
    print(f"checking {at} (committed tree)" if at else "checking the working tree")
    for line in lines:
        print("  " + line)
    print(f"e2e frozen check: {status}")
    return {"PASS": 0, "FAIL": 1}.get(status, 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
