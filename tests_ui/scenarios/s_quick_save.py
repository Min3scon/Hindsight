"""Ctrl+S right after a change: the change's step is in the saved file.

Real events: a sculpt stroke, a weight stroke, a move in Object Mode and one in Edit Mode, each followed by Ctrl+S
0 to 200 ms after the mouse button is let go (0: in the same moment), with global history off and on. Every saved file
is copied, opened again at the end and compared with the session: the same steps, the same position, the same mesh.

HS_QUICK_ROUNDS: rounds for each kind of change and pause (2).
"""
import hashlib
import os
import shutil
import tempfile

import bpy

import common as C

ROUNDS = int(os.environ.get("HS_QUICK_ROUNDS", "2"))
GAPS = (0, 20, 50, 100, 200)
KINDS = (("sculpt", "SCULPT"), ("weight", "WEIGHT_PAINT"), ("move", "OBJECT"), ("edit", "EDIT"))


def _shape(ob):
    """The object as the file holds it: place, points, weights."""
    if ob.mode == "EDIT":
        ob.update_from_editmode()
    me = ob.data
    co = [0.0] * (3 * len(me.vertices))
    me.vertices.foreach_get("co", co)
    weights = [[round(g.weight, 4) for g in v.groups] for v in me.vertices]
    return hashlib.sha1(repr(([round(x, 4) for x in ob.location], [round(x, 4) for x in co], weights))
                        .encode()).hexdigest()[:12]


def _steps(d):
    i = C.info(d)
    return (i["pos"], i["len"]) if i else (0, 0)


def _change(d, reg, kind, k):
    """Generator: the change by hand, up to and with the last button event; no wait after it."""
    if kind in ("sculpt", "weight"):
        pts = C.stroke_pts(reg, k % 7, n=9)
        gen = d.drag(reg, pts, step_wait=0.012)
        for _ in range(len(pts) + 1):       # move, press, moves; drag's last event is the release
            yield next(gen)
        next(gen)
        return
    x, y = d.region_to_win(reg, reg.width / 2, reg.height / 2)
    d.ev("MOUSEMOVE", x=x, y=y)
    yield 0.03
    d.key("G", x=x, y=y)
    yield 0.05
    for i in range(1, 4):
        d.ev("MOUSEMOVE", x=x + (8 if k % 2 else -8) * i, y=y + 3 * i)
        yield 0.02
    d.ev("LEFTMOUSE", "PRESS", x=x + (24 if k % 2 else -24), y=y + 9)
    d.ev("LEFTMOUSE", "RELEASE", x=x + (24 if k % 2 else -24), y=y + 9)


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    tmp = tempfile.mkdtemp(prefix="hs_quick_")
    yield from C.warm_up(d)
    rt, datarec = C.mod("runtime"), C.mod("datarec")
    trace = []

    def at_save(*_a):
        trace.append((bool(rt._DIRTY or datarec._DIRTY), rt.stroke_running()))
    saved = []                  # (global, kind, gap, copy, steps, shape, the recorder knew of it, a stroke ran)
    unsaved = 0
    bpy.app.handlers.save_pre.insert(0, at_save)
    try:
        for use_global in (False, True):
            for kind, mode in KINDS:
                C.fresh_sphere(d, segments=48, rings=24)
                yield 0.4
                bpy.context.scene.hindsight.use_global = use_global
                C.frame_view(d)
                C.set_mode(d, mode)
                yield 0.6
                if mode == "EDIT":
                    with d.override():
                        bpy.ops.mesh.select_all(action="SELECT")
                    yield 0.3
                path = os.path.join(tmp, f"{kind}_{use_global}.blend")
                with d.override():
                    bpy.ops.wm.save_as_mainfile(filepath=path)
                yield 0.5
                reg = d.view3d()[2]
                k = 0
                for gap in GAPS:
                    for _ in range(ROUNDS):
                        k += 1
                        n = len(trace)
                        yield from _change(d, reg, kind, k)
                        if gap:
                            yield gap / 1000
                        d.key("S", ctrl=True)
                        yield 0.45
                        if len(trace) == n:
                            unsaved += 1
                            continue
                        copy = os.path.join(tmp, f"{len(saved)}.blend")
                        shutil.copyfile(path, copy)
                        ob = bpy.context.view_layer.objects.active
                        saved.append((use_global, kind, gap, copy, _steps(d), _shape(ob)) + trace[n])
                C.set_mode(d, "OBJECT")
                yield 0.3
    finally:
        bpy.app.handlers.save_pre.remove(at_save)
    d.check("Ctrl+S saved every time", not unsaved, unsaved)
    total = {}
    for use_global, kind, gap, copy, steps, shape, knew, running in saved:
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=copy)
        yield 0.1
        ob = bpy.context.view_layer.objects.active
        got, there = _steps(d), _shape(ob) == shape
        what = ("right" if there else "mesh old") if got == steps else ("step missing" if there else "both missing")
        t = total.setdefault((use_global, kind, gap), {})
        t[what] = t.get(what, 0) + 1
        if got != steps or not there:
            why = "stroke running" if running else "known, not recorded" if knew else "not known yet"
            t[why] = t.get(why, 0) + 1
    for use_global, kind, gap in total:
        t = total[use_global, kind, gap]
        d.check(f"{kind}, Ctrl+S {gap} ms after it, global {'on' if use_global else 'off'}: the step is in the file",
                set(t) == {"right"}, t)
    shutil.rmtree(tmp, ignore_errors=True)
    d.log("ALL OUTCOMES", "; ".join(f"{'global ' if g else ''}{kind} {gap} ms: "
                                    + ", ".join(f"{w} {n}" for w, n in t.items())
                                    for (g, kind, gap), t in total.items()))
