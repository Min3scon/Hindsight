import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Tests for hindsight.core.journal and hindsight.core.persist (pure Python, no bpy).

Uses the real core.step / core.history / core.registry when importable; otherwise (or with
HS_STANDINS=1 / --standins) installs simple stand-ins so this layer is testable on its own.
"""
import base64
import io
import json
import pickle
import shutil
import tempfile
import time
import types

import numpy as np

import hindsight.core as core_pkg
from hindsight.core.types import (
    ChannelDelta, Snapshot, Step, Entry, DELTA, TOPO,
    POSITION_KEY, MASK_KEY, HIDE_VERT_KEY, FACE_SET_KEY,
    EDGE_VERTS_KEY, CORNER_VERT_KEY, CORNER_EDGE_KEY, FACE_OFFSETS_KEY,
)
from tests.reference.persist import save_sidecar    # V1's folder writer: no V2 code writes one (#53)

FORCE_STANDINS = os.environ.get("HS_STANDINS") == "1" or "--standins" in sys.argv
STANDINS = []


# ---------------------------------------------------------------------------
# stand-ins (fallback only)
# ---------------------------------------------------------------------------
def _standin_step_module():
    m = types.ModuleType("hindsight.core.step")

    def step_to_bytes(step, codec="auto"):
        return b"PKL0" + pickle.dumps(step, protocol=pickle.HIGHEST_PROTOCOL)

    def step_from_bytes(b):
        assert bytes(b[:4]) == b"PKL0"
        return pickle.loads(bytes(b[4:]))

    m.step_to_bytes = step_to_bytes
    m.step_from_bytes = step_from_bytes
    return m


def _standin_history_module():
    m = types.ModuleType("hindsight.core.history")

    class History:
        def __init__(self, uid, members=None):
            self.uid = uid
            self.members = list(members) if members else []
            self.entries = []
            self.cursor = 0
            self.enabled = True
            self.morph_target = None

        def __len__(self):
            return len(self.entries)

        def push(self, step):
            dropped = self.entries[self.cursor:]
            self.entries = self.entries[:self.cursor] + [Entry(step)]
            self.cursor = len(self.entries)
            if self.morph_target is not None and self.morph_target > self.cursor:
                self.morph_target = None
            return dropped

        def drop_oldest(self, n):
            n = max(0, min(n, len(self.entries)))
            self.entries = self.entries[n:]
            self.cursor = max(0, self.cursor - n)
            if self.morph_target is not None:
                self.morph_target = None if self.morph_target - n < 0 else self.morph_target - n
            return n

    m.History = History
    return m


def _standin_registry_module():
    m = types.ModuleType("hindsight.core.registry")

    class Registry:
        def __init__(self):
            self.histories = {}
            self.by_object = {}
            self.next_seq = 1
            self.use_global = False
            self.preserve_modes = True
            self.disabled = set()

        def new_seq(self):
            s = self.next_seq
            self.next_seq += 1
            return s

        def history_for(self, obj_uid):
            hid = self.by_object.get(obj_uid)
            return self.histories.get(hid) if hid else None

        def all(self):
            return list(self.histories.values())

    m.Registry = Registry
    return m


def _install(name, factory, check):
    full = "hindsight.core." + name
    if not FORCE_STANDINS:
        try:
            mod = __import__(full, fromlist=["_"])
            check(mod)
            return
        except Exception:
            sys.modules.pop(full, None)
    mod = factory()
    sys.modules[full] = mod
    setattr(core_pkg, name, mod)
    STANDINS.append(name)


def _check_step(mod):
    assert callable(mod.step_to_bytes) and callable(mod.step_from_bytes)
    s = _delta_step(1, "probe", np.random.default_rng(0))
    assert _steps_equal(s, mod.step_from_bytes(mod.step_to_bytes(s, "auto")))


def _check_history(mod):
    h = mod.History("x", ["x"])
    assert h.entries == [] and h.cursor == 0 and h.enabled and h.morph_target is None


def _check_registry(mod):
    r = mod.Registry()
    assert isinstance(r.histories, dict) and isinstance(r.by_object, dict)


# ---------------------------------------------------------------------------
# test data
# ---------------------------------------------------------------------------
def _delta_step(seq, target, rng, nv=500):
    k = 40
    idx = np.unique(rng.integers(0, nv, size=k).astype(np.uint32))
    pos_xor = rng.integers(0, 2 ** 32, size=(len(idx), 3), dtype=np.uint64).astype(np.uint32)
    midx = np.unique(rng.integers(0, nv, size=k).astype(np.uint32))
    mask_xor = rng.random(len(midx), dtype=np.float32).view(np.uint32).reshape(-1, 1).copy()
    hidx = np.unique(rng.integers(0, nv, size=10).astype(np.uint32))
    hide_xor = np.ones((len(hidx), 1), dtype=np.uint8)
    deltas = [
        ChannelDelta(POSITION_KEY, idx, pos_xor, (True, True)),
        ChannelDelta(MASK_KEY, midx, mask_xor, (False, True)),
        ChannelDelta(HIDE_VERT_KEY, hidx, hide_xor, (True, True)),
    ]
    return Step(seq=seq, label="Stroke %d" % seq, mode="SCULPT", target=target,
                time=1000.0 + seq * 0.25, kind=DELTA, deltas=deltas, extra={"brush": "Draw"})


def _snapshot(rng, nv, nf):
    ne = nf * 2
    nl = nf * 4
    pos = rng.normal(size=nv * 3).astype(np.float32)
    pos[:3] = [-0.0, np.inf, 1e-40]
    arrays = {
        POSITION_KEY: pos,
        EDGE_VERTS_KEY: rng.integers(0, nv, size=ne * 2).astype(np.int32),
        CORNER_VERT_KEY: rng.integers(0, nv, size=nl).astype(np.int32),
        CORNER_EDGE_KEY: rng.integers(0, ne, size=nl).astype(np.int32),
        FACE_OFFSETS_KEY: (np.arange(nf + 1) * 4).astype(np.int32),
        MASK_KEY: rng.random(nv, dtype=np.float32),
        FACE_SET_KEY: rng.integers(0, 5, size=nf).astype(np.int32),
        HIDE_VERT_KEY: rng.random(nv) > 0.5,
    }
    return Snapshot({"POINT": nv, "EDGE": ne, "FACE": nf, "CORNER": nl}, arrays)


def _topo_step(seq, target, rng):
    return Step(seq=seq, label="Voxel Remesh", mode="SCULPT", target=target, time=2000.0 + seq,
                kind=TOPO, deltas=[], before=_snapshot(rng, 300, 120), after=_snapshot(rng, 420, 200),
                extra={})


def _arr_eq(a, b):
    return (a.dtype == b.dtype and a.shape == b.shape
            and np.ascontiguousarray(a).tobytes() == np.ascontiguousarray(b).tobytes())


def _snap_eq(a, b):
    if a is None or b is None:
        return a is None and b is None
    if dict(a.counts) != dict(b.counts) or set(a.arrays) != set(b.arrays):
        return False
    return all(_arr_eq(np.asarray(a.arrays[k]).ravel(), np.asarray(b.arrays[k]).ravel()) for k in a.arrays)


def _meta_core(m):
    return {k: m.get(k) for k in ("seq", "label", "mode", "target", "time", "kind")}


def _steps_equal(a, b):
    if _meta_core(a.meta()) != _meta_core(b.meta()):
        return False
    if len(a.deltas) != len(b.deltas):
        return False
    da = sorted(a.deltas, key=lambda d: d.key)
    db = sorted(b.deltas, key=lambda d: d.key)
    for x, y in zip(da, db):
        if x.key != y.key or tuple(x.exists) != tuple(y.exists):
            return False
        if not (_arr_eq(x.idx, y.idx) and _arr_eq(x.vals, y.vals)):
            return False
    return _snap_eq(a.before, b.before) and _snap_eq(a.after, b.after)


def _build_registry():
    from hindsight.core.history import History
    from hindsight.core.registry import Registry
    rng = np.random.default_rng(42)
    reg = Registry()
    originals = {}
    h1 = History("H1", ["objA"])
    s = [_delta_step(1, "objA", rng), _delta_step(2, "objA", rng), _topo_step(4, "objA", rng),
         _delta_step(5, "objA", rng)]
    h1.entries = [Entry(st) for st in s]
    h1.cursor = 3
    h1.enabled = False
    h1.morph_target = 1
    originals["H1"] = s
    h2 = History("H2", ["objB", "objC"])
    s2 = [_delta_step(3, "objB", rng), _topo_step(6, "objB", rng)]
    h2.entries = [Entry(st) for st in s2]
    h2.entries[0].pack("auto")           # one packed entry, one raw
    h2.cursor = 2
    h2.enabled = True
    h2.morph_target = None
    originals["H2"] = s2
    reg.histories = {"H1": h1, "H2": h2}
    reg.by_object = {"objA": "H1", "objB": "H2", "objC": "H2"}
    reg.next_seq = 7
    reg.use_global = True
    reg.preserve_modes = False
    if hasattr(reg, "disabled"):
        reg.disabled = {"objZ"}
    return reg, originals


def _assert_reg_matches(reg, originals, src):
    assert set(reg.histories) == set(src.histories)
    assert reg.by_object == src.by_object
    assert reg.next_seq == src.next_seq
    assert reg.use_global == src.use_global and reg.preserve_modes == src.preserve_modes
    if hasattr(src, "disabled"):
        assert set(reg.disabled) == set(src.disabled)
    for uid, h0 in src.histories.items():
        h = reg.histories[uid]
        assert h.uid == uid
        assert list(h.members) == list(h0.members)
        assert h.cursor == h0.cursor, (h.cursor, h0.cursor)
        assert h.enabled == h0.enabled
        assert h.morph_target == h0.morph_target
        assert len(h.entries) == len(originals[uid])
        for e, st in zip(h.entries, originals[uid]):
            assert e.is_packed()
            assert _meta_core(e.meta) == _meta_core(st.meta())
            assert _steps_equal(e.load(), st), "step not bit-exact after load"


def _tmp():
    return tempfile.mkdtemp(prefix="hs_journal_test_")


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------
def test_append_read_roundtrip():
    from hindsight.core.journal import Journal, MAGIC, RTYPES
    d = _tmp()
    try:
        path = os.path.join(d, "sub", "dir", "session.hsj")
        j = Journal(path)
        assert j.size() == 0
        recs = [
            ("META", {"hist": "H1", "members": ["a"], "enabled": True, "morph_target": None, "objects": {}}, b""),
            ("STEP", {"hist": "H1", "at": 0}, os.urandom(1000)),
            ("CURSOR", {"hist": "H1", "cursor": 1}, b""),
            ("TRUNC", {"hist": "H1", "keep": 0}, b""),
            ("DROP", {"hist": "H1", "n": 2}, b""),
            ("RESET", {"hist": "H1"}, b""),
            ("SAVE", {"blend": "/x/ünicode.blend"}, b""),
            ("STEP", {"hist": "H2", "at": 3}, bytes(range(256)) * 50),
        ]
        offsets = [j.append(*r) for r in recs]
        assert offsets[0] == 0 and offsets == sorted(offsets) and len(set(offsets)) == len(offsets)
        j.flush()
        assert j.size() == os.path.getsize(path)
        assert j.read() == recs
        assert j.read(upto=offsets[3]) == recs[:3]
        assert j.read(upto=offsets[3] + 5) == recs[:3]
        j.close()
        with open(path, "rb") as fh:
            raw = fh.read(4)
        assert raw == MAGIC and set(RTYPES) == {"STEP", "CURSOR", "TRUNC", "DROP", "RESET", "META", "SAVE",
                                            "META_EVERYTHING"}
        j2 = Journal(path)
        assert j2.size() == os.path.getsize(path)
        assert j2.read() == recs
        prev = j2.size()
        off = j2.append("CURSOR", {"hist": "H2", "cursor": 0})
        assert off == prev
        assert j2.read()[-1] == ("CURSOR", {"hist": "H2", "cursor": 0}, b"")
        j2.truncate(offsets[2])
        assert j2.size() == offsets[2] == os.path.getsize(path)
        assert j2.read() == recs[:2]
        j2.append("RESET", {"hist": "H1"})
        assert j2.read() == recs[:2] + [("RESET", {"hist": "H1"}, b"")]
        j2.close()
        j2.close()  # idempotent
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_last_number_in_place():
    """#637: the number of a step there was no room for goes into a record that is there: no byte more, the others whole.
    Any byte of it wrong costs the number alone, never the session."""
    from hindsight.core.journal import Journal, headers
    d = _tmp()
    try:
        p = os.path.join(d, "j")
        with Journal(p) as j:
            j.append("SAVE", {"s": "a"})
            j.flush()
            at = os.path.getsize(p)
            j.room_for_last()
            j.append("STEP", {"no": 1}, b"x" * 5000)
            j.flush()
            size = os.path.getsize(p)
            for no in (2, 31, 10**6):
                j.last(no)
            assert os.path.getsize(p) == size
            j.append("STEP", {"no": 32}, b"y")
            j.flush()

            def recs(last):
                return [("SAVE", {"s": "a"}, b""), ("META", {"last": last, **({"end": "0"} if last else {})}, b""), ("STEP", {"no": 1}, b"x" * 5000), ("STEP", {"no": 32}, b"y")]
            assert headers(p, True) == recs("000031")
            whole = open(p, "rb").read()
            n = whole.index(b"000031", at)
            for i in (*range(n, n + 6), n + 15, *range(n + 18, n + 22)):       # its digits and its checksum
                for x in range(1, 256):
                    with open(p, "wb") as fh:
                        fh.write(whole[:i] + bytes([whole[i] ^ x]) + whole[i + 1:])
                    assert headers(p, True) == recs(None), (i - n, x)
            there = open(p, "rb").read()
            j.last(33)                      # not as this journal wrote it: it stays as it is
            assert open(p, "rb").read() == there
        with Journal(p) as j:
            assert j.read() == recs(None) and os.path.getsize(p) == len(whole), "opening it cut the session off"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_open_keeping_records():
    """R065: Journal(path, keep=True) reads the records in the scan that opens it; the first read() gives
    exactly what a fresh read of the file gives (a cut-off last record and a header that isn't JSON
    included), and anything written or cut since makes read() read the file again."""
    from hindsight.core.journal import Journal, _HEAD, _CRC, MAGIC, RTYPES
    d = _tmp()
    try:
        path = os.path.join(d, "j.hsj")
        j = Journal(path)
        recs = [("SAVE", {"blend": "x", "s": "a"}, b"")]
        recs += [("STEP", {"hist": "H", "at": i}, os.urandom(3000 + 37 * i)) for i in range(40)]
        for r in recs:
            j.append(*r)
        j.flush()
        j.close()
        with open(path, "ab") as fh:                 # a record cut off by a crash, as append() writes it since #646
            fh.write(_HEAD.pack(MAGIC, RTYPES["STEP"], 12, 5000) + b'{"len":5000}' + b"x" * 100)
        k = Journal(path, keep=True)
        assert k.read() == recs
        assert k.read() == recs                      # the second read reads the file
        k.append("CURSOR", {"hist": "H", "cursor": 3})
        k.close()
        k = Journal(path, keep=True)
        k.append("CURSOR", {"hist": "H", "cursor": 4})
        got = k.read()
        assert got[:-2] == recs and got[-1] == ("CURSOR", {"hist": "H", "cursor": 4}, b""), got[-3:]
        k.close()
        k = Journal(path, keep=True)
        assert k.read(upto=k.size() - 1) == Journal(path).read(upto=k.size() - 1)
        k.truncate(0)
        assert k.read() == []
        k.close()
        # a header that isn't JSON: damaged, and what comes after it is read (#646)
        bad = os.path.join(d, "bad.hsj")
        b = Journal(bad)
        b.append("STEP", {"hist": "H", "at": 0}, b"p0")
        b.close()
        hb = b"{not json"
        prefix = _HEAD.pack(MAGIC, RTYPES["STEP"], len(hb), 2) + hb
        from hindsight.core.crc import crc32
        with open(bad, "ab") as fh:
            fh.write(prefix + b"p1" + _CRC.pack(crc32(b"p1", crc32(prefix)) & 0xFFFFFFFF))
        b = Journal(bad)
        b.append("STEP", {"hist": "H", "at": 2}, b"p2")
        b.close()
        plain = Journal(bad).read()
        assert [(r[0], r[2]) for r in plain] == [("STEP", b"p0"), ("DAMAGED", None), ("STEP", b"p2")], plain
        kb = Journal(bad, keep=True)
        assert kb.read() == plain and kb.size() == os.path.getsize(bad)
        kb.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_crash_tolerance():
    from hindsight.core.journal import Journal
    d = _tmp()
    try:
        path = os.path.join(d, "j.hsj")
        recs = [("STEP", {"hist": "H", "at": i}, os.urandom(300 + i)) for i in range(5)]

        def fresh():
            if os.path.exists(path):
                os.remove(path)
            j = Journal(path)
            offs = [j.append(*r) for r in recs]
            j.close()
            return offs, os.path.getsize(path)

        # 1) truncated mid-record (payload part and inside the fixed header)
        for cut in ("payload", "header", "crc"):
            offs, full = fresh()
            if cut == "payload":
                size = offs[3] + 40
            elif cut == "header":
                size = offs[3] + 5
            else:
                size = offs[4] - 2
            os.truncate(path, size)
            j = Journal(path)
            assert j.read() == recs[:3], cut
            assert j.size() == offs[3] and os.path.getsize(path) == offs[3], cut
            j.append("CURSOR", {"hist": "H", "cursor": 2})
            j.close()
            j = Journal(path)
            assert j.read() == recs[:3] + [("CURSOR", {"hist": "H", "cursor": 2}, b"")], cut
            j.close()

        # What can't be read stays in the file and is read as DAMAGED, the sound records around it come back and new
        # ones go behind it (#646: cutting it off lost what could still be read, and every sound record after it).
        def sound(recs):
            return [r for r in recs if r[0] != "DAMAGED"]

        # 2) garbage tail
        offs, full = fresh()
        with open(path, "ab") as fh:
            fh.write(b"HSJ1" + os.urandom(77))
        j = Journal(path)
        got = j.read()
        assert got[:5] == recs and [r[0] for r in got[5:]] == ["DAMAGED"], [r[0] for r in got]
        assert j.size() == os.path.getsize(path) == full + 81
        j.append("RESET", {"hist": "H"})
        assert j.read() == got + [("RESET", {"hist": "H"}, b"")]
        j.close()

        # 3) flipped byte in a payload, in a header JSON, in the magic -> costs that record only
        for where in ("payload", "json", "magic"):
            offs, full = fresh()
            pos = {"payload": offs[2] + 17 + 30 + 50, "json": offs[2] + 17 + 2, "magic": offs[2]}[where]
            with open(path, "r+b") as fh:
                fh.seek(pos)
                b = fh.read(1)
                fh.seek(pos)
                fh.write(bytes([b[0] ^ 0x40]))
            j = Journal(path)
            got = j.read()
            assert sound(got) == recs[:2] + recs[3:] and [r[0] for r in got].index("DAMAGED") == 2, where
            assert j.size() == os.path.getsize(path) == full, where
            j.append("SAVE", {"blend": "x.blend"})
            assert j.read() == got + [("SAVE", {"blend": "x.blend"}, b"")], where
            j.close()

        # 4) corruption appearing under a live journal: read() passes over it
        offs, full = fresh()
        j = Journal(path)
        with open(path, "r+b") as fh:
            fh.seek(offs[1] + 20)
            fh.write(b"\xff\xff\xff\xff")
        got = j.read()
        assert sound(got) == recs[:1] + recs[2:] and got[1][0] == "DAMAGED", [r[0] for r in got]
        j.close()

        # 5) empty / non-journal file
        with open(path, "wb") as fh:
            fh.write(b"not a journal at all")
        j = Journal(path)
        assert sound(j.read()) == [] and j.size() == os.path.getsize(path) == 20
        j.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_a_damaged_end_is_no_half_written_one():
    """#646: a crash in the middle of a write leaves the start of a record: it is cut off and nothing is said. Two
    damaged bytes in a whole last record, one in its lengths, looked the same and were cut off without a word."""
    from hindsight.core import journal
    d = _tmp()
    try:
        path = os.path.join(d, "j.hsj")
        step = b"HSS3" + bytes(range(7, 256, 5))
        plain = b'{"hist":"H","at":2}'
        old = journal._HEAD.pack(b"HSJ1", 1, len(plain), len(step)) + plain + step     # as written before "len"
        old += journal._CRC.pack(journal.crc32(old) & 0xFFFFFFFF)

        def end(data, file=False):
            """What Journal() finds in data and keeps of it. Thousands of files take a minute: file for a few."""
            if not file:
                recs = []
                ends = [r[1] for r in journal._records(journal._scan(io.BytesIO(data), len(data), True), recs)]
                return [r[0] for r in recs][1:], ends[-1]
            with open(path, "wb") as fh:
                fh.write(data)
            j = journal.Journal(path, keep=True)
            try:
                return [r[0] for r in j.read()][1:], j.size()
            finally:
                j.close()
        errors = []
        for what, last in (("step", ("STEP", {"hist": "H", "at": 2}, step)), ("cursor", ("CURSOR", {"hist": "H", "cursor": 1})),
                           ("old step", None)):
            if os.path.exists(path):
                os.remove(path)
            j = journal.Journal(path)
            j.append("SAVE", {"blend": "x"})
            at = j.size()
            if last:
                j.append(*last)
            j.close()
            with open(path, "rb") as fh:
                data = fh.read() + (b"" if last else old)
            assert end(data) == end(data, True) == ([what.split()[-1].upper()], len(data)), what
            assert end(data[:at + 9], True) == ([], at) and os.path.getsize(path) == at, what
            hurt = bytearray(data)
            hurt[at + 5] ^= 0xFF
            hurt[-9] ^= 0xFF
            assert end(hurt, True) == (["DAMAGED"], len(data)) and os.path.getsize(path) == len(data), what
            for cut in range(at + 1, len(data)):
                # an old one that stops in its payload: nobody can tell, so it is kept and said
                if end(data[:cut]) != ([], at) and (last or cut < at + journal._HEAD.size + len(plain)):
                    errors.append(f"{what}, cut at {cut - at}: not taken for a half-written end")
            for a in range(4, journal._HEAD.size):
                for b in range(at + a + 1, len(data)):
                    for x in (0xFF, 1 << b % 8):
                        hurt = bytearray(data)
                        hurt[at + a] ^= x
                        hurt[b] ^= x
                        if end(hurt) != (["DAMAGED"], len(data)):
                            errors.append(f"{what}, bytes {a} and {b - at} ^ {x}: cut off as if half-written")
        assert not errors, f"{len(errors)}:\n" + "\n".join(errors[:12])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_a_damaged_record_is_kept():
    """#646: starting again renames a record with damage. The newest three stay; if it can't be renamed nothing is
    emptied and the next records go behind it."""
    from hindsight.core import journal
    d = _tmp()
    replace = journal.os.replace
    try:
        path, left = os.path.join(d, "j.hsj"), []

        def hurt(n):
            with open(path, "wb") as fh:
                fh.write(b"HSJ1" + bytes([100 + n]) * 50)
            os.utime(path, (1000 - n, 1000 - n))        # its time doesn't say which was renamed last
            return journal.Journal(path)
        for n in range(1, 6):
            j = hurt(n)
            j.truncate(0)
            j.append("SAVE", {"n": n})
            assert j.read() == [("SAVE", {"n": n}, b"")]
            j.close()
            left = sorted(open(os.path.join(d, f), "rb").read()[4] - 100 for f in os.listdir(d) if "-damaged-" in f)
            assert n in left and len(left) == min(n, 3), (n, left)

        # each window of a .blend has a record of its own (j-1.hsj): three together, not three each; another .blend's stay
        path = os.path.join(d, "k.hsj")
        hurt(1).truncate(0)
        path = os.path.join(d, "j-1.hsj")
        for n in (6, 7):
            hurt(n).truncate(0)
        left = sorted(open(os.path.join(d, f), "rb").read()[4] - 100 for f in os.listdir(d) if f.startswith("j")
                      and "-damaged-" in f)
        assert len(left) == 3 and 7 in left, left
        assert [f for f in os.listdir(d) if f.startswith("k-damaged-")]
        path = os.path.join(d, "j.hsj")

        def held(*_a):
            raise PermissionError("held")
        j = hurt(9)
        journal.os.replace = held
        j.truncate(0)
        journal.os.replace = replace
        j.append("SAVE", {"n": 9})
        assert [r[0] for r in j.read()] == ["DAMAGED", "SAVE"]
        j.close()
        with open(path, "rb") as fh:
            assert fh.read().startswith(b"HSJ1" + bytes([109]) * 50)
    finally:
        journal.os.replace = replace
        shutil.rmtree(d, ignore_errors=True)


def test_atomic_write():
    from hindsight.core.journal import atomic_write, atomic_write_json
    d = _tmp()
    try:
        p = os.path.join(d, "out", "data.bin")
        atomic_write(p, b"first")
        with open(p, "rb") as fh:
            assert fh.read() == b"first"
        atomic_write(p, b"second version" * 1000)
        with open(p, "rb") as fh:
            assert fh.read() == b"second version" * 1000
        assert os.listdir(os.path.dirname(p)) == ["data.bin"]
        # a failing write leaves the old file untouched and no tmp file behind
        try:
            atomic_write(p, object())
        except TypeError:
            pass
        else:
            raise AssertionError("expected TypeError")
        with open(p, "rb") as fh:
            assert fh.read() == b"second version" * 1000
        assert os.listdir(os.path.dirname(p)) == ["data.bin"]
        pj = os.path.join(d, "out", "index.json")
        atomic_write_json(pj, {"version": 1, "blend": "a.blend", "x": [1, 2]})
        with open(pj) as fh:
            assert json.load(fh) == {"version": 1, "blend": "a.blend", "x": [1, 2]}
        assert sorted(os.listdir(os.path.dirname(p))) == ["data.bin", "index.json"]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_registry_roundtrip():
    from hindsight.core.persist import registry_to_bytes, registry_from_bytes
    reg, originals = _build_registry()
    b = registry_to_bytes(reg)
    assert isinstance(b, bytes) and b[:4] == b"HSR1"
    reg2 = registry_from_bytes(b)
    _assert_reg_matches(reg2, originals, reg)
    # serialising again gives the same registry (blobs are reused as-is)
    reg3 = registry_from_bytes(registry_to_bytes(reg2))
    _assert_reg_matches(reg3, originals, reg)
    # all codecs accepted
    for codec in ("none", "zlib", "auto"):
        _assert_reg_matches(registry_from_bytes(registry_to_bytes(reg, codec)), originals, reg)
    # empty registry
    from hindsight.core.registry import Registry
    empty = registry_from_bytes(registry_to_bytes(Registry()))
    assert empty.histories == {} and empty.by_object == {}
    # garbage -> ValueError
    for bad in (b"", b"XXXX\x00\x00\x00\x00", b[:12]):
        try:
            registry_from_bytes(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError")
    # a cut-off tail keeps every complete step and reports the rest (format 2 salvage)
    cut = registry_from_bytes(b[: len(b) - 10])
    assert cut.load_report["damaged"], cut.load_report


def test_sidecar():
    from hindsight.core.persist import load_sidecar, sidecar_dir, sidecar_missing
    d = _tmp()
    try:
        blend = os.path.join(d, "my scene.blend")
        assert sidecar_dir(blend) == os.path.join(d, "my scene_hindsight")
        assert load_sidecar(blend) is None
        assert sidecar_missing(blend, True) is True
        assert sidecar_missing(blend, False) is False
        reg, originals = _build_registry()
        save_sidecar(reg, blend)
        folder = sidecar_dir(blend)
        assert sorted(os.listdir(folder)) == ["history.hsr", "index.json"]
        with open(os.path.join(folder, "index.json")) as fh:
            idx = json.load(fh)
        from hindsight.core.persist import FORMAT_VERSION
        assert idx["format"] == FORMAT_VERSION and idx["blend"] == "my scene.blend" and isinstance(idx["saved_at"], float)
        assert sidecar_missing(blend, True) is False
        _assert_reg_matches(load_sidecar(blend), originals, reg)
        # save again (overwrite) -> still exactly two files
        reg.histories["H1"].cursor = 4
        save_sidecar(reg, blend)
        assert sorted(os.listdir(folder)) == ["history.hsr", "index.json"]
        assert load_sidecar(blend).histories["H1"].cursor == 4
        # folder without history.hsr -> None
        os.remove(os.path.join(folder, "history.hsr"))
        assert load_sidecar(blend) is None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_no_add_on_code_writes_a_history_folder():
    """#8, #53: the history only ever goes inside the .blend. No function in the add-on names the history
    folder (its helpers, its file names or its "_hindsight" suffix) and makes a folder or writes, copies or
    moves a file. Reading a V1 folder, setting its damaged file aside (persist.set_aside, which names no
    folder) and deleting it (Remove Hindsight data) stay."""
    import ast
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hindsight")
    folder_names = {"sidecar_dir", "sidecar_file", "HSR_NAME", "INDEX_NAME", "folder", "folder_files", "_FOLDER_FILES"}
    folder_words = ("_hindsight", "history.hsr", "index.json")
    write_calls = {"makedirs", "mkdir", "atomic_write", "atomic_write_json", "write_bytes", "write_text",
                   "copy", "copy2", "copyfile", "copytree", "move", "rename", "renames", "replace", "touch",
                   "link", "symlink", "hardlink_to", "symlink_to"}

    def node_name(n):
        return n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None

    def names_the_folder(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return any(w in n.value for w in folder_words)
        return node_name(n) in folder_names

    def writes_a_file(call):
        if node_name(call.func) in write_calls:
            return True
        if node_name(call.func) != "open":
            return False
        f = call.func     # open(path, mode) and os.open(path, flags); a Path's .open(mode)
        at = 0 if isinstance(f, ast.Attribute) and not (isinstance(f.value, ast.Name) and f.value.id in ("os", "io")) else 1
        mode = call.args[at] if len(call.args) > at else next((k.value for k in call.keywords
                                                                if k.arg in ("mode", "flags")), None)
        return mode is not None and not (isinstance(mode, ast.Constant) and not any(c in str(mode.value) for c in "wax+"))

    def scan(source, path):
        bad = []
        for fn in ast.walk(ast.parse(source, path)):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nodes = list(ast.walk(fn))
                if any(names_the_folder(n) for n in nodes) and any(isinstance(n, ast.Call) and writes_a_file(n)
                                                                   for n in nodes):
                    bad.append(fn.name)
        return bad

    # #120 review: the scan catches every way of writing, copying or moving a file into the folder, and no read
    writers = ["os.replace(tmp, sidecar_file(p))", "Path(sidecar_file(p)).open('w')", "open(sidecar_file(p), 'wb')",
               "open(sidecar_file(p), mode='a')", "os.rename(tmp, sidecar_file(p))", "shutil.move(tmp, sidecar_dir(p))",
               "shutil.copy2(src, sidecar_dir(p))", "os.makedirs(sidecar_dir(p))",
               "Path(sidecar_file(p)).write_bytes(b'')", "os.open(sidecar_file(p), os.O_WRONLY)"]
    readers = ["open(sidecar_file(p), 'rb')", "Path(sidecar_file(p)).open()", "Path(sidecar_file(p)).open('rb')",
               "os.remove(sidecar_file(p))"]
    sample = "".join(f"def w{i}(p):\n    {c}\n" for i, c in enumerate(writers))
    sample += "".join(f"def r{i}(p):\n    {c}\n" for i, c in enumerate(readers))
    assert scan(sample, "sample") == [f"w{i}" for i in range(len(writers))], scan(sample, "sample")

    bad = []
    for base, _dirs, files in os.walk(root):
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(base, f)
                bad += [f"{os.path.relpath(path, root)}:{n}" for n in scan(open(path, encoding="utf-8").read(), path)]
    assert not bad, f"add-on code that writes a history folder: {bad}"


def test_sidecar_streamed_both_ways():
    """Memory work: the history file is written blob by blob and read blob by blob. It must be the
    same bytes as registry_to_bytes, read back the same as from bytes (damaged files included),
    and loading must not hold the whole file next to the steps (it used to: 2 times the history)."""
    import tracemalloc
    from hindsight.core.history import History
    from hindsight.core.persist import (HSR_NAME, load_sidecar, registry_from_bytes, registry_to_bytes,
                                        sidecar_dir)
    d = _tmp()
    try:
        blend = os.path.join(d, "s.blend")
        path = os.path.join(sidecar_dir(blend), HSR_NAME)
        reg, originals = _build_registry()
        save_sidecar(reg, blend)
        with open(path, "rb") as fh:
            data = fh.read()
        assert data == registry_to_bytes(reg)
        _assert_reg_matches(load_sidecar(blend), originals, reg)

        def same(a, b):
            assert a.load_report == b.load_report, (a.load_report, b.load_report)
            assert set(a.histories) == set(b.histories)
            for uid, h in a.histories.items():
                h2 = b.histories[uid]
                assert (h.cursor, h.members) == (h2.cursor, h2.members)
                assert [(e.meta, e.blob) for e in h.entries] == [(e.meta, e.blob) for e in h2.entries]
        rng = np.random.default_rng(5)
        variants = [data[:n] for n in (len(data) - 10, len(data) // 2, 9, 3, 0)]
        for _ in range(40):
            bad = bytearray(data)
            bad[int(rng.integers(0, len(bad)))] ^= 1 << int(rng.integers(0, 8))
            variants.append(bytes(bad))
        for v in variants:
            with open(path, "wb") as fh:
                fh.write(v)
            try:
                want = registry_from_bytes(v)
            except ValueError as e:
                want = e
            try:
                got = load_sidecar(blend)
            except ValueError as e:
                got = e
            if isinstance(want, Exception):
                assert type(got) is type(want) and str(got) == str(want), (got, want)
            else:
                same(got, want)
        # memory: 200 steps of 50 KB; loading peaks near the history size, not twice it
        big = History("B", ["objB"])
        big.entries = [Entry(blob=rng.bytes(50_000), meta={"seq": i + 1, "label": "Stroke", "mode": "SCULPT",
                                                           "target": "objB", "time": 0.0, "kind": "DELTA",
                                                           "extra": {}}) for i in range(200)]
        big.cursor = 200
        reg.histories = {"B": big}
        reg.by_object = {"objB": "B"}
        save_sidecar(reg, blend)
        size = os.path.getsize(path)
        tracemalloc.start()
        loaded = load_sidecar(blend)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert [e.blob for e in loaded.histories["B"].entries] == [e.blob for e in big.entries]
        assert peak < 1.3 * size, peak / size
        tracemalloc.start()
        save_sidecar(reg, blend)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert peak < 0.3 * size, peak / size
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_rename_blend_without_folder():
    from hindsight.core.persist import load_sidecar, sidecar_missing
    d = _tmp()
    try:
        a = os.path.join(d, "a.blend")
        b = os.path.join(d, "b.blend")
        with open(a, "wb") as fh:
            fh.write(b"BLENDER")
        reg, _ = _build_registry()
        save_sidecar(reg, a)
        os.rename(a, b)
        assert sidecar_missing(b, True) is True
        assert load_sidecar(b) is None
        assert sidecar_missing(a, True) is False   # old folder still there under the old name
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_replay_after_save():
    from hindsight.core.journal import Journal
    from hindsight.core.persist import load_sidecar, replay
    from hindsight.core.history import History
    from hindsight.core.registry import Registry
    from hindsight.core.step import step_to_bytes
    d = _tmp()
    try:
        blend = os.path.join(d, "scene.blend")
        jpath = os.path.join(d, "scene_hindsight", "session.hsj")
        rng = np.random.default_rng(7)
        steps = [_delta_step(i + 1, "objA", rng) for i in range(5)]
        reg = Registry()
        h = History("H1", ["objA"])
        reg.histories["H1"] = h
        reg.by_object["objA"] = "H1"
        j = Journal(jpath)
        j.append("META", {"hist": "H1", "members": ["objA"], "enabled": True, "morph_target": None,
                          "objects": {"objA": "Sphere"}})
        for st in steps:
            j.append("STEP", {"hist": "H1", "at": len(h.entries)}, step_to_bytes(st))
            h.entries.append(Entry(st))
            h.cursor = len(h.entries)
            reg.next_seq = st.seq + 1
        j.append("CURSOR", {"hist": "H1", "cursor": 5})
        save_sidecar(reg, blend)
        j.append("SAVE", {"blend": blend})
        # ---- after the save: 3 more strokes (one with a TOPO step), truncate, cursor move
        tail = [_delta_step(6, "objA", rng), _topo_step(7, "objA", rng), _delta_step(8, "objA", rng)]
        for i, st in enumerate(tail):
            j.append("STEP", {"hist": "H1", "at": 5 + i}, step_to_bytes(st))
        j.append("TRUNC", {"hist": "H1", "keep": 7})
        j.append("CURSOR", {"hist": "H1", "cursor": 6})
        j.flush()
        # crash: half-written record at the tail
        off = j.append("STEP", {"hist": "H1", "at": 7}, step_to_bytes(_delta_step(9, "objA", rng)))
        j.flush()
        j._fh.close(); j._fh = None   # simulate process death (no clean close)
        os.truncate(jpath, off + 30)

        # "Last Saved"
        last = load_sidecar(blend)
        hl = last.histories["H1"]
        assert len(hl.entries) == 5 and hl.cursor == 5
        assert all(_steps_equal(e.load(), s) for e, s in zip(hl.entries, steps))

        # "Interrupted Session"
        rec = load_sidecar(blend)
        records = Journal(jpath).read()
        assert records[-1] == ("CURSOR", {"hist": "H1", "cursor": 6}, b"")
        n = replay(rec, records)
        assert n == 5, n
        hr = rec.histories["H1"]
        # the cut belongs to the step that was cut off with it: what it was to replace stays (#637)
        assert len(hr.entries) == 8, len(hr.entries)
        expect = steps + tail
        assert all(_steps_equal(e.load(), s) for e, s in zip(hr.entries, expect))
        assert hr.cursor == 5, "cursor must stay at the saved value"
        assert hr.stood == hr.entries[5].seq
        assert rec.next_seq > 8
        assert rec.by_object == {"objA": "H1"}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_replay_semantics():
    from hindsight.core.persist import replay
    from hindsight.core.registry import Registry
    from hindsight.core.step import step_to_bytes
    rng = np.random.default_rng(3)
    st = [_delta_step(i + 1, "objA", rng) for i in range(6)]
    recs = [
        ("META", {"hist": "H1", "members": ["objA", "objB"], "enabled": True, "morph_target": None, "objects": {}}, b""),
    ]
    recs += [("STEP", {"hist": "H1", "at": i}, step_to_bytes(st[i])) for i in range(4)]
    recs += [("STEP", {"hist": "H1", "at": 2}, step_to_bytes(st[4]))]      # undo x2 then stroke -> truncates
    reg = Registry()
    assert replay(reg, list(recs)) == 6          # no SAVE -> everything applied
    h = reg.histories["H1"]
    assert [e.meta["seq"] for e in h.entries] == [1, 2, 5]
    assert h.cursor == 0                          # new history: cursor untouched (0)
    assert list(h.members) == ["objA", "objB"]
    assert reg.by_object == {"objA": "H1", "objB": "H1"}
    assert reg.next_seq == 6

    # DROP decrements cursor, RESET clears, META updates flags, STEP for an unknown history creates it
    h.cursor = 3
    h.morph_target = 2
    more = [
        ("DROP", {"hist": "H1", "n": 2}, b""),
        ("META", {"hist": "H1", "members": ["objA", "objB"], "enabled": False, "morph_target": 1, "objects": {}}, b""),
        ("STEP", {"hist": "H9", "at": 0}, step_to_bytes(_delta_step(40, "objQ", rng))),
    ]
    assert replay(reg, more) == 3
    assert [e.meta["seq"] for e in h.entries] == [5]
    assert h.cursor == 1 and h.enabled is False and h.morph_target == 1
    h9 = reg.histories["H9"]
    assert list(h9.members) == ["objQ"] and reg.by_object["objQ"] == "H9" and len(h9.entries) == 1
    assert reg.next_seq == 41
    assert replay(reg, [("RESET", {"hist": "H1"}, b""), ("SAVE", {"blend": "x"}, b"")]) == 0  # after last SAVE: nothing
    assert len(h.entries) == 1
    assert replay(reg, [("SAVE", {"blend": "x"}, b""), ("RESET", {"hist": "H1"}, b"")]) == 1
    assert h.entries == [] and h.cursor == 0 and h.morph_target is None
    # "Record everything" switches (data adapters) are replayed too
    replay(reg, [("META_EVERYTHING", {"uid": "objA", "on": True}, b""),
                 ("META_EVERYTHING", {"uid": "objB", "on": True}, b""),
                 ("META_EVERYTHING", {"uid": "objB", "on": False}, b"")])
    assert reg.everything == {"objA"}, reg.everything


def _saved_history(n, cursor, uid="H1", obj="objA", first=1):
    """A registry as loaded from a file: one history of n steps saved at `cursor`."""
    from hindsight.core.history import History
    from hindsight.core.registry import Registry
    rng = np.random.default_rng(11)
    reg = Registry()
    h = History(uid, [obj])
    h.entries = [Entry(_delta_step(first + i, obj, rng)) for i in range(n)]
    h.cursor = cursor
    reg.histories[uid] = h
    reg.by_object[obj] = uid
    reg.next_seq = first + n
    return reg, h


def _step_rec(seq, at, uid="H1", obj="objA"):
    from hindsight.core.step import step_to_bytes
    return ("STEP", {"hist": uid, "at": at}, step_to_bytes(_delta_step(seq, obj, np.random.default_rng(seq))))


def _seqs(h):
    return [e.meta["seq"] for e in h.entries]


def _numbered(seq, at, no, after, s="s1", **more):
    rtype, header, payload = _step_rec(seq, at)
    return rtype, {**header, "s": s, "no": no, "after": after, "under": 0, **more}, payload


def _replayed(*records):
    from hindsight.core.persist import replay
    reg, h = _saved_history(5, 5)
    reg.save_id = "X"
    replay(reg, [("SAVE", {"save_id": "X", "s": "s1"}, b""), *records])
    return _seqs(h)


def test_a_missing_record_ends_only_what_stands_on_it():
    """#637: record 2 (step 7) is missing. Step 8 stood on it and stays out; from step 6, where the person went back to, it goes on."""
    six, eight = _numbered(6, 5, 1, 5), _numbered(8, 7, 3, 7)
    assert _replayed(six, eight) == [1, 2, 3, 4, 5, 6], _replayed(six, eight)
    on = _replayed(six, eight, _numbered(9, 6, 4, 6), _numbered(10, 7, 5, 9))
    assert on == [1, 2, 3, 4, 5, 6, 9, 10], on


