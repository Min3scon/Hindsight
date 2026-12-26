"""each argument is a test file of HS_W, run in its own process; one RESULT line each"""
import os, subprocess, sys
W = os.environ["HS_W"]; bad = 0
env = dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONHASHSEED="0")
for t in sys.argv[1:]:
    p = subprocess.run([sys.executable, f"{W}/tests/{t}.py"], cwd=W, env=env, capture_output=True, text=True, errors="replace")
    o = p.stdout + p.stderr; bad += p.returncode != 0
    print("RESULT", t, "exit", p.returncode, "passed", o.count("PASS"), [l[:300] for l in o.splitlines() if l.startswith(("FAIL", "AssertionError"))][:6], flush=True)
print("RESULT END red files", bad, flush=True); sys.exit(bad != 0)
