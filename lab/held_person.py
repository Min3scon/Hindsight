"""what a person has: ten rounds of slider and save with a slow READ_S, then the file opened with Hindsight on and off. In Blender, like held_play.py"""
import os, sys, tempfile
import bpy
tree = sys.argv[sys.argv.index("--") + 1]
sys.path.insert(0, tree)
import tests.harness as H
import tests.test_bl_bar_drag_undo as T
from hindsight.bl import persistence as ps, runtime
from hindsight.bl.idmap import HELD
D = bpy.data


def gone(d): return [f"{c}:{x.name}:{x.users}" for c in ("materials", "images") for x in getattr(d, c) if x.name.startswith(HELD)]


def names(path):
    with D.libraries.load(path) as (there, _):
        return [n for n in (*there.materials, *there.images) if n.startswith(HELD)]


def play():
    ps.READ_S = 0
    path = os.path.join(tempfile.mkdtemp(), "p.blend")
    T.two_objects(False)
    u = T.RealUndo()

    def make():
        m, im = D.materials.new("Red"), D.images.new("Pic", 256, 256)
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeTexImage").image = im
        m.preview_ensure(); im.preview_ensure()
        bpy.context.object.data.materials.append(m)
    u.op("make", make)
    n = runtime.scrub_info(bpy.context)["len"]
    rows = []
    for i in range(10):
        T.bar([n, n - 1] if i % 2 == 0 else [n - 1, n, n - 1])
        ps._READ.clear(); ps._NAMED.clear()
        bpy.ops.wm.save_as_mainfile(filepath=path)
        rows.append((len(names(path)), os.path.getsize(path) // 1024))
    print("RESULT odd rounds (left, KB)", rows)
    u.close()
    bpy.ops.wm.open_mainfile(filepath=path)
    runtime._tick_once()
    n2 = runtime.scrub_info(bpy.context)["len"]
    print("RESULT odd opened with Hindsight on", gone(D), "steps", n, n2)
    ps.READ_S = 10
    bpy.ops.wm.save_mainfile()
    print("RESULT odd saved again, all steps read", names(path))
    import hindsight
    hindsight.unregister()
    bpy.ops.wm.open_mainfile(filepath=path)
    print("RESULT odd opened with Hindsight off", gone(D))


H.run(play)
H.finish()