def _on_file(recs, gone=0):
    from hindsight.core.persist import replay
    reg = _saved_history(3, 3)
    reg = reg[0] if isinstance(reg, tuple) else reg
    h = reg.histories["H1"]
    if gone:                            # as persist._put_history leaves it when a step before the saved state is damaged
        h.entries, h.cursor, h.gone = h.entries[gone:], h.cursor - gone, gone
    replay(reg, [("SAVE", {"s": "s1"}, b""), *recs])
    return _seqs(h), h.branch is not None, bool(reg.replay_report["stopped"])


def test_left_without_saving_on_a_full_disk():
    """#637: META "left" had no room, so it stands in "last": the saved steps stay, and no step of that session comes back.
    Not when the session went on after it."""
    def last(no, end):
        return "META", {"last": f"{no:06d}", "end": end}, b""
    branch, after = _numbered(4, 1, 1, 1), _numbered(5, 2, 2, 4)
    again = [("META", {"resync": True, "s": "s2", "had": 1}, b""), last(0, "0"), _numbered(6, 3, 1, 3, s="s2")]
    for end in "12":
        left = "META", {"left": True, **({"script": True} if end == "2" else {})}, b""
        assert _on_file([last(1, end), branch]) == _on_file([last(0, "0"), branch, left]) == ([1, 2, 3], False, True), end
        assert _on_file([last(1, end), branch, *again]) == _on_file([last(0, "0"), branch, left, *again]) == ([1, 2, 3, 6], False, False), end
        assert _on_file([last(1, end), branch, after]) == ([1, 2, 3], True, False), end
    assert _on_file([last(0, "0"), branch]) == ([1, 2, 3], True, False)


