"""TEMPORARY (#309): what one whole-mesh checkpoint costs, in bytes and time. Fails on purpose so the table is printed."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile, time
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import meshio, runtime
from hindsight.core import codec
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
        rows.append(f"  file compression on: {bpy.context.preferences.filepaths.use_file_compression}")
        for k, arr in sorted(snap.arrays.items()):
            bits = arr.reshape(-1).view(np.uint8 if arr.itemsize == 1 else np.uint32)
            w = {"position|POINT|FLOAT_VECTOR": 3, ".edge_verts|EDGE|INT32_2D": 2, "UVMap|CORNER|FLOAT2": 2}.get(k, 1)

            def packed(bits=bits, w=w):
                if bits.dtype == np.uint8:
                    return codec.compress(bits.tobytes(), "zstd")
                g = bits.reshape(-1, w)
                d = np.diff(g, axis=0, prepend=g[:1] * 0)          # from the element before, wrapping
                return codec.compress(d.view(np.uint8).reshape(-1, 4 * w).T.tobytes(), "zstd")     # byte planes
            out, t = ms(packed)
            size1 = len(out[-1]) if isinstance(out, tuple) else len(out)
            rows.append(f"  {k}: raw {arr.nbytes} B, packed {size1} B ({100 * size1 / size:.1f}% of the .blend), {t:.1f} ms")
        bare = os.path.join(os.path.dirname(path), "bare.blend")
        bpy.data.libraries.write(bare, {ob}, compress=False)
        rows.append(f"  the object alone, uncompressed: {os.path.getsize(bare)} B")
        steps = [len(e.to_bytes("auto")) for h in runtime.reg().histories.values() for e in h.entries]
        rows.append(f"  its {len(steps)} strokes of 2% of the vertices: {sum(steps)} B")
    assert False, "\n" + "\n".join(rows)


if __name__ == "__main__":
    H.run(test_cost)
    H.finish()
