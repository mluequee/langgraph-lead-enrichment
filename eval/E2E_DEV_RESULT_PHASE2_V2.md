# Phase 2 Charlotte dev result, version 2 (post-hoc rerun under Appendix A2 and B11)

Recorded: 2026-12-21

Result: FAIL: G4, G5 (G1, G2, G3, G6 PASS; G7 by test).

## What this is

The one-cycle rerun set on 2026-12-19: one amendment, one rerun, one re-score, recorded as measured. Scored against the dev gate in `eval/E2E_PROTOCOL.md`, Appendix B9, as amended by Appendix A2 and B11.

This is a SECOND, post-hoc result. It is not blind: the amendment and the relabel were made after the first result was seen (B11(d)). The first result (`eval/E2E_DEV_RESULT_PHASE2.md`, commit ada3660, tag e2e-phase2-recorded) stays as recorded and is not replaced.

Charlotte is the dev set: these are development numbers, never the source of a README or listing number. Counts, hashes, ids and paths only; no owner names, business names, lead keys or addresses.

## Provenance

- Branch: phase2-source-intake
- Amendment commit: 5e14b19, tag e2e-appendix-a2-b11 (`eval/E2E_PROTOCOL.md` only)
- Code commit for the run and scoring: 6f970dce9cc0a83debf76812bf652bf6f1073abd, tree clean at run time
- Reload run: overture-20261221T175223Z-30630d90; 440 read, 440 unchanged; address groups 8 (was 28); numbers-differ sets 0; not-clique sets 0; evidence failures 0
- Graph run id: b11-charlotte-1, owner stub, $0, whole frame
- Overture release: 2026-11-18.0
- Frame: 440 (all Overture, option C 0)
- Frame sha256: d0d7eedf7e22a114cb231de99602cf71b548ca79612a9bbfdbe9986109254732 (same frame as version 1)

## Frame and run

- Graph run: 440 leads; status ok 440, needs_review 0, error 0
- Intake: keep 363, skip 77, no decision 0
- graph_results rows: 440

Limit (Appendix B3), stated with every frame number: a shop missing from Overture with no website of its own is not in the frame. Option C was not run on Charlotte, so no count of discovery hits without a website exists for this area.

Whole-frame rule flags. The first number counts a lead under each of its reasons; the second counts it under its primary reason only.

- at-name: 1/1
- denylist: 0/0
- closed: 6/6
- brand: 26/26
- shared domain: 43/28
- duplicate address: 16/16

Version 1 vs version 2 (whole frame):

| Item | Version 1 | Version 2 |
|---|---|---|
| keep | 339 | 363 |
| skip | 101 | 77 |
| at-name | 1/1 | 1/1 |
| denylist | 0/0 | 0/0 |
| closed | 6/6 | 6/6 |
| brand | 26/26 | 26/26 |
| shared domain | 28/19 | 43/28 |
| duplicate address | 58/49 | 16/16 |

The shared domain count rose because the threshold changed from 4 or more records to 3 or more distinct locations (B11(c)). The duplicate address count fell because a link now merges only records at the same location (B11(a)).

## Sample and worksheet

- Same sample as version 1: seed 20261212, k 45
- sample.json file sha256: 511cd94e1deecfecd1f9522f77550e2e6cd2784b0868f3a635ca0bfc079d4a4d
- Sample sha256: 5a6decd234bb60c06d082f112949c324f07b31cfe0f2b7d95039e12963f5b367
- Worksheet v2 frozen 2026-12-21T12:51:41, sha256: c2e25e74b006503ef4b11462d6c1a27143ac3aba71d43443e62b5e4c32ef01fa, rows 45
- Version 1 worksheet sha256: e65c81e11a9740101b85630b971a295a10c267f5cd230a78100ff21a47c68ea8 (unchanged)
- Labels changed from version 1: L1 13 (all on rows that were L1 unsure in version 1), L2 19, reason code only 3

## Labels (sample 45)

| Label | Version 1 | Version 2 |
|---|---|---|
| L1 yes | 19 | 25 |
| L1 no | 8 | 15 |
| L1 unsure | 18 | 5 |
| L2 qualified | 19 | 19 |
| L2 not qualified | 8 | 21 |
| L2 unsure | 18 | 5 |

- Qualified base rate, sample, unsure in the denominator: 19/45 = 42.2% (Wilson 95% 29.0%-56.7%)
- Qualified base rate, kept leads, unsure in the denominator: 16/36 = 44.4% (Wilson 95% 29.5%-60.4%)

operating_status by L1 (yes/no/unsure):

- open: 21/10/5
- temporarily_closed: 0/0/0
- permanently_closed: 0/1/0
- none: 4/4/0

## Intake on the sample

- Keep 36, skip 9
- Skips by reason (a lead counts under each): at-name 1, closed 1, shared domain 5, duplicate address 2
- Skips by primary reason: same numbers
- Skipped by L2: qualified 3, not qualified 6, unsure 0
- Skipped by L1: yes 5, no 4, unsure 0
- Reason agreement (skipped, L2 not qualified, informational): primary 4 of 6, any 4 of 6

