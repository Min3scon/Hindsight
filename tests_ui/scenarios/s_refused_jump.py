"""Steps no jump gets to (#309): the grey part of the on-screen slider, and the reason in the status bar for ten
seconds. While it is still shown a refusal doesn't say it again. Blender must survive a refused number typed into the
sidebar slider: an operator started from the slider's set function ended it."""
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


def _type(d, text, enter="RET"):
    """Generator: Enter over the slider, the digit, Enter."""
    names = ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE")
    for key, char in ((enter, ""), (names[int(text)], text), (enter, "")):
        d.ev(key, "PRESS", **({"unicode": char} if char else {}))
        yield 0.15
        d.ev(key, "RELEASE")
        yield 0.15
    yield 0.4                                # the timer that tells it runs five times a second


def run(d):
    rt = C.mod("runtime")
    said, asked = [], []
    flash, drag = rt.flash_status, rt.drag_goto
    rt.flash_status = lambda text, seconds=12.0: (said.append(text), flash(text, seconds))
    rt.drag_goto = lambda context, pos, *a, **kw: (asked.append((pos, time.monotonic())),
                                                   drag(context, pos, *a, **kw))
    try:
        yield from _run(d, rt, said, asked)
    finally:
        rt.flash_status, rt.drag_goto = flash, drag


def _run(d, rt, said, asked):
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

    def fresh():
        """As if ten seconds had passed, at the last step."""
        rt._TOLD[1] = 0.0
        rt.goto(bpy.context, 5)
        said.clear()
        asked.clear()

    yield from C.drag_slider_to(d, 1)
    yield 0.5
    first = time.monotonic()
    d.check("on-screen slider: said once", h.cursor == 4 and len(said) == 1 and WHY in said[0], (h.cursor, said))
    d.shot("refused_status")

    at = yield from _find(d, lambda: _on_slider(d), 0.1)
    d.shot("refused_sidebar")
    d.check("the slider in the sidebar is found", at is not None, at)
    rt.goto(bpy.context, 5)
    yield 0.4
    asked.clear()
    yield from _over(d, at)
    yield from _sidebar_drag(d, at)
    d.check("sidebar, while the sentence is still shown: refused, not said again",
            time.monotonic() - first < 9 and any(p < 4 for p, _t in asked) and h.cursor == 4 and len(said) == 1,
            (time.monotonic() - first, asked, h.cursor, said))
    yield max(0.0, 11.0 - (time.monotonic() - first))
    d.shot("refused_status_gone")
    rt.goto(bpy.context, 5)
    said.clear()
    asked.clear()
    yield 0.4
    yield from _over(d, at)
    yield from _sidebar_drag(d, at, 0.7)
    out = [t for pos, t in asked if pos < 4]
    d.check("sidebar, eleven seconds later: refused before and after a rest",
            any(b - a > 0.3 for a, b in zip(out, out[1:])), asked)
    d.check("sidebar, eleven seconds later: said once", h.cursor == 4 and len(said) == 1, (h.cursor, said))

    for turn, dx in (("a short drag", 60), ("pressed again where it was let go of", -30)):       # 40 px are a step
        if dx > 0:
            fresh()
            yield 0.4
        rt._TOLD[1] = 0.0
        said.clear()
        asked.clear()
        yield from _over(d, (at[0] + dx, at[1]))
        yield from _sidebar_drag(d, (at[0] + dx, at[1]), by=9, steps=10)
        d.check(f"sidebar, {turn}: moves and says why", asked and len(said) == 1, (asked, said))

    fresh()
    yield 0.4
    yield from _over(d, at)
    yield from _sidebar_drag(d, at, end="ESC")
    d.check("Esc in the middle of a drag: back where it began", h.cursor == 5 and len(said) == 1, (h.cursor, said))

    for enter in ("RET", "NUMPAD_ENTER"):
        for text, goes, why in (("4", 4, 0), ("5", 5, 0), ("2", 4, 1), ("5", 5, 0), ("3", 4, 1), ("1", 4, 1)):
            rt._TOLD[1] = 0.0
            said.clear()
            yield from _over(d, at)
            yield from _type(d, text, enter)
            d.check(f"{text} typed into the slider with {enter}: goes there or says why",
                    h.cursor == goes and len(said) == why, (h.cursor, said))

    fresh()
    began = time.monotonic()
    for _turn in range(20):
        yield from _over(d, at)
        yield from _type(d, "2")
    took = time.monotonic() - began
    d.shot("refused_typed")
    d.check("a refused number typed twenty times: Blender runs, nothing moves, said once per ten seconds",
            h.cursor == 4 and len(h.entries) == 5 and 1 <= len(said) <= 1 + took / rt.TOLD_SECONDS,
            (h.cursor, len(h.entries), took, said))
    yield from _over(d, at)
    yield from _type(d, "5")
    d.check("and the slider still works", h.cursor == 5, h.cursor)
    yield from _undo(d, rt, ob.name)


