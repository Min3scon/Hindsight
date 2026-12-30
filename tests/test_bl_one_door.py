"""#309: a step that can't be crossed (locked, unknown, damaged) or read just now, met by everything that looks at steps."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ast
import copy
import itertools
import pathlib
import re
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, guard, runtime
from hindsight.core.history import BODIES, Entry, History
from hindsight.core.native import ENGINE
from hindsight.core.step import WALL, with_encoding
from hindsight.core.types import DATA, DELTA
from tests import t1_gate_lib as L, t1_ops as T, test_bl_join as J
from tests.t1_real_undo import RealUndo
from tests.test_bl_no_silent_loss_outside import change_outside, reopen, saved
from tests.test_bl_outside_backup import NAME, setup

C = bpy.context
AT = 3          # the step of the table that can't be crossed, of 6
NEWER = 200     # an encoding no build knows yet


def eq(a, b):
    return set(a) == set(b) and all(np.array_equal(a[k], b[k]) for k in a)


def obj():
    return bpy.data.objects[NAME]


def once(owner, name, error, when=lambda *a: True):
    """owner.name raises error the first time it is called for what `when` picks; returns what puts it back (and says
    whether it was raised)."""
    real, hit = getattr(owner, name), []

    def f(*a, **k):
        if not hit and when(*a):
            hit.append(1)
            raise error
        return real(*a, **k)
    setattr(owner, name, staticmethod(f) if owner is History else f)

    def back():
        setattr(owner, name, staticmethod(real) if owner is History else real)
        return bool(hit)
    return back


def failing(back, f, *a):
    """The name of the error f(*a) ends in, or "". The planted one must have been raised."""
    said = ""
    try:
        f(*a)
    except Exception as x:
        said = type(x).__name__
    finally:
        fired = back()
    assert fired, "the planted error was never raised"
    return said


def test_nothing_but_the_door_loads_a_step():
    got = []
    root = pathlib.Path(runtime.__file__).parents[1]
    for p in root.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        other = {id(c.func) for c in ast.walk(tree) if isinstance(c, ast.Call) and (c.args or c.keywords)}
        got += [f"{p.relative_to(root).as_posix()}" for x in ast.walk(tree)
                if isinstance(x, ast.Attribute) and x.attr == "load" and id(x) not in other]
    assert got == ["core/history.py"], got


def spoil(h, kind):
    e = h.entries[AT]
    e.pack()
    if kind == "damaged":
        e.blob, e.sound = e.blob[:len(e.blob) // 2], None
        return
    e.blob, e.step = with_encoding(e.blob, WALL if kind == "locked" else NEWER), None
    h.unknown += 1


def join():
    H.enter(obj(), "OBJECT")
    other = H.make_mesh(300, name="Other")
    bpy.ops.object.select_all(action="DESELECT")
    other.select_set(True)
    obj().select_set(True)
    C.view_layer.objects.active = obj()
    bpy.ops.object.join()


def duplicate():
    H.enter(obj(), "OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    obj().select_set(True)
    bpy.ops.object.duplicate()
    C.view_layer.objects.active = obj()


def slide(everything):
    C.scene.hindsight.use_global = everything
    try:
        for p in (0, 99, 2, 5, 0):
            runtime.goto(C, p)
    finally:
        C.scene.hindsight.use_global = False


ACTIONS = {"stroke": lambda: H.fake_stroke(obj(), 50, n=80), "undo": lambda: bpy.ops.ed.undo(),
           "redo": lambda: (bpy.ops.ed.undo(), bpy.ops.ed.redo()), "slider": lambda: slide(False),
           "global slider": lambda: slide(True), "join": join, "duplicate": duplicate, "save": lambda: None}


def test_every_action_beside_before_and_after_every_such_step():
    path, truth = saved("table", False, 6)
    bad = []
    for kind, pos, act in itertools.product(("locked", "unknown", "damaged"), (0, AT, AT + 1, 9), ACTIONS):
        guard.reset()
        ob, h = reopen(path)
        C.view_layer.objects.active = ob
        datarec.set_tracked(ob, True)
        # what Blender's undo goes back over is on the position's side of the step: a jump (an undo step in Object
        # Mode) or a stroke
        jump = pos <= AT and act in ("undo", "redo")
        H.enter(ob, "OBJECT" if jump else "SCULPT")
        if jump:
            runtime.goto(C, AT - pos)
        u, err, want = RealUndo(), "", dict(enumerate(truth))
        for s in (11, 12, 13) if pos > AT else ():
            u.op(f"stroke {s}", lambda: H.fake_stroke(obj(), s, n=80))
            runtime.commit(obj())
            want[h.cursor] = H.snapshot(obj())
        runtime.goto(C, pos)
        n = len(h.entries)
        for e in h.entries:
            e.pack()
        spoil(h, kind)
        kept = [e.to_bytes() for e in h.entries]
        try:
            if act in ("undo", "redo"):
                ACTIONS[act]()
            else:
                u.op(act, ACTIONS[act])
            if act == "stroke":
                runtime.commit(obj())
            L.tick_like("later")
            if act == "save":
                bpy.ops.wm.save_as_mainfile(filepath=path + "2.blend")
                reopen(path + "2.blend")
            h = runtime.history_of(obj())
            if act == "stroke" and len(h.entries) > n:      # its own step: undone again
                runtime.goto(C, n)
        except Exception as x:
            err = f"{type(x).__name__}: {x}"[:90]
        finally:
            u.close()
        off, m = [f[0] for f in guard.failed()], h.cursor
        # at 4 the undone stroke is from before a jump in Sculpt Mode: the mesh is put back, the position stays
        if act in ("undo", "redo") and m != {(0, "undo"): AT, (AT, "undo"): 0, (9, "undo"): 8}.get((pos, act), pos):
            err += " undo went to the wrong place"
        # a change recorded past the step, or before one nobody has seen the damage of yet, replaces the steps after the
        # position, as in every history
        replaces = act in ("stroke", "join") and (pos > AT or kind == "damaged")
        n = pos if replaces else n
        gone = [i for i in range(n) if i >= len(h.entries) or h.entries[i].to_bytes() != kept[i]]
        unrecorded = act in ("stroke", "join") and (not replaces or len(h.entries) != n)
        if err or off or gone or not (unrecorded or m <= n and eq(H.snapshot(obj()), want[m])):
            bad.append(f"{kind} at {pos}, {act}: at {m} of {len(h.entries)} {err} off {off} gone {gone}")
    guard.reset()
    assert not bad, f"{len(bad)}: " + "; ".join(bad)


def test_blenders_undo_beside_a_locked_step():
    """K"""
    bad = []
    for mode, track, to in (("SCULPT", True, 4), ("SCULPT", False, 4), ("OBJECT", True, 4), ("OBJECT", True, 2)):
        path, _s = saved("undo", False, 3)
        change_outside(path, 98, 97)
        ob, h = reopen(path)
        C.view_layer.objects.active = ob
        datarec.set_tracked(ob, track)
        H.enter(ob, mode)
        guard.reset()
        truth, u = {h.cursor: H.snapshot(ob)}, RealUndo()
        try:
            for s in (11, 12, 13):
                u.op(f"stroke {s}", lambda: H.fake_stroke(obj(), s, n=80))
                runtime.commit(obj())
                truth[h.cursor] = H.snapshot(obj())
            n = len(h.entries)
            runtime.goto(C, to)
            for way in ("undo", "undo", "redo", "undo"):
                getattr(bpy.ops.ed, way)()
                off = [f[0] for f in guard.failed()]
                L.tick_like("later")
                if off or len(h.entries) != n or h.cursor not in truth or not eq(H.snapshot(obj()), truth[h.cursor]):
                    bad.append((mode, track, to, way, h.cursor, len(h.entries), n, off))
        finally:
            u.close()
            guard.reset()
    assert not bad, bad


def test_a_short_lack_of_memory_is_no_damage():
    """M: the step is read again the next time."""
    for topo, step in ((False, 1), (True, 1)):
        _p, truth = saved("memory", topo)
        h, n = runtime.history_of(obj()), len(truth) - 1
        for e in h.entries:
            e.pack()
        back = once(Entry, "load", MemoryError("planted"), lambda e: e is h.entries[step]) if topo else \
            once(ENGINE, "apply_steps", MemoryError("planted"))        # the engine crosses packed strokes by itself
        failing(back, runtime.goto, C, 0)
        assert eq(H.snapshot(obj()), truth[h.cursor]), h.cursor
        for p in (0, n, 0):
            runtime.goto(C, p)
            assert h.cursor == p and eq(H.snapshot(obj()), truth[p]), (topo, p, h.cursor)


def shift(name, dx):
    me = bpy.data.objects[name].data
    me.vertices[0].co.x += dx
    me.update()


def test_a_failed_jump_of_an_object_that_left_its_mesh():
    """L: the jump fails at the first stroke of the mesh it left; the link undone, one change, one step back."""
    setup()
    a, b = H.make_mesh(300, name="A"), H.make_mesh(300, name="B")
    for o in (a, b):
        datarec.set_tracked(o, True)
    L.tick_like("start")
    for i in range(3):
        shift("B", 0.5 + i)
        runtime.commit(b, full=True)
    shift("A", 50.0)
    runtime.commit(a, full=True)
    own = H.snapshot(b)
    b.data = a.data
    L.tick_like("link")
    h = runtime.history_of(b)
    assert failing(once(History, "_cross", MemoryError("planted"), lambda e, *x: e is h.entries[2]),
                   runtime._goto_history, h, 0, True)
    runtime._goto_history(h, 3, True)
    assert eq(H.snapshot(b), own)
    shift("B", 7.0)
    runtime.commit(b, full=True)
    runtime._goto_history(h, len(h.entries) - 1, True)
    assert eq(H.snapshot(b), own)


def test_a_failed_jump_over_a_switch_of_mesh():
    """L, second case"""
    h = switched()
    n = len(h.entries)
    for k in (0, 1):
        runtime._goto_history(h, n, True)
        failing(once(History, "_cross", MemoryError("planted"), lambda e, *x: e is h.entries[k]),
                runtime._goto_history, h, 0, True)
        runtime._goto_history(h, 0, True)
        assert h.cursor == 0, (k, h.cursor)


def switched():
    """E's history: a grab in Edit Mode, the change of mesh, a move of a vertex."""
    def link_data():
        bpy.data.objects["E"].data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def move_a_vertex():
        shift("E", 0.25)
        return {"FINISHED"}
    L.Run([T.edit("E", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))), T.leave_edit("E"),
           T.duplicate("B", linked=True), T.Op("E.data = B.data", link_data, ["E"]), T.delete(["B", "B.001"]),
           T.Op("a script moves a vertex of E's mesh", move_a_vertex, ["E"])])
    h = runtime.history_of(bpy.data.objects["E"])
    assert [bool((e.meta.get("extra") or {}).get("mesh")) for e in h.entries] == [False, True, False], "one step for each act"
    return h


