"""f830d_price.py TREE : 300 bones; ms of a pose step, a move of another object, the delete, the jump back over it and forward."""
import os, sys, time
sys.path.insert(0, sys.argv[-1]); os.chdir(sys.argv[-1])
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl
import hindsight
C = bpy.context; L.fresh_scene()
bpy.ops.object.empty_add(); other = C.object; other.name = "Other"
bpy.ops.object.armature_add(); ob = C.object; ob.name = "Rig"
bpy.ops.object.mode_set(mode="EDIT")
for i in range(299):
    e = ob.data.edit_bones.new("b%d" % i); e.head, e.tail = (i, 0, 0), (i, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.data.objects["A"].modifiers.new("Rig", "ARMATURE").object = ob
other.parent = ob
L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); L.tick_like("Start")
def timed(f):
    t = time.perf_counter(); f(); return (time.perf_counter() - t) * 1000
length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
pose, move, delete, back, forward = [], [], [], [], []
for k in range(9):
    for b in bpy.data.objects["Rig"].pose.bones: b.location = (k + 1, 2, 3)
    C.view_layer.update(); pose.append(timed(lambda: L.tick_like("Pose")))
    bpy.data.objects["Other"].location.x = k + 1
    C.view_layer.update(); move.append(timed(lambda: L.tick_like("Move")))
for k in range(9):
    bpy.data.objects.remove(bpy.data.objects["Rig"]); delete.append(timed(lambda: L.tick_like("Delete")))
    n = length()
    back.append(timed(lambda: runtime.goto(C, n - 1)))
    forward.append(timed(lambda: runtime.goto(C, n)))
    runtime.goto(C, n - 1); runtime._tick_once(); datarec.tick()
m = lambda x: round(sorted(x)[len(x) // 2], 2)
print("RESULT", os.path.dirname(hindsight.__file__), "steps", n, "pose", m(pose), "move", m(move), "delete", m(delete), "back", m(back), "forward", m(forward), flush=True)
os._exit(0)
