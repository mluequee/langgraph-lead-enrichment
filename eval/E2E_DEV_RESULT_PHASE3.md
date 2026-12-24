# Phase 3 Charlotte dev result (qualify, Appendix C)

Recorded: 2026-12-24

Result: FAIL: Q-G1, Q-G2 (Q-G3, Q-G4 PASS; Q-G5 by test).

## What this is

The one dev run set by C14, scored once and recorded as measured, against the dev gate in `eval/E2E_PROTOCOL.md`, Appendix C (C13), as amended by C15 to C18.

Charlotte is the dev set: these are development numbers, never the source of a README or listing number. Counts, hashes, ids and paths only; no owner names, business names, lead keys, URLs or addresses.

## Provenance

- Branch: phase3-qualify
- Appendix C commit: e5392e2d65e3cd45b9c3675657b11e0f04f5e0e0, tag e2e-appendix-c
- C15 to C18, and code commit for the run and scoring: e58c30e676254af4e10921d8a2fc420e44bf918f, tag e2e-appendix-c-rulings, tree clean at run time
- Graph run id: c-charlotte-1, owner stub, qualify live, spend cap $4.00, not resumed
- Run time: 2026-12-24T19:18:25Z to 2026-12-24T19:19:55Z
- Database: schema 1 to 2 at the start of this run. Schema 1 copy made before anything opened it with the new schema: e2e_schema1_backup.db, sha256 18d14013d49a3803782d6807c0e2bad7f6d16a365890736bdefd994e6c2e8ff6. Every older row was unchanged after the run.
- Database after the run, sha256: 526d089efdcd1e137c4f3e8fe8b5ddd9a1afde2a6d2bdcb5724f0e768eb1e8da
- Keys: 45, keys sha256: 0998a7fe8fc2a274c4ec88ed30d993a5265bab7fabf7e0b37797d35966f85ef5
- sample.json file sha256: 511cd94e1deecfecd1f9522f77550e2e6cd2784b0868f3a635ca0bfc079d4a4d
- Sample sha256: 5a6decd234bb60c06d082f112949c324f07b31cfe0f2b7d95039e12963f5b367
- Frame sha256: d0d7eedf7e22a114cb231de99602cf71b548ca79612a9bbfdbe9986109254732
- Worksheet v2 sha256: c2e25e74b006503ef4b11462d6c1a27143ac3aba71d43443e62b5e4c32ef01fa, matches FREEZE_v2.txt

## Own-site count before the run (C14)

Made on 2026-12-24 at 18:56Z with no model call. It changed no gate, no rule and no decision to run.

| Item | Leads |
|---|---|
| Sample | 45 |
| Own website | 21 |
| Own website, readable | 10 |
| Readable and shows this shop (C2) | 8 |
| No website | 15 |
| Not permitted | 9 |
| Error | 0 |

Only a lead with a page that shows the shop can be called qualified, so at most 8 could be on this count. Q-G2 needs 10. It was known before the run that Q-G2 could not pass on this count.

Home page codes of the 11 own sites that could not be read (counted before the run, codes and sizes only):

| Code | Sites | Note |
|---|---|---|
| no_text | 4 | no words outside the scripts of the page |
| http_403 | 2 | |
| no_response | 2 | one domain did not resolve, one timed out |
| http_404 | 1 | |
| http_409 | 1 | |
| off_domain | 1 | redirects to another root domain (C15, a failed read) |

## Smoke test

One paid call on the built-in invented page: no model error, 5 claims, 0 dropped, all four tests pass, decision qualified. Model version returned: claude-sonnet-5. 2,598 tokens in, 325 out, $0.0084. It was not repeated.

## The run

- 45 leads: intake keep 44, skip 1 (closed)
- Qualify: qualified 0, not_qualified 1 (NO_STOREFRONT), unsure 43, no result 1 (the intake skip)
- Status: ok 2, needs_review 43, error 0
- Sites (44 leads): own 21, none 14, not permitted 9
- Model calls 8, model errors 0
- graph_results rows: 45

## Score

Truth (version 2 labels): qualified 19, not qualified 21, unsure 5.

| Truth | System qualified | System not_qualified | System needs_review |
|---|---|---|---|
| qualified | 0 | 0 | 19 |
| not qualified | 0 | 2 | 19 |
| unsure | 0 | 0 | 5 |

The 2 not_qualified are 1 by qualify and 1 by the intake skip.

