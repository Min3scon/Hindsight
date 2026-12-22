"""Steps no jump gets to (#309): the grey part of the on-screen slider, the greyed rows of the step list with
their tooltip, and the reason, said once per drag until the button is let go (Blender tells nobody when that is)."""
import time

import bpy

import common as C
from s_slider_layout import _pixel

WHY = "You can't go back past step 4. The mesh was changed without Hindsight\u00a0there."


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


def _over(d, at):
    for dx in (4, 0):       # a button takes a press or a key only after the mouse has come over it
        d.ev("MOUSEMOVE", x=at[0] + dx, y=at[1])
        yield 0.1


def _sidebar_drag(d, at, rest=0.05, by=10, steps=20, end="LEFTMOUSE"):
    x, y = at
    d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
    yield 0.1
    for k in range(1, steps + 1):
        d.ev("MOUSEMOVE", x=x - by * k, y=y)
        yield rest if k in (9, 13) else 0.05
    if end != "LEFTMOUSE":
        d.ev(end, "PRESS")
        yield 0.2
        d.ev(end, "RELEASE")
        yield 0.2
    d.ev("LEFTMOUSE", "RELEASE", x=x - by * steps, y=y)
    yield 0.5


def _edge_drag(d, by):
    """Generator: drag the left edge of the sidebar; the edge takes the mouse just outside of it."""
    ui = d.view3d()[3]
    x, y = ui.x - 2, ui.y + 60
    for dx in (-6, 0):
        d.ev("MOUSEMOVE", x=x + dx, y=y)
        yield 0.1
    d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
    for k in range(1, 6):
        d.ev("MOUSEMOVE", x=x + by * k // 5, y=y)
        yield 0.05
    d.ev("LEFTMOUSE", "RELEASE", x=x + by, y=y)
    yield 0.5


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
        yield from _over(d, at)
        yield from _sidebar_drag(d, at, 0.7)
        out = [t for pos, t in asked if pos < 4]
        d.check(f"sidebar, {turn}: refused before and after a rest",
                any(b - a > 0.3 for a, b in zip(out, out[1:])), asked)
        d.check(f"sidebar, {turn} with two rests: said once", h.cursor == 4 and len(said) == 1, (h.cursor, said))
        said.clear()
    d.check("nothing is left waiting for the button", getattr(rt, "_HELD", [None])[0] is None)

    rt.goto(bpy.context, 5)
    yield 0.4
    for turn, dx in (("a short drag", 60), ("pressed again where it was let go of", -30)):       # 40 px are a step
        asked.clear()
        yield from _over(d, (at[0] + dx, at[1]))
        yield from _sidebar_drag(d, (at[0] + dx, at[1]), by=9, steps=10)
        d.check(f"sidebar, {turn}: moves and says why", asked and len(said) == 1, (asked, said))
        said.clear()

    rt.goto(bpy.context, 5)
    yield 0.4
    yield from _over(d, at)
    yield from _sidebar_drag(d, at, end="ESC")
    d.check("Esc in the middle of a drag: back where it began", h.cursor == 5 and len(said) == 1, (h.cursor, said))
    said.clear()

    # each number twice in a row without the mouse: the next refusal is said only if the key ended the last wait
    for enter, name, char, goes in (("RET", "TWO", "2", 4), ("RET", "ONE", "1", 4), ("RET", "FIVE", "5", 5),
                                    ("NUMPAD_ENTER", "TWO", "2", 4), ("NUMPAD_ENTER", "ONE", "1", 4),
                                    ("RET", "FIVE", "5", 5)):
        yield from _over(d, at)
        for key, text in ((enter, ""), (name, char), (enter, "")):
            d.ev(key, "PRESS", **({"unicode": text} if text else {}))
            yield 0.15
            d.ev(key, "RELEASE")
            yield 0.15
        d.check(f"{char} typed into the slider with {enter}: goes there or says why",
                h.cursor == goes and len(said) == (goes == 4), (h.cursor, said))
        d.check("nothing is left waiting for a key", getattr(rt, "_HELD", [None])[0] is None)
        said.clear()

    sh = bpy.context.scene.hindsight
    sh.movie_mode = True
    frame = bpy.context.scene.frame_current
    with d.override():
        bpy.ops.screen.animation_play()
    yield 2.5
    with d.override():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    yield 0.3
    d.check("Movie Mode plays the steps in reach and refuses nothing",
            bpy.context.scene.frame_current != frame and not said and len(h.entries) == 5 and h.cursor in (4, 5),
            (frame, bpy.context.scene.frame_current, said, len(h.entries), h.cursor))
    sh.movie_mode = False
    said.clear()
    rt.goto(bpy.context, 5)
    yield 0.4

    got = yield from _find(d, lambda: any(p < 4 for p, _t in tips), 1.3, at[1] - 20)
    d.shot("refused_tooltip")
    if bpy.app.version >= (5, 0, 0):        # 4.2 shows no tooltip on a greyed row: the sentence stands above the list
        d.check("a greyed row shows why", got is not None and any(p < 4 and WHY in t for p, t in tips), tips)
    is_wall, rt.is_wall = rt.is_wall, lambda _b: False       # as if a newer Hindsight had saved the step there
    try:
        said.clear()
        rt.goto(bpy.context, 5)
        yield 0.4
        yield from _over(d, at)
        yield from _sidebar_drag(d, at)
        d.shot("refused_newer")
        d.check("a step from a newer Hindsight: said once, in its own words",
                h.cursor == 4 and len(said) == 1 and "a newer Hindsight saved a step there" in said[0], (h.cursor, said))
    finally:
        rt.is_wall = is_wall
    widths = [d.view3d()[3].width]
    for want in (420, 220, 180, 150, 120, 90):
        yield from _edge_drag(d, widths[-1] - want)
        ui = d.view3d()[3]
        if ui.width <= 1 or ui.width == widths[-1]:
            break
        widths.append(ui.width)
        d.shot(f"refused_sidebar_{ui.width}")
    d.check("the sidebar was made wider and narrower", max(widths) > widths[0] > min(widths), widths)
