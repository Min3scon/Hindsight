"""relcut1_run.py TREE(new|old) SEEDS CASES|all [MODES] : every case in its own process, 4 beside each other"""
import os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
E = os.environ; new = sys.argv[1] == "new"; T = E["HS_W" if new else "HS_BASE"]; eng = E["HS_ENG" if new else "HS_BASE_ENG"]
me = os.path.join(os.path.dirname(os.path.abspath(__file__)), "relcut1_att.py")
cases = re.findall(r'"(\w+)": \[A', open(me, encoding="utf-8").read())
if sys.argv[3] != "all": cases = sys.argv[3].split(",")
modes = sys.argv[4].split(",") if len(sys.argv) > 4 else ["global", "own", "attack"]
def one(j):
    try: r = subprocess.run([sys.executable, me, T, *j], capture_output=True, text=True, timeout=300, cwd=T, env=dict(E, PYTHONPATH=T + os.pathsep + eng))
    except subprocess.TimeoutExpired: return j, ["TIMEOUT"]
    lines = [x[7:] for x in (r.stdout or "").splitlines() if x.startswith("RESULT ")]
    return j, lines if lines and lines[-1].endswith("ENDED") else lines + [f"DIED {r.returncode} {r.stderr[-300:]!r}"]
jobs = [(c, m, str(s)) for c in cases for m in modes for s in range(int(sys.argv[2]))]
f = False
with ThreadPoolExecutor(4) as ex:
    for j, lines in ex.map(one, jobs):
        for x in lines:
            if " FILE " in x:
                if not f: print("RESULT", x); f = True
                assert T in x, x
            elif not x.endswith("ENDED") and " STEPS " not in x: print("RESULT", x)
print("RESULT ALL DONE", len(jobs))
