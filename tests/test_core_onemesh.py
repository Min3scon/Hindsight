"""One history per mesh (#499, #597): the steps several objects recorded of one mesh, put into one list. No bpy.

Made-up sessions whose every shape is known: the list that comes back must give those shapes bit for bit, or be
refused with a reason. A wrong shape is never allowed, a refusal is.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R

import numpy as np

from hindsight.core import delta
from hindsight.core.history import MeshState
from hindsight.core.onemesh import _solve, one_list
from hindsight.core.types import (ADD, DATA, DELTA, JOIN, POSITION_KEY as POS, MASK_KEY as MASK, TOPO, XOR, ChannelDelta,
                                  DataChange, Entry, Snapshot, Step)

VG, HIDE, SETS, IMG = "vg:Group|POINT|FLOAT", ".hide_vert|POINT|BOOLEAN", "sets|POINT|INT", "img:a|POINT|FLOAT_COLOR"


def bits(a):
    return delta.view_bits(np.ascontiguousarray(a))


def fresh(rng, n):
    return {POS: rng.normal(0, 1, n * 3).astype(np.float32)}


def snap(shape):
    return Snapshot({"POINT": shape[POS].size // 3}, {k: v.copy() for k, v in shape.items()})


def same(a, b):
    """Equal to the bit, a missing layer counting as zeros."""
    return all((bits(a[k]).size == bits(b[k]).size and np.array_equal(bits(a[k]), bits(b[k]))) if k in a and k in b
               else not bits(a.get(k, b.get(k))).any() for k in set(a) | set(b))


def between(old, new, op):
    out = []
    for k in sorted(set(old) | set(new)):
        o, n = (s.get(k, np.zeros_like(old.get(k, new.get(k)))) for s in (old, new))
        d = delta.diff(k, o, n, (k in old, k in new))
        if d is not None:
            if op == XOR:
                d = ChannelDelta(k, d.idx, delta.as_xor(d, o), d.exists, XOR)
            out.append(d)
    return out


def play(shape, deltas, times, op):
    """The shape with the deltas added `times` times (XOR: when odd), as a slider in the old builds would."""
    shape = {k: v.copy() for k, v in shape.items()}
    for d in deltas:
        a = shape.setdefault(d.key, np.zeros(shape[POS].size // 3 * d.vals.shape[1], {4: np.float32}.get(
            d.vals.itemsize, np.bool_) if d.key != SETS else np.int32))
        b = bits(a).reshape(-1, d.vals.shape[1])
        if op == XOR:
            b[d.idx] ^= d.vals if times % 2 else d.vals ^ d.vals
        else:
            b[d.idx] += d.vals * np.array(times % 2 ** (8 * d.vals.itemsize), dtype=d.vals.dtype)
    return shape


def stroke(rng, shape):
    """The shape after one made-up change."""
    new = {k: v.copy() for k, v in shape.items()}
    p = new[POS].reshape(-1, 3)
    n = len(p)
    rows = rng.choice(n, int(rng.integers(1, max(2, n // 2))), replace=False)
    what = rng.integers(12)
    if what < 3:
        p[rows] += rng.normal(0, 0.002, (len(rows), 3)).astype(np.float32)
    elif what < 7:
        p[rows] += rng.normal(0, rng.choice([0.3, 3]), (len(rows), 3)).astype(np.float32)
    elif what == 7:         # the same change can be made twice for real, and gives the same difference both times
        [lambda: np.multiply(p, 2, p), lambda: np.negative(p, p), lambda: np.add(p[:, 2], 0.25, p[:, 2])][rng.integers(3)]()
    elif what == 8:
        new.setdefault(MASK, np.zeros(n, np.float32))[rows] = rng.random(len(rows)).astype(np.float32)
    elif what == 9:
        new.setdefault(VG, np.zeros(n, np.float32))[rows] = rng.choice([0, 0.5, 1], len(rows)).astype(np.float32)
    elif what == 10:
        h = new.setdefault(HIDE, np.zeros(n, np.bool_))
        h[rows] = ~h[rows]
    else:
        new.setdefault(SETS, np.zeros(n, np.int32))[rows] += 1
    return new


def grid(rng, n):
    """Coordinates from 1 to 1.5 in steps of 1/4096: adding to them is exact, the same change twice has the same bits."""
    return {POS: (1 + rng.integers(0, 2048, n * 3) / 4096).astype(np.float32)}


def shear(shape, a=0, b=2, by=1 / 16):
    new = {k: v.copy() for k, v in shape.items()}
    new[POS][a::3] += np.float32(by) * (new[POS][b::3] - 1)
    return new


def tool(rng, n):
    """A change that can be made again, on whatever shape is there then."""
    what, (a, b), by = rng.integers(6), rng.permutation(3)[:2], rng.choice([1 / 32, 1 / 16, -1 / 16])
    rows = np.sort(rng.choice(n, int(rng.integers(1, n)), replace=False))
    push = (rng.integers(-60, 60, (len(rows), 3)) / 4096).astype(np.float32)
    at = float(rng.choice([1, 1.25]))

    def use(shape):
        if shape[POS].size != n * 3:
            return shear(shape, a, b, by)
        new = {k: v.copy() for k, v in shape.items()}
        p = new[POS].reshape(-1, 3)
        if what == 3:
            p[rows] += push
        elif what == 4:
            p[:, a] = 2 * at - p[:, a]
        elif what == 5:
            np.negative(p[:, a], p[:, a])
        else:
            return shear(shape, a, b, by)
        return new
    return use


class Session:
    """Objects of one mesh, each with its own list, as the old builds left them: the true shape after every step.
    again: the same tool is really used twice, by other objects too, and more whole meshes are known."""

    def __init__(self, seed, again=False):
        rng = self.rng = np.random.default_rng(seed)
        use = None
        self.op = XOR if rng.random() < 0.25 else ADD
        nl = int(rng.integers(2, 4))
        busy = nl - 1 if rng.random() < 0.15 else nl
        self.lists, self.truth = [[] for _ in range(nl)], [(grid if again else fresh)(rng, int(rng.integers(20, 300)))]
        self.log, self.whole, seq = [], [], 1        # log: (list, deltas or None, is a double)
        if rng.random() < 0.5:
            self.whole.append((1, snap(self.truth[0])))
        for _ in range(int(rng.integers(1, 12))):
            seq += int(rng.integers(1, 4))
            who, now = int(rng.integers(busy)), self.truth[-1]
            run = []
            for w, ds, dbl in reversed(self.log):
                if w == who or ds is None:
                    break
                run += [] if dbl else [ds]
            if run and rng.random() < 0.6:           # it finds the others' change and records it once more
                run = run[:int(rng.integers(1, len(run) + 1))]
                old = now
                for ds in run:
                    old = play(old, ds, -1, self.op)
                self.add(who, seq, between(old, now, self.op), now, True)
                continue
            if again and rng.random() < 0.8:
                if use is None or rng.random() < 0.4:
                    use = tool(rng, now[POS].size // 3)
                new = self.truth[-2] if rng.random() < 0.15 and self.log and self.log[-1][1] is not None else use(now)
                self.add(who, seq, between(now, new, self.op), new, False)
                continue
            if rng.random() < 0.1:
                new = fresh(rng, int(rng.integers(20, 300)))
                self.lists[who].append(Step(seq, "Remesh", "OBJECT", "ob%d" % who, 0.0, TOPO, before=snap(now), after=snap(new)))
                self.log.append((who, None, False)); self.truth.append(new)
                continue
            if rng.random() < 0.1 and run:           # another object's slider stands back while this one is changed
                away = play(now, run[0], -1, self.op)
                ds = between(away, stroke(rng, away), self.op)
                self.add(who, seq, ds, play(now, ds, 1, self.op), False)
                continue
            new = stroke(rng, now)
            self.add(who, seq, between(now, new, self.op), new, False)
        order = sorted((s.seq, w, i) for w, l in enumerate(self.lists) for i, s in enumerate(l))
        self.at = len(order) if rng.random() < 0.5 else int(rng.integers(len(order) + 1))
        self.cursors = [sum(w == x for _s, w, _i in order[:self.at]) for x in range(nl)]
        for q, (seq, _w, _i) in enumerate(order):
            if again and rng.random() < 0.3:
                self.whole.append((seq + 0.5, snap(self.truth[q + 1])))
        file, lo, hi = self.truth[self.at], self.at, self.at
        while lo and self.log[lo - 1][1] is not None:
            lo -= 1
        while hi < len(order) and self.log[hi][1] is not None:
            hi += 1
        for _w, ds, dbl in self.log[lo:hi]:
            if dbl:
                file = play(file, ds, -int(rng.choice([0, 1, 1, 2])), self.op)
        self.file = file

    def add(self, who, seq, ds, new, dbl):
        self.lists[who].append(Step(seq, "Stroke", "SCULPT", "ob%d" % who, 0.0, DELTA, deltas=ds))
        self.log.append((who, ds, dbl)); self.truth.append(new)

    def convert(self):
        lists = [[Entry(s) for s in l] for l in self.lists]
        for l in lists[::2]:
            for e in l:
                e.pack("zlib")
        s = snap(self.file)
        return one_list(lists, self.cursors, MeshState(s.counts, s.arrays), self.whole)


def shapes(res):
    """Every shape the one list gives, walked as History does from the repaired mesh."""
    out = {}
    for order, forward in ((range(res.cursor - 1, -1, -1), False), (range(res.cursor, len(res.entries)), True)):
        s = res.state.to_snapshot()
        st = MeshState(s.counts, s.arrays)
        out[res.cursor] = {k: v.copy() for k, v in s.arrays.items()}
        for i in order:
            step = res.entries[i].load()
            if step.kind == TOPO:
                st.set_snapshot(step.after if forward else step.before)
            for d in step.deltas:
                st.apply_delta(d, forward)
            out[i + forward] = {k: v.copy() for k, v in st.arrays.items()}
    return [out[i] for i in range(len(res.entries) + 1)]


COUNT = int(os.environ.get("HS_ONEMESH_PAIRS", "1000"))


def test_made_up_sessions_bit_for_bit(again=False):
    good, refused, wrong, damaged, why = 0, 0, [], 0, {}
    for seed in range(COUNT):
        with np.errstate(all="ignore"):
            s = Session(seed + again * 10 ** 6, again)
            before = snap(s.file)
            res = s.convert()
            assert res.reason, "it always says why"
            if res.entries is None:
                refused += 1
                why[res.reason] = why.get(res.reason, 0) + 1
                continue
            got = shapes(res)
            seqs = sorted(x.seq for l in s.lists for x in l)
            ok = [e.seq for e in res.entries] == seqs and len(got) == len(s.truth) and all(map(same, got, s.truth))
        assert same(before.arrays, s.file), "what was passed in is unchanged"
        good += ok
        damaged += ok and not same(s.file, s.truth[s.at])
        if not ok:
            wrong.append(seed)
    print(f"  {'the same change made twice: ' * again}{good} of {COUNT} bit for bit ({damaged} of them repaired), {refused} refused, {len(wrong)} wrong {wrong[:8]}")
    for r, n in sorted(why.items(), key=lambda x: -x[1]):
        print(f"    {n:4d} refused: {r}")
    assert not wrong
    assert good > COUNT * (0.25 if again else 0.5) and damaged > COUNT * 0.05, "refusing everything is no converter"


def test_made_up_sessions_with_the_same_change_made_twice():
    test_made_up_sessions_bit_for_bit(True)


def pair():
    """Two lists, the second one holding the first one's stroke again, and the mesh it is missing from once."""
    rng = np.random.default_rng(5)
    a = fresh(rng, 200)
    b = {POS: a[POS].copy()}
    b[POS][:300] = (rng.normal(0, 1, 300) * 10 ** rng.uniform(-3, 0, 300)).astype(np.float32)   # crosses many exponents
    ds = between(a, b, ADD)
    st = [Step(q, "Stroke", "SCULPT", o, 0.0, DELTA, deltas=ds) for q, o in ((3, "copy"), (4, "original"))]
    return a, b, ds, st


