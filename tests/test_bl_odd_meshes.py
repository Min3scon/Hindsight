"""Data with a part missing (no points, no edges, no faces, no splines: #361) and collections linked from another file
(#359): every direct jump between two steps must give the scene as it was there, read from Blender itself."""
import hashlib
import itertools
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bmesh
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_real_undo as RU
from hindsight.bl import idmap, log, meshio, prefs, runtime
from hindsight.bl.adapters import colls
from hindsight.core import globaltl

C, D = bpy.context, bpy.data
TMP = tempfile.mkdtemp(prefix="hs_odd_")
CUBE = ([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)],
        [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])


# Edit Mode drops these when every value is zero, and doesn't list them: compared by value, below
ZERO = [("sharp_face", "BOOLEAN", "FACE"), ("material_index", "INT", "FACE"), ("sharp_edge", "BOOLEAN", "EDGE"),
        ("uv_seam", "BOOLEAN", "EDGE"), (".uv_seam", "BOOLEAN", "EDGE"), (".hide_vert", "BOOLEAN", "POINT"),
        (".hide_edge", "BOOLEAN", "EDGE"), (".hide_poly", "BOOLEAN", "FACE")]


def add(name, data):
    ob = D.objects.new(name, data)
    C.scene.collection.objects.link(ob)
    return ob


def mesh(name, verts=(), edges=(), faces=()):
    me = D.meshes.new(name)
    me.from_pydata(list(verts), list(edges), list(faces))
    return add(name, me)


def move(name):
    D.objects[name].location.x += 1.0


def in_edit(name, op):
    for o in C.scene.objects:
        o.select_set(o.name == name)
    C.view_layer.objects.active = D.objects[name]
    bpy.ops.object.mode_set(mode="EDIT")
    (bpy.ops.curve if D.objects[name].type == "CURVE" else bpy.ops.mesh).select_all(action="SELECT")
    op()
    bpy.ops.object.mode_set(mode="OBJECT")


def tree(c):
    return sorted((ch.name, bool(ch.library), sorted(o.name for o in ch.objects), tree(ch)) for ch in c.children)


def seen():
    out = {"tree": tree(C.scene.collection)}
    for o in C.scene.objects:
        d, row = o.data, [tuple(o.location)]
        if o.type == "MESH":
            row += [len(d.vertices), len(d.edges), len(d.polygons), len(d.loops), [tuple(v.co) for v in d.vertices],
                    [tuple(e.vertices) for e in d.edges], [tuple(p.vertices) for p in d.polygons],
                    sorted(g.name for g in o.vertex_groups),
                    sorted((a.name, a.domain, a.data_type) for a in d.attributes
                           if a.name[0] != "." and a.name not in ("position", *(z[0] for z in ZERO))),
                    [(p.use_smooth, p.material_index, p.hide) for p in d.polygons], [v.hide for v in d.vertices],
                    [(e.use_edge_sharp, e.use_seam, e.hide) for e in d.edges],
                    [(k.name, len(k.data)) for k in (d.shape_keys.key_blocks if d.shape_keys else ())],
                    [m and m.name for m in d.materials]]
        elif o.type == "CURVE":
            row += [[tuple(p.co) for p in (s.bezier_points or s.points)] for s in d.splines]
        out[o.name] = row
    return out


def length():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def jumps(setup, ops, check=lambda: None):
    """Every direct jump between two steps, on the global timeline; check() after each one"""
    H.fresh()
    setup()
    L.track_all()
    L.tick_like("start")
    want = {length(): seen()}
    for i, op in enumerate(ops):
        op()
        L.tick_like(f"op{i}")
        want[length()] = seen()
    assert len(want) == len(ops) + 1, f"{len(want) - 1} steps for {len(ops)} operations"
    end = length()
    for a, b in itertools.permutations(sorted(want), 2):
        for p in (a, b):
            runtime.global_goto(C, p)
            L.tick_like("tick")
            got = seen()
            bad = [k for k in sorted(set(want[p]) | set(got)) if want[p].get(k) != got.get(k)]
            parts = [(k, w, g) for k in bad for w, g in itertools.zip_longest(want[p].get(k, ()), got.get(k, ())) if w != g]
            assert not bad, f"{a} -> {b}, at {p}: {[(k, str(w)[:90], str(g)[:90]) for k, w, g in parts[:3]]}"
            check()
            assert length() == end, f"{a} -> {b}: the jump added a step"


