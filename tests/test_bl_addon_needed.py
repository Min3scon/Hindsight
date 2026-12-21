"""#15: a note says which add-on a file's history needs. When a history step or a loaded file has data of an
add-on that isn't on (its properties or types are missing), the Warnings panel shows one message naming the
add-on, instead of the steps putting back data nobody can see without a word. The data is still kept and put
back, and the message goes once the add-on is on again. Bundled add-ons (Rigify, Node Wrangler) are switched
off after recording with them; the stand-in add-on (tests/addons/hs_fake_addon.py) has its own node types."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import addon_utils  # (after bpy: a bpy module has it only then)

import tests.harness as H
from tests import t1_gate_lib as L
from tests.addons import hs_fake_addon as FAKE
from tests.test_bl_t1_pose import make_rig
from hindsight.bl import prefs, runtime
from hindsight.bl.adapters import addons

C = bpy.context
DIR = tempfile.mkdtemp(prefix="hs_addon_needed_")


def needs(name):
    """The Warnings panel's messages that name this add-on as not on."""
    return [t for _s, t in runtime.warnings_for(C, C.view_layer.objects.active) if name in t and "on" in t]


def walk(seqs):
    """Every position of the global timeline, back then forward: no error, and the last one again."""
    sp = C.scene.hindsight
    sp.use_global = True
    try:
        for s in seqs[::-1] + seqs:
            L.goto_after(s)
    finally:
        sp.use_global = False


def reopen(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"


def _rig_settings(ob):
    pb = ob.pose.bones["Tip"]
    g = pb.bl_system_properties_get() if hasattr(pb, "bl_system_properties_get") else pb
    return g.get("rigify_type"), ob.data.get("rigify_rig_basename") if not hasattr(ob.data, "bl_system_properties_get") \
        else ob.data.bl_system_properties_get().get("rigify_rig_basename")


def test_rigify_off_when_the_file_is_opened():
    L.fresh_scene()                      # (factory settings: add-ons go back to the defaults)
    addon_utils.enable("rigify", default_set=True)
    try:
        L.track_all()
        L.tick_like("baseline")
        seqs = [L.max_seq()]
        ob = make_rig()
        bpy.ops.object.mode_set(mode="OBJECT")
        L.tick_like("add a rig")
        seqs.append(L.max_seq())
        ob.pose.bones["Tip"].rigify_type = "limbs.super_finger"
        L.tick_like("rig type")
        seqs.append(L.max_seq())
        ob.data.rigify_rig_basename = "Hero"
        L.tick_like("rig name")
        seqs.append(L.max_seq())
        assert len(set(seqs)) == 4, seqs
        assert not needs("Rigify"), runtime.warnings_for(C, ob)          # on: nothing to say
        path = os.path.join(DIR, "rigify.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    finally:
        addon_utils.disable("rigify", default_set=True)
    reopen(path)
    notes = needs("Rigify")
    assert len(notes) == 1, runtime.warnings_for(C, None)
    walk(seqs)
    assert _rig_settings(C.scene.objects["Rig"]) == ("limbs.super_finger", "Hero"), "kept with the add-on off"
    assert len(needs("Rigify")) == 1
    addon_utils.enable("rigify", default_set=True)
    try:
        assert not needs("Rigify"), runtime.warnings_for(C, None)      # on again: the message goes
        ob = C.scene.objects["Rig"]
        assert (ob.pose.bones["Tip"].rigify_type, ob.data.rigify_rig_basename) == ("limbs.super_finger", "Hero")
    finally:
        addon_utils.disable("rigify", default_set=True)


def test_node_wrangler_off_in_the_same_session():
    """Switched off after recording, with no reload: a plain setting it keeps on the scene (no class, no
    callback says whose it is)."""
    L.fresh_scene()
    addon_utils.enable("node_wrangler", default_set=True)
    try:
        L.track_all()
        L.tick_like("baseline")
        seqs = [L.max_seq()]
        C.scene.NWBusyDrawing = "lazy"
        L.tick_like("node wrangler setting")
        seqs.append(L.max_seq())
        assert seqs[1] != seqs[0], seqs
        assert not needs("Node Wrangler")
    finally:
        addon_utils.disable("node_wrangler", default_set=True)
    walk(seqs)
    assert len(needs("Node Wrangler")) == 1, runtime.warnings_for(C, None)


def test_custom_node_types_off():
    """An add-on's own node tree, node and socket types: the add-on is named when they are missing."""
    FAKE.register()
    FAKE.HSFAKE_NT_tree.hs_settings = bpy.props.PointerProperty(type=FAKE.HSFAKE_PG_item)    # no false note
    try:
        L.fresh_scene()
        tree = bpy.data.node_groups.new("FakeTree", "HSFakeTree")
        tree.use_fake_user = True
        tree.hs_settings.level = 3
        L.track_all()
        L.tick_like("baseline")
        seqs = [L.max_seq()]
        tree.nodes.new("HSFakeGain").name = "A"
        L.tick_like("add node")
        seqs.append(L.max_seq())
        assert seqs[1] != seqs[0], seqs
        assert not needs("hs_fake_addon"), runtime.warnings_for(C, None)
        assert {"Node:HSFakeGain", "NodeTree:HSFakeTree"} <= set(addons.ADDON_OF), addons.ADDON_OF
        path = os.path.join(DIR, "nodes.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    finally:
        del FAKE.HSFAKE_NT_tree.hs_settings
        FAKE.unregister()
    reopen(path)
    assert len(needs("hs_fake_addon")) == 1, runtime.warnings_for(C, None)
    walk(seqs)
    assert [n.name for n in bpy.data.node_groups["FakeTree"].nodes] == ["A"], "kept with the add-on off"


if __name__ == "__main__":
    H.run(test_rigify_off_when_the_file_is_opened)
    H.run(test_node_wrangler_off_in_the_same_session)
    H.run(test_custom_node_types_off)
    H.finish()
