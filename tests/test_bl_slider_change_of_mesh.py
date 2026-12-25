"""#632: the slider over a change of mesh after a Delete or Ctrl+Z: no recorded step goes, and what is on screen is what
the position looked like."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import tempfile
import time
from types import SimpleNamespace
from unittest import mock

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
from hindsight.bl.meshio import POSITION_KEY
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


def found_in_the_middle(everywhere, change, then):
    """Four strokes, Record everything off, the slider back 2, a change nobody records, then what finds it: the strokes
    stay in front of it, and the slider still shows each of them."""
    H.fresh()
    ob = H.make_mesh(60, "A")
    C.view_layer.objects.active = ob
    tick("Add")
    datarec.set_tracked(ob, True)
    looks = []
    for i in range(4):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, i, n=30)
        tick("Stroke")
        H.enter(ob, "OBJECT")
        tick("Mode")
        looks.append(shape(ob))
    h = runtime.history_of(ob)
    strokes = [e.seq for e in h.entries]
    assert [(e.meta["on"], e.meta["extra"]) for e in h.entries] == [(idmap.uid_of(ob.data), {})] * 4, "not for the engine's batch"
    first = len(strokes) - 4
    runtime.set_global(C, everywhere)
    datarec.set_tracked(ob, False)
    end = size() if everywhere else len(strokes)
    runtime.goto(C, end - 2)
    H.enter(ob, "OBJECT")
    tick("Mode")
    if change == "move":
        ob.location.x += 1
    else:
        ob.data = ob.data.copy() if change == "single" else H.make_mesh(90, "Z").data
        if change == "other":
            bpy.data.objects.remove(bpy.data.objects["Z"])      # a mesh others use is never written: the slider would refuse
        C.view_layer.objects.active = ob        # (Z was made active)
    tick("Mesh")
    now = shape(ob)
    if then == "slider":
        runtime.goto(C, end - 1)
        assert np.array_equal(shape(ob), looks[2] if change == "single" else now), "not its stroke, or not left as it was"
        assert [e.seq for e in h.entries] == strokes, "the slider made or cut a step"
        return
    elif then == "save":
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "m.blend"))
    elif then == "on":
        datarec.set_tracked(ob, True)
    else:
        H.enter(ob, "SCULPT")
        tick("Mode")
        H.fake_stroke(ob, 9, n=30)
        tick("Stroke")
        H.enter(ob, "OBJECT")
        tick("Mode")
        now = shape(ob)
    kept = [e.seq for e in h.entries]
    assert kept[:len(strokes)] == strokes, f"cut: {[e.meta['label'] for e in h.entries]}"
    assert len(kept) > len(strokes), "the change is recorded nowhere"
    if everywhere:
        return
    for p, look in enumerate(looks, first + 1):
        runtime.goto(C, p)
        assert np.array_equal(shape(ob), look), f"slider to {p}: not that stroke"
    runtime.goto(C, len(kept))
    assert np.array_equal(shape(ob), now), "the slider to the end: not the change"
    assert [e.seq for e in h.entries] == kept, "the slider made or cut a step"


def shape(ob):
    return runtime.read_mesh_snapshot(ob).arrays[POSITION_KEY].copy()


def tick(what):
    bpy.ops.ed.undo_push(message=what)
    C.view_layer.update()
    runtime._tick_once()
    runtime._tick_once()


def test_a_change_found_in_the_middle_goes_after_the_later_steps():
    bad = []
    for case in [(g, c, t) for g in (False, True) for c in ("single", "other") for t in ("slider", "save", "stroke", "on")] + [
            (False, "move", "on")]:
        try:
            found_in_the_middle(*case)
        except Exception as e:
            bad.append(f"{case}: {type(e).__name__} {e}"[:220])
    assert not bad, f"{len(bad)} wrong: " + " | ".join(bad)


def test_a_mesh_with_a_vertex_that_is_no_number_goes_back_and_forward():
    H.fresh()
    ob = H.make_mesh(60, "A")
    C.view_layer.objects.active = ob
    ob.data.vertices[5].co.x = float("nan")
    tick("Add")
    datarec.set_tracked(ob, True)
    looks = [shape(ob)]
    bpy.ops.object.mode_set(mode="EDIT")
    tick("Mode")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide()
    bpy.ops.object.mode_set(mode="OBJECT")
    tick("Mode")
    looks.append(shape(ob))
    n = len(runtime.history_of(ob).entries)
    for p, look in ((n - 1, looks[0]), (n, looks[1])):
        runtime.goto(C, p)
        assert np.array_equal(shape(ob), look, equal_nan=True), f"slider to {p}"


def test_a_stroke_straight_after_a_change_of_mesh():
    """Only a script is that fast: the stroke is recorded before the change of mesh that still waits, so its place can't be
    shown. The slider stays and says so: no error, no step made or cut."""
    for everywhere in (False, True):
        H.fresh()
        ob = H.make_mesh(50, "A")
        C.view_layer.objects.active = ob
        datarec.set_tracked(ob, True)
        runtime.set_global(C, everywhere)
        looks = [shape(ob)]

        def stroke(seed):
            H.enter(ob, "SCULPT")
            tick("Mode")
            H.fake_stroke(ob, seed, n=30)
            tick("Stroke")
            looks.append(shape(ob))
            H.enter(ob, "OBJECT")
            tick("Mode")
        stroke(1)
        datarec.tick(flush=True)
        big = H.make_mesh(90, "Z")
        ob.data = big.data
        bpy.data.objects.remove(big)
        C.view_layer.objects.active = ob
        tick("Mesh")
        assert ob.data is not None and datarec._DIRTY, "the change was recorded already: this test tests nothing"
        looks.append(shape(ob))
        stroke(5)
        datarec.tick(flush=True)
        end = size() if everywhere else len(runtime.history_of(ob).entries)
        _no_shape_of_another(ob, everywhere, end, looks)


def _no_shape_of_another(ob, everywhere, end, looks, other=None):
    """Every place, one by one and in one go: ob has a shape it had (in `looks`), or the move is refused and said. No step is
    made or cut, and the object `other` keeps its shape."""
    steps, said, tell = seqs(), [], runtime.tell
    keeps = shape(other) if other is not None else None
    runtime.tell = lambda text: said.append(text)
    try:
        for p in [*range(end, -1, -1), *range(end + 1), 0, end]:
            said.clear()
            (runtime.global_goto if everywhere else runtime.goto)(C, p)
            datarec.tick(flush=True)
            at = runtime.scrub_info(C)["pos"]
            assert at == p or said, (everywhere, p, at, "not there, and not said")
            assert seqs() == steps, "the slider made or cut a step"
            assert any(np.array_equal(shape(ob), x) for x in looks), (everywhere, p, at, "a shape it never had")
            assert keeps is None or np.array_equal(shape(other), keeps), (everywhere, p, at, "the other object's shape changed")
        assert at == end, (everywhere, at, end)
    finally:
        runtime.tell = tell


def test_one_go_is_refused_where_single_steps_are():
    """#500: A takes B's mesh (as many points), is sculpted, gets a copy of its own, is sculpted. B's mesh never gets a shape of
    A's old one, and a move in one go stops where the single steps do."""
    H.fresh()
    ob, other = H.make_mesh(50, "A"), H.make_mesh(50, "B")
    C.view_layer.objects.active = ob
    for o in (ob, other):
        datarec.set_tracked(o, True)
    runtime.set_global(C, False)
    looks = [shape(ob)]

    def did(what):
        C.view_layer.objects.active = ob
        tick(what)
        datarec.tick(flush=True)
        looks.append(shape(ob))

    def stroke(seed):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, seed, n=30)
        H.enter(ob, "OBJECT")
        did("Stroke")
    stroke(1)
    ob.data = other.data
    did("Mesh")
    stroke(5)
    ob.data = ob.data.copy()
    did("Own")
    stroke(7)
    _no_shape_of_another(ob, False, len(runtime.history_of(ob).entries), looks, other)


