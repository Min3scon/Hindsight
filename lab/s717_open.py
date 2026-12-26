"""write FILE | open FILE: 1,000 objects, each with a Geometry Nodes modifier that has two bools and an int; RESULT open ms of 4 (first one left out)"""
import os, sys, time, statistics as st
MODE, F = sys.argv[-2:]
import bpy
import tests.harness as H
import hindsight
from hindsight.bl import datarec, prefs, runtime
C, D = bpy.context, bpy.data
print("RESULT LOADED", hindsight.__file__, datarec.__file__, flush=True)
def timer(n=2):
    for _ in range(n): C.view_layer.update(); runtime._tick_once(); datarec.tick()
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
steps = lambda: sum(len(h.entries) for h in runtime.reg().all())
if MODE == "write":
    g = D.node_groups.new("G", "GeometryNodeTree"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    ids = [g.interface.new_socket(n, in_out="INPUT", socket_type="NodeSocket" + t).identifier for n, t in (("P", "Bool"), ("Q", "Bool"), ("N", "Int"))]
    obs = []
    for i in range(1000):
        me = D.meshes.new(f"O{i}"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        o = D.objects.new(f"O{i}", me); o["on"] = True; C.scene.collection.objects.link(o); o.modifiers.new("GN", "NODES").node_group = g; obs.append(o)
    C.view_layer.update(); datarec.set_file_tracked(True); timer(3); datarec.finish_operation("Start"); timer()
    for o in obs:
        m = o.modifiers["GN"]
        if bpy.app.version >= (5, 2): setattr(getattr(m.properties.inputs, ids[0]), "value", True)
        else: m[ids[0]] = True
        o.location.z = 1; o.update_tag()
    C.view_layer.update(); datarec.finish_operation("On"); timer(3)
    bpy.ops.wm.save_as_mainfile(filepath=F); print("RESULT written steps", steps(), flush=True)
else:
    n = [0]; f0 = runtime._saved_or_dropped; spent = [0.0]
    def counted(*a):
        t = time.perf_counter(); r = f0(*a); spent[0] += time.perf_counter() - t; n[0] += 1; return r
    runtime._saved_or_dropped = counted
    ts, own = [], []
    for _ in range(5):
        spent[0] = 0.0; n[0] = 0
        t = time.perf_counter(); bpy.ops.wm.open_mainfile(filepath=F); timer(); ts.append((time.perf_counter() - t) * 1000); own.append(spent[0] * 1000)
    print("RESULT open", f"{st.median(ts[1:]):.1f}", "of it _saved_or_dropped", f"{st.median(own[1:]):.1f}", "calls", n[0], "steps", steps(), flush=True)
sys.stdout.flush(); os._exit(0)
