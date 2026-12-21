"""Free checks for src/e2e_run.py --resume (protocol section 10: one resume from the checkpoint, logged with its
reason). Offline (e2e_offline guard, which tests itself); synthetic area of e2e_score_fixtures in a temp folder; every
e2e_run call passes the temp folder. The owner is a counting stub that can raise an infrastructure stop (a
BaseException that is not an Exception: lead_graph's error handler does not catch it, so the run stops with the
checkpoint on disk). Prints check names and counts only.

    python eval/test_e2e_run_resume.py
"""
import os
import shutil
import sys
import tempfile
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: keys and network guard)

check = off.Checker()
for label, ok in off.self_test():
    check(label, ok)

import e2e_score_fixtures as sf                   # noqa: E402  (puts src/ on the path)
import e2e_db                                     # noqa: E402
import e2e_run                                    # noqa: E402
import owner_node                                 # noqa: E402
import source_intake                              # noqa: E402

AREA = sf.AREA
REASON = "Power cut during the run, laptop restarted"


class InfraStop(BaseException):
    """Stands in for a killed process or a KeyboardInterrupt: not an Exception, so the graph does not catch it."""


class Owner:
    is_stub = True

    def __init__(self, stop_on=None):
        self.calls, self.n, self.stop_on = Counter(), 0, stop_on

    async def __call__(self, state):
        self.n += 1
        self.calls[state["lead_key"]] += 1
        if self.stop_on is not None and self.n == self.stop_on:
            raise InfraStop()
        return owner_node.blank_output("stub")


