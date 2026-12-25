"""After Ctrl+Z an object can hold a mesh that no step has any more (its steps were cut). The strokes that follow are
recorded all the same, recording stays on, and no step goes (#500)"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy

import tests.harness as H
from hindsight.bl import datarec, guard, runtime
from hindsight.core.history import History, WrongBase
from tests.test_bl_position_cases import Desk, _id

C = bpy.context
NAME = "Ball"


def did(d, what):
    bpy.ops.ed.undo_push(message=what)
    C.view_layer.update()
    datarec.finish_operation(what)
    runtime._tick_once()
    d.learn()


def another(d, n):
    t = H.make_mesh(n, "T")
    me = t.data
    bpy.data.objects.remove(t)
    ob = C.view_layer.objects.active = bpy.data.objects[NAME]
    ob.data = me
    did(d, "Change Mesh")


def edited(d):
    H.enter(bpy.data.objects[NAME], "EDIT")
    did(d, "Edit Mode")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide()
    H.enter(bpy.data.objects[NAME], "OBJECT")
    did(d, "Object Mode")


def driver(d):
    bpy.data.objects[NAME].driver_add("location", 0).driver.expression = "0.5+1"
    did(d, "Driver")


def modifier(d):
    bpy.data.objects[NAME].modifiers.new("D", "DISPLACE")
    did(d, "Modifier")


def stroke(d, seed):
    """One more step at the end, none gone, and what is on screen is its"""
    ob, h = bpy.data.objects[NAME], d.hist(NAME)
    C.view_layer.objects.active = ob
    was = [e.seq for e in h.entries][:h.cursor]             # (a step undone just before gives way, as ever)
    H.enter(ob, "SCULPT")
    did(d, "Mode")
    H.fake_stroke(ob, seed)
    look = d.look(NAME)
    did(d, "Stroke")
    H.enter(ob, "OBJECT")
    did(d, "Mode")
    now = [e.seq for e in h.entries]
    assert not guard.failed(), f"recording is off: {guard.failed()}"
    assert [s for s in was if s not in now] == [], f"steps gone: {was}, now {now}"
    assert now[-1] > max(was, default=0) and h.cursor == len(now), f"stroke {seed} not recorded: {was}, now {h.cursor} of {now}"
    assert d.look(NAME) == look, "the stroke isn't on screen any more"


def chain(everywhere, third=lambda d: another(d, 100), after=driver, keys="zz", steps=256):
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    prefs = C.preferences.edit
    old, prefs.undo_steps = prefs.undo_steps, steps
    try:
        another(d, 70)
        stroke(d, 1)
        third(d)
        (runtime.global_goto if everywhere else runtime.goto)(C, 1, True)
        runtime._tick_once()
        after(d)
        for k in keys:
            op = bpy.ops.ed.undo if k == "z" else bpy.ops.ed.redo
            if op.poll():
                op()
            C.view_layer.update()
            runtime._tick_once()
            datarec.tick()
        stroke(d, 2)
        stroke(d, 3)
        h = d.hist(NAME)
        n, end = len(h.entries), d.look(NAME)
        for p in (*range(n - 1, -1, -1), *range(1, n + 1)):
            runtime.goto(C, p, True)
            assert h.cursor == p, f"slider at {p} of {n} is refused, it stays at {h.cursor}"      # no step is shut off
            ob = bpy.data.objects[NAME]
            assert datarec._MESH_OWNER.get(ob.data.as_pointer()) == runtime.obj_uid(ob), f"slider at {p} of {n}: nobody owns the mesh it put there"
            seen = d.truth.get((NAME, _id(h, h.cursor)))
            assert seen is None or d.look(NAME) == seen, f"slider at {h.cursor} of {n}: not what it looked like"
        assert h.cursor == n and d.look(NAME) == end, f"the end isn't reached: {h.cursor} of {n}"
    finally:
        prefs.undo_steps = old
        d.close()


def later_steps_that_cannot_be_crossed(in_sculpt):
    """Recording goes on: the stroke is a step on what the object has, and it is said that the steps before are shut off"""
    d = Desk(("Cube", NAME), everywhere=False)
    try:
        bpy.data.objects["Cube"].location.x = 1
        did(d, "Move")
        another(d, 70)
        stroke(d, 1)
        h = d.hist(NAME)
        ob = bpy.data.objects[NAME]
        if in_sculpt:
            H.enter(ob, "SCULPT")
            did(d, "Mode")
        runtime.goto(C, 1, True)
        h.off[runtime.obj_uid(bpy.data.objects[NAME])] = {}         # as after an undo to what no step has
        ends, goto = [d.look(NAME)], History.goto

        def halfway(self, pos, states, **kw):                       # it breaks off with the states played, the cursor not moved
            was = self.cursor
            goto(self, pos, states, **kw)
            self.cursor = was
            raise WrongBase("made up")
        with mock.patch.object(History, "goto", halfway), mock.patch.object(runtime, "tell") as tell:
            if in_sculpt:                       # the timer finds it, before anything asks for a change of the object
                H.fake_stroke(ob, 2)
                bpy.ops.ed.undo_push(message="Stroke")
                C.view_layer.update()
                runtime._tick_once()
                H.enter(ob, "OBJECT")
                did(d, "Mode")
            else:
                stroke(d, 2)
        assert tell.called and "can't go back" in tell.call_args_list[0].args[0], tell.call_args_list
        walls = {x.uid: sum(runtime.is_wall(e._bc[0]) for e in x.entries) for x in runtime.reg().all()}
        assert len(walls) > 1 and walls.pop(h.uid) == 1 and not any(walls.values()), f"the wall isn't in the ball's history alone: {walls}"
        ends.append(d.look(NAME))               # the stroke is measured from what was on screen, the next from it
        for seed in (3, 4):
            stroke(d, seed)
            ends.append(d.look(NAME))
        n = len(h.entries)
        after = n - 1 - [runtime.is_wall(e._bc[0]) for e in h.entries].index(True)
        assert after == 3, f"three strokes after the wall are {after} steps: {[h.step(i).label for i in range(n)]}"
        for p, look in ((n - 1, ends[2]), (n - 2, ends[1]), (n - 3, ends[0]), (n - 2, ends[1]), (n, ends[3])):
            runtime.goto(C, p, True)
            assert h.cursor == p and d.look(NAME) == look, f"slider at {h.cursor} of {n}, asked {p}: not what it looked like"
    finally:
        d.close()


def test_later_steps_that_cannot_be_crossed():
    later_steps_that_cannot_be_crossed(False)


def test_later_steps_that_cannot_be_crossed_in_sculpt_mode():
    later_steps_that_cannot_be_crossed(True)


def test_undone_with_everything_off():
    """Record everything is off: Ctrl+Z over a change of mesh takes the history to the mesh that is back, and the next
    stroke is one step there"""
    d = Desk((NAME, "Cube"), everywhere=False)
    try:
        another(d, 70)
        stroke(d, 1)
        another(d, 100)
        datarec.set_file_tracked(False)
        stroke(d, 2)
        h = d.hist(NAME)
        for _ in range(4):
            bpy.ops.ed.undo()
            C.view_layer.update()
            runtime._tick_once()
            datarec.tick()
        at, n = h.cursor, len(h.entries)
        assert d.truth.get((NAME, _id(h, at))) == d.look(NAME), f"after Ctrl+Z the history is at {at} of {n}, that isn't on screen"
        stroke(d, 3)
        assert len(h.entries) == at + 1, f"one stroke at {at} of {n} made it {len(h.entries)} steps: {[h.step(i).label for i in range(n)]}"
        for p in (*range(at, -1, -1), *range(1, at + 2)):
            runtime.goto(C, p, True)
            seen = d.truth.get((NAME, _id(h, h.cursor)))
            assert h.cursor == p and (seen is None or d.look(NAME) == seen), f"slider at {h.cursor}, asked {p}: not what it looked like"
    finally:
        d.close()


for _w, _e in (("own", False), ("global", True)):
    for _n, _kw in {"two": {}, "one": {"keys": "z"}, "three": {"keys": "zzz"}, "redo_between": {"keys": "zyzz"},
                    "edit_mode": {"third": edited}, "modifier": {"after": modifier},
                    "steps_32": {"steps": 32}, "steps_4": {"steps": 4}}.items():
        globals()[f"test_{_n}_{_w}"] = lambda e=_e, kw=_kw: chain(e, **kw)


def test_ctrl_z_in_object_mode_goes_on_after_our_own():
    """Global: Ctrl+Z past the making of the object ends in Object Mode, where the next one was Blender's: it took the
    entry of that jump back, so every second Ctrl+Z went forward (#500)"""
    from types import SimpleNamespace
    from hindsight.bl import ops_core
    H.fresh()
    from hindsight.bl import prefs
    prefs.FORCE["record_scope"] = "EVERYTHING"      # H.fresh of the next test sets it back
    ob = H.make_mesh(n_verts_approx=100, name=NAME)
    C.view_layer.objects.active = ob
    runtime._tick_once(), datarec.tick()
    for x in (1, 2, 3):
        ob.location.x = x
        C.view_layer.update()
        datarec.finish_operation("Move")
        runtime._tick_once(), datarec.tick()
    runtime.set_global(C, True)
    n = runtime.scrub_info(C)["pos"]
    said = []

    def key(cls):
        op = SimpleNamespace(native_fallback=True, report=lambda *a: said.append(a[1]))
        op.execute = lambda c: cls.execute(op, c)
        return cls.invoke(op, C, None)
    back, forward = ops_core.HINDSIGHT_OT_step_back, ops_core.HINDSIGHT_OT_step_forward
    with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]):
        assert n >= 3 and key(back) == {'PASS_THROUGH'}, "nothing of ours before it: Blender's own"
        assert bpy.ops.hindsight.step_back() == {'FINISHED'}
        assert key(back) == {'FINISHED'} and runtime.scrub_info(C)["pos"] == n - 2
        assert key(forward) == {'FINISHED'} and runtime.scrub_info(C)["pos"] == n - 1
        runtime.goto(C, n, final=True)
        assert key(back) == {'PASS_THROUGH'}, "a slider jump is taken back by Blender's own"
        for _ in range(n):
            assert bpy.ops.hindsight.step_back() == {'FINISHED'}
        with mock.patch.object(ops_core, "_ctx_active", lambda c: None):
            assert key(back) == {'CANCELLED'} and said == ["Start of the history"], said
        assert runtime.scrub_info(C)["pos"] == 0


if __name__ == "__main__":
    for _k, _f in [x for x in globals().items() if x[0].startswith("test_")]:
        _f.__name__ = _k
        guard.reset()
        H.run(_f)
    H.finish()
