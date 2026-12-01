"""#16: a sculpting session of real brush strokes on a generated mesh, recorded by Hindsight and saved as a .blend
whose history (format 5) the benchmarks load. Run by bench/stroke_data.py, which documents the output.

args:  model=<path of size_1m.blend>  obj=Blob_1m  out=<.blend to write>  seed=16

The plan is made from the seed alone: each of the ticket's brushes gets many small strokes, some medium ones and a
broad one, plus a few strokes over most of the visible surface, in a shuffled order. Strokes go through the real
input path (simulated mouse, as s_corpus does), so where they land depends on the window size: bench/stroke_data.py
always opens the same window.
"""
import contextlib
import os
import random
import time

import bpy

import common as C
from s_corpus import set_brush, set_radius, stroke_points

BRUSHES = ("Draw", "Clay Strips", "Smooth", "Grab", "Inflate/Deflate", "Crease Sharp", "Mask", "Paint Hard")
RADII = (50, 80, 110, 150, 200)


def plan(seed):
    rng = random.Random(seed)
    p = [(b, kind, rng.choice(RADII)) for b in BRUSHES for kind in ("small",) * 8 + ("medium",) * 3 + ("wide",)]
    p += [(rng.choice(("Draw", "Clay Strips", "Smooth", "Inflate/Deflate", "Mask")), "large", 170) for _ in range(4)]
    rng.shuffle(p)
    return p, rng


def run(d):
    a = d.args
    model, objname, out = a["model"], a["obj"], a["out"]
    strokes, rng = plan(int(a.get("seed", "16")))
    yield 1.0
    C.dismiss_splash(d)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=model, load_ui=False)
    yield 1.0
    with d.override():
        ob = bpy.data.objects[objname]
        for o in bpy.context.view_layer.objects:
            o.select_set(o == ob)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.view3d.view_selected()
    d.note("verts", len(ob.data.vertices))
    C.set_mode(d, "SCULPT")
    yield 0.6
    win, area, reg, ui, space = d.view3d()
    d.note("region", [reg.width, reg.height])
    yield from C.warm_up(d)

    t0 = time.time()
    done, failed = [], set()
    for brush, kind, px in strokes:
        with d.override():
            if not set_brush(brush):
                failed.add(brush)
            set_radius(px)
        yield 0.05
        before = (C.info(d) or {"len": 0})["len"]
        yield from d.drag(reg, stroke_points(reg, rng, kind), step_wait=0.012)
        # wait for the step, not a fixed time: under load a 1M commit can take seconds, and a stroke started before
        # the last one's commit would join it
        for _ in range(150):
            yield 0.1
            if (C.info(d) or {"len": 0})["len"] > before:
                break
        yield 0.3
        done.append([brush, kind, px, (C.info(d) or {"len": 0})["len"] - before])
    d.note("stroke_seconds", round(time.time() - t0, 1))
    d.note("strokes", done)
    with d.override():
        set_brush("Draw")
        with contextlib.suppress(FileNotFoundError):
            os.remove(out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=out, check_existing=False)
    n = len(C.mod("runtime").history_of(ob).entries)
    d.note("steps", n)
    d.check("every brush found", not failed, sorted(failed))
    d.check("every stroke one step", [s[3] for s in done] == [1] * len(done), [s for s in done if s[3] != 1])
    d.check("saved", os.path.isfile(out), out)
