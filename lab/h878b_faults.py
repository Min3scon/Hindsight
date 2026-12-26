import os, re, subprocess, sys
from h878b_flist import F
W = os.environ["HS_W"]
env = dict(os.environ, PYTHONHASHSEED="0", HINDSIGHT_VERIFY="1")
for name, f, a, b in F:
    p = W + "/" + f; src = open(p, encoding="utf8").read(); assert not a or src.count(a) == 1, (name, src.count(a))
    open(p, "w", encoding="utf8").write(src.replace(a, b) if a else src)
    for t in ("test_bl_no_helper_thread", "test_bl_journal_writer", "test_bl_persistence"):
        try:
            r = subprocess.run([sys.executable, f"{W}/tests/{t}.py"], cwd=W, env=env, capture_output=True, text=True, errors="replace", timeout=180)
            bad = [l.strip()[:110] for l in (r.stdout + r.stderr).splitlines() if re.search(r"^\s*FAIL|AssertionError", l)]; red = bool(bad or r.returncode); c = r.returncode
        except subprocess.TimeoutExpired: bad, red, c = ["runs for ever"], True, "timeout"
        print("RESULT", name, "|", t, "exit", c, "RED" if red else "green", bad[:1], flush=True)
        if a and red: break
    open(p, "w", encoding="utf8").write(src)
print("RESULT END", flush=True)
