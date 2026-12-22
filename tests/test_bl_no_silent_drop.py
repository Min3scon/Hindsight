"""Later steps go only through the user's own new edit: no timer, save, mode change or jump may drop them."""
import os, random, shutil, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, joinsep, persistence, runtime
from hindsight.core.history import StepsAhead
from hindsight.core.types import SETTINGS

C = bpy.context


def scene(n=6):
    """An object with n steps, moved each time, and the cursor at 2"""
    H.fresh()
    ob = H.make_mesh(200)
    datarec.set_tracked(ob, True)
    for i in range(n):
        ob.location.x = i + 1.0
        datarec.finish_operation("Move")
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) >= n, h
    runtime.goto(C, 2)
    return ob, h


class Asked(list):
    """The questions, instead of the dialog"""
    def __enter__(self):
        self.was, runtime._ask_truncate = runtime._ask_truncate, lambda n, **q: self.append((n, q))
        return self

    def __exit__(self, *_):
        runtime._ask_truncate = self.was


def typed(ob, y):
    """A value typed in the interface: Blender empties its operator list as it pushes the undo step. Unregistering
    an operator empties the same list, the only way to it from Python."""
    ob.location.y = y
    cls = type("HS_OT_t", (bpy.types.Operator,), {"bl_idname": "hs.t", "bl_label": "t"})
    bpy.utils.register_class(cls)
    bpy.utils.unregister_class(cls)
    settle(ob)


def settle(ob):
    datarec._DIRTY[runtime.obj_uid(ob)] = 0.0
    datarec.tick(flush=True)


def steps():
    return sum(len(h.entries) for h in runtime.reg().histories.values())


def test_core_refuses_a_push_nobody_claims():
    ob, h = scene()
    n, step = len(h.entries), h.entries[-1]
    try:
        h.push(step)
        raise AssertionError("later steps were dropped")
    except StepsAhead:
        assert len(h.entries) == n and h.cursor == 2


def test_typed_values_are_the_users_edit_also_with_an_empty_list():
    ob, h = scene()
    for y in (7.0, 8.0):
        datarec.tick()                    # the timer between the jump and the edit
        typed(ob, y)
        assert (len(h.entries), h.cursor) == (3, 3) and not datarec._WAITING, (y, h, datarec._WAITING)
        runtime.goto(C, 2)


def test_a_jump_never_writes_over_a_change_that_waits():
    for record in (True, False):
        ob, h = scene()
        n = len(h.entries)
        ob.location.x = 50.0
        settle(ob)
        with Asked() as q:
            runtime.goto(C, 5, final=False)
            runtime.goto(C, 5)
        assert ob.location.x == 50.0 and (len(h.entries), h.cursor) == (n, 2), (ob.location, h)
        assert q == [(n - 2, {"pos": 5})], q
        runtime.answer_jump(C, 5, record)
        assert (len(h.entries), h.cursor) == ((3, 3) if record else (n, 5)), h
        assert ob.location.x == (50.0 if record else 5.0), ob.location


def test_the_global_slider_asks_too():
    ob, h = scene()
    n = len(h.entries)
    ob.location.x = 50.0
    settle(ob)
    with Asked() as q:
        runtime.global_goto(C, 0)
    assert q and ob.location.x == 50.0 and (len(h.entries), h.cursor) == (n, 2), (q, ob.location, h)


