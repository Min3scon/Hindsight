"""Read and write Hindsight channels on Blender meshes (numpy + foreach, no bmesh)."""
from __future__ import annotations

import contextlib
import hashlib

import bpy

import numpy as np

from . import whole
from ..core.types import (
    CHANNEL_TYPES, POSITION_KEY, EDGE_VERTS_KEY, CORNER_VERT_KEY, CORNER_EDGE_KEY, FACE_OFFSETS_KEY,
    Snapshot, make_key, split_key,
)

TOPO_KEYS = (EDGE_VERTS_KEY, CORNER_VERT_KEY, CORNER_EDGE_KEY, FACE_OFFSETS_KEY)
SCULPT_NAMES = {".sculpt_mask", ".sculpt_face_set", ".hide_vert", ".hide_edge", ".hide_poly"}
_SKIP_PREFIX = (".select", ".vs.", ".es.", ".pn.", ".uv_select", ".edge_verts", ".corner_vert",
                ".corner_edge", ".sculpt_dyntopo")      # D145: Dyntopo's node ids (5.3), not the sculpt

_bufs: dict = {}


def _buf(key: str, size: int, dtype) -> np.ndarray:
    """Reusable read buffer per channel (never handed out as a baseline)."""
    b = _bufs.get(key)
    if b is None or b.size != size or b.dtype != np.dtype(dtype):
        b = np.empty(size, dtype)
        _bufs[key] = b
    return b


def keep_buffers(keys) -> None:
    """Let go of the read buffers of channels not in keys (the last commit's channels): without it
    every attribute name ever read kept a buffer the size of its mesh for the whole session."""
    for k in [k for k in _bufs if k not in keys]:
        del _bufs[k]


def counts(me) -> dict:
    return {"POINT": len(me.vertices), "EDGE": len(me.edges),
            "FACE": len(me.polygons), "CORNER": len(me.loops)}


def _recordable(attr, sculpt_only: bool) -> bool:
    if attr.data_type not in CHANNEL_TYPES or attr.domain not in ("POINT", "EDGE", "FACE", "CORNER"):
        return False
    name = attr.name
    if name == "position":
        return False
    if name in SCULPT_NAMES:
        return True
    if name.startswith(_SKIP_PREFIX):
        return False
    if sculpt_only:
        return attr.data_type in ("FLOAT_COLOR", "BYTE_COLOR")
    return True


def channel_keys(me, sculpt_only: bool) -> list:
    keys = [POSITION_KEY]
    for a in me.attributes:
        if _recordable(a, sculpt_only):
            keys.append(make_key(a.name, a.domain, a.data_type))
    return keys


def read_channel(me, key: str, out: np.ndarray | None = None, reuse: bool = False) -> np.ndarray | None:
    """Read a channel as a flat native array. None if the attribute does not exist."""
    name, domain, dtype_name = split_key(key)
    attr = me.attributes.get(name)
    if attr is None or attr.data_type != dtype_name or attr.domain != domain:
        return None
    native, width, prop = CHANNEL_TYPES[dtype_name]
    n = len(attr.data) * width
    if out is None:
        out = _buf(key, n, native) if reuse else np.empty(n, native)
    attr.data.foreach_get(prop, out)
    return out


def write_channel(me, key: str, arr: np.ndarray | None) -> None:
    """Write a channel. arr None -> remove the attribute."""
    name, domain, dtype_name = split_key(key)
    attr = me.attributes.get(name)
    if arr is None:
        if attr is not None and name != "position":
            me.attributes.remove(attr)
        return
    if attr is not None and (attr.data_type != dtype_name or attr.domain != domain):
        me.attributes.remove(attr)
        attr = None
    if attr is None:
        attr = me.attributes.new(name, dtype_name, domain)
        if dtype_name in ("FLOAT_COLOR", "BYTE_COLOR") and domain in ("POINT", "CORNER"):
            ca = me.color_attributes
            # Blender 5.0 forgets the active and default colour when their layer is removed (later
            # versions keep the name): a layer put back is them again, as when it was first added
            if not ca.active_color_name:
                ca.active_color_name = name
            if not ca.default_color_name:
                ca.default_color_name = name
    prop = CHANNEL_TYPES[dtype_name][2]
    attr.data.foreach_set(prop, arr)


