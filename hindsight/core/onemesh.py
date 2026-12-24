"""The steps several objects recorded of the ONE mesh they share, put into one list (#499, #597). No bpy.

Older builds kept a list per object. Together, in the order of `seq`, those lists are one chain, with one flaw: an
object that found another one's change on the mesh recorded it once more (a "double": bit for bit the sum of a run of
the others' steps), and moving the sliders then took it off the mesh once too often. So

* a stored difference stays as it is (wrapping additions don't depend on their order); a double becomes a step that
  changes nothing;
* the mesh gets back what the doubles took. How often one is missing is proven by a whole mesh recorded before it (a
  topology step, or the snapshot a "Duplicate Linked" step carries: `whole`); without one, only if a single count
  gives normal shapes at every step;
* the same bits can also be a real change made twice (a mirror, a shear, any tool used while the other object's slider
  stood back). The whole meshes and the file settle nearly all of these at once: they are sums of the steps, and how
  often each step is in them has one solution (`_settle`). What stays open and could be real is tried, every way to
  read the steps, against the whole meshes and the file; just one may fit;
* whatever can't be proven is refused with a reason, and nothing that was passed in is changed.
"""
from __future__ import annotations

import hashlib
from typing import NamedTuple, Optional

import numpy as np

from . import delta as _delta
from .history import MeshState
from .step import is_unknown, is_wall, step_from_bytes
from .types import (DATA, DELTA, FACE_OFFSETS_KEY, MASK_KEY, POSITION_KEY, TOPO, XOR, ADD, Entry, Snapshot, Step,
                    bits_dtype, key_dtype, key_width, split_key)

COUNTS = range(-4, 5)       # how often a double can be missing (below 0: how often it is there too much)
SANE, MAD = 10, 1000        # times the largest coordinate no double touches: normal up to here, impossible from here
MOST_READINGS = 64          # ways to read the steps that are tried
SAMPLE, MOST_ROWS = 8, 8000 # rows of every step that `_matrix` looks at, and of all steps; past that nothing is settled
MOST_LISTS, MOST_LOADS = 1000, 200_000


class OneList(NamedTuple):
    entries: Optional[list]         # the mesh's steps in order; None: refused
    cursor: int
    state: Optional[MeshState]      # the mesh at the cursor; differs from the file's where that one was damaged
    rest: Optional[list]            # per list the entries that stay with the object: values, pixels of images
    reason: str                     # in plain words, also when it worked


class _Refused(Exception):
    pass


class _Unfit(_Refused):
    """This way to read the steps does not lead to what is known; another one may."""


def one_list(lists, cursors, state, whole=()) -> OneList:
    """lists: per object its Entries; cursors: how many of them are applied; state: the mesh as it is in the file;
    whole: [(seq, Snapshot)], the whole mesh as another step (of the scene's history) recorded it."""
    try:
        with np.errstate(all="ignore"):
            return _Merge(lists, cursors, state, whole).result()
    except _Refused as e:
        why = str(e)
    except Exception as e:      # a file's steps are not to be trusted: whatever is wrong with them, nothing is changed
        why = f"a step could not be read ({type(e).__name__}: {e})"
    return OneList(None, 0, None, None, why)


def _times(vals, k, op):
    return vals * vals.dtype.type(k % (1 << 8 * vals.itemsize)) if op == ADD else vals * vals.dtype.type(k & 1)


def _plus(a, b, op):
    return a + b if op == ADD else a ^ b


def _minus(a, b, op):
    return a - b if op == ADD else a ^ b


def _rows(arr, key):
    return _delta.view_bits(arr).reshape(-1, key_width(key))


