"""D224: with Record everything, a datablock's asset mark is recorded as a step: Mark as Asset, Clear Asset, Pose
Library's Create Pose Asset (an action marked as an asset), and the asset's metadata (its catalog, description,
author, tags). Going back and forward puts each state back, and a walk of the global timeline makes no step of its
own."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_t1_loose_data import datarec_resolve, texts_walk
from hindsight.bl import runtime
from hindsight.core import globaltl

C = bpy.context
CAT = "0c4f5b3e-6a7d-4e21-9b8a-3d2f1e0c9b87"
CAT2 = "5e1d2c3b-4a59-4687-8796-a5b4c3d2e1f0"


def asset_state(idb):
    """None (no datablock), (False,) (not an asset) or the mark and what it says."""
    if idb is None:
        return None
    ad = idb.asset_data
    if ad is None:
        return (False,)
    return (True, ad.catalog_id, ad.description, ad.author, ad.license, ad.copyright,
            tuple(sorted(t.name for t in ad.tags)))


def _rig():
    arm = bpy.data.armatures.new("Rig")
    ob = bpy.data.objects.new("Rig", arm)
    C.scene.collection.objects.link(ob)
    C.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    b = arm.edit_bones.new("Root")
    b.head, b.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode="POSE")
    return ob


def _pose_action(name="HS Pose"):
    """An action holding the rig's pose, kept by nothing but its asset mark (as Create Pose Asset makes it)."""
    ob = bpy.data.objects["Rig"]
    a = bpy.data.actions.new(name)
    path = 'pose.bones["Root"].location'
    if hasattr(a, "slots"):                                  # Blender 4.4 on: layered actions
        slot = a.slots.new(id_type="OBJECT", name=ob.name)
        strip = a.layers.new("Layer").strips.new(type="KEYFRAME")
        fc = strip.channelbag(slot, ensure=True).fcurves.new(path, index=1)
    else:
        fc = a.fcurves.new(path, index=1, action_group="Root")
    fc.keyframe_points.insert(1, 0.25)
    return a


def _create_pose_asset():
    a = _pose_action()
    a.asset_mark()
    ad = a.asset_data
    ad.catalog_id = CAT
    ad.description = "hand open"
    ad.tags.new("hand")


def _describe():
    ad = bpy.data.actions["HS Pose"].asset_data
    ad.description = "hand closed"
    ad.author = "Hindsight tests"
    ad.license = "CC0"
    ad.copyright = "nobody"
    ad.catalog_id = CAT2
    ad.tags.new("fist")


def _untag():
    ad = bpy.data.actions["HS Pose"].asset_data
    ad.tags.remove(ad.tags["hand"])


def _pose_read():
    a = bpy.data.actions.get("HS Pose")
    return None if a is None else (asset_state(a), a.use_fake_user)


def test_pose_asset_made_described_cleared_and_marked_again():
    """An action marked as an asset (a pose asset), its metadata changed, its mark cleared and set again: each is
    one step of the scene's history, and walking it puts each back."""
    states = texts_walk(_pose_read, [("Create Pose Asset", _create_pose_asset),
                                     ("describe", _describe),
                                     ("untag", _untag),
                                     ("Clear Asset", lambda: bpy.data.actions["HS Pose"].asset_clear()),
                                     ("Mark as Asset", lambda: bpy.data.actions["HS Pose"].asset_mark())],
                        _rig)
    assert states[0] is None and states[1][0][0] and states[4][0] == (False,) and states[5][0][0], states


def test_an_action_of_the_file_marked_as_asset():
    """An action there was before the history started, among others (a file's snapshots of those are read again in
    turn, a few per operation): marking it as an asset, and clearing that, is one step each at once."""
    def setup():
        _rig()
        for i in range(12):
            _pose_action(f"Kept {i:02}").use_fake_user = True

    def mark():
        a = bpy.data.actions["Kept 07"]
        a.asset_mark()
        a.asset_data.description = "kept pose"
        a.asset_data.tags.new("kept")
    read = lambda: asset_state(bpy.data.actions.get("Kept 07"))
    states = texts_walk(read, [("Mark as Asset", mark),
                               ("describe", lambda: setattr(bpy.data.actions["Kept 07"].asset_data, "author", "me")),
                               ("Clear Asset", lambda: bpy.data.actions["Kept 07"].asset_clear())],
                        setup)
    assert states[0] == (False,) and states[1][0] and states[3] == (False,), states


