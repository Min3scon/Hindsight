"""All of it or nothing: one frame around everything a jump writes. Before a writer changes something it says how that
goes back (keep). If anything in the frame fails, the ways back run, newest first, and the error goes on to whoever
opened the frame."""
from __future__ import annotations

import contextlib
import time

from . import log

_BACK = None            # the open frame's ways back: [(uid of the object or None, function)]
_SEEN: set = set()      # what the open frame keeps already (first)
_SAID: list = []        # messages that wait for the end of the frame (say)


class NotPutBack(RuntimeError):
    """The way back failed too: these objects are neither old nor new, and nothing more was written to them."""

    def __init__(self, uids):
        super().__init__(f"could not be put back: {sorted(map(str, uids))}")
        self.uids = set(uids)


class Drag:
    """The frame of a drag goes on from event to event as long as nothing else happens in between (mark, and at most a
    second): what one event kept isn't read again by the next. If an event fails, all of it is as before the drag."""

    def __init__(self):
        self.drop()

    def drop(self) -> None:
        self.back, self.seen, self.mark, self.t = [], set(), None, 0.0

    def goes_on(self, mark) -> bool:
        return self.mark is not None and self.mark == mark and time.monotonic() - self.t < 1.0


def keep(uid, back) -> None:
    """back() undoes the change the caller is about to make. Without an open frame nothing is kept."""
    if _BACK is not None:
        _BACK.append((uid, back))


def first(key) -> bool:
    """True once per frame and key: what goes back to the start of the jump is kept (and read) only once."""
    if _BACK is None or key in _SEEN:
        return False
    _SEEN.add(key)
    return True


def running() -> bool:
    return _BACK is not None


def seen(key) -> bool:
    return _BACK is not None and key in _SEEN


def say(text: str) -> bool:
    """In a frame: text waits for its end, so that a jump that fails is told in one message (said). False: say it now."""
    if _BACK is None:
        return False
    _SAID.append(text)
    return True


def said() -> list:
    out = list(_SAID)
    _SAID.clear()
    return out


@contextlib.contextmanager
def frame(start=None, drag=None, mark=None):
    """A frame inside another one is part of it. start() keeps what the whole frame may change. With drag, this frame
    goes on with that of the event before, if it may (Drag)."""
    global _BACK, _SEEN
    if _BACK is not None:
        yield
        return
    # shortcut: the old meshes stay in memory until the jump ends, put them on disk when a jump over many big ones
    # runs out of it (until then: MemoryError, and the jump goes back)
    goes_on = drag is not None and drag.goes_on(mark)
    _BACK, _SEEN = (drag.back, drag.seen) if goes_on else ([], set())
    mine, seen_now = _BACK, _SEEN
    _SAID.clear()
    try:
        if start is not None and not goes_on:
            start()
        yield
    except BaseException as e:
        _BACK = None        # the ways back use the same writers: those keep nothing now
        if drag is not None:
            drag.drop()
        bad = set()
        for uid, back in reversed(mine):
            if uid is not None and uid in bad:
                continue
            try:
                back()
            except Exception as e2:
                bad.add(uid)
                log.error_once(("way back", str(e2)), f"could not put everything back after a failed jump: {e2}", e2)
        if bad:
            raise NotPutBack(bad) from e
        raise
    else:
        _BACK = None
        if drag is not None:
            drag.back, drag.seen, drag.mark, drag.t = mine, seen_now, mark, time.monotonic()
        for text in said():
            log.warn(text)
    finally:
        _BACK = None