def convert(lists, cursors, shape, whole=()):
    s = snap(shape)
    return one_list([[Entry(x) for x in l] for l in lists], cursors, MeshState(s.counts, s.arrays), whole)


def test_a_double_is_repaired_and_stays_listed():
    a, b, ds, (x, y) = pair()
    flat = {POS: a[POS].copy()}
    flat[POS][:300] = 0         # from 0 to anywhere: once more or once less gives no shape at all, no whole mesh needed
    ds0 = between(flat, b, ADD)
    x0, y0 = (Step(q, "Stroke", "SCULPT", o, 0.0, DELTA, deltas=ds0) for q, o in ((3, "copy"), (4, "original")))
    for a, ds, x, y, whole in ((a, ds, x, y, [(1, snap(a))]), (flat, ds0, x0, y0, [(1, snap(flat))]), (flat, ds0, x0, y0, ())):
        res = convert([[x], [y]], [0, 0], play(a, ds, -1, ADD), whole)
        assert res.entries and [e.seq for e in res.entries] == [3, 4] and res.cursor == 0, res.reason
        assert same(res.state.arrays, a) and not res.entries[1].load().deltas
        assert all(map(same, shapes(res), [a, b, b]))


def test_a_big_stroke_can_need_a_whole_mesh():
    """Added once more, this stroke makes a shape 300 times too large: strange, but not impossible. So it is refused."""
    a, _b, ds, (x, y) = pair()
    res = convert([[x], [y]], [0, 0], play(a, ds, -1, ADD))
    assert res.entries is None and "how often" in res.reason, res.reason