def no_points():
    kinds = {"points": ([(i, 0, 0) for i in range(20)],), "edges": (CUBE[0], [(0, 1), (1, 3)]), "faces": (CUBE[0], (), CUBE[1]),
             "keys": (CUBE[0], (), CUBE[1])}
    for kind, parts in kinds.items():
        def setup():
            ob = mesh("Odd", *parts)
            ob.vertex_groups.new(name="G").add([0], 0.5, "REPLACE")
            if kind in ("faces", "keys"):
                ob.data.uv_layers.new(name="UV")
                for dtype, domain in (("FLOAT", "POINT"), ("BOOLEAN", "EDGE"), ("INT", "FACE"), ("BYTE_COLOR", "CORNER")):
                    ob.data.attributes.new(f"my_{domain}", dtype, domain)
            for name in ("Basis", "K") if kind == "keys" else ():
                ob.shape_key_add(name=name)
            mesh("Z", CUBE[0], (), CUBE[1])
        jumps(setup, [lambda: move("Odd"), lambda: in_edit("Odd", lambda: bpy.ops.mesh.delete(type="VERT")),
                      lambda: move("Z"), lambda: move("Odd")])


def starts_empty():
    jumps(lambda: (mesh("Odd"), mesh("Z", CUBE[0], (), CUBE[1])),
          [lambda: move("Odd"), lambda: in_edit("Odd", lambda: bpy.ops.mesh.primitive_cube_add()), lambda: move("Z")])


def only_faces_gone():
    jumps(lambda: (mesh("Odd", CUBE[0], (), CUBE[1]), mesh("Z", CUBE[0], (), CUBE[1])),
          [lambda: move("Odd"), lambda: in_edit("Odd", lambda: bpy.ops.mesh.delete(type="ONLY_FACE")), lambda: move("Z"),
           lambda: in_edit("Odd", lambda: bpy.ops.mesh.delete(type="EDGE_FACE")), lambda: move("Odd")])


def edit_moves():
    """#407: a jump leaves Edit Mode first, where Blender drops an attribute that is zero everywhere: no step."""
    points = [(i, 0, 0) for i in range(20)]
    kinds = {"points": (points,), "two points": (points[:2],), "one edge": (points, [(0, 1)]),
             "chain": (points, [(i, i + 1) for i in range(19)]), **{z[0]: (CUBE[0], (), CUBE[1]) for z in ZERO}}

    def up():
        bm = bmesh.from_edit_mesh(D.objects["Odd"].data)
        for v in bm.verts:
            v.co.z += 1.0
        bmesh.update_edit_mesh(D.objects["Odd"].data)
    bad = []
    for kind, parts in kinds.items():
        def setup():
            me = mesh("Odd", *parts).data
            for name, dtype, domain in ZERO:
                if name == kind:
                    at = me.attributes.get(name) or me.attributes.new(name, dtype, domain)
                    at.data.foreach_set("value", [0] * len(at.data))
            mesh("Z", CUBE[0], (), CUBE[1])
        try:
            jumps(setup, [lambda: in_edit("Odd", up), lambda: move("Z")])
        except AssertionError as e:
            bad.append(f"{kind}: {e}")
    assert not bad, "\n".join(bad)


