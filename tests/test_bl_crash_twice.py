"""#628 with real processes: Blender is killed, once and twice, with every object shown again; with an error in the
scene's own steps; and with an object whose history came from a join."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pickle
import shutil
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import datarec, joinsep, persistence, prefs, runtime
from hindsight.core import globaltl
from hindsight.core.types import SETTINGS
from tests import test_bl_crash_objects as T
from tests.test_bl_crash_waits import by_object, check, end, left


def joined(path):
    """B, with steps of its own, is joined into A after the save: one history."""
    obs = [H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
    for ob in obs:
        T.strokes(ob)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    T.strokes(obs[0], 1)
    bpy.ops.object.select_all(action="DESELECT")
    obs[0].select_set(True), obs[1].select_set(True)
    bpy.context.view_layer.objects.active = obs[0]
    assert joinsep.join_with_history(bpy.context), "not joined: proves nothing"
    T.strokes(obs[0], 1)
    T.leave(path, {"A": H.snapshot(obs[0]), "C": H.snapshot(obs[2])})


def look(path):
    """Where every object is and what shape it has, for whoever opens the file after this Blender is killed."""
    with open(path + ".places", "wb") as fh:
        pickle.dump({n: tuple(bpy.data.objects[n].location) for n in "ABC"}, fh)
    T.leave(path, {n: H.snapshot(bpy.data.objects[n]) for n in "ABC"})


def person(role, path):
    """Three objects, C on A as its parent: strokes and moves, saved in between. "more": the same file after a crash."""
    if role == "more":
        T.opened(path)
    else:
        obs = [H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
        obs[2].parent = obs[0]
        runtime.set_global(bpy.context, "global" in role)
        if "alone" in role:
            for ob in obs:
                datarec.set_tracked(ob, True)
        else:
            datarec.set_file_tracked(True)
        for ob in obs:
            T.strokes(ob)
        bpy.ops.wm.save_as_mainfile(filepath=path)
    for n in "ABC":
        ob = bpy.data.objects[n]
        T.strokes(ob, 1)
        ob.location.y += 2
        T.record("Move")
        T.strokes(ob, 1)
    look(path)


def scene(role, path):
    """Three objects and the scene are recorded; after the save each gets strokes, and D is added: the scene's own step."""
    obs = [H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
    runtime.set_global(bpy.context, "global" in role)
    datarec.set_file_tracked(True)
    for ob in obs:
        T.strokes(ob)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    for ob in obs:
        T.strokes(ob)
    H.make_mesh(300, name="D")
    T.record("Add")
    T.leave(path, {ob.name: H.snapshot(ob) for ob in obs})


def whole(path, why):
    T.shapes(path)
    with open(path + ".places", "rb") as fh:
        for n, at in pickle.load(fh).items():
            assert tuple(bpy.data.objects[n].location) == at, (why, n, tuple(bpy.data.objects[n].location), at)


def test_as_a_person_without_an_error():
    """Killed twice, one after the other; the slider to 0 and back; one more change, saved and opened."""
    for role in ("moves", "moves global", "moves alone"):
        with mock.patch.object(T, "__file__", os.path.abspath(__file__)):
            path = T.crash(role)
            T.opened(path)
            whole(path, role)
            n = T.total()
            path = T.crash("more", path)
        T.opened(path)
        whole(path, (role, "second crash"))
        assert T.total() == n + 9 and n >= 15, (role, n, T.total())
        for name in ("C",) if "global" in role else "ABC":
            bpy.context.view_layer.objects.active = bpy.data.objects[name]
            runtime.goto(bpy.context, 0)
            runtime.goto(bpy.context, end())
        whole(path, (role, "the slider"))
        b = bpy.data.objects["B"]
        T.strokes(b, 1)
        shape = H.snapshot(b)
        bpy.ops.wm.save_mainfile()
        T.opened(path)
        assert T.total() == n + 10, (role, T.total())
        H.assert_same(H.snapshot(bpy.data.objects["B"]), shape, role)
        print("SAY", role, "held", flush=True)


def scene_history():
    return next(h for h in runtime.reg().all() if datarec._is_scene_uid(h.members[0]))


def test_an_error_in_the_scenes_own_steps():
    """The objects are shown; the scene's step waits through two saves and a second crash, and is played once it can be."""
    real = runtime._jump

    def jump(h, pos, *a):
        forward = pos > h.cursor
        done = real(h, pos, *a)
        if forward and datarec._is_scene_uid(h.members[0]):
            raise RuntimeError("planted")
        return done
    with mock.patch.object(T, "__file__", os.path.abspath(__file__)):
        for role in ("scene", "scene global"):
            path = left(role)
            with mock.patch.object(runtime, "_jump", jump):
                T.opened(path)
            T.shapes(path)
            was, h = by_object(), scene_history()
            at = h.cursor
            assert h.future_count() == 1 and "D" not in bpy.data.objects, (role, h, "proves nothing")
            for _ in "12":
                bpy.ops.wm.save_mainfile()
                T.opened(path)
                assert by_object() == was, (role, by_object(), was)
            T.strokes(bpy.data.objects["B"], 1)
            persistence.current_journal().flush()
            with mock.patch.object(persistence, "_left", lambda: None):
                T.opened(path)
            H.make_mesh(300, name="E")
            T.record("Add")
            now = by_object()
            assert all(now[m][:len(seqs)] == seqs for m, seqs in was.items()), (role, now, was)
            h = scene_history()
            # D's step waits, so a step of its own leads back to what was on screen: with E's, or already with B's stroke (global)
            backs = [globaltl.back_number(e) for e in h.entries]
            assert len(h.entries) == at + 3 and [b is not None for b in backs[at:]] == [False, True, False], (role, h, at, backs)
            assert globaltl.cursor_at(h, backs[at + 1], at + 1) == at, (role, h, at, backs)
            for pos, extra in ((at, ""), (at + 1, "D"), (at + 2, ""), (at + 3, "E")):       # forward, each step is played: D is added, it goes, then E
                runtime._goto_history(h, pos, True)
                assert "".join(sorted(o.name for o in bpy.context.scene.objects)) == "ABC" + extra, (role, h, pos, list(bpy.data.objects.keys()))
                print("SAY", role, pos - at, sorted(bpy.data.objects.keys()), flush=True)


def test_a_history_shared_by_a_join():
    with mock.patch.object(T, "__file__", os.path.abspath(__file__)):
        check("joined", "A", ["a", "ax", "bxa", "soa", "zeax"])


if __name__ == "__main__":
    if "child" in sys.argv:
        role, where = sys.argv[sys.argv.index("child") + 1:]
        H.fresh()
        SETTINGS.crash_recovery = "INTERRUPTED"
        prefs.FORCE["record_scope"] = "EVERYTHING"
        (joined(where) if role == "joined" else person(role, where) if role.startswith("mo")
         else scene(role, where) if role.startswith("scene") else T.child(role, where))
    only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""     # in Blender itself these are its own options
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn) and only in name:
                H.run(fn)
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    H.finish()
