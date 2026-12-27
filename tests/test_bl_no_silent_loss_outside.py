"""#309: a mesh changed in two sessions without Hindsight (no backup copy holds the old state): opening and saving the
file must not drop the object's steps."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import bmesh        # after bpy: the bpy module brings it
import tests.harness as H
from hindsight.bl import runtime
from hindsight.core import step as step_mod
from hindsight.core.step import is_wall
from hindsight.core.types import SETTINGS
from tests.test_bl_outside_backup import outside_session, setup, NAME

C = bpy.context


def test_open_and_save_keeps_the_steps():
    setup()
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    for s in range(3):
        H.fake_stroke(ob, s, n=80)
        assert runtime.commit(ob) is not None
    H.enter(ob, "OBJECT")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "twice.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)

    def steps():
        return sum(len(h.entries) for h in H.stored_registry(path).histories.values())
    outside_session(path, 98)
    outside_session(path, 97)
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    before = steps()
    bpy.ops.wm.save_mainfile()
    assert before == 3 and steps() >= 3, f"{before} steps in the file, {steps()} after opening and saving it"


def topo_step(ob):
    """A step that holds the whole mesh: one more vertex and a face on it."""
    H.enter(ob, "OBJECT")
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.poke(bm, faces=[bm.faces[:][0]])
    bm.to_mesh(me)
    bm.free()
    assert runtime.commit(ob, full=True) is not None and runtime.history_of(ob).entries[-1].kind == "TOPO"


def saved(tag, topo=False, strokes=3):
    """A file with a history and the mesh at every position of it."""
    setup()
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(strokes):
        if topo and s == 1:
            topo_step(ob)
            states.append(H.snapshot(ob))
            H.enter(ob, "SCULPT")
        H.fake_stroke(ob, s, n=80)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    H.enter(ob, "OBJECT")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), tag + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path, states


def change_outside(path, *seeds):
    for s in seeds:
        outside_session(path, s)
    if os.path.isfile(path + "1"):
        os.remove(path + "1")
    setup()


def reopen(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects[NAME]
    return ob, runtime.history_of(ob)


def walls(h):
    return [i for i, e in enumerate(h.entries) if is_wall(e._bc[0])]


def told():
    return [t for _s, t in runtime.load_notes if "wasn't running" in t]


def test_the_wall_is_said_once_and_not_crossed():
    path, states = saved("wall")
    change_outside(path, 98)
    ob, h = reopen(path)
    size = os.path.getsize(path)
    bpy.ops.wm.save_mainfile()
    print(f"SIZE wall: {size} bytes before, {os.path.getsize(path)} after")
    now = H.snapshot(ob)
    assert len(h.entries) == 4 and walls(h) == [3] and h.cursor == 4 and h.reach() == (4, 4) and not h.held()
    assert told() == [runtime.OUTSIDE_MESH_TEXT.format(name=NAME, n=3, s="s")], runtime.load_notes
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 7, n=80)
    assert runtime.commit(ob) is not None
    new = H.snapshot(ob)
    for pos in (0, 3, 4):
        runtime.goto(C, pos)
        assert h.cursor == 4
        H.assert_same(H.snapshot(ob), now, f"a jump to {pos} stops at the wall")
    runtime.goto(C, 5)
    H.assert_same(H.snapshot(ob), new, "the stroke after the wall")
    H.enter(ob, "OBJECT")
    bpy.ops.wm.save_mainfile()
    ob, h = reopen(path)
    assert len(h.entries) == 5 and walls(h) == [3] and h.cursor == 5
    assert not runtime.load_notes, f"said once: {runtime.load_notes}"
    # changed outside a second time: the stroke is behind a second wall
    change_outside(path, 97)
    ob, h = reopen(path)
    assert len(h.entries) == 6 and walls(h) == [3, 5] and h.cursor == 6
    assert told() == [runtime.OUTSIDE_MESH_TEXT.format(name=NAME, n=1, s="")], runtime.load_notes
    bpy.ops.wm.save_mainfile()
    # and a third time with nothing recorded since: no step more, nothing said
    change_outside(path, 96)
    ob, h = reopen(path)
    assert len(h.entries) == 6 and not told(), (len(h.entries), runtime.load_notes)


def test_a_refused_jump_says_why():
    """#309: the note at the opening is gone soon; the slider, the list and undo say themselves why they stop."""
    from types import SimpleNamespace
    from hindsight.bl import ops_core, scrubber, slider_prop, ui_panel
    path, _states = saved("refused")
    change_outside(path, 98)
    ob, h = reopen(path)
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 7, n=80)
    assert runtime.commit(ob) is not None and h.reach() == (4, 5)
    why = "You can't go back past step 4. The mesh was changed without Hindsight\u00a0there."
    bar, said = {"bar": (0.0, 0.0, 100.0, 10.0)}, []
    keep = runtime.flash_status, scrubber.THROTTLE
    runtime.flash_status, scrubber.THROTTLE = lambda text, seconds=12.0: said.append(text), 0.0

    def once(what, text=why):
        assert not said, f"{what}: a jump may come from a property's set function, so a running timer tells it: {said}"
        slider_prop._timer()
        slider_prop._timer()
        assert said == ["Hindsight: " + text], (what, said)
        said.clear()

    def quiet(what):
        slider_prop._timer()
        assert not said, (what, said)

    def later():
        runtime._TOLD[1] -= runtime.TOLD_SECONDS

    def slider(pos):
        C.window_manager.hindsight_step = pos
    slider_prop._timer()                     # the slider goes as far as the history
    ways = {"the sidebar slider": slider, "undo": lambda _pos: bpy.ops.hindsight.step_back(),
            "a click in the list": lambda pos: bpy.ops.hindsight.goto(position=pos)}
    try:
        for turn in ("a drag", "a drag when the sentence is gone"):
            drag = scrubber._Drag(bar, runtime.scrub_info(C))
            drag.begin(C, 100.0)
            drag.move(C, 80.0)
            assert h.cursor == 4
            quiet("a step in reach")
            for x in (60.0, 40.0, 20.0, 0.0):
                drag.move(C, x)
            assert h.cursor == 4
            once(turn)
            drag.end(C)
            for what, jump in ways.items():
                jump(3)
                quiet(what + " while the sentence is still shown")
            later()
        for what, jump in ways.items():
            jump(3)
            once(what)
            jump(2)
            quiet(what + " once more")
            later()
        slider(3)
        once("the wall")
        is_wall, runtime.is_wall = runtime.is_wall, lambda _b: False
        try:
            slider(3)                        # another sentence doesn't wait for the first to go
            once("a step of a newer Hindsight", runtime.STOPPED_TEXT.format(way="back", n=4))
        finally:
            runtime.is_wall = is_wall
        later()
        runtime.goto(C, 99)                  # past the end is no refusal
        assert h.cursor == 5
        quiet("past the end")
    finally:
        runtime.flash_status, scrubber.THROTTLE = keep

    class Layout:
        def __init__(self, rows):
            self.rows, self.enabled = rows, True

        def column(self, align=False):
            return self

        def row(self, align=False):
            return Layout(self.rows)

        def operator(self, _idname, **_kw):
            op = SimpleNamespace(position=None)
            self.rows.append((op, self))
            return op
    rows = []
    assert ui_panel.draw_step_list(Layout(rows), C)
    assert {op.position: at.enabled for op, at in rows} == {0: False, 1: False, 2: False, 3: False, 4: True, 5: True}
    tip = ops_core.HINDSIGHT_OT_goto.description
    assert tip(C, SimpleNamespace(position=2)) == why
    assert tip(C, SimpleNamespace(position=4)) == ops_core.HINDSIGHT_OT_goto.bl_description
    assert scrubber.blocked_spans(bar, runtime.scrub_info(C)) == ((0.0, 80.0),)
    H.enter(ob, "OBJECT")
    runtime.goto(C, 3)
    assert runtime._TOLD[0] == why
    reopen(path)                             # the status bar is a new one
    assert runtime._TOLD[0] == "", runtime._TOLD


