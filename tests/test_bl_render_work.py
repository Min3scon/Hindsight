"""What the person does while a render runs is recorded like at any other time: a step each, at once (#868).
Blender's render operator stays in the window's modal operators until the render has ended and the window gets its
next event; the timer took it for a drag still going on, so two moves became one step, and a file saved meanwhile
had the value without its step."""
import os
import sys
import types

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness as H

H.fresh()
from hindsight.bl import datarec, prefs, runtime  # noqa: E402

prefs.FORCE["record_scope"] = "EVERYTHING"


class _Over:
    """The object itself, with a few attributes of ours in front."""

    def __init__(self, real, **over):
        self.__dict__.update(over, _real=real)

    def __getattr__(self, name):
        return getattr(self._real, name)


def running(idname):
    """datarec sees one window in which this modal operator runs (the module has no window)."""
    win = types.SimpleNamespace(modal_operators=[types.SimpleNamespace(bl_idname=idname)])
    wm = _Over(bpy.context.window_manager, windows=[win])
    datarec.bpy = _Over(bpy, context=_Over(bpy.context, window_manager=wm))


clock = [1000.0]


def play():
    """Blender's timer, until a change has settled."""
    bpy.context.view_layer.update()
    for _ in range(3):
        clock[0] += 5.0
        runtime._tick_once()
        datarec.tick()


def moves(ob):
    hist = runtime.history_of(ob)
    before = len(hist.entries) if hist else 0
    out = []
    for x in (1.0, 2.0):
        ob.location.x += x
        play()
        hist = runtime.history_of(ob)
        out.append((len(hist.entries) if hist else 0) - before)
    return out


def test_a_move_during_a_render_is_a_step():
    ob = H.make_mesh(50)
    bpy.context.view_layer.objects.active = ob
    datarec.set_tracked(ob, True)
    now, datarec._now = datarec._now, lambda: clock[0]
    try:
        play()
        assert moves(ob) == [1, 2], "without a render"
        running("RENDER_OT_render")
        got = moves(ob)
        assert got == [1, 2], f"during a render: {got}"
        assert not datarec._operation_running(own=True), "a file saved during a render would miss its last step"
        running("TRANSFORM_OT_translate")
        got = moves(ob)
        assert got == [0, 0], f"during a drag: {got}"
    finally:
        datarec.bpy, datarec._now = bpy, now


H.run(test_a_move_during_a_render_is_a_step)
H.finish()
