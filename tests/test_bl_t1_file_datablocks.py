"""D154 (#13): with Record everything, making and deleting a file-level datablock (an image, action, palette,
brush, line style, mask, texture...) is taken back like a text's (D152): going back over the making removes
it (when nothing uses it), going back over its deletion makes it again, exactly, from a snapshot of it (the
datablock written and loaded with Blender's library functions); forward the other way round. A change of its
settings between is a step too, put back from the snapshot."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ctypes
import struct
import tempfile
import wave

import bpy
import tests.harness as H
from tests.test_bl_t1_loose_data import texts_walk
from hindsight.bl import idmap, multires, runtime


class _Data:
    """bpy.data as it is now (a fresh scene replaces it)."""
    def __getattr__(self, name):
        return getattr(bpy.data, name)


D = _Data()


def _r(v):
    return tuple(round(x, 4) for x in v) if hasattr(v, "__len__") else round(v, 4)


def _tmp(name):
    return os.path.join(tempfile.gettempdir(), name)


def _cache_file():
    """A cache file: an Alembic file written from the scene, opened."""
    abc = _tmp("made.abc")
    if not os.path.exists(abc):
        bpy.ops.wm.alembic_export(filepath=abc)
    bpy.ops.cachefile.open(filepath=abc)
    D.cache_files[-1].name = "Made"


def _sculpt(fn):
    C = bpy.context
    C.view_layer.objects.active = D.objects["A"]
    bpy.ops.object.mode_set(mode="SCULPT")
    fn(C.scene.tool_settings.sculpt)
    bpy.ops.object.mode_set(mode="OBJECT")


def _curve_brush(sculpt):
    """Sculpt Mode's brush: a local brush that strokes along a curve (a linked brush asset's paint curve
    is made in its library: never recorded)."""
    brush = D.brushes.new("CurveBrush", mode="SCULPT")
    brush.stroke_method = "CURVE"
    if bpy.app.version < (4, 3):
        sculpt.brush = brush
        return
    brush.asset_mark()
    try:
        bpy.ops.brush.asset_activate(asset_library_type="LOCAL", relative_asset_identifier="Brush/CurveBrush")
    except RuntimeError:        # 5.0 on Windows
        bpy.ops.brush.asset_activate(asset_library_type="LOCAL", relative_asset_identifier="Brush\\CurveBrush")
    assert sculpt.brush == brush, sculpt.brush


def _pcp(raw):
    """(SDNA number, size) of PaintCurvePoint, from the DNA block of a .blend Blender wrote."""
    def strings(tag, i):
        i = raw.index(tag, i) + 8
        out = []
        for _ in range(int.from_bytes(raw[i - 4:i], "little")):
            j = raw.index(b"\0", i)
            out.append(bytes(raw[i:j]))
            i = j + 1
        return out, i
    _names, i = strings(b"NAME", next(p for p, c, n in multires.blend_blocks(bytes(raw)) if c == b"DNA1"))
    types, i = strings(b"TYPE", i)
    i = raw.index(b"TLEN", i) + 4
    tlen = struct.unpack_from(f"<{len(types)}H", raw, i)
    i = raw.index(b"STRC", i + 2 * len(types)) + 8
    t = types.index(b"PaintCurvePoint")
    for k in range(int.from_bytes(raw[i - 4:i], "little")):
        if int.from_bytes(raw[i:i + 2], "little") == t:
            return k, tlen[t]
        i += 4 + 4 * int.from_bytes(raw[i + 2:i + 4], "little")


def _pc_written(pc):
    """(the paint curve as Blender writes it, its head size, PaintCurvePoint's (SDNA number, size), its own block's
    (offset, length): its struct ends with points, tot_points and add_index)."""
    raw = bytearray(multires.snapshot_bytes(pc))
    blk = next((p, n) for p, c, n in multires.blend_blocks(bytes(raw)) if c == b"PC\0\0")
    return raw, 32 if raw[7:9] == b"17" else 24, _pcp(raw), blk


def _points(pc):
    """A paint curve's points ((x, y) of each): Python has no way to read them, so read as Blender writes them."""
    raw, hs, (k, size), _blk = _pc_written(pc)
    for p, c, n in multires.blend_blocks(bytes(raw)):
        if c == b"DATA" and struct.unpack_from("<i", raw, p + (4 if hs == 32 else 16))[0] == k:
            return tuple(_r(struct.unpack_from("<2f", raw, p + hs + i + 12)) for i in range(0, n - hs, size))
    return ()


def _with_points(pc, pts):
    """A copy of the paint curve with points pts: only the paint curve operators in a 3D view make points (headless,
    add_point crashes), so it is loaded from the bytes Blender writes it as, given the points."""
    raw, hs, (k, size), (p, n) = _pc_written(pc)
    end = p + n
    body = bytearray(size * len(pts))
    for i, xy in enumerate(pts):
        struct.pack_into("<2f", body, i * size + 12, *xy)          # bez.vec[1]: where the point is
    addr = 0x7E57_0000_0000_0010                                    # an old address no other block has
    struct.pack_into("<Qi", raw, end - 16, addr, len(pts))
    raw[end:end] = (struct.pack("<4siQqq", b"DATA", k, addr, len(body), len(pts)) if hs == 32
                    else struct.pack("<4siQii", b"DATA", len(body), addr, k, len(pts))) + body
    path, before = _tmp("points.blend"), set(D.paint_curves)
    with open(path, "wb") as fh:
        fh.write(raw)
    with D.libraries.load(path, link=False) as (src, dst):
        dst.paint_curves = list(src.paint_curves)
    return next(x for x in D.paint_curves if x not in before)


def _move_point(pc, i, xy):
    """Move a paint curve's point, in its memory: Python has no way to (the paint curve operators need a 3D view)."""
    _raw, hs, (_k, size), (_p, n) = _pc_written(pc)
    end = pc.as_pointer() + n - hs                                  # the struct's end in memory
    assert ctypes.c_int.from_address(end - 8).value > i            # tot_points: the layout is the one read
    (ctypes.c_float * 2).from_address(ctypes.c_uint64.from_address(end - 16).value + i * size + 12)[:] = xy


