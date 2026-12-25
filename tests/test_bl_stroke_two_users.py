"""#722: a stroke on a mesh two objects use can be a step of both. The slider takes it back once: no place shows a shape
the mesh never had, and no step is made or cut."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import time

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context


def tick(name=None):
    if name:
        bpy.ops.ed.undo_push(message=name)
    C.view_layer.update()
    for _ in range(2):
        time.sleep(.32)
        runtime._tick_once()
        datarec.tick()


def look():
    return tuple(tuple(np.round([c for v in o.data.vertices for c in v.co], 5)) for o in map(bpy.data.objects.get, "ABC") if o)


def seqs():
    return {e.seq for h in runtime._REG.histories.values() for e in h.entries}


def use(name):
    if C.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.objects.active = bpy.data.objects[name]


def session(linked, strokes, everywhere, undo=False, reopen=False):
    H.fresh()
    C.preferences.edit.undo_steps = 256
    names = sorted(set("AC" + strokes))
    H.make_mesh(74, "C")
    for n in names[:-1]:
        if linked:
            o = bpy.data.objects["C"].copy()
            o.name = n
            C.collection.objects.link(o)
        else:
            H.make_mesh(50, n)
    use("A")
    tick("Add")
    for n in names[::-1]:
        datarec.set_tracked(bpy.data.objects[n], True)
    C.scene.hindsight.use_global = everywhere
    tick()
    looks = [look()]
    if not linked:
        for n in names[:-1]:
            bpy.data.objects[n].data = bpy.data.objects["C"].data
        tick("Swap")
        looks.append(look())
    for i, n in enumerate(strokes):
        use(n)
        bpy.ops.object.mode_set(mode="SCULPT")
        tick("Mode")
        H.fake_stroke(bpy.data.objects[n], 7 + i, n=20)
        tick("Stroke")
        looks.append(look())
        if undo and i == 0:
            bpy.ops.ed.undo()
            tick()
            looks.append(look())
        use(n)
        tick("Mode")
    if reopen:
        path = os.path.join(tempfile.mkdtemp(), "two.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        tick()
    slide(names, looks, everywhere)


def slide(names, looks, everywhere):
    steps, end, sliders = seqs(), look(), ["A"] if everywhere else names
    for n in sliders:
        use(n)
        last = (runtime.scrub_info(C) or {"len": 0})["len"]
        seen = {}
        for p in [*range(last - 1, -1, -1), *range(1, last + 1)]:
            runtime.goto(C, p, everywhere)
            tick()
            now = look()
            assert seqs() == steps, f"{n} to {p}: steps made or cut"
            assert all(abs(x) < 3 for mesh in now for x in mesh), f"{n} to {p}: distorted"
            if everywhere:
                assert now in looks, f"to {p}: a shape it never had"
                assert p or now == looks[0], "the start isn't what it was"
            seen[p] = now
        assert not last or seen[last] == end, f"{n}: the end isn't what it was"


def test_stroke_through_the_object_that_got_the_mesh():
    session(False, "A", True)


def test_stroke_through_the_mesh_s_first_user():
    session(False, "C", True)


def test_strokes_through_both_in_turn():
    session(False, "ACAC", True)


def test_three_users():
    session(False, "ABC", True)


def test_linked_duplicates():
    session(True, "A", True)
    session(True, "ACA", True)


def test_own_history():
    session(False, "A", False)
    session(True, "A", False)
    session(False, "ACA", False)


def test_undo_between():
    session(False, "AA", True, undo=True)


def test_saved_and_opened():
    session(False, "A", True, reopen=True)
    session(False, "AC", True, reopen=True)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
