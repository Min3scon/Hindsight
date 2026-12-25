"""#532: an undone step followed by a change stays in the list and is left again at the change: the last position is the
screen, every change is at a position, and the slider cuts no step."""
import contextlib, os, random, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime
from tests.test_bl_brought_back import size, steps
from tests.test_bl_jump_adds_nothing import KINDS, act
from tests.test_bl_position_true import C, Desk, another_mesh, join_other, multires_visit


def go(p, final=False):
    """One place of the slider, by the slider's own call (global_goto alone leaves out jump_ended: what a jump leaves on
    screen would count as a change, #500), and what the timer does after it"""
    before = steps()
    runtime.goto(C, p, final)
    C.view_layer.update()
    datarec.flush_pending()
    now = steps()
    cut = {u: [s for s in ids if s not in now.get(u, ())] for u, ids in before.items()}
    assert not any(cut.values()), f"position {p} cut the steps {cut}"


@contextlib.contextmanager
def desk(*names):
    d = Desk(names or ("Ball",), everywhere=True)
    C.scene.hindsight.use_global = True
    bpy.ops.ed.undo_push(message="Global history on")     # or Ctrl+Z to the start switches it off again
    try:
        yield d
    finally:
        d.close()


def back_by_undo(d, names, second="scale", undos=3):
    """Every object deleted at its step 1, its step 2 back by Blender's undo, one new step"""
    for kind in ("location", second):
        for name in names:
            d.change(kind, name)
    runtime.global_goto(C, len(names), True)
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    bpy.ops.object.delete()
    bpy.ops.ed.undo_push(message="Delete")
    datarec.finish_operation("Delete")
    d.native("undo", undos)
    d.native("redo")
    d.change("location", names[0])


def both_ways(d, names):
    bad, end = [], size()
    runtime.begin_drag()
    for p in (*range(end, -1, -1), *range(end + 1)):
        go(p)
        for n in names:
            h = d.hist(n)
            if h is not None and d.look(n) != d.truth.get((n, h._id(h.cursor))):
                bad.append(f"{n} at {p}, its step {h.cursor}")
    assert not bad, bad


def test_one_object_brought_back():
    for undos in (2, 3):
        with desk() as d:
            back_by_undo(d, ("Ball",), undos=undos)
            both_ways(d, ("Ball",))


def strayed(special):
    """A step after its Delete can't be crossed on the states alone: its state stays at that step, the cursor doesn't"""
    with desk() as d:
        back_by_undo(d, ("Ball",))
        special(bpy.data.objects["Ball"], d)
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Special")
        datarec.finish_operation("Special")
        d.learn()
        both_ways(d, ("Ball",))


def test_strayed_after_another_mesh():
    strayed(another_mesh)


def join_alone():
    with desk() as d:
        d.change("location")
        d.change("scale")
        join_other(bpy.data.objects["Ball"], d)
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Join")
        datarec.finish_operation("Join")
        d.learn()
        both_ways(d, ("Ball",))


def test_strayed_after_a_join():
    """Expected failure #609: the slider up over a join cuts the scene's step of it, without an undone Delete, too"""
    for run in (join_alone, lambda: strayed(join_other)):
        try:
            run()
        except AssertionError as e:
            assert "cut the steps" in str(e), e
            print("KNOWN #609:", e)
        else:
            raise AssertionError("#609 is cured: make this a normal test")


def test_strayed_after_multires():
    strayed(multires_visit)


def seen(d, name):
    ob = bpy.data.objects[name]
    return d.look(name), [m.name for m in ob.modifiers], [m and m.name for m in ob.data.materials]


def last_is_the_screen(d):
    """The marker is at the end, and the slider shows there what is on screen now; no step cut on the way"""
    names, end = [o.name for o in bpy.data.objects if o.type == "MESH"], size()
    now = {n: seen(d, n) for n in names}
    at = runtime._gpos(runtime._visible_uids(), runtime._groups(runtime._visible_uids()))
    assert at == end, f"the marker is at {at} of {end}"
    for p in (*range(end, -1, -1), *range(end + 1)):
        go(p, True)
    left = {n: seen(d, n) for n in now if n in C.scene.objects}
    assert left == now, f"at the end {[n for n in now if left.get(n) != now[n]]} not as on screen"


def operator(d, names, run, label):
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    C.view_layer.objects.active = bpy.data.objects[names[0]]
    run()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=label)
    datarec.finish_operation(label)


