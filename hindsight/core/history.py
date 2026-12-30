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
from . import step as _step
from .step import is_unknown as _is_unknown
from .types import (
    DATA, DELTA, JOIN, MISSING, TOPO,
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
    # (the same record if it lacks nothing: keyed._OWN knows it by that)
    return old if all(k in old and (old[k] is v or old[k] == v) for k, v in new.items()) else {**old, **new}


class Body:
    """The recorded shape of ONE mesh datablock at the cursor: its counts and mesh channels."""

    __slots__ = ("counts", "_arrays", "removed", "_topo")

    def __init__(self, counts: dict, arrays: dict):
        self.counts = dict(counts)
        self._arrays = dict(arrays)   # key -> flat native array, not copied: read-only where a step holds it (_ensure)
        self._topo = None             # R069: {topology key: topopack.pack_array(...)} while packed
        self.removed = set()          # keys whose attribute must be deleted from the mesh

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


BODIES: dict = {}       # mesh id -> Body: one for each mesh, however many objects use it
MESH = ("rna", "data")  # the recorded value that names the mesh an object uses


def _passes(name: str) -> property:
    return property(lambda st: getattr(st.body, name), lambda st, v: setattr(st.body, name, v))


def crossed(h, order: range, uid: str, state, kin=()) -> list:
    """[(History, place)] of the steps at these places of h that can change the shape `state` shows on object uid, in the
    order the slider crosses them. As goto does, a step counts by its mesh, whoever made the stroke; by its object only
    where it or the state names no mesh. kin: (History, cursor) of the other lists that go along."""
    mesh = getattr(state, "mesh_id", None)
    rows = [(h, i) for i in order] + [(x, i) for x, to in kin for i in range(min(x.cursor, to), max(x.cursor, to))]
    if kin:
        rows.sort(key=lambda r: r[0].entries[r[1]].seq, reverse=order.step < 0)

    def counts(e):
        if e.copy or e.kind == JOIN:
            return not e.copy
        if e.kind == DATA:
            return e.target == uid or bool(mesh) and mesh in ((e.meta.get("extra") or {}).get("bodies") or ())
        return e.of == mesh if e.of and mesh else e.target == uid
    return [(x, i) for x, i in rows if counts(x.entries[i])]


def kept_bodies(extra, of) -> dict:
    """{mesh id: (before, after)}: the whole Bodies a "Back to step N" holds. An older one held those of one mesh."""
    extra = extra or {}
    s = extra.get(SNAPSHOTS_KEY) or {}
    if "bodies" in extra:
        return {u: (s[u + ":0"], s[u + ":1"]) for u in extra["bodies"]}
    return {of: (s["left"], s["after"])} if "left" in s else {}


class MeshState:
    """Current recorded state of ONE object (or other datablock) at the cursor: the values data adapters
    record ((adapter, path) -> value). Its Body is the one BODIES has for the mesh its values name (mesh: the one it
    uses, for an object whose values aren't recorded). Made with arrays and no mesh it is private: it has its own."""

    __slots__ = ("_own", "values", "snaps", "mesh")
    counts, arrays, light, removed = map(_passes, ("counts", "arrays", "light", "removed"))

    def __init__(self, counts: dict, arrays: dict, values: dict | None = None, mesh: str | None = None):
        body = Body(counts, arrays)
        self._own = body if mesh is None else Body({}, {})
        if mesh is not None:
            BODIES[mesh] = body
        self.mesh = mesh
        self.values = dict(values or {})   # (adapter, path) -> value; absent = MISSING
        self.snaps = {}               # uid -> Snapshot carried by crossed data steps (objects to recreate)

    @property
    def private(self) -> bool:
        return bool(self._own.counts)

    @property
    def mesh_id(self) -> str | None:
        u = self.values.get(MESH)
        return u if isinstance(u, str) else self.mesh

    @property
    def body(self) -> Body:
        u = None if self._own.counts else self.mesh_id
        return self._own if u is None else BODIES.setdefault(u, Body({}, {}))

    def __getattr__(self, name: str):
        if name == "body" or name in MeshState.__slots__:       # a copy asks before it has one
            raise AttributeError(name)
        return getattr(self.body, name)

    # ------------------------------------------------------------------ data records
    def apply_record(self, rec: DataChange, forward: bool, olds: dict | None = None) -> set:
        """Set the recorded values to the side of the change we move to. Returns the changed keys."""
        out = set()
        a = rec.adapter
        for path, (old, new) in rec.changes.items():
            v = new if forward else olds.get((rec.target, a, path), old) if olds else old
            k = (a, path)
            if v is MISSING:
                self.values.pop(k, None)
            else:
                self.values[k] = known(v, self.values.get(k), path)
            out.add((DATA_MARK, a, path))
        return out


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


LATE = [None]        # runtime._late: records a step that came while the slider is back, see push


class History:
    """Undo timeline of one object (or of several after a join)."""

    def __init__(self, uid: str, members: list | None = None):
        self.uid = uid
        self.members = list(members) if members else [uid]
        self.entries: list = []
        self.cursor = 0
        self.enabled = True
        self.morph_target = None
        self._span = None       # reach(), kept: (first, last, the steps that bound it, steps, unknown)
        self.stood = None       # persist.replay: the step it stood on when the session crashed (#671)
        self.branch = None      # (position, entries, morph target, unknown) the session went on with below the file's state (#637)
        self.gone = 0           # how many of the file's steps lie below the first one here: unreadable, deleted or cleared
        self.below = 0          # the number of the step deleted or cleared last, right below the first one here; 0: none
        self.waits = False      # the first recovered step ahead that nobody was shown (its entry): a change goes after them all (#496)
        self.stuck = None       # the first step that couldn't be shown after a crash (its entry): reach() ends there (#628)
        self.unknown = 0        # steps read at open in an encoding this build doesn't know (#66)

    def take_branch(self) -> None:
        """The interrupted session's steps, from where it went on (#637). For an object that is there again."""
        (self.cursor, self.entries, self.morph_target, self.unknown), self.branch, self._span = self.branch, None, None

    def __len__(self) -> int:
        return len(self.entries)

    def __repr__(self) -> str:
        return f"<History {self.uid!r} {self.cursor}/{len(self.entries)}>"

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
            switch = (e.meta.get("extra") or {}).get("mesh") == "switched"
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
    def push(self, step: Step) -> bool:
        """After the last step, never in place of one: who records after going back goes to the end first (runtime.after_later).
        A path that forgot it is an error in the tests; in front of a person LATE records the change at the end. False: it did."""
        if self.cursor < len(self.entries):
            if _step.VERIFY or LATE[0] is None:
                raise ValueError("a step is only recorded after the last one")
            LATE[0](self, step)
            return False
        if isinstance(step, Step) and self.entries:
            _share_chain(self.entries[-1], step)
        self.entries.append(step if isinstance(step, Entry) else Entry(step))
        self.cursor = len(self.entries)
        return True

    def drop_oldest(self, n: int) -> int:
        n = max(0, min(int(n), len(self.entries)))
        if n == 0:
            return 0
        self.gone, self.below = self.gone + n, self.entries[n - 1].seq
        del self.entries[:n]
        self.cursor = max(0, self.cursor - n)
        if self.morph_target is not None:
            mt = self.morph_target - n
            self.morph_target = mt if mt >= 0 else None
        return n

    def delete_past(self) -> int:
        return self.drop_oldest(self.cursor)

    def reset(self) -> None:
        self.drop_oldest(self.cursor)
        self.entries = []
        self.cursor = 0
        self.morph_target = None
        self.waits, self.stuck, self._span, self.unknown, self.branch = False, None, None, 0, None     # they were about the steps that are gone

    def positions_of(self, target: str) -> list:
        return [i for i, e in enumerate(self.entries) if e.target == target]

    # ------------------------------------------------------------------ goto
    def goto(self, pos: int, states: dict, join_hook=None, shapes: dict | None = None, bodies: dict | None = None) -> dict:
        """Returns {object: keys}; shapes gets {mesh id: keys}. bodies: other Bodies than BODIES (a walk that shows nothing)."""
        lo, hi = self.reach()
        pos = max(lo, min(int(pos), hi))
        changed: dict = {}
        cur = self.cursor
        if pos != cur:
            forward = pos > cur
            n = self.cross(range(cur, pos) if forward else range(cur - 1, pos - 1, -1), states, join_hook, changed,
                           {} if shapes is None else shapes, BODIES if bodies is None else bodies)
            pos = cur + n if forward else cur - n       # short of pos: beside a step that can't be read (step)
        self.cursor = pos
        return changed

    def cross(self, order: range, states: dict, join_hook, changed: dict, shapes: dict, bodies: dict) -> int:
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
            j, of = i, e.of
            while j < n:
                x = entries[j]       # its of and blob read in place: two calls for each step are a third of a long jump
                if x.step is not None or x.target != target or ((x.meta.get("extra") or {}).get("of") or x.stamp) != of or x.meta.get("kind", DELTA) != DELTA or x.copy:
                    break
                b = x._bc[0]
                if type(b) is not bytes:
                    b = x.blob
                if type(b) is not bytes:
                    break
                blobs.append(b)
                j += 1
            if blobs:
                body = bodies.get(of)
                if body is None or not body.counts:
                    self._stop(e, forward, bodies)
                    break
                done, keys = run(blobs, body.light, forward)      # deltas: channels only (R069)
                if keys:
                    changed.setdefault(target, set()).update(keys)
                    shapes.setdefault(of, set()).update(keys)
                    body.removed.difference_update(keys)
                i += done
                if done < len(blobs):
                    e = entries[i]     # the step it stopped at, crossed below
                else:
                    continue
            step = self.step(order[i])
            if step is None:
                break
            if not self._ready(order[i], step, forward, bodies):
                self._stop(e, forward, bodies)
                break
            History._cross(e, step, forward, states, join_hook, changed, shapes, bodies)
            i += 1
        return i

    def _stop(self, entry: Entry, forward: bool, bodies: dict) -> None:
        """No id or no Body for its mesh: never played on another one. Ahead it is a wall; going back, the cursor stays."""
        if forward and bodies is BODIES:
            self.stuck, self._span = entry, None

    def _ready(self, i: int, step: Step, forward: bool, bodies: dict) -> bool:
        """Is there a Body of the mesh whose shape the step at i holds? One that isn't there is filled from what an old
        switch (#157) or a change of mesh (#160) kept of it."""
        e, x = self.entries[i], step.extra or {}
        kept, fill = x.get(SNAPSHOTS_KEY) or {}, {}
        if x.get("mesh") == "switched" and "left" not in kept:
            if forward:
                fill = {e.of: kept.get("after")}
            else:           # before it: the mesh the steps before it are of
                was = next((p.of for p in reversed(self.entries[:i]) if p.target == e.target and p.of not in (None, e.of)), None)
                fill = {was: kept.get("before")}
        elif x.get("mesh"):
            fill = {u: s for u, s in kept.items() if u not in ("before", "after", "left")}
        for u, snap in fill.items():
            if u is not None and snap is not None and not getattr(bodies.get(u), "counts", None):
                bodies[u] = Body({}, {})
                bodies[u].set_snapshot(snap)
        counts = getattr(bodies.get(e.of), "counts", None)
        if e.stamp and step.kind == DELTA and counts and not e.copy:     # the mesh was guessed, and it has fewer points than the step moves
            parts = ((d.idx, d.key.split("|")) for d in step.deltas or () if len(d.idx))
            if any(len(k) > 1 and int(idx[-1]) >= counts.get(k[1], int(idx[-1]) + 1) for idx, k in parts):
                return False
        return step.kind in (DATA, JOIN) or bool(counts)

    @staticmethod
    def _cross(entry: Entry, step: Step, forward: bool, states: dict, join_hook, changed: dict, shapes: dict, bodies: dict) -> None:
        if step.records:
            # data records: applied before the mesh part going forward, after it going back, so a
            # step is undone in the reverse order of how it was done
            if forward:
                History._records(entry, step, True, states, changed)
            else:
                History._mesh(entry, step, False, states, join_hook, changed, shapes, bodies)
                History._records(entry, step, False, states, changed)
                return
        History._mesh(entry, step, forward, states, join_hook, changed, shapes, bodies)

    @staticmethod
    def _records(entry: Entry, step: Step, forward: bool, states: dict, changed: dict) -> None:
        snaps = (step.extra or {}).get(SNAPSHOTS_KEY) if step.kind == DATA else None
        for rec in (step.records if forward else reversed(step.records)):
            rs = states.get(rec.target)
            if rs is not None:
                if snaps:
                    rs.snaps.update(snaps)
                changed.setdefault(rec.target, set()).update(rs.apply_record(rec, forward, entry.olds))

    @staticmethod
    def _mesh(entry: Entry, step: Step, forward: bool, states: dict, join_hook, changed: dict, shapes: dict, bodies: dict) -> None:
        target, kind = entry.target, step.kind

        def touched(mesh, keys):
            shapes.setdefault(mesh, set()).update(keys)
            changed.setdefault(target, set()).update(keys)
        if kind == DATA:
            for u, sides in kept_bodies(step.extra, entry.of).items():
                bodies.setdefault(u, Body({}, {})).set_snapshot(sides[forward])
                touched(u, {TOPO_MARK})
            return
        if kind == DELTA:
            for d in () if entry.copy else step.deltas or ():
                bodies[entry.of].apply_delta(d, forward)
                touched(entry.of, {d.key})
            return
        if kind == JOIN and join_hook is not None:
            res = join_hook(step, forward, states)
            res = res if isinstance(res, dict) else {uid: {TOPO_MARK} for uid in res or ()}
            for uid, keys in {**res, target: {TOPO_MARK, *res.get(target, ())}}.items():
                changed.setdefault(uid, set()).update(keys)
                if (st := states.get(uid)) is not None and st.mesh_id and not st.private:
                    shapes.setdefault(st.mesh_id, set()).add(TOPO_MARK)
            return
        # TOPO, or JOIN without hook
        snap = step.after if forward else step.before
        if snap is not None:
            bodies.setdefault(entry.of, Body({}, {})).set_snapshot(snap)
        touched(entry.of, {TOPO_MARK})
