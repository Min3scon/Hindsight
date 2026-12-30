"""#1018, #1028: Ctrl+Z to where no recorded step is makes no step: not by itself, not by the timer. What a person does
next is one step; a move of the slider and a save first keep what the undo brought as one step "Undo in Blender"."""
import os, shutil, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests import test_bl_crash_objects as T
from tests.t1_real_undo import RealUndo
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, persistence, prefs, runtime
from hindsight.core.types import SETTINGS

C, O = bpy.context, bpy.ops


def ids():
    return {(h.uid, e.seq): str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}


def made(before):
    now = ids()
    assert not before.keys() - now.keys(), ("steps lost", [before[k] for k in before.keys() - now.keys()])
    return [now[k] for k in now.keys() - before.keys()]


def places():
    return len(runtime._groups(frozenset(runtime._visible_uids())))


# --- three random walks of moves, strokes, slider moves and undos (Global Undo on and off), as they were found

def obj(n):
    return bpy.data.objects.get(n)


def pick(n):
    for o in bpy.data.objects:
        o.select_set(o.name == n)
    C.view_layer.objects.active = obj(n)


def add(n, x):
    O.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(x, 0, 0))
    C.object.name = n


def stroke(n, k=1.13):
    for v in list(obj(n).data.vertices)[:12]:
        v.co = v.co * k
    obj(n).data.update()
    obj(n).update_tag()


def move(n):
    obj(n).location.z += 1


def delete(n):
    pick(n)
    O.object.delete()


def mat(n):
    obj(n).data.materials.append(bpy.data.materials.new("M"))


def quick(n):
    move(n)
    C.view_layer.update()
    O.ed.undo_push(message="move")
    stroke(n)


def edit_mode(n):
    pick(n)
    O.object.mode_set(mode="EDIT")
    O.mesh.select_all(action="SELECT")
    O.transform.translate(value=(0, 0, .5))


def dup(n, new):
    pick(n)
    O.object.duplicate(linked=True)
    C.object.name = new
    C.object.location.y += 3


START = [(add, "X", 5), (add, "Y", 8), (stroke, "X"), (stroke, "Y", 0.8)]
ROWS = {6: [(delete, "X"), 2, (move, "X"), "switch", "undo", "undo", (move, "Y"), "redo", 5],
        17: [(dup, "X", "D"), "undo", 4, 3, (dup, "X", "D"), 2, (move, "X"), "undo", "switch", "undo", 4],
        36: ["undo", (move, "X"), 2, (move, "X"), 3, "switch", "undo", "undo", (dup, "X", "D"), 2, "undo", "redo", "undo", "undo"],
        137: [(stroke, "Y"), (mat, "Y"), 2, "undo", 1, "undo", "undo", "undo", "undo"],
        52: [(quick, "X"), (mat, "X"), "undo", "undo", (edit_mode, "X")]}


def here(n):
    """The step the slider is at in n's history, and what the scene shows of n"""
    o = obj(n)
    h = runtime.history_of(o) if o is not None else None
    if h is None or not h.cursor:
        return None
    mesh = None if datarec.mesh_owned_elsewhere(o) or o.mode == "EDIT" else [round(x, 3) for v in o.data.vertices for x in v.co]
    return h.entries[h.cursor - 1], ([round(x, 3) for x in o.location] + [s.material and s.material.name for s in o.material_slots], mesh)


def row(acts):
    L.fresh_scene()
    edit, was = C.preferences.edit, (datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0])
    datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = lambda message="": bool(O.ed.undo_push(message=message)), True
    edit.use_global_undo = C.scene.hindsight.use_global = True
    try:
        L.track_all()
        O.ed.undo_push(message="start")
        at = []                                      # (step, what it showed when it was made)
        for a in START + acts:
            n, by_hand, shown = ids(), isinstance(a, tuple), [*filter(None, map(here, ("X", "Y", "D")))]
            if a == "switch":
                edit.use_global_undo = not edit.use_global_undo
            elif by_hand:
                a[0](*a[1:])
                C.view_layer.update()
                O.ed.undo_push(message=a[0].__name__)
                L.tick_like(a[0].__name__)
            elif isinstance(a, int):
                runtime.global_goto(C, a, True)
            else:
                getattr(O.ed, a)()
            look()
            if by_hand:
                new = ids().keys() - n.keys()
                assert new, (a, "is no step")
                if a[0] in (move, stroke, mat, edit_mode):
                    at.append(here(a[1]))
            else:
                assert set(made(n)) <= ({"Undo in Blender"} if isinstance(a, int) else set()), (a, "made", made(n))
                assert not made(n) or not all(any(e is x[0] and was == x[1] for e, was in at) for x in shown), (a, "a step that holds nothing")
            assert len(bpy.data.materials) < 2, (a, "a second material")
        n = ids()
        for g in (*range(places(), 1, -1), *range(2, places() + 1)):
            runtime.global_goto(C, g, True)
            look()
            for now in filter(None, map(here, ("X", "Y", "D"))):
                for e, (loc, mesh) in at:
                    if e is now[0]:
                        assert loc == now[1][0], (g, e.meta.get("label"), "place", loc, now[1][0])
                        assert None in (mesh, now[1][1]) or mesh == now[1][1], (g, e.meta.get("label"), "another shape")
        assert set(made(n)) <= {"Undo in Blender"} and len(made(n)) < 2, made(n)
    finally:
        edit.use_global_undo = True
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = was


