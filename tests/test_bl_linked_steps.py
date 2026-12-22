"""#513: two objects on one mesh (Alt+D), everything recorded: a jump never records a step and never cuts one.

Moving the slider of a linked copy after two strokes left 2 of 9 steps and put both objects in one place.
Each case makes changes through the original and the copy, notes every datablock after each of them, then
goes to the start, the middle and the end, and takes the last jump back with Blender's own undo.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import functools
import traceback
import bmesh
import bpy
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, joinsep, runtime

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
    """Every step by its number, on whatever slider it is."""
    return {e.seq: str(e.meta.get("label")) for h in runtime.reg().all() for e in h.entries}


def applied():
    """Per object: the numbers of its steps that the sliders stand after."""
    out = {}
    for h in runtime.reg().all():
        for e in h.entries[:h.cursor]:
            out.setdefault(e.target, set()).add(e.seq)
    return out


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
        self.marks.append((applied(), state()))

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
        """Every object is as it was after some operation at which the same steps of it were applied."""
        now, cur = state(), applied()
        places = [s[n][0] for s in (now,) for n in sorted(s)]
        if len(set(places)) != len(places):
            self.problems.append(f"place: {what} all at {places[0]}")
        if set(now) not in [set(s) for _c, s in self.marks]:      # (Global: before Alt+D there is one object)
            self.problems.append(f"object name: {what} {sorted(now)}")
            return
        for name, got in now.items():
            uid = datarec.idmap.uid_of(bpy.data.objects[name])
            fits = [s[name] for c, s in self.marks if name in s and c.get(uid) == cur.get(uid)]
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
    n = (runtime.scrub_info(C) or {"len": 0})["len"]
    assert runtime.use_global(C) or n == len(h.entries), (n, len(h.entries))
    return [str(e.meta.get("label")) for e in h.entries]


def moved_copy(mode="own"):
    """Head moved, Alt+D, the copy moved three times (steps of its own), two strokes on the copy."""
    s = Session(mode)
    s.op("move Head", lambda: setattr(bpy.data.objects["Head"], "location", (0, 0, 1)))

    def dup():
        activate(bpy.data.objects["Head"])
        bpy.ops.object.duplicate(linked=True)
        C.active_object.location = (0, 3, 1)
    s.op("Alt+D", dup, None)
    for y in (4, 5, 6):
        s.op(f"move the copy to {y}", lambda y=y: setattr(bpy.data.objects["Head.001"], "location", (0, y, 1)))
    s.enter("Head.001", "SCULPT")
    s.stroke("Head.001", 1)
    s.stroke("Head.001", 2)
    s.enter("Head.001", "OBJECT")
    return s


def test_strokes_on_a_moved_copy_are_on_its_slider():
    """The strokes are the copy's newest steps: whoever selects the copy sees them, and so does whoever selects Head."""
    s = moved_copy()
    seen = {n: labels(n) for n in ("Head.001", "Head")}
    ROWS.append(f"moved copy: {seen}")
    final = state()
    for name in ("Head.001", "Head"):
        assert seen[name] == ["Change"] * 4 + ["Draw"] * 2, (name, seen[name])
    for name in ("Head.001", "Head"):
        activate(bpy.data.objects[name])
        n = s.length()
        for pos in (n - 1, n - 2, n // 2, 0, n):
            s.jump(pos, f"{name} to {pos}")
        assert state() == final, name
    runtime.set_global(C, True)
    n = s.length()
    for pos in (n - 2, 0, n):
        s.jump(pos, f"global to {pos}")
    assert state() == final
    assert not s.problems, s.problems


def test_three_objects_on_one_mesh_have_one_list():
    """Each was moved before anyone sculpted: the strokes of all three are one line of steps, whoever makes them."""
    s = Session("own")
    names = ["Head", "Head.001", "Head.002"]

    def dup():
        activate(bpy.data.objects["Head"])
        bpy.ops.object.duplicate(linked=True)
        C.active_object.location = (0, 3, 1 + i)      # each in a place of its own from the start
    for i, name in enumerate(names):
        if i:
            s.op("Alt+D", dup, None)
        s.op(f"move {name}", lambda: setattr(bpy.data.objects[name], "location", (i, 3, 1)))
    for i, name in enumerate(("Head", "Head.002", "Head.001", "Head", "Head.002")):
        s.enter(name, "SCULPT")
        s.stroke(name, i + 1)
        s.enter(name, "OBJECT")
    final = state()
    for name in names:
        assert labels(name) == ["Change"] * 3 + ["Draw"] * 5, (name, labels(name))
        for pos in (7, 5, 3, 0, 8):
            s.jump(pos, f"{name} to {pos}")
        assert state() == final, name
    assert not s.problems, s.problems


def test_first_stroke_when_only_the_copy_was_read():
    """Sculpt Mode reads the mesh of the object it is on: the first stroke on a copy is a step, not its owner's baseline."""
    s = Session("own")
    s.op("move Head", lambda: setattr(bpy.data.objects["Head"], "location", (0, 0, 1)))
    s.op("Alt+D", lambda: (activate(bpy.data.objects["Head"]), bpy.ops.object.duplicate(linked=True)), None)
    s.op("move the copy", lambda: setattr(bpy.data.objects["Head.001"], "location", (0, 4, 1)))
    s.enter("Head.001", "SCULPT")
    runtime._STATES.pop(runtime.obj_uid(bpy.data.objects["Head"]))
    s.stroke("Head.001", 1)
    s.enter("Head.001", "OBJECT")
    for pos in (0, 3):
        s.jump(pos, f"to {pos}")
    assert not s.problems, s.problems


if __name__ == "__main__":
    H.run(test_three_objects_on_one_mesh_have_one_list)
    H.run(test_first_stroke_when_only_the_copy_was_read)
    H.run(test_strokes_on_a_moved_copy_are_on_its_slider)
    for mode_ in MODES:
        for kind_ in KINDS:
            for through_ in ("Head", "Head.001"):
                t = functools.partial(case, kind_, mode_, through_)
                t.__name__ = f"test_{kind_}_{mode_}_{through_}"
                H.run(t)
    print("\n".join(ROWS), file=sys.stderr)     # last: run_tests.py shows the end of what a red file says
    H.finish()