def _paint_curve(sculpt):
    """A paint curve with two points: made in Sculpt Mode for the brush, its points given as _with_points does."""
    assert bpy.ops.paintcurve.new() == {"FINISHED"}
    pc = D.paint_curves[-1]
    made = _with_points(pc, [(10.0, 20.0), (30.0, 40.0)])
    pc.user_remap(made)
    bpy.data.batch_remove([pc])
    made.name = "Made"


def _sound():
    wav = _tmp("made.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(bytes(1600))
    D.sounds.load(wav).name = "Made"


def _movie_clip():
    png = _tmp("made.png")
    img = D.images.new("ClipFrame", 4, 4)
    img.filepath_raw, img.file_format = png, "PNG"
    img.save()
    D.images.remove(img)
    D.movieclips.load(png).name = "Made"


# kind: (make it, read its state, change a setting[, set the scene up before the baseline])
KINDS = {
    "images": (lambda: D.images.new("Made", 8, 8, alpha=True),
               lambda i: (i.size[:], i.generated_type, i.alpha_mode, i.use_fake_user),
               lambda i: setattr(i, "generated_type", "UV_GRID")),
    "actions": (lambda: setattr(D.actions.new("Made"), "use_fake_user", True),
                lambda a: (a.use_frame_range, _r(a.frame_start), _r(a.frame_end), a.use_fake_user),
                lambda a: (setattr(a, "use_frame_range", True), setattr(a, "frame_end", 42.0))),
    "particles": (lambda: setattr(D.particles.new("Made"), "use_fake_user", True),     # no object uses it
                  lambda p: (p.count, _r(p.lifetime), p.use_fake_user),
                  lambda p: (setattr(p, "count", 77), setattr(p, "lifetime", 12.5))),
    "palettes": (lambda: setattr(D.palettes.new("Made").colors.new(), "color", (0.1, 0.2, 0.3)),
                 lambda p: tuple(_r(c.color) for c in p.colors),
                 lambda p: setattr(p.colors[0], "color", (0.7, 0.6, 0.5))),
    "brushes": (lambda: setattr(D.brushes.new("Made"), "strength", 0.25),
                lambda b: (_r(b.strength), b.size),
                lambda b: setattr(b, "size", 77)),
    "linestyles": (lambda: setattr(D.linestyles.new("Made"), "thickness", 2.5),
                   lambda s: (_r(s.thickness), _r(s.color)),
                   lambda s: setattr(s, "color", (0.9, 0.1, 0.2))),
    "masks": (lambda: D.masks.new("Made").layers.new(name="L1"),
              lambda m: (tuple(x.name for x in m.layers), m.frame_end),
              lambda m: setattr(m, "frame_end", 99)),
    "textures": (lambda: setattr(D.textures.new("Made", "CLOUDS"), "noise_scale", 0.5),
                 lambda t: (t.type, _r(t.noise_scale)),
                 lambda t: setattr(t, "noise_scale", 1.75)),
    "cache_files": (_cache_file,
                    lambda c: (os.path.basename(c.filepath), _r(c.scale), _r(c.frame_offset)),
                    lambda c: (setattr(c, "scale", 2.5), setattr(c, "frame_offset", 3.0))),
    "paint_curves": (lambda: _sculpt(_paint_curve),
                     lambda p: (p.name, p.get("note"), _points(p)),
                     lambda p: (p.__setitem__("note", "changed"), _move_point(p, 1, (50.0, 60.0))),
                     lambda: _sculpt(_curve_brush)),
    "sounds": (_sound,
               lambda s: (os.path.basename(s.filepath), s.use_mono),
               lambda s: setattr(s, "use_mono", True)),
    "fonts": (lambda: setattr(D.fonts.load(os.path.join(bpy.utils.system_resource("DATAFILES", path="fonts"),
                                                         "DejaVuSansMono.woff2")), "name", "Made"),
              lambda f: (os.path.basename(f.filepath), f.get("note")),
              lambda f: (f.__setitem__("note", "changed"),
                         setattr(f, "filepath", os.path.join(os.path.dirname(f.filepath), "Inter.woff2")))),
    "movieclips": (_movie_clip,
                   lambda m: (os.path.basename(m.filepath), m.frame_start),
                   lambda m: setattr(m, "frame_start", 7)),
}


def _fake_gp():
    g = D.grease_pencils.new("Made")      # to 4.5: an annotation; 5.0 on: Grease Pencil data with no object
    g.use_fake_user = True
    g.layers.new("Notes")
    return g


OPACITY = "annotation_opacity" if hasattr(bpy.data, "grease_pencils_v3") else "opacity"     # 4.3 to 4.5
KINDS["grease_pencils"] = (_fake_gp, lambda g: (len(g.layers), _r(getattr(g.layers[0], OPACITY)), g.get("note"),
                                                g.use_fake_user),
                           lambda g: (g.__setitem__("note", "changed"), setattr(g.layers[0], OPACITY, 0.5)))


def _fake_annotation():
    a = D.annotations.new("Made")         # 5.0 on: annotations are their own kind (4.2: grease_pencils)
    a.use_fake_user = True
    a.layers.new("Notes")


if hasattr(bpy.data, "annotations"):     # D176
    KINDS["annotations"] = (_fake_annotation,
                            lambda a: (len(a.layers), _r(a.layers[0].annotation_opacity), a.get("note"),
                                       a.use_fake_user),
                            lambda a: (a.__setitem__("note", "changed"), setattr(a.layers[0], "annotation_opacity", 0.5)))


def _fake(coll, *args):
    """Object data no object uses, kept with a fake user."""
    d = getattr(D, coll).new("Made", *args)
    d.use_fake_user = True
    return d


def _tri():
    _fake("meshes").from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])


def _data_kind(coll, args, attr, value):
    return (lambda: _fake(coll, *args), lambda d: (_r(getattr(d, attr)) if isinstance(value, float)
                                                   else getattr(d, attr), d.use_fake_user),
            lambda d: setattr(d, attr, value))


KINDS["meshes"] = (_tri, lambda m: (len(m.polygons), _r(m.vertices[0].co), m.use_fake_user),
                   lambda m: setattr(m.vertices[0], "co", (0.0, 0.0, 1.0)))
def _cloud():
    p = _fake("pointclouds")
    if hasattr(p, "resize"):            # 5.x: two points (4.2 has no Python way to add points)
        p.resize(2)


