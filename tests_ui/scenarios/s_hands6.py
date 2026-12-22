"""Careless sculptor: every spot of the Undo History tab clicked twice fast, then Escape."""
import bpy

import common as C
import hands as H


def sweep(d):
    yield from C.show_sidebar_tab(d)
    d.shot("panel")
    n = C.info(d)["len"]
    ui = d.view3d()[3]
    seen = []
    for y in range(ui.y + ui.height - 12, ui.y + 10, -14):
        for fx in (0.12, 0.5, 0.85):
            x = int(ui.x + (ui.width - 22) * fx)
            before = (C.info(d) or {}).get("pos"), (C.info(d) or {}).get("len"), bpy.context.object.mode
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.02
            for _ in range(2):
                d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
                d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
                yield 0.03
            yield 0.12
            for _ in range(2):
                d.key("ESC")
            yield 0.05
            ob = bpy.context.object
            after = (C.info(d) or {}).get("pos"), (C.info(d) or {}).get("len"), ob and ob.mode
            if after != before:
                seen.append((ui.y + ui.height - y, fx, before, after))
                d.log("click", seen[-1])
    d.note("clicks that changed the history", str(seen)[:1500])
    d.check("no double click emptied the history", (C.info(d) or {}).get("len", 0) > 0, (n, C.info(d)))
    if bpy.context.object.mode != "SCULPT":
        C.set_mode(d, "SCULPT")
    yield from C.real_stroke(d, 1)
    yield from H.walk(d, "after the sweep")


def run(d):
    yield from H.start(d)
    yield from H.part(d, "double clicks", sweep(d))
