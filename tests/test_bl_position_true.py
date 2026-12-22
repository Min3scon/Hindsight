"""#467, #380: after any mix of Ctrl+Z, Ctrl+Shift+Z, Undo History and slider jumps, the position is the step whose state
is on screen, or the panel says the scene changed since; and a change made where no step fits cuts none.

Blender's own undo does the work (ed.undo and ed.redo run with -b too), in a window's order: the operator, Blender's
push, Hindsight's timer. Undo History over n steps is n undos with the handler called once, as Blender does it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random
import tempfile
import time
import zlib

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, idmap, joinsep, multires, prefs, runtime
from hindsight.core import globaltl
from tests.test_bl_multires import visit

C = bpy.context
FAILED = []      # one short line each: the runner shows only the end of what a file prints


class Desk:
    """A user at Blender: what they do, and what every position looked like when it was made."""

    def __init__(self, names=("Ball",), everywhere=False):
        H.fresh()
        self.names, self.everywhere, self.truth, self.log, self.n = names, everywhere, {}, [], 0
        self.orig = datarec.push_undo
        datarec.PUSH_IN_BACKGROUND[0] = True
        datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
        for name in names:
            H.make_mesh(60, name)
        datarec.set_file_tracked(True)
        assert runtime.on_undo in bpy.app.handlers.undo_post, "Blender's undo doesn't reach Hindsight here"
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        self.learn()

    def close(self):
        datarec.push_undo = self.orig
        datarec.PUSH_IN_BACKGROUND[0] = False

    def fail(self, why):
        FAILED.append(f"{why} | " + " > ".join(self.log[-11:]))
        raise AssertionError(FAILED[-1])

    def look(self, name):
        ob = bpy.data.objects.get(name)
        if ob is None:
            return None
        co = np.empty(len(ob.data.vertices) * 3, np.float32)
        ob.data.vertices.foreach_get("co", co)
        if name == "Copy":                  # its mesh is recorded with Ball
            co[:] = 0
        return (*(round(x, 3) for v in (ob.location, ob.rotation_euler, ob.scale, co[:6]) for x in v), zlib.crc32(co))

    def hist(self, name):
        ob = bpy.data.objects.get(name)
        return None if ob is None else runtime.history_of(ob)

    def learn(self):
        for name in self.names:
            h = self.hist(name)
            if h is not None:
                self.truth.setdefault((name, h._id(h.cursor)), self.look(name))

    def on_screen(self, name):
        """the positions that look like what is on screen"""
        h = self.hist(name)
        return [p for p in range(len(h.entries) + 1) if self.truth.get((name, h._id(p))) == self.look(name)]

    def check(self, what):
        for name in self.names:
            h = self.hist(name)
            if h is None or self.look(name) is None:
                self.log.append(f"{what} {name} gone")
                continue
            fit, away = self.on_screen(name), h.away()
            self.log.append(f"{what} {name[0]} {h.cursor}/{len(h.entries)}{fit}{'!' * away}")
            if not (h.cursor in fit and not away or not fit and away):
                ob = bpy.data.objects[name]
                uid = runtime.obj_uid(ob)
                st = runtime._STATES.get(uid)
                self.fail(f"{name} at {h.cursor} of {len(h.entries)}, on screen {fit}, changed since: {away}, tracked: "
                          f"{uid in datarec.tracked_uids()}, own mesh: {not datarec.mesh_owned_elsewhere(ob)}, mesh state: "
                          f"{bool(st and st.counts)}, found: {datarec.idmap.find(uid) == ob}")

    def change(self, kind, name=None):
        name = name or self.names[0]
        ob = bpy.data.objects.get(name)
        if ob is None:
            return
        h, self.n = self.hist(name), self.n + 1
        old, cur = ([], 0) if h is None else ([e.seq for e in h.entries], h.cursor)
        fit, before = self.on_screen(name) if h is not None else [0], self.look(name)
        if kind in ("mesh", "stroke"):
            co = np.empty(len(ob.data.vertices) * 3, np.float32)
            ob.data.vertices.foreach_get("co", co)
            ob.data.vertices.foreach_set("co", co + np.float32(0.1 * self.n))
            ob.data.update()
        elif kind == "swap":
            another_mesh(ob)
        else:
            v = getattr(ob, kind)
            v[self.n % 3] += 0.1 * self.n
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=kind)
        if kind == "stroke":
            H.commit(ob)
        else:
            datarec.finish_operation(kind)
        h = self.hist(name)
        self.truth.setdefault((name, h.first), before)
        now = [e.seq for e in h.entries]
        self.log.append(f"{kind} {name[0]} {cur}/{len(old)}->{h.cursor}/{len(now)}")
        kept = old if not fit else old[:max(fit)] if cur not in fit else old[:cur]
        if now[:-1] != kept or h.cursor != len(now):
            self.fail(f"{name}: {len(old)} steps, on screen was {fit}, now {len(now)}")
        self.learn()
        self.check("after it")

    def jump(self, share, drag=False):
        """the slider, dragged or clicked, to a share of its length"""
        ob = bpy.data.objects.get(self.names[0])
        if ob is None and not self.everywhere:
            return
        C.view_layer.objects.active = ob
        if not self.everywhere and self.hist(self.names[0]) is None:
            return
        go = runtime.global_goto if self.everywhere else runtime.goto
        size = len(runtime._groups(runtime._visible_uids())) if self.everywhere else len(self.hist(self.names[0]).entries)
        pos = round(share * size)
        if drag:
            runtime.begin_drag()
            for p in (size, size // 2):
                go(C, p, False)
        go(C, pos, True)
        self.check(f"slider to {pos}")

    def native(self, way, times=1, at_once=False):
        """Ctrl+Z or Ctrl+Shift+Z, times; at_once: one pick in Undo History"""
        run = bpy.ops.ed.undo if way == "undo" else bpy.ops.ed.redo
        posts = getattr(bpy.app.handlers, way + "_post")
        for i in range(times):
            quiet = [f for f in posts if at_once and i < times - 1]
            for f in quiet:
                posts.remove(f)
            try:
                done = "FINISHED" in run()
            except RuntimeError:            # nothing left to undo or redo
                done = False
            finally:
                posts.extend(quiet)
            if at_once and i and not done:
                for f in list(posts):       # a pick ends at the last step there is, and Blender calls them after it
                    f(C.scene)
            if not quiet or not done:
                self.check(way)
                runtime._tick_once()
                self.check(way + ", Hindsight's timer")
            if not done:
                break

    def every_position(self):
        """All that was recorded can still be reached, and looks as it did."""
        for name in self.names:
            h = self.hist(name)
            if h is None or self.look(name) is None:
                continue
            C.view_layer.objects.active = bpy.data.objects[name]
            for p in [*range(len(h.entries) + 1), *range(len(h.entries), -1, -2)]:
                runtime.goto(C, p)
                if self.look(name) != self.truth[(name, h._id(p))]:
                    self.fail(f"{name}: position {p} of {len(h.entries)} no longer looks as it did")


KINDS = ("location", "rotation_euler", "scale", "mesh")


def recipe(kinds, **kw):
    """#467 by hand"""
    d = Desk(**kw)
    try:
        for i, k in enumerate(kinds):
            d.change(k, d.names[i % len(d.names)])
        d.jump(4 / 6, drag=True)
        d.native("redo", 8)
        d.native("undo", 9)
        d.native("redo", 10)
        d.change("location")
        d.every_position()
    finally:
        d.close()


