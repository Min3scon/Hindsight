import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Older builds could write one stroke on a shared mesh into the lists of two objects. The files in
tests/fixtures/two_lists were saved by those builds themselves (make_two_lists_files.py). Opened here, every row stays,
the stroke moves the mesh once, and the slider shows at each place what was on screen when the step was made; the camera's
framing and the Morph History brush walk an object's own list and must find the shapes the slider shows there."""
import base64
import json
import shutil
import tempfile

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import camrig, datarec, morph, prefs, runtime
from hindsight.core import framing

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "two_lists")
TMP = tempfile.mkdtemp(prefix="hindsight_two_lists_")


def open_file(blend, scope="SCULPT"):
    H.fresh()
    prefs.FORCE["record_scope"] = scope      # with Everything, D46 adds a step on opening
    bpy.ops.wm.open_mainfile(filepath=blend)
    tick()
    bpy.context.scene.hindsight.use_global = True


def tick():
    bpy.context.view_layer.update()
    runtime._tick_once()


def opened(case, scope="SCULPT"):
    dst = os.path.join(TMP, f"{case}_{len(os.listdir(TMP))}")
    shutil.copytree(os.path.join(FIX, case), dst)
    with open(os.path.join(dst, "expect.json"), encoding="utf-8") as fh:
        want = json.load(fh)
    open_file(os.path.join(dst, "scene.blend"), scope)
    lost = [x for x in want["steps"] if x not in steps()]
    assert not lost, (case, lost)
    made = [x for x in steps() if x not in want["steps"]]
    assert not made or scope == "EVERYTHING", (case, "made by opening", made)      # D46: a 4.2 file in a newer Blender
    return os.path.join(dst, "scene.blend"), want


def steps():
    return sorted([h.uid, e.seq, str(e.target), str(e.kind), str(e.meta.get("label"))] for h in runtime.reg().all() for e in h.entries)


def copies():
    return sorted((h.uid, e.seq) for h in runtime.reg().all() for e in h.entries if e.copy)


