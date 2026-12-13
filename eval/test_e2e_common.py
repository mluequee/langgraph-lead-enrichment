"""Free checks for eval/e2e_common.py (phase 2 part 5A). Synthetic data only, no network. Prints PASS/FAIL labels
and counts; never a fixture name or value.

    python eval/test_e2e_common.py
"""
import hashlib
import os
import random
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
from e2e_common import e2e_db                     # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


# --- constants (protocol 4.3, 4.2, Appendix A) -------------------------------------------------------------
check("CHARLOTTE_SEED is 20261212", ec.CHARLOTTE_SEED == 20261212)
check("NASHVILLE_SEED is 20261211", ec.NASHVILLE_SEED == 20261211)
check("SAMPLE_K is 45", ec.SAMPLE_K == 45)
check("reason codes are Appendix A's six, in order",
      ec.REASON_CODES == ["NOT_BARBERSHOP", "NO_STOREFRONT", "NOT_INDEPENDENT", "NOT_OPERATING",
                          "DUPLICATE_ADDRESS", "UNSURE"])
check("the five failing codes exclude UNSURE", ec.FAIL_CODES == ec.REASON_CODES[:5] and ec.UNSURE not in ec.FAIL_CODES)

# --- draw ---------------------------------------------------------------------------------------------------
KEYS = [f"k{i:03d}" for i in range(100)]
shuffled = KEYS[:]
random.Random(7).shuffle(shuffled)
d1 = ec.draw(shuffled, ec.CHARLOTTE_SEED, ec.SAMPLE_K)
check("draw returns k keys", len(d1) == 45 and len(set(d1)) == 45)
check("draw is deterministic", ec.draw(shuffled, ec.CHARLOTTE_SEED, ec.SAMPLE_K) == d1)
check("draw ignores input order (sorts first)", ec.draw(list(reversed(shuffled)), ec.CHARLOTTE_SEED, 45) == d1)
check("draw equals random.Random(seed).sample(sorted(keys), k)",
      d1 == random.Random(20261212).sample(sorted(KEYS), 45))
# Known-answer vector, computed once on 2026-12-13 from k000..k099, seed 20261212, k 45.
check("known-answer vector: first six keys", d1[:6] == ["k034", "k038", "k036", "k012", "k020", "k088"])
check("known-answer vector: sample sha256",
      ec.sample_sha256(d1) == "0959cf91c5a5aecb465fb9379cc6696e7bfa62c595389d502eb91872bea92891")
check("known-answer vector (Nashville seed differs): first three keys",
      ec.draw(KEYS, ec.NASHVILLE_SEED, 45)[:3] == ["k061", "k018", "k013"])
check("Python string order, not numeric: 'k10' sorts before 'k9'", ec.draw(["k9", "k10", "k1"], 1, 45) == ["k1", "k10", "k9"])
check("k or fewer keys: all of them, sorted", ec.draw(shuffled[:45], 1, 45) == sorted(shuffled[:45]))
check("fewer than k keys: all of them, sorted", ec.draw(["b", "a"], 1, 45) == ["a", "b"])
check("empty frame draws nothing", ec.draw([], 1, 45) == [])
for bad, label in ((["a", "a"], "repeated keys"), ([1, 2], "non-string keys")):
    try:
        ec.draw(bad, 1, 45)
        check(f"draw refuses {label}", False)
    except ValueError:
        check(f"draw refuses {label}", True)
check("sample_sha256 keeps order (differs from the sorted frame hash)",
      ec.sample_sha256(["b", "a"]) == hashlib.sha256(b"b\na\n").hexdigest()
      and ec.sample_sha256(["b", "a"]) != ec.sample_sha256(["a", "b"]))

# --- literal_frame_keys -------------------------------------------------------------------------------------
tmp = tempfile.mkdtemp(prefix="e2e_common_")
S = [fx.spec(0),                                                     # plain barber, Charlotte: kept
     fx.spec(1, name=f"{fx.COINED[1]} Grooming", taxonomy="barber"),  # taxonomy barber, non-barber name: kept
     fx.spec(2, name=f"{fx.COINED[2]} bArBeR Lounge", taxonomy="hair_salon"),   # mixed case in name: kept
     fx.spec(3, locality="CHARLOTTE"),                               # same locality, other case: kept
     fx.spec(4, locality="charlotte"),                               # lower case: kept
     fx.spec(5, locality="Matthews"),                                # barber outside Charlotte: dropped
     fx.spec(6, name=f"{fx.COINED[6]} Nails", taxonomy="nail_salon"),  # non-barber in Charlotte: dropped
     fx.spec(7, name=None, taxonomy="barber"),                       # NULL name, barber taxonomy: kept
     fx.spec(8, name=f"{fx.COINED[8]} Barbers", taxonomy=None),      # NULL taxonomy, barber name: kept
     fx.spec(9, name=None, taxonomy=None),                           # both NULL: dropped
     fx.spec(10, locality=None),                                     # NULL locality: dropped
     {**fx.spec(11, locality=None), "no_address": True},             # NULL addresses list: dropped
     fx.spec(12, locality=" Charlotte"),                             # leading space: not equal, dropped (literal)
     fx.spec(13, name=f"{fx.COINED[3]} Cuts", taxonomy="barber_shop"),  # neither test: dropped
     ]