def seen(h, pos):
    """What E is at a place of its history: which mesh it uses, where it is, the mesh's shape."""
    runtime._goto_history(h, pos, True)
    e = bpy.data.objects["E"]
    assert h.cursor == pos, (pos, h.cursor)
    return e.data.name, e.location.x, H.snapshot(e)


def same(a, b):
    return a[:2] == b[:2] and eq(a[2], b[2])


def older_switch(h, at):
    """Behind the change of mesh at `at` the step an older build made there and older files hold: both meshes, no records."""
    step = h.entries[at].load()
    was, now = next(r.changes["data"] for r in step.records if r.adapter == "rna" and "data" in r.changes)
    e = copy.copy(step)
    e.kind, e.records = DATA, []
    e.extra = {"mesh": "switched", "_snapshots": {"before": BODIES[was].to_snapshot(), "after": step.extra["_snapshots"][now]}}
    e = Entry(e)
    e.stamp = now
    h.entries.insert(at + 1, e)
    h.cursor, h._span = h.cursor + 1, None


def test_no_memory_for_the_switch_ahead_while_a_change_is_recorded():
    """Nothing is switched off or cut, no jump writes over the change, and it is recorded when there is memory again."""
    h = switched()
    guard.reset()
    at, n = 1, len(h.entries)
    end, there = seen(h, n), seen(h, at)
    assert end[0] != there[0], "the change of mesh is ahead"
    e, kept, real = bpy.data.objects["E"], [x.to_bytes() for x in h.entries], Entry.load
    switch, x = h.entries[at], e.location.x
    C.view_layer.objects.active = e
    e.location.x = x + 3.0

    def load(entry):
        if entry is switch:
            raise MemoryError("planted")
        return real(entry)
    Entry.load = load
    try:
        L.tick_like("move")
        runtime.goto(C, 0)
        assert not guard.failed(), guard.failed()
        assert h.cursor == at and [x.to_bytes() for x in h.entries] == kept and e.location.x == x + 3.0
    finally:
        Entry.load = real
    datarec.flush_pending()
    assert not guard.failed() and h.cursor == len(h.entries) > n and [x.to_bytes() for x in h.entries[:n]] == kept
    for pos, want in ((at, there), (n, end), (len(h.entries), (there[0], x + 3.0, there[2])), (at, there)):
        assert same(seen(h, pos), want), pos