def test_the_same_shear_on_both_objects():
    """Both shears are real and have the same bits. Taken for a double, the shape after the second one would be wrong."""
    a = grid(np.random.default_rng(8), 5000)
    b = shear(a)
    c = shear(b)
    ds = between(a, b, ADD)
    assert same(play(b, ds, 1, ADD), c) and np.unique(ds[0].vals).size > 1000, "the same bits, many numbers"
    x, y = (Step(q, "Shear", "EDIT", "o%d" % q, 0.0, DELTA, deltas=ds) for q in (3, 4))
    first, last = (1, snap(a)), (9, snap(c))
    for cur, file in (([0, 0], a), ([1, 0], b), ([1, 1], c)):
        assert convert([[x], [y]], cur, file).entries is None
        res = convert([[x], [y]], cur, file, [first])
        assert res.entries is None or (cur == [1, 1] and all(map(same, shapes(res), [a, b, c]))), res.reason
        res = convert([[x], [y]], cur, file, [first, last])
        assert res.entries and all(map(same, shapes(res), [a, b, c])), res.reason
        res = convert([[x], [y]], cur, play(b, ds, sum(cur) - 2, ADD), [first, (9, snap(b))])     # and a real double
        assert res.entries and all(map(same, shapes(res), [a, b, b])), res.reason


