# Phase 3b Charlotte informational run (qualify, C19 to C24)

Recorded: 2026-12-26

**Informational and post-hoc. No gate verdict.** The phase 3 result stands as recorded: **Q-G1 FAIL, Q-G2 FAIL** (`eval/E2E_DEV_RESULT_PHASE3.md`, tag `e2e-phase3-recorded`). This run does not rescore, replace or soften it.

## What this is

The one informational Charlotte run allowed by C23, run once and scored once. C19 to C24 were written after the phase 3 result was seen, and the 45 leads had already been used to set rules. The numbers show how the changed code behaves on leads it was changed for. They show nothing about new leads and are never the source of a README or listing number.

Counts, hashes, ids and fixed codes only; no owner names, business names, lead keys, URLs, addresses or quotes.

## Provenance

- Branch: phase3-qualify
- Code commit: 065f1ce147a88815f57d086409111566dc925e34, tree clean at run time
- Graph run id: c-charlotte-2-info, owner stub, qualify live, spend cap $1.00, not resumed
- Run time: 2026-12-26T14:38:22Z to 2026-12-26T14:39:18Z, exit 0
- Checks before the run: all 43 test files exit 0, E2E frozen check PASS, name scan PASS (0 tier 1 hits)
- Database: schema 2 to 3 at the start of this run. Schema 2 copy: e2e_schema2_backup.db, sha256 526d089efdcd1e137c4f3e8fe8b5ddd9a1afde2a6d2bdcb5724f0e768eb1e8da, the hash in the phase 3 result. Compared with that copy, every older row is unchanged except the schema version number.
- Database after the run, sha256: 205cb7cf6820f6253f47c9fe9a78adf1487b4d23f1432d37cefa005666d1b2af
- Keys: 45, keys sha256: 0998a7fe8fc2a274c4ec88ed30d993a5265bab7fabf7e0b37797d35966f85ef5, the same as c-charlotte-1
- Worksheet v2 sha256: c2e25e74b006503ef4b11462d6c1a27143ac3aba71d43443e62b5e4c32ef01fa, matches FREEZE_v2.txt

## Spend

- $0.0737 of the $1.00 cap: 7 model calls, 23,370 tokens in, 2,694 out, 0 calls with unknown cost
- Model errors: 0. Model version returned: claude-sonnet-5 on all 7 calls

## Decisions

45 leads: intake keep 44, skip 1 (closed).

| Qualify decision | Leads |
|---|---|
| qualified | 0 |
| not_qualified | 0 |
| open_not_proven | 1 |
| unsure | 43 |
| no result (the intake skip) | 1 |

Final status: ok 2, needs_review 43, error 0.

Against the version 2 labels (the intake skip counts as not_qualified):

| Truth | System qualified | System not_qualified | System needs_review | System open_not_proven |
|---|---|---|---|---|
| qualified (19) | 0 | 0 | 18 | 1 |
| not qualified (21) | 0 | 1 | 20 | 0 |
| unsure (5) | 0 | 0 | 5 | 0 |

- "Qualified" calls: 0, so precision is not defined (0 of 0)
- Recall of "qualified": 0 of 19 (Wilson 95% 0.0%-16.8%)
- Qualified shops called not_qualified: 0
- Evidence check failures: 0. Qualified after a failed required read: 0 (with no qualified call it could not be otherwise)
- needs_review by first undecided test: barbershop 40, independent 2, storefront 1, operating 0

## open_not_proven

**1 lead. Its label: qualified 1, not qualified 0, unsure 0. Not qualified by reason code: none.**

It is not a "qualified" call: under Appendix A2 the lead is unsure on test 4, and it counts as not qualified in the numbers above (C19(c) and (e)). One lead cannot show how often the label would keep a closed shop.

## Operating values (C19(a))

| Value | Leads |
|---|---|
| confirmed_open | 0 |
| no_closing_signs | 6 (1 open_not_proven, 5 unsure on another test) |
| not_checked | 38 |
| unclear | 0 |
| closed | 0 |
| Total with a qualify result | 44 |

