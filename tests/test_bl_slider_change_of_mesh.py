"""#632: the slider over a change of mesh after a Delete or Ctrl+Z: no recorded step goes, and what is on screen is what
the position looked like."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
from tests.test_bl_position_cases import Desk, _id, delete_ball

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


def forward_past_an_undone_change(kinds, undos, everywhere):
    """Blender's undo takes the new mesh out of the file: the slider goes on only as far as there is a mesh for it"""
    with desk(everywhere=everywhere) as d:
        for k in kinds:
            d.change(k)
        n = size() if everywhere else len(d.hist("Ball").entries)
        undo(d, undos)
        slide(d, n, 0, *range(n + 1), *range(n, -1, -1), n)
        at = d.hist("Ball").cursor
        assert runtime._TOLD[0] == runtime.GONE_TEXT.format(way="forward", n=at), runtime._TOLD
        return at, len(d.hist("Ball").entries)


def test_strokes_around_an_undone_change_of_mesh():
    for everywhere in (False, True):
        forward_past_an_undone_change(("stroke", "swap", "stroke"), 2, everywhere)


def test_an_undone_first_change_of_mesh():
    for everywhere in (False, True):
        forward_past_an_undone_change(("swap",), 1, everywhere)


def test_an_undone_first_change_of_mesh_and_a_stroke():
    for everywhere in (False, True):
        forward_past_an_undone_change(("swap", "stroke"), 2, everywhere)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
