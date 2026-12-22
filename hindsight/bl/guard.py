"""Feature guards.

Every handler, draw callback, timer and modal operator runs inside a guard. If it raises, the
traceback is logged once, that one feature is switched off, and everything else keeps working.
What records (KEEP and the adapters) is never switched off (#489): the object or kind of data that raised
is left out, tried again after 1, 2, 4 ... changes (at most RETRY_MAX_S apart), and recorded when it works.
Sculpting, Blender's own undo and the existing history are never touched by a failure.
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
    "journal": "Protecting new steps against a crash",
    "adapter:rna": "Recording transforms, parenting, visibility and names",
    "adapter:object": "Recording collections, hiding and constraints",
    "adapter:scene": "Recording adding and deleting objects",
    "adapter:edit_steps": "Recording Edit Mode step by step",
    "adapter:object_mesh": "Recording mesh changes in Object Mode (Apply, Shade Smooth, Set Origin)",
}

# Features that are reported but never switched off (each call is independent, e.g. one file save).
SOFT = {"saving", "loading", "registration"}

# What records: never switched off (#489), like every "adapter:..." (see keeps)
KEEP = {"recorder", "undo_sync", "dupsep", "datarec", "journal"}
RETRY_MAX_S = 5.0
_RETRY = {}       # (name, key) -> [changes to wait for, changes since the last try, time of the last try]
# what the person reads; the adapters' labels already say it
_MISSED = {"recorder": "strokes and mesh changes", "undo_sync": "Blender's own undo",
           "dupsep": "duplicated and separated objects", "datarec": "changes to objects and scenes"}

_FAILED = {}      # name -> (time, short error text)
_ON_FAIL = {}     # name -> callable run once when the feature is switched off
_LAST_OK = {}     # name -> time of the last successful call (only for features that ask for it)


def on_fail(name, fn):
    _ON_FAIL[name] = fn


def ok(name):
    return name not in _FAILED


def keeps(name):
    return name in KEEP or name.startswith("adapter:")


def due(name, key=None):
    """May what failed be tried again now? Every call counts as one change. True when nothing failed."""
    r = _RETRY.get((name, key)) if name in _FAILED else None
    if r is None:
        return True
    r[1] += 1
    return r[1] >= r[0] or time.monotonic() - r[2] >= RETRY_MAX_S


def ready(key):
    """due() for everything that failed with this key."""
    names = [n for n in _FAILED if (n, key) in _RETRY]
    return not names or any([due(n, key) for n in names])


def waiting(name, key):
    return (name, key) in _RETRY


def worked(name, key=None):
    """It works (again): the message goes when nothing else of this feature still fails."""
    if _RETRY.pop((name, key), None) is not None and not any(n == name for n, _ in _RETRY):
        _FAILED.pop(name, None)
        _redraw()


def drop(key):
    """The object with this key is gone: nothing of it waits any more."""
    for n in list(_FAILED):
        worked(n, key)


def new_file():
    for n in [n for n in _FAILED if keeps(n)]:
        del _FAILED[n]
    _RETRY.clear()


def notice():
    """What isn't recorded or protected right now, in plain words, or ""."""
    what = [_MISSED.get(n) or LABELS.get(n, n).replace("Recording ", "", 1)
            for n in sorted(_FAILED) if keeps(n) and n != "journal"]
    out = [f"Not recorded right now: {', '.join(what)}. Hindsight keeps trying."] if what else []
    if "journal" in _FAILED:
        lost = sorted(k for n, k in _RETRY if n == "journal" and k != "write")
        more = f" and {len(lost) - 3} more" if len(lost) > 3 else ""
        steps = "The newest steps" if waiting("journal", "write") or not lost else \
            f"The newest steps of {', '.join(lost[:3])}{more}"
        out.append(f"{steps} aren't protected against a crash: save the file now.")
    return " ".join(out)


def failed():
    """[(name, label, error text, time)] for every feature that failed."""
    return [(n, LABELS.get(n, n), e, t) for n, (t, e) in sorted(_FAILED.items())]


def mark_ok(name):
    _LAST_OK[name] = time.time()


def last_ok(name):
    return _LAST_OK.get(name)


def fail(name, exc, where="", key=None):
    text = f"{type(exc).__name__}: {exc}"
    label = LABELS.get(name, name)
    kept = keeps(name)
    log.error_once((name, where, type(exc).__name__ if kept else text), f"{label} failed{(' in ' + where) if where else ''}: {text}", exc)
    if name in SOFT:
        _FAILED[name] = (time.time(), text)
        return
    if kept:
        wait = min(_RETRY.get((name, key), (0.5,))[0] * 2, 1 << 20)
        _RETRY[(name, key)] = [wait, 0, time.monotonic()]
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
        for k in [k for k in _RETRY if k[0] == n]:
            del _RETRY[k]
    log.forget()
    _redraw()
    return names


def run(name, fn, *args):
    """One part of a guarded function, so that its error doesn't stop the parts after it."""
    return guarded(name)(fn)(*args)


def guarded(name, default=None, where=None, again=None):
    """Decorator: run fn only while the feature is on; on an exception switch the feature off. What
    records is tried again instead (see due); again() then marks what was missed."""
    def deco(fn):
        w = where or fn.__name__

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if name in _FAILED and name not in SOFT and not (keeps(name) and due(name, w)):
                return default
            try:
                out = fn(*args, **kwargs)
                if (name, w) in _RETRY:
                    if again is not None:
                        again()
                    worked(name, w)
                return out
            except Exception as exc:
                fail(name, exc, w, w if keeps(name) else None)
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
