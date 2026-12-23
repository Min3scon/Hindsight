# SPDX-License-Identifier: GPL-3.0-or-later
"""Where Blender's undo left something that no step has: which steps are written, kept and cut from there."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib

import bpy

import tests.harness as H
from hindsight.bl import datarec, joinsep, runtime
from tests.test_bl_position_true import FAILED, Desk, another_mesh

C = bpy.context


@contextlib.contextmanager
def desk():
    d = Desk()
    try:
        yield d, bpy.data.objects["Ball"]
    finally:
        d.close()


def ids(h):
    return [e.seq for e in h.entries]


def new_mesh_step(d, ob):
    """A step that can't be crossed on the states alone"""
    another_mesh(ob)
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="Mesh")
    datarec.finish_operation("Mesh")
    d.learn()


def left_by_undo(d, ob, what="location"):
    if what == "mesh":
        ob.data.vertices[0].co.z += 5
        ob.data.update()
    else:
        ob.location.x += 5
    C.view_layer.update()
    runtime.on_undo()
    d.check("not Hindsight's")
    assert d.hist("Ball").away()


def test_a_change_there_asks_before_it_cuts_steps_it_cannot_cross():
    with desk() as (d, ob):
        d.change("location")
        new_mesh_step(d, ob)
        d.change("scale")
        d.jump(0)
        left_by_undo(d, ob)
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        old = ids(h)
        ob.scale.y += 1
        C.view_layer.update()
        datarec.finish_operation("Scale")
        assert ids(h) == old and len(old) == 3, f"cut without a question: {len(old)} steps, now {len(h.entries)}"
        assert runtime._PENDING_TRUNCATE.get(uid) == 3, "the question isn't kept, so no answer reaches the change"


def test_what_undo_left_is_no_step_by_itself():
    for what in ("location", "mesh"):
        with desk() as (d, ob):
            for k in ("location", "scale", "mesh"):
                d.change(k)
            d.jump(0.34)
            left_by_undo(d, ob, what)
            h = d.hist("Ball")
            old, at = ids(h), h.cursor
            datarec.mark(runtime.obj_uid(ob), what == "mesh")      # Blender names the object again, nothing is changed
            datarec.finish_operation("Select")
            assert (ids(h), h.cursor) == (old, at), f"{what}: {len(old)} steps at {at}, now {len(h.entries)} at {h.cursor}"
            d.every_position()


def test_back_to_before_the_first_mesh_step_in_undo_history():
    for kind in ("mesh", "stroke"):
        with desk() as (d, ob):
            for _ in range(3):
                d.change(kind)
            d.native("undo", 3, at_once=True)
            h = d.hist("Ball")
            assert h.cursor == 0 and not h.away(), f"{kind}: {h.cursor} of {len(h.entries)}, changed since: {h.away()}"
            d.every_position()


def test_a_join_there_keeps_the_steps_or_does_not_happen():
    for crossable in (True, False):
        with desk() as (d, ob):
            H.make_mesh(60, "Third")
            datarec.finish_operation("Add Third")
            d.change("location")
            if crossable:
                d.change("rotation_euler")
            else:
                new_mesh_step(d, ob)
            d.change("scale")
            d.jump(0)
            left_by_undo(d, ob)
            h = d.hist("Ball")
            old = ids(h)
            for o in C.view_layer.objects:
                o.select_set(o.name in ("Ball", "Third"))
            C.view_layer.objects.active = ob
            joined = joinsep.join_with_history(C)
            now = ids(d.hist("Ball"))
            assert joined is crossable and ("Third" in bpy.data.objects) is not crossable, f"{crossable}: joined {joined}"
            assert set(old) <= set(now), f"{crossable}: {len(old)} steps, {len(set(old) - set(now))} of them gone"


if __name__ == "__main__":
    print("hindsight:", os.path.dirname(runtime.__file__))
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    print("\n".join(x[:330] for x in FAILED))
    H.finish()
