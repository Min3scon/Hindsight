# SPDX-License-Identifier: GPL-3.0-or-later
"""Where Blender's undo left something that no step has: which steps are written, kept and cut from there."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import copy
from unittest import mock

import bpy
import bmesh
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, joinsep, meshio, runtime
from hindsight.core import history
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


def test_a_mesh_is_only_let_through_whole():
    """Counts and arrays that don't add up crash Blender; a mesh without faces is a good one."""
    def mesh(points, edges, faces, corners, offsets, **other):
        a = {meshio.POSITION_KEY: np.zeros(points * 3, np.float32), meshio.EDGE_VERTS_KEY: np.zeros(edges * 2, np.int32),
             meshio.CORNER_VERT_KEY: np.zeros(corners, np.int32), meshio.CORNER_EDGE_KEY: np.zeros(corners, np.int32)}
        if offsets is not None:
            a[meshio.FACE_OFFSETS_KEY] = np.array(offsets, np.int32)
        return meshio.adds_up({"POINT": points, "EDGE": edges, "FACE": faces, "CORNER": corners}, {**a, **other})
    assert mesh(3, 3, 1, 3, [0, 3])
    for none in (None, [], [0]):
        assert mesh(2, 1, 0, 0, none), f"edges without a face refused, offsets {none}"
    assert not mesh(3, 3, 0, 3, None), "corners without a face"
    assert not mesh(2, 1, 0, 0, None, **{meshio.POSITION_KEY: np.zeros(3, np.float32)}), "a position too few"
    assert not mesh(3, 3, 2, 3, [0, 3]), "an offset too few"


def subdivided(d, ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:4], cuts=1)
    bm.to_mesh(ob.data)
    bm.free()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="Subdivide")
    datarec.finish_operation("Subdivide")
    d.learn()


def test_a_state_no_position_has_is_made_again():
    """From the mesh a topology step holds, on either side of it"""
    for share in (0, 1):
        with desk() as (d, ob):
            d.change("mesh")
            subdivided(d, ob)
            d.change("mesh")
            d.jump(share)
            h, uid = d.hist("Ball"), runtime.obj_uid(ob)
            st = runtime._STATES[uid]
            st.arrays[meshio.POSITION_KEY] = st.arrays[meshio.POSITION_KEY] + 1
            st.at = None
            assert not h.fits(uid, h.cursor, st)
            h.loose.discard(uid)
            h.check(uid, st)
            assert h.fits(uid, h.cursor, st) and uid in h.loose, "not made again, or not compared whole afterwards"


def test_a_state_says_no_position_once_a_step_is_half_crossed():
    with desk() as (d, ob):
        d.change("mesh")
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        st = runtime._STATES[uid]
        h.check(uid, st)
        assert st.at is not None
        for x in h.step(0).deltas:
            st.apply_delta(x, False)
        assert st.at is None and not h.fits(uid, h.cursor, st)


def test_a_state_is_only_taken_for_a_position_it_is_known_to_fit():
    with desk() as (d, ob):
        d.change("mesh")
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        st = runtime._STATES[uid]
        other, moved = st.copy(), st.copy()
        moved.arrays[meshio.POSITION_KEY] = moved.arrays[meshio.POSITION_KEY] + 1
        h.check(uid, st)
        h.goto(h.cursor, {uid: st, "other": other})
        assert h.seen(uid) and not h.seen("other"), "remembered as the position's data without knowing it"
        h.loose |= {uid, "other"}
        h.settle(uid, moved)
        h.settle("other", moved)
        assert h.loose == {uid}, "the mark of a state known not to be the position's went, or one of an unknown one stayed"
        st.set_snapshot(st.to_snapshot())
        assert st.at is None, "another mesh is still taken for the position's data"
        h.half.add("other")
        try:
            h.check("other", moved)
        except history.WrongBase:
            pass
        else:
            raise AssertionError("half crossed, nothing known of it, and let through")
        h.off[uid] = {}
        h.reset()
        assert not (h.away() or h.half or h.seen(uid)), "a cleared history still knows something of the old steps"


def test_a_damaged_state_is_made_again_past_other_objects_steps():
    """Past a step of another object of the same history, and past a side of a step that can't be read"""
    with desk() as (d, ob):
        d.change("mesh")
        subdivided(d, ob)
        d.change("mesh")
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        st, read = runtime._STATES[uid], h.step
        topo = next(i for i, e in enumerate(h.entries) if e.meta.get("kind") == history.TOPO)
        for i, kind in ((topo + 1, history.JOIN), (topo + 2, history.TOPO)):
            e = copy.copy(h.entries[topo])
            e.meta = {**e.meta, "target": "other", "kind": kind}
            h.entries.insert(i, e)
        h.cursor = len(h.entries)

        def step(i):
            assert h.entries[i].target == uid, "another object's mesh was taken as a start"
            asked.append(i)
            return read(i) if len(asked) > 1 else None      # the nearest side can't be read
        good, asked = st.copy(), []

        def damage():
            st.arrays[meshio.POSITION_KEY] = st.arrays[meshio.POSITION_KEY] + 1
            st.at = None
        h.step = step
        try:
            damage()
            h.check(uid, st)
            assert np.array_equal(st.arrays[meshio.POSITION_KEY], good.arrays[meshio.POSITION_KEY]), "not made again"
            h.sums[uid] = {h._id(h.cursor): [{meshio.POSITION_KEY: b"nothing has this"}]}
            damage()
            try:
                h.check(uid, st)
            except history.WrongBase:
                pass
            else:
                raise AssertionError("data that isn't the position's was taken for it")
        finally:
            del h.step


