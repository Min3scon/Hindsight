"""j868_lab.py seeds A B | tests NAME..: r868b_all.py on HS_W, or whole test files of HS_W; RESULT lines"""
import os, re, subprocess, sys
W = os.environ["HS_W"]; here = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] == "seeds": sys.exit(subprocess.run([sys.executable, here + "/r868b_all.py", *sys.argv[2:]]).returncode)
bad = 0
for t in sys.argv[2:]:
    p = subprocess.run([sys.executable, f"{W}/tests/{t}.py"], cwd=W, env=dict(os.environ, HINDSIGHT_VERIFY="1"), capture_output=True, text=True, errors="replace")
    o = p.stdout + p.stderr; f = [l.strip()[:200] for l in o.splitlines() if re.search(r"^\s*FAIL|Error", l)]
    bad += p.returncode != 0
    print("RESULT", t, "exit", p.returncode, "passed", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), f[:4], flush=True)
print("RESULT all, red", bad, flush=True)