TMP = tempfile.mkdtemp(prefix="test_e2e_run_resume_")
try:
    D = os.path.join(TMP, "area")
    area, _t, exc = off.captured(lambda: sf.build_area(D, TMP))
    check("setup: the synthetic area loaded (exit 0 both)", exc is None and [s["exit"] for s in area["summaries"]]
          == [0, 0])
    conn = e2e_db.connect(area["db"])
    KEPT = [k for k in sf.ALL_KEYS if source_intake.decide(e2e_db.lead_to_state(conn, k, "x", None))["decision"]
            == "keep"]
    check("setup: 16 of the 18 frame leads are kept by intake (B12: only closed and brand skip)", len(KEPT) == 16)

    def rows(gid):
        return conn.execute("SELECT count(*) FROM graph_results WHERE graph_run_id = ?", (gid,)).fetchone()[0]

    def run(argv, owner):
        return off.captured(lambda: e2e_run.main(argv, data_dir=D, owner_runner=owner))

    CP = os.path.join(D, "checkpoints")

    def cp(gid):
        return os.path.join(CP, f"{gid}.sqlite")

    def rlog(gid):
        return os.path.join(CP, f"{gid}.resume.txt")

    def manifest(gid):
        return os.path.join(CP, f"{gid}.keys.txt")

    # ---- 1. the run stops midway (third owner call)
    o1 = Owner(stop_on=3)
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int"], o1)
    check("interrupted run: the infrastructure stop escapes (no exit code), the owner was called 3 times",
          isinstance(exc, InfraStop) and o1.n == 3)
    check("interrupted run: checkpoint file on disk, 0 graph_results rows, no resume log",
          os.path.isfile(cp("gr-int")) and rows("gr-int") == 0 and not os.path.exists(rlog("gr-int")))
    m = open(manifest("gr-int"), encoding="utf-8").read()
    check("interrupted run: the key manifest holds the count and frame hash only",
          m == f"keys: 18\nkeys_sha256: {e2e_db.frame_sha256(sf.ALL_KEYS)}\n")

    # ---- 2. refusals before the resume (nothing written by any of them)
    def refused(label, argv, gid="gr-int"):
        o = Owner()
        before = os.path.getsize(cp(gid)) if os.path.exists(cp(gid)) else None
        rc, out, exc = run(argv, o)
        check(label, exc is None and rc == e2e_run.EXIT_STOP and "STOP" in out and o.n == 0
              and not os.path.exists(rlog(gid)) and rows(gid) == 0
              and (os.path.getsize(cp(gid)) if os.path.exists(cp(gid)) else None) == before)
        return out

    refused("--resume without --resume-reason is refused", ["--area", AREA, "--graph-run-id", "gr-int", "--resume"])
    refused("--resume with a reason holding other characters is refused",
            ["--area", AREA, "--graph-run-id", "gr-int", "--resume", "--resume-reason", "power cut; again!"])
    refused("--resume with a reason under 5 characters is refused",
            ["--area", AREA, "--graph-run-id", "gr-int", "--resume", "--resume-reason", "cut"])
    refused("--resume with a reason over 120 characters is refused",
            ["--area", AREA, "--graph-run-id", "gr-int", "--resume", "--resume-reason", "a" * 121])
    refused("--resume with a reason of spaces only is refused",
            ["--area", AREA, "--graph-run-id", "gr-int", "--resume", "--resume-reason", "      "])
    refused("--resume-reason without --resume is refused",
            ["--area", AREA, "--graph-run-id", "gr-int", "--resume-reason", REASON])
    refused("--resume without --graph-run-id is refused", ["--area", AREA, "--resume", "--resume-reason", REASON])
    refused("--resume of an id with no checkpoint file is refused",
            ["--area", AREA, "--graph-run-id", "gr-none", "--resume", "--resume-reason", REASON], gid="gr-none")
    kf = os.path.join(TMP, "keys3.txt")
    with open(kf, "w", encoding="utf-8") as f:
        f.write("\n".join(sf.ALL_KEYS[:3]) + "\n")
    refused("--resume with a different key selection than the interrupted run is refused",
            ["--area", AREA, "--graph-run-id", "gr-int", "--keys-file", kf, "--resume", "--resume-reason", REASON])
    refused("--resume with --owner live and no cost flag is still refused first",
            ["--area", AREA, "--graph-run-id", "gr-int", "--owner", "live", "--resume", "--resume-reason", REASON])
    refused("existing refusal unchanged: a fresh run on an id whose checkpoint exists",
            ["--area", AREA, "--graph-run-id", "gr-int"])

    # ---- 3. the resume
    o2 = Owner()
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int", "--resume", "--resume-reason", REASON], o2)
    third = KEPT[2]
    idx = sf.ALL_KEYS.index(third)
    check("resume: exit 0, graph_results rows for all 18 leads", exc is None and rc == 0 and rows("gr-int") == 18)
    check("resume: finished leads are not run again (the first two kept leads' owner is not called)",
          o2.calls[KEPT[0]] == 0 and o2.calls[KEPT[1]] == 0)
    check("resume: the interrupted lead continues at owner (called once more) and each later kept lead once",
          o2.calls[third] == 1 and all(o2.calls[k] == 1 for k in KEPT[3:]) and o2.n == len(KEPT) - 2 == 14)
    check("resume: across both runs every kept lead's owner completed exactly once",
          all((o1.calls[k] + o2.calls[k]) - (1 if k == third else 0) == 1 for k in KEPT))
    check(f"resume: run_leads counts (fresh {18 - idx - 1}, resumed 1, already finished {idx})",
          f"leads 18: fresh {18 - idx - 1}, resumed 1, already finished {idx}" in out)
    check("resume: the console says it was a resume, not the reason text",
          "resumed (reason logged)" in out and REASON not in out)
    st = {r["lead_key"]: r for r in conn.execute("SELECT * FROM graph_results WHERE graph_run_id = 'gr-int'")}
    check("resume: every stored lead ends status ok; the interrupted lead's stages ran once (no doubled reason code)",
          all(r["status"] == "ok" for r in st.values()) and st[third]["reason_codes_json"] == "[]")
    log = open(rlog("gr-int"), encoding="utf-8").read().splitlines()
    check("resume log: exactly one line, with the reason, key count and frame hash",
          len(log) == 1 and log[0].endswith("reason: " + REASON) and "keys 18" in log[0]
          and e2e_db.frame_sha256(sf.ALL_KEYS) in log[0])
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int", "--resume", "--resume-reason", REASON], Owner())
    check("a resume of a run that already has graph_results rows is refused, the log unchanged",
          rc == e2e_run.EXIT_STOP and "already has graph_results rows" in out
          and open(rlog("gr-int"), encoding="utf-8").read().splitlines() == log and rows("gr-int") == 18)
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int"], Owner())
    check("existing refusal unchanged: a rerun of a finished id is refused", rc == e2e_run.EXIT_STOP
          and rows("gr-int") == 18)

    # ---- 4. one resume only: a resume that is itself interrupted cannot be resumed again
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int2"], Owner(stop_on=2))
    check("second id: interrupted at the second owner call", isinstance(exc, InfraStop) and rows("gr-int2") == 0)
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int2", "--resume", "--resume-reason", REASON],
                       Owner(stop_on=2))
    check("second id: the one resume is logged before it runs (it stopped again)",
          isinstance(exc, InfraStop) and len(open(rlog("gr-int2"), encoding="utf-8").read().splitlines()) == 1)
    o3 = Owner()
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-int2", "--resume", "--resume-reason",
                        "Second try after another stop"], o3)
    check("second id: a second resume of the same id is refused, nothing run, the log still one line",
          rc == e2e_run.EXIT_STOP and "already resumed once" in out and o3.n == 0 and rows("gr-int2") == 0
          and len(open(rlog("gr-int2"), encoding="utf-8").read().splitlines()) == 1)

    # ---- 5. a fresh run without --resume still works and writes its manifest
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-fresh"], Owner())
    check("fresh run: exit 0, 18 rows, manifest written, no resume log", rc == 0 and rows("gr-fresh") == 18
          and os.path.isfile(manifest("gr-fresh")) and not os.path.exists(rlog("gr-fresh")))
    os.remove(cp("gr-fresh"))
    conn.execute("DELETE FROM graph_results WHERE graph_run_id = 'gr-fresh'")
    conn.commit()
    rc, out, exc = run(["--area", AREA, "--graph-run-id", "gr-fresh"], Owner())
    check("a fresh run refuses an id whose key manifest exists (checkpoint and rows gone)",
          rc == e2e_run.EXIT_STOP and "key manifest" in out and not os.path.exists(cp("gr-fresh")))
    conn.close()

    everything = "\n".join(off.OUT)
    check("no invented name or coined word in any captured output",
          not any(n.lower() in everything.lower() for n in sf.NAMES))
    check("no lead key and no Place ID in any captured output",
          "ovt:" not in everything and "sc-" not in everything and sf.DENY not in everything)
    check("the resume reason never reached the console", REASON not in everything)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

sys.exit(check.finish())
