"""Free checks for phase 4 part 5, the run on the contact dev set: e2e_run.py --lead-set contact55 --owner saved,
owner_node.SavedRunner and the contact result's run_day.

    python eval/test_contact_lead_set.py

Offline: the leads are built by make_contact_leads.py from invented files; websites, mail servers and Hunter are fakes.
Output is check names and counts only.
"""
import asyncio
import datetime
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import e2e_offline as off                         # noqa: E402  (first: dummy keys, network guard)
os.environ["HUNTER_API_KEY"] = "invented-hunter-key-9035"      # load_env never overwrites a variable that is set
import contact_fixtures as cf                     # noqa: E402  (puts src/ on the path)
import e2e_db                                     # noqa: E402
import e2e_fixtures as fx                         # noqa: E402
import e2e_run                                    # noqa: E402
import hunter_verify as hv                        # noqa: E402
import lead_graph                                 # noqa: E402
import make_contact_leads as ml                   # noqa: E402
import owner_node                                 # noqa: E402

check = off.Checker()
for _label, _ok in off.self_test():
    check(_label, _ok)
SD = fx.scratch_dir("contact_lead_set")
DAY = datetime.date(2026, 12, 30)
S = cf.Shop
SHOPS = [S("frame", emails=("{w}@gmail.com",), owner=("Orlin", "Zaspeth", "Ozzo")),    # 1 site and Overture differ
         S("frame", emails=("{w}@gmail.com",), brand="Zqbrand"),                       # 2 skipped by intake
         S(None),                                                                      # 3 a hand-list lead
         S("pull", website=None, emails=("{w}@gmail.com",)),                           # 4 its address is on the ledger
         S("frame", twin=True, owner=("", "<UNKNOWN>", ""))]                                      # 5 no saved name
PAGES = {1: {"/": cf.page(1, "Write to orlin@{d}")}, 2: {"/": cf.page(2, "Write to info@{d}")},
         3: {"/": cf.page(3, "Write to info@{d}")}, 5: {"/": cf.page(5, "Write to orlin@{d}")}}
GMAIL4 = cf.fill_in("{w}@gmail.com", 4)
LEAD_SET = ("--lead-set", "contact55")
LIVE = ("--contact", "live", "--verifier", "hunter", e2e_run.COST_FLAG)


def sha(path):
    return ml.ec.file_sha256(path)


def world(tag):
    folder = os.path.join(SD, tag)
    os.makedirs(folder)
    w, _, exc = off.captured(lambda: cf.write_world(folder, SHOPS, plant_all=True))
    code, text, exc2 = off.captured(lambda: ml.main(["--build"], w.inputs))
    if exc or exc2 or code:
        raise RuntimeError(f"the fixture {tag} could not be made: {exc or exc2 or text}")
    return w


def run(w, run_id, *argv, hunter=None, web=None):
    web, hunter = web or cf.Web(PAGES), hunter or cf.Hunter()
    code, text, exc = off.captured(lambda: e2e_run.main(
        ["--area", fx.AREA, "--graph-run-id", run_id, *argv], data_dir=w.folder,
        contact_options=cf.contact_options(web, DAY), hunter_send=hunter))
    if exc is not None:
        check(f"no exception from run {run_id} ({type(exc).__name__}: {exc})", False)
    return code, text, web, hunter


def rows(path, run_id):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    try:
        return {r["lead_key"]: r for r in c.execute("SELECT * FROM graph_results WHERE graph_run_id = ?", (run_id,))}
    finally:
        c.close()


def file_bytes(folder):
    """{path: bytes} of every database and checkpoint file, their journals included."""
    out = {}
    for d in (folder, os.path.join(folder, "checkpoints")):
        for n in os.listdir(d):
            if "contact55.db" in n or ".sqlite" in n:
                with open(os.path.join(d, n), "rb") as f:
                    out[n] = f.read()
    return out


