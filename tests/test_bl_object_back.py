"""#497: an object that comes back is the object that was there. Every kind of data an object and its mesh carry, one at a
time and all together, on an object that is deleted or duplicated: every position is the same before saving, after
opening the file, and after saving and opening it again (Blender saves nothing of a mesh no object uses).

Run: blender -b --factory-startup --python tests/test_bl_object_back.py (or tests/run_tests.py).
"""
import os, shutil, sys, tempfile, threading; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy      # first: the bpy module has no bmesh before it
import bmesh
import numpy as np

import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests import t1_ops as T
from hindsight.core import globaltl
from hindsight.core import step as stepmod
from hindsight.core.types import SETTINGS
from hindsight.bl import datarec, idmap, persistence, runtime, warnings

C = bpy.context


def groups(a):
    a.vertex_groups.new(name="Arm").add([0, 1], 0.5, "REPLACE")
    a.vertex_groups.new(name="Empty").lock_weight = True


def keys(a):
    a.shape_key_add(name="Basis", from_mix=False)
    for name, z in (("Raised", 0.5), ("Low", -0.5)):
        kb = a.shape_key_add(name=name, from_mix=False)
        for p in kb.data:
            p.co.z += z
        kb.value, kb.slider_max = 0.25, 2.0
    kb.relative_key = a.data.shape_keys.key_blocks["Raised"]
    kb.mute = True


def key_driver(a):
    if a.data.shape_keys is None:
        keys(a)
    a.data.shape_keys.key_blocks["Raised"].driver_add("value").driver.expression = "0.75"


def key_action(a):
    if a.data.shape_keys is None:
        keys(a)
    kb = a.data.shape_keys.key_blocks["Low"]
    for frame, kb.value in ((1, 0.0), (10, 1.0)):
        kb.keyframe_insert("value", frame=frame)


def uv_maps(a):
    for name in ("One", "Two"):
        uv = a.data.uv_layers.new(name=name)
        uv.data[0].uv = (0.125, 0.75)
    a.data.uv_layers["One"].active_render = True
    a.data.uv_layers["Two"].active = True      # not the first, which is active by itself


def colours(a):
    for name in ("Col1", "Col2"):
        a.data.color_attributes.new(name, "BYTE_COLOR", "CORNER").data[0].color = (1, 0, 0, 1)
    a.data.color_attributes.active_color_index = 1
    a.data.color_attributes.render_color_index = 0


def normals(a):
    a.data.normals_split_custom_set([(0, 0, 1)] * len(a.data.loops))


def materials(a):
    for link in ("DATA", "OBJECT"):
        a.data.materials.append(bpy.data.materials.new(f"On {link}"))
    a.material_slots[len(a.material_slots) - 1].link = "OBJECT"
    a.material_slots[len(a.material_slots) - 1].material = a.data.materials[0]
    a.data.polygons[0].material_index = 1


def own_material(a):
    """One that nothing but the object uses."""
    a.data.materials.append(None)
    a.material_slots[len(a.material_slots) - 1].link = "OBJECT"
    a.material_slots[len(a.material_slots) - 1].material = bpy.data.materials.new("Own")


def modifiers(a):
    a.modifiers.new("Mirror", "MIRROR").mirror_object = bpy.data.objects["B"]
    a.modifiers.new("Bevel", "BEVEL").width = 0.03


def constraints(a):
    c = a.constraints.new("COPY_LOCATION")
    c.target, c.influence = bpy.data.objects["B"], 0.5


def properties(a):
    a["mine"], a.data["note"] = [1, 2, 3], "hello"


def parent(a):
    a.parent = bpy.data.objects["B"]
    a.matrix_parent_inverse = a.parent.matrix_world.inverted()


def collections(a):
    c = bpy.data.collections.new("Props")
    C.scene.collection.children.link(c)
    c.objects.link(a)


def action(a):
    a.keyframe_insert("rotation_euler", frame=1)


def mesh_action(a):
    a.data["power"] = 1.0
    a.data.keyframe_insert('["power"]', frame=1)


KINDS = (groups, keys, key_driver, key_action, uv_maps, colours, normals, materials, own_material, modifiers, constraints,
         properties, parent, collections, action, mesh_action)


# What doesn't come back yet, with its issue. #501: 4.2 has custom normals, but not as an attribute (4.5 does)
LATER = {key_action: "#506", mesh_action: "#506"}
if bpy.app.version < (4, 5):
    LATER[normals] = "#501"