def test_row_6():
    row(ROWS[6])


def test_row_17():
    row(ROWS[17])


def test_row_36():
    row(ROWS[36])


def test_row_137():
    """A material the slider made again is the same one after Ctrl+Z: no second one, no step"""
    row(ROWS[137])


def test_row_52():
    """What a person does next in Edit Mode holds the values Ctrl+Z changed too"""
    row(ROWS[52])


# --- in a sculpt or paint mode

def weights(v):
    C.object.vertex_groups[0].add(list(range(20)), v, "REPLACE")
    C.object.data.update()


def painted(v):
    weights(v)
    runtime._STROKE_SEEN.add(runtime.obj_uid(C.object))


def beside(mode, scope, stroke, then):
    """Three strokes, the last without an entry on Blender's undo, and Ctrl+Z: beside every step. then() may make steps."""
    H.fresh()
    prefs.FORCE["record_scope"] = scope
    o = H.make_mesh(500, name="O")
    o.vertex_groups.new(name="G").add(list(range(50)), 0.5, "REPLACE")
    C.view_layer.objects.active = o
    if scope == "EVERYTHING":
        L.track_all()
    look()
    uid = runtime.obj_uid(o)

    def seen():                                      # the timer after a change, waited for
        C.view_layer.update()
        runtime._DIRTY[uid] = 0.0
        look()
    u, wait = RealUndo(), runtime.DEBOUNCE
    runtime.DEBOUNCE = 0
    try:
        O.object.mode_set(mode=mode)
        look()
        O.ed.undo_push(message="mode")
        for i in (1, 2, 3):
            n = ids()
            stroke(i)
            seen()
            assert len(made(n)) == 1, ("stroke", i, made(n))
            if i < 3:
                O.ed.undo_push(message="stroke")
        n = ids()
        O.ed.undo()
        C.view_layer.update()
        look()
        assert not made(n), ("the undo made", made(n))
        then()
        seen()
        return made(n)
    finally:
        runtime.DEBOUNCE = wait
        u.close()


def sculpted(i):
    H.fake_stroke(C.object, i)
    runtime._STROKE_SEEN.add(runtime.obj_uid(C.object))


def test_weights_by_an_operator_are_a_step():
    for scope in ("STROKES", "EVERYTHING"):
        steps = beside("WEIGHT_PAINT", scope, lambda i: painted(i / 10), lambda: weights(0.77))
        assert len(steps) == 1, (scope, steps)


def test_a_filter_is_a_step():
    for scope in ("STROKES", "EVERYTHING"):
        def filt():
            was = [v.co.copy() for v in C.object.data.vertices]
            assert O.sculpt.mesh_filter(type="INFLATE", strength=1.0) == {"FINISHED"}
            assert was != [v.co for v in C.object.data.vertices], "the filter changed nothing"
        steps = beside("SCULPT", scope, sculpted, filt)
        assert len(steps) == 1, (scope, steps)


def test_a_slider_move_in_object_mode_keeps_what_the_undo_showed():
    """Two quick strokes are one step, Ctrl+Z shows the first of them: no step holds it until the slider moves."""
    def quick(i):
        sculpted(i)
        if i == 3:
            O.ed.undo_push(message="first")
            sculpted(4)
            O.ed.undo_push(message="second")

    for scope in ("SCULPT", "EVERYTHING"):
        for mode in ("SCULPT", "OBJECT"):
            def back():
                O.object.mode_set(mode=mode)
                C.view_layer.update()
                look()
                shown, h = H.snapshot(C.object), runtime.history_of(C.object)
                runtime.goto(C, 1)
                runtime.goto(C, len(h.entries))
                H.assert_same(H.snapshot(C.object), shown, f"{scope}, {mode}: what the undo showed")
            steps = beside("SCULPT", scope, quick, back)
            assert steps == ["Undo in Blender"], (scope, mode, steps)


