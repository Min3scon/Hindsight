"""#380: after any undo or redo of Blender's that isn't next to the cursor (Undo History crosses several steps), the
cursor is where the scene is, or cursor and state both stay: no later jump writes a wrong shape.

The scene is compared with plain copies this file makes itself, without Hindsight's code.

Run: blender -b --factory-startup --python tests/test_bl_undo_family.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import random
import tempfile

import bpy
import numpy as np

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

C = bpy.context
NAME = "U"
SEEDS = int(os.environ.get("HINDSIGHT_UNDO_SEEDS", 20))
FIRST = int(os.environ.get("HINDSIGHT_UNDO_FIRST", 1))


def ob(name=NAME):
    return bpy.data.objects[name]


def hist(name=NAME):
    return runtime.reg().history_for(idmap.uid_of(ob(name)))


def scene(name=NAME):
    o = ob(name)
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    return np.concatenate([a, np.array([*o.location, *o.rotation_euler, *o.scale], np.float32)])


def tick():
    """The timer's passes between two actions."""
    C.view_layer.update()
    datarec.finish_operation("tick")


def act(kind, i):
    o = ob()
    if kind == "mesh" or (kind == "mixed" and i % 2):
        H.fake_stroke(o, 5 + i, n=700)
    else:
        o.location = (i + 1, 2, 3)
        o.scale = (1, 1, 1 + i)
    o.data.update_tag()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=f"action {i}")
    datarec.finish_operation(f"action {i}")


def start(kind, n=3):
    """n recorded changes; the scene at each position."""
    H.fresh()
    H.make_mesh(1500, name=NAME)
    L.track_all()
    bpy.ops.ed.undo_push(message="start")
    datarec.finish_operation("start")
    seen = [scene()]
    for i in range(n):
        act(kind, i)
        seen.append(scene())
    assert len(hist().entries) == n, len(hist().entries)
    return seen


def walk(seen, what):
    """Every position is what it was there, twice, in an order that goes both ways."""
    n = len(seen) - 1
    for pos in [*range(n, -1, -1), n, 0, n // 2, n]:
        runtime._goto_history(hist(), pos, True)
        err = np.abs(scene() - seen[pos]).max()
        assert np.array_equal(scene(), seen[pos]), f"{what}: position {pos} is wrong by {err}"


def at(seen):
    return [i for i, s in enumerate(seen) if np.array_equal(s, scene())]


def test_undo_history_over_several_steps():
    for kind in ("mesh", "values", "mixed"):
        for ticks in (0, 2):
            seen = start(kind)
            bpy.ops.ed.undo_history(item=1)
            for _ in range(ticks):
                tick()
            assert at(seen), f"{kind}: the undo itself left something else"
            assert hist().cursor in at(seen), f"{kind}: the scene is at {at(seen)}, the cursor at {hist().cursor}"
            assert len(hist().entries) == 3, f"{kind}: an undo recorded or dropped steps"
            walk(seen, f"{kind}, {ticks} ticks")


def test_redo_over_several_steps():
    seen = start("mesh")
    bpy.ops.ed.undo_history(item=1)
    where = at(seen)
    bpy.ops.ed.redo()
    bpy.ops.ed.redo()
    assert at(seen) != where and hist().cursor in at(seen), (at(seen), hist().cursor)
    walk(seen, "redo")


def off(kind):
    """A jump back, a new edit that drops the later steps, then an undo to a dropped step: no position is that."""
    seen = start(kind)
    dropped = seen[3]
    runtime._goto_history(hist(), 1, True)
    act(kind, 7)
    seen = [*seen[:2], scene()]
    assert len(hist().entries) == 2
    for item in range(12):
        try:
            bpy.ops.ed.undo_history(item=item)
        except RuntimeError:
            break
        if np.array_equal(scene(), dropped):
            break
    assert np.array_equal(scene(), dropped), "the dropped state isn't on Blender's undo"
    return seen


def test_an_undo_no_position_fits():
    for kind in ("mesh", "values", "mixed"):
        seen = off(kind)
        left = scene()
        tick()
        tick()
        assert np.array_equal(scene(), left), f"{kind}: Blender's undo was changed"
        assert len(hist().entries) == 2, f"{kind}: the undo was recorded"
        walk(seen, f"{kind}, not placed")


def test_an_edit_after_an_undo_no_position_fits():
    for kind in ("mesh", "values", "mixed"):
        seen = off(kind)
        cur = hist().cursor
        act(kind, 9)
        assert len(hist().entries) == cur + 1, f"{kind}: {len(hist().entries)} steps, the cursor was at {cur}"
        walk([*seen[:cur + 1], scene()], f"{kind}, edit after")


def test_the_global_timeline_writes_a_history_it_does_not_move():
    seen = off("mesh")
    cur = hist().cursor
    datarec.flush_pending()
    vis = runtime._visible_uids()
    runtime.global_goto(C, runtime._gpos(vis, runtime._groups(vis)), True)
    assert np.array_equal(scene(), seen[cur]), "the scene isn't the position the timeline shows"
    walk(seen, "global")


def test_undo_past_a_save():
    seen = start("mixed", 2)
    with tempfile.TemporaryDirectory() as d:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "u.blend"), copy=True)
        act("mixed", 2), seen.append(scene())
        act("mixed", 3), seen.append(scene())
        bpy.ops.ed.undo_history(item=1)
        assert hist().cursor in at(seen), (at(seen), hist().cursor)
        walk(seen, "past a save")


