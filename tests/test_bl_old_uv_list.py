import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#918: up to 2.0's test versions a mesh's first UV map, made in Edit Mode, was two steps: the shape, then the list of UV
maps. At the place between them, in a file saved like that, the slider makes no step and cuts none."""
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, look, seeded
from hindsight.bl import datarec, prefs, runtime

D, O, FILE = bpy.data, bpy.ops, os.path.join(tempfile.mkdtemp(prefix="hindsight_old_uv_"), "a.blend")
steps = lambda: sorted((h.uid, e.seq, e.meta["label"], e.kind) for h in runtime.reg().histories.values() for e in h.entries)
maps = lambda: [u.name for u in D.objects["O"].data.uv_layers]


def edited():
    bpy.context.view_layer.objects.active = D.objects["O"]
    O.object.mode_set(mode="EDIT")
    O.mesh.primitive_cube_add()
    O.object.mode_set(mode="OBJECT")


def renamed():
    bpy.context.view_layer.objects.active = D.objects["O"]
    O.object.mode_set(mode="EDIT")
    D.objects["O"].data.uv_layers[0].name = "Mine"
    O.object.mode_set(mode="OBJECT")


def test_first_uv_map_in_two_steps():
    datarec.take_uvmaps, real = lambda *a: None, getattr(datarec, "take_uvmaps", None)       # as the older versions did
    H.fresh(); seeded(0); prefs.FORCE["record_scope"] = "EVERYTHING"
    m = D.meshes.new("O"); m.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    for n, d in (("O", m), ("P", None)):
        bpy.context.scene.collection.objects.link(D.objects.new(n, d))
    L.track_all(); datarec.finish_operation("start"); bpy.context.scene.hindsight.use_global = True; look()
    first = len(runtime._groups(runtime._visible_uids()))
    act(edited)
    act(renamed)
    for _ in range(2):
        D.objects["P"].location.x += 1; act(look)
    datarec.take_uvmaps = real
    O.wm.save_as_mainfile(filepath=FILE); O.wm.open_mainfile(filepath=FILE); look()
    was, n = steps(), len(runtime._groups(runtime._visible_uids()))
    assert n - first == 6, ("the shape and its list are not two steps here", n, first, was)
    for k in (*range(n, -1, -1), *range(n + 1)):
        runtime.goto(bpy.context, k); look()          # (as the slider: it records what waits first)
        assert steps() == was, (k, [s for s in was if s not in steps()], [s for s in steps() if s not in was])
        assert maps() == ([] if k <= first else ["UVMap"] if k <= first + 2 else ["Mine"]), (k, maps())
    print("RESULT old uv list", n)


def twins():
    """A and its linked duplicate B, whose mesh A records; then a UV map and two moves of B. Gives the place before them"""
    H.fresh(); seeded(0); prefs.FORCE["record_scope"] = "EVERYTHING"
    O.mesh.primitive_plane_add(); a = bpy.context.object; a.name = "A"
    L.track_all(); datarec.finish_operation("start"); bpy.context.scene.hindsight.use_global = True; look()

    def twin():
        O.object.duplicate(linked=True); bpy.context.object.name = "B"
    act(twin)
    place = len(runtime._groups(runtime._visible_uids()))
    act(lambda: D.objects["A"].data.uv_layers.new(name="Second"))
    for _ in range(2):
        D.objects["B"].location.x += 1; act(look)
    return place


gone = lambda: D.objects.remove(D.objects["A"])


def test_linked_duplicate_original_deleted_earlier():
    """Before the UV map was added, the original is deleted: one step, not a second one for the duplicate's list."""
    place = twins(); n = runtime.scrub_info(bpy.context)["len"]; runtime.goto(bpy.context, place); look()
    was = steps()
    act(gone)
    made = [s for s in steps() if s not in was and s[2] != f"Back to step {place}"]
    assert len(made) == 1, made
    H.went_back(n, place)


def test_linked_duplicate_slider_over_the_deletion():
    """The original is deleted last: the slider goes back before the UV map and over the deletion again, and every step stays."""
    place = twins()
    act(gone)
    was, n = steps(), len(runtime._groups(runtime._visible_uids()))
    for k in (place, n, place, n - 1, n):
        runtime.goto(bpy.context, k); look()
        assert steps() == was, (k, [s for s in was if s not in steps()], [s for s in steps() if s not in was])


if __name__ == "__main__":
    H.run(test_first_uv_map_in_two_steps)
    H.run(test_linked_duplicate_original_deleted_earlier)
    H.run(test_linked_duplicate_slider_over_the_deletion)
    H.finish()
