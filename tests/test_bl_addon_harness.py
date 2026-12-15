"""#15: the add-on harness (tests/addon_harness.py) itself. It is pointed at a folder holding an add-on
the way a downloaded one would be (the stand-in tests/addons/hs_fake_addon.py, wrapped as a package), so
the folder mode the owner's run uses is proven without fetching anything; and it must report a change
Hindsight did not record as a lost step, not pass it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from tests import addon_harness as AH
from hindsight.bl import datarec

C = bpy.context
DIR = tempfile.mkdtemp(prefix="hs_addon_dir_")
PKG = "hs_downloaded_fake"


def _folder():
    """The stand-in, as a downloaded add-on: a package with bl_info in a folder of add-ons."""
    os.makedirs(os.path.join(DIR, PKG), exist_ok=True)
    with open(os.path.join(DIR, PKG, "__init__.py"), "w") as f:
        f.write('bl_info = {"name": "HS fake", "blender": (4, 2, 0), "category": "Object"}\n'
                "from tests.addons.hs_fake_addon import register, unregister\n")
    return DIR


def _set_strength(v):
    return lambda: setattr(bpy.data.objects["A"].hsfake, "strength", v)


def test_folder_addon_passes():
    found = AH.find_addons(_folder())
    assert [m for m, _ in found] == [PKG], found
    res = AH.run_addon(PKG, found[0][1], max_props=12,
                       ops=[("set strength", _set_strength(0.6)), ("set strength again", _set_strength(0.3))])
    assert res["status"] == "pass", res
    assert res["steps"] >= 3 and res["swept"] >= 5, res               # the two ops, and the sweep of its settings
    assert set(res["phases"]) == {"record", "scrub", "reload", "addon missing", "addon state"}, res
    assert PKG not in bpy.context.preferences.addons                 # the harness switches it off again


def test_lost_step_is_reported():
    real = datarec.finish_operation

    def unrecorded():
        def once(label):                                  # the harness's tick after this op: no step
            datarec.finish_operation = real
        datarec.finish_operation = once
        _set_strength(0.9)()
    res = AH.run_addon(PKG, _folder(), max_props=0, sweep=False,
                       ops=[("set strength", _set_strength(0.6)), ("hidden", unrecorded)])
    assert res["status"] == "fail", res
    assert any("lost step" in p and "hidden" in p for p in res["problems"]), res["problems"]


PROXY = "hs_downloaded_proxy"
_PROXY_INIT = '''bl_info = {"name": "HS proxy", "blender": (4, 2, 0), "category": "Object"}
import bpy
from tests.addons import hs_fake_addon as F
def register():
    F.register()
    # like mmd_tools: a get/set proxy of the selection under the name "select", next to a property it keeps
    bpy.types.Object.select = bpy.props.BoolProperty(get=lambda s: s.select_get(), set=lambda s, v: s.select_set(v),
                                                     options={"SKIP_SAVE"})
    bpy.types.Object.hs_mark = bpy.props.BoolProperty()
def unregister():
    del bpy.types.Object.select, bpy.types.Object.hs_mark
    F.unregister()
'''


def _proxy_folder():
    d = tempfile.mkdtemp(prefix="hs_addon_dir_")
    os.makedirs(os.path.join(d, PROXY))
    with open(os.path.join(d, PROXY, "__init__.py"), "w") as f:
        f.write(_PROXY_INIT)
    return d


def _unrecorded(fn):
    """fn's change with no step made for it: the harness must report it as a lost step."""
    def op():
        real = datarec.finish_operation

        def once(label):
            datarec.finish_operation = real
        datarec.finish_operation = once
        fn()
    return op