def _int_attr(me, name: str, domain: str, dtype: str, count: int):
    """The mesh's own topology attribute (".edge_verts", ".corner_vert", ".corner_edge") if it is
    there as expected, else None. Reading or writing it is one copy of the array; the legacy
    collections (me.edges "vertices", me.loops "vertex_index") go element by element through
    RNA, 70 to 150 times slower (95 ms against 1.4 ms for the edges of a 1M-vertex mesh)."""
    a = me.attributes.get(name)
    if a is not None and a.domain == domain and a.data_type == dtype and len(a.data) == count:
        return a
    return None


def _corner_ints(me, attr_name: str, legacy: str, n: int) -> np.ndarray:
    """Corner vertex or edge indices: the attribute (".corner_vert", ".corner_edge"), the loops
    collection as the fallback."""
    out = np.empty(n, np.int32)
    a = _int_attr(me, attr_name, "CORNER", "INT", n)
    if a is not None:
        a.data.foreach_get("value", out)
    else:
        me.loops.foreach_get(legacy, out)
    return out


def _edge_verts(me, n_edges: int) -> np.ndarray:
    """The two vertices of every edge: the ".edge_verts" attribute, me.edges as the fallback."""
    out = np.empty(n_edges * 2, np.int32)
    a = _int_attr(me, ".edge_verts", "EDGE", "INT32_2D", n_edges)
    if a is not None:
        a.data.foreach_get("value", out)
    else:
        me.edges.foreach_get("vertices", out)
    return out


def _set_ints(me, name: str, domain: str, dtype: str, count: int, arr, legacy, legacy_prop: str) -> None:
    """Write topology indices through the attribute when it is there, else the legacy collection."""
    a = _int_attr(me, name, domain, dtype, count)
    if a is not None:
        a.data.foreach_set("value", arr)
    else:
        legacy.foreach_set(legacy_prop, arr)


def _face_offsets(me, n_faces: int, n_corners: int) -> np.ndarray:
    """Where each face's corners start, and the corner count last (n_faces + 1 ints). R077: from Blender's
    triangles (a face of n corners is n - 2 triangles, whatever its shape), counted per face and summed:
    `me.polygons.foreach_get("loop_start")` goes through RNA face by face (19 to 25 ms at 1M faces, 10 to 13
    through the triangles, which Blender usually has already). Never `calc_loop_triangles()`: forcing them
    again changed what a later operator did on Blender 4.2 (the T0 gate); reading them only builds Blender's
    own cache when it has none. The sizes must add up to the corner count, or the faces are read one by
    one as before: the result is the same array."""
    out = np.empty(n_faces + 1, np.int32)
    out[-1] = n_corners
    if not n_faces:
        return out
    try:
        ltp = me.loop_triangle_polygons
        if not len(ltp):
            raise ValueError("no triangles")
        tp = np.empty(len(ltp), np.int32)
        ltp.foreach_get("value", tp)
        if len(tp) and (int(tp.min()) < 0 or int(tp.max()) >= n_faces):
            raise ValueError("triangle of no face")
        sizes = np.bincount(tp, minlength=n_faces) + 2
        if int(sizes.sum()) != n_corners:
            raise ValueError("face sizes don't add up")
        out[0] = 0
        np.cumsum(sizes[:-1], out=out[1:-1])
        return out
    except Exception:
        me.polygons.foreach_get("loop_start", out[:-1])
        return out


def _topology_readers(me, c: dict) -> dict:
    def ev():
        return _edge_verts(me, c["EDGE"])

    def fo():
        return _face_offsets(me, c["FACE"], c["CORNER"])
    return {EDGE_VERTS_KEY: ev,
            CORNER_VERT_KEY: lambda: _corner_ints(me, ".corner_vert", "vertex_index", c["CORNER"]),
            CORNER_EDGE_KEY: lambda: _corner_ints(me, ".corner_edge", "edge_index", c["CORNER"]),
            FACE_OFFSETS_KEY: fo}


def read_topology(me) -> dict:
    return {k: read() for k, read in _topology_readers(me, counts(me)).items()}


