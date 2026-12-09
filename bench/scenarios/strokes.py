"""#16: the recorded brush-stroke history (bench/stroke_synth.py) replayed through the add-on, at 100k and 1M vertices.

    <bpy python> bench/scenarios/strokes.py CODE_ROOT [--quick] [--only a,b] [--reps N]

Scenarios: strokes_commit_{100k,1m} (time of runtime.commit of each recorded stroke, with the numbers split by brush
and the history's size afterwards) and strokes_goto_{100k,1m} (runtime.goto from the last step to the first and back).
The data is read from $HS_STROKE_DATA (default <tmp>/hs_stroke_data) and made there when missing, so every code root
replays the same strokes. They are brush models, not Blender's own brush operators (see the note in stroke_synth.py).
--quick uses 20k and 200k vertices instead.
"""
import importlib.util
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as K  # noqa: E402

opts = K.Opts()
K.use_root(opts.root)
import bpy  # noqa: E402
import numpy as np  # noqa: E402
import tests.harness as H  # noqa: E402
from hindsight.bl import runtime  # noqa: E402
from hindsight.core.types import SETTINGS  # noqa: E402

K.import_checked(opts.root)
BL = K.load_bench_module("bench_bl")
_spec = importlib.util.spec_from_file_location("stroke_synth", os.path.join(K.CHECKOUT, "bench", "stroke_synth.py"))
SD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SD)
C = bpy.context
_cache = {}


def drain():
    if runtime.packer is not None:
        runtime.packer.drain(120)


def record(verts):
    """Replay every stroke with runtime.commit; return (object, per-stroke ms, brush names, data)."""
    if verts in _cache:
        return _cache.pop(verts)
    a = SD.ensure(verts)
    H.fresh()
    SETTINGS.raw_steps = 64
    ob = BL.make_mesh(verts)
    me = ob.data
    assert len(me.vertices) == a["nv"], (len(me.vertices), a["nv"])
    me.attributes.new(".sculpt_mask", "FLOAT", "POINT")
    H.enter(ob, "SCULPT")
    co = BL.read_pos(me)
    pos = co.reshape(-1, 3)
    mask = np.zeros(a["nv"], np.float32)
    for _ in range(2):                        # the baseline step and a first commit (caches, first packing)
        me.attributes["position"].data.foreach_set("vector", co)
        me.update()
        runtime.commit(ob)
    ts, names = [], []
    for i in range(len(a["brush"])):
        kind, idx, val = SD.stroke(a, i)
        if kind == "mask":
            mask[idx] = val
            me.attributes[".sculpt_mask"].data.foreach_set("value", mask)
        else:
            pos[idx] = val
            me.attributes["position"].data.foreach_set("vector", co)
        me.update()
        drain()
        t = time.perf_counter()
        st = runtime.commit(ob)
        ts.append((time.perf_counter() - t) * 1000)
        assert st is not None, f"stroke {i} ({kind}) was not recorded"
        names.append(kind)
    drain()
    return ob, ts, names, a


def commit_case(verts):
    ob, ts, names, a = record(verts)
    h = runtime.history_of(ob)
    total = runtime.memory_stats()["total_bytes"]
    per = {}
    for k in SD.BRUSHES:
        v = [t for t, n in zip(ts, names) if n == k]
        if v:
            per[k] = {"n": len(v), "median_ms": round(float(np.median(v)), 3), "max_ms": round(max(v), 3)}
    _cache[verts] = (ob, ts, names, a)       # goto reuses the recorded history
    return K.stats(ts, vertices=a["nv"], strokes=len(a["brush"]), steps=len(h.steps) if hasattr(h, "steps") else len(ts),
                   history_bytes=total, bytes_per_step=round(total / max(1, len(ts))), per_brush=per, data_hash=a["hash"][:12])


def goto_case(verts, reps):
    ob, ts, names, a = record(verts)
    h = runtime.history_of(ob)
    end = h.cursor
    out = []
    for _ in range(reps):
        t = time.perf_counter()
        runtime.goto(C, 0)
        out.append((time.perf_counter() - t) * 1000)
        assert h.cursor == 0
        t = time.perf_counter()
        runtime.goto(C, end)
        out.append((time.perf_counter() - t) * 1000)
        assert h.cursor == end
    return K.stats(out, vertices=a["nv"], steps=end, data_hash=a["hash"][:12])


results = {}
q = opts.quick
sizes = {"100k": 20_000 if q else 100_000, "1m": 200_000 if q else 1_000_000}
for tag, nv in sizes.items():
    if opts.want(f"strokes_commit_{tag}"):
        K.attempt(results, f"strokes_commit_{tag}", lambda nv=nv: commit_case(nv))
    if opts.want(f"strokes_goto_{tag}"):
        K.attempt(results, f"strokes_goto_{tag}", lambda nv=nv: goto_case(nv, opts.n(3, 1)))
K.emit(results, quick=q, blender=bpy.app.version_string)