def test_an_edit_in_the_object_that_is_not_active_is_kept():
    H.fresh()
    a, b = H.make_mesh(200, "A"), H.make_mesh(200, "B")
    for o in (a, b):
        H.enter(o, "SCULPT")
        for seed in (1, 2):
            H.fake_stroke(o, seed)
            H.commit(o)
        H.enter(o, "OBJECT")
    for o in (a, b):
        o.select_set(True)
    C.view_layer.objects.active = a
    bpy.ops.object.mode_set(mode="EDIT")
    runtime.check_mode_transition()
    assert b.mode == "EDIT"
    n = len(runtime.history_of(b).entries)
    import bmesh
    bm = bmesh.from_edit_mesh(b.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.x = 50.0
    bmesh.update_edit_mesh(b.data)
    runtime.goto(C, 1)
    h = runtime.history_of(b)
    bpy.ops.object.mode_set(mode="OBJECT")
    assert len(h.entries) == n + 1, h
    assert b.data.vertices[0].co.x == 50.0


def test_join_asks_from_the_threshold_on():
    a, h = scene()
    b = H.make_mesh(200, "B")
    a.select_set(True)
    b.select_set(True)
    C.view_layer.objects.active = a
    SETTINGS.truncation_threshold = 3
    try:
        n = len(h.entries)
        with Asked() as q:
            joinsep.join_with_history(C)
        assert q == [(n - 2, {"join": True})] and "B" in bpy.data.objects and len(h.entries) == n, (q, h)
        assert joinsep.join_with_history(C, confirmed=True)
        assert "B" not in bpy.data.objects
    finally:
        SETTINGS.truncation_threshold = 10


def test_a_moved_project_folder_keeps_the_later_steps():
    root = tempfile.mkdtemp()
    old, new = os.path.join(root, "old"), os.path.join(root, "new")
    os.mkdir(old)
    H.fresh()
    col = bpy.data.collections.new("Lib")
    col.objects.link(H.make_mesh(50, "InLib"))
    bpy.data.libraries.write(os.path.join(old, "lib.blend"), {col})
    ob, h = scene()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(old, "main.blend"))
    with bpy.data.libraries.load(os.path.join(old, "lib.blend"), link=True, relative=True) as (src, dst):
        dst.collections = ["Lib"]
    datarec.set_tracked(C.scene, True)
    C.scene.collection.children.link(bpy.data.collections["Lib"])
    datarec.finish_operation("Link")
    for i in range(3):
        C.scene.frame_end = 300 + i
        datarec.finish_operation("Scene")
    runtime.goto(C, 2)
    hs = runtime.reg().history_for(runtime.datarec.idmap.uid_of(C.scene))
    hs and runtime._goto_history(hs, 2, True)
    n = steps()
    bpy.ops.wm.save_mainfile()
    shutil.move(old, new)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(new, "main.blend"))
    datarec.tick(flush=True)
    assert steps() >= n, (steps(), n)
    shutil.rmtree(root, ignore_errors=True)


def test_a_settled_change_waits_and_goes_into_the_next_edit():
    ob, h = scene()
    n = len(h.entries)
    ob.location.y = 7.0
    datarec._DIRTY[runtime.obj_uid(ob)] = 0.0
    datarec.tick(flush=True)
    assert (len(h.entries), h.cursor) == (n, 2), h
    ob.location.z = 3.0
    datarec.finish_operation("Move")
    assert (len(h.entries), h.cursor) == (3, 3), h
    runtime.goto(C, 2)
    assert ob.location.y == 0.0 and ob.location.z == 0.0, ob.location
    runtime.goto(C, 3)
    assert ob.location.y == 7.0 and ob.location.z == 3.0, ob.location


def test_moving_an_object_asks_like_a_stroke():
    ob, h = scene()
    SETTINGS.truncation_threshold = 3
    try:
        n = len(h.entries)
        ob.location.y = 7.0
        datarec.finish_operation("Move")
        assert (len(h.entries), h.cursor) == (n, 2) and ob.location.y == 7.0, h
        assert datarec.confirm_waiting() == n - 2
        assert (len(h.entries), h.cursor) == (3, 3), h
    finally:
        SETTINGS.truncation_threshold = 10


def test_jumps_alone_never_ask():
    ob, h = scene()
    n, rng = len(h.entries), random.Random(1)
    with Asked() as q:
        for i in range(50):
            pos = rng.randint(0, n)
            runtime.goto(C, pos, final=bool(i % 3))
            C.view_layer.update()
            datarec.tick(flush=True)
            assert h.cursor == pos and len(h.entries) == n, (i, pos, h, datarec._WAITING, runtime._WAITING)
    assert not q and not datarec._WAITING and not runtime._WAITING, (q, datarec._WAITING, runtime._WAITING)


def test_a_mesh_change_that_waits_is_still_found_after_a_jump():
    ob, h = scene()
    n = len(h.entries)
    ob.data.vertices[0].co.x += 5.0
    ob.data.update()
    datarec._MESH_DIRTY.add(runtime.obj_uid(ob))
    x = ob.data.vertices[0].co.x
    settle(ob)
    with Asked() as q:
        runtime.goto(C, 5)
    assert q and (len(h.entries), h.cursor) == (n, 2) and ob.data.vertices[0].co.x == x, (q, h)


