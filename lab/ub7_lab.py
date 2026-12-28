"""ub7_lab.py kept: the new test on ours (three hash seeds), without the kept record's words, on the base
ub7_lab.py mem: MB in loose._GONE_SNAPS after 500 acts with 50 actions made and deleted, and with one 2048 image"""
import os, shutil, subprocess, sys
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}
F = "test_bl_kept_record.py"
say = lambda *x: print("RESULT", *x, flush=True)
def run(tree, script, seed):
    p = subprocess.run([sys.executable, script], cwd=tree, env=dict(E, PYTHONPATH=tree + ":" + ENG[tree], HINDSIGHT_VERIFY="1", PYTHONHASHSEED=seed), capture_output=True, text=True, errors="replace", timeout=1500)
    return p.returncode, [x[:300] for x in (p.stdout + p.stderr).splitlines() if x.startswith(("PASS", "FAIL", "MEM")) or "Error" in x][:8]
for t in (N, B):
    say("TREE", subprocess.run([sys.executable, "-c", "import importlib.util as u; print(u.find_spec('hindsight').origin)"], env=dict(E, PYTHONPATH=t + ":" + ENG[t]), capture_output=True, text=True).stdout.strip())
if sys.argv[1] == "kept":
    for s in ("31337", "8128", "77"): say("OURS", s, run(N, N + "/tests/" + F, s))
    shutil.copy(N + "/tests/" + F, B + "/tests/" + F); say("BASE", run(B, B + "/tests/" + F, "31337"))
    p = N + "/hindsight/bl/adapters/loose.py"; x = open(p, encoding="utf-8").read(); old = "c or _GONE_SNAPS.get(u)"
    assert x.count(old) == 1; open(p, "w", encoding="utf-8").write(x.replace(old, "c"))
    for s in ("31337", "8128"): say("WITHOUT", s, run(N, N + "/tests/" + F, s))
else:
    say(run(N, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ub7_mem.py"), "31337"))
say("END", sys.argv[1])
