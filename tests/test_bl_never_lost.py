"""#385: a jump never takes an object or its data out of the file for good. Every object type, every way to come into
being: back over it, save and open twice, then every step again: the same objects, places and data."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests import test_bl_scene_links as S

D = bpy.data
SKIP = {"rna_type", "session_uid", "users", "use_fake_user", "use_extra_user", "is_evaluated", "tag", "original", "name_full",
        "is_runtime_data", "is_library_indirect", "id_data", "library", "animation_data", "bound_box", "users_collection",
        "users_scene", "children", "children_recursive", "is_editmode", "asset_data", "preview", "select", "select_head",
        "select_tail", "library_weak_reference", "is_missing", "mode", "matrix_world",
        "storage_type"}       # how Blender 5 packs an attribute in memory: a save changes it


def rows(st, base, out, depth=0):
    """{path: value} of everything Blender lets one read of st; another datablock counts by its name."""
    for p in st.bl_rna.properties:
        k = p.identifier
        if k in SKIP:
            continue
        try:
            v = getattr(st, k)
        except Exception:
            continue
        at = f"{base}.{k}"
        if p.type == "POINTER":
            if isinstance(v, bpy.types.ID):
                out[at] = v.name
            elif v is not None and depth < 3:
                rows(v, at, out, depth + 1)
        elif p.type == "COLLECTION":
            out[at] = len(v)
            for i, it in enumerate(v if depth < 3 else ()):
                if it is None:                  # an empty material slot
                    out[f"{at}[{i}]"] = None
                elif not isinstance(it, bpy.types.ID):
                    rows(it, f"{at}[{i}]", out, depth + 1)
        elif getattr(p, "is_array", False):
            out[at] = repr([[round(y, 4) for y in x] if hasattr(x, "__len__") else round(x, 4) for x in v])
        else:
            out[at] = round(v, 4) if isinstance(v, float) else repr(v)


def shapes():
    out = {}
    for o in {o for sc in D.scenes for o in sc.objects}:
        rows(o, o.name, out)
        if o.data is not None:
            rows(o.data, o.name + ".data", out)
    return out


def armature():
    ob = D.objects.new("Armature", D.armatures.new("Armature"))
    S.one().collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    for i in range(2):
        b = ob.data.edit_bones.new(f"Bone{i}")
        b.head, b.tail, b.roll = (0, 0, i), (0, 0.5, i + 1), 0.3
    ob.data.edit_bones[1].parent = ob.data.edit_bones[0]
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.data.collections.new("Arm").assign(ob.data.bones[1])
    ob.pose.bones[1].rotation_mode = "XYZ"
    ob.pose.bones[1].rotation_euler.x = 0.5
    return ob


def grease_pencil():
    add = getattr(bpy.ops.object, "grease_pencil_add" if bpy.app.version >= (4, 3) else "gpencil_add")
    add(type="STROKE")
    return bpy.context.object


def mesh():
    ob = S.new("Mesh")
    D.scenes["Scene"].collection.objects.link(ob)
    ob.shape_key_add(name="Basis")
    ob.shape_key_add(name="Up").data[1].co.z = 2
    ob.vertex_groups.new(name="Group").add([0, 2], 0.5, "REPLACE")
    ob.modifiers.new("Subdivision", "SUBSURF")
    return ob


def dressed():
    """A mesh with nothing but a material: that one goes with its last user."""
    ob = S.new("Dressed")
    ob.data.materials.append(D.materials.new("Dress"))
    return ob


def spline(kind, n):
    cu = D.curves.new(kind, type=kind)
    sp = cu.splines.new("NURBS")
    sp.points.add(n - 1)
    for i, p in enumerate(sp.points):
        p.co = (i, i % 2, 0, 1)
    return cu


def hair():
    d = D.hair_curves.new("Hair")
    d.add_curves([3, 2])
    d.position_data.foreach_set("vector", [float(i) for i in range(15)])
    return d


def points():
    d = D.pointclouds.new("Points")
    d.resize(3)
    d.attributes["position"].data.foreach_set("vector", [float(i) for i in range(9)])
    return d


def meta():
    d = D.metaballs.new("Meta")
    d.elements.new().co.x = 1
    return d


def picture():
    ob = D.objects.new("Picture", None)
    ob.empty_display_type, ob.data = "IMAGE", D.images.new("Picture", 4, 4)
    return ob


def instance():
    c = D.collections.new("Shown")
    c.objects.link(S.new("Part"))
    ob = D.objects.new("Instance", None)
    ob.instance_type, ob.instance_collection = "COLLECTION", c
    return ob


MAKE = {"MESH": mesh, "dressed": dressed, "EMPTY": lambda: None, "CAMERA": lambda: D.cameras.new("Camera"),
        "SPEAKER": lambda: D.speakers.new("Speaker"), "LATTICE": lambda: D.lattices.new("Lattice"), "META": meta,
        "CURVE": lambda: spline("CURVE", 3), "SURFACE": lambda: spline("SURFACE", 4),
        "FONT": lambda: D.curves.new("Text", type="FONT"), "VOLUME": lambda: D.volumes.new("Volume"),
        "ARMATURE": armature, "GREASEPENCIL": grease_pencil, "CURVES": hair,
        "LIGHT_PROBE": lambda: D.lightprobes.new("Probe", "SPHERE"), "image": picture,
        "instance": instance, **{t: (lambda t=t: D.lights.new(t, type=t)) for t in ("POINT", "SUN", "SPOT", "AREA")}}
if bpy.app.version >= (4, 3):
    MAKE["POINTCLOUD"] = points


def make_all(scene="Scene"):
    for name, fn in MAKE.items():
        ob = fn()
        if not isinstance(ob, bpy.types.Object):
            ob = D.objects.new(name, ob)
        ob.name = "T_" + name
        for c in ob.users_collection:
            c.objects.unlink(ob)
        D.scenes[scene].collection.objects.link(ob)


def edit(suffix=""):
    def op():
        for o in [o for o in D.objects if o.name.startswith("T_") and o.name.endswith(suffix)]:
            o.location.x += 1
            o.scale.y = 2
        D.objects["T_POINT" + suffix].data.energy = 70
    return op


def check(ops):
    keep, S.shapes = S.shapes, shapes
    try:
        S.walk([*ops, S.move_y], reopen=True, saved_at=0)
    finally:
        S.shapes = keep


def test_every_type_is_here():
    S.setup()
    make_all()
    types = {i.identifier for i in bpy.types.Object.bl_rna.properties["type"].enum_items}
    miss = types - {o.type for o in D.objects} - {"GPENCIL", "GREASEPENCIL"}
    assert not miss - ({"POINTCLOUD"} if bpy.app.version < (4, 3) else set()), miss


def test_added():
    S.setup()
    check([make_all, edit()])


def test_a_mesh_with_no_points_comes_back():
    """A mesh that has no points yet has no position attribute: its making, undone and saved, is still made again."""
    def make():
        S.one().collection.objects.link(D.objects.new("T_NOPOINTS", D.meshes.new("NoPoints")))
    S.setup()
    check([make])


def test_opening_the_file_makes_no_step_of_a_shown_collection():
    """A collection only an instance shows is recorded as a snapshot, its meshes in it. Blender sets a bit on a mesh
    when it works out its texture space and clears it when the file is read: no change of the user's, so opening the
    file makes no "changed without Hindsight" step (which dropped the steps ahead)."""
    import os
    import tempfile
    S.setup()
    L.track_all()
    L.tick_like("baseline")
    at0 = L.max_seq()
    ob = instance()
    ob.name = "T_instance"
    S.one().collection.objects.link(ob)
    L.tick_like("made")
    S.move_y()
    L.tick_like("moved")
    L.goto_after(at0)
    seq = L.max_seq()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_nl_"), "f.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert L.max_seq() == seq, f"opening the file made a step: {L.max_seq()} after {seq}"


def test_kept_objects_are_in_no_scene_and_make_no_note():
    """What the history can't make again stays in the file when its making is undone: in no scene (so in no render
    and no time lapse), and the data only it uses is nothing to tell the user about."""
    from hindsight.bl import log
    S.setup()
    L.track_all()
    L.tick_like("baseline")
    at0 = L.max_seq()
    make_all()
    L.tick_like("made")
    said, keep = [], log.warn
    log.warn = said.append
    try:
        L.goto_after(at0)
    finally:
        log.warn = keep
    kept = [o for o in D.objects if o.name.startswith("T_")]
    assert kept, "nothing was kept: this test needs an object the history can't make again"
    assert not [o.name for o in kept if o.users_scene or o.users_collection], "a kept object is still in a scene"
    assert not [t for t in said if "can't be taken away" in t], said
    from hindsight.bl import cleanup
    cleanup.remove()                    # Remove Hindsight data: nothing can bring them back, so they go
    assert not [o.name for o in D.objects if o.name.startswith("T_")], "a kept object outlived the history"


def test_duplicated():
    S.setup()
    make_all()

    def copy():
        for o in [o for o in S.one().objects if o.name.startswith("T_")]:
            c = o.copy()
            c.data = o.data.copy() if o.data is not None else None
            S.one().collection.objects.link(c)
    check([copy, edit(".001")])


def test_made_with_a_scene():
    S.setup()
    check([S.copy_scene("EMPTY", "Two"), lambda: make_all("Two"), edit()])


def test_made_by_a_full_copy():
    S.setup()
    make_all()
    check([S.copy_scene("FULL_COPY", "Two"), edit(".001")])


def from_file(link, scene):
    """An operation that brings every type from another file into the scene."""
    path = os.path.join(tempfile.mkdtemp(prefix="hs_lost_"), "lib.blend")
    make_all()
    D.libraries.write(path, {o for o in D.objects if o.name.startswith("T_")})
    S.setup()

    def op():
        with D.libraries.load(path, link=link) as (src, dst):
            dst.objects = [n for n in src.objects if n.startswith("T_")]
        for o in dst.objects:
            D.scenes[scene].collection.objects.link(o)
    return op


def test_appended():
    S.setup()
    check([from_file(False, "Scene"), edit()])


def linked(scene, *before):
    """Linked objects aren't recorded: they never leave a scene that is there, and come back with one that is made."""
    S.setup()
    op = from_file(True, scene)
    L.track_all()
    L.tick_like("baseline")
    seqs = [L.max_seq()]
    for fn in (*before, lambda: (op(), D.scenes[scene].collection.objects.link(S.new("New"))), S.move_y):
        fn()
        L.tick_like("op")
        seqs.append(L.max_seq())
    want = {o.name for o in D.scenes[scene].objects if o.library}
    assert len(want) == len(MAKE)
    L.goto_after(seqs[0])
    path = os.path.join(tempfile.mkdtemp(prefix="hs_lost_"), "f.blend")
    for _ in range(2):
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        S.prefs.FORCE["record_scope"] = "EVERYTHING"
    L.goto_after(seqs[-1])
    miss = want - {o.name for o in D.scenes[scene].objects if o.library}
    assert not miss, f"gone from {scene}: {sorted(miss)}; in the file: {sum(o.library is not None for o in D.objects)}"


def test_linked():
    linked("Scene")


def test_linked_into_a_made_scene():
    linked("Two", S.copy_scene("EMPTY", "Two"))


if __name__ == "__main__":
    for _n, _f in list(globals().items()):
        if _n.startswith("test_"):
            H.run(_f)
    H.finish()
