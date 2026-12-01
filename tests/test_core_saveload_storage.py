import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Save, load and background storage work (pure Python, no bpy): the embedded bytes, the crash journal on a full or failing disk, and the packer's idle recompression (what it
skips, and that it waits while the user works)."""
import errno
import shutil
import tempfile
import time
import tracemalloc

import numpy as np

from hindsight.core import delta, journal as J, persist, step as stepmod, store
from hindsight.core.native import ENGINE as _N
from tests.reference import journal as RJ
from tests.reference import format4_writer  # noqa: E402  (24.6: the format 4 writer left hindsight/)
from hindsight.core.types import DELTA, POSITION_KEY, Entry, Step


# ---------------------------------------------------------------------------- embedded bytes
def test_embedded_bytes_are_the_parts_joined():
    rng = np.random.default_rng(3)
    cases = [[], [b""], [b"a"], [b"ab", b"", b"c", b"defg"], [bytearray(b"xyz12"), memoryview(b"hello world")]]
    for _ in range(50):
        cases.append([rng.bytes(int(rng.choice([0, 1, 2, 3, 100, 9001]))) for _ in range(int(rng.integers(0, 12)))])
    for parts in cases:
        got = persist.parts_to_bytes(parts)
        assert type(got) is bytes and got == b"".join(bytes(p) for p in parts), [len(p) for p in parts]


def test_embedded_bytes_of_a_registry_read_back():
    from hindsight.core.history import History
    from hindsight.core.registry import Registry
    reg = Registry()
    h = History("H", ["obj"])
    for i in range(30):
        h.push(_step(i + 1, 50 + i))
    reg.histories = {"H": h}
    reg.by_object = {"obj": "H"}
    data = persist.parts_to_bytes(format4_writer.registry_parts(reg))
    assert data == format4_writer.registry_to_bytes(reg)
    back = persist.registry_from_bytes(data)
    got = back.histories["H"].entries
    assert len(got) == 30 and all(stepmod.same_step(a.load(), b.load())
                                   for a, b in zip(got, h.entries))


def test_embedded_bytes_peak_memory():
    """The stored bytes are built once at their final size: the peak is the history's size once (base64
    text, before R061, peaked at twice its encoded size, which is 4/3 of the history)."""
    rng = np.random.default_rng(5)
    parts = [rng.bytes(9000) for _ in range(1500)]          # 13.5 MB, like a 1,500-step history
    total = sum(map(len, parts))
    tracemalloc.start()
    s = persist.parts_to_bytes(parts)
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(s) == total
    assert peak < total + (1 << 20), (peak, total)


# ---------------------------------------------------------------------------- journal
def _tmp():
    return tempfile.mkdtemp(prefix="hs_saveload_")


class _FailingFile:
    """Passes writes through until `fail_after` bytes, then writes part of the next one and fails
    like a full disk."""

    def __init__(self, fh, fail_after):
        self._fh = fh
        self.left = fail_after

    def write(self, b):
        b = bytes(b)
        if len(b) > self.left:
            self._fh.write(b[:self.left // 2])
            self._fh.flush()
            self.left = 0
            raise OSError(errno.ENOSPC, "No space left on device")
        self.left -= len(b)
        return self._fh.write(b)

    def __getattr__(self, name):
        return getattr(self._fh, name)


class _Buffered:
    """Takes writes into a buffer; its flush writes 7 bytes of it and fails like a full disk, and so does its close."""

    def __init__(self, fh):
        self._fh = fh
        self.buf = b""

    def write(self, b):
        self.buf += bytes(b)
        return len(b)

    def flush(self):
        self._fh.write(self.buf[:7])
        self._fh.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    def close(self):
        self._fh.close()
        raise OSError(errno.ENOSPC, "No space left on device")

    def __getattr__(self, name):
        return getattr(self._fh, name)


class _Ref:
    """The reference (tests/reference/journal.py) and its faults as before: os.fsync patched, j._fh swapped."""
    J = RJ

    def __init__(self):
        self.calls = 0
        self.real = os.fsync

    def fail_fsync(self, j, code):
        def broken(fd):
            self.calls += 1
            raise OSError(code, os.strerror(code))
        os.fsync = broken

    def fsync_calls(self):
        n, self.calls = self.calls, 0
        return n

    def fail_write(self, j):          # part of the next write reaches the disk, then the disk is full
        j._fh = _FailingFile(j._fh, 10)

    def fail_flush(self, j):          # the flush writes part of what is buffered, then fails, and so does the close
        j._fh = _Buffered(j._fh)

    def done(self):
        os.fsync = self.real


class _Engine:
    """The engine (journal.py's Journal) and the same faults through its test-only fault hook (owner point 2,
    dev/RUST_PLAN.md): the next fsync, write or flush fails with the errno, a write or flush after writing part
    of its bytes."""
    J = J

    def __init__(self):
        _N.journal_fault(None)
        _N.journal_calls()

    def fail_fsync(self, j, code):
        _N.journal_fault("fsync", 1, code)

    def fsync_calls(self):
        return _N.journal_calls()["fsync"]

    def fail_write(self, j):
        _N.journal_fault("write", 1, errno.ENOSPC, True)

    def fail_flush(self, j):
        _N.journal_fault("flush", 1, errno.ENOSPC, True)

    def done(self):
        _N.journal_fault(None)


def test_journal_fsync_failure_is_reported():
    for side in (_Ref(), _Engine()):
        d = _tmp()
        try:
            j = side.J.Journal(os.path.join(d, "j.hsj"))
            j.append("SAVE", {"blend": "a"})
            side.fail_fsync(j, errno.EIO)
            j.flush(fsync=False)                  # a stroke's flush never asks the disk
            assert not side.fsync_calls(), type(side).__name__
            try:
                j.flush(fsync=True)
            except OSError as e:
                assert e.errno == errno.EIO, (type(side).__name__, e)
            else:
                raise AssertionError(f"{type(side).__name__}: a failed fsync was reported as durable")
            side.fail_fsync(j, errno.EINVAL)      # a file system with nothing to sync is not a failure
            j.flush(fsync=True)
            assert side.fsync_calls() == 2, type(side).__name__
            side.done()
            j.close()
            assert [r[0] for r in side.J.Journal(os.path.join(d, "j.hsj")).read()] == ["SAVE"]
        finally:
            side.done()
            shutil.rmtree(d, ignore_errors=True)


def test_journal_full_disk_keeps_records_before_and_after():
    """A record cut off by a full disk must not hide the records written after it (the reader stops
    at the first broken record); the records before it stay."""
    for side in (_Ref(), _Engine()):
        d = _tmp()
        try:
            path = os.path.join(d, "j.hsj")
            j = side.J.Journal(path)
            j.append("SAVE", {"blend": "a"})
            j.append("CURSOR", {"hist": "h", "cursor": 1})
            j.flush(fsync=False)
            side.fail_write(j)
            try:
                j.append("STEP", {"hist": "h", "at": 1}, b"x" * 5000)
                j.flush(fsync=False)
            except OSError as e:
                assert e.errno == errno.ENOSPC, (type(side).__name__, e)
            else:
                raise AssertionError(f"{type(side).__name__}: the full disk was not reported")
            j.append("CURSOR", {"hist": "h", "cursor": 2})      # space again
            j.flush(fsync=False)
            assert [r[0] for r in j.read()] == ["SAVE", "CURSOR", "CURSOR"], type(side).__name__
            j.close()
            recs = side.J.Journal(path).read()
            assert [(r[0], r[1].get("cursor")) for r in recs] == [("SAVE", None), ("CURSOR", 1), ("CURSOR", 2)]
        finally:
            side.done()
            shutil.rmtree(d, ignore_errors=True)


def test_journal_full_disk_keeps_records_still_buffered():
    """A full disk hit while an earlier record is still buffered (appended, not flushed): that record is written
    out whole and stays, the broken one is cut back, and the records after it are read (#152 review: the hook's
    short write once reported no bytes written, so the cut back wrote the buffer a second time over the first)."""
    for side in (_Ref(), _Engine()):
        d = _tmp()
        try:
            path = os.path.join(d, "j.hsj")
            j = side.J.Journal(path)
            j.append("SAVE", {"blend": "a"})
            j.flush(fsync=False)
            j.append("CURSOR", {"hist": "h", "cursor": 1})       # buffered
            side.fail_write(j)
            try:
                j.append("STEP", {"hist": "h", "at": 1}, b"x" * 20000)   # past the buffer: written at once
                j.flush(fsync=False)
            except OSError as e:
                assert e.errno == errno.ENOSPC, (type(side).__name__, e)
            else:
                raise AssertionError(f"{type(side).__name__}: the full disk was not reported")
            j.append("CURSOR", {"hist": "h", "cursor": 2})
            j.flush(fsync=False)
            assert [r[0] for r in j.read()] == ["SAVE", "CURSOR", "CURSOR"], type(side).__name__
            j.close()
            recs = side.J.Journal(path).read()
            assert [(r[0], r[1].get("cursor")) for r in recs] == [("SAVE", None), ("CURSOR", 1), ("CURSOR", 2)], \
                (type(side).__name__, recs)
        finally:
            side.done()
            shutil.rmtree(d, ignore_errors=True)


def test_journal_failed_flush_is_reported_and_cut_back():
    for side in (_Ref(), _Engine()):
        d = _tmp()
        try:
            path = os.path.join(d, "j.hsj")
            j = side.J.Journal(path)
            j.append("SAVE", {"blend": "a"})
            j.flush(fsync=False)
            side.fail_flush(j)
            j.append("CURSOR", {"hist": "h", "cursor": 5})
            try:
                j.flush(fsync=False)
            except OSError as e:
                assert e.errno == errno.ENOSPC, (type(side).__name__, e)
            else:
                raise AssertionError(f"{type(side).__name__}: a failed flush was not reported")
            j.append("CURSOR", {"hist": "h", "cursor": 6})
            j.flush(fsync=True)
            j.close()
            recs = side.J.Journal(path).read()
            assert [(r[0], r[1].get("cursor")) for r in recs] == [("SAVE", None), ("CURSOR", 6)], recs
        finally:
            side.done()
            shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------- packer
def _step(seq, n=3000):
    """A stroke on a 20,000-vertex mesh moving n vertices a little (a real diff, as recorded)."""
    rng = np.random.default_rng(seq)
    old = rng.normal(0, 1, 60000).astype(np.float32)
    new = old.copy()
    s = int(rng.integers(0, 20000 - n))
    new.reshape(-1, 3)[s:s + n] += np.cumsum(rng.normal(0, 1e-4, (n, 3)), 0).astype(np.float32)
    return Step(seq, "Draw", "SCULPT", "obj", float(seq), DELTA, [delta.diff(POSITION_KEY, old, new)])


def test_can_gain_matches_recompress():
    """_can_gain says False only where step.recompress returns None without trying."""
    s = _step(1)
    normal = stepmod.step_to_bytes(s)
    quick = stepmod.step_to_bytes(s, "auto", 0)
    strong = stepmod.recompress(normal)
    assert strong is not None
    blobs = {"normal": normal, "quick": quick, "strong": strong,
             "quick_strong": stepmod.recompress(quick), "none": stepmod.step_to_bytes(s, "none"),
             "zlib": stepmod.step_to_bytes(s, "zlib")}
    for name, b in blobs.items():
        if b is None:
            continue
        if not store._can_gain(b):
            assert stepmod.recompress(b) is None, name
    assert store._can_gain(normal) and store._can_gain(quick) and not store._can_gain(strong)
    assert store._can_gain(b"HSS1" + bytes(20))        # formats 1 and 2: re-packed in full
    assert store._can_gain(b"")


def _can_gain_r046(blob) -> bool:
    """_can_gain as it was before R047 (memoryviews), the reference for the check below."""
    from hindsight.core.codec import is_strong
    mv = memoryview(blob)
    if len(mv) < 13:
        return True
    if mv[:4] != stepmod.STEP_MAGIC:
        return True
    hl = mv[8] | (mv[9] << 8)
    if len(mv) <= 10 + hl:
        return True
    quick = bool(mv[12] & stepmod.QUICK_FLAG)
    return quick or not is_strong(mv[10 + hl:])


def test_can_gain_same_answer_as_before_r047():
    """R047 reads the bytes by index: the same answer as the memoryview version for real steps of every
    codec and setting, cut short at every length, with the header length and flags changed, and for
    random bytes; for bytes, bytearray and memoryview alike."""
    rng = np.random.default_rng(47)
    s = _step(7, 400)
    real = [stepmod.step_to_bytes(s, c) for c in ("zstd", "lz4", "zlib", "none")]
    real += [stepmod.step_to_bytes(s, "auto", 0)]
    real += [b for b in (stepmod.recompress(x) for x in list(real)) if b is not None]
    cases = []
    for b in real:
        cases += [b[:k] for k in range(0, 40)] + [b]
        for k in range(4, 16):
            for v in (0, 1, 2, 3, 4, 5, 0x40, 0x80, 0xFF):
                x = bytearray(b)
                x[k] = v
                cases.append(bytes(x))
    for _ in range(3000):
        n = int(rng.integers(0, 64))
        body = rng.bytes(n)
        cases.append(body)
        cases.append(stepmod.STEP_MAGIC + body)
    for c in cases:
        want = _can_gain_r046(c)
        for form in (c, bytearray(c), memoryview(c)):
            assert store._can_gain(form) == want, (c[:24], type(form).__name__, want)


def test_packer_skips_steps_with_nothing_to_gain():
    """A file saved after recompression: nothing is queued again, so the packer doesn't spend an
    idle second per step reading and checking them."""
    s = _step(2)
    strong = stepmod.recompress(stepmod.step_to_bytes(s))
    p = store.Packer()
    try:
        p.queue_recompress([Entry(blob=strong, meta=s.meta()) for _ in range(50)]
                           + [Entry(blob=stepmod.step_to_bytes(_step(3)), meta={})])
        assert len(p._strong) == 1, len(p._strong)
    finally:
        p.stop()


def _wait(cond, timeout):
    t = time.monotonic() + timeout
    while time.monotonic() < t:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def test_packer_waits_while_the_user_works():
    saved = store.IDLE_S, store.USER_IDLE_S
    store.IDLE_S, store.USER_IDLE_S = 0.05, 0.6
    p = store.Packer()
    try:
        s = _step(4)
        e = Entry(blob=stepmod.step_to_bytes(s), meta=s.meta())
        before = e.blob
        p.note_activity()
        p.queue_recompress([e])
        end = time.monotonic() + 1.5
        while time.monotonic() < end:          # a stroke every 0.1 s
            p.note_activity()
            time.sleep(0.1)
        assert p.recompressed == 0 and e.blob is before, "recompressed while strokes were coming in"
        assert _wait(lambda: p.recompressed == 1, 5.0), "never recompressed once the user stopped"
        assert stepmod.same_step(stepmod.step_from_bytes(e.blob), s)
        assert len(e.blob) < len(before)
    finally:
        p.stop()
        store.IDLE_S, store.USER_IDLE_S = saved


def test_packer_without_activity_recompresses_as_before():
    saved = store.IDLE_S
    store.IDLE_S = 0.05
    p = store.Packer()
    try:
        s = _step(5)
        e = Entry(blob=stepmod.step_to_bytes(s), meta=s.meta())
        want = stepmod.recompress(e.blob)
        p.queue_recompress([e])
        assert _wait(lambda: p.recompressed == 1, 5.0)
        assert e.blob == want                  # the same bytes the strong setting always gave
    finally:
        p.stop()
        store.IDLE_S = saved


class _CountingCrc:
    """persist's crc32 with the calls counted (and their sizes)."""

    def __init__(self, real):
        self._real, self.sizes = real, []

    def __call__(self, b, *a):
        self.sizes.append(len(b))
        return self._real(b, *a)


