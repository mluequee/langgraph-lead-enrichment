"""Install the pre-push hook that runs eval/name_scan.py (fail closed).

    python eval\\install_pre_push_hook.py [--force] [--repo DIR]

Writes the hook (resolved with `git rev-parse --git-path hooks/pre-push`, normally .git/hooks/pre-push) as a tiny sh
script with LF line endings only (written as bytes: this machine has core.autocrlf=true and a CRLF hook breaks sh).
The hook body is exactly:

    #!/bin/sh
    exec "$(git rev-parse --show-toplevel)/venv/Scripts/python.exe" "$(git rev-parse --show-toplevel)/eval/name_scan.py" --pre-push "$@"

`exec` keeps git's pre-push stdin attached to the scanner. If the venv python (or the scanner) is missing, the exec fails
and git aborts the push: the hook blocks, it never skips.

Refuses to overwrite an existing pre-push hook that differs unless --force. Prints the path written and nothing else.

BYPASS: `git push --no-verify` skips this hook. The project rule is that a STOP or UNKNOWN verdict means no push until it
is cleared (fix the content, or allowlist a reviewed false positive with `python eval\\name_scan.py --allow <path> <line>`),
so never use --no-verify on a STOP or UNKNOWN.
"""
import argparse
import os
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

HOOK_BODY = (
    '#!/bin/sh\n'
    'exec "$(git rev-parse --show-toplevel)/venv/Scripts/python.exe" '
    '"$(git rev-parse --show-toplevel)/eval/name_scan.py" --pre-push "$@"\n'
).encode("ascii")


def hook_path(repo):
    p = subprocess.run(["git", "-C", repo, "rev-parse", "--git-path", "hooks/pre-push"], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("not a git repository: " + repo)
    out = p.stdout.strip()
    return out if os.path.isabs(out) else os.path.join(repo, out)


def install(repo, force=False):
    path = os.path.abspath(hook_path(repo))
    if os.path.exists(path):
        with open(path, "rb") as fh:
            current = fh.read()
        if current != HOOK_BODY and not force:
            raise SystemExit("a different pre-push hook already exists; not overwritten (use --force): " + path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:                 # bytes: LF only, whatever core.autocrlf says
        fh.write(HOOK_BODY)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install the name-scan pre-push hook.")
    ap.add_argument("--force", action="store_true", help="overwrite a different existing pre-push hook")
    ap.add_argument("--repo", default=ROOT, help="repo to install into (default: the repo this script is in)")
    args = ap.parse_args(argv)
    print(install(os.path.abspath(args.repo), args.force))
    return 0


if __name__ == "__main__":
    sys.exit(main())
