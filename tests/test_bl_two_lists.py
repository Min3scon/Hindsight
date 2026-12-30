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
from hindsight.bl import morph, prefs, runtime
from hindsight.core import framing

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "two_lists")
TMP = tempfile.mkdtemp(prefix="hindsight_two_lists_")


def open_file(blend):
    H.fresh()
    prefs.FORCE["record_scope"] = "SCULPT"      # with Everything, D46 adds a step on opening
    bpy.ops.wm.open_mainfile(filepath=blend)
    tick()
    bpy.context.scene.hindsight.use_global = True


def tick():
    bpy.context.view_layer.update()
    runtime._tick_once()


def opened(case):
    dst = os.path.join(TMP, f"{case}_{len(os.listdir(TMP))}")
    shutil.copytree(os.path.join(FIX, case), dst)
    with open(os.path.join(dst, "expect.json"), encoding="utf-8") as fh:
        want = json.load(fh)
    open_file(os.path.join(dst, "scene.blend"))
    lost = [x for x in want["steps"] if x not in steps()]
    assert not lost, (case, lost)
    made = [x for x in steps() if x not in want["steps"]]
    assert not made, (case, "made by opening", made)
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
    checked = 0
    for q in [*range(n, -1, -1), *range(n + 1)]:
        runtime.goto(bpy.context, q)
        tick()
        at = runtime.scrub_info(bpy.context)["pos"]
        assert at == max(q, lowest), f"asked for {q}, the slider stands at {at}"
        assert steps() == held, f"at {q}: the slider made or cut a step"
        shown = look()
        assert seen.setdefault(at, shown) == shown, f"at {q}: another shape than on the way there"
        newest = str(max((e.seq for h in runtime.reg().all() for e in h.entries[:h.cursor]), default=0))
        for name, b64 in want["places"].get(newest, {}).items():
            if lowest == 0:
                assert shown.get(name) == base64.b64decode(b64), f"{name} at {q}, after step {newest}"
                checked += 1
    assert lowest or checked >= 2 * len(want["places"]), checked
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


def test_framing_and_morph_find_the_shapes_the_slider_shows():
    _blend, _want = opened("strokes")
    bpy.context.scene.hindsight.use_global = False
    bases, tans = np.eye(3)[None], np.array([[0.5, 0.5]])
    compared = 0
    for name in ("B", "E"):
        ob = bpy.data.objects[name]
        bpy.context.view_layer.objects.active = ob
        uid, h = runtime.obj_uid(ob), runtime.history_of(ob)
        assert any(e.copy for e in h.entries), name
        shown = {}
        for q in range(len(h.entries), -1, -1):
            runtime._goto_history(h, q, True)
            shown[q] = np.frombuffer(points(ob), np.float32)
        for q in shown:
            runtime._goto_history(h, q, True)
            st = runtime.ensure_state(ob)
            for t in shown:
                h.morph_target = t
                morph._TARGETS.clear()
                got = morph._target_positions(h, st, uid)       # what the brush paints; None: it refuses to cross a data step
                assert got is None or np.array_equal(got, shown[t]), f"{name}: Morph from {q} to {t}"
                compared += got is not None and t != q
            h.morph_target = None
            if name == "B":
                continue            # it had another mesh at the start, which framing does not walk to
            reach = np.max([np.linalg.norm((p - shown[q]).reshape(-1, 3), axis=1) for p in shown.values()], axis=0)
            assert np.allclose(framing.history_vertex_reach(h, st, uid), reach, atol=1e-5), f"{name}: reach from {q}"
            here = framing.extents_multi(shown[q], bases, tans)
            past = framing.history_extents_multi(h, st, uid, bases, tans)
            each = np.array([framing.extents_multi(p, bases, tans)[0] for p in shown.values()])
            got = np.array([here[0]] if past is None else [here[0], past[0]])
            for side in (np.max, np.min):
                cols = [4] if side is np.min else [0, 1, 2, 3, 5]
                assert np.allclose(side(got, axis=0)[cols], side(each, axis=0)[cols], atol=1e-5), f"{name}: framing from {q}"
    assert compared, "no Morph target was compared"


if __name__ == "__main__":
    try:
        for t in (test_a_stroke_in_two_lists_moves_the_mesh_once, test_the_list_of_a_deleted_object_stops_nothing,
                  test_a_step_too_big_for_its_guessed_mesh_is_not_played, test_saved_again_the_copies_are_found_again,
                  test_framing_and_morph_find_the_shapes_the_slider_shows):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
