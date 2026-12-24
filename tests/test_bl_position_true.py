"""#467, #380: after any mix of Ctrl+Z, Ctrl+Shift+Z, Undo History and slider jumps, the position is the step whose state
is on screen, or the panel says the scene changed since; and a change made where no step fits cuts none.

Blender's own undo does the work (ed.undo and ed.redo run with -b too), in a window's order: the operator, Blender's
push, Hindsight's timer. Undo History over n steps is n undos with the handler called once, as Blender does it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random
import tempfile
import time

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
        return tuple(round(x, 3) for v in (ob.location, ob.rotation_euler, ob.scale, co[:6]) for x in v)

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
        if ob is None:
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
                # between the two steps of one operation: seen here first, compared on the way back
                if self.look(name) != self.truth.setdefault((name, h._id(p)), self.look(name)):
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
        assert h.away() or h.cursor == n, f"{kind}: cursor {h.cursor}, want {n}, and nothing says so"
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


def test_a_jump_over_the_step_that_added_multires():
    """Nothing deleted, no Ctrl+Z: every position one after the other. The modifier is there again with its levels, and
    no step is gone."""
    was, d = multires.SETTLE[0], Desk(("Ball",), everywhere=True)
    try:
        d.change("location")
        multires_visit(bpy.data.objects["Ball"], d)
        d.learn()
        d.change("scale")
        h = d.hist("Ball")
        ids = [e.seq for e in h.entries]
        there = []
        for p in range(len(ids) + 1):
            runtime.goto(C, p)
            there.append(sum(m.total_levels for m in bpy.data.objects["Ball"].modifiers if m.type == "MULTIRES"))
        assert [e.seq for e in h.entries] == ids, f"{len(ids)} steps, now {len(h.entries)}"
        assert there == [0, 0, 1, 1, 1], f"levels at each position: {there}"
        d.every_position()
    finally:
        prefs.FORCE["record_multires"] = None
        multires.SETTLE[0] = was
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


def moved_then_undone(move, let_go=lambda: None, **kw):
    """a slider that isn't the on-screen one, dragged back over four steps, Blender's undo and redo, on to the end"""
    d = Desk(**kw)
    try:
        for i, kind in enumerate(("mesh", "location", "mesh", "mesh", "rotation_euler")):
            d.change(kind, d.names[i % len(d.names)])
        for p in (4, 3, 2, 1):
            move(p)
            d.check(f"moved to {p}")
        let_go()
        d.native("undo", 3)
        d.native("redo", 2)
        for p in (3, 5):
            move(p)
            d.check(f"moved to {p}")
        let_go()
        n = {name: len(d.hist(name).entries) for name in d.names}
        assert sum(n.values()) == 5 and all(d.hist(k).cursor == v for k, v in n.items()), (n, d.log[-6:])
        C.scene.hindsight.use_global = False
        d.every_position()
    finally:
        C.scene.hindsight.use_global = C.scene.hindsight.movie_mode = False
        d.close()


def four_changes(d, special):
    """four changes of the mesh, with something else in the middle"""
    for i in range(4):
        if i == 2 and special:
            special(bpy.data.objects[d.names[0]], d)
            C.view_layer.update()
            bpy.ops.ed.undo_push(message="special")
            datarec.finish_operation("special")
            d.learn()
        d.change("mesh", d.names[i % len(d.names)])


def failed_on_the_way(names, everywhere, special, drag):
    """A jump to the start whose second write raises, after the first one moved something: Blender's one undo takes that
    back, its redo makes it again, and the next jump arrives."""
    d = Desk(names, everywhere)
    try:
        four_changes(d, special)
        C.scene.hindsight.use_global = everywhere
        end = {n: d.hist(n).cursor for n in names}
        if drag:
            runtime.begin_drag()
            runtime.goto(C, sum(end.values()) - 1, False)
        real, calls = runtime._write_state, []

        def second(ob, *a, **k):
            calls.append(ob.name)
            if len(calls) == 2:
                raise OSError("planted")
            return real(ob, *a, **k)
        runtime._write_state = second
        try:
            runtime.goto(C, 0)
        except OSError:
            calls.append("raised")
        finally:
            runtime._write_state = real
        assert "raised" in calls, calls
        d.check("failed jump")
        there = {n: d.hist(n).cursor for n in names}
        assert there != end and any(there.values()), (there, end)
        d.native("undo")
        assert {n: d.hist(n).cursor for n in names} == end, (there, end, d.log[-4:])
        d.native("redo")
        assert {n: d.hist(n).cursor for n in names} == there, (there, end, d.log[-4:])
        for p in (0, 99, 0):
            runtime.goto(C, p)
            d.check(f"slider to {p}")
        assert not any(d.hist(n).cursor for n in names), d.log[-4:]
    finally:
        C.scene.hindsight.use_global = False
        d.close()


def test_a_jump_that_fails_after_something_moved_is_one_undo_step():
    bad = []
    for case in ((("Ball", "Cube"), True, None, False), (("Ball", "Cube"), True, None, True),
                 (("Ball",), False, another_mesh, False), (("Ball",), False, another_mesh, True)):
        try:
            failed_on_the_way(*case)
        except Exception as e:
            bad.append(f"{case[0]} drag={case[3]}: {type(e).__name__}: {e}"[:400])
    assert not bad, " ## ".join(bad)


def test_a_jump_over_a_change_of_mesh_undone_and_redone_cuts_no_step():
    """No error anywhere: the slider to a step before another mesh came into the object, Ctrl+Z, Ctrl+Shift+Z, and the
    slider again. Six steps became three."""
    bad = []
    for first, then in ((2, 0), (2, 6), (1, 0)):
        d = Desk()
        try:
            four_changes(d, another_mesh)
            assert len(d.hist("Ball").entries) == 6, d.log
            runtime.goto(C, first)
            d.check(f"slider to {first}")
            d.native("undo")
            d.native("redo")
            runtime.goto(C, then)
            h = d.hist("Ball")
            assert (h.cursor, len(h.entries)) == (then, 6), f"at {h.cursor} of {len(h.entries)}, not {then} of 6"
            d.check(f"slider to {then}")
        except Exception as e:
            bad.append(f"{first}, then {then}: {type(e).__name__}: {e}"[:300])
        finally:
            d.close()
    assert not bad, " ## ".join(bad)


def multires_in_object_mode(d):
    """#524 by hand: nothing recorded yet, a Multires modifier with a level in Object Mode, a move, a turn"""
    ob = bpy.data.objects[d.names[0]]
    C.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.modifier_add(type="MULTIRES")
    bpy.ops.object.multires_subdivide(modifier=ob.modifiers[-1].name)
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="Subdivide")
    datarec.finish_operation("Subdivide")
    d.learn()
    d.change("location")
    d.change("rotation_euler")


