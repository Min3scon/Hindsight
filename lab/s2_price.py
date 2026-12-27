"""s2_price.py points|objects: the first stroke through a linked copy, eight more, and the operation after the first. ms"""
import os, resource, statistics, sys, time
import bpy, hindsight
import tests.harness as H, tests.t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime
prefs.FORCE["record_scope"] = "EVERYTHING"
H.fresh()
a = H.make_mesh(1000000 if sys.argv[1] == "points" else 1500, name="O")
if sys.argv[1] == "objects":
    me = bpy.data.meshes.new("s"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    for i in range(2000): bpy.context.collection.objects.link(bpy.data.objects.new("x%d" % i, me.copy()))
b = bpy.data.objects.new("B", a.data); bpy.context.collection.objects.link(b)
L.track_all(); datarec.finish_operation("start")
bpy.context.view_layer.objects.active = b
def one(i):
    H.enter(b, "SCULPT"); H.fake_stroke(b, i, n=5); t = time.perf_counter(); assert runtime.commit(b) is not None
    return (time.perf_counter() - t) * 1000
def op():
    H.enter(b, "OBJECT"); b.data.update(); bpy.context.view_layer.update(); t = time.perf_counter(); datarec.finish_operation("Move")
    return (time.perf_counter() - t) * 1000
first = one(1); after = op()
print("TIME", first, statistics.median([one(i) for i in range(2, 10)]), after, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, flush=True)
os._exit(0)
