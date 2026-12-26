"""test_objects_added_deleted N times, each with other random ids; prints what differs."""
import os, sys, random
W = os.environ["HS_W"]; N = int(os.environ.get("HS_N", "20"))
sys.path.insert(0, W)
src = open(W + "/tests/test_bl_tier1.py", encoding="utf-8").read()
src = src.split("\nfor t in (test_parenting")[0]
src = src.replace("        assert scene_state() == states[pos], (pos,", "        assert scene_state() == states[pos], (pos, DIFF(scene_state(), states[pos]),")
def DIFF(a, b):
    out = []
    for k in {*a, *b}:
        x, y = a.get(k), b.get(k)
        if x != y:
            out.append((k, "gone" if x is None else "extra" if y is None else [(i, repr(p)[:300], repr(q)[:300]) for i, (p, q) in enumerate(zip(x, y)) if p != q]))
    return out
g = {"__name__": "t1", "__file__": W + "/tests/test_bl_tier1.py", "DIFF": DIFF}
exec(compile(src, "t1", "exec"), g)
import bpy, hindsight, collections, traceback
print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
c = collections.Counter()
for i in range(N):
    try:
        g["test_objects_added_deleted"](); c["ok"] += 1
    except AssertionError as e:
        c["red"] += 1
        if c["red"] < 4: print("RESULT red", i, str(e)[:900], traceback.extract_tb(e.__traceback__)[-1].lineno, flush=True)
print("RESULT", dict(c), flush=True)
os._exit(0)