def played(idb):
    ad = getattr(idb, "animation_data", None)
    return ad and (ad.action and ad.action.name, [(d.data_path, d.driver.expression) for d in ad.drivers])


def whole(ob):
    me = ob.data
    out = {"object": O.object_state(ob, derived=False), "played": played(ob)}
    if ob.type == "MESH":
        out.update(
            locks=[(g.name, g.lock_weight) for g in ob.vertex_groups], active_group=ob.vertex_groups.active_index,
            uv=[(u.name, u.active, u.active_render) for u in me.uv_layers],
            colour=[me.color_attributes[i].name if i >= 0 else None for i in
                    (me.color_attributes.active_color_index, me.color_attributes.render_color_index)],
            normals=(me.has_custom_normals, [tuple(round(x, 3) for x in n.vector) for n in me.corner_normals]),
            mesh_props=O.id_props(me), mesh_played=played(me), keys_played=played(me.shape_keys),
            keys=[(k.name, k.mute, k.slider_max, k.relative_key.name) for k in me.shape_keys.key_blocks]
            if me.shape_keys else None)
    return out


def everything():
    C.view_layer.update()
    return {ob.name: whole(ob) for ob in C.scene.objects}


def wrong_after(dress, o, at):
    L.fresh_scene()
    for d in dress:
        d(bpy.data.objects["A"])
    L.track_all()
    L.tick_like("dress")
    runtime.set_global(C, True)
    states, wrong = [everything()], {}       # as they were made: a jump could already have lost something
    for x in (T.translate("A", (1, 0, 0)), o()):
        x.run()
        L.tick_like(x.label)
        states.append(everything())
    n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    assert n == len(states) - 1, f"{n} steps for {len(states) - 1} operations"
    path = os.path.join(tempfile.mkdtemp(prefix="hs_back_"), "back.blend")
    for opened in range(3):
        if opened:
            runtime.global_goto(C, n + at)
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            now = globaltl.global_length(runtime.reg(), runtime._visible_uids())
            if now != n:
                wrong[opened, "steps"] = f"opening made {n} steps {now}"
        for g in (*range(n, -1, -1), *range(n + 1)):
            runtime.global_goto(C, g)
            got = everything()
            if got != states[g]:
                wrong.setdefault((opened, g), str(O.diff(states[g], got)[:3])[:300])
    return wrong


def check(o, at, later, alone=()):
    bad = {}
    for dress in (*((k,) for k in KINDS), [k for k in KINDS if k not in later and k not in alone]):
        w = wrong_after(dress, o, at)
        if w:
            bad[dress[0].__name__ if len(dress) == 1 else "all"] = (sorted(w, key=str), next(iter(w.values())))
    for k, issue in later.items():
        assert bad.pop(k.__name__, None), f"{k.__name__} is back: take it out of the list ({issue})"
    for k, v in bad.items():
        print("NOT BACK", k, v)
    assert not bad, "; ".join(f"{k} {str(v)[:260]}" for k, v in sorted(bad.items()))


def test_the_step_keeps_what_the_state_changes_later():
    """The step refers to the recorded arrays: a later change of the state must not reach them."""
    from hindsight.core.delta import diff
    from hindsight.core.history import MeshState
    k = "vg:Arm|POINT|FLOAT"
    for change in ("delta", "clamp"):
        held = np.array([0, .5, 2], np.float32)
        held.flags.writeable = False
        st = MeshState({"POINT": 3}, {k: held})
        if change == "delta":
            st.apply_delta(diff(k, held, np.array([1, .5, 2], np.float32)), True)
        else:
            runtime._clamp_state_weights(None, st)
        assert held.tolist() == [0, .5, 2] and st.light[k].tolist() == ([1, .5, 2] if change == "delta" else [0, .5, 1])


def test_what_a_deleted_mesh_leaves_in_the_step_is_read_only():
    """#497: the mesh kept in a scene's step can hold the arrays of a state, so nothing may write into them."""
    L.fresh_scene()
    L.track_all()
    T.delete(["A"]).run()
    L.tick_like("delete")
    kept = [s for h in runtime._REG.histories.values() for i in range(len(h.entries))
            for s in ((h.step(i).extra or {}).get("_snapshots") or {}).values()]
    assert kept and kept[-1].arrays, "the delete keeps the mesh"
    assert not [k for s in kept for k, a in s.arrays.items() if a.flags.writeable]


