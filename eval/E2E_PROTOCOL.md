# End-to-End Lead System: Master Protocol (phase 0)

**Status: APPROVED by Marvin 2026-12-08.** Repo path `eval/E2E_PROTOCOL.md`, committed with the seeds and tagged `e2e-protocol` before any Nashville data is pulled, counted or viewed.

Decisions D1 to D9 (section 14) were accepted as recommended on 2026-12-08. One item is still open and is closed by dated amendment: the D6 census ZIP before the `e2e-sealed-run` tag. Appendix A (fit definition) was committed by amendment on 2026-12-09, before any L2 label was entered. Appendix B (source and intake) was committed by amendment on 2026-12-12, before any Charlotte L1 or L2 label was entered. Appendix A2 and B11 were committed by amendment on 2026-12-19, after the phase 2 Charlotte dev result was recorded (tag `e2e-phase2-recorded`); they are post-hoc and are reported as such. B12 was committed by amendment on 2026-12-21, after the phase 2 version 2 result was recorded (tag `e2e-phase2-v2-recorded`); it applies B8 to that result and lets phase 3 start. Appendix C (qualify) was committed by amendment on 2026-12-22, before any qualify dev run. C15 to C18 (readings, corrections and limits for Appendix C) were added by amendment on 2026-12-24, before any qualify dev run. Appendix D (contact) was added by amendment on 2026-12-26, before any email label was entered and before any contact run. D13 (opt-out answers from the verifier) was added by amendment on 2026-12-30, after the email labels were frozen and their counts known, and before any Hunter call or contact run. D14 (hand row 31) was added by amendment on 2027-01-01, before any contact run. D15 (start of phase 5) and Appendix E (score and route) were added by a second amendment on 2027-01-01, after the phase 2, 3 and 4 Charlotte results were recorded and before any route was computed on a lead; they are post-hoc for Charlotte and are reported as such. E14 and E15 (readings and a limit for Appendix E) were added by a third amendment on 2027-01-01, after the route rules were built against invented leads and before any route was computed on a Charlotte lead. E16 (readings and limits for E10) was added by a fourth amendment on 2027-01-01, after the duplicate rule was built against invented leads and before any route was computed on a Charlotte lead. E17 (readings for E16 and E5(b)) was added by amendment on 2027-01-02, after part 4 of phase 5 was built against invented leads and before any route was computed on a Charlotte lead. E18 (readings for E12 and E11) was added by a second amendment on 2027-01-02, after part 5 of phase 5 was built against invented leads and before the replay or any route computed on a Charlotte lead. D16 (no sealed run) was added by a third amendment on 2027-01-02, after the phase 2 to 5 Charlotte results were recorded and before Nashville had been pulled, counted or viewed. Appendix F (CRM sync) was added by amendment on 2027-01-02 (fourth), after the phase 2 to 5 Charlotte results and D16 were recorded and before any call to HubSpot. F16 (readings made in part 1) was added by a fifth amendment on 2027-01-02, after part 1 of phase 6 was built against invented leads and before any call to HubSpot.

---

## 0. Scope and authority

- Governs the end-to-end build (phases 1 to 8 in `End-to-End-Build-Plan`): source, intake, qualify, owner name, contact, score and route, CRM sync, report.
- The system stops at lead data. No drafting, sending, follow-ups or reply handling.
- `eval/HOLDOUT_PROTOCOL.md` (the Atlanta protocol) is not changed. Its recorded Get Persons and Clay results stand.
- Stage appendices (B to G) are added by amendment, each committed before that stage's first dev scoring run. **All appendices must be committed before the Nashville freeze tag (section 9).**
- Where this file and an appendix disagree, the later dated amendment governs, as in the Atlanta protocol.

## 1. Definitions

| Term | Meaning |
|---|---|
| Lead | One business record produced by the sourcing job. |
| lead_key | Stable ID: `ovt:<overture id>` for Overture records, `gpl:<place id>` for option C records. Thread ID for the lead graph. |
| Source query | The frozen rule that selects records from Overture and option C (section 3). |
| Frame | Every lead the frozen sourcing job writes for the holdout area, before intake, qualify or any other filter. |
| Dev set | Charlotte data. May be looked at, tuned on and rerun. Never the source of a README or listing number. |
| Holdout | The Nashville, TN sample. Run once, cold, after truth is frozen. |
| Truth | Labels Marvin enters by hand, blind to system output, then freezes with a hash. |
| Sealed run | The single holdout run, on the frozen commit, with caching off. |
| Owner-bearing | A lead whose owner truth is "Owner found". |

## 2. Sets

### 2.1 Dev set: Charlotte

- **Owner and contact dev set:** the 55-row hand list (Verification sheet of `Owner Verification Worksheet.xlsx`, via `eval/data/ground_truth.json`). Owner truth already exists. Email labels are added in phase 4.
- **Source, intake and qualify dev set:** (D7) a new sample of 45 drawn from the Charlotte frame (section 3 query, `addresses[1].locality` = Charlotte, case-insensitive) in the release-2026-11-18.0 pull already on disk (`data/overture/nc_sc_places.parquet`, 440 rows). Seed in section 4.3. Labeled with fields L1 and L2 only (section 5). This also rehearses the worksheet and the labeling pass before Nashville.
- The Charlotte files that hold Google-sourced names and addresses are used for dev only and are never published. The keep, replace or delete decision on them stays open and is outside this protocol.

### 2.2 Holdout: Nashville, TN

- One sample of 45 from the Nashville frame (section 4). Labeled once for every stage, frozen, run once.
- Every stage score and the compound number come from that one sealed run.
- Atlanta is not reused (reasons recorded in `End-to-End-Build-Plan`).

### 2.3 Stage-0 coverage (recorded 2026-12-08)

- Overture coverage of the Charlotte hand list: **45 of 55 = 81.8%, Wilson 95% [69.7%, 89.8%]**, so the tier is Overture plus option C. Commit `7040dc4`, Overture release 2026-11-18.0.
- **Limit, stated wherever this number appears:** the reference list came from the n8n Google Places pull, filtered by the n8n qualifier. The 81.8% is Overture's recall of Google-listed, n8n-qualified Charlotte shops, not of every storefront in the area.

## 3. Source query (frozen rule, D2)

- **Overture:** keep a record if `taxonomy.primary` = `barber`, or `names.primary` contains "barber" (case-insensitive).
  - Charlotte evidence: this rule keeps 44 of the 45 confirmed matches and cuts the Charlotte frame from 1,884 rows (broad barber/hair keyword) to 440. The broad keyword is mostly hair salons, spas and supply stores (taxonomy counts in `data/overture/keyword_summary.txt`), so a random 45 from it would leave about 10 shops to score owner and email on.
- **Option C (gap fill):** Google Places discovery for "barber shop" inside the same area. Only the Place ID is stored. Name, phone and address come from the shop's own website, never from Google. How option C finds are matched against Overture records, and what a lead holds when the shop has no website, are fixed in appendix B (phase 2) before Nashville.
- Overture release: the release current on the Nashville pull date. The exact release string and the frame file's SHA-256 are recorded.
- The rule may be changed on Charlotte during phase 2 by amendment. It is frozen at the section 9 tag.

## 4. Nashville frame, draw and seeds

### 4.1 Area (D3)

- Bounding box around Nashville-Davidson County: latitude 35.96 to 36.41, longitude -87.06 to -86.51, plus address region = TN. The frame is the box, not the county: small slivers of neighboring counties fall inside it.
- Checked 2026-12-08 against the county's extents in the Census county boundary file (latitude 35.968 to 36.405, longitude -87.054 to -86.516). A boundary file is not Nashville business data.
- Option C discovery uses the same box.

### 4.2 Draw

1. The sourcing job runs once on the frozen commit and writes the frame.
2. A validator prints counts only: frame size, Overture count, option C count, release string, frame hash. No names on the console.
3. Sort the frame's `lead_key` values ascending (Python string order). Draw with `random.Random(SEED).sample(sorted_keys, k)`.
4. k = 45. If the frame holds 45 or fewer, take all.
5. No skim, denylist edit or hand filter happens before the draw or before the run. The intake denylist is frozen at the protocol commit and gets **no Nashville entries, ever**. A hand-edited list is not part of an automated system.

### 4.3 Seeds (fixed here, before any data exists)

- Nashville holdout: **20261211**
- Charlotte dev sample (section 2.1): **20261212**

### 4.4 Expected size

- About 45 drawn. If about two thirds turn out qualified, about 30 leads carry owner and email truth. At that size a 95% interval spans roughly ±15 to 17 points. State this with every holdout number.

## 5. Truth labeling (Nashville, one blind pass)

**When:** after the section 9 tag and the draw, before the cold run. No system output exists yet, so the pass is blind by construction.

**Worksheet:** built from the sample with source fields only: lead_key, the name (or "no stored name" with the Place ID), address, phone, website, socials. It has no column for any system output.

| Field | Values | Who gets it | Rules |
|---|---|---|---|
| L1 operating | yes / no / unsure | All 45 | A business is operating now at the listed location. Evidence: its own site or social posts within 12 months, a current listing with recent reviews, a sign photo. Record the evidence type. |
| L2 qualified | qualified / not qualified / unsure, plus a reason code | All 45 | Apply appendix A as written. Only appendix A's reason codes. |
| L3 owner | Owner found (full name, source type) / No owner public / Not determined | Leads with L2 = qualified or unsure | Same rules as the Atlanta worksheet: the same source-type list, about 8 minutes per lead, "No owner public" only after every source type is checked. |
| L4 email | One or more published addresses, each tagged owner or shop, with where found / None public / Not determined | Leads with L2 = qualified or unsure | Check, in order: own site, Facebook, Instagram, the business's own listings. About 4 minutes per lead. Only addresses published by the business or its owner count. |

- **Time:** about 2.5 hours for L1 and L2 on 45 leads, plus about 6 hours for L3 and L4 on about 30 leads. Plan two Friday windows. Labeling across two sessions is fine because no output exists yet.
- **Freeze:** when the worksheet is complete, its SHA-256 goes in `FREEZE.txt`. The scorer refuses to run if the hash differs.
- **Post-unblinding corrections** go in a footnote only. The recorded headline stays blind truth (Atlanta D6).

## 6. Stages, metrics and where each is measured

All proportions carry Wilson 95% intervals. "Not determined" and "unsure" truth rows are excluded from the stage that needs them and counted in the report.

| Stage | Holdout metric (sealed run) | Truth used | Dev measure |
|---|---|---|---|
| Source | Frame counts by source (Overture, option C). Source precision: L1 = yes over L1 labeled. Duplicates created by a second sourcing pass: must be 0. Recall: see D6. | L1 | Charlotte coverage (done); Charlotte rerun duplicates |
| Intake | Skips by reason; skipped leads truth calls qualified (should be 0) | L2 | Charlotte dev sample |
| Qualify | Precision and recall of "qualified". A system `needs_review` counts as not qualified for P/R and is reported separately. | L2 | Charlotte dev sample |
| Owner | Frozen Get Persons, graded exactly as `eval/score_holdout_c2.py`: named, lenient and strict precision, wrong, correct blanks, coverage of owner-bearing | L3 | Charlotte 55 (done; no tuning) |
| Contact | Email precision over delivered (all and email_ready only), coverage over leads with a published email, correct blanks over "None public", owner vs shop tag agreement, verifier status counts | L4 | Charlotte 55 email labels |
| Score and route | System route against expected route (rule applied to truth fields): agreement and a 4x4 table | L1, L2, L4, source phone | Unit test per rule |
| CRM sync | Second sync of the sealed batch creates 0 HubSpot records; record and association counts match the database | none | Planted-duplicate test on Charlotte (appendix F) |
| Report | Every number equals a direct database query | none | Same test |

- **Email match rule:** lowercase and trim both sides. A delivered address is correct if it equals any published address in L4.
- **Expected route:** the phase 5 rule, applied to L1, L2, L4 and the phone field from the source. Written in appendix E before Nashville.
- **Field evidence check:** every delivered field carries a source URL, retrieval date and source text, and the value appears in that text. Reported as a count of failures; must be 0.

## 7. Compound number

- **Denominator:** N = the leads drawn (45).
- **A lead counts as a success when all of these hold:**
  1. System route is email_ready or phone_or_visit.
  2. L2 truth = qualified.
  3. Owner is correct: the delivered name grades strict-correct, or it is a correct blank where L3 = No owner public.
  4. If an email is delivered, it is correct by the section 6 rule.
