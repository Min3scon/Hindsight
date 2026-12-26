import os, sys, traceback; W = os.environ["HS_TREE"]; sys.path.insert(0, W)
import tests.test_bl_keyed_number as T
from hindsight.bl.adapters import keyed as K
import bpy
def wrap(n):
    real = getattr(K, n)
    def f(*a):
        try: r = real(*a)
        except Exception: print("DBG RAISED", n, traceback.format_exc().splitlines()[-3:]); raise
        if n == "touch": print("DBG touch", sorted(p[:34] for ps in a[3].values() for p in ps)[:4], "vis", a[0].visible_get() if hasattr(a[0], "visible_get") else "-", "left", [x and x[1] for x in K._LEFT.values()], "before", list(K._BEFORE.values()), "end", [x[1] for x in K._END.values()], "touched", len(K._TOUCHED))
        if n == "settle_curves": print("DBG settle wrote", a[3], "same end", K._END.get(a[2].session_uid, (0,))[0] == K._end(a[4]), "live", T.out().default_value)
        return r
    setattr(K, n, f)
for n in ("touch", "settle_curves"): wrap(n)
def run(name, *acts):
    print("DBG ==", name); T.start(False)
    for a in acts: a()
    b = T.steps()
    for at in (0, None, 1, None):
        T.go(at); T.done(); T.done(); n = T.steps(); print("DBG at", at, "out %.3g" % T.out().default_value, "cut", len(b - n), "made", len(n - b))
        if n != b: break
def fr(n): T.C.scene.frame_set(n); T.done()
def key(): T.D.materials["Paint"].node_tree.keyframe_insert(T.PATH, frame=1); T.done("Insert Keyframe"); T.done()
run("2d", lambda: T.typed(0.7), lambda: fr(20), lambda: T.typed(1.0))
run("key", lambda: T.typed(0.7), key)
sys.stdout.flush(); os._exit(0)
