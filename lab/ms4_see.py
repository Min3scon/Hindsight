# ms4_see.py "" : the red tests of E and G on ours (seeds 3, 8) and on the base (3). J = a joined object came back in a jump (is its state
# the jump's own?), D = a jump ended (joined object C: do both states agree?), R = record_members, W = a shape written in Sculpt Mode, V = verdict
import os, re, subprocess, sys
CHILD = r'''
import sys, os, traceback, importlib
sys.path.insert(0, os.environ["MS4_W"] + "/tests"); sys.path.insert(0, os.environ["MS4_W"])
t = importlib.import_module(sys.argv[1])
import hindsight
print("LOADED", hindsight.__file__, flush=True)
from hindsight.bl import idmap, runtime as rt, joinsep, datarec, multires
now = {}
hook = joinsep.join_hook
def join_hook(step, forward, states):
    r = hook(step, forward, states)
    for i in (step.extra or {}).get("members") or ():
        u = i["uid"]
        if u in states and u in rt._STATES:
            now[u] = states[u]
            print("J", i["name"], "same state", states[u] is rt._STATES[u], "values jump/kept", len(states[u].values), len(rt._STATES[u].values), flush=True)
    return r
joinsep.join_hook = join_hook
jump = rt._jump
def _jump(h, pos, *a, **k):
    now.clear()
    r = jump(h, pos, *a, **k)
    for u, s in now.items():
        o, kept = rt.find_object(u), rt._STATES.get(u)
        if o is not None and kept is not None:
            print("D", o.name, "to", pos, "same state", s is kept, "differs from Blender", sorted(map(str, datarec._diff(kept.values, datarec.capture(o), {})))[:4], "of", len(kept.values), flush=True)
    return r
rt._jump = _jump
rec = joinsep.record_members
def record_members(h, found, states, label):
    print("R found", len(found), "states", len(states), label, flush=True)
    return rec(h, found, states, label)
joinsep.record_members = record_members
wm = rt._write_mesh
def _write_mesh(obj, mesh, st, keys, final):
    if obj.mode == "SCULPT":
        print("W handler", rt.IN_HANDLER[0], "keys", sorted(map(str, keys))[:4], "multires in Body", multires.MR_KEY in st.light, flush=True)
    return wm(obj, mesh, st, keys, final)
rt._write_mesh = _write_mesh
for n in sys.argv[2].split(","):
    try:
        if hasattr(t, "setup") and "keep" in sys.argv[1]: t.setup()
        getattr(t, n)()
        print("V PASS", n, flush=True)
    except BaseException as e:
        at = [x for x in traceback.extract_tb(e.__traceback__) if "tests" in x.filename][-1]
        print("V FAIL", n, "line", at.lineno, type(e).__name__, str(e)[:110], flush=True)
os._exit(0)
'''
child = os.path.join(os.environ["HS_OUT"], "ms4_child.py")
open(child, "w").write(CHILD)
for f, tests in (("test_bl_keep_picture", "test_join_6,test_join_13,test_the_slider_over_a_join_makes_no_step"),
                 ("test_bl_multires", "test_jumps_in_sculpt_mode_over_an_object_mode_change,test_record_everything_keeps_an_object_mode_change")):
    for who, seed in (("ours", "3"), ("ours", "8"), ("base", "3")):
        w, eng = (os.environ[k] for k in (("HS_W", "HS_ENG") if who == "ours" else ("HS_BASE", "HS_BASE_ENG")))
        env = dict(os.environ, MS4_W=w, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true")
        r = subprocess.run([sys.executable, child, f, tests], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=560)
        for x in dict.fromkeys((r.stdout + r.stderr).splitlines()):
            if re.match(r"(V|J|D|R|W|LOADED) |\w*Error\b", x):
                print("RESULT", who, seed, x[:260], flush=True)
