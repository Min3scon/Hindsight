"""#19: a long history (default 100,000 steps) on the 1M-vertex recorded strokes (bench/stroke_synth.py), and its costs.

    <bpy python> bench/long_history.py CODE_ROOT build OUT.blend [--steps N] [--verts V]
    <bpy python> bench/long_history.py CODE_ROOT measure OUT.blend [--commits K]

build replays the recorded strokes through runtime.commit until the history has N steps (stroke i is stroke i % S of
the data; pass p adds p * 1e-4 to its values so every replay is a change), then saves the file. measure opens it and
prints one JSON line: open, jumps of 1/30/300/3000 steps back from the end and forward again, a slider drag (60
non-final jumps over 300 steps, then the final one), K more commits, save, and RSS now and at its peak (VmHWM).
"""
import importlib.util
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenarios"))
import _common as K  # noqa: E402

ROOT, MODE, PATH = sys.argv[1], sys.argv[2], os.path.abspath(sys.argv[3])
ARGS = dict(zip(sys.argv[4::2], sys.argv[5::2]))
K.use_root(ROOT)
import bpy  # noqa: E402
import numpy as np  # noqa: E402
import tests.harness as H  # noqa: E402
from hindsight.bl import runtime  # noqa: E402
from hindsight.core.types import SETTINGS  # noqa: E402

K.import_checked(ROOT)
BL = K.load_bench_module("bench_bl")
_spec = importlib.util.spec_from_file_location("stroke_synth", os.path.join(K.CHECKOUT, "bench", "stroke_synth.py"))
SD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SD)
C = bpy.context
VERTS = int(ARGS.get("--verts", 1_000_000))
A = SD.ensure(VERTS)
S = len(A["brush"])


def ms(t):
    return round((time.perf_counter() - t) * 1000, 2)


def drain():
    if runtime.packer is not None:
        runtime.packer.drain(600)


class Painter:
    def __init__(self, ob):
        self.ob, self.me = ob, ob.data
        self.co = BL.read_pos(self.me)
        self.pos = self.co.reshape(-1, 3)
        if ".sculpt_mask" not in self.me.attributes:
            self.me.attributes.new(".sculpt_mask", "FLOAT", "POINT")
        self.mask = np.zeros(len(self.me.vertices), np.float32)
        self.me.attributes[".sculpt_mask"].data.foreach_get("value", self.mask)

    def paint(self, i):
        kind, idx, val = SD.stroke(A, i % S)
        val = val + np.float32((i // S) * 1e-4)
        if kind == "mask":
            self.mask[idx] = val
            self.me.attributes[".sculpt_mask"].data.foreach_set("value", self.mask)
        else:
            self.pos[idx] = val
            self.me.attributes["position"].data.foreach_set("vector", self.co)
        self.me.update()


def build(n):
    H.fresh()
    SETTINGS.raw_steps = 64
    SETTINGS.max_steps = max(SETTINGS.max_steps, n)          # the add-on's preference allows up to 100,000
    ob = BL.make_mesh(VERTS)
    assert len(ob.data.vertices) == A["nv"]
    H.enter(ob, "SCULPT")
    p = Painter(ob)
    runtime.commit(ob)
    h = runtime.history_of(ob)
    t0 = time.perf_counter()
    ts = []
    i = 0
    while len(h.entries) < n:
        p.paint(i)
        t = time.perf_counter()
        runtime.commit(ob)
        ts.append((time.perf_counter() - t) * 1000)
        runtime._maybe_pack()              # what the add-on's timer does between strokes (takes in packed steps)
        i += 1
        if i % 5000 == 0:
            print(f"build {len(h.entries)} steps {time.perf_counter() - t0:.0f}s rss {K.proc('VmRSS') >> 20} MB",
                  flush=True)
    drain()
    t = time.perf_counter()
    bpy.ops.wm.save_mainfile(filepath=PATH)
    save_ms = ms(t)
    time.sleep(1.1)
    runtime._maybe_pack()                  # the timer's next tick once the strokes stop
    return {"rss_idle_mb": K.proc("VmRSS") >> 20, "steps": len(h.entries), "build_s": round(time.perf_counter() - t0, 1), "save_ms": save_ms,
            "commit": K.stats(ts), "rss_mb": K.proc("VmRSS") >> 20, "peak_mb": K.proc("VmHWM") >> 20}


def jump(h, pos, final=True):
    t = time.perf_counter()
    pos = max(0, pos)
    runtime.goto(C, pos, final)
    assert not final or h.cursor == pos, (h.cursor, pos)
    return ms(t)


def measure(k):
    H.fresh()
    t = time.perf_counter()
    bpy.ops.wm.open_mainfile(filepath=PATH)
    out = {"open_ms": ms(t)}
    ob = next(o for o in bpy.data.objects if o.type == "MESH")
    C.view_layer.objects.active = ob
    t = time.perf_counter()
    h = runtime.history_of(ob)
    end = h.cursor
    out["history_ms"] = ms(t)
    out["steps"] = len(h.entries)
    out["rss_open_mb"] = K.proc("VmRSS") >> 20
    for d in (1, 30, 300, 3000):
        out[f"jump{d}_back_ms"] = jump(h, end - d)
        out[f"jump{d}_fwd_ms"] = jump(h, end)
    drag = []
    for j in range(60):
        drag.append(jump(h, end - 5 * (j + 1), final=False))
    drag.append(jump(h, end - 300))
    out["drag_total_ms"] = round(sum(drag), 1)
    out["drag"] = K.stats(drag)
    jump(h, end)
    H.enter(ob, "SCULPT")
    p = Painter(ob)
    ts = []
    for i in range(k):
        p.paint(i * 7)
        drain()
        t = time.perf_counter()
        runtime.commit(ob)
        ts.append((time.perf_counter() - t) * 1000)
        runtime._maybe_pack()
    out["commit"] = K.stats(ts)
    drain()
    t = time.perf_counter()
    bpy.ops.wm.save_mainfile(filepath=PATH + ".resave.blend")
    out["save_ms"] = ms(t)
    out["rss_mb"] = K.proc("VmRSS") >> 20
    out["peak_mb"] = K.proc("VmHWM") >> 20
    return out


res = build(int(ARGS.get("--steps", 100_000))) if MODE == "build" else measure(int(ARGS.get("--commits", 30)))
print("RESULT " + json.dumps(res), flush=True)
