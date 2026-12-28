"""One act on many objects: the work grows with the objects, not with their square (calls are counted, not seconds),
and the step holds all of them: over the slider, saved and opened, and what is done after it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from unittest import mock

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_big_step import opened, places, scene, steps
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, idmap, runtime

D, O, C = bpy.data, bpy.ops, bpy.context


def counted(owner, name, seen):
    real = getattr(owner, name)
    return mock.patch.object(owner, name, lambda *a, **k: seen.append(name) or real(*a, **k))


def duplicated(n):
    """n objects (every second with a mesh of its own) duplicated and recorded; the calls it took"""
    scene(n)
    mat = D.materials.new("Mat")
    for i in range(0, n, 2):
        o = D.objects[f"o{i:05d}"]
        o.data = o.data.copy(); o.data.materials.append(mat)
    O.ed.undo_push(message="Data"); L.tick_like("Data"); look()
    for o in C.view_layer.objects:
        o.select_set(o.name != "Mine")
    C.view_layer.objects.active = D.objects["o00000"]
    look()
    O.object.duplicate()
    seen = []
    with counted(datarec, "_refresh_mesh_users", seen), counted(idmap, "_all_with", seen):
        O.ed.undo_push(message="Duplicate Objects"); L.tick_like("Duplicate Objects")
    look()
    return seen


def picture():
    """(the harness's Pivot is an empty: it has no data)"""
    return sorted((o.name, idmap.uid_of(o), *((o.data.name, len(o.data.vertices), [m.name for m in o.data.materials]) if o.data else ()))
                  for o in C.scene.objects)


def test_calls_do_not_grow_with_the_square():
    few, many = duplicated(10), duplicated(60)
    for name in ("_refresh_mesh_users", "_all_with"):
        assert many.count(name) <= few.count(name) + 2, (name, few.count(name), many.count(name))


def test_the_act_holds_every_object():
    n = 40
    duplicated(n)
    full, was, at = picture(), steps(), places()
    kept = [x for x in full if not x[0].endswith(".001")]     # (the scene has some objects of the harness too)
    assert len(full) == 2 * len(kept) - 1 and len(kept) > n, (len(full), len(kept))        # all but Mine
    seen = []
    with counted(idmap, "_all_with", seen):
        runtime.global_goto(C, at - 1, True); look()
        assert picture() == kept
        runtime.global_goto(C, 0, True); look()
        runtime.global_goto(C, at, True); look()
    assert picture() == full and steps() == was
    assert len(seen) < n, len(seen)             # an object made again owns its id at once
    path = os.path.join(tempfile.mkdtemp(prefix="hs_many_"), "m.blend")
    O.wm.save_as_mainfile(filepath=path)
    opened(path)
    assert picture() == full and {x[:2] for x in steps()} == {x[:2] for x in was}
    for i in range(3):                          # and it goes on: a copy, an original, the one that stayed out
        D.objects[("o00000.001", "o00003", "Mine")[i]].location.x = i + 5
        O.ed.undo_push(message="Move"); L.tick_like("Move"); look()
        assert len(steps()) == len(was) + i + 1, (i, len(steps()), len(was))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            H.run(fn)
    H.finish()