def read_snapshot(me, sculpt_only: bool = False, ob=None, extras: bool = False) -> Snapshot:
    """The mesh as a Snapshot. With extras (an object recorded with Record everything), also its
    vertex group weights and shape key positions (read_extras)."""
    arrays = read_topology(me)
    for key in channel_keys(me, sculpt_only):
        a = read_channel(me, key)
        if a is not None:
            arrays[key] = a
    if extras and ob is not None:
        arrays.update(read_extras(ob, me))
    return Snapshot(counts(me), arrays)


# ----------------------------------------------------------------------------- D43: weights, shape keys
# Restoring a topology step rebuilds the mesh, which drops vertex group weights and leaves shape
# keys with the old number of points. For objects recorded with Record everything they are channels
# too: one per vertex group (the weight, NaN where a vertex isn't in the group) and one per shape key
# (its positions, in key order). Groups and keys are written back by name; which groups and keys
# exist (and the keys' settings) isn't changed here. Blender's API only writes weights from 0 to 1;
# a weight outside that (Blender's bevel and inset can leave tiny negative ones) comes back clamped.
VG_PREFIX = "vg:"
SK_PREFIX = "sk:"
IMG_PREFIX = "img:"       # texture painting: the pixels of one image (float RGBA), see read_images
TEXTURE_MAX_PIXELS = 2048 * 2048    # larger images are not recorded: at 4K one stroke reads 268 MB (60 to 90 ms)


def is_extra(key: str) -> bool:
    return key.startswith(VG_PREFIX) or key.startswith(SK_PREFIX) or key.startswith(IMG_PREFIX)


def img_key(name: str) -> str:
    return make_key(IMG_PREFIX + name, "POINT", "FLOAT_COLOR")


def paint_images(ob) -> list:
    """The images a texture painting stroke on `ob` can change: those of its materials' texture nodes
    and the canvas of the image paint tool, as far as Hindsight can record them (up to
    TEXTURE_MAX_PIXELS, with pixel data)."""
    seen, out = set(), []

    def take(img):
        if img is None or img.name in seen:
            return
        seen.add(img.name)
        w, h = img.size
        if w * h and w * h <= TEXTURE_MAX_PIXELS and img.source in ("FILE", "GENERATED") and img.has_data:
            out.append(img)

    def nodes(tree, trees):
        # D144: texture_paint_images is filled only once the object has been in Texture Paint; an
        # Image Editor paints the image texture nodes' images in any mode, so those are read too
        if tree is None or tree.name in trees:
            return
        trees.add(tree.name)
        for n in tree.nodes:
            if n.bl_idname == "ShaderNodeTexImage":
                take(n.image)
            elif n.bl_idname == "ShaderNodeGroup":
                nodes(n.node_tree, trees)

    for slot in getattr(ob, "material_slots", ()):
        mat = slot.material
        if mat is not None:
            for img in getattr(mat, "texture_paint_images", ()) or ():
                take(img)
            nodes(getattr(mat, "node_tree", None), set())
    with contextlib.suppress(Exception):
        take(bpy.context.scene.tool_settings.image_paint.canvas)
    return out


def read_images(ob) -> dict:
    """{key: float32 RGBA pixels, flat} per paintable image (reused buffers, never handed out as a baseline)."""
    return read_images_named(ob, paint_images(ob))


def read_images_named(ob, images) -> dict:
    """read_images for some of the paintable images."""
    out = {}
    for img in images:
        key = img_key(img.name)
        n = img.size[0] * img.size[1] * 4
        buf = _buf(key, n, np.float32)
        img.pixels.foreach_get(buf)
        out[key] = buf
    return out


def _write_image(name: str, arr) -> None:
    img = bpy.data.images.get(name)
    if img is None or arr is None or img.size[0] * img.size[1] * 4 != arr.size:
        return
    img.pixels.foreach_set(arr)
    img.update()
    img.update_tag()


def vg_key(name: str) -> str:
    return make_key(VG_PREFIX + name, "POINT", "FLOAT")


def sk_key(index: int, name: str) -> str:
    return make_key(f"{SK_PREFIX}{index:03d}:{name}", "POINT", "FLOAT_VECTOR")


def _sk_name(key: str) -> str:
    return split_key(key)[0][len(SK_PREFIX) + 4:]


