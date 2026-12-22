"""#140 (24.12): Blender's undo and redo matched in the engine, and the Multires blocks read there. bl/runtime.py's
_dyn_at, _deltas_match, _inverse_matches and _apply_to_state, core/delta.py's as_xor and same_change and bl/multires.py's
blend_blocks and hash_of (the engine's) against tests/reference/undo_match.py, delta.py and multires_blocks.py, bit for
bit through tests/equiv.py (the same result, the same exception class and message) and the same state afterwards:
deltas diffed from seeded and hypothesis meshes (every channel type, undone, redone, a format 2 step, off by one
element or one bit), TOPO steps, histories with and without Dyntopo records, .blend bytes of both headers; then
hostile ones (other dtypes and shapes, ops and kinds of other types, duck-typed states and steps whose reads raise,
metas that aren't dicts, blocks cut short or with lengths past the end, things that aren't bytes).
Run: <bpy python> tests/test_bl_undo_engine.py"""
import os
import random
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402

import tests.runner as R  # noqa: E402
from tests import equiv  # noqa: E402
from tests.reference import delta as rdelta, multires_blocks as rmr, undo_match as ref  # noqa: E402
from hindsight.core import delta  # noqa: E402
from hindsight.core.history import MeshState  # noqa: E402
from hindsight.core.native import ENGINE as N  # noqa: E402
from hindsight.core.types import ADD, DELTA, TOPO, XOR, ChannelDelta, Entry, Snapshot, Step  # noqa: E402

KEYS = ["position|POINT|FLOAT_VECTOR", "w|POINT|FLOAT", "m|POINT|BOOLEAN", "i|EDGE|INT", "b|FACE|INT8",
        "uv|CORNER|FLOAT2", "c|POINT|FLOAT_COLOR", "bc|CORNER|BYTE_COLOR", "q|FACE|QUATERNION", "e|EDGE|INT32_2D"]
COUNTS = {"POINT": 7, "EDGE": 5, "FACE": 3, "CORNER": 9}


def _engine():
    from hindsight.bl import multires, runtime
    return runtime, multires


def test_names_the_engine():
    runtime, multires = _engine()
    assert delta.as_xor is N.undo_as_xor and delta.same_change is N.undo_same_change
    for py, eng in (("_dyn_at", "undo_dyn_at"), ("_deltas_match", "undo_deltas_match"),
                    ("_inverse_matches", "undo_inverse_matches"), ("_apply_to_state", "undo_apply_to_state")):
        assert getattr(runtime, py) is getattr(N, eng), py
    assert multires.blend_blocks is N.multires_blend_blocks and multires.hash_of is N.multires_hash_of


# ------------------------------------------------------------------------------------------------ deltas
def _arr(rng, key, n):
    from hindsight.core.types import key_dtype, key_width
    dt = np.dtype(key_dtype(key))
    a = np.frombuffer(rng.randbytes(n * key_width(key) * dt.itemsize), dtype=delta.view_bits(np.zeros(1, dt)).dtype)
    if dt == np.bool_:
        return (a & 1).astype(np.bool_)
    return a.view(dt).copy()


def _changed(rng, a, frac):
    b = a.copy()
    bits = delta.view_bits(b)
    for i in rng.sample(range(bits.size), max(1, int(bits.size * frac))):
        bits[i] = (not bits[i]) if b.dtype == np.bool_ else bits[i] ^ (1 << rng.randrange(bits.dtype.itemsize * 8))
    return b


def _xor_of(d, before):
    return ChannelDelta(d.key, d.idx, rdelta.as_xor(d, before), d.exists, XOR)


def _delta_cases(rng):
    """(seen, rec, before, inverse) as runtime meets them: the change seen after Blender's undo or redo, the step
    it may be, the array the seen change was diffed from."""
    out = []
    for key in KEYS:
        from hindsight.core.types import split_key
        n = COUNTS[split_key(key)[1]]
        a = _arr(rng, key, n)
        b = _changed(rng, a, rng.choice((0.1, 0.5, 1.0)))
        rec = delta.diff(key, a, b)
        undo, redo = delta.diff(key, b, a), delta.diff(key, a, b)
        other = delta.diff(key, a, _changed(rng, b, 0.1))
        for seen, before in ((undo, b), (redo, a), (other, a)):
            for r in (rec, _xor_of(rec, a)):
                for inv in (True, False):
                    out.append((seen, r, before, inv))
        out.append((_xor_of(undo, b), rec, b, True))
        shifted = ChannelDelta(key, rec.idx[::-1].copy(), rec.vals, rec.exists, ADD)
        out.append((shifted, rec, a, False))
    return out


