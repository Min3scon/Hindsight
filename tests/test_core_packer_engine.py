"""#155 (24.5b): the packer is a Rust thread (native/src/packer.rs) that holds no Python object: a step is handed over
as bytes and pinned arrays made on the main thread (Packer.submit), a packed step to recompress as its pinned blob, and
the results are taken in on the main thread, at the next call into the packer (submit, queue_recompress, pending,
drain, stop, take_in, its counters) and on Blender's tick (provisional owner point 6, dev/RUST_PLAN.md). Checked
against the Python packer (tests/reference/store.py) with a fake clock: random submits, duplicate submits, recompress
offers (some damaged), activity and drains, then the user goes idle and the packer stops; the same entries packed and
recompressed in the same order, with the same bytes, counters and errors. Stopping packs every step handed over; a
step packed or replaced meanwhile is left alone; the thread packs while the main thread holds the GIL.
The same bytes: zstd's only where python-zstandard has the engine's libzstd. With another one (Blender 4.2 and 5.0.1
bundle older builds) the reference's zstd bodies are compressed again by the engine (_engine_zstd), so everything but
the zstd bytes is still compared: header, codec, data, checksums, and what recompress decides from them.
Run: <bpy python> tests/test_core_packer_engine.py"""
import os
import random
import sys
import time
import weakref
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import tests.runner as R  # noqa: E402
from tests import corpus as C, equiv  # noqa: E402
from tests.reference import codec as rcodec, step as rstep, store as ref  # noqa: E402
from hindsight.core import codec, step as S, store  # noqa: E402
from hindsight.core.native import ENGINE as _N  # noqa: E402
from hindsight.core.types import POSITION_KEY, TOPO, Entry, Snapshot, Step  # noqa: E402

TIMES = {"QUIET_S": 0.3, "IDLE_S": 0.02, "USER_IDLE_S": 0.5, "DUTY": 1.0}
CODECS = ("auto", "zlib", "none")
_CORPUS = []


def _ref_encodes(b):
    try:
        ref.parts_to_bytes(S.step_from_bytes(b), "auto")
        return True
    except TypeError:   # records holding the engine's MISSING, which the reference's Python JSON can't write
        return False


def corpus():
    """A sample of the corpus's steps (blobs), small ones the reference's encoder takes, so a run takes seconds."""
    if not _CORPUS:
        blobs = [bytes(b) for b in C.steps() if len(b) < 200_000]
        random.Random(155).shuffle(blobs)
        _CORPUS.extend([b for b in blobs if _ref_encodes(b)][:60])
    return _CORPUS


