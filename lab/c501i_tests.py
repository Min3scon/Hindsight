"""lab: whole test files WITHOUT HINDSIGHT_VERIFY (with it the engine's threads never run), one line each"""
import os, re, subprocess, sys
W = os.environ["HS_W"]; env = {k: v for k, v in os.environ.items() if k != "HINDSIGHT_VERIFY"}
p = subprocess.run([sys.executable, "-c", "import hindsight; from hindsight.core import native as n, step as s; print(hindsight.__file__, n.ENGINE.API, n.LATER, 'verify', s.VERIFY)"], cwd=W, env=env, capture_output=True, text=True)
print("RESULT product", p.stdout.strip() or p.stderr[-400:], flush=True)
for t in sys.argv[1:]:
    p = subprocess.run([sys.executable, "tests/" + t + ".py"], cwd=W, env=env, capture_output=True, text=True, errors="replace"); o = p.stdout + p.stderr
    print("RESULT", t, "exit", p.returncode, "passed", len(re.findall(r"^\s*(?:PASS|ok)\b", o, re.M)), [x[:200] for x in o.splitlines() if re.search(r"FAIL|Error", x)][:6], flush=True)
