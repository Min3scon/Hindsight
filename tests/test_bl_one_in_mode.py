"""#648: two objects of one mesh in Sculpt Mode at the same time can end Blender. After a jump at most one is, no write
of a jump meets two, and none follows the switch to the object of the step. A mode is changed on the object it is meant
for, and an object just removed stops nothing."""
import itertools, os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import camrig, datarec, joinsep, meshio, morph, runtime

C = bpy.context


def sculpting(me):
    return [o.name for o in bpy.data.objects if o.data == me and o.mode == "SCULPT"]


def raw(ob, mode):
    """With Lock Object Modes off: the object before it stays in its mode."""
    C.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode=mode)


def scene():
    """A and B share a mesh, Z has its own; two steps made on A in Sculpt Mode."""
    H.fresh()
    a, z = H.make_mesh(300, "A"), H.make_mesh(100, "Z", (6, 0, 0))
    b = bpy.data.objects.new("B", a.data)
    C.scene.collection.objects.link(b)
    runtime.set_global(C, True)
    H.enter(a, "SCULPT")
    for i in (1, 2):
        H.fake_stroke(a, i)
        runtime.commit(a)
    H.enter(a, "OBJECT")
    return a, b, z


def jump(me, pos):
    """[who is in Sculpt Mode] at every write of the mesh, then "end"."""
    seen, real = [], meshio.write_changes

    def spy(m, *a, **k):
        if m == me:
            seen.append(sculpting(me))
        return real(m, *a, **k)
    meshio.write_changes = spy
    try:
        runtime.global_goto(C, pos)
    finally:
        meshio.write_changes = real
    return seen


def test_the_switch_never_makes_a_second_one():
    a, b, z = scene()
    raw(b, "SCULPT")
    C.view_layer.objects.active = z
    seen = jump(a.data, runtime.scrub_info(C)["len"] - 1)
    assert C.view_layer.objects.active == a and a.mode == "SCULPT", (C.view_layer.objects.active, a.mode)
    assert sculpting(a.data) == ["A"], sculpting(a.data)
    assert seen and all("A" not in s for s in seen), seen          # written before the switch, not after it


def test_a_jump_never_writes_with_two():
    a, b, z = scene()
    raw(b, "SCULPT")
    raw(a, "SCULPT")
    assert sculpting(a.data) == ["A", "B"]
    picked = {o.name for o in C.selected_objects}
    seen = jump(a.data, runtime.scrub_info(C)["len"] - 1)
    assert seen and all(len(s) < 2 for s in seen), seen
    assert sculpting(a.data) == ["A"] and C.view_layer.objects.active == a, sculpting(a.data)
    assert {o.name for o in C.selected_objects} == picked, picked


def test_an_object_just_removed_stops_nothing():
    """Until Blender evaluates, the view layer's list has None in its place."""
    a, b, z = scene()
    raw(b, "SCULPT")
    raw(a, "SCULPT")
    bpy.data.objects.remove(z)
    assert None in list(C.view_layer.objects)
    runtime.one_in_mode(a.data)
    assert sculpting(a.data) == ["A"], sculpting(a.data)
    assert None not in runtime.layer_objects()


def test_a_stroke_of_morph_never_writes_with_two():
    a, b, z = scene()
    runtime.history_of(a).morph_target = 0
    H.enter(a, "SCULPT")
    raw(b, "SCULPT")
    C.view_layer.objects.active = a
    assert sculpting(a.data) == ["A", "B"]
    seen, real = [], meshio.write_channel

    def spy(m, *k, **kw):
        seen.append(sculpting(m))
        return real(m, *k, **kw)
    assert morph.begin(a)
    meshio.write_channel = spy
    try:
        assert morph.apply_morph_at(a, (0, 0, 0), 9.0, 1.0)
    finally:
        meshio.write_channel = real
        morph.end(a)
    assert seen == [["A"]], seen