def test_a_switch_of_mesh_that_lacks_a_mesh_is_damaged():
    """Q, an older file's switch step: one mesh gone, plain data where the two should be, or another kind of step: the
    jump stops beside it. A whole one is crossed, and E has the mesh and the shape it had without it."""
    h = switched()
    end, start = seen(h, len(h.entries)), seen(h, 0)
    seen(h, len(h.entries))
    older_switch(h, 1)
    n, at = len(h.entries), 2
    assert datarec.is_switch(h.entries[at].meta) and same(seen(h, 0), start) and same(seen(h, n), end)
    e = h.entries[at]
    whole = e.load()
    snaps, bad = whole.extra["_snapshots"], []
    for name, value, kind in (("no after", {"before": snaps["before"]}, DATA),
                              ("no before", {"after": snaps["after"]}, DATA),
                              ("empty", {}, DATA), ("none", None, DATA), ("numbers", {"before": 5, "after": 5}, DATA),
                              ("a list", [1, 2], DATA), ("nothing in both", {"before": None, "after": None}, DATA),
                              ("another kind", {}, DELTA)):
        runtime._goto_history(h, n, True)
        step = copy.copy(whole)
        step.kind, step.extra = kind, {**whole.extra, "_snapshots": value}
        e.step, e.sound, unknown = step, None, h.unknown
        try:
            runtime._goto_history(h, 0, True)
            if (h.cursor, e.sound) != (at + 1, False) or "damaged" not in runtime._refused(h, 0):
                bad.append((name, h.cursor, e.sound))
        except Exception as x:
            bad.append((name, repr(x)))
        e.step, e.sound, h.unknown = whole, None, unknown
    assert not bad, bad
    assert same(seen(h, n), end) and same(seen(h, 0), start)