def test_a_whole_mesh_step_rebuilds_the_saved_mesh():
    path, states = saved("rebuild", topo=True)
    change_outside(path, 98, 97)
    ob, h = reopen(path)
    states.append(H.snapshot(ob))
    assert len(h.entries) == 5 and not walls(h) and h.cursor == 5, (len(h.entries), walls(h), h.cursor)
    assert told() == [runtime.OUTSIDE_REBUILT_TEXT.format(name=NAME)], runtime.load_notes
    size = os.path.getsize(path)
    bpy.ops.wm.save_mainfile()
    print(f"SIZE rebuilt: {size} bytes before, {os.path.getsize(path)} after")
    ob, h = reopen(path)
    H.enter(ob, "SCULPT")
    for i in (0, 5, 4, 3, 2, 1, 0, 3, 5):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def test_saved_in_the_middle_the_later_steps_stay():
    for topo in (True, False):
        path, states = saved("middle", topo=topo)
        for at in ((0, 1, 3) if topo else (1,)):
            setup()
            ob, h = reopen(path)
            runtime.goto(C, at)
            part = path[:-6] + f"_{at}.blend"
            bpy.ops.wm.save_as_mainfile(filepath=part)
            change_outside(part, 98, 97)
            ob, h = reopen(part)
            now = H.snapshot(ob)
            n = len(states)
            assert len(h.entries) == n and h.cursor == n and walls(h) == ([] if topo else [n - 1]), (topo, at)
            if topo:
                for i in (n - 1, 0, 2, n):
                    runtime.goto(C, i)
                    H.assert_same(H.snapshot(ob), now if i == n else states[i], f"saved at {at}: position {i}")


def test_a_crash_after_opening_keeps_the_wall():
    path, states = saved("crash")
    change_outside(path, 98)
    ob, h = reopen(path)
    now = H.snapshot(ob)
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 7, n=80)
    assert runtime.commit(ob) is not None
    new = H.snapshot(ob)
    H.enter(ob, "OBJECT")
    SETTINGS.crash_recovery = "INTERRUPTED"
    ob, h = reopen(path)                           # never saved: the file has 3 steps, the journal the rest
    assert len(h.entries) == 5 and walls(h) == [3] and h.cursor == 4 and h.reach() == (4, 5), (len(h.entries), h.cursor)
    assert h.entries[3].meta["label"] == runtime.OUTSIDE_WALL_LABEL and not told(), runtime.load_notes
    runtime.goto(C, 0)
    H.assert_same(H.snapshot(ob), now, "the wall holds after the crash")
    runtime.goto(C, 5)
    H.assert_same(H.snapshot(ob), new, "the stroke came back")