def test_a_jump_leaves_edit_mode_of_the_right_object():
    """B edits the mesh, the active object doesn't: it is B that leaves Edit Mode for the write and goes back."""
    for mode in ("OBJECT", "SCULPT"):
        a, b, z = scene()
        bpy.ops.object.select_all(action="DESELECT")        # the selected ones would go to Edit Mode with it
        raw(b, "EDIT")
        C.view_layer.objects.active = z
        if mode != "OBJECT":
            raw(z, mode)
        assert (z.mode, b.mode) == (mode, "EDIT"), (z.mode, b.mode)
        picked = {o.name for o in C.selected_objects}
        seen, real = [], meshio.write_changes

        def spy(m, *k, **kw):
            seen.append(b.mode)
            return real(m, *k, **kw)
        meshio.write_changes = spy
        try:
            runtime.global_goto(C, 0, False)
        finally:
            meshio.write_changes = real
        assert seen and set(seen) == {"OBJECT"}, (mode, seen)
        assert (z.mode, b.mode, C.view_layer.objects.active) == (mode, "EDIT", z), (mode, z.mode, b.mode)
        assert {o.name for o in C.selected_objects} == picked, picked


def typing(ob, active, dz=0.5):
    """ob in Edit Mode with a corner moved and not recorded yet, another object active."""
    bpy.ops.object.select_all(action="DESELECT")
    raw(ob, "EDIT")
    C.view_layer.objects.active = active
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[7].co.z += dz
    bmesh.update_edit_mesh(ob.data)
    C.view_layer.update()
    return bm.verts[7].co.z


def corner(ob):
    if ob.mode == "EDIT":
        ob.update_from_editmode()
    return ob.data.vertices[7].co.z


def test_edits_of_an_object_not_active_are_a_step_before_the_jump():
    """B is in Edit Mode, by itself or with A's mesh, and Z is active: the jump writes B's mesh, so its edits are kept."""
    failed, real = [], runtime.log.error_once
    runtime.log.error_once = lambda key, text, *k: failed.append(text)
    try:
        for shared, drag, follow in itertools.product((True, False), repeat=3):
            a, b, z = scene()
            C.scene.hindsight.preserve_modes = follow
            who, at = b if shared else a, (shared, drag, follow)
            want, n = typing(who, z), runtime.scrub_info(C)["len"]
            if drag:
                runtime.begin_drag()
                for pos in (1, 0, 1):
                    runtime.goto(C, pos, False, True)
            runtime.goto(C, 0)
            assert runtime.scrub_info(C)["len"] == n + 1, (at, n, runtime.scrub_info(C)["len"])
            assert abs(corner(a) - want) > .1, at
            if not follow:
                assert (z.mode, who.mode, C.view_layer.objects.active) == ("OBJECT", "EDIT", z), (at, z.mode, who.mode)
            runtime.goto(C, n + 1)
            assert abs(corner(a) - want) < 1e-5, (at, corner(a), want)
            if follow:                      # the step was made in Edit Mode
                now = C.view_layer.objects.active
                assert (now.data, now.mode) == (a.data, "EDIT"), (at, now, now.mode)
            assert not failed, (at, failed)
    finally:
        runtime.log.error_once = real


def test_an_open_edit_that_only_joins_the_jump_is_a_step_too():
    """Blender's undo left A as no step has it, so a jump over Z's step alone writes A as well: its open edit is kept first."""
    for follow in (True, False):
        a, b, z = scene()
        C.scene.hindsight.preserve_modes = follow
        datarec.set_file_tracked(True)
        bpy.ops.ed.undo_push(message="Recorded")
        runtime.tick()
        H.enter(z, "SCULPT")
        H.fake_stroke(z, 5)
        runtime.commit(z)
        H.enter(z, "OBJECT")
        a.data.vertices[0].co.z += 5
        a.data.update()
        C.view_layer.update()
        runtime.on_undo()
        assert runtime.history_of(a).away(), "the scene of this test doesn't leave A away"
        want, n = typing(a, z), runtime.scrub_info(C)["len"]
        runtime.goto(C, n - 1)
        assert runtime.scrub_info(C)["len"] == n + 1, (follow, n, runtime.scrub_info(C)["len"])
        runtime.goto(C, n + 1)
        assert abs(corner(a) - want) < 1e-5, (follow, corner(a), want)