def dragged(d, to):
    """the big slider, slowly, one position after the other, with Hindsight's timer in between"""
    h = d.hist(d.names[0])
    runtime.begin_drag()
    step = 1 if to > h.cursor else -1
    for p in range(h.cursor + step, to + step, step):
        runtime.goto(C, p, False)
        C.view_layer.update()
        runtime._tick_once()
    runtime.goto(C, to, True)
    C.view_layer.update()
    runtime._tick_once()


def test_the_slider_over_a_multires_modifier_added_in_object_mode():
    """#524: to the start and to the end again. The last step became a "Change" nobody made, the modifier was gone."""
    d = Desk()
    try:
        multires_in_object_mode(d)
        h, ob = d.hist("Ball"), bpy.data.objects["Ball"]
        ids, end = [e.seq for e in h.entries], d.look("Ball")
        for to in (0, len(ids), 0, len(ids)):
            dragged(d, to)
            now = [e.seq for e in h.entries]
            assert now == ids and h.cursor == to, f"to {to}: at {h.cursor}, {len(ids)} steps, now {now} for {ids}"
        assert d.look("Ball") == end, "the end no longer looks as it did"
        assert [m.total_levels for m in ob.modifiers if m.type == "MULTIRES"] == [1], [m.type for m in ob.modifiers]
    finally:
        d.close()