def deleted(d, *names):
    operator(d, names, bpy.ops.object.delete, "Delete")


def test_the_recipe():
    with desk() as d:
        d.change("location")
        n = size()
        deleted(d, "Ball")
        d.native("undo")
        d.change("location")
        assert size() == n + 2, f"{size()} positions, not the Delete and the change after it"
        last_is_the_screen(d)


def test_a_stroke_after_an_undone_delete():
    with desk() as d:
        d.change("location")
        n = size()
        deleted(d, "Ball")
        d.native("undo")
        d.change("stroke")
        assert size() == n + 2
        last_is_the_screen(d)


def test_a_stroke_after_undone_strokes_on_another_mesh():
    """With Record everything off too: what the slider shows last is what was on screen after the stroke"""
    H.fresh()
    a, b = (H.make_mesh(300, name=n, location=(x, 0, 0)) for n, x in (("A", -2), ("B", 2)))
    runtime.set_global(C, True)
    try:
        for i, ob in enumerate((a, b, a, b, a, a)):
            H.enter(ob, "SCULPT")
            H.fake_stroke(ob, i)
            assert H.commit(ob) is not None
        runtime.goto(C, 3)
        H.enter(b, "SCULPT")
        H.fake_stroke(b, 60)
        assert H.commit(b) is not None
        look = lambda: [[tuple(v.co) for v in o.data.vertices] for o in (a, b)]       # noqa: E731
        now, end = look(), size()
        assert runtime._gpos(runtime._visible_uids(), runtime._groups(runtime._visible_uids())) == end == 6
        go(0, True)
        go(end, True)
        assert look() == now, "the last position is not what was on screen"
    finally:
        runtime.set_global(C, False)