def test_edits_in_another_scene_stop_the_jump_with_a_message():
    """B shares A's mesh and is in Edit Mode in a scene that isn't open here: nothing is moved, and the person is told."""
    a, b, z = scene()
    other = bpy.data.scenes.new("Other")
    other.collection.objects.link(b)
    C.scene.collection.objects.unlink(b)
    vl = other.view_layers[0]
    with C.temp_override(scene=other, view_layer=vl):
        vl.objects.active = b
        b.select_set(True, view_layer=vl)
        bpy.ops.object.mode_set(mode="EDIT")
    assert b.mode == "EDIT"
    told, real, pos = [], runtime.log.warn, runtime.scrub_info(C)["pos"]
    runtime.log.warn = lambda text, *k, **kw: told.append(text)
    try:
        runtime.goto(C, 0)
    finally:
        runtime.log.warn = real
    assert told == [runtime.EDIT_ELSEWHERE_TEXT.format(name="B")], told
    assert (runtime.scrub_info(C)["pos"], b.mode, a.mode) == (pos, "EDIT", "OBJECT")


def test_framing_never_puts_a_second_one_in():
    """The time lapse's framing walks every step: the linked duplicate goes and comes back, and goes back to Sculpt Mode
    while the first one still is in it."""
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    a = C.active_object
    a.name = "A"
    datarec.record_file_default()
    bpy.ops.object.duplicate_move_linked()                  # Alt+D
    b = C.active_object
    b.name = "B"
    L.tick_like("Duplicate Linked")
    runtime.set_global(C, True)
    raw(a, "SCULPT")
    raw(b, "SCULPT")
    assert sculpting(a.data) == ["A", "B"]
    gone = []
    assert camrig._at_every_step(lambda: gone.append(bpy.data.objects.get("B") is None))
    assert True in gone and not gone[-1], ("the scene of this test doesn't take B away", gone)
    assert C.view_layer.objects.active.name == "B"
    assert sculpting(bpy.data.objects["A"].data) == ["B"], sculpting(bpy.data.objects["A"].data)


def test_a_join_taken_back_never_writes_with_two():
    """Blender's undo already brought the joined object back: its mesh is written, with two duplicates of it in Sculpt Mode."""
    a, b, z = scene()
    c = bpy.data.objects.new("C", a.data)
    C.scene.collection.objects.link(c)
    raw(b, "SCULPT")
    raw(c, "SCULPT")
    assert sculpting(a.data) == ["B", "C"]
    seen, real, snap = [], meshio.write_snapshot, meshio.read_snapshot(a.data)

    def spy(m, *k, **kw):
        seen.append(sculpting(m))
        return real(m, *k, **kw)
    meshio.write_snapshot = spy
    try:
        assert joinsep._recreate({"uid": runtime.obj_uid(a)}, snap) == a
    finally:
        meshio.write_snapshot = real
    assert seen == [["C"]], seen


if __name__ == "__main__":
    H.run(test_the_switch_never_makes_a_second_one)
    H.run(test_a_jump_never_writes_with_two)
    H.run(test_an_object_just_removed_stops_nothing)
    H.run(test_a_stroke_of_morph_never_writes_with_two)
    H.run(test_a_jump_leaves_edit_mode_of_the_right_object)
    H.run(test_edits_of_an_object_not_active_are_a_step_before_the_jump)
    H.run(test_an_open_edit_that_only_joins_the_jump_is_a_step_too)
    H.run(test_edits_in_another_scene_stop_the_jump_with_a_message)
    H.run(test_framing_never_puts_a_second_one_in)
    H.run(test_a_join_taken_back_never_writes_with_two)
    H.finish()