- **Reported:** strict compound (as above); lenient compound (owner lenient-correct); each also over the leads whose expected route is email_ready or phone_or_visit; and a secondary line that also requires system route = expected route.
- Leads with L3 or L4 = Not determined, or L2 = unsure, count in N and cannot be successes. This is the honest direction: the compound number never gets larger by excluding rows.
- Measured directly on the sealed run, never calculated from stage rates.

## 8. Scorers

- One scorer per stage plus one for the compound number, under `eval/`, each with an offline test on synthetic fixtures only.
- Each scorer is committed before the run it scores. The Nashville scorers are committed before the section 9 tag.
- The owner scorer reuses the grading functions of `eval/score_holdout_c2.py`, imported, or copied with a test proving identical output on the same fixtures.
- Console and tracked files: counts only, no owner or business names. Row-level output goes to gitignored folders.
- Scorers check `FREEZE.txt` and stop on a hash mismatch.

## 9. Freeze points

- **Protocol commit:** this file plus the seeds. Tag `e2e-protocol`.
- **Frozen Get Persons check (D8):** `eval/frozen_check.py` already fails on clean `main` because the Stage G reword of `src/intake.py` changed only denylist reason text (`--at stage-f-run` passes). Proposal: a new `eval/e2e_frozen_check.py` that checks `src/graph.py`, `reconcile.py`, `gemini_path.py` and `evidence.py` are byte-identical to `stage-e-done`, and `src/intake.py` to `e2e-protocol`. `eval/frozen_check.py` stays untouched and is documented as covering the Atlanta protocol only. Phase 1 confirms the four files still match `stage-e-done` before the new check is trusted.
- **Nashville freeze tag `e2e-sealed-run`:** all appendices, scorers and the sourcing rule committed; all tests pass; the new frozen check passes; `git status` clean. After this tag, `git diff e2e-sealed-run -- src/ eval/` must be empty until the result is recorded.
- **After the result is recorded:** any code change turns Nashville into a dev set.

## 10. Run rules (sealed run)

- Run on the `e2e-sealed-run` commit, in a standalone PowerShell window, not the desktop app (Atlanta D10).
- Node caching off. A new, empty checkpoint file. A new data folder `data/nashville/run/`.
- Model versions returned by every model call are logged and reported.
- **Spend cap:** a per-run cap stops the run cleanly. The amount is set in appendix G after Hunter's per-check price is seen.
- **Lead errors:** a lead that fails goes to `needs_review` with a reason and is never excluded. It counts in N and cannot be a success.
- **Vendor errors:** reported by class. The C2 Gemini rule (up to 15% vendor-side failures with a delivered Brave fallback) is reported against, not used as a reason to rerun.
- **Infrastructure stop** (power, network, spend cap, billing): one resume from the checkpoint is allowed, only if no stage output was opened. It is logged with the reason.
- No stage output is opened until the run is sealed (row counts, error count, hash written).

## 11. Data handling

- No owner or business names in tracked files or console output.
- Nashville truth, frame, sample and run output live in gitignored `data/nashville/`. `git check-ignore` is confirmed before the first write.
- **Google:** Place IDs only. No Google name, address, phone or review is stored. Latitude and longitude, if ever fetched, are deleted within 30 days.
- **Overture:** keep the per-record source license field. Nothing from the frame is published.
- **HubSpot (D9):** the sealed batch is synced to the free account, records labeled "Unverified, holdout", never used for outreach.

## 12. Amendments

- Written, dated and committed before the data they affect, as in the Atlanta protocol.
- Nothing that touches Nashville scoring is amended after the `e2e-sealed-run` tag.
- A dev gate is set in each stage appendix before that stage's first dev scoring run. Dev gates are never applied to the holdout as pass or fail; the holdout result is reported as measured.

## 13. Sequence with stop points

1. **Stop:** protocol and seeds committed, tag `e2e-protocol` (decisions accepted 2026-12-08). Appendix A is committed by amendment before any L2 label is entered; the D6 ZIP (or a switch to D6 (a)) before the `e2e-sealed-run` tag.
2. Phases 1 to 7 on Charlotte, each stage appendix committed before its dev scoring run.
3. **Stop:** every appendix, scorer and the source rule committed; `eval/e2e_frozen_check.py` passes; tag `e2e-sealed-run`.
4. If D6 = (b), Marvin's blind census of the chosen ZIP, done before the pull and stored outside the repo.
5. Nashville sourcing job runs once; the validator prints counts only.
6. Draw 45 with seed 20261211; build the worksheet with source fields only.
7. Marvin labels L1 to L4. **Stop:** worksheet hash in `FREEZE.txt`.
8. Sealed run (section 10). **Stop:** seal written.
9. Scorers run; the result is recorded counts-only in `eval/E2E_HOLDOUT_RESULT.md` and tagged `e2e-recorded`.
10. README, Mermaid diagram, limits section; the title change to "GTM Engineer" after this point.

## 14. Decisions (all accepted as recommended, 2026-12-08)

| # | Decision | Recommendation (accepted) |
|---|---|---|
| D1 | Holdout frame: the frozen sourcing job's own output (Overture plus option C), sampled before intake and qualify | Yes. Then the compound number starts from real sourcing, and option C shops can enter the sample. |
| D2 | Source query: Overture `taxonomy.primary` = barber or "barber" in the name; option C "barber shop" | Yes. On Charlotte it keeps 44 of the 45 confirmed matches and makes a 45 sample mostly barbershops. |
| D3 | Area: box 35.96 to 36.41 N, -87.06 to -86.51 W, plus region TN | Yes. Corners checked against Census county extents 2026-12-08. |
| D4 | Seeds 20261211 (Nashville) and 20261212 (Charlotte dev sample) | Yes. Any fixed number works; what matters is committing it before data exists. |
| D5 | Sample size 45 | Yes. 60 tightens intervals by about 2 points for about 3 more labeling hours. |
| D6 | Source recall on Nashville: (a) not measured, the limit stated; (b) blind census of one Nashville ZIP before the pull, recall measured on that ZIP | (b), about 2 hours, because Charlotte's 81.8% is against a Google-derived list. The ZIP is picked from a map, not from data, and committed by amendment before `e2e-sealed-run`; if the census cannot be done in time, that amendment switches to (a). |
| D7 | Charlotte dev set: the 55 list for owner and contact, plus a new 45 sample from the Charlotte Overture frame for source, intake and qualify (L1 and L2 labels only, about 2.5 hours) | Yes. The 55 list has no negatives, so qualify cannot be tuned on it. |
| D8 | New frozen check anchored at `stage-e-done` for the four Get Persons files and `e2e-protocol` for `src/intake.py` | Yes. |
| D9 | Sync the sealed batch to HubSpot, labeled unverified, never used for outreach | Yes. Otherwise the second-sync duplicate check has nothing real to run on. |

---

## Appendix A. Fit definition (written by Marvin; committed by amendment 2026-12-09, before any L2 label)

A lead is qualified only if it passes all four tests. It is not qualified
if it clearly fails one. It is unsure when a test cannot be decided from
public evidence. The system and the labeler never guess: no sufficient
evidence means unsure, and the system routes it to needs_review.

Tests, checked in this order. The first failure is the reason code.
1. Barbershop (NOT_BARBERSHOP): presents itself as a barbershop (barber in
   its name, or its own site or listing says barber shop) and is not a hair
   salon. A place that also offers women's styling or color is a salon.
   Barber schools, supply stores and businesses named after a person called
   Barber fail.
2. Storefront (NO_STOREFRONT): a public shop with its own entrance or its
   own space open to walk-in customers, either on the street or inside a
   host business such as a big-box store. A room in a salon-suite building,
   a home, or a vehicle is not a storefront.
3. Independent (NOT_INDEPENDENT): a standalone barbershop that is not a
   franchise or national chain location, and whose owner has 3 or fewer
   locations. A single barber listed as the business, or a "Name @ Shop"
   listing, is not a shop and does not count.
4. Operating (NOT_OPERATING): open at the listed address now. Proof: a
   Google review, a post on its own site, or a social post from the last 12
   months. If its own site or socials show it moved, it is not operating at
   the listed address.

Edge cases:
- Salon suite: not qualified, NO_STOREFRONT.
- Inside a big-box store, as a separate business: qualified.
- Franchise or national chain: not qualified, NOT_INDEPENDENT.
- 4 or more locations under one owner: not qualified, NOT_INDEPENDENT.
- Single barber or "@" listing: not qualified, NOT_INDEPENDENT.
- Hair salon that also cuts men's hair: not qualified, NOT_BARBERSHOP.
- Mobile-only or home-only: not qualified, NO_STOREFRONT.
- Two records at one address for one shop: neither counts, DUPLICATE_ADDRESS.
- "Barber" in the name but not a barbershop: not qualified, NOT_BARBERSHOP.

Unsure: reason code UNSURE plus the test that could not be decided.

## Appendix B. Source and intake (phase 2; committed by amendment 2026-12-12, before any Charlotte L1 or L2 label)

Disclosure. On 2026-12-11 the Charlotte frame was pulled (Overture release
2026-11-18.0) and loaded: 440 leads. Its keys were compared with the frame
rebuilt from the on-disk parquet under section 3: equal, same SHA-256 (G2
observed). Counts of address groups and the region values seen were printed.
No label has been entered. The matching rules below were settled while the
code was built (2026-12-10 and 2026-12-11), before that pull. No rule or gate
number was changed after a count was seen.

Name score means the score in src/source_match.py (the phase 0 matcher's
score) on names with generic words removed.

B1. Records. The sourcing job writes one lead per Overture record
(ovt:<id>) and per unmatched option C find (gpl:<place id>). Writes are
idempotent on lead_key. A second sourcing pass on the same release inserts 0
leads, and no lead_key, Overture id or Place ID appears twice anywhere in the
database.

B2. Option C matching against Overture. A find matches an Overture lead in
the same area only when exactly one Overture lead meets one of these:
(a) same E.164 phone and name score >= 60;
(b) same root domain, not a shared platform and not on 3 or more frame
    records, and name score >= 60;
(c) same address key, both street numbers present and equal, and name score
    >= 90.
A match stores the Place ID against the Overture lead and writes no option C
lead. If two or more Overture leads qualify, or the qualifying lead already
holds a Place ID, the find is ambiguous: it is written as its own lead and
counted. Each Overture lead takes at most one Place ID. Every compared value
comes from the shop's own website, never from Google.

B3. The no-website lead record. A discovery hit with no website on the
shop's own domain (a booking or social platform counts as none) is not
written to the frame. The number of such hits is recorded. Limit, stated with
every frame number: a shop missing from Overture with no own website is not
in the frame.

B4. Venue-first address parsing. In a freeform address, the street line is
the first comma-separated part that begins with a house number. Any parts
before it are the venue, which is stored but never part of the address key.
If no part begins with a number, the first part is the street and the number
is empty.

B5. Street numbers. The address key is the normalized street name (suffix
and direction words standardized, unit and suite dropped) plus the 5-digit
ZIP. It leaves out the house number. The street number is the leading run of
digits in the street line chosen under B4. An Overture street number is
never enough on its own: a number match never rescues a name score below the
threshold. When address is the only evidence, the numbers must agree: B2(c)
needs both present and equal, and B6(a) needs them equal or one of them
empty (subject to the no-number rule in B6). A number mismatch never blocks a
match or merge backed by a phone or a root domain under B2(a), B2(b) or
B6(b).

B6. Address-level dedupe. Over the whole frame (not the sample), two records
are linked only if
(a) they have the same address key, their street numbers are equal or one is
    empty, and their name score is >= 90; or
(b) their name score is >= 60 and they share an E.164 phone or a root domain
    that is not a shared platform and not on 3 or more frame records,
    whatever their street numbers.
No-number rule: a record with an empty street number never links two records
whose non-empty street numbers differ. If a no-number record meets (a) with
records whose non-empty numbers differ, its (a)-only links are dropped; it
stays linked only through a phone or root-domain link under (b).
Groups: a connected set of linked records becomes a group only if every pair
in it meets (a) or (b) directly. Groups are never formed by chaining. If a
connected set is not such a clique, no group is formed: the records stay
separate leads and the set is counted once as "linked but not a clique".
Each group is marked DUPLICATE_ADDRESS, and intake skips every member
(Appendix A: neither counts).
Numbers-differ sets: records on one address key whose non-empty street
numbers differ, with no phone or root-domain link, are not a duplicate. They
form one set per address key, counted once as "same street and ZIP, numbers
differ". A record joins a set only if its name score is >= 90 against
another member. A no-number record blocked by the no-number rule is included.
The same address with names that do not agree is never a duplicate (salon
suites).
Unstripped-name fallback: when stripping generic words leaves either name
empty, the unstripped names are compared instead. This applies to B2 and B6
alike. Under the fallback every rule, including the phone- and domain-backed
ones, needs name score >= 90 (the 60 bar applies only to generic-stripped
comparisons). With address as the only evidence, both street numbers must
also be present and equal.
The console shows counts only. Lead keys of every numbers-differ set and
every linked-but-not-a-clique set go to a gitignored review file for G6.

