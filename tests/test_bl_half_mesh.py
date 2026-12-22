import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Whatever goes wrong while a mesh is written, it is the mesh from before or the complete new one. An error is
thrown at every line meshio runs during a write, one line per try, and the mesh is compared bit by bit; and a state
that lacks an array, or has one of the wrong size or with indices outside the mesh, is refused with nothing written."""
import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import meshio
from hindsight.core.history import MeshState


class Thrown(Exception):
    pass


def _rich():
    """An object with all that a rebuild takes away: weights, shape keys, UV maps, colours, a selection, hidden parts."""
    H.fresh()
    ob = H.make_mesh(60, name="Rich")
    me = ob.data
    me.clear_geometry()         # Blender's sphere has its edges in another order each time: a grid of our own
    co = [(x, y, x * y % 3) for y in range(8) for x in range(8)]
    me.from_pydata(co, [], [(i, i + 1, i + 9, i + 8) for i in range(55) if i % 8 < 7])
    me.uv_layers.new(name="UVMap")
    nv, nl = len(me.vertices), len(me.loops)
    for i, name in enumerate(("One", "Two")):
        g = ob.vertex_groups.new(name=name)
        g.add(list(range(i, nv, 2)), 0.25 * (i + 1), "REPLACE")
    ob.vertex_groups["Two"].lock_weight = True
    ob.vertex_groups.active_index = 1
    for name in ("Basis", "Smile", "Frown"):
        kb = ob.shape_key_add(name=name, from_mix=False)
        co = np.empty(nv * 3, np.float32)
        kb.points.foreach_get("co", co)
        kb.points.foreach_set("co", co + len(name) * 0.01)
    kb.slider_max, kb.value, kb.vertex_group, kb.relative_key = 2.0, 1.5, "One", me.shape_keys.key_blocks["Smile"]
    for name in ("UVMap", "Second"):
        uv = me.uv_layers.new(name=name)
        uv.uv.foreach_set("vector", np.linspace(0, 1, nl * 2, dtype=np.float32))
    me.uv_layers.active_index = 1
    for name in ("ColA", "ColB"):
        me.color_attributes.new(name, "FLOAT_COLOR", "POINT")
    me.color_attributes.active_color_name, me.color_attributes.default_color_name = "ColB", "ColA"
    me.attributes.new("mine", "INT", "FACE").data.foreach_set("value", np.arange(len(me.polygons), dtype=np.int32))
    me.vertices.foreach_set("select", np.arange(nv) % 3 == 0)
    me.vertices[4].hide = True
    me.update()
    return ob


def _all(ob):
    me = ob.data
    out = {"counts": meshio.counts(me)}
    for k, a in meshio.read_topology(me).items():
        out[k] = a.tobytes()
    for a in me.attributes:
        if a.data_type in meshio.CHANNEL_TYPES:
            native, width, prop = meshio.CHANNEL_TYPES[a.data_type]
            v = np.empty(len(a.data) * width, native)
            a.data.foreach_get(prop, v)
            out["attr", a.name, a.domain, a.data_type] = v.tobytes()
    out["colours"] = (me.color_attributes.active_color_name, me.color_attributes.default_color_name)
    out["uv"] = [(u.name, u.active, u.active_render) for u in me.uv_layers]
    out["groups"] = ([(g.name, g.lock_weight) for g in ob.vertex_groups], ob.vertex_groups.active_index)
    out["weights"] = {k: a.tobytes() for k, a in meshio.read_weights(ob, me).items()}
    sk = me.shape_keys
    out["keys"] = sk and (sk.use_relative, [
        (k.name, k.value, k.slider_min, k.slider_max, k.mute, k.relative_key.name, k.vertex_group, k.interpolation)
        for k in sk.key_blocks])
    out["shapes"] = {k: a.tobytes() for k, a in meshio.read_shapes(me).items()}
    return out


def _diff(a, b):
    return sorted(str(k) for k in set(a) | set(b) if a.get(k) != b.get(k))


def _throw_at(n, write):
    """Run write with an error at the n-th line of meshio it runs. True if it got that far."""
    seen = [0]

    def tracer(frame, event, _arg):
        if os.path.basename(frame.f_code.co_filename) != "meshio.py":
            return None
        if event == "line":
            seen[0] += 1
            if seen[0] == n:
                sys.settrace(None)
                raise Thrown(f"{frame.f_code.co_name}:{frame.f_lineno}")
        return tracer
    sys.settrace(tracer)
    try:
        write()
        return seen[0] >= n, None
    except Thrown as e:
        return True, str(e)
    finally:
        sys.settrace(None)


def _every_line(write):
    ob = _rich()
    write(ob)
    done = _all(ob)
    bad, n = [], 0
    while True:
        n += 1
        ob = _rich()
        before = _all(ob)
        hit, where = _throw_at(n, lambda: write(ob))
        d = _diff(_all(ob), done if where is None else before)
        if d:
            bad.append((n, where, d[:4]))
        if not hit:
            break
    print(f"  {n - 1} lines, {len(bad)} left a half mesh; first {bad[:3]}, last {bad[-1:]}")
    assert n > 30, "the errors weren't thrown"
    assert not bad, f"{len(bad)} of {n - 1} lines"


def _other_snapshot():
    """The rich object's mesh with a face fewer and moved points."""
    ob = _rich()
    snap = meshio.read_snapshot(ob.data, ob=ob, extras=True)
    c, a = dict(snap.counts), dict(snap.arrays)
    last = int(a[meshio.FACE_OFFSETS_KEY][-2])
    for k in list(a):
        if k in (meshio.CORNER_VERT_KEY, meshio.CORNER_EDGE_KEY):
            a[k] = a[k][:last]
        elif k == meshio.FACE_OFFSETS_KEY:
            a[k] = a[k][:-1]
        elif k in meshio.TOPO_KEYS or meshio.is_extra(k):
            continue
        else:
            _n, domain, dtype = meshio.split_key(k)
            size = {"CORNER": last, "FACE": c["FACE"] - 1}.get(domain, c[domain])
            a[k] = a[k][:size * meshio.CHANNEL_TYPES[dtype][1]]
    c["CORNER"], c["FACE"] = last, c["FACE"] - 1
    a[meshio.POSITION_KEY] = a[meshio.POSITION_KEY] + 0.5
    return type(snap)(c, a)


