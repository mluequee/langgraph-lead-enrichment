"""Free checks for eval/e2e_draw.py (the Charlotte dev draw). Synthetic parquet and database, no network. Outputs go
to a scratch folder under data/ (gitignored) and are removed. Prints PASS/FAIL labels; never a fixture value.

    python eval/test_e2e_draw.py
"""
import contextlib
import io
import json
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_common as ec                           # noqa: E402
import e2e_draw as dr                             # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
from e2e_common import e2e_db                     # noqa: E402

failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


OUT = []


def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = dr.main(list(argv))
    OUT.append(buf.getvalue())
    return code, buf.getvalue()


tmp = tempfile.mkdtemp(prefix="e2e_draw_")
sd = fx.scratch_dir("e2edraw")
try:
    SPECS = [fx.spec(i) for i in range(60)]
    pq = os.path.join(tmp, "nc_sc.parquet")
    fx.write_parquet(pq, SPECS + [fx.spec(90, locality="Matthews")])
    db = fx.make_db(os.path.join(tmp, "e2e.db"), SPECS)
    keys = sorted("ovt:" + s["id"] for s in SPECS)
    out = os.path.join(sd, "sample.json")

    code, txt = run("--area", "charlotte_dev", "--db", db, "--parquet", pq, "--out", out)
    check("draw writes sample.json and exits 0", code == 0 and os.path.isfile(out))
    with open(out, encoding="utf-8") as f:
        s = json.load(f)
    check("sample.json holds the 45 keys drawn with the Charlotte seed, in draw order",
          s["keys"] == random.Random(20261212).sample(keys, 45))
    check("seed, k, area, release, frame size and drawn count recorded",
          (s["seed"], s["k"], s["area"], s["release"], s["frame_size"], s["drawn"])
          == (20261212, 45, "charlotte_dev", fx.RELEASE, 60, 45))
    check("frame sha256 is e2e_db.frame_sha256 of the frame", s["frame_sha256"] == e2e_db.frame_sha256(keys))
    check("sample sha256 matches the keys in draw order", s["sample_sha256"] == ec.sample_sha256(s["keys"]))
    check("read_sample accepts the file", ec.read_sample(out)["drawn"] == 45)
    check("console shows the frame and sample hashes", s["frame_sha256"] in txt and s["sample_sha256"] in txt)

    before = open(out, "rb").read()
    code, txt = run("--area", "charlotte_dev", "--db", db, "--parquet", pq, "--out", out)
    check("a second draw refuses to overwrite (exit 2) and leaves the file byte-identical",
          code == 2 and "never overwritten" in txt and open(out, "rb").read() == before)

    db_bad = fx.make_db(os.path.join(tmp, "bad.db"), SPECS + [fx.spec(90, locality="Matthews")])
    out_bad = os.path.join(sd, "bad.json")
    code, txt = run("--area", "charlotte_dev", "--db", db_bad, "--parquet", pq, "--out", out_bad)
    check("a frame hash that differs from the protocol-literal hash refuses (exit 1) and writes nothing",
          code == 1 and not os.path.exists(out_bad) and "differs" in txt)

    code, txt = run("--area", "other_area", "--db", db, "--parquet", pq, "--out", os.path.join(sd, "o.json"))
    check("any other area is refused with a clear message", code == 2 and "Charlotte dev sample only" in txt
          and not os.path.exists(os.path.join(sd, "o.json")))

    for p, label in ((os.path.join(ec.ROOT, "eval", "_e2e_sample_test.json"), "a path that is not git-ignored"),
                     (os.path.join(tmp, "sample.json"), "a path outside the repository")):
        code, txt = run("--area", "charlotte_dev", "--db", db, "--parquet", pq, "--out", p)
        check(f"refuses {label} and writes nothing", code == 2 and not os.path.exists(p))

    small = [fx.spec(i) for i in range(10)]
    pq_s = os.path.join(tmp, "small.parquet")
    fx.write_parquet(pq_s, small)
    db_s = fx.make_db(os.path.join(tmp, "small.db"), small)
    out_s = os.path.join(sd, "small.json")
    code, txt = run("--area", "charlotte_dev", "--db", db_s, "--parquet", pq_s, "--out", out_s)
    with open(out_s, encoding="utf-8") as f:
        s2 = json.load(f)
    check("a frame of 45 or fewer: every key, sorted", code == 0 and s2["keys"] == sorted("ovt:" + x["id"] for x in small))

    code, txt = run("--area", "charlotte_dev", "--db", os.path.join(tmp, "absent.db"), "--parquet", pq,
                    "--out", os.path.join(sd, "a.json"))
    check("a missing database stops (exit 2)", code == 2 and not os.path.exists(os.path.join(tmp, "absent.db")))

    everything = "".join(OUT)
    check("no fixture name, coined word or key on the console",
          not any(n in everything for n in fx.all_names(SPECS))
          and not any(w.lower() in everything.lower() for w in fx.COINED) and "ovt:" not in everything)
finally:
    fx.cleanup(sd)

print(f"\n{len(failures)} failed")
sys.exit(1 if failures else 0)