def print_without_points():
    """The stored print of a mesh without points and without "position" stays what older builds wrote: another one
    would count as a mesh changed without Hindsight, and leave its history out."""
    me = D.meshes.new("NoPoints")
    assert me.attributes.get("position") is None
    h = hashlib.blake2b(digest_size=16)
    h.update(repr(sorted(meshio.counts(me).items())).encode())
    for key, a in sorted(meshio.read_topology(me).items()):
        h.update(key.encode() + b"\0" + str(a.dtype).encode() + b"\0" + a.tobytes())
    assert meshio.fingerprint(me, algo="blake2b") == h.hexdigest(), "an older file's print no longer compares"


def curve_without_splines():
    def setup():
        cu = D.curves.new("Cu", "CURVE")
        cu.splines.new("POLY").points.add(3)
        add("Cu", cu)
        mesh("Z", CUBE[0], (), CUBE[1])
    jumps(setup, [lambda: move("Cu"), lambda: in_edit("Cu", lambda: bpy.ops.curve.delete(type="VERT")), lambda: move("Z")])


NUM = itertools.count()


def link_library(uid=None):
    path = os.path.join(TMP, f"lib_{uid}.blend")
    inner, outer = D.collections.new("Inner"), D.collections.new("LibColl")
    outer.children.link(inner)
    outer.objects.link(D.objects.new("LibA", D.meshes.new("LibAMesh")))
    if uid:
        outer[idmap.UID_PROP] = uid
    D.libraries.write(path, {outer}, fake_user=True)
    for c in (inner, outer):
        D.collections.remove(c)
    D.objects.remove(D.objects["LibA"])
    with D.libraries.load(path, link=True) as (_src, dst):
        dst.collections = ["LibColl"]
    C.scene.collection.children.link(dst.collections[0])
    mesh("Local", CUBE[0], (), CUBE[1])


def linked():
    return next(c for c in D.collections if c.library is not None and c.name == "LibColl")


def linked_collection():
    for uid in (None, "0123456789abcdef"):       # the library's file was made without Hindsight, or with it
        n = []

        def same_count():
            n.append(len(D.collections))
            assert n[-1] == n[0], f"collections: {[(c.name, bool(c.library)) for c in D.collections]}"
        jumps(lambda: link_library(uid), [lambda: move("Local"), lambda: C.scene.collection.children.unlink(linked()),
                                          lambda: move("Local")], same_count)


def linked_and_local_of_one_name():
    def setup():
        link_library()
        C.scene.collection.children.link(D.collections.new("LibColl"))
    jumps(setup, [lambda: move("Local"), lambda: C.scene.collection.children.unlink(linked()), lambda: move("Local")])


def linked_rows_of_older_files():
    H.fresh()
    link_library()
    top = C.scene.collection
    old = [[None, "LibColl", "scene"], [None, "Inner", None]]
    n = len(D.collections)
    colls._write_collection_tree(C.scene, old)
    assert [c.library is not None for c in top.children] == [True], "taken out by a step of an older file"
    c = linked()
    top.children.unlink(c)
    colls._write_collection_tree(C.scene, old)
    assert list(top.children) == [c] and len(D.collections) == n, tree(top)


def older_file_first_comparison():
    for uid in (None, "0123456789abcdef"):
        H.fresh()
        link_library(uid)
        L.track_all()
        L.tick_like("start")
        st = runtime._STATES[idmap.uid_of(C.scene)]
        tree_now, sets = st.values["scene", "collections"], st.values["scene", "coll_settings"]
        # as builds before #359 recorded them: the id in the library's file, or none; and what is inside
        st.values["scene", "collections"] = [[uid, "LibColl", "scene"], [None, "Inner", uid]]
        st.values["scene", "coll_settings"] = dict(sets, layers={
            vl: {uid: f for u, f in rows.items() if u.endswith("LibColl") and uid} for vl, rows in sets["layers"].items()})
        n = length()
        L.tick_like("first")
        assert length() == n, "the first comparison of an older file made a step"
        assert st.values["scene", "collections"] == tree_now and st.values["scene", "coll_settings"] == sets
        move("Local")
        L.tick_like("move")
        lc = next(c for c in C.view_layer.layer_collection.children if c.collection == linked())
        lc.exclude = True
        L.tick_like("exclude")
        assert length() == n + 2, length() - n