def read_weights(ob, me) -> dict:
    """One channel per vertex group: the weight, NaN where a vertex is not in the group (so a member
    at weight 0 differs from a non-member). Blender has no bulk read for weights: this loop over the
    vertices is the fastest exact one measured (a third quicker than reading `v.index` and the
    group list per vertex; bmesh is no quicker on 4.2 and 5.3)."""
    out = {}
    names = [g.name for g in getattr(ob, "vertex_groups", ())]
    n = len(me.vertices)
    if names:
        w = np.full((len(names), n), np.nan, np.float32)
        ng = len(names)
        for i, v in enumerate(me.vertices):
            for g in v.groups:
                gi = g.group
                if gi < ng:
                    w[gi, i] = g.weight
        for gi, name in enumerate(names):
            out[vg_key(name)] = w[gi].copy()
    return out


def sk_points(kb):
    """R075: a mesh shape key's points for foreach_get/foreach_set: ShapeKey.points (Blender 4.1 and newer)
    copies the positions in one go, ShapeKey.data goes through RNA point by point (2 ms against 0.01 ms for
    40k points). The same values; .data where .points isn't there."""
    p = getattr(kb, "points", None)
    return kb.data if p is None else p


def read_extras(ob, me) -> dict:
    out = read_weights(ob, me)
    out.update(read_shapes(me))
    return out


def read_shapes(me) -> dict:
    out = {}
    sk = getattr(me, "shape_keys", None)
    if sk is not None:
        for i, kb in enumerate(sk.key_blocks):
            pts = sk_points(kb)
            co = np.empty(len(pts) * 3, np.float32)
            pts.foreach_get("co", co)
            out[sk_key(i, kb.name)] = co
    return out


def clamp_weights(arr) -> bool:
    """Clamp a weight channel to what Blender can write (0 to 1), in place. True if anything changed."""
    out = (arr < 0) | (arr > 1)          # NaN (not a member) compares False
    if out.any():
        np.clip(arr, 0.0, 1.0, out=arr, where=out)
        return True
    return False


def _write_vgroup(g, n: int, arr) -> None:
    g.remove(list(range(n)))
    members = np.nonzero(~np.isnan(arr))[0]
    if not len(members):
        return
    vals, inv = np.unique(np.clip(arr[members], 0.0, 1.0), return_inverse=True)
    for k, val in enumerate(vals):
        g.add(members[inv == k].tolist(), float(val), 'REPLACE')


def _shape_settings(me):
    """(use_relative, one tuple per shape key), or None without shape keys."""
    key = me.shape_keys
    return key and (key.use_relative, [(kb.name, kb.value, kb.slider_min, kb.slider_max, kb.mute, kb.relative_key.name,
                                        kb.vertex_group, kb.interpolation) for kb in key.key_blocks])


def write_extras(ob, me, arrays: dict, removed=(), rebuilt: bool = False, settings=None) -> None:
    """Weights and shape key positions back onto ob's mesh (rebuilt: the mesh was just rebuilt, so
    every shape key is made again at its new size, with its settings kept)."""
    n = len(me.vertices)
    for key, arr in arrays.items():
        name = split_key(key)[0]
        if name.startswith(IMG_PREFIX):
            _write_image(name[len(IMG_PREFIX):], arr)
            continue
        if name.startswith(VG_PREFIX):
            g = ob.vertex_groups.get(name[len(VG_PREFIX):])
            if g is not None and arr is not None and arr.size == n:
                _write_vgroup(g, n, arr)
    for key in removed:
        name = split_key(key)[0]
        if name.startswith(VG_PREFIX):
            g = ob.vertex_groups.get(name[len(VG_PREFIX):])
            if g is not None:
                g.remove(list(range(n)))
    sk_arrays = {_sk_name(k): a for k, a in arrays.items() if split_key(k)[0].startswith(SK_PREFIX)}
    settings = settings or _shape_settings(me)
    if settings is None:
        return
    use_relative, keep = settings
    blocks = list(me.shape_keys.key_blocks) if me.shape_keys else []
    if rebuilt or [kb.name for kb in blocks] != [k[0] for k in keep] or any(len(sk_points(kb)) != n for kb in blocks):
        pos = np.empty(n * 3, np.float32)
        me.attributes["position"].data.foreach_get("vector", pos)
        if blocks:
            ob.shape_key_clear()
        made = {}
        for name, *_rest in keep:
            kb = ob.shape_key_add(name=name, from_mix=False)
            kb.name = name
            co = sk_arrays.get(name)
            sk_points(kb).foreach_set("co", co if co is not None and co.size == n * 3 else pos)
            made[name] = kb
        for name, value, smin, smax, mute, rel, vgroup, interp in keep:
            kb = made[name]
            kb.slider_min, kb.slider_max = smin, smax
            kb.value, kb.mute = value, mute
            if rel in made:
                kb.relative_key = made[rel]
            kb.vertex_group, kb.interpolation = vgroup, interp
        me.shape_keys.use_relative = use_relative
        return
    for kb in blocks:
        co = sk_arrays.get(kb.name)
        if co is not None and co.size == n * 3:
            sk_points(kb).foreach_set("co", co)


