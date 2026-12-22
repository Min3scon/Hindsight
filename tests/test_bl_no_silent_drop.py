"""Later steps go only through the user's own new edit: no timer, save, mode change or jump may drop them."""
import os, random, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, persistence, runtime
from hindsight.core.types import SETTINGS

C = bpy.context


def scene(n=6):
    """An object with n steps, moved each time, and the cursor at 2"""
    H.fresh()
    H.prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = H.make_mesh(200)
    datarec.finish_operation("Add")
    for i in range(n):
        ob.location.x = i + 1.0
        datarec.finish_operation("Move")
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) >= n, h
    runtime.goto(C, 2)
    return ob, h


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

        acts = {"jump": lambda: runtime.goto(C, rng.randint(0, n)), "global": lambda: runtime.global_goto(C, rng.randint(0, n)),
                "drag": lambda: runtime.goto(C, rng.randint(0, n), final=False), "change": change,
                "tick": lambda: (runtime._tick_once(), datarec.tick(flush=True)), "sculpt": lambda: mode("SCULPT"),
                "edit": lambda: mode("EDIT"), "object": lambda: mode("OBJECT"), "undo": runtime._after_native_undo,
                "save": lambda: persistence._bridge_paused(runtime.reg()),
                "pause": lambda: (runtime.turn_off(C, ob), runtime.turn_on(C, ob))}
        for _ in range(200):
            name = rng.choice(list(acts))
            log.append(name)
            acts[name]()
            assert len(h.entries) >= n, (seed, len(h.entries), n, log[-8:])
            n = len(h.entries)


if __name__ == "__main__":
    H.run(test_a_settled_change_waits_and_goes_into_the_next_edit)
    H.run(test_moving_an_object_asks_like_a_stroke)
    H.run(test_200_actions_without_an_edit_never_drop_a_step)
    H.finish()