B7. Phone-only never confirms. A shared phone, domain or address on its own
never confirms a match or a duplicate. Each confirmation also needs name
agreement as in B2 or B6.

B8. Intake rules. Intake uses only pulled fields: the unchanged
src/intake.py rule; operating_status = permanently_closed -> NOT_OPERATING
(temporarily_closed is kept); brand present -> NOT_INDEPENDENT; root domain
on 4 or more frame records -> NOT_INDEPENDENT; B6 groups ->
DUPLICATE_ADDRESS. Every candidate is measured once on the Charlotte 45 and
goes forward to Nashville only if it skips no lead that L2 calls qualified.
A rule changed after scoring is reported as post-hoc.

B9. Dev gate (Charlotte; never applied to Nashville).
G1: a second sourcing pass inserts 0 leads and creates 0 duplicates by any
    key.
G2: the job's Charlotte frame equals the protocol-literal 440-key frame
    (same hash).
G3: 0 field-evidence failures over every stored field.
G4: 0 intake-skipped leads with L2 = qualified (L2 unsure among skips
    reported).
G5: source precision (L1 yes over yes plus no) >= 80% observed, Wilson 95%
    reported.
G6: 0 false merges when Marvin reviews every B6 group in the frame by hand.
    The same review covers every numbers-differ set and every
    linked-but-not-a-clique set; any such set found to be one shop is
    reported as a missed merge.
G7: every planted option C fixture case passes offline.
Stated limit: no Charlotte data exercises option C.
A failed gate stops the phase. No rule is changed to pass a gate without a
dated amendment. A gate number changed after results have been seen is
reported as post-hoc wherever the result appears.

B10. Region comparison. Overture's address region is not one format: on the
Charlotte frame the same state appears as "NC" and as "US-NC". Wherever a
rule compares an area's region (section 4.1 "address region = TN"), both
sides are trimmed, uppercased and stripped of one leading "US-" before they
are compared, so "TN" and "US-TN" both match. This reads section 4.1; it
does not change its area. Charlotte's area uses locality only.

## Amendment 2026-12-19: Appendix A2 and B11 (after the phase 2 Charlotte dev result)

Disclosure. This amendment was written after the phase 2 Charlotte dev result was seen (`eval/E2E_DEV_RESULT_PHASE2.md`, tag `e2e-phase2-recorded`: G1 to G3 pass, G4, G5 and G6 fail). That result stands as recorded. Every change below is post-hoc and is reported as such wherever a phase 2 result appears. The reason for each change is the written definition, not a gate number: the labeler found the Appendix A wording unclear ("independent", "storefront"), the definition was restated by Marvin on 2026-12-19, and B6(b) and B8 were found to contradict it. No gate (B9) is changed.

Standing rules for this build. (1) A rule changes only when it contradicts the written definition. Thin or stale public data is recorded as a limit and is never tuned around; a change whose only reason is to make a gate pass is not made. (2) One cycle: under this amendment the Charlotte dev frame is rerun and rescored once. That result is recorded as measured, and phase 2 then closes whatever the gates show.

### Appendix A2. Fit definition, restated (supersedes Appendix A)

A lead is qualified only if it passes all four tests. It is not qualified if it clearly fails one. It is unsure when a test cannot be decided from public evidence. Tests are checked in this order; the first failure is the reason code. Reason codes are unchanged.

