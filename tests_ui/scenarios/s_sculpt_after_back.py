"""25 strokes, the slider back to 1, and the person sculpts on: every stroke is a step and no later step goes.

A stroke, Escape, another stroke, Ctrl+S, with real events. Then every position shows what it showed.
"""
import os
import tempfile

import bpy

import common as C
from s_round_b_features import mesh_hash


def run(d):
    rt = C.mod("runtime")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    with d.override():
        ob = bpy.context.object
    k = 0
    while (C.info(d) or {"len": 0})["len"] < 25 and k < 40:
        yield from C.real_stroke(d, k)
        k += 1
    n = C.info(d)["len"]
    d.check("25 strokes are 25 steps", n == 25, C.info(d))
    states = []
    for i in range(n + 1):
        with d.override():
            rt.goto(bpy.context, i)
        states.append(mesh_hash(ob))
        yield 0.02
    yield from C.drag_slider_to(d, 1)
    with d.override():
        rt.goto(bpy.context, 1)                     # exactly 1, whatever the slider's pixel was
    yield 0.3
    yield from C.real_stroke(d, 3)
    d.shot("after_the_stroke")
    states.append(mesh_hash(ob))
    d.check("the stroke stays on the mesh", states[-1] != states[1])
    d.check("the stroke is a step after the later ones", (C.info(d)["pos"], C.info(d)["len"]) == (n + 1, n + 1), C.info(d))
    d.key("ESC")
    yield 0.5
    d.check("Escape takes nothing away", mesh_hash(ob) == states[-1] and C.info(d)["len"] == n + 1, C.info(d))
    yield from C.real_stroke(d, 5)
    states.append(mesh_hash(ob))
    d.check("the next stroke is a step too", (C.info(d)["pos"], C.info(d)["len"]) == (n + 2, n + 2), C.info(d))
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_back_"), "back.blend"))
    ok = C.info(d)["len"] == n + 2
    for i in (range(n + 2, -1, -1) if ok else ()):
        with d.override():
            rt.goto(bpy.context, i)
        ok = ok and mesh_hash(ob) == states[i]
        yield 0.02
    d.check("every position shows what it showed", ok, C.info(d))
    d.shot("end")
