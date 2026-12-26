"""One tree: HS_W; HS_N objects; HS_S scenes. RESULT tick ms (middle of 400), jump ms (middle of 40)."""
import os, sys, time, statistics as st
W, N, S = os.environ["HS_W"], int(os.environ["HS_N"]), int(os.environ["HS_S"])
sys.path.insert(0, W)
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
import hindsight
from hindsight.bl import adapters, datarec, idmap, prefs, runtime
D, C = bpy.data, bpy.context
H.fresh(); prefs.FORCE.update(record_scope="EVERYTHING", record_kinds=None)
for o in list(D.objects): D.objects.remove(o)
me = D.meshes.new("Tri"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
scenes = [C.scene] + [D.scenes.new("S%d" % i) for i in range(1, S)]
for i in range(N):
    o = D.objects.new("O%05d" % i, me); o.location.x = i; scenes[i % S].collection.objects.link(o)
clock = [100.0]; datarec._now = lambda: clock[0]; datarec._CLOCK.update(last=None, gap=0.0, batch=None)
def wait(dt=2.0, k=.25):
    end = clock[0] + dt; C.view_layer.update()
    while clock[0] < end - 1e-9:
        clock[0] += k; runtime._tick_once(); datarec.tick()
L.track_all()
for s in D.scenes: datarec.set_tracked(s, True)
L.tick_like("baseline"); datarec._RECENT.clear(); wait(3)
runtime.set_global(C, True)
for i in range(6):
    C.scene.objects[i].location.y = i + 1; wait()
C.scene.collection.objects.link(D.objects.new("Extra", me)); wait()
x = D.objects["Extra"]; D.objects.remove(x); wait()
def med(f, n):
    t = []
    for i in range(n):
        a = time.perf_counter(); f(i); t.append((time.perf_counter() - a) * 1000)
    return st.median(t)
C.view_layer.update(); wait(1)
def tick(_): clock[0] += .001; datarec.tick()
t = med(tick, 400)
h = runtime.reg().history_for(idmap.uid_of(C.scene)); from hindsight.core import globaltl
top = len(globaltl.global_groups(runtime.reg(), runtime._visible_uids()))
seq = [top - 1, top, 2, top - 2, 0, top, top - 1, 1]
j = med(lambda i: runtime.goto(C, seq[i % len(seq)]), 40)
note = getattr(adapters.objects, "note_unheld", None)
n = med(lambda _i: note(), 400) if note else 0
print("RESULT", N, "objects", S, "scenes: steps", top, "tick %.4f jump %.3f note %.4f" % (t, j, n), os.path.basename(os.path.dirname(os.path.dirname(hindsight.__file__))), flush=True)
os._exit(0)
