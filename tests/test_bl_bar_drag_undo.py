import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#578: a drag of the timeline bar that takes an added object away and makes it anew goes onto Blender's undo, once, at
its release. Without that entry the next Ctrl+Z ended the real Blender. The drag is the bar's own, the undo is real."""
import shutil
import tempfile

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.test_bl_evening_rest import bar, look
from tests.t1_real_undo import RealUndo
from hindsight.bl import datarec, prefs, runtime

C = bpy.context


def ids():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def played(path, want, wide=True):
    """a cube is added and moved twice, the bar is dragged along path: want entries on Blender's undo, no step made or cut;
    Ctrl+Z puts back what stood before the drag"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = wide
    u = RealUndo()
    try:
        u.op("add cube", lambda: T.add_primitive("cube", (0, -5, 0)).run())
        for z in (1, 2):
            u.op("move cube", lambda: T.translate("Cube", (0, 0, z)).run())
        n, before, stack, scene = runtime.scrub_info(C)["len"], ids(), len(u.stack), L.snap()
        end = n if path[-1] == "end" else path[-1]
        bar([n if p == "end" else p for p in path])
        assert runtime.scrub_info(C)["pos"] == end, "the drag did not land"
        assert len(u.stack) - stack == want, f"{len(u.stack) - stack} entries on Blender's undo, not {want}"
        assert ids() == before, "the drag made or cut a step"
        if want:
            label, problems = u.move("undo")
            assert not problems, f"undo to '{label}': {problems}"
            assert L.snap() == scene and runtime.scrub_info(C)["pos"] == n, "Ctrl+Z did not put back what stood before the drag"
            label, problems = u.move("redo")
            assert not problems and runtime.scrub_info(C)["pos"] == end, f"redo to '{label}': {problems}"
            assert ids() == before, "undo and redo made or cut a step"
    finally:
        u.close()


def test_there_and_back():
    played([0, "end"], 1)


def test_to_the_start():
    played([1, 0], 1)


def test_one_step_back():
    for wide in (True, False):
        played([1], 1, wide)


def test_there_and_back_over_moves_is_no_entry():
    played([2, "end"], 0)


def test_mixed_scene_two_drags_two_undos():
    """an armature, a ball with a material: to the start, to the end, Ctrl+Z twice, Ctrl+Shift+Z twice: the bar stands
    where the scene stands each time, and the move after it cuts nothing the bar doesn't stand in front of"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = True
    u = RealUndo()

    def shape():
        me = C.object.data
        me.vertices[0].co.z += 0.31
        me.update()

    def material():
        mt = bpy.data.materials.new("Rot")
        mt.diffuse_color = (1, 0, 0, 1)
        C.object.data.materials.append(mt)
    try:
        u.op("add armature", lambda: bpy.ops.object.armature_add())
        u.op("move armature", lambda: T.translate("Armature", (0.1, 0.7, 1.3)).run())
        u.op("add ball", lambda: bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16))
        u.op("move ball", lambda: T.translate("Sphere", (1.1, 0, 0)).run())
        u.op("shape", shape)
        u.op("material", material)
        n, before = runtime.scrub_info(C)["len"], ids()
        bar([1, 0])
        bar([1, n])
        for way, want in (("undo", 0), ("undo", n), ("redo", 0), ("redo", n), ("undo", 0), ("undo", n)):
            label, problems = u.move(way)
            at = runtime.scrub_info(C)["pos"]
            print("RESULT", way, "bar", at, "of", n, "want", want, [str(p)[:200] for p in problems])
            assert at == want, f"{way}: the bar stands at {at}, the scene at {want}"
            assert ids() == before, "an undo or redo made or cut a step"
        u.op("move ball again", lambda: T.translate("Sphere", (0, 0, 1)).run())
        now = ids()
        assert all(now[k][:len(v)] == v for k, v in before.items()), "the move after two undos cut a recorded step"
    finally:
        u.close()


def leap(way, n):
    """n of Blender's undos or redos in one, as Edit > Undo History does: its handlers run once"""
    lists = [getattr(bpy.app.handlers, f"{w}_{p}") for w in ("undo", "redo") for p in ("pre", "post")]
    held = [list(x) for x in lists]
    runtime.before_undo()
    for x in lists:
        x.clear()
    try:
        for _ in range(n):
            getattr(bpy.ops.ed, way)()
    finally:
        for x, y in zip(lists, held):
            x.extend(y)
    getattr(runtime, "on_" + way)()