KEPT = sorted("ovt:" + S[i]["id"] for i in (0, 1, 2, 3, 4, 7, 8))
pq = os.path.join(tmp, "nc_sc.parquet")
fx.write_parquet(pq, S)
lit = ec.literal_frame_keys(pq)
check("literal frame keeps exactly the planted Charlotte barber records", lit == KEPT)
check("taxonomy barber with a non-barber name is kept", "ovt:" + S[1]["id"] in lit)
check("'barber' in the name in mixed case is kept", "ovt:" + S[2]["id"] in lit)
check("locality in upper and lower case is kept", {"ovt:" + S[3]["id"], "ovt:" + S[4]["id"]} <= set(lit))
check("a barber outside Charlotte is dropped", "ovt:" + S[5]["id"] not in lit)
check("a non-barber Charlotte record is dropped", "ovt:" + S[6]["id"] not in lit)
check("NULL name with barber taxonomy is kept; NULL taxonomy with barber name is kept",
      "ovt:" + S[7]["id"] in lit and "ovt:" + S[8]["id"] in lit)
check("NULL name and NULL taxonomy is dropped", "ovt:" + S[9]["id"] not in lit)
check("NULL locality and a NULL addresses list are dropped",
      "ovt:" + S[10]["id"] not in lit and "ovt:" + S[11]["id"] not in lit)
check("no trimming: a locality with a leading space is not Charlotte", "ovt:" + S[12]["id"] not in lit)
check("the literal SQL has no region filter (B10)", "region" not in ec.LITERAL_FRAME_SQL.lower())
check("hash of the literal frame is e2e_db.frame_sha256 of its keys",
      e2e_db.frame_sha256(lit) == hashlib.sha256("".join(k + "\n" for k in KEPT).encode()).hexdigest())
pq_null = os.path.join(tmp, "null_id.parquet")
fx.write_parquet(pq_null, [{**fx.spec(20), "id": None}])
try:
    ec.literal_frame_keys(pq_null)
    check("a kept row with a NULL id stops the rebuild", False)
except ec.FrameError:
    check("a kept row with a NULL id stops the rebuild", True)
pq_dup = os.path.join(tmp, "dup.parquet")
fx.write_parquet(pq_dup, [fx.spec(21), fx.spec(21)])
check("a repeated id is not deduplicated (it shows as a hash difference)", len(ec.literal_frame_keys(pq_dup)) == 2)
try:
    ec.literal_frame_keys(os.path.join(tmp, "absent.parquet"))
    check("a missing parquet raises FileNotFoundError", False)
except FileNotFoundError:
    check("a missing parquet raises FileNotFoundError", True)

# --- g2_compare ---------------------------------------------------------------------------------------------
dbp = fx.make_db(os.path.join(tmp, "e2e.db"), [S[i] for i in (0, 1, 2, 3, 4, 7, 8)])
conn = ec.open_db_ro(dbp)
g = ec.g2_compare(conn, fx.AREA, pq)
check("G2 equal on a database loaded with exactly the literal records", g["equal"] and g["db_hash"] == g["literal_hash"])
conn.close()
dbp2 = fx.make_db(os.path.join(tmp, "e2e2.db"), [S[i] for i in (0, 1, 2, 3, 4, 7, 8, 5)])
conn = ec.open_db_ro(dbp2)
g = ec.g2_compare(conn, fx.AREA, pq)
check("G2 not equal when the database frame has one extra key", not g["equal"] and g["db_hash"] != g["literal_hash"])
conn.close()
try:
    ec.open_db_ro(os.path.join(tmp, "absent.db"))
    check("open_db_ro never creates a database", False)
except FileNotFoundError:
    check("open_db_ro never creates a database", not os.path.exists(os.path.join(tmp, "absent.db")))
conn = ec.open_db_ro(dbp)
try:
    conn.execute("CREATE TABLE x(a)")
    check("open_db_ro is read-only", False)
except Exception:
    check("open_db_ro is read-only", True)
conn.close()

# --- the ignored-path guard ---------------------------------------------------------------------------------
sd = fx.scratch_dir("e2ecommon")
try:
    check("a path under data/ is git-ignored", ec.is_git_ignored(os.path.join(sd, "x.json")))
    check("require_ignored accepts a path under data/", ec.require_ignored(os.path.join(sd, "x.json")).endswith("x.json"))
    for p, label in ((os.path.join(ec.ROOT, "eval", "_x_e2e_test.json"), "a tracked-tree path (eval/)"),
                     (os.path.join(tmp, "x.json"), "a path outside the repository")):
        try:
            ec.require_ignored(p)
            check(f"require_ignored refuses {label}", False)
        except ValueError:
            check(f"require_ignored refuses {label}", not os.path.exists(p))
    check("a tracked file is not reported as ignored", not ec.is_git_ignored(os.path.join(ec.ROOT, "eval", "holdout_common.py")))
    # The git check-ignore step on its own: a throwaway repo whose data/ folder is not ignored, then ignored.
    repo = tempfile.mkdtemp(prefix="e2e_ignore_repo_")
    subprocess.run(["git", "init", "-q", repo], capture_output=True, timeout=60)
    os.makedirs(os.path.join(repo, "data"))
    inside = os.path.join(repo, "data", "x.json")
    try:
        ec.require_ignored(inside, root=repo)
        check("require_ignored refuses a data/ path that git does not ignore", False)
    except ValueError:
        check("require_ignored refuses a data/ path that git does not ignore", True)
    with open(os.path.join(repo, ".gitignore"), "w", encoding="utf-8") as f:
        f.write("data/\n")
    check("the same path is accepted once git ignores it", ec.require_ignored(inside, root=repo).endswith("x.json"))
    target = os.path.join(sd, "once.txt")
    ec.write_new_text(target, "a\n")
    try:
        ec.write_new_text(target, "b\n")
        check("write_new_text refuses to overwrite", False)
    except FileExistsError:
        with open(target, encoding="utf-8") as f:
            check("write_new_text refuses to overwrite", f.read() == "a\n")
finally:
    fx.cleanup(sd)

print(f"\n{len(failures)} failed")
sys.exit(1 if failures else 0)