def test_the_recipe_with_values():
    recipe(("location", "rotation_euler", "scale", "location", "location", "rotation_euler"))


def test_the_recipe_with_meshes():
    recipe(("mesh", "location", "mesh", "mesh", "mesh", "mesh"))


def test_the_recipe_in_the_global_history():
    recipe(KINDS + ("location", "mesh"), names=("Ball", "Cube"), everywhere=True)


def test_undos_past_a_jump_whose_steps_were_cut():
    for kinds, share, then in ((("location", "scale", "rotation_euler", "location"), 0, ("scale", "mesh")),
                               (("mesh",) * 4, 0, ("scale", "mesh")),
                               (KINDS, 3 / 4, ("location",)),          # as many steps as before the jump
                               (("mesh",) * 4, 3 / 4, ("mesh",))):
        d = Desk()
        try:
            for k in kinds:
                d.change(k)
            d.jump(share)
            for k in then:
                d.change(k)
            d.native("undo", 4)
            d.change("location")
            d.every_position()
        finally:
            d.close()


def far_jump_then_one_undo(kinds, pushed, **kw):
    """By hand: five steps, the slider to step 1, ONE Ctrl+Z, one more change. The scene is at step 4 when the jump isn't
    on Blender's undo, else at 5: more than one step from the slider either way."""
    d = Desk(**kw)
    try:
        if not pushed:
            datarec.push_undo = lambda message="": False
        if "stroke" in kinds:
            bpy.ops.object.mode_set(mode="SCULPT")
            bpy.ops.ed.undo_push(message="Sculpt Mode")
        for k in kinds:
            d.change(k)
        d.jump(1 / 5)
        d.native("undo")
        h = d.hist("Ball")
        assert (h.cursor, len(h.entries)) == (5 if pushed else 4, 5), (kinds, pushed, h.cursor, len(h.entries))
        d.change(kinds[0])
        want = 6 if pushed else 5           # only what was undone gives way
        assert (h.cursor, len(h.entries)) == (want, want), (kinds, pushed, h.cursor, len(h.entries))
        d.every_position()
    finally:
        d.close()