def test_a_step_on_a_damaged_saved_state():
    """#637: the file's last step before the save can't be read. What was made straight on the saved state plays on it; what
    stands on another step that is gone doesn't, nor what follows that."""
    straight = _numbered(4, 3, 1, 3)
    assert _on_file([straight], 3) == ([4], False, False)
    assert _on_file([straight, _numbered(5, 4, 2, 4)], 3) == ([4, 5], False, False)
    assert _on_file([_numbered(4, 2, 1, 2), _numbered(5, 3, 2, 4)], 3) == ([], False, True)
    assert _on_file([straight, _numbered(5, 0, 2, 0)], 3) == ([4], False, True)
    behind = _numbered(5, 3, 2, 3)           # record 1 is missing; it says itself that it was made on the saved state
    assert _on_file([behind], 3) == ([5], False, True)
    old = behind[0], {k: v for k, v in behind[1].items() if k != "under"}, behind[2]
    assert _on_file([old], 3) == ([], False, True), "without its place in the file nobody can tell"


def test_a_step_made_below_the_first_step_that_is_here():
    """#640: the file's first step can't be read any more, a record had no room, and the person made a step at the start: its place
    is gone. It is left out and said, never put behind the file's steps; a cut there takes none of them."""
    at_start = _numbered(5, 0, 2, 0, lost={"H1": 3})
    assert _on_file([at_start]) == ([1, 2, 3], True, False), _on_file([at_start])                 # all of the file's steps are here
    cut = ("TRUNC", {"hist": "H1", "keep": 0, "after": 0, "under": 0, "s": "s1", "lost": {"H1": 3}, "alone": True}, b"")
    for recs in ([at_start], [cut, at_start]):
        assert _on_file(recs, gone=1) == ([2, 3], False, True), (len(recs), _on_file(recs, gone=1))
    assert _on_file([cut], gone=1)[0] == [2, 3]


