# Phase 2 Charlotte dev result (source and intake)

Recorded: 2026-12-18

Result: FAIL: G4, G5, G6.

## What this is

The Phase 2 dev result for area charlotte_dev, scored against the dev gate in `eval/E2E_PROTOCOL.md`, Appendix B9. Charlotte is the dev set: these are development numbers, never the source of a README or listing number. Counts, hashes, ids and paths only; no owner names, business names, lead keys or addresses.

- Branch: phase2-source-intake
- Code commit for the run and scoring: a0787c08132c1c37fa40678b2982ee30af48327d (Phase 2 part 5B), tree clean at run time
- Part 5A commit: 542ae0afdaaf571f2e60b9a5ec1ed1d77389385a
- Graph run id: graph-20261218T102349Z-fb1615f3, owner stub, $0, whole frame

## Frame and run

- Overture release: 2026-11-18.0
- Frame: 440 (all Overture, option C 0)
- Frame sha256: d0d7eedf7e22a114cb231de99602cf71b548ca79612a9bbfdbe9986109254732
- Graph run: 440 leads; status ok 440, needs_review 0, error 0
- Intake: keep 339, skip 101, no decision 0
- graph_results rows: 440

Limit (Appendix B3), stated with every frame number: a shop missing from Overture with no website of its own is not in the frame. Option C was not run on Charlotte, so no count of discovery hits without a website exists for this area.

Whole-frame rule flags. The first number counts a lead under each of its reasons; the second counts it under its primary reason only.

- at-name: 1/1
- denylist: 0/0
- closed: 6/6
- brand: 26/26
- shared domain: 28/19
- duplicate address: 58/49

addresses[1].region values: NC 22, US-NC 418 (two spellings of one state).

## Sample

- Seed 20261212, k 45, drawn 45
- sample.json file sha256: 511cd94e1deecfecd1f9522f77550e2e6cd2784b0868f3a635ca0bfc079d4a4d
- Sample sha256: 5a6decd234bb60c06d082f112949c324f07b31cfe0f2b7d95039e12963f5b367
- Worksheet frozen, sha256: e65c81e11a9740101b85630b971a295a10c267f5cd230a78100ff21a47c68ea8
- FREEZE.txt: rows 45, problems 0
- The scorer hash checks passed before any row was read.

## Labels (sample 45)

- L1: yes 19, no 8, unsure 18
- L2: qualified 19, not qualified 8, unsure 18
- Qualified base rate, sample, unsure in the denominator: 19/45 = 42.2% (Wilson 95% 29.0%-56.7%)
- Qualified base rate, kept leads, unsure in the denominator: 14/33 = 42.4% (Wilson 95% 27.2%-59.2%)

operating_status by L1 (yes/no/unsure):

- open: 16/6/14
- temporarily_closed: 0/0/0
- permanently_closed: 0/1/0
- none: 3/1/4

## Intake on the sample

- Keep 33, skip 12
- Skips by reason (a lead counts under each): at-name 1, closed 1, shared domain 4, duplicate address 6
- Skips by primary reason: same numbers
- Skipped by L2: qualified 5, not qualified 4, unsure 3
- Skipped by L1: yes 5, no 4, unsure 3
- Reason agreement (skipped, L2 not qualified, informational): primary 1 of 4, any 1 of 4

## Candidate rules on the sample

Eligibility under B8 means the rule skips no lead L2 calls qualified. L2 is qualified/not qualified/unsure; L1 is yes/no/unsure.

- closed: flagged 1; L2 0/1/0; L1 0/1/0; B8 eligible: yes
- brand: flagged 0; L2 0/0/0; L1 0/0/0; B8 eligible: yes
- shared domain: flagged 4; L2 1/2/1; L1 1/2/1; B8 eligible: no
- duplicate address: flagged 6; L2 3/1/2; L1 3/1/2; B8 eligible: no
- at-name/denylist: flagged 1; L2 1/0/0; L1 1/0/0; B8 eligible: no