MOVES = ("location", "location", "scale", "rotation_euler", "location")


def test_a_far_jump_then_one_undo_with_values():
    for pushed in (False, True):
        far_jump_then_one_undo(MOVES, pushed)


def test_a_far_jump_then_one_undo_with_sculpt_steps():
    for pushed in (False, True):
        far_jump_then_one_undo(("stroke",) * 5, pushed)


def test_a_far_jump_then_one_undo_in_the_global_history():
    for pushed in (False, True):
        far_jump_then_one_undo(MOVES, pushed, everywhere=True)


def deleted_and_back(kinds):
    """Steps, Delete, a jump on the global timeline before all of it, Ctrl+Z twice: the object is back, at its last step"""
    d = Desk(("Ball", "Other"), everywhere=True)
    for k in kinds:
        d.change(k)
    d.change("location", "Other")
    with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
        bpy.ops.object.delete()
    bpy.ops.ed.undo_push(message="Delete")
    datarec.finish_operation("Delete")
    assert bpy.data.objects.get("Ball") is None
    C.view_layer.objects.active = bpy.data.objects["Other"]
    runtime.global_goto(C, 0, True)
    d.native("undo", 2)
    h = d.hist("Ball")
    assert h.cursor == len(kinds) and not h.away(), (kinds, h.cursor, h.off, h.loose, d.log)
    return d


def test_an_object_deleted_before_a_jump_and_brought_back():
    """The jump undone, its object is gone: the state Hindsight keeps of it goes back with the cursor all the same."""
    for kinds in (("location", "scale"), ("mesh", "mesh"), ("location", "mesh", "scale")):
        d = deleted_and_back(kinds)
        try:
            d.native("undo", 2)                 # Other's step, then Ball's last
            h = d.hist("Ball")
            assert h.cursor == len(kinds) - 1 and not h.away(), (kinds, h.cursor, h.off, h.loose, d.log)
            d.native("redo", 2)
            assert h.cursor == len(kinds) and not h.away(), (kinds, h.cursor, h.off, h.loose, d.log)
            d.every_position()
        finally:
            d.close()


def another_mesh(ob, d=None):
    me = ob.data.copy()
    me.vertices[0].co.z += 3
    ob.data = me


def join_other(ob, d):
    H.make_mesh(60, "Third")
    bpy.ops.ed.undo_push(message="Add Third")
    datarec.finish_operation("Add Third")
    for o in C.view_layer.objects:
        o.select_set(o.name in ("Ball", "Third"))
    C.view_layer.objects.active = ob
    assert joinsep.join_with_history(C) is True


