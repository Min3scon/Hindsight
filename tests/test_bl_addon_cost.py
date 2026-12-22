"""THROWAWAY (never merge): what one recorded step costs in a scene with 200 materials that each use a node group."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cProfile, pstats, statistics, time
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec


COST = []
LAST = []


def _steps(label, ob):
    calls, ms = [], []
    for i in range(24):
        ob.location.x = 0.01 * (i + 1); bpy.context.view_layer.update()
        s = L.max_seq()
        p = cProfile.Profile() if i < 4 else None
        t = time.perf_counter()
        if p: p.enable()
        datarec.finish_operation(label)
        if p: p.disable()
        ms.append((time.perf_counter() - t) * 1000)
        assert L.max_seq() > s, "no step"
        if p: LAST.append(p)
        if p: calls.append(pstats.Stats(p).total_calls)
    st = sorted(((v[1], f"{os.path.basename(k[0])}:{k[2]}") for k, v in pstats.Stats(LAST[-1]).stats.items()), reverse=True)
    print("PROF", label.replace(" ", "_"), "|".join(f"{n} {k}" for n, k in st[:160]))
    COST.append(f"{label}: calls {calls[-1]}, median {statistics.median(ms[4:]):.3f} ms, min {min(ms[4:]):.3f} ms")


def _mat(i):
    m = bpy.data.materials.new(f"M{i}")
    if bpy.app.version < (5, 0, 0): m.use_nodes = True
    g = bpy.data.node_groups.new(f"G{i}", "ShaderNodeTree"); g.nodes.new("ShaderNodeMath")
    m.node_tree.nodes.new("ShaderNodeGroup").node_tree = g
    return m


def test_cost():
    L.fresh_scene()
    for i in range(200):
        o = bpy.data.objects.new(f"O{i}", bpy.data.meshes.new(f"O{i}")); o.data.materials.append(_mat(i))
        bpy.context.scene.collection.objects.link(o)
    L.track_all(); L.tick_like("baseline")
    _steps("200 objects", bpy.data.objects["O5"])
    L.fresh_scene(); a = bpy.data.objects["A"]
    for i in range(200): a.data.materials.append(_mat(i))
    L.track_all(); L.tick_like("baseline")
    _steps("200 materials on one", a)


def test_print():
    assert False, "COST " + " | ".join(COST)


H.run(test_cost); H.run(test_print); H.finish()
