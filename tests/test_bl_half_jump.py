import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A jump that fails anywhere leaves everything as before it: an error is thrown at every line that a global jump over
three objects runs (the first and the last time it runs), and meshes, modes, cursors, kept states and the timeline are
compared, and so are the view and all that our modules keep; the user is told once; and the next edit is recorded rightly."""
import collections
import hashlib

import bmesh
import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import guard, log, meshio, runtime

FILES = {"runtime.py", "meshio.py", "datarec.py", "history.py", "globaltl.py"}


# What our modules keep and what may differ after a jump that went back, with the reason. All else is compared.
MAY_DIFFER = {
    "log": "the error was told", "guard": "what failed", "whole": "the frame itself", "persistence": "the files",
    "runtime._GEN": "counts depsgraph updates", "runtime._SHARED_STR": "only grows", "runtime._PACKING": "threads",
    "runtime._SCRUB": "look-up", "runtime._GROUPS": "look-up", "runtime._UID_CACHE": "look-up",
    "runtime._HIST_BYTES": "look-up", "runtime._PUSHED": "the open jump's", "idmap._cache": "look-up",
    "idmap._owner": "look-up", "idmap._IDX": "look-up", "idmap._FCACHE": "look-up", "idmap._LOOKUPS": "a count for tests",
    "meshio._bufs": "scratch memory",
}


class Thrown(Exception):
    pass


def _plain(v, deep=0):
    """v as something that can be compared later, without keeping it."""
    if isinstance(v, np.ndarray):
        return v.shape, hashlib.sha1(v.tobytes()).hexdigest()
    if isinstance(v, (str, bytes, int, float, type(None))):
        return v
    if deep > 8:
        return "..."
    if isinstance(v, dict):
        return "{}", sorted(((repr(k), _plain(x, deep + 1)) for k, x in v.items()), key=lambda t: t[0])
    if isinstance(v, (set, frozenset)):
        return "set", sorted(map(repr, v))
    if isinstance(v, (list, tuple, collections.deque)):
        return "[]", [_plain(x, deep + 1) for x in v]
    if type(v).__name__ in ("MeshState", "History", "Registry", "Snapshot"):
        names = getattr(v, "__dict__", None) or [n for c in type(v).__mro__ for n in getattr(c, "__slots__", ())]
        # _shared: which arrays are copied at the next write; was: a jump's own; _topo: a look-up
        return type(v).__name__, [(n, _plain(getattr(v, n, None), deep + 1)) for n in sorted(names)
                                  if n not in ("_shared", "was", "_topo", "entries")]
    return type(v).__name__


def _ours() -> dict:
    """Everything our modules keep, and the view."""
    out = {}
    for name, m in list(sys.modules.items()):
        short = name.rpartition(".")[2]
        if not name.startswith("hindsight.") or short in MAY_DIFFER:
            continue
        for k, v in list(vars(m).items()):
            if k.startswith("__") or f"{short}.{k}" in MAY_DIFFER or callable(v) or type(v).__name__ == "module":
                continue
            out[f"{short}.{k}"] = _plain(v)
    vl = bpy.context.view_layer
    out["view"] = (vl.objects.active.name if vl.objects.active else None,
                   [(o.name, o.mode, o.select_get(), o.data.name if o.data else None) for o in vl.objects],
                   sorted(m.name for m in bpy.data.meshes), bpy.context.scene.frame_current)
    return out


def _scene():
    H.fresh()
    guard.reset()       # what an error of the test before switched off
    runtime._SUSPEND[0] = 0
    obs = [H.make_mesh(60, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
    bpy.context.scene.hindsight.use_global = True
    for i, ob in enumerate(obs):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, i)
        H.commit(ob)
        bpy.ops.object.mode_set(mode="OBJECT")
    bm = bmesh.new()                    # B: another topology
    bm.from_mesh(obs[1].data)
    bm.faces.ensure_lookup_table()
    bm.faces.remove(bm.faces[0])
    bm.to_mesh(obs[1].data)
    bm.free()
    assert H.commit(obs[1]) is not None
    H.enter(obs[2], "SCULPT")
    H.fake_stroke(obs[2], 9)
    H.commit(obs[2])
    return obs


def _look(obs) -> dict:
    out = {"timeline": runtime.scrub_info(bpy.context), "paused": runtime._SUSPEND[0]}
    for ob in obs:
        snap, uid = meshio.read_snapshot(ob.data, ob=ob, extras=True), runtime.obj_uid(ob)
        out[ob.name, "mode"] = ob.mode
        out[ob.name, "cursor"] = runtime.reg().history_for(uid).cursor
        out[ob.name, "counts"] = dict(snap.counts)
        for k, a in snap.arrays.items():
            out[ob.name, "mesh", k] = a.tobytes()
        st = runtime._STATES.get(uid)       # None: it's read again from the mesh
        if st is not None:
            out[ob.name, "state"] = all(np.array_equal(st.arrays[k], a) for k, a in snap.arrays.items() if k in st.arrays)
    return out


def _jump(pos, at=None, final=True):
    """runtime.goto(pos). at (file, line, n): throw the nth time that line runs. Returns {(file, line): times run}."""
    seen = {}

    def tracer(frame, event, _arg):
        name = os.path.basename(frame.f_code.co_filename)
        if name not in FILES or frame.f_code.co_name == "_jump_failed":
            return None
        if event == "line":
            k = name, frame.f_lineno
            seen[k] = seen.get(k, 0) + 1
            if at is not None and k == at[:2] and seen[k] == at[2]:
                sys.settrace(None)
                raise Thrown(f"{name}:{frame.f_lineno}")
        return tracer
    sys.settrace(tracer)
    try:
        runtime.goto(bpy.context, pos, final)
    except Thrown:
        pass                        # before the jump itself began: the caller's error
    finally:
        sys.settrace(None)
    return seen


def test_error_at_every_line_of_a_jump_over_three_objects():
    obs = _scene()
    end = runtime.scrub_info(bpy.context)["pos"]
    before = _look(obs)
    seen = _jump(0)
    done = _look(obs)
    assert done["timeline"]["pos"] == 0 and end >= 5, (done["timeline"], end)
    runtime.goto(bpy.context, end)
    tries = [(f, ln, n) for (f, ln), times in sorted(seen.items()) for n in {1, times}]
    told, warn, bad, failed, kinds = [], log.warn, [], 0, collections.Counter()
    log.warn = lambda text: told.append(text)
    try:
        for at in tries:
            told.clear()
            ours = _ours()
            _jump(0, at)
            then = _ours()
            now = _look(obs)
            stopped = any("jump" in t for t in told)
            failed += stopped
            d = [k for k in now if now[k] != (before if stopped else done).get(k)]
            # nothing thrown out of the jump (an error it is allowed to meet) or before it began: all old or all new
            if not stopped and d:
                kinds.update(f"not as done: {k}" for k in d)
                d = [k for k in now if now[k] != before.get(k)]
            if stopped:
                d += [k for k in ours if ours[k] != then.get(k)]
            if d or len(told) > 1:
                kinds.update(str(k) for k in d or ["told twice"])
                bad.append((at, stopped, d[:4], told[:2]))
            if d or not stopped:
                runtime.goto(bpy.context, end)
                if [k for k in before if _look(obs).get(k) != before[k]]:
                    obs = _scene()
                    before = _look(obs)
    finally:
        log.warn = warn
    print(f"  {len(tries)} errors, {failed} stopped the jump, {len(bad)} left a half one; first {bad[:3]}")
    assert not bad, f"{len(bad)} of {len(tries)} left a half one: {dict(kinds.most_common(25))} "\
        f"{[(a, s, d[:2]) for a, s, d, _t in bad[:40]]}"
    assert failed > 50, "the errors weren't thrown"


def test_the_next_edit_after_a_failed_jump_is_recorded_rightly():
    obs = _scene()
    before = _look(obs)
    lines = [k for k in _jump(0) if k[0] == "meshio.py"]
    runtime.goto(bpy.context, before["timeline"]["pos"])
    _jump(0, (*lines[-1], 1))
    a = H.snapshot(obs[2])
    n = runtime.scrub_info(bpy.context)["len"]
    H.fake_stroke(obs[2], 21)
    H.commit(obs[2])
    b = H.snapshot(obs[2])
    info = runtime.scrub_info(bpy.context)
    assert info["len"] == n + 1, info
    runtime.goto(bpy.context, info["pos"] - 1)
    H.assert_same(H.snapshot(obs[2]), a, "undone")
    runtime.goto(bpy.context, info["pos"])
    H.assert_same(H.snapshot(obs[2]), b, "redone")


def test_the_mode_of_an_object_that_is_not_active():
    obs = _scene()
    vl = bpy.context.view_layer
    obs[0].select_set(False)        # or it goes into Edit Mode with B here already
    H.enter(obs[1], "EDIT")
    obs[0].select_set(True)
    vl.objects.active = obs[0]
    for mode in ("OBJECT", "EDIT", "OBJECT"):
        runtime._set_mode(obs[1], mode)
        got = obs[1].mode, obs[0].mode, vl.objects.active.name
        assert got == (mode, "OBJECT", "A"), (mode, got)


def _edit_two_of_three():
    """A and B in Edit Mode together, C in Object Mode and only selected."""
    obs = _scene()
    H.enter(obs[2], "OBJECT")
    bpy.context.scene.hindsight.preserve_modes = False      # or the jump goes to the object of its step
    vl = bpy.context.view_layer
    obs[2].select_set(False)
    for o in obs[:2]:
        o.select_set(True)
    vl.objects.active = obs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    obs[2].select_set(True)
    return obs


def _modes(obs):
    return [(o.mode, o.select_get()) for o in obs], bpy.context.view_layer.objects.active.name


def test_only_those_that_were_in_edit_mode_go_back_in():
    obs = _edit_two_of_three()
    was = _modes(obs)
    assert was == ([("EDIT", True), ("EDIT", True), ("OBJECT", True)], "A"), was
    for ob in obs[:2]:
        runtime._set_mode(ob, "OBJECT")
        assert [o.mode for o in obs] == ["OBJECT"] * 3
        runtime._set_mode(ob, "EDIT")
        assert _modes(obs) == was, (ob.name, _modes(obs))
    runtime._commit_edits()
    assert _modes(obs) == was, ("commit", _modes(obs))
    back = runtime._view()
    bpy.ops.object.mode_set(mode="OBJECT")
    obs[1].select_set(False)
    back()
    assert _modes(obs) == was, ("view", _modes(obs))


def test_a_jump_puts_only_those_back_into_edit_mode():
    obs = _edit_two_of_three()
    was, pos = _modes(obs), runtime.scrub_info(bpy.context)["pos"]
    runtime.goto(bpy.context, pos - 1)
    assert runtime.scrub_info(bpy.context)["pos"] == pos - 1
    assert _modes(obs) == was, _modes(obs)


def test_a_jump_over_an_object_in_edit_mode_that_is_not_active():
    obs = _scene()
    before = _look(obs)
    _jump(0)
    done = _look(obs)
    runtime.goto(bpy.context, before["timeline"]["pos"])
    H.enter(obs[1], "EDIT")
    bpy.context.view_layer.objects.active = obs[0]
    runtime.goto(bpy.context, 0)
    assert runtime.scrub_info(bpy.context)["pos"] == 0
    for ob in obs:
        if ob.mode != "OBJECT":
            bpy.context.view_layer.objects.active = ob
            bpy.ops.object.mode_set(mode="OBJECT")
    now = _look(obs)
    d = [k for k in now if "mesh" in k and now[k] != done.get(k)]
    assert not d, d[:6]


def test_what_always_fails_after_a_mesh_write_stops_one_jump_only():
    obs = _scene()
    before = _look(obs)

    def boom(_ob):
        raise Thrown("always")
    real, warn, told = runtime.adapters.after_mesh_write, log.warn, []
    runtime.adapters.after_mesh_write, log.warn = boom, told.append
    try:
        runtime.goto(bpy.context, 0)
        now = _look(obs)
        d = [k for k in now if now[k] != before[k]]
        assert not d and len(told) == 1, (d[:6], told)
        runtime.goto(bpy.context, 0)
        assert runtime.scrub_info(bpy.context)["pos"] == 0 and len(told) == 1, told
    finally:
        runtime.adapters.after_mesh_write, log.warn = real, warn
        guard.reset()


def _shapes(obs) -> dict:
    look = _look(obs)
    assert all(v for k, v in look.items() if k[1] == "state"), "a kept state isn't what the mesh is"
    return {k: v for k, v in look.items() if k[1] != "state"}


def test_a_drag_that_fails_goes_back_to_where_it_began():
    obs = _scene()
    end = runtime.scrub_info(bpy.context)["pos"]
    before = _shapes(obs)
    real, views = runtime._view, []
    runtime._view = lambda: views.append(1) or real()
    try:
        def two_events():
            runtime.goto(bpy.context, end - 1, final=False)
            runtime.goto(bpy.context, end - 2, final=False)
        two_events()
        assert len(views) == 1, "the second event of a drag kept everything again"
        middle = _shapes(obs)
        lines = sorted(_jump(end - 3, final=False))
        runtime.goto(bpy.context, end, final=True)
        assert _shapes(obs) == before
        began = 0
        for name, line in lines[::5]:
            two_events()
            _jump(end - 3, (name, line, 1), final=False)
            now = _shapes(obs)
            assert now in (before, middle), f"half a drag after an error at {name}:{line}"    # middle: before its frame
            began += now == before
            runtime.goto(bpy.context, end, final=True)
            assert _shapes(obs) == before, f"the way to the end after an error at {name}:{line}"
        assert began > len(lines) // 10, began
    finally:
        runtime._view = real


def test_a_step_recorded_between_two_events_stays():
    obs = _scene()
    end = runtime.scrub_info(bpy.context)["pos"]
    runtime.goto(bpy.context, end - 1, final=False)
    H.fake_stroke(obs[2], 21)
    assert H.commit(obs[2]) is not None
    before = _shapes(obs)
    real = runtime._keep_position

    def fails(*_a):
        raise Thrown("in the jump")
    runtime._keep_position = fails
    try:
        runtime.goto(bpy.context, end - 2, final=False)
    finally:
        runtime._keep_position = real
    assert _shapes(obs) == before


if __name__ == "__main__":
    for t in (test_error_at_every_line_of_a_jump_over_three_objects,
              test_the_next_edit_after_a_failed_jump_is_recorded_rightly,
              test_the_mode_of_an_object_that_is_not_active,
              test_only_those_that_were_in_edit_mode_go_back_in,
              test_a_jump_puts_only_those_back_into_edit_mode,
              test_a_jump_over_an_object_in_edit_mode_that_is_not_active,
              test_what_always_fails_after_a_mesh_write_stops_one_jump_only,
              test_a_drag_that_fails_goes_back_to_where_it_began, test_a_step_recorded_between_two_events_stays):
        H.run(t)
    H.finish()