def test_undo_past_a_paused_stretch():
    seen = start("mesh", 2)
    datarec.set_tracked(ob(), False)
    ob().location.x = 50
    H.fake_stroke(ob(), 40, n=700)
    ob().data.update_tag()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="paused")
    paused = scene()
    datarec.set_tracked(ob(), True)
    n = len(hist().entries)
    if n > 2:                                    # "Changes While Not Recorded"
        seen.append(paused)
    act("mesh", 3)
    seen.append(scene())
    bpy.ops.ed.undo_history(item=1)
    tick()
    walk(seen, "past a pause")


def test_undo_after_global_undo_off_and_on():
    edit = C.preferences.edit
    seen = start("mesh")
    try:
        edit.use_global_undo = False
        runtime._goto_history(hist(), 0, True)
        if bpy.ops.ed.undo.poll():
            bpy.ops.ed.undo()
        tick()
        walk(seen, "Global Undo off")
    finally:
        edit.use_global_undo = True


def test_undo_after_new_file():
    start("mesh")
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
    assert not runtime._OFF, "a state of the old file is left"
    seen = start("mesh")
    bpy.ops.ed.undo_history(item=1)
    walk(seen, "after New File")


def test_undo_over_a_jump_whose_steps_were_replaced():
    """Back one step with the slider, a new edit in place of the old step, then Blender's undo twice: over the edit,
    then over the jump, to the old last state. No position is that state now."""
    seen = start("mesh")
    push, datarec.PUSH_IN_BACKGROUND[0] = datarec.push_undo, True
    datarec.push_undo = lambda message="Hindsight jump": bpy.ops.ed.undo_push(message=message) and True
    try:
        runtime._goto_history(hist(), 2, True)
        act("mesh", 7)
        seen[3] = scene()
        bpy.ops.ed.undo()
        tick()
        assert hist().cursor == 2 and at(seen) == [2], (hist().cursor, at(seen))
        bpy.ops.ed.undo()
        tick()
        assert not at(seen) and idmap.uid_of(ob()) in runtime._OFF, (hist().cursor, at(seen), list(runtime._OFF))
        assert len(hist().entries) == 3, "a step was dropped"
        walk(seen, "over a jump whose steps were replaced")
    finally:
        datarec.push_undo = push
        datarec.PUSH_IN_BACKGROUND[0] = False


@contextlib.contextmanager
def jumps_pushed(fingerprints=True):
    """A jump goes on Blender's undo and is noted, as in a window (in background push_undo pushes nothing)."""
    push, datarec.PUSH_IN_BACKGROUND[0] = datarec.push_undo, fingerprints
    datarec.push_undo = lambda message="Hindsight jump": bpy.ops.ed.undo_push(message=message) and True
    try:
        yield
    finally:
        datarec.push_undo = push
        datarec.PUSH_IN_BACKGROUND[0] = False


def test_undo_to_a_value_no_step_holds_any_more():
    """Back over a move with the slider, a stroke in its place, then Blender's undo twice: over the stroke, then over
    the jump, to the moved object. No step holds a location now, so no position is that scene."""
    seen = start("values", 1)
    with jumps_pushed():
        runtime._goto_history(hist(), 0, True)
        act("mesh", 7)
        seen[1] = scene()
        bpy.ops.ed.undo()
        tick()
        assert hist().cursor == 0 and at(seen) == [0], (hist().cursor, at(seen))
        bpy.ops.ed.undo()
        tick()
        assert not at(seen) and idmap.uid_of(ob()) in runtime._OFF, (hist().cursor, at(seen), list(runtime._OFF))
        walk(seen, "a value no step holds")


