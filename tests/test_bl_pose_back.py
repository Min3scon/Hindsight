import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""An armature deleted and brought back by the slider has its pose, its bones' constraints and custom properties: at once,
and in a file opened after the deletion. No jump makes or cuts a step."""
import tempfile
import bpy
import tests.harness as H
from tests import test_bl_evening_rest as E
from tests import t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime

def posed():
    bone = bpy.data.objects["Rig"].pose.bones[0]
    bone.rotation_quaternion = (0.5, 0.5, 0.5, 0.5)
    bone.constraints.new("LIMIT_LOCATION")
    bone["p"] = 5


def seen():
    bone = bpy.data.objects["Rig"].pose.bones[0]
    return [round(x, 3) for x in bone.rotation_quaternion], [c.type for c in bone.constraints], bone.get("p")

def check(back, reopen=False):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.object.armature_add(); bpy.context.object.name = "Rig"
    bpy.context.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up"); E.look()
    bpy.context.scene.hindsight.use_global = True
    E.act(posed)
    want = seen()
    E.act(lambda: bpy.ops.object.delete())
    n = runtime.scrub_info(bpy.context)["len"]
    with tempfile.TemporaryDirectory() as d:
        if reopen:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "a.blend"))
            bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "a.blend"))
            E.look()
        back(n - 1)
        assert seen() == want, (seen(), want)
        assert (runtime.scrub_info(bpy.context)["pos"], runtime.scrub_info(bpy.context)["len"]) == (n - 1, n)

def test_drag(): check(lambda k: E.bar(E.way(k)))
def test_click(): check(lambda k: E.goto("global", k))
def test_opened(): check(lambda k: E.bar(E.way(k)), True)

if __name__ == "__main__":
    for t in (test_drag, test_click, test_opened):
        H.run(t)
    H.finish()