def test_same_change_and_as_xor_by_seed():
    for seed in range(40):
        for seen, rec, before, inv in _delta_cases(random.Random(seed)):
            equiv.check(ref.same_change, delta.same_change, seen, rec, before, inv)
            equiv.check(ref.as_xor, delta.as_xor, seen, before)
            equiv.check(ref.as_xor, delta.as_xor, rec, before)


def test_same_change_hypothesis():
    from hypothesis import given, settings, strategies as st

    @settings(max_examples=150, deadline=None, derandomize=True)
    @given(st.integers(0, 2**32), st.sampled_from(KEYS), st.booleans(), st.integers(1, 40))
    def one(seed, key, inv, n):
        rng = random.Random(seed)
        a = _arr(rng, key, n)
        b = _changed(rng, a, 0.3)
        rec = delta.diff(key, a, b)
        for seen, before in ((delta.diff(key, b, a), b), (rec, a)):
            equiv.check(ref.same_change, delta.same_change, seen, rec, before, inv)
            equiv.check(ref.same_change, delta.same_change, seen, _xor_of(rec, a), before, inv)
    one()


class _Raises:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise RuntimeError(f"no {name}")

    def __eq__(self, other):
        return type(other) is type(self)

    __hash__ = object.__hash__


def _hostile_deltas():
    k = "w|POINT|FLOAT"
    a = np.arange(6, dtype=np.float32)
    b = a.copy()
    b[[1, 4]] += 1
    rec = delta.diff(k, a, b)
    v = rec.vals
    idx = rec.idx
    yield ChannelDelta(k, idx.astype(np.int64), -v, (True, True), ADD), rec, a, True
    yield ChannelDelta(k, idx, v.astype(np.uint64), (True, True), ADD), rec, a, False
    yield ChannelDelta(k, idx, v.reshape(-1), (True, True), ADD), rec, a, False
    yield ChannelDelta(k, idx, v.astype(np.bool_), (True, True), ADD), ChannelDelta(k, idx, v.astype(np.bool_),
                                                                                       (True, True), ADD), a, True
    yield ChannelDelta(k, idx, np.asfortranarray(np.repeat(v, 2, 1))[:, ::2], (True, True), ADD), rec, a, False
    yield ChannelDelta(k, list(idx), list(v), (True, True), ADD), rec, a, False
    yield ChannelDelta(k, idx, v, (True, True), 2), rec, a, False
    yield ChannelDelta(k, idx, v, (True, True), "1"), rec, a, True
    yield ChannelDelta(k, idx, v, (True, True), None), ChannelDelta(k, idx, v, (True, True), None), a, True
    yield ChannelDelta(k, idx, v, (True, True), XOR), rec, a[:1], False
    yield rec, ChannelDelta(k, idx, v, (True, True), XOR), a[:1], False
    yield rec, ChannelDelta(k, idx, v, (True, True), XOR), np.zeros(6, np.complex128), False
    yield rec, ChannelDelta(k, idx, v, (True, True), XOR), "nope", False
    yield ChannelDelta(k, idx, v, (True, True), XOR), rec, None, np.array([1, 0])
    yield rec, rec, a, np.array([1, 0])
    yield rec, rec, a, _Raises()
    yield _Raises(), rec, a, True
    yield rec, _Raises(), a, True
    yield ChannelDelta(k, np.zeros(0, np.uint32), np.zeros((0, 1), np.uint32), (True, True), ADD), rec, a, True
    yield ChannelDelta(k, idx, v[:, :0], (True, True), ADD), ChannelDelta(k, idx, v[:, :0], (True, True), ADD), a, True
    for dt in (">i2", ">i4", ">u4", ">i8"):     # byte-swapped: the same dtype object, so the fast path sees them
        rv = np.array([[1], [2]], dt)
        sv = rv.copy()
        sv[:] = -rv
        assert sv.dtype is rv.dtype
        yield ChannelDelta(k, idx, sv, (True, True), ADD), ChannelDelta(k, idx, rv, (True, True), ADD), a, True


