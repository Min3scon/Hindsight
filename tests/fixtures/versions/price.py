import os, sys; sys.path.insert(0, os.getcwd())
import statistics, time
import bpy, hindsight
import tests.harness as H
from hindsight.bl import datarec, runtime
C = bpy.context
out = []
for n in (1, 100):
    H.fresh()
    first = H.make_mesh(60, name="Head")
    obs = [first] + [bpy.data.objects.new(f"O{i}", first.data.copy()) for i in range(n - 1)]
    for o in obs[1:]:
        C.scene.collection.objects.link(o)
    C.view_layer.objects.active = first
    datarec.set_file_tracked(True); runtime.set_global(C, True); datarec.prime()
    for i in range(50):
        for o in obs:
            o.location.x += 0.5
        C.view_layer.update()
        datarec.finish_operation("Move")
    for k, times in ((1, 30), (5, 20), (40, 6)):
        t = []
        for r in range(times if n == 1 else times // 3):
            a = time.perf_counter(); runtime.goto(C, 50 - k, True); runtime.goto(C, 50, True)
            t.append((time.perf_counter() - a) / 2)
        out.append(f"{n}x{k}={statistics.median(t) * 1000:.3f}")
print("USES", hindsight.__file__)
print("PRICE", *out)
