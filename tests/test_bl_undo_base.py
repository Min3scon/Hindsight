"""#1018: Blender's undo goes to a place no step beside the slider shows, with the slider at the END. The steps are
differences, so the state held must stay the end's recorded one: every place of the slider then shows what was there when
its step was made. No step goes, the slider alone makes none, and the next change holds what differs."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy
import bmesh

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.t1_real_undo import RealUndo
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, prefs, runtime

C = bpy.context


def cube():
    return bpy.data.objects.get("Cube")


def shown():
    o = cube()
    if o is None:
        return None
    if o.mode == "EDIT":
        o.update_from_editmode()
    return [tuple(round(x, 3) for x in v.co) for v in o.data.vertices], *(tuple(round(x, 3) for x in p) for p in (o.location, o.rotation_euler, o.scale))


def bump(i, by):
    if cube().mode == "EDIT":
        bm = bmesh.from_edit_mesh(cube().data)
        bm.verts.ensure_lookup_table()
        bm.verts[i].co.z += by
        bmesh.update_edit_mesh(cube().data)
    else:
        cube().data.vertices[i].co.z += by
        cube().data.update()


def split():
    bm = bmesh.new()
    bm.from_mesh(cube().data)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    bm.to_mesh(cube().data)
    bm.free()
    cube().data.update()


def move():
    cube().location.x += 1


def turn():
    cube().rotation_euler.z += 0.5


def grow():
    cube().scale.x += 1


def swap():
    me = cube().data.copy()
    me.name = "Other"
    me.vertices[7].co.z += 2
    cube().data = me


def mode(m):
    C.view_layer.objects.active = cube()
    bpy.ops.object.mode_set(mode=m)


def ids():
    return [(h.uid, e.seq, str(e.meta.get("label"))) for h in runtime.reg().histories.values() for e in h.entries]


def go(p):
    runtime.goto(C, p)
    look()


def pos():
    i = runtime.scrub_info(C)
    return i["pos"], i["len"]


def note():
    """What the timer finds after an act"""
    C.view_layer.update()
    if cube().mode == "SCULPT":
        runtime.commit(cube(), full=True)
    datarec.finish_operation("act")
    look()


def play(acts, undos, after=(bump, 0, 0.25), quiet=None):
    """acts: (has it its own entry on Blender's undo, function, arguments). Then Ctrl+Z, the whole slider both ways, one more
    change, the whole slider again"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = True
    u = RealUndo()
    try:
        u.op("add", lambda: T.add_primitive("cube", (0, -5, 0)).run())
        look()
        first = pos()[0]
        at = {first: shown()}
        for entry, fn, *a in acts:
            if entry:
                u.op("act", lambda: fn(*a))
            else:
                fn(*a)
            note()
            at[pos()[0]] = shown()
        made, last = ids(), pos()[1]
        assert last > first and set(at) == set(range(first, last + 1)), ("the acts made no steps", sorted(at), last)
        if quiet is not None:                     # Hindsight's own Ctrl+Z in a sculpt mode: no entry on Blender's undo
            runtime.IN_HANDLER[0] = True
            try:
                runtime.goto(C, first + quiet)
            finally:
                runtime.IN_HANDLER[0] = False
            look()

        def same(when):
            lost = [i for i in made if i not in ids()]
            assert not lost, (when, "lost", lost)

        def walk(when):
            n = pos()[1]
            wrong = []
            for p in (*range(n, first - 1, -1), *range(first, n + 1)):
                go(p)
                assert pos() == (p, n), (when, "the slider made or cut a step", pos(), (p, n))
                if p in at and shown() != at[p]:
                    wrong.append(p)
            same(when)
            assert not wrong, (when, "wrong at", sorted(set(wrong)), "of", n)
        for _ in range(undos):
            bpy.ops.ed.undo()
            C.view_layer.update()
            look()
            same("undo")
        scene = shown()
        go(pos()[1] - 1)
        go(pos()[1])
        walk("after the undo")
        # what the undo brought is a place of the slider too, or the end is as recorded
        extra = pos()[1] - last
        assert extra <= undos, ("more steps than undos", extra)
        go(pos()[1])
        if scene is not None and quiet is None:
            assert shown() == scene, ("what the undo brought is at no place of the slider", extra)
        if after and cube() is not None:
            fn, *a = after
            fn(*a)
            note()
            at[pos()[0]] = shown()
            walk("after the next change")
        return extra
    finally:
        u.close()


def test_a_shape_without_an_entry_of_its_own():
    play([(1, bump, 5, 0.3), (1, bump, 6, 0.3), (0, bump, 6, 0.2)], 1)
    play([(1, bump, 5, 0.3), (1, bump, 6, 0.3), (0, bump, 2, 0.2)], 1)


def test_values_without_an_entry_of_their_own():
    play([(1, move), (0, turn)], 1, (grow,))
    play([(1, move), (1, turn), (0, grow)], 1, (move,))


def test_shape_and_values_without_an_entry_of_their_own():
    play([(1, bump, 5, 0.3), (1, move), (0, bump, 6, 0.2)], 1)
    play([(1, move), (1, bump, 5, 0.3), (0, turn)], 1)


def test_another_number_of_points_without_an_entry_of_its_own():
    play([(1, bump, 5, 0.3), (1, bump, 6, 0.3), (0, split), (0, bump, 6, 0.2)], 1)


def test_in_sculpt_mode():
    play([(1, bump, 4, 0.1), (1, mode, "SCULPT"), (1, bump, 5, 0.3), (1, bump, 6, 0.3), (0, bump, 2, 0.2)], 1)


def test_in_edit_mode():
    play([(1, bump, 4, 0.1), (1, mode, "EDIT"), (1, bump, 5, 0.3), (1, bump, 6, 0.3), (0, mode, "OBJECT"), (0, bump, 2, 0.2)], 1)


def test_after_a_change_of_mesh():
    play([(1, bump, 1, 1), (1, swap), (1, bump, 3, 4), (1, bump, 4, 1), (0, bump, 5, 3)], 1)


def test_the_making_undone_and_two_undos():
    play([(1, bump, 1, 1), (1, bump, 2, 2), (1, bump, 3, 4)], 2, quiet=-1)


def test_an_ordinary_undo_makes_no_step():
    assert play([(1, bump, 5, 0.3), (1, move), (1, bump, 6, 0.3)], 0) == 0
    H.fresh()
    for n in (1, 2, 3):
        L.fresh_scene()
        L.track_all()
        look()
        u = RealUndo()
        try:
            for _ in range(3):
                u.op("move", lambda: T.translate("A", (1, 0, 0)).run())
            before = ids()
            for _ in range(n):
                label, problems = u.move("undo")
                assert not problems, (label, problems)
                look()
            assert ids() == before
        finally:
            u.close()


def test_global_undo_off_reads_every_mesh_at_another_address():
    """The slider forward with Global Undo off, Ctrl+Z, the slider back: the shape of each place stays its own."""
    L.fresh_scene()
    L.track_all()
    C.scene.hindsight.use_global = True
    was = datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0]
    datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = lambda message="": bool(bpy.ops.ed.undo_push(message=message)), True
    ball = lambda: bpy.data.objects["Ball"]
    shape = lambda: [round(x, 3) for v in ball().data.vertices for x in v.co]

    def op(label, fn):
        fn()
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=label)
        L.tick_like(label)

    def add():
        bpy.ops.mesh.primitive_uv_sphere_add()
        C.object.name = "Ball"

    def stroke():
        for v in list(ball().data.vertices)[:40]:
            v.co = v.co * 1.13
        ball().data.update()

    def step_x():
        bpy.data.objects["A"].location.x += 1
    try:
        op("add", add)
        places = [shape()]
        for _ in range(2):
            op("stroke", stroke)
            places.append(shape())
        h = runtime.history_of(ball())
        runtime.global_goto(C, 2, True)
        assert h.cursor == 1 and shape() == places[1], h.cursor
        op("move", step_x)
        op("move", step_x)
        C.preferences.edit.use_global_undo = False
        runtime.global_goto(C, 3, True)
        assert h.cursor == 2 and shape() == places[2], h.cursor
        bpy.ops.ed.undo()
        C.view_layer.update()
        assert shape() == places[h.cursor], f"after Ctrl+Z the slider is at {h.cursor}, the shape is of another place"
        places.append(places[1])        # A was moved while the slider was back: Ball stays as it was on screen, by a step of its own
        for g in (2, 3, 5, 3, 4, 2, 5, 2, 3):
            runtime.global_goto(C, g, True)
            assert shape() == places[h.cursor], f"global place {g}: Ball at {h.cursor} has the shape of another place"
        assert len(h.entries) == 3, len(h.entries)
    finally:
        C.preferences.edit.use_global_undo = True
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = was


for name, fn in list(globals().items()):
    if name.startswith("test_"):
        H.run(fn)
H.finish()