def undone_then_changed(prepare, delete, undo, change, names=("Ball",), saved=False, everywhere=True):
    """Something deleted by mistake, brought back, worked on: that work is the last position, and at every one of its own"""
    with desk(*names) as d:
        C.scene.hindsight.use_global = d.everywhere = everywhere
        d.change("stroke", names[-1])
        d.change("stroke", names[-1])
        prepare(d)
        delete(d)
        undo(d)
        was = steps()
        for _ in range(2):
            change(d)
            nothing_lost(was)
            h = d.hist("Ball")
            assert set(steps()[h.uid]) - set(was.get(h.uid, ())), "not recorded"
            was = steps()
            if everywhere:
                last_is_the_screen(d)
        if saved:
            path = os.path.join(tempfile.mkdtemp(), "undone.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
        last_is_the_screen(d) if everywhere else own_end_is_the_screen(d, "Ball")


def own_end_is_the_screen(d, name):
    """Global history off: the slider is the object's own"""
    C.view_layer.objects.active = bpy.data.objects[name]
    h, now = d.hist(name), seen(d, name)
    assert h.cursor == len(h.entries), f"at {h.cursor} of {len(h.entries)}"
    for p in (*range(h.cursor, -1, -1), *range(len(h.entries) + 1)):
        runtime.goto(C, p, True)
        assert name in C.scene.objects, f"gone at {p}"
    assert seen(d, name) == now, "not as on screen"


def nothing(d):
    pass


def delete_ball(d):
    deleted(d, "Ball")


def undo_once(d):
    d.native("undo")


def move_ball(d):
    d.change("location", "Ball")


HEAD = ("Ball", "Head")


def test_the_clicks():
    """Two strokes on the head, the ball deleted, Ctrl+Z, the ball moved"""
    undone_then_changed(nothing, delete_ball, undo_once, move_ball, HEAD)


def test_the_clicks_with_global_history_off():
    undone_then_changed(nothing, delete_ball, undo_once, move_ball, HEAD, everywhere=False)


def test_the_clicks_twice():
    def twice(d):
        delete_ball(d)
        undo_once(d)
        move_ball(d)
        delete_ball(d)
    undone_then_changed(nothing, twice, undo_once, move_ball, HEAD)


def test_the_clicks_with_two_objects_deleted():
    undone_then_changed(nothing, lambda d: deleted(d, "Ball", "Head"), undo_once, move_ball, HEAD)


def test_the_clicks_with_a_delete_in_the_outliner():
    """What the outliner's Delete does (it needs a window): the object goes, selected or not"""
    def outliner(d):
        operator(d, ("Head",), lambda: bpy.data.objects.remove(bpy.data.objects["Ball"]), "Delete")
    undone_then_changed(nothing, outliner, undo_once, move_ball, HEAD)


def test_the_clicks_with_the_slider_for_ctrl_z():
    undone_then_changed(nothing, delete_ball, lambda d: go(size() - 1, True), move_ball, HEAD)


def test_the_clicks_with_a_shape_key():
    """#532 as it was reported: back by the slider or Ctrl+Z, then the key's value, Apply All Transforms or its vertices"""
    def key(d):
        ob = bpy.data.objects["Ball"]

        def add():
            ob.shape_key_add(name="Basis")
            ob.shape_key_add(name="Up").value = 0.3
            ob.active_shape_key_index = 1
        d.change("location", "Ball")
        operator(d, ("Ball",), add, "Add Shape Key")
        d.learn()

    def value(d):
        def more():
            bpy.data.objects["Ball"].data.shape_keys.key_blocks["Up"].value += 0.2
        operator(d, ("Ball",), more, "Value")
        d.learn()

    def apply(d):
        d.change("scale", "Ball")
        operator(d, ("Ball",), bpy.ops.object.transform_apply, "Apply Object Transform")
        d.learn()

    def vertices(d):
        def up():
            for v in bpy.data.objects["Ball"].data.shape_keys.key_blocks["Up"].data:
                v.co.z += 0.5
        operator(d, ("Ball",), up, "Move")
        d.learn()

    for change in (value, apply, vertices):
        for undo in (undo_once, lambda d: go(size() - 1, True)):
            undone_then_changed(key, delete_ball, undo, change, HEAD)


def test_the_clicks_with_a_modifier():
    def modifier(d):
        ob = bpy.data.objects["Ball"]
        operator(d, ("Ball",), lambda: ob.modifiers.new("Bevel", "BEVEL"), "Add Modifier")
    undone_then_changed(nothing, delete_ball, undo_once, modifier, HEAD)


def test_the_clicks_with_a_material():
    def material(d):
        ob = bpy.data.objects["Ball"]
        operator(d, ("Ball",), lambda: ob.data.materials.append(bpy.data.materials.new("Red")), "Add Material")
    undone_then_changed(nothing, delete_ball, undo_once, material, HEAD)


def test_the_clicks_saved_and_opened():
    undone_then_changed(nothing, delete_ball, undo_once, move_ball, HEAD, saved=True)


def test_the_clicks_with_a_lamp():
    with desk("Head") as d:
        d.change("stroke", "Head")
        operator(d, ("Head",), lambda: bpy.ops.object.light_add(type="POINT", location=(3, 0, 3)), "Add Light")
        lamp = C.view_layer.objects.active.name
        deleted(d, lamp)
        d.native("undo")
        for x in (5.0, 6.0):
            operator(d, (lamp,), lambda: setattr(bpy.data.objects[lamp], "location", (x, 0, 3)), "Move")
            end = size()
            go(end - 1, True)
            go(end, True)
            assert lamp in C.scene.objects, "the lamp is gone at the last position"
            assert bpy.data.objects[lamp].location.x == x, bpy.data.objects[lamp].location[:]
            last_is_the_screen(d)


def test_the_clicks_on_a_copy_the_slider_brought_back():
    """#573: a copy made and deleted, back by the slider, then Shade Smooth: the smooth copy is the last position"""
    with desk(*HEAD) as d:
        operator(d, ("Ball",), bpy.ops.object.duplicate, "Duplicate Objects")
        deleted(d, "Ball.001")
        go(1, True)
        was = steps()
        operator(d, ("Ball.001",), bpy.ops.object.shade_smooth, "Shade Smooth")
        nothing_lost(was)
        last_is_the_screen(d)
        smooth = []
        for p in range(size() + 1):
            go(p, True)
            ob = C.scene.objects.get("Ball.001")
            smooth.append(ob and all(f.use_smooth for f in ob.data.polygons))
        assert smooth == [None, False, None, True], smooth


def test_redo_instead_of_a_change_cuts_nothing():
    with desk() as d:
        d.change("location")
        deleted(d, "Ball")
        was = steps()
        d.native("undo")
        bpy.ops.ed.redo()
        assert steps() == was and "Ball" not in C.scene.objects
        go(size() - 1, True)
        assert "Ball" in C.scene.objects


def test_duplicate_undone_and_the_original_changed():
    with desk() as d:
        d.change("location")
        operator(d, ("Ball",), bpy.ops.object.duplicate, "Duplicate")
        d.native("undo")
        was = steps()
        d.change("location")
        nothing_lost(was)
        last_is_the_screen(d)


def nothing_lost(was):
    lost = {u: ids for u, ids in was.items() if not set(ids) <= set(steps().get(u, ()))}
    assert not lost, f"steps lost: {lost}"


def test_two_objects_deleted_and_one_changed():
    with desk("Ball", "Head") as d:
        d.change("location", "Ball")
        d.change("location", "Head")
        deleted(d, "Ball", "Head")
        d.native("undo")
        was = steps()
        d.change("location", "Ball")
        nothing_lost(was)
        last_is_the_screen(d)


def test_only_the_other_object_was_undone():
    """#573, by Blender's undo and by the slider"""
    for kind in ("location", "mesh"):
        for by_slider in (False, True):
            with desk("Ball", "Head") as d:
                d.change("location", "Ball")
                n = size()
                d.change(kind, "Head")
                d.change(kind, "Head")
                if by_slider:
                    go(n, True)
                else:
                    d.native("undo", 2)
                was = steps()
                d.change("location", "Ball")
                nothing_lost(was)
                assert size() == n + 3, size()
                last_is_the_screen(d)


def test_a_deleted_object_comes_back_as_it_was_after_the_undo():
    """Scale, Ctrl+Z (or the slider), Delete or Join, Ctrl+Z, a new shape: at 0 it came back scaled, which cut the new step"""
    for away in ("delete", "join"):
        for by_slider in (False, True):
            with desk("Ball", "Head") as d:
                for name in ("Ball", "Head"):         # the desk knows both before the join
                    d.change("location", name)
                n = size()
                d.change("scale", "Ball")
                if by_slider:
                    go(n, True)
                else:
                    d.native("undo")
                if away == "delete":
                    deleted(d, "Ball")
                else:
                    operator(d, ("Head", "Ball"), bpy.ops.object.join, "Join")
                d.native("undo")
                d.change("mesh", "Ball")
                print("CASE", away, "slider" if by_slider else "undo")
                last_is_the_screen(d)


def test_a_deleted_lamp_with_an_undone_move():
    """Move a lamp, Ctrl+Z, Delete: every position is there. The undone move stays a step, so one position before the
    Delete the lamp is moved, and the position before that has it as it was when it was deleted"""
    with desk("Head") as d:
        operator(d, ("Head",), lambda: bpy.ops.object.light_add(type="POINT", location=(3, 0, 3)), "Add Light")
        lamp = C.view_layer.objects.active.name
        operator(d, (lamp,), lambda: setattr(bpy.data.objects[lamp], "location", (5, 0, 3)), "Move")
        d.native("undo")
        assert bpy.data.objects[lamp].location.x == 3
        deleted(d, lamp)
        end = size()
        for back, x in ((1, 5), (2, 3)):
            go(end - back, True)
            assert lamp in C.scene.objects, "the lamp is gone before its Delete"
            assert bpy.data.objects[lamp].location.x == x, (back, bpy.data.objects[lamp].location[:])
        go(end, True)
        assert lamp not in C.scene.objects, "the last position is not the screen"


def test_a_scene_deleted_by_mistake():
    """Its deletion stays a step, its making again is recorded with the change: the last position has the scene"""
    with desk() as d:
        try:
            d.change("location")
            bpy.data.scenes.new("Second")
            operator(d, ("Ball",), lambda: None, "New Scene")
            n = size()
            d.learn()
            operator(d, ("Ball",), lambda: bpy.data.scenes.remove(bpy.data.scenes["Second"]), "Delete Scene")
            assert size() == n + 1, "the deletion is no step"
            d.native("undo")
            assert "Second" in bpy.data.scenes
            d.change("location")
            assert size() == n + 2, f"{size()} positions, not the deletion and the change after it"
            go(n + 1, True)
            assert "Second" not in bpy.data.scenes, "the undone deletion does nothing any more"
            go(n + 2, True)
            last_is_the_screen(d)
            assert "Second" in bpy.data.scenes, "the last position has no second scene"
            runtime.begin_drag()
            for p in (*range(size(), -1, -1), *range(size())):
                runtime.goto(C, p, False)       # nothing is recorded in the middle of a drag (datarec.tick, #500)
            go(size(), True)
            assert "Second" in bpy.data.scenes, "the last position has no second scene after a drag"
        finally:
            if "Second" in bpy.data.scenes:
                bpy.data.scenes.remove(bpy.data.scenes["Second"])


def test_undone_steps_not_left_yet():
    """Expected failure #615: after these undone steps the marker stays before the next change. No step is lost."""
    def mesh(d):
        operator(d, ("Ball",), lambda: another_mesh(bpy.data.objects["Ball"]), "Another mesh")

    def edited(d):
        C.view_layer.objects.active = bpy.data.objects["Ball"]
        H.enter(bpy.data.objects["Ball"], "EDIT")

    for name, step, then in (("another mesh", mesh, None), ("edit mode", lambda d: d.change("scale", "Ball"), edited),
                            ("multires", lambda d: multires_visit(bpy.data.objects["Ball"], d), None)):
        with desk("Ball", "Head") as d:
            d.change("location", "Head")
            step(d)
            bpy.ops.ed.undo()
            runtime._tick_once()
            if then:
                then(d)
            was = steps()
            d.change("location", "Head")
            at = runtime._gpos(runtime._visible_uids(), runtime._groups(runtime._visible_uids()))
            lost = [i for u, ids in was.items() for i in ids if i not in steps().get(u, ())]
            if then:
                H.enter(bpy.data.objects["Ball"], "OBJECT")
            assert not lost, f"{name}: {lost} are gone"
            assert at < size(), f"#615 is cured for {name}: make this a normal test"
            print(f"KNOWN #615: {name}: the marker is at {at} of {size()}")


def test_after_save_and_reopen():
    with desk("Ball", "Head") as d:
        d.change("location", "Ball")
        d.change("location", "Head")
        deleted(d, "Ball")
        d.native("undo", 2)
        d.change("location", "Ball")
        path = os.path.join(tempfile.mkdtemp(), "undone.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        last_is_the_screen(d)


def picture():
    """Every object of the scene: its place, its size and its shape"""
    C.view_layer.update()
    return {o.name: ([round(x, 3) for row in o.matrix_world for x in row],
                     [round(x, 3) for v in o.data.vertices for x in v.co]) for o in C.scene.objects if o.type == "MESH"}


def random_history(seed, n):
    """The first n things of a seed; what is wrong at the last position if the n-th was a recorded change, else None"""
    rnd, done, was = random.Random(seed), [], {}
    with desk("A", "B"):
        for _ in range(60):
            if len(done) == n:
                break
            kind = "undo" if done and done[-1] == "delete" and rnd.random() < 0.6 else rnd.choice(KINDS)
            was = steps()
            C.scene.hindsight.use_global = True         # Ctrl+Z to before it was switched on switches it off
            if act(kind, rnd):
                done.append(kind)
        now, end, what = steps(), size(), " ".join(done)
        if done[-1] in ("undo", "redo") or {s for ids in now.values() for s in ids} <= {s for ids in was.values() for s in ids}:
            return what, None
        at, before = runtime._gpos(runtime._visible_uids(), runtime._groups(runtime._visible_uids())), picture()
        if at != end:
            return what, f"the marker is at {at} of {end}"
        try:
            go(0, True)
            go(end, True)
        except AssertionError as e:
            return what, str(e)
        held = [(e, s) for h in runtime.reg().all() for e in h.entries if (s := e.step) is not None]
        if any(e._nbytes not in (None, s.nbytes()) for e, s in held):
            return what, "a step's size, counted once, is not its size"
        after = picture()
        wrong = [k for k in before.keys() | after.keys() if before.get(k) != after.get(k)]
        return what, f"not as on screen: {wrong}" if wrong else ""


def test_the_last_position_in_random_histories():
    """KINDS has no other mesh, no Multires and no Edit Mode: there the marker stays before the change (#615, named by
    test_undone_steps_not_left_yet)"""
    lo, hi = map(int, os.environ.get("HS_SEEDS", "0,8").split(","))
    bad, looked = [], 0
    for seed in range(lo, hi):
        for n in range(2, 8):
            what, wrong = random_history(seed, n)
            looked += wrong is not None
            if wrong:
                bad.append(f"WRONG {seed} {what}: {wrong}")
                break
    print(f"GENERATOR {hi - lo} histories, {looked} last positions, {len(bad)} wrong")
    assert not bad, "\n" + "\n".join(bad)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_") and ("HS_SEEDS" not in os.environ or "random" in name):
            H.run(test)
    H.finish()
