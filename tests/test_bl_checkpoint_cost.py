"""TEMPORARY (#309): what one whole-mesh checkpoint costs, in bytes and time. Fails on purpose so the table is printed."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile, time
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import meshio, runtime
from hindsight.core.history import Entry
from hindsight.core.types import Snapshot, Step, TOPO
from tests.test_bl_outside_backup import setup, NAME


def ms(f, n=3):
    best = None
    for _ in range(n):
        t = time.perf_counter(); r = f(); d = (time.perf_counter() - t) * 1000
        best = d if best is None else min(best, d)
    return r, best


def test_cost():
    rows = []
    for approx in (2000, 1_000_000):
        setup()
        ob = H.make_mesh(approx, name=NAME)
        me = ob.data
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        p = co.reshape(-1, 3)
        p *= (1 + 0.05 * np.sin(p[:, :1] * 9) * np.cos(p[:, 1:2] * 7))     # a sculpted shape, not a plain sphere
        me.vertices.foreach_set("co", co); me.update()
        nv = len(me.vertices)
        H.enter(ob, "SCULPT")
        path = os.path.join(tempfile.mkdtemp(prefix="hs_cost_"), "c.blend")
        for s in range(10):
            H.fake_stroke(ob, s, n=max(20, nv // 50))
            assert runtime.commit(ob) is not None
        _r, first = ms(lambda: bpy.ops.wm.save_as_mainfile(filepath=path), 1)
        size = os.path.getsize(path)
        saves = []
        for s in range(3):
            H.fake_stroke(ob, 50 + s, n=max(20, nv // 50)); runtime.commit(ob)
            saves.append(ms(lambda: bpy.ops.wm.save_mainfile(), 1)[1])
        rows.append(f"{nv} verts: .blend {size} B, first save {first:.0f} ms, later saves {[round(x) for x in saves]} ms")
        H.enter(ob, "OBJECT")
        snap, t = ms(lambda: meshio.read_snapshot(me))
        rows.append(f"  read the mesh {t:.1f} ms, raw {snap.nbytes()} B, channels {sorted(snap.arrays)}")
        empty = Snapshot(dict.fromkeys(snap.counts, 0), {})
        for name, a, b in (("same,same", snap, snap), ("empty,mesh", empty, snap)):
            for hc in (0, 1, 2):
                try:
                    st = Step(seq=1, label="c", mode="OBJECT", target="u", time=0.0, kind=TOPO, before=a, after=b)
                    blob, t = ms(lambda: Entry(st).to_bytes("auto", hc))
                    rows.append(f"  {name} hc={hc}: {len(blob)} B ({100 * len(blob) / size:.1f}% of the .blend), {t:.1f} ms")
                except Exception as e:
                    rows.append(f"  {name} hc={hc}: {type(e).__name__}: {e}")
        for k in sorted(snap.arrays):
            rows.append(f"    {k}: raw {snap.arrays[k].nbytes}")
    assert False, "\n" + "\n".join(rows)


if __name__ == "__main__":
    H.run(test_cost)
    H.finish()