def test_an_error_while_following_the_undo_marks_every_state():
    """Not looked at: the next jump writes the mesh whole, not only the difference"""
    with desk() as (d, ob):
        d.change("mesh")
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        h.members.insert(0, "never read")
        follow = datarec.on_undo

        def broken(*_):
            C.view_layer.objects.active = None         # or the commit of the active object marks its state too
            raise RuntimeError("test")
        datarec.on_undo = broken
        try:
            runtime._after_native_undo()
        finally:
            datarec.on_undo = follow
            h.members.remove("never read")
        assert h.loose == {uid}, h.loose


def test_a_jump_keeps_the_open_edit_of_every_object_of_the_history():
    """Two objects joined, the join taken back, both open in Edit Mode, then the slider: clicked, and dragged"""
    for drag in (False, True):
        d, o = Desk(("Ball", "Second")), bpy.data.objects
        try:
            d.change("mesh", "Ball")
            d.change("mesh", "Second")
            for ob in (o["Second"], o["Ball"]):
                ob.select_set(True)
            C.view_layer.objects.active = o["Ball"]
            assert joinsep.join_with_history(C)
            bpy.ops.ed.undo_push(message="Join")
            datarec.finish_operation("Join")
            h = d.hist("Ball")
            runtime.goto(C, len(h.entries) - 1)
            obs = [o["Ball"], o["Second"]]
            assert runtime.history_of(obs[1]) is h
            for ob in obs:
                ob.select_set(True)
            C.view_layer.objects.active = obs[0]
            want = [ob.data.vertices[0].co.z + 7 for ob in obs]
            bpy.ops.object.mode_set(mode="EDIT")
            for ob in obs:
                assert ob.mode == "EDIT"
                bm = bmesh.from_edit_mesh(ob.data)
                bm.verts.ensure_lookup_table()
                bm.verts[0].co.z += 7
                bmesh.update_edit_mesh(ob.data)
            if drag:
                runtime.begin_drag()
                runtime.goto(C, 1, False)
            runtime.goto(C, 0, True)
            runtime.goto(C, len(h.entries), True)
            if C.object.mode == "EDIT":
                bpy.ops.object.mode_set(mode="OBJECT")
            got = [o[n].data.vertices[0].co.z for n in ("Ball", "Second")]
            assert np.allclose(got, want, atol=1e-4), f"an open edit is lost, dragged: {drag}: {got}, made: {want}"
        finally:
            d.close()


def linked_copy(ob):
    two = ob.copy()
    C.collection.objects.link(two)
    done("Duplicate Linked")
    return two


def done(what):
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=what)
    datarec.finish_operation(what)


def test_a_state_that_takes_another_objects_steps_forgets_its_old_checksum():
    with desk() as (d, ob):
        two, me = linked_copy(ob), ob.data
        me.vertices[0].co.z += 2
        me.update()
        done("Move")
        another_mesh(ob)
        done("Mesh")
        me.vertices[5].co.z += 4
        me.update()
        C.view_layer.objects.active = two
        done("Move the copy")
        C.view_layer.objects.active = ob
        z = me.vertices[0].co.z
        runtime.goto(C, 0)
        assert abs(me.vertices[0].co.z - (z - 2)) < 1e-5, "the first object's step isn't taken back in the shared mesh"
        st = runtime._STATES[runtime.obj_uid(two)]
        again = st.copy()
        again.sums = {}
        assert st.checksums() == again.checksums(), "the checksum is still that of the mesh before"


def test_a_deleted_objects_state_stays_when_its_mesh_is_still_used():
    """The other object's steps are in that mesh too: played on alone, the state would be of no position"""
    with desk() as (d, ob):
        linked_copy(ob)
        ob.data.vertices[0].co.z += 2
        ob.data.update()
        done("Move")
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        was, st = h.cursor, runtime._STATES[uid]
        old = st.checksums()
        bpy.data.objects.remove(ob)
        h.cursor = 0
        datarec.follow(h, was, h.members)
        assert st.checksums() == old, "played on without the other object's steps"
        assert datarec._STRAYED.get(uid) != h._id(0)


