"""as1_many.py test_bl_a test_bl_b ...: the product's own test files, one process each, one RESULT line each."""
import os, subprocess, sys
W = os.environ["HS_W"]; bad = 0
for t in sys.argv[1:]:
    try:
        o = subprocess.run([sys.executable, os.path.join(W, "tests", t + ".py")], capture_output=True, text=True, errors="replace", cwd=W, timeout=1500)
        c, L = o.returncode, (o.stdout + o.stderr).splitlines()
    except subprocess.TimeoutExpired: c, L = "TIMEOUT", []
    bad += c != 0
    print("RESULT", t, "exit", c, [l[:300] for l in L if l.startswith(("FAIL", "AssertionError"))][:4] if c else "", flush=True)
sys.exit(bad > 0)
