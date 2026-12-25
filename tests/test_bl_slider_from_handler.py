"""#500: a handler of a script moves the slider. Blender 4.2 ended there (signal 11) when the jump pushed an undo step.
A file of its own: the red result is the end of the process."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime


def test_a_handler_moves_the_slider():
    H.fresh()
    a, C = H.make_mesh(400, "A"), bpy.context
    H.enter(a, "SCULPT")
    looks = [H.snapshot(a)]
    for s in range(4):
        H.fake_stroke(a, s, n=12)
        H.commit(a)
        looks.append(H.snapshot(a))
    H.enter(a, "OBJECT")
    bpy.ops.ed.undo_push(message="start")
    pushed, ran, busy = [], [], []

    def push(message="Hindsight jump"):
        pushed.append(message)
        return bool(bpy.ops.ed.undo_push(message=message))

    def handler(scene, depsgraph=None):
        if not busy and len(ran) < 60:
            busy.append(1)
            ran.append(1)
            runtime.goto(C, len(ran) % 5, final=True)
            busy.clear()

    with mock.patch.object(datarec, "PUSH_IN_BACKGROUND", [True]), mock.patch.object(datarec, "push_undo", push):
        bpy.app.handlers.depsgraph_update_post.append(handler)
        try:
            for _ in range(40):
                bpy.data.objects["A"].location.x += .1
                C.view_layer.update()
                bpy.ops.object.select_all(action="TOGGLE")
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(handler)
        assert ran and not pushed, (len(ran), len(pushed))
        assert not runtime.IN_HANDLER[0]
        for pos in (4, 1, 3, 0, 2):
            runtime.goto(C, pos, final=True)
            H.assert_same(H.snapshot(bpy.data.objects["A"]), looks[pos], f"at {pos}")
        assert len(pushed) == 5, len(pushed)        # outside the handler each jump is one entry again
        assert len(runtime.history_of(bpy.data.objects["A"]).entries) == 4
        while bpy.ops.ed.undo.poll() and len(pushed) > 0:
            pushed.pop()
            bpy.ops.ed.undo()


if __name__ == "__main__":
    H.run(test_a_handler_moves_the_slider)
    H.finish()
