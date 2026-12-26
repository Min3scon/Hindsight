"""gpc11_run.py TREES CASES MODES [flags]: comma lists; TREES W,B"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.abspath(__file__)); E = os.environ; TR = {"W": ("HS_W", "HS_ENG"), "B": ("HS_BASE", "HS_BASE_ENG")}
def go(a):
    t, c, m = a; w, e = (E[x] for x in TR[t])
    p = subprocess.run([sys.executable, os.path.join(here, "gpc11_a.py"), c, m, *sys.argv[4:]], cwd=w, env=dict(E, GPC_T=w, PYTHONPATH=w + os.pathsep + e, PYTHONHASHSEED="0"), capture_output=True, text=True, errors="replace")
    ls = [l[7:] for l in p.stdout.splitlines() if l.startswith("RESULT")]
    if not ls or ls[-1] != "ENDED": ls.append(f"BAD NOT ENDED {p.returncode} " + p.stderr.strip()[-300:])
    return [f"=== {t} {c} {m}", *ls]
ts, cs, ms = (x.split(",") for x in sys.argv[1:4])
with ThreadPoolExecutor(3) as ex:
    for o in ex.map(go, [(t, c, m) for c in cs for m in ms for t in ts]): print("\n".join(o), flush=True)
