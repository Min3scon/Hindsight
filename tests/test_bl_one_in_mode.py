"""#648: two objects of one mesh in Sculpt Mode at the same time can end Blender. After a jump at most one is, no write
of a jump meets two, and none follows the switch to the object of the step. A mode is changed on the object it is meant
for, and an object just removed stops nothing."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import meshio, morph, runtime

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


if __name__ == "__main__":
    H.run(test_the_switch_never_makes_a_second_one)
    H.run(test_a_jump_never_writes_with_two)
    H.run(test_an_object_just_removed_stops_nothing)
    H.run(test_a_stroke_of_morph_never_writes_with_two)
    H.run(test_a_jump_leaves_edit_mode_of_the_right_object)
    H.finish()