def test_joined_objects_keep_their_steps():
    setup()
    obs = [H.make_mesh(500, name=n) for n in (NAME, "Other")]
    for k, ob in enumerate(obs):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, k, n=80)
        assert runtime.commit(ob) is not None
        H.enter(ob, "OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    for ob in obs:
        ob.select_set(True)
    C.view_layer.objects.active = obs[0]
    assert bpy.ops.hindsight.join("EXEC_DEFAULT") == {"FINISHED"}
    runtime._tick_once()
    n = len(runtime.history_of(obs[0]).entries)
    assert n >= 3, n
    path = os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "joined.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    change_outside(path, 98)
    ob, h = reopen(path)
    now = H.snapshot(ob)
    assert len(h.entries) == n + 1 and walls(h) == [n] and h.cursor == n + 1, (n, len(h.entries), walls(h))
    runtime.goto(C, 0)
    H.assert_same(H.snapshot(ob), now, "nothing is separated onto the changed mesh")


def test_multires_object_keeps_its_steps():
    setup()
    ob = H.make_mesh(500, name=NAME)
    C.view_layer.objects.active = ob
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1, n=80)
    assert runtime.commit(ob) is not None
    H.enter(ob, "OBJECT")
    ob.modifiers.new("Multires", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    runtime._tick_once()
    n = len(runtime.history_of(ob).entries)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "multires.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    change_outside(path, 98)
    ob, h = reopen(path)
    assert len(h.entries) == n + 1 and h.cursor == n + 1, (n, len(h.entries))


def test_a_build_without_the_wall_keeps_every_step():
    """An older V2 build takes the wall for a newer build's step (#66). Its reader, with this build's knowledge of the
    number taken out, opens and saves the file; every step's bytes are there after it."""
    path, _states = saved("older")
    change_outside(path, 98)
    reopen(path)
    bpy.ops.wm.save_mainfile()

    def blobs():
        return [bytes(e.blob) for h in H.stored_registry(path).histories.values() for e in h.entries]
    before, real = blobs(), step_mod.is_wall
    step_mod.is_wall = runtime.is_wall = lambda b: False
    try:
        setup()
        _ob, h = reopen(path)
        assert h.unknown == 1 and h.reach() == (4, 4) and any("newer Hindsight" in t for _s, t in runtime.load_notes)
        bpy.ops.wm.save_mainfile()
    finally:
        step_mod.is_wall = runtime.is_wall = real
    assert len(before) == 4 and blobs() == before


def test_blenders_undo_is_followed_beside_the_wall():
    """Ctrl+Z and Ctrl+Shift+Z after the slider moved, to a position it gets to and to one it doesn't, let go of after
    a drag or set at once: the position is always that of what Blender put back (else the next change cuts steps)."""
    from hindsight.bl import datarec, guard
    from tests.t1_real_undo import RealUndo
    got = []
    for to in (None, 5, 4, 2):
        for drag in (True, False):
            path, _s = saved("undo")
            change_outside(path, 98, 97)
            ob, h = reopen(path)
            assert walls(h) == [3] and h.cursor == 4, (walls(h), h.cursor)
            C.view_layer.objects.active = ob
            datarec.set_tracked(ob, True)
            guard.reset()
            u = RealUndo()
            try:
                u.op("move", lambda: setattr(bpy.data.objects[NAME], "location", (0, 0, 2)))
                u.op("rotate", lambda: setattr(bpy.data.objects[NAME], "rotation_euler", (0.785, 0, 0)))
                assert len(h.entries) == 6 and h.cursor == 6, (len(h.entries), h.cursor)
                if to is not None:
                    for final in ((False, True) if drag else (True,)):      # moved while held, then let go of
                        runtime.goto(C, to, final=final)
                for way in ("undo", "undo", "redo", "redo"):
                    label, wrong = u.move(way)
                    if wrong or guard.failed():
                        got.append((to, drag, way, label, h.cursor, wrong, [f[:3] for f in guard.failed()]))
            finally:
                u.close()
                guard.reset()
    assert not got, "\n".join(map(str, got))


if __name__ == "__main__":
    for t in (test_open_and_save_keeps_the_steps, test_the_wall_is_said_once_and_not_crossed,
              test_a_refused_jump_says_why,
              test_a_whole_mesh_step_rebuilds_the_saved_mesh, test_saved_in_the_middle_the_later_steps_stay,
              test_a_crash_after_opening_keeps_the_wall, test_joined_objects_keep_their_steps,
              test_multires_object_keeps_its_steps, test_a_build_without_the_wall_keeps_every_step,
              test_blenders_undo_is_followed_beside_the_wall):
        H.run(t)
    H.finish()