def test_a_pose_asset_counted_with_a_user_more_stays_through_a_walk():
    """5.0.1's Create Pose Asset leaves the action one user more than it has (no datablock points at it; a user
    Blender counts again when it loads a snapshot, or the file): it is an action nothing uses all the same, so a walk
    over an action made again from its snapshot keeps it (the walk took it away, s_addon_bundled)."""
    L.fresh_scene()
    ob = _rig()
    a_ob = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")

    def create():
        _create_pose_asset()
        bpy.data.actions["HS Pose"].use_extra_user = True          # (what 5.0.1's operator leaves)

    def key():
        a_ob.keyframe_insert("location", index=0, frame=1)
    read = lambda: (_pose_read(), a_ob.animation_data is not None and a_ob.animation_data.action is not None)
    states = [read()]
    for label, fn in (("Create Pose Asset", create), ("key", key),
                      ("move", lambda: setattr(ob, "location", (0, 0, 1)))):
        fn()
        L.tick_like(label)
        states.append(read())
    assert bpy.data.actions["HS Pose"].users == 2, bpy.data.actions["HS Pose"].users
    n = _global_positions()
    before = L.lengths()
    for pos in list(range(n, 0, -1)) + list(range(1, n + 1)):    # (back over the keying: A's action made again)
        runtime.global_goto(C, pos)
        datarec_resolve()
        assert read() == states[pos], (pos, read(), states[pos])
    L.tick_like("after the walk")
    assert L.lengths() == before, (before, L.lengths())
    runtime.global_goto(C, 0)
    # shortcut: before its making the action stays, no longer an asset (its user more keeps it: a note says so)
    assert read()[0] in (None, ((False,), False)), read()


def test_object_marked_as_asset():
    """An object of the scene marked as an asset, given a catalog and tags, and cleared: steps of its history."""
    L.fresh_scene()
    ob = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")

    def mark():
        ob.asset_mark()
        ob.asset_data.catalog_id = CAT
        ob.asset_data.tags.new("box")

    def describe():
        ob.asset_data.description = "a box"
        ob.asset_data.catalog_id = CAT2
    read = lambda: asset_state(ob)
    states = [read()]
    for label, fn in (("Mark as Asset", mark), ("describe", describe), ("Clear Asset", ob.asset_clear)):
        fn()
        L.tick_like(label)
        states.append(read())
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == len(states) - 1, (h and [e.label for e in h.entries], states)
    for pos in list(range(len(states) - 1, -1, -1)) + list(range(len(states))):
        runtime._goto_history(h, pos, True)
        assert read() == states[pos], (pos, read(), states[pos])


def test_material_marked_as_asset():
    """A material an object uses, marked as an asset: a step of the object's history (the material's other
    properties are recorded there, D114)."""
    L.fresh_scene()
    ob = bpy.data.objects["A"]
    m = bpy.data.materials.new("AssetMat")
    ob.data.materials.append(m)
    L.track_all()
    L.tick_like("baseline")

    def mark():
        m.asset_mark()
        m.asset_data.description = "shiny"
    read = lambda: asset_state(m)
    states = [read()]
    for label, fn in (("Mark as Asset", mark), ("Clear Asset", m.asset_clear)):
        fn()
        L.tick_like(label)
        states.append(read())
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 2, (h and [e.label for e in h.entries], states)
    for pos in (1, 0, 1, 2, 0, 2):
        runtime._goto_history(h, pos, True)
        assert read() == states[pos], (pos, read(), states[pos])


def _global_positions():
    return len(globaltl.global_groups(runtime.reg(), runtime._visible_uids()))


def test_a_global_walk_keeps_the_pose_asset_and_makes_no_step():
    """As in the window (s_addon_bundled): pose the rig, Create Pose Asset, then other steps; walking the global
    slider to the start and forward again gives back each state, the pose asset with its mark, and no step."""
    L.fresh_scene()
    ob = _rig()
    L.track_all()
    L.tick_like("baseline")
    read = lambda: (tuple(round(x, 4) for x in ob.pose.bones["Root"].location), _pose_read(),
                    bpy.data.objects["A"].location.x)
    states = [read()]
    for label, fn in (("pose", lambda: setattr(ob.pose.bones["Root"], "location", (0, 0.25, 0))),
                      ("Create Pose Asset", _create_pose_asset),
                      ("move", lambda: setattr(bpy.data.objects["A"], "location", (4, 0, 0))),
                      ("describe", _describe)):
        fn()
        L.tick_like(label)
        states.append(read())
    n = _global_positions()
    assert n == len(states) - 1, (n, states)
    before = L.lengths()
    for pos in list(range(n, -1, -1)) + list(range(n + 1)):
        runtime.global_goto(C, pos)
        datarec_resolve()
        assert read() == states[pos], (pos, read(), states[pos])
    L.tick_like("after the walk")
    assert L.lengths() == before and _global_positions() == n, (before, L.lengths(), n, _global_positions())
    assert bpy.data.actions["HS Pose"].asset_data is not None


if __name__ == "__main__":
    H.run(test_pose_asset_made_described_cleared_and_marked_again)
    H.run(test_an_action_of_the_file_marked_as_asset)
    H.run(test_a_pose_asset_counted_with_a_user_more_stays_through_a_walk)
    H.run(test_object_marked_as_asset)
    H.run(test_material_marked_as_asset)
    H.run(test_a_global_walk_keeps_the_pose_asset_and_makes_no_step)
    H.finish()