def damaged(blob):
    """The blob with a byte of its body flipped: _can_gain still says yes, recompress raises."""
    b = bytearray(blob)
    b[len(b) * 2 // 3] ^= 0x5A
    return bytes(b)


SAME_ZSTD = equiv.PY_ZSTD == equiv.ENGINE_ZSTD


def _engine_zstd(blob):
    """The reference's step blob with its zstd body as the engine's libzstd writes it. python-zstandard with another
    libzstd (Blender 4.2 bundles 0.16.0, libzstd 1.5.0; 5.0.1 0.23.0, 1.5.6) writes other zstd bytes for the same data,
    and only those differ: the body is decompressed (the frame's content size checked against the header's raw length)
    and compressed again by the engine at the same level. Magic, header and codec id stay as the reference wrote them;
    its checksum is checked, then made again. So it equals the engine's blob only if all of those and the data do."""
    mv = memoryview(blob)
    assert mv[:4] == rstep.STEP_MAGIC and zlib.crc32(mv[8:]) == int.from_bytes(mv[4:8], "little"), "checksum"
    at = 10 + int.from_bytes(mv[8:10], "little")
    if mv[at] not in (rcodec.ZSTD, rcodec.ZSTD_MAX):
        return blob
    raw = rcodec.decompress(mv[at:], rstep._FIXED.unpack_from(mv, 10)[-1])
    body = codec.compress(raw, "zstd", mv[at] == rcodec.ZSTD_MAX)
    prefix = mv[8:at]
    return b"".join((mv[:4], zlib.crc32(body, zlib.crc32(prefix)).to_bytes(4, "little"), prefix, body))


class _Clock:
    """The reference's time module with monotonic() on the test's clock."""

    def __init__(self, real):
        self.real, self.now = real, 1000.0
        self.sleep, self.perf_counter = real.sleep, real.perf_counter

    def monotonic(self):
        return self.now


class RefSide:
    """The Python packer, its clock the test's, its encode and recompress calls logged."""
    name = "reference"

    def __enter__(self):
        self.saved = {k: getattr(ref, k) for k in (*TIMES, "time", "parts_to_bytes", "recompress")}
        for k, v in TIMES.items():
            setattr(ref, k, v)
        self.clock = ref.time = _Clock(self.saved["time"])
        self.log = []
        enc, rec = self.saved["parts_to_bytes"], self.saved["recompress"]

        def parts_to_bytes(parts, codec):
            out = enc(parts, codec)
            if not SAME_ZSTD:          # then the packers are compared by everything but the zstd bytes
                out = _engine_zstd(out)
            self.log.append(("pack", zlib.crc32(out)))
            return out

        def recompress(b):
            self.log.append(("recompress", zlib.crc32(b)))
            return rec(b)
        ref.parts_to_bytes, ref.recompress = parts_to_bytes, recompress
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            setattr(ref, k, v)

    def packer(self):
        return ref.Packer()

    def tick(self, dt):
        self.clock.now += dt

    def calls(self):
        out, self.log = self.log, []
        return out


class EngineSide:
    name = "engine"

    def __enter__(self):
        self.saved = {k: getattr(store, k) for k in TIMES}
        for k, v in TIMES.items():
            setattr(store, k, v)
        self.now, self.log = 1000.0, []
        _N.packer_hook(clock=self.now, log=True)
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            setattr(store, k, v)
        _N.packer_hook(clock=None, log=False)

    def packer(self):
        return store.Packer()

    def tick(self, dt):
        self.now += dt
        self.log += _N.packer_hook(clock=self.now, log=True)

    def calls(self):
        out, self.log = self.log + list(_N.packer_hook(clock=self.now, log=True)), []
        return out


def _wait(cond, timeout=20.0):
    t = time.monotonic() + timeout
    while time.monotonic() < t:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def plan_of(rng):
    """Random calls: ("submit", step, codec), ("again", step) (still in flight), ("offer", [blobs]), ("activity",),
    ("drain",). Steps and blobs are corpus indices; an offer's blob may be damaged."""
    n = len(corpus())
    plan, sent = [("activity",)], []
    for _ in range(rng.randint(5, 25)):
        r = rng.random()
        if r < 0.45:
            i = rng.randrange(n)
            plan.append(("submit", i, rng.choice(CODECS)))
            sent.append(i)
        elif r < 0.55 and sent:
            plan.append(("again", rng.choice(sent)))
        elif r < 0.75:
            plan.append(("offer", [(rng.randrange(n), rng.random() < 0.2) for _ in range(rng.randint(0, 6))]))
        elif r < 0.85:
            plan.append(("activity",))
        else:
            plan.append(("drain",))
    return plan


def counters(p):
    return (p.packed, p.recompressed, p.errors, p.last_error, p.pending())


def state(entries):
    return [(e.is_packed(), None if e.blob is None else bytes(e.blob)) for e in entries]


def drive(side, plan):
    """Run a plan on one side; return what can be seen after every drain and at the end, and the thread's calls."""
    blobs = corpus()
    seen = []
    with side() as sd:
        p = sd.packer()
        raw, offered = {}, []
        try:
            for op in plan:
                if op[0] == "submit":
                    e = raw.setdefault(len(raw), Entry(S.step_from_bytes(blobs[op[1]])))
                    p.submit(e, op[2])
                elif op[0] == "again":
                    p.submit(list(raw.values())[-1], "auto")
                elif op[0] == "offer":
                    es = [Entry(blob=damaged(blobs[i]) if bad else blobs[i], meta={}) for i, bad in op[1]]
                    offered += es
                    p.queue_recompress(es)
                elif op[0] == "activity":
                    p.note_activity()
                else:
                    p.drain()
                    seen.append(("drain", counters(p), state(raw.values()), state(offered)))
            p.drain()
            seen.append(("drained", counters(p), state(raw.values()), state(offered)))
            sd.tick(10.0)                                  # the user went idle: every offer is recompressed
            assert _wait(lambda: len(p._strong) == 0), (side.name, len(p._strong))
        finally:
            p.stop()
        seen.append(("stopped", counters(p), state(raw.values()), state(offered)))
        return seen, sd.calls()


def test_same_as_the_python_packer():
    rng = random.Random(24_5)
    recompressed = errors = 0
    for k in range(12):
        plan = plan_of(rng)
        want, want_calls = drive(RefSide, plan)
        got, got_calls = drive(EngineSide, plan)
        for a, b in zip(want, got):
            assert a == b, (k, a[0], a[1], b[1])
        assert len(want) == len(got) and want_calls == got_calls, (k, want_calls, got_calls)
        recompressed, errors = recompressed + want[-1][1][1], errors + want[-1][1][2]
    assert recompressed and errors, ("nothing was recompressed or nothing failed", recompressed, errors)


def test_stopping_packs_every_step_handed_over():
    """Steps still waiting when the packer stops are all packed before stop returns (quitting doesn't drain first)."""
    blobs = corpus()[:20]
    out = []
    for side in (RefSide, EngineSide):
        with side() as sd:
            p = sd.packer()
            p.note_activity()
            es = [Entry(S.step_from_bytes(b)) for b in blobs]
            for e in es:
                p.submit(e, "auto")
            t0 = time.monotonic()
            p.stop()
            assert time.monotonic() - t0 < 10.0, side.name
            assert not p._alive if side is EngineSide else not p._thread.is_alive()
            out.append((p.packed, p.errors, state(es)))
            e = Entry(S.step_from_bytes(blobs[0]))
            p.submit(e, "zlib")                           # after stop, packed right away
            assert e.is_packed(), side.name
    assert out[0] == out[1] and out[0][0] == len(blobs), (out[0][:2], out[1][:2])


def _with(blob, raw=None, seq=None):
    """The reference's blob with its data or its step number changed, still well formed (zstd by python-zstandard)."""
    mv = memoryview(blob)
    at = 10 + int.from_bytes(mv[8:10], "little")
    prefix = bytearray(mv[8:at])
    if seq is not None:
        prefix[6:14] = seq.to_bytes(8, "little")             # the header's seq (rstep._FIXED, after its four bytes)
    body = rcodec.compress(raw, "zstd") if raw is not None else bytes(mv[at:])
    return b"".join((rstep.STEP_MAGIC, zlib.crc32(body, zlib.crc32(prefix)).to_bytes(4, "little"), prefix, body))


def test_only_the_zstd_bytes_are_set_aside():
    """_engine_zstd, what the reference packer's blobs go through where python-zstandard has another libzstd: the
    engine's blob for the same step, from the reference's (on 1.5.0 and 1.5.6 corpus step 10's zstd bytes differ);
    other data, another header field or a broken checksum stay different from it."""
    st = S.step_from_bytes(corpus()[10])
    a, want = ref.parts_to_bytes(st, "auto"), S.step_to_bytes(st, "auto")
    assert _engine_zstd(a) == want
    for c in ("zlib", "none"):
        assert _engine_zstd(ref.parts_to_bytes(st, c)) == S.step_to_bytes(st, c), c
    assert _with(a) == a
    raw = bytearray(rcodec.decompress(a[10 + int.from_bytes(a[8:10], "little"):]))
    raw[len(raw) // 2] ^= 1
    assert _engine_zstd(_with(a, raw=bytes(raw))) != want, "other data"
    assert _engine_zstd(_with(a, seq=st.seq + 1)) != want, "another header"
    bad = bytearray(a)
    bad[-1] ^= 1
    try:
        _engine_zstd(bytes(bad))
    except AssertionError:
        pass
    else:
        raise AssertionError("a broken checksum was taken")


def test_a_step_packed_or_replaced_meanwhile_is_left_alone():
    blobs = corpus()
    out = []
    for side in (RefSide, EngineSide):
        with side() as sd:
            p = sd.packer()
            try:
                p.note_activity()
                es = [Entry(S.step_from_bytes(b)) for b in blobs[:6]]
                for e in es:
                    p.submit(e, "auto")
                es[1].pack("zlib")                        # packed on the main thread (enforce without a packer)
                es[3].step = S.step_from_bytes(blobs[10])  # replaced
                p.drain()
                out.append((counters(p), state(es), [e.step is None for e in es]))
            finally:
                p.stop()
    assert out[0] == out[1], (out[0][0], out[1][0])


def test_results_are_taken_in_on_the_main_thread():
    """The thread packs, the entry stays as it was until the main thread calls the packer (here pending())."""
    with EngineSide() as sd:
        p = sd.packer()
        try:
            p.note_activity()
            e = Entry(S.step_from_bytes(corpus()[0]))
            p.submit(e, "auto")
            sd.calls()
            sd.tick(1.0)                                   # past QUIET_S: the thread packs it
            assert _wait(lambda: any(c[0] == "pack" for c in sd.calls())), "the thread never packed"
            assert not e.is_packed(), "an entry changed off the main thread"
            assert p.pending() == 0 and e.is_packed() and p.packed == 1
        finally:
            p.stop()


def test_a_long_backlog_is_packed_without_a_quiet_moment():
    """#19 (R118): steps that keep coming less than QUIET_S apart (back-to-back strokes, a replay) are packed once
    more than store.QUIET_MAX_STEPS wait, not kept raw until a pause: 10,000 such steps on a 1M-vertex mesh held
    some 400 MB of raw steps. The test's clock stands still, so QUIET_S never passes."""
    with EngineSide() as sd:
        p = sd.packer()
        try:
            p.note_activity()
            es = [Entry(S.step_from_bytes(corpus()[i % len(corpus())])) for i in range(store.QUIET_MAX_STEPS * 2 + 8)]
            sd.calls()
            for e in es:
                p.submit(e, "auto")
            packs = []
            assert _wait(lambda: packs.extend(c for c in sd.calls() if c[0] == "pack") or len(packs) >= store.QUIET_MAX_STEPS + 8), \
                "the backlog waited"
            p.pending()
            assert any(e.is_packed() for e in es[:8]), "the oldest steps stayed raw"
            assert not any(e.is_packed() for e in es[-store.QUIET_MAX_STEPS:]), "packed the newest ones too"
        finally:
            p.stop()


def test_the_packer_never_takes_the_gil():
    """The main thread holds the GIL and never lets it go (a switch interval of 1,000 s): the engine's packer still
    packs the step; the Python packer's thread can't."""
    for side, wait in ((RefSide, 1.0), (EngineSide, 10.0)):
        with side() as sd:
            p = sd.packer()
            try:
                p.note_activity()
                e = Entry(S.step_from_bytes(corpus()[0]))
                old = sys.getswitchinterval()
                sys.setswitchinterval(1000.0)
                try:
                    p.submit(e, "auto")
                    sd.tick(1.0)
                    t0 = time.monotonic()
                    while p.pending() and time.monotonic() - t0 < wait:
                        pass
                    left = p.pending()
                finally:
                    sys.setswitchinterval(old)
                p.drain()
                assert e.is_packed(), side.name
                assert left == (1 if side is RefSide else 0), (side.name, left)
            finally:
                p.stop()


def test_a_packer_let_go_early_frees_the_steps_it_held():
    """Review 3: a packer let go while its thread still holds steps (unregister's stop gave up after 10 s with a
    backlog, or register replaced it) leaves what the thread pinned to the next call into any packer, which releases
    it with the GIL: the step's arrays are freed."""
    with EngineSide():
        arr = np.arange(30_000, dtype=np.float32)
        freed = weakref.ref(arr)
        p = store.Packer()
        p.note_activity()
        p.submit(Entry(Step(seq=1, label="Stroke", mode="SCULPT", target="Cube", time=1.0, kind=TOPO,
                            before=Snapshot({"POINT": 10_000}, {POSITION_KEY: arr}))), "auto")
        del arr, p                       # the test's clock stands still: the thread still holds the step (QUIET_S)
        other = store.Packer()
        try:
            assert _wait(lambda: (other.take_in(), freed() is None)[1]), "the step's arrays were never freed"
        finally:
            other.stop()


class _Odd:
    """An entry handed over by mistake: its step raises (none given), or its pack does."""

    def __init__(self, step=None):
        self._step = step

    @property
    def step(self):
        if self._step is None:
            raise RuntimeError("step raised")
        return self._step

    def pack(self, codec):
        raise RuntimeError(f"pack raised ({codec})")


class _Packed:
    """A packed entry as queue_recompress and the idle recompression read it, its blob the test's."""

    def __init__(self, blob):
        self._bc = (blob,)
        self.blob = blob


def test_hostile_input_is_counted_as_the_python_packer_counted_it():
    """Review 6: a codec nobody knows, a step whose parts can't be taken, an entry whose step or pack raises, a _bc[0]
    that isn't bytes (a str, which _can_gain lets through and recompress refuses; an int, which _can_gain refuses) and
    an iterable that raises halfway: the engine raises, counts and keeps what the Python packer did."""
    blobs = corpus()
    out = []
    for side in (RefSide, EngineSide):
        seen = []

        def call(f, *a):
            try:
                f(*a)
            except Exception as e:
                seen.append(repr(e))
            else:
                seen.append(None)

        def halfway(entries):
            yield from entries
            raise RuntimeError("the iterable raised")

        with side() as sd:
            p = sd.packer()
            try:
                p.note_activity()
                es = [Entry(S.step_from_bytes(b)) for b in blobs[:2]]
                es[1].step.kind = "NOPE"                   # step_parts raises: counted at its turn, the entry stays raw
                call(p.submit, es[0], "no-such-codec")     # packed in zlib, as parts_to_bytes does
                call(p.submit, es[1], "auto")
                call(p.submit, _Odd(), "auto")
                p.drain()
                seen.append((counters(p), state(es)))
                odd = [_Packed("x" * 40), _Packed(blobs[2]), _Packed(7)]
                call(p.queue_recompress, odd[:1])
                for _ in range(2):                         # turns here, on the main thread: es[0], then the str
                    call(p._recompress_one)
                    seen.append(counters(p))
                call(p.queue_recompress, odd[:1])          # and one for the thread
                call(p.queue_recompress, halfway(odd[1:2]))
                call(p.queue_recompress, odd[2:])
                seen.append(len(p._strong))
                sd.tick(10.0)                              # the user went idle: every offer is tried
                assert _wait(lambda: len(p._strong) == 0), (side.name, len(p._strong))
            finally:
                p.stop()
            call(p.submit, _Odd(S.step_from_bytes(blobs[0])), "zlib")   # after stop its pack runs here, and raises
            seen.append((counters(p), [o.blob if isinstance(o.blob, (str, int)) else zlib.crc32(o.blob) for o in odd]))
        out.append(seen)
    assert out[0] == out[1], out
    assert out[0][-1][0][2] == 3, out[0][-1]     # step_parts, then the str twice


def test_store_is_a_facade():
    """store.Packer is the engine's; store.py runs no thread of its own."""
    p = store.Packer()
    try:
        assert type(p) is _N.Packer, type(p)
    finally:
        p.stop()
    src = open(store.__file__, encoding="utf-8").read()
    assert "import threading" not in src and "import queue" not in src, "store.py still has the Python packer"


if __name__ == "__main__":
    print("zstd bytes compared" if SAME_ZSTD else f"zstd compared by content: python-zstandard has libzstd "
          f"{equiv.PY_ZSTD}, the engine {equiv.ENGINE_ZSTD}")
    for t in (test_same_as_the_python_packer, test_stopping_packs_every_step_handed_over,
              test_only_the_zstd_bytes_are_set_aside, test_a_step_packed_or_replaced_meanwhile_is_left_alone, test_results_are_taken_in_on_the_main_thread,
              test_a_long_backlog_is_packed_without_a_quiet_moment,
              test_the_packer_never_takes_the_gil, test_a_packer_let_go_early_frees_the_steps_it_held,
              test_hostile_input_is_counted_as_the_python_packer_counted_it, test_store_is_a_facade):
        R.run(t)
    R.finish()