def _two_objects():
    from hindsight.core.history import History
    reg, h = _saved_history(2, 2)
    h2 = reg.histories["H2"] = History("H2", ["objB"])
    reg.by_object["objB"] = "H2"
    h2.entries, h2.cursor = [Entry(_delta_step(3, "objB", np.random.default_rng(3)))], 1
    return reg, h, h2


def test_a_saved_step_stays_when_the_operation_that_cut_it_is_not_all_there():
    """#640: one operation on several objects lost its step on B (it stands on one that is missing), so it is taken from A
    too: nothing replaces the file's later steps then, and they stay. The person's own "Delete later steps" counts."""
    from hindsight.core.persist import replay

    def step(seq, no, uid, at, after, op=None):
        s = _delta_step(seq, {"H1": "objA", "H2": "objB", "H3": "objC"}[uid], np.random.default_rng(seq))
        s.extra = {**(s.extra or {}), **({"op": op} if op else {})}
        return "STEP", {"hist": uid, "s": "s1", "no": no, "at": at, "after": after, "under": 0}, step_to_bytes(s)

    def cut(uid, keep, **more):
        return "TRUNC", {"hist": uid, "keep": keep, **more}, b""

    def played(n, *recs):
        reg, h = _saved_history(n, n)
        for uid, obj, seq in ("H2", "objB", 31), ("H3", "objC", 32):
            x = reg.histories[uid] = History(uid, [obj])
            x.entries, x.cursor, reg.by_object[obj] = [Entry(_delta_step(seq, obj, np.random.default_rng(seq)))], 1, uid
        reg.save_id, reg.next_seq = "X", 40
        replay(reg, [("SAVE", {"save_id": "X", "s": "s1", "ties": 1}, b""), *recs])
        for x in reg.histories.values():
            if x.branch:
                x.take_branch()
        return [_seqs(x) for x in reg.histories.values()], reg.replay_report["stopped"]
    from hindsight.core.history import History
    from hindsight.core.step import step_to_bytes
    a, b, c = step(41, 2, "H1", 1, 1, 41), step(42, 3, "H2", 2, 40, 41), step(43, 4, "H3", 1, 32, 41)      # 40, on B, is missing
    ok = step(42, 3, "H2", 1, 31, 41)
    alone = cut("H1", 1, alone=True)
    for name, n, recs, want in (
            ("two objects", 2, (cut("H1", 1), a, b), [[1, 2], [31], [32]]),
            ("three", 2, (cut("H1", 1), a, b, c), [[1, 2], [31], [32]]),
            ("five later steps", 6, (cut("H1", 1), a, b), [[1, 2, 3, 4, 5, 6], [31], [32]]),
            ("both lose it", 2, (cut("H1", 1), step(41, 2, "H1", 2, 39, 41), b), [[1, 2], [31], [32]]),
            ("A only cut, by an operation on B and C", 2, (cut("H1", 1), b, c), [[1, 2], [31], [32]]),
            ("A's own step is missing", 2, (cut("H1", 1), step(42, 3, "H2", 1, 31)), [[1, 2], [31, 42], [32]]),
            ("all there", 2, (cut("H1", 1), a, ok), [[1, 41], [31, 42], [32]]),
            ("deleted", 2, (alone,), [[1], [31], [32]]),
            ("deleted, then the operation", 2, (alone, a, b), [[1], [31], [32]]),
            ("the operation, then deleted", 2, (cut("H1", 1), a, b, alone), [[1], [31], [32]]),
            ("deleted, a stroke, then the operation", 2, (alone, step(38, 1, "H1", 1, 1), cut("H1", 1), a, b), [[1], [31], [32]]),
            ("deleted, then lower", 4, (cut("H1", 3, alone=True), cut("H1", 1), a, b), [[1, 2, 3], [31], [32]]),
            ("deleted, a stroke, then lower", 4, (cut("H1", 3, alone=True), step(38, 1, "H1", 3, 3), cut("H1", 1), a, b), [[1, 2, 3], [31], [32]]),
            ("deleted twice, then lower", 4, (cut("H1", 3, alone=True), cut("H1", 2, alone=True), cut("H1", 1), a, b), [[1, 2], [31], [32]]),
            ("replaced twice", 2, (cut("H1", 1), step(38, 1, "H1", 1, 1), cut("H1", 1), a, b), [[1, 2], [31], [32]])):
        got, told = played(n, *recs)
        assert got == want, (name, got, want)
        assert b not in recs or sum(told.values()), (name, "nothing is said")


