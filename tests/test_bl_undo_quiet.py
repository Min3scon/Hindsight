"""#1018, #1028: Ctrl+Z to where no recorded step is makes no step: not by itself, not by the timer, not by a save. What a
person does next is one step, and a move of the slider keeps what the undo brought as one step "Undo in Blender"."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests.t1_real_undo import RealUndo
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, prefs, runtime

C, O = bpy.context, bpy.ops


def ids():
    return {(h.uid, e.seq): str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}


def made(before):
    now = ids()
    assert not before.keys() - now.keys(), ("steps lost", [before[k] for k in before.keys() - now.keys()])
    return [now[k] for k in now.keys() - before.keys()]


def places():
    return len(runtime._groups(frozenset(runtime._visible_uids())))


# --- three random walks of moves, strokes, slider moves and undos (Global Undo on and off), as they were found

def obj(n):
    return bpy.data.objects.get(n)


def pick(n):
    for o in bpy.data.objects:
        o.select_set(o.name == n)
    C.view_layer.objects.active = obj(n)


def add(n, x):
    O.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(x, 0, 0))
    C.object.name = n


def stroke(n, k=1.13):
    for v in list(obj(n).data.vertices)[:12]:
        v.co = v.co * k
    obj(n).data.update()
    obj(n).update_tag()


def move(n):
    obj(n).location.z += 1


def delete(n):
    pick(n)
    O.object.delete()


def dup(n, new):
    pick(n)
    O.object.duplicate(linked=True)
    C.object.name = new
    C.object.location.y += 3


START = [(add, "X", 5), (add, "Y", 8), (stroke, "X"), (stroke, "Y", 0.8)]
ROWS = {6: [(delete, "X"), 2, (move, "X"), "switch", "undo", "undo", (move, "Y"), "redo", 5],
        17: [(dup, "X", "D"), "undo", 4, 3, (dup, "X", "D"), 2, (move, "X"), "undo", "switch", "undo", 4],
        36: ["undo", (move, "X"), 2, (move, "X"), 3, "switch", "undo", "undo", (dup, "X", "D"), 2, "undo", "redo", "undo", "undo"]}


def here(n):
    """The step the slider is at in n's history, and what the scene shows of n"""
    o = obj(n)
    h = runtime.history_of(o) if o is not None else None
    if h is None or not h.cursor:
        return None
    mesh = None if datarec.mesh_owned_elsewhere(o) else [round(x, 3) for v in o.data.vertices for x in v.co]
    return h.entries[h.cursor - 1], ([round(x, 3) for x in o.location], mesh)


def row(acts):
    L.fresh_scene()
    edit, was = C.preferences.edit, (datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0])
    datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = lambda message="": bool(O.ed.undo_push(message=message)), True
    edit.use_global_undo = C.scene.hindsight.use_global = True
    try:
        L.track_all()
        O.ed.undo_push(message="start")
        at = []                                      # (step, what it showed when it was made)
        for a in START + acts:
            n, by_hand = ids(), isinstance(a, tuple)
            if a == "switch":
                edit.use_global_undo = not edit.use_global_undo
            elif by_hand:
                a[0](*a[1:])
                C.view_layer.update()
                O.ed.undo_push(message=a[0].__name__)
                L.tick_like(a[0].__name__)
            elif isinstance(a, int):
                runtime.global_goto(C, a, True)
            else:
                getattr(O.ed, a)()
            look()
            if by_hand:
                new = ids().keys() - n.keys()
                assert new, (a, "is no step")
                if a[0] in (move, stroke):
                    at.append(here(a[1]))
            else:
                assert set(made(n)) <= ({"Undo in Blender"} if isinstance(a, int) else set()), (a, "made", made(n))
        n = ids()
        for g in (*range(places(), 1, -1), *range(2, places() + 1)):
            runtime.global_goto(C, g, True)
            look()
            for now in filter(None, map(here, ("X", "Y", "D"))):
                for e, (loc, mesh) in at:
                    if e is now[0]:
                        assert loc == now[1][0], (g, e.meta.get("label"), "place", loc, now[1][0])
                        assert None in (mesh, now[1][1]) or mesh == now[1][1], (g, e.meta.get("label"), "another shape")
        assert set(made(n)) <= {"Undo in Blender"} and len(made(n)) < 2, made(n)
    finally:
        edit.use_global_undo = True
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = was


def test_row_6():
    row(ROWS[6])


def test_row_17():
    row(ROWS[17])


def test_row_36():
    row(ROWS[36])


# --- in a sculpt or paint mode

def weights(v):
    C.object.vertex_groups[0].add(list(range(20)), v, "REPLACE")
    C.object.data.update()


