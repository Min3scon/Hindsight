"""price.py N: ms of a commit and of a save with N materials, each only in a node of its own node tree on a modifier; both trees, 3 rounds each in turn"""
import os, statistics, subprocess, sys, tempfile, time
ME = os.path.abspath(__file__)


def child(n):
    sys.path[:0] = [os.getcwd()]
    import bpy, tests.harness as H, tests.t1_gate_lib as L
    from hindsight.bl import datarec, prefs
    from hindsight.bl.adapters import loose
    D, C = bpy.data, bpy.context
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    me = D.meshes.new("M")
    for i in range(n):
        m = D.materials.new(f"Ma{i}"); m.use_nodes = True
        g = D.node_groups.new(f"G{i}", "GeometryNodeTree")
        g.nodes.new("GeometryNodeSetMaterial").inputs["Material"].default_value = m
        o = D.objects.new(f"O{i}", me); C.scene.collection.objects.link(o)
        o.modifiers.new("G", "NODES").node_group = g
    L.track_all()
    datarec.finish_operation("start")
    f = os.path.join(tempfile.mkdtemp(), "p.blend")
    bpy.ops.wm.save_as_mainfile(filepath=f)
    r = {"commit": [], "look": [], "save": []}
    for i in range(12):
        D.objects["O0"].location.x += 1
        C.view_layer.update()
        t = time.perf_counter(); datarec.finish_operation("Move"); r["commit"].append(time.perf_counter() - t)
        t = time.perf_counter(); loose._loose_mats(); r["look"].append(time.perf_counter() - t)
        t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=f); r["save"].append(time.perf_counter() - t)
    print("PRICE", n, *(f"{k} {statistics.median(v[2:]) * 1000:.1f}" for k, v in r.items()), "ms", flush=True)


def main():
    import bpy
    for turn in range(3):
        for who, w, e in (("PRODUCT", "HS_W", "HS_ENG"), ("BASE", "HS_BASE", "HS_BASE_ENG")):
            env = dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[e], BLENDER_USER_RESOURCES=tempfile.mkdtemp())
            q = subprocess.run([sys.executable, "-u", ME, "child", sys.argv[1]], cwd=os.environ[w], env=env, capture_output=True, text=True, errors="replace")
            ls = [l for l in q.stdout.splitlines() if l.startswith("PRICE")]
            print(bpy.app.version_string.split()[0], who, ls[0] if ls else repr((q.stdout + q.stderr)[-500:]), flush=True)


if __name__ == "__main__":
    child(int(sys.argv[2])) if sys.argv[1] == "child" else main()