def test_a_scene_a_little_different_after_a_jump_writes_and_cuts_no_step():
    """The rule itself, whatever the reason: Blender keeps something else than what a jump wrote. That is no one's
    change. A real change after it is a step behind the others, and cuts none. Expected to fail, #499: the difference is
    recorded and cuts a step in Sculpt Mode, dragged or not. The whole mesh compared after each jump cured this and harmed
    12 more of test_bl_position_cases's 192."""
    bad, orig = [], runtime._after_mesh_write

    def nudged(ob):
        orig(ob)
        ob.data.vertices[0].co.x += 0.25
        ob.data.update()

    for mode in ("OBJECT", "SCULPT"):
        for drag in (False, True):
            d = Desk()
            try:
                four_changes(d, None)
                h, ob = d.hist("Ball"), bpy.data.objects["Ball"]
                ids = [e.seq for e in h.entries]
                H.enter(ob, mode)
                runtime._after_mesh_write = nudged
                if drag:
                    runtime.begin_drag()
                    runtime.goto(C, 3, False)
                    C.view_layer.update()
                    runtime._tick_once()
                runtime.goto(C, 2)
                runtime._after_mesh_write = orig
                C.view_layer.update()
                datarec.mark(next(iter(h.members)), True)
                if mode == "SCULPT":
                    H.commit(ob)
                datarec.flush_pending()
                now = [e.seq for e in h.entries]
                assert now == ids and h.cursor == 2, f"{len(ids)} steps, now {len(now)}, at {h.cursor}"
                ob.data.vertices[5].co.z += 1
                ob.data.update()
                datarec.mark(next(iter(h.members)), True)
                if mode == "SCULPT":
                    H.commit(ob)
                datarec.flush_pending()
                now = [e.seq for e in h.entries]
                assert now[:-1] == ids, f"a real change: {len(ids)} steps, now {len(now)}"
            except Exception as e:
                bad.append(f"{mode} drag={drag}: {type(e).__name__}: {e}"[:200])
            finally:
                runtime._after_mesh_write = orig
                H.enter(bpy.data.objects["Ball"], "OBJECT")
                d.close()
    known = [f"SCULPT drag={x}: AssertionError: 4 steps, now 3, at 3" for x in (False, True)]
    assert bad == known, "not what #499 says (right now? then off the list): " + " ## ".join(bad)


def test_a_real_change_right_after_a_jump_is_a_step():
    """The other half of the rule: what is done after a jump, an undo or a redo is recorded there, at once too, by a
    script too (no undo push, no view layer update, no timer in between), in every mode."""
    bad = []

    def moved(ob):
        ob.location.x += 1

    def pushed(ob):
        ob.data.vertices[3].co.z += 1
        ob.data.update()

    def edited(ob):
        import bmesh
        bm = bmesh.from_edit_mesh(ob.data)
        bm.verts.ensure_lookup_table()
        bm.verts[3].co.z += 1
        bmesh.update_edit_mesh(ob.data)

    for special in (None, another_mesh):
        for way in ("jump", "undo", "redo"):
            for mode, act in (("OBJECT", moved), ("OBJECT", pushed), ("EDIT", edited), ("SCULPT", pushed)):
                d = Desk()
                what = f"{special and special.__name__} {way} {mode} {act.__name__}"
                try:
                    four_changes(d, special)
                    h, ob = d.hist("Ball"), bpy.data.objects["Ball"]
                    size = len(h.entries)
                    runtime.goto(C, 2)
                    if way != "jump":
                        bpy.ops.ed.undo()
                    if way == "redo":
                        bpy.ops.ed.redo()
                    ob = bpy.data.objects["Ball"]
                    at = h.cursor
                    if mode != "OBJECT":
                        H.enter(ob, mode)
                    act(ob)
                    want = None if mode == "EDIT" else d.look("Ball")
                    if mode == "EDIT":
                        H.enter(ob, "OBJECT")
                        want = d.look("Ball")
                    if mode == "SCULPT":
                        H.commit(ob)
                    runtime.goto(C, 0)
                    assert len(h.entries) == at + 1, f"made at {at} of {size}: {len(h.entries)} steps"
                    runtime.goto(C, at + 1)
                    assert d.look("Ball") == want, "the change isn't in the step"
                except Exception as e:
                    bad.append(f"{what}: {type(e).__name__}: {e}"[:160])
                finally:
                    H.enter(bpy.data.objects["Ball"], "OBJECT")
                    d.close()
    # expected to fail, #499: a script's change of the mesh right after a jump over a change of mesh gets no step
    known = ["another_mesh jump OBJECT pushed: AssertionError: made at 2 of 6: 6 steps"]
    assert bad == known, "not what #499 says (right now? then off the list): " + " ## ".join(bad)


def test_undo_after_the_sidebar_slider():
    """The sidebar's and the header popover's slider: one property, each value a finished jump on Blender's undo"""
    moved_then_undone(lambda p: setattr(C.window_manager, "hindsight_step", p))


def test_undo_after_the_step_picked_in_the_list():
    moved_then_undone(lambda p: bpy.ops.hindsight.goto(position=p))


def test_undo_after_movie_modes_step():
    """The Step value is the scene's own: Blender pushes one undo step for the whole drag, Hindsight none"""
    def move(p):
        sh = C.scene.hindsight
        if not sh.movie_mode:
            sh.use_global = sh.movie_mode = True
            sh.movie_step = 5
            bpy.ops.ed.undo_push(message="Movie Mode")
        sh.movie_step = p
    moved_then_undone(move, lambda: bpy.ops.ed.undo_push(message="Step"), names=("Ball", "Cup"))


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


