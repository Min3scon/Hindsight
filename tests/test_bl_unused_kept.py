"""#868: a material and an action a person kept with a fake user are in the file, fake user on, after the object's own
timeline went to its start (which uses them) and back to its end, and in the saved file.

Run: blender -b --factory-startup --python tests/test_bl_unused_kept.py (or tests/run_tests.py).
"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime


def done(label=None):
    for _ in (0, 1):
        bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
        if label:
            datarec.finish_operation(label)


def walk(kind, use, unuse):
    H.fresh(); bpy.ops.mesh.primitive_cube_add(); ob = bpy.context.object
    prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.context.scene.hindsight.use_global = False; use(ob)
    datarec.set_file_tracked(True); done("Start")          # it was there before the first step
    unuse(ob); getattr(bpy.data, kind)["Kept"].use_fake_user = True; done("Unlink")
    n = sum(len(h.entries) for h in runtime.reg().all()); h = runtime.reg().history_for(idmap.uid_of(ob))
    for pos in (0, len(h.entries), 0, len(h.entries)):
        runtime._goto_history(h, pos, True); done()
        assert "Kept" in getattr(bpy.data, kind), f"{kind}: gone at {pos}"
    assert getattr(bpy.data, kind)["Kept"].use_fake_user, f"{kind}: its fake user is off"
    assert n == sum(len(h.entries) for h in runtime.reg().all()), f"{kind}: the slider made a step"
    path = os.path.join(tempfile.mkdtemp(), "kept.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path)
    assert "Kept" in getattr(bpy.data, kind), f"{kind}: not in the saved file"


def test_a_material_kept_with_a_fake_user():
    walk("materials", lambda ob: ob.data.materials.append(bpy.data.materials.new("Kept")), lambda ob: ob.data.materials.clear())


def test_an_action_kept_with_a_fake_user():
    def use(ob):
        ob.keyframe_insert("location", frame=1); ob.animation_data.action.name = "Kept"
    walk("actions", use, lambda ob: setattr(ob.animation_data, "action", None))


for fn in (test_a_material_kept_with_a_fake_user, test_an_action_kept_with_a_fake_user):
    H.run(fn)
H.finish()
