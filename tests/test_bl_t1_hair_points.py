"""D134: with Record everything, hair curves and point clouds are recorded through their attributes:
moved points, attribute values, added attributes, and (Blender 5 and later; 4.2 has no way to remove
curves or resize a point cloud) curves and points added or removed."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

C = bpy.context
RESIZE = "resize" in bpy.types.PointCloud.bl_rna.functions   # PointCloud.resize came with Blender 5.1 (not 5.0)


def pos_sum(owner):
    a = owner.attributes.get("position")
    if a is None:                  # an empty point cloud has no position attribute on Blender 5.0
        return 0.0
    buf = [0.0] * (3 * len(a.data))
    a.data.foreach_get("vector", buf)
    return round(sum(buf), 4)


def walk(h, states, read):
    assert all(x != y for x, y in zip(states, states[1:])), states
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert read() in states, (pos, read())
    runtime._goto_history(h, 0, True)
    assert read() == states[0], (read(), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert read() == states[-1], (read(), states[-1])


def test_hair_and_points():
    L.fresh_scene()
    hc = bpy.data.hair_curves.new("Hair")
    hc.add_curves([3, 4])
    hob = bpy.data.objects.new("Hair", hc)
    C.scene.collection.objects.link(hob)
    pc = bpy.data.pointclouds.new("Pts")
    pob = bpy.data.objects.new("Pts", pc)
    C.scene.collection.objects.link(pob)
    if RESIZE:
        pc.resize(5)
    L.track_all()
    L.tick_like("baseline")
    read = lambda: (len(hc.curves), len(hc.points), pos_sum(hc), len(pc.points), pos_sum(pc),
                    tuple(sorted(a.name for a in pc.attributes if not a.name.startswith("."))))
    states = [read()]

    def move_hair():
        a = hc.attributes["position"]
        a.data.foreach_set("vector", [0.5] * (3 * len(a.data)))
        hc.update_tag()        # as brushes do (4.2 doesn't tell the depsgraph about a bulk write)

    def move_points():
        a = pc.attributes["position"]
        a.data.foreach_set("vector", [0.25] * (3 * len(a.data)))

    def add_attr():
        pc.attributes.new("heat", "FLOAT", "POINT").data.foreach_set("value", [1.0] * len(pc.points))
    ops = [("move hair", move_hair)]
    if RESIZE:
        ops += [("move points", move_points), ("attribute", add_attr)]
    else:
        print("  SKIP point cloud part: this Blender (4.2, 5.0) can't give a point cloud points from Python")
    if RESIZE:
        ops += [("more hair", lambda: hc.add_curves([2])), ("fewer points", lambda: pc.resize(3))]
    for label, fn in ops:
        fn()
        L.tick_like(label)
        states.append(read())
    assert all(x != y for x, y in zip(states, states[1:])), states
    hists = [h for h in (runtime.history_of(hob), runtime.history_of(pob)) if h is not None]
    for h in hists:
        while h.cursor > 0:
            runtime._goto_history(h, h.cursor - 1, True)
    assert read() == states[0], (read(), states[0])
    for h in hists:
        runtime._goto_history(h, len(h.entries), True)
    assert read() == states[-1], (read(), states[-1])


def test_hair_and_points_repeated():
    """B2: Blender 5.1's PointCloud.resize corrupts the heap when a shrunk cloud grows again; going back
    over "fewer points" did that, and running the walk a few times in one process crashed 5.1 every time."""
    for _ in range(5):
        test_hair_and_points()


def attr_values(pc):
    out = {}
    for a in pc.attributes:
        if a.data_type == "STRING":                 # no bulk access for strings
            out[a.name] = [d.value for d in a.data]
            continue
        key, width = {"FLOAT": ("value", 1), "INT": ("value", 1), "INT16_2D": ("value", 2),
                      "FLOAT_VECTOR": ("vector", 3)}[a.data_type]
        buf = [0] * (width * len(a.data)) if a.data_type.startswith("INT") else [0.0] * (width * len(a.data))
        a.data.foreach_get(key, buf)
        out[a.name] = [round(x, 4) for x in buf]
    return out


def test_points_grow_back_keeps_values():
    """B2: a point cloud given its points back keeps every attribute value: the recorded ones (position,
    radius, added attributes) from the record, and the first points' values of the ones Hindsight doesn't
    record (hidden attributes), as resizing keeps them. Blender 5.1's way round its resize bug starts the
    cloud again from no points, which clears every value."""
    if not RESIZE:
        print("  SKIP: this Blender (4.2, 5.0) can't give a point cloud points from Python")
        return
    L.fresh_scene()
    pc = bpy.data.pointclouds.new("Pts")
    pob = bpy.data.objects.new("Pts", pc)
    C.scene.collection.objects.link(pob)
    pc.resize(5)
    pc.attributes["position"].data.foreach_set("vector", [0.1 * i for i in range(15)])
    pc.attributes.new("radius", "FLOAT", "POINT").data.foreach_set("value", [0.5, 0.6, 0.7, 0.8, 0.9])
    pc.attributes.new("heat", "FLOAT", "POINT").data.foreach_set("value", [1.0, 2.0, 3.0, 4.0, 5.0])
    pc.attributes.new("id", "INT", "POINT").data.foreach_set("value", [10, 11, 12, 13, 14])
    pc.attributes.new(".hid", "INT", "POINT").data.foreach_set("value", [7, 8, 9, 10, 11])
    L.track_all()
    L.tick_like("baseline")
    before = attr_values(pc)
    pc.resize(3)
    L.tick_like("fewer points")
    h = runtime.history_of(pob)
    runtime._goto_history(h, 0, True)
    after = attr_values(pc)
    want = dict(before, **{".hid": before[".hid"][:3] + [0, 0]})   # not recorded: resizing keeps the first 3
    assert after == want, (after, want)


def test_points_grow_back_keeps_unrecorded_types():
    """B2, B3, D192: attributes Hindsight can't record (strings, pairs of 16-bit integers) are left alone
    when a point cloud is given its points back: they aren't removed, the first points keep their values,
    as resizing keeps them, on Blender 5.1's way round its resize bug too, and the new points' strings are
    empty (Blender's resize leaves them uninitialised)."""
    if not RESIZE:
        print("  SKIP: this Blender (4.2, 5.0) can't give a point cloud points from Python")
        return
    L.fresh_scene()
    pc = bpy.data.pointclouds.new("Pts")
    pob = bpy.data.objects.new("Pts", pc)
    C.scene.collection.objects.link(pob)
    pc.resize(5)
    pc.attributes.new("pair", "INT16_2D", "POINT").data.foreach_set("value", list(range(1, 11)))
    for name in ("label", ".tag"):
        for d, v in zip(pc.attributes.new(name, "STRING", "POINT").data, (b"a", b"bb", b"ccc", b"dd", b"e")):
            d.value = v
    L.track_all()
    L.tick_like("baseline")
    before = attr_values(pc)
    pc.resize(3)
    L.tick_like("fewer points")
    runtime._goto_history(runtime.history_of(pob), 0, True)
    after = attr_values(pc)
    want = dict(before, pair=before["pair"][:6] + [0] * 4, label=before["label"][:3] + [b"", b""],
                **{".tag": before[".tag"][:3] + [b"", b""]})    # not recorded: resizing keeps the first 3
    assert after == want, (after, want)


if __name__ == "__main__":
    H.run(test_hair_and_points)
    H.run(test_hair_and_points_repeated)
    H.run(test_points_grow_back_keeps_values)
    H.run(test_points_grow_back_keeps_unrecorded_types)
    H.finish()
