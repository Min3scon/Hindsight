"""After Ctrl+Z an object can hold a mesh that no step has any more (its steps were cut). The strokes that follow are
recorded all the same, recording stays on, and no step goes (#500)"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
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


def undone_with_everything_off(picked_off, undos, everywhere=False):
    """Record everything is off: Ctrl+Z over a change of mesh takes the history to the mesh that is back, and the next
    stroke is one step there"""
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    try:
        another(d, 70)
        stroke(d, 1)
        if picked_off:
            datarec.set_file_tracked(False)
        another(d, 100)
        datarec.set_file_tracked(False)
        stroke(d, 2)
        h = d.hist(NAME)
        for _ in range(undos):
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


def test_undone_with_everything_off_mesh_picked_before():
    undone_with_everything_off(False, 4)


def test_undone_with_everything_off_mesh_picked_after():
    undone_with_everything_off(True, 4)


def test_undone_with_everything_off_mesh_picked_after_global():
    undone_with_everything_off(True, 4, True)


def same_content(d):
    """the picked mesh is a copy: nothing to see, but the stroke on it isn't on the mesh before"""
    ob = bpy.data.objects[NAME]
    ob.data = ob.data.copy()
    did(d, "Change Mesh")
    stroke(d, 2)


def other_content(d):
    another(d, 100)
    stroke(d, 2)


def saved_and_opened(d):
    other_content(d)
    f = os.path.join(tempfile.mkdtemp(), "m.blend")
    bpy.ops.wm.save_as_mainfile(filepath=f)
    bpy.ops.wm.open_mainfile(filepath=f)
    C.view_layer.update()
    for _ in range(3):
        runtime._tick_once()
        datarec.tick()


def third_with_later_steps(d):
    """the slider back over the picked mesh, then a stroke on yet another one: the later steps stay, played in memory"""
    other_content(d)
    h = d.hist(NAME)
    was = [e.seq for e in h.entries]
    runtime.goto(C, len(was) - 2, True)
    another(d, 130)
    ob = bpy.data.objects[NAME]
    H.enter(ob, "SCULPT")
    did(d, "Mode")
    H.fake_stroke(ob, 3)
    did(d, "Stroke")
    H.enter(ob, "OBJECT")
    did(d, "Mode")
    assert [e.seq for e in h.entries][:len(was)] == was, "a stroke dropped later steps"


def slide_everywhere(d):
    h, end = d.hist(NAME), d.look(NAME)
    was = [e.seq for e in h.entries]
    n = len(was)
    for p in (*range(n - 1, -1, -1), n, 0, n):
        runtime.goto(C, p, True)
        C.view_layer.update()
        seen = d.truth.get((NAME, _id(h, h.cursor)))
        assert h.cursor == p and (seen is None or d.look(NAME) == seen), f"slider at {h.cursor} of {n}, asked {p}"
    assert d.look(NAME) == end and [e.seq for e in h.entries] == was


def slider_over_a_picked_mesh(then, everywhere):
    """A mesh picked with Record everything off belongs to the next step: the slider crosses it place by place and in one jump"""
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    try:
        another(d, 70)
        stroke(d, 1)
        datarec.set_file_tracked(False)
        then(d)
        slide_everywhere(d)
    finally:
        d.close()


def slider_with_a_copy_no_step_has(everywhere):
    """Make Single User with Record everything off, then only the slider: no step has the copy, so the slider stops before
    the change of mesh and the object keeps the copy, never in a wrong shape. After a stroke on it the slider goes everywhere"""
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    try:
        another(d, 70)
        stroke(d, 1)
        datarec.set_file_tracked(False)
        another(d, 100)
        came = d.look(NAME)
        stroke(d, 2)
        h, ob, end = d.hist(NAME), bpy.data.objects[NAME], d.look(NAME)
        was = [e.seq for e in h.entries]
        n = len(was)
        ob.data = ob.data.copy()
        did(d, "Change Mesh")
        copy = ob.data.name
        for p, at in ((n - 1, n - 1), (0, n - 1), (n, n), (0, n), (n, n)):
            runtime.goto(C, p, True)
            C.view_layer.update()
            assert (h.cursor, bpy.data.objects[NAME].data.name) == (at, copy), f"slider at {h.cursor} of {n}, asked {p}"
            assert d.look(NAME) == (end if at == n else came), f"wrong shape at {at}"
        assert [e.seq for e in h.entries] == was, "the slider made or cut a step"
        stroke(d, 3)
        slide_everywhere(d)
    finally:
        d.close()


