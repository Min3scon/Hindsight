"""#916: a save that spells file paths anew is no change: no step, nothing cut, the same files after going back and reopening."""
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, runtime

D = tempfile.mkdtemp(prefix="hs916_")
print("RESULT", runtime.__file__)
bad = []


def tick():
    for i in [*bpy.data.objects, *bpy.data.materials, *bpy.data.volumes]:
        i.update_tag()
    bpy.context.view_layer.update()
    for _ in range(2):
        runtime._tick_once()
        datarec.tick()


def go(at):
    bpy.context.view_layer.objects.active = bpy.data.objects["Cube"]
    runtime.goto(bpy.context, at)


def look(what, steps, at):
    tick()
    ob, reg = bpy.data.objects["Cube"], runtime.reg()
    h = reg.history_for(idmap.uid_of(ob))
    nodes, m = bpy.data.materials["M"].node_tree.nodes, ob.modifiers
    files = {"Ocean": m["OCEAN"].filepath, "Cache": m["MESH_CACHE"].filepath, "Fluid": m["FLUID"].domain_settings.cache_directory,
             "IES": nodes["IES"].filepath, "Script": nodes["Script"].filepath, "Volume": bpy.data.volumes["V"].filepath}
    wrong = [k for k, v in files.items() if os.path.normpath(bpy.path.abspath(v)) != os.path.join(D, "tex", k)]
    got = (sum(len(x.entries) for x in reg.histories.values()), h.cursor)
    ok = got == (steps, at) and not wrong
    print("RESULT", "ok  " if ok else "FAIL", what, got, "wanted", (steps, at), wrong)
    if not ok:
        bad.append(what)


def test_a_save_is_no_change():
    H.fresh()
    ob = H.make_mesh(100, name="Cube")
    for t in ("OCEAN", "MESH_CACHE", "FLUID"):
        ob.modifiers.new(t, t)
    ob.modifiers["FLUID"].fluid_type = "DOMAIN"
    mat, vol = bpy.data.materials.new("M"), bpy.data.volumes.new("V")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    ies, osl = (mat.node_tree.nodes.new(t) for t in ("ShaderNodeTexIES", "ShaderNodeScript"))
    ies.name, osl.name, ies.mode, osl.mode = "IES", "Script", "EXTERNAL", "EXTERNAL"
    for x, attr, name in ((ob.modifiers["OCEAN"], "filepath", "Ocean"), (ob.modifiers["MESH_CACHE"], "filepath", "Cache"), (vol, "filepath", "Volume"),
                          (ob.modifiers["FLUID"].domain_settings, "cache_directory", "Fluid"), (ies, "filepath", "IES"), (osl, "filepath", "Script")):
        setattr(x, attr, os.path.join(D, "tex", name))
    vo = bpy.data.objects.new("V", vol)
    bpy.context.collection.objects.link(vo)
    for o in (ob, vo):
        datarec.set_tracked(o, True)
    tick()
    for x in (1, 2, 3):
        ob.location.x = x
        bpy.context.view_layer.update()
        datarec.commit(label=f"Move {x}", uids={idmap.uid_of(ob)})
    uid = idmap.uid_of(ob)
    go(1)
    look("before the save", 3, 1)
    for name in ("a", "b/deep"):
        os.makedirs(os.path.join(D, name))
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(D, name, "x.blend"), relative_remap=True)
        look("saved in " + name, 3, 1)
        bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath)
        look("opened in " + name, 3, 1)
        for at in (3, 0, 1):
            go(at)
            look(f"{name}, slider at {at}", 3, at)
    bpy.data.objects["Cube"].modifiers["OCEAN"].filepath = os.path.join(D, "other")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(D, "a", "y.blend"), relative_remap=True)
    tick()
    h = runtime.reg().history_for(uid)
    print("RESULT another file is a step:", (len(h.entries), h.cursor))
    assert (len(h.entries), h.cursor) == (2, 2) and not bad, bad


if __name__ == "__main__":
    H.run(test_a_save_is_no_change)
    H.finish()
