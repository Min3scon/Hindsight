"""Storage tiering and caps. Pure Python + numpy, no bpy.

Histories are duck-typed: h.entries (list[Entry]), h.cursor (int), h.drop_oldest(n) -> int.
Recent entries stay raw (fast undo); older ones are packed (compressed) by a background
worker thread; caps drop the oldest entries. When the worker has nothing else to do it recompresses
packed steps with a stronger setting, checked byte for byte, a few at a time.
"""
from __future__ import annotations

import collections
import queue
import threading
import time
import weakref

from .codec import NONE, ZLIB_MAX, ZSTD_MAX
from .step import QUICK_FLAG, STEP_MAGIC, recompress, step_to_bytes

_STOP = object()
_STRONG = frozenset((ZSTD_MAX, ZLIB_MAX, NONE))   # codec.is_strong's codes
_NUDGE = object()      # wakes the worker to look at its idle work again


QUIET_S = 0.3         # pack only once no new step has arrived for this long (the main thread is
                      # busy right after a commit; packing then would compete with it for Python)
IDLE_S = 1.0          # recompress only after the packer has been idle this long
USER_IDLE_S = 5.0     # and nothing was recorded or jumped to for this long (note_activity): the
                      # strong setting costs 3 to 50 ms of one core per step, which belongs to the
                      # user while they sculpt or scrub (Blender's own sculpting uses every core)
DUTY = 0.25           # and then use at most this share of one core (sleep in between)
STRONG_MAX_BYTES = 8 << 20   # larger steps are left at the normal setting (too slow to redo)


def _can_gain(blob) -> bool:
    """False for a blob step.recompress() would leave as it is without trying (a format 3 step stored
    with the strong setting or uncompressed, not written quickly), told from its first bytes alone.
    Those are skipped without spending an idle turn on them (a file saved after recompression is
    otherwise read and checked again step by step, one per idle second, after every load).
    R047: read by index from the bytes (no memoryviews: it runs for every step after each load)."""
    n = len(blob)
    if n < 13:
        return True             # recompress decides (and reports the damage)
    if blob[:4] != STEP_MAGIC:
        return True             # formats 1 and 2 are re-packed in full; anything else is refused there
    hl = blob[8] | (blob[9] << 8)
    if n <= 10 + hl:
        return True
    return bool(blob[12] & QUICK_FLAG) or blob[10 + hl] not in _STRONG


