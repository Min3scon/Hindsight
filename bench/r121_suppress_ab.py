"""R121 (#20): A/B micro scenarios for the paths where `try/except Exception: pass` became
`contextlib.suppress(Exception)`. Run with a bpy Python; the code root to measure is argv[1].

    python bench/r121_suppress_ab.py ROOT  -> one JSON line: {scenario: [ms per repeat, ...]}

- write_tree_150: materials.write_tree over a 150-node tree whose inputs are all set (per socket suppress).
- find_index_2000: idmap.find of 2,000 objects' ids inside a frame, the id cache cleared first (the
  objects index branch, one suppress per find).
- write_idprops_200: idprops.write_id_props taking 200 custom properties off one object (one suppress per key).
"""
import json
import sys
import time

sys.path.insert(0, sys.argv[1])
import bpy  # noqa: E402
from hindsight.bl import idmap  # noqa: E402
from hindsight.bl.adapters import idprops, materials  # noqa: E402
from hindsight.bl.adapters.keys import IDPROPS_KEY  # noqa: E402

REPEATS, LOOPS = 15, 5


def timed(fn, setup=None):
    out = []
    for _ in range(REPEATS):
        t = 0.0
        for _ in range(LOOPS):
            if setup:
                setup()
            t0 = time.perf_counter()
            fn()
            t += time.perf_counter() - t0
        out.append(round(t / LOOPS * 1000, 4))
    return out


bpy.ops.wm.read_factory_settings(use_empty=True)
mat = bpy.data.materials.new("M")
mat.use_nodes = True
nt = mat.node_tree
for i in range(150):
    n = nt.nodes.new("ShaderNodeMath")
    n.inputs[0].default_value = i * 0.5
    n.inputs[1].default_value = 1.0
tree = materials.capture_tree(nt)

me = bpy.data.meshes.new("m")
for i in range(2000):
    ob = bpy.data.objects.new(f"o{i}", me)
    idmap.uid_of(ob, create=True)
uids = [ob[idmap.UID_PROP] for ob in bpy.data.objects]


def finds():
    with idmap.frame():
        for u in uids:
            idmap.find(u)


holder = bpy.data.objects[0]


def fill():
    for i in range(200):
        holder[f"p{i}"] = i


res = {
    "write_tree_150": timed(lambda: materials.write_tree(nt, tree)),
    "find_index_2000": timed(finds, idmap._cache.clear),
    "write_idprops_200": timed(lambda: idprops.write_id_props(holder, {IDPROPS_KEY: {}}), fill),
}
print("R121JSON " + json.dumps(res))