def _cloud_change(p):
    p["note"] = "changed"
    p.attributes.new("weight", "FLOAT", "POINT")
    if len(p.points):
        p.points[1].co = (1.0, 2.0, 3.0)


KINDS["pointclouds"] = (_cloud, lambda p: (p.get("note"), p.use_fake_user, sorted(a.name for a in p.attributes),
                                           tuple(_r(x.co) for x in p.points)), _cloud_change)
for _k in [("curves", ("CURVE",), "bevel_depth", 0.25), ("metaballs", (), "resolution", 0.5),
           ("lattices", (), "points_u", 4), ("armatures", (), "display_type", "STICK"),
           ("cameras", (), "lens", 85.0), ("lights", ("POINT",), "energy", 250.0),
           ("lightprobes", ("VOLUME",), "influence_distance", 3.0), ("speakers", (), "volume", 0.5),
           ("volumes", (), "frame_offset", 3), ("hair_curves", (), "surface_uv_map", "UV")]:
    KINDS[_k[0]] = _data_kind(*_k)
# D175: a collection no scene uses (kept with a fake user)
KINDS["collections"] = (lambda: _fake("collections"), lambda c: (c.hide_render, c.color_tag, c.use_fake_user),
                        lambda c: (setattr(c, "hide_render", True), setattr(c, "color_tag", "COLOR_03")))


def walk(kind):
    make, state, change, *setup = KINDS[kind]
    coll = lambda: getattr(bpy.data, kind)

    def read():
        idb = coll().get("Made")
        return None if idb is None else state(idb)
    states = texts_walk(read, [("make", make), ("change", lambda: change(coll()["Made"])),
                               ("delete", lambda: bpy.data.batch_remove([coll()["Made"]]))],  # (no remove() for some kinds)
                        *setup)
    assert states[0] is None and states[-1] is None and states[1] != states[2], (kind, states)



def _test(kind):
    def t():
        walk(kind)
    t.__name__ = f"test_{kind}_made_changed_and_deleted"
    return t


TESTS = [_test(k) for k in KINDS]


def test_object_data_its_object_left_with_a_fake_user():
    """A mesh kept with a fake user is snapshotted once its object is deleted: going back over the mesh's
    deletion makes it again, and going back over the object's gives the object that mesh again (one mesh,
    with its id); forward the other way round."""
    def setup():
        D.objects["A"].data.name = "AMesh"
        D.objects["A"].data.use_fake_user = True

    def read():
        ob, m = D.objects.get("A"), D.meshes.get("AMesh")
        return (ob is not None and ob.data == m, m and len(m.vertices), m and idmap.uid_of(m),
                sorted(x.name for x in D.meshes if x.name.startswith("AMesh")))
    states = texts_walk(read, [("delete A", lambda: D.objects.remove(D.objects["A"])),
                               ("delete mesh", lambda: D.meshes.remove(D.meshes["AMesh"]))], setup)
    assert [s[0] for s in states] == [True, False, False] and states[1][1] == 8, states


def test_object_data_its_object_left_with_no_user_is_not_snapshotted():
    """D174: deleting an object leaves its mesh with no user (Blender drops it at save); only object data
    kept with a fake user is snapshotted, or every operation after would write that mesh again."""
    from hindsight.bl.adapters.keys import SNAP_PREFIX
    _states, h = _scene_ops([("delete A", lambda: D.objects.remove(D.objects["A"]))],
                            lambda: "A" in D.objects, lambda: setattr(D.objects["A"].data, "name", "AMesh"))
    snaps = [v[3] for k, v in runtime._STATES[idmap.uid_of(bpy.context.scene)].values.items()
             if k[1].startswith(SNAP_PREFIX) and v[0] == "meshes"]
    assert len(h.entries) == 1 and D.meshes["AMesh"].users == 0 and snaps == [], (len(h.entries), snaps)


def test_object_data_with_no_user_stays_over_a_jump():
    """D174: object data with no user isn't recorded, so no jump takes it away either: it stays until Blender
    drops it at save (going back over its object's deletion gives the object that mesh again)."""
    def read():
        ob, m = D.objects.get("A"), D.meshes.get("AMesh")
        return (ob is not None and ob.data == m, m and len(m.vertices), "Img" in D.images,
                sorted(x.name for x in D.meshes if x.name.startswith("AMesh")))
    texts_walk(read, [("delete A", lambda: D.objects.remove(D.objects["A"])),
                      ("make image", lambda: setattr(D.images.new("Img", 4, 4), "use_fake_user", True))],
               lambda: setattr(D.objects["A"].data, "name", "AMesh"))


def test_a_collection_only_an_instance_uses_is_made_again():
    """D175: a collection no scene holds, only a collection instance uses (with an object in it): going back
    over its deletion makes it again with its id and its object (the file's, not a copy)."""
    def setup():
        c = D.collections.new("Inst")
        c.objects.link(D.objects.new("InInst", None))
        e = D.objects.new("Instancer", None)
        e.instance_type, e.instance_collection = "COLLECTION", c
        bpy.context.scene.collection.objects.link(e)

    def read():
        c = D.collections.get("Inst")
        return (c and [o.name for o in c.objects], c and idmap.uid_of(c),
                sorted(o.name for o in D.objects if o.name.startswith("InInst")))
    states = texts_walk(read, [("delete Inst", lambda: D.collections.remove(D.collections["Inst"]))], setup)
    assert states[0][0] == ["InInst"], states


def test_a_collection_instance_points_at_its_collection_made_again():
    """D178: deleting the collection an instance uses is a scene step, and the instance's cleared pointer a step
    of its own. Going back over both on the global timeline points the instance at the collection again: the
    instance is written before the scene makes the collection again, so its pointer waits for it."""
    def setup():
        c = D.collections.new("Inst")
        e = D.objects.new("Instancer", None)
        e.instance_type, e.instance_collection = "COLLECTION", c
        bpy.context.scene.collection.objects.link(e)
    read = lambda: (getattr(D.objects["Instancer"].instance_collection, "name", None), "Inst" in D.collections)
    states, _h = _scene_ops([("delete Inst", lambda: D.collections.remove(D.collections["Inst"]))], read, setup)
    sp = bpy.context.scene.hindsight
    sp.use_global = True
    try:
        for pos in (0, 1, 0):
            runtime.global_goto(bpy.context, pos)
            assert read() == states[pos], (pos, read(), states[pos])
    finally:
        sp.use_global = False


