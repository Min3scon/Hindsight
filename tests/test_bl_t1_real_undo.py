"""Tier 1 with Blender's real undo and redo (bpy.ops.ed.undo / redo), headless.

Every operation is pushed onto Blender's undo stack the way the interface does it (the operator,
Blender's undo push, then Hindsight's timer). After every Ctrl+Z and Ctrl+Shift+Z, Blender's data is
that entry's, every history's cursor is the one that data belongs to, and nothing is recorded.

D42: ids Hindsight gives out after Blender's undo push (added objects, an object switched on, a new
collection, a duplicate's own id) were missing after Blender's undo or redo, cutting the datablocks off
from their histories.

Run: blender -b --factory-startup --python tests/test_bl_t1_real_undo.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy
import bmesh

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.t1_real_undo import RealUndo
from hindsight.core import globaltl
from hindsight.bl import datarec, idmap, movie, runtime
from hindsight.bl import prefs

C = bpy.context
ROWS = ("obj.transforms", "obj.parenting", "obj.constraints", "obj.collections", "obj.addremove", "obj.editsteps")


def setup(track=True):
    L.fresh_scene()
    if track:
        L.track_all()
    else:
        prefs.FORCE["record_scope"] = "EVERYTHING"
    runtime.reg().preserve_modes = False


def glen():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def gpos():
    return globaltl.global_position(runtime.reg(), runtime._visible_uids())


def undo_ok(u, direction):
    label, problems = u.move(direction)
    assert not problems, f"{direction} to '{label}': {problems}"


def test_an_added_object_keeps_its_id():
    setup()
    u = RealUndo()
    try:
        u.op("add cube", lambda: T.add_primitive("cube", (0, -5, 0)).run())
        cu = idmap.uid_of(bpy.data.objects["Cube"])
        u.op("move cube", lambda: T.translate("Cube", (0, 0, 1)).run())
        undo_ok(u, "undo")
        assert bpy.data.objects["Cube"].get(idmap.UID_PROP) == cu, "the cube lost its id"
        u.op("rotate cube", lambda: T.rotate("Cube", 0.6).run())
        h = runtime.reg().history_for(cu)
        assert h is not None and [e.meta.get("label") for e in h.entries] == ["move cube", "Back to the start", "rotate cube"], h
        end = L.snap()
        for at, z in ((1, 1), (2, 0), (3, 0), (2, 0), (1, 1), (3, 0)):
            runtime._goto_history(h, at, True)
            assert round(bpy.data.objects["Cube"].location.z, 4) == z, (at, bpy.data.objects["Cube"].location.z)
        runtime.global_goto(C, 0, True)
        assert "Cube" not in C.scene.objects
        runtime.global_goto(C, glen(), True)
        assert L.snap() == end, "the global timeline gives back the scene as it was"
    finally:
        u.close()


def test_an_object_switched_on_keeps_its_id():
    setup(track=False)
    u = RealUndo()
    try:
        u.op("move B", lambda: T.translate("B", (0, 1, 0)).run())
        T.select("A")
        assert bpy.ops.hindsight.record_everything(on=True) == {"FINISHED"}   # no undo push of its own
        ua = idmap.uid_of(bpy.data.objects["A"])
        u.op("move A", lambda: T.translate("A", (1, 0, 0)).run())
        u.op("move A again", lambda: T.translate("A", (1, 0, 0)).run())
        undo_ok(u, "undo")
        undo_ok(u, "undo")
        a = bpy.data.objects["A"]
        assert a.get(idmap.UID_PROP) == ua and datarec.is_tracked(a), "A lost its id or its recording"
        x = a.location.x
        u.op("rotate A", lambda: T.rotate("A", 0.4).run())
        h = runtime.reg().history_for(ua)
        assert [e.meta.get("label") for e in h.entries] == ["move A", "move A again", "Back to the start", "rotate A"], h
        for at, far in ((0, 0), (1, 1), (2, 2), (3, 0), (4, 0), (3, 0), (1, 1), (4, 0)):
            runtime._goto_history(h, at, True)
            assert abs(bpy.data.objects["A"].location.x - x - far) < 1e-5, (at, bpy.data.objects["A"].location.x)
    finally:
        u.close()


def test_new_collection_and_duplicate_keep_their_ids():
    setup()
    u = RealUndo()
    try:
        u.op("new collection", lambda: T.move_to_collection("Pivot", "NewColl", new=True).run())
        ku = idmap.uid_of(bpy.data.collections["NewColl"])
        u.op("duplicate A", lambda: T.duplicate("A").run())
        du = idmap.uid_of(bpy.data.objects["A.001"])
        u.op("move the copy", lambda: T.translate("A.001", (0, 3, 0)).run())
        for d in ("undo", "undo", "undo", "redo", "redo", "redo"):
            undo_ok(u, d)
        assert bpy.data.collections["NewColl"].get(idmap.UID_PROP) == ku
        assert bpy.data.objects["A.001"].get(idmap.UID_PROP) == du, "the copy got the original's id back"
    finally:
        u.close()


def test_a_jump_made_in_edit_mode_is_undone():
    """D53: a jump on the grid's own history made in Edit Mode, then Blender's real Ctrl+Z and
    Ctrl+Shift+Z: the jump is undone and redone, and Hindsight never reverses Blender's undo."""
    setup()
    put_back = []
    orig = runtime._put_back_after_native_undo
    runtime._put_back_after_native_undo = lambda *a, **k: (put_back.append(a), orig(*a, **k))
    u = RealUndo()
    try:
        u.op("move A", lambda: T.translate("A", (1, 0, 0)).run())

        def tab_in():
            T.select("E")
            bpy.ops.object.mode_set(mode="EDIT")
            runtime.check_mode_transition()
        u.op("Tab", tab_in)
        for o in T.edit_ops("E", 5)[:3]:
            u.op(o.label, o.run)
        h = runtime.history_of(bpy.data.objects["E"])
        runtime.goto(C, h.cursor - 2, final=True)               # E's own slider, in Edit Mode
        assert bpy.data.objects["E"].mode == "EDIT"
        for d in ("undo", "redo", "undo", "undo", "undo"):
            undo_ok(u, d)
        assert not put_back, "Hindsight reversed Blender's undo of its own jump"
    finally:
        runtime._put_back_after_native_undo = orig
        u.close()


