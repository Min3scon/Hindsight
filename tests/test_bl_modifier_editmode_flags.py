"""#248, from #245 (found by mpfb's "create human" in the #15 harness): a modifier's "Edit Mode" and "On Cage" buttons
(show_in_editmode, show_on_cage) are saved in the .blend and change what the user sees in Edit Mode, and the
modifier adapter records them (_MOD_SKIP leaves them in). A Mask modifier is off in Edit Mode by default;
switched on, they must come back after a step back and forward and after a save and reopen. No add-on: the
harness's stand-in add-on (hs_fake_addon) only hosts the run, the operation is plain bpy."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import addon_harness as AH
from tests.test_bl_addon_harness import PKG, _folder


def _new_object_with_mask():
    """What mpfb does: a new mesh object, and on it a Mask modifier with both buttons on, in one operation."""
    ob = bpy.data.objects.new("Masked", bpy.data.meshes.new("Masked"))
    bpy.context.scene.collection.objects.link(ob)
    ob.vertex_groups.new(name="helpers")
    m = ob.modifiers.new("Hide helpers", "MASK")
    m.vertex_group, m.invert_vertex_group = "helpers", True
    m.show_in_editmode = True
    m.show_on_cage = True


def _mask_on_existing():
    ob = bpy.data.objects["A"]
    m = ob.modifiers.new("Hide helpers", "MASK")
    m.show_in_editmode = True
    m.show_on_cage = True


def _check(label, fn):
    res = AH.run_addon(PKG, _folder(), max_props=0, sweep=False, ops=[(label, fn)])
    assert res["status"] == "pass", res["problems"]


def test_new_object_with_mask_keeps_editmode_flags():
    _check("new object with a Mask in Edit Mode", _new_object_with_mask)


def test_mask_added_keeps_editmode_flags():
    _check("Mask in Edit Mode on A", _mask_on_existing)


if __name__ == "__main__":
    H.run(test_new_object_with_mask_keeps_editmode_flags)
    H.run(test_mask_added_keeps_editmode_flags)
    H.finish()
