"""lab10.py scen SC [old] | one | cost: scenarios (old: the base writes the record), the ties' test on both trees, a stroke's cost"""
import os, statistics, subprocess, sys, tempfile
W, B, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
here = os.path.dirname(os.path.abspath(__file__))
def run(who, *cmd):
    root, eng = (W, os.environ["HS_ENG"]) if who == "new" else (B, os.environ["HS_BASE_ENG"])
    env = dict(os.environ, HS_W=root, WHO=who, PYTHONPATH=os.pathsep.join((root, eng)), TMPDIR=tempfile.mkdtemp())
    r = subprocess.run([sys.executable, *cmd], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    L = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    print(who, *(L or ["NO RESULT exit %d" % r.returncode, r.stdout[-900:]]), sep="\n", flush=True); return L
mode = sys.argv[1]
if mode == "scen":
    sc = sys.argv[2]; import bpy; v = "%d%d" % bpy.app.version[:2]
    run("old" if "old" in sys.argv else "new", here + "/multi_l.py", "make", sc)
    for who in ("new", "old"): run(who, here + "/multi_l.py", "open", sc)
    run("new", here + "/cmp_l.py", v, sc)
elif mode == "one":
    for who in ("new", "old"): run(who, os.path.abspath(__file__), "one1", W)
elif mode == "one1":
    root = os.environ["HS_W"]; sys.path.insert(0, root)
    src = open(sys.argv[2] + "/tests/test_core_journal_faults.py", encoding="utf-8").read().replace('sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))', "pass")
    g = {"__name__": "x", "__file__": root + "/tests/x.py"}; exec(compile(src, "x.py", "exec"), g)
    try: g["test_tied_objects_stop_together_the_others_go_on"](); print("RESULT PASS")
    except AssertionError as e: print("RESULT RED", str(e)[:200])
elif mode == "cost":
    t = {"new": [], "old": []}
    for i in range(6):
        for who in (("new", "old") if i % 2 else ("old", "new")): t[who] += [float(x.split()[1]) for x in run(who, os.path.abspath(__file__), "cost1")]
    a, b = (statistics.median(t[w]) for w in ("new", "old")); print("RESULT cost new %.4f ms old %.4f ms %+.2f %%" % (a, b, 100 * (a / b - 1)), t)
elif mode == "cost1":
    sys.path.insert(0, os.environ["HS_W"]); import time, bpy, tests.harness as H
    from hindsight.bl import runtime, datarec, prefs
    from tests import test_bl_recovery as R, t1_gate_lib as T
    H.fresh(); R.setup(); prefs.FORCE["record_scope"] = "EVERYTHING"; obs = [H.make_mesh(40, name="O%d" % i) for i in range(1000)]
    for i in range(1, 101): obs[i].parent = obs[0]
    big = H.make_mesh(20000, name="Big"); big.parent = obs[0]
    T.track_all(); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "c.blend")); H.enter(big, "SCULPT"); d = []
    for k in range(60):
        s = time.perf_counter(); R.stroke(big, k + 1, {}); runtime._tick_once(); datarec.tick(); d.append((time.perf_counter() - s) * 1e3)
    print("RESULT %.4f ms a stroke with its commit" % statistics.median(d[10:])); sys.stdout.flush(); os._exit(0)