def test_real_undo_and_redo_for_every_row():
    """Each row's operations, then Blender's undo six times and redo six times, then a jump on the
    global timeline undone and redone, then two more undos and a new operation."""
    for row, ops in T.sequences().items():
        setup()
        u = RealUndo()
        try:
            for op in ops:
                u.op(op.label, op.run)
            T.select()
            k = min(6, len(ops))
            for d in ["undo"] * k + ["redo"] * k:
                label, problems = u.move(d)
                assert not problems, f"{row}: {d} to '{label}': {problems}"
            g = gpos()
            if g >= 3:
                runtime.global_goto(C, g - 3, True)
                for d in ("undo", "redo", "undo", "undo", "undo"):
                    label, problems = u.move(d)
                    assert not problems, f"{row}, after a jump: {d} to '{label}': {problems}"
            pivot = next(o for o in C.scene.objects if o.type == "EMPTY")
            u.op("move Pivot", lambda: T.translate(pivot.name, (0, 0, 2)).run())
            h = runtime.history_of(pivot)
            assert h is not None and h.cursor == len(h.entries) and                 h.entries[-1].meta.get("label") == "move Pivot", f"{row}: the new operation after undo wasn't recorded"
        finally:
            u.close()


def _frame_undone(acts, undos, want, places):
    """Movie Mode on, the Step value at the end, acts (each pushed the way the interface does it), another frame, then
    Ctrl+Z: the slider and the vertex Edit Mode moves (or x) are where want says, and the next change cuts none of the steps."""
    L.fresh_scene()
    L.track_all()
    bpy.ops.mesh.primitive_cube_add()
    cube = lambda: bpy.data.objects["Filmed"]
    C.object.name = "Filmed"
    sh = C.scene.hindsight
    sh.use_global = True

    def look():
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick(flush=True)
        movie.follow_new_steps()
        runtime._tick_once()


    def do(label, fn):
        fn()
        bpy.ops.ed.undo_push(message=label)
        C.view_layer.update()
        if cube().mode == "EDIT" and label == "Edit":
            runtime.commit_edit(cube(), label)
        if label == "Move":
            L.tick_like(label)
        look()

    def edit():
        bm = bmesh.from_edit_mesh(cube().data)
        bm.verts.ensure_lookup_table()
        bm.verts[0].co.z += 0.5
        bmesh.update_edit_mesh(cube().data)

    def two():
        """two steps of one object before the timer moves the Step value"""
        cube().location.x += 1.0
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Move")
        datarec.finish_operation("Move")
        cube().location.y += 1.0

    def tab():
        bpy.ops.object.mode_set(mode="EDIT" if cube().mode == "OBJECT" else "OBJECT")

    def shape():
        bm = bmesh.from_edit_mesh(cube().data) if cube().mode == "EDIT" else None
        z = next(iter(bm.verts)).co.z if bm else cube().data.vertices[0].co.z
        return round(z, 3), cube().location.x, cube().location.y

    def ids():
        return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}

    look()
    do("Add Cube", lambda: None)
    for _ in range(3):
        do("Move", lambda: setattr(cube().location, "x", cube().location.x + 1.0))
    do("Movie Mode", lambda: (setattr(sh, "movie_mode", True), setattr(sh, "movie_step", glen())))
    do("Change Frame", lambda: C.scene.frame_set(5))
    first = glen()
    for a in acts:
        do(*{"tab": ("Toggle Edit Mode", tab), "edit": ("Edit", edit), "two": ("Move", two)}[a])
    assert (glen() - first, shape()) == (places, want), (acts, glen() - first, shape())
    do("Change Frame", lambda: C.scene.frame_set(30))
    if undos > 1:
        do("Toggle Edit Mode", tab)
    for _ in range(undos):
        bpy.ops.ed.undo()
        look()
    assert (gpos(), glen(), shape()) == (first + places, first + places, want), (acts, first, gpos(), glen(), shape())
    before = ids()
    do("Edit", edit) if cube().mode == "EDIT" else do("Move", lambda: setattr(cube().location, "z", 5.0))
    assert before < ids(), (acts, "a step is gone, or the change made none")
    if cube().mode == "EDIT":
        bpy.ops.object.mode_set(mode="OBJECT")


def test_an_edit_stays_after_the_undo_of_a_frame_in_edit_mode():
    """Edit Mode's undo brings the scene from before the last edit: the slider went one step short, and the next edit cut that step"""
    _frame_undone(("tab", "edit"), 1, (-0.5, 3.0, 0.0), 1)


def test_edits_stay_after_the_undo_of_tab_and_a_frame():
    _frame_undone(("tab", "edit", "edit", "edit"), 2, (0.5, 3.0, 0.0), 3)


def test_two_steps_the_step_value_did_not_reach_stay_after_the_undo_of_a_frame():
    _frame_undone(("two",), 1, (-1.0, 4.0, 1.0), 2)


for fn in (test_an_added_object_keeps_its_id, test_an_object_switched_on_keeps_its_id, test_a_jump_made_in_edit_mode_is_undone,
           test_new_collection_and_duplicate_keep_their_ids, test_real_undo_and_redo_for_every_row,
           test_an_edit_stays_after_the_undo_of_a_frame_in_edit_mode, test_edits_stay_after_the_undo_of_tab_and_a_frame,
           test_two_steps_the_step_value_did_not_reach_stay_after_the_undo_of_a_frame):
    H.run(fn)
H.finish()
