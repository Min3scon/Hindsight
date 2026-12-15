"""The undo matching of bl/runtime.py (24.12, #140), the oracle of native/src/undo.rs: _dyn_at, _deltas_match,
_inverse_matches and _apply_to_state as they were, with core/delta.py's view_bits, as_xor and same_change as they were
(not tests/reference/delta.py's: its view_bits reshapes first, so a non-array fails with another message). No bpy."""
from __future__ import annotations

import contextlib

import numpy as np

from .types import ADD, DELTA, TOPO, XOR, ChannelDelta, key_dtype, key_width, split_key

_BITS_BY_SIZE = {1: np.uint8, 2: np.uint16, 4: np.uint32, 8: np.uint64}


def view_bits(arr: np.ndarray) -> np.ndarray:
    """Flat native array -> same memory viewed as unsigned bits (bool -> uint8)."""
    if arr.dtype == np.bool_:
        return arr.view(np.uint8)
    return arr.view(_BITS_BY_SIZE[arr.dtype.itemsize])


def as_xor(d: ChannelDelta, before: np.ndarray) -> np.ndarray:
    """old ^ new of the changed elements, given the array the delta starts from (forward)."""
    if d.op == XOR or d.idx.size == 0:
        return d.vals
    w = d.vals.shape[1]
    ob = view_bits(before).reshape(-1, w)[d.idx]
    return ob ^ (ob + d.vals)


def same_change(seen: ChannelDelta, rec: ChannelDelta, before: np.ndarray, inverse: bool) -> bool:
    """True if `seen` (diffed from `before`) is exactly `rec` undone (inverse) or redone."""
    if not np.array_equal(seen.idx, rec.idx):
        return False
    if seen.op == ADD and rec.op == ADD:
        want = (np.zeros_like(rec.vals) - rec.vals) if inverse else rec.vals
        return seen.vals.shape == want.shape and np.array_equal(seen.vals, want)
    # a format 2 step (XOR) is the same change in both directions
    a = as_xor(seen, before)
    b = rec.vals if rec.op == XOR else None
    if b is None:
        return False
    return a.shape == b.shape and np.array_equal(a, b)

def _dyn_at(h, pos: int) -> bool:
    """Whether Dyntopo was on at history position pos: each step committed with Dyntopo on (or just
    turned off) holds extra["dyn"] = [before, after] (D145); no record means off."""
    with contextlib.suppress(Exception):
        if pos > 0:
            d = (h.entries[pos - 1].meta.get("extra") or {}).get("dyn")
            return bool(d and d[1])
        if h.entries:
            d = (h.entries[0].meta.get("extra") or {}).get("dyn")
            return bool(d and d[0])
    return False


def _deltas_match(seen: Step, rec: Step, st: MeshState, inverse: bool) -> bool:
    """True if the change `seen` (diffed from `st`) is exactly `rec` undone (inverse) or redone."""
    if seen.kind != DELTA or rec.kind != DELTA or len(seen.deltas) != len(rec.deltas):
        return False
    by_key = {d.key: d for d in rec.deltas}
    for d in seen.deltas:
        e = by_key.get(d.key)
        if e is None:
            return False
        before = st.light.get(d.key)
        if before is None:
            before = np.zeros(int(st.counts[split_key(d.key)[1]]) * key_width(d.key), dtype=key_dtype(d.key))
        if not same_change(d, e, before, inverse):
            return False
    return True


def _inverse_matches(new: Step, old: Step, st: MeshState, inverse: bool) -> bool:
    """True if `new` (observed change, diffed from `st`) is exactly `old` undone (inverse) or redone."""
    if new.kind == DELTA:
        return _deltas_match(new, old, st, inverse)
    if new.kind == TOPO and old.kind == TOPO and old.before is not None:

        def same(s1, s2):
            if s1.counts != s2.counts:
                return False
            for k in set(s1.arrays) | set(s2.arrays):
                if k not in s1.arrays or k not in s2.arrays:
                    return False
                a, b = s1.arrays[k], s2.arrays[k]      # bit for bit, without a bytes copy of each mesh
                if a.dtype != b.dtype or not np.array_equal(view_bits(a), view_bits(b)):
                    return False
            return True
        return (same(new.after, old.before) and same(new.before, old.after)) or \
               (same(new.after, old.after) and same(new.before, old.before))
    return False


def _apply_to_state(st: MeshState, step: Step) -> None:
    if step.kind == DELTA:
        for d in step.deltas:
            st.apply_delta(d, True)
        st.removed.clear()
    else:
        st.set_snapshot(step.after)
        st.removed.clear()
