"""One whole test file of the product, on Linux."""
import os, subprocess, sys
w = os.environ["HS_W"]
p = subprocess.run([sys.executable, "%s/tests/%s.py" % (w, sys.argv[1])], cwd=w, env=dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONPATH=w + ":" + os.environ["HS_ENG"]), capture_output=True, text=True, errors="replace")
o = p.stdout + p.stderr
print("\n".join(l[:300] for l in o.splitlines() if l.startswith(("PASS", "FAIL", "ok")) or "Error" in l))
print("RESULT", sys.argv[1], "exit", p.returncode, "PASS", o.count("PASS"), "FAIL", o.count("FAIL"))
sys.exit(p.returncode)
