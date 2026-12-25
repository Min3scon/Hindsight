"""Restore engine: per-object mesh baselines and the undo timeline.

Pure Python + numpy. No bpy imports.

A ``History`` is a list of ``Entry`` slots plus a cursor; the datablock shows the
state after ``entries[:cursor]``. ``goto`` walks the crossed entries and folds
them into ``MeshState`` objects (one per recorded datablock uid). DELTA steps hold
exact per-element changes of the bit patterns (see delta.py), applied forwards or
backwards; TOPO/JOIN steps carry full before/after snapshots; data records
(DataChange, any step kind) set recorded values from adapters other than the mesh.
"""
from __future__ import annotations

import numpy as np

from . import delta as _delta
from . import native as _native
from .step import is_unknown as _is_unknown
from .types import (
    DATA, DELTA, JOIN, MISSING, MR_KEY, TOPO,
    ChannelDelta, DataChange, Entry, Snapshot, Step,
    key_dtype, key_width, split_key,
)

TOPO_MARK = "__TOPO__"
DATA_MARK = "@"
SNAPSHOTS_KEY = "_snapshots"   # same key as step.SNAPSHOTS_KEY (not imported: step imports history types)       # changed-key tuples ("@", adapter, path) for data records

_PERSONS = frozenset({"idprops", "sysprops", "data.idprops", "data.sysprops", "custom", "pose"})   # the names in these are the person's
_NODES, _NODE = 1, 2       # where a part stands: among a tree's nodes (the person names them), in a node's record


def _later(key, value, at) -> bool:
    """Is this part of a record one that older versions didn't read? Every kind added inside a record goes in here, with where it stands."""
    return ((key, at) in (("out", _NODE), ("node_tree", "data.values"))      # (#727)
            or type(value) is dict and value.keys() == {"set", "points"})


def known(old, now, at=""):
    """old, and what it doesn't know (_later) as it is in now: unknown is never "changed". old itself is left as it is.
    at: the path of the record, or the key old stands under in it."""
    try:
        return _known(old, now, at)
    except Exception:       # a damaged record: compared as it is
        return old


def _known(old, now, at):
    if type(old) is not dict or type(now) is not dict or old == now or at in _PERSONS:
        return old
    if tree := at is not _NODES and "node" in old and "node" in now:      # a node of another type under the same name is another node
        types = {n: t for n, t in old["nodes"]}
        now = {**now, "node": {n: now["node"][n] for n, t in now["nodes"] if types.get(n) == t}}
    new = {k: known(old[k], b, _NODE if at is _NODES else _NODES if tree and k == "node" else k) if k in old else b
           for k, b in now.items() if k in old or _later(k, b, at)}
    if tree:         # a node or link made again is the last of its list: its place there is no change
        # (but the order of the links into ONE socket is a change: a Join Geometry node's result depends on it)
        new.update({k: now[k] for k, by in (("nodes", None), ("links", lambda r: r[2:4])) if sorted(old[k], key=by) == sorted(now[k], key=by)})
    return {**old, **new} if any(old.get(k, MISSING) is not v for k, v in new.items()) else old


