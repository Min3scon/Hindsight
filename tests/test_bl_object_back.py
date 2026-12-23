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
from hindsight.bl import persistence, runtime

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


# What doesn't come back yet, with its issue. #501: Blender 4.2 has custom normals, but not as an attribute
LATER = {key_action: "#506", mesh_action: "#506"}
if bpy.app.version < (5, 0):
    LATER[normals] = "#501"


def played(idb):
    ad = getattr(idb, "animation_data", None)
    return ad and (ad.action and ad.action.name, [(d.data_path, d.driver.expression) for d in ad.drivers])


def whole(ob):
    me = ob.data
    out = {"object": O.object_state(ob, derived=False), "played": played(ob)}
    if ob.type == "MESH":
        out.update(
            locks=[(g.name, g.lock_weight) for g in ob.vertex_groups],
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


def check(o, at, later):
    bad = {}
    for dress in (*((k,) for k in KINDS), [k for k in KINDS if k not in later]):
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


def test_linked_copies_keep_their_steps():
    """Two objects share a mesh, one is deleted and comes back, then the mesh changes: the steps before stay as they
    were. The object that stayed records the mesh now, and what it recorded is held by the delete step."""
    def paint(w):
        bpy.data.objects["A"].vertex_groups["Arm"].add([0, 1, 2], w, "REPLACE")

    def shape(dz):
        for p in bpy.data.objects["A"].data.shape_keys.key_blocks["Raised"].data:
            p.co.z += dz

    for what, change in (("shape key", lambda: shape(0.3)), ("weights", lambda: paint(0.9))):
        L.fresh_scene()
        a = bpy.data.objects["A"]
        groups(a)
        keys(a)
        L.track_all()
        L.tick_like("dress")
        runtime.set_global(C, True)
        states = {}

        def step(label, fn):
            fn()
            for ob in C.scene.objects:
                ob.data.update() if ob.type == "MESH" else None
                ob.update_tag(refresh={"DATA"}) if ob.type == "MESH" else None
            C.view_layer.update()
            L.tick_like(label)
            states[globaltl.global_length(runtime.reg(), runtime._visible_uids())] = everything()

        def only(name):
            bpy.ops.object.select_all(action="DESELECT")
            bpy.data.objects[name].select_set(True)
            C.view_layer.objects.active = bpy.data.objects[name]

        def copy():
            only("A")
            bpy.ops.object.duplicate(linked=True)

        def delete():
            only("A")
            bpy.ops.object.delete()
        step("copy", copy)
        step("paint", lambda: paint(0.3))
        n = max(states)
        step("delete", delete)
        for g in [g for g in states if g > n]:
            del states[g]
        runtime.global_goto(C, n)
        step(what, change)
        for g in sorted(g for g in states if g <= n)[::-1]:
            runtime.global_goto(C, g)
            got = everything()
            assert got == states[g], f"{what}, position {g}: {str(O.diff(states[g], got)[:2])[:300]}"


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
    check(lambda: T.delete(["A"]), 0, {**LATER, action: "#507", own_material: "#509"})


def test_a_duplicate_ahead_of_the_saved_position_comes_whole():
    check(lambda: T.duplicate("A"), -1, LATER)


for fn in (test_the_step_keeps_what_the_state_changes_later, test_a_crash_right_after_the_delete,
           test_a_deleted_object_comes_back_whole, test_a_duplicate_ahead_of_the_saved_position_comes_whole):
    H.run(fn)
H.finish()
