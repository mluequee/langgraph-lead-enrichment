"""Where the data files live. The repo root is the parent of src/, whatever folder a command is run from.
(setup_database.py, intake.py and the debug log still use paths relative to the folder you run from, as before.)"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "leads.db")
EXPORT_PATH = os.path.join(ROOT, "enriched_leads.csv")
BATCH_STATS_PATH = os.path.join(ROOT, "batch_stats.csv")


TRACING_SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")


def disable_tracing():
    """Turn LangSmith tracing off for this process: a trace would store prompts, and so Brave text, elsewhere (C24).

    The entry points call it before the keys are loaded and before graph is imported: load_env never overwrites a
    variable that is set, and langsmith remembers the first value it reads. Environment variables and not
    tracing_context, because run.py works in threads that do not inherit the context."""
    for name in TRACING_SWITCHES:
        os.environ[name] = "false"


def load_env(root=ROOT):
    """Load API keys into the environment before anything reads them. Returns the file used, or None.

    The first file that exists wins: $LANGGRAPH_ENV_FILE, then <repo>/.env (the README's `cp .env.example .env`),
    then ~/.secrets/langgraph.env (the author's machine). Keys already set in the environment are never
    overwritten, and no value is ever printed.
    """
    from dotenv import load_dotenv
    candidates = [os.environ.get("LANGGRAPH_ENV_FILE", ""), os.path.join(root, ".env"),
                  os.path.join(os.path.expanduser("~"), ".secrets", "langgraph.env")]
    for path in candidates:
        if path and os.path.isfile(path):
            load_dotenv(path, override=False)
            return path
    return None


# --- Stage F: a per-dataset data folder -----------------------------------------------------------
# `--data-dir` (setup_database.py, run.py) puts the database, export, batch stats, skipped-leads file and
# debug log in ONE folder, so a second city can never touch the Charlotte files above. Without the
# argument nothing changes: every path is the root path it always was.
DATA_ROOT_NAME = "data"          # the only place a data folder may live (gitignored by `data/`)


def resolve_data_dir(data_dir, root=ROOT):
    """Absolute path of a dataset folder, which must sit inside <root>/data/ (never the root itself).

    Raises ValueError for anything else: the repo root, a sibling folder, a path that climbs out with '..'.
    A relative path is read from the folder the command runs in, as every other relative path here is."""
    base = os.path.realpath(os.path.join(root, DATA_ROOT_NAME))
    path = os.path.realpath(os.path.abspath(data_dir))
    if path == base or not path.startswith(base + os.sep):
        raise ValueError(f"--data-dir must be a folder inside {base} (got {path}); "
                         f"that keeps it gitignored and away from the Charlotte files")
    return path


def data_paths(data_dir=None, root=ROOT):
    """The five data files as a dict: db, export, batch_stats, skipped, log.

    data_dir=None gives the repo-root files the pipeline has always used. The debug log of the root
    layout is graph.py's own relative 'langgraph_debug.log' (the current folder), so it is reported as
    that name; run.py redirects it only when a data folder is given."""
    if data_dir is None:
        return {"db": DB_PATH, "export": EXPORT_PATH, "batch_stats": BATCH_STATS_PATH,
                "skipped": "skipped_leads.csv", "log": "langgraph_debug.log"}
    d = resolve_data_dir(data_dir, root)
    return {"db": os.path.join(d, "leads.db"), "export": os.path.join(d, "enriched_leads.csv"),
            "batch_stats": os.path.join(d, "batch_stats.csv"), "skipped": os.path.join(d, "skipped_leads.csv"),
            "log": os.path.join(d, "langgraph_debug.log")}