def points(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a.tobytes()


def look():
    return {o.name: points(o) for o in bpy.context.scene.objects}


def walk(want, lowest=0):
    """Every place of the Global slider there and back: {place: shapes}. Below `lowest` it does not go."""
    n, seen, held = runtime.scrub_info(bpy.context)["len"], {}, steps()
    checked, first = 0, look()
    for q in [*range(n, -1, -1), *range(n + 1)]:
        runtime.goto(bpy.context, q)
        tick()
        at = runtime.scrub_info(bpy.context)["pos"]
        assert at == max(q, lowest), f"asked for {q}, the slider stands at {at}"
        assert steps() == held, f"at {q}: the slider made or cut a step"
        shown = look()
        assert seen.setdefault(at, shown) == shown, f"at {q}: another shape than on the way there"
        assert set(shown) == set(first), f"at {q}: other objects"      # only sculpting is recorded: the slider brings none back
        # the place by its time: the last step before the oldest one taken back. A deleted object's list stands still
        rows = [(e.seq, i < h.cursor) for h in runtime.reg().all() for i, e in enumerate(h.entries)]
        back = min((s for s, done in rows if not done), default=float("inf"))
        newest = str(max((s for s, _done in rows if s < back), default=0))
        for name, b64 in want["places"].get(newest, {}).items():
            if lowest == 0 and name in first:
                assert shown.get(name) == base64.b64decode(b64), f"{name} at {q}, after step {newest}"
                checked += 1
    assert lowest or checked >= 2 * min(n + 1, len(want["places"])), checked
    return seen


def test_a_stroke_in_two_lists_moves_the_mesh_once():
    _blend, want = opened("strokes")
    assert len(copies()) == 2, copies()
    walk(want)


def test_the_list_of_a_deleted_object_stops_nothing():
    _blend, want = opened("deleted")
    assert copies()
    walk(want)


def test_a_step_too_big_for_its_guessed_mesh_is_not_played():
    _blend, want = opened("guessed")
    walk(want, lowest=1)


def test_saved_again_the_copies_are_found_again():
    blend, want = opened("strokes")
    first, marked = walk(want), copies()
    bpy.ops.wm.save_mainfile(filepath=blend)
    open_file(blend)
    assert steps() == want["steps"] and copies() == marked and marked, (copies(), marked)
    assert walk(want) == first


def walk_duplicate(want, moved):
    """Recording Everything, twice there and back: each object keeps its own name, place and shape, no step comes or goes"""
    n, held, seen = runtime.scrub_info(bpy.context)["len"], steps(), {}
    names, checked = {runtime.obj_uid(o): o.name for o in bpy.context.scene.objects}, set()
    assert sorted(names.values()) == ["B", "C", "E"], names
    for q in [*range(n, -1, -1), *range(n + 1)] * 2:
        runtime.goto(bpy.context, q)
        tick()
        datarec.tick()
        tick()
        assert steps() == held, f"at {q}: the slider made or cut a step"
        now = {runtime.obj_uid(o): (o.name, round(o.location.x, 3), points(o)) for o in bpy.context.scene.objects}
        assert seen.setdefault(q, now) == now, f"at {q}: not as on the way there"
        last = max(x[1] for x in want["steps"])
        done = any(e.seq == last for h in runtime.reg().all() for e in h.entries[:h.cursor])
        right = {"B": 3.0, "E": 0.0, "C": moved if done else 0.0}
        for uid, (name, x, _p) in now.items():
            assert (name, x) == (names[uid], right[names[uid]]), f"at {q}: {names[uid]} is {name} at {x}"
        rows = [(e.seq, i < h.cursor) for h in runtime.reg().all() for i, e in enumerate(h.entries)]
        back = min((s for s, done in rows if not done), default=float("inf"))
        newest = str(max((s for s, _done in rows if s < back), default=0))
        for name, b64 in want["places"].get(newest, {}).items():
            assert look().get(name) == base64.b64decode(b64), f"{name} at {q}, after step {newest}"
            checked.add(newest)
    assert len(checked) >= 3 and len(seen[0]) == 2 and len(seen[n - 1]) == 3, (checked, n)


def test_a_duplicate_keeps_its_own_name_and_place():
    """The older build gave a linked duplicate the original's name and place as its old ones (and the other way round)"""
    for case, moved in (("duplicated", 0.0), ("dup_moved", 0.5)):
        blend, want = opened(case, "EVERYTHING")
        walk_duplicate(want, moved)
        held = steps()
        bpy.ops.wm.save_mainfile(filepath=blend)
        open_file(blend, "EVERYTHING")
        assert steps() == held, case
        walk_duplicate(want, moved)


def recorded_now():
    """Two objects on one mesh, recorded by this build: the strokes of both stand in one list."""
    H.fresh()
    prefs.FORCE["record_scope"] = "SCULPT"
    H.make_mesh(80, name="B", location=(3, 0, 0))
    e = H.make_mesh(30, name="E")
    bpy.context.scene.hindsight.use_global = True
    bpy.data.objects["B"].data = e.data
    for k, name in enumerate("BEBE"):
        stroke(name, k + 3)


def stroke(name, seed):
    ob = bpy.data.objects[name]
    bpy.context.view_layer.objects.active = ob
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed, n=9)
    H.commit(ob)
    H.enter(ob, "OBJECT")
    tick()


def morph_target(ob):
    return morph._target_positions(runtime.history_of(ob), runtime.ensure_state(ob), runtime.obj_uid(ob))


