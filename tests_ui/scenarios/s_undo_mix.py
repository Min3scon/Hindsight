"""Found by hand in 5.1.2, default settings: edits, slider jumps, Ctrl+Z, a delete, more Ctrl+Z, all with
real input on a duplicated cube. Ctrl+Z said it "was reversed" and left the object in Edit Mode, and G X 3
right after a slider drag did nothing. Every Ctrl+Z must go one user action back and every Ctrl+Shift+Z one
forward, the slider follows, and Hindsight never writes the mesh back or says it did.
"""
import bpy

import common as C


def _state():
    ob = bpy.context.view_layer.objects.active
    if ob is None or not ob.name.startswith("Cube"):
        return None
    if ob.mode == "EDIT":
        ob.update_from_editmode()
    return (ob.name, ob.mode, len(ob.data.vertices), tuple(round(v, 2) for v in ob.location),
            round(ob.scale.x, 2), round(ob.rotation_euler.z, 2), round(sum(abs(v.co.z) for v in ob.data.vertices), 2))


def _pos(d):
    i = C.info(d) or {}
    return i.get("pos"), i.get("len")


def _keys(d, *keys):
    """Put the mouse in the middle of the viewport and press keys; a digit is typed as text."""
    reg = d.view3d()[2]
    d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height * 2 // 3)
    yield 0.15
    for k in keys:
        if k.isdigit():
            C.type_text(d, k)
        else:
            d.key(k)
        yield 0.15
    yield 0.9


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    yield from C.warm_up(d)
    rt = C.mod("runtime")
    said = []
    for name in ("flash_status", "_put_back_after_native_undo"):
        real = getattr(rt, name)
        setattr(rt, name, lambda *a, _r=real, _n=name, **k: (said.append((_n, str(a[0])[:120])), _r(*a, **k))[1])
    seen = []                                   # the states the user went through, as Blender's undo has them

    def note(what):
        seen.append((_state(), _pos(d)))
        d.log("DO", what, seen[-1], said)

    with d.override():
        bpy.ops.object.duplicate_move('EXEC_DEFAULT', True)      # True: on Blender's undo, as by hand
    yield 0.8
    note("duplicate")
    for what, keys in (("move", "G Y 4 RET"), ("scale", "S 2 RET"), ("rotate", "R Z 3 0 RET"), ("enter", "TAB"),
                       ("extrude", "E 2 RET"), ("leave", "TAB")):
        yield from _keys(d, *keys.split())
        note(what)
    yield from C.drag_slider_to(d, 0)
    yield 0.5
    note("slider to 0")
    d.check("the slider is at step 0", _pos(d)[0] == 0, _pos(d))
    # the drag that pressed the morph target button: a little left of the handle
    reg, lay = d.view3d()[2], C.slider_layout(d)
    y = (lay["bar"][1] + lay["bar"][3]) / 2
    x0 = lay["bar"][0] - lay["handle_r"] - 5 * lay["scale"]
    yield from d.drag(reg, [(x0 + t * 3, y) for t in range(5)], step_wait=0.03)
    yield 0.6
    d.shot("after_second_drag")
    d.log("DO", "second drag", _state(), _pos(d), "target", (C.info(d) or {}).get("morph_target"))
    before = _state()
    yield from _keys(d, "G", "X", "3", "RET")
    d.shot("after_g_x_3")
    note("g x 3")
    d.check("G X 3 after the slider drags moves the object", before[3][0] + 3 == _state()[3][0], (before, _state()))
    n = len(seen) - 1
    for lap in ("", "again "):
        for k in range(1, n + 1):
            yield from _undo(d, seen, n - k, f"{lap}Ctrl+Z {k}", False, said)
        for k in range(1, n + 1):
            yield from _undo(d, seen, k, f"{lap}Ctrl+Shift+Z {k}", True, said)
    yield from _keys(d, "DEL")
    d.check("deleted", _state() is None or _state()[0] != before[0], _state())
    for k in range(3):
        yield from _undo(d, seen, n - k, f"after the delete, Ctrl+Z {k + 1}", False, said)
    d.check("nothing was put back and no message came", not said, said)


def _undo(d, seen, want, label, redo, said):
    d.key("Z", ctrl=True, shift=redo)
    yield 0.9
    now = (_state(), _pos(d))
    d.log("REDO" if redo else "UNDO", label, now, said)
    d.check(f"{label}: one action", now[0] == seen[want][0], (now[0], seen[want][0]))
    d.check(f"{label}: the slider follows", now[1][0] == seen[want][1][0], (now[1], seen[want][1]))
