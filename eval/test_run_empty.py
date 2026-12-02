"""A batch where intake skips every lead must finish cleanly (it used to crash dividing cost by zero leads).

    python eval/test_run_empty.py

Offline: both leads carry '@', so intake drops them and no search or model is ever called. Works in a throwaway
folder under <repo>/data/ and removes it afterwards.
"""
import csv
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join("data", "_test_run_empty")
failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


env = dict(os.environ, ANTHROPIC_API_KEY="dummy", BRAVE_API_KEY="dummy", LANGGRAPH_ENV_FILE="")
shutil.rmtree(os.path.join(ROOT, DIR), ignore_errors=True)
try:
    with tempfile.TemporaryDirectory() as t:
        src = os.path.join(t, "leads.csv")
        with open(src, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["business_name", "website", "address", "phone", "id"])
            w.writerow(["Jamie @ Northside Barbershop", "", "1 Main St, Atlanta, GA 30303, USA", "(404) 555-0100", "TEST-1"])
            w.writerow(["Ava @ Southside Cuts", "", "2 Main St, Atlanta, GA 30303, USA", "(404) 555-0101", "TEST-2"])
        r = subprocess.run([sys.executable, "src/setup_database.py", "--data-dir", DIR, "--csv", src],
                           cwd=ROOT, capture_output=True, text=True, timeout=120, env=env)
        check("setup_database.py seeds the 2 leads into the throwaway folder", r.returncode == 0 and "Seeded 2 leads" in r.stdout)
        r = subprocess.run([sys.executable, "src/run.py", "--data-dir", DIR, "--yes"],
                           cwd=ROOT, capture_output=True, text=True, timeout=300, env=env)
        out = r.stdout + r.stderr
        check("run.py exits 0 when every lead is skipped", r.returncode == 0)
        check("no ZeroDivisionError", "ZeroDivisionError" not in out)
        check("the summary says no leads were processed", "n/a (no leads processed)" in out)
        with open(os.path.join(ROOT, DIR, "skipped_leads.csv"), encoding="utf-8") as f:
            check("both leads are listed in the folder's skipped_leads.csv", len(list(csv.DictReader(f))) == 2)
        check("the enriched export is still written", os.path.exists(os.path.join(ROOT, DIR, "enriched_leads.csv")))
finally:
    shutil.rmtree(os.path.join(ROOT, DIR), ignore_errors=True)
check("the test removed its throwaway folder", not os.path.exists(os.path.join(ROOT, DIR)))

print("\nEmpty-run tests passed." if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
