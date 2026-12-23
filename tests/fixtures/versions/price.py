import os, sys; sys.path.insert(0, os.getcwd())
import statistics, time
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
C = bpy.context
real, out = datarec._read_back, []
for n, every in ((3, False), (500, False), (500, True)):
    H.fresh()
    first = H.make_mesh(60, name="Head")
    obs = [first] + [bpy.data.objects.new(f"O{i}", first.data.copy()) for i in range(n - 1)]
    for o in obs[1:]:
        C.scene.collection.objects.link(o)
    C.view_layer.objects.active = first
    datarec.set_file_tracked(True); runtime.set_global(C, True); datarec.prime()
    for i in range(50):
        for o in (obs if every else [obs[i % n]]):
            o.location.x += 0.5
        C.view_layer.update()
        datarec.finish_operation("Move")
    t = {(k, w): [] for k in ("jump", "drag") for w in ("without", "with")}
    for r in range(3 if every else 7):
        for w, f in (("without", lambda *a: None), ("with", real)) if r % 2 else (("with", real), ("without", lambda *a: None)):
            datarec._read_back = f
            runtime.goto(C, 50, True)
            a = time.perf_counter(); runtime.goto(C, 0, True); runtime.goto(C, 50, True)
            b = time.perf_counter()
            for g in range(49, -1, -1):
                runtime.goto(C, g, False, g < 49)
            t["jump", w].append((b - a) / 2); t["drag", w].append((time.perf_counter() - b) / 50)
    out.append(f"{n}{'all' if every else ''}: " + " ".join(f"{k}/{w}={statistics.median(v)*1000:.2f}ms" for (k, w), v in t.items()))
print("OUTCOMES price", " | ".join(out))