class MeshState:
    """Current recorded state of ONE datablock (the baseline shown at the cursor): mesh channels
    for meshes, plus the values data adapters record ((adapter, path) -> value)."""

    __slots__ = ("counts", "_arrays", "removed", "values", "snaps", "_topo", "sums", "at")

    def __init__(self, counts: dict, arrays: dict, values: dict | None = None):
        self.counts = dict(counts)
        self._arrays = dict(arrays)   # key -> flat native array, not copied: read-only where a step holds it (_ensure)
        self._topo = None             # R069: {topology key: topopack.pack_array(...)} while packed
        self.removed = set()          # keys whose attribute must be deleted from the mesh
        self.values = dict(values or {})   # (adapter, path) -> value; absent = MISSING
        self.snaps = {}               # uid -> Snapshot carried by crossed data steps (objects to recreate)
        self.sums = {}                # key -> (array, its checksum): what writes into an array takes its entry out
        self.at = None                # (history uid, position id) whose recorded data this is known to be

    def copy(self) -> MeshState:
        """Its own channels; the topology, which nothing writes in place, is shared."""
        from .topopack import TOPO_KEYS
        return MeshState(self.counts, {k: a if k in TOPO_KEYS else a.copy() for k, a in self.arrays.items()}, self.values)

    def checksums(self) -> dict:
        """{key: xxh3-128} of every array; only those written or replaced since the last call are read."""
        from .topopack import hash_of
        self.sums = {k: s for k, s in self.sums.items() if self._arrays.get(k) is s[0]}
        for k, a in self._arrays.items():
            if k not in self.sums:
                self.sums[k] = (a, hash_of(a))
        return {**(self.topo_hashes() or {}), **{k: s[1] for k, s in self.sums.items()}}

    # ------------------------------------------------------------------ arrays (R069)
    @property
    def arrays(self) -> dict:
        """Every array of the baseline, the topology unpacked if it was packed (it stays unpacked until
        the next idle packing)."""
        if self._topo is not None:
            self._unpack_topo()
        return self._arrays

    @arrays.setter
    def arrays(self, value: dict) -> None:
        self._arrays = value
        self._topo = None

    @property
    def light(self) -> dict:
        """The arrays without unpacking: every channel; the topology keys only while not packed."""
        return self._arrays

    def is_packed(self) -> bool:
        return self._topo is not None

    def topo_hashes(self) -> dict | None:
        """{topology key: xxh3-128 checksum} while packed, else None."""
        t = self._topo
        return None if t is None else {k: p[3] for k, p in t.items()}

    def all_keys(self) -> set:
        return set(self._arrays) | set(self._topo or ())

    def pack_job(self) -> dict | None:
        """The topology arrays to pack now ({key: array}), or None (packed already, or none)."""
        if self._topo is not None:
            return None
        from .topopack import TOPO_KEYS
        job = {k: self._arrays[k] for k in TOPO_KEYS if k in self._arrays}
        return job or None

    def finish_pack(self, job: dict, packed: dict) -> bool:
        """Put the packed form in place of the arrays packed, unless any of them was replaced
        meanwhile (then the job is dropped). Main thread only."""
        if self._topo is not None or set(job) != set(packed):
            return False
        for k, a in job.items():
            if self._arrays.get(k) is not a:
                return False
        for k in job:
            del self._arrays[k]
            self.sums.pop(k, None)
        self._topo = packed
        return True

    def _unpack_topo(self) -> None:
        from .topopack import unpack_array
        t, self._topo = self._topo, None
        for k, p in t.items():
            self._arrays[k] = unpack_array(p)

    def nbytes(self) -> int:
        from .topopack import packed_bytes
        return int(sum(a.nbytes for a in self._arrays.values())) + (packed_bytes(self._topo) if self._topo else 0)

    # ------------------------------------------------------------------ data records
    def apply_record(self, rec: DataChange, forward: bool) -> set:
        """Set the recorded values to the side of the change we move to. Returns the changed keys."""
        out = set()
        a = rec.adapter
        for path, (old, new) in rec.changes.items():
            v = new if forward else old
            k = (a, path)
            if v is MISSING:
                self.values.pop(k, None)
            else:
                self.values[k] = known(v, self.values.get(k), path)
            out.add((DATA_MARK, a, path))
        return out

    # ------------------------------------------------------------------ deltas
    def _ensure(self, key: str) -> np.ndarray:
        arrays = self._arrays            # channels only: a delta never targets the topology
        arr = arrays.get(key)
        if arr is None:
            domain = split_key(key)[1]
            arr = np.zeros(int(self.counts[domain]) * key_width(key), dtype=key_dtype(key))
            arrays[key] = arr
        elif not (arr.flags.c_contiguous and arr.flags.writeable):     # read-only: a step holds it too (#497)
            arr = np.array(arr, order="C")
            arrays[key] = arr
        return arr

    def apply_delta(self, d: ChannelDelta, forward: bool) -> None:
        key = d.key
        arr = self._ensure(key)
        self.sums.pop(key, None)
        self.at = None
        if len(d.idx):
            # idx is unique, so the fancy-index read/modify/write is exact
            _delta.apply(arr, d, forward)
        exists = d.exists[1] if forward else d.exists[0]
        if exists:
            self.removed.discard(key)
        else:
            self._arrays.pop(key, None)
            self.removed.add(key)

    # --------------------------------------------------------------- snapshots
    def set_snapshot(self, snap: Snapshot) -> None:
        from .topopack import TOPO_KEYS
        self.at = None
        old_keys = self.all_keys()        # no unpacking only to be replaced
        self.counts = dict(snap.counts)
        arrays = {}
        for k, v in snap.arrays.items():
            if k in TOPO_KEYS:
                # R080: nothing writes topology in place (a change of it is a new snapshot), so the baseline holds
                # the step's own arrays, read-only so that a write would fail instead of changing the step (a 1M
                # copy was 25 ms and 50 MB). The channels are copied: strokes write the baseline's in place.
                a = np.asarray(v)
                if a.flags.writeable:
                    a.flags.writeable = False
                arrays[k] = a
            else:
                arrays[k] = np.array(v, copy=True)
        self.arrays = arrays
        new_keys = set(self._arrays)
        self.removed |= old_keys - new_keys
        self.removed -= new_keys

    def to_snapshot(self) -> Snapshot:
        return Snapshot(dict(self.counts), {k: v.copy() for k, v in self.arrays.items()})


