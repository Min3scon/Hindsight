"""The sidebar slider: a plain integer property bound to the active object's current step.

It needs no custom drawing, so it works even if the on-screen slider can't draw. Blender has no
per-object range for a property, so there is one property per number of steps: made from a timer (never
while drawing) the first time a history has that length, and kept until Hindsight is turned off. Making
one again would free the old one, and Blender crashes when an open popover, a drag or a field being
typed in still shows it.
"""
import contextlib
import bpy

from . import guard, log

PROP = "hindsight_step"     # for scripts: no range of its own, _set stops at the last step
_MADE = []                  # the names of the properties that exist
_SHOWN = [None, PROP]       # the history length at the last sync, and the property for it


_RT = []    # the runtime module, imported once: _get runs on every sidebar redraw


def _info():
    try:
        if not _RT:
            from . import runtime
            _RT.append(runtime)
        return _RT[0].scrub_info(bpy.context, True)
    except Exception:
        return None


def _get(self):
    info = _info()
    return int(info["pos"]) if info else 0


def _set(self, value):
    from . import runtime
    held = runtime.from_ui()
    info = _info()
    if not info or info.get("locked"):
        return
    v = max(0, min(int(value), int(info["len"])))
    if v == int(info["pos"]):
        return
    try:
        runtime.drag_goto(bpy.context, v, ("slider", runtime.obj_uid(bpy.context.object)), held)
    except Exception as exc:
        log.error_once(("sidebar_slider", str(exc)), f"sidebar slider could not move: {exc}", exc)


def _define(name, top):
    if name in _MADE:
        return
    setattr(bpy.types.WindowManager, name, bpy.props.IntProperty(
        name="Step", description="Drag to move through the history",
        min=0, max=top, soft_min=0, soft_max=top, get=_get, set=_set))
    _MADE.append(name)


def shown():
    """The name of the property to draw."""
    return _SHOWN[1]


def length():
    info = _info()
    return int(info["len"]) if info else 0


def sync():
    """Match the slider range to the current history length."""
    n = length()
    if n != _SHOWN[0]:
        top = max(1, n)
        name = f"{PROP}_{top}"
        _define(name, top)
        _SHOWN[:] = n, name
        guard._redraw()


def _timer():
    try:
        sync()
        if _RT:
            _RT[0].tell_refusal()
    except Exception as exc:
        log.error_once(("slider_prop", str(exc)), f"sidebar slider range error: {exc}", exc)
    return 0.2


def register():
    _define(PROP, 2 ** 31 - 1)
    _define(f"{PROP}_1", 1)
    _SHOWN[:] = 0, f"{PROP}_1"
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=0.2, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
    for name in _MADE:
        with contextlib.suppress(Exception):
            delattr(bpy.types.WindowManager, name)
    _MADE.clear()
    _SHOWN[:] = None, PROP
