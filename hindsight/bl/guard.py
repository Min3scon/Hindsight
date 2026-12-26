"""Feature guards.

Every handler, draw callback, timer and modal operator runs inside a guard. If it raises, the
traceback is logged once, that one feature is switched off, and everything else keeps working.
Sculpting, Blender's own undo and the existing history are never touched by a failure.
Recording itself (KEEP_ON) is never switched off: the error is said, and what failed is tried again.
The sidebar lists switched-off features; Run Self-check can switch them back on.
"""
import contextlib
import functools
import time

from . import log

# name -> label shown to the user
LABELS = {
    "registration": "Start-up",
    "recorder": "Recording",
    "undo_sync": "Blender undo sync",
    "slider": "On-screen slider",
    "overlay": "Viewport warnings",
    "header": "Header button",
    "movie": "Movie Mode playback",
    "movie_camera": "Movie Mode camera and lighting",
    "saving": "Saving history",
    "loading": "Loading history",
    "morph": "Morph History brush",
    "dupsep": "Duplicate and separate tracking",
    "datarec": "Recording other data (Record everything)",
    "adapter:rna": "Recording transforms, parenting, visibility and names",
    "adapter:object": "Recording collections, hiding and constraints",
    "adapter:scene": "Recording adding and deleting objects",
    "adapter:edit_steps": "Recording Edit Mode step by step",
    "adapter:object_mesh": "Recording mesh changes in Object Mode (Apply, Shade Smooth, Set Origin)",
}

# Features that are reported but never switched off (each call is independent, e.g. one file save).
SOFT = {"saving", "loading", "registration"}

# What records: one hard step never switches it off.
KEEP_ON = {"recorder", "undo_sync", "datarec", "dupsep", *(n for n in LABELS if n.startswith("adapter:"))}
RETRY_S = 5.0     # a part that fails is tried again at once, then after 0.1 s, 0.3 s ... and at last every RETRY_S seconds
FAILED = object()

GOES_ON_TEXT = "{} failed, so your last change may not be recorded. Recording goes on, and this is tried again"
LOST_TEXT = "{} failed, so your last change may not be recorded. Run Self-check in the Undo History tab"

_FAILED = {}      # name -> (time, short error text)
_TRIES = {}       # part of the recording -> (errors in a row, time of the last one, what failed)
_PARTS = set()    # names in _FAILED that a part put there
_ON_FAIL = {}     # name -> callable run once when the feature is switched off
_LAST_OK = {}     # name -> time of the last successful call (only for features that ask for it)


def on_fail(name, fn):
    _ON_FAIL[name] = fn


def ok(name):
    return name not in _FAILED or name in KEEP_ON


def attempt(part, fn, *args, since=0.0, what=None, name="recorder", **kwargs):
    """Run one part of the recording by itself: fn's result, or FAILED. After an error the other parts go on, and
    this one is tried again after a while, at once when something changed after the error (since: when)."""
    if not due(part, since):
        return FAILED
    was = _TRIES.get(part)
    try:
        out = fn(*args, **kwargs)
    except Exception as exc:
        again(part, exc, name, what)
        return FAILED
    if was is not None and _TRIES.get(part) is was and out is not FAILED:       # (it had no chance to try)
        healed(part)
    return out


def healed(*parts):
    """parts work again, or have nothing left to record: once none waits, nothing says that one failed."""
    for part in parts:
        _TRIES.pop(part, None)
    if _PARTS and not _TRIES:
        while _PARTS:
            _FAILED.pop(_PARTS.pop(), None)
        _redraw()


def due(part, since=0.0):
    """Is part to be tried now? Not while it waits after an error, unless something changed since."""
    n, last, _what = _TRIES.get(part, (0, 0.0, None))
    return not n or since > last or not 0 <= time.time() - last < min(0.05 * (2 ** n - 2), RETRY_S)


def again(part, exc, name, what=None):
    """part raised exc: say it, and note when it is tried again."""
    what = what or LABELS[name]
    _TRIES[part] = min(_TRIES.get(part, (0,))[0] + 1, 10), time.time(), what
    fail(name, exc, part if isinstance(part, str) else part[0], what)
    _PARTS.add(name)


def hurry():
    """Whatever waits after an error is tried at the next chance (before a jump). False: nothing does."""
    for part, (n, _t, what) in _TRIES.items():
        _TRIES[part] = n, 0.0, what
    return bool(_TRIES)


def waiting():
    """What failed at its last try, in words."""
    return sorted({what for _n, t, what in _TRIES.values() if t})


def failing():
    """{datablock, or None for a part of the recorder itself: what failed at its last try}: only what a person may
    have changed, no start of a recording."""
    return {None if isinstance(p, str) else p[1]: what for p, (_n, t, what) in _TRIES.items()
            if t and p[0] not in ("enter", "baseline", "images")}


def failed():
    """[(name, label, error text, time)] for every feature that failed."""
    return [(n, LABELS.get(n, n), e, t) for n, (t, e) in sorted(_FAILED.items())]


def mark_ok(name):
    _LAST_OK[name] = time.time()


def last_ok(name):
    return _LAST_OK.get(name)


def fail(name, exc, where="", what=None):
    text = f"{type(exc).__name__}: {exc}"
    label = what or LABELS.get(name, name)
    if where != "apply" and (name in ("recorder", "datarec") or name.startswith("adapter:") or where.startswith("could not record")):
        with contextlib.suppress(Exception):    # a change can be missing now: never without a word
            from . import runtime
            runtime.tell((GOES_ON_TEXT if name in KEEP_ON else LOST_TEXT).format(label))
    log.error_once((name, where, text), f"{label} failed{(' in ' + where) if where else ''}: {text}", exc)
    if where == "apply":        # a jump that can't put a value back: recording goes on
        return
    if name in SOFT or name in KEEP_ON:
        new = name not in _FAILED
        _FAILED[name] = (time.time(), text)
        if new:
            _redraw()
        return
    if name in _FAILED:
        return
    _FAILED[name] = (time.time(), text)
    log.warn(f"{label} is switched off for this session. Run Self-check in the Undo History tab to retry.")
    cb = _ON_FAIL.get(name)
    if cb is not None:
        try:
            cb()
        except Exception as e2:  # the cleanup itself must never raise
            log.error_once((name, "on_fail"), f"cleanup after {label} failure failed: {e2}", e2)
    _redraw()


def reset(name=None):
    """Switch failed features back on (all of them, or one)."""
    names = list(_FAILED) if name is None else [name]
    for n in names:
        _FAILED.pop(n, None)
    _TRIES.clear()
    log.forget()
    _redraw()
    return names


def guarded(name, default=None, where=None):
    """Decorator: run fn only while the feature is on; on an exception switch the feature off."""
    def deco(fn):
        w = where or fn.__name__

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if name not in SOFT and not ok(name):
                return default
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                fail(name, exc, w)
                return default
        wrapper.__wrapped__ = fn
        return wrapper
    return deco


def _redraw():
    with contextlib.suppress(Exception):
        import bpy
        wm = bpy.context.window_manager
        if wm is None:
            return
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type in ("VIEW_3D", "PREFERENCES"):
                    area.tag_redraw()
