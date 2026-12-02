"""Self-check for the intake filter and the scorer's exclusions. Free, no API calls:
    python eval/test_intake.py

Checks the skip rule itself, then that the regression scorer drops exactly the
skipped rows from its denominators (reads leads.db and ground_truth.json).
"""
import json
import os
import sys

EVAL = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, EVAL)
sys.path.insert(0, os.path.join(os.path.dirname(EVAL), "src"))
import intake                                             # noqa: E402
from run_regression import excluded_rows, GT, DB          # noqa: E402

KONS_ID = "ChIJn0eh8yihVogR7mNmS1xrqTU"
failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


# The rule (made-up names: only the '@' and the Place ID matter to skip_reason)
check("'@' in name is skipped", intake.skip_reason("Jamie @ Northside Barbershop") is not None)
check("'@' rule also drops Legendary Cuts @ University (accepted cost)",
      intake.skip_reason("Legendary Cuts @ University") is not None)
check("denylisted Place ID is skipped", intake.skip_reason("Independent Barber Listing", KONS_ID) is not None)
check("denylist works even if the name has no '@'", intake.skip_reason("anything", KONS_ID) is not None)
check("plain shop is kept", intake.skip_reason("Golden Roots", "ChIJsomething") is None)
check("a shop named like a person is kept", intake.skip_reason("Calvin Mercer") is None)
check("Roosters Ballantyne is kept (confirmed real shop)",
      intake.skip_reason("Roosters Men's Grooming Center - Ballantyne") is None)
check("'Ava @ Roosters MGC' is skipped", intake.skip_reason("Ava @ Roosters MGC") is not None)

# The scorer's exclusions against the private Charlotte ground truth (row ids, not names, so no name sits in the code)
if not (os.path.exists(GT) and os.path.exists(DB)):
    print("SKIP the private Charlotte files (eval/data/ground_truth.json and leads.db) are not in the public repo:"
          " ground-truth checks skipped")
else:
    with open(GT, encoding="utf-8") as f:
        gt = json.load(f)
    ex = excluded_rows(gt)
    print("excluded row ids:", sorted(ex))
    check("scorer excludes exactly 3 of 55 rows", len(ex) == 3 and len(gt) == 55)
    check("the excluded rows are ids 4, 22 and 28 (the denylisted listing and the two '@' listings)", sorted(ex) == [4, 22, 28])
    for rid in (15, 41):
        check(f"row {rid} (a confirmed real shop) stays in the scored set", any(r["id"] == rid for r in gt) and rid not in ex)

print("\nIntake tests passed." if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