def test_a_jump_that_reads_the_same_on_both_sides_moves_nothing():
    """A jump noted with the same values on both sides and no mesh fingerprint says nothing about where the scene is:
    an undo of Blender's that changed nothing of ours (another object's edit) must not be taken for its undo."""
    seen = start("mesh")
    runtime._goto_history(hist(), 2, True)
    vals = datarec.recorded_values()
    try:
        datarec.note_jump({hist().uid: [3, 2, 3]}, vals, vals)
        datarec.on_undo("undo")
        assert at(seen) == [2] and hist().cursor == 2, (at(seen), hist().cursor)
        walk(seen, "a jump that reads the same")
    finally:
        datarec._JUMPS.clear()


def session(seed, pushed, n=200):
    """n random edits, jumps and Blender undos on two objects. After each: every object is what it was at the position
    its cursor shows, or no position is what Blender left (runtime._OFF); a jump always lands on the exact state."""
    r, names, done = random.Random(seed), ("U", "V"), []
    H.fresh()
    for k, name in enumerate(names):
        H.make_mesh(300 + 100 * k, name=name)
    L.track_all()
    offs = 0
    # not pushed: push_undo is the real one, which in background pushes and notes nothing (as with Global Undo off)
    with jumps_pushed() if pushed else contextlib.nullcontext():
        bpy.ops.ed.undo_push(message="start")
        datarec.finish_operation("start")
        seen = {name: [scene(name)] for name in names}
        for i in range(n):
            name = r.choice(names)
            h = hist(name)
            what = r.choice(("stroke", "stroke", "move", "undo", "undo", "undo", "redo", "history", "jump", "global"))
            done = [*done[-11:], (i, what, name)]
            if what in ("stroke", "move"):
                cur, o = h.cursor if h else 0, ob(name)
                if what == "stroke":
                    H.fake_stroke(o, seed * 1000 + i, n=60)
                else:
                    o.location.x += 1 + r.random()
                o.data.update_tag()
                C.view_layer.update()
                bpy.ops.ed.undo_push(message=f"action {i}")
                datarec.finish_operation(f"action {i}")
                del seen[name][cur + 1:]
                seen[name].append(scene(name))
                assert hist(name).cursor == cur + 1, f"seed {seed}: the edit isn't step {cur + 1}: {done}"
            elif what == "jump" and h:
                runtime._goto_history(h, r.randrange(len(h.entries) + 1), True)
                assert np.array_equal(scene(name), seen[name][h.cursor]), f"seed {seed}: a wrong shape after a jump: {done}"
            elif what == "global":
                vis = runtime._visible_uids()
                runtime.global_goto(C, r.randrange(runtime._gpos(vis, runtime._groups(vis)) + 1), True)
            else:
                op, kw = {"redo": (bpy.ops.ed.redo, {}), "history": (bpy.ops.ed.undo_history, {"item": r.randrange(1, 12)})}.get(
                    what, (bpy.ops.ed.undo, {}))
                try:
                    op(**kw)
                except RuntimeError:
                    pass                        # nothing to undo or redo
                if any(x not in bpy.data.objects for x in names):
                    bpy.ops.ed.redo()           # before the start: the file without the objects
                tick()
            for x in names:
                h, where = hist(x), [k for k, s in enumerate(seen[x]) if np.array_equal(s, scene(x))]
                cur, length = (h.cursor, len(h.entries)) if h else (0, 0)
                assert length == len(seen[x]) - 1, f"seed {seed}: {x} has {length} steps, not {len(seen[x]) - 1}: {done}"
                if where:
                    assert cur in where, f"seed {seed}: {x} is at {where}, the cursor at {cur}: {done}"
                else:
                    offs += 1
                    assert idmap.uid_of(ob(x)) in runtime._OFF, f"seed {seed}: {x} is at no position: {done}"
        for x in names:
            h = hist(x)
            for pos in [*range(len(seen[x]) - 1, -1, -1), len(seen[x]) - 1] if h else ():
                runtime._goto_history(h, pos, True)
                assert np.array_equal(scene(x), seen[x][pos]), f"seed {seed}: {x}, position {pos} is wrong"
        return offs


def test_random_actions():
    """Goal 3 of #380, with jumps on Blender's undo (as in a window) and without (as with Global Undo off)."""
    bad = []
    for seed in range(FIRST, FIRST + SEEDS):
        try:
            print(f"seed {seed}: {session(seed, bool(seed % 2))} checks where no position fits", flush=True)
        except (AssertionError, KeyError, RuntimeError) as e:
            bad.append(f"{type(e).__name__}: {e}")
            print("SEED FAILED", bad[-1][:900], flush=True)
    assert not bad, f"{len(bad)} of {SEEDS} seeds: {bad[0][:600]}"


for fn in [f for k, f in list(globals().items()) if k.startswith("test_")]:
    H.run(fn)
H.finish()
