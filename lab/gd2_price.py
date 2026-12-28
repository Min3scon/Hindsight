import json, os, statistics, sys, time
W = sys.argv[1]; sys.path[:0] = [W]
import numpy as np, bpy, hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
C, N = bpy.context, [int(x) for x in (sys.argv[2] if len(sys.argv) > 2 else "1000000,100000").split(",")]
def mesh(n, name):
    me = bpy.data.meshes.new(name); me.vertices.add(n)
    me.vertices.foreach_set("co", np.random.default_rng(1).random(n * 3, np.float32)); o = bpy.data.objects.new(name, me); C.scene.collection.objects.link(o); return o
def stroke(o, i, n):
    c = np.empty(n * 3, np.float32); o.data.vertices.foreach_get("co", c); a = i * 997 % (n // 2) * 3; c[a:a + 27000] += .01
    o.data.vertices.foreach_set("co", c); o.data.update(); C.view_layer.update()
    t = time.perf_counter(); L.tick_like("stroke"); return (time.perf_counter() - t) * 1000
def ms(f):
    t = time.perf_counter(); f(); return (time.perf_counter() - t) * 1000
L.fresh_scene(); [bpy.data.objects.remove(o) for o in list(bpy.data.objects)]
o = mesh(N[0], "Big"); C.view_layer.objects.active = o; o.select_set(True); L.track_all(); L.tick_like("base"); out = {}
s = [stroke(o, i, N[0]) for i in range(14)]; h = runtime.history_of(o); assert len(h.entries) >= 14, len(h.entries)
out["stroke 1M"] = statistics.median(s[2:]); n = len(h.entries)
out["undo 1M"] = statistics.median([ms(lambda: runtime.goto(C, n - 1 - i % 2 * -1)) for i in range(12)]); assert h.cursor == n
bpy.data.objects.remove(o); L.fresh_scene(); [bpy.data.objects.remove(x) for x in list(bpy.data.objects)]
o = mesh(N[1], "Mid"); C.view_layer.objects.active = o; o.select_set(True); L.track_all(); L.tick_like("base")
s = [stroke(o, i, N[1]) for i in range(300)]; h = runtime.history_of(o); n = len(h.entries); assert n >= 300, n
out["stroke 100k"] = statistics.median(s[5:]); out["jump 300"] = statistics.median([ms(lambda: runtime.goto(C, n if i % 2 else n - 300)) for i in range(12)])
print("ONE", json.dumps(out), flush=True); os._exit(0)