def test_a_save_keeps_it_once():
    path = os.path.join(T.TMP, "quiet.blend")
    for scope in ("SCULPT", "EVERYTHING"):
        for mode in ("SCULPT", "OBJECT"):
            def saved():
                O.object.mode_set(mode=mode)
                look()
                for _ in range(2):
                    O.wm.save_as_mainfile(filepath=path)
                    look()
            steps = beside("SCULPT", scope, sculpted, saved)
            assert steps == ["Undo in Blender"], (scope, mode, steps)
            shown = H.snapshot(C.object)
            T.opened(path)
            look()
            H.assert_same(H.snapshot(C.object), shown, f"{scope}, {mode}: opened")
            for g in (0, places() if runtime.use_global() else len(runtime.history_of(C.object).entries)):
                runtime.goto(C, g)
                look()
            H.assert_same(H.snapshot(C.object), shown, f"{scope}, {mode}: at the end")


def test_a_change_of_a_mesh_the_slider_made_again():
    """#1059: Ctrl+Z takes an added object, the slider makes it again with a new mesh at another address (the old one is
    held here, so it never repeats by luck). What a person does first with it is one step, and going back undoes it."""
    def in_edit_mode():
        O.object.mode_set(mode="EDIT")
        O.mesh.select_all(action="SELECT")
        O.transform.translate(value=(0, 0, 1))
        O.object.mode_set(mode="OBJECT")

    def moved():
        for v in C.object.data.vertices:
            v.co.y += 1
        C.object.data.update()
    for i, act in enumerate((moved, lambda: O.object.transform_apply(scale=False, rotation=False), in_edit_mode)):
        L.fresh_scene()
        C.scene.hindsight.use_global = True
        L.track_all()
        look()
        O.ed.undo_push(message="start")
        O.mesh.primitive_uv_sphere_add(segments=8, ring_count=5, location=(3, 5, 0))
        C.object.name = "N"
        C.view_layer.update()
        L.tick_like("add")
        look()
        O.ed.undo_push(message="add")
        was = obj("N").data.as_pointer()
        O.ed.undo()
        C.view_layer.update()
        look()
        assert obj("N") is None, "Ctrl+Z takes it"
        held = [bpy.data.meshes.new("held") for _ in range(40)]
        runtime.global_goto(C, places(), True)
        look()
        assert obj("N").data.as_pointer() != was, ("the bad case is played", len(held))
        pick("N")
        C.view_layer.objects.active = obj("N")
        C.view_layer.update()
        n, shape = ids(), [tuple(v.co) for v in obj("N").data.vertices]
        act()
        C.view_layer.update()
        L.tick_like("act")
        look()
        assert [tuple(v.co) for v in obj("N").data.vertices] != shape, i
        assert len(made(n)) == 1, (i, "one step", made(n))
        runtime.global_goto(C, places() - 1, True)
        assert [tuple(v.co) for v in obj("N").data.vertices] == shape, (i, "back before it")


def test_objects_made_by_a_timer():
    """#1028: they have no entry on Blender's undo: one Ctrl+Z takes them all away, and no step says so."""
    for whole in (True, False):
        L.fresh_scene()
        C.scene.hindsight.use_global = whole
        L.track_all()
        look()
        for _ in range(2):
            obj("A").location.x += 1
            L.tick_like("move")
            look()
            O.ed.undo_push(message="move")
        for i in range(3):
            o = bpy.data.objects.new("T%d" % i, bpy.data.meshes.new("T%d" % i))
            C.scene.collection.objects.link(o)
            C.view_layer.update()
            L.tick_like("add")
            look()
            o.location.x = i + 1
            L.tick_like("move")
            look()
        n = ids()
        O.ed.undo()
        datarec._DIRTY.update(dict.fromkeys(datarec.tracked_uids(), 0.0))
        datarec.commit("Change")
        look()
        assert obj("T0") is None and not made(n), (whole, made(n))


# --- a file holds what Ctrl+Z showed: opened again it is right at every place