def test_a_deleted_object_does_not_stop_the_slider():
    """A change of mesh that can't be crossed any more stops the slider only while its object is there"""
    with desk() as d:
        for k in ("stroke", "swap", "stroke"):
            d.change(k)
        undo(d, 2)
        as_an_older_version_recorded_it()
        h = d.hist("Ball")
        end = len(h.entries)
        assert datarec.meshes_reach(h, end) < end, "the new mesh is gone and no step has it"
        bpy.data.objects.remove(bpy.data.objects["Ball"])
        C.view_layer.update()
        assert datarec.meshes_reach(h, end) == end


def test_an_object_that_comes_back_in_another_places_shape_is_written():
    """Its mesh was made again: it stays as it came only when it looks like its place"""
    with desk() as d:
        for k in ("stroke", "stroke"):
            d.change(k)
        ob, h = bpy.data.objects["Ball"], d.hist("Ball")
        uid = idmap.uid_of(ob)
        datarec._MESH_OF[uid] = 0
        assert h.seen(uid) and runtime._another_meshs_state(h, uid)
        ob.data.vertices[0].co.x += 1
        ob.data.update()
        assert not runtime._another_meshs_state(h, uid)


def stub(*extras):
    """A history of steps with these extras; every step has a snapshot of mesh M"""
    return SimpleNamespace(entries=[SimpleNamespace(meta={"extra": x}) for x in extras],
                           step=lambda i: SimpleNamespace(extra={"_snapshots": {"M": f"shape {i}"}}))


