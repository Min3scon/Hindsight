"""Delete an object, add another, go to the start and back: the steps are still there and so are the objects.
The window half is tests_ui/scenarios/s_spam_ends.py."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

C = bpy.context


def names():
    return sorted(o.name for o in bpy.data.objects)


def steps():
    return [e.load().label for h in runtime.reg().histories.values() for e in h.entries]


def test_steps_are_kept_at_the_start_after_a_delete():
    L.fresh_scene()
    C.scene.hindsight.use_global = True
    bpy.ops.mesh.primitive_cube_add()
    bpy.ops.object.light_add(type="POINT")
    bpy.ops.object.camera_add()
    C.scene.camera = C.active_object                              # without it nothing goes wrong
    L.track_all()
    L.tick_like("baseline")
    before = names()
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    L.tick_like("delete")
    bpy.ops.object.empty_add()
    L.tick_like("add")
    after, made, n = names(), steps(), len(steps())
    runtime.global_goto(C, 0)
    L.tick_like("at the start")                                   # what the timer does after a jump
    assert names() == before, names()
    assert steps() == made, f"steps lost at the start: {made} became {steps()}"
    runtime.global_goto(C, n)
    L.tick_like("at the end")
    assert names() == after, names()


if __name__ == "__main__":
    H.run(test_steps_are_kept_at_the_start_after_a_delete)
    H.finish()
