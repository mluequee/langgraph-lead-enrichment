# Atlanta holdout, Clay comparison (Claygent, Argon model, frozen prompt v1)

Recorded: 2026-12-02 (Clay run 2026-11-29, scorer re-run 2026-12-02 on the saved export)

## What this is

The same 45 Atlanta leads and the same frozen, hand-verified worksheet that the LangGraph holdouts in `eval/HOLDOUT_RESULT.md` and `eval/HOLDOUT_RESULT_C2.md` were scored on, run once through Clay. Clay received four columns only: business name, website, address and phone. The prompt was frozen before the run (`eval/clay_prompt_v1.txt`, sha256 starts eb8394c6a8553e19) and was not changed afterward. The scorer `eval/score_clay_atlanta.py` and its tests were committed before the run. Clay's owner names are unverified output, graded here against hand-verified owners.

## Scorer output (verbatim, counts only)

```
Atlanta holdout, Clay Claygent Argon, prompt v1, commit 3abd5d3, 2026-12-02: named 28/43 (65%) | lenient 19/28 = 67.9% [49%-82%] | strict 17/28 = 60.7% [42%-76%] | wrong 9 | correct blanks 2/5 | coverage 19/38 lenient, 17/38 strict | errors 0, excluded 2
LangGraph Gemini-on (sealed 2026-11-20): delivered lenient 17/23 = 73.9% [54%-87%], named 23/45

Leads 45; ran 45; not run (excluded as errors) 0; Ambiguous 0; Not determined 2
Scored set S = 43 (owner-bearing O = 38, no-owner N = 5); named 28; missed 13
Grades: full 17, partial 2, wrong 9, blank 13, correct blank 2
Named rows without a source URL: 0 of 28
WITHOUT the 2 chain-overlap lead(s), commit 3abd5d3, 2026-12-02: named 27/41 (66%) | lenient 19/27 = 70.4% [52%-84%] | strict 17/27 = 63.0% [44%-78%] | wrong 8 | correct blanks 2/5 | coverage 19/36 lenient, 17/36 strict | errors 0, excluded 2
Cost: 135 credits (3/row ran) = $6.75 at list $0.05/credit; per correct lenient name $0.36 (LangGraph about $0.12, derived)
Prompt file sha256 (first 16): eb8394c6a8553e19
```

## Notes

(a) The commit and date in the first lines are the repository HEAD when the scorer was re-run on 2026-12-02. The counts match the first scoring on 2026-11-29.

(b) The intervals overlap almost entirely, so no winner is claimed. Clay delivered 19 correct names against 17 for LangGraph, and 9 wrong names against 6.

(c) Every named row carried a source URL (28 of 28), including all 9 wrong ones. A source link shows where a name came from, not that it is right.

(d) Cost: 135 credits at the $0.05 list price is $6.75 ($0 on the trial plan). Per correct lenient name that is about $0.36 for Clay against about $0.12 for LangGraph (derived from a run cost of about $2.00 over 17 correct names), roughly 3 times.

(e) One run, one city, one industry, 45 leads. Read the figures as ranges, not single numbers.

(f) Charlotte numbers are not quoted here. That set was used for development and does not count as a holdout.
