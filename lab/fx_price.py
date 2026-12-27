import os, sys, time
sys.path.insert(0, os.environ["HS_W"])
import bpy, hindsight
from tests import t1_gate_lib as L
D = bpy.data; print("PRODUCT", hindsight.__file__[-40:])
L.fresh_scene()
for i in range(1000):
    me = D.meshes.new(f"m{i}"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    bpy.context.scene.collection.objects.link(D.objects.new(f"m{i}", me))
L.track_all(); L.tick_like("baseline"); a = L.max_seq()
s = time.perf_counter(); D.batch_remove([m for m in D.meshes if m.name[0] == "m"]); L.tick_like("Delete"); w = time.perf_counter() - s; b = L.max_seq(); t = []
for _ in range(3):
    s = time.perf_counter(); L.goto_after(a); t.append(time.perf_counter() - s); assert len([o for o in D.objects if o.name[0] == "m"]) == 1000; L.goto_after(b)
print("PRICE step", round(w, 3), "back", round(sorted(t)[1], 3), flush=True); os._exit(0)
