"""#513: two objects on one mesh (Alt+D), everything recorded: a jump never records a step and never cuts one.

Moving the slider of a linked copy after two strokes left 2 of 9 steps and put both objects in one place.
Each case makes changes through the original and the copy, notes every datablock after each of them, then
goes to the start, the middle and the end, and takes the last jump back with Blender's own undo.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import functools
import re
import traceback
import types
from unittest import mock
import bpy
import bmesh        # after bpy: the bpy module brings it
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, header, joinsep, runtime, ui_menu, ui_panel

C = bpy.context
KINDS = ("strokes", "edit", "values", "modifier")
MODES = ("own", "global", "joined")
ROWS = []       # a line per case: what its slider had, and which rule broke


def settle():
    """The update and the timer that follow every operation and every jump in a window."""
    C.view_layer.update()
    runtime.check_mode_transition()
    runtime._commit_dirty(0.0)
    datarec.flush_pending()


def coords(ob):
    co = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", co)       # (in Edit Mode there is no "position" to read)
    return co.round(5).tobytes()


def state():
    return {o.name: (tuple(round(v, 4) for v in o.location), tuple(m.name for m in o.modifiers), coords(o))
            for o in C.scene.objects if o.type == "MESH"}


def steps():
    return {h.uid: [str(e.meta.get("label")) for e in h.entries] for h in runtime.reg().all()}


def made():
    """Every step by its number: a stroke after going back can leave a list as long as it was."""
    return {e.seq: str(e.meta.get("label")) for h in runtime.reg().all() for e in h.entries}


def activate(ob):
    for o in C.view_layer.objects:
        o.select_set(o == ob)
    C.view_layer.objects.active = ob


class Session:
    def __init__(self, mode):
        H.fresh()
        self.problems, self.marks = [], []
        head = H.make_mesh(600, name="Head")
        extra = H.make_mesh(200, name="Extra", location=(5, 0, 0)) if mode == "joined" else None
        L.track_all()
        activate(head)
        settle()
        if extra is not None:
            self.mark()              # the start of a joined history is before the join
            extra.select_set(True)
            joinsep.join_with_history(C)
            settle()
        runtime.set_global(C, mode == "global")
        self.mark()

    def mark(self):
        self.marks.append(({h.uid: h.cursor for h in runtime.reg().all()}, state()))

    def op(self, what, fn, adds=1, label=None):
        old = made()
        datarec._RECENT.clear()      # by hand it comes seconds later: no part of the change before (D147)
        fn()
        settle()
        self.mark()
        new = [t for n, t in sorted(made().items()) if n not in old]
        if adds is not None and len(new) != adds:
            self.problems.append(f"number: {what} made {len(new)} steps {new}")
        if label is not None and label not in new:
            self.problems.append(f"step name: {what} is {new}")

    def enter(self, name, mode):
        activate(bpy.data.objects[name])
        self.op(f"{name} to {mode}", lambda: H.enter(bpy.data.objects[name], mode), None)

    def stroke(self, name, seed):
        def fn():
            H.fake_stroke(bpy.data.objects[name], seed, n=40)
            runtime.commit(bpy.data.objects[name], label="Draw")
        self.op(f"stroke {seed}", fn, label="Draw")

    def jump(self, pos, what):
        """Go there, let the update and the timer run, and compare the steps and the scene."""
        want = steps()
        runtime.goto(C, pos)
        settle()
        if steps() != want:
            self.problems.append(f"number: {what} {sorted(map(len, want.values()))} became {sorted(map(len, steps().values()))}")
        self.compare(what)

    def compare(self, what):
        """Every object is as it was after some operation at which its histories stood where they stand now."""
        now, cur = state(), {h.uid: h.cursor for h in runtime.reg().all()}
        places = [s[n][0] for s in (now,) for n in sorted(s)]
        if len(set(places)) != len(places):
            self.problems.append(f"place: {what} all at {places[0]}")
        if set(now) not in [set(s) for _c, s in self.marks]:      # (Global: before Alt+D there is one object)
            self.problems.append(f"object name: {what} {sorted(now)}")
            return
        for name, got in now.items():
            uid = datarec.idmap.uid_of(bpy.data.objects[name])
            hs = [h for h in runtime.reg().all() if any(e.target == uid for e in h.entries)]
            fits = [s[name] for c, s in self.marks if name in s and all(c.get(h.uid, 0) == cur[h.uid] for h in hs)]
            if fits and got[:2] not in [f[:2] for f in fits]:
                self.problems.append(f"place: {what} {name} {got[:2]}, not {fits[-1][:2]}")
        meshes = {s[n][2] for _c, s in self.marks for n in s}
        for name, got in now.items():
            if got[2] not in meshes:
                self.problems.append(f"mesh: {what} {name} has one that no step recorded")

    def length(self):
        return (runtime.scrub_info(C) or {"len": 0})["len"]


def case(kind, mode, through):
    n = len(ROWS)
    try:
        _case(kind, mode, through)
    except Exception as e:
        if len(ROWS) == n:                     # it broke before its row: say where
            tb = traceback.extract_tb(e.__traceback__)
            ROWS.append(f"{kind} {mode} {through} []: {type(e).__name__} {str(e)[:90]} at "
                        + " < ".join(f"{os.path.basename(f.filename)}:{f.lineno}" for f in tb[:-6:-1]))
        raise AssertionError(ROWS[-1]) from None


def _case(kind, mode, through):
    s = Session(mode)
    copy = "Head.001"
    s.op("move Head", lambda: setattr(bpy.data.objects["Head"], "location", (0, 0, 1)))

    def dup():
        activate(bpy.data.objects["Head"])
        bpy.ops.object.duplicate(linked=True)
        C.active_object.location = (0, 3, 1)
    s.op("Alt+D", dup, None)
    assert bpy.data.objects[copy].data == bpy.data.objects["Head"].data
    if kind == "strokes":
        s.enter(copy, "SCULPT")
        s.stroke(copy, 1)
        s.stroke(copy, 2)
    elif kind == "edit":
        s.enter(copy, "EDIT")
        bm = bmesh.from_edit_mesh(bpy.data.objects[copy].data)
        for v in bm.verts:
            v.co.x += 0.5
        bmesh.update_edit_mesh(bpy.data.objects[copy].data)
        s.enter(copy, "OBJECT")
    elif kind == "values":
        s.op("move the copy", lambda: setattr(bpy.data.objects[copy], "location", (0, 4, 1)))
        s.op("move Head again", lambda: setattr(bpy.data.objects["Head"], "location", (0, 0, 2)))
    else:
        s.op("modifier", lambda: bpy.data.objects[copy].modifiers.new("Bevel", "BEVEL"))
        s.enter(copy, "SCULPT")
        s.stroke(copy, 3)
        s.enter(copy, "OBJECT")
    s.enter(through, "SCULPT" if kind == "strokes" and through == copy else "OBJECT")
    final, n = state(), s.length()
    names = "/".join(",".join(ls) for ls in steps().values())
    hidden = [h for h in runtime.reg().all() if h.entries and not any(runtime.reg().history_for(m) is h for m in h.members)]
    if hidden:
        s.problems.append(f"number: {sum(len(h.entries) for h in hidden)} steps are on no slider")
    s.jump(0, "to the start")
    s.jump(n // 2, "to the middle")
    s.jump(n, "to the end")
    if state() != final:
        s.problems.append("place or mesh: the end isn't as it was before the jumps")
    want = steps()
    bpy.ops.ed.undo_push(message="before")
    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        if C.object.mode == "OBJECT":
            s.jump(0, "to the start again")
            bpy.ops.ed.undo_push(message="Hindsight jump")       # in the background datarec.push_undo leaves it to the test
            bpy.ops.ed.undo()
            settle()
            if steps() != want or state() != final:
                s.problems.append("undo: one Ctrl+Z after the jump doesn't give the end back")
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False
    ROWS.append(f"{kind} {mode} {through} [{names}]: " + ("; ".join(s.problems)[:230] or "right"))
    assert not s.problems


def labels(name):
    """What a person sees who selects this object: the steps on its slider."""
    activate(bpy.data.objects[name])
    h = runtime.history_of(bpy.data.objects[name])
    assert (runtime.scrub_info(C) or {"len": 0})["len"] == len(h.entries)
    return [str(e.meta.get("label")) for e in h.entries]


def hint(name):
    """The object that the menu, the sidebar tab and the header's popover name as the one with the strokes on this
    object's mesh, in Object and in Sculpt Mode. All six say the same; None: no such line."""
    ob, said = bpy.data.objects[name], []
    activate(ob)
    for mode in ("SCULPT", "OBJECT"):
        H.enter(ob, mode)
        for place in (ui_menu.HINDSIGHT_MT_history, ui_panel.VIEW3D_PT_hindsight, header.VIEW3D_PT_hindsight_popover):
            layout = mock.MagicMock()
            for part in ("row", "column", "box", "split"):
                getattr(layout, part).return_value = layout
            place.draw(types.SimpleNamespace(layout=layout), C)
            text = " ".join(c.kwargs.get("text", "") for c in layout.label.call_args_list)
            found = re.search(r"Strokes on this shared mesh are in the history of (\S+)\.( |$)", text)
            said.append((mode, place.__name__, found and found[1]))
    assert len({s[2] for s in said}) == 1, said
    return said[0][2]