def test_small_strokes_need_a_whole_mesh():
    """A small stroke looks fine however often it is added: without a whole mesh nobody can know, so it is refused."""
    a = fresh(np.random.default_rng(6), 200)
    b = {POS: a[POS].copy()}
    b[POS][:300] = np.nextafter(np.nextafter(b[POS][:300], 9), 9) * np.float32(1.0001)
    ds = between(a, b, ADD)
    x, y = (Step(q, "Stroke", "SCULPT", "o%d" % q, 0.0, DELTA, deltas=ds) for q in (3, 4))
    file = play(a, ds, -1, ADD)
    assert convert([[x], [y]], [0, 0], file).entries is None
    res = convert([[x], [y]], [0, 0], file, [(1, snap(a))])
    assert res.entries and same(res.state.arrays, a), res.reason


def test_the_same_change_made_twice_is_no_double():
    """Mirrored by one object and back by the other: bit for bit the same difference, and both are real."""
    a = fresh(np.random.default_rng(7), 200)
    b = {POS: -a[POS]}
    x, y = (Step(q, "Mirror", "EDIT", "o%d" % q, 0.0, DELTA, deltas=between(a, b, ADD)) for q in (3, 4))
    for cur, file in (([0, 0], a), ([1, 1], a), ([1, 0], b)):
        assert convert([[x], [y]], cur, file, [(1, snap(a))]).entries is None


