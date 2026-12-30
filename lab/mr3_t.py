"""mc1_x.py test | prof N | price N K | acts x   (lab)"""
import os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
if sys.argv[1] == "test":
    F = "tests/test_bl_world_back.py"; shutil.copy(os.environ["HS_W"] + "/" + F, os.environ["HS_BASE"] + "/" + F)
    for tag, w, g in (("NEW", "HS_W", "HS_ENG"), ("NEW", "HS_W", "HS_ENG"), ("BASE", "HS_BASE", "HS_BASE_ENG")):
        for seed in ("3", "8", "21"):
            e = dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[g], PYTHONHASHSEED=seed, HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
            q = subprocess.run([sys.executable, "-u", F], cwd=os.environ[w], env=e, capture_output=True, text=True, errors="replace"); ls = (q.stdout + q.stderr).splitlines()
            print("ROW", tag, seed, "rc", q.returncode, "PASS", sum(l.startswith("PASS") for l in ls), "FAIL", [l[:60] for l in ls if l.startswith("FAIL")], [l[:330] for l in ls if l.startswith("AssertionError") or "Error:" in l][:2], flush=True)
elif sys.argv[1] == "prof":
    import cProfile, io, pstats, mr1_p
    os.chdir(os.environ["HS_W"]); X = mr1_p.load(); mr1_p.load = lambda: X; n = int(sys.argv[2]); at = [None]
    P = {"commit": cProfile.Profile(), "again": cProfile.Profile()}; go, fin = X.runtime.global_goto, X.datarec.finish_operation
    def goto(c, p):
        was, at[0] = at[0], p
        return P["again"].runcall(go, c, p) if was == 0 else go(c, p)
    X.runtime.global_goto = goto
    X.datarec.finish_operation = lambda l, *a, **k: P["commit"].runcall(fin, l, *a, **k) if l == "Move" else fin(l, *a, **k)
    print("ROW prof", n, mr1_p.price(n, n))
    for k, p in P.items():
        o = io.StringIO(); pstats.Stats(p, stream=o).sort_stats("cumtime").print_stats(34)
        for l in o.getvalue().splitlines():
            w = l.split()
            if len(w) > 5 and w[0][0].isdigit() and ":" in l: print("ROW", k, w[0], w[1], w[3], w[-1].rsplit("/", 1)[-1][-55:])
    sys.stdout.flush(); os._exit(0)
else: os.execv(sys.executable, [sys.executable, "-u", HERE + "/mr1_p.py", *sys.argv[1:]])