def test_a_deletion_counts_in_the_session_that_made_it_and_after_its_crash_only():
    """#640: "Delete later steps", then that session is over: closed without saving, or crashed and the next one went on
    from the file's own steps. An operation on two objects that lost a step there cuts none of the file's steps."""
    from hindsight.core.history import History
    from hindsight.core.persist import replay
    from hindsight.core.step import step_to_bytes

    def step(seq, no, uid, at, after, s="s1", op=None):
        x = _delta_step(seq, {"H1": "objA", "H2": "objB"}[uid], np.random.default_rng(seq))
        x.extra = {**(x.extra or {}), **({"op": op} if op else {})}
        return "STEP", {"hist": uid, "s": s, "no": no, "at": at, "after": after, "under": 0}, step_to_bytes(x)

    def cut(keep, s="s1", **more):
        return "TRUNC", {"hist": "H1", "keep": keep, "s": s, **more}, b""

    def opened(n, had=0):
        return "META", {"resync": True, "s": f"s{n}", "from": [f"s{n - 1}", "X"], "had": had, "ties": 1}, b""

    def lost(s, no):                                 # one operation on both objects: 40, on B, is missing
        return cut(1, s), step(41, no, "H1", 1, 1, s, 41), step(42, no + 1, "H2", 2, 40, s, 41)

    def left(n, **more):
        return "META", {"left": True, "s": f"s{n}", **more}, b""

    def taken(n):
        return "META", {"hist": "H1", "branch": True, "s": f"s{n}"}, b""
    alone, all5 = cut(3, alone=True), [1, 2, 3, 4, 5]
    own = cut(1, "s2"), step(42, 2, "H2", 2, 40, "s2", 41)         # its step on A is missing too
    hurt = cut(1), step(41, 1, "H1", 1, 1, op=41), ("STEP", {**step(42, 2, "H2", 1, 31, op=41)[1], "tied": ["H1"]}, b"x")
    unopened = [(r, {**x, "from": ["s1", "X"]}, b) for r, x, b in (step(38, 1, "H1", 5, 5, "s2"), *lost("s2", 2))]

    def played(recs, saved=5):
        reg, h = _saved_history(5, saved)
        x = reg.histories["H2"] = History("H2", ["objB"])
        x.entries, x.cursor, reg.by_object["objB"] = [Entry(_delta_step(31, "objB", np.random.default_rng(31)))], 1, "H2"
        reg.save_id, reg.next_seq = "X", 40
        replay(reg, [("SAVE", {"save_id": "X", "s": "s1", "ties": 1}, b""), *recs])
        return h
    wrong = []
    for name, recs, want in (
            ("the same session", (alone, *lost("s1", 2)), [1, 2, 3]),
            ("closed", (alone, left(1)), all5),
            ("closed, opened", (alone, left(1), opened(2)), all5),
            ("closed, opened, an operation", (alone, left(1), opened(2), *lost("s2", 2)), all5),
            ("closed, opened, no step of it on A", (alone, left(1), opened(2), *own), all5),
            ("crash, opened", (alone, opened(2, 1)), [1, 2, 3]),
            ("crash, the file's steps, an operation",
             (alone, opened(2, 1), step(38, 1, "H1", 5, 5, "s2"), *lost("s2", 3)), [*all5, 38]),
            ("the same, the record of that opening is missing", (alone, *unopened), [*all5, 38]),
            ("crash, the file's steps, no step of it on A", (alone, opened(2, 1), *own), all5),
            ("crash, brought back, an operation", (alone, opened(2, 1), taken(2), *lost("s2", 2)), [1, 2, 3]),
            ("crash, brought back, crash, an operation",
             (alone, opened(2, 1), taken(2), opened(3, 1), taken(3), *lost("s3", 2)), [1, 2, 3]),
            ("crash, brought back, deleted again",
             (alone, opened(2, 1), taken(2), cut(2, "s2", alone=True), *lost("s2", 2)), [1, 2]),
            ("crash, brought back, closed, an operation",
             (alone, opened(2, 1), taken(2), left(2), opened(3), *lost("s3", 2)), all5),
            ("crash, the file's steps, deleted there",
             (alone, opened(2, 1), cut(4, "s2", alone=True), step(38, 1, "H1", 4, 4, "s2"), *lost("s2", 3)), [1, 2, 3, 4]),
            ("crash, a script that deletes and ends",
             (alone, opened(2, 1), cut(2, "s2", alone=True), left(2, script=True), opened(3, 1), taken(3), *lost("s3", 2)), [1, 2, 3]),
            ("a damaged record", (alone, *hurt), [1, 2, 3])):
        h = played(recs)
        if h.branch:
            h.take_branch()
        if _seqs(h) != want:
            wrong.append((name, _seqs(h), want))
    # Saved with the slider at 3 of 5, step 5 deleted: the slider stays at 3, where the mesh is
    h = played((cut(4, alone=True), *lost("s1", 1)), 3)
    if (h.cursor, _seqs(h), h.branch) != (3, [1, 2, 3, 4], None):
        wrong.append(("the slider before the file's last steps", h.cursor, _seqs(h), h.branch))
    assert not wrong, "\n".join(map(str, wrong))


def test_an_error_nobody_foresaw_costs_only_its_history():
    from hindsight.core.persist import replay
    save = ("SAVE", {"s": "s1", "ties": 1}, b"")
    b = _step_rec(6, 1, "H2", "objB")
    b = b[0], {**b[1], "s": "s1", "no": 3, "after": 3, "under": 0}, b[2]
    for bad in (("RESET", {"hist": "H2", "at": "x", "s": "s1", "no": 2, "under": 0}, b""),
                ("CURSOR", {"hist": "H2", "cursor": "x", "s": "s1"}, b"")):
        reg, h, h2 = _two_objects()
        replay(reg, [save, _numbered(4, 2, 1, 2), bad, b, _numbered(7, 3, 4, 4)])
        assert (_seqs(h), _seqs(h2)) == ([1, 2, 4, 7], [3]), (bad[0], _seqs(h), _seqs(h2))
        assert reg.replay_report["damaged"] == {"H2": 1} and reg.replay_hurt, reg.replay_report