## Candidate rules on the sample

Eligibility under B8 means the rule skips no lead L2 calls qualified. L2 is qualified/not qualified/unsure; L1 is yes/no/unsure.

| Rule | Flagged | L2 q/nq/unsure | L1 yes/no/unsure | B8 eligible |
|---|---|---|---|---|
| closed | 1 | 0/1/0 | 0/1/0 | yes |
| brand | 0 | 0/0/0 | 0/0/0 | yes (rests on no observed case) |
| shared domain | 5 | 1/4/0 | 3/2/0 | no |
| duplicate address | 2 | 1/1/0 | 1/1/0 | no |
| at-name/denylist | 1 | 1/0/0 | 1/0/0 | no |

The evidence is weak at n=45.

## Gates (Appendix B9)

G1 PASS: second pass inserted 0, overture runs 3, duplicate groups 0/0/0.

G2 PASS: frame 440 vs protocol-literal 440, sha256 equal True.

G3 PASS: field-evidence failures 0.

G4 FAIL: 3 skipped leads with L2 qualified (required 0). By rule: shared domain 1, duplicate address 1, at-name 1. Qualified among skipped leads with a decided L2: 3/9, Wilson 95% upper bound 64.6%. L2 unsure among skips: 0. The at-name rule is the unchanged frozen intake rule.

G5 FAIL: source precision L1 yes/(yes+no) = 25/40 = 62.5% (Wilson 95% 47.0%-75.8%), unsure excluded 5. The cut is observed >= 80%.

G6 PASS: review file g6_review_v2.xlsx, sha256 623228d1e0bbc070b835c0a80e0e583685fcd346b4046da4be3fcf9226b91359. Result file G6_RESULT_v2.txt.

- 8 groups: one shop 8, different shops (false merges) 0, unsure 0, unanswered 0
- Numbers-differ sets: 0
- Not-clique sets: 0
- Missed merges: 0

G7: by test (`eval/test_option_c.py`), not computed by the scorer. No G7 test output is recorded in this document.

Scorer result: RESULT FAIL: G4, G5. Row-level output is in the git-ignored score folder for graph run b11-charlotte-1.

## How to read this result (disclosures)

1. Post-hoc and not blind (B11(d)): the relabel was done after version 1 was seen. L1 was relabeled only on the 18 rows that were L1 unsure in version 1; L2 was rechecked on all 45.

2. The reviewer's first pass also changed L1 on 17 frozen rows (6 yes to no, 3 yes with a new evidence type, 8 no with evidence blanked). Those were restored to the version 1 values by script. The reviewer's full edit is kept as worksheet_v2_myedits.xlsx and was not scored. The reviewer disagrees with 6 frozen version 1 L1 yes labels (would say no); the scored labels stay as version 1 on those rows. Sensitivity, not scored: if those 6 were no, G5 would be 19/40 = 47.5% (assumes all 6 are among the 25 yes).

3. L1 no needs positive evidence (a closed notice, a move, no trace); missing recent reviews alone is unsure. Known facts mapped to rows in the 2026-12-19 plan: one listing closed at another address (L1 no), one single barber listed as a shop (L2 not qualified, NOT_INDEPENDENT).

4. G5 sensitivity on the 5 remaining unsure: all yes 30/45 = 66.7%, all no 25/45 = 55.6%. Neither reaches 80%, so G5 fails under any resolution of the unsure rows.

5. G5 moved from 70.4% to 62.5% because the 18 unsure rows resolved to 6 yes and 7 no (5 stay unsure): clearer evidence lowered observed precision. Reviewer findings recorded as thin-data limits, not rule bugs: Overture addresses were mostly wrong, several shops list another business's website, most shops have no own website (only a booking page), recent reviews mostly live on booking platforms, and Instagram could not be checked. No rule was changed to address these.

6. G6 is not like for like with version 1. Under B11(a) records merge only at the same location, so version 2 has 8 groups (all pairs, 16 records) against 28 in version 1, and false merges are harder to produce by construction. The version 1 figures (12 of 28 false merges, 1 missed merge, and the G20 correction) stay as recorded in the first result.

7. G4 rests on 9 decided skips and cannot show a low rate. The brand rule flagged 0 sample leads, so its eligibility rests on no observed case.

8. Carried over from version 1: the worksheet went through a CSV conversion (the freeze check verifies lead_key and order, not the display columns); 27 partial-name lines are a known limit (settled); the Nashville draw must be a union of frame and option C leads; known limits 1 to 3 of the first result still apply (option C duplicate pair, one phone per gpl: lead, an option C hit without a usable Place ID aborts the run).

## Phase status

- Gates G4 and G5 fail on the Charlotte dev set as measured.
- Per the one-cycle rule (2026-12-19), this is recorded as measured and phase 2 closes.
- No rule or gate was changed to pass a gate.
- The 2026-12-18 result and tag e2e-phase2-recorded are unchanged.
- Nashville is sealed and untouched: no Nashville data was pulled, counted or viewed.