def test_same_change_hostile():
    for seen, rec, before, inv in _hostile_deltas():
        equiv.check(ref.same_change, delta.same_change, seen, rec, before, inv)
        equiv.check(ref.as_xor, delta.as_xor, seen, before)


# ------------------------------------------------------------------------------------------------ steps, states
def _state(rng, keys, drop=()):
    from hindsight.core.types import split_key
    light = {k: _arr(rng, k, COUNTS[split_key(k)[1]]) for k in keys if k not in drop}
    return MeshState(dict(COUNTS), light)


def _key_state(st):
    return (dict(st.counts), {k: v.copy() for k, v in st.light.items()}, set(st.removed))


def _both(ref_f, eng_f, make):
    """make() -> (args, state or None), called once per side: the result or exception and the state afterwards."""
    sides = []
    for f in (ref_f, eng_f):
        args, st = make()
        try:
            r = f(*args)
        except Exception as e:     # noqa: BLE001
            r = e
        sides.append((r, _key_state(st) if st is not None else None))
    (r, rs), (e, es) = sides
    if isinstance(r, BaseException) or isinstance(e, BaseException):
        assert equiv._exc(r) == equiv._exc(e), f"exception: reference {equiv._exc(r)}, engine {equiv._exc(e)}"
    else:
        assert equiv._diff(r, e) is None, f"result: reference {r!r}, engine {e!r}"
    assert equiv._diff(rs, es) is None, "state differs after the call"


def _step_cases(seed):
    """Builders of (seen, rec, st, inverse) for _deltas_match and _inverse_matches."""
    out = []
    rng = random.Random(seed)
    keys = rng.sample(KEYS, rng.randrange(1, 5))
    drop = set(rng.sample(keys, rng.randrange(0, 2)))
    s0 = rng.randrange(1 << 30)

    def build(variant, inverse):
        def make():
            r = random.Random(s0)
            st = _state(r, keys, drop)
            from hindsight.core.types import split_key
            after = {k: (st.light[k] if k in st.light else np.zeros_like(_arr(r, k, COUNTS[split_key(k)[1]])))
                     for k in keys}
            after = {k: _changed(r, v, 0.4) for k, v in after.items()}
            before = {k: (st.light[k] if k in st.light else np.zeros_like(after[k])) for k in keys}
            rec = [delta.diff(k, before[k], after[k]) for k in keys]
            seen = [delta.diff(k, after[k], before[k]) if inverse else delta.diff(k, before[k], after[k])
                    for k in keys]
            rec = [d for d in rec if d is not None]
            seen = [d for d in seen if d is not None]
            if variant == "xor":
                rec = [_xor_of(d, before[d.key]) for d in rec]
            elif variant == "short":
                seen = seen[1:]
            elif variant == "renamed" and seen:
                seen[0] = ChannelDelta("zz|POINT|FLOAT", seen[0].idx, seen[0].vals, seen[0].exists, ADD)
            elif variant == "dup" and seen:
                rec = [rec[0]] * len(rec)
            if inverse:      # the seen undo was diffed from the state after the step
                for k in keys:
                    st.light[k] = after[k].copy()
            mk = (lambda deltas, kind=DELTA: Step(seq=0, label="s", mode="SCULPT", target="u", time=0.0, kind=kind,
                                                  deltas=deltas))
            kind = TOPO if variant == "topo-kind" else DELTA
            return (mk(seen, kind), mk(rec), st, inverse), st
        return make
    for variant in ("same", "xor", "short", "renamed", "dup", "topo-kind"):
        for inverse in (True, False):
            out.append(build(variant, inverse))
    return out


def test_deltas_match_and_apply_by_seed():
    runtime, _ = _engine()
    for seed in range(60):
        for make in _step_cases(seed):
            _both(ref._deltas_match, runtime._deltas_match, make)
            _both(ref._inverse_matches, runtime._inverse_matches, make)

            def applied(make=make):
                (seen, rec, st, _inv), _ = make()
                return (st, rec), st
            _both(ref._apply_to_state, runtime._apply_to_state, applied)