def linked_one_gone():
    H.fresh()
    link_library()
    row, top, said = colls.collection_tree(C.scene), C.scene.collection, []
    for c in [c for c in D.collections if c.library is not None]:
        D.collections.remove(c)
    was, log.error_once = log.error_once, lambda key, text, exc=None: said.append(text)
    try:
        colls._write_collection_tree(C.scene, row)
    finally:
        log.error_once = was
    assert not list(top.children) and not len(D.collections), tree(top)
    assert len(said) == 1 and "LibColl" in said[0], said


def make_library(path, uid=None, z=0):
    """A library file of its own at path: a collection LibColl, a material LibMat, an object LibOb"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    outer, ob, mat = D.collections.new("LibColl"), D.objects.new("LibOb", D.meshes.new("LibObMesh")), D.materials.new("LibMat")
    outer.objects.link(ob)
    if uid:
        outer[idmap.UID_PROP] = uid
    D.libraries.write(path, {outer, ob, mat}, fake_user=True)
    D.collections.remove(outer)
    D.objects.remove(ob)
    D.materials.remove(mat)


def link_from(path):
    with D.libraries.load(path, link=True) as (_src, dst):
        dst.collections, dst.materials = ["LibColl"], ["LibMat"]
    C.scene.collection.children.link(dst.collections[0])
    return dst.materials[0]


def set_material(name, mat):
    D.objects[name].material_slots[0].material = mat


REF_OF = idmap.ref_of


def path_ref(idb):
    """ref_of as builds before this one gave it: a library by its absolute path, here on another computer"""
    r, lib = REF_OF(idb), getattr(idb, "library", None)
    if lib is None or r is None:
        return r
    coll, _lib, name = r[len(idmap.LIB_PREFIX):].split(idmap._LIB_SEP)
    folder = os.path.basename(os.path.dirname(bpy.path.abspath(lib.filepath)))
    return idmap.LIB_PREFIX + idmap._LIB_SEP.join((coll, f"d:\\work\\old project\\{folder}\\lib.blend", name))


def strings(v):
    if isinstance(v, dict):
        v = [*v.keys(), *v.values()]
    if isinstance(v, (list, tuple, set)):
        return [t for x in v for t in strings(x)]
    return [v] if isinstance(v, str) else []


def moved_project(how, uid=None, two=False, old_rows=False):
    """A project with a library, saved in the middle of its history, moved, opened: no step nobody made, no later step gone,
    every jump still right. Saved where the linked data is in use: Blender leaves linked data without users out of the file."""
    H.fresh()
    base = os.path.join(TMP, f"SecretClient_{next(NUM)}")
    dirs = ["a", "b"] if two else ["a"]
    mats = []
    for d in dirs:
        make_library(os.path.join(base, d, "lib.blend"), uid)
    mesh("Local", CUBE[0], (), CUBE[1]).data.materials.append(None)
    for d in dirs:
        mats.append(link_from(os.path.join(base, d, "lib.blend")))
    main = os.path.join(base, "main.blend")
    bpy.ops.wm.save_as_mainfile(filepath=main, relative_remap=True)
    bpy.ops.file.make_paths_relative()
    idmap.ref_of = path_ref if old_rows else REF_OF
    L.track_all()
    L.tick_like("start")
    refs = lambda: ([c.library.filepath[-11:] if c.library else c.name for c in C.scene.collection.children],
                    [s.material and s.material.library.filepath[-11:] for s in D.objects["Local"].material_slots],
                    [lc.exclude for lc in C.view_layer.layer_collection.children], round(D.objects["Local"].location.x, 3))
    want = {length(): refs()}
    first = C.scene.collection.children[0]
    for op in (lambda: move("Local"), lambda: set_material("Local", mats[-1]), lambda: C.scene.collection.children.unlink(first),
               lambda: move("Local"), lambda: C.scene.collection.children.link(first), lambda: move("Local")):
        op()
        L.tick_like("op")
        want[length()] = refs()
    end = length()
    assert end - min(want) == 6, f"{end - min(want)} steps for 6 operations"
    at = end - 4                              # the material is in its slot, the collection not unlinked yet
    runtime.global_goto(C, at)
    L.tick_like("back")
    if how == "leak":
        leaks = [t for st in runtime._STATES.values() for t in strings(dict(st.values)) if "secretclient" in t.lower()]
        leaks += [t for t in strings(runtime.saved_prints()) if "secretclient" in t.lower()]
        assert not leaks, f"a folder name is stored: {leaks[:2]}"
        return
    bpy.ops.wm.save_mainfile()
    bpy.ops.wm.read_homefile(use_empty=True)
    idmap.ref_of = REF_OF
    new = base
    if how == "renamed":
        new = base + "_new"
        shutil.move(base, new)
    elif how == "elsewhere":                  # another disk: nothing of the old path is left
        new = os.path.join(tempfile.mkdtemp(dir="/dev/shm" if os.path.isdir("/dev/shm") else None), "p")
        shutil.move(base, new)
    elif how in ("library", "relocate"):
        shutil.move(os.path.join(base, "a"), os.path.join(base, "z"))
        if how == "library":                  # Blender itself reports the missing library on opening
            os.makedirs(os.path.join(base, "a"))
            shutil.copy(os.path.join(base, "z", "lib.blend"), os.path.join(base, "a", "lib.blend"))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(new, "main.blend"))
    prefs.FORCE["record_scope"] = "EVERYTHING"
    libs = [[(x.name, x.filepath) for x in D.libraries]]
    if how in ("library", "relocate"):
        lib = D.libraries[0]
        if how == "library":
            lib.filepath = "//z/lib.blend"
            lib.reload()
        else:
            bpy.ops.wm.lib_relocate(library=lib.name, directory=os.path.join(new, "z"), filename="lib.blend",
                                    files=[{"name": "lib.blend"}], relative_path=True)
        libs.append([(x.name, x.filepath) for x in D.libraries])
        want = {k: tuple([str(x).replace("a/lib", "z/lib") if isinstance(x, str) else x for x in v] if isinstance(v, list) else v
                         for v in w) for k, w in want.items()}
    L.tick_like("opened")
    assert length() == end, f"{how}: saved at step {at} of {end}, {length()} steps after opening; libraries {libs}"
    for p in [*sorted(want), *sorted(want, reverse=True)]:
        runtime.global_goto(C, p)
        L.tick_like("jump")
        assert refs() == want[p], f"{how}, at {p}: want {want[p]}, got {refs()}; libraries {libs}"
        assert length() == end, f"{how}: the jump to {p} added or dropped a step: {length()}, was {end}"


def moved_folder():
    bad = []
    for kw in (dict(how="reopened"), dict(how="renamed"), dict(how="renamed", uid="0123456789abcdef"), dict(how="elsewhere"),
               dict(how="library"), dict(how="relocate"), dict(how="renamed", two=True), dict(how="elsewhere", two=True),
               dict(how="reopened", old_rows=True), dict(how="elsewhere", old_rows=True), dict(how="renamed", two=True, old_rows=True)):
        try:
            moved_project(**kw)
            print("   ok", kw)
        except Exception as e:
            bad.append(f"{kw}: {type(e).__name__} {str(e)[:330]}")
            print("   RED", bad[-1])
        finally:
            idmap.ref_of = REF_OF
    assert not bad, f"{len(bad)} of 11 red:\n" + "\n".join(bad)


def other_library_of_one_name():
    """An older file's reference to a library that is gone does not mean another project's library of the same file name"""
    H.fresh()
    path = os.path.join(TMP, "two", "b", "lib.blend")
    make_library(path)
    link_from(path)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TMP, "two", "main.blend"), relative_remap=True)
    bpy.ops.file.make_paths_relative()
    ref = lambda folder: idmap.LIB_PREFIX + idmap._LIB_SEP.join(("collections", f"d:\\work\\old project\\{folder}\\lib.blend", "LibColl"))
    found = {f: idmap._find_linked(ref(f)) for f in ("b", "a")}
    assert found == {"b": D.collections["LibColl"], "a": None}, found


def uv_map_added_and_removed():
    jumps(lambda: (mesh("Odd", CUBE[0], (), CUBE[1]), mesh("Z", CUBE[0], (), CUBE[1])),
          [lambda: D.objects["Odd"].data.uv_layers.new(name="E") and None, lambda: move("Z"),
           lambda: D.objects["Odd"].data.uv_layers.remove(D.objects["Odd"].data.uv_layers["E"])])


def raise_first():
    bm = bmesh.from_edit_mesh(D.objects["Odd"].data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.z += 1.0
    bmesh.update_edit_mesh(D.objects["Odd"].data)


def undo_over_a_deleted_mesh():
    """Blender's own undo and redo over 'all points deleted': the step before it is found again"""
    for parts in ((CUBE[0], [(0, 1), (1, 3)]), (CUBE[0], (), CUBE[1])):
        H.fresh()
        mesh("Odd", *parts)
        mesh("Z", CUBE[0], (), CUBE[1])
        L.track_all()
        L.tick_like("start")
        r = RU.RealUndo()
        try:
            for i, op in enumerate((lambda: move("Odd"), lambda: in_edit("Odd", raise_first), lambda: move("Z"),
                                    lambda: in_edit("Odd", lambda: bpy.ops.mesh.delete(type="VERT")), lambda: move("Odd"))):
                r.op(f"op{i}", op)
            n = length()
            for d in ["undo"] * r.at + ["redo"] * r.at:
                _label, problems = r.move(d)
                L.tick_like("after")
                assert not problems and length() == n, f"{len(parts)} parts, {d} to {r.at}: {n} -> {length()} steps, {str(problems)[:250]}"
        finally:
            r.close()