def multires_visit(ob, d):
    """One visit of Sculpt Mode on a Multires mesh (tests/test_bl_multires.py), and its step"""
    prefs.FORCE["record_multires"] = True
    multires.SETTLE[0] = 0.0
    C.view_layer.objects.active = ob
    ob.modifiers.new("Multires", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    bpy.ops.ed.undo_push(message="Subdivide")
    datarec.finish_operation("Subdivide")
    d.learn()
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    H.enter(ob, "OBJECT")
    runtime._tick_once()
    d.learn()                               # the modifier's own step
    visit(ob, 1)
    assert any((e.meta.get("extra") or {}).get("multires") for e in runtime.history_of(ob).entries), "no multires step"
    n = runtime.history_of(ob).cursor
    for p in (*range(n), n):                # the visit made several steps: each is looked at before the Delete
        runtime.goto(C, p)
        d.learn()


def deleted_after(kind, special):
    """Move, a step that can't be crossed on the states alone, scale, Delete, a jump before all of it, Ctrl+Z twice, one
    more change: the position is right or the panel says "changed since", no step is gone, every position is as it was."""
    d = Desk(("Ball",), everywhere=True)
    try:
        d.change("location")
        special(bpy.data.objects["Ball"], d)
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=kind)
        datarec.finish_operation(kind)
        d.learn()
        d.change("scale")
        h = d.hist("Ball")
        n, ids, screen = h.cursor, [h._id(p) for p in range(h.cursor + 1)], d.look("Ball")
        assert not runtime._plays_alone(h, 0, n), f"{kind}: no such step was recorded"
        with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
            bpy.ops.object.delete()
        bpy.ops.ed.undo_push(message="Delete")
        datarec.finish_operation("Delete")
        runtime.global_goto(C, 0, True)
        bpy.ops.ed.undo()
        assert bpy.data.objects.get("Ball") is None
        bpy.ops.ed.undo()
        h = d.hist("Ball")
        assert d.look("Ball") == screen, f"{kind}: Blender's undo gave something else"
        print(f"FACT {kind}: cursor {h.cursor} of {len(h.entries)}, want {n}, away {h.away()}, off {list(h.off.values())}"[:300])
        assert h.cursor == n and not h.away(), f"{kind}: cursor {h.cursor}, want {n}, changed since: {h.away()}"
        d.change("location")
        assert [h._id(p) for p in range(n + 1)] == ids and len(h.entries) == n + 1, \
            f"{kind}: {n} steps and one change, now {len(h.entries)}"
        d.every_position()
    finally:
        d.close()


def test_deleted_after_a_change_of_mesh():
    deleted_after("change of mesh", another_mesh)


def test_deleted_after_a_join():
    deleted_after("join", join_other)


def test_deleted_after_a_multires_step():
    was = multires.SETTLE[0]
    try:
        deleted_after("multires", multires_visit)
    finally:
        prefs.FORCE["record_multires"] = None
        multires.SETTLE[0] = was


def shapes():
    """Every mesh datablock there is: its first height, and all of its points"""
    out = {}
    for me in bpy.data.meshes:
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        out[me.name] = (round(float(co[2]), 3), zlib.crc32(co))
    return out


def test_the_slider_while_a_deleted_object_is_gone():
    """Delete, a jump before all of it, one Ctrl+Z (the jump), then the slider brings the object back at any position."""
    for kinds in (("location", "scale"), ("location", "swap", "scale"), ("mesh", "swap", "mesh", "scale")):
        for first in range(len(kinds) + 1):
            d = Desk(("Ball",), everywhere=True)
            try:
                for k in kinds:
                    if k != "swap":
                        d.change(k)
                        continue
                    another_mesh(bpy.data.objects["Ball"])
                    C.view_layer.update()
                    bpy.ops.ed.undo_push(message=k)
                    datarec.finish_operation(k)
                    d.learn()
                meshes = shapes()
                with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
                    bpy.ops.object.delete()
                bpy.ops.ed.undo_push(message="Delete")
                datarec.finish_operation("Delete")
                runtime.global_goto(C, 0, True)
                bpy.ops.ed.undo()
                assert bpy.data.objects.get("Ball") is None
                for g in (first, *range(len(kinds), -1, -1), *range(len(kinds) + 1)):
                    runtime.global_goto(C, g, True)
                    h = d.hist("Ball")
                    if h is None:
                        continue
                    want = d.truth[("Ball", h._id(h.cursor))]
                    now = shapes()
                    if "mesh" not in kinds and any(now.get(m, v) != v for m, v in meshes.items()):
                        d.fail(f"a mesh datablock was overwritten: {kinds}, first {first}, slider {g}: {meshes} now {now}, "
                               f"in use {bpy.data.objects['Ball'].data.name}")
                    if h.away() or h.cursor != g or d.look("Ball") != want:
                        got = [f"{i}: {a} not {b}" for i, (a, b) in enumerate(zip(d.look("Ball"), want)) if a != b]
                        d.fail(f"{kinds}, first {first}, slider {g}: cursor {h.cursor}, changed since {h.away()}, {got}, "
                               f"in use {bpy.data.objects['Ball'].data.name}, {now}")
            finally:
                d.close()