def _snap(rng, n, dt=np.float32, extra=()):
    arrays = {"position|POINT|FLOAT_VECTOR": rng.standard_normal(n * 3).astype(dt)}
    for k in extra:
        arrays[k] = rng.integers(0, 9, n).astype(np.int32)
    return Snapshot({"POINT": n, "EDGE": 0, "FACE": 0, "CORNER": 0}, arrays)


def test_topology_steps():
    runtime, _ = _engine()
    for seed in range(30):
        def make(seed=seed):
            rng = np.random.default_rng(seed)
            a, b = _snap(rng, 5), _snap(rng, 6, extra=("v|POINT|INT",))
            c = Snapshot(dict(a.counts), {k: v.copy() for k, v in a.arrays.items()})
            pick = seed % 7
            if pick == 1:
                c.arrays["position|POINT|FLOAT_VECTOR"] = c.arrays["position|POINT|FLOAT_VECTOR"].astype(np.float64)
            elif pick == 2:
                c.arrays["position|POINT|FLOAT_VECTOR"][2] = -0.0 if c.arrays["position|POINT|FLOAT_VECTOR"][2] == 0 \
                    else np.nextafter(c.arrays["position|POINT|FLOAT_VECTOR"][2], np.float32(9))
            elif pick == 3:
                c.arrays["extra|POINT|INT"] = np.zeros(5, np.int32)
            elif pick == 4:
                c.counts["EDGE"] = 1
            elif pick == 5:
                c.arrays["position|POINT|FLOAT_VECTOR"] = c.arrays["position|POINT|FLOAT_VECTOR"][::-1]
            elif pick == 6:
                c.arrays["position|POINT|FLOAT_VECTOR"] = np.zeros(15, np.complex64)
            st = _state(random.Random(seed), ["position|POINT|FLOAT_VECTOR"])
            mk = (lambda before, after: Step(seq=0, label="t", mode="EDIT", target="u", time=0.0, kind=TOPO,
                                             before=before, after=after))
            old = mk(a, b)
            new = mk(b, c) if seed % 2 else mk(c, b)
            if seed % 5 == 4:
                old = mk(None, b)
            return (new, old, st, bool(seed % 3)), st
        _both(ref._inverse_matches, runtime._inverse_matches, make)

        def applied(make=make):
            (new, _old, st, _inv), _ = make()
            return (st, new), st
        _both(ref._apply_to_state, runtime._apply_to_state, applied)