X3 = "x3:"      # R060: tag of a fingerprint made with xxh3-128 (the engine's Hasher128); one without a tag
                # is blake2b-128, what builds before R060 wrote into files and crash journals


def _hasher(algo: str):
    if algo == "x3":
        from ..core.native import ENGINE
        return ENGINE.Hasher128()
    if algo == "blake2b":
        return hashlib.blake2b(digest_size=16)
    raise ValueError(f"unknown fingerprint algorithm {algo!r}")


def print_algo(stored) -> str | None:
    """The algorithm a stored fingerprint was made with: "x3", "blake2b" (untagged: written before the
    tag existed), or None for a tag this build doesn't know (a newer one)."""
    if not isinstance(stored, str):
        return None
    if stored.startswith(X3):
        return "x3"
    if ":" in stored[:8]:
        return None
    return "blake2b"


def fingerprint(me, ob=None, algo: str = "x3") -> str:
    """A digest of the whole mesh as Hindsight records it (counts, topology, every recorded
    channel; with ob, its weights and shape keys too). Used to tell which recorded state Blender's
    undo put back after a Hindsight jump, and to tell a mesh changed without Hindsight. algo "x3"
    (xxh3-128, written "x3:" + 32 hex digits) is what is written now; "blake2b" (32 hex digits, no
    tag) gives the form builds before R060 stored, to compare with such a value. Both hash the same
    bytes in the same order."""
    # the same digest as hashing read_snapshot(me, ob=ob, extras=ob is not None), but each array is
    # read, hashed and let go in turn, so the whole mesh is never copied at once
    c = counts(me)
    readers = _topology_readers(me, c)
    for key in channel_keys(me, False):
        readers[key] = lambda key=key: read_channel(me, key)
    if ob is not None:
        readers.update({k: (lambda a=a: a) for k, a in read_extras(ob, me).items()})
    h = _hasher(algo)
    h.update(repr(sorted(c.items())).encode())
    for key in sorted(readers):
        a = readers[key]()
        if a is None:
            continue
        a = np.ascontiguousarray(a)
        h.update(key.encode() + b"\0" + str(a.dtype).encode() + b"\0")
        h.update(a.view(np.uint8))
        a = None                   # let it go before the next one is read
    return (X3 if algo == "x3" else "") + h.hexdigest()


def topology_equal(me, snap_counts: dict, snap_arrays: dict, deep=False, hashes=None) -> bool:
    """Same element counts; with deep, also the same corner vertices, and unless deep is "corners",
    the same edges. hashes (R069): checksums of arrays the baseline keeps packed (absent from
    snap_arrays), compared instead of the arrays."""
    if counts(me) != snap_counts:
        return False
    if not deep:
        return True

    def same(key, cur):
        ref = snap_arrays.get(key)
        if ref is not None:
            return np.array_equal(cur, ref)
        h = hashes.get(key) if hashes else None
        if h is None:
            return False
        from ..core.topopack import hash_of
        return hash_of(cur) == h
    if not same(CORNER_VERT_KEY, _corner_ints(me, ".corner_vert", "vertex_index", snap_counts["CORNER"])):
        return False
    if deep == "corners":
        return True
    return same(EDGE_VERTS_KEY, _edge_verts(me, snap_counts["EDGE"]))


class BadArrays(ValueError):
    """The arrays don't make the mesh they are said to be: nothing was written."""