def test_every_array_a_step_holds_is_read_only():
    """#497: states share these arrays: a write in place would change what the step brings back."""
    L.fresh_scene()
    L.track_all()
    me = bpy.data.objects["A"].data
    me.vertices[0].co.z += 1
    me.update()
    L.tick_like("move a vertex")
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1)
    bm.to_mesh(me)
    bm.free()
    me.update()
    L.tick_like("subdivide")
    T.delete(["A"]).run()
    L.tick_like("delete")
    held = {"changes": [], "whole": [], "deleted": []}
    for h in runtime._REG.histories.values():
        for step in (e.step for e in h.entries if e.step is not None):
            held["changes"] += [a for d in step.deltas for a in (d.idx, d.vals)]
            held["whole"] += [a for x in (step.before, step.after) if x is not None for a in x.arrays.values()]
            held["deleted"] += [a for x in ((step.extra or {}).get("_snapshots") or {}).values() for a in x.arrays.values()]
    assert all(held.values()), {k: len(v) for k, v in held.items()}
    assert not {k: n for k, v in held.items() if (n := sum(bool(a.flags.writeable) for a in v))}


def test_a_state_made_from_a_step_leaves_the_step_alone():
    """#497: a state starts with the arrays of a snapshot; what is new in the state must not get into the snapshot."""
    from hindsight.core.delta import diff
    from hindsight.core.history import MeshState
    k = "vg:Arm|POINT|FLOAT"
    held = {k: np.array([0, .5], np.float32)}
    held[k].flags.writeable = False
    MeshState({"POINT": 2}, held).apply_delta(diff(k, held[k], np.array([1, .5], np.float32)), True)
    assert held[k].tolist() == [0, .5]


def test_objects_deleted_together_keep_their_own_mesh():
    """Two meshes, one of them used twice: each comes back with its own shape and weights, and the step holds the
    shared mesh once (a hundred copies of a heavy mesh would be a hundred meshes in the file)."""
    L.fresh_scene()
    a, b = (bpy.data.objects[n] for n in "AB")
    copy = a.copy()
    copy.name = "A copy"
    C.scene.collection.objects.link(copy)
    for ob, name, w in ((a, "Arm", 0.25), (b, "Leg", 0.75)):
        ob.vertex_groups.new(name=name).add([0, 1], w, "REPLACE")
    b.data.vertices[0].co.z += 5
    L.track_all()
    L.tick_like("dress")
    runtime.set_global(C, True)

    def look():
        return {ob.name: ([tuple(round(x, 4) for x in v.co) for v in ob.data.vertices],
                          [(g.name, round(g.weight(0), 4)) for g in ob.vertex_groups]) for ob in (
                              bpy.data.objects.get(n) for n in ("A", "A copy", "B")) if ob}
    was = look()
    assert len(was) == 3 and was["A"] != was["B"]
    T.delete(list(was)).run()
    L.tick_like("delete")
    assert not look()
    kept = [x for h in runtime._REG.histories.values() for i in range(len(h.entries))
            if (x := (h.step(i).extra or {}).get("_snapshots"))][-1]
    assert (len(kept), len({id(s) for s in kept.values()})) == (3, 2), "one mesh is held once"
    bpy.data.orphans_purge()        # else the meshes themselves are still there
    n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    runtime.global_goto(C, n - 1)
    assert look() == was


def test_a_mesh_kept_without_its_lists_gets_its_groups():
    """A step from before the lists were kept has the weights only: their groups are made from them."""
    L.fresh_scene()
    a = bpy.data.objects["A"]
    a.vertex_groups.new(name="Arm").add([0, 1], 0.25, "REPLACE")
    L.track_all()
    L.tick_like("dress")
    runtime.set_global(C, True)
    T.delete(["A"]).run()
    L.tick_like("delete")
    bodies = [b for h in runtime._REG.histories.values() for i in range(len(h.entries)) for r in h.step(i).records or ()
              for change in r.changes.values() for b in change if isinstance(b, dict) and isinstance(b.get("mesh"), list)]
    lists = [x for b in bodies for x in b["mesh"] if isinstance(x, dict) and "vgroups" in x]
    assert lists, "the step keeps the lists"
    for x in lists:
        x.clear()
    bpy.data.orphans_purge()
    n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    runtime.global_goto(C, n - 1)
    a = bpy.data.objects["A"]
    assert [(g.name, round(g.weight(0), 4)) for g in a.vertex_groups] == [("Arm", 0.25)]


