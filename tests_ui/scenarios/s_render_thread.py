"""The engine's threads (journal writer, topology, deleting) beside a Cycles render on the processor, with a Python driver
in the scene, and while another file is opened, scripts are reloaded, the add-on is switched off and Blender quits.

Blender's docs (info_gotchas_threading) name renders and drivers as what makes a script's thread crash it, so no Python
thread of ours may exist. hs_ui.py fails the run on any exit code but 0, so a crash while quitting counts too.
--arg steps=200 (default)   --arg plant=leak: a plain Python thread runs beside it all, must go red
"""
import faulthandler
import glob
import os
import sys
import threading
import time

import bpy
import numpy as np

import common as C

FRAMES = 4


def threads():
    """Python threads that are not Blender's or the main one."""
    return [t.name for t in threading.enumerate() if t is not threading.main_thread()]


def edit(d, ob, rt, k):
    with d.override():
        bpy.ops.sculpt.mesh_filter(type="RANDOM", strength=0.01 if k % 2 else -0.01)
        return rt.commit(ob) is not None


def scene(d):
    ob = C.fresh_sphere(d, segments=512, rings=250)
    ob.hide_render = True          # the picture must not depend on the strokes
    with d.override():
        bpy.ops.mesh.primitive_cube_add(size=1.5)
        cube = bpy.context.active_object
        # a list makes it Python: Blender works simple expressions out without the interpreter
        cube.driver_add("rotation_euler", 2).driver.expression = "sum([sin(frame * i) for i in range(50)])"
        bpy.context.view_layer.objects.active = ob
        cube.select_set(False)
        ob.select_set(True)
    sc = bpy.context.scene
    r = sc.render
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y, r.resolution_percentage = 160, 120, 100
    r.image_settings.file_format = "PNG"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 64
    sc.cycles.use_adaptive_sampling = sc.cycles.use_denoising = False
    sc.frame_start, sc.frame_end = 1, FRAMES
    bpy.context.preferences.view.render_display_type = "NONE"
    C.set_mode(d, "SCULPT")
    return ob


def rendering():
    return bpy.app.is_job_running("RENDER")


def start_render(d, name):
    bpy.context.scene.render.filepath = os.path.join(d.spec["out"], name, "f")
    with d.override():
        bpy.ops.render.render("INVOKE_DEFAULT", animation=True)


def nudge(d):
    d.ev("MOUSEMOVE", x=400 + int(time.time() * 50) % 40, y=400)   # the operator ends at an event after its job


def wait_render(d):
    for _ in range(1200):
        nudge(d)
        yield 0.1
        if not rendering():
            return


def pictures(d, name):
    out = []
    for path in sorted(glob.glob(os.path.join(d.spec["out"], name, "f*.png"))):
        img = bpy.data.images.load(path)
        px = np.empty(len(img.pixels), np.float32)
        img.pixels.foreach_get(px)
        out.append(px)
        bpy.data.images.remove(img)
    return out


def busy(d, ob, rt, J, engine):
    """Six big records, each held 0.3 s on the thread: it is still writing when the caller goes on."""
    engine.journal_writer_delay(0.3)
    for k in range(6):
        edit(d, ob, rt, k)
    return J.writer_pending()


def run(d):
    faulthandler.enable(sys.__stderr__)      # sys.stderr is the driver's own, without a file number
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    rt, P = C.mod("runtime"), C.mod("persistence")
    J, engine = P.J, P.J._N
    if d.args.get("plant") == "leak":
        threading.Thread(target=lambda: [time.sleep(0.01) for _ in iter(int, 1)], name="planted", daemon=True).start()
    P.BIG_RECORD[0] = 1 << 19      # so that 200 steps that take the thread fit in a CI machine
    ob = scene(d)
    yield 0.5

    start_render(d, "quiet")
    yield from wait_render(d)
    quiet = pictures(d, "quiet")
    d.check("the quiet render made its pictures", len(quiet) == FRAMES, len(quiet))

    want = int(d.args.get("steps", 200))
    made = during = passes = 0
    for k in range(want):
        if not rendering():
            start_render(d, "busy")
            passes += 1
            nudge(d)
            yield 0.05
        during += rendering()
        made += edit(d, ob, rt, k)
        nudge(d)
        yield 0.01
    yield from wait_render(d)
    d.note("render_passes", passes)
    d.check("every edit made a step", made == want, (made, want))
    d.check("nearly every step was recorded during a render", during >= want * 0.9, (during, want))
    held = sum(t == "STEP" for t, _h, _p in P.current_journal().read())
    d.check("every step is in the journal", held == want, (held, want))
    same = [np.array_equal(a, b) for a, b in zip(quiet, pictures(d, "busy"))]
    d.check("the pictures are the same with and without the thread at work", same == [True] * FRAMES, same)
    d.check("no Python thread after the strokes", not threads(), threads())

    # ---------------------------------------------------------------- another file, while it writes
    path = os.path.join(d.spec["out"], "other.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    left = busy(d, ob, rt, J, engine)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    d.check("a file was opened while the thread was writing", left > 0, left)
    d.check("no Python thread after the open", not threads(), threads())
    yield 1.0

    # ---------------------------------------------------------------- Reload Scripts, while it writes
    ob = bpy.data.objects["Blob"]
    C.set_mode(d, "OBJECT")
    C.set_mode(d, "SCULPT")
    yield 0.5
    left = busy(d, ob, rt, J, engine)
    with d.override():
        bpy.ops.script.reload()
    d.check("scripts were reloaded while the thread was writing", left > 0, left)
    d.check("reloading wrote what was pending", J.writer_pending() == 0, J.writer_pending())
    d.check("no Python thread after the reload", not threads(), threads())
    yield 1.0
    d.check("the add-on is on after the reload", C.enabled())

    # ---------------------------------------------------------------- quit, while it writes (the driver quits next)
    rt, P = C.mod("runtime"), C.mod("persistence")
    J, engine = P.J, P.J._N
    P.BIG_RECORD[0] = 1 << 19
    ob = bpy.data.objects["Blob"]
    if ob.mode != "SCULPT":
        C.set_mode(d, "SCULPT")
    left = busy(d, ob, rt, J, engine)
    d.check("Blender quits while the thread is writing", left > 0, left)