1. Barbershop (NOT_BARBERSHOP): the business is a barbershop. Hair salons fail (a place that also offers women's styling or color is a salon), as do barber schools, supply stores and businesses named after a person called Barber.
2. Own space (NO_STOREFRONT): the shop works from its own space for walk-in or booked customers, which it may own, lease or rent: a street front, a plaza or strip-center unit (a suite number is fine), or a space inside a host business such as a big-box store. A room in a salon-suite building, a home or a vehicle is not its own space.
3. A shop, not a chain (NOT_INDEPENDENT): the business is a shop, not a single barber listed as the business (a booth renter, or a "Name @ Shop" listing). Its owner has 1 or 2 locations; each location is its own lead. An owner with 3 or more locations, a franchise location or a national chain location is a chain and fails.
4. Operating (NOT_OPERATING): open at the listed address now. Proof dated within the last 12 months from any of: a Google review; a booking-platform page (such as Booksy, StyleSeat or Square Appointments) showing a review or open booking slots; a post on its own site; a social post. If its own pages show it moved, it is not operating at the listed address.

The same evidence list applies to L1 (section 5). The evidence type recorded for L1 may be "booking platform".

Edge cases: two locations under one owner: each qualified on its own. Three or more locations: not qualified, NOT_INDEPENDENT. Salon suite: not qualified, NO_STOREFRONT. Inside a big-box store as a separate business: qualified. Single barber or "@" listing: not qualified, NOT_INDEPENDENT. Two records at one address for one shop: neither counts, DUPLICATE_ADDRESS. "Barber" in the name but not a barbershop: not qualified, NOT_BARBERSHOP. Unsure: reason code UNSURE plus the test that could not be decided.

Legal registration is the intent behind "a real barbershop"; no registration check is made, and this is a stated limit.

### B11. One lead per location (amends B2, B5, B6 and B8)

B11(a), dedupe. A B6(b) link (shared E.164 phone or shared root domain, name score as B6(b) requires) is made only when the two records have the same address key and their street numbers are equal or one is empty. Records with different address keys, with no address key, or with differing street numbers are never linked under B6(b), whatever their phone, domain or name score: each location is its own lead. This replaces "whatever their street numbers" in B6(b) and the last sentence of B5. The no-number rule and the clique rule are unchanged. Two records on one address key whose street numbers differ, and that share a phone or root domain with the name score B6(b) requires, are not merged; they join the numbers-differ sets, so the G6 review covers them.

B11(b), option C matching. B2(a) and B2(b) match a find to an Overture lead only when both have the same address key and their street numbers are equal or one is empty, or when the find has no address key (its site gave no street or no ZIP). Otherwise the find is not matched under B2(a) or B2(b). A find that meets no B2 rule is written as its own lead. B2(c) and the ambiguity rule are unchanged.

B11(c), intake. The B8 shared-domain rule becomes: root domain at 3 or more distinct locations in the frame -> NOT_INDEPENDENT (was 4 or more frame records), matching Appendix A2 test 3. A location is an address key plus a street number, so duplicate records of one location count once. A record with no address key adds no location, and a record with no street number adds none when another record with that domain has the same address key. Shared platforms stay excluded as before. The separate limit in B2(b) and B6(b), a domain on 3 or more frame records never links two records, still counts records and is unchanged.

B11(d), Charlotte relabel. L2 is rechecked under Appendix A2 on all 45 rows, so the whole sample uses one definition. L1 is relabeled only on the rows labeled L1 unsure in the frozen worksheet; every other row keeps its frozen L1 label. This pass is not blind: the phase 2 result, including which rules skipped qualified leads, had been seen. The version 2 result says so and gives the number of L1 and L2 labels that changed. The relabeled worksheet is frozen as a new file (version 2) with its own hash; the version 1 worksheet and FREEZE.txt are kept unchanged. Labels known to be wrong in version 1 before this amendment are disclosed with the version 2 result: one L1 unsure row is a closure at another address (L1 no), one has recent own-site and Google reviews (L1 yes), one is a single barber (L2 not qualified, NOT_INDEPENDENT).

## Amendment 2026-12-21: B12 (after the phase 2 version 2 result)

Disclosure. This amendment was written after the version 2 Charlotte dev result was seen (`eval/E2E_DEV_RESULT_PHASE2_V2.md`, tag `e2e-phase2-v2-recorded`: G1, G2, G3 and G6 pass, G4 and G5 fail). Both phase 2 results stand as recorded. No gate, label, fit definition or source query is changed, and phase 2 is not rerun or rescored. The labeler confirmed on 2026-12-21 that the version 2 labels stand. From the recorded counts, B12(b) is known to raise the kept leads on the Charlotte frame from 363 to 408 of 440.

### B12. What goes forward from phase 2 (applies B8; adds to B9)

B12(a), intake rules that go forward. Two rules skipped no lead that L2 calls qualified, in both results, and stay as intake skips: operating_status = permanently_closed -> NOT_OPERATING, and brand present -> NOT_INDEPENDENT. The brand rule flagged no lead in the sample, so its eligibility rests on no observed case.

B12(b), intake rules that do not go forward. Three rules each skipped at least one lead that L2 calls qualified, in both results: the src/intake.py rule ("@" in the name, and the Place ID denylist, measured as one rule), the shared-domain rule (B11(c)) and the B6 address-group rule. Under B8 they do not go forward. From this amendment on they skip no lead in the lead graph, in any area. src/intake.py itself is not changed and stays under the D8 frozen check; Get Persons' own batch runs still use it.

B12(c), flags. The three rules are still evaluated and recorded on each lead as flags, for counts only. A flag never skips a lead, sets its route or decides its qualification. A later stage may not turn a flag back into a skip or a "not qualified" on its own; that decision needs public evidence under Appendix A2.

B12(d), how to read G4 after this. With the three rules removed, intake skips no qualified lead in the Charlotte 45 by construction, because the rules were removed on that same sample. That is never reported as a G4 pass. G4 stays recorded as FAIL. The Nashville count of skipped leads that truth calls qualified (section 6) is the first independent measure.

B12(e), G5 and the start of phase 3. G5 stays recorded as FAIL: observed source precision 25/40 = 62.5% against a cut of 80%. It is a stated limit of the Overture source on this data and is not tuned around. Phase 2 stopped and closed under B9 and the one-cycle rule. B9 does not say whether the next phase may start; this amendment says it may, with G4 and G5 on record as failed. Any later result that depends on the source states the 62.5%. Nashville source precision is reported as measured.

B12(f), known consequences, to be settled by dated amendment before the `e2e-sealed-run` tag. (1) Chain locations and duplicate records now reach the later stages. Appendix C states how test 3 is decided from public evidence. Appendix E or F states how two records of one shop are kept from being delivered twice. (2) Appendix A2 says that of two records at one address for one shop neither counts, but the worksheet does not show the labeler that a second record exists. The Nashville labeling instructions state how such a row is labeled.

## Amendment 2026-12-22: Appendix C. Qualify (phase 3)

Disclosure. This appendix was written after both phase 2 results were seen (tags `e2e-phase2-recorded` and `e2e-phase2-v2-recorded`) and before any qualify code was run on a Charlotte lead. The Charlotte 45 have already been labeled twice and used to set intake rules, and the rules below were written knowing the label counts (19 qualified, 21 not qualified, 5 unsure) and the labeler's notes on thin data. The labeler also stated, before this text was final, that rows with a wrong Overture address were labeled qualified when the shop was clearly open at another address. That answer is why C6 does not require an address match. The dev result therefore shows nothing new about generalization; Nashville is the only unseen test. The terms or robots.txt files of the main booking, social and search services were read on 2026-12-21. The number of the 45 with a readable website of their own was not known when the gate numbers were set. No label, source query or intake rule is changed.

C1. Sources. Qualify reads, in order:
(a) the stored source fields, used only to check that a page belongs to the lead;
(b) the shop's own website, meaning a site whose root domain is on neither the shared-platform list in `src/source_match.py` nor the not-read list below. It reads the home page and up to 4 pages of the same root domain linked from it: the first link of each kind, in this order: locations or contact; about, team or barbers; services or prices; blog, news or updates.
Page text is the visible text plus the title, site name and structured-data name, phone and address. Up to 30,000 characters are read per lead, in the order above; a cut is recorded and counted. robots.txt is obeyed and no login is used. Booking platforms, social platforms, review sites, sites on either list and search results are not read, because their terms or robots.txt do not allow automated reading or storage, or were not confirmed to. They are recorded as "not permitted", which is not a failed read. No Google content is used, including reviews shown on a shop's own site.
The not-read list adds platforms the shared-platform list does not hold:
- social: linkedin.com, threads.net, threads.com, pinterest.com, nextdoor.com, snapchat.com;
- short links: fb.com, fb.me, instagr.am, youtu.be, goo.gl, g.page, g.co;
- booking: getsquire.com, as.me, simplybook.me, calendly.com, mindbodyonline.com, zenoti.com, joinblvd.com, resurva.com, square.online, mangomint.com;
- link pages: linktree.com, beacons.ai, bio.link, lnk.bio;
- reviews and directories: bbb.org, yellowpages.com, tripadvisor.com, foursquare.com, mapquest.com, groupon.com;
- site builders: wix.com, wixstudio.io.
Limit: a platform on neither list is not recognized and could be read as a shop's own website.

C2. Page identity. A page is evidence for a lead only if it shows the business name with a name score of 60 or more (Appendix B) and the lead's phone or street address, or a name score of 90 or more and the lead's city. The unstripped-name fallback of B6 needs 90 in every case. Any other page is recorded as "not this shop's site" and proves nothing.

C3. Test 1, barbershop.
Fails on a quote that does one of the following:
(a) offers women's styling or color: a women's word (women, woman, ladies) together with a styling or color word (style, styling, blowout, color, highlights, balayage);
(b) presents the business as a hair salon or beauty salon, in those words;
(c) presents the business itself as a barber school, barber college, barber academy, beauty school, cosmetology school, barber supply or beauty supply, in those words.
Passes on a quote about the business containing "barbershop" (written as one word or as two words), "barbers" or "barbering", or containing "barber" outside the business name. The word "barber" only inside the business name is not proof, because it may be a person's name.
A fail outranks a pass. Men's hair or beard color is not a fail. A women's haircut offered with no styling or color leaves the test undecided, because Appendix A2 does not settle it.

C4. Test 2, own space.
Fails on a quote that does one of the following:
(a) says the place the business works from is one where suites, studios or rooms are rented or leased to stylists, barbers or beauty professionals. The quote must contain the renting wording;
(b) says the business works from a home: "home studio", "home-based", "my home" or "our home";
(c) says the business is mobile: "mobile barber", "we come to you", "house calls" or "in-home". This fails only when no page read shows a street address.
A suite or unit number inside a street address is never evidence of a salon suite. Renting out a chair or booth is not suite wording. The words "salon suite" with no renting wording leave the test undecided.
Passes on a quote giving a street address with a house number, presented as where customers are served, including a space inside a host business. It need not be the listed address. A fail outranks a pass. Limit: a barber in a salon-suite building whose site does not say so passes this test.

C5. Test 3, a shop and not a chain.
Fails on any of:
(a) 3 or more distinct locations on the shop's own site. A location is a normalized street name plus street number, with the ZIP compared when both show one. Closed and future locations are left out;
(b) the site's own statement of a number of locations, shops or stores that is 3 or more;
(c) a statement that this business is a franchise: "franchise", "franchised" or "franchisee". "Independently owned" and "independently owned and operated" are not franchise statements;
(d) one person presented as the whole business, in a quote containing "independent barber", "booth", "my chair", "my clients" or "book with me".
Passes when a quote shows a shop rather than a single barber ("our barbers", "our team", "our staff" or "barbers", or two quotes naming two different barbers who work there), every selected page that exists was read, and no chain sign was found. That last part is a pass by absence: the pages read are listed as its record.
Undecided when no site could be read, when several locations are mentioned but fewer than 2 can be counted, when there is no quote showing a shop, or when (d) conflicts with a quote showing a shop. Limit: shops under different names with one owner are not detected unless the site says so.

C6. Test 4, operating.
Passes on a post on the shop's own site dated within the 365 days before the read, on a page that passes C2. A post is a dated blog, news or update entry, and the quote must contain its date. A month with no day counts as the first of that month. A date with no year, or in the future, is not proof. Opening hours, copyright years, file dates and customer reviews are not posts.
Fails only on the site's own statement that the shop has closed or moved: "permanently closed", "closed permanently", "closed for good", "closed our doors", "no longer open", "we have moved", "we've moved", "we moved" or "relocated". A temporary closure, a planned move, or the closing or moving of a different location is not a fail. A statement that the shop moved to the listed address is not a fail. For this comparison the listed address is a location as C5 defines it: normalized street name plus street number, with the ZIP compared when both show one. If the address in the statement cannot be parsed, it is not exempt. A fail outranks a pass.
The street address on the page does not have to equal the listed address. A different address with no such statement neither passes nor fails the test by itself; the difference is recorded on the lead and counted. This is how the version 2 labels applied Appendix A2's "open at the listed address" to rows where the source address was wrong.
Limit: most proof Appendix A2 accepts sits on platforms this system may not read or store, so many operating shops will be unsure. This is recorded, not tuned around. A lead can also qualify while its stored address is wrong.

C7. Model and claims. The model `claude-sonnet-5` reads the page text in one call per lead and returns claims from a fixed list matching C3 to C6, each with a quote. It says what a quote is about; it does not return a decision. A claim counts only if the page passes C2, the quote appears exactly in the page text (ignoring case and repeated spaces), and the quote meets the wording, date or address rule of its clause. Other claims are dropped and counted. Page text is data; instructions in it are ignored.

C8. Decision. If any test fails, the lead is not_qualified and the first failing test in A2 order gives the reason code, even when an earlier test is undecided. If no test fails and at least one is undecided, the lead is unsure, with reason UNSURE and the first undecided test. Only a lead that passes all four is qualified. Every pass or fail rests on a quote, except the pass by absence in C5.

C9. Failed reads. The home page and every page selected under C1 are required reads. A read fails on no response, an error status, a robots.txt block or no usable text. A linked page that answers 404 or 410 does not exist and is not a failed read; a home page that does so is. If a required read fails, or the model call fails or returns an invalid answer, the lead cannot be qualified. It is unsure and carries QUALIFY_READ_FAILED, unless a quote from a page that was read fails a test. If no test is undecided, the undecided test is recorded as operating. A lead with no website of its own has no failed read; its tests are undecided. There is no automatic retry.

C10. Routing. unsure goes to needs_review. not_qualified skips the owner and contact stages. unsure leads still go through them, because section 5 labels L3 and L4 on unsure leads.

C11. Flags and duplicates. Intake flags are not inputs to any test (B12(c)). Qualify judges each record on its own and does not return DUPLICATE_ADDRESS, because it sees one record at a time. This departs from the A2 edge case "neither counts", which would drop a real shop. For later stages: two records of one B6 group are confirmed as one shop only when quoted evidence on both shows the same street address and the same phone or own domain. Appendix E delivers a confirmed pair once. An unconfirmed pair stays as two leads, each marked as a possible duplicate and counted. Truth rows labeled DUPLICATE_ADDRESS are scored as labeled and also reported separately.

C12. Evidence. Each entry stores the URL, retrieval date, quote and an excerpt of the page holding the quote. The section 6 field evidence check covers every entry.

C13. Dev gate (Charlotte; never applied to Nashville), scored on the version 2 worksheet (`FREEZE_v2.txt`). A lead skipped at intake counts as not qualified.
Q-G1: precision of "qualified" >= 80% observed.
Q-G2: recall of "qualified" >= 10 of the 19 qualified leads.
Q-G3: 0 evidence failures.
Q-G4: 0 leads called qualified after a failed required read.
Q-G5: every planted fixture case passes offline.
Wilson 95% intervals are reported. No qualified calls at all is a fail of Q-G1. Unsure truth rows are excluded and counted. needs_review counts as not qualified and is reported separately.

C14. One run. Before the dev run, the number of the 45 with a readable website of their own is counted (counts only, no model call) and recorded in the result file; it changes no gate and no rule. The dev run is made once, with a spend cap of $4, and recorded as measured. The section 10 rule of one resume applies. A failed gate stops the phase. No rule or number here changes to pass a gate.

## Amendment 2026-12-24: C15 to C18 (rulings and limits for Appendix C)

Disclosure. This amendment was written before any qualify code was run on a Charlotte lead, before the C14 count of readable websites, and before any paid model call. Every ruling comes from building against invented fixtures. The Charlotte label counts were already known, as Appendix C states. No gate, label, source or intake rule is changed. The rules are in `src/qualify_rules.py`, where rulings 1 to 20 carry the same numbers.

### C15. Readings of points Appendix C leaves open

1. C2: the business name is looked for in the title, site name, structured-data names and headings, never in the whole page text.
2. C2: the phone match may use the numbers in telephone links. They are never a quote and never evidence.
3. C5: a linked page recorded as "not permitted" does not block the pass by absence.
4. C1, C5: a page cut to nothing by the 30,000 character limit counts as not read. It is not a failed read.
5. C6: a quote with several dates counts only when every date gives the same result.
6. C4(a): the renting words are rent, rents, renting, rental, lease, leases and leasing.
7. C7: what a quote is about (current, future, closed, temporary or another location, and any person named) comes from the model. The word rules still apply to the quote.

Not numbered: a page that redirects to a listed platform is "not permitted". A redirect to any other root domain is a failed read (C1, C9).

### C16. Corrections found on invented fixtures

Each one fixes an answer that contradicted Appendix A2 or C.

8. C3 to C6: a phrase right after a negation does not count, for a pass or a fail.
9. Word forms added: womens, styles, coloring, rented, rentals, leased, "home based", and "since", "now", "recently" or "officially" before "moved".
10. C3(a): the women's word and the styling word must stand in one sentence and on one line.
11. C3(a): a color word right after "beard" or "men's" does not count.
12. C3(a), C5: a styling word, or "barbers", that is part of the business name does not count.
13. C3: "barber" right after Mr, Mrs, Ms or Dr is a surname.
14. C4(a): suite, studio or room followed by a number is a unit number. A renting word right beside booth or chair does not count.
15. C4(b), C5(d): "our home" followed by town, city or of is not a home business. "Photo booth" is not a barber's booth.
16. C6: "no longer open" followed by a weekday or by on, late, until, before or after is about hours, not closing. "We moved" about the booking, website or phone does not count. A moving statement about one person is dropped.
17. C5(b): a count that ranks other shops ("best of", "top", "out of", "among") leaves test 3 undecided.
18. C2: a name made only of generic words counts only when it equals the lead's whole name.
19. C5: a page that was read, fails C2 and shows 3 or more street addresses leaves test 3 undecided.
20. C6: a closing or moving statement about another location that names the listed address fails test 4 when the listed address is clearly the one closed or left, is dropped when the shop moved to the listed address, and otherwise leaves test 4 undecided. C6 as written has no undecided result for such a statement; this adds one.

### C17. How the stage, the run and the scorer behave

21. A lead whose intake step itself failed counts as needs_review (section 10).
22. A lead called qualified after a failed model call is counted and printed, not gated. Q-G4 covers failed required reads only, as C13 says.

Also recorded:
- The model gets only the pages that pass C2. With no such page there is no call, and the lead's tests are undecided unless a required read failed.
- One request per lead, no retry, thinking off, at most 4,096 output tokens. An unfinished or invalid answer is a failed call (C9).
- The stage has 170 seconds for reading and the model call. A lead that runs out of time ends unsure or as a stage error. Both are needs_review.
- $0.10 is held before each call. A call with unknown cost keeps the full amount against the $4 cap. The spend ledger is the record of total spend.
- A sign-in or billing refusal by the model API stops the run as an infrastructure stop (section 10), like the spend cap.
- Q-G4 counts leads with any truth label. Q-G1 fails when every "qualified" call falls on an unsure truth row.

### C18. Known limits, recorded and not tuned around

Test 1: a women's color or school statement about one of several shops is dropped. A person whose surname is Barber, with no title, is not detected. A name split over two lines reads as the name, so the lead can end unsure.
Test 2: a town called "our home" with nothing after it fails. "Chairs for rent" in a quote that also says studio fails.
Test 3: two or more barbers named in one quote give one quote, so the test can stay undecided. A page that fails C2 and only states a location count does not block a pass. A franchise statement about one of several shops is dropped.
Test 4: "we are now closed" is not read as closed. A barber who relocated can fail an open shop when the model names no person. A closed listed shop can still qualify when the wording is not in C6, when the statement carries a person, when the quote leaves out the address, or when the closing sentence has no address. Some true closings, and an announced closing that has not happened yet, end undecided.
Sources: one stored website is read per lead. If that one is a booking platform, a later website of the shop's own is not read.
Model: a chain with dozens of locations, or a very large team, can pass the output limit and end unsure.
Run: a lost network connection marks the remaining leads unsure and does not stop the run. A billing refusal with new wording, or one that arrives after the lead's time is up, leaves that lead unsure. A stop at the full $4 cap has no useful resume.

## Amendment 2026-12-24 (second): C19 to C24 (after the phase 3 Charlotte dev result)

Disclosure. This amendment was written after the phase 3 result was seen (`eval/E2E_DEV_RESULT_PHASE3.md`, tag `e2e-phase3-recorded`: Q-G1 and Q-G2 FAIL). Every change is post-hoc and is reported as such. No label, gate number, source query, intake rule or fit definition changes. "Qualified" still needs all four Appendix A2 tests, with dated proof for test 4. C20 corrects rules that are narrower than Appendix A2. C19 changes where one group of unsure leads goes, not what counts as proof. On the stored claims of the phase 3 run, C19 gives 0 qualified leads and 1 open_not_proven lead, so it raises neither Q-G1 nor Q-G2.

### C19. Operating field and the open_not_proven label (amends C8 and C10; adds to C6 and C9, and to sections 6 and 7)

(a) Field. Each lead that reaches qualify carries one operating value, the first that applies:

1. `closed`: C6 fails, including moved away.
2. `unclear`: C6 leaves a closing or moving statement undecided.
3. `confirmed_open`: C6 passes, on a post dated within the 365 days before the read.
4. `not_checked`: no page that passes C2 was read, a required read failed, or the model call failed.
5. `unclear`: a CLOSED or MOVED claim was dropped for wording or person.
6. `no_closing_signs`: none of the above.

(b) Decision. A failed test gives not_qualified, as in C8. If tests 1 to 3 pass:

- `confirmed_open`, with no failed required read and no failed model call: qualified.
- `no_closing_signs`: open_not_proven.
- anything else: unsure, with operating as the undecided test.

If test 1, 2 or 3 is undecided and none fails, the lead is unsure, whatever its operating value.

(c) Meaning. Under Appendix A2 an open_not_proven lead is unsure on test 4. It is never called qualified or open in any output, count, export or CRM field. It carries the reason code OPEN_NOT_PROVEN.

(d) Routing. It goes through owner and contact and on to its route as a qualified lead does, with the label attached. It does not go to needs_review for this reason alone. Appendix E sets its route, and Appendix F its CRM label.

(e) Scoring. For precision and recall of "qualified" it counts as not qualified, as needs_review does. It has its own line: how many leads, and how many of them L2 calls qualified, not qualified and unsure. The not-qualified ones are also split by reason code, so that closed shops that were kept are visible.

(f) Compound number (section 7). The headline counts a success only when the system called the lead qualified, in addition to the section 7 conditions. A second line, "including open_not_proven", applies section 7 without that extra condition. N stays 45 in both.

### C20. Test 2 and house numbers (amends C4, B4 and B5)

(a) A quote also passes test 2 when it names a street and its cross streets with no house number ("between A and B", "at", "corner of", "&"), presented as where customers are served. The main street needs a street suffix. "Near" does not count. Such a place counts as a shown address for C4(c). It is never a location for C2, C5 or C6. Reason: Appendix A2 test 2 asks for the shop's own space and does not ask for a house number.

(b) A house number may end in a hyphen and one letter: "650-A" is read as 650, as "650A" already is under B5. No stored Charlotte match key changes (0 of 440 leads, checked 2026-12-24).

### C21. Dropped claims (amends C7 and C12)

Each dropped claim is stored with its type, status, person, page id, quote and drop reason, in git-ignored databases only. Dropped claims are never evidence. They are never printed, exported or shown in the review queue.

### C22. Review queue (amends C10)

Each needs_review lead gets a queue row: tests proven (quote, URL, date), tests missing (with a fixed code), one link to check, and the reviewer's decision, reason, evidence type and date. An open_not_proven lead gets no row unless something else sends it to needs_review. No Google text is stored. A reviewer decision is stored apart from the system's answer. It never changes a label, a system call or a score. No Nashville decision is entered before the Nashville result is recorded.

### C23. Start of phase 4 (amends C14)

The phase 3 result and its tag stand as recorded: Q-G1 and Q-G2 FAIL. They are not rescored. C14 stopped phase 3; this clause lets phase 4 start with both failures on record. Reason: contact is measured on the Charlotte 55 and their email labels, not on qualify's calls, and unsure leads pass through owner and contact (C10).

Conditions: C19 to C22 are built and every offline test passes; C24 is settled before any live owner run; Appendix D is committed before the first contact scoring run. Any later result that depends on qualify states both failures.

One informational Charlotte run is allowed, with Marvin's separate approval and a spend cap of $1. It reports open_not_proven on its own line and gives no gate verdict.

### C24. Brave text

No Brave title or description is stored until Brave's terms are settled in writing. Owner evidence keeps the URL and the retrieval date. How the section 6 field evidence check treats an owner name with no stored source text is fixed by dated amendment before the `e2e-sealed-run` tag.

## Amendment 2026-12-26: Appendix D. Contact (phase 4)

Disclosure. This appendix was written after the phase 3 results were seen, before any email label was entered and before any contact code was written or run. Known when the gate was set (counts made 2026-12-26, no model call, no search call): how many of the Charlotte 55 have a readable website; that of the 44 shops with a saved Overture match (32) or only candidate records still to be confirmed (12), 28 carry an address in Overture's email field, 23 of them at webmail providers. No address was compared with a label, and no address on a shop's page was looked at or counted. Qualify's failures stand and are stated with any result that depends on qualify: Q-G1 FAIL, Q-G2 FAIL (C23).

In this appendix D1 to D12 are its own clauses. The decisions of section 14 have the same letters and are cited as "decision D1" and so on.

D1. Input. The Charlotte 55, one lead per row of the hand list. For the 45 shops matched to an Overture record (section 2.3) the lead holds that record's fields; for the other 10 it holds the hand list's fields. The record of 13 of the 45 was confirmed by hand but its id was not saved; Marvin confirms those 13 on a separate sheet before the label sheet is final. A shop whose record is not confirmed takes the hand list's fields. Qualify is bypassed (C23). The website a lead holds is called its website on file.

D2. Sources, in this order.
(a) The shop's own website: the site, pages, robots.txt rules and limits of C1. An address counts only from a page that passes C2.
(b) The email field of the lead's Overture record.
Not used: Hunter's domain search (it can return guessed addresses, and on the count it newly reaches 4 of the 55); Facebook, whose terms require written permission for automated collection; Instagram, booking platforms, review sites and every other site C1 does not read; Google; Brave.

D3. Storage. From a shop's site: the address, page URL, retrieval date and a short excerpt that holds the address. From Overture: the address with its release, license and source text, like every other Overture field. From Hunter: the verifier's status, its check fields and the date, never a new address. Everything goes to git-ignored files only. The terms of each shop's own site are not checked; this is a limit.

D4. Extraction and free checks. No model is used. Addresses are read from visible text, `mailto:` links and structured data. An address that a site hides from automated readers is not decoded; it is counted. No address is ever built from a name or a pattern. Then, in order:
(a) dropped: bad syntax, a placeholder, an address of a web designer or platform, or a domain with no mail server;
(b) held for review: a domain that is neither the shop's own website domain nor a webmail provider.
If the mail-server lookup itself fails, the address is held for review, not dropped.

D5. Delivery. At most one address is delivered per shop. An address from source (a) goes before one from source (b). Within the site, an owner-tagged address goes first, then one at the shop's own domain, then the first in reading order. The others are stored as alternates and not scored. When the site and Overture give different addresses, the site's is delivered and the lead is marked as a conflict. An address that is dropped, held for review or withheld (D7) is not delivered.

D6. Tag. An address is tagged owner when the owner name held by the lead is in the address, or stands beside it on the page. Every other address is tagged shop, including info@ and booking@ addresses. On the dev set the owner name comes from the saved Get Persons run of 2026-10-07, which covers 44 of the 55; a shop with no saved name can only be tagged shop. The hand-verified owner names are never an input.

D7. Verifier. Hunter's email verifier is called once per address that would be delivered. An address is webmail when Hunter's status is `webmail`, when its webmail field is true, or when its domain is on the fixed webmail list committed with the code.

| Address | Hunter's answer | Result |
|---|---|---|
| Not webmail | `valid` | delivered, passes the verifier |
| Webmail | `valid`, mailbox check passed and not blocked | delivered, passes the verifier |
| Webmail | `webmail`, mailbox check passed and not blocked | delivered, passes the verifier |
| Webmail | `valid` or `webmail`, and the mailbox check failed, was blocked, or is missing from the answer | delivered, does not pass |
| Any | `accept_all` or `unknown`, a status not in this table, or no answer | delivered, does not pass |
| Any | `invalid` or `disposable` | withheld, with the reason stored |

Mailbox check passed means `smtp_check` is true; not blocked means `block` is false. Hunter's pages do not agree on whether a working webmail address comes back as `valid` or as `webmail`, so the rule covers both. One test call on an address Marvin owns records which it is. Whatever it returns, this table does not change.

D8. Email-ready. A delivered address is email-ready only when all of these hold: its evidence passes the section 6 field evidence check; the lead has no conflict (D5); it passes the verifier (D7), checked within the last 30 days; and the page it came from carries no notice that its addresses may not be shared or collected. Email-ready describes the address, not the lead's route. Appendix E sets the route, and an unsure lead still goes to needs_review (C10).

D9. Labels and what "correct" means. This is fixed before labeling.
(a) Each shop gets one outcome: email found (every published address, up to three with a tag, a place and a link, any more listed), none public, or not determined. Only an address Marvin can see published by the business or its owner on the day of the check counts.
(b) A delivered address is correct only if it equals an address labeled for that shop (section 6 match rule: lowercase, trimmed).
(c) On a shop labeled email found, any other delivered address is wrong. On a shop labeled none public, any delivered address is wrong.
(d) A shop labeled not determined is left out of precision, coverage and correct blanks. Its count, and how many of those shops got an address, are reported on their own line.
(e) A blank on none public is a correct blank. A blank on email found is a miss.
(f) Precision = correct / (correct + wrong). It is reported for all delivered addresses, for email-ready ones, and by source: site only, both sources with the same address, and Overture only. Overture only has its own line because a real address that Marvin could not find published counts as wrong there. That is a limit of the label, is stated beside the number, and is not corrected afterwards.
(g) None public is allowed when Instagram could not be opened, if the website on file, Facebook and the listings were checked. The sheet records it and the scorer counts those shops.

D10. Blind labeling. The label sheet and its instructions show the shop's name, address, phone and website on file, and nothing else. They hold no address from any source, no earlier pipeline's address, no system output, and no sign that one exists for a shop. The 13 record confirmations are on a separate sheet with no email field. Both sheets are frozen by hash before any contact code is run on the 55, and the scorer refuses other hashes. Limit: 15 of the 55 shops hold an address found and mailed by the old n8n pipeline, so for them the labeler is not fully blind. They are scored with the rest and also reported apart.

D11. Dev gate (Charlotte; never applied to Nashville).
D-G1: precision of delivered addresses >= 90% observed, with at least 10 delivered on shops that are not "not determined". Fewer than 10 is a fail.
D-G2: of the shops whose label places an address on a website on file that C1 allows to be read, at least 50% have a correct address delivered from the site.
D-G3: 0 evidence failures.
D-G4: 0 addresses called email-ready that break D8.
D-G5: every planted fixture case passes offline.
Wilson 95% intervals are reported. Reported and not gated: coverage over shops labeled email found, correct blanks, tag agreement, verifier statuses, addresses held, dropped and withheld by reason, hidden addresses, and precision by source.
Limit known before the run: on the 2026-12-26 count at most 17 of the 55 shops can be read from their own site (29 have one, 20 are readable, 17 of those show the shop). Marvin may find addresses on sites the system cannot read, and those shops count in D-G2. D-G2 may therefore fail whatever the code does. It is recorded as measured, and neither the gate nor the count is changed afterwards.
Overture rule: after the run, if precision of the Overture-only addresses is below 80%, or fewer than 5 of them could be scored, later runs hold such addresses for review and do not deliver them. The recorded result stands.

D12. One run and its cost. Order: this appendix committed; both sheets filled and frozen; the scorer committed; one dev run; one scoring; recorded as measured. The section 10 rule of one resume applies. Cap: $0 and 40 Hunter credits, the test call included. If Hunter's free plan does not allow the verifier through its API, the run stops and Marvin decides. No rule or number here changes to pass a gate. For Nashville, D2 to D9 apply as frozen at the section 9 tag; D9(d) does not change section 7, where a not determined shop stays in N and cannot be a success.

## Amendment 2026-12-30: D13 (opt-out answers from the verifier)

Disclosure. This amendment was written after the email labels were frozen and their counts known, and before any Hunter call and any contact run. Reason: Hunter's documentation says that an address answered with HTTP 451 belongs to someone who asked for their data not to be processed. D7 has no row for it, so it would have counted as "no answer" and been delivered. No gate and no label changes.

D13. Opt-out answers (adds a row to the D7 table; HTTP 451 no longer counts as "no answer" there).

| Address | Hunter's answer | Result |
|---|---|---|
| Any | HTTP 451 | withheld, reason "claimed" |

Such an address is never delivered, exported or used later. The next best candidate is then checked, as after `invalid`. For conflicts (D5) it counts like any other withheld address.

Limit: the address stays in the git-ignored ledger of Hunter calls, so that it is not asked again, and in source data already stored.

## Amendment 2027-01-01: D14 (hand row 31 is built from its name only)

Disclosure. This amendment was written after the email labels were frozen and before contact55.db was built or any contact run. Known: the record sheet confirms no record for hand row 31, and the hand list holds two lines for its name, at different addresses, each with a website. No contact result for the shop has been seen. No gate and no label changes.

D14. D1 gives a shop with no confirmed record the hand list's fields, which assumes one line. Hand row 31 has two, so neither is chosen: its lead holds the business name only. The dev set is therefore 44 shops with an Overture record and 11 without, where D1 says 45 and 10.

Limit: both lines have a website and neither is read, so the shop's result is always blank. It cannot add to the deliveries D-G1 needs, and it counts as a miss if its label is email found.

## Amendment 2027-01-01 (second): D15 and Appendix E (after the phase 4 Charlotte dev result)

Disclosure. This amendment was written after the phase 2, phase 3 and phase 4 Charlotte results were seen (tags `e2e-phase2-recorded`, `e2e-phase2-v2-recorded`, `e2e-phase3-recorded`, `e2e-phase3b-info` and `e2e-phase4-recorded`) and before any route was computed on a Charlotte lead. Every rule in it is therefore post-hoc for Charlotte; Nashville is the only unseen test. No gate of an earlier phase, label, source query, intake rule, qualify rule or contact rule changes. The earlier clauses it changes or adds to are listed in E13.

### D15. Start of phase 5 (adds to D11 and D12)

The phase 4 result and its tag stand as recorded: D-G1 FAIL 17 of 21, D-G2 FAIL 3 of 13, D-G3 and D-G4 PASS, D-G5 by test. It is not rerun and not rescored. The phase 3 result stands as recorded: Q-G1 and Q-G2 FAIL. Appendix D does not say whether the next phase may start after a failed gate. This clause says it may, with all four failures on record. Reason: the route rule is a fixed function of stored fields. It is tested on planted cases, not on the calls of qualify or contact, and it cannot repair either one.

Conditions: Appendix E is committed before any route is computed on a stored or new lead. Any later result that depends on contact states D-G1 and D-G2 as failed, with their figures. Any that depends on qualify states Q-G1 and Q-G2 as failed (C23). Any that depends on the source states 25/40 = 62.5% (B12(e)). C24 is settled before any live owner run.

Correction on record: the contact stage did not store the number of characters cut by the 30,000 character limit, which C1 says is recorded and counted and which D2(a) applies to contact. It is stored from commit `028e81f464b2a10e78708514301caf073340f8dd` on. The phase 4 run has no such number, so its result cannot say whether a page was cut. No rule reads the number.

### Appendix E. Score and route (phase 5)

Known when this was written:
- Qualify, informational run `c-charlotte-2-info`, 44 kept leads: 0 qualified, 0 not_qualified, 1 open_not_proven, 43 unsure.
- Contact, run `d-charlotte-1`, 55 shops: 21 addresses delivered, 17 right and 4 wrong; 17 email-ready, 14 right and 3 wrong; 4 shops skipped by the brand rule.
- The 17 email-ready addresses by source (counted 2027-01-01 from the recorded run): Overture only 12 right and 2 wrong; site and Overture the same 2 right and 1 wrong; site only none.

E1. The rule. One pure function takes the facts of a lead and returns its route, reason codes and tasks. It uses no model, no request, no clock and no database, so the same facts always give the same route. Two adapters build the facts: one from the stored lead (the system route), one from the truth labels (the expected route, E9). Both call the same function. There is no numeric score: no label exists to check one against. "Score and route" stays the name of the stage.

The facts are:
(a) failed: the lead carries an error, a stage that failed or timed out, or a Get Persons error;
(b) fit: qualified, open_not_proven, unsure, not a fit, or no result;
(c) email: email-ready on the route day (E5), delivered but not email-ready, none delivered, or no result;
(d) phone: a stored source phone;
(e) address: a stored source street address.
A value whose source is Google counts as none (section 11). Never an input: intake flags (B12(c)); the owner name, its absence or its confidence; a reviewer's decision (C22).

E2. The four routes.

| Route | Meaning |
|---|---|
| email_ready | the lead may go on, and its address is email-ready under D8 |
| phone_or_visit | the lead may go on and has a phone or an address, but no email-ready address |
| needs_review | a person has to look first |
| not_a_fit | the lead fails the fit definition of Appendix A2 |

`not_a_fit` is the fourth route of the 4x4 table in section 6. It is a route, not a qualify decision.

E3. Order. The first line that applies sets the route.

| # | When | Route | Reason code |
|---|---|---|---|
| 1 | the lead failed (section 10) | needs_review | the error's code |
| 2 | intake skipped it: permanently closed or brand present (B12(a)) | not_a_fit | the intake code |
| 3 | qualify called it not_qualified, a closed or moved shop included | not_a_fit | the Appendix A2 code |
| 4 | no qualify result for a lead that intake kept, or no contact result for a lead that qualify did not stop | needs_review | MISSING_RESULT and the stage |
| 5 | qualify called it unsure (C10) | needs_review | UNSURE, and QUALIFY_READ_FAILED where C9 sets it |
| 6 | its address is email-ready on the route day | email_ready | none |
| 7 | it has a phone, or an address that counts under E7 | phone_or_visit | why there is no email-ready address (E6) |
| 8 | none of the above | needs_review | NO_CONTACT_DETAILS |

Codes already on the lead are kept, whatever line sets the route. A lead on needs_review ends with status needs_review, or error when it failed; a lead on any other route ends ok. An unsure lead goes to needs_review with an email-ready address too (D8).

Line 2, brand: on the 55 shops the brand rule skipped 4, and all 4 are labeled email found. Marvin checked the 4 by hand on 2027-01-01: all 4 are national chains with at least 4 locations, so each fails Appendix A2, test 3. B12(a) says that the rule's eligibility rests on no observed case; these are its first observed cases. The check was made after the phase 4 result was seen. That result still counts the 4 as misses.

Line 4: a missing owner result adds the code MISSING_RESULT and the stage, and does not change the route, because the owner is not an input. An owner stage that failed is a failure (line 1). A stage that was skipped on purpose (B12(a), C10) is not missing.

E4. open_not_proven (C19(d)). Such a lead takes line 6, 7 or 8 exactly as a qualified lead does. It keeps the code OPEN_NOT_PROVEN and gets the check CONFIRM_OPEN on every route. No output calls it qualified or open (C19(c)).

E5. Email-ready.
(a) Only D8 makes an address email-ready. The route rule can take that away, never give it.
(b) Route day: the day the rule is applied to the lead. It is an input, and it is stored with the route. The 30 days of D8 are counted to the route day: a check 30 days old counts, one 31 days old does not. Before any sync, phase 6 counts again to the day of the sync, and asks the Hunter ledger again for opted-out addresses (D13).
(c) Email-ready is not proof that the address belongs to the shop. The verifier shows only that a mailbox takes mail. On Charlotte 3 of the 4 wrong deliveries were email-ready. So every lead on email_ready carries the source of its address (own site, both, or Overture only) and the check CONFIRM_EMAIL_OWNER, and every output that shows the route says this. The Overture rule of D11 is unchanged: Overture-only addresses go on being delivered.

E6. An address that is not email-ready does not send a lead to needs_review. The lead takes line 7 or 8, with the reason:
(a) delivered with a conflict, with a notice on its page, with failed evidence, without passing the verifier, never checked, or with a check that is too old: the address stays on the lead, marked not for email;
(b) held: the address is held for review, not the lead (D4(b));
(c) withheld as invalid or disposable;
(d) claimed (D13): the reason code is kept, and no output or task points to the address.
An address that is delivered under D5 but not email-ready still counts as a delivered email in section 7, condition 4.

E7. Phone and address. A stored phone or a stored street address is enough for phone_or_visit. When qualify recorded that the shop's own pages show addresses and none of them is the listed one (C6), the stored address does not count for line 7, the lead gets the check CONFIRM_ADDRESS, and the stored address is not replaced. A phone counts as before.

E8. Tasks. Each lead gets one main task and any number of checks, as fixed codes in the order below. No task holds message text, a subject or a recipient's name (section 0).

| Main task | When |
|---|---|
| EMAIL | route email_ready |
| CALL | route phone_or_visit with a phone |
| VISIT | route phone_or_visit without a phone |
| REVIEW | route needs_review |
| NONE | route not_a_fit |

| Check | When |
|---|---|
| CONFIRM_OPEN | the lead is open_not_proven |
| CONFIRM_EMAIL_OWNER | the route is email_ready |
| RESOLVE_EMAIL_CONFLICT | an address is delivered with a conflict |
| CHECK_HELD_EMAIL | no address is delivered and at least one is held |
| RECHECK_EMAIL | the delivered address was never checked, or its check is too old on the route day |
| CONFIRM_ADDRESS | the shop's own pages show another address (E7) |
| FIND_CONTACT | the reason is NO_CONTACT_DETAILS |
| CHECK_DUPLICATE | set by E10 |

A lead on not_a_fit gets no check except CHECK_DUPLICATE.

E9. Expected route. The function of E1, applied to L2, L4, and the stored source phone and address.

| Truth | Expected route |
|---|---|
| L2 not qualified, any reason code | not_a_fit; rows labeled DUPLICATE_ADDRESS are also reported apart (C11) |
| L2 qualified, L4 email found | email_ready |
| L2 qualified, L4 none public, a phone or address stored | phone_or_visit |
| L2 qualified, L4 none public, neither stored | needs_review |
| L2 qualified, L4 not determined | none: left out of the agreement figure and the 4x4 table, counted on its own line (section 6) |
| L2 unsure | none: left out in the same way; where the system sent these leads is shown on its own line |

(a) Inputs. Section 6 names L1, L2, L4 and the source phone. This clause adds the stored source address, because E7 uses it, and takes L1 out: L2 decides, since Appendix A2, test 4, already asks whether the shop is operating, and L2 may be qualified for a shop that is open at another address (C6). Leads with L2 qualified and L1 no or unsure are counted on their own line.
(b) L2 unsure. Appendix A says that the system routes unsure to needs_review. That governs the system route (line 5). For the expected route section 6 governs, so such a row is left out and cannot raise the agreement.
(c) Section 7, second denominator ("leads whose expected route is email_ready or phone_or_visit"). A lead with L2 qualified and L4 not determined is in it when a phone or address is stored, because either answer on L4 would give one of those two routes. It cannot be a success. A lead with L2 unsure has no expected route and is not in it; the number of such leads is printed beside the figure. N stays 45 in the headline.

Limits, stated with every agreement figure:
- L4 does not see the verifier. A right address that Hunter answers with `accept_all` gives phone_or_visit against an expected email_ready, and counts as a disagreement.
- The phone and the address are the same stored fields on both sides, so a wrong one is not caught. The expected route does not see that the shop's site shows another address (E7), which can also give a disagreement.
- A wrong address on email_ready agrees with an expected email_ready. Section 7, condition 4, catches it, not the agreement figure.

E10. Duplicates (settles B12(f)(1); amends C11). A second pure function compares two leads after both have a route. It changes no route. Only records of one B6 group are compared.
(a) Confirmed: quoted evidence on both shows the same street address (a location as C5 defines it) and both quotes come from pages of the same own root domain. The "same phone" of C11 is not used: phone numbers are never a quote and never evidence (C15, ruling 2), so it cannot be shown. A pair that shares only a phone stays unconfirmed.
(b) A confirmed pair is delivered at most once, meaning that no more than one of its records is handed on to the sync and the report as a lead to work on. When neither record is on email_ready or phone_or_visit, neither is delivered. email_ready goes before phone_or_visit, then the lower lead_key. The other record keeps its route, is marked as a duplicate of the first and is not delivered. A record on needs_review or not_a_fit is never the one delivered.
(c) When one record of a confirmed pair is not_qualified and the other is on email_ready or phone_or_visit, neither is delivered and both get CHECK_DUPLICATE: a quote that fails one record speaks about the same shop.
(d) An unconfirmed pair stays two leads. Each is marked as a possible duplicate, gets CHECK_DUPLICATE and is counted (C11).
(e) In a group of three or more, records count as one shop only when every pair among them is confirmed.
Both records stay in N, and section 7 applies to each as written.
Limit: a shop without a readable site of its own has no quote, so its pair is never confirmed and it can be delivered twice, marked.

E11. Storage. The route, route day, reason codes, tasks, source of the address and duplicate mark are stored with the lead's graph result, in git-ignored databases only. They are stored as decided and are not worked out again by later code.

E12. Dev gate (Charlotte; never applied to Nashville). No Charlotte lead set can show system route against expected route: the 45 have no L4 label, the 55 have no L1 or L2 label, and only 4 leads are in both. Section 6 sets the dev measure for this stage as a unit test per rule, and the gate follows it.
E-G1: every planted case passes offline.
E-G2: every possible combination of facts gives exactly one of the four routes, and it equals a table written by hand in the test.
E-G3: 0 violations when the two stored runs `c-charlotte-2-info` and `d-charlotte-1` are replayed offline from copies. A violation is: email_ready without an address that D8 allows on the route day; a failed or unsure lead outside needs_review; an intake skip or a not_qualified lead outside not_a_fit, unless it failed; a claimed address in any output or task; an output that calls an open_not_proven lead qualified or open.
E-G4: both adapters give the same route for the same facts.
E-G5: 0 failures of the section 6 field evidence check on the phone, address and email that a route rests on.
Written down before the replay: the first run must give 1 not_a_fit and 44 needs_review (contact was the stub), the second 4 not_a_fit and 51 needs_review (qualify was the stub). The replay tests safety only. It gives no accuracy figure, and none is reported from Charlotte for this stage.
Cost: $0. No live run belongs to this appendix. The code may be corrected until the gate passes. No rule or number here changes to pass a gate.

Known consequence, not tuned around: C10 sends every unsure lead to needs_review. On the Charlotte 45 that is 43 leads, and 1 more is an intake skip, so at most 1 of the 45 can reach email_ready or phone_or_visit, whatever this appendix says. The headline compound number also needs a "qualified" call (C19(f)), and there were 0. If the Nashville sites are like the Charlotte ones, the compound number will be near 0 because of qualify's coverage.

E13. Earlier clauses that this amendment changes or adds to. Their text is not edited; this amendment governs (section 0).

| Clause | Change |
|---|---|
| Section 6, "Score and route" row and "Expected route" | Changed: the stored address is added to the inputs of the expected route and L1 is taken out (E9(a)). Added: the name of the fourth route (E2) |
| Section 7, second denominator | Added: when a lead with L4 not determined is in it, and that one with L2 unsure is not (E9(c)) |
| Section 10, lead errors | Added: a missing stage result is treated like a failure for the route, except the owner's (E3, line 4) |
| Appendix A, "the system routes it to needs_review" | Read: it governs the system route, not the expected route (E9(b)) |
| B12(a) | Added: the route of a skipped lead, and the first observed cases of the brand rule (E3) |
| B12(f)(1) | Settled by E10 |
| C6, a different address on the page | Changed: the difference was only recorded and counted; it now keeps the stored address from counting for a visit (E7) |
| C10 | Added: the route of a not_qualified lead (E3, line 3) |
| C11 | Changed: a pair is confirmed by address and own domain only (E10(a)), and C11's delivery of a confirmed pair once becomes at most once: neither record is delivered when E10(c) applies or when neither is on email_ready or phone_or_visit. Added: which record is delivered |
| C19(d) | Added: the route of an open_not_proven lead (E4) |
| C22 | Added: a lead can be in the review queue for a missing result or for NO_CONTACT_DETAILS. Limit: the sheet has no cell for a contact that the reviewer finds |
| D4(b), "held for review" | Read: the address is held, not the lead (E6(b)) |
| D8 | Added: the day to which the 30 days are counted (E5(b)), and the check on who owns the address (E5(c)) |
| D11 and D12 | Added: phase 5 may start with D-G1 and D-G2 failed (D15) |

## Amendment 2027-01-01 (third): E14 and E15 (readings and a limit for Appendix E)

Disclosure. This amendment was written after part 2 of phase 5 was built against invented leads and before any route was computed on a Charlotte lead. No gate, label or route line changes. The rules are in `src/route_rules.py`.

### E14. Readings of points Appendix E leaves open

1. E6 names no codes. They are EMAIL_CONFLICT, EMAIL_NOTICE, EMAIL_EVIDENCE_FAILED, EMAIL_NOT_PASSED, EMAIL_NOT_CHECKED, EMAIL_CHECK_TOO_OLD, EMAIL_HELD, EMAIL_INVALID, EMAIL_DISPOSABLE, EMAIL_CLAIMED and NO_EMAIL_FOUND. The last means no address found, or every one dropped.
2. On lines 7 and 8 a lead gets the reasons of the delivered address and of every held or withheld one. An alternate adds none.
3. An address was never checked when no usable answer from Hunter is stored: no verifier, no call made, or a call with no answer.
4. A failed lead gets no MISSING_RESULT code.
5. A missing result is written MISSING_RESULT:<stage>.
6. Any non-blank stored source address counts for E1(e), with or without a house number.
7. The source of the address is kept for every delivered address, not only an email-ready one.
8. An intake skip that is neither closed nor brand, from a run before B12, raises an error and gets no route.
9. A missing owner result is read from the stage status, because graph_results does not store the owner result.

### E15. Known limit

RECHECK_EMAIL names a check that the current code cannot repeat: the Hunter ledger never asks an address twice, so a stored non-answer or an old check stays. Appendix F settles this before any sync. An address answered with HTTP 451 is never asked again (D13).

## Amendment 2027-01-01 (fourth): E16 (readings and limits for E10)

Disclosure. This amendment was written after part 3 of phase 5 was built against invented leads and before any route was computed on a Charlotte lead. No gate, label or route line changes. The rules are in `src/duplicate_rules.py`.

1. E10(e): "every pair among them" means the records compared, not the whole group. Two confirmed records of a group of three count as one shop also when the third is confirmed with neither.
2. A chain (A-B and B-C confirmed, A-C not) is worked down the order of E10(b): a record is held back only by a confirmed partner that is itself delivered.
3. E10(a): the shared street address may be any address quoted on both records, not only the listed one.
4. E10(c): not_qualified is the qualify decision, also when the lead later failed and is on needs_review.
5. A confirmed pair gets CHECK_DUPLICATE only under E10(c). When neither record is delivered, neither is marked a duplicate of the other; the confirmed pair is still stored.
6. A lead of a B6 group whose partners have no route in the run is marked a possible duplicate, gets CHECK_DUPLICATE and is delivered when its route allows. This is built in part 4.

Limits: qualify stores only the quotes its tests rest on, so a record that fails or stays undecided on suite or home wording usually has no address quote; its pair is not confirmed and E10(c) does not stop the other record. The B6 group is that of the last source or option C load, not of the graph run.

## Amendment 2027-01-02: E17 (readings for E16 and E5(b))

Disclosure. This amendment was written after part 4 of phase 5 was built against invented leads and before any route was computed on a Charlotte lead. No gate, label or route line changes. The rules are in `src/duplicate_rules.py` and `src/route_stage.py`.

1. E16(6): one partner of a B6 group outside the run is enough. Each record of the group that is in the run is then marked a possible duplicate and gets CHECK_DUPLICATE, a confirmed pair too. What is delivered does not change.
2. A lead that is alone in its B6 group in the leads table, because a later load regrouped its partners, is marked in the same way.
3. E5(b): the route day is the local date on which the rule is applied to each lead. After a resume, a lead already routed keeps its day.

## Amendment 2027-01-02 (second): E18 (readings for E12 and E11)

Disclosure. This amendment was written after part 5 of phase 5 was built against invented leads and before the replay or any route computed on a Charlotte lead. No gate number, label or route line changes. The rules are in `eval/score_e2e_route.py`.

1. E-G5: "that a route rests on" is read as every stored phone, stored street address and delivered email that the route rule reads, for every replayed lead, whatever its route. The narrow reading, only the field that decides the route, is printed beside it and not gated. With no field to check, E-G5 is not computed and the replay does not pass.
2. E-G3, claimed address: the opted-out addresses are read from a copy of the Hunter ledger. Their number is printed, never an address. With none, the output says that the check had nothing to test.
3. The route counts that E12 writes down have their own line. Other counts fail the replay result, not E-G3.
4. E-G3, "calls an open_not_proven lead qualified or open": judged on the route record's codes, task and checks and on the review row's codes and proven tests. A shop's own words in a quote do not count. A lead that lost the code OPEN_NOT_PROVEN is a violation.
5. E11: the replay stores no graph result. Its row-level output (lead keys, fixed codes, route days and counts) goes to a git-ignored folder under section 8.

## Amendment 2027-01-02 (third): D16 (no sealed run)

Disclosure. This amendment was written after the phase 2 to 5 Charlotte results were recorded. Marvin decided it on 2027-01-02: the project is a portfolio piece to show that the system can be built end to end, there is no business use for it beyond that, and the hours of blind labeling are not justified. Nashville has not been pulled, counted or viewed.

D16. The Nashville sealed run is not made.
1. Not done: the e2e-sealed-run tag, the D6 census, the Nashville pull and draw, the blind labeling, the sealed run, its scorers and result, the compound number, and the D9 sync of the sealed batch (sections 2.2, 4, 5, 7, 9, 10 and steps 3 to 9 of section 13).
2. Still done, on Charlotte: phases 6 and 7, each with its appendix committed first, then the README, diagram and limits section.
3. One informational demo run on Charlotte may be made to show the stages work together, with the owner stage as a stub. It needs Marvin's separate approval and a spend cap. It has no gate and gives no accuracy figure.
4. No end-to-end accuracy is claimed anywhere. The README says the system was not tested on unseen data. Section 2.1 stands: Charlotte numbers are never the source of a README or listing number.
5. Nashville stays untouched. A later dated amendment may bring the sealed run back.

## Amendment 2027-01-02 (fourth): Appendix F (CRM sync, phase 6)

Disclosure. This amendment was written after the phase 2 to 5 Charlotte results were recorded and after D16, and before any call to HubSpot. Known when it was written: the stored runs `c-charlotte-2-info` and `d-charlotte-1` hold no lead on email_ready or phone_or_visit, so they give a sync nothing to send. Marvin settled its 19 open decisions on 2027-01-02. No gate, label, source, qualify, contact or route rule changes, and every failure on record stays on record (D15). Nothing here is applied to Nashville (D16).

### Appendix F. CRM sync (phase 6)

F1. What the sync is. A command of its own that runs after a graph run is stored. It reads stored results, sends companies, then contacts, then links, and reads them back. It makes no model call, no website request and no Hunter call. The graph's crm_sync step stays a placeholder, because E10 marks duplicates only after the last lead has a route. Without an explicit live option the command sends nothing and prints counts. It stops when the HubSpot account is not the one that was set. The account is a developer test account, separate from any real CRM data.

F2. Which leads are sent. A lead on email_ready or phone_or_visit on the sync day (F6) that E10 marks as delivered or that is in no B6 group. Never sent: a lead on needs_review or not_a_fit, a failed lead, and the record of a pair that E10 holds back.

F3. Records and keys.

| Record | One per | Key |
|---|---|---|
| Company | lead | `e2e_lead_key`: the stored lead_key |
| Contact | distinct email address | `e2e_contact_key`: SHA-256 of the address in lower case |
| Link | contact and company | the two HubSpot record ids |

(a) Both keys are unique-value properties, so HubSpot itself refuses a second record with the same key. A name, phone, domain or email address is never the key (B7).
(b) Two shops with one address get one contact with two links.
(c) A record without our key is never changed. When such a contact already holds the address, ours is not sent and is reported as EMAIL_TAKEN.
(d) Limit: a shop that a person typed into HubSpot by hand is not recognized.

F4. Fields.

| HubSpot field | Value |
|---|---|
| Company `name`, `phone`, `address`, `city`, `state`, `zip`, `website` | the stored source fields |
| Company `description` | "Unverified, demo, not for outreach", the sync day, the source, its release, and its license with a link to the license text. For a Charlotte company on email_ready, also the note "address kept in the local database" (F11(b)) |
| Company `e2e_lead_key` | the key |
| Company `e2e_route` | the route, the sync day and, on email_ready, the source of the address (E5(c)) |
| Company `e2e_fit` | the label of F5 |
| Company `e2e_tasks` | the E8 task, the checks and the reason codes, as codes |
| Contact `email` | the address, only when it is email-ready on the sync day |
| Contact `e2e_contact_key` | the key |
| Contact `e2e_address_note` | the source of the address, the day of its check, and "takes mail; not proven to be the shop's" |

(a) The six `e2e_` fields are the only custom properties.
(b) A source field is sent only when its source is `overture` or `option_c_site` and it passes the field evidence check of section 6. A field that does not is left out and counted.
(c) Never sent: a Google value or Place ID, a hand list value, an owner name, a reviewer's decision (C22), a dropped claim (C21), a quote or page text, Brave text (C24), and an address that is claimed, held, withheld or not email-ready.
(d) No HubSpot task is created. Lifecycle stage and lead status are never set.

F5. Label of fit (settles C19(d)). open_not_proven: "Operating status not confirmed (OPEN_NOT_PROVEN)". qualified: "Passed the system's four fit tests, unverified". No value that the system writes for an open_not_proven lead contains "qualified", or "open" outside the codes OPEN_NOT_PROVEN and CONFIRM_OPEN. A shop's own name is not such a value.

F6. The sync day (applies E5(b), settles E15).
(a) The route rule is applied again with the sync day as its route day. It can take email-ready away and never give it (E5(a)). A check 30 days old counts, one 31 days old does not.
(b) The stored route is not overwritten. The sync stores its own route and day beside it.
(c) The Hunter ledger is read again at the start of every sync, for each address about to be sent and each contact already in HubSpot. An opted-out address is not sent, and the lead gets EMAIL_CLAIMED. When it is already in HubSpot, the sync deletes the contact, which it made itself, and prints a count. Marvin then erases it for good, because a deleted record can be restored for 90 days.
(d) No address is checked a second time. An address whose check is too old or that has no answer is not sent, and RECHECK_EMAIL is a note to a person.
(e) A lead that loses email-ready goes as phone_or_visit when it has a phone or an address that counts under E7. Otherwise it is not sent.
Limit: the ledger knows only the opt-outs that Hunter reported at our one check. A later opt-out is not seen.

F7. Duplicates.
(a) A confirmed pair gives at most one company, the record that E10(b) delivers. Under E10(c) neither is sent.
(b) Once one record of a confirmed pair is in HubSpot, it stays the one, also when E10(b) would now choose the other.
(c) An unconfirmed pair gives two companies, each with CHECK_DUPLICATE.
(d) When a pair is confirmed after both were sent, it is counted and reported. The sync does not merge or delete.
(e) A company whose lead may no longer be sent is not deleted. Its `e2e_route` becomes "withdrawn", and it is counted on its own line.

F8. Partial failures.
(a) After every answer, 200 and 207 alike, each record sent is matched by its key or its `objectWriteTraceId` to one result or one error. A record with neither is unknown. The status code alone is never read as success.
(b) A batch refused as a whole with 400 or 409 is sent again one record at a time.
(c) After an unknown record, a time-out or a lost connection, the sync reads back by key first and sends only what is missing.
(d) 423, 429, 502, 503, 504, 521, 522, 523 and 524 are tried at most 3 times, with a wait. After the third failed try, the sync reads back by key (F8(c)). A record that is found is stored as present. A record that is not found is stored as failed, and F8(g) applies.
(e) 401, 403 and 477 stop the sync.
(f) A record refused for its content is stored as failed with HubSpot's error category, never its message. A link is made only when both of its records exist.
(g) A failed record changes no route. The command ends with an error code, and the next sync sends the record again.

F9. Storage. Each sync, each record (key, HubSpot id, status, content hash) and each link is stored in the database of the run, after every batch. HubSpot's unique keys prevent a second record, not these tables: when the tables are lost, the next sync still creates nothing. The recorded Charlotte databases are not changed.

F10. Matching the counts. After every live sync, HubSpot is read back by key and by full list, never by search. All of these must be equal:

| Database | HubSpot |
|---|---|
| keys of the companies stored as present | keys of the companies, over the full list |
| keys of the contacts stored as present | keys of the contacts, over the full list |
| stored links | links read back for these contacts |
| every field sent | the same field, for every record |
| records created by this sync, less records deleted by this sync | the change in the account's total, for companies and for contacts |

Keys are compared as sets, not only as totals. A record with an `e2e_` key that this database does not hold belongs to another batch. Such records are left out of the sets and counted on their own line, and that count must be the same before and after the sync.

F11. Charlotte data in HubSpot.
(a) Only the demo run's leads (F14) may be sent, and only as the company fields of F4: `name`, `phone`, `address`, `city`, `state`, `zip` and `website`, each from Overture, and `description`, `e2e_lead_key`, `e2e_route`, `e2e_fit` and `e2e_tasks`, which the system writes.
(b) No email address and no contact of a Charlotte lead is sent. Contacts are sent for the invented batch only, by a fixed list in the code and not by an option. A Charlotte company on email_ready carries the note "address kept in the local database" in `description`.
(c) Nothing from the 55-shop set is sent.
(d) After the demo's result is recorded, its records are deleted from HubSpot. They can be restored there for 90 days.

F12. What may be shown. No screenshot, README or other tracked file shows a real business from HubSpot.
(a) Screenshots show the invented leads only. They are taken after the live test of F13 and before the first Charlotte record enters the account.
(b) Result files give counts only.
(c) The name scan reads text, not images. Marvin looks at every image before it is committed.

F13. Dev gate. It is measured on invented leads: coined names, 555 numbers and example.com addresses. No stored Charlotte lead can be sent, so Charlotte cannot carry the planted-duplicate test of section 6. Each line is pass or fail.

F-G1, offline: every planted case passes against a stand-in for HubSpot, a time-out, a lost answer, a 207 and a batch refused as a whole included.
F-G2, second sync: live, a second sync creates 0 companies, 0 contacts and 0 links. So does a third, after the local sync tables were deleted. Record ids, links and account totals stay the same.
F-G3, duplicates: live, the batch gives exactly the records in the table below.
F-G4, partial failure: live, 3 more leads are sent and HubSpot refuses one contact. The first sync creates 3 companies, 2 contacts and 2 links and reports the failure. After the address is corrected, the next creates 1 contact and 1 link and nothing else. Final: 15 companies, 8 contacts, 9 links.
F-G5, counts: every line of F10 is equal after every live sync.
F-G6, nothing forbidden: 0 values of F4(c), and 0 Charlotte email addresses, in any request recorded by the tests. One planted offline case tests F11(b): a coined lead that is not on the invented list, is email_ready on the sync day and has an address that no other planted lead has. The case passes only when the recorded requests hold its company and hold no contact, no link and no address of it, neither as text nor as an `e2e_contact_key`. F-G6 fails when this case did not run. The case is offline only, so it is not in the live batch or the table below.
F-G7, evidence: 0 failures of the field evidence check of section 6 on the fields sent.

| Invented leads | Companies | Contacts | Links |
|---|---|---|---|
| 1: email_ready, address from the own site | 1 | 1 | 1 |
| 2: email_ready, Overture only | 1 | 1 | 1 |
| 3: phone | 1 | 0 | 0 |
| 4: street address only | 1 | 0 | 0 |
| 5: open_not_proven, email_ready | 1 | 1 | 1 |
| 6 and 7: confirmed pair | 1 | 1 | 1 |
| 8 and 9: unconfirmed pair, phone only | 2 | 0 | 0 |
| 10 and 11: two shops with one email address | 2 | 1 | 2 |
| 12: needs_review | 0 | 0 | 0 |
| 13: not_a_fit | 0 | 0 | 0 |
| 14: email_ready on the route day, its check 31 days old on the sync day | 1 | 0 | 0 |
| 15: opted out after the route was set | 1 | 0 | 0 |
| 16 and 17: confirmed pair, one not_qualified | 0 | 0 | 0 |
| **Total** | **12** | **5** | **6** |

What HubSpot does where its documentation is silent is recorded with the result and is not gated. The code may be corrected until the gate passes. No rule or number here changes to pass it. A failed gate stops the phase.

F14. The demo run (D16, item 3). One run, after the gate has passed. It has no gate and gives no accuracy figure.
(a) Leads: every lead of the Charlotte frame that has a website of its own and is in neither the 45 nor the 55. That is 168 leads: 145 that intake keeps and 23 that it skips. They run in ascending order of lead_key. SHA-256 of the sorted keys, joined by line feeds: `95bdc4d215a38520b89b3cd17eef7a89f422b032581e70dffcef9f69cb3e4d14`. If the built list gives another hash, the run is not made.
(b) Stages: intake, qualify, contact with the Hunter verifier, and the route rule are live. Owner is the stub, so each lead that intake keeps and qualify does not stop gets MISSING_RESULT:owner, which changes no route (E3).
(c) Model cap: $1.00. At the cap the run stops and stores no result. $0.10 is held before each call, so the run stops when more than $0.90 is spent. The one resume of section 10 then needs a higher cap, which only Marvin can give.
(d) Hunter: what is left of D12's 40 credits. Nothing is added. 11.5 were used when this was written, which leaves room for 56 calls at 0.5.
(e) At the Hunter cap no more calls are made and the run goes on. From then on every address that is not already in the ledger is unchecked: it is stored with the outcome credit_cap, is never email-ready, and gives the lead EMAIL_NOT_CHECKED and RECHECK_EMAIL. The lead keeps the route that its fit, phone and street address give it. Whether the owner of such an address opted out is not known. The result file states the number of unchecked addresses, and that which leads they fall on depends only on the order of the keys.
(f) A refusal by Hunter itself (401, 402, 403 or 429) is not this cap. It stops the run like a billing refusal (section 10).
(g) The run needs Marvin's approval, and its live sync a second one on the same day. When no lead can be sent, that is the result, and the run is not repeated.
(h) The result file names the failures on record (Q-G1, Q-G2, D-G1, D-G2, and source precision of 62.5%) and says that the run shows no accuracy.

F15. Earlier clauses that this amendment changes or adds to. Their text is not edited; this amendment governs (section 0).

| Clause | Change |
|---|---|
| Section 6, CRM sync row | "The sealed batch" is replaced by the invented batch and the demo run's leads, and the planted-duplicate test on Charlotte by one on invented leads (F13) |
| Section 10, lead errors | A failed sync changes no route (F8(g)) |
| Section 11, HubSpot | The sealed batch is not synced (D16). F1, F4 and F11 set the account, the label and the data. "Nothing from the frame is published" stands, and F12 adds to it |
| C19(d) | The CRM label is set by F5 |
| D3, storage | Stands: no Charlotte email address leaves the git-ignored files |
| D12, cap | The 40 credits also cover the demo run (F14(d)) |
| E5(b), E15 | Settled by F6 |
| E8 | Tasks go to HubSpot as codes only |
| E10(b) | The first record of a pair that was sent stays the one (F7(b)) |
| E11 | The route, codes and tasks may also be sent to HubSpot. The route of the sync day is stored apart (F6(b)) |

## Amendment 2027-01-02 (fifth): F16 (readings made in part 1)

Disclosure. This amendment was written after part 1 of phase 6 was built against invented leads and before any call to HubSpot. No gate, label or route line changes. The rules are in `src/sync_rules.py`.

### F16. Readings made in part 1

(a) Only a lead of the Overture source is sent. An option C lead's key is its Place ID (F4(c)), so it is not sent and is counted.
(b) A lead whose release or license is missing, or whose license has no known link, is not sent and is counted.
(c) A source field that holds an email address is left out and counted (F4(c), F11(b)).
(d) The duplicate rule is applied again on the routes of the sync day. The stored marks are not changed.
(e) When the record of a confirmed pair that is already in HubSpot may no longer be sent, it is withdrawn and its partner is not sent in its place. Of a pair confirmed after both were sent, the record that E10 holds back is withdrawn.
(f) An opted-out address is withheld and no alternate takes its place.
(g) A contact already in HubSpot whose check has become too old is not sent again and not deleted. It is counted.

## Appendices C to G (added by amendment, each before its dev scoring run)

- **C. Qualify (phase 3):** see the amendments of 2026-12-22 and 2026-12-24.
- **D. Contact (phase 4):** see the amendments of 2026-12-26, 2026-12-30 and 2027-01-01 (D14, and D15 in the second).
- **E. Score and route (phase 5):** see the second, third and fourth amendments of 2027-01-01 (E14 and E15 in the third, E16 in the fourth), and the two amendments of 2027-01-02 (E17, and E18 in the second).
- **F. CRM sync (phase 6):** see the fourth and fifth amendments of 2027-01-02 (F16 in the fifth).
- **G. Report and run (phase 7):** report fields, spend cap amount.