Of the 7 leads the model read, 6 are no_closing_signs and 1 is not_checked (a required page could not be read). The other 37 had no page that shows the shop, so no model call was made.

## The 7 leads the model read

| Test | Pass | Fail | Undecided |
|---|---|---|---|
| barbershop | 4 | 0 | 3 |
| storefront | 4 | 0 | 3 |
| independent | 2 | 0 | 5 |
| operating | 0 | 0 | 7 |

## Dropped claims (C21)

12 claims on 5 leads. All 12 are stored, and the stored rows match the counts.

| Claim type | wording | address | Total |
|---|---|---|---|
| SALON_SUITE | 3 | 0 | 3 |
| SALON_SERVICES | 3 | 0 | 3 |
| LOCATION_COUNT | 2 | 0 | 2 |
| SINGLE_BARBER | 2 | 0 | 2 |
| OWN_SPACE | 0 | 2 | 2 |
| Total | 10 | 2 | 12 |

No CLOSED or MOVED claim was dropped. Whether the 12 were dropped correctly was not checked.

## Review queue (C22)

- 43 rows, one for each needs_review lead. The open_not_proven lead has none.
- Reason codes: UNSURE on all 43, QUALIFY_READ_FAILED as well on 12
- Rows with at least one proven test: 4. Rows with none: 39
- Tests proven, in leads: barbershop 3, storefront 3, independent 1, operating 0
- Link to check: stored website 23, social page 14, page that shows the shop 6
- Reviewer decisions entered: 0

## Change from c-charlotte-1

This is not a controlled comparison. The rules changed, the sites were requested again on another day, and the model was called again.

| Item | c-charlotte-1 | c-charlotte-2-info |
|---|---|---|
| Qualified | 0 | 0 |
| Not_qualified by qualify | 1 | 0 |
| open_not_proven | did not exist | 1 |
| Unsure | 43 | 43 |
| Intake skip | 1 | 1 |
| Model calls | 8 | 7 |
| Spend | $0.1199 | $0.0737 |
| Tokens in / out | 29,304 / 6,128 | 23,370 / 2,694 |
| Storefront passes | 3 | 4 |
| Operating passes | 0 | 0 |
| Own sites, readable | 10 of 21 | 10 of 21 |
| Leads with a failed required read | 13 | 12 |
| Failed pages with no text | 6 | 4 |
| Claims dropped: wording / address / quote | 10 / 2 / 1 | 10 / 2 / 0 |
| Review queue rows | did not exist | 43 |

The other failed-page counts are the same in both runs. Claim types cannot be compared: c-charlotte-1 stored drop reasons only.

Two leads changed decision:

1. **unsure to open_not_proven (1 lead).** Its four test results are the same in both runs: the first three pass and operating is undecided. The change is the C19 rule. The amendment had predicted 1 such lead from the stored claims of c-charlotte-1.
2. **not_qualified to unsure (1 lead, label not qualified).** Its home page gave no response this time, so nothing was read. This is a failed read, not a rule change. The system has one correct not_qualified call fewer than in c-charlotte-1.

One more test result changed without changing a decision: storefront went from undecided to pass on 1 lead, and that lead stays unsure on barbershop. The quote it passes on holds no address under the phase 3 rules and one under C20(b) (a house number with a hyphen and a letter). No storefront pass in this run rests on the cross-street rule, C20(a).

## How to read this result

1. No gate is passed or failed here. Q-G1 and Q-G2 stand as FAIL, and any later result that depends on qualify states both (C23).
2. Coverage is still the limit: 37 of 44 kept leads had no readable page that shows the shop.
3. The model returned no DATED_POST claim, kept or dropped. Operating therefore passed on no lead, and nothing could be called qualified.
4. The queue is 43 leads, 39 of them with nothing proven. Working it is close to qualifying by hand.
5. One site that did not answer removed a decision. Which sites answer on a given day moves the counts by a lead or so, apart from any rule.
6. The labels are the version 2 labels: post-hoc and not blind (B11(d)).

Row-level output is in the git-ignored folder score_qualify for graph run c-charlotte-2-info.