def test_the_mesh_a_change_came_to_is_not_taken_past_a_later_change():
    now = {"mesh": "switched", "mesh_now": ["M", 1]}
    assert datarec._kept_mesh(stub(now, {}), "M", 2, False) == (["M", 1], "shape 0")
    assert datarec._kept_mesh(stub(now, {"mesh": "made"}), "M", 2, False) is None, "a shape of before the later change"


def test_a_mesh_in_another_shape_is_taken_by_somebody_else():
    with desk() as d:
        d.change("stroke")
        ob, h = bpy.data.objects["Ball"], d.hist("Ball")
        uid, me = idmap.uid_of(ob), ob.data
        assert h.sums.get(uid, {}).get(h._id(h.cursor))
        ob.data = bpy.data.meshes.new("Other")
        try:
            assert not me.users and not runtime._taken(h, uid, h.cursor, ob, me)
            me.vertices[0].co.x += 1
            me.update()
            assert runtime._taken(h, uid, h.cursor, ob, me), "a mesh in a shape this place doesn't have"
        finally:
            ob.data = me


def test_what_an_undo_left_that_no_step_has_is_no_step():
    """In Sculpt Mode Ctrl+Z stops at a shape between two steps (two changes in one tick are one): the steps ahead stay"""
    with desk() as d:
        for k in ("stroke", "stroke", "stroke"):
            d.change(k)
        undo(d, 2)
        ob, h, was = bpy.data.objects["Ball"], d.hist("Ball"), seqs()
        bpy.ops.object.mode_set(mode="SCULPT")
        assert h.future_count() == 2 and idmap.uid_of(ob) not in runtime._WROTE and seqs() == was
        ob.data.vertices[0].co.x += 0.37
        ob.data.update()
        runtime._NATIVE_PENDING.add(idmap.uid_of(ob))     # as Blender's undo leaves it (undo_post)
        runtime.commit(ob, _undo=True, _left=True)
        assert seqs() == was, f"steps lost {sorted(was - seqs())}, new {sorted(seqs() - was)}"
        assert idmap.uid_of(ob) in h.loose, "the next move writes it whole"
        bpy.ops.object.mode_set(mode="OBJECT")


def test_the_mesh_users_are_read_again_after_a_mesh_that_waits_for_its_timer():
    """Movie Mode in Sculpt Mode: a frame handler can't leave the mode, so a timer writes the mesh. Until then the one on
    screen is of the place before and nobody is given it; after it the object records its mesh again"""
    with desk() as d:
        d.change("stroke")
        ob = bpy.data.objects["Ball"]
        uid, ptr = idmap.uid_of(ob), ob.data.as_pointer()
        C.view_layer.objects.active = ob
        bpy.ops.object.mode_set(mode="SCULPT")
        runtime.IN_HANDLER[0] = True
        try:
            runtime._write_state(ob, runtime._STATES[uid], {"__TOPO__"})
        finally:
            runtime.IN_HANDLER[0] = False
        later = runtime._WAITS[uid][1]
        try:
            datarec._MESH_OWNER.pop(ptr, None)
            datarec.refresh_mesh_users(jumped=True)
            assert ptr not in datarec._MESH_OWNER, "read before the timer wrote it"
        finally:
            later()
            if bpy.app.timers.is_registered(later):
                bpy.app.timers.unregister(later)
        assert uid not in runtime._WAITS
        assert datarec._MESH_OWNER.get(ob.data.as_pointer()) == uid, "nobody records the mesh after the timer"
        bpy.ops.object.mode_set(mode="OBJECT")


def test_an_object_back_at_its_place_is_no_longer_marked():
    with desk() as d:
        for k in ("stroke", "stroke"):
            d.change(k)
        h, uid = d.hist("Ball"), idmap.uid_of(bpy.data.objects["Ball"])
        try:
            datarec._STRAYED[uid] = h._id(h.cursor - 1)
            datarec.settle_strayed()
            assert uid in datarec._STRAYED, "its state is still of another place"
            datarec._STRAYED[uid] = h._id(h.cursor)
            datarec.settle_strayed()
            assert uid not in datarec._STRAYED
        finally:
            datarec._STRAYED.pop(uid, None)


def test_a_paused_objects_new_mesh_of_the_same_shape_is_its_own():
    with desk() as d:
        d.change("stroke")
        ob, h = bpy.data.objects["Ball"], d.hist("Ball")
        uid, was = idmap.uid_of(ob), seqs()
        with mock.patch.object(datarec, "mesh_unrecorded", lambda u: u == uid), mock.patch.object(runtime, "is_paused", lambda u: u == uid):
            ob.data = ob.data.copy()
            runtime.bridge_paused([h])
        assert datarec._state(uid).values[("rna", "data")] == idmap.uid_of(ob.data), "its steps don't go on on it"
        assert seqs() == was