def put(kind, i):
    """X as act i leaves it"""
    if kind == "value":
        obj("X").location.x = i
    else:
        for v in obj("X").data.vertices[:6]:
            v.co.y = 10 + i
        obj("X").data.update()
        obj("X").update_tag()
    C.view_layer.update()


def shown():
    return round(obj("X").location.x, 3), [round(v.co.y, 3) for v in obj("X").data.vertices[:6]]


def act(kind, i, was):
    put(kind, i)
    was[i] = shown()
    O.ed.undo_push(message="act")
    L.tick_like("act")
    look()


def undone(kind, path):
    """Two quick acts in one step, each with its entry on Blender's undo, and Ctrl+Z: the first shows, and is no step"""
    L.fresh_scene()
    SETTINGS.crash_recovery = "INTERRUPTED"
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    L.track_all()
    add("X", 0)
    O.ed.undo_push(message="start")
    L.tick_like("start")
    look()
    was = {0: shown()}
    O.wm.save_as_mainfile(filepath=path)
    put(kind, 1)
    was[1] = shown()
    O.ed.undo_push(message="act")
    act(kind, 2, was)
    n = ids()
    O.ed.undo()
    look()
    assert shown() == was[1] and not made(n), (kind, shown(), made(n))
    return was


def right(path, order, was, what):
    """Opened again: the scene and every place from the last down are what they were, and no step is lost or made"""
    n = ids()
    T.opened(path)
    look()
    end = places()
    for g in (None, *range(end, end - len(order), -1), *range(end - len(order) + 1, end + 1)):
        if g is not None:
            runtime.global_goto(C, g, True)
            look()
        i = order[0 if g is None else end - g]
        assert shown() == was[i], (what, "place", g, "of", end, "holds", shown(), "not", was[i])
        assert not made(n), (what, "place", g, "made", made(n))


def turned_off(path):
    H.hindsight.unregister()
    try:
        O.wm.save_mainfile()
    finally:
        H.hindsight.register()


WAYS = {"save": lambda p: O.wm.save_mainfile(), "save as": lambda p: O.wm.save_as_mainfile(filepath=p),
        "a copy": lambda p: O.wm.save_as_mainfile(filepath=p, copy=True),
        "incremental": lambda p: O.wm.save_mainfile(incremental=True), "turned off": turned_off}


def test_a_save_keeps_what_ctrl_z_showed():
    wrong = []
    for kind in ("value", "mesh"):
        for way, save in WAYS.items():
            path = os.path.join(T.TMP, "shown.blend")
            was, n = undone(kind, path), ids()
            other = path[:-6] + " 2.blend"
            save(other)
            look()
            steps = made(n)
            O.wm.save_mainfile()
            look()
            try:
                assert steps == made(n) == ["Undo in Blender"], (kind, way, "made", steps, made(n))
                right(other if way in ("save as", "a copy") else bpy.data.filepath, [1, 2, 0], was, (kind, way))
            except AssertionError as e:
                wrong.append(e.args[0])
    assert not wrong, wrong


def test_saved_and_a_crash_after_more_acts():
    wrong = []
    for kind in ("value", "mesh"):
        path = os.path.join(T.TMP, "crash.blend")
        was = undone(kind, path)
        O.wm.save_mainfile()
        look()
        for i in (3, 4):
            act(kind, i, was)
        persistence.current_journal().flush()
        try:
            with T.mock.patch.object(persistence, "_left", lambda: None):
                right(path, [4, 3, 1, 2, 0], was, kind)
        except AssertionError as e:
            wrong.append(e.args[0])
    assert not wrong, wrong

def did(fn, *a):
    """One act of a person and the timer after it: the labels of its new steps"""
    n = ids()
    fn(*a)
    C.view_layer.update()
    O.ed.undo_push(message="act")
    L.tick_like("act")
    runtime._tick_once()
    datarec.tick()
    return made(n)


def held_scene(before=None):
    L.fresh_scene()
    C.preferences.edit.use_global_undo = C.scene.hindsight.use_global = True
    datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = lambda message="": bool(O.ed.undo_push(message=message)), True
    O.mesh.primitive_cube_add()
    C.object.name = "X"
    O.ed.undo_push(message="cube")
    if before:
        before()
        O.ed.undo_push(message="before")
    L.track_all()


def to(z):
    obj("X").location.z = z


def look_x():
    return round(obj("X").location.z, 2), obj("X").data.polygons[0].use_smooth


