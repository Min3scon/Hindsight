"""25 strokes, the slider back to 1, and the person sculpts on: every stroke is a step and no later step goes.
Before the first one comes the step "Back to step 1", which shows what was on screen.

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
    had = C.places(d)
    d.check("25 strokes are 25 steps", n == 25 == len(had) and not any(r[2] is not None for r in had), had)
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
    states += [states[1], mesh_hash(ob)]            # Back to step 1, the stroke
    d.check("the stroke stays on the mesh", states[-1] != states[1])
    d.check("the stroke is a step after the later ones and Back to step 1", C.went_after(d, had, 1), (C.info(d), C.places(d)))
    had = C.places(d)
    d.key("ESC")
    yield 0.5
    d.check("Escape takes nothing away", mesh_hash(ob) == states[-1] and C.places(d) == had and C.info(d)["pos"] == n + 2,
            (C.info(d), C.places(d)))
    yield from C.real_stroke(d, 5)
    states.append(mesh_hash(ob))
    now = C.places(d)
    d.check("the next stroke is a step too, with no Back before it",
            now[:-1] == had and now[-1][2] is None and C.info(d)["pos"] == len(now) == n + 3, (C.info(d), now))
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_back_"), "back.blend"))
    wrong = []
    for i in range(len(states) - 1, -1, -1):
        with d.override():
            rt.goto(bpy.context, i)
        if C.info(d)["pos"] != i or mesh_hash(ob) != states[i]:
            wrong.append((i, C.info(d)["pos"]))
        yield 0.02
    d.check("every position shows what it showed", not wrong, wrong)
    d.check("the save and the slider made and cut no step", C.places(d) == now, C.places(d))
    d.shot("end")