def test_a_deleted_mesh_is_read_when_the_state_is_not_of_it():
    """A script can give the object another mesh, or add vertices, and delete it in one operation: the recorded state is
    of the mesh before, so its weights don't belong to what the step keeps."""
    from hindsight.bl import datarec, idmap
    for change in ("another mesh", "more vertices"):
        L.fresh_scene()
        a = bpy.data.objects["A"]
        a.vertex_groups.new(name="g").add([0, 1], 0.25, "REPLACE")
        other = a.copy()
        other.data = a.data.copy()
        C.scene.collection.objects.link(other)
        other.vertex_groups["g"].add([0, 1], 0.75, "REPLACE")
        L.track_all()
        L.tick_like("weights")
        uid = idmap.uid_of(a)
        assert uid not in datarec._MESH_DIRTY and uid in runtime._STATES
        if change == "another mesh":
            a.data = other.data
        else:
            a.data.vertices.add(1)
        with datarec._through_object() as through:
            snap, _rest = datarec._mesh_snapshot(uid, dict(datarec._body(uid), data=idmap.uid_of(a.data)), through)
        weights = next(v for k, v in snap.arrays.items() if k.startswith("vg:g"))
        assert len(weights) == len(a.data.vertices), change
        assert round(float(weights[0]), 4) == (0.75 if change == "another mesh" else 0.25), change


def test_weights_changed_in_the_operation_that_deletes():
    """#497: the state is older than the mesh then: the step has the weights the mesh had when it was deleted."""
    L.fresh_scene()
    L.track_all()
    runtime.set_global(C, True)
    a = bpy.data.objects["A"]
    a.vertex_groups.new(name="g").add([0, 1], 0.25, "REPLACE")
    a.data.update()
    L.tick_like("weights")
    a.vertex_groups["g"].add([0, 1], 0.75, "REPLACE")
    a.data.update()
    C.view_layer.update()
    T.delete(["A"]).run()
    L.tick_like("delete")
    bpy.data.orphans_purge()        # else the mesh itself is still there and comes back with its own weights
    n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    runtime.global_goto(C, n - 1)
    a = bpy.data.objects["A"]
    assert [round(a.vertex_groups["g"].weight(i), 4) for i in (0, 1)] == [0.75, 0.75]


def test_linked_copies_keep_their_steps():
    """Two objects share a mesh, one is deleted and comes back, then a shape key changes: the steps before stay as they
    were, on both. The object that stayed records the mesh now, and what it recorded is held by the delete step."""
    L.fresh_scene()
    for dress in (groups, keys, uv_maps, colours):
        dress(bpy.data.objects["A"])
    L.track_all()
    L.tick_like("dress")
    runtime.set_global(C, True)
    states = {}

    def length():
        return globaltl.global_length(runtime.reg(), runtime._visible_uids())

    def step(label, fn):
        fn()
        C.view_layer.update()
        L.tick_like(label)
        states[length()] = everything()

    def change(fn):
        a = bpy.data.objects["A"]
        fn(a)
        a.data.update()
        a.update_tag(refresh={"DATA"})

    def raised(a):
        for p in a.data.shape_keys.key_blocks["Raised"].data:
            p.co.z += 0.3

    step("copy", T.duplicate("A", linked=True).run)
    step("paint", lambda: change(lambda a: a.vertex_groups["Arm"].add([0, 1, 2], 0.3, "REPLACE")))
    n = length()
    step("delete", T.delete(["A"]).run)
    assert length() > n, "the delete is no step"
    runtime.global_goto(C, n)
    step("key", lambda: change(raised))
    bad = []
    for g in range(length(), -1, -1):       # from the last step: the delete, or what replaced it
        runtime.global_goto(C, g)
        got = everything()
        if g <= n and g in states and got != states[g]:
            bad.append(f"position {g}: {str(O.diff(states[g], got)[:2])[:200]}")
    assert not bad, bad