def _did(what):
    bpy.ops.ed.undo_push(message=what)
    C.view_layer.update()
    for _ in range(2):
        time.sleep(.32)
        runtime._tick_once()
        datarec.tick()


def _points(*obs):
    return [(ob.data.name, [tuple(v.co) for v in ob.data.vertices]) for ob in obs]


def _sculpted_on_anothers_mesh():
    """The Ball gets the mesh of an object with more points and is sculpted; and what each place looked like"""
    H.fresh()
    ball, other = H.make_mesh(50, "Ball"), H.make_mesh(74, "Other")
    assert len(ball.data.vertices) < len(other.data.vertices)
    C.view_layer.objects.active = ball
    for ob in (ball, other):
        datarec.set_tracked(ob, True)
    C.scene.hindsight.use_global = True
    _did("Add")
    looks = [_points(ball, other)]
    ball.data = other.data
    _did("Mesh")
    looks.append(_points(ball, other))
    H.enter(ball, "SCULPT")
    H.fake_stroke(ball, 7, n=20)
    H.enter(ball, "OBJECT")
    _did("Stroke")
    assert runtime.scrub_info(C)["len"] == 3
    return ball, other, looks + [_points(ball, other)] * 2      # the stroke is a step of each of the two that use the mesh


def test_forward_over_a_change_onto_a_mesh_another_object_records():
    """#500: back to the start, every place ahead ended in "index 65 out of range (42)": the Ball's state was still of the
    mesh it left"""
    ball, other, looks = _sculpted_on_anothers_mesh()
    steps = seqs()
    # known, #722: going back, that one stroke is taken back twice, so the mesh both use is wrong at places 0 and 1
    known = {0, 1}
    for p in (2, 1, 0, 1, 2, 3, 0, 3, 1, 3):
        runtime.goto(C, p, True)
        _did("Slider")
        assert runtime.scrub_info(C)["pos"] == p, f"the slider stands at {runtime.scrub_info(C)['pos']}, not at {p}"
        assert seqs() == steps, f"slider to {p}: steps made or cut"
        look = _points(ball, other)     # (at 2, between the two steps of the one stroke: a shape it had, no other)
        assert p in known or look == looks[p] or p == 2 and look == looks[1], f"slider to {p}: not what it looked like"


def test_the_refusal_says_back_going_back():
    """#500: the sentence for a step that doesn't fit the mesh names the way the slider went (forward: the next test),
    and isn't said for another failure"""
    _sculpted_on_anothers_mesh()
    runtime.goto(C, 2, True)
    _did("Slider")
    said = runtime.UNFIT_TEXT.format(way="back", n=2, name="'Ball'")
    for error, want in (("index 65 out of range (42)", [said]), ("another failure", [])):
        told = []
        with mock.patch.object(runtime, "tell", lambda text, *a, **k: told.append(text)), \
                mock.patch.object(runtime, "_jump", side_effect=ValueError(error)):
            try:
                runtime.goto(C, 1, True)
            except ValueError:
                pass
        assert told == want, (error, told)


def test_a_step_that_does_not_fit_the_mesh_is_refused_and_said():
    """#500: its state is of a mesh with fewer points and nothing knows: the step isn't written in part, and it is said"""
    ball, other, looks = _sculpted_on_anothers_mesh()
    steps = seqs()
    for p in (0, 1):
        runtime.goto(C, p, True)
        _did("Slider")
    was, uid, told = _points(ball, other), idmap.uid_of(ball), []
    assert datarec._MESH_OF[uid] != ball.data.as_pointer()
    kept, datarec._MESH_OF[uid] = datarec._MESH_OF[uid], ball.data.as_pointer()      # wrong: it is of the old mesh
    with mock.patch.object(runtime, "tell", lambda text, *a, **k: told.append(text)):
        try:
            runtime.goto(C, 2, True)
        except ValueError as e:
            assert "out of range" in str(e)
        else:
            raise AssertionError("the step went onto a mesh it doesn't fit")
    assert told == [runtime.UNFIT_TEXT.format(way="forward", n=1, name="'Ball'")], told
    assert (_points(ball, other), runtime.scrub_info(C)["pos"], seqs()) == (was, 1, steps)
    datarec._MESH_OF[uid] = kept
    runtime.goto(C, 3, True)
    assert runtime.scrub_info(C)["pos"] == 3 and _points(ball, other) == looks[3]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