The evidence is weak at n=45. The brand rule flagged 0 leads in the sample, so its "yes" rests on no observed case.

## Gates (Appendix B9)

G1 PASS: second pass inserted 0, overture runs 2, duplicate groups 0/0/0.

G2 PASS: frame 440 vs protocol-literal 440, sha256 equal True.

G3 PASS: field-evidence failures 0.

G4 FAIL: 5 skipped leads with L2 qualified (required 0). Qualified among skipped leads with a decided L2: 5/9, Wilson 95% upper bound 81.1%. L2 unsure among skips: 3. By rule: duplicate address 3, shared domain 1, at-name 1.

G5 FAIL: source precision L1 yes/(yes+no) = 19/27 = 70.4% (Wilson 95% 51.5%-84.1%), unsure excluded 18. The cut is observed >= 80%.

G6 FAIL: review file g6_review.xlsx, sha256 b98e930d4a230ee7e5024412228a5d8eb3db75ca9d1b82b939b2a85349cb908b.

- 28 groups: one shop 16, different shops (false merges) 12, unsure 0, unanswered 0
- Numbers-differ sets: 0
- Not-clique sets: 1, of which one shop (missed merge) 1
- Total: false merges 12, missed merges 1

G7: by test (`eval/test_option_c.py`), not computed by the scorer. No G7 test output is recorded in this document.

Scorer result: RESULT FAIL: G4, G5, G6. Row-level output is in the git-ignored score folder for this graph run id.

## G6 review: judgment rules and breakdown

The reviewer applied the rules below. They are reviewer rulings made during the review, not protocol text.

- One shop means one physical storefront.
- The same business at two live addresses is two shops.
- A shop that moved is one shop when the columns show the move.

Breakdown of the 12 false merges, as scored:

- 7 are the same business at two different addresses.
- 4 are other: one nickname matched an out-of-business shop; one has no such business name; one address is a residence; one is two separate businesses where the first closed and a different barber later took the name and opened a new shop.
- 1 is set G20 (see the correction below).

## Post-hoc correction to G6

After the G6 result and the scorer run, the reviewer said set G20 should have been answered yes (same shop), not no.

- The saved review file was NOT changed (sha256 verified unchanged after the correction request).
- G6_RESULT.txt and the score output were NOT redone. The G6 figures above are the ones scored, before the correction.
- With the correction there would be 11 false merges.
- The gate result is FAIL either way.
- No rule or gate was changed.

## Phase status

- Gates G4, G5 and G6 failed on the Charlotte dev set. Per the protocol, a failed gate stops the phase.
- No rule was changed to pass a gate, and no gate rule is amended in this document.
- Nashville is sealed and untouched: no Nashville data was pulled, counted or viewed.
- Any rule change or amendment would be a separate dated amendment and is out of scope for this document.

## Known limits and disclosures

1. An option C site with no street number at an Overture shop's street and ZIP with the same name becomes a duplicate pair that intake skips as DUPLICATE_ADDRESS. It cannot happen on Charlotte (the option C count is 0 here); it is counted in the option C rehearsal.

2. A gpl: lead stores only its first phone.

3. An option C hit without a usable Place ID aborts the run; the fetcher must return None on failure.

4. Provenance: the first overture run's source_runs.code_commit says 78487a1 (amended away). The src/ files in 741dbae are byte-identical to what ran.

5. The labeled worksheet went through a CSV conversion. The freeze check verifies lead_key and order, but not that the source columns (name, address, phone and so on) are unchanged. Those columns are display-only for scoring (the join is by lead_key).

6. The Nashville draw must be a union of frame and option C leads. The Charlotte frame had no option C leads.

7. 27 partial-name lines are a known limit (settled, not reopened).

8. G6 answers sit on the first row of each set only. The summarizer's checks on the review file passed with problems 0.

9. The earlier accidental summarize run on the blank review file wrote nothing (unanswered sets).
