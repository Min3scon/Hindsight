# SPDX-License-Identifier: GPL-3.0-or-later
"""#722: several objects use one mesh. A stroke is one step, of the object it is made through; another user's slider
crosses it only when that object had the mesh when the stroke was made, and a step that can't be read is never cut."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime
from tests import t1_gate_lib as L
from tests.test_bl_linked_mesh import C, ball, damaged, look, stroke, tick


def two(linked):
    """A and B: linked: B is a linked duplicate of A; else each has a mesh of its own"""
    H.fresh()
    a = ball()
    if linked:
        bpy.ops.object.duplicate(linked=True)
        C.active_object.name = "B"
    else:
        ball("B")
    b = bpy.data.objects["B"]
    datarec.set_file_tracked(True)
    L.tick_like("On")
    C.scene.hindsight.use_global = False
    return a, b


def to(ob, pos):
    """One move of ob's own slider; what was said"""
    H.enter(ob, "OBJECT")
    for o in C.scene.objects:
        o.select_set(o == ob)
    C.view_layer.objects.active = ob
    runtime._TOLD[:] = "", 0.0, False
    runtime.goto(C, pos)
    L.tick_like("Slider")
    return runtime._TOLD[0]


def seqs(ob):
    return [e.seq for e in runtime.history_of(ob).entries]


def damaged_ahead():
    """B's undone strokes, one of them damaged, stay when the mesh is painted through A"""
    a, b = two(True)
    for i in range(3):
        stroke(b, i)
    h = runtime.history_of(b)
    n = len(h.entries)
    to(b, n - 2)
    h.entries[n - 1] = damaged(h.entries[n - 1], h.step(n - 1))
    to(b, n)                                    # only found when it is played
    assert h.held() and h.cursor == n - 1, (h.held(), h.cursor, n)
    to(b, n - 2)
    was = seqs(b)
    stroke(a, 7)
    assert seqs(b)[:n] == was, ("steps were cut", len(was), len(seqs(b)))
    now = look(a)
    to(b, 0)
    assert seqs(b)[:n] == was and look(a) == look(b) == now, "the slider crossed steps behind the damaged one"


def undone_change_of_mesh(reopen):
    """A came to B's mesh and went back; B is painted then: A's slider never undoes that stroke"""
    a, b = two(False)
    own = look(a)
    a.data = b.data
    bpy.ops.ed.undo_push(message="Browse")
    L.tick_like("Browse")
    n = len(seqs(a))
    to(a, n - 1)
    assert a.data != b.data and look(a) == own, "the change of mesh is undone"
    stroke(b, 5)
    painted = look(b)
    if reopen:
        path = os.path.join(tempfile.mkdtemp(), "a.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        tick("Open")
        a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    for pos in (n, n - 1, n, n - 1):
        to(a, pos)
        assert look(b) == painted, (reopen, pos, "A's slider changed a mesh A didn't have when it was painted")
        assert look(a) == (painted if pos == n else own), (reopen, pos)


def deleted_user():
    """B painted the mesh last and is deleted: A's slider stops at that stroke and says so, and writes no other shape"""
    a, b = two(True)
    stroke(a, 1)
    stroke(b, 2)
    now = look(a)
    H.enter(b, "OBJECT")
    bpy.data.objects.remove(b)
    bpy.ops.ed.undo_push(message="Delete")
    L.tick_like("Delete")
    said = to(a, 0)
    assert look(a) == now, "a shape the mesh never had"
    assert "uses this mesh too" in said and said.endswith("go further back."), said


if __name__ == "__main__":
    for f, *x in ((damaged_ahead,), (undone_change_of_mesh, False), (undone_change_of_mesh, True), (deleted_user,)):
        try:
            f(*x)
            print("RESULT ok", f.__name__, *x, flush=True)
        except Exception as e:
            print("RESULT FAIL", f.__name__, *x, type(e).__name__, str(e)[:200], flush=True)
            sys.exitcode = 1
    sys.stdout.flush()
    os._exit(getattr(sys, "exitcode", 0))
