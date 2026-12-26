import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#868: objects that share a mesh each hold steps of it. After a save and reopening with the slider anywhere, Global crosses
those steps in order: each starts from the mesh as the one before left it, also when the object that recorded it is deleted
on the way. Before, a step was left out (another shape) or stopped the drag (index out of range)."""
import tempfile

import bpy

import tests.harness as H
from tests import test_bl_evening_rest as T
from hindsight.bl import datarec, runtime

D, C = bpy.data, bpy.context


def shapes():
    C.view_layer.update()
    return {o.name: (len(o.data.vertices), round(sum(v.co.length for v in o.data.vertices), 3)) for o in C.scene.objects}


def edit(name, how):
    C.view_layer.objects.active = ob = D.objects[name]
    if how == "cut":
        bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide()
    else:
        H.enter(ob, "SCULPT"); H.fake_stroke(ob, len(ob.data.vertices) // 2, 20); H.commit(ob)
    bpy.ops.object.mode_set(mode="OBJECT")


def evening(*acts):
    T.seeded(3); H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"; datarec._now = lambda: T.CLOCK[0]
    bpy.ops.mesh.primitive_cube_add(); T.L.track_all(); datarec.finish_operation("s"); T.look(); C.scene.hindsight.use_global = True
    pos = lambda: int((runtime.scrub_info(C) or {"pos": 0})["pos"])
    snap, path = {pos(): shapes()}, os.path.join(tempfile.mkdtemp(), "e.blend")
    for a in (("dup",), ("dup",), *acts):
        T.act({"dup": lambda: bpy.ops.object.duplicate_move_linked(), "del": lambda: D.objects.remove(D.objects[a[1]])}.get(a[0], lambda: edit(a[1], a[0])))
        snap[pos()] = shapes()
    top, bad = max(snap), []
    assert top >= len(acts) + 2, snap
    for back in sorted(snap)[2:]:
        T.bar(T.way(back)); bpy.ops.wm.save_as_mainfile(filepath=path); T.look(); bpy.ops.wm.open_mainfile(filepath=path); T.look()
        C.scene.hindsight.use_global = True
        for k in (top, 2, *sorted(snap), 2, top):
            T.bar(T.way(k))
            if pos() == k and k in snap and shapes() != snap[k] or pos() != k: bad.append((back, k, pos(), shapes(), snap.get(k)))
    assert not bad, (len(bad), bad[0])


def test_deleted_on_the_way(): evening(("cut", "Cube"), ("del", "Cube"), ("cut", "Cube.001"), ("stroke", "Cube.002"))
def test_strokes_by_turns(): evening(("stroke", "Cube"), ("stroke", "Cube.001"), ("stroke", "Cube"), ("stroke", "Cube.002"))
def test_cuts_by_turns(): evening(("cut", "Cube"), ("cut", "Cube.001"), ("stroke", "Cube"), ("cut", "Cube.002"))


if __name__ == "__main__":
    for t in (test_deleted_on_the_way, test_strokes_by_turns, test_cuts_by_turns):
        H.run(t)
    H.finish()
