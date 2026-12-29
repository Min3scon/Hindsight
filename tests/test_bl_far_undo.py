"""#755: Global history, a change on A made far back while the later steps move other objects. Ctrl+Z stays with A and in
its mode, redo brings the change back, as after a change made at the end."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
from types import SimpleNamespace
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl

C = bpy.context


def change(a, mode, seed):
    """One change of a in mode, recorded as the timer or the end of the operator does it."""
    if mode == "EDIT":
        bm = bmesh.from_edit_mesh(a.data)
        bm.verts.ensure_lookup_table()
        bm.verts[seed % len(bm.verts)].co.x += 0.1
        bmesh.update_edit_mesh(a.data)
        H.enter(a, "OBJECT")
        return H.enter(a, "EDIT")       # leaving Edit Mode records it
    else:
        H.fake_stroke(a, seed, n=40, channel="color" if mode == "VERTEX_PAINT" else "position")
    assert runtime.commit(a, mode=mode, full=True) is not None


def where():
    ob, info = C.view_layer.objects.active, runtime.scrub_info(C)
    return ob.name, ob.mode, info["pos"], info["len"]


def back_and_forth(mode, far):
    H.fresh()
    C.scene.hindsight.use_global = True
    a, b = (H.make_mesh(300, name=n) for n in "AB")
    H.fake_stroke(a, 0, channel="color")
    light = bpy.data.objects.new("L", bpy.data.lights.new("L", "POINT"))
    C.collection.objects.link(light)
    for ob in (a, b, light):
        datarec.set_tracked(ob, True)
    datarec.commit()
    start = (runtime.scrub_info(C) or {"len": 0})["len"]
    H.enter(a, "SCULPT")
    for i in range(13):
        change(a, "SCULPT", i)
    H.enter(a, "OBJECT")
    for ob in (b, light):
        ob.location.x += 1.0
        C.view_layer.update()
        datarec.commit("Move", [runtime.obj_uid(ob)])
    H.enter(a, "SCULPT")
    change(a, "SCULPT", 13)
    runtime.commit_waiting()
    n = runtime.scrub_info(C)["len"]
    assert n == start + 16, (n, start)
    H.enter(a, "OBJECT")
    if far:
        runtime.goto(C, start + 1)
    before, n = H.snapshot(a), n + far          # far: "Back to step" is a place of its own, before the change
    H.enter(a, mode)
    change(a, mode, 900)
    assert where() == ("A", mode, n + 1, n + 1), where()
    seen = []
    for delta in (-1, 1, -1, 1):
        assert runtime.step(C, delta)
        seen.append(where())
    print("   ", mode, "far" if far else "at the end", seen)
    assert seen == [("A", mode, n, n + 1), ("A", mode, n + 1, n + 1)] * 2, seen
    assert runtime.step(C, -1)
    H.enter(bpy.data.objects["A"], "OBJECT")
    H.assert_same(H.snapshot(bpy.data.objects["A"]), before, "the place before")
    if far:
        runtime.goto(C, n + 1)
        H.went_back(n - 1, start + 1)


def test_a_change_at_the_end():
    for mode in ("SCULPT", "VERTEX_PAINT", "EDIT"):
        back_and_forth(mode, False)


def test_a_far_stroke():
    back_and_forth("SCULPT", True)


def test_a_far_paint_stroke():
    back_and_forth("VERTEX_PAINT", True)


def test_a_far_edit_mode_change():
    back_and_forth("EDIT", True)


def test_which_step_of_a_place_decides():
    """The first one that is no "Back" step; in a place of only "Back" steps its first."""
    back = "Back in Global history"             # as saved files have it
    assert runtime.BACK_LABEL == globaltl.BACK_LABEL == back
    for labels, want in (((back, "Move", "Sculpt"), 1), (("Move", "Sculpt", back), 0), ((back, None), 1), ((back, back), 0)):
        reg = SimpleNamespace(histories={i: SimpleNamespace(entries=[SimpleNamespace(meta={"label": x} if x else {})])
                                         for i, x in enumerate(labels)})
        for old, new in ((1, 0), (0, 1)):
            got = globaltl.pivot_entry(reg, old, new, groups=[[(i, i, 0) for i in range(len(labels))]])
            assert got == (want, 0), (labels, old, new, got)


if __name__ == "__main__":
    for t in (test_a_change_at_the_end, test_a_far_stroke, test_a_far_paint_stroke, test_a_far_edit_mode_change,
              test_which_step_of_a_place_decides):
        H.run(t)
    H.finish()