def test_a_crash_right_after_the_delete():
    """A big step's journal record is made by the helper thread, a delete's too. A crash while the delete still waits
    there loses the delete, one after it nothing; either way the object, which only the journal has, comes back whole.
    Up to Blender 5.0 the delete is written on the main thread (#448): a crash after it never loses it."""
    real, big, on_main = stepmod.step_to_bytes, persistence.BIG_RECORD[0], bpy.app.version < (5, 1, 0)
    for written in (False, True):
        L.fresh_scene()
        SETTINGS.crash_recovery, persistence.BIG_RECORD[0] = "INTERRUPTED", 1 << 16
        a, bm = bpy.data.objects["A"], bmesh.new()
        bmesh.ops.create_grid(bm, x_segments=40, y_segments=40, size=1)
        bm.to_mesh(a.data)
        for d in (groups, keys, uv_maps, colours):
            d(a)
        L.track_all()
        L.tick_like("dress")
        runtime.set_global(C, True)
        path = os.path.join(tempfile.mkdtemp(prefix="hs_crash_"), "crash.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        states, go, threads = [everything()], threading.Event(), []

        def held(*a, **k):
            threads.append(threading.current_thread())
            if threads[-1] is not threading.main_thread():
                go.wait(60)
            return real(*a, **k)
        T.duplicate("A").run()
        L.tick_like("Duplicate")
        persistence.drain_journal_writer()
        states.append(everything())
        copy = (set(states[1]) - set(states[0])).pop()
        stepmod.step_to_bytes = held
        try:
            T.delete([copy]).run()
            L.tick_like("Delete")
            states.append(everything())
            if written:
                go.set()
                persistence.drain_journal_writer()
            left = [(f, f + ".left") for f in (persistence.journal_path(path), path)]
            for f, keep in left:                    # what a crash now leaves on disk
                shutil.copyfile(f, keep)
            go.set()
            persistence.drain_journal_writer()
        finally:
            go.set()
            stepmod.step_to_bytes, persistence.BIG_RECORD[0] = real, big
        assert threads and all((t is threading.main_thread()) == on_main for t in threads), (on_main, threads)
        H.fresh()                                   # lets go of the file and its journal
        SETTINGS.crash_recovery = "INTERRUPTED"
        for f, keep in left:
            shutil.copyfile(keep, f)
        bpy.ops.wm.open_mainfile(filepath=path)
        n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
        assert n == 1 + (written or on_main), (written, n)
        for g in (*range(n, -1, -1), *range(n + 1)):
            runtime.global_goto(C, g)
            got = everything()
            assert got == states[g], (written, g, str(O.diff(states[g], got)[:3])[:300])


def test_a_deleted_object_comes_back_whole():
    check(lambda: T.delete(["A"]), 0, LATER, (own_material,))      # not together with an action: #917


def test_a_duplicate_ahead_of_the_saved_position_comes_whole():
    check(lambda: T.duplicate("A"), -1, LATER)


def rig():
    """An armature with two bones, a goal, a mesh it deforms, and a child of its second bone."""
    L.fresh_scene()
    bpy.ops.object.empty_add(location=(3, 0, 1)); C.object.name = "Goal"
    bpy.ops.object.empty_add(location=(0, 2, 0)); C.object.name = "Child"
    bpy.ops.object.armature_add(); C.object.name = "Rig"
    ob = C.object
    bpy.ops.object.mode_set(mode="EDIT")
    e = ob.data.edit_bones.new("Two")
    e.head, e.tail, e.parent = (0, 0, 1), (0, 0, 2), ob.data.edit_bones[0]
    bpy.ops.object.mode_set(mode="OBJECT")
    a, child = bpy.data.objects["A"], bpy.data.objects["Child"]
    for i, b in enumerate(ob.data.bones):
        a.vertex_groups.new(name=b.name).add([i, i + 2], 1.0, "REPLACE")
    a.modifiers.new("Rig", "ARMATURE").object = ob
    child.parent, child.parent_type, child.parent_bone = ob, "BONE", "Two"


def pose_bones():
    one, two = bpy.data.objects["Rig"].pose.bones
    one.location, one.scale = (1, 2, 3), (1, 2, 1)
    two.rotation_mode, two.rotation_euler = "XYZ", (0.5, 0.25, 0)
    two["mine"] = 0.75
    c = one.constraints.new("COPY_ROTATION")
    c.target, c.influence = bpy.data.objects["Goal"], 0.5


def pose_action():
    pose_bones()
    two = bpy.data.objects["Rig"].pose.bones["Two"]
    for frame, two.location in ((1, (0, 0, 0)), (11, (4, 0, 0))):
        two.keyframe_insert("location", frame=frame)
    C.scene.frame_set(6)


def rig_state():
    C.view_layer.update()
    ob, a = bpy.data.objects.get("Rig"), bpy.data.objects["A"]
    seen = a.evaluated_get(C.evaluated_depsgraph_get()).data
    return {"bones": [(O.rna_dump(b, 0), b.get("mine"), [(c.type, c.name, c.target and c.target.name, c.influence)
                      for c in b.constraints]) for b in ob.pose.bones] if ob is not None else None,
            "world": {o.name: [round(x, 4) for r in o.matrix_world for x in r] for o in C.scene.objects},
            "shape": [round(x, 4) for v in seen.vertices for x in v.co]}


def test_a_deleted_armature_comes_back_in_its_pose():
    """#830: with Global (over the delete twice) and its own history, saved and opened between (Bring Back: #877); posed before recording
    or in a step, with an action, deleted alone or together with what a bone's constraint points at."""
    import hindsight
    print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
    length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
    wrong, n = {}, 0
    for pose in (pose_bones, pose_action):
        for case in ("in a step", "before recording", "goal too"):
            for way in ("global", "own", "saved"):
                rig()
                if case == "before recording":
                    pose()
                L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, way in ("global", "saved"))
                L.tick_like("Start")
                if case != "before recording":
                    pose(); C.view_layer.update(); L.tick_like("Pose")
                was, top = rig_state(), length()
                for name in ("Rig", "Goal")[:1 + (case == "goal too")]:
                    bpy.data.objects.remove(bpy.data.objects[name])
                L.tick_like("Delete")
                steps = length()
                if way == "saved":
                    path = os.path.join(tempfile.mkdtemp(prefix="hs_pose_"), "pose.blend")
                    bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path)
                    if pose is pose_action:
                        steps = length()        # #876: opening makes a step for the deleted object's action
                if way == "own":
                    for o in (C.scene, bpy.data.objects["A"], bpy.data.objects["Child"]):   # each has its own step of it
                        h = runtime.reg().history_for(idmap.uid_of(o))
                        runtime._goto_history(h, h.cursor - 1, True)
                else:
                    for place in (top, top + 1, top):       # no operation ends after the delete: #879
                        runtime.goto(C, place); runtime._tick_once(); datarec.tick()
                n += 1
                got = rig_state()
                if got != was:
                    wrong[pose.__name__, case, way] = str(O.diff(was, got)[:3])[:200]
                runtime._tick_once(); datarec.tick(); L.tick_like("Look")
                if length() != steps:
                    wrong.setdefault((pose.__name__, case, way), f"{steps} steps are {length()}")
    for k, v in wrong.items():
        print("RESULT", *k, "|", v, flush=True)
    print(f"RESULT pose back {n - len(wrong)} of {n} cases", flush=True)
    assert not wrong, f"{len(wrong)} of {n} wrong"