def test_undo_and_redo_of_a_step_back_to_an_earlier_state():
    """Moved and moved back: the first and the last place look the same. Ctrl+Shift+Z ends at the last, or the next
    change would cut both steps"""
    d = Desk()
    try:
        for x in (1, 0):
            bpy.data.objects["Ball"].location.x = x
            C.view_layer.update()
            bpy.ops.ed.undo_push(message="Move")
            datarec.finish_operation("Move")
        h = d.hist("Ball")
        assert (h.cursor, len(h.entries)) == (2, 2)
        for way, places in (("undo", (1, 0)), ("redo", (1, 2))):
            for place in places:
                getattr(bpy.ops.ed, way)()
                C.view_layer.update()
                assert d.hist("Ball").cursor == place, f"{way}: at {d.hist('Ball').cursor}, not {place}"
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
        for x, want in ((9998.0, len(h.entries) - 1), (-7.0, None), (9998.0, len(h.entries) - 1)):
            vals = {**st.values, key: type(old)((x, *old[1:]))}
            t = min(timed(lambda: datarec.position_of(h, {uid: (st, vals, None)}, "undo"), want) for _ in range(3))
            took.append(t * 1000)
        FAILED.append("cost: a neighbour %.3f ms, none of 10,000 %.1f ms, then a neighbour %.3f ms" % tuple(took))
        assert took[0] < 5 and took[1] < 2000 and took[2] < 5, took
    finally:
        d.close()


def timed(f, want):
    t = time.perf_counter()
    got = f()
    t = time.perf_counter() - t
    assert got == want, (got, want)
    return t


def walk(seed, **kw):
    r, d = random.Random(seed), Desk(**kw)
    try:
        for _ in range(45):
            x = r.random()
            if x < 0.4:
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


def delete(name):
    for o in C.view_layer.objects:
        o.select_set(o.name == name)
    C.view_layer.objects.active = bpy.data.objects[name]
    bpy.ops.object.delete()
    bpy.ops.ed.undo_push(message="Delete")
    datarec.finish_operation("Delete")


def test_an_object_a_jump_brings_back_is_at_its_own_step():
    """Deleted at step 1, step 2 back by Blender's undo, then a new step: the slider back over the Delete brought the
    object back as it was deleted. In a window that difference was recorded as a change and dropped the last step."""
    bad = []
    for second in ("scale", "mesh"):
        for undos in (2, 3):
            d = Desk(everywhere=True)
            try:
                d.change("location")
                d.change(second)
                runtime.global_goto(C, 1, True)
                delete("Ball")
                d.native("undo", undos)
                d.native("redo")
                d.change("location")
                ids = {u: [e.seq for e in h.entries] for u, h in runtime._REG.histories.items()}
                size = len(runtime._groups(runtime._visible_uids()))
                runtime.begin_drag()
                for p in (*range(size, -1, -1), *range(size + 1)):
                    runtime.global_goto(C, p, False)
                    C.view_layer.update()
                    datarec.flush_pending()
                    h = d.hist("Ball")
                    if h is not None and d.look("Ball") != d.truth.get(("Ball", h._id(h.cursor))):
                        bad.append(f"{second}, {undos} undos: position {p} looks wrong")
                    now = {u: [e.seq for e in h.entries] for u, h in runtime._REG.histories.items()}
                    if now != ids:
                        bad.append(f"{second}, {undos} undos: position {p} changed the steps {ids} to {now}")
                        ids = now
            finally:
                d.close()
    assert not bad, "\n".join(bad)


def test_an_object_that_is_not_recorded_comes_back_as_it_was_deleted():
    d = Desk(everywhere=True)
    try:
        d.change("location")
        d.hist("Ball").enabled = False
        bpy.data.objects["Ball"].scale[0] = 3
        C.view_layer.update()
        datarec.finish_operation("Resize")
        delete("Ball")
        runtime.global_goto(C, len(runtime._groups(runtime._visible_uids())) - 1, True)
        assert bpy.data.objects["Ball"].scale[0] == 3, "what was changed while its recording was off is gone"
    finally:
        d.close()


def test_any_mix_on_one_object():
    every_seed()


def test_any_mix_in_the_global_history():
    every_seed(names=("Ball", "Cube"), everywhere=True)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    print("\n".join(x[:330] for x in FAILED))
    H.finish()