def test_pixels_and_values_stay_where_they_belong():
    a, b, ds, (x, _y) = pair()
    px = ChannelDelta(IMG, np.arange(2, dtype=np.uint32), np.ones((2, 4), np.uint32), (True, True), ADD)
    rec = DataChange("rna", "copy", {"location": (0.0, 1.0)})
    move = Step(2, "Move", "OBJECT", "copy", 0.0, DATA, records=[rec])
    both = Step(3, "Stroke", "SCULPT", "copy", 0.0, DELTA, deltas=[*ds, px], records=[rec])
    only = Step(5, "Paint", "TEXTURE_PAINT", "original", 0.0, DELTA, deltas=[px])
    res = convert([[move, both], [only]], [2, 1], b)
    assert res.entries and [e.seq for e in res.entries] == [3], res.reason
    st = res.entries[0].load()
    assert [d.key for d in st.deltas] == [POS] and st.records == [rec]
    assert [[e.seq for e in l] for l in res.rest] == [[2, 3], [5]]
    assert [d.key for e in (res.rest[0][1], res.rest[1][0]) for d in e.load().deltas] == [IMG, IMG]


def test_hostile_input_is_refused():
    a, b, ds, (x, y) = pair()
    step = lambda seq=3, **kw: Step(seq, "Stroke", "SCULPT", "copy", 0.0, kw.pop("kind", DELTA), **kw)
    d = lambda idx, vals, key=POS, op=ADD: [ChannelDelta(key, np.asarray(idx, np.uint32), np.asarray(vals), (True, True), op)]
    u = lambda *s: np.ones(s, np.uint32)
    huge = Snapshot({"POINT": 2 ** 40}, {POS: a[POS]})
    huge2 = Snapshot({"POINT": 200, "FACE": 2 ** 40}, {POS: a[POS]})
    bad = {
        "a row outside": [[step(deltas=d([2 ** 31], u(1, 3)))], [y]],
        "too few values": [[step(deltas=d([1, 2, 3], u(2, 3)))], [y]],
        "wrong width": [[step(deltas=d([1], u(1, 2)))], [y]],
        "wrong type": [[step(deltas=d([1], np.ones((1, 3), np.uint8)))], [y]],
        "unknown layer": [[step(deltas=d([1], u(1, 1), "x|MOON|CHEESE"))], [y]],
        "no layer name": [[step(deltas=d([1], u(1, 1), ""))], [y]],
        "both kinds": [[step(deltas=d([1], u(1, 3), op=XOR))], [y]],
        "seq twice": [[x], [step(3, deltas=ds)]],
        "seq backwards": [[step(9, deltas=ds), x], [y]],
        "seq no number": [[step("3", deltas=ds)], [y]],
        "seq nan": [[step(float("nan"), deltas=ds)], [y]],
        "join": [[step(kind=JOIN)], [y]],
        "huge count": [[step(kind=TOPO, before=huge, after=huge)], [y]],
        "huge faces": [[step(kind=TOPO, before=snap(a), after=huge2)], [step(4, deltas=d([1], u(1, 1), "f|FACE|INT"))]],
        "half a topology step": [[step(kind=TOPO, before=snap(a))], [y]],
        "a whole mesh of another": [[step(kind=TOPO, before=snap(fresh(np.random.default_rng(1), 9)), after=snap(b))], [y]],
        "another mesh for a while": [[step(2, kind=DATA, extra={"mesh": "changed"}), x], [y]],
        "not a step": [[None], [y]],
    }
    for name, lists in bad.items():
        s = snap(a)
        try:
            entries = [[Entry(q) if q is not None else None for q in l] for l in lists]
            res = one_list(entries, [0] * len(lists), MeshState(s.counts, s.arrays))
        except Exception as e:
            raise AssertionError(f"{name}: raised {e!r}")
        assert res.entries is None and res.state is None and res.reason, name
        assert same(s.arrays, a), name
    good = [[Entry(x)], [Entry(y)]]
    torn = Entry(blob=Entry(x).to_bytes("zlib")[:-9], meta=x.meta())
    st = MeshState({"POINT": 200}, {POS: a[POS].copy()})
    for args in (([[torn], good[1]], [0, 0], st), (good, [0], st), (good, [0, 5], st), (good, [-1, 0], st), (good, [0, 0], None),
                 (good, ["0", 0], st), (good, [0, 0], MeshState({"POINT": 2 ** 40}, {POS: a[POS]})), (None, None, st),
                 (good, [0, 0], st, [(1, huge)]), (good, [0, 0], st, [("x", None)]),
                 ([[] for _ in range(10 ** 5)] + good, [0] * (10 ** 5 + 2), st)):
        res = one_list(*args)
        assert res.entries is None and res.reason, args


