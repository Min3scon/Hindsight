"""Ten things a user could do around #462, each swept over by the slider in both directions (throwaway)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_jump_no_step import (
    C, D, add, all_of, delete, last, mesh, r_constraint, r_focus, r_material_node, r_modifier, r_parent,
    r_scene_camera, start, steps)
from hindsight.bl import adapters, runtime


def op(label, fn, *a):
    fn(*a)
    L.tick_like(label)


def sweep():
    made, n = steps(), last()
    for g in [*range(n, -1, -1), *range(n + 1), 0, n, 0, n]:
        runtime.global_goto(C, g, g != 1)
        L.tick_like(f"at {g}")
        assert steps() == made, f"position {g} of {n}: {made} became {steps()}"
    assert not adapters.MISSING_REFS, adapters.MISSING_REFS


def case(ref, *ops):
    read = start(ref)
    for i, (fn, *a) in enumerate(ops):
        op(f"op {i}", fn, *a)
    op("add", add, "Late")
    sweep()
    runtime.global_goto(C, 0)
    assert read() == D.objects["Target"], read()


def second_user():
    mesh("User2").constraints.new("COPY_LOCATION").target = D.objects["Target"]
    L.track_all()


def chain():
    D.objects["Target"].constraints.new("COPY_LOCATION").target = add("Third")
    L.track_all()


def cycle():
    D.objects["Target"].constraints.new("COPY_ROTATION").target = D.objects["User"]


def copy():
    ob = D.objects["User"].copy()
    ob.name = "Copy"
    C.scene.collection.objects.link(ob)
    L.track_all()


def script_remove(name):
    D.objects.remove(D.objects[name])


def hide():
    D.objects["Target"].hide_render = True
    D.objects["User"].hide_render = True


def back_and_again():
    runtime.global_goto(C, 0)
    runtime.global_goto(C, last())


def test_ten():
    all_of([
        ("target, then user", lambda: case(r_focus, (delete, "Target"), (delete, "User"))),
        ("user, then target", lambda: case(r_focus, (delete, "User"), (delete, "Target"))),
        ("back and forward at once", lambda: case(r_scene_camera, (delete, "Target"), (back_and_again,))),
        ("two users", lambda: case(r_constraint, (second_user,), (delete, "Target", "User", "User2"))),
        ("a chain", lambda: case(r_parent, (chain,), (delete, "Third", "Target", "User"))),
        ("a cycle", lambda: case(r_modifier, (cycle,), (delete, "Target", "User"))),
        ("a copy", lambda: case(r_focus, (copy,), (delete, "Copy", "User", "Target"))),
        ("removed by a script", lambda: case(r_material_node, (script_remove, "Target"), (script_remove, "User"))),
        ("hidden first", lambda: case(r_modifier, (hide,), (delete, "Target", "User"))),
        ("material: target, then user", lambda: case(r_material_node, (delete, "Target"), (delete, "User"))),
    ])


if __name__ == "__main__":
    H.run(test_ten)
    H.finish()