def test_a_refused_jump_in_movie_mode_says_so_and_shows_its_step():
    ob, h = scene()
    n, sh = len(h.entries), C.scene.hindsight
    runtime.set_global(C, True)              # Movie Mode plays the global timeline
    sh.movie_mode = True
    told, was = [], runtime.flash_status
    try:
        sh.movie_step = 2
        ob.location.x = 50.0
        settle(ob)
        at = runtime.scrub_info(C)["pos"]
        runtime.flash_status = lambda text, *_a, **_k: told.append(text)
        sh.movie_step = 5
        assert ob.location.x == 50.0 and (len(h.entries), h.cursor) == (n, 2), (ob.location, h)
        assert sh.movie_step == at and told, (sh.movie_step, at, told)
    finally:
        runtime.flash_status = was
        sh.movie_mode = False


def test_measuring_every_step_leaves_a_change_that_waits_alone():
    from hindsight.bl import camrig
    ob, h = scene()
    ob.location.x = 50.0
    settle(ob)
    seen = []
    with Asked() as q:
        assert not camrig._at_every_step(lambda: seen.append(ob.location.x))
    assert not q and not seen and ob.location.x == 50.0 and h.cursor == 2, (q, seen, ob.location, h)


def test_200_actions_without_an_edit_never_drop_a_step():
    for seed in range(4):
        ob, h = scene()
        rng, n, log = random.Random(seed), len(h.entries), []

        def change():                         # a script or a driver: nobody says it is the user
            ob.location.y += 1.0
            ob.data.vertices[0].co.x += 0.1
            ob.data.update()
            datarec._DIRTY[runtime.obj_uid(ob)] = 0.0
            datarec._MESH_DIRTY.add(runtime.obj_uid(ob))

        def mode(m):
            bpy.ops.object.mode_set(mode=m)
            runtime.check_mode_transition()

        def typed_value():
            typed(ob, ob.location.y + 1.0)

        def yes():
            runtime.answer_jump(C, rng.randint(0, n), True)

        acts = {"jump": lambda: runtime.goto(C, rng.randint(0, n)), "global": lambda: runtime.global_goto(C, rng.randint(0, n)),
                "drag": lambda: runtime.goto(C, rng.randint(0, n), final=False), "change": change,
                "tick": lambda: (runtime._tick_once(), datarec.tick(flush=True)), "sculpt": lambda: mode("SCULPT"),
                "edit": lambda: mode("EDIT"), "object": lambda: mode("OBJECT"), "undo": runtime._after_native_undo,
                "save": lambda: persistence._bridge_paused(runtime.reg()),
                "pause": lambda: (runtime.turn_off(C, ob), runtime.turn_on(C, ob)),
                "no": lambda: runtime.answer_jump(C, rng.randint(0, n), False), "yes": yes, "typed": typed_value}
        edited = False                        # an edit of the user's own since the last jump: it may drop steps
        for _ in range(200):
            name = rng.choice(list(acts))
            log.append(name)
            edited = edited or name in ("yes", "typed")
            acts[name]()
            assert edited or len(h.entries) >= n, (seed, len(h.entries), n, log[-8:])
            edited = edited and name not in ("jump", "global", "drag", "yes", "no")
            n = len(h.entries)


if __name__ == "__main__":
    H.run(test_core_refuses_a_push_nobody_claims)
    H.run(test_typed_values_are_the_users_edit_also_with_an_empty_list)
    H.run(test_a_jump_never_writes_over_a_change_that_waits)
    H.run(test_the_global_slider_asks_too)
    H.run(test_an_edit_in_the_object_that_is_not_active_is_kept)
    H.run(test_join_asks_from_the_threshold_on)
    H.run(test_a_moved_project_folder_keeps_the_later_steps)
    H.run(test_a_settled_change_waits_and_goes_into_the_next_edit)
    H.run(test_moving_an_object_asks_like_a_stroke)
    H.run(test_jumps_alone_never_ask)
    H.run(test_a_mesh_change_that_waits_is_still_found_after_a_jump)
    H.run(test_a_refused_jump_in_movie_mode_says_so_and_shows_its_step)
    H.run(test_measuring_every_step_leaves_a_change_that_waits_alone)
    H.run(test_200_actions_without_an_edit_never_drop_a_step)
    H.finish()