def dab(rng, shape):
    """A brush stroke with a soft edge, now and then on the mask."""
    p = shape[POS].reshape(-1, 3)
    d, r = np.linalg.norm(p - p[rng.integers(len(p))], axis=1), rng.uniform(0.1, 0.6)
    rows = np.flatnonzero(d < r)
    soft = ((1 - (d[rows] / r) ** 2) ** 2).astype(np.float32)
    new = {k: v.copy() for k, v in shape.items()}
    if rng.random() < 0.1:
        m = new.setdefault(MASK, np.zeros(len(p), np.float32))
        m[rows] = np.minimum(1, m[rows] + soft * np.float32(rng.uniform(0.2, 1)))
    else:
        new[POS].reshape(-1, 3)[rows] += (soft[:, None] * rng.normal(0, 0.15, 3)).astype(np.float32)
    return new


def long_session(seed, objects=2):
    """40 to 200 strokes on a body that `objects` objects share, 5 to 60 of them recorded twice: (truth, lists, cursors, file)."""
    rng = np.random.default_rng(seed)
    v = rng.normal(0, 1, (int(rng.integers(500, 20001)), 3))
    v /= np.linalg.norm(v, axis=1)[:, None]
    truth, lists, log, twice = [{POS: v.astype(np.float32).ravel()}], [[] for _ in range(objects)], [], int(rng.integers(5, 61))
    for q in range(int(rng.integers(40, 201))):
        who, now, run = int(rng.integers(objects)), truth[-1], []
        for w, ds, dbl in reversed(log):
            if w == who:
                break
            run += [] if dbl else [ds]
        if dbl := bool(run) and twice > 0:
            old, new, twice = now, now, twice - 1
            for ds in run:
                old = play(old, ds, -1, ADD)
        else:
            old, new = now, dab(rng, now)
        ds = between(old, new, ADD)
        lists[who].append(Step(q + 2, "Stroke", "SCULPT", "ob%d" % who, 0.0, DELTA, deltas=ds))
        log.append((who, ds, dbl)); truth.append(new)
    at = [len(log), int(rng.integers(1, len(log))), 0][seed % 3]
    file = truth[at]
    for _w, ds, dbl in log[at:]:
        if dbl:                 # the slider went back over it: taken off once too often
            file = play(file, ds, -1, ADD)
    assert sum(t[2] for t in log) >= 5
    return truth, lists, [sum(t[0] == w for t in log[:at]) for w in range(objects)], file