def alt_d(s, place):
    def dup():
        activate(bpy.data.objects["Head"])
        bpy.ops.object.duplicate(linked=True)
        C.active_object.location = place
    s.op("Alt+D", dup, None)


def move(s, name, place):
    s.op(f"move {name}", lambda: setattr(bpy.data.objects[name], "location", place))


def strokes(s, *who):
    """Strokes by these objects in turn; the shape before the first and after each."""
    shapes = [coords(bpy.data.objects[who[0]])]
    for i, name in enumerate(who):
        s.enter(name, "SCULPT")
        s.stroke(name, i + 1)
        s.enter(name, "OBJECT")
        shapes.append(coords(bpy.data.objects[name]))
    assert len(set(shapes)) == len(shapes)
    return shapes


def test_a_slider_moves_its_own_object_only():
    """The copy was moved before it was sculpted: its strokes are on Head's slider and in the global history, its
    menu says so, and neither slider moves the other object."""
    s = Session("own")
    move(s, "Head", (0, 0, 1))
    alt_d(s, (0, 3, 1))
    for y in (4, 5, 6):
        move(s, "Head.001", (0, y, 1))
    assert hint("Head.001") is None and hint("Head") is None       # no strokes yet
    shapes = strokes(s, "Head.001", "Head.001")
    final = state()
    assert labels("Head") == ["Change", "Draw", "Draw"], labels("Head")
    assert labels("Head.001") == ["Change"] * 3, labels("Head.001")
    assert hint("Head.001") == "Head" and hint("Head") is None
    activate(bpy.data.objects["Head"])
    for pos, at, shape in ((2, 1, 1), (1, 1, 0), (0, 0, 0), (3, 1, 2)):
        s.jump(pos, f"Head to {pos}")
        now = state()
        assert now["Head"][0] == (0, 0, at) and now["Head"][2] == shapes[shape], pos
        assert now["Head.001"][0] == (0, 6, 1), (pos, now["Head.001"][0])
    activate(bpy.data.objects["Head.001"])
    for pos, y in ((1, 4), (0, 3), (3, 6)):
        s.jump(pos, f"the copy to {pos}")
        now = state()
        assert now["Head.001"][0] == (0, y, 1) and now["Head"] == final["Head"], (pos, now["Head.001"][0], now["Head"][0])
    runtime.set_global(C, True)
    assert hint("Head.001") is None
    n = s.length()
    for pos in (n - 2, 0, n):
        s.jump(pos, f"global to {pos}")
    assert state() == final
    assert not s.problems, s.problems
    runtime.set_global(C, False)
    assert hint("Head.001") == "Head"
    bpy.data.objects["Head.001"].data = bpy.data.objects["Head"].data.copy()
    assert hint("Head.001") is None        # a mesh of its own


