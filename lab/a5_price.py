"""a5_price.py N: N linked copies of one mesh of 20000 points: a quiet tick, a tick after a copy moved, a jump of one step, one over all, a save. ms"""
import os, statistics, sys, tempfile, time
import bpy, hindsight
import tests.harness as H, tests.t1_gate_lib as L
from hindsight.bl import datarec, runtime
CLOCK = [100.0]; datarec._now = lambda: CLOCK[0]
C, D = bpy.context, bpy.data
L.fresh_scene()
for o in list(D.objects): D.objects.remove(o)
a = H.make_mesh(20000, name="A"); objs = [a]
for i in range(int(sys.argv[1])):
    c = a.copy(); c.name = "c%d" % i; C.scene.collection.objects.link(c); objs.append(c)
L.track_all(); C.scene.hindsight.use_global = True; L.tick_like("baseline")
def t(f):
    s = time.perf_counter(); f(); return (time.perf_counter() - s) * 1000
def tick():
    CLOCK[0] += 1.0; C.view_layer.update(); return t(lambda: (runtime._tick_once(), datarec.tick()))
for _ in range(3): tick()
seqs = [L.max_seq()]
for i in range(10):
    o = objs[(i * 7) % len(objs)]
    H.enter(o, "SCULPT"); H.fake_stroke(o, i + 1, n=30); runtime.commit(o); H.enter(o, "OBJECT"); L.tick_like("s"); tick(); seqs.append(L.max_seq())
quiet = statistics.median(tick() for _ in range(15))
def moved():
    objs[-1].location.x += 1; objs[-1].data.update(); return tick()
after = statistics.median(moved() for _ in range(7)); seqs.append(L.max_seq())
one, far, jt = [], [], []
for _ in range(5):
    one.append(t(lambda: L.goto_after(seqs[-3]))); jt.append(tick()); one.append(t(lambda: L.goto_after(seqs[-2]))); jt.append(tick())
for _ in range(5):
    far.append(t(lambda: L.goto_after(seqs[0]))); tick(); far.append(t(lambda: L.goto_after(seqs[-1]))); tick()
p = os.path.join(tempfile.mkdtemp(), "x.blend"); save = [t(lambda: bpy.ops.wm.save_as_mainfile(filepath=p)) for _ in range(5)]
print("STEPS", len(seqs), len(set(seqs)), hindsight.__file__, flush=True)
print("TIME", quiet, after, *map(statistics.median, (one, jt, far, save)), flush=True)
os._exit(0)