def painted(v):
    weights(v)
    runtime._STROKE_SEEN.add(runtime.obj_uid(C.object))


def beside(mode, scope, stroke, then):
    """Three strokes, the last without an entry on Blender's undo, and Ctrl+Z: beside every step. then() may make steps."""
    H.fresh()
    prefs.FORCE["record_scope"] = scope
    o = H.make_mesh(500, name="O")
    o.vertex_groups.new(name="G").add(list(range(50)), 0.5, "REPLACE")
    C.view_layer.objects.active = o
    if scope == "EVERYTHING":
        L.track_all()
    look()
    uid = runtime.obj_uid(o)

    def seen():                                      # the timer after a change, waited for
        C.view_layer.update()
        runtime._DIRTY[uid] = 0.0
        look()
    u, wait = RealUndo(), runtime.DEBOUNCE
    runtime.DEBOUNCE = 0
    try:
        O.object.mode_set(mode=mode)
        look()
        O.ed.undo_push(message="mode")
        for i in (1, 2, 3):
            n = ids()
            stroke(i)
            seen()
            assert len(made(n)) == 1, ("stroke", i, made(n))
            if i < 3:
                O.ed.undo_push(message="stroke")
        n = ids()
        O.ed.undo()
        C.view_layer.update()
        look()
        assert not made(n), ("the undo made", made(n))
        then()
        seen()
        return made(n)
    finally:
        runtime.DEBOUNCE = wait
        u.close()


def sculpted(i):
    H.fake_stroke(C.object, i)
    runtime._STROKE_SEEN.add(runtime.obj_uid(C.object))


def test_weights_by_an_operator_are_a_step():
    for scope in ("STROKES", "EVERYTHING"):
        steps = beside("WEIGHT_PAINT", scope, lambda i: painted(i / 10), lambda: weights(0.77))
        assert len(steps) == 1, (scope, steps)


def test_a_filter_is_a_step():
    for scope in ("STROKES", "EVERYTHING"):
        def filt():
            was = [v.co.copy() for v in C.object.data.vertices]
            assert O.sculpt.mesh_filter(type="INFLATE", strength=1.0) == {"FINISHED"}
            assert was != [v.co for v in C.object.data.vertices], "the filter changed nothing"
        steps = beside("SCULPT", scope, sculpted, filt)
        assert len(steps) == 1, (scope, steps)


def test_a_slider_move_in_object_mode_keeps_what_the_undo_showed():
    """Two quick strokes are one step, Ctrl+Z shows the first of them: no step holds it until the slider moves."""
    def quick(i):
        sculpted(i)
        if i == 3:
            O.ed.undo_push(message="first")
            sculpted(4)
            O.ed.undo_push(message="second")

    for scope in ("SCULPT", "EVERYTHING"):
        for mode in ("SCULPT", "OBJECT"):
            def back():
                O.object.mode_set(mode=mode)
                C.view_layer.update()
                look()
                shown, h = H.snapshot(C.object), runtime.history_of(C.object)
                runtime.goto(C, 1)
                runtime.goto(C, len(h.entries))
                H.assert_same(H.snapshot(C.object), shown, f"{scope}, {mode}: what the undo showed")
            steps = beside("SCULPT", scope, quick, back)
            assert steps == ["Undo in Blender"], (scope, mode, steps)


def test_a_save_is_no_step():
    path = os.path.join(tempfile.mkdtemp(), "quiet.blend")
    for scope in ("STROKES", "EVERYTHING"):
        steps = beside("SCULPT", scope, sculpted, lambda: O.wm.save_as_mainfile(filepath=path))
        assert not steps, (scope, steps)


def test_objects_made_by_a_timer():
    """#1028: they have no entry on Blender's undo: one Ctrl+Z takes them all away, and no step says so."""
    for whole in (True, False):
        L.fresh_scene()
        C.scene.hindsight.use_global = whole
        L.track_all()
        look()
        for _ in range(2):
            obj("A").location.x += 1
            L.tick_like("move")
            look()
            O.ed.undo_push(message="move")
        for i in range(3):
            o = bpy.data.objects.new("T%d" % i, bpy.data.meshes.new("T%d" % i))
            C.scene.collection.objects.link(o)
            C.view_layer.update()
            L.tick_like("add")
            look()
            o.location.x = i + 1
            L.tick_like("move")
            look()
        n = ids()
        O.ed.undo()
        datarec._DIRTY.update(dict.fromkeys(datarec.tracked_uids(), 0.0))
        datarec.commit("Change")
        look()
        assert obj("T0") is None and not made(n), (whole, made(n))


for name, fn in list(globals().items()):
    if name.startswith("test_"):
        H.run(fn)
H.finish()
