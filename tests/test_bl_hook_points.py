"""#773: a Hook the slider brings back holds its points, its rest position and its centre."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy, bmesh
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

C = bpy.context


def start(kind="MESH"):
    L.fresh_scene()
    if kind == "MESH":
        ob = bpy.data.objects["A"]
    else:
        d = bpy.data.lattices.new("L") if kind == "LATTICE" else bpy.data.curves.new("L", "CURVE")
        if kind == "CURVE":
            d.dimensions = "3D"
            d.splines.new("POLY").points.add(5)
            for i, p in enumerate(d.splines[0].points):
                p.co = (i, 0, 0, 1)
        ob = bpy.data.objects.new("L", d)
        C.collection.objects.link(ob)
        if kind == "LATTICE":
            v = bpy.data.objects.new("V", bpy.data.objects["A"].data.copy())
            C.collection.objects.link(v)
            v.modifiers.new("Lattice", "LATTICE").object = ob
    L.track_all()
    for o in C.selected_objects:
        o.select_set(False)
    C.view_layer.objects.active = ob
    ob.select_set(True)
    return ob


def labels(h, n=0):
    return [h.step(i).label for i in range(n, len(h.entries))]


def look(ob):
    """Every hook, and where the points go when what it follows is moved."""
    ob = bpy.data.objects[ob]
    return [(m.name, m.object and m.object.name, m.subtarget, m.vertex_group, tuple(m.vertex_indices),
             np.round([x for r in m.matrix_inverse for x in r], 4).tolist(), np.round(m.center, 4).tolist())
            for m in ob.modifiers if m.type == "HOOK"] + shape(ob)


def shape(ob):
    """Where the points are when what each hook follows is moved (a lattice: the points of the mesh in it)."""
    follow = {m.object for m in ob.modifiers if m.type == "HOOK" and m.object}
    if not follow:
        return []
    was = {o: o.location.copy() for o in follow}        # one place for all: the Empty has a history of its own
    for o in follow:
        o.location = (1, 2, 5)
    C.view_layer.update()
    e = (bpy.data.objects["V"] if ob.type == "LATTICE" else ob).evaluated_get(C.evaluated_depsgraph_get())
    out = [np.round(v.co, 3).tolist() for v in e.to_mesh().vertices]
    e.to_mesh_clear()
    for o in follow:
        o.location = was[o]
    C.view_layer.update()
    return out


def edit(ob, fn):
    C.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    sel = {"MESH": bpy.ops.mesh, "CURVE": bpy.ops.curve, "LATTICE": bpy.ops.lattice}[ob.type]
    sel.select_all(action="SELECT")
    fn()
    bpy.ops.object.mode_set(mode="OBJECT")


def play(ob, states, n0):
    """Own history to every place and back, from both sides."""
    h = runtime.history_of(ob)
    n = len(h.entries)
    assert n - n0 == len(states) - 1, ("steps", n - n0, len(states) - 1, labels(h))
    for p in [*range(n, n0 - 1, -1), *range(n0, n + 1), n0, n]:
        runtime._goto_history(h, p, True)
        C.view_layer.update()
        assert look(ob.name) == states[p - n0], (p, look(ob.name), states[p - n0])
        datarec.tick(flush=True)
        assert len(h.entries) == n, "a jump makes no step"


def run(kind, ops):
    ob = start(kind)
    n0 = len(h.entries) if (h := runtime.history_of(ob)) else 0
    states = [look(ob.name)]
    for label, fn in ops:
        fn(ob)
        L.tick_like(label)
        states.append(look(ob.name))
        assert states[-1] != states[-2], label
    play(ob, states, n0)
    return ob


def hook(ob):
    edit(ob, bpy.ops.object.hook_add_newob)


def assign(ob):
    m = ob.modifiers[0]
    m.vertex_indices_set([0, 2, 3])
    ob.update_tag()


def moved_reset(ob):
    ob.modifiers[0].object.location.x += 2
    C.view_layer.update()
    edit(ob, lambda: bpy.ops.object.hook_reset(modifier=ob.modifiers[0].name))


def recenter(ob):
    C.scene.cursor.location = (3, 2, 1)
    edit(ob, lambda: bpy.ops.object.hook_recenter(modifier=ob.modifiers[0].name))


def order(ob):
    ob.modifiers.move(1, 0)


def test_points_come_back():
    for kind in ("MESH", "CURVE", "LATTICE"):
        run(kind, [("hook", hook), ("assign", assign), ("reset", moved_reset), ("recenter", recenter), ("two", hook),
                   ("order", order), ("remove", lambda ob: ob.modifiers.remove(ob.modifiers[0]))])


def some(ob, idx):
    """Only these points selected, from Object Mode."""
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    for i in idx:
        ob.data.vertices[i].select = True
    bpy.ops.object.mode_set(mode="EDIT")


def test_operators_in_edit_mode():
    """Hook, Assign, Reset, Recenter, Remove in one visit, a deletion between: one step each, right at every place."""
    ob = start()
    h, name = runtime.history_of(ob), lambda: ob.modifiers[0].name
    n0 = len(h.entries) if h else 0
    states = [look("A")]
    some(ob, [0, 1, 2])

    def did(label, fn):
        before = labels(runtime.history_of(ob)) if runtime.history_of(ob) else []
        assert fn() == {"FINISHED"}, label
        L.tick_like(label)
        assert labels(runtime.history_of(ob)) == [*before, label], (label, labels(runtime.history_of(ob)))
        states.append(look("A"))
    did("hook", bpy.ops.object.hook_add_newob)
    some(ob, [2, 3])
    L.tick_like("select")
    did("assign", lambda: bpy.ops.object.hook_assign(modifier=name()))
    some(ob, [2])
    L.tick_like("select")
    did("Delete", lambda: bpy.ops.mesh.delete(type="VERT"))
    bpy.ops.mesh.select_all(action="SELECT")
    L.tick_like("select")
    did("assign again", lambda: bpy.ops.object.hook_assign(modifier=name()))
    ob.modifiers[0].object.location.x += 2
    C.view_layer.update()
    did("reset", lambda: bpy.ops.object.hook_reset(modifier=name()))
    C.scene.cursor.location = (3, 2, 1)
    did("recenter", lambda: bpy.ops.object.hook_recenter(modifier=name()))
    did("remove", lambda: bpy.ops.object.hook_remove(modifier=name()))
    n = len(runtime.history_of(ob).entries)
    bpy.ops.object.mode_set(mode="OBJECT")
    L.tick_like("Toggle Edit Mode")
    assert len(runtime.history_of(ob).entries) == n, labels(runtime.history_of(ob))
    h = runtime.history_of(ob)
    for p in [*range(n, n0 - 1, -1), *range(n0, n + 1)]:
        runtime._goto_history(h, p, True)
        got = [x for x in look("A") if isinstance(x, tuple)]
        assert got == [x for x in states[p - n0] if isinstance(x, tuple)], (p, got, states[p - n0])
        datarec.tick(flush=True)
        assert len(h.entries) == n, "a jump makes no step"


def test_vertex_group():
    def group(ob):
        ob.vertex_groups.new(name="G").add([1, 2], 1.0, "REPLACE")
        e = bpy.data.objects.new("E", None)
        C.collection.objects.link(e)
        m = ob.modifiers.new("Hook", "HOOK")
        m.object, m.vertex_group = e, "G"
    run("MESH", [("group", group), ("remove", lambda ob: ob.modifiers.remove(ob.modifiers[0]))])


def test_object_comes_back():
    ob = start()
    C.scene.hindsight.use_global = True
    hook(ob)
    L.tick_like("hook")
    from hindsight.core import globaltl
    want, g = look("A"), globaltl.global_length(runtime.reg(), runtime._visible_uids())
    bpy.data.objects.remove(ob)
    L.tick_like("Delete")
    runtime.global_goto(C, g, True)
    C.view_layer.update()
    assert look("A") == want, (look("A"), want)


def test_bone():
    def bone(ob):
        a = bpy.data.objects.new("Arm", bpy.data.armatures.new("Arm"))
        C.collection.objects.link(a)
        C.view_layer.objects.active = a
        bpy.ops.object.mode_set(mode="EDIT")
        b = a.data.edit_bones.new("B")
        b.head, b.tail = (0, 0, 0), (0, 0, 1)
        bpy.ops.object.mode_set(mode="OBJECT")
        m = ob.modifiers.new("Hook", "HOOK")
        m.object, m.subtarget = a, "B"
        m.vertex_indices_set([1, 2])
        C.view_layer.update()
        a.pose.bones["B"].location.x = 1        # the bone stands elsewhere than when it was hooked
        C.view_layer.update()
    run("MESH", [("bone", bone), ("remove", lambda ob: ob.modifiers.remove(ob.modifiers[0]))])


def test_deleted_points_are_no_step():
    ob = start()
    hook(ob)
    L.tick_like("hook")
    h = runtime.history_of(ob)
    n, had = len(h.entries), look("A")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.data.vertices[0].select = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.delete(type="VERT")
    L.tick_like("Delete")
    bpy.ops.object.mode_set(mode="OBJECT")
    L.tick_like("Toggle Edit Mode")
    now = look("A")
    assert now != had
    runtime._goto_history(h, n, True)
    assert look("A") == had
    runtime._goto_history(h, len(h.entries), True)
    assert look("A") == now
    assert len(h.entries) == n + 1, labels(h, n)


def test_global_and_file():
    ob = start()
    C.scene.hindsight.use_global = True
    hook(ob)
    L.tick_like("hook")
    want, name = look("A"), ob.modifiers[0].object.name
    path = os.path.join(tempfile.mkdtemp(), "h.blend")
    for again in (False, True):
        from hindsight.core import globaltl
        g = globaltl.global_length(runtime.reg(), runtime._visible_uids())
        runtime.global_goto(C, g - 1, True)
        assert not look("A") and name not in C.scene.objects
        runtime.global_goto(C, g, True)
        C.view_layer.update()
        assert look("A") == want, (again, look("A"), want)
        if not again:
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            C.view_layer.update()


def test_older_record():
    ob = start()
    hook(ob)
    L.tick_like("hook")
    ob.modifiers[0].strength = 0.5
    L.tick_like("strength")
    h = runtime.history_of(ob)
    k = ("object", "mod:" + ob.modifiers[0].name)
    for e in range(len(h.entries)):             # as the version before wrote it
        for r in h.step(e).records:
            if k[1] in r.changes:
                r.changes[k[1]] = tuple({a: b for a, b in v.items() if a != "nested"} if isinstance(v, dict) else v
                                        for v in r.changes[k[1]])
    want, n = look("A")[0], len(h.entries)
    for p in (n - 1, n):
        runtime._goto_history(h, p, True)
        datarec.tick(flush=True)
        L.tick_like("nothing")
        assert look("A")[0] == want and len(h.entries) == n, "it keeps its points, no step"
    assign(ob)
    L.tick_like("assign")
    assert len(h.entries) == n + 1, "a change after it is recorded"


def _hooked(ob, points):
    e = bpy.data.objects.new("E" + ob.name, None)
    bpy.context.collection.objects.link(e)
    m = ob.modifiers.new("Hook", "HOOK")
    m.object = e
    m.vertex_indices_set(points)


def _one_mesh(use_global, ids=""):
    """A and B (a linked duplicate), each with a Hook on points 0 to 3."""
    L.fresh_scene()
    a = bpy.data.objects["A"]
    a.modifiers.clear()
    for o in [o for o in bpy.data.objects if o != a]:
        bpy.data.objects.remove(o)
    b = bpy.data.objects.new("B", a.data)
    bpy.context.collection.objects.link(b)
    for o in (a, b):
        _hooked(o, [0, 1, 2, 3])
    for o, i in zip((a, b), ids):
        o[idmap.UID_PROP] = i * 16      # they are looked at in the order of their ids
    bpy.context.scene.hindsight.use_global = use_global
    bpy.context.view_layer.objects.active = a
    L.track_all()
    L.tick_like("start")
    return a, b


def _steps():
    return {n: labels(h) if (h := runtime.history_of(bpy.data.objects[n])) else [] for n in "ABC" if n in bpy.data.objects}


def _points(n):
    return tuple(bpy.data.objects[n].modifiers["Hook"].vertex_indices)


def _pick(ob, idx):
    bpy.ops.mesh.select_all(action="DESELECT")
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    for i in idx:
        bm.verts[i].select = True
    bm.select_flush(True)
    bmesh.update_edit_mesh(ob.data)


def test_one_mesh_two_hooks():
    """F1: a point deleted on A renumbers B's Hook too: that goes with A's step, B gets none (B's points stay as they are when A's slider moves)."""
    for use_global in (False, True):
        a, b = _one_mesh(use_global)
        n = _steps()
        bpy.ops.object.mode_set(mode="EDIT")
        _pick(a, [0])
        bpy.ops.mesh.delete(type="VERT")
        L.tick_like("Delete")
        bpy.ops.object.mode_set(mode="OBJECT")
        L.tick_like("Tab")
        now = _steps()
        assert len(now["A"]) == len(n["A"]) + 1 and now["B"] == n["B"], (use_global, n, now)
        h = runtime.history_of(a)
        for at, want in ((len(h.entries) - 1, (0, 1, 2, 3)), (len(h.entries), (0, 1, 2))) * 2:
            runtime._goto_history(h, at, True)
            L.tick_like("look")
            assert _points("A") == want, (use_global, at, _points("A"), _points("B"))
            assert _steps() == now, (use_global, at, _steps())


def test_undo_redo_in_edit_mode():
    """F2: Ctrl+Z and Ctrl+Shift+Z of a deletion in Edit Mode renumber the Hook again: no step."""
    def did(label, fn, push=True):
        fn()
        if push:
            bpy.ops.ed.undo_push(message=label)      # Blender's own first, then Hindsight looks
            datarec.finish_operation(label)
        for _ in range(2):
            C.view_layer.update()
            runtime._tick_once()
            datarec.tick(flush=True)

    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        a, b = _one_mesh(False)
        bpy.data.objects.remove(b)
        did("start", lambda: None)
        did("Tab", lambda: bpy.ops.object.mode_set(mode="EDIT"))
        did("Select", lambda: _pick(a, [0]))
        did("Delete", lambda: bpy.ops.mesh.delete(type="VERT"))
        want = _steps()
        did("undo", bpy.ops.ed.undo, False)
        did("redo", bpy.ops.ed.redo, False)
        did("Tab", lambda: bpy.ops.object.mode_set(mode="OBJECT"))
        h = runtime.history_of(bpy.data.objects["A"])
        assert _steps() == want and h.cursor == len(h.entries), (want, _steps(), h.cursor)
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False


def test_edited_through_either_object():
    """F4: one mesh, a Hook on A, B and C: a visit is one step in all, whoever is edited and whoever is looked at first."""
    for editor, ids, use_global in [(e, i, g) for e in "AB" for i in ("12", "21") for g in (False, True)]:
        case = editor, ids, use_global
        a, b = _one_mesh(use_global, ids)
        c = bpy.data.objects.new("C", a.data)
        bpy.context.collection.objects.link(c)
        _hooked(c, [1, 2, 3, 5])
        L.track_all()
        L.tick_like("start")
        ob, n = bpy.data.objects[editor], _steps()
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.mode_set(mode="EDIT")
        L.tick_like("Tab")
        _pick(ob, [0])
        bpy.ops.mesh.delete(type="VERT")
        L.tick_like("Delete")
        ob.update_from_editmode()       # as a save in Edit Mode does
        L.tick_like("Save")
        bpy.ops.object.mode_set(mode="OBJECT")
        L.tick_like("Tab")
        now = _steps()
        assert {k: len(v) - len(n[k]) for k, v in now.items()} == {"A": 1, "B": 0, "C": 0}, (case, n, now)
        h = runtime.history_of(a)
        end = len(h.entries)
        for at, want in ((end - 1, (0, 1, 2, 3)), (end, (0, 1, 2))) * 2:
            runtime._goto_history(h, at, True)
            L.tick_like("look")
            assert _points("A") == want, (case, at, _points("A"), _points("B"), _points("C"))
            assert _steps() == now, (case, at, _steps())


def test_undo_over_a_visit():
    """F5: Ctrl+Z over Assign and Tab, and back: no step is made and none is lost."""
    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        for back in (1, 2):
            a, b = _one_mesh(False)
            bpy.data.objects.remove(b)
            bpy.ops.ed.undo_push(message="start")
            for label, fn in (("Tab", lambda: bpy.ops.object.mode_set(mode="EDIT")), ("Select", lambda: _pick(a, [0])), ("Delete", lambda: bpy.ops.mesh.delete(type="VERT")),
                              ("Tab", lambda: bpy.ops.object.mode_set(mode="OBJECT")), ("Assign", lambda: (a.modifiers["Hook"].vertex_indices_set([4, 5]), a.update_tag()))):
                fn()
                bpy.ops.ed.undo_push(message=label)
                datarec.finish_operation(label)
                L.tick_like("look")
            want = _steps()
            assert want["A"][-2:] == ["Delete", "Assign"], want
            for go in [bpy.ops.ed.undo] * back + [bpy.ops.ed.redo] * back:
                go()
                for _ in range(2):
                    C.view_layer.update()
                    runtime._tick_once()
                    datarec.tick(flush=True)
                assert _steps() == want, (back, go, want, _steps())
            h = runtime.history_of(bpy.data.objects["A"])
            assert h.cursor == len(h.entries) and _points("A") == (4, 5), (back, h.cursor, _points("A"))
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False


def test_points_in_another_order():
    """F3: Sort Elements > Reverse leaves the points in falling order, written back they are in rising order: no step."""
    a, b = _one_mesh(False)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.sort_elements(type="REVERSE", elements={"VERT"})
    L.tick_like("Sort")
    bpy.ops.object.mode_set(mode="OBJECT")
    L.tick_like("Tab")
    h, want = runtime.history_of(a), _steps()
    for at in (len(h.entries) - 1, len(h.entries)):
        runtime._goto_history(h, at, True)
        L.tick_like("look")
        assert _steps() == want, (at, want, _steps())
    assert sorted(_points("A")) == [4, 5, 6, 7]


def _no_steps_in_edit_mode(after):
    """One mesh, a Hook on points 0 to 3, Edit Mode steps off: Tab, the real Assign of points 4 and 5, after()."""
    was, runtime.SETTINGS.edit_steps_max = runtime.SETTINGS.edit_steps_max, 0
    try:
        a, b = _one_mesh(False)
        bpy.data.objects.remove(b)
        n, center = len(_steps()["A"]), list(a.modifiers["Hook"].center)
        bpy.ops.object.mode_set(mode="EDIT")
        L.tick_like("Tab")
        _pick(a, [4, 5])
        bpy.ops.object.hook_assign(modifier="Hook")
        L.tick_like("Assign")
        after(a)
        assert len(_steps()["A"]) == n + 1, _steps()
        h = runtime.history_of(a)
        for at, want in ((n, (0, 1, 2, 3)), (n + 1, (4, 5))) * 2:
            runtime._goto_history(h, at, True)
            L.tick_like("look")
            assert _points("A") == want and (list(a.modifiers["Hook"].center) == center) == (at == n), (at, _points("A"))
            assert len(_steps()["A"]) == n + 1, _steps()
    finally:
        runtime.SETTINGS.edit_steps_max = was


def _out(a):
    bpy.ops.object.mode_set(mode="OBJECT")
    L.tick_like("Tab")


def test_assign_is_one_step():
    """F6: Blender's Assign moves the centre too: the points are in the same step."""
    _no_steps_in_edit_mode(_out)


def test_slider_in_the_visit_keeps_the_assign():
    """F7: the slider to the start and back, still in Edit Mode."""
    def slide(a):
        h = runtime.history_of(a)
        for at in (0, len(h.entries)):
            runtime._goto_history(h, at, True)
            L.tick_like("look")
        assert _points("A") == (4, 5), _points("A")
        if a.mode == "EDIT":
            _out(a)
    _no_steps_in_edit_mode(slide)


if __name__ == "__main__":
    for t in (test_points_come_back, test_operators_in_edit_mode, test_vertex_group, test_object_comes_back, test_bone, test_deleted_points_are_no_step, test_global_and_file, test_older_record,
              test_one_mesh_two_hooks, test_undo_redo_in_edit_mode, test_edited_through_either_object, test_undo_over_a_visit, test_points_in_another_order,
              test_assign_is_one_step, test_slider_in_the_visit_keeps_the_assign):
        H.run(t)
    H.finish()
