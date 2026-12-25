import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#569, #765: a file recorded with Record everything in beta 2, which noted no scene's name, no scene setting and no
custom property. Whatever slider goes to whatever place: no scene leaves the file, no step is cut, and what beta 2
didn't note keeps its value. The files are beta 2's own (tests/fixtures/beta2/make_beta2_scenes.py)."""
import itertools
import shutil
import tempfile
import uuid
from unittest import mock

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "beta2")
TMP = tempfile.mkdtemp(prefix="hindsight_beta2_scenes_")
OBJECTS = (["Del", "O"], ["O"], ["New", "O"])       # the first scene's, at beta 2's places


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def look():
    datarec.tick(flush=True)
    bpy.context.view_layer.update()
    datarec.tick(flush=True)


def change(f):
    """One change by the person, at the end of every history: nothing recorded before it goes."""
    was = steps()
    f()
    bpy.context.view_layer.update()
    datarec.finish_operation("mine")
    now = steps()
    assert sum(map(len, now.values())) > sum(map(len, was.values())), "the change isn't recorded"
    assert all(now[u][:len(v)] == v for u, v in was.items()), ("a new change cut steps", was, now)
    return now


def check(two, want, what):
    assert steps() == want, (what, "steps", {u: len(v) for u, v in want.items()}, {u: len(v) for u, v in steps().items()})
    assert [s.name for s in bpy.data.scenes] == (["Scene", "Two"] if two else ["Scene"]), (what, list(bpy.data.scenes))
    made = [e.seq for h in runtime.reg().histories.values() for e in h.entries if "scene" in (e.meta.get("extra") or {})]
    assert not made, (what, "a step says it made or deleted a scene", made)
    sc = bpy.data.scenes["Scene"]
    assert sc.render.resolution_x == 777 and "O" in sc.objects, (what, sc.render.resolution_x, list(sc.objects))
    assert bpy.data.objects["O"]["note"] == 5, (what, dict(bpy.data.objects["O"]))
    if two:
        s2 = bpy.data.scenes["Two"]
        assert list(s2.objects.keys()) == ["T"] and s2.view_settings.exposure == 0.5, (what, list(s2.objects))


def rounds(name, timeline):
    two = name == "two_scenes"
    blend = os.path.join(TMP, f"{name}_{timeline}.blend")
    shutil.copy(os.path.join(FIX, name + ".blend"), blend)
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for r in range(3):
        bpy.ops.wm.open_mainfile(filepath=blend)
        look()
        what = (name, timeline, r)
        bpy.context.scene.hindsight.use_global = timeline == "global"
        sc, o = bpy.data.scenes["Scene"], bpy.data.objects["O"]
        change(lambda: setattr(sc.view_settings, "exposure", 1.0 + r))
        want = change(lambda: setattr(o, "location", (7, 8, r)))
        for who in ("global",) if timeline == "global" else ("Scene", "O"):
            h = None if who == "global" else hist(who)
            n = len(runtime._groups(runtime._visible_uids())) if h is None else len(h.entries)
            for p in [*range(n, -1, -1), *range(n + 1), 0]:
                runtime.global_goto(bpy.context, p) if h is None else runtime._goto_history(h, p, True)
                look()
                check(two, want, (*what, who, p))
                if who == "Scene":
                    assert sorted(bpy.data.scenes["Scene"].objects.keys()) == OBJECTS[min(p, 2)], (*what, who, p)
            bpy.ops.wm.save_mainfile()
            check(two, want, (*what, who, "saved at 0"))
            bpy.ops.wm.open_mainfile(filepath=blend)
            look()
            check(two, want, (*what, who, "opened at 0"))
            h = None if who == "global" else hist(who)
            runtime.global_goto(bpy.context, n) if h is None else runtime._goto_history(h, n, True)
            look()
            check(two, want, (*what, who, "back at the end"))
            assert bpy.data.scenes["Scene"].view_settings.exposure == 1.0 + r, (*what, who)
            assert list(bpy.data.objects["O"].location) == [7, 8, r], (*what, who)
        bpy.ops.wm.save_mainfile()


def hist(name):
    x = bpy.data.scenes.get(name) or bpy.data.objects[name]
    return next(h for h in runtime.reg().histories.values() if idmap.uid_of(x) in h.members)


def test_one_scene_own():
    rounds("one_scene", "own")


def test_one_scene_global():
    rounds("one_scene", "global")


def test_two_scenes_own():
    rounds("two_scenes", "own")


def test_two_scenes_global():
    rounds("two_scenes", "global")


KINDS = {"texts": (), "materials": (), "worlds": (), "node_groups": ("GeometryNodeTree",), "actions": ()}


def unused(name, timeline):
    """Data nothing uses is made, O moves, the resolution changes: the slider at any place cuts none of the steps."""
    for kind, args in KINDS.items():
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        if name:
            bpy.ops.wm.open_mainfile(filepath=shutil.copy(os.path.join(FIX, name + ".blend"), os.path.join(TMP, f"{name}_{timeline}_{kind}.blend")))
        else:
            H.make_mesh(8, name="O")
            for x in (*bpy.data.objects, *bpy.data.scenes):
                datarec.set_tracked(x, True)
            datarec.finish_operation("set up")
        look()
        bpy.context.scene.hindsight.use_global = timeline == "global"
        coll = getattr(bpy.data, kind)
        change(lambda: setattr(coll.new("Mine", *args), "use_fake_user", True))
        change(lambda: setattr(bpy.data.objects["O"], "location", (1, 2, 3)))
        want = change(lambda: setattr(bpy.context.scene.render, "resolution_x", 640))
        h = None if timeline == "global" else hist("Scene")
        n = len(runtime._groups(runtime._visible_uids())) if h is None else len(h.entries)
        for p in (0, n, *range(n, -1, -1), n):
            runtime.global_goto(bpy.context, p) if h is None else runtime._goto_history(h, p, True)
            look()
            what = (name, timeline, kind, p)
            assert steps() == want, (*what, {u: len(v) for u, v in want.items()}, {u: len(v) for u, v in steps().items()})
            if p == n or not name and p == 0:
                assert ("Mine" in coll) == (p == n), what


def test_unused_data_in_a_new_file():
    unused(None, "own")
    unused(None, "global")


def test_unused_data_in_a_beta2_file():
    for name in ("one_scene", "two_scenes"):
        for timeline in ("own", "global"):
            unused(name, timeline)


def test_renamed_scene_in_a_new_file():
    """A scene and a text are made, the scene gets a name behind the first one's: back to where only the scene was made,
    no step is cut (V2 noted all of it: what a place doesn't hold there is no baseline). Whichever scene's id is smaller."""
    for ids in (itertools.count(1), itertools.count(2 ** 31, -1)):
        with mock.patch.object(uuid, "uuid4", lambda: uuid.UUID(int=next(ids) << 96)):
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            H.make_mesh(8, name="O")
            for x in (*bpy.data.objects, *bpy.data.scenes):
                datarec.set_tracked(x, True)
            datarec.finish_operation("set up")
            look()
            bpy.context.scene.hindsight.use_global = True
            change(lambda: bpy.data.scenes.new("N"))
            change(lambda: bpy.data.texts.new("Mine"))
            want = change(lambda: setattr(bpy.data.scenes["N"], "name", "Z"))
            runtime.global_goto(bpy.context, 1)
            look()
            assert steps() == want, (want, steps())
            assert [x.name for x in bpy.data.scenes] == ["N", "Scene"] and not bpy.data.texts, (list(bpy.data.scenes), list(bpy.data.texts))


def test_add_on_data_stays():
    """What an add-on keeps on an object (Blender 5: not among the custom properties), which beta 2 didn't note."""
    bpy.types.Object.addon_value = bpy.props.IntProperty()
    try:
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=shutil.copy(os.path.join(FIX, "one_scene.blend"), os.path.join(TMP, "addon.blend")))
        o = bpy.data.objects["O"]
        o.addon_value = 5
        look()
        want, h = change(lambda: setattr(o, "location", (1, 2, 3))), hist("O")
        for p in (0, len(h.entries), 1, 0):
            runtime._goto_history(h, p, True)
            look()
            assert steps() == want and o.addon_value == 5, (p, steps() == want, o.addon_value)
    finally:
        del bpy.types.Object.addon_value


if __name__ == "__main__":
    try:
        for t in (test_one_scene_own, test_one_scene_global, test_two_scenes_own, test_two_scenes_global,
                  test_unused_data_in_a_new_file, test_unused_data_in_a_beta2_file,
                  test_renamed_scene_in_a_new_file, test_add_on_data_stays):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