def test_a_collection_holding_a_scene_object_leaves_it_to_the_object():
    """D177: a collection no scene holds but holding a scene's object (light linking does that) isn't
    snapshotted: going back over the object's deletion brings the object back into the scene, not a copy."""
    def setup():
        c = D.collections.new("Holds")
        c.use_fake_user = True
        c.objects.link(D.objects["A"])
    read = lambda: ("A" in bpy.context.scene.objects, sorted(o.name for o in D.objects if o.name.startswith("A")),
                    "Holds" in D.collections and [o.name for o in D.collections["Holds"].objects])
    states = texts_walk(read, [("delete A", lambda: D.objects.remove(D.objects["A"]))], setup)
    assert states[0][2] == ["A"], states        # #102 review 2: a jump never takes the collection away


def test_a_collection_holding_a_scene_object_is_made_changed_and_deleted():
    """#102 review 3: a collection no scene holds but holding a scene's object (light linking makes one) is
    recorded as the other collections are: its settings, an object in no scene put in it, a light linking
    state and its deletion are taken back, and the scene's object is never copied."""
    def make():
        c = D.collections.new("Holds")
        c.use_fake_user = True
        c.objects.link(D.objects["A"])

    def exclude():
        c = D.collections["Holds"]          # (collection_objects is in the order of objects)
        c.collection_objects[list(c.objects).index(D.objects["A"])].light_linking.link_state = "EXCLUDE"

    def read():
        c = D.collections.get("Holds")
        return (c and (c.hide_render, c.color_tag, c.use_fake_user, sorted(o.name for o in c.objects),
                       [x.light_linking.link_state for x in c.collection_objects]),
                "A" in bpy.context.scene.objects, sorted(o.name for o in D.objects if o.name.startswith("A")))
    states = texts_walk(read, [("make", make),
                               ("settings", lambda: (setattr(D.collections["Holds"], "hide_render", True),
                                                     setattr(D.collections["Holds"], "color_tag", "COLOR_03"))),
                               ("an object in no scene", lambda: D.collections["Holds"].objects.link(D.objects.new("Loose", None))),
                               ("light linking", exclude),
                               ("delete", lambda: D.collections.remove(D.collections["Holds"]))])
    assert all(a != b for a, b in zip(states, states[1:])), states


def test_made_again_keeps_its_id_and_users():
    """What uses a datablock deleted and made again (a texture's image) uses it again, with its id."""
    def make():
        img = D.images.new("Made", 4, 4)
        tex = D.textures.new("UsesIt", "IMAGE")
        tex.image = img
        tex.use_fake_user = True
    uid = {}

    def read():
        t = D.textures.get("UsesIt")
        img = None if t is None else t.image
        if img is not None:
            uid.setdefault("first", idmap.uid_of(img))
            assert idmap.uid_of(img) == uid["first"], (idmap.uid_of(img), uid)
        return None if img is None else img.name
    states = texts_walk(read, [("make", make), ("delete", lambda: D.images.remove(D.images["Made"]))])
    assert states == [None, "Made", None], states
    # going back over the making of both: the image goes too, once the texture that used it has gone
    runtime._goto_history(runtime.history_of(bpy.context.scene), 0, True)
    assert "UsesIt" not in D.textures and "Made" not in D.images, (list(D.textures), list(D.images))


def test_digest_reads_a_pointer_to_data_not_written_as_null():
    """Blender reads a pointer to data the snapshot doesn't hold as null. 5.0 writes such a pointer (an
    image's runtime data) as an address from the counter the blocks' addresses come from, so a custom
    property block before it changes it: two snapshots that differ only there have one digest, and a
    changed data word changes it."""
    from hindsight.bl import multires
    from hindsight.bl.adapters import loose
    raw = bytearray(multires.snapshot_bytes(D.images.new("Digest", 4, 4)))
    blocks = multires.blend_blocks(bytes(raw))
    info = loose._dna_info(bytes(raw), blocks)
    hs, so = loose._heads(raw)
    p = next(p for p, c, _ in blocks if c == b"IM\0\0")
    entry = info[1][int.from_bytes(raw[p + so:p + so + 4], "little")]
    ptrs, run = (set(x.tolist()) for x in entry[1:3])
    run.update(i for a, m in entry[3].tolist() for i in range(a, a + m))    # nor a name or path (read to its end)
    word = lambda o: raw[p + hs + o:p + hs + o + 8]
    at = p + hs + next(o for o in sorted(ptrs) if o % 8 == 0 and not any(word(o)))         # a null pointer
    data = p + hs + next(o for o in range(64, 1600, 8) if o not in ptrs and any(word(o))   # a set data word
                         and not run.intersection(range(o, o + 8)))     # (not an ID's runtime field: D156)
    before = loose._digest(bytes(raw), blocks, info)
    raw[at:at + 8] = (0x76387C9A9BBE7070).to_bytes(8, "little")
    assert loose._digest(bytes(raw), blocks, info) == before, "a pointer to nothing in the snapshot changed the digest"
    raw[data] ^= 1
    assert loose._digest(bytes(raw), blocks, info) != before, "a changed data word kept the digest"


def test_every_snapshot_has_the_same_dna():
    """Blender 5.x writes the DNA block with an address that depends on the datablock before it: two
    collections kept a DNA each, and a changed one could bring another."""
    from hindsight.bl.adapters import snapdigest
    _fake("collections")
    b = D.collections.new("Other")
    b.use_fake_user = True
    b.objects.link(D.objects.new("InOther", None))
    ids = {snapdigest._dna_of(r, multires.blend_blocks(r))[1] for r in map(multires.snapshot_bytes, D.collections)}
    assert len(D.collections) >= 2 and len(ids) == 1, ids


