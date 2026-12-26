import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#966: Object > Convert puts data of another kind on the same object. The Global slider goes back over it and
forward again: the object has the kind it had at every place, and the same steps are there."""
import bpy

import tests.harness as H
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime
from tests import t1_gate_lib as L

C, D = bpy.context, bpy.data


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def steps():
    hs = runtime.reg().histories
    return [(x[1], hs[x[1]].entries[x[2]].meta.get("label"), hs[x[1]].entries[x[2]].meta.get("t"))
            for g in runtime._groups(runtime._visible_uids()) for x in g]


def look():
    return {o.name: (o.type, round(o.location.x, 3), o.parent and o.parent.name, o.data and o.data.id_type) for o in C.scene.objects}


def walk(add, target):
    H.fresh()
    L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
    tick(); L.tick_like("Start"); tick()
    seen = {}

    def act(label, run):
        run(); tick(); L.tick_like(label); tick()
        seen[globaltl.global_length(runtime.reg(), runtime._visible_uids())] = look()

    def named():
        add(); C.object.name = "Thing"

    def child():
        bpy.ops.object.empty_add(); C.object.name = "Child"; C.object.parent = D.objects["Thing"]

    def convert():
        for o in C.scene.objects: o.select_set(o.name == "Thing")
        C.view_layer.objects.active = D.objects["Thing"]
        bpy.ops.object.convert(target=target)

    act("Add", named); act("Child", child); kind = D.objects["Thing"].type
    act("Convert", convert); assert D.objects["Thing"].type == target != kind
    act("Move", lambda: setattr(D.objects["Thing"].location, "x", 2.0))
    was, top = steps(), max(seen)
    for place in [*range(top - 1, min(seen) - 1, -1), *range(min(seen) + 1, top + 1), min(seen), top]:
        runtime.global_goto(C, place); tick()
        datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
        assert steps() == was, (place, "steps", was, steps())
        if place in seen:
            assert look() == seen[place], (place, seen[place], look())


def test_a_curve_converted_to_a_mesh():
    walk(bpy.ops.curve.primitive_bezier_circle_add, "MESH")


def test_a_metaball_converted_to_a_mesh():
    walk(bpy.ops.object.metaball_add, "MESH")


def test_a_grease_pencil_converted_to_a_mesh():
    if bpy.app.version >= (4, 3):       # 4.2 has no such conversion
        walk(lambda: bpy.ops.object.grease_pencil_add(type="STROKE"), "MESH")


if __name__ == "__main__":
    for t in (test_a_curve_converted_to_a_mesh, test_a_metaball_converted_to_a_mesh, test_a_grease_pencil_converted_to_a_mesh):
        H.run(t)
    H.finish()