def test_save_encodes_raw_steps_on_threads():
    """R066: with much to encode, the raw steps (the newest per history, kept unpacked) are encoded on a
    few threads (the engine packs without the GIL); the file is byte for byte what one thread writes,
    and reads back. Little to encode: one thread, as before."""
    from hindsight.core.history import History
    from hindsight.core.registry import Registry
    reg = Registry()
    hs = {}
    for k in range(2):
        h = History(f"H{k}", [f"obj{k}"])
        for i in range(24):
            h.push(_step(100 * k + i + 1, 4000 + 50 * i))
        for e in h.entries[:4]:
            e.pack("zstd")
        hs[h.uid] = h
    reg.histories = hs
    reg.by_object = {f"obj{k}": f"H{k}" for k in range(2)}
    reg.next_seq = 300
    saved = (format4_writer._ENCODE_THREADS, format4_writer._PAR_MIN_BYTES)
    try:
        format4_writer._ENCODE_THREADS, format4_writer._PAR_MIN_BYTES = 1, 0
        format4_writer.ENCODED_ON_THREADS[0] = 0
        one = b"".join(format4_writer.registry_parts(reg))
        assert format4_writer.ENCODED_ON_THREADS[0] == 0
        format4_writer._ENCODE_THREADS, format4_writer._PAR_MIN_BYTES = 4, 0
        many = b"".join(format4_writer.registry_parts(reg))
        assert format4_writer.ENCODED_ON_THREADS[0] == 40, format4_writer.ENCODED_ON_THREADS[0]
        assert many == one
        format4_writer._ENCODE_THREADS, format4_writer._PAR_MIN_BYTES = 4, 1 << 40      # little to encode: one thread
        format4_writer.ENCODED_ON_THREADS[0] = 0
        assert b"".join(format4_writer.registry_parts(reg)) == one and format4_writer.ENCODED_ON_THREADS[0] == 0
    finally:
        format4_writer._ENCODE_THREADS, format4_writer._PAR_MIN_BYTES = saved
    assert all(not e.is_packed() for h in hs.values() for e in h.entries[4:]), "saving packed the raw steps"
    back = persist.registry_from_bytes(many)
    for uid, h in hs.items():
        got = back.histories[uid].entries
        assert len(got) == 24 and all(stepmod.same_step(a.load(), b.load()) for a, b in zip(got, h.entries))