def _leftovers():
    """Unused datablocks of several kinds, each with a change a person can make to it."""
    a = D.objects["A"]
    for i in range(4):
        c = D.collections.new("Left%d" % i)
        c.use_fake_user = True
        c.objects.link(a if i < 2 else D.objects.new("Nowhere%d" % i, D.meshes.new("NowhereMesh%d" % i)))
    act = D.actions.new("LeftAct")
    me = D.meshes.new("LeftMesh")
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    D.texts.new("LeftText").write("a")
    for x in (act, me, D.materials.new("LeftMat"), D.worlds.new("LeftWorld"), D.images.new("LeftImage", 4, 4)):
        x.use_fake_user = True


def _set(coll, name, attr, v):
    return lambda: setattr(getattr(D, coll)[name], attr, v)


_LEFT_ACTS = [("own object", _set("objects", "Nowhere2", "location", (1, 2, 3))),
              ("own mesh", lambda: D.meshes["NowhereMesh3"].from_pydata([(0, 0, 1)], [], [])),
              ("collection", _set("collections", "Left0", "hide_render", True)),
              ("colour", _set("collections", "Left1", "color_tag", "COLOR_03")),
              ("object in", lambda: D.collections["Left1"].objects.link(D.objects["Nowhere2"])),
              ("action", _set("actions", "LeftAct", "use_cyclic", True)),
              ("mesh", lambda: setattr(D.meshes["LeftMesh"].vertices[0], "co", (5, 0, 0))),
              ("text", lambda: D.texts["LeftText"].write("b")),
              ("material", _set("materials", "LeftMat", "diffuse_color", (1, 0, 0, 1))),
              ("world", _set("worlds", "LeftWorld", "color", (1, 0, 0))),
              ("image", _set("images", "LeftImage", "alpha_mode", "NONE"))]


def _left_read():
    c = lambda n: (x := D.collections.get(n)) and (x.hide_render, x.color_tag, sorted(o.name for o in x.objects))
    v = lambda m: (m := D.meshes.get(m)) and [tuple(p.co) for p in m.vertices]
    o = D.objects.get("Nowhere2")
    return (c("Left0"), c("Left1"), o and tuple(o.location), v("NowhereMesh3"), v("LeftMesh"), D.actions["LeftAct"].use_cyclic,
            D.texts["LeftText"].as_string(), tuple(D.materials["LeftMat"].diffuse_color), tuple(D.worlds["LeftWorld"].color),
            D.images["LeftImage"].alpha_mode, D.objects["A"].location.x)


def test_leftovers_make_no_step_of_their_own():
    """#1117: a collection no scene holds is snapshotted with its objects: a scene's object moved or edited was found in it
    again, two collections per operation, as a step nobody made."""
    from tests import t1_gate_lib as L
    L.fresh_scene()
    _leftovers()
    L.track_all()
    L.tick_like("baseline")
    a, made = D.objects["A"], []
    steps = lambda: sum(L.lengths().values())
    for i in range(20):
        was = steps()
        if i % 2:
            a.location.x += 1
        else:
            a.data.vertices[0].co.x += 0.1
            a.data.update()
        L.tick_like("act")
        now = steps()
        L.tick_like("idle")
        made.append((now - was, steps() - now))
    assert made == [(1, 0)] * 20, made


def test_a_change_to_a_leftover_is_a_step_at_once():
    """#1117: also of an object only such a collection holds; then every place of the slider, both ways."""
    texts_walk(_left_read, _LEFT_ACTS
               + [("delete", lambda: D.collections.remove(D.collections["Left0"]))], _leftovers)


