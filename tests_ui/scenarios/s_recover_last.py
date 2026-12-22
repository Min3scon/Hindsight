# SPDX-License-Identifier: GPL-3.0-or-later
"""Quit without saving, then File > Recover > Last Session: every step is there. Opening the .blend afterwards brings
them back too. Run phase=make with --fresh, then phase=check with --no-install.

args: phase=make|check  dir=<folder>
"""
import json
import os

import bpy

import common as C
import s_crash as S


def make(d, folder):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "a.blend")
    C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    S._set_recovery("INTERRUPTED")
    C.set_mode(d, "SCULPT")
    yield 0.6
    states = [S._state(d)]
    for k in range(5):
        yield from C.real_stroke(d, k)
        states.append(S._state(d))
        if k == 2:
            with d.override():
                bpy.ops.wm.save_as_mainfile(filepath=path)
            yield 0.5
    i = C.info(d)
    d.check("five strokes, five steps", i is not None and i["len"] == 5 and len(set(states)) == 6, i)
    with open(os.path.join(folder, "expected.json"), "w", encoding="utf-8") as fh:
        json.dump({"states": states, "file": path}, fh)
    # the driver now quits Blender the normal way, which writes quit.blend


def check(d, folder):
    with open(os.path.join(folder, "expected.json"), encoding="utf-8") as fh:
        exp = json.load(fh)
    states = exp["states"]
    S._set_recovery("INTERRUPTED")

    def look(opener):
        with d.override():
            opener()
        yield 1.5
        with d.override():
            bpy.context.view_layer.objects.active = bpy.data.objects.get("Blob") or bpy.context.active_object
        C.frame_view(d)
        C.set_mode(d, "SCULPT")
        yield 0.6

    def every_step(what, said):
        i = C.info(d)
        d.check(f"{what}: all five steps", i is not None and i["len"] == 5, (i, said))
        for pos in range(i["len"] + 1 if i else 0):
            yield from C.drag_slider_to(d, pos)
            yield 0.4
            got = S._state(d)
            d.check(f"{what}: slider to {pos}", got == states[pos], (got, states[pos]))

    yield from look(lambda: bpy.ops.wm.recover_last_session())
    said = [t for _s, t in C.mod("runtime").load_notes]
    d.check("Recover Last Session: the mesh as it was at the quit", S._state(d) == states[5])
    yield from every_step("Recover Last Session", said)
    C.set_mode(d, "OBJECT")
    yield 0.3
    yield from look(lambda: bpy.ops.wm.open_mainfile(filepath=exp["file"]))
    yield from every_step("the .blend afterwards", None)


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    a = d.args
    yield from (check if a.get("phase") == "check" else make)(d, os.path.abspath(a.get("dir")))
