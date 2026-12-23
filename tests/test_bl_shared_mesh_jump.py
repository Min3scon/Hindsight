# SPDX-License-Identifier: GPL-3.0-or-later
"""#500: two recorded objects share a mesh, one is taken away, is brought back by a jump and paints again. Its state
holds the other one's steps too, so no recorded position fits it: every position is right all the same (more in #499)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from hindsight.bl import runtime
from hindsight.core import globaltl
from tests import t1_gate_lib as L
from tests import t1_ops as T

C = bpy.context


def ob(name):
    return bpy.data.objects[name]


def shape(o):
    return [sorted((g.group, round(g.weight, 2)) for g in v.groups) for v in o.data.vertices]


def scene():
    """Every object named A...: how many here use its mesh, its weights."""
    obs = [o for o in C.scene.objects if o.type == "MESH" and o.name.startswith("A")]
    return sorted(repr((o.name, sum(x.data == o.data for x in obs), shape(o))) for o in obs)


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def step(fn, label="step"):
    fn()
    C.view_layer.update()
    L.tick_like(label)


def painted(name, weight):
    o = ob(name)
    H.enter(o, "WEIGHT_PAINT")
    o.vertex_groups["g"].add([0, 1, 2], weight, "REPLACE")
    o.data.update()
    H.commit(o)
    H.enter(o, "OBJECT")
    L.tick_like("weights")


def leaves(way):
    """Copy A linked, paint, way() takes A away, back before it, paint: then every position is looked at."""
    L.fresh_scene()
    ob("A").vertex_groups.new(name="g").add([0, 1], 0.5, "REPLACE")
    L.track_all()
    L.tick_like("dress")
    runtime.set_global(C, True)
    states = {}
    step(T.duplicate("A", linked=True).run, "copy")
    states[length()] = scene()
    painted("A", .3)
    n = length()
    states[n] = scene()
    step(way, "way")
    assert length() > n, "taking it away is no step"
    runtime.global_goto(C, n)
    painted("A", .9)
    now = shape(ob("A.001"))
    assert repr(now) not in "".join(states[n]), "nothing changed"
    bad = []
    for g in range(length(), -1, -1):
        runtime.global_goto(C, g)
        if g in states and g <= n and scene() != states[g]:
            bad.append(g)
    runtime.global_goto(C, length())
    if shape(ob("A.001")) != now:
        bad.append("the end")
    assert not bad, f"wrong positions {bad} of {length()}"


def joined():
    with C.temp_override(active_object=ob("B"), object=ob("B"), selected_editable_objects=[ob("A"), ob("B")],
                         selected_objects=[ob("A"), ob("B")]):
        bpy.ops.object.join()


def test_deleted():
    leaves(T.delete(["A"]).run)


def test_joined_into_another():
    leaves(joined)


for test in (test_deleted, test_joined_into_another):
    H.run(test)
H.finish()
