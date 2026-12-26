"""f899b_lab.py product|base N: the crash script N times, one line each"""
import os, subprocess, sys, time
w, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if sys.argv[1] == "product" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
here, t0, dead, n = os.path.dirname(os.path.abspath(__file__)), time.time(), 0, 0
env = dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONPATH=w + os.pathsep + eng, PYTHONFAULTHANDLER="1", F899_WT=w, F899_LIB=os.environ["HS_OUT"] + "/lib.blend")
while n < int(sys.argv[2]) and time.time() - t0 < 1400:
    p = subprocess.run([sys.executable, here + "/f899_crash.py"], cwd=w, env=env, capture_output=True, text=True, errors="replace"); n += 1
    o = p.stdout + p.stderr; over = "RESULT over" in o; dead += not over
    print("SUM run", n, "exit", p.returncode, "over" if over else "NOT OVER", flush=True)
    if n == 1 or not over: print("\n".join(x[:160] for x in o.splitlines() if x.startswith(("RESULT", "  File")) or "rror" in x)[-1800:], flush=True)
print("SUM END", sys.argv[1], "not over", dead, "of", n)
