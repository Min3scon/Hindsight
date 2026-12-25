"""#655: an object gets another mesh and is sculpted before the add-on has looked at it: the stroke is still a step of
its own, after the change of mesh, and going back over it gives that mesh as it was when the object got it.

    python tests/test_bl_stroke_before_look.py
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import itertools
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from tests import test_bl_mesh_own as own  # its clicks; it sets the settle time to 0

C = bpy.context


def session(way, look, everywhere, tracked, z_steps, same):
    H.fresh()
    own.prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(200 if same else 120, name="Z", location=(0, 5, 0))
    H.make_mesh(200, name="A")
    runtime.set_global(C, everywhere)
    datarec.set_file_tracked(tracked)
    own.tick("Start")
    if z_steps:
        own.stroke("Z", 3)
    own.stroke("A", 5)
    n, came = own.steps(), own.crc(own.ob("Z").data)
    a, z = own.ob("A"), own.ob("Z")
    if way == "link":
        for o in C.view_layer.objects:
            o.select_set(True)
        C.view_layer.objects.active = z
        bpy.ops.object.make_links_data(type="OBDATA")
        C.view_layer.objects.active = a
    else:
        a.data = z.data
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 9, n=30)
    done = own.crc(a.data)
    assert done != came
    if look == "script":
        runtime.commit(a)
    own.tick("Stroke")
    H.enter(a, "OBJECT")
    own.choose("A")
    bad, m = [], own.steps()
    if own.crc(a.data) != done:
        bad.append("the stroke is gone")
    if m - n != 2:
        bad.append(f"{m - n} steps, not 2")
    stopped = own.slide(m - 1)
    if not stopped and own.crc(own.ob("Z").data) != came:
        bad.append("one back is not the mesh as it came")
    if not own.slide(m) and own.crc(own.ob("Z").data) != done:
        bad.append("forward does not bring the stroke")
    return bad


def test_a_stroke_before_the_first_look_is_its_own_step():
    both, wrong = (False, True), 0
    every = list(itertools.product(("link", "list"), ("script", "timer"), both, both, both, both))
    for c in every:
        try:
            bad = session(*c)
        except Exception as e:
            bad = [f"{type(e).__name__}: {e}"[:140]]
        if bad:
            wrong += 1
            print("RESULT WRONG", c[0], c[1], *(t for t, on in zip(("global", "tracked", "z_steps", "same"), c[2:]) if on), bad)
    print(f"RESULT {len(every) - wrong} of {len(every)} right")
    assert not wrong, f"{wrong} of {len(every)} ways are wrong"


def in_sculpt_mode(everywhere, tracked, z_steps):
    """The mesh changes in Sculpt Mode and the stroke is in it before any look. As it came it is only known if another
    object has a state of it; if nobody has one, one step holds both and is named after both."""
    H.fresh()
    own.prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(200, name="Z", location=(0, 5, 0))
    H.make_mesh(200, name="A")
    runtime.set_global(C, everywhere)
    datarec.set_file_tracked(tracked)
    own.tick("Start")
    if z_steps:
        own.stroke("Z", 3)
    own.stroke("A", 5)
    a, z, known = own.ob("A"), own.ob("Z"), tracked or z_steps
    old, left, came, n = a.data, own.crc(a.data), own.crc(z.data), own.steps()
    H.enter(a, "SCULPT")
    own.tick("Mode")
    a.data = z.data
    H.fake_stroke(a, 9, n=30)
    done = own.crc(a.data)
    own.tick("Stroke")
    H.enter(a, "OBJECT")
    own.choose("A")
    bad, m = [], own.steps()
    if m - n != 1 + known:
        bad.append(f"{m - n} steps, not {1 + known}")
    last = runtime.reg().history_for(runtime.obj_uid(a)).entries[-1].meta.get("label")
    if not known and last != "Change, Sculpt":
        bad.append(f"named {last}")
    if not own.slide(m - 1) and known and own.crc(z.data) != came:
        bad.append("one back is not the mesh as it came")
    if own.crc(old) != left:
        bad.append("the mesh it left has another shape")
    if not own.slide(m) and own.crc(z.data) != done:
        bad.append("forward does not bring the stroke")
    return bad


def test_a_change_of_mesh_in_sculpt_mode_with_the_stroke_already_in():
    wrong = 0
    for c in itertools.product((False, True), repeat=3):
        bad = in_sculpt_mode(*c)
        if bad:
            wrong += 1
            print("RESULT WRONG in Sculpt Mode", *(t for t, on in zip(("global", "tracked", "z_steps"), c) if on), bad)
    print(f"RESULT in Sculpt Mode {8 - wrong} of 8 right")
    assert not wrong, f"{wrong} of 8 ways are wrong"


if __name__ == "__main__":
    H.run(test_a_stroke_before_the_first_look_is_its_own_step)
    H.run(test_a_change_of_mesh_in_sculpt_mode_with_the_stroke_already_in)
    H.finish()