def test_long_sessions(known=True):
    good, wrong, why, n = 0, [], {}, max(3, COUNT // 10)
    for seed in range(n):
        with np.errstate(all="ignore"):
            truth, lists, cursors, file = long_session(seed)
            res = convert(lists, cursors, file, [(1, snap(truth[0])), (999, snap(truth[-1]))][:1 + seed % 2] if known else ())
            if res.entries is None:
                why[res.reason] = why.get(res.reason, 0) + 1
            elif len(res.entries) + 1 == len(truth) and all(map(same, shapes(res), truth)):
                good += 1
            else:
                wrong.append(seed)
    print(f"  long sessions, {'a whole mesh at the start' if known else 'no whole mesh'}: {good} of {n} bit for bit, {len(wrong)} wrong {wrong[:8]}, refused: {why}")
    assert not wrong and (good == n or not known)


def test_long_sessions_without_a_whole_mesh():
    test_long_sessions(False)


def test_many_changes_really_made_twice():
    """Twelve pushes, each made by both objects: a whole mesh at the end proves all of them, in one go."""
    rng, n = np.random.default_rng(4), 300
    truth, lists = [{POS: (0x3F800000 + rng.integers(0, 2 ** 22, n * 3)).astype(np.uint32).view(np.float32)}], [[], []]
    for q in range(24):
        if q % 2 == 0:
            push = rng.integers(1, 2 ** 17, 60).astype(np.uint32)
        new = {POS: truth[-1][POS].copy()}
        bits(new[POS])[q // 2 * 30:q // 2 * 30 + 60] += push
        lists[q % 2].append(Step(q + 2, "Push", "EDIT", "o", 0.0, DELTA, deltas=between(truth[-1], new, ADD)))
        truth.append(new)
    for at in (0, 13, 24):
        res = convert(lists, [(at + 1) // 2, at // 2], truth[at], [(1, snap(truth[0])), (99, snap(truth[-1]))])
        assert res.entries and all(map(same, shapes(res), truth)), res.reason


def test_a_topology_step_recorded_twice_proves_nothing():
    """What the second record of a remesh began with is not surely a shape the mesh had."""
    a, b, ds, (x, y) = pair()
    c = play(b, ds, 1, ADD)
    remesh = Step(5, "Remesh", "OBJECT", "original", 0.0, TOPO, before=snap(c), after=snap(b))
    first = Step(2, "Remesh", "OBJECT", "copy", 0.0, TOPO, before=snap(b), after=snap(a))
    res = convert([[first, x], [y, remesh]], [2, 2], b)
    assert res.entries is None and "made twice or recorded twice" in res.reason, res.reason


def test_solve():
    a = np.array([[2, 2, 0, 6], [0, 0, 3, 9], [4, 4, 0, 12]], np.uint32)
    own, found = _solve(a, 3, np.uint32(2 ** 32 - 1))
    assert own == {0, 2}, "an even step twice: the second one could be the first one again"
    assert {c: int(v[0]) for c, v in found.items()} == {2: 3}


def test_nothing_recorded():
    a = fresh(np.random.default_rng(1), 9)
    res = convert([[], []], [0, 0], a)
    assert res.entries == [] and res.cursor == 0 and same(res.state.arrays, a)


for t in (test_the_same_shear_on_both_objects, test_a_double_is_repaired_and_stays_listed,
          test_a_big_stroke_can_need_a_whole_mesh, test_small_strokes_need_a_whole_mesh,
          test_the_same_change_made_twice_is_no_double, test_pixels_and_values_stay_where_they_belong,
          test_hostile_input_is_refused, test_nothing_recorded, test_solve,
          test_many_changes_really_made_twice, test_a_topology_step_recorded_twice_proves_nothing,
          test_made_up_sessions_bit_for_bit,
          test_made_up_sessions_with_the_same_change_made_twice, test_long_sessions,
          test_long_sessions_without_a_whole_mesh):
    R.run(t)
R.finish()