def _gn_modifier():
    ng = bpy.data.node_groups.new("HS GN", "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    i, o = ng.nodes.new("NodeGroupInput"), ng.nodes.new("NodeGroupOutput")
    ng.links.new(i.outputs[0], o.inputs[0])
    bpy.data.objects["A"].modifiers.new("HS Nodes", "NODES").node_group = ng


def test_skipped_reads_are_narrow():
    """#245's skips (an add-on's Object.select proxy, a Geometry Nodes modifier's node_warnings, vrm's own
    addon_version preference) leave the properties beside them compared: a change of the add-on's other
    Object property, or of the same modifier's viewport switch, with no step is still a lost step."""
    A = lambda: bpy.data.objects["A"]
    ops = [("pick A alone", lambda: [o.select_set(o.name == "A") for o in C.scene.objects]),   # selection: not state
           ("mark A, unrecorded", _unrecorded(lambda: setattr(A(), "hs_mark", True)))]
    res = AH.run_addon(PROXY, _proxy_folder(), max_props=0, sweep=False, ops=ops)
    assert not any(".select" in p for p in res["problems"]), res["problems"]
    assert any("lost step" in p and "mark A" in p and "hs_mark" in p for p in res["problems"]), res["problems"]

    ops = [("GN modifier on A", _gn_modifier),
           ("hide it, unrecorded", _unrecorded(lambda: setattr(A().modifiers["HS Nodes"], "show_viewport", False)))]
    res = AH.run_addon(PKG, _folder(), max_props=0, sweep=False, ops=ops)
    assert any("lost step" in p and "hide it" in p and "show_viewport" in p for p in res["problems"]), res["problems"]

    # #15 sweep: mmd_tools' active_mesh_index (selection) goes, the same group's stored settings stay compared
    root = {"active_mesh_index": 4, "active_bone_index": 2, "show_meshes": True}
    assert AH._drop_group_not_state("mmd_root", root) == {"active_bone_index": 2, "show_meshes": True}
    assert AH._drop_group_not_state("other_root", root) == root                # only mmd_tools' group
    assert AH._drop_group_not_state("mmd_root", 4) == 4                        # not a group: untouched
    # mpfb's skips (#245): the macro proxies only on scenes and only by their prefix; the by-index enums exact
    assert AH._not_state("scenes", "mpfb_macropanel_gender") and AH._not_state("objects", "select")
    assert not AH._not_state("objects", "mpfb_macropanel_gender")             # another collection: compared
    assert not AH._not_state("scenes", "MPFB_MC_available_groups")            # by its stored index, still compared
    assert not AH._not_state("scenes", "mpfb_macro") and not AH._not_state("scenes", "select")
    assert ("scenes", "MPFB_MC_available_groups") in AH.STORED_ONLY
    assert ("scenes", "MPFB_MC_other_setting") not in AH.STORED_ONLY           # nearby MPFB_MC_*: compared by read

    real = AH.O.rna_dump
    AH.O.rna_dump = lambda d, depth: dict(d)               # a preferences dump, without bpy
    try:
        prefs = {"addon_version": (4, 10, 5), "export_only_selections": True}
        assert AH._prefs("bl_ext.user_default.vrm", prefs) == {"export_only_selections": True}
        assert AH._prefs("bl_ext.user_default.other", prefs) == prefs        # only vrm's
    finally:
        AH.O.rna_dump = real


def test_sweep_after_operator_deleted_object():
    """Bool Tool's Auto Difference deletes the cutter B before the sweep reaches B's settings. The sweep
    must not keep a Python reference into B's property group from before the operator (reading it after
    B is freed segfaults Blender, rc=-11): it finds each setting again when it runs, and B's are skipped."""
    ops = [("delete B", lambda: bpy.data.objects.remove(bpy.data.objects["B"], do_unlink=True))]
    res = AH.run_addon(PKG, _folder(), max_props=0, ops=ops)       # every setting, B's included
    assert res["status"] == "pass", res
    assert res["swept"] >= 5, res                                  # A's settings are still swept
    assert any("objects[B]" in n and "gone" in n for n in res["notes"]), res["notes"]


if __name__ == "__main__":
    H.run(test_sweep_after_operator_deleted_object)
    H.run(test_skipped_reads_are_narrow)
    H.run(test_folder_addon_passes)
    H.run(test_lost_step_is_reported)
    H.finish()