def test_error_at_every_line_of_a_rebuild():
    snap = _other_snapshot()
    _every_line(lambda ob: meshio.write_snapshot(ob.data, snap, ob=ob))


def test_error_at_every_line_of_a_channel_write():
    ob = _rich()
    a = dict(meshio.read_snapshot(ob.data, ob=ob, extras=True).arrays)
    mine, col = "mine|FACE|INT", "ColA|POINT|FLOAT_COLOR"
    a[meshio.POSITION_KEY] = a[meshio.POSITION_KEY] + 0.5
    a["mine|POINT|FLOAT"] = np.full(len(ob.data.vertices), 2.0, np.float32)      # another type and domain
    a["new|EDGE|INT"] = np.arange(len(ob.data.edges), dtype=np.int32)
    for k in a:
        if k.startswith(meshio.VG_PREFIX):
            a[k] = np.full_like(a[k], 0.75)
        elif k.startswith(meshio.SK_PREFIX):
            a[k] = a[k] + 0.25
    keys = [k for k in a if k not in meshio.TOPO_KEYS and k != mine and k != col]
    _every_line(lambda ob: meshio.write_changes(ob.data, a, keys, {col}, ob=ob))


def test_a_damaged_state_is_refused():
    good = _other_snapshot()
    ev, cv, ce, fo = meshio.EDGE_VERTS_KEY, meshio.CORNER_VERT_KEY, meshio.CORNER_EDGE_KEY, meshio.FACE_OFFSETS_KEY
    cases = [(f"no {k}", k, None) for k in (meshio.POSITION_KEY, ev, cv, ce, fo)]
    cases += [(f"short {k}", k, good.arrays[k][:-1]) for k in (meshio.POSITION_KEY, ev, cv, ce, fo, "UVMap|CORNER|FLOAT2")]
    for k, v in ((ev, -1), (ev, 10 ** 6), (cv, 10 ** 6), (ce, -5), (fo, 10 ** 6)):
        arr = good.arrays[k].copy()
        arr[1] = v
        cases.append((f"{v} in {k}", k, arr))
    bad = []
    for label, key, arr in cases:
        a = dict(good.arrays)
        if arr is None:
            del a[key]
        else:
            a[key] = arr
        ob = _rich()
        before = _all(ob)
        try:
            meshio.write_snapshot(ob.data, type(good)(good.counts, a), ob=ob)
            bad.append((label, "no error"))
        except Exception:
            d = _diff(_all(ob), before)
            if d:
                bad.append((label, d[:3]))
    assert not bad, f"{len(bad)} of {len(cases)}: {bad}"


def test_a_mesh_without_points_is_written():
    ob = _rich()
    empty = bpy.data.meshes.new("Empty")
    snap = MeshState(meshio.counts(empty), meshio.read_snapshot(empty).arrays).to_snapshot()
    meshio.write_snapshot(ob.data, snap, ob=ob)
    assert meshio.counts(ob.data) == {"POINT": 0, "EDGE": 0, "FACE": 0, "CORNER": 0}


if __name__ == "__main__":
    for t in (test_error_at_every_line_of_a_rebuild, test_error_at_every_line_of_a_channel_write,
              test_a_damaged_state_is_refused, test_a_mesh_without_points_is_written):
        H.run(t)
    H.finish()
