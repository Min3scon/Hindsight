"""k2_time.py KIND N : N objects added one step each and changed one step each, slider at 0, then saves in turns."""
import os, sys, time, tempfile
KIND, N = sys.argv[1], int(sys.argv[2])
W = os.environ["HS_W"]; sys.path.insert(0, W)
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import datarec, idmap, persistence as ps, runtime
C, D = bpy.context, bpy.data
def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
H.fresh()
bpy.ops.mesh.primitive_cube_add()
L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
t = time.time()
obs = []
for i in range(N):
    if KIND == "light": d = D.lights.new("L", "POINT")
    elif KIND == "armature": d = D.armatures.new("A")
    else:
        d = D.meshes.new("M"); d.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    ob = D.objects.new("O", d); C.scene.collection.objects.link(ob); obs.append(ob.name)
    tick(); L.tick_like("Add")
print("RESULT added", N, "steps", length(), round(time.time() - t, 1), "s", flush=True)
for n in obs:
    D.objects[n].location.x += 1; D.objects[n].update_tag(); tick(); L.tick_like("Move")
print("RESULT moved, steps", length(), round(time.time() - t, 1), "s", flush=True)
F = tempfile.mkdtemp(prefix="k2t_")
real = getattr(ps, "_hold_unused", None)
def save(name):
    p = os.path.join(F, name + ".blend"); t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=p); s = time.perf_counter() - t
    return s, os.path.getsize(p)
def turns(what):
    save("warm"); a, b, size = [], [], {}
    for _ in range(5):
        if real:
            ps._hold_unused = lambda text: None
        s, z = save("off"); a.append(s); size["off"] = z
        if real:
            ps._hold_unused = real; s, z = save("on"); b.append(s); size["on"] = z
    f = lambda x: " ".join(f"{v:.3f}" for v in x) + (f" median {sorted(x)[2]:.3f}" if x else "")
    print("RESULT", bpy.app.version_string[:4], KIND, N, what, "| line", f(a), "| here", f(b), "| bytes", size, flush=True)
turns("at the end, nothing unused")
runtime.goto(C, 0); tick(); tick()
c = {"light": D.lights, "armature": D.armatures, "mesh": D.meshes}[KIND]
print("RESULT at 0: objects", len(D.objects), "unused blocks", sum(not d.users for d in c), "steps", length(), flush=True)
turns("at 0")
x = D.armatures.new("Stray"); idmap.uid_of(x, create=True)
turns("at 0, one block no step names")
print("RESULT steps", length(), "stray users", x.users, flush=True)
os._exit(0)
