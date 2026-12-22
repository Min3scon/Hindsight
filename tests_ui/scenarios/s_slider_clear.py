"""Found by hand in 5.1.2: Blender's "Adjust Last Operation" box covered the left half of the slider after
any edit, and at step 0 a drag on the handle pressed the morph target button beside it.

In a wide and a narrow (about 540 px) viewport, with the side panels open and closed and the box folded and
unfolded, no part of the slider may be under the box, and a drag that starts on the handle's left edge at
step 0 must move the history and leave the morph target alone.
"""
import bpy

import common as C


def _box(area):
    r = next((r for r in area.regions if r.type == "HUD"), None)
    return r if r is not None and r.width > 1 and r.height > 1 else None


def _under(d):
    """(box rect or None, slider rect) in window pixels."""
    win, area, reg, ui, space = d.view3d()
    lay = C.slider_layout(d)
    x0, x1 = lay["extent"]
    r = lay["handle_r"]
    cy = (lay["bar"][1] + lay["bar"][3]) / 2
    b = _box(area)
    return (b and (b.x, b.y, b.x + b.width, b.y + b.height)), (reg.x + x0, reg.y + cy - r, reg.x + x1, reg.y + cy + r)


def _move(d):
    """Move the object with real input: G, the mouse, Enter."""
    win, area, reg, ui, space = d.view3d()
    x, y = reg.x + reg.width * 3 // 10, reg.y + reg.height // 2      # clear of the side panels, also at 540 px
    d.ev("MOUSEMOVE", x=x, y=y)
    yield 0.1
    d.key("G")
    yield 0.1
    for k in range(1, 5):
        d.ev("MOUSEMOVE", x=x + k * 10, y=y)
        yield 0.05
    d.key("RET")
    yield 0.8


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    d.ev("MOUSEMOVE", x=600, y=500)
    yield from C.warm_up(d)
    yield from _move(d)
    d.check("moving the object is a step", (C.info(d) or {}).get("len", 0) >= 1, C.info(d))
    for size in ("wide", "narrow"):
        if size == "narrow":
            win, area, *_ = d.view3d()
            with d.override():
                bpy.ops.screen.area_split(direction="VERTICAL", factor=1 - 540 / area.width)
            others = [a for a in win.screen.areas if a.type == "VIEW_3D"]
            keep = min(others, key=lambda a: abs(a.width - 540))
            for a in others:
                if a != keep:
                    a.type = "TEXT_EDITOR"
            yield 0.6
        for panels in (False, True):
            space = d.view3d()[4]
            space.show_region_toolbar = space.show_region_ui = panels
            yield 0.6
            label = f"{size}, panels {'open' if panels else 'closed'}"
            yield from _move(d)
            for fold in ("as left", "toggled"):
                area = d.view3d()[1]
                b = _box(area)
                if fold == "toggled" and b is not None:
                    yield from d.click(b, 14, b.height - 12)
                    yield 0.6
                box, bar = _under(d)
                d.shot(f"{label}_{fold}".replace(", ", "_").replace(" ", "_"))
                d.log("LAY", label, fold, box, bar, d.view3d()[2].width)
                d.check(f"{label}, box {fold}: the box is on screen", box is not None, box)
                d.check(f"{label}, box {fold}: the slider is clear of it", box is None or bar[0] >= box[2]
                        or bar[2] <= box[0] or bar[1] >= box[3] or bar[3] <= box[1], (box, bar))
            # step 0: the box may still be there, and the handle is beside the morph target button
            yield from C.drag_slider_to(d, 0)
            yield 0.4
            box, bar = _under(d)
            d.shot(f"{label}_step0".replace(", ", "_").replace(" ", "_"))
            d.check(f"{label}, step 0: the slider is clear of the box", box is None or bar[0] >= box[2]
                    or bar[2] <= box[0] or bar[1] >= box[3] or bar[3] <= box[1], (box, bar))
            reg, lay, i = d.view3d()[2], C.slider_layout(d), C.info(d)
            d.check(f"{label}: at step 0", i["pos"] == 0, i)
            y = (lay["bar"][1] + lay["bar"][3]) / 2
            x0 = lay["bar"][0] - lay["handle_r"] - 5 * lay["scale"]     # a little left of the handle
            x1 = lay["bar"][2]
            yield from d.drag(reg, [(x0 + (x1 - x0) * t / 10, y) for t in range(11)], step_wait=0.03)
            yield 0.5
            i = C.info(d)
            d.check(f"{label}: a drag from the handle at step 0 drags", i["pos"] == i["len"], i)
            d.check(f"{label}: ... and sets no morph target", i.get("morph_target") is None, i)