class _Duck:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_steps_hostile():
    runtime, _ = _engine()
    k = "w|POINT|FLOAT"
    d = ChannelDelta(k, np.array([1], np.uint32), np.array([[3]], np.uint32), (True, True), ADD)

    def st():
        return MeshState(dict(COUNTS), {k: np.zeros(7, np.float32)})
    cases = [
        (_Duck(kind=DELTA, deltas=[d]), _Duck(kind=DELTA, deltas=[d]), _Duck(light={}, counts={}), True),
        (_Duck(kind=DELTA, deltas=[d]), _Duck(kind=DELTA, deltas=[d]), _Duck(light={}, counts={"POINT": "x"}), True),
        (_Duck(kind=DELTA, deltas=[d]), _Duck(kind=DELTA, deltas=[d]), _Duck(light={}, counts={"POINT": 2.7}), False),
        (_Duck(kind=DELTA, deltas=[d]), _Duck(kind=DELTA, deltas=[d]), _Duck(light=None, counts={}), True),
        (_Duck(kind=DELTA, deltas=7), _Duck(kind=DELTA, deltas=[d]), st(), True),
        (_Duck(kind=DELTA, deltas=[d]), _Duck(kind=DELTA, deltas=[[1]]), st(), True),
        (_Duck(kind=DELTA, deltas=[d]), _Duck(kind=DELTA, deltas=[_Duck(key=[1])]), st(), True),
        (_Duck(kind=DELTA, deltas=[_Duck(key="bad")]), _Duck(kind=DELTA, deltas=[_Duck(key="bad")]),
         _Duck(light={}, counts={}), True),
        (_Duck(kind=np.array(["DELTA", "x"]), deltas=[d]), _Duck(kind=DELTA, deltas=[d]), st(), True),
        (_Raises(), _Duck(kind=DELTA, deltas=[d]), st(), True),
        (_Duck(kind=DELTA, deltas=[d]), _Raises(), st(), True),
        (_Duck(kind=TOPO, before=_Raises(), after=_Raises()), _Duck(kind=TOPO, before=1, after=2), st(), True),
        (_Duck(kind=TOPO, before=_Duck(counts=1, arrays={}), after=_Duck(counts=1, arrays={})),
         _Duck(kind=TOPO, before=_Duck(counts=1, arrays={}), after=_Duck(counts=1, arrays={})), st(), True),
        (_Duck(kind=TOPO, before=_Duck(counts=1, arrays={"a": 1}), after=_Duck(counts=1, arrays={"a": 1})),
         _Duck(kind=TOPO, before=_Duck(counts=1, arrays={"a": 1}), after=_Duck(counts=1, arrays={"a": 1})), st(), True),
        (_Duck(kind=TOPO, before=_Duck(counts=1, arrays=5), after=_Duck(counts=1, arrays={})),
         _Duck(kind=TOPO, before=_Duck(counts=1, arrays={}), after=_Duck(counts=1, arrays={})), st(), True),
        (_Duck(kind="DATA"), _Duck(kind="DATA"), st(), True),
    ]
    for c in cases:
        _both(ref._deltas_match, runtime._deltas_match, lambda c=c: (c, None))
        _both(ref._inverse_matches, runtime._inverse_matches, lambda c=c: (c, None))
    for step in (_Duck(kind=DELTA, deltas=[d, "x"]), _Duck(kind=DELTA, deltas=5), _Duck(kind="TOPO", after=None),
                 _Duck(kind="X", after=Snapshot(dict(COUNTS), {})), _Raises()):
        _both(ref._apply_to_state, runtime._apply_to_state, lambda s=step: ((st0 := st(), s), st0))
    _both(ref._apply_to_state, runtime._apply_to_state, lambda: ((_Duck(removed=None), _Duck(kind=DELTA, deltas=[])),
                                                                 None))


def _hist(metas):
    return _Duck(entries=[_Duck(meta=m) for m in metas])


def test_dyn_at():
    runtime, _ = _engine()
    metas = [{}, {"extra": {"dyn": [False, True]}}, {"extra": {"dyn": [True, False]}}, {"extra": None},
             {"extra": {"dyn": None}}, {"extra": {"dyn": [1]}}, {"extra": {"dyn": "ab"}}, {"extra": 5}, "meta",
             {"extra": {"dyn": np.array([1, 1])}}, {"extra": {"dyn": (0, [])}}]
    rng = random.Random(3)
    hists = [_hist(rng.sample(metas, rng.randrange(0, len(metas)))) for _ in range(80)]
    hists += [_Duck(entries=[]), _Duck(entries=None), _Raises(), None, _Duck(entries=[_Raises()]),
              _Duck(entries={0: _Duck(meta={})})]
    for h in hists:
        for pos in (0, 1, 2, 3, -1, 99, 1.0, True, "1", None, np.int64(2)):
            equiv.check(ref._dyn_at, runtime._dyn_at, h, pos)
    real = Entry  # entries as runtime has them: engine Entries with metas
    assert real is not None


# ------------------------------------------------------------------------------------------------ multires
def _blend(new_header, blocks, endb=True, tail=b""):
    """blocks: (code, data[, SDNA number[, address]])."""
    if new_header:
        out, head = bytearray(b"BLENDER17-01v0500"), struct.Struct("<4siQqq")
        pack = (lambda code, data, s=1, a=0x1000: head.pack(code, s, a, len(data), 1) + data)
    else:
        out, head = bytearray(b"BLENDER-v402"), struct.Struct("<4siQii")
        pack = (lambda code, data, s=1, a=0x1000: head.pack(code, len(data), a, s, 1) + data)
    for b in blocks:
        out += pack(*b)
    if endb:
        out += pack(b"ENDB", b"")
    return bytes(out + tail)


