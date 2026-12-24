"""#632: the slider over a change of mesh after a Delete or Ctrl+Z: no recorded step goes, and what is on screen is what
the position looked like."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import tempfile
from unittest import mock

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
from tests.test_bl_position_cases import Desk, _id, another_mesh, delete_ball

C = bpy.context


def seqs():
    return {e.seq for h in runtime._REG.histories.values() for e in h.entries}


@contextlib.contextmanager
def desk(names=("Ball",), everywhere=True):
    d = Desk(names, everywhere=everywhere)
    try:
        yield d
    finally:
        d.close()


def quiet(d, what, do):
    """Something that records nothing, and what the timer does after it: every step stays, the picture is its place's"""
    was = seqs()
    do()
    C.view_layer.update()
    runtime._tick_once()
    datarec.finish_operation("Select")
    ob, h = bpy.data.objects.get("Ball"), d.hist("Ball")
    at = f"{what}, now at {h.cursor if h else None} of {len(h.entries) if h else 0}"
    assert seqs() == was, f"{at}: steps lost {sorted(was - seqs())}, new {sorted(seqs() - was)}"
    if ob is not None and h is not None:
        seen = d.truth.get(("Ball", _id(h, h.cursor)))      # (none between the two steps of a change of mesh)
        assert seen is None or d.look("Ball") == seen, f"{at}: not what it looked like"
        now = idmap.uid_of(ob.data)
        assert datarec._state(idmap.uid_of(ob)).values[("rna", "data")] == now, f"{at}: the state is of another mesh"


def undo(d, n):
    for i in range(n):
        quiet(d, f"Ctrl+Z {i + 1}", bpy.ops.ed.undo)


def slide(d, *places):
    for p in places:
        C.view_layer.objects.active = bpy.data.objects.get("Ball") or C.view_layer.objects.active
        quiet(d, f"slider to {p}", lambda: (runtime.global_goto if d.everywhere else runtime.goto)(C, p, True))


def size():
    return len(runtime._groups(runtime._visible_uids()))


def back_over_the_delete(kinds):
    """Delete, Ctrl+Z, a change of mesh (and more), the slider to the end (deleted again), to the start (back) and on"""
    with desk(("Ball", "Cube")) as d:
        delete_ball()
        bpy.ops.ed.undo()
        for k in kinds:
            d.change(k)
        n = size()
        slide(d, n, 0, *range(n + 1), *range(n, -1, -1), n, 0)


def test_a_change_of_mesh_after_an_undone_delete():
    back_over_the_delete(("swap",))


def test_a_change_of_mesh_and_a_stroke_after_an_undone_delete():
    back_over_the_delete(("swap", "stroke"))


def as_an_older_version_recorded_it():
    """its steps don't say what the mesh they came to is"""
    for h in runtime._REG.histories.values():
        for e in h.entries:
            (e.meta.get("extra") or {}).pop("mesh_now", None)


def forward_past_an_undone_change(kinds, undos, everywhere, older=False):
    """Blender's undo takes the new mesh out of the file: the slider goes on, and makes it again. A step from before that
    was kept has nothing to make it from: only as far as there is a mesh for it"""
    with desk(everywhere=everywhere) as d:
        for k in kinds:
            d.change(k)
        n = size() if everywhere else len(d.hist("Ball").entries)
        undo(d, undos)
        if older:
            as_an_older_version_recorded_it()
        runtime._TOLD[0] = None
        slide(d, n, 0, *range(n + 1), *range(n, -1, -1), n)
        at, end = d.hist("Ball").cursor, len(d.hist("Ball").entries)
        if older:
            assert at < end and runtime._TOLD[0] == runtime.GONE_TEXT.format(way="forward", n=at), (at, runtime._TOLD)
        else:
            assert at == end and runtime._TOLD[0] is None, (at, end, runtime._TOLD)


def both_sliders(kinds, undos):
    for everywhere in (False, True):
        for older in (False, True):
            forward_past_an_undone_change(kinds, undos, everywhere, older)


def test_strokes_around_an_undone_change_of_mesh():
    both_sliders(("stroke", "swap", "stroke"), 2)


def test_an_undone_first_change_of_mesh():
    both_sliders(("swap",), 1)


def test_an_undone_first_change_of_mesh_and_a_stroke():
    both_sliders(("swap", "stroke"), 2)


