"""The journal's writer thread beside a Cycles render on the processor, with a Python driver in the scene, and
while another file is opened, scripts are reloaded, the add-on is switched off and Blender quits.

Blender's docs (info_gotchas_threading) name renders and drivers as what makes a script's thread crash it.
hs_ui.py fails the run on any exit code but 0, so a crash while quitting counts too.
--arg steps=200 (default)   --arg plant=leak: unregister leaves the thread running, must go red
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
THREAD = "hindsight-journal"
SEEN = {"blender": set(), "borrowed": set(), "arrays": 0, "fns": set(), "mods": set(), "records": 0}


def threads():
    return [t for t in threading.enumerate() if t.name == THREAD and t.is_alive()]


def _walk(o, seen):
    """What a record handed to the thread can reach: arrays that borrow someone's memory, Blender's objects."""
    if id(o) in seen or o is None or isinstance(o, (str, bytes, bytearray, int, float, bool, type)):
        return
    seen.add(id(o))
    kind = type(o).__module__.split(".")[0]
    if kind in ("bpy", "bpy_types", "_bpy", "mathutils", "bmesh", "idprop", "gpu"):
        SEEN["blender"].add(repr(type(o)))
    elif isinstance(o, np.ndarray):
        SEEN["arrays"] += 1
        while isinstance(o.base, np.ndarray):
            o = o.base
        if not (o.flags.owndata if o.base is None else isinstance(o.base, (bytes, bytearray))):
            SEEN["borrowed"].add(repr(type(o.base)))
    elif isinstance(o, dict):
        for v in o.values():
            _walk(v, seen)
    elif isinstance(o, (list, tuple, set, frozenset)):
        for v in o:
            _walk(v, seen)
    else:
        for v in list(getattr(o, "__dict__", {}).values()):
            _walk(v, seen)
        for cls in type(o).__mro__:
            for s in np.atleast_1d(getattr(cls, "__slots__", ())):
                _walk(getattr(o, str(s), None), seen)


def _profile(frame, event, arg):
    """Every function the thread runs, for its first 20 records."""
    if event == "call":
        name = frame.f_globals.get("__name__", "?")
        SEEN["mods"].add(name)
        if ".hindsight.bl." in name:
            SEEN["fns"].add(frame.f_code.co_name)
            SEEN["records"] += frame.f_code.co_name == "fn"
    elif event == "c_call":
        SEEN["mods"].add(str(getattr(arg, "__module__", None) or type(getattr(arg, "__self__", None)).__module__))
    if SEEN["records"] > 20:
        sys.setprofile(None)


def watch(rt, P):
    real_hook, real_loop = P._on_journal, P._writer_loop

    def hook(rtype, header, fn=None):
        for cell in getattr(fn, "__closure__", None) or ():
            _walk(cell.cell_contents, set())
        real_hook(rtype, header, fn)

    def loop(q):
        sys.setprofile(_profile)
        real_loop(q)
    P._on_journal = rt.journal_hook = hook       # both: unregister compares them
    P._writer_loop = loop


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


def busy(d, ob, rt, P):
    """Six big records, each held 0.3 s on the thread: it is still writing when the caller goes on."""
    real = rt.step_payload

    def slow(entry):
        fn = real(entry)

        def late():
            time.sleep(0.3)
            return fn()
        late.size = fn.size
        return late
    rt.step_payload = slow
    try:
        for k in range(6):
            edit(d, ob, rt, k)
    finally:
        rt.step_payload = real
    return P._JW["q"].unfinished_tasks if P._JW["q"] else 0


def run(d):
    faulthandler.enable()
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    rt, P = C.mod("runtime"), C.mod("persistence")
    watch(rt, P)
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
    d.check("the thread ran (test sanity)", len(threads()) == 1 and SEEN["records"] > 20 and SEEN["arrays"] > want,
            (len(threads()), SEEN["records"], SEEN["arrays"]))
    d.check("no record can reach a Blender object", not SEEN["blender"], sorted(SEEN["blender"]))
    d.check("no record borrows memory it doesn't own", not SEEN["borrowed"], sorted(SEEN["borrowed"]))
    d.note("modules_on_the_thread", sorted(SEEN["mods"]))
    d.check("the thread runs no Blender module", not [m for m in SEEN["mods"] if m.split(".")[0] in
            ("bpy", "_bpy", "bpy_types", "mathutils", "bmesh", "idprop", "gpu")], sorted(SEEN["mods"]))
    d.check("of the add-on's Blender side it runs only the writer and the payload",
            SEEN["fns"] <= {"_writer_loop", "fn"}, sorted(SEEN["fns"]))

    # ---------------------------------------------------------------- another file, while it writes
    path = os.path.join(d.spec["out"], "other.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    left = busy(d, ob, rt, P)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    d.check("a file was opened while the thread was writing", left > 0, left)
    yield 1.0

    # ---------------------------------------------------------------- Reload Scripts, while it writes
    ob = bpy.data.objects["Blob"]
    C.set_mode(d, "OBJECT")
    C.set_mode(d, "SCULPT")
    yield 0.5
    old = threads()
    left = busy(d, ob, rt, P)
    old = old or threads()
    if d.args.get("plant") == "leak":
        P._stop_journal_writer = lambda: None
    with d.override():
        bpy.ops.script.reload()
    d.check("scripts were reloaded while the thread was writing", left > 0, left)
    d.check("reloading stopped the old thread", bool(old) and not any(t.is_alive() for t in old),
            [t.is_alive() for t in old])
    yield 1.0
    d.check("the add-on is on after the reload", C.enabled())

    # ---------------------------------------------------------------- quit, while it writes (the driver quits next)
    rt, P = C.mod("runtime"), C.mod("persistence")
    P.BIG_RECORD[0] = 1 << 19
    ob = bpy.data.objects["Blob"]
    if ob.mode != "SCULPT":
        C.set_mode(d, "SCULPT")
    left = busy(d, ob, rt, P)
    d.check("Blender quits while the thread is writing", left > 0, left)
