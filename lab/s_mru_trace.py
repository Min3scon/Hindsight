"""Probe (not for the product): s_multires_undo with prints of who moves the list.
args: case=NAME of s_multires_undo, or plain (esc2 with the add-on switched off), mask (see below), glob=1"""
import contextlib
import importlib.util
import io
import os
import traceback

import bpy
import numpy as np

import common as C

_s = importlib.util.spec_from_file_location("s_mu", os.path.join(os.path.dirname(os.path.abspath(__file__)), "s_multires_undo.py"))
S = importlib.util.module_from_spec(_s)
_s.loader.exec_module(S)


def P(*a):
    print("PB", *a, flush=True)


def steps(d, what):
    out = io.StringIO()
    with d.override(), contextlib.redirect_stdout(out):
        bpy.context.window_manager.print_undo_steps()
    P("STEPS", what)
    for x in out.getvalue().splitlines()[-7:]:
        P("   ", x[:100])


def patch():
    R, D, M = C.mod("runtime"), C.mod("datarec"), C.mod("multires")

    def wrap(mod, name, show):
        old = getattr(mod, name)

        def new(*a, **k):
            r = old(*a, **k)
            with contextlib.suppress(Exception):
                show(a, k, r)
            return r
        setattr(mod, name, new)
    who = lambda: [f.name + ":" + str(f.lineno) for f in traceback.extract_stack()[-6:-2]]
    wrap(R, "to_end", lambda a, k, r: P("to_end", r, "cursor", a[0].cursor, who()))
    wrap(D, "_on_undo", lambda a, k, r: P("_on_undo", a, "moved", r))
    wrap(D, "_step_matches", lambda a, k, r: P("_step_matches", r, "diff", str(a[2])[:200], "mesh_step", a[3] is not None))
    wrap(D, "_jump_matches", lambda a, k, r: P("_jump_matches", r))
    wrap(R, "commit", lambda a, k, r: P("commit", {x: y for x, y in k.items() if x != "_mr_step"}, "->", r is not None))
    wrap(R, "undo_is_blenders", lambda a, k, r: P("undo_is_blenders", r, "delta", a[1:]))
    wrap(M, "unrecorded", lambda a, k, r: P("unrecorded", r))
    old = R._after_native_undo

    def after():
        ob = R._active()
        h = R.history_of(ob) if ob else None
        P("undo ran:", R.UNDO_DIRECTION[0], "cursor", h and h.cursor, "mode", ob and ob.mode)
        old()
        P("undo end: cursor", h and h.cursor)
    R._after_native_undo = after


def plain(d):
    """esc2 without the add-on: what Blender's own Ctrl+Z does."""
    import addon_utils
    pkg = C.mod("runtime").__name__.split(".bl.")[0]
    with d.override():
        addon_utils.disable(pkg)
    yield 1.0
    P("add-on on:", hasattr(bpy.types.Scene, "hindsight"))
    ob = C.fresh_sphere(d, segments=32, rings=16)
    C.frame_view(d)
    with d.override():
        ob.modifiers.new("Multires", "MULTIRES")
        for _ in range(2):
            bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
        bpy.ops.ed.undo_push(message="made")

    def shape():
        if bpy.data.objects["Blob"].mode != "OBJECT":
            C.set_mode(d, "OBJECT")
        return S.shape(d)
    s0 = shape()
    C.set_mode(d, "SCULPT")
    yield 1.0
    yield from C.real_stroke(d, 4)
    yield 0.8
    steps(d, "one stroke")
    win, area, reg, ui, space = d.view3d()
    for j, p in enumerate(C.stroke_pts(reg, 5)[:14]):
        x, y = d.region_to_win(reg, *p)
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.02
        if j == 0:
            d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
            yield 0.02
    d.ev("ESC", "PRESS", x=x, y=y)
    d.ev("ESC", "RELEASE", x=x, y=y)
    yield 0.1
    d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
    yield 0.8
    steps(d, "escaped")
    d.key("Z", ctrl=True)
    yield 1.0
    steps(d, "Ctrl+Z")
    P("plain esc2: off the start after one Ctrl+Z", float(np.abs(shape() - s0).max()))


def pushed_mode(d, mode):
    """As a person's Ctrl+Tab: the change of mode is an entry of Blender's undo (C.set_mode makes none)."""
    with d.override():
        bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode=mode)


def plainmode(d):
    """The first stroke after entering the mode, Ctrl+Z, without the add-on: does Blender leave Sculpt Mode?"""
    import addon_utils
    pkg = C.mod("runtime").__name__.split(".bl.")[0]
    with d.override():
        addon_utils.disable(pkg)
    yield 1.0
    P("add-on on:", hasattr(bpy.types.Scene, "hindsight"))
    for mres in (True, False):
        for enter in (C.set_mode, pushed_mode):
            ob = C.fresh_sphere(d, segments=32, rings=16)
            C.frame_view(d)
            with d.override():
                if mres:
                    ob.modifiers.new("Multires", "MULTIRES")
                    for _ in range(2):
                        bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
                bpy.ops.ed.undo_push(message="made")
            what = "%s, mode %s:" % ("Multires" if mres else "plain mesh", "with an entry" if enter is pushed_mode else "without one")
            enter(d, "SCULPT")
            yield 1.0
            yield from C.real_stroke(d, 4)
            yield 0.8
            steps(d, what)
            d.key("Z", ctrl=True)
            yield 1.0
            P("plainmode", what, "after Ctrl+Z in", bpy.data.objects["Blob"].mode)
            if bpy.data.objects["Blob"].mode != "OBJECT":
                C.set_mode(d, "OBJECT")
            yield 0.5


def run(d):
    """case=[real_][glob_]NAME[+NAME]: real_ = the mode entered with an entry on Blender's undo, glob_ = the scene's list"""
    case = d.args.get("case", "iii")
    if case in ("plain", "plainmode"):
        yield 1.0
        C.dismiss_splash(d)
        yield from globals()[case](d)
    else:
        patch()
        d.args["kind"], d.args["glob"] = "mr", "0"
        if case.startswith("real_"):
            C.set_mode, case = pushed_mode, case[5:]
        if case.startswith("glob_"):
            d.args["glob"], case = "1", case[5:]
        d.args["case"] = case
        key = d.key

        def keyed(*a, **k):
            steps(d, "before the key")
            return key(*a, **k)
        d.key = keyed
        yield from S.run(d)
    d.check("probe ran", True)