def _share_chain(prev: Entry, step: Step) -> None:
    """A TOPO step's `before` is the mesh the TOPO step before it left (its `after`): where the two
    are bit for bit the same, the new step holds the older step's arrays, not a second copy of them.
    Nothing writes into a step's arrays (the state copies the channels and, since R080, holds the topology
    read-only, set_snapshot), so sharing is safe; after R080 the topology of `before` usually is the older
    step's own arrays already (the state's), and the compare is skipped;
    only raw neighbours share (a packed one has no arrays)."""
    ps = prev.step
    if (ps is None or ps.kind != TOPO or step.kind != TOPO or ps.after is None or step.before is None
            or ps.target != step.target):
        return
    for key, a in list(step.before.arrays.items()):
        b = ps.after.arrays.get(key)
        if b is None or b is a or b.dtype != a.dtype or b.shape != a.shape:
            continue
        if np.array_equal(_delta.view_bits(a), _delta.view_bits(b)):
            step.before.arrays[key] = b


class WrongBase(ValueError):
    """The data isn't what the steps to cross were made from, and that can't be made again. Nothing was changed."""


class History:
    """Undo timeline of one object (or of several after a join)."""

    def __init__(self, uid: str, members: list | None = None):
        self.uid = uid
        self.members = list(members) if members else [uid]
        self.entries: list = []
        self.cursor = 0
        self.enabled = True
        self.morph_target = None
        self.sums = {}          # target -> {position id: [{channel: checksum}, one per mesh its state was of there]}, this session
        self.loose = set()      # targets whose mesh isn't what their state says: the next jump writes them whole
        self.off = {}           # target -> its values on screen, where Blender's undo left some no position has
        self.half = set()       # targets a jump that raised can have left half crossed: checked before anything else
        self.first = 0          # id of position 0: the seq of the last step dropped before it
        self._span = None       # reach(), kept: (first, last, the steps that bound it, steps, unknown)
        self.waits = False      # the first recovered step ahead that nobody was shown (its entry): a change goes after them all (#496)
        self.stuck = None       # the first step that couldn't be shown after a crash (its entry): reach() ends there (#628)
        self.unknown = 0        # steps read at open in an encoding this build doesn't know (#66)

    def __len__(self) -> int:
        return len(self.entries)

    def __repr__(self) -> str:
        return f"<History {self.uid!r} {self.cursor}/{len(self.entries)}>"

    def away(self) -> bool:
        """Is something on screen that no position has?"""
        return bool(self.loose or self.off)

    def future_count(self) -> int:
        return len(self.entries) - self.cursor

    def waits_at(self) -> int | None:
        """Where the steps that wait begin (waits); None when nothing waits."""
        return next((i for i, e in enumerate(self.entries) if e is self.waits), None)

    def reach(self) -> tuple:
        """(first, last) position the cursor can reach. Every step undoes and redoes itself, so the cursor can't
        cross a step in an encoding this build doesn't know (dev/FORMAT5_ENCODINGS.md)."""
        es, n = self.entries, len(self.entries)
        if not self.unknown and self.stuck is None:
            return 0, n
        if self._span is not None:          # asked at every redraw: looked through again only after a change
            lo, hi, a, b, m, u = self._span
            if (m == n and u == self.unknown and lo <= self.cursor <= hi and (not lo or es[lo - 1] is a)
                    and (hi == n or es[hi] is b)):
                return lo, hi

        def stops(e):
            return e is self.stuck or e.sound is False or e.step is None and _is_unknown(e._bc[0])
        c = min(self.cursor, n)
        lo = next((i + 1 for i in range(c - 1, -1, -1) if stops(es[i])), 0)
        hi = next((i for i in range(c, n) if stops(es[i])), n)
        self._span = (lo, hi, es[lo - 1] if lo else None, es[hi] if hi < n else None, n, self.unknown)
        return lo, hi

    adds_up = staticmethod(lambda counts, arrays: True)     # does a whole mesh add up? (set by bl/runtime.py)

    def step(self, i: int) -> Step | None:
        """#309: the one door to a recorded step; nothing else calls Entry.load. None, never an error, when the cursor
        can't get to it (saved by a newer Hindsight, a wall, damaged, or behind one of these) or it can't be read now.
        Damage found here is remembered (reach() ends there); a short lack of memory is no damage."""
        lo, hi = self.reach()
        if not lo <= i < hi:
            return None
        e = self.entries[i]
        try:
            step = e.load()
            switch = (e.meta.get("extra") or {}).get("mesh") == "switched"      # as runtime._crossings asks
            if e.sound is None and (switch or step.kind != DELTA):
                snaps = (step.extra or {}).get(SNAPSHOTS_KEY) or {}
                e.sound = (not switch or all(isinstance(snaps.get(k), Snapshot) for k in ("before", "after"))) and all(
                    self.adds_up(x.counts, x.arrays) for x in (step.before, step.after, *snaps.values())
                    if isinstance(x, Snapshot))
            if e.sound is not False:
                return step
        except MemoryError:
            return None
        except Exception:
            e.sound = False
        self.unknown += 1
        return None

    def held(self) -> bool:
        """Is a step this build can't read after the cursor? Recording would cut it, so a change goes after all of
        them, behind a wall (runtime.keep_ahead, #643). Not so before a step that couldn't be shown after a crash
        (runtime.commit_paused)."""
        return self.stuck is None and self.reach()[1] < len(self.entries)

    # ----------------------------------------------------------- editing list
    def truncate_future(self) -> list:
        dropped = self.entries[self.cursor:]
        del self.entries[self.cursor:]
        for seen in self.sums.values():
            for e in dropped:
                seen.pop(e.seq, None)
        if self.morph_target is not None and self.morph_target > self.cursor:
            self.morph_target = None
        return dropped

    def push(self, step: Step) -> list:
        dropped = self.truncate_future()
        if isinstance(step, Step) and self.entries:
            _share_chain(self.entries[-1], step)
        self.entries.append(step if isinstance(step, Entry) else Entry(step))
        self.cursor = len(self.entries)
        return dropped

    def drop_oldest(self, n: int) -> int:
        n = max(0, min(int(n), len(self.entries)))
        if n == 0:
            return 0
        self.first = self.entries[n - 1].seq
        del self.entries[:n]
        self.cursor = max(0, self.cursor - n)
        if self.morph_target is not None:
            mt = self.morph_target - n
            self.morph_target = mt if mt >= 0 else None
        return n

    def delete_past(self) -> int:
        return self.drop_oldest(self.cursor)

    def reset(self) -> None:
        self.entries = []
        self.cursor = 0
        self.morph_target = None
        self.sums, self.loose, self.half, self.off = {}, set(), set(), {}
        self.waits, self.stuck, self._span, self.unknown = False, None, None, 0     # they were about the steps that are gone

    def positions_of(self, target: str) -> list:
        return [i for i, e in enumerate(self.entries) if e.target == target]

    # ------------------------------------------------------------------ goto
    def goto(self, pos: int, states: dict, join_hook=None, final: bool = True) -> dict:
        """final: False for a move of a drag, whose position isn't remembered (note reads what changed)."""
        lo, hi = self.reach()
        pos = max(lo, min(int(pos), hi))
        changed: dict = {}
        cur = self.cursor
        order = range(cur, pos) if pos > cur else range(cur - 1, pos - 1, -1)
        entries = [self.entries[i] for i in order]
        moving = {e.meta["target"] for e in entries if e.meta.get("kind", DELTA) == DELTA} & set(states)
        for target in moving | (self.loose | self.half) & set(states):     # what is written whole is checked too
            self.check(target, states[target])
        whole = self.loose & set(states)
        for target in whole:
            changed[target] = {TOPO_MARK}        # the mesh holds something else: written whole
        if entries:
            try:
                n = self.cross(order, states, join_hook, changed)
            except Exception:
                self.half |= {e.target for e in entries if self.sums.get(e.target)}
                raise
            pos = cur + n * order.step           # short of pos: beside a step that can't be read (step)
        self.loose -= whole                      # only now: a crossing that raises leaves the mark
        self.cursor = pos
        for target in changed.keys() & set(states):
            states[target].at = (self.uid, self._id(pos))
        if final:
            for target in states:
                if states[target].at == (self.uid, self._id(pos)):
                    self.note(target, states[target])
        return changed

    def _id(self, pos: int) -> int:
        return self.entries[pos - 1].seq if pos else self.first

    def note(self, target: str, st) -> None:
        """st and the mesh both hold target's data as recorded at the cursor: remember what that looks like."""
        if MR_KEY in st.light:                   # a Multires snapshot alone isn't the mesh: noted when it is read back
            return
        here = self._id(self.cursor)
        if not self.fits(target, self.cursor, st):
            self.sums.setdefault(target, {}).setdefault(here, []).append(st.checksums())
        st.at = (self.uid, here)
        self.loose.discard(target)

    def settle(self, target: str, st) -> None:
        """The mesh is what st says: written whole no longer, unless st is known not to be the cursor's data."""
        if target in self.loose and (not self.seen(target) or self.fits(target, self.cursor, st)):
            self.loose.discard(target)

    def seen(self, target: str) -> bool:
        """Is it known what target's data looks like at the cursor?"""
        return bool(self.sums.get(target, {}).get(self._id(self.cursor)))

    def fits(self, target: str, pos: int, st) -> bool:
        now = st.checksums().items()
        return any(s.items() <= now for s in self.sums.get(target, {}).get(self._id(pos), ()))

    def find(self, target: str, st) -> int | None:
        """The position nearest the cursor whose recorded data st holds, or None."""
        order = sorted(range(len(self.entries) + 1), key=lambda p: abs(p - self.cursor))
        return next((p for p in order if st.at == (self.uid, self._id(p)) or self.fits(target, p, st)), None)

    def check(self, target: str, st) -> None:
        """The one check before differences are applied: is st the data of the cursor's position? If it isn't, that
        data is made again in st, from the nearest position whose whole data is at hand (st itself when it is another
        position's, or a step's snapshot), and target is loose. WrongBase, with st as it was, if it can't be."""
        cur, here = self.cursor, self._id(self.cursor)
        if st.at == (self.uid, here) or not self.seen(target) and target not in self.half:
            self.half.discard(target)
            return
        if self.fits(target, cur, st):
            st.at = (self.uid, here)
            self.half.discard(target)
            return
        p = self.find(target, st)
        starts = [] if p is None else [(abs(p - cur), p, None)]
        for i, e in enumerate(self.entries):
            if e.target == target and e.meta.get("kind") == TOPO:
                starts += [(abs(i - cur), i, "before"), (abs(i + 1 - cur), i, "after")]
        for _far, p, side in sorted(starts, key=lambda s: s[0]):
            tmp = st.copy()
            if side is not None:
                snap = getattr(self.step(p), side, None)       # no step: it can't be read, or no jump gets to it
                if snap is None:
                    continue
                tmp.set_snapshot(snap)
                p += side == "after"
            path = range(p, cur) if p < cur else range(p - 1, cur - 1, -1)
            if any(self.entries[i].target == target and self.entries[i].meta.get("kind", DELTA) not in (DELTA, DATA, TOPO)
                   for i in path):
                continue
            if self.cross(path, {target: tmp}, None, {}) == len(path) and self.fits(target, cur, tmp):
                st.set_snapshot(Snapshot(dict(tmp.counts), tmp.arrays))
                st.at = (self.uid, here)
                self.half.discard(target)
                self.loose.add(target)
                return
        raise WrongBase(f"{target}: the data is not that of step {cur}")

    def cross(self, order: range, states: dict, join_hook, changed: dict) -> int:
        """The loop of goto over the steps at these places; returns how many it crossed (it stops before one that
        can't be read, the states are then those beside it). Consecutive packed DELTA steps of one object are crossed by one engine
        call (apply_steps), which stops before any step it doesn't take (other kinds and formats,
        extras, channels that appear or go, damage); that step is then crossed here, one at a time,
        so results are those of tests/reference/history.py. The engine call releases
        the GIL; its helper threads (decompressing ahead) run no Python, so they don't compete with
        Blender's main thread for the interpreter as Python threads did. Steps of an object that is
        not being moved are skipped without being decoded."""
        run, forward = _native.ENGINE.apply_steps, order.step > 0
        entries = [self.entries[i] for i in order]
        i, n = 0, len(entries)
        while i < n:
            e = entries[i]
            target = e.target
            if target not in states:
                i += 1                 # object not being moved: skipped without unpacking
                continue
            blobs = []
            j = i
            while j < n:
                x = entries[j]
                m = x.meta
                # the engine stops at a step with extras: handing it the rest again after each is n * n
                if x.step is not None or m["target"] != target or m.get("kind", DELTA) != DELTA or m.get("extra"):
                    break
                b = x.blob
                if type(b) is not bytes:
                    break
                blobs.append(b)
                j += 1
            if blobs:
                st = states[target]
                kept, st.sums, st.at = st.sums, {}, None        # (none kept if it raises half way)
                done, keys = run(blobs, st.light, forward)      # deltas: channels only (R069)
                st.sums = {k: s for k, s in kept.items() if k not in keys}
                if keys:
                    changed.setdefault(target, set()).update(keys)
                    st.removed.difference_update(keys)
                i += done
                if done < len(blobs):
                    e = entries[i]     # the step it stopped at, crossed below
                else:
                    continue
            step = self.step(order[i])
            if step is None:
                break
            History._cross(e, step, forward, states, join_hook, changed)
            i += 1
        return i

    @staticmethod
    def _cross(entry: Entry, step: Step, forward: bool, states: dict, join_hook, changed: dict) -> None:
        target = entry.target
        st = states[target]
        if step.records:
            # data records: applied before the mesh part going forward, after it going back, so a
            # step is undone in the reverse order of how it was done
            if forward:
                History._records(step, True, states, changed)
            else:
                History._mesh(entry, step, False, st, states, join_hook, changed)
                History._records(step, False, states, changed)
                return
        History._mesh(entry, step, forward, st, states, join_hook, changed)

    @staticmethod
    def _records(step: Step, forward: bool, states: dict, changed: dict) -> None:
        snaps = (step.extra or {}).get(SNAPSHOTS_KEY) if step.kind == DATA else None
        for rec in (step.records if forward else reversed(step.records)):
            rs = states.get(rec.target)
            if rs is not None:
                if snaps:
                    rs.snaps.update(snaps)
                    # #500: another mesh: in memory its state is that one's from here on, as on screen (runtime._crossings)
                    if step.extra.get("mesh") == "read" and (came := snaps.get(rec.changes.get("data", (None, None))[forward])):
                        rs.set_snapshot(came)
                changed.setdefault(rec.target, set()).update(rs.apply_record(rec, forward))

    @staticmethod
    def _mesh(entry: Entry, step: Step, forward: bool, st, states: dict, join_hook, changed: dict) -> None:
        target = entry.target
        kind = step.kind
        if kind == DATA:
            return
        if kind == DELTA:
            if step.deltas:
                keys = changed.setdefault(target, set())
                for d in step.deltas:
                    st.apply_delta(d, forward)
                    keys.add(d.key)
            return
        if kind == JOIN and join_hook is not None:
            res = join_hook(step, forward, states)
            changed.setdefault(target, set()).add(TOPO_MARK)
            if isinstance(res, dict):
                for uid, keys in res.items():
                    changed.setdefault(uid, set()).update(keys)
            elif res is not None:
                for uid in res:
                    changed.setdefault(uid, set()).add(TOPO_MARK)
            return
        # TOPO, or JOIN without hook
        snap = step.after if forward else step.before
        if snap is not None:
            st.set_snapshot(snap)
        changed.setdefault(target, set()).add(TOPO_MARK)