def _solve(a, m, mask):
    """a: numbers modulo mask + 1, a column for each of m steps, then right-hand sides. Returns the columns that are no
    sum of earlier ones, and {column: its factors} for those whose factor has just one solution. Changes a."""
    free, pivots, own, even = np.ones(len(a), bool), {}, set(), False
    for c in range(m):
        col = np.where(free, a[:, c], 0)
        odd = np.flatnonzero(col & 1)       # only an odd number can be divided by
        if odd.size:
            p = pivots[c] = odd[0]
            free[p] = False
            a[p] = a[p] * np.uint32(pow(int(a[p, c]), -1, 1 << 32)) & mask
            hit = np.flatnonzero(a[:, c])
            hit = hit[hit != p]
            a[hit] = a[hit] - a[hit, c, None] * a[p] & mask
            own.add(c)
        elif col.any():
            if not even:
                own.add(c)
            even = True                     # a later step could be the sum of this one and others
    rest = [c for c in range(m) if c not in pivots]
    return own, {c: a[p, m:] for c, p in pivots.items() if not a[p, rest].any()}


def _sound(counts, arrays) -> None:
    """Every array as long as the counts say, every count backed by an array: nothing is allocated on a file's word."""
    backed = set()
    for k, a in arrays.items():
        if k.startswith("img:"):
            continue
        dom, n = split_key(k)[1], 0
        n = counts[dom] * key_width(k)
        ok = a.size in ((n + 1,) if n else (0, 1)) if k == FACE_OFFSETS_KEY else a.size == n
        if a.ndim != 1 or a.dtype.itemsize != np.dtype(key_dtype(k)).itemsize or not ok:
            raise _Refused("a whole mesh in the history does not add up")
        backed.add(dom)
    if POSITION_KEY not in arrays or any(n for d, n in counts.items() if d not in backed):
        raise _Refused("a whole mesh in the history does not add up")