def _undo(d, rt, name):
    """Blender's own undo and redo beside the step no jump gets past: slider and scene stay together, nothing is cut."""
    guard, seen = C.mod("guard"), {}

    def hist():
        return rt.history_of(bpy.data.objects[name])

    def shape():
        ob = bpy.data.objects[name]
        return C.mesh_hash(ob), tuple(round(v, 4) for v in (*ob.location, *ob.rotation_euler))

    def over():
        _w, _a, reg, _ui, _s = d.view3d()
        d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)

    def differs():
        """What isn't as it was the first time at this position: same mesh?, place then, place now."""
        was, now = seen.get(hist().cursor), shape()
        return () if was == now else (was and was[0] == now[0], was and was[1], now[1])

    def walk(what, n):
        yield from C.drag_slider_to(d, 2)       # stops at 4
        seen.setdefault(4, shape())
        d.check(f"{what}: the slider stops at the step", hist().cursor == 4 and not differs(), (hist().cursor, differs()))
        for way, shift in (("undo", False), ("undo", False), ("redo", True), ("undo", False)):
            over()
            d.key("Z", ctrl=True, shift=shift)
            yield 0.8
            h = hist()
            d.check(f"{what}, slider at the step, {way}: slider and scene agree",
                    not differs() and len(h.entries) == n and not guard.failed(),
                    (h.cursor, len(h.entries), n, guard.failed(), differs()))
        yield from C.drag_slider_to(d, n)
        d.check(f"{what}: and to the end again", hist().cursor == n and not differs(), (hist().cursor, differs()))

    C.mod("datarec").set_tracked(bpy.data.objects[name], True)
    guard.reset()
    seen[5] = shape()
    for k in (4, 5, 6):
        yield from C.real_stroke(d, k)
        seen[hist().cursor] = shape()
    n = len(hist().entries)
    d.check("three more strokes", n == 8 and sorted(seen) == [5, 6, 7, 8], (n, sorted(seen)))
    yield from walk("Sculpt Mode", n)
    ours = [k for km in bpy.context.window_manager.keyconfigs.addon.keymaps for k in km.keymap_items
            if k.idname.startswith("hindsight.step")]
    for k in ours:
        k.active = False
    try:
        yield from walk("Sculpt Mode, Blender's own Ctrl+Z", n)
    finally:
        for k in ours:
            k.active = True

    if not hasattr(rt, "begin_drag"):
        # #467: a drag held still at its end is no step on Blender's undo, with or without a locked step.
        # Object Mode shows it; what follows runs by itself on code that makes a whole drag one jump.
        print("[s_refused_jump] Object Mode part NOT RUN: #467 (no runtime.begin_drag)", flush=True)
        d.shot("refused_undo")
        return
    C.set_mode(d, "OBJECT")
    yield 0.8
    for keys in ("gz2", "rx45"):
        over()
        yield 0.1
        C.type_text(d, keys)
        d.key("RET")
        yield 1.2
        seen[hist().cursor] = shape()
    n = len(hist().entries)
    d.check("a move and a turn are steps", n == 10 and 10 in seen, (n, sorted(seen)))
    yield from walk("Object Mode", n)
    over()
    yield 0.1
    C.type_text(d, "gz1")
    d.key("RET")
    yield 1.2
    d.check("a change after it is one more step, nothing is cut", len(hist().entries) == n + 1 == hist().cursor,
            (len(hist().entries), hist().cursor, bpy.data.objects[name].select_get(), shape()[1]))
    d.shot("refused_undo")
