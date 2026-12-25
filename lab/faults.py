"""faults.py: test_core_journal_faults.py of the product, whole (in the lab)"""
import os, subprocess, sys
w = os.environ["HS_W"]
r = subprocess.run([sys.executable, os.path.join(w, "tests", "test_core_journal_faults.py")], cwd=w, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
L = [l for l in r.stdout.splitlines() if any(k in l for k in ("FAIL", "Error", "passed", "PASS"))]
print("RESULT faults exit", r.returncode, "ok lines", sum("PASS" in l or l.strip().startswith("ok") for l in r.stdout.splitlines()), L[-4:], r.stdout[-200:])
sys.exit(r.returncode)