def test_an_error_nobody_foresaw_is_counted():
    """#640: a step it happened in is told as missing; the record counts as damaged, for the next "resync" too, and as read."""
    from hindsight.core.persist import replay
    hurt = set()
    for bad, told in (((*_numbered(4, 2, 1, 2)[:2], 5), {"H1": 1}), (("CURSOR", {"hist": "H2", "cursor": "x", "s": "s1"}, b""), {})):
        reg, _h, _h2 = _two_objects()
        n = replay(reg, [("SAVE", {"s": "s1", "ties": 1}, b""), bad])
        assert (n, reg.replay_report.get("damaged")) == (1, told), (bad[0], n, reg.replay_report)
        hurt.add(reg.replay_hurt)
    assert len(hurt) == 2 and 0 not in hurt, hurt

    class Full(dict):
        def get(self, k, *d):
            if k == "damaged":
                raise MemoryError
            return super().get(k, *d)
    try:
        replay(_two_objects()[0], [("SAVE", {"s": "s1", "ties": 1}, b""), ("META", Full(resync=True, s="s1", had=1, ties=1), b"")])
    except MemoryError:
        return                  # no damage: the whole record is kept, for when there is room
    raise AssertionError("no memory was taken for a damaged record")


def test_deleted_steps_are_counted_and_the_last_one_named():
    """#640: a step made right after Delete earlier steps stands on the last of them ("after")."""
    _reg, h = _saved_history(3, 3)
    seqs = _seqs(h)
    h.drop_oldest(2)
    assert (h.gone, h.below) == (2, seqs[1]), (h.gone, h.below, seqs)


def test_an_error_in_a_record_nobody_can_place_stops_an_older_record():
    """#640: a damaged record that names no history and whose step can't be read. An older build's steps don't say what they
    stand on: none is played after it, and it is said. The same when a "resync" fails. This version's go on where they fit,
    but not where a step was on data with more users."""
    from zlib import crc32
    from hindsight.core.persist import replay
    body = bytes(8)
    bad = ("DAMAGED", {"head": bytes(40), "raw": bytes(40)}, b"HSS3" + crc32(body).to_bytes(4, "little") + body)

    class Fails(dict):
        def get(self, k, *d):
            return 1 // 0 if k == "damaged" else super().get(k, *d)
    again = ("META", Fails(resync=True, s="s1", had=1), b"")
    old, new, b = {"s": "s1"}, {"s": "s1", "ties": 1}, _step_rec(6, 1, "H2", "objB")
    data = _numbered(4, 2, 1, 2, tied=["data 1"])
    for n, (save, recs, want) in enumerate((
            (old, [_step_rec(4, 2), bad, b, _step_rec(7, 3)], ([1, 2, 4], [3])),
            (old, [_step_rec(4, 2), again, b, _step_rec(7, 3)], ([1, 2, 4], [3])),
            (new, [data, bad, _numbered(7, 3, 3, 4)], ([1, 2, 4], [3])),
            (new, [_numbered(4, 2, 1, 2), bad, _numbered(7, 3, 3, 4)], ([1, 2, 4, 7], [3])))):
        reg, h, h2 = _two_objects()
        replay(reg, [("SAVE", save, b""), *recs])
        assert (_seqs(h), _seqs(h2)) == want, (n, _seqs(h), _seqs(h2))
        assert "" in reg.replay_report["damaged"] and reg.replay_hurt, (n, reg.replay_report)


def test_a_mark_of_a_newer_version_asks_for_an_update():
    """#640: "members" above NEWER is a later build's: not read as damage of one history, the record is kept for that build."""
    from hindsight.core.persist import NEWER, replay
    from hindsight.core.step import UnknownEncoding
    save = ("SAVE", {"s": "s1", "ties": 1}, b"")
    for mark in (NEWER, NEWER + 1):
        reg, h, _h2 = _two_objects()
        try:
            replay(reg, [save, ("META", {"s": "s1", "hist": "H2", "members": mark}, b""), _numbered(4, 2, 1, 2)])
            assert mark == NEWER and _seqs(h) == [1, 2, 4], (mark, _seqs(h), reg.replay_report)
        except UnknownEncoding:
            assert mark > NEWER


def test_a_step_after_a_join_that_never_happened():
    """#640: the join's last record is damaged, so the histories are as before it, and so are the places of their steps."""
    from hindsight.core.persist import replay
    save = ("SAVE", {"s": "s1", "ties": 1}, b"")
    resets = [("RESET", {"hist": u, "s": "s1", "no": n, "under": 0}, b"") for n, u in ((2, "H2"), (3, "H1"))]
    put = [_numbered(q, i, 4 + i, a) for i, (q, a) in enumerate(((1, 0), (3, 1), (2, 3), (4, 2)))]
    recs = [save, _numbered(4, 2, 1, 2), *resets, *put, (*_numbered(5, 4, 8, 4)[:2], b"no step")]
    reg, h, h2 = _two_objects()
    replay(reg, recs)
    assert (_seqs(h), _seqs(h2)) == ([1, 2, 4], [3]), (_seqs(h), _seqs(h2))
    again = ("META", {"resync": True, "s": "s2", "had": 8, "ties": 1, "damaged": reg.replay_hurt}, b"")
    reg, h, h2 = _two_objects()
    replay(reg, [*recs, again, _numbered(6, 3, 1, 4, s="s2")])
    assert (_seqs(h), _seqs(h2)) == ([1, 2, 4, 6], [3]), (_seqs(h), _seqs(h2), reg.replay_report)


def test_a_join_whose_first_records_are_missing_beside_a_damaged_step():
    """#637: H1 (steps 2 and 3, 2 can't be read) took in H2 (step 1). RESET and the first step put back are missing. Step 2 put
    back stands on step 1, H2's: it is not played on the file's step 3, neither when step 1 can be read nor when it can't."""
    from hindsight.core.history import History
    from hindsight.core.persist import replay
    for damaged in (False, True):
        reg, h = _saved_history(2, 2, first=2)
        h.entries, h.cursor, h.gone = h.entries[1:], 1, 1
        h2 = reg.histories["H2"] = History("H2", ["objB"])
        reg.by_object["objB"] = "H2"
        h2.entries, h2.cursor, h2.gone = ([], 0, 1) if damaged else ([Entry(_delta_step(1, "objB", np.random.default_rng(1)))], 1, 0)
        reg.load_report = {"damaged": [{"uid": u} for u in (("H1", "H2") if damaged else ("H1",))]}
        replay(reg, [("SAVE", {"s": "s1"}, b""), _numbered(2, 1, 3, 1), _numbered(3, 2, 4, 2)])
        assert _seqs(h) == [3] and h.branch is None and reg.replay_report["stopped"].get("H1"), damaged


def test_earlier_steps_deleted_with_a_damaged_one_among_them():
    """#637: the file's first steps can't be read, "Delete earlier steps" after the save. The first it deleted are those that
    are gone already: no step it left is dropped, and a stroke plays only on the shape it was made on."""
    def drop(n):
        return "DROP", {"hist": "H1", "n": n, "s": "s1", "no": 1, "under": n}, b""
    assert _on_file([drop(1), _numbered(4, 2, 2, 3, under=1)], 1) == ([2, 3, 4], False, False)       # 1 can't be read, 1 deleted
    assert _on_file([drop(2), _numbered(4, 1, 2, 3, under=2)], 1) == ([3, 4], False, False)
    assert _on_file([drop(1), _numbered(4, 2, 2, 3, under=1)], 2) == ([3, 4], False, False)
    assert _on_file([drop(1), _numbered(4, 2, 2, 3, under=1)], 3) == ([4], False, False)
    assert _on_file([drop(3), _numbered(4, 0, 2, 0, under=3)], 1) == ([4], False, False)
    assert _on_file([_numbered(4, 3, 1, 3), ("DROP", {"hist": "H1", "n": 2, "s": "s1", "no": 2, "under": 2}, b""), _numbered(5, 2, 3, 4, under=2)], 1) == (
        [3, 4, 5], False, False)
    first = _numbered(4, 0, 1, 0)                                                           # before every step
    assert _on_file([first], 1) == ([2, 3], False, True), "a shape at a place it never had"
    assert _on_file([drop(1), _numbered(4, 0, 2, 0, under=1)], 1) == ([2, 3], True, False)
    again = [("META", {"resync": True, "s": "s2", "had": 0}, b""), _numbered(4, 0, 1, 0, s="s2", under=1)]
    assert _on_file(again, 1) == ([2, 3], True, False), "the next session counts from what it opened with"


def test_a_field_of_a_wrong_type_costs_no_step():
    """#637: a changed record. A value no Hindsight writes there reads as "some steps are missing": everything there is plays and it is told."""
    from hindsight.core.persist import replay
    six, seven = _numbered(6, 5, 1, 5), _numbered(7, 6, 2, 6)

    def on(rec, **field):
        return rec[0], dict(rec[1], **field), rec[2]
    places = {
        "last": lambda v: [("META", {"last": v}, b""), six, seven],
        "had": lambda v: [six, ("META", {"resync": True, "s": "s2", "had": v}, b""), _numbered(7, 6, 1, 6, s="s2")],
        "had, a branch": lambda v: [_numbered(6, 2, 1, 2), ("META", {"resync": True, "s": "s2", "had": v}, b""),
                                    ("META", {"hist": "H1", "branch": True, "members": 2, "s": "s2"}, b""), _numbered(7, 3, 1, 6, s="s2")],
        "no": lambda v: [on(six, no=v), seven],
        "after": lambda v: [six, on(seven, after=v)],
        "lost": lambda v: [six, on(seven, lost=v)],
        "from": lambda v: [six, on(seven, **{"from": v})],
        "s": lambda v: [six, ("META", {"resync": True, "s": v, "had": 1}, b""), _numbered(7, 6, 1, 6, s=v)],
        "left": lambda v: [_numbered(6, 2, 1, 2), _numbered(7, 3, 2, 6), ("META", {"left": v}, b"")],
        "script": lambda v: [six, seven, ("META", {"left": True, "script": v}, b"")],
        "alone": lambda v: [six, seven, ("TRUNC", {"hist": "H1", "keep": 6, "after": 6, "s": "s1", "no": 3, "alone": v}, b"")],
        "stuck": lambda v: [six, seven, ("META", {"hist": "H1", "stuck": v}, b"")],
        "branch": lambda v: [six, seven, ("META", {"hist": "H1", "branch": v, "members": 2}, b"")]}
    right = {"last": (None, "000002"), "lost": ({"H1": -1}, {})}
    quiet = {"from", "s", "script", "stuck", "branch"}      # these raise nothing: compared, or only yes or no
    values = ([1], [], {}, {"a": "b"}, {"H1": "x"}, {"H1": [1]}, {"H1": None}, "x", "", "1" * 5000, "\u00b2", 1.5, True, False, None,
              json.loads("1e999"), json.loads("NaN"))
    wrong, n = [], 0
    for name, records in places.items():
        for v in values:
            if v in right.get(name, ()) or name in ("left", "alone") and v is True or name == "s" and v != v:
                continue
            n += 1
            reg, h = _saved_history(5, 5)
            reg.save_id = "X"
            try:
                replay(reg, [("SAVE", {"save_id": "X", "s": "s1"}, b""), *records(v)])
            except Exception as e:
                wrong.append(f"{name} {str(v)[:20]!r}: {e!r}"[:150])
                continue
            got = [e.seq for e in (h.branch or (0, h.entries))[1]]
            if got != ([1, 2, 6, 7] if name in ("left", "had, a branch") else [1, 2, 3, 4, 5, 6, 7]):
                wrong.append(f"{name} {str(v)[:20]!r}: steps {got}")
            elif name not in quiet and not reg.replay_report["stopped"]:
                wrong.append(f"{name} {str(v)[:20]!r}: not told")
    print(f"RESULT {n - len(wrong)} of {n} wrong types safe")
    assert not wrong, "\n".join(wrong)