def test_a_deleted_scene_after_a_jump():
    """The same for a scene: made, changed, deleted, a jump before all of it, Ctrl+Z twice, one more change."""
    d = Desk(("Ball",), everywhere=True)
    try:
        def step(label, do):
            do()
            bpy.ops.ed.undo_push(message=label)
            datarec.finish_operation(label)
        step("New scene", lambda: bpy.data.scenes.new("Second"))
        step("Frame end", lambda: setattr(bpy.data.scenes["Second"], "frame_end", 77))
        h = runtime.reg().history_for(idmap.uid_of(bpy.data.scenes["Second"]))
        n, ids = h.cursor, [h._id(p) for p in range(h.cursor + 1)]
        assert n and not runtime._plays_alone(h, 0, n), "no scene step was recorded"
        step("Delete scene", lambda: bpy.data.scenes.remove(bpy.data.scenes["Second"]))
        runtime.global_goto(C, 0, True)
        bpy.ops.ed.undo()
        bpy.ops.ed.undo()
        h = runtime.reg().history_for(idmap.uid_of(bpy.data.scenes["Second"]))
        print(f"FACT scene: cursor {h.cursor} of {len(h.entries)}, want {n}, away {h.away()}, off {list(h.off.values())}"[:300])
        assert h.away() or h.cursor == n, f"cursor {h.cursor}, want {n}, and nothing says so"
        step("Frame end", lambda: setattr(bpy.data.scenes["Second"], "frame_end", 99))
        assert [h._id(p) for p in range(n + 1)] == ids, f"steps were cut, now {len(h.entries)}"
        for p, want in ((n, 77), (len(h.entries), 99)):
            runtime._goto_history(h, p, True)
            got = bpy.data.scenes["Second"].frame_end
            assert got == want, f"position {p}: frame end {got}, want {want}"
    finally:
        d.close()


def test_an_object_not_read_since_the_file_was_opened():
    """Deleted, saved, opened: Hindsight has no values of it. Its history is moved while it is gone; when it comes
    back it is read whole, and Blender's undo finds its positions."""
    d = Desk(("Ball",), everywhere=True)
    try:
        d.change("location")
        d.change("scale")
        uid = runtime.obj_uid(bpy.data.objects["Ball"])
        with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
            bpy.ops.object.delete()
        datarec.finish_operation("Delete")
        path = os.path.join(tempfile.mkdtemp(prefix="hs_position_"), "gone.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        bpy.ops.ed.undo_push(message="Open")
        h = runtime.reg().history_for(uid)
        for p in (1, 0, len(h.entries)):
            runtime._goto_history(h, p, True)
        st = runtime._STATES.get(uid)
        print(f"FACT opened: state while gone {None if st is None else len(st.values)} values")
        runtime.global_goto(C, globaltl.global_length(runtime.reg(), runtime._visible_uids()) - 1, True)
        ob = bpy.data.objects["Ball"]
        runtime._goto_history(h, 1, True)
        runtime._goto_history(h, 2, True)
        off = datarec._off(runtime._STATES[uid], datarec.capture(ob))
        assert not off, f"{len(off)} values not known, such as {sorted(off)[:4]}"
        d.change("location")
        bpy.ops.ed.undo()
        assert h.cursor == 2 and not h.away(), (h.cursor, len(h.entries), h.away())
    finally:
        d.close()


def test_a_near_miss_is_no_position():
    """What Blender's undo put back differs from the step in one value: the position stays, and the panel says so."""
    for kinds in (("location", "scale"), ("mesh", "mesh")):
        for miss in (None, "value", "vertex"):
            d = deleted_and_back(kinds)
            try:
                d.native("undo")
                h, posts = d.hist("Ball"), bpy.app.handlers.undo_post
                posts.remove(runtime.on_undo)
                try:
                    bpy.ops.ed.undo()
                finally:
                    posts.append(runtime.on_undo)
                ob = bpy.data.objects["Ball"]
                if miss == "value":
                    ob.location.y += 0.001
                elif miss == "vertex":
                    ob.data.vertices[7].co.z += 0.001
                    ob.data.update()
                runtime.on_undo(C.scene)
                want = (len(kinds) - (miss is None), miss is not None)
                assert (h.cursor, h.away()) == want, (kinds, miss, h.cursor, h.off, h.loose)
            finally:
                d.close()


def test_undo_history_over_several_steps():
    for kinds in (KINDS[:3], ("mesh",) * 3):
        d = Desk()
        try:
            for k in kinds:
                d.change(k)
            d.native("undo", 2, at_once=True)
            d.jump(1.0)
            d.every_position()
        finally:
            d.close()


def test_a_change_where_no_step_fits_goes_last():
    """The safety net alone: something is on screen that no step has, in the middle of the history."""
    for left in ("location", "mesh"):
        for then in ("scale", "mesh"):
            d = Desk()
            try:
                for k in KINDS:
                    d.change(k)
                d.jump(0.25)
                ob = bpy.data.objects["Ball"]
                if left == "mesh":
                    ob.data.vertices[0].co.z += 5
                    ob.data.update()
                else:
                    ob.location.x += 5
                C.view_layer.update()
                runtime.on_undo()
                d.check("not Hindsight's")
                d.change(then)
                d.every_position()
            finally:
                d.close()


def test_the_cost_at_10000_steps():
    """A neighbour that fits is found at once however long the history is; none that fits is one look at every step."""
    from hindsight.core.types import DATA, DataChange, Entry, Step
    d = Desk()
    try:
        d.change("location")
        ob = bpy.data.objects["Ball"]
        h, uid = runtime.history_of(ob), runtime.obj_uid(ob)
        st = datarec._state(uid)
        key = next(k for k in st.values if k[1] == "location")
        for i in range(10000):
            old = st.values[key]
            new = type(old)((float(i), *old[1:]))
            s = Step(seq=runtime.reg().new_seq(), label="Move", mode="OBJECT", target=uid, time=0.0, kind=DATA,
                     records=[DataChange(key[0], uid, {key[1]: (old, new)})])
            h.push(Entry(s))
            st.apply_record(s.records[0], True)
        took = []
        for x, want in ((9998.0, len(h.entries) - 1), (-7.0, None)):
            vals = {**st.values, key: type(old)((x, *old[1:]))}
            t = min(timed(lambda: datarec.position_of(h, {uid: (st, vals, None)}, "undo"), want) for _ in range(3))
            took.append(t * 1000)
        FAILED.append("cost: a neighbour %.3f ms, none of 10,000 %.1f ms" % tuple(took))
        assert took[0] < 5 and took[1] < 2000, took
    finally:
        d.close()


def timed(f, want):
    t = time.perf_counter()
    got = f()
    t = time.perf_counter() - t
    assert got == want, (got, want)
    return t


def delete_ball():
    with C.temp_override(selected_objects=[bpy.data.objects["Ball"]], active_object=bpy.data.objects["Ball"]):
        bpy.ops.object.delete()
    bpy.ops.ed.undo_push(message="Delete")
    datarec.finish_operation("Delete")


def link_copy(d):
    ob = bpy.data.objects["Ball"].copy()        # Alt+D
    ob.name = "Copy"
    C.collection.objects.link(ob)
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="Duplicate Linked")
    datarec.finish_operation("Duplicate Linked")
    d.names += ("Copy",)
    d.learn()


