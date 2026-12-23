# SPDX-License-Identifier: GPL-3.0-or-later
"""#500: two objects share a mesh and a step ahead takes the one that records it away. A change made before that step
is recorded where every position with the other one can cross it: the positions before it stay right, the change stays."""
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
    keys = o.data.shape_keys
    return ([[round(p.co.z, 2) for p in kb.data] for kb in keys.key_blocks] if keys else [],
            [sorted((g.group, round(g.weight, 2)) for g in v.groups) for v in o.data.vertices])


def scene():
    """Every object named A...: how many here use its mesh, its shape keys, its weights."""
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


def raised(name):
    def fn():
        for p in ob(name).data.shape_keys.key_blocks["Up"].data:
            p.co.z += 0.3
        ob(name).data.update()
        ob(name).update_tag(refresh={"DATA"})
    step(fn, "key")


CHANGES = {"weights": lambda name: painted(name, .9), "key": raised}


def start():
    L.fresh_scene()
    ob("A").vertex_groups.new(name="g").add([0, 1], 0.5, "REPLACE")
    for name in ("Basis", "Up"):
        ob("A").shape_key_add(name=name)
    L.track_all()
    L.tick_like("dress")
    runtime.set_global(C, True)


def leaves(way, change, by="A"):
    """Copy A linked, paint, way() takes A away, back before it, change: then every position is looked at."""
    start()
    states = {}
    step(T.duplicate("A", linked=True).run, "copy")
    states[length()] = scene()
    painted("A", .3)
    n = length()
    states[n] = scene()
    step(way, "way")
    assert length() > n, "taking it away is no step"
    runtime.global_goto(C, n)
    assert scene() == states[n], "the way back is wrong before anything was changed"
    CHANGES[change](by)
    now = shape(ob("A.001"))
    assert repr(now) not in "".join(states[n]), "nothing changed"
    bad = []
    runtime.global_goto(C, length())
    if shape(ob("A.001")) != now:
        bad.append("the end")
    for g in range(length(), -1, -1):
        runtime.global_goto(C, g)
        if g <= n and g in states and scene() != states[g]:
            bad.append(g)
    assert not bad, f"wrong positions {bad} of {length()}"


def single_user():
    ob("A").data = ob("A").data.copy()


def other_mesh():
    ob("A").data = ob("B").data


def joined():
    with C.temp_override(active_object=ob("B"), object=ob("B"), selected_editable_objects=[ob("A"), ob("B")],
                         selected_objects=[ob("A"), ob("B")]):
        bpy.ops.object.join()


def out_of_the_collection():
    for c in list(ob("A").users_collection):
        c.objects.unlink(ob("A"))


def to_another_scene():
    bpy.data.scenes.new("Other").collection.objects.link(ob("A"))
    out = [c for c in ob("A").users_collection if c != bpy.data.scenes["Other"].collection]
    for c in out:
        c.objects.unlink(ob("A"))


def test_deleted():
    for change in CHANGES:
        leaves(T.delete(["A"]).run, change)


def test_changed_through_the_copy_too():
    for change in CHANGES:
        leaves(T.delete(["A"]).run, change, by="A.001")


def test_made_single_user():
    for change in CHANGES:
        leaves(single_user, change)


def test_given_another_mesh():
    for change in CHANGES:
        leaves(other_mesh, change)


def test_joined_into_another():
    for change in CHANGES:
        leaves(joined, change)


def test_taken_out_of_its_collection():
    for change in CHANGES:
        leaves(out_of_the_collection, change)


def test_moved_to_another_scene():
    for change in CHANGES:
        leaves(to_another_scene, change)


def test_its_making_undone():
    """The copy records the mesh; back before the copy was made, then a change."""
    for change in CHANGES:
        start()
        painted("A", .3)
        n, was = length(), scene()
        step(T.duplicate("A", linked=True).run, "copy")
        painted("A.001", .6)
        runtime.global_goto(C, n)
        CHANGES[change]("A")
        now = shape(ob("A"))
        runtime.global_goto(C, length())
        assert shape(ob("A")) == now, f"{change}: the end"
        runtime.global_goto(C, n)
        assert scene() == was, change


def test_deleted_with_global_history_off():
    """Only the scene's own slider goes back; the change is on some object's slider."""
    for change in CHANGES:
        start()
        step(T.duplicate("A", linked=True).run, "copy")
        painted("A", .3)
        runtime.set_global(C, False)
        step(T.delete(["A"]).run, "delete")
        h = max((x for x in runtime.reg().histories.values() if x.entries), key=lambda x: x.entries[-1].seq)
        runtime._goto_history(h, h.cursor - 1, True)
        was = shape(ob("A.001"))
        hs = {e.seq for x in runtime.reg().histories.values() for e in x.entries}
        CHANGES[change]("A")
        now = shape(ob("A.001"))
        made = [(x, e) for x in runtime.reg().histories.values() for e in x.entries if e.seq not in hs]
        assert now != was and made, f"{change}: no step"
        x = made[0][0]
        runtime._goto_history(x, x.cursor - 1, True)
        assert shape(ob("A.001")) == was, f"{change}: not undone"


def test_its_history_cut_by_a_change():
    """Back twice, two changes: the second one is after what the first one cut."""
    for change in CHANGES:
        start()
        step(T.duplicate("A", linked=True).run, "copy")
        painted("A", .3)
        painted("A", .4)
        n, was = length() - 1, None
        step(T.delete(["A"]).run, "delete")
        runtime.global_goto(C, n)
        was = scene()
        CHANGES[change]("A")
        CHANGES["key"]("A")
        now = shape(ob("A.001"))
        runtime.global_goto(C, length())
        assert shape(ob("A.001")) == now, f"{change}: the end"
        for g in range(length(), n - 1, -1):
            runtime.global_goto(C, g)
        assert scene() == was, change


for fn in [f for name, f in list(globals().items()) if name.startswith("test_")]:
    H.run(fn)
H.finish()