def check_arrays(c: dict, arrays: dict) -> None:
    """Every attribute array must have exactly the values the element counts c ask for."""
    for key, arr in arrays.items():
        if key in TOPO_KEYS or is_extra(key):
            continue
        _name, domain, dtype_name = split_key(key)
        if arr.size != c[domain] * CHANNEL_TYPES[dtype_name][1]:
            raise BadArrays(f"{key} has {arr.size} values for {c[domain]} elements")


def check_mesh(c: dict, arrays: dict) -> None:
    """A whole mesh: all of it there, and no index outside it (Blender crashes on one when it evaluates the mesh)."""
    check_arrays(c, arrays)
    if c["POINT"] and POSITION_KEY not in arrays:       # a mesh with no points has no position attribute
        raise BadArrays(f"{POSITION_KEY} is missing for {c['POINT']} points")
    for key, size, top in ((EDGE_VERTS_KEY, c["EDGE"] * 2, c["POINT"]), (CORNER_VERT_KEY, c["CORNER"], c["POINT"]),
                           (CORNER_EDGE_KEY, c["CORNER"], max(c["EDGE"], 1))):   # faces without edges: all 0
        if size:
            arr = arrays.get(key)
            if arr is None or arr.size != size or arr.min() < 0 or arr.max() >= top:
                raise BadArrays(f"{key} is missing or damaged")
    if c["FACE"]:
        o = arrays.get(FACE_OFFSETS_KEY)
        if (o is None or o.size != c["FACE"] + 1 or o[0] != 0 or o[-1] != c["CORNER"]
                or (o[1:] < o[:-1]).any()):
            raise BadArrays(f"{FACE_OFFSETS_KEY} is missing or damaged")


def _layers(me) -> tuple:
    ca, uv = me.color_attributes, me.uv_layers
    return (ca.active_color_name, ca.default_color_name, uv.active_index,
            next((u.name for u in uv if u.active_render), None))


def _put_layers(me, kept: tuple) -> None:
    ca, uv = me.color_attributes, me.uv_layers
    ca.active_color_name, ca.default_color_name = kept[:2]
    if len(uv):
        uv.active_index = kept[2]
        if kept[3] in uv:
            uv[kept[3]].active_render = True


def _read_all(me, ob) -> dict:
    """The mesh with what is never recorded too (selection, hidden parts), to put it back as it was."""
    arrays = read_topology(me)
    for attr in me.attributes:
        if attr.data_type in CHANNEL_TYPES and attr.name not in (".edge_verts", ".corner_vert", ".corner_edge"):
            key = make_key(attr.name, attr.domain, attr.data_type)
            arrays[key] = read_channel(me, key)
    if ob is not None:
        arrays.update(read_extras(ob, me))
    return arrays


def _uid(ob):
    from . import idmap
    return idmap.uid_of(ob) if ob is not None else None


def _now(me, ob, uid):
    """me and ob, for a way back: a jump, or the way back before this one, may have made them again."""
    from . import idmap
    ob = idmap.again(ob, uid)
    return (me if idmap.alive(me) else ob.data), ob


def write_snapshot(me, snap: Snapshot, ob=None) -> None:
    """Rebuild the whole mesh from a Snapshot. Object must NOT be in Edit/Sculpt mode. With ob, its
    vertex group weights and shape keys are put back too (D43). If anything fails, the mesh is as it was
    before the call and the error goes on to the caller."""
    check_mesh(snap.counts, snap.arrays)
    # clear_geometry also drops the vertex group list (Blender keeps it on the mesh): keep the groups
    groups = [(g.name, g.lock_weight) for g in ob.vertex_groups] if ob is not None else []
    active_group = ob.vertex_groups.active_index if groups else 0
    kept = groups, active_group, _shape_settings(me) if ob is not None else None
    with whole.frame():
        if whole.first(("mesh", me.as_pointer())):
            before, arrays, layers, uid = counts(me), _read_all(me, ob), _layers(me), _uid(ob)

            def back():
                m, o = _now(me, ob, uid)
                _rebuild(m, before, arrays, o, *kept)
                _put_layers(m, layers)
            whole.keep(uid, back)
        _rebuild(me, snap.counts, snap.arrays, ob, *kept)


