"""Whole test files of the tree HS_W, one after another; one RESULT line each."""
import os, subprocess, sys
W = os.environ["HS_W"]
env = dict(os.environ, PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1")
for t in sys.argv[1:]:
    p = subprocess.run([sys.executable, f"{W}/tests/{t}.py"], cwd=W, env=env, capture_output=True, text=True, errors="replace")
    o = (p.stdout + p.stderr).splitlines()
    print("RESULT", t, "exit", p.returncode, "pass", sum(l.startswith("PASS") for l in o), "fail", [l[:90] for l in o if l.startswith("FAIL ")], flush=True)
    if p.returncode:
        print("\n".join(l[:400] for l in o if "Error" in l and "planted" not in l)[-3000:], flush=True)