try:
    # ============================================================================ 1. the saved owner names
    r = owner_node.SavedRunner({"ovt:a": {"first": "Orlin", "last": "Zaspeth", "goes_by": None}})
    got, blank = (asyncio.run(r({"lead_key": k})) for k in ("ovt:a", "ovt:b"))
    check("SavedRunner gives the stored name in the shape of every owner output, and is not a stub",
          r.is_stub is False and r.mode == "saved" and set(got) == set(owner_node.OWNER_KEYS)
          and (got["first"], got["last"], got["goes_by"], got["gp_status"]) == ("Orlin", "Zaspeth", None, "saved"))
    check("SavedRunner: a lead with no saved name gets a blank", (blank["first"], blank["last"], blank["goes_by"]) == (None,) * 3)

    # ============================================================================ 2. refusals before any write
    w = world("main")
    e2e = os.path.join(w.folder, "e2e.db")
    e2e_db.open_db(e2e).close()
    e2e_sha, set_sha = sha(e2e), sha(w.inputs.db)
    code, text, _, _ = run(w, "no-set", "--owner", "saved")
    check("--owner saved without --lead-set is refused", code == 2 and "--lead-set" in text)
    _, _, exc = off.captured(lambda: e2e_run.main(["--area", fx.AREA, "--lead-set", "other"], data_dir=w.folder))
    check("an unknown lead set is refused", isinstance(exc, SystemExit) and exc.code == 2)
    os.makedirs(os.path.join(SD, "empty"))
    code, _, exc = off.captured(lambda: e2e_run.main(["--area", fx.AREA, *LEAD_SET], data_dir=os.path.join(SD, "empty")))
    check("a lead set whose database is not there is refused, and nothing is made", code == 2 and exc is None
          and os.listdir(os.path.join(SD, "empty")) == [])
    check("the refusals wrote nothing", sha(w.inputs.db) == set_sha and not os.path.exists(os.path.join(w.folder, "checkpoints")))

    # ============================================================================ 3. one run on the lead set
    log = hv.CheckLog(hv.log_path(w.folder))               # a call of an earlier run: 0.5 credits, valid webmail address
    n = log.reserve(GMAIL4)
    log.settle(n, 0.5, answer=hv.read_answer(cf.hunter_answer(webmail=True), GMAIL4, "2026-12-30"))
    code, text, web, hunter = run(w, "one", *LEAD_SET, "--owner", "saved", *LIVE)
    got = rows(w.inputs.db, "one")
    keys = [cf.lead_key(i, s) for i, s in enumerate(SHOPS, 1)]
    contact = {i: json.loads(got[k]["contact_json"]) if k in got and got[k]["contact_json"] else None
               for i, k in enumerate(keys, 1)}
    check("--lead-set runs every lead of contact55.db, with no keys file and no source run", code == 0 and set(got) == set(keys))
    check("the rows go to contact55.db; e2e.db stays byte-identical", sha(e2e) == e2e_sha and rows(e2e, "one") == {})
    check("checkpoints and the Hunter ledger are the area folder's", os.path.isfile(e2e_run.checkpoint_path(w.folder, "one"))
          and [n for n in os.listdir(w.folder) if n.endswith(".jsonl")] == ["hunter_checks.jsonl"])
    check("an address on the ledger is not asked again, and its answer is used", GMAIL4 not in hunter.calls
          and contact[4]["delivered"] == GMAIL4 and contact[4]["email_ready"] is True)
    after = hv.CheckLog(hv.log_path(w.folder))
    check("its credits count with the new calls", len(hunter.calls) == 3 and after.calls == 4 and after.used == 2.0
          and "Hunter credits: 2 of 40   calls 4" in text)
    check("a lead with a brand is skipped by intake: no contact result, no page read, no call", contact[2] is None
          and json.loads(got[keys[1]]["intake_json"])["reasons"] == ["INTAKE_BRAND"] and not any(cf.word(2) in u for u in web.asked)
          and not any(cf.word(2) in a for a in hunter.calls))
    check("qualify stays the stub", all(json.loads(r["stage_status_json"])["qualify"] in ("placeholder", "skipped") for r in got.values()))
    check("the saved owner name tags the address; with no saved name the tag is shop",
          contact[1]["candidates"][0]["tag"] == "owner" and contact[5]["candidates"][0]["tag"] == "shop")
    check("a hand-list lead gets its site's address", contact[3]["delivered"] == cf.fill_in("info@{d}", 3))
    check("every contact result holds the day of the run", all(c["run_day"] == "2026-12-30" for c in contact.values() if c))
    check("the owner stage counts as run", json.loads(got[keys[0]]["stage_status_json"])["owner"] == "ok")
    held = file_bytes(w.folder)
    check("no banned column of the owner file and no unused cell of the hand list is in the database, the checkpoint or the output",
          len(held) >= 2 and not any(cf.BANNED.encode() in b or b"oldpipe" in b for b in held.values())
          and not any(x in text for x in (cf.BANNED, "oldpipe")))
    check("the saved name is in the checkpoint, so the check above can see one", any(b"Zaspeth" in b for n, b in held.items() if ".sqlite" in n))
    check("counts only: no shop, name or address on the console", not any(
        x in text.lower() for x in (*(cf.word(i) for i in range(1, 6)), "zaspeth", "orlin", "ozzo", "@", "ovt:", "gpl:")))
    with open(e2e_run.keys_manifest_path(w.folder, "one"), encoding="utf-8") as f:
        manifest = f.read()
    check("the manifest names the lead set and the saved owners", "lead_set: contact55\n" in manifest and "owner: saved\n" in manifest)

    # ============================================================================ 4. a stopped run and its resume
    w2 = world("resume")
    refused = cf.Hunter({cf.fill_in("info@{d}", 3): hv.HttpAnswer(401, {}, b"")})
    code, text, _, first = run(w2, "cut", *LEAD_SET, "--owner", "saved", *LIVE, hunter=refused)
    check("Hunter refuses the account: the run stops with no row", code == 2 and rows(w2.inputs.db, "cut") == {})
    resume = ("--resume", "--resume-reason", "invented stop for the test")
    keys_file = os.path.join(w2.folder, "keys.txt")
    with open(keys_file, "w", encoding="utf-8") as f:
        f.write("\n".join(keys[:2]))
    e2e_db.open_db(os.path.join(w2.folder, "e2e.db")).close()
    for label, argv in (("another owner option", (*LEAD_SET, *LIVE)), ("no lead set", LIVE),
                        ("no verifier", (*LEAD_SET, "--owner", "saved", "--contact", "live")),
                        ("other keys", (*LEAD_SET, "--owner", "saved", *LIVE, "--keys-file", keys_file))):
        code, text, _, h = run(w2, "cut", *argv, *resume)
        check(f"resume refused: {label}", code == 2 and h.calls == [] and rows(w2.inputs.db, "cut") == {}
              and not os.path.exists(e2e_run.resume_log_path(w2.folder, "cut")))
    code, text, _, second = run(w2, "cut", *LEAD_SET, "--owner", "saved", *LIVE, *resume)
    check("the resume with the same options finishes the run and repeats no answered call", code == 0
          and set(rows(w2.inputs.db, "cut")) == set(keys)
          and not set(first.calls) - {cf.fill_in("info@{d}", 3)} & set(second.calls))
    code, _, _, _ = run(w2, "some", *LEAD_SET, "--keys-file", keys_file)
    check("a keys file picks leads of the lead set", code == 0 and set(rows(w2.inputs.db, "some")) == set(keys[:2]))

    # ============================================================================ 5. without the option
    with open(e2e_run.keys_manifest_path(w2.folder, "some"), encoding="utf-8") as f:
        check("the stub owner is not named in the manifest", "owner:" not in f.read())
    code, text, _, _ = run(w2, "plain")
    check("without --lead-set the run asks e2e.db, which holds no lead here", code == 2 and "no overture source run" in text)
    check("get persons was never imported", "graph" not in sys.modules and "run" not in sys.modules)
finally:
    fx.cleanup(SD)
sys.exit(check.finish())
