import os, sys
sys.path.insert(0, os.environ["HS_W"])
import bpy
import tests.harness as H
from tests import test_bl_jump_silent_change as S
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters import loose
D = bpy.data; KINDS = set()
def size(x, had):
    if id(x) in had: return 0
    had.add(id(x)); KINDS.add(type(x).__name__); n = sys.getsizeof(x)
    if isinstance(x, dict): x = [*x.keys(), *x.values()]
    return n + sum(size(y, had) for y in x) if isinstance(x, (list, tuple, set, frozenset)) else n
def say(w, acts): print("MEM", w, "acts", acts, "steps", S.end(), "kept records", len(loose._GONE_SNAPS), "MB", round(size(loose._GONE_SNAPS, set()) / 2**20, 3), "in the file MB", round(size(loose._SNAPS, set()) / 2**20, 3), flush=True)
H.fresh(); bpy.ops.mesh.primitive_cube_add()
prefs.FORCE["record_scope"] = "EVERYTHING"; S.L.track_all(); datarec.set_file_tracked(True); runtime.set_global(bpy.context, True); S.look()
box = lambda: next(o for o in D.objects if o.type == "MESH")
def move(): box().location.x += 0.01
def new():
    a = D.actions.new("A"); a.use_fake_user = True
    b = box(); b.animation_data_create().action = a
    for f in range(20): b.keyframe_insert("location", frame=f)
    b.animation_data.action = None
def drop(): D.actions.remove(D.actions["A"])
n = 0
for i in range(50):
    for f in (new, drop, *[move] * 8): S.act(f); n += 1
say("actions", n)
def image():
    i = D.images.new("I", 2048, 2048); i.use_fake_user = True; i.pixels.foreach_set(__import__('numpy').random.default_rng(1).random(2048 * 2048 * 4, dtype='float32')); i.pack()
def gone(): D.images.remove(D.images["I"])
S.act(image); S.act(gone); say("and one packed image of 2048", n + 2)
print("MEM kinds", sorted(KINDS), flush=True)
os._exit(0)
