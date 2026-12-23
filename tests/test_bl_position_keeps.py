# SPDX-License-Identifier: GPL-3.0-or-later
"""Where Blender's undo left something that no step has: which steps are written, kept and cut from there."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib

import bpy
import bmesh

import tests.harness as H
from hindsight.bl import datarec, joinsep, runtime
from tests import t1_gate_lib as L
from tests import t1_ops as T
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


def topology(me, what):
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[what]], context="FACES_ONLY")
    bm.to_mesh(me)
    bm.free()
    me.update()


def test_a_mesh_change_there_keeps_the_steps_or_asks():
    """The change is made on the mesh itself. Steps it can cross stay, and the change goes after them, in the file kept
    against a crash too; else the user is asked, and nothing is cut or recorded before the answer."""
    for crossable in (True, False):
        with desk() as (d, ob):
            d.change("mesh")
            if crossable:
                d.change("mesh")
            else:
                new_mesh_step(d, ob)
            d.change("mesh")
            d.jump(0)
            left_by_undo(d, ob, "mesh")
            h = d.hist("Ball")
            old, asked, cursors, orig = ids(h), [], [], (runtime._ask_truncate, runtime._journal)

            def journal(rtype, header, payload_fn=None):
                if rtype == "CURSOR" and header.get("hist") == h.uid:
                    cursors.append(header["cursor"])
                return orig[1](rtype, header, payload_fn)
            runtime._ask_truncate, runtime._journal = asked.append, journal
            try:
                ob.data.vertices[1].co.z += 2
                ob.data.update()
                C.view_layer.update()
                H.commit(ob)
            finally:
                runtime._ask_truncate, runtime._journal = orig
            now = ids(h)
            assert now[:len(old)] == old and len(old) >= 3, f"{crossable}: {len(old)} steps, {len(set(old) - set(now))} gone"
            if crossable:
                assert len(now) == h.cursor == len(old) + 1 and not asked, f"{len(now)} steps, at {h.cursor}, asked {asked}"
                assert cursors[:1] == [len(old)], f"after a crash the change would follow another step: {cursors}"
                d.learn()
                d.every_position()
            else:
                assert now == old and asked == [len(old)], f"{len(now)} steps, asked {asked}"


def _with_f():
    L.fresh_scene()
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("F", bpy.data.objects["E"].data))


def _move(name, i, axis, value):
    def run():
        me = bpy.data.objects[name].data
        setattr(me.vertices[i].co, axis, value)
        me.update()
        return {"FINISHED"}
    return run


def test_a_linked_copys_undone_steps_and_a_jump_over_a_topology_step():
    """E deletes a face of the grid it shares with F and gets another mesh, so F records the grid. F's own step on it,
    undone or not, can only be crossed on the mesh it was made on; a step of F's place says nothing about the mesh."""
    def link():
        topology(bpy.data.objects["E"].data, 0)
        bpy.data.objects["E"].data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def place():
        bpy.data.objects["F"].location.x += 1
        return {"FINISHED"}
    reg = runtime.reg
    for mesh in (True, False):
        L.Run([T.Op("delete a face, E.data = B.data", link, ["E"]),
                 T.Op("F", _move("F", 5, "z", 1.0) if mesh else place, ["F"])], setup=_with_f)
        e, f = (reg().history_for(runtime.obj_uid(bpy.data.objects[n])) for n in "EF")
        me = bpy.data.objects["F"].data
        z = me.vertices[5].co.z
        if mesh:
            runtime._goto_history(f, len(f.entries) - 1, True)
            L.tick_like("tick")
            assert me.vertices[5].co.z != z, "F's step isn't undone"
        old = ids(f)
        runtime._goto_history(e, 0, True)
        L.tick_like("tick")
        want = 63 if mesh else 64
        assert len(me.polygons) == want, f"F has a mesh step: {mesh}, {len(me.polygons)} faces, not {want}"
        assert ids(f) == old, f"F had {len(old)} steps, now {len(f.entries)}"
        if mesh:
            runtime._goto_history(f, len(f.entries), True)
            assert abs(me.vertices[5].co.z - z) < 1e-6 and len(me.polygons) == 63, "F's step doesn't come back"


if __name__ == "__main__":
    print("hindsight:", os.path.dirname(runtime.__file__))
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    print("\n".join(x[:330] for x in FAILED))
    H.finish()