def landed(acts, want):
    """three moves, then acts: a number is a drag of the bar there, "move" a move, (way, n) n of Blender's undos in one. The bar
    stands at want ("end": its end) and the move after it cuts nothing the bar doesn't stand in front of"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = True
    u, x = RealUndo(), iter(range(1, 99))

    def move():
        u.op("move", lambda: T.translate("O", (next(x), 0, 0)).run())
    try:
        for _ in range(3):
            move()
        for a in acts:
            if a == "move":
                move()
            elif isinstance(a, int):
                bar([runtime.scrub_info(C)["pos"], a])
            else:
                before = ids()
                leap(*a)
                assert ids() == before, f"{a} made or cut a step"
        at = runtime.scrub_info(C)
        assert at["pos"] == (at["len"] if want == "end" else want), f"the bar is at {at['pos']} of {at['len']}, not {want}"
        kept = [s for v in ids().values() for s in v][:at["pos"]]
        move()
        assert [s for v in ids().values() for s in v][:-1] == kept, "the move after it cut a step"
    finally:
        u.close()


def test_undo_history_far_beyond_a_jump():
    """the number in the scene tells the jump crossed, not how far beyond it Blender went (#578)"""
    landed([1, "move", ("undo", 2), ("redo", 2)], "end")        # there again: the scene shows the move, not the jump
    landed([1, 3, "move", ("undo", 5)], "end")                  # older than both drags
    landed([("undo", 1), 1, ("undo", 2)], "end")                # Ctrl+Z put it before its end, not a jump
    landed([1, ("undo", 1), ("redo", 1)], 1)                    # certain: it stands where the scene is
    landed([1, 2, ("undo", 1)], 1)


def test_an_undo_nobody_knows_cuts_nothing():
    """the scene comes back to a state no step and no jump left: the bar goes to the end and says so, the next move cuts nothing"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    u = RealUndo()
    try:
        for x in (1, 2, 3):
            u.op("move", lambda: T.translate("O", (x, 0, 0)).run())
        before = ids()
        bar([2, 1])
        C.object.location = (9, 9, 9)           # what the scene holds after the undo is none of its places
        C.view_layer.update()
        told, tell = [], runtime.tell
        runtime.tell = told.append
        try:
            datarec.on_undo("undo")
        finally:
            runtime.tell = tell
        assert told == [getattr(runtime, "UNKNOWN_UNDO_TEXT", None)], f"the sidebar was told {told}"
        assert ids() == before and runtime.scrub_info(C)["pos"] == 3, runtime.scrub_info(C)["pos"]
        u.op("move", lambda: T.translate("O", (0, 1, 0)).run())
        assert all(ids()[k][:len(v)] == v for k, v in before.items()), "a recorded step was cut"
    finally:
        u.close()


def test_scenes_without_the_number():
    """every scene is deleted and a new one made (it has no number, like the ones before the first jump): Ctrl+Z of a move
    there crossed no jump, and one over a jump made there can't tell which: no recorded step is cut by the next move"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    u = RealUndo()

    def replaced():
        old, new = C.scene, bpy.data.scenes.new("New")
        new.collection.objects.link(ob)
        C.window.scene = new
        bpy.data.scenes.remove(old)
        C.view_layer.objects.active = ob
        ob.select_set(True)

    def move(x):
        u.op("move", lambda: T.translate("O", (x, 0, 0)).run())

    def undo_then_move(kept, back):
        u.move("undo")
        at = runtime.scrub_info(C)
        assert at["pos"] == at["len"] - back, at
        move(7)
        assert all(ids()[k][:len(v)] == v for k, v in kept.items()), "a recorded step was cut"
    try:
        for x in (1, 2, 3):
            move(x)
        bar([1])
        bar([2, 3])
        u.op("other scenes", replaced)
        assert datarec._mark() == 0, datarec._mark()
        move(4)
        kept = ids()
        move(5)
        undo_then_move(kept, 1)
        kept = ids()
        bar([2])
        undo_then_move(kept, 0)
    finally:
        u.close()


def test_a_save_holds_no_number():
    """a click, a save: the file has no number; Ctrl+Z after it still finds the click"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    f = os.path.join(tempfile.mkdtemp(), "a.blend")
    u = RealUndo()
    try:
        for x in (1, 2):
            u.op("move", lambda: T.translate("O", (x, 0, 0)).run())
        n = runtime.scrub_info(C)["len"]
        before = ids()
        runtime.goto(C, n - 1)
        mark = datarec._mark()
        assert mark, "the click left no number"
        bpy.ops.wm.save_as_mainfile(filepath=f)
        assert datarec._mark() == mark, "the number did not come back after the save"
        shutil.copy(f, f + "2.blend")         # (Blender reads nothing out of the file that is open)
        with bpy.data.libraries.load(f + "2.blend") as (have, take):
            take.scenes = have.scenes
        read = take.scenes[0]
        stored = read.bl_system_properties_get() if hasattr(read, "bl_system_properties_get") else read
        assert "undo_mark" not in ((stored.get("hindsight") if stored is not None else None) or {}), "the file holds the number"
        bpy.data.scenes.remove(read)
        u.move("undo")
        assert runtime.scrub_info(C)["pos"] == n and ids() == before, runtime.scrub_info(C)["pos"]
    finally:
        u.close()


if __name__ == "__main__":
    for t in (test_undo_history_far_beyond_a_jump, test_a_save_holds_no_number, test_scenes_without_the_number, test_mixed_scene_two_drags_two_undos, test_an_undo_nobody_knows_cuts_nothing, test_there_and_back, test_to_the_start, test_one_step_back, test_there_and_back_over_moves_is_no_entry):
        H.run(t)
    H.finish()
