import os, sys, time
import bpy, numpy as np
import tests.harness as H
import hindsight
from hindsight.bl import datarec, prefs, runtime
C, D, O = bpy.context, bpy.data, bpy.ops
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; runtime.set_global(C, False); datarec.set_file_tracked(True)
O.mesh.primitive_grid_add(x_subdivisions=316, y_subdivisions=315); o = C.object
def did(f): f(); C.view_layer.update(); datarec.finish_operation("Did"); runtime._tick_once(); datarec.tick()
def push():
    O.object.mode_set(mode="EDIT"); O.mesh.select_all(action="SELECT"); O.transform.translate(value=(0, 0, 1)); O.object.mode_set(mode="OBJECT")
did(lambda: [o.shape_key_add(name="K%d" % i, from_mix=False) for i in range(20)])
did(lambda: setattr(o, "active_shape_key_index", 1)); did(push); did(push); did(lambda: o.shape_key_add(name="last", from_mix=False)); did(push)
n = runtime.scrub_info(C)["len"]; t = []; was = [(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries]
for r in range(4):
    a = time.perf_counter()
    for k in [*range(n - 1, 1, -1), *range(3, n + 1)]: runtime.goto(C, k)
    t.append(time.perf_counter() - a)
print("RESULT", "steps", "same" if was == [(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries] else "CUT", o.mode, os.path.dirname(hindsight.__file__)[-40:], len(o.data.vertices), "points, places", n, "walk down and up, s:", round(sorted(t)[1], 3), flush=True); os._exit(0)