def test_three_objects_on_one_mesh_have_one_recorder():
    """Each was moved before anyone sculpted: the strokes of all three are on one slider, whoever makes them."""
    s = Session("own")
    names = ["Head", "Head.001", "Head.002"]
    for i, name in enumerate(names):
        if i:
            alt_d(s, (0, 3, 1 + i))      # each in a place of its own from the start
        move(s, name, (i, 3, 1))
    shapes = strokes(s, "Head", "Head.002", "Head.001", "Head", "Head.002")
    final = state()
    assert [labels(n).count("Draw") for n in names] == [5, 0, 0], [labels(n) for n in names]
    activate(bpy.data.objects["Head"])
    for pos in (5, 3, 1, 0, 6):
        s.jump(pos, f"Head to {pos}")
        assert state()["Head"][2] == shapes[max(pos - 1, 0)], f"shape at {pos}"
    assert state() == final
    assert not s.problems, s.problems


def test_first_stroke_when_only_the_copy_was_read():
    """Sculpt Mode reads the mesh of the object it is on: the first stroke on a copy is a step, not its owner's baseline."""
    s = Session("own")
    move(s, "Head", (0, 0, 1))
    alt_d(s, (0, 3, 1))
    move(s, "Head.001", (0, 4, 1))
    s.enter("Head.001", "SCULPT")
    runtime._STATES.pop(runtime.obj_uid(bpy.data.objects["Head"]))
    s.stroke("Head.001", 1)
    s.enter("Head.001", "OBJECT")
    activate(bpy.data.objects["Head"])
    for pos in (0, 2):
        s.jump(pos, f"to {pos}")
    assert not s.problems, s.problems


