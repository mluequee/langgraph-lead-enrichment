"""Shared pieces of the phase 2 part 5A Charlotte dev sample tooling (protocol sections 2.1, 3, 4.2, 4.3, 5 and 11;
Appendices A and B). No network: the one DuckDB read goes through source_overture.offline_connection(). Nothing here
prints anything.

- Seeds and k (section 4.3, 4.2): CHARLOTTE_SEED, NASHVILLE_SEED, SAMPLE_K.
- draw(): section 4.2 step 3 and 4, word for word.
- literal_frame_keys(): the protocol-literal Charlotte frame (sections 2.1 and 3) rebuilt from the on-disk NC/SC pull,
  the one copy of that rule (G2). e2e_validate_frame and e2e_draw both import it; the hash is e2e_db.frame_sha256.
- require_ignored(): every script that writes under data/ calls it first (git check-ignore; refuses otherwise).
- REASON_CODES: Appendix A's codes.

The NC/SC pull (eval/overture_coverage.py pull) stores Overture's nested fields flattened: names.primary AS
name_primary, taxonomy.primary AS taxonomy_primary, and the addresses list as it is. Those are the column names read
here; addresses[1].locality is the protocol's own expression (DuckDB lists are 1-based).
"""
import hashlib
import json
import os
import random
import sqlite3
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import e2e_db                                     # noqa: E402
import source_areas                               # noqa: E402
import source_overture                            # noqa: E402
from holdout_common import file_sha256            # noqa: E402,F401  (re-exported: the one file hash)

CHARLOTTE_SEED = 20261212           # protocol section 4.3
NASHVILLE_SEED = 20261211           # protocol section 4.3
SAMPLE_K = 45                       # protocol sections 2.1 (D7) and 4.2

CHARLOTTE_AREA = "charlotte_dev"
CHARLOTTE_LOCALITY = "charlotte"    # section 2.1: addresses[1].locality = Charlotte, case-insensitive
DEFAULT_PARQUET = os.path.join(ROOT, "data", "overture", "nc_sc_places.parquet")   # section 2.1: the pull on disk

# Appendix A. The first five are the failing tests' codes; UNSURE goes with the test that could not be decided.
REASON_CODES = ["NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING", "DUPLICATE_ADDRESS", "UNSURE"]
FAIL_CODES = REASON_CODES[:5]
UNSURE = "UNSURE"

# The labeling worksheet (protocol section 5, L1 and L2 only). Source columns first, then the hand columns.
SOURCE_COLUMNS = ["lead_key", "name", "address", "phone", "website", "socials"]
HAND_COLUMNS = ["L1 operating", "L1 evidence type", "L2 qualified", "L2 reason code", "L2 undecided test", "notes"]
WORKSHEET_COLUMNS = SOURCE_COLUMNS + HAND_COLUMNS
L1_VALUES = ["yes", "no", "unsure"]
L2_QUALIFIED, L2_NOT_QUALIFIED, L2_UNSURE = "qualified", "not qualified", "unsure"
L2_VALUES = [L2_QUALIFIED, L2_NOT_QUALIFIED, L2_UNSURE]
LABEL_SHEET = "Label"
NO_STORED_NAME = "no stored name"

SAMPLE_FILE = "sample.json"
WORKSHEET_FILE = "worksheet.xlsx"
FREEZE_FILE = "FREEZE.txt"

# Section 2.1 and 3, literal. coalesce() makes a NULL name, taxonomy or locality an empty string, so a NULL never
# decides a row by SQL three-valued logic: a NULL name cannot match the name test, a NULL taxonomy cannot match the
# taxonomy test, and each test is still decided on its own (a barber taxonomy with a NULL name is kept). A NULL or
# empty addresses list, or a NULL locality, is not Charlotte. No region filter (Appendix B10: locality only).
LITERAL_FRAME_SQL = (
    "SELECT id FROM read_parquet($parquet)\n"
    "WHERE (coalesce(taxonomy_primary, '') = 'barber' OR coalesce(name_primary, '') ILIKE '%barber%')\n"
    "  AND lower(coalesce(addresses[1].locality, '')) = $locality")


class FrameError(ValueError):
    """The literal frame cannot be built (a kept row has no id)."""


