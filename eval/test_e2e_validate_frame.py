"""Free checks for eval/e2e_validate_frame.py (G2 frame comparison and G1 second-pass check). Synthetic parquet and
databases in a temp folder, no network. Prints PASS/FAIL labels and counts; never a fixture name or value.

    python eval/test_e2e_validate_frame.py
"""
import contextlib
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_fixtures as fx                         # noqa: E402
import e2e_validate_frame as vf                   # noqa: E402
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
        code = vf.main(list(argv))
    OUT.append(buf.getvalue())
    return code, buf.getvalue()


tmp = tempfile.mkdtemp(prefix="e2e_validate_")
SPECS = [fx.spec(i) for i in range(12)]
OTHER = [fx.spec(50, locality="Matthews"), fx.spec(51, name=f"{fx.COINED[4]} Nails", taxonomy="nail_salon")]
pq = os.path.join(tmp, "nc_sc.parquet")
fx.write_parquet(pq, SPECS + OTHER)

# --- mode A ------------------------------------------------------------------------------------------------
db_ok = fx.make_db(os.path.join(tmp, "ok.db"), SPECS)
code, out = run("--area", "charlotte_dev", "--db", db_ok, "--parquet", pq)
check("mode A: equal frame exits 0", code == 0)
check("mode A: prints G2 equal True", "G2 equal True" in out)
check("mode A: frame size, overture and option C counts", "frame size 12   overture 12   option C 0" in out)
check("mode A: release string printed", "release 2026-11-18.0" in out)
want = e2e_db.frame_sha256("ovt:" + s["id"] for s in SPECS)
check("mode A: frame hash and literal hash both printed and equal",
      f"frame sha256 {want}" in out and f"protocol-literal frame size 12   sha256 {want}" in out)

db_extra = fx.make_db(os.path.join(tmp, "extra.db"), SPECS + OTHER[:1])
code, out = run("--area", "charlotte_dev", "--db", db_extra, "--parquet", pq)
check("mode A: one extra database key exits 1 with G2 equal False", code == 1 and "G2 equal False" in out)
check("mode A: the two hashes differ in the output", out.count(want) == 1)

db_short = fx.make_db(os.path.join(tmp, "short.db"), SPECS[:-1])
code, out = run("--area", "charlotte_dev", "--db", db_short, "--parquet", pq)
check("mode A: one missing database key exits 1", code == 1 and "G2 equal False" in out)

FINDS = [("fakepid-5a01", {"business_name": fx.site_field(f"{fx.COINED[7]} Barber Studio"),
                           "phone": fx.site_field("+17045550999")}, {})]
db_oc = fx.make_db(os.path.join(tmp, "oc.db"), SPECS, FINDS)
code, out = run("--area", "charlotte_dev", "--db", db_oc, "--parquet", pq)
check("mode A: an option C lead is counted and makes G2 unequal (the literal frame is Overture only)",
      "frame size 13   overture 12   option C 1" in out and code == 1)

code, out = run("--area", "other_area", "--db", db_ok, "--parquet", pq)
check("mode A: any other area is refused (exit 2)", code == 2 and "STOP" in out)
code, out = run("--area", "charlotte_dev", "--db", os.path.join(tmp, "absent.db"), "--parquet", pq)
check("mode A: a missing database stops (exit 2) and is not created",
      code == 2 and not os.path.exists(os.path.join(tmp, "absent.db")))
code, out = run("--area", "charlotte_dev", "--db", db_ok, "--parquet", os.path.join(tmp, "absent.parquet"))
check("mode A: a missing parquet stops (exit 2)", code == 2)

# --- mode B (G1) -------------------------------------------------------------------------------------------
code, out = run("--compare-last-two", "--area", "charlotte_dev", "--db", db_ok)
check("mode B: one overture run only is FAIL (exit 1)", code == 1 and "G1 FAIL" in out)

conn = e2e_db.connect(db_ok)
fx.overture_run(conn, SPECS, "overture-r2", "2026-12-12T00:00:00Z")
conn.close()
code, out = run("--compare-last-two", "--area", "charlotte_dev", "--db", db_ok)
check("mode B: an identical second pass is PASS (exit 0)", code == 0 and "G1 PASS" in out)
check("mode B: prints second run inserted 0 and zero duplicate groups",
      "second run inserted 0" in out and "lead_key 0   overture_id 0   place_id 0" in out)

db_new = fx.make_db(os.path.join(tmp, "new.db"), SPECS)
conn = e2e_db.connect(db_new)
fx.overture_run(conn, SPECS + [fx.spec(60)], "overture-r2", "2026-12-12T00:00:00Z")
conn.close()
code, out = run("--compare-last-two", "--area", "charlotte_dev", "--db", db_new)
check("mode B: a second pass that inserts a lead is FAIL", code == 1 and "second run inserted 1" in out)

# planted duplicate 1: a Place ID both as a gpl: lead's own and in option_c_links (the trigger dropped to plant it)
db_dup = fx.make_db(os.path.join(tmp, "dup.db"), SPECS, FINDS)
conn = e2e_db.connect(db_dup)
fx.overture_run(conn, SPECS, "overture-r2", "2026-12-12T00:00:00Z")
conn.execute("DROP TRIGGER option_c_links_place_id_insert")
conn.execute("INSERT INTO option_c_links(place_id, lead_key, how, run_id) VALUES (?, ?, 'a', 'x')",
             ("fakepid-5a01", "ovt:" + SPECS[0]["id"]))
conn.close()
code, out = run("--compare-last-two", "--area", "charlotte_dev", "--db", db_dup)
check("mode B: a planted Place ID duplicate is FAIL", code == 1 and "place_id 1" in out and "G1 FAIL" in out)

# planted duplicate 2: a lead_key differing only in case (CHECK constraints ignored to plant it)
db_dup2 = fx.make_db(os.path.join(tmp, "dup2.db"), SPECS)
conn = e2e_db.connect(db_dup2)
fx.overture_run(conn, SPECS, "overture-r2", "2026-12-12T00:00:00Z")
conn.execute("PRAGMA ignore_check_constraints = ON")
conn.execute("INSERT INTO leads(lead_key, area, source, attrs_json, content_sha256, first_run_id, last_run_id) "
             "VALUES (?, 'charlotte_dev', 'overture', '{}', 'x', 'r', 'r')", ("OVT:" + SPECS[0]["id"],))
conn.close()
code, out = run("--compare-last-two", "--area", "charlotte_dev", "--db", db_dup2)
check("mode B: a planted case-variant lead_key duplicate is FAIL", code == 1 and "lead_key 1" in out)

code, out = run("--compare-last-two", "--area", "other_area", "--db", db_ok)
check("mode B: an area with no runs in the database is FAIL", code == 1 and "overture runs 0" in out)

# --- output hygiene ----------------------------------------------------------------------------------------
everything = "".join(OUT)
names = fx.all_names(SPECS + OTHER) + [f[1]["business_name"]["value"] for f in FINDS]
check("no fixture name, coined word, id or Place ID on the console",
      not any(n in everything for n in names)
      and not any(w.lower() in everything.lower() for w in fx.COINED)
      and "fx00" not in everything and "fakepid" not in everything)

print(f"\n{len(failures)} failed")
sys.exit(1 if failures else 0)