- Precision of "qualified": 0 of 0, not defined, no interval
- Recall of "qualified": 0 of 19 = 0.0% (Wilson 95% 0.0%-16.8%)
- Qualified shops called not_qualified: 0
- Reason-code agreement, truth and system both not qualified: 1 of 2
- needs_review by first undecided test: barbershop 39, storefront 1, independent 2, operating 1, stage error 0

| Group | Leads | Truth q/nq/unsure | System q/nq/review |
|---|---|---|---|
| flag INTAKE_AT_NAME | 1 | 1/0/0 | 0/0/1 |
| flag INTAKE_SHARED_DOMAIN | 5 | 1/4/0 | 0/1/4 |
| flag INTAKE_DUPLICATE_ADDRESS | 2 | 1/1/0 | 0/0/2 |
| no flag | 37 | 16/16/5 | 0/1/36 |
| site own, readable | 10 | 5/4/1 | 0/1/9 |
| site own, not readable | 11 | 5/4/2 | 0/0/11 |
| site none | 14 | 6/6/2 | 0/0/14 |
| site not permitted | 9 | 3/6/0 | 0/0/9 |
| no qualify result | 1 | 0/1/0 | 0/1/0 |
| truth DUPLICATE_ADDRESS | 0 | 0/0/0 | 0/0/0 |
| site shows a different address | 2 | 1/1/0 | 0/1/1 |

Reads and claims:

- Leads with a failed required read: 13
- Failed pages: no_text 6, no_response 2, robots 2, http_403 2, http_404 1, http_409 1, off_domain 1
- Claims dropped: wording 10, address 2, quote 1
- Page text cut: 0 leads
- Called qualified after a model error: 0

## The 8 leads the model read

Counted from the stored rows after scoring. Informational, not a gate.

| Test | Pass | Fail | Undecided |
|---|---|---|---|
| barbershop | 4 | 0 | 4 |
| storefront | 3 | 1 | 4 |
| independent | 2 | 1 | 5 |
| operating | 0 | 0 | 8 |

Both fails are on the one lead called not_qualified. The other 36 kept leads had no page that shows the shop, so no model call was made for them.

## Gates (Appendix C, C13)

Q-G1 FAIL: 0 of 0. No qualified call at all is a fail. The cut is observed >= 80%.

Q-G2 FAIL: 0 of 19. The cut is 10 or more.

Q-G3 PASS: evidence failures 0.

Q-G4 PASS: qualified after a failed required read 0. With no qualified call it could not fail.

Q-G5: by test, not computed by the scorer. On 2026-12-24, at the code commit above, all 41 test files passed, among them `eval/test_qualify_rules.py` (523 checks, 0 failed) and `eval/test_qualify_stage.py` (282 checks, 0 failed).

Scorer result: RESULT FAIL: Q-G1, Q-G2. Row-level output is in the git-ignored folder score_qualify for graph run c-charlotte-1.

## Cost and model

- The run: $0.1199, 8 calls, 29,304 tokens in, 6,128 out, 0 calls with unknown cost
- Smoke test: $0.0084
- Total: $0.1283
- Model version returned: claude-sonnet-5 on all 8 calls

## How to read this result (disclosures)

1. The 45 were already seen and used to set rules, so the result shows nothing about generalization.

2. The labels are the version 2 labels: post-hoc and not blind (B11(d)).

3. The labeler could use evidence the system may not read.

4. Phase 2 source precision is on record as 62.5% (B12(e)).

5. The result shows low coverage, not wrong "qualified" calls: none was made, so precision was not measured.

6. Two limits are visible. Sources: 36 of 44 kept leads had no readable page of their own that shows the shop. Evidence: on the 8 leads that were read, operating passed on none. C6 passes only on a dated post on the shop's own site, and its stated limit expected many operating shops to be unsure.

7. Whether the 13 dropped claims were dropped correctly was not checked.

8. Order of steps: the database copy, the keys file and the own-site count were made before the smoke test. The build plan lists the smoke test first.

9. The own sites were requested two more times before the run, to count the codes above. No page text, name or URL was printed. No code, rule or number was changed after the counts.

## Phase status

- Gates Q-G1 and Q-G2 fail on the Charlotte dev set as measured. A failed gate stops the phase (C14).
- No rule, number, label or gate was changed to pass a gate.
- Phase 4 would need its own amendment.