def morph_everywhere():
    """From each place of an object's own slider to each other: what the brush paints is what the slider shows there."""
    bpy.context.scene.hindsight.use_global = False
    for name in ("B", "E"):
        ob = bpy.data.objects[name]
        bpy.context.view_layer.objects.active = ob
        h, shown, compared, wrong = runtime.history_of(ob), {}, 0, []
        for q in range(len(h.entries), -1, -1):
            runtime._goto_history(h, q, True)
            shown[q] = points(ob)
        for q in shown:
            runtime._goto_history(h, q, True)
            for t in shown:
                h.morph_target = t
                for kept in (False, True):          # walked, and the one kept from the last stroke
                    if not kept:
                        morph._TARGETS.clear()
                    got = morph_target(ob)          # None: it refuses to cross a data step
                    if got is not None and got.tobytes() != shown[t]:
                        wrong.append((q, t, kept))
                    compared += got is not None and t != q
            h.morph_target = None
        assert not wrong, f"{name}: Morph (from, to, kept) {wrong}"
        assert compared, f"{name}: no Morph target was compared"
        runtime._goto_history(h, len(h.entries), True)


def framing_everywhere(names):
    """With the Global slider: from each place the camera frames exactly the shapes all places show."""
    bpy.context.scene.hindsight.use_global = True
    bases, tans = np.eye(3)[None], np.array([[0.5, 0.5]])
    n, shown = runtime.scrub_info(bpy.context)["len"], {}
    for q in range(n, -1, -1):
        runtime.goto(bpy.context, q)
        shown[q] = {k: np.frombuffer(v, np.float32) for k, v in look().items()}
    for q in shown:
        runtime.goto(bpy.context, q)
        for name in names:
            ob = bpy.data.objects[name]
            uid, h, st = runtime.obj_uid(ob), runtime.history_of(ob), runtime.ensure_state(ob)
            each = [s[name] for s in shown.values()]
            _key, kin = runtime.framed_lists(h, st)
            reach = np.max([np.linalg.norm((p - shown[q][name]).reshape(-1, 3), axis=1) for p in each], axis=0)
            assert np.allclose(framing.history_vertex_reach(h, st, uid, kin), reach, atol=1e-5), f"{name}: reach from {q}"
            all_of = np.array([framing.extents_multi(p, bases, tans)[0] for p in each])
            want = all_of.max(axis=0)
            want[4] = all_of[:, 4].min()
            camrig._PAST.clear()
            assert np.allclose(camrig._history_extents(ob, uid, bases, tans)[0], want, atol=1e-5), f"{name}: framing from {q}"


def test_morph_finds_the_shapes_the_slider_shows():
    opened("strokes")
    assert copies()
    morph_everywhere()


def test_morph_on_a_shared_mesh_recorded_now():
    recorded_now()
    morph_everywhere()


def test_framing_finds_the_shapes_the_slider_shows():
    opened("strokes")
    framing_everywhere(["E"])       # B had another mesh at the start, which framing does not walk to


def test_framing_on_a_shared_mesh_recorded_now():
    recorded_now()
    framing_everywhere(["B", "E"])


def test_a_stroke_of_the_other_object_renews_the_target():
    opened("strokes")
    for name, other in (("E", "B"), ("B", "E")):
        ob = bpy.data.objects[name]
        h = runtime.history_of(ob)
        assert h is not runtime.history_of(bpy.data.objects[other])
        h.morph_target, n = len(h.entries), len(h.entries)
        assert morph_target(ob).tobytes() == points(ob)
        before = points(ob)
        stroke(other, 41)
        assert points(ob) != before and len(h.entries) == n, name
        assert morph_target(ob).tobytes() == points(ob), f"{name}: the target from before the stroke on {other}"
        h.morph_target = None


if __name__ == "__main__":
    try:
        for t in (test_a_stroke_in_two_lists_moves_the_mesh_once, test_the_list_of_a_deleted_object_stops_nothing,
                  test_a_duplicate_keeps_its_own_name_and_place,
                  test_a_step_too_big_for_its_guessed_mesh_is_not_played, test_saved_again_the_copies_are_found_again,
                  test_morph_finds_the_shapes_the_slider_shows, test_morph_on_a_shared_mesh_recorded_now,
                  test_framing_finds_the_shapes_the_slider_shows, test_framing_on_a_shared_mesh_recorded_now,
                  test_a_stroke_of_the_other_object_renews_the_target):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