def _blend_cases(rng):
    codes = [b"ME\x00\x00", b"KE\x00\x00", b"DATA", b"OB\x00\x00", b"MA\x00\x00", b"GLOB", b"DNA1"]
    out = []
    for new in (True, False):
        for _ in range(12):
            blocks = [(rng.choice(codes), rng.randbytes(rng.randrange(0, 40))) for _ in range(rng.randrange(0, 9))]
            raw = _blend(new, blocks, endb=rng.random() > 0.15, tail=rng.randbytes(rng.choice((0, 0, 5))))
            out.append(raw)
            out.append(raw[:rng.randrange(0, len(raw) + 1)])
            flip = bytearray(raw)
            if len(flip) > 20:
                i = rng.randrange(12, len(flip))
                flip[i] ^= 1 << rng.randrange(8)
            out.append(bytes(flip))
    return out


def test_multires_blocks():
    _, multires = _engine()
    rng = random.Random(7)
    cases = _blend_cases(rng)
    huge = bytearray(_blend(True, [(b"ME\x00\x00", b"abc")]))
    struct.pack_into("<q", huge, 17 + 16, 2**62)
    neg = bytearray(_blend(False, [(b"ME\x00\x00", b"abc")]))
    struct.pack_into("<i", neg, 12 + 4, -5)
    cases += [bytes(huge), bytes(neg), b"", b"BLENDER", b"BLENDER17", b"BLENDER-v", b"BLENDER-x402", b"blender-v402",
              b"BLENDER17-01v0500" + b"\x00" * 31]
    hostile = [bytearray(cases[0]), memoryview(cases[0]), memoryview(cases[0]).cast("I") if len(cases[0]) % 4 == 0
               else memoryview(b"BLENDERx"), np.frombuffer(cases[0], np.uint8), "BLENDER-v402", None, 5, [66, 76],
               list(cases[0])]
    # D223: raw data (SDNA number 0) beside structs, at other addresses; a Multires mesh as Blender writes it
    codes = [b"ME\x00\x00", b"KE\x00\x00", b"DATA", b"DATA", b"OB\x00\x00", b"DNA1"]
    for new in (True, False):
        for _ in range(16):
            cases.append(_blend(new, [(rng.choice(codes), rng.randbytes(rng.randrange(0, 40)), rng.choice((0, 0, 1, 2)),
                                       rng.choice((0, 0x1000, rng.getrandbits(48)))) for _ in range(rng.randrange(1, 9))]))
    # #406: the mesh points to raw data that holds datablocks' addresses; an address moved isn't a change, a slot is
    addr = lambda *a: struct.pack(f"<{len(a)}Q", *a)
    listed = lambda new, ma, *slots: _blend(new, [(b"ME\x00\x00", addr(7, 0x2000)), (b"DATA", addr(*slots), 0, 0x2000),
                                                  (b"MA\x00\x00", b"abc", 1, ma), (b"DATA", addr(ma), 0, 0x2000)])
    for new in (True, False):
        a, moved, other = [listed(new, 0x4000, 0x4000, 0), listed(new, 0x5000, 0x5000, 0), listed(new, 0x4000, 0, 0x4000)]
        assert multires.hash_of(a) == multires.hash_of(moved), "a material's address is in the digest"
        assert multires.hash_of(a) != multires.hash_of(other), "another slot isn't seen"
        cases += [a, moved, other, a.replace(addr(7, 0x2000), addr(7, 0x3000))]    # the last: nobody points to the list
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2)
    ob = bpy.context.active_object
    ob.modifiers.new("Multires", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    real = multires.snapshot_bytes(ob.data)
    cases += [real, multires.snapshot_bytes(ob.data)]
    for _ in range(24):
        flip = bytearray(real)
        flip[rng.randrange(12, len(flip))] ^= 1 << rng.randrange(8)
        cases.append(bytes(flip))
    hostile += [bytearray(real), memoryview(real)]
    from tests.test_bl_snapdigest_engine import same    # a flipped DNA can hold itself: RecursionError by its start
    for raw in cases + hostile:
        equiv.check(rmr.blend_blocks, multires.blend_blocks, raw)
        same(rmr.hash_of, multires.hash_of, raw)


def main():
    for t in (test_names_the_engine, test_same_change_and_as_xor_by_seed, test_same_change_hypothesis,
              test_same_change_hostile, test_deltas_match_and_apply_by_seed, test_topology_steps, test_steps_hostile,
              test_dyn_at, test_multires_blocks):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