def test_leftovers_after_a_reopen():
    """#1117: a leftover's snapshot holds a scene's object as it was: opening the file is no step, a change after it is one."""
    from tests import t1_gate_lib as L
    from tests.test_bl_t1_loose_data import datarec_resolve
    L.fresh_scene()
    _leftovers()
    L.track_all()
    L.tick_like("baseline")
    for x in (1, 2, 3):
        D.objects["A"].location.x = x
        L.tick_like("move")
    D.collections["Left1"].hide_render = True
    L.tick_like("hide")
    steps = lambda: sum(L.lengths().values())
    was, path = steps(), _tmp("left.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    from hindsight.bl import prefs
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for _ in range(3):
        L.tick_like("idle")
    assert steps() == was, (was, steps())
    states = [_left_read()]
    for label, fn in _LEFT_ACTS[:4] + [("move", _set("objects", "A", "location", (9, 0, 0)))]:
        n = steps()
        fn()
        L.tick_like(label)
        L.tick_like("idle")
        assert steps() == n + 1, (label, n, steps())
        states.append(_left_read())
    h = runtime.history_of(bpy.context.scene)
    end, n = len(h.entries), steps()
    for k in (3, 2, 1, 0, 1, 2, 3, 4):          # (the scene's own steps: the last act is the object's)
        runtime._goto_history(h, end - 4 + k, True)
        datarec_resolve()
        L.tick_like("idle")
        assert _left_read()[:4] == states[k][:4], (k, _left_read()[:4], states[k][:4])
        assert steps() == n, (k, n, steps())


def test_digest_leaves_out_what_custom_properties_hold():
    """Custom property blocks are left out of the digest (the D151 writer puts them back), and so is the data
    they point to: 4.2 writes a text property's buffer with its byte after the end left as it was in memory."""
    from hindsight.bl import multires
    from hindsight.bl.adapters import loose
    img = D.images.new("Digest", 4, 4)
    img["note"] = "walk cycle"
    raw = bytearray(multires.snapshot_bytes(img))
    blocks = multires.blend_blocks(bytes(raw))
    info = loose._dna_info(bytes(raw), blocks)
    before = loose._digest(bytes(raw), blocks, info)
    raw[raw.index(b"walk cycle\0")] ^= 1
    assert loose._digest(bytes(raw), blocks, info) == before, "a custom property's text changed the digest"


def test_digest_leaves_out_what_is_after_the_end_of_a_name():
    """Blender reads a name or a path up to its end. 5.0 writes a brush asset's catalog name with what is
    after its end as it was in memory: that is left out of the digest, and a changed letter changes it."""
    from hindsight.bl import multires
    from hindsight.bl.adapters import loose
    img = D.images.new("Digest", 4, 4)
    raw = bytearray(multires.snapshot_bytes(img))
    blocks = multires.blend_blocks(bytes(raw))
    info = loose._dna_info(bytes(raw), blocks)
    before = loose._digest(bytes(raw), blocks, info)
    at = raw.index(b"IM" + img.name.encode() + b"\0")
    raw[at + len(img.name) + 6] = 0x5A
    assert loose._digest(bytes(raw), blocks, info) == before, "a byte after the end of the name changed the digest"
    raw[at + 3] ^= 1
    assert loose._digest(bytes(raw), blocks, info) != before, "a changed letter kept the digest"


def test_digest_leaves_out_what_is_after_the_end_of_a_string():
    """4.2 writes a string (an F-Curve's path) as a block of its length rounded up to 4 bytes, what is after
    its end as it was in memory, so an action loaded again read as changed (t1_prop corpus 411076cc4a42):
    that is left out of the digest, and a changed letter changes it. (5.x writes the string to its end.)"""
    from hindsight.bl import multires
    from hindsight.bl.adapters import loose
    ob = D.objects.new("Digest", None)
    ob.keyframe_insert("color", index=0)
    raw = bytearray(multires.snapshot_bytes(ob.animation_data.action))
    blocks = multires.blend_blocks(bytes(raw))
    info = loose._dna_info(bytes(raw), blocks)
    hs, _so = loose._heads(raw)
    p, n = next((p, n) for p, c, n in blocks if c == b"DATA" and raw[p + hs:p + hs + 6] == b"color\0")
    assert n - hs == (8 if bpy.app.version < (4, 4) else 6), n - hs
    raw[p + hs + 6:p + n] = bytes(n - hs - 6)
    before = loose._digest(bytes(raw), blocks, info)
    if n - hs == 8:
        raw[p + hs + 6:p + n] = b"er"
        assert loose._digest(bytes(raw), blocks, info) == before, "bytes after the end of a string changed the digest"
    raw[p + hs] ^= 1
    assert loose._digest(bytes(raw), blocks, info) != before, "a changed letter kept the digest"


def test_digest_reads_every_byte_of_a_long_string():
    """A raw data block (SDNA number 0) has no struct layout: it was read as struct 0 (`Link`, two pointers in
    16 bytes), so in a block of 16 bytes or more every word that wasn't a block's address was left out, and an
    F-Curve path changed in its first 8 bytes of a word to another of its length kept the action's digest."""
    from hindsight.bl import multires
    from hindsight.bl.adapters import loose
    ob = D.objects.new("Digest", None)
    path = '["prop_001_with_a_long_name"]'
    ob[path[2:-2]] = 0.0
    ob.keyframe_insert(path)
    raw = bytearray(multires.snapshot_bytes(ob.animation_data.action))
    blocks = multires.blend_blocks(bytes(raw))
    info = loose._dna_info(bytes(raw), blocks)
    hs, _so = loose._heads(raw)
    p = next(p for p, c, _ in blocks if c == b"DATA" and raw[p + hs:p + hs + len(path)] == path.encode())
    before = loose._digest(bytes(raw), blocks, info)
    for at in (2, path.index("1"), 20):       # in words 0, 1 and 2
        raw[p + hs + at] ^= 1
        assert loose._digest(bytes(raw), blocks, info) != before, f"a changed letter {at} kept the digest"
        raw[p + hs + at] ^= 1


def test_digest_leaves_out_the_runtime_fields_of_an_id():
    """D156: an ID's session number and depsgraph tags are written, but given again when it is read (a file
    opened again, a snapshot loaded): they are left out of the digest."""
    from hindsight.bl import multires
    from hindsight.bl.adapters import loose
    img = D.images.new("Digest", 4, 4)
    raw = bytearray(multires.snapshot_bytes(img))
    blocks = multires.blend_blocks(bytes(raw))
    info = loose._dna_info(bytes(raw), blocks)
    hs, _so = loose._heads(raw)
    p = next(p for p, c, _ in blocks if c == b"IM\0\0")
    at = raw.find(img.session_uid.to_bytes(4, "little"), p + hs + 48, p + hs + 400)     # past "IMDigest"
    if at < 0:              # 5.x doesn't write it
        assert bpy.app.version >= (5, 0), "4.2 writes the session number"
        return
    before = loose._digest(bytes(raw), blocks, info)
    raw[at] ^= 1
    assert loose._digest(bytes(raw), blocks, info) == before, "the session number changed the digest"


def test_going_back_over_a_duplicate_takes_its_action_away():
    """D155: going back over duplicating an animated object takes away the copy of its action the duplicate
    made, as Blender's undo does (no position had it as data nothing uses); forward, it is back."""
    from tests import t1_gate_lib as L, t1_ops as T
    from tests.test_bl_t1_loose_data import datarec_resolve
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    T.select("A")
    D.objects["A"].keyframe_insert("color", frame=1)
    L.tick_like("key")
    T.duplicate("A").fn()
    L.tick_like("dup")
    acts = lambda: sorted((a.name, a.users) for a in D.actions)
    after = acts()
    assert len(after) == 2, after
    h = runtime.history_of(bpy.context.scene)
    runtime._goto_history(h, len(h.entries) - 1, True)
    datarec_resolve()
    assert acts() == [after[0]], acts()
    runtime._goto_history(h, len(h.entries), True)
    datarec_resolve()
    assert acts() == after, (acts(), after)


def _back_and_forth(op, read):
    """Run op on object A, then go back over its step and forward again: [read() after, back, forward]."""
    from tests import t1_gate_lib as L, t1_ops as T
    from tests.test_bl_t1_loose_data import datarec_resolve
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    T.select("A")
    op(D.objects["A"])
    L.tick_like("op")
    out = [read()]
    h = runtime.history_of(D.objects["A"])
    for pos in (len(h.entries) - 1, len(h.entries)):
        runtime._goto_history(h, pos, True)
        datarec_resolve()
        out.append(read())
    return out


def test_going_back_over_keying_takes_its_action_away():
    """D162: going back over the first keyframe takes away the action it made, as Blender's undo does; forward,
    it is back with its id and keys."""
    read = lambda: sorted((a.name, idmap.uid_of(a), a.users, len(_fcurves(a)))
                          for a in D.actions)
    after, back, fwd = _back_and_forth(lambda ob: ob.keyframe_insert("color", frame=1), read)
    assert len(after) == 1 and back == [] and fwd == after, (after, back, fwd)


def test_going_back_over_a_slot_takes_the_material_it_made_away():
    """D163: going back over giving an object a new material takes the material away, as Blender's undo does;
    forward, it is back with its id, name and settings."""
    def op(ob):
        m = D.materials.new("Made")
        m.diffuse_color = (0.25, 0.5, 0.75, 1.0)
        m.roughness = 0.125
        ob.data.materials.append(m)
    read = lambda: (lambda m: m and (idmap.uid_of(m), tuple(_r(x) for x in m.diffuse_color), _r(m.roughness),
                                     [s.material == m for s in D.objects["A"].material_slots]))(D.materials.get("Made"))
    after, back, fwd = _back_and_forth(op, read)
    assert after and back is None and fwd == after, (after, back, fwd)


def test_a_linked_duplicate_waits_for_both_materials_its_owner_makes_again():
    """D164: going forward over giving a shared mesh two new materials, a linked duplicate whose step comes
    first writes its slots while both materials are gone; once the owner has made them again, both hold them."""
    from tests import t1_gate_lib as L, t1_ops as T
    from tests.test_bl_t1_loose_data import datarec_resolve
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    T.duplicate("A", True).fn()
    L.tick_like("dup")
    a, b = D.objects["A"], D.objects["A.001"]
    T.select("A")
    for n in ("Made0", "Made1"):
        a.data.materials.append(D.materials.new(n))
    L.tick_like("mats")
    read = lambda: [[s.material and s.material.name for s in ob.material_slots] for ob in (a, b)]
    after = read()
    assert after == [["Made0", "Made1"]] * 2, after
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    for h in (ha, hb):
        runtime._goto_history(h, len(h.entries) - 1, True)
        datarec_resolve()
    assert read() == [[], []] and D.materials.get("Made0") is None, (read(), list(D.materials))
    for h in (hb, ha):                          # the duplicate first: its slots wait for both materials
        runtime._goto_history(h, len(h.entries), True)
        datarec_resolve()
    assert read() == after, (read(), after)
    from hindsight.bl import adapters
    assert not adapters.MISSING_REFS.get(idmap.uid_of(b)), adapters.MISSING_REFS    # D60: forgotten once written


def _fcurves(a):
    """An action's F-Curves (5.0 on: in its layers' channel bags)."""
    if hasattr(a, "fcurves"):
        return list(a.fcurves)
    return [fc for ly in a.layers for st in ly.strips for cb in st.channelbags for fc in cb.fcurves]


def _scene_ops(ops, read, setup=None):
    """A fresh recorded scene (setup() first), then ops (one step each): (states, the scene's history)."""
    from tests import t1_gate_lib as L
    from tests.test_bl_t1_loose_data import run_ops
    L.fresh_scene()
    if setup is not None:
        setup()
    L.track_all()
    L.tick_like("baseline")
    return run_ops(ops, read), runtime.history_of(bpy.context.scene)


def _goto(h, pos):
    from tests.test_bl_t1_loose_data import datarec_resolve
    runtime._goto_history(h, pos, True)
    datarec_resolve()


def test_made_data_something_unrecorded_uses_stays_and_is_no_step():
    """#116: going back over the making of a datablock that something Hindsight doesn't record uses (here
    the paint tool's palette; on 4.2 the brush entering Sculpt Mode makes) leaves it, and the next
    operation counted it as made at that position: a step there that threw every later step away."""
    def make():
        pal = D.palettes.new("Made")
        bpy.context.scene.tool_settings.image_paint.palette = pal
    from tests import t1_gate_lib as L
    _states, h = _scene_ops([("make", make), ("image", lambda: D.images.new("Img", 4, 4))],
                            lambda: ("Made" in D.palettes, "Img" in D.images))
    _goto(h, 0)
    assert "Made" in D.palettes and "Img" not in D.images, (list(D.palettes), list(D.images))
    L.tick_like("next operation")
    assert (h.cursor, len(h.entries)) == (0, 2), (h.cursor, len(h.entries))
    _goto(h, 2)
    assert D.images.get("Img") is not None and "Made" in D.palettes


def test_going_back_over_an_image_setting_keeps_its_paint():
    """#102 review 4: going back over a change of an image's settings replaces it with its snapshot, which
    holds no pixels of an image painted and not saved: the paint is kept."""
    def make():
        D.images.new("Painted", 4, 4).pixels.foreach_set([0.25, 0.5, 0.75, 1.0] * 16)
    read = lambda: (lambda i: i and (i.alpha_mode, _r(tuple(i.pixels[:4]))))(D.images.get("Painted"))
    states, h = _scene_ops([("make", make), ("alpha", lambda: setattr(D.images["Painted"], "alpha_mode", "PREMUL"))],
                           read)
    for pos in (1, 2):
        _goto(h, pos)
        assert read() == states[pos], (pos, read(), states[pos])


def test_going_back_over_keying_keeps_what_no_action_record_holds():
    """#102 review 5: going back over the first keyframe takes its action away (D162); forward, it is made
    again intact, with the F-Curve modifiers, pose markers and frame range no action record holds."""
    def op(ob):
        ob.keyframe_insert("color", frame=1)
        a = ob.animation_data.action
        _fcurves(a)[0].modifiers.new("NOISE")
        a.pose_markers.new("Pose")
        a.use_frame_range, a.frame_end = True, 42.0
    read = lambda: sorted((idmap.uid_of(a), [m.type for fc in _fcurves(a) for m in fc.modifiers],
                           [m.name for m in a.pose_markers], a.use_frame_range, _r(a.frame_end)) for a in D.actions)
    after, back, fwd = _back_and_forth(op, read)
    assert after and after[0][1] == ["NOISE"] and back == [] and fwd == after, (after, back, fwd)


def test_a_datablock_that_cant_be_snapshotted_is_kept():
    """#102 review 2: a datablock whose snapshot fails stays in the inventory, so no jump takes it away
    (there is no snapshot to make it again)."""
    from hindsight.bl import multires
    real = multires.snapshot_bytes

    def snap(idb, *a, **k):
        if idb.name == "Broken":
            raise RuntimeError("can't be written")
        return real(idb, *a, **k)
    multires.snapshot_bytes = snap
    try:
        read = lambda: sorted(i.name for i in D.images if i.name in ("Broken", "Other"))
        _states, h = _scene_ops([("broken", lambda: setattr(D.images.new("Broken", 4, 4), "use_fake_user", True)),
                                 ("other", lambda: setattr(D.images.new("Other", 4, 4), "use_fake_user", True))], read)
        _goto(h, len(h.entries) - 1)
        assert read() == ["Broken"], read()
    finally:
        multires.snapshot_bytes = real


def test_an_inventory_from_before_snapshots_takes_nothing_away():
    """#102 review 7: an inventory recorded before a kind was snapshotted (an older build: texts, materials and
    worlds only) doesn't hold that kind's datablocks; a jump to it takes none of them away."""
    from hindsight.bl.adapters import loose
    from tests import t1_gate_lib as L
    L.fresh_scene()
    D.images.new("Kept", 4, 4).use_fake_user = True
    idmap.claim(D.images["Kept"])
    L.track_all()
    kinds = loose._SNAP_COLLS
    loose._SNAP_COLLS = ()                  # recorded as an older build does
    try:
        L.tick_like("baseline")
        D.texts.new("one")
        L.tick_like("text one")
    finally:
        loose._SNAP_COLLS = kinds
    D.texts.new("two")
    L.tick_like("text two")
    h = runtime.history_of(bpy.context.scene)
    _goto(h, len(h.entries) - 1)
    assert "Kept" in D.images and "two" not in D.texts, (list(D.images), list(D.texts))


def test_going_back_over_deleting_a_world_makes_no_material():
    """#102 review 6: write_material makes a material again for an id it doesn't find (D163), and the scene
    writes its world's record with it: a world gone from the file came back as a Material with its id."""
    from hindsight.bl import adapters
    from hindsight.bl.adapters import materials
    from hindsight.bl.adapters.keys import WORLD_PREFIX
    from tests import t1_gate_lib as L
    L.fresh_scene()
    w = D.worlds.new("Sky")
    u = idmap.claim(w)
    rec = materials.material_record(w, "")
    D.worlds.remove(w)
    adapters.ADAPTERS["scene"].write(bpy.context.scene, {WORLD_PREFIX + u: rec})
    assert idmap.find(u) is None and "Sky" not in D.materials, (idmap.find(u), list(D.materials))


def test_made_again_uses_the_objects_it_used():
    """#102 review 3: a snapshot holds the objects its datablock uses (particle settings' instance object):
    made again, it uses the scene's object, not a copy carrying its id."""
    def make():
        p = D.particles.new("Made")
        p.use_fake_user = True
        p.render_type = "OBJECT"
        p.instance_object = D.objects["A"]
    read = lambda: ((lambda p: p and p.instance_object and p.instance_object.name)(D.particles.get("Made")),
                    sorted(o.name for o in D.objects))
    texts_walk(read, [("make", make), ("delete", lambda: D.particles.remove(D.particles["Made"]))])


def test_a_record_from_another_blender_keeps_the_loose_read_going():
    """#102 review 1: a snapshot record kept as it was recorded by another Blender (D156) has a DNA id this
    Blender never wrote: reading the loose data raised KeyError at every operation."""
    from hindsight.bl.adapters import loose
    from hindsight.bl.adapters.keys import DNA_PREFIX, SNAP_PREFIX
    _states, _h = _scene_ops([("make", lambda: setattr(D.images.new("Made", 4, 4), "use_fake_user", True))],
                             lambda: "Made" in D.images)
    sc = bpy.context.scene
    st = runtime._STATES[idmap.uid_of(sc)]
    u = idmap.uid_of(D.images["Made"])
    rec = list(st.values[("scene", SNAP_PREFIX + u)])
    st.values[("scene", DNA_PREFIX + "other")] = st.values[("scene", DNA_PREFIX + rec[1])]
    rec[1] = "other"
    st.values[("scene", SNAP_PREFIX + u)] = rec
    loose.forget_snapshots()                # as when the file is opened (in another Blender)
    loose._DNA.clear()
    loose._DINFO.pop("other", None)
    out = loose.scene_loose(sc)
    assert u in out[loose.INV_LOOSE] and out.get(DNA_PREFIX + out[SNAP_PREFIX + u][1]), sorted(out)[:6]


REVIEW = [test_going_back_over_deleting_a_world_makes_no_material, test_made_again_uses_the_objects_it_used,
          test_a_record_from_another_blender_keeps_the_loose_read_going,
          test_going_back_over_an_image_setting_keeps_its_paint,
          test_going_back_over_keying_keeps_what_no_action_record_holds,
          test_a_datablock_that_cant_be_snapshotted_is_kept, test_an_inventory_from_before_snapshots_takes_nothing_away]


if __name__ == "__main__":
    for t in [test_leftovers_make_no_step_of_their_own, test_a_change_to_a_leftover_is_a_step_at_once,
              test_leftovers_after_a_reopen] + TESTS + REVIEW + [test_made_again_keeps_its_id_and_users, test_digest_reads_a_pointer_to_data_not_written_as_null,
                      test_object_data_its_object_left_with_a_fake_user,
                      test_object_data_its_object_left_with_no_user_is_not_snapshotted,
                      test_object_data_with_no_user_stays_over_a_jump,
                      test_made_data_something_unrecorded_uses_stays_and_is_no_step,
                      test_a_collection_only_an_instance_uses_is_made_again,
                      test_a_collection_instance_points_at_its_collection_made_again,
                      test_a_collection_holding_a_scene_object_leaves_it_to_the_object,
                      test_a_collection_holding_a_scene_object_is_made_changed_and_deleted,
                      test_a_linked_duplicate_waits_for_both_materials_its_owner_makes_again,
                      test_going_back_over_keying_takes_its_action_away,
                      test_going_back_over_a_slot_takes_the_material_it_made_away,
                      test_every_snapshot_has_the_same_dna,
                      test_digest_leaves_out_what_custom_properties_hold,
                      test_going_back_over_a_duplicate_takes_its_action_away,
                      test_digest_leaves_out_the_runtime_fields_of_an_id,
                      test_digest_leaves_out_what_is_after_the_end_of_a_name,
                      test_digest_leaves_out_what_is_after_the_end_of_a_string,
                      test_digest_reads_every_byte_of_a_long_string]:
        H.run(t)
    H.finish()