class Packer:
    """Background thread that packs entries off the main thread.

    The worker only touches numpy + codec. The swap is atomic for readers:
    entry.blob is set first, then entry.step = None, so Entry.load() always finds one.
    Recompression replaces entry.blob with a smaller blob that decodes to the same bytes.
    threaded=False (Blender up to 5.0, #481): no Python thread and no recompression; the engine makes the blobs from
    submit on, pack_ready puts them in. No limit on what waits: that is only what the engine hasn't got to yet.
    """

    def __init__(self, recompress_idle: bool = True, threaded: bool = True):
        self._q = queue.SimpleQueue()
        self._cond = threading.Condition()
        self._jobs = collections.deque()     # threaded=False: (entry, step, job), oldest first
        self._pending = 0
        self._inflight = set()           # id(entry) queued and not yet processed
        self._stopped = False
        self.errors = 0
        self.last_error = None
        self.packed = 0
        self.recompressed = 0
        self._strong = collections.deque()   # weak refs to packed entries not yet recompressed
        self._recompress = recompress_idle and threaded
        self._wake = threading.Event()        # set on stop, ends a pause early
        self._last_submit = 0.0
        self._last_activity = float("-inf")   # note_activity: the user recorded or jumped
        self._hurry = 0                       # drains waiting: pack right away
        self._thread = threading.Thread(target=self._run, name="HindsightPacker", daemon=True) if threaded else None
        if threaded:
            self._thread.start()

    def queue_recompress(self, entries) -> None:
        """Offer packed entries (for example after loading a file) for idle-time recompression."""
        if not self._recompress:
            return
        had = bool(self._strong)
        strong, ref, can_gain = self._strong, weakref.ref, _can_gain
        for e in entries:
            b = e._bc[0]                # a Slice is read by index, not copied (#125)
            if b is not None and can_gain(b):
                strong.append(ref(e))
        if self._strong and not had and not self._stopped:
            self._q.put(_NUDGE)      # the worker may be waiting for new work only

    def note_activity(self) -> None:
        """The user is working (a step was recorded, a jump made): recompression waits until
        USER_IDLE_S has passed without another call. Packing new steps is not held back."""
        self._last_activity = time.monotonic()

    # main thread -----------------------------------------------------------
    def submit(self, entry, codec: str) -> None:
        if entry.step is None:
            return
        if self._stopped or (self._thread and not self._thread.is_alive()):
            entry.pack(codec)
            return
        with self._cond:
            if id(entry) in self._inflight:
                return
            self._inflight.add(id(entry))
            self._pending += 1
        self._last_submit = time.monotonic()
        if self._thread:
            self._q.put((entry, codec))
            return
        try:
            self._jobs.append((entry, entry.step, step_to_bytes(entry.step, codec, later=True)))
        except Exception as e:
            self._done(entry, e)

    def pack_ready(self, until: float = 0.0) -> None:
        """threaded=False: put in the blobs that are ready; before the time `until` wait for all, newest first (the
        engine works from the oldest on, and one it hasn't begun is made here)."""
        while self._jobs and ((wait := time.monotonic() < until) or self._jobs[0][2].done()):
            entry, step, job = self._jobs.pop() if wait else self._jobs.popleft()
            err = None
            try:
                self._put(entry, step, job.result())
            except Exception as e:
                err = e
            self._done(entry, err)

    def pending(self) -> int:
        with self._cond:
            return self._pending

    def drain(self, timeout: float | None = None) -> None:
        if self._thread is None:
            return self.pack_ready(time.monotonic() + (1e9 if timeout is None else timeout))
        with self._cond:
            self._hurry += 1
            try:
                self._cond.wait_for(lambda: self._pending == 0, timeout)
            finally:
                self._hurry -= 1

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self._wake.set()
        self._q.put(_STOP)
        if self._thread:
            self._thread.join(timeout=10.0)

    # worker thread ---------------------------------------------------------
    def _run(self) -> None:
        while True:
            try:
                item = self._q.get(timeout=self._idle_wait())
            except queue.Empty:
                if self._user_idle_for() >= USER_IDLE_S:
                    self._recompress_one()
                continue
            if item is _STOP:
                return
            if item is _NUDGE:
                continue
            entry, codec = item
            while not self._stopped and not self._hurry and time.monotonic() - self._last_submit < QUIET_S:
                time.sleep(0.05)
            err = None
            try:
                step = entry.step
                if step is not None:
                    self._put(entry, step, step_to_bytes(step, codec))
            except Exception as e:            # keep the worker alive; entry stays raw
                err = e
            self._done(entry, err)

    def _put(self, entry, step, blob) -> None:
        if entry.step is step:      # not replaced/packed meanwhile
            entry.blob = blob
            entry.step = None
            self.packed += 1
            if self._recompress:
                self._strong.append(weakref.ref(entry))

    def _done(self, entry, err) -> None:
        if err is not None:
            self.errors += 1
            self.last_error = repr(err)
        with self._cond:
            self._inflight.discard(id(entry))
            self._pending -= 1
            if self._pending == 0:
                self._cond.notify_all()

    def _user_idle_for(self) -> float:
        return time.monotonic() - self._last_activity

    def _idle_wait(self):
        """How long to wait for new work before recompressing (None: only new work wakes it)."""
        if not self._strong:
            return None
        return max(IDLE_S, USER_IDLE_S - self._user_idle_for())

    def _recompress_one(self) -> None:
        """Idle work: recompress one packed step (oldest first), then rest in proportion."""
        while self._strong and not self._stopped:
            entry = self._strong.popleft()()
            if entry is None:
                continue
            bc = entry._bc              # the bytes as held: a step read out of its step part copies them (#125)
            blob = entry.blob
            if blob is None or len(blob) > STRONG_MAX_BYTES or not _can_gain(blob):
                continue
            t = time.perf_counter()
            try:
                new = recompress(blob)
            except Exception as e:            # damaged or unexpected: leave the step as it is
                self.errors += 1
                self.last_error = repr(e)
                return
            if new is not None and entry._bc is bc:
                entry.blob = new
                self.recompressed += 1
            dt = time.perf_counter() - t
            if dt > 0:
                self._wake.wait(min(1.0, dt * (1.0 - DUTY) / DUTY))
            return


def enforce_tiers(histories: list, settings, packer: Packer | None = None) -> int:
    """Pack every entry older than the newest `settings.raw_steps` of each history. Returns by how
    many bytes (Entry.nbytes) the entries packed here got smaller (with a packer: 0, it packs later)."""
    raw = max(0, int(settings.raw_steps))
    codec = settings.compression
    saved = 0
    for h in histories:
        entries = h.entries
        n = len(entries) - raw
        for i in range(n):
            e = entries[i]
            if e.step is None:
                continue
            if packer is not None:
                packer.submit(e, codec)
            else:
                b = e.nbytes()
                e.pack(codec)
                saved += b - e.nbytes()
    return saved


def total_bytes(histories: list) -> int:
    return int(sum(e.nbytes() for h in histories for e in h.entries))


def enforce(histories: list, settings, packer: Packer | None = None, stats: dict | None = None) -> None:
    """Pack the old steps (enforce_tiers). Nothing is ever dropped (decision 3, #283): past the
    memory limit `stats["over_limit"]` is True and the caller warns. `stats["total"]` is the size
    in bytes after packing."""
    stats = {} if stats is None else stats
    total = total_bytes(histories) - enforce_tiers(histories, settings, packer)
    stats["total"] = total
    stats["over_limit"] = total > int(settings.memory_limit_mb) * (1 << 20)


def _sig(h) -> tuple:
    """Changes when a history's steps or cursor change (not when its steps are packed)."""
    e = h.entries
    return (id(h), id(e), len(e), int(h.cursor), id(e[0]) if e else 0, id(e[-1]) if e else 0)


def _packer_key(packer):
    """Changes whenever the packer has changed the size of a step."""
    return None if packer is None else (packer.packed, packer.recompressed, packer.errors)