def test_copy_sculpted_before_head_has_a_history():
    """Head never touched, two strokes on its copy, Head moved, a stroke on Head: three strokes on one slider.
    EXPECTED FAILURE, #526 (the same before #513): two objects record the mesh. Nothing is lost."""
    s = Session("own")
    alt_d(s, (0, 3, 0))
    strokes(s, "Head.001", "Head.001")
    move(s, "Head", (0, 0, 1))
    s.enter("Head", "SCULPT")
    s.stroke("Head", 3)
    s.enter("Head", "OBJECT")
    seen = {n: labels(n) for n in ("Head", "Head.001")}
    ROWS.append(f"copy first: {seen}")
    assert not s.problems, s.problems
    counts = sorted(ls.count("Draw") for ls in seen.values())
    assert counts != [0, 3], "#526 is cured: ask for [0, 3] here"
    assert counts == [1, 2], seen


def test_a_copy_sculpted_first_gets_its_own_list_when_it_moves():
    """Head moved, Alt+D, a stroke on the copy, then the copy moved: no slider moves the other object, and the stroke
    stays on Head's."""
    s = Session("own")
    move(s, "Head", (0, 0, 1))
    alt_d(s, (0, 3, 1))
    strokes(s, "Head.001")
    move(s, "Head.001", (0, 4, 1))
    obs = {n: bpy.data.objects[n] for n in ("Head", "Head.001")}
    seen = {n: labels(n) for n in obs}
    ROWS.append(f"sculpted, then moved: {seen}")
    kept, end = set(made()), state()
    for n, other in (("Head", "Head.001"), ("Head.001", "Head")):
        activate(obs[n])
        there = tuple(obs[other].location)
        for pos in (0, s.length()):
            runtime.goto(bpy.context, pos)
            settle()
            assert tuple(obs[other].location) == there, f"the slider of {n} moved {other}"
    assert set(made()) == kept and state() == end, "a step or a shape is lost"
    assert [seen[n].count("Draw") for n in obs] == [1, 0], seen
    assert hint("Head.001") == "Head", hint("Head.001")


