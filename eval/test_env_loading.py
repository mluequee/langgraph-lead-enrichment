"""Offline test of src/paths.load_env(): which keys file is used, and that set keys are never overwritten.

    python eval/test_env_loading.py

No network, no real keys: every file here is a temporary file with dummy values.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import paths  # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


KEYS = ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY", "LANGGRAPH_ENV_FILE", "HOME", "USERPROFILE")
saved = {k: os.environ.get(k) for k in KEYS}


def reset(home):
    for k in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "GEMINI_API_KEY", "LANGGRAPH_ENV_FILE"):
        os.environ.pop(k, None)
    os.environ["HOME"] = os.environ["USERPROFILE"] = home       # expanduser("~") on Linux and on Windows


def write(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)


try:
    with tempfile.TemporaryDirectory() as t:
        repo, home = os.path.join(t, "repo"), os.path.join(t, "home")
        os.makedirs(repo); os.makedirs(home)
        secrets = os.path.join(home, ".secrets", "langgraph.env")
        other = os.path.join(t, "elsewhere.env")

        reset(home)
        check("no keys file anywhere: returns None and sets nothing",
              paths.load_env(repo) is None and "ANTHROPIC_API_KEY" not in os.environ)

        write(os.path.join(repo, ".env"), "ANTHROPIC_API_KEY=from-repo-env\nBRAVE_API_KEY=b1\n")
        reset(home)
        used = paths.load_env(repo)
        check("the README setup works: <repo>/.env is loaded",
              used == os.path.join(repo, ".env") and os.environ.get("ANTHROPIC_API_KEY") == "from-repo-env")

        write(secrets, "ANTHROPIC_API_KEY=from-secrets\n")
        reset(home)
        check("<repo>/.env wins over ~/.secrets/langgraph.env",
              paths.load_env(repo) == os.path.join(repo, ".env") and os.environ["ANTHROPIC_API_KEY"] == "from-repo-env")

        os.remove(os.path.join(repo, ".env"))
        reset(home)
        check("without <repo>/.env, ~/.secrets/langgraph.env is used (the author's machine)",
              paths.load_env(repo) == secrets and os.environ["ANTHROPIC_API_KEY"] == "from-secrets")

        write(other, "ANTHROPIC_API_KEY=from-env-var-file\n")
        reset(home)
        os.environ["LANGGRAPH_ENV_FILE"] = other
        check("$LANGGRAPH_ENV_FILE wins over everything",
              paths.load_env(repo) == other and os.environ["ANTHROPIC_API_KEY"] == "from-env-var-file")

        reset(home)
        os.environ["LANGGRAPH_ENV_FILE"] = os.path.join(t, "missing.env")
        check("a $LANGGRAPH_ENV_FILE that does not exist falls through to the next file",
              paths.load_env(repo) == secrets)

        reset(home)
        os.environ["ANTHROPIC_API_KEY"] = "already-set"
        paths.load_env(repo)
        check("a key already in the environment is never overwritten", os.environ["ANTHROPIC_API_KEY"] == "already-set")
finally:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

print("\nEnv-loading tests passed." if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
