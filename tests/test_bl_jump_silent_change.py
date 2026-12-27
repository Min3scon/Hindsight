import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A change Blender announces to nobody (no operator ends, no depsgraph update: a mesh's remesh size, a material only a
fake user keeps) and then a slider jump: it is the person's, not what the jump left. It becomes a step at the next
operator, and going back over everything and forward again gives it back."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime

D = bpy.data
CLOCK = [100.0]


def look():
    bpy.context.view_layer.update()
    for _ in range(5):
        CLOCK[0] += 0.3
        runtime._tick_once()
        datarec.tick()


def act(f):
    f()
    bpy.context.view_layer.update()
    datarec.finish_operation(f.__name__)
    look()


def steps():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def end():
    return len(runtime._groups(runtime._visible_uids()))


def goto(n):
    runtime.goto(bpy.context, n)
    look()


def remesh(v=0.25):
    D.objects["O"].data.remesh_voxel_size = v


def material():
    m = D.materials.new("Ma")
    m.use_fake_user = True
    m.roughness = 0.25


def rough(v):
    D.materials["Ma"].roughness = v


def move():
    D.objects["O"].location.x += 1


def parent():
    D.objects["O"].parent = D.objects["P"]


def nothing():
    pass


def run(make, over, change, read):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="P")
    H.make_mesh(8, name="O")
    bpy.context.view_layer.objects.active = D.objects["O"]
    D.objects["O"].select_set(True)
    bpy.context.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    bpy.context.scene.hindsight.use_global = True
    for f in (move, make, over):
        act(f)
    was = steps()
    change(0.875)
    look()                      # the timer runs for 1.5 s: nothing has told Hindsight yet
    if change is rough:         # (#1021: but of a material nobody uses it knows at once: the step is there, and back over it is 0.25)
        assert len(steps() - was) == 1
        goto(end() - 1)
        assert read() == 0.25
        goto(end())
    else:
        goto(end() - 1)         # back over `over`, which didn't touch the changed value
    for _ in range(3):
        act(nothing)            # operators: each compares everything
    assert abs(read() - 0.875) < 1e-6, f"the jump itself took the change away: {read()}"
    made = steps() - was
    goto(0)
    goto(end())
    assert made and abs(read() - 0.875) < 1e-6, f"steps made of the change: {len(made)}; there and back it is {read():.3f}, not 0.875"


def test_remesh_size():
    run(remesh, move, remesh, lambda: D.objects["O"].data.remesh_voxel_size)


def test_kept_material():
    run(material, parent, rough, lambda: D.materials["Ma"].roughness)


def test_a_refused_value_beside_a_new_brush():
    """After a crash an object can't be made again (#831): one refused value of the scene. The brushes the same jump takes
    away are still there then (they go after it): they were taken for what is there, and their going cut every step ahead."""
    from hindsight.bl.adapters import core, scene
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    L.track_all()
    datarec.set_file_tracked(True)
    runtime.set_global(bpy.context, True)
    look()
    low = end()

    def brush():
        D.brushes.new("Mine").use_fake_user = True
    act(brush)
    top, was, real = end(), steps(), scene._queue_loose_removals
    assert top == low + 1, (low, top)

    def queue(sc, values):
        real(sc, values)
        core.refused(path="not made again")
    scene._queue_loose_removals = queue
    try:
        goto(low)
        assert "Mine" not in D.brushes
        goto(top)
    finally:
        scene._queue_loose_removals = real
    assert steps() == was, f"the slider cut {len(was - steps())} and made {len(steps() - was)}"
    assert "Mine" in D.brushes, D.brushes.keys()


if __name__ == "__main__":
    datarec._now = lambda: CLOCK[0]
    H.run(test_remesh_size)
    H.run(test_kept_material)
    H.run(test_a_refused_value_beside_a_new_brush)
    H.finish()