def test_save_reuses_known_step_checksums():
    """R046: a packed step's CRC-32 is known from when its bytes were made (packed, recompressed,
    loaded), so saving doesn't read every packed step again; the file is the same and reads back."""
    from hindsight.core.history import History
    from hindsight.core.registry import Registry
    reg = Registry()
    h = History("H", ["obj"])
    for i in range(40):
        h.push(_step(i + 1, 200 + i))
    for e in h.entries[:36]:
        e.pack("zstd")                       # 36 packed, 4 raw (as the raw tier keeps the newest)
    reg.histories = {"H": h}
    reg.by_object = {"obj": "H"}
    reg.next_seq = 41
    real = persist.crc32
    persist.crc32 = cz = _CountingCrc(real)
    try:
        data = format4_writer.registry_to_bytes(reg)
    finally:
        persist.crc32 = real
    assert len(cz.sizes) <= 4 + 2, len(cz.sizes)          # the raw steps and the header, not all 40
    back = persist.registry_from_bytes(data)
    got = back.histories["H"].entries
    assert len(got) == 40 and all(stepmod.same_step(a.load(), b.load()) for a, b in zip(got, h.entries))
    assert not back.load_report["damaged"]
    # loaded steps carry the CRC read from the file: saving them again checks nothing twice
    persist.crc32 = cz = _CountingCrc(real)
    try:
        again = format4_writer.registry_to_bytes(back)
    finally:
        persist.crc32 = real
    assert again == data and len(cz.sizes) <= 2, len(cz.sizes)
    # a step whose bytes are replaced (the packer's recompression) gets the new bytes' CRC
    e = back.histories["H"].entries[3]
    new = stepmod.recompress(e.blob) or bytes(e.blob)
    e.blob = new
    back2 = persist.registry_from_bytes(format4_writer.registry_to_bytes(back))
    assert not back2.load_report["damaged"] and back2.histories["H"].entries[3].blob == new


TESTS = [test_embedded_bytes_are_the_parts_joined, test_embedded_bytes_of_a_registry_read_back, test_embedded_bytes_peak_memory,
         test_journal_fsync_failure_is_reported, test_journal_full_disk_keeps_records_before_and_after,
         test_journal_full_disk_keeps_records_still_buffered,
         test_journal_failed_flush_is_reported_and_cut_back, test_can_gain_matches_recompress,
         test_can_gain_same_answer_as_before_r047,
         test_packer_skips_steps_with_nothing_to_gain, test_packer_waits_while_the_user_works,
         test_packer_without_activity_recompresses_as_before, test_save_reuses_known_step_checksums, test_save_encodes_raw_steps_on_threads]


def main():
    for t in TESTS:
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