def test_values_after_a_failed_jump():
    """The jump went back over two moves before it failed: the next move is one step, from where the object is."""
    setup()
    ob = H.make_mesh(300, name="A")
    datarec.set_tracked(ob, True)
    L.tick_like("start")
    shift("A", 0.5)
    runtime.commit(ob, full=True)
    for x in (1.0, 2.0):
        ob.location.x = x
        L.tick_like("move")
    h = runtime.history_of(ob)
    n = len(h.entries)
    assert [e.kind for e in h.entries[-2:]] == [DATA, DATA] and h.entries[n - 3].kind != DATA
    assert failing(once(History, "_cross", MemoryError("planted"), lambda e, *x: e is h.entries[n - 3]),
                   runtime._goto_history, h, 0, True) == "MemoryError"
    assert (h.cursor, ob.location.x) == (n, 2.0)
    ob.location.y = 7.0
    L.tick_like("move")
    assert (h.cursor, len(h.entries)) == (n + 1, n + 1), (h.cursor, len(h.entries))
    for p, want in ((n, (2.0, 0.0)), (n - 1, (1.0, 0.0)), (n + 1, (2.0, 7.0))):
        runtime._goto_history(h, p, True)
        assert tuple(ob.location[:2]) == want, (p, tuple(ob.location))