def _rebuild(me, c: dict, a: dict, ob, groups, active_group, settings) -> None:
    me.clear_geometry()
    me.vertices.add(c["POINT"])
    me.edges.add(c["EDGE"])
    me.loops.add(c["CORNER"])
    me.polygons.add(c["FACE"])
    if c["POINT"]:
        me.attributes["position"].data.foreach_set("vector", a[POSITION_KEY])
    if c["EDGE"]:
        _set_ints(me, ".edge_verts", "EDGE", "INT32_2D", c["EDGE"], a[EDGE_VERTS_KEY], me.edges, "vertices")
    if c["CORNER"]:
        _set_ints(me, ".corner_vert", "CORNER", "INT", c["CORNER"], a[CORNER_VERT_KEY], me.loops, "vertex_index")
        _set_ints(me, ".corner_edge", "CORNER", "INT", c["CORNER"], a[CORNER_EDGE_KEY], me.loops, "edge_index")
    if c["FACE"]:
        me.polygons.foreach_set("loop_start", a[FACE_OFFSETS_KEY][:-1])
    failed = None
    for key, arr in a.items():
        if key in TOPO_KEYS or key == POSITION_KEY or is_extra(key):
            continue
        try:
            write_channel(me, key, arr)
        except Exception as e:      # the others are still written: this can be the way back
            failed = failed or e
    if ob is not None:
        for name, lock in groups:
            if ob.vertex_groups.get(name) is None:
                g = ob.vertex_groups.new(name=name)
                g.lock_weight = lock
        if groups:
            ob.vertex_groups.active_index = active_group
        write_extras(ob, me, {k: v for k, v in a.items() if is_extra(k)}, rebuilt=True, settings=settings)
    me.update()
    if failed is not None:
        raise failed


def write_changes(me, arrays: dict, keys, removed=(), ob=None) -> None:
    """Write the channels in keys and take away those in removed. If anything fails, the mesh is as it was before
    the call and the error goes on to the caller."""
    check_arrays(counts(me), {k: arrays[k] for k in keys if k in arrays and k not in removed})
    with whole.frame():
        _keep_channels(me, {k for k in (*keys, *removed) if k not in TOPO_KEYS and k != "__TOPO__"}, ob)
        _write_changes(me, arrays, keys, removed, ob)


def _keep_channels(me, touched, ob) -> None:
    ptr = me.as_pointer()
    if whole.seen(("mesh", ptr)):
        return                      # the whole mesh goes back already
    touched = {k for k in touched if whole.first((ptr, k))}
    if not touched:
        return
    kept, layers = {}, _layers(me)
    for name in {split_key(k)[0] for k in touched if not is_extra(k)}:
        attr = me.attributes.get(name)
        key = make_key(name, attr.domain, attr.data_type) if attr and attr.data_type in CHANNEL_TYPES else None
        kept[name] = key, key and read_channel(me, key)
    extras, settings = {}, _shape_settings(me)
    if ob is not None and any(split_key(k)[0].startswith(VG_PREFIX) for k in touched):
        extras = read_weights(ob, me)
    if ob is not None and any(split_key(k)[0].startswith(SK_PREFIX) for k in touched):
        extras.update(read_shapes(me))

    uid = _uid(ob)

    def back():
        m, o = _now(me, ob, uid)
        for name, (key, arr) in kept.items():
            if key is not None:
                write_channel(m, key, arr)
            elif name in m.attributes:
                m.attributes.remove(m.attributes[name])
        if extras:
            write_extras(o, m, extras, settings=settings)
        _put_layers(m, layers)
        m.update()
    whole.keep(uid, back)


def _write_changes(me, arrays: dict, keys, removed, ob) -> None:
    extra, extra_removed = {}, []
    for key in keys:
        if key in TOPO_KEYS or key == "__TOPO__":
            continue
        if is_extra(key):
            if key in removed:
                extra_removed.append(key)
            elif key in arrays:
                extra[key] = arrays[key]
            continue
        if key in removed:
            write_channel(me, key, None)
        elif key in arrays:
            write_channel(me, key, arrays[key])
    for key in removed:
        if key not in keys:
            if is_extra(key):
                extra_removed.append(key)
            else:
                write_channel(me, key, None)
    if ob is not None and (extra or extra_removed):
        write_extras(ob, me, extra, extra_removed)
    me.update()
