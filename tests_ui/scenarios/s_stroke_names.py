"""#594, #1030: strokes made with the mouse in a real window are named after themselves, not after the action before them."""
import bpy

import common as C


def _names(ob):
    h = C.mod("runtime").history_of(ob)
    return [e.meta["label"] for e in h.entries] if h else []


def _op(d, op, **kw):
    with d.override():
        op("EXEC_DEFAULT", True, **kw)       # True: Blender lists it, as when a person runs it


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    ob = C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    _op(d, bpy.ops.transform.rotate, value=0.3)
    yield 0.6

    def strokes(what, want, n=2):
        old = len(_names(ob))
        for k in range(n):
            yield from C.real_stroke(d, k)
        d.note(what, [o.bl_label for o in bpy.context.window_manager.operators])
        d.check(f"{what}: {n} strokes named {want}", _names(ob)[old:] == [want] * n, _names(ob))

    _op(d, bpy.ops.object.mode_set, mode="SCULPT")
    yield 0.6
    yield from strokes("after entering Sculpt Mode", "Sculpt")
    _op(d, bpy.ops.object.voxel_remesh)
    yield 0.8
    d.check("the remesh keeps its name", _names(ob)[-1] == "Voxel Remesh", _names(ob))
    yield from strokes("after a remesh", "Sculpt")
    for mode, want in (("WEIGHT_PAINT", "Weight Paint"), ("VERTEX_PAINT", "Vertex Paint"), ("SCULPT", "Sculpt")):
        _op(d, bpy.ops.object.mode_set, mode=mode)
        yield 0.6
        yield from strokes(f"after entering {mode}", want, 1)