def test_a_new_parent_ends_the_wait_for_the_deleted_one():
    """#830: a child of a deleted armature's bone, given another parent: nothing waits any more, and the armature
    coming back leaves the new parent's type alone."""
    rig()
    L.track_all(); datarec.set_file_tracked(True); L.tick_like("Start")
    child = bpy.data.objects["Child"]
    child.location.x = 1; C.view_layer.update(); L.tick_like("Move")
    uid = idmap.uid_of(bpy.data.objects["Rig"])
    bpy.data.objects.remove(bpy.data.objects["Rig"]); L.tick_like("Delete")
    h = runtime.history_of(child)
    runtime._goto_history(h, h.cursor - 1, True)
    notes = lambda: [t for _s, t in warnings.everything_notes(C, child) if "refers to" in t]
    assert child.parent is None and len(notes()) == 1, notes()
    child.parent = bpy.data.objects["Goal"]; C.view_layer.update(); L.tick_like("Parent")
    assert not notes(), notes()
    assert datarec.bring_back(uid) is not None
    got = child.parent.name, child.parent_type, child.parent_bone
    assert got == ("Goal", "OBJECT", ""), got


for fn in (test_a_deleted_armature_comes_back_in_its_pose, test_a_new_parent_ends_the_wait_for_the_deleted_one,
           test_every_array_a_step_holds_is_read_only, test_a_state_made_from_a_step_leaves_the_step_alone,
           test_objects_deleted_together_keep_their_own_mesh, test_a_mesh_kept_without_its_lists_gets_its_groups,
           test_a_deleted_mesh_is_read_when_the_state_is_not_of_it,
           test_the_step_keeps_what_the_state_changes_later, test_linked_copies_keep_their_steps,
           test_what_a_deleted_mesh_leaves_in_the_step_is_read_only, test_weights_changed_in_the_operation_that_deletes,
           test_a_crash_right_after_the_delete,
           test_a_deleted_object_comes_back_whole, test_a_duplicate_ahead_of_the_saved_position_comes_whole):
    if os.environ.get("HS_ONLY", "") in fn.__name__:
        H.run(fn)
H.finish()
