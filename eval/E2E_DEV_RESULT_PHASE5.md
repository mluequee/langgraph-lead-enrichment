# Phase 5 Charlotte dev result (score and route, Appendix E)

Recorded: 2027-01-02

Verdict: PASS. E-G3 PASS, E-G5 PASS, E-G1, E-G2 and E-G4 by test. Both runs' route counts are as written down in E12.

Recorded as measured. No gate, count or rule was changed after the result was seen.

## What this is

The one offline replay set by E12: the route rule applied to the two stored Charlotte runs, from copies, against the dev gate in `eval/E2E_PROTOCOL.md`, Appendix E (E12), as read by E14 to E18.

It is a test of safety only. It gives no accuracy figure, and none is reported from Charlotte for this stage: no Charlotte lead set can show system route against expected route (E12).

Charlotte is the dev set. Nothing here is the source of a README or listing number. Counts, hashes, ids and paths only; no owner names, business names, lead keys, email addresses, web addresses or quotes.

## Provenance

- Branch: phase5-route
- Code commit: 994a78ec86961798c6b85b860bb049b445556422, tree clean at run time
- Appendix E and D15 commit: 925e159, tag e2e-appendix-e. Readings: 88b6729 (E14, E15), aeb413a (E16), 3863113 (E17), 994a78e (E18)
- Replay id: charlotte-p5-replay-1, run once
- Route day: 2027-01-02, the day of the replay (E5(b), E17(3))
- Runs replayed: c-charlotte-2-info (contact was the stub), d-charlotte-1 (qualify was the stub)

| Copy | Graph run | sha256 |
|---|---|---|
| e2e.db | c-charlotte-2-info | 2fc4069249ada5bb7db0c1d5a84501f9e6ecfa1a8721f2b488876e0782a9b0b9 |
| contact55.db | d-charlotte-1 | b43ee9d6716a6b2a9235405d9e0e58b8766c30847b9b6f4974bf781cc9141ab5 |
| hunter_checks.jsonl | the Hunter ledger | c69a685df4c0195cfe6308085d94d719c95459d410abca1992778096b5658825 |

- Each copy was byte-identical to its original, and neither database had a -wal or -journal file.
- The three originals had the same sha256, size and modified time after the replay as before it.

## Cost

- $0. No request and no model call.

## Route counts against E12

| Graph run | Leads | email_ready | phone_or_visit | needs_review | not_a_fit | Written down in E12 | As written down |
|---|---|---|---|---|---|---|---|
| c-charlotte-2-info | 45 | 0 | 0 | 44 | 1 | needs_review 44, not_a_fit 1 | yes |
| d-charlotte-1 | 55 | 0 | 0 | 51 | 4 | needs_review 51, not_a_fit 4 | yes |

Each run had one stage as a stub, so a kept lead could not leave needs_review in either one.

Reason codes of c-charlotte-2-info (a lead can have several): UNSURE 43, OPEN_NOT_PROVEN 1, QUALIFY_READ_FAILED 12, MISSING_RESULT:owner 44, MISSING_RESULT:contact 44, INTAKE_CLOSED 1.

Reason codes of d-charlotte-1: MISSING_RESULT:qualify 51, INTAKE_BRAND 4.

## Gates (Appendix E, E12)

E-G1: by test (`eval/test_route_rules.py`, `eval/test_duplicate_rules.py`, `eval/test_route_stage.py`), not computed by the replay.

E-G2: by test (`eval/test_route_rules.py`), not computed by the replay.

E-G3 PASS: violations 0 over the 100 leads.

| Violation | Count | What there was to test |
|---|---|---|
| email_ready without an address that D8 allows | 0 | nothing: no lead was on email_ready |
| failed or unsure lead outside needs_review | 0 | 43 unsure leads; no lead was routed as failed |
| intake skip or not_qualified lead outside not_a_fit | 0 | 5 intake skips; no not_qualified lead |
| claimed address in an output or task | 0 | nothing: 0 claimed addresses |
| open_not_proven lead called qualified or open | 0 | 1 lead |

Claimed addresses searched for: 0. The claimed check had nothing to test (E18(2)).

E-G4: by test (`eval/test_score_e2e_route.py`), not computed by the replay.

E-G5 PASS: evidence failures 0 of 218 fields, read as every stored phone, stored street address and delivered email that the rule reads, for every lead (E18(1)). By run: 89 and 129 fields.

Narrow reading, only the field that decides the route: failures 0 of 0 fields, not gated. No lead was on a route that a field decides, so this reading had nothing to test.

The tests behind E-G1, E-G2 and E-G4: on 2027-01-02, with the files of the code commit, all 55 test files passed, among them `eval/test_route_rules.py` (146 checks, 0 failed), `eval/test_duplicate_rules.py` (103), `eval/test_route_stage.py` (68) and `eval/test_score_e2e_route.py` (144).

## Failures on record

Any result that depends on these stages states them:

- Qualify: "Q-G1 FAIL, Q-G2 FAIL" (C23)
- Contact: "D-G1 FAIL 17 of 21, D-G2 FAIL 3 of 13" (D15)
- Source: source precision 25/40 = 62.5% (B12(e))

## Known consequence for the compound number (E12)

C10 sends every unsure lead to needs_review. On the Charlotte 45 that is 43 leads, and 1 more is an intake skip, so at most 1 of the 45 can reach email_ready or phone_or_visit. The headline compound number also needs a "qualified" call (C19(f)), and there were 0. If the Nashville sites are like the Charlotte ones, the compound number will be near 0 because of qualify's coverage. This is not tuned around.

## Limits

- The replay did not exercise email_ready or phone_or_visit on a stored lead. That the rule is right on those two routes rests on the tests with invented leads.
- Neither replayed run has both a qualify and a contact result, so the rule has not been applied to a real lead with both.
- The claimed-address check is shown only by test.
- E15: RECHECK_EMAIL names a check that the current code cannot repeat. The Hunter ledger never asks an address twice, so a stored non-answer or an old check stays. Appendix F settles this before any sync. An address answered with HTTP 451 is never asked again (D13).
- The phone and the address are checked against their stored source text only. That does not show that they are right.
- Agreement between system route and expected route, the 4x4 table and section 7's second denominator are built and tested on invented leads. They have not been computed on a real lead set.
- These are development-set results. Nothing from them goes on a listing or in the README.

## Output

Row-level output is in the git-ignored folder `data/e2e/charlotte/score_route/charlotte-p5-replay-1/` (`rows.csv`, `summary.json`). The copies are in the git-ignored folder `data/e2e/charlotte/replay_copies/p5/`.