def another_error(h, place, before):
    """The same step asks for points no join ever gave the mesh: that is a fault, and goes on as an error. 1 if so."""
    e, at = h.entries[place], h.cursor
    e.pack()
    whole, bad = e.blob, e.load()
    d = next(d for d in bad.deltas if d.idx.size)
    d.idx = d.idx + np.uint32(10_000_000)
    e.step = bad
    e.pack()
    try:
        runtime.goto(bpy.context, 0)
    except ValueError:
        assert h.cursor == at and state() == before, "the error left the position and the mesh apart"
        return 1
    finally:
        e.step, e.blob = None, whole
    return 0


def test_a_jump_stops_where_a_join_changed_the_shared_mesh():
    """A linked copy joined with another object with history, then strokes on both: the sliders say where they stop
    (#499) instead of failing, and nothing changes or is lost."""
    s = Session("own")
    move(s, "Head", (0, 0, 1))
    alt_d(s, (0, 3, 1))
    move(s, "Head.001", (0, 3, 2))
    activate(bpy.data.objects["Head"])
    bpy.ops.object.duplicate(linked=False)
    e = bpy.context.active_object.name
    settle()
    s.mark()
    strokes(s, e, "Head.001")
    activate(bpy.data.objects["Head.001"])
    bpy.data.objects[e].select_set(True)
    joinsep.join_with_history(bpy.context)
    settle()
    s.mark()
    states = {n: runtime._STATES[runtime.obj_uid(bpy.data.objects[n])].counts for n in ("Head", "Head.001")}
    ROWS.append(f"after the join: {len(bpy.data.objects['Head'].data.vertices)} vertices, states {states}")
    strokes(s, "Head", "Head.001")
    kept, stopped, other = set(made()), 0, 0
    for n in ("Head", "Head.001"):
        activate(bpy.data.objects[n])
        h, before = runtime.history_of(bpy.data.objects[n]), state()
        at = h.cursor
        runtime._TOLD[:] = "", 0.0, False
        runtime.goto(bpy.context, 0)
        settle()
        ROWS.append(f"{n} from {at} to {h.cursor}: {runtime._TOLD[0]!r}")
        if h.cursor:
            stopped += 1
            assert h.cursor == at and state() == before, f"{n}: the jump stopped and changed something"
            assert runtime._TOLD[0].startswith("You can't go back past step "), runtime._TOLD[0]
            other += another_error(h, int(runtime._TOLD[0].split("step ")[1].split(".")[0]) - 1, before)
        runtime.goto(bpy.context, at)
        settle()
        assert h.cursor == at and set(made()) == kept, f"{n}: a step is lost"
    assert stopped, "no jump stopped: #499 is cured for joins, ask for the shapes here"
    assert other == stopped, "a step that asks for points no join ever gave was answered as if a join had taken them"


if __name__ == "__main__":
    for t in (test_a_slider_moves_its_own_object_only, test_three_objects_on_one_mesh_have_one_recorder,
              test_first_stroke_when_only_the_copy_was_read, test_copy_sculpted_before_head_has_a_history,
              test_a_copy_sculpted_first_gets_its_own_list_when_it_moves,
              test_a_jump_stops_where_a_join_changed_the_shared_mesh):
        H.run(t)
    for mode_ in MODES:
        for kind_ in KINDS:
            for through_ in ("Head", "Head.001"):
                t = functools.partial(case, kind_, mode_, through_)
                t.__name__ = f"test_{kind_}_{mode_}_{through_}"
                H.run(t)
    print("\n".join(ROWS), file=sys.stderr)     # last: run_tests.py shows the end of what a red file says
    H.finish()
