"""Steps no jump gets to (#309): the grey part of the on-screen slider, the greyed rows of the step list with
their tooltip, and the reason, said once per drag until the button is let go (Blender tells nobody when that is)."""
import time

import bpy

import common as C
from s_slider_layout import _pixel

WHY = "You can't go back past step 4"


def _find(d, wanted, seconds, y_from=None):
    """Generator: move the mouse down the sidebar until wanted() is true; returns the window position, or None."""
    _w, _a, _r, ui, _s = d.view3d()
    y = y_from if y_from is not None else ui.y + ui.height - 30
    while y > ui.y + 8:
        for x in (ui.x + ui.width // 2 - 20, ui.x + ui.width // 2 - 18):
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.05
        yield seconds
        if wanted():
            return x, y
        y -= 9
    return None


def _on_slider(d):
    try:
        with d.override(region_type="UI"):
            return "hindsight_step" in str(bpy.context.property)
    except Exception:
        return False


def _sidebar_drag(d, at, rest):
    x, y = at
    d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
    yield 0.1
    for k in range(1, 21):
        d.ev("MOUSEMOVE", x=x - 10 * k, y=y)
        yield rest if k in (9, 13) else 0.05
    d.ev("LEFTMOUSE", "RELEASE", x=x - 200, y=y)
    yield 0.3


def run(d):
    rt, ops = C.mod("runtime"), C.mod("ops_core")
    said, tips, asked = [], [], []
    drag = rt.drag_goto
    flash, tip = rt.flash_status, ops.HINDSIGHT_OT_goto.description

    def tooltip(cls, context, properties):
        text = tip(context, properties)
        tips.append((properties.position, text))
        return text
    rt.flash_status = lambda text, seconds=12.0: (said.append(text), flash(text, seconds))
    rt.drag_goto = lambda context, pos, *a, **kw: (asked.append((pos, time.monotonic())),
                                                   drag(context, pos, *a, **kw))
    ops.HINDSIGHT_OT_goto.description = classmethod(tooltip)
    panel = C.mod("ui_panel").VIEW3D_PT_hindsight_steps       # open from the start, instead of a click on its header
    bpy.utils.unregister_class(panel)
    panel.bl_options = set()
    bpy.utils.register_class(panel)
    try:
        yield from _run(d, rt, said, tips, asked)
    finally:
        rt.flash_status, rt.drag_goto = flash, drag
        ops.HINDSIGHT_OT_goto.description = tip


def _run(d, rt, said, tips, asked):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    ob = C.fresh_sphere(d) or bpy.context.view_layer.objects.active
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    for k in range(3):
        yield from C.real_stroke(d, k)
    h = rt.history_of(ob)
    rt._wall_off(h, rt.obj_uid(ob))
    yield from C.real_stroke(d, 3)
    d.check("a stroke on each side", h.reach() == (4, 5) and h.cursor == 5, (h.reach(), h.cursor))

    yield from C.show_sidebar_tab(d)
    yield 0.6
    lay, sc = C.slider_layout(d), C.mod("scrubber")
    _w, _a, reg, _ui, _s = d.view3d()
    path = d.shot("refused_wide")
    y = reg.y + (lay["bar"][1] + lay["bar"][3]) / 2
    grey = _pixel(path, reg.x + sc.x_from_pos(2, lay, 5), y)
    d.check("the part no jump gets to is grey", max(grey[:3]) - min(grey[:3]) < 0.05 and grey[0] < 0.6, grey)

    yield from C.drag_slider_to(d, 1)
    d.check("on-screen slider: said once", h.cursor == 4 and len(said) == 1 and WHY in said[0], (h.cursor, said))
    d.shot("refused_status")
    said.clear()

    at = yield from _find(d, lambda: _on_slider(d), 0.1)
    d.shot("refused_sidebar")
    d.check("the slider in the sidebar is found", at is not None, at)
    for turn in ("one drag", "the next drag"):
        rt.goto(bpy.context, 5)
        yield 0.4
        asked.clear()
        yield from _sidebar_drag(d, at, 0.7)
        out = [t for pos, t in asked if pos < 4]
        d.check(f"sidebar, {turn}: refused before and after a rest",
                any(b - a > 0.3 for a, b in zip(out, out[1:])), asked)
        d.check(f"sidebar, {turn} with two rests: said once", h.cursor == 4 and len(said) == 1, (h.cursor, said))
        said.clear()
    d.check("nothing is left waiting for the button", getattr(rt, "_HELD", [None])[0] is None)

    got = yield from _find(d, lambda: any(p < 4 for p, _t in tips), 1.3, at[1] - 20)
    d.shot("refused_tooltip")
    _w, _a, _r, ui, _s = d.view3d()
    x, y = ui.x + 1, ui.y + 60
    for name, by in (("wide", -260), ("narrow", 400)):
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
        for k in range(1, 6):
            d.ev("MOUSEMOVE", x=x + by * k // 5, y=y)
            yield 0.05
        d.ev("LEFTMOUSE", "RELEASE", x=x + by, y=y)
        yield 0.5
        d.shot("refused_sidebar_" + name)
        x = d.view3d()[3].x + 1
    d.check("a greyed row shows why", got is not None and any(p < 4 and WHY in t for p, t in tips), tips)