class _Merge:
    def __init__(self, lists, cursors, state, whole):
        if len(lists) != len(cursors) or len(lists) > MOST_LISTS:
            raise _Refused("the lists and their sliders do not belong together")
        self.lists, self.whole = lists, []
        _sound(state.counts, state.arrays)
        self.file = state.to_snapshot()
        self.rest, items = [{} for _ in lists], []
        for w, (entries, cur) in enumerate(zip(lists, cursors)):
            if type(cur) is not int or not 0 <= cur <= len(entries):
                raise _Refused("a slider stands outside its list")
            last = -1
            for i, e in enumerate(entries):
                seq = e.meta["seq"]
                if type(seq) is not int or seq <= last:
                    raise _Refused("the steps of a list are not in order")
                last = seq
                if "mesh" in (e.meta.get("extra") or {}):
                    raise _Refused("one of the objects used another mesh for a while")
                if e.kind == DATA:
                    self.rest[w][i] = e
                elif e.kind in (DELTA, TOPO):
                    items.append((seq, w, i, e, i < cur))
                else:
                    raise _Refused("one of the objects was joined with others")
        items.sort(key=lambda t: t[0])
        if any(a[0] == b[0] for a, b in zip(items, items[1:])):
            raise _Refused("two steps have the same number")
        if len(items) * len({t[1] for t in items}) > MOST_LOADS:
            raise _Refused("there are too many steps")
        # a step with pixels alone stays with its object; one with both is split
        self.items, self.pixels = [], set()
        for t in items:
            step = self._step(t[3])
            px = [d for d in step.deltas if d.key.startswith("img:")]
            if px and len(px) == len(step.deltas):
                self.rest[t[1]][t[2]] = t[3]
                continue
            if px:
                self.pixels.add(len(self.items))
                self.rest[t[1]][t[2]] = _packed(step, px, [])
            self.items.append(t)
        for seq, snap in whole:
            _sound(snap.counts, snap.arrays)
            self.whole.append((sum(t[0] < seq for t in self.items), snap))
        self.whole.sort(key=lambda t: t[0])
        done = [i for i, t in enumerate(self.items) if t[4]]
        self.at = done[-1] + 1 if done else 0

    @staticmethod
    def _step(e) -> Step:
        s = e.step
        if s is None:
            b = e.blob
            if is_wall(b) or is_unknown(b):
                raise _Refused("a step was made by a later version")
            s = step_from_bytes(b)
        if (s.seq, s.kind) != (e.seq, e.kind):
            raise _Refused("a step is not the one its list names")
        return s

    def _deltas(self, i) -> list:
        return [d for d in self._step(self.items[i][3]).deltas if not d.key.startswith("img:")]

    # ------------------------------------------------------------------ doubles
    def _find_doubles(self, real) -> None:
        """self.double: the steps that repeat a run of others, without those in `real`. Checks every step on the way."""
        self.double, self.touched = set(), {POSITION_KEY}
        self.topo = [i for i, t in enumerate(self.items) if t[3].kind == TOPO]
        counts = self._step(self.items[self.topo[0]][3]).before.counts if self.topo else self.file.counts
        ops, last, begin, self.op = set(), {}, 0, ADD
        for i, (_seq, w, _i, e, _a) in enumerate(self.items):
            if e.kind == TOPO:
                step = self._step(e)
                _sound(step.before.counts, step.before.arrays)
                _sound(step.after.counts, step.after.arrays)
                if step.deltas:
                    raise _Refused("a step holds a new topology and differences")
                counts, last, begin = step.after.counts, {}, i + 1
                continue
            ds = self._deltas(i)
            for d in ds:
                n, wide = counts[split_key(d.key)[1]], key_width(d.key)
                if (d.op not in (ADD, XOR) or d.idx.ndim != 1 or d.vals.shape != (d.idx.size, wide)
                        or d.vals.dtype != bits_dtype(key_dtype(d.key)) or d.idx.dtype != np.uint32
                        or (d.idx.size and (int(d.idx[-1]) >= n or not (d.idx[1:] > d.idx[:-1]).all()))):
                    raise _Refused("a step does not fit the mesh")
                ops.add(d.op)
                self.touched.add(d.key)
            if len(ops) > 1:
                raise _Refused("steps of an old and of a newer version are mixed")
            self.op = next(iter(ops), ADD)
            if i not in real and self._repeats(i, ds, last.get(w, begin), counts):
                self.double.add(i)
            last[w] = i + 1
        if any(not self.items[i][4] and i not in self.double for i in range(self.at)):
            raise _Refused("the slider of one object stands back while a later change of another one is applied")

    def _repeats(self, i, ds, begin, counts) -> bool:
        """Is step i the sum of a run of the other lists' steps?"""
        if not any(d.idx.size for d in ds):
            return False
        total, part = {}, False
        for j in range(i - 1, begin - 1, -1):
            if j in self.double:
                continue
            for d in self._deltas(j):
                t = total.get(d.key)
                if t is None:
                    t = total[d.key] = np.zeros((counts[split_key(d.key)[1]], d.vals.shape[1]), d.vals.dtype)
                t[d.idx] = _plus(t[d.idx], d.vals, self.op)
            match = True
            for d in ds:
                if d.key not in total:
                    match = match and not d.idx.size
                    continue
                eq = (total[d.key][d.idx] == d.vals).all(1)
                match = match and bool(eq.all())
                if d.key == POSITION_KEY and not part and eq.any():
                    big = (np.abs(d.vals[eq].view(np.int32).astype(np.int64)) > 1000).any(1)    # not by chance
                    part = np.count_nonzero(big) > d.idx.size // 100
            if match and sum(np.count_nonzero(t.any(1)) for t in total.values()) == sum(d.idx.size for d in ds):
                return True
        if part:
            raise _Refused("a step holds another object's change together with a change of its own")
        return False

    def _could_be_real(self, st, i, turns) -> bool:
        """Could step i be a change really made again? Not if that gives an impossible shape. That the same tool moves
        things otherwise the second time is no proof: made while the other's slider stood back, it has the same bits.
        turns: how often the change would be on st (which has it once) too often or too rarely just before step i."""
        level = np.zeros((1, len(COUNTS)), np.uint8)
        for d in self._deltas(i):
            arr = st.arrays.get(d.key)
            now = _rows(arr, d.key)[d.idx] if arr is not None else np.zeros_like(d.vals)
            size = float(np.abs(arr).max(initial=0)) if arr is not None and key_dtype(d.key) is np.float32 else 0
            self._level(level, d.key, [None, now, d.vals, np.zeros(d.idx.size, np.int64), size], slice(None))
        bad = [k for k, l in zip(COUNTS, level[0]) if l == 2]
        return any(t not in bad and t + 1 not in bad for t in turns)

    # ------------------------------------------------------------------ which repeats are doubles for sure
    def _matrix(self, steps, shapes):
        """For `_solve`, per width of number: (mask, a few rows of every step, a column each, then of the shapes: dicts
        key -> rows of bits)."""
        rows, cols, few = {}, {}, min(SAMPLE, MOST_ROWS // max(1, len(steps)))
        for i in steps:
            for d in self._deltas(i):
                if d.idx.size:
                    rows.setdefault(d.key, []).append(d.idx[np.linspace(0, d.idx.size - 1, few).astype(np.int64)])
        for k, r in rows.items():
            rows[k] = r = np.unique(np.concatenate(r))
            cols[k] = np.zeros((r.size, key_width(k), len(steps) + len(shapes)), np.uint32)
            for c, s in enumerate(shapes, len(steps)):
                if k in s:
                    cols[k][:, :, c] = s[k][r]
        for c, i in enumerate(steps):
            for d in self._deltas(i):
                if d.idx.size:
                    at = np.searchsorted(d.idx, rows[d.key])
                    at[at == d.idx.size] = 0
                    hit = d.idx[at] == rows[d.key]
                    cols[d.key][hit, :, c] = d.vals[at[hit]]
        for size in {np.dtype(key_dtype(k)).itemsize for k in cols}:
            a = np.concatenate([v.reshape(-1, v.shape[2]) for k, v in cols.items() if np.dtype(key_dtype(k)).itemsize == size])
            if self.op == ADD:
                yield np.uint32((1 << 8 * size) - 1), a
            else:                           # every bit is an equation of its own; a few of them are enough
                yield np.uint32(1), np.concatenate([a >> np.uint32(b) & np.uint32(1) for b in (0, 1, 2, 8 * size - 1)])

    def _settle(self):
        """(never, always): the steps that are real in no reading that fits, and those that are real in every one.
        Between two topology steps each known shape is the first one plus the real steps (the file: also minus the
        doubles it is missing). A step that is no sum of earlier ones is real; the factors of the others are solved."""
        never, always, bounds = set(), set(), [-1, *self.topo, len(self.items)]
        for t, hi in zip(bounds, bounds[1:]):
            lo = t + 1
            known = [(q, s) for q, s in self.whole if lo <= q <= hi]
            if lo:
                known.insert(0, (lo, self._step(self.items[t][3]).after))
            if hi < len(self.items):
                step = self._step(self.items[hi][3])
                # not if the step could be another one's topology change, recorded once more
                if hi == self.topo[0] or dict(step.before.counts) != dict(step.after.counts):
                    known.append((hi, step.before))
            if known and lo <= self.at <= hi:
                known.append((self.at, self.file))
            known = [(q, s) for q, s in known if dict(s.counts) == dict(known[0][1].counts)]
            m = hi - lo
            if len(known) < 2 or not m:
                continue
            i, (j, *ends) = np.arange(lo, hi), [q for q, _s in known]
            real = np.stack([(i < q).astype(np.int64) - (i < j) for q in ends], 1).astype(np.uint32)
            for mask, a in self._matrix(i.tolist(), [{k: _rows(v, k) for k, v in s.arrays.items() if k in self.touched}
                                                     for _q, s in known]):
                right = a[:, m + 1:] - a[:, m:m + 1]
                own = sorted(_solve(a[:, :m].copy(), m, mask)[0])
                left = [c for c in range(m) if c not in own]
                right -= a[:, own] @ real[own]
                for c, found in _solve(np.hstack([a[:, left], right]) & mask, len(left), mask)[1].items():
                    c = left[c]
                    if (found != real[c] & mask).any():
                        never.add(lo + c)
                    if any(f and s is not self.file for f, (_q, s) in zip(found, known[1:])):
                        always.add(lo + c)
        return never, always

    # ------------------------------------------------------------------ walking
    def _cross(self, st, i, forward) -> None:
        if i in self.double:
            return
        for d in self._deltas(i):
            pre, post = d.exists if forward else d.exists[::-1]
            arr = st.arrays.get(d.key)
            if not pre and arr is not None and _delta.view_bits(arr).any():
                raise _Unfit("the steps do not fit together: a layer has values before it was made")
            arr = st._ensure(d.key)
            _delta.apply(arr, d, forward)
            if d.key == POSITION_KEY and not np.isfinite(arr.reshape(-1, 3)[d.idx]).all():
                raise _Unfit("the steps do not fit together: a shape is not finite")
            if not post:
                if _delta.view_bits(arr).any():
                    raise _Unfit("the steps do not fit together: a layer has values after it was removed")
                st.arrays.pop(d.key)

    def _apart(self, a, b) -> dict:
        """Where two shapes differ: key -> a minus b, bit patterns. A missing layer counts as zeros; one that no step
        touches and only one side has says nothing."""
        out = {}
        if dict(a.counts) != dict(b.counts):
            raise _Unfit("the steps do not lead to the mesh that is there: the number of vertices, edges or faces differs")
        for k in (set(a.arrays) | set(b.arrays)):
            x, y = a.arrays.get(k), b.arrays.get(k)
            if k.startswith("img:") or ((x is None or y is None) and k not in self.touched):
                continue
            x, y = (np.zeros_like(y) if x is None else x), (np.zeros_like(x) if y is None else y)
            if k == FACE_OFFSETS_KEY:
                if not np.array_equal(x, y):
                    out[k] = np.ones((1, 1), np.uint32)
            elif not np.array_equal(_delta.view_bits(x), _delta.view_bits(y)):
                out[k] = _minus(_rows(x, k), _rows(y, k), self.op)
        return out

    def _distinct(self, doubles) -> list:
        """Of doubles of the same change only one: how often it is missing is one number for all of them."""
        out = {}
        for i in doubles:
            h = hashlib.sha256()
            for d in self._deltas(i):
                h.update(d.key.encode() + b"\0" + d.idx.tobytes() + d.vals.tobytes())
            out.setdefault(h.digest(), i)
        return list(out.values())

    def _own(self, doubles, counts) -> dict:
        """Per double the rows that no other one of them touches: {index: {key: (rows, vals)}}."""
        seen, ds = {}, {i: self._deltas(i) for i in doubles}
        for d in (d for l in ds.values() for d in l):
            if d.key not in seen:
                seen[d.key] = np.zeros(counts[split_key(d.key)[1]], np.uint16)
            seen[d.key][d.idx] += 1
        out = {}
        for i, l in ds.items():
            own = {d.key: (d.idx[seen[d.key][d.idx] == 1], d.vals[seen[d.key][d.idx] == 1]) for d in l}
            out[i] = {k: v for k, v in own.items() if v[0].size}
        return out

    def _add(self, arrays, i, k, counts) -> None:
        """arrays (key -> native array or rows of bits) plus k times double i, in place."""
        for d in self._deltas(i):
            a = arrays.get(d.key)
            if a is None:
                a = arrays[d.key] = np.zeros(counts[split_key(d.key)[1]] * key_width(d.key), key_dtype(d.key))
            b = a if a.ndim == 2 else _rows(a, d.key)
            b[d.idx] = _plus(b[d.idx], _times(d.vals, k, self.op), self.op)

    # ------------------------------------------------------------------ how often is a double missing
    def _explain(self, gap, doubles, counts) -> None:
        """gap (the true mesh minus the file's) must be whole numbers of the doubles, or the steps don't explain it."""
        left, found = self._distinct(doubles) if gap else [], {}
        for mask, a in self._matrix(left, [gap]):
            for c, (k,) in _solve(a, len(left), mask)[1].items():
                found[left[c]] = int(k) if k <= 16 else int(k) - int(mask) - 1
        for i, k in found.items():
            if not COUNTS[0] <= k <= 16:
                raise _Unfit("the mesh in the file is not one the steps lead to")
            if k:
                self._add(gap, i, -k, counts)
            left.remove(i)
        gap = {k: g for k, g in gap.items() if g.any()}
        while gap and left:
            own = self._own(left, counts)
            turn = [i for i in left if own[i]]
            if not turn:
                raise _Refused("repeated changes cover one another: which of them the mesh is missing can't be told")
            for i in turn:
                k = next((k for k in (*range(17), *COUNTS[:4]) if all(
                    np.array_equal(_times(v, k, self.op), gap[key][r] if key in gap else np.zeros_like(v))
                    for key, (r, v) in own[i].items())), None)
                if k is None:
                    raise _Unfit("the mesh in the file is not one the steps lead to")
                if k:
                    self._add(gap, i, -k, counts)
                left.remove(i)
            gap = {k: g for k, g in gap.items() if g.any()}
        if gap:
            raise _Unfit("the mesh in the file is not one the steps lead to")

    def _judge(self, ref, at, end, doubles) -> None:
        """No whole mesh proves how often each double is missing from `ref` (the shape at `at`): look at every shape
        up to `end` for every count. One count must be normal throughout, all others impossible. Repairs ref."""
        left, free = self._distinct(doubles), {}
        for i in left:
            for d in self._deltas(i):
                free.setdefault(d.key, np.ones(ref.counts[split_key(d.key)[1]], bool))[d.idx] = False
        while left:
            own = self._own(left, ref.counts)
            turn = [i for i in left if own[i]]
            if not turn:
                raise _Refused("repeated changes cover one another: which of them the mesh is missing can't be told")
            level, look = np.zeros((len(turn), len(COUNTS)), np.uint8), {}
            for key in {k for i in turn for k in own[i]}:
                has = [n for n, i in enumerate(turn) if key in own[i]]
                rows = np.concatenate([own[turn[n]][key][0] for n in has])
                place = np.full(ref.counts[split_key(key)[1]], -1, np.int64)
                place[rows] = np.arange(rows.size)
                arr = ref.arrays.get(key)
                now = _rows(arr, key)[rows] if arr is not None else np.zeros((rows.size, key_width(key)), bits_dtype(key_dtype(key)))
                size = np.abs(arr.reshape(-1, key_width(key))[free[key]]).max(initial=0) if (
                    arr is not None and key_dtype(key) is np.float32) else 0
                look[key] = [place, now, np.concatenate([own[turn[n]][key][1] for n in has]),
                             np.concatenate([np.full(own[turn[n]][key][0].size, n) for n in has]), float(size)]
                self._level(level, key, look[key], slice(None))
            for order, forward in ((range(at - 1, -1, -1), False), (range(at, end), True)):
                now = {k: v[1].copy() for k, v in look.items()}
                for j in order:
                    for d in (() if j in self.double else self._deltas(j)):
                        if d.key in look:
                            p = look[d.key][0][d.idx]
                            hit = p >= 0
                            p, v, n = p[hit], d.vals[hit], now[d.key]
                            n[p] = (_plus if forward else _minus)(n[p], v, self.op)
                            self._level(level, d.key, [None, n, *look[d.key][2:]], p)
            for n, i in enumerate(turn):
                normal = [k for k, l in zip(COUNTS, level[n]) if l == 0 and (self.op == ADD or k in (0, 1))]
                if len(normal) != 1 or (level[n] == 1).any() or normal[0] < 0:
                    raise _Refused("a change was recorded twice, and how often the mesh is missing it can't be told")
                self._add(ref.arrays, i, normal[0], ref.counts)
                left.remove(i)

    def _level(self, level, key, look, rows) -> None:
        """Raise level[double, count] to 1 (doubtful) or 2 (impossible) by the values these rows would have."""
        _place, now, vals, owner, size = look
        now, vals, owner = now[rows], vals[rows], owner[rows]
        kind = key_dtype(key)
        if not owner.size or kind not in (np.float32, np.bool_):
            return
        for n, k in enumerate(COUNTS):
            x = np.ascontiguousarray(_plus(now, _times(vals, k, self.op), self.op))
            if kind is np.bool_:
                lev = np.where((x > 1).any(1), 2, 0)
            else:
                x = x.view(np.float32)
                if key == MASK_KEY or key.startswith("vg:") or key.endswith("|BYTE_COLOR"):       # always 0 to 1
                    ok, bad = ((x >= 0) & (x <= 1)).all(1), ~((x >= -1) & (x <= 2)).all(1)
                elif size:
                    ok, bad = (np.abs(x) <= SANE * size).all(1), ~(np.abs(x) <= MAD * size).all(1)
                else:
                    ok = np.isfinite(x).all(1)
                    bad = ~ok
                lev = np.where(bad, 2, np.where(ok, 0, 1))
            np.maximum.at(level[:, n], owner, lev.astype(np.uint8))

    # ------------------------------------------------------------------ the answer
    def result(self) -> OneList:
        self._find_doubles(())
        self.never, always = self._settle()
        todo, fit, why = [()], None, ""
        for tried, real in enumerate(todo):         # todo grows on the way
            if tried == MOST_READINGS:
                raise _Refused("too many changes could be made twice or recorded twice")
            again = []
            try:
                answer = self._read(always.union(real), again)
            except _Unfit as e:
                why = why or str(e)
            else:
                if fit:
                    raise _Refused("two objects hold the same change: made twice or recorded twice can't be told")
                fit = answer
            todo += [(*real, i) for i in again if i not in self.never and (not real or i > real[-1])]
        if not fit:
            raise _Refused(why)
        found, nothing, reason = fit
        entries = [_packed(self._step(e), [] if i in nothing else self._deltas(i), None)
                   if i in nothing or i in self.pixels else e for i, (_s, _w, _i, e, _a) in enumerate(self.items)]
        return OneList(entries, self.at, MeshState(found.counts, found.arrays),
                       [[r[i] for i in sorted(r)] for r in self.rest],
                       reason + (f"; {len(nothing)} recorded twice" if nothing else ""))

    def _read(self, real, again):
        """The mesh and the steps that change nothing, if the steps `real` are no doubles. Appends to `again` the
        doubles that could be real."""
        if real:
            self._find_doubles(real)
        n, at = len(self.items), self.at
        first = self.topo[0] if self.topo else n
        # the start: a whole mesh (another step's, or the one the first topology step begins with), else the file's
        sure = next(((j, s) for j, s in self.whole if j <= first), None)
        if sure is None and self.topo:
            sure = first, self._step(self.items[first][3]).before
        j, ref = sure or (at, self.file)
        st = MeshState(ref.counts, ref.copy().arrays)
        if self.double and not sure:
            self._judge(st, j, first, sorted(self.double))
        try:
            for i in range(j - 1, -1, -1):
                self._cross(st, i, False)
        except _Unfit:
            again += sorted(self.double)        # the walk below didn't look at them: each could be real
            raise
        # one walk to the end: every whole mesh on the way must be the one the steps lead to
        nothing, gap = set(self.double), None
        for i in range(n + 1):
            if any(self._apart(st, s) for q, s in self.whole if q == i):
                raise _Unfit("the steps do not lead to a whole mesh the history holds")
            if i == at:
                gap, counts, found = self._apart(st, self.file), st.counts, self.file.copy()
                for k in self.touched | set(st.arrays):
                    if k in st.arrays:
                        found.arrays[k] = st.arrays[k].copy()
                    else:
                        found.arrays.pop(k, None)
            if i == n:
                break
            if i in self.double and i not in self.never and self._could_be_real(st, i, [0] if i >= j else [-2, -1, 0, 1]):
                again.append(i)
            if i not in self.topo:
                self._cross(st, i, True)
                continue
            step = self._step(self.items[i][3])
            if i != first and dict(st.counts) == dict(step.after.counts) and not self._apart(st, step.after):
                nothing.add(i)          # the other object's topology change, recorded once more
            elif self._apart(st, step.before):
                raise _Unfit("the steps do not lead to the mesh a topology step begins with")
            else:
                st.set_snapshot(step.after)
        lo = max((t + 1 for t in self.topo if t < at), default=0)
        hi = min((t for t in self.topo if t >= at), default=n)
        self._explain(gap, sorted(q for q in self.double if lo <= q < hi), counts)
        return found, nothing, "put in order by time" + (", proven by a whole mesh" if sure else "")


def _packed(step, deltas, records) -> Entry:
    """The step with other deltas (and records, None: its own), packed."""
    e = Entry(Step(step.seq, step.label, step.mode, step.target, step.time, DELTA, deltas=deltas, extra=dict(step.extra),
                   records=step.records if records is None else records))
    e.pack()
    return e
