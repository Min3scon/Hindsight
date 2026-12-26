"""#918: a mesh that never had a point stops no slider, and the UV map that comes with the first shape added in Edit Mode is
part of that shape's step: every place shows what was there, and going back and forward makes and cuts no step."""
import os, random, sys, tempfile, uuid; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy, bmesh
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
from hindsight.core import globaltl
from hindsight.core.types import SETTINGS

C, D = bpy.context, bpy.data


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def steps():
    return {(h.uid, e.seq): e.meta.get("label") for h in runtime.reg().histories.values() for e in h.entries}


def look():
    return {o.name: (len(o.data.vertices), len(o.data.polygons), [u.name for u in o.data.uv_layers], sum(e.use_seam for e in o.data.edges),
                     round(sum(abs(c) for v in o.data.vertices for c in v.co), 2), round(o.location.x, 2)) for o in D.objects}


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def link(name, mesh):
    C.scene.collection.objects.link(D.objects.new(name, mesh))


def cube_in_edit(name="e"):
    C.view_layer.objects.active = D.objects[name]
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.primitive_cube_add(); bpy.ops.object.mode_set(mode="OBJECT")


def by_bmesh():
    b = bmesh.new(); bmesh.ops.create_cube(b, size=1); b.to_mesh(D.meshes["e"]); b.free()


def empty(points=(), name="e"):
    m = D.meshes.new(name); link(name, m)
    if points:
        m.from_pydata(points, [], [])


def two(): empty(); link("f", D.meshes["e"])


def imported():
    p = os.path.join(tempfile.mkdtemp(prefix="hs_obj_"), "e.obj")
    with open(p, "w") as f: f.write("o e\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    bpy.ops.wm.obj_import(filepath=p)


def seams(on):
    m = D.meshes["e"]; m.edges.foreach_set("use_seam", [on] * len(m.edges)); m.update()


def with_a_seam_list(): imported(); seams(True); seams(False)


def walk(seen, was, when):
    n = length()
    assert n == max(seen), f"{when}: {n} places, {max(seen)} were made"
    for k in [*range(n, -1, -1), *range(n + 1)]:
        runtime.goto(C, k); tick(); tick(); now = steps()
        assert now == was, f"{when}, place {k}: made {now.items() - was.items()}, cut {was.items() - now.items()}"
        assert look() == seen[k], f"{when}, place {k}: {look()}, not {seen[k]}"


def case(*does, seed=1):
    made, r = uuid.uuid4, random.Random(seed)          # which object records a shared mesh follows the ids
    uuid.uuid4 = lambda: uuid.UUID(int=r.getrandbits(128), version=4)
    try:
        H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"
        runtime.set_global(C, True); datarec.set_file_tracked(True); tick()
        seen = {length(): look()}
        for f in (lambda: empty([(0, 0, 0)], "h"), *does, lambda: setattr(D.objects["h"].location, "x", 1)):
            n = length(); f(); C.view_layer.update(); datarec.finish_operation("Did"); tick()
            assert length() == n + 1, f"one action, {length() - n} steps"
            seen[length()] = look()
        walk(seen, steps(), "in the session")
        path = os.path.join(tempfile.mkdtemp(prefix="hs_empty_"), "e.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path)
        runtime.set_global(C, True); tick(); walk(seen, steps(), "opened again")
    finally:
        uuid.uuid4 = made


def test_a_mesh_without_a_point(): case(empty)
def test_filled_in_edit_mode(): case(empty, cube_in_edit)
def test_filled_by_a_script(): case(empty, by_bmesh)
def test_points_without_a_uv_map(): case(lambda: empty([(0, 0, 0), (1, 0, 0), (0, 2, 0)]), cube_in_edit)
def test_an_imported_obj(): case(imported, cube_in_edit)
def test_an_imported_seam_list(): case(with_a_seam_list, cube_in_edit)
def test_a_seam_is_a_step(): case(imported, lambda: seams(True), lambda: seams(False))
def test_shared_by_two_objects(): [case(two, lambda: cube_in_edit(n), seed=s) for s in (1, 2) for n in "ef"]


if __name__ == "__main__":
    for test in [v for n, v in list(globals().items()) if n.startswith("test_")]:
        H.run(test)
    H.finish()
