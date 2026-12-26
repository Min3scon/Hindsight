"""e14_price.py N KIND: ms (middle of 11) of one Global jump there and back. KIND: move = each object moved once; mix = that, and a
collection, a material, a new and a removed object, a hidden one at the end; many = one object moved 300 times (own slider)"""
import os, statistics as st, sys, time
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime, adapters
N, KIND = int(sys.argv[1]), sys.argv[2]
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; D = bpy.data
for i in range(N): H.make_mesh(8, name=f"A{i}")
bpy.context.view_layer.update(); L.track_all(); datarec.finish_operation("set up")
def act(o, f):
    f(); o.update_tag(); bpy.context.view_layer.update(); datarec.tick(flush=True); datarec.finish_operation("act")
def mv(o): o.location.x += 1
if N >= 1000:      # one act for all: a step for each object, without 1,000 looks at 1,000 objects
    def every():
        for x in D.objects: x.location.x += 1; x.update_tag()
    act(D.objects["A0"], every)
for i in range(0 if N >= 1000 else N if KIND != "many" else 300):
    o = D.objects[f"A{i if KIND != 'many' else 0}"]; act(o, lambda: mv(o))
if KIND == "mix":
    a, b, sc = D.objects["A0"], D.objects["A1"], bpy.context.scene
    def coll(): c = D.collections.new("C"); sc.collection.children.link(c); c.objects.link(a)
    def mat(): m = D.materials.new("M"); m.use_fake_user = True; a.data.materials.append(m); a.data.update_tag()
    for x, f in ((a, coll), (a, mat), (a, lambda: H.make_mesh(8, name="B")), (a, lambda: D.objects.remove(D.objects["A2"])), (b, lambda: b.hide_set(True))): act(x, f)
T = {}
def wrap(m, n):
    f = getattr(m, n, None)
    if f is None: return
    def g(*a, **k):
        t = time.perf_counter(); r = f(*a, **k); T[n] = T.get(n, 0) + time.perf_counter() - t; return r
    setattr(m, n, g)
if len(sys.argv) > 3:
    for x in ("left_behind", "_numbers"): wrap(datarec, x)
    wrap(adapters, "scene_loose")
h = runtime.history_of(D.objects["A0"]) if hasattr(runtime, "history_of") else next(h for h in runtime.reg().histories.values() if h.uid == idmap.uid_of(D.objects["A0"]) or idmap.uid_of(D.objects["A0"]) in h.members)
bpy.context.scene.hindsight.use_global = KIND != "many"
time.sleep(1.0)
if len(sys.argv) > 3:       # the bar's own drag: press on a quarter, three moves, release
    from hindsight.bl import scrubber
    scrubber.pos_from_x = lambda x, lay, n: x; scrubber._clock = (lambda c=[0.0]: c.__setitem__(0, c[0] + 1) or c[0]); R = []
    def ms(f, *a): t = time.perf_counter(); f(*a); bpy.context.view_layer.update(); return (time.perf_counter() - t) * 1000
    for k in range(11):
        i = runtime.scrub_info(bpy.context); a = int(i["pos"]); b = 0 if a else int(i["len"]); C = bpy.context; d = scrubber._Drag(None, i); p = [round(a + (b - a) * x / 4) for x in (1, 2, 3, 4)]
        R.append((ms(d.begin, C, p[0]), max(ms(d.move, C, x) for x in p[1:]), ms(d.end, C)))
    for j, x in enumerate(("press", "frame", "release")): print("RESULT", x, round(st.median(r[j] for r in R), 2), flush=True)
    os._exit(0)
R = []
for k in range(11):
    T.clear(); t = time.perf_counter()
    if KIND == "many": runtime.goto_history(h, 0 if k % 2 == 0 else 10 ** 6) if hasattr(runtime, "goto_history") else runtime._goto_history(h, 0 if k % 2 == 0 else len(h.entries), True)
    else: runtime.global_goto(bpy.context, 0 if k % 2 == 0 else 10 ** 6)
    R.append(dict(T, jump=time.perf_counter() - t))
n = [e.step is None for x in runtime.reg().histories.values() for e in x.entries]
print("RESULT", KIND, N, {k: round(st.median(r.get(k, 0) for r in R) * 1000, 2) for k in R[1]}, "steps", len(n), "packed", sum(n), flush=True); os._exit(0)