def step(d, label, do):
    do()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=label)
    datarec.finish_operation(label)
    d.learn()


def a_dressed_mesh(ob):
    """another mesh, with everything a mesh has"""
    another_mesh(ob)
    me = ob.data
    me.name, me["glow"] = "Dressed", 0.4
    me.materials.append(bpy.data.materials["Red"])
    ob.shape_key_add(name="Basis")
    up = ob.shape_key_add(name="Up")
    up.data[1].co.z += 2
    up.value = 0.7
    ob.vertex_groups.new(name="Arm").add([0, 2], 0.25, "REPLACE")


def dress(ob):
    me = ob.data
    keys = me.shape_keys.key_blocks if me.shape_keys else ()
    co = [np.empty(len(me.vertices) * 3, np.float32) for _ in keys]
    for k, c in zip(keys, co):
        k.data.foreach_get("co", c)
    return (idmap.uid_of(me), me.name, me.get("glow"), [m and m.name for m in me.materials],
            [(k.name, round(k.value, 4), c.tobytes()) for k, c in zip(keys, co)], [g.name for g in ob.vertex_groups],
            [[(g.group, round(g.weight, 4)) for g in v.groups] for v in me.vertices])


def test_the_mesh_made_again_has_everything_it_had():
    for first in (False, True):
        with desk() as d:
            bpy.data.materials.new("Red").use_fake_user = True
            if first:
                step(d, "Stroke", lambda: d.change("stroke"))
            step(d, "Dress", lambda: a_dressed_mesh(bpy.data.objects["Ball"]))
            want, n = dress(bpy.data.objects["Ball"]), size()
            undo(d, 1)
            assert bpy.data.meshes.get("Dressed") is None
            slide(d, n)
            assert dress(bpy.data.objects["Ball"]) == want, (first, dress(bpy.data.objects["Ball"])[:4], want[:4])


def test_two_objects_that_got_the_same_new_mesh():
    with desk(("Ball", "Cube")) as d:
        def both():
            another_mesh(bpy.data.objects["Ball"])
            bpy.data.objects["Cube"].data = bpy.data.objects["Ball"].data
        step(d, "Both", both)
        me, n = idmap.uid_of(bpy.data.objects["Ball"].data), size()
        undo(d, 1)
        assert idmap.find(me) is None
        meshes = len(bpy.data.meshes)
        slide(d, n)
        ball, cube = bpy.data.objects["Ball"], bpy.data.objects["Cube"]
        assert ball.data == cube.data and ball.data.users == 2 and idmap.uid_of(ball.data) == me
        assert len(bpy.data.meshes) == meshes + 1 and d.look("Cube") == d.truth[("Cube", _id(d.hist("Cube"), 1))]


def test_a_new_mesh_the_saved_file_does_not_have():
    for everywhere in (False, True):
        for older in (False, True):
            with desk(everywhere=everywhere) as d:
                for k in ("stroke", "swap", "stroke"):
                    d.change(k)
                n = size() if everywhere else len(d.hist("Ball").entries)
                me = idmap.uid_of(bpy.data.objects["Ball"].data)
                undo(d, 2)
                if older:
                    as_an_older_version_recorded_it()
                path = os.path.join(tempfile.mkdtemp(prefix="hs_mesh_now_"), "scene.blend")
                bpy.ops.wm.save_as_mainfile(filepath=path)
                bpy.ops.wm.open_mainfile(filepath=path)
                assert idmap.find(me) is None
                slide(d, n, 0, n)
                h = d.hist("Ball")
                assert (h.cursor == len(h.entries)) != older, (everywhere, older, h.cursor, len(h.entries))
                assert (idmap.uid_of(bpy.data.objects["Ball"].data) == me) != older


def test_a_change_of_mesh_is_recorded_when_the_mesh_it_came_to_cannot_be_kept():
    H.fresh()
    ob = H.make_mesh(60, "A")
    datarec.set_file_tracked(True)
    C.view_layer.update()
    datarec.finish_operation("Add")
    ob.data = ob.data.copy()
    C.view_layer.update()
    with mock.patch.object(datarec, "_mesh_snapshot", side_effect=MemoryError("planted")) as asked:
        datarec.finish_operation("Mesh")
    assert asked.called
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 1, "the change of mesh was not recorded"


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
