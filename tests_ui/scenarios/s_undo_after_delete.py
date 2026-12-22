"""Found by hand in 5.1.2, default settings: move an object, extrude in Edit Mode, leave it, delete the
object, Ctrl+Z twice. The status bar said Blender's undo had been reversed. Ctrl+Z must simply go back,
one user action at a time, and Ctrl+Shift+Z forward again, with nothing reversed and no message.
"""
import bpy

import common as C


def _state():
    ob = bpy.data.objects.get("Cube")
    if ob is None:
        return None
    if ob.mode == "EDIT":
        ob.update_from_editmode()
    return (ob.mode, len(ob.data.vertices), round(ob.location.x, 3),
            round(sum(abs(v.co.z) for v in ob.data.vertices), 3))


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    d.check("Global Undo is on (the default)", bpy.context.preferences.edit.use_global_undo)
    win, area, reg, ui, space = d.view3d()
    yield from C.warm_up(d)
    x, y = reg.x + reg.width // 2, reg.y + reg.height * 2 // 3
    rt = C.mod("runtime")
    said = []
    for name in ("_note", "_put_back_after_native_undo"):
        if hasattr(rt, name):
            real = getattr(rt, name)
            setattr(rt, name, lambda *a, _r=real, _n=name, **k: (said.append((_n, [str(x)[:90] for x in a[-1:]])),
                                                                 _r(*a, **k))[1])
    seen = [_state()]
    for what, keys in (("move", ("G", "drag", "RET")), ("enter", ("TAB",)), ("extrude", ("E", "drag", "RET")),
                       ("leave", ("TAB",)), ("delete", ("DEL",))):
        for k in keys:
            if k == "drag":
                for n in range(1, 5):
                    d.ev("MOUSEMOVE", x=x + n * 12, y=y + n * 12)
                    yield 0.05
            else:
                d.key(k)
            yield 0.15
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.8
        seen.append(_state())
        d.log("DO", what, seen[-1], C.info(d))
    d.shot("deleted")
    d.check("moved, extruded, deleted: six different states", len(set(seen)) == 6 and seen[-1] is None, seen)
    for n in range(1, 6):
        d.key("Z", ctrl=True)
        yield 1.0
        d.log("UNDO", n, _state(), C.info(d), said)
        d.shot(f"undo{n}")
        d.check(f"Ctrl+Z {n}: one action back", _state() == seen[-1 - n], (_state(), seen[-1 - n]))
        d.check(f"Ctrl+Z {n}: nothing reversed, no message", not said, said)
    for n in range(1, 6):
        d.key("Z", ctrl=True, shift=True)
        yield 1.0
        d.log("REDO", n, _state(), C.info(d), said)
        d.check(f"Ctrl+Shift+Z {n}: one action forward", _state() == seen[n], (_state(), seen[n]))