def empty_material_slot():
    mats = lambda: D.objects["Odd"].data.materials
    jumps(lambda: mesh("Odd", CUBE[0], (), CUBE[1]),
          [lambda: mats().append(D.materials.new("M")), lambda: mats().append(None),
           lambda: mats().pop(index=1), lambda: mats().pop(index=0)])


def no_folder_names():
    """The history in the file does not hold the folder a library lies in"""
    moved_project("leak")


def own_zero_attribute():
    """An all-zero attribute the user adds is a step, also when its name is one of Blender's own"""
    for name, dtype, domain in (("uv_seam", "FLOAT", "CORNER"), ("sharp_edge", "FLOAT", "POINT"), (".hide_vert", "INT", "FACE")):
        H.fresh()
        mesh("Odd", CUBE[0], (), CUBE[1])
        L.track_all()
        L.tick_like("start")
        n = length()
        try:
            a = D.objects["Odd"].data.attributes.new(name, dtype, domain)
        except RuntimeError:
            continue                          # Blender keeps this name for its own type
        if a is None or (a.name, a.data_type, a.domain) != (name, dtype, domain):
            continue
        L.tick_like("add")
        assert length() == n + 1, f"{name} {dtype} {domain}: {length() - n} steps for the new attribute"


try:
    for fn in (other_library_of_one_name, no_folder_names, own_zero_attribute, undo_over_a_deleted_mesh, uv_map_added_and_removed, empty_material_slot,
               no_points, starts_empty, only_faces_gone, edit_moves, print_without_points, curve_without_splines, linked_collection,
               linked_and_local_of_one_name, linked_rows_of_older_files,
               older_file_first_comparison, linked_one_gone, moved_folder):   # last: CI keeps a log's end
        H.run(fn)
finally:
    shutil.rmtree(TMP, ignore_errors=True)
H.finish()