def unread(h, place):
    """The step there can't be read (damaged, or thrown out of the memory)"""
    real = h.step
    return mock.patch.object(h, "step", lambda i: None if i == place else real(i))


def three_steps(d, ob):
    for what, axis in (("location", 0), ("scale", 1), ("location", 0)):
        getattr(ob, what)[axis] += 1
        done(what)
    h = d.hist("Ball")
    assert h.cursor == len(h.entries) >= 3
    return h, runtime.obj_uid(ob), h.cursor


def test_a_deleted_objects_state_is_named_where_it_could_not_follow():
    """Brought back, it is looked for from the position its state is of: another one would cut steps"""
    with desk() as (d, ob):                         # a step on the way can't be read: it stays beside it
        h, uid, was = three_steps(d, ob)
        bpy.data.objects.remove(ob)
        h.cursor = was - 3
        with unread(h, was - 2):
            datarec.follow(h, was, h.members)
        assert h.cursor == was - 3 and datarec._STRAYED.get(uid) == h._id(was - 1), datarec._STRAYED
    with desk() as (d, ob):                         # another mesh on the way: only Blender can cross that
        ob.location.x += 1
        done("Move")
        new_mesh_step(d, ob)
        h, uid = d.hist("Ball"), runtime.obj_uid(ob)
        was, st = h.cursor, runtime._STATES[uid]
        old = dict(st.values)
        bpy.data.objects.remove(ob)
        h.cursor = 0
        datarec.follow(h, was, h.members)
        assert datarec._STRAYED.get(uid) == h._id(was) and st.values == old, datarec._STRAYED


def test_no_position_is_taken_behind_a_step_that_cannot_be_read():
    with desk() as (d, ob):
        h, uid, was = three_steps(d, ob)
        ob.location.x -= 2                          # as before the first step, but the scale of the second is there
        found = {uid: (runtime._STATES[uid], datarec.capture(ob), None)}
        assert datarec.position_of(h, found, "undo") is None
        with unread(h, was - 2):
            assert datarec.position_of(h, found, "undo") is None, "what that step changed is on screen"


def test_a_look_without_a_change_records_nothing_of_what_undo_left():
    for what in ("location", "mesh"):
        with desk() as (d, ob):
            for k in ("location", "mesh", "scale"):
                d.change(k)
            d.jump(0.34)
            left_by_undo(d, ob, what)
            h = d.hist("Ball")
            old = ids(h)
            H.commit(ob)
            assert ids(h) == old and h.away(), f"{what}: {len(old)} steps, now {len(h.entries)}"
            ob.scale.z += 1                     # a change of the person's own: one step, and it can be undone
            C.view_layer.update()
            datarec.finish_operation("Scale")
            d.learn()
            seen, n = d.look("Ball"), len(h.entries)
            assert ids(h)[:3] == old and not h.away() and h.cursor == n > 3, f"{what}: {n}, {h.cursor}, {h.off}, {h.loose}"
            H.commit(ob)
            datarec.finish_operation("Nothing")
            assert len(h.entries) == n, f"{what}: recorded a second time"
            d.jump(0)
            d.jump(1)
            assert d.look("Ball") == seen, f"{what}: the end doesn't come back"


def test_a_change_after_blenders_redo_goes_after_the_later_step():
    with desk() as (d, ob):
        ob.select_set(True)
        H.enter(ob, "SCULPT")
        moved, was, limit = [], runtime._journal, runtime.SETTINGS.truncation_threshold
        try:
            for _ in range(3):
                d.change("stroke")
            h = d.hist("Ball")
            old = ids(h)
            runtime._journal = lambda kind, *a, **k: (moved.append((kind, *a)), was(kind, *a, **k))[1]
            for way, times, at in (("undo", 2, 1), ("redo", 1, 2)):
                runtime._LAST_UNDO_MATCH[0] = 0.0
                d.native(way, times)
                ob, h = bpy.data.objects["Ball"], d.hist("Ball")     # Blender's undo makes it anew
                H.commit(ob)
                assert h.cursor == at and ids(h) == old, (way, h.cursor, len(h.entries))
                cursors = [m[1]["cursor"] for m in moved if m[0] == "CURSOR"]
                assert cursors and cursors[-1] == at, f"after a crash the position would be another: {cursors}"
            runtime.SETTINGS.truncation_threshold = 1
            ob.data.vertices[3].co.z += 2
            ob.data.update()
            H.commit(ob)
            assert ids(h)[:-1] == old and h.cursor == len(old) + 1 and not runtime._PENDING_TRUNCATE, f"{old}, now {h.cursor} of {ids(h)}"
        finally:
            runtime._journal, runtime.SETTINGS.truncation_threshold = was, limit
            H.enter(bpy.data.objects["Ball"], "OBJECT")


if __name__ == "__main__":
    print("hindsight:", os.path.dirname(runtime.__file__))
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    print("\n".join(x[:330] for x in FAILED))
    H.finish()