def walk(want):
    """The last places from the end back and forward again"""
    n = places()
    for i in list(range(len(want))) + list(range(len(want)))[::-1]:
        runtime.goto(C, n - i)
        assert look_x() == want[i], (i, look_x(), want[i])


def test_an_act_back_to_what_is_held_is_a_step():
    was = datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0]
    try:
        held_scene(O.object.shade_smooth)
        assert did(to, 1.0)
        O.ed.undo()
        O.ed.undo()
        assert look_x() == (0.0, False), look_x()
        assert len(did(O.object.shade_smooth)) >= 1
        assert look_x() == (0.0, True)
        walk([(0.0, True)])
        held_scene()
        O.ed.undo_push(message="start")
        assert did(to, 5.0)
        to(1.0)                         # two quick acts: one step
        O.ed.undo_push(message="move")
        assert did(O.object.shade_smooth)
        O.ed.undo()
        assert look_x() == (1.0, False), look_x()
        assert len(did(O.object.shade_smooth)) == 2      # what the undo showed, then the act
        walk([(1.0, True), (1.0, False), (1.0, True), (5.0, False)])
        assert len(did(O.object.shade_flat)) == 1
    finally:
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = was


def test_frames_do_not_leave_what_the_undo_showed():
    was = datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0]
    try:
        held_scene()
        O.ed.undo_push(message="start")
        assert did(to, 5.0)
        O.object.shade_smooth()
        O.ed.undo_push(message="smooth")
        assert did(to, 1.0)
        O.ed.undo()
        assert look_x()[0] == 5.0, look_x()
        runtime.IN_HANDLER[0] = True
        try:
            runtime.global_goto(C, 1, True)
            runtime.global_goto(C, places(), True)
        finally:
            runtime.IN_HANDLER[0] = False
        z = look_x()[0]
        assert did(to, 3.0 if z == 5.0 else 5.0), z
    finally:
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = was


def undone_after(mode):
    """#1136: X looks the same at both ends of a jump: Ctrl+Z of a stroke on another object after it isn't taken for the
    undo of the jump, the jump's own is."""
    was = datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0]
    try:
        held_scene(lambda: O.mesh.primitive_grid_add(x_subdivisions=4, y_subdivisions=4))
        runtime.set_global(C, False)
        C.view_layer.objects.active = obj("X")
        assert did(to, 0.5) and did(to, 0.0)
        uid, push = runtime.history_of(obj("X")).uid, datarec.push_undo
        place = lambda: runtime.reg().histories[uid].cursor
        far, steps = place(), ids().keys()
        # a text says which side of the jump Blender stands on
        datarec.push_undo = lambda message="": (bpy.data.texts.new("jump"), push(message))[1]
        runtime.goto(C, far - 2)
        near = place()
        assert near == far - 2 and look_x()[0] == 0.0, (near, far, look_x())
        C.view_layer.objects.active = obj("Grid")
        if mode != "OBJECT":
            O.object.mode_set(mode=mode)
            O.ed.undo_push(message="mode")
        if mode == "SCULPT":
            assert O.sculpt.mesh_filter(type="RANDOM", strength=1.0) == {"FINISHED"}
        elif mode == "EDIT":
            O.mesh.select_all(action="SELECT")
            O.transform.translate(value=(0, 0, 1))
            O.ed.undo_push(message="stroke")
        else:
            obj("Grid").location.z = 1.0
            O.ed.undo_push(message="stroke")
        L.tick_like("stroke")
        assert place() == near and steps <= ids().keys(), ("stroke", place(), near)

        def step(back):
            getattr(O.ed, back)()
            L.tick_like(back)
            want = near if "jump" in bpy.data.texts else far
            assert (place(), look_x()[0], steps <= ids().keys()) == (want, 0.0, True), (mode, back, place(), want, look_x())
        n = 0
        while "jump" in bpy.data.texts:
            step("undo")
            n += 1
        assert n > 1, "the first Ctrl+Z takes the stroke alone"
        for back in ["redo"] * n + ["undo"] * n:
            step(back)
    finally:
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = was


def test_a_stroke_undone_after_a_jump_nobody_can_see():
    undone_after("OBJECT")


def test_the_same_in_edit_mode():
    undone_after("EDIT")


def test_the_same_in_sculpt_mode():
    undone_after("SCULPT")



try:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (len(sys.argv) < 2 or not sys.argv[0].endswith(".py") or sys.argv[1] in name):
            H.run(fn)
finally:
    shutil.rmtree(T.TMP, ignore_errors=True)
H.finish()