def test_steps_after_a_missing_drop_are_kept():
    """#637: Delete earlier steps took three away and its record is missing: the next steps count from the new start and stand on step 5."""
    got = _replayed(_numbered(6, 2, 2, 5), _numbered(7, 3, 3, 6))
    assert got == [1, 2, 3, 4, 5, 6, 7], got


def test_where_it_stood_counts_a_missing_drop():
    """#671: as above, then the slider at 3 of what was left: that is step 6 here."""
    from hindsight.core.persist import replay
    reg, h = _saved_history(5, 5)
    reg.save_id = "X"
    replay(reg, [("SAVE", {"save_id": "X", "s": "s1"}, b""), _numbered(6, 2, 2, 5), _numbered(7, 3, 3, 6),
                 ("CURSOR", {"hist": "H1", "cursor": 3}, b"")])
    assert h.stood == 6, h.stood


def test_a_session_takes_over_a_record_only_at_the_same_save():
    """#637: two Blenders, one record. The other one's steps count when it went on from this session at this save, not at another."""
    mine = _numbered(6, 5, 1, 5)
    for save, want in ("X", [1, 2, 3, 4, 5, 6, 7]), ("Y", [1, 2, 3, 4, 5, 6]):
        got = _replayed(mine, _numbered(7, 6, 1, 6, s="s2", **{"from": ["s1", save]}))
        assert got == want, (save, got)


def test_replay_keeps_the_saved_state_through_drops():
    """D77: the session dropped more of the oldest steps than lie before the saved state. The file's
    mesh is the state at the saved cursor, so the steps after it must stay."""
    from hindsight.core.persist import replay
    # saved [1..5] at 5; six strokes with a cap of 5 steps: the session ends with [7..11]
    reg, h = _saved_history(5, 5)
    recs = []
    for seq in range(6, 12):
        recs += [_step_rec(seq, 5), ("DROP", {"hist": "H1", "n": 1}, b"")]
    replay(reg, recs)
    assert _seqs(h) == [6, 7, 8, 9, 10, 11] and h.cursor == 0, (_seqs(h), h.cursor)
    assert reg.replay_report == {"stopped": {}}
    # saved [1..5] at 2 (scrubbed back); the session goes to 5, records 6, drops 3
    reg, h = _saved_history(5, 2)
    replay(reg, [("CURSOR", {"hist": "H1", "cursor": 5}, b""), _step_rec(6, 5),
                 ("DROP", {"hist": "H1", "n": 3}, b""),
                 _step_rec(7, 3),                           # at the session's position 3: after 6
                 ("TRUNC", {"hist": "H1", "keep": 3}, b""),  # the session's [4, 5, 6]: step 7 goes
                 _step_rec(8, 3)])
    assert _seqs(h) == [3, 4, 5, 6, 8] and h.cursor == 0, (_seqs(h), h.cursor)
    # a morph target follows: the session's index plus the steps kept; gone when the session dropped it
    reg, h = _saved_history(5, 2)
    h.morph_target = 4
    replay(reg, [("DROP", {"hist": "H1", "n": 3}, b"")])
    assert _seqs(h) == [3, 4, 5] and h.cursor == 0 and h.morph_target == 2, (_seqs(h), h.morph_target)
    reg, h = _saved_history(5, 2)
    h.morph_target = 2
    replay(reg, [("DROP", {"hist": "H1", "n": 4}, b"")])
    assert _seqs(h) == [3, 4, 5] and h.morph_target is None, (_seqs(h), h.morph_target)
    reg, h = _saved_history(5, 2)
    h.morph_target = 2
    replay(reg, [("DROP", {"hist": "H1", "n": 4}, b""),
                 ("META", {"hist": "H1", "members": ["objA"], "enabled": True, "morph_target": 1}, b"")])
    assert _seqs(h) == [3, 4, 5] and h.morph_target == 3, (_seqs(h), h.morph_target)


def test_replay_stops_where_the_saved_state_is_left_behind():
    """D79: a step recorded after the history was cleared somewhere else starts from a mesh the file doesn't hold. The
    history keeps what it had; the rest is counted. One recorded below the saved cursor can be reached, back through the
    file's own steps (#637, D78 said it can't): it is in h.branch, with the steps dropped there."""
    from hindsight.core.persist import replay
    reg, h = _saved_history(5, 5)
    n = replay(reg, [("CURSOR", {"hist": "H1", "cursor": 2}, b""), ("TRUNC", {"hist": "H1", "keep": 2}, b""),
                     _step_rec(6, 2), _step_rec(7, 3), ("DROP", {"hist": "H1", "n": 1}, b""),
                     ("CURSOR", {"hist": "H1", "cursor": 3}, b"")])
    assert _seqs(h) == [1, 2, 3, 4, 5] and h.cursor == 5, (_seqs(h), h.cursor)
    assert reg.replay_report == {"stopped": {}} and n == 6, (reg.replay_report, n)
    assert h.branch[0] == 2 and [e.seq for e in h.branch[1]] == [1, 2, 6, 7], h.branch
    assert reg.next_seq == 8
    # the same without a TRUNC record (a STEP below the cursor replaces what follows)
    reg, h = _saved_history(5, 4)
    replay(reg, [_step_rec(6, 3)])
    assert _seqs(h) == [1, 2, 3, 4, 5] and h.cursor == 4 and reg.replay_report == {"stopped": {}}
    assert h.branch[0] == 3 and [e.seq for e in h.branch[1]] == [1, 2, 3, 6], h.branch
    # the person left without saving: not followed, and counted
    reg, h = _saved_history(5, 4)
    replay(reg, [_step_rec(6, 3), ("META", {"left": True}, b"")])
    assert _seqs(h) == [1, 2, 3, 4, 5] and h.branch is None and reg.replay_report == {"stopped": {"H1": 1}}
    # a cut that is all the person did counts, one whose step never came doesn't
    for alone, want in ((True, [1, 2, 3, 4]), (False, [1, 2, 3, 4, 5])):
        reg, h = _saved_history(5, 4)
        replay(reg, [("TRUNC", {"hist": "H1", "keep": 4, "alone": alone}, b"")])
        assert _seqs(h) == want, (alone, _seqs(h))
    # at the saved cursor itself: only steps ahead of the saved state go
    reg, h = _saved_history(5, 4)
    replay(reg, [_step_rec(6, 4)])
    assert _seqs(h) == [1, 2, 3, 4, 6] and h.cursor == 4 and reg.replay_report == {"stopped": {}}
    # cleared at the saved state: later steps start from the file's mesh
    reg, h = _saved_history(3, 3)
    replay(reg, [("RESET", {"hist": "H1", "at": 3}, b""), _step_rec(4, 0), _step_rec(5, 1)])
    assert _seqs(h) == [4, 5] and h.cursor == 0 and reg.replay_report == {"stopped": {}}
    # cleared somewhere else (with the cursor in the record, or known from a CURSOR record)
    for recs in ([("RESET", {"hist": "H1", "at": 1}, b"")],
                 [("CURSOR", {"hist": "H1", "cursor": 1}, b""), ("RESET", {"hist": "H1"}, b"")]):
        reg, h = _saved_history(3, 3)
        replay(reg, recs + [_step_rec(4, 0), _step_rec(5, 1)])
        assert _seqs(h) == [] and h.cursor == 0 and reg.replay_report == {"stopped": {"H1": 2}}, _seqs(h)


def test_a_branch_an_older_version_left_out_stays_out():
    """#637: an older version opened the file without the branch and went on from the saved state. Its "resync" has no
    "had"; 1.x wrote none, and no session in its SAVE."""
    from hindsight.core.persist import replay
    _t, head, step = _step_rec(6, 2)
    old, new = ("SAVE", {"blend": "x"}, b""), ("SAVE", {"blend": "x", "s": "s1"}, b"")
    first, six = ("STEP", head, step), ("STEP", dict(head, s="s1"), step)
    had, none = ("META", {"resync": True, "s": "s2", "had": 0}, b""), ("META", {"resync": True, "s": "s2"}, b"")
    for what, recs, there, told in (("this version", [new, six], True, {}), ("opened again", [new, six, had], True, {}),
                                    ("older", [new, six, none], False, {}), ("1.x", [old, first], False, {"H1": 1}),
                                    ("1.x, opened again by this version", [old, first, had], False, {})):
        reg, h = _saved_history(5, 5)
        replay(reg, recs)
        assert _seqs(h) == [1, 2, 3, 4, 5] and h.cursor == 5 and (h.branch is not None) == there, (what, h, h.branch)
        assert reg.replay_report == {"stopped": told}, (what, reg.replay_report)


def test_closed_without_saving_after_a_join_or_earlier_steps_deleted_is_as_saved():
    """#670: every object has its own history again, without the join or a stroke of the other one, and names the file's places."""
    from hindsight.core.persist import replay
    left = ("META", {"left": True}, b"")
    reg, ha = _saved_history(2, 2, "HA", "objA")
    other, hb = _saved_history(1, 1, "HB", "objB", first=3)
    reg.histories["HB"], reg.by_object["objB"], reg.next_seq = hb, "HB", other.next_seq
    replay(reg, [_step_rec(5, 1, "HB", "objB"), ("RESET", {"hist": "HB"}, b""), ("META", {"hist": "HB", "members": []}, b""),
                 ("META", {"hist": "HA", "members": ["objA", "objB"], "enabled": True, "morph_target": None}, b""), ("RESET", {"hist": "HA"}, b""),
                 *(_step_rec(q, i, "HA", "objB" if q in (3, 5) else "objA") for i, q in enumerate((1, 2, 3, 5, 6))), left])
    assert (_seqs(ha), ha.cursor, _seqs(hb), hb.cursor) == ([1, 2], 2, [3], 1), (_seqs(ha), ha.cursor, _seqs(hb), hb.cursor)
    assert reg.by_object == {"objA": "HA", "objB": "HB"}, reg.by_object
    assert (ha.members, hb.members) == (["objA"], ["objB"]), (ha.members, hb.members)

    reg, h = _saved_history(3, 3)
    replay(reg, [("DROP", {"hist": "H1", "n": 2}, b""), left])
    assert (_seqs(h), h.cursor, h.gone, h.below) == ([1, 2, 3], 3, 0, 0), (_seqs(h), h.cursor, h.gone, h.below)


