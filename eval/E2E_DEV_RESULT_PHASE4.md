# Phase 4 Charlotte dev result (contact, Appendix D)

Recorded: 2027-01-01

Verdict: D-G1 FAIL 17 of 21, D-G2 FAIL 3 of 13, D-G3 PASS, D-G4 PASS, D-G5 by test.

Recorded as measured. No gate, label or rule was changed after the result was seen.

## What this is

The one contact dev run set by D12, scored once, against the dev gate in `eval/E2E_PROTOCOL.md`, Appendix D (D11), as amended by D13 and D14.

Charlotte is the dev set: these are development numbers, never the source of a README or listing number. Counts, hashes, ids and paths only; no owner names, business names, lead keys, email addresses or web addresses.

## Provenance

- Branch: phase4-contact
- Run commit: 4bf3f99f37adc6c7cddfe2680b99c2a35aaa2fa1
- D14 commit: 77f6bbf. Protocol tags: e2e-appendix-d, e2e-appendix-d-v2 (D13)
- Graph run id: d-charlotte-1, lead set contact55, owner saved, contact live, verifier hunter
- One run, no resume, scored once
- Rows finished: 2027-01-01T14:35:12Z, 55 rows, all with code commit 4bf3f99
- Keys: 55, keys sha256: 4f235bd0a7c2a87065696c561584dd5a72d9cb99ed09f71c0f5fc64c297e8825
- Record sheet sha256: f2fbf1b6e4f5b8e7c8515a5cc36ac8b2b923c7f6717d4efc77ebe89e6920baa4
- Label sheet sha256: 0c722ab2c2bcab927ecad5c1697610db9ba42f5d79b0da724b161b59c5f432d4
- contact55.db sha256 from the build: b7feceb0a04d6aacd82e29f9cc3f05f70a7011a01afad601d8721e262031c17e
- contact55.db sha256 after the run and scoring: b43ee9d6716a6b2a9235405d9e0e58b8766c30847b9b6f4974bf781cc9141ab5 (the run wrote its rows to it)

## Cost

- $0
- Hunter credits: 11.5 of 40, 23 calls, both counting the one test call

## The run's own counts

| Item | Shops |
|---|---|
| Leads | 55 |
| Intake keep | 51 |
| Intake skip (brand) | 4 |
| Status ok | 55 |
| Errors | 0 |
| Contact results | 51 |
| Address delivered | 21 |
| Called email-ready | 17 |
| Conflicts | 1 |
| Site own | 25 |
| Site none | 14 |
| Site not permitted | 12 |

## Score

Labels: email found 31, none public 24, not determined 0.

| Outcome | Shops |
|---|---|
| correct | 17 |
| wrong | 4 |
| miss | 13 |
| correct blank | 21 |

### Precision

D9(f) limit, which applies to these figures and most of all to Overture only: a real address that the labeler could not find published counts as wrong.

| Delivered addresses | Precision |
|---|---|
| All | 17/21 = 81.0% (Wilson 95% 60.0%-92.3%) |
| Email-ready | 14/17 = 82.4% (Wilson 95% 59.0%-93.8%) |
| Site only | 1/1 = 100.0% (Wilson 95% 20.7%-100.0%) |
| Both the same | 2/3 = 66.7% (Wilson 95% 20.8%-93.9%) |
| Overture only | 14/17 = 82.4% (Wilson 95% 59.0%-93.8%) |

### Coverage, blanks and tags

- Coverage over email found: 17/31 = 54.8% (Wilson 95% 37.8%-70.8%)
- Correct blanks over none public: 21/24 = 87.5% (Wilson 95% 69.0%-95.7%)
- None public with Instagram not opened (D9(g)): 7
- Not determined: 0 shops, 0 of them with an address
- Tag agreement on correct deliveries: 12/17 = 70.6% (Wilson 95% 46.9%-86.7%); under "more emails", with no tag: 0

### Verifier, held, dropped, withheld

- Verifier status of the 21 delivered: valid 18, accept_all 3
- Withheld: 1 (invalid 1, claimed 0)
- Held: 2 (other domain 2)
- Dropped: 0
- Hidden addresses counted: 0

### Intake skips and errors

- Skipped by intake: 4, all brand, all 4 a miss
- Failed with an error: 0

### The 15 shops of the old n8n pipeline (also counted above)

correct 7, wrong 1, miss 5, correct blank 2.

## The 4 wrong deliveries

| Split | Counts |
|---|---|
| Label | none public 3, email found 1 |
| Source | Overture only 3, both the same 1 |
| Email-ready | yes 3, no 1 |
| Verifier status | valid 3, accept_all 1 |

## The 13 misses

| Split | Counts |
|---|---|
| Site code | own 4, not permitted 4, none 1, no contact result (intake skip) 4 |
| D-G2 code | no 6, left out (website) 1, no address labeled on the website on file 6 |
| Candidate | none 12 (4 of them intake skips), held 1 (other domain), withheld 0 |

## Gates (Appendix D, D11)

D-G1 FAIL: 17 of 21 correct. The cut is observed >= 90% with at least 10 delivered and scored.

D-G2 FAIL: 3 of 13 = 23.1% (Wilson 95% 8.2%-50.3%). The cut is 50%. Left out: website 2. Shops left out for robots.txt: 0, so the figure with them counted in is also 3 of 13.

D-G3 PASS: evidence failures 0.

D-G4 PASS: addresses called email-ready that break D8: 0. Not called email-ready though D8 allows it: 0.

D-G5: by test (`eval/test_score_e2e_contact.py`), not computed by the scorer.

## Overture rule (D11)

Overture only: 14 of 17, not below 80% and not fewer than 5 scored. Later runs go on delivering Overture-only addresses.

## Qualify (C23)

Any result that depends on qualify: "Q-G1 FAIL, Q-G2 FAIL".

## Limits

- Mail links and structured data: the stored excerpt is written by the code. There the evidence check rests on the page reader's own check that the address is in the page source.
- A web designer or agency that uses a webmail address cannot be recognised. An unknown platform is only held by the domain check.
- Addresses written by a script are neither collected nor counted.
- A name server that answers for domains that do not exist turns a "no" into a "yes".
- With qualify live too, each site is read twice. A read that hangs runs into the step's time limit.
- The terms of each shop's own site are not checked (D3).
- By the count of 2026-12-26, at most 17 of the 55 shops can be read from their own site, so D-G2 may fail whatever the code does (D11).
- D-G2: a robots.txt that cannot be used (server error, too large, bad redirect) is stored as "robots", like one that forbids the page. So that shop is left out of the gated figure and counted in the second one, and the stored result does not tell the two cases apart.
- Hand row 31 is a lead with a name only (D14). Both of its hand lines have a website, but neither is used, so its result is always blank.
- The labeler is not fully blind for 15 of the 55 (D10).
- An Overture-only address that the labeler could not find published counts as wrong (D9(f)).
- Two processes using one Hunter ledger at the same time do not see each other's calls.
- Hunter's page does not say whether failed calls are charged.
- D13: a claimed address stays in the git-ignored ledger and in source data already stored.
- Intake: for a matched shop outside the 440-row Charlotte file the brand is unknown, so the brand rule cannot skip it. The shared-domain and address-group flags are not computed for the 55.
- Only 22 of the 55 shops have a saved owner name, so the other 33 can only be tagged shop (D6).
- These are development-set numbers. Nothing from them goes on a listing or in the README.

## Output

Row-level output is in the git-ignored folder `data/e2e/charlotte/score_contact/d-charlotte-1/` (`rows.csv`, `summary.json`).
