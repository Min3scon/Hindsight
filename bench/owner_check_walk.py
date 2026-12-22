"""#156 (R089): refresh_mesh_users() per call, 8 objects x 300 DATA steps each.

    python bench/owner_check_walk.py REPO CASE    # bpy module; CASE: single (8 meshes), shared (one mesh, 8 users,
                                                  # no mesh step), edited (shared, the owner has one mesh step)
"""
import sys, time
repo, case = sys.argv[sys.argv.index("--") + 1:][:2] if "--" in sys.argv else sys.argv[1:3]
sys.path.insert(0, repo)
import bpy
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
C = bpy.context
L.fresh_scene()
for o in [o for o in bpy.data.objects]:
    bpy.data.objects.remove(o)
bpy.ops.mesh.primitive_cube_add()
a = C.active_object
a.name = "A"
obs = [a]
for i in range(7):
    o = a.copy()
    if case == "single":
        o.data = a.data.copy()
    C.scene.collection.objects.link(o)
    obs.append(o)
L.track_all()
if case == "edited":            # the owner has a mesh step at the start
    bpy.ops.object.select_all(action="DESELECT"); a.select_set(True); C.view_layer.objects.active = a
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.transform.translate(value=(0, 0, 0.5)); L.tick_like("grab")
    bpy.ops.object.mode_set(mode="OBJECT"); L.tick_like("leave")
for k in range(300):
    for o in obs:
        o.location.x += 0.01
    L.tick_like("move")
from hindsight.bl import idmap
print("steps", sorted(len(runtime.reg().history_for(idmap.uid_of(o)).entries) for o in obs))
datarec.refresh_mesh_users()
n = 2000
best = 1e9
for _ in range(5):
    t = time.perf_counter()
    for _ in range(n):
        datarec.refresh_mesh_users()
    best = min(best, (time.perf_counter() - t) / n * 1000)
print(f"BENCH {case}: {best:.3f} ms per refresh, owner {datarec.mesh_owner_name(a)}")
sys.stdout.flush(); import os; os._exit(0)
