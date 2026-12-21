"""The short check that Hindsight works at all on a Blender version, for every version in
tools/ci/blender_versions.py: the zip installed and enabled, strokes recorded, the slider dragged back and forward,
the file saved and opened again, a short time lapse rendered, the add-on uninstalled.
"""
import os

import bpy

import common as C
from s_crash import _state
from s_lifecycle import _repo_index
from s_movie_mode import _png_sum

STROKES = 4


def _slide(d, when, states, stops):
    for pos in stops:
        yield from C.drag_slider_to(d, pos)
        yield 0.4
        i, got = C.info(d), _state(d)
        d.check(f"{when}: slider to {pos}, the mesh after {pos} strokes",
                i["pos"] == pos and got == states[pos], (i, got, states[pos]))


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    d.check("installed and enabled", C.enabled())
    C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    states = [_state(d)]
    for k in range(STROKES):
        yield from C.real_stroke(d, k)
        states.append(_state(d))
    i = C.info(d)
    d.check("every stroke is a step", i is not None and i["len"] == STROKES and len(set(states)) == STROKES + 1,
            (i, states))
    yield from _slide(d, "recorded", states, (0, 2, STROKES))

    path = os.path.join(d.out, "smoke.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.5
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 1.5
    with d.override():
        bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    i = C.info(d)
    d.check("opened again: the history is there", i is not None and (i["len"], i["pos"]) == (STROKES, STROKES), i)
    yield from _slide(d, "opened again", states, (0, 1, STROKES))
    d.shot("slider")

    sc = bpy.context.window.scene if bpy.context.window else bpy.data.scenes[0]
    sc.hindsight.use_global = True          # a time lapse needs it
    sc.hindsight.frames_per_step = 1
    with d.override():
        bpy.ops.hindsight.create_time_lapse()
    yield 0.5
    keys = C.mod("movie")._step_fcurve(sc).keyframe_points
    sc.frame_end = int(max(k.co[0] for k in keys))
    r = sc.render
    r.engine, r.resolution_percentage, r.image_settings.file_format = "BLENDER_WORKBENCH", 25, "PNG"
    frames = os.path.join(d.out, "frames")
    r.filepath = os.path.join(frames, "####")
    with d.override():
        bpy.ops.render.render(animation=True)
    yield 0.5
    sums = [_png_sum(os.path.join(frames, f)) for f in sorted(os.listdir(frames))]
    d.check("time lapse: every frame written, first and last differ",
            len(sums) == sc.frame_end - sc.frame_start + 1 and sums[0] != sums[-1], sums)

    with d.override():
        r = bpy.ops.extensions.package_uninstall(repo_index=_repo_index(), pkg_id="hindsight")
    yield 1.0
    d.check("uninstalled", r == {"FINISHED"} and not C.enabled(), r)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
        bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
    yield 1.0
    d.check("the file opens without the add-on, its mesh as saved", _state(d) == states[STROKES],
            (_state(d), states[STROKES]))