def test_no_memory_and_damage_name_the_same_step():
    _p, truth = saved("number", True)
    h, n = runtime.history_of(obj()), len(truth) - 1
    at = next(i for i, e in enumerate(h.entries) if i and e.kind != DELTA)      # the engine crosses the strokes
    whole = h.entries[at]
    for start, goal, beside in ((0, n, at), (n, 0, at + 1)):
        runtime.goto(C, start)
        for e in h.entries:
            e.pack()
        assert not failing(once(Entry, "load", MemoryError("planted"), lambda e: e is whole), runtime.goto, C, goal)
        memory = runtime._TOLD[0]
        assert h.cursor == beside and "memory" in memory, (h.cursor, memory)
        whole.sound, h.unknown = False, h.unknown + 1
        damaged = runtime._refused(h, goal)
        whole.sound, h.unknown = None, h.unknown - 1
        assert [re.findall(r"step (\d+)", x) for x in (memory, damaged)] == [[str(beside)]] * 2, (memory, damaged)


def test_writing_fails_after_another_object_is_written():
    """The strokes of two objects from before they were joined are in one history: going back, one of the objects is
    written, then the other raises."""
    a, _u, _v, _m, h, exp = J._setup()
    runtime._goto_history(h, 5, True)
    b = bpy.data.objects["B"]

    def right(k):
        return h.cursor == k and eq(H.snapshot(a), exp[k][0]) and eq(H.snapshot(b), exp[k][1])
    assert right(5), h.cursor
    seen = []
    back = once(runtime, "_write_body", OSError("planted"), lambda *x: seen.append(x[0]) or len(seen) == 2)
    assert failing(back, runtime._goto_history, h, 0, True) == "OSError"
    assert len(set(seen[:2])) == 2 and right(5), (seen, h.cursor)
    for k in (0, 5):
        runtime._goto_history(h, k, True)
        assert right(k), (k, h.cursor)


def test_no_memory_while_a_paused_change_is_recorded():
    """Turn On in the middle of the history: it says so, stays paused, and the next try records the change."""
    _p, truth = saved("paused", True)
    ob, h, n = obj(), runtime.history_of(obj()), len(truth) - 1
    runtime.goto(C, 1)
    runtime.turn_off(C, ob)
    H.fake_stroke(ob, 70, n=80)
    changed = H.snapshot(ob)
    for e in h.entries:
        e.pack()
    whole = next(e for e in h.entries[1:] if e.kind != DELTA)     # the engine crosses the strokes by itself
    back = once(Entry, "load", MemoryError("planted"), lambda e: e is whole)
    assert failing(back, runtime.turn_on, C, ob) == "MemoryError"
    assert not h.enabled and (h.cursor, len(h.entries)) == (1, n) and eq(H.snapshot(ob), changed)
    runtime.turn_on(C, ob)
    assert h.enabled and (h.cursor, len(h.entries)) == (n + 1, n + 1), (h.cursor, len(h.entries))
    for p, want in ((n, truth[n]), (1, truth[1]), (n + 1, changed)):
        runtime.goto(C, p)
        assert eq(H.snapshot(ob), want), p


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_"):
            H.run(t)
    H.finish()
