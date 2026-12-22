"""write_snapshot refuses a snapshot it can't write whole, before it touches the mesh.

It cleared the mesh and refilled it with empty edges and faces first, then stopped at the missing positions; Blender
crashed on what was left.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import bpy
import tests.harness as H
from hindsight.bl import meshio, runtime
from hindsight.core.types import Snapshot


def _break(name, change):
    def f(snap):
        a = {k: v.copy() for k, v in snap.arrays.items()}
        c = dict(snap.counts)
        change(c, a)
        return Snapshot(c, a)
    return name, f


def _set(key, i, v):
    return lambda c, a: a[key].__setitem__(i, v)


BROKEN = [_break(f"no {k}", lambda c, a, k=k: a.pop(k)) for k in (meshio.POSITION_KEY, *meshio.TOPO_KEYS)] + [
    _break("a position short", lambda c, a: a.__setitem__(meshio.POSITION_KEY, a[meshio.POSITION_KEY][:-3])),
    _break("no edge count", lambda c, a: c.pop("EDGE")),
    _break("one face too many", lambda c, a: c.__setitem__("FACE", c["FACE"] + 1)),
    _break("a NaN position", _set(meshio.POSITION_KEY, 4, np.nan)),
    _break("an edge to a vertex that isn't there", _set(meshio.EDGE_VERTS_KEY, 0, 10**6)),
    _break("a corner at a negative vertex", _set(meshio.CORNER_VERT_KEY, 0, -1)),
    _break("a corner at an edge that isn't there", _set(meshio.CORNER_EDGE_KEY, 0, 10**6)),
    _break("faces out of order", _set(meshio.FACE_OFFSETS_KEY, 1, 10**4)),
    _break("a colour for too few points", lambda c, a: a.__setitem__(meshio.make_key("Col", "POINT", "FLOAT_COLOR"),
                                                                     np.zeros(4, np.float32))),
]


def test_an_incomplete_snapshot_leaves_the_mesh_alone():
    H.fresh()
    ob = H.make_mesh(1500, name="A")
    good = meshio.read_snapshot(ob.data)
    before = H.snapshot(ob)
    wrong = []
    for name, f in BROKEN:
        try:
            meshio.write_snapshot(ob.data, f(good), ob=ob)
            wrong.append(f"{name}: written")
        except ValueError as e:
            if "left as it is" not in str(e):
                wrong.append(f"{name}: {e}")
        except Exception as e:
            wrong.append(f"{name}: {type(e).__name__} {e}")
        if meshio.counts(ob.data) != good.counts:
            wrong.append(f"{name}: the mesh is {meshio.counts(ob.data)}")
            meshio.write_snapshot(ob.data, good, ob=ob)
        else:
            H.assert_same(H.snapshot(ob), before, name)
    assert not wrong, wrong
    meshio.write_snapshot(ob.data, good, ob=ob)
    H.assert_same(H.snapshot(ob), before, "the whole one still goes in")


def test_a_refused_jump_in_edit_mode_keeps_the_mode_and_the_mesh():
    H.fresh()
    ob = H.make_mesh(1500, name="A")
    before = H.snapshot(ob)
    st = runtime.ensure_state(ob)
    H.enter(ob, "EDIT")
    st.arrays.pop(meshio.POSITION_KEY)
    try:
        runtime._write_state(ob, st, {"__TOPO__"})
        raise AssertionError("written")
    except ValueError:
        pass
    assert ob.mode == "EDIT", ob.mode
    H.enter(ob, "OBJECT")
    H.assert_same(H.snapshot(ob), before, "the mesh after the refusal")


def test_an_empty_mesh_is_whole():
    me = bpy.data.meshes.new("empty")
    snap = meshio.read_snapshot(me)
    meshio.write_snapshot(me, snap)
    snap.arrays.pop(meshio.POSITION_KEY, None)
    meshio.write_snapshot(me, snap)
    assert not any(meshio.counts(me).values())


if __name__ == "__main__":
    for t in (test_an_incomplete_snapshot_leaves_the_mesh_alone,
              test_a_refused_jump_in_edit_mode_keeps_the_mode_and_the_mesh, test_an_empty_mesh_is_whole):
        H.run(t)
    H.finish()