def test_replay_join_rewrite_and_resync():
    """D80, D81: a join writes RESET and then every step of the merged history again; the cursor goes
    after the steps that are part of the file. A "resync" record starts the bookkeeping again."""
    from hindsight.core.history import History
    from hindsight.core.persist import replay

    def two(a_seqs=(1, 2)):
        reg, ha = _saved_history(0, 0, "HA", "objA")
        rng = np.random.default_rng(5)
        ha.entries = [Entry(_delta_step(q, "objA", rng)) for q in a_seqs]
        ha.cursor = len(a_seqs)
        hb = History("HB", ["objB"])
        hb.entries = [Entry(_delta_step(3, "objB", rng))]             # step 3
        hb.cursor = 1
        reg.histories["HB"] = hb
        reg.by_object["objB"] = "HB"
        reg.next_seq = max(a_seqs + (3,)) + 1
        return reg, ha, hb

    def join(order, last):
        out = [("RESET", {"hist": "HB"}, b""), ("META", {"hist": "HB", "members": []}, b""),
               ("META", {"hist": "HA", "members": ["objA", "objB"], "enabled": True, "morph_target": None}, b""),
               ("RESET", {"hist": "HA"}, b"")]
        out += [_step_rec(seq, i, "HA", "objB" if seq in (3, 5) else "objA") for i, seq in enumerate(order)]
        return out + [_step_rec(last, len(order), "HA")]

    # a stroke on B that wasn't saved (5), then the join (6): steps 1, 2, 3 are the file's
    reg, ha, hb = two()
    replay(reg, [_step_rec(5, 1, "HB", "objB")] + join([1, 2, 3, 5], 6))
    assert _seqs(ha) == [1, 2, 3, 5, 6] and ha.cursor == 3, (_seqs(ha), ha.cursor)
    assert hb.entries == [] and reg.by_object["objB"] == "HA" and reg.replay_report == {"stopped": {}}
    # B was saved scrubbed back before its step 3 and the session went forward before the join. That
    # step sorts after the file's steps: the cursor goes before it
    reg, ha, hb = two()
    hb.cursor = 0
    replay(reg, [("CURSOR", {"hist": "HB", "cursor": 1}, b"")] + join([1, 2, 3], 6))
    assert _seqs(ha) == [1, 2, 3, 6] and ha.cursor == 2, (_seqs(ha), ha.cursor)
    # with a saved step of A after it (4), the file's steps aren't one run at the start of the merged
    # history: there is no position for the file's state, so the merged history is left out
    reg, ha, hb = two((1, 4))
    hb.cursor = 0
    replay(reg, [("CURSOR", {"hist": "HB", "cursor": 1}, b"")] + join([1, 3, 4], 6))
    assert _seqs(ha) == [] and ha.cursor == 0 and reg.replay_report == {"stopped": {"HA": 4}}, _seqs(ha)
    # steps ahead of A's saved state that the join removed first don't matter
    reg, ha, hb = two()
    ha.cursor = 1
    replay(reg, [("TRUNC", {"hist": "HA", "keep": 1}, b"")] + join([1, 3], 6))
    assert _seqs(ha) == [1, 3, 6] and ha.cursor == 2, (_seqs(ha), ha.cursor)

    # resync: the session after a recovery works on the recovered history, kept steps included
    reg, h = _saved_history(5, 5)
    first = []
    for seq in range(6, 12):
        first += [_step_rec(seq, 5), ("DROP", {"hist": "H1", "n": 1}, b"")]
    second = [("META", {"resync": True}, b""), ("CURSOR", {"hist": "H1", "cursor": 3}, b""),
              ("TRUNC", {"hist": "H1", "keep": 3}, b""), _step_rec(12, 3)]
    replay(reg, first + second)
    assert _seqs(h) == [6, 7, 8, 12] and h.cursor == 0, (_seqs(h), h.cursor)
    # and a history that had stopped is replayed again from there
    reg, h = _saved_history(5, 5)
    replay(reg, [("TRUNC", {"hist": "H1", "keep": 2}, b""), _step_rec(6, 2),
                 ("META", {"resync": True}, b""), _step_rec(7, 5)])
    assert _seqs(h) == [1, 2, 3, 4, 5, 7] and h.cursor == 5 and reg.replay_report == {"stopped": {}}


def test_replay_file_changed_without_hindsight():
    """D82, D83: what opening a file changed without Hindsight writes for recovery."""
    from hindsight.core.persist import replay
    # values: one step for them at load; the file's state is after it
    reg, h = _saved_history(2, 2)
    reg.saved = {"objA": {"mesh": "m0", "values": [["a", "p", 1]]}}
    replay(reg, [_step_rec(3, 2), ("META", {"hist": "H1", "file_at": 3}, b""),
                 ("META", {"saved": {"objA": {"mesh": "m0", "values": [["a", "p", 2]]}}}, b""),
                 _step_rec(4, 3)])
    assert _seqs(h) == [1, 2, 3, 4] and h.cursor == 3, (_seqs(h), h.cursor)
    assert reg.saved["objA"]["values"] == [["a", "p", 2]]
    # mesh: the history is cleared at load, with the fingerprint of the mesh as it is now
    reg, h = _saved_history(2, 2)
    reg.saved = {"objA": {"mesh": "m0", "values": [["a", "p", 1]]}}
    replay(reg, [("RESET", {"hist": "H1", "mesh": {"objA": "m1"}}, b""), _step_rec(3, 0)])
    assert _seqs(h) == [3] and h.cursor == 0
    assert reg.saved["objA"] == {"mesh": "m1", "values": [["a", "p", 1]]}, reg.saved


def test_embed_base64():
    from hindsight.core.persist import registry_to_bytes, registry_from_bytes
    reg, originals = _build_registry()
    s = base64.b64encode(registry_to_bytes(reg)).decode("ascii")
    assert isinstance(s, str)
    reg2 = registry_from_bytes(base64.b64decode(s.encode("ascii")))
    _assert_reg_matches(reg2, originals, reg)


def test_a_record_whose_header_is_no_object_does_not_stop_the_opening():
    import hindsight.core.journal as journal_mod
    """A header that is a number or a list, with a right checksum: the record still opens, and nothing is cut off."""
    for text in (b"7", b"[]", b"null", b'"x"'):
        path = os.path.join(tempfile.mkdtemp(), "a-b.hsj")
        j = journal_mod.Journal(path); j.append("STEP", {"seq": 1}, b"abc"); j.close()
        raw = journal_mod._HEAD.pack(journal_mod.MAGIC, journal_mod.RTYPES["STEP"], len(text), 0) + text
        with open(path, "ab") as fh:
            fh.write(raw + journal_mod._CRC.pack(journal_mod.crc32(raw) & 0xFFFFFFFF))
        size = os.path.getsize(path)
        for keep in (False, True):
            j = journal_mod.Journal(path, keep=keep)
            assert [r[0] for r in j.read()] == ["STEP", "DAMAGED"], text       # said, not passed over
            j.close()
            assert os.path.getsize(path) == size, text


def slow_records(kind, n=100_000, steps=300):
    """A crash record of n small records nobody's session makes, on a file of `steps` steps."""
    reg, h = _saved_history(steps, steps)
    _t, head, step = _step_rec(steps + 1, steps // 2)
    if kind == "branches":          # a branch, steps dropped, opened again, over and over
        new = ("STEP", head, step), ("DROP", {"hist": "H1", "n": 0}, b""), ("META", {"resync": True, "had": 0}, b"")
        return reg, h, [new[i % 3] for i in range(n)]
    if kind == "stands on nothing":
        return reg, h, [("TRUNC", {"hist": "H1", "keep": steps, "after": 10**6 + i}, b"") for i in range(n)]
    if kind == "numbers left out":
        own = [("META", {"hist": f"X{i}", "members": [f"o{i}"]}, b"") for i in range(n // 4)]
        return reg, h, own + [("DROP", {"hist": "H1", "n": 0, "no": 2 * i + 2}, b"") for i in range(n - len(own))]
    if kind == "left":              # by a script that went on with a crash's branch
        crash = [("STEP", head, step), ("META", {"resync": True, "had": 0}, b"")]
        new = ("META", {"hist": "H1", "branch": True}, b""), ("META", {"left": True, "script": True}, b""), ("META", {"resync": True, "had": 0}, b"")
        return reg, h, crash + [new[i % 3] for i in range(n - 2)]


def test_records_nobody_makes_dont_hold_the_opening_up():
    from hindsight.core.persist import replay
    for kind in ("branches", "stands on nothing", "numbers left out", "left"):
        reg, h, recs = slow_records(kind)
        t = time.perf_counter()
        replay(reg, recs)
        t = time.perf_counter() - t
        assert t < 10.0, f"{kind}: {len(recs)} records took {t:.1f} s"
        assert len(h.entries) == h.cursor == 300 and (h.branch is not None) == (kind in ("branches", "left")), (kind, h, h.branch)


def test_many_damaged_records_are_read_in_one_pass():
    """#646: every other record has a wrong byte: the sound ones come back, and the file isn't read again for each."""
    import io
    from hindsight.core import journal as J

    class Counted(io.BytesIO):
        n = 0

        def read(self, size=-1):
            out = super().read(size)
            self.n += len(out)
            return out

    d = tempfile.mkdtemp(prefix="hs_many_")
    try:
        path = os.path.join(d, "m.hsj")
        with J.Journal(path) as j:
            for i in range(6000):
                j.append("META", {"hist": "%016x" % i})
        data = bytearray(open(path, "rb").read())
        size = len(data) // 6000
        for i in range(1, 6000, 2):
            data[i * size + 25] ^= 1
        fh = Counted(bytes(data))
        found = [rec[2] for rec in J._scan(fh, len(data), True)]
        assert (len(found) - found.count(None), found.count(None)) == (3000, 3000), len(found)
        assert fh.n < 100 * len(data), "%d times the file" % (fh.n // len(data))
    finally:
        shutil.rmtree(d, ignore_errors=True)


TESTS = [
    test_a_step_made_below_the_first_step_that_is_here, test_an_error_nobody_foresaw_costs_only_its_history,
    test_a_step_after_a_join_that_never_happened,
    test_an_error_nobody_foresaw_is_counted, test_deleted_steps_are_counted_and_the_last_one_named,
    test_an_error_in_a_record_nobody_can_place_stops_an_older_record, test_a_mark_of_a_newer_version_asks_for_an_update,
    test_many_damaged_records_are_read_in_one_pass, test_a_record_whose_header_is_no_object_does_not_stop_the_opening,
    test_append_read_roundtrip,
    test_last_number_in_place,
    test_left_without_saving_on_a_full_disk,
    test_a_step_on_a_damaged_saved_state,
    test_a_join_whose_first_records_are_missing_beside_a_damaged_step,
    test_earlier_steps_deleted_with_a_damaged_one_among_them,
    test_crash_tolerance,


    test_crash_tolerance, test_a_damaged_end_is_no_half_written_one, test_a_damaged_record_is_kept,
    test_atomic_write,
    test_registry_roundtrip,
    test_sidecar,
    test_no_add_on_code_writes_a_history_folder,
    test_rename_blend_without_folder,
    test_replay_after_save,
    test_replay_semantics,
    test_a_missing_record_ends_only_what_stands_on_it,
    test_a_field_of_a_wrong_type_costs_no_step,
    test_steps_after_a_missing_drop_are_kept,
    test_where_it_stood_counts_a_missing_drop,
    test_a_session_takes_over_a_record_only_at_the_same_save,
    test_replay_keeps_the_saved_state_through_drops,
    test_replay_stops_where_the_saved_state_is_left_behind,
    test_a_branch_an_older_version_left_out_stays_out,
    test_a_saved_step_stays_when_the_operation_that_cut_it_is_not_all_there,
    test_a_deletion_counts_in_the_session_that_made_it_and_after_its_crash_only,
    test_replay_join_rewrite_and_resync,
    test_replay_file_changed_without_hindsight,
    test_embed_base64,
    test_sidecar_streamed_both_ways,
    test_open_keeping_records,
    test_records_nobody_makes_dont_hold_the_opening_up,
]


def main():
    _install("step", _standin_step_module, _check_step)
    _install("history", _standin_history_module, _check_history)
    _install("registry", _standin_registry_module, _check_registry)
    print("INFO stand-ins in use: %s" % (", ".join(STANDINS) if STANDINS else "none (real modules)"))
    for t in TESTS:
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