def picked_before_later_steps(everywhere, opened=False):
    """The slider back, a mesh picked with Record everything off, Record on: the picked mesh never gets the old one's shape"""
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    try:
        first = d.look(NAME)
        another(d, 70)
        datarec.set_file_tracked(False)
        stroke(d, 1)
        stroke(d, 2)
        runtime.goto(C, 1, True)
        another(d, 100)
        me = bpy.data.objects[NAME].data
        name, size = me.name, len(me.vertices)
        me.use_fake_user = opened           # or Blender doesn't save it while the slider is before it
        datarec.set_file_tracked(True)
        did(d, "Switch")
        d.truth[(NAME, 0)] = first
        if opened:
            f = os.path.join(tempfile.mkdtemp(), "m.blend")
            bpy.ops.wm.save_as_mainfile(filepath=f)
            bpy.ops.wm.open_mainfile(filepath=f)
            C.view_layer.update()
            for _ in range(3):
                runtime._tick_once()
                datarec.tick()
        n = len(d.hist(NAME).entries)
        assert n == 4, f"{n} steps"
        for p in (*range(n - 1, -1, -1), n, 0, n):
            runtime.goto(C, p, True)
            C.view_layer.update()
            now = len(bpy.data.meshes[name].vertices)
            assert now == size, f"slider at {p} of {n}: the picked mesh has {now} points, not {size}"
        slide_everywhere(d)
    finally:
        d.close()


def test_mesh_picked_before_later_steps_own():
    picked_before_later_steps(False)


def test_mesh_picked_before_later_steps_global():
    picked_before_later_steps(True)


def test_mesh_picked_before_later_steps_saved_and_opened():
    picked_before_later_steps(False, True)


def picked_after_ctrl_z_took_the_old_mesh(everywhere):
    """Another mesh, Ctrl+Z (Blender takes it out of the file), Record everything off, a third mesh, Record on: going
    back makes the mesh that is gone again, the third one never gets its shape (#500)"""
    d = Desk((NAME, "Cube"), everywhere=everywhere)
    try:
        first = d.look(NAME)
        another(d, 70)
        gone, points = bpy.data.objects[NAME].data.name, len(bpy.data.objects[NAME].data.vertices)
        bpy.ops.ed.undo()
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()
        assert gone not in bpy.data.meshes
        datarec.set_file_tracked(False)
        another(d, 100)
        me = bpy.data.objects[NAME].data
        name, size = me.name, len(me.vertices)
        datarec.set_file_tracked(True)
        did(d, "Switch")
        d.truth[(NAME, 0)] = first
        assert len(d.hist(NAME).entries) == 2
        for p in (1, 0, 1, 2, 0, 2):
            runtime.goto(C, p, True)
            C.view_layer.update()
            now, on = len(bpy.data.meshes[name].vertices), len(bpy.data.objects[NAME].data.vertices)
            assert now == size, f"slider at {p}: the picked mesh has {now} points, not {size}"
            assert p != 1 or on == points, f"slider at 1: {on} points, not {points}"
        slide_everywhere(d)
    finally:
        d.close()


def test_picked_after_ctrl_z_took_the_old_mesh_own():
    picked_after_ctrl_z_took_the_old_mesh(False)


def test_picked_after_ctrl_z_took_the_old_mesh_global():
    picked_after_ctrl_z_took_the_old_mesh(True)


def test_mesh_left_in_another_shape_by_ctrl_z():
    """Record everything off, two strokes, another mesh, a stroke, the slider to the start, Ctrl+Z (the mesh of place 1
    comes back in its first shape), a stroke: every place still shows what it showed when it was made (#500)"""
    d = Desk((NAME, "Cube"))
    try:
        d.truth[(NAME, 0)] = d.look(NAME)
        another(d, 65)
        datarec.set_file_tracked(False)
        did(d, "Switch")
        stroke(d, 1)
        stroke(d, 2)
        another(d, 70)
        stroke(d, 3)
        h = d.hist(NAME)
        for p in range(len(h.entries), -1, -1):
            runtime.goto(C, p, True)
        bpy.ops.ed.undo()
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()
        stroke(d, 4)
        n = len(h.entries)
        for p in (*range(n, -1, -1), *range(n + 1), 0, n):
            runtime.goto(C, p, True)
            C.view_layer.update()
            want = d.truth.get((NAME, _id(h, p)))
            assert h.cursor == p and want in (None, d.look(NAME)), f"place {p} of {n}: at {h.cursor}, {d.look(NAME)} for {want}"
    finally:
        d.close()


def test_picked_off_copy_and_no_stroke_own():
    slider_with_a_copy_no_step_has(False)


def test_picked_off_copy_and_no_stroke_global():
    slider_with_a_copy_no_step_has(True)


for _f in (same_content, other_content, saved_and_opened, third_with_later_steps):
    for _e, _w in ((False, "own"), (True, "global")):
        globals()[f"test_picked_off_{_f.__name__}_{_w}"] = lambda f=_f, e=_e: slider_over_a_picked_mesh(f, e)

for _w, _e in (("own", False), ("global", True)):
    for _n, _kw in {"two": {}, "one": {"keys": "z"}, "three": {"keys": "zzz"}, "redo_between": {"keys": "zyzz"},
                    "edit_mode": {"third": edited}, "modifier": {"after": modifier},
                    "steps_32": {"steps": 32}, "steps_4": {"steps": 4}}.items():
        globals()[f"test_{_n}_{_w}"] = lambda e=_e, kw=_kw: chain(e, **kw)


if __name__ == "__main__":
    for _k, _f in [x for x in globals().items() if x[0].startswith("test_")]:
        _f.__name__ = _k
        guard.reset()
        H.run(_f)
    H.finish()