def draw(keys, seed, k):
    """Section 4.2: sort the keys ascending (Python string order), then random.Random(seed).sample(sorted_keys, k);
    all sorted keys when there are k or fewer. Refuses repeated or non-string keys (a frame has each key once)."""
    keys = list(keys)
    if any(not isinstance(x, str) for x in keys):
        raise ValueError("frame keys must be strings")
    if len(set(keys)) != len(keys):
        raise ValueError("frame keys repeat")
    sorted_keys = sorted(keys)
    if len(sorted_keys) <= k:
        return sorted_keys
    return random.Random(seed).sample(sorted_keys, k)


def sample_sha256(keys_in_draw_order):
    """SHA-256 of the drawn keys in draw order, one per line, trailing newline (order matters; frame_sha256 sorts)."""
    return hashlib.sha256("".join(k + "\n" for k in keys_in_draw_order).encode("utf-8")).hexdigest()


def literal_frame_keys(parquet):
    """The protocol-literal Charlotte frame from the NC/SC pull: sorted 'ovt:<id>' keys (not deduplicated, so a
    repeated id shows up as a hash difference, never hidden). Offline DuckDB, every value bound."""
    if not os.path.isfile(parquet):
        raise FileNotFoundError("the NC/SC parquet was not found")
    con = source_overture.offline_connection()
    try:
        rows = con.execute(LITERAL_FRAME_SQL, {"parquet": os.path.abspath(parquet).replace("\\", "/"),
                                               "locality": CHARLOTTE_LOCALITY}).fetchall()
    finally:
        con.close()
    ids = [r[0] for r in rows]
    if any(i is None or str(i) == "" for i in ids):
        raise FrameError("a kept parquet row has no id")
    return sorted("ovt:" + str(i) for i in ids)


# ------------------------------------------------------------------------------------------------- database

def open_db_ro(path):
    """The area database, read-only (never created, never migrated). Refuses a schema this code does not know."""
    if not os.path.isfile(path):
        raise FileNotFoundError("the e2e database was not found")
    conn = sqlite3.connect("file:" + os.path.abspath(path).replace("\\", "/") + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    v = e2e_db.schema_version(conn)
    if v != e2e_db.SCHEMA_VERSION:
        conn.close()
        raise ValueError(f"database schema version {v}, expected {e2e_db.SCHEMA_VERSION}")
    return conn


def area_folder(area_name):
    return source_areas.get_area(area_name).data_path()


def default_db(area_name):
    return os.path.join(area_folder(area_name), "e2e.db")      # source_job.db_path()


def frame_release(conn, area_name):
    """Release string of the area's latest overture run, or None."""
    rs = e2e_db.runs(conn, area=area_name, kind="overture")
    return rs[-1]["release"] if rs else None


def g2_compare(conn, area_name, parquet):
    """G2: the area's frame in the database (e2e_db.union_frame_keys, the one frame definition) against the
    protocol-literal frame. Both hashed with e2e_db.frame_sha256. Never adjusts either side."""
    db_keys = e2e_db.union_frame_keys(conn, area_name)
    lit_keys = literal_frame_keys(parquet)
    db_hash, lit_hash = e2e_db.frame_sha256(db_keys), e2e_db.frame_sha256(lit_keys)
    return {"db_keys": db_keys, "literal_keys": lit_keys, "db_hash": db_hash, "literal_hash": lit_hash,
            "equal": db_keys == lit_keys and db_hash == lit_hash}


# ----------------------------------------------------------------------------------------------- write guard

def is_git_ignored(path, root=ROOT):
    """True only when git says the path is ignored (git check-ignore -q exits 0). A tracked file, a path outside the
    repository, or any git failure is False."""
    try:
        r = subprocess.run(["git", "-C", root, "check-ignore", "-q", "--", os.path.abspath(path)],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def require_ignored(path, root=ROOT):
    """Stop (ValueError) unless the target path sits inside <repo>/data/ and git check-ignore confirms it is ignored."""
    base = os.path.realpath(os.path.join(root, "data"))
    p = os.path.realpath(os.path.abspath(path))
    if not p.startswith(base + os.sep):
        raise ValueError("the output must be inside the repo's data/ folder")
    if not is_git_ignored(p, root):
        raise ValueError("git check-ignore does not confirm the output path is ignored; nothing was written")
    return p


def write_new_text(path, text):
    """Write a new file; refuses to overwrite (exclusive create). The caller has already called require_ignored."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_sample(path):
    """sample.json as a dict; checks that the stored sample_sha256 matches the stored keys."""
    with open(path, encoding="utf-8") as f:
        s = json.load(f)
    if sample_sha256(s["keys"]) != s["sample_sha256"] or len(s["keys"]) != s["drawn"]:
        raise ValueError("sample.json does not match its own sample_sha256 or count")
    return s