def walk(seed, deletes=False, **kw):
    r, d = random.Random(seed), Desk(**kw)
    try:
        if deletes and seed % 2:
            link_copy(d)
        for _ in range(45):
            x = r.random()
            if deletes and r.random() < 0.2:
                if bpy.data.objects.get("Ball") is not None:
                    d.change("swap", "Ball")
                    if r.random() < 0.6:
                        delete_ball()
                        d.log.append("delete B")
            elif x < 0.4 and deletes:
                name = r.choice(d.names)
                d.change(r.choice(KINDS[:3] if name == "Copy" else KINDS), name)
            elif x < 0.4:
                d.change(r.choice(KINDS), r.choice(d.names))
            elif x < 0.55:
                d.jump(r.random(), drag=r.random() < 0.5)
            else:
                d.native(r.choice(("undo", "undo", "redo")), r.randint(1, 6), at_once=r.random() < 0.4)
        d.every_position()
    except AssertionError as e:
        raise AssertionError(f"seed {seed} {kw}: {e}") from None
    finally:
        d.close()


def every_seed(**kw):
    red = []
    for seed in range(8):
        try:
            walk(seed, **kw)
        except AssertionError as e:
            red.append(str(e))
    assert not red, f"{len(red)} of 8 seeds: " + "\n".join(red)


def test_any_mix_on_one_object():
    every_seed()


def test_any_mix_with_deletes_other_meshes_and_a_linked_copy():
    every_seed(names=("Ball", "Cube"), everywhere=True, deletes=True)


def test_any_mix_in_the_global_history():
    every_seed(names=("Ball", "Cube"), everywhere=True)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    print("\n".join(x[:330] for x in FAILED))
    H.finish()
