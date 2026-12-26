import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A material the slider took away and made again keeps its name after Blender's Undo: the one the undo brings back is
the same material (its id was not in Blender's undo step), not a second one that makes the slider's 'Rot.001', which
Edit Mode then recorded as a rename and cut the steps ahead."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look, seeded
from hindsight.bl import datarec, prefs, runtime

D, O = bpy.data, bpy.ops


def steps():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def op(label, f):
    f()
    bpy.context.view_layer.update()
    O.ed.undo_push(message=label)      # Blender's own, before the timer hands out the ids
    look()


def goto(k):
    runtime.goto(bpy.context, k)
    look()


def material():
    D.objects["O"].data.materials.append(D.materials.new("Rot"))


def move():
    D.objects["O"].location.x += 1


def evening(undos):
    H.fresh(); seeded(undos); prefs.FORCE["record_scope"] = "EVERYTHING"
    me = D.meshes.new("M"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    ob = D.objects.new("O", me); bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    L.track_all(); datarec.finish_operation("start"); bpy.context.scene.hindsight.use_global = True
    O.ed.undo_push(message="start"); look()
    op("Material", material); op("Move", move); op("Move", move)
    n = len(runtime._groups(runtime._visible_uids()))
    goto(0); goto(n)
    for _ in range(undos):
        O.ed.undo(); look()
    return n


def names():
    return sorted(m.name for m in D.materials), [s.name for s in D.objects["O"].data.materials]


def test_undo_after_the_slider_makes_no_second_material():
    bad = []; print("product", os.path.dirname(runtime.__file__))
    for undos in (1, 2, 3):
        n = evening(undos)
        a = steps()
        for k in (0, n, n - 1, 1):
            goto(k)
            if "Rot.001" in str(names()):
                bad.append((undos, k, names()))
        bpy.context.view_layer.objects.active = D.objects["O"]
        O.object.mode_set(mode="EDIT"); look(); O.object.mode_set(mode="OBJECT"); look()
        if steps() != a:
            bad.append((undos, "steps lost", len(a - steps()), "made", len(steps() - a)))
    assert not bad, bad


if __name__ == "__main__":
    H.run(test_undo_after_the_slider_makes_no_second_material)
    H.finish()
