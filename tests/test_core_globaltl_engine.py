"""#137 (24.9): the global timeline and jump planning run in the engine. hindsight/core/globaltl.py's names (the
engine's) against tests/reference/globaltl.py, bit for bit through tests/equiv.py (the same result, the same arguments
after the call, the same exception class and message): registries drawn by hypothesis (strokes, operations on several
histories, steps joining an earlier operation, TOPO and DATA steps, two-member histories, cursors moved one by one,
what is visible) with every function and every g on them; then hostile ones (metas that aren't dicts, seqs, ops, modes
and cursors of other types, duck-typed entries and histories whose reads raise, junk groups and indexes). The kept
groups of bl/runtime.py (kept_groups, extend_groups): two registries built alike, one per side, through a run of
strokes, operations, scrubs, dropped steps, new histories and what is visible, the result, the state and the version
compared after every call.
Run: <bpy python> tests/test_core_globaltl_engine.py"""
import ast
import copy
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from tests import equiv  # noqa: E402
from tests.reference import globaltl as ref  # noqa: E402
from hindsight.core import globaltl  # noqa: E402
from hindsight.core.history import History  # noqa: E402
from hindsight.core.registry import Registry  # noqa: E402
from hindsight.core.types import Entry  # noqa: E402

NAMES = {"_visible_histories": "visible_histories", "_group_key": "group_key", "global_groups": "global_groups",
         "global_length": "global_length", "position_index": "position_index", "global_position": "global_position",
         "plan_index": "plan_index", "plan_global_goto": "plan_global_goto", "transition": "transition",
         "_stroke": "stroke_step", "pivot_entry": "pivot_entry", "kept_groups": "kept_groups",
         "extend_groups": "extend_groups", "hist_sig": "hist_sig"}


def test_globaltl_names_the_engine():
    """globaltl.py holds no function or loop, its names are the engine's; runtime.py's _groups and _extend_groups
    only call it (24.9)."""
    tree = ast.parse(open(globaltl.__file__, encoding="utf-8").read())
    for node in tree.body:
        assert not isinstance(node, (ast.FunctionDef, ast.For, ast.While, ast.If)), \
            f"globaltl.py still has {type(node).__name__} at line {node.lineno}"
    for py, eng in NAMES.items():
        assert getattr(globaltl, py) is getattr(globaltl._N, eng), py
    src = open(os.path.join(ROOT, "hindsight", "bl", "runtime.py"), encoding="utf-8").read()
    fns = {n.name: n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)}
    for name in ("_groups", "_extend_groups"):
        body = [n for n in fns[name].body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
        assert len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.Call), name
    assert "_hist_sig" not in fns and "_entry" not in fns, "moved to the engine"


# ------------------------------------------------------------------------------ worlds
class DE:
    """A duck-typed entry: its meta is whatever the test gives, or raises."""
    def __init__(self, meta, seq=None):
        self._meta, self._seq = meta, seq

    @property
    def meta(self):
        if isinstance(self._meta, BaseException):
            raise self._meta
        return self._meta

    @property
    def seq(self):
        if isinstance(self._seq, BaseException):
            raise self._seq
        return self._seq


class DH:
    """A duck-typed history (entries a tuple or list, a cursor that may raise)."""
    def __init__(self, uid, members, entries, cursor):
        self.uid, self.members, self.entries, self._cursor = uid, members, entries, cursor

    @property
    def cursor(self):
        if isinstance(self._cursor, BaseException):
            raise self._cursor
        return self._cursor


class DD(dict):
    """A dict whose get is its own."""
    def get(self, k, d=None):
        return dict.get(self, k, "SCULPT" if k == "mode" else d)


MODES = ["SCULPT", "VERTEX_PAINT", "EDIT", "WEIGHT_PAINT", "TEXTURE_PAINT", "OBJECT", None]


def _hostile_meta(rng, seq):
    r = rng.random()
    if r < 0.15:
        return {"seq": rng.choice(["7", 2.5, None, True, -3, 10 ** 20]), "kind": "DELTA"}
    if r < 0.3:
        return {"seq": seq, "kind": "DELTA", "extra": {"op": rng.choice(["3", 2.7, True, "x", None, [1], -1, b"2"])}}
    if r < 0.4:
        return {"seq": seq, "extra": rng.choice([[1], "op", None, 5, {"_snapshots": 1}])}
    if r < 0.5:
        return {"seq": seq, "mode": rng.choice([["SCULPT"], 3, "sculpt"]), "kind": rng.choice(["DELTA", 1, None])}
    if r < 0.6:
        return {"kind": "DELTA"}                                       # no seq
    if r < 0.7:
        return DD(seq=seq, kind="DELTA", extra=DD(op=seq))
    return rng.choice([None, [seq], "meta", 7])


def world(seed, hostile=False):
    """A registry like a session's: interleaved strokes, operations on several histories, steps joining an earlier
    operation, TOPO and DATA steps; hostile: odd metas, duck-typed entries and histories, odd cursors and uids."""
    rng = random.Random(seed)
    reg = Registry()
    hs = []
    for k in range(rng.randint(1, 6)):
        uid = f"h{k}" if not hostile or rng.random() < 0.8 else rng.choice([k, (k, "t"), f"h{k}"])
        members = [f"o{k}"] + (["joined"] if rng.random() < 0.2 else [])
        hs.append(History(uid, members) if not hostile or rng.random() < 0.8 else DH(uid, members, [], 0))
    seq = 1
    for _ in range(rng.randint(0, 90)):
        r = rng.random()
        if r < 0.12 and len(hs) > 1:                      # one operation on several histories
            op = seq
            for h in rng.sample(hs, rng.randint(2, len(hs))):
                h.entries.append(Entry(blob=b"x", meta={"seq": seq, "kind": "DATA", "mode": "OBJECT",
                                                       "target": h.members[0], "extra": {"op": op}}))
                seq += 1
            continue
        h = rng.choice(hs)
        if r < 0.17 and seq > 3:                          # a step joining an earlier operation (out of order)
            meta = {"seq": seq, "kind": "DATA", "extra": {"op": rng.randint(1, seq - 1)}}
        elif r < 0.6:
            meta = {"seq": seq, "kind": "DELTA", "mode": rng.choice(MODES[:5])}
        elif r < 0.7:
            meta = {"seq": seq, "kind": rng.choice(["TOPO", "DATA"]), "mode": rng.choice(MODES)}
        elif r < 0.75:
            meta = {"seq": seq, "kind": "DELTA", "mode": "SCULPT", "extra": {"_snapshots": {}}}
        elif r < 0.8:
            meta = {"seq": seq, "kind": "DELTA", "mode": "SCULPT", "extra": {"op": max(1, seq - rng.randint(0, 3))}}
        else:
            meta = {"seq": seq, "kind": "DELTA", "mode": "SCULPT", "extra": {}}
        meta["target"] = h.members[0]
        if hostile and rng.random() < 0.15:
            m = _hostile_meta(rng, seq)
            if rng.random() < 0.5:
                e = Entry(blob=b"x", meta={"seq": seq})
                e.meta = m
            else:
                e = DE(m if rng.random() < 0.9 else RuntimeError("meta read"), rng.choice([seq, None, "s"]))
        else:
            e = Entry(blob=b"x", meta=meta)
        h.entries.append(e)
        seq += 1
    for h in hs:
        n = len(h.entries)
        cur = n if rng.random() < 0.7 else rng.randint(0, n)
        if hostile and rng.random() < 0.2:
            cur = rng.choice([-1, n + 3, 2.0, "1", None, True])
        if isinstance(h, DH):
            if rng.random() < 0.5:
                h.entries = tuple(h.entries)
            h._cursor = cur if rng.random() < 0.9 else LookupError("cursor read")
        else:
            h.cursor = cur
        reg.histories[h.uid] = h
    reg.next_seq = seq
    return reg, rng


def visibles(reg, rng, hostile):
    members = sorted({m for h in reg.histories.values() for m in h.members})
    out = [None, set(rng.sample(members, rng.randint(0, len(members)))), frozenset(members[:1])]
    if hostile:
        out += [list(members[:2]), {members[0]: 1}, "o0"]
    return out


def gs(n, rng, hostile):
    out = sorted({-1, 0, n, n + 1} | {rng.randint(0, max(n, 0)) for _ in range(4)})
    return out + ([1.5, "2", None, True, 10 ** 20] if hostile else [])


def canon(o):
    """Engine histories and entries (no __dict__, compared by identity) and exceptions as plain values, for _diff."""
    if isinstance(o, BaseException):
        return ("exc", type(o).__name__, canon(o.args))
    if isinstance(o, History):
        return ("History", canon(o.uid), canon(o.members), canon(o.entries), canon(o.cursor))
    if isinstance(o, Entry):
        return ("Entry", canon(o.meta), o.blob)
    if isinstance(o, Registry):     # the engine's since #134: its fields are getsets, no __dict__
        return ("Registry", {n: canon(getattr(o, n, "<unset>")) for n, d in vars(Registry).items()
                             if type(d).__name__ == "getset_descriptor" and not n.startswith("__")})
    if isinstance(o, (list, tuple)):
        return type(o)(canon(x) for x in o)
    if isinstance(o, dict) and type(o) is dict:
        return {k: canon(v) for k, v in o.items()}
    if hasattr(o, "__dict__") and not isinstance(o, type):
        return ("obj", type(o).__name__, canon(dict(vars(o))))
    return o


def _same(fn, *args):
    """equiv.check with engine objects compared as values: the same result or exception, the arguments the same
    after the call (each side its own deep copy)."""
    out = []
    for f in (getattr(ref, fn), getattr(globaltl, fn)):
        a = copy.deepcopy(args)
        try:
            r = f(*a)
        except Exception as exc:    # noqa: BLE001 - compared
            r = exc
        out.append((r, a))
    (r, ra), (e, ea) = out
    if isinstance(r, BaseException) or isinstance(e, BaseException):
        assert equiv._exc(r) == equiv._exc(e), f"{fn}: reference {equiv._exc(r)}, engine {equiv._exc(e)}"
    else:
        w = equiv._diff(canon(r), canon(e))
        assert w is None, f"{fn}: result differs at {w}"
    w = equiv._diff(canon(ra), canon(ea))
    assert w is None, f"{fn}: argument differs after the call at {w}"
    return r


def run_world(seed, hostile):
    reg, rng = world(seed, hostile)
    for h in reg.histories.values():
        for e in h.entries[:30]:
            _same("_group_key", e)
            _same("_stroke", e)
        _same("hist_sig", h)
    for vis in visibles(reg, rng, hostile):
        _same("_visible_histories", reg, vis)
        groups = _same("global_groups", reg, vis)
        _same("global_length", reg, vis)
        _same("global_position", reg, vis)
        if isinstance(groups, BaseException):
            continue
        _same("global_length", reg, vis, groups)
        pidx = _same("position_index", groups)
        plan = _same("plan_index", groups)
        _same("global_position", reg, vis, groups)
        if not isinstance(pidx, BaseException):
            _same("global_position", reg, vis, groups, pidx)
        n = len(groups)
        for g in gs(n, rng, hostile):
            _same("plan_global_goto", reg, g, vis)
            _same("transition", reg, g, vis, groups)
            if not isinstance(plan, BaseException):
                _same("plan_global_goto", reg, g, vis, groups, plan)
                _same("transition", reg, g, vis, groups, plan)
            for old in (0, n // 2, n):
                _same("pivot_entry", reg, old, g, vis, groups)
        _same("pivot_entry", reg, 0, 0, vis)


def test_worlds_by_seed():
    """A fixed set of worlds first (fast to rerun), plain and hostile."""
    for seed in range(60):
        run_world(seed, False)
        run_world(10_000 + seed, True)


def test_hypothesis_worlds():
    from hypothesis import HealthCheck, given, settings, strategies as st

    @settings(max_examples=150, deadline=None, suppress_health_check=list(HealthCheck))
    @given(st.integers(0, 2 ** 32), st.booleans())
    def prop(seed, hostile):
        run_world(seed, hostile)
    prop()


def test_hostile_groups_and_indexes():
    """Groups and indexes no caller makes: items that don't unpack, indices and group numbers of other types, empty
    groups, histories the index doesn't know."""
    reg, rng = world(3)
    uid = next(iter(reg.histories))
    junk_groups = [[[]], [[(1, uid)]], [[(1, uid, 0, 9)]], [[(1, uid, "x")]], [[(1, uid, 0)], [(2, uid, -1)]],
                   [[(1, "nobody", 0)]], [[(1, uid, 5000)]], [[(1, uid, 1.5)]], [(1, uid, 0)], "ab", [None],
                   [[(2, uid, 0)], [(1, uid, 1)]], [[(1, uid, True)]]]
    for groups in junk_groups:
        for fn, args in (("position_index", (groups,)), ("plan_index", (groups,)),
                         ("global_length", (reg, None, groups)), ("global_position", (reg, None, groups)),
                         ("plan_global_goto", (reg, 1, None, groups)), ("transition", (reg, 1, None, groups)),
                         ("pivot_entry", (reg, 0, 1, None, groups)), ("pivot_entry", (reg, 2, 0, None, groups))):
            _same(fn, *args)
    groups = ref.global_groups(reg)
    for index in ({}, {uid: ([0], [1])}, {uid: ([], [])}, {uid: ([0, 1],)}, {uid: (["a"], [1])}, {uid: None},
                  {uid: [0, 1]}, {uid: ([0], [1, 2])}, [], None):
        _same("plan_global_goto", reg, 2, None, groups, index)
        _same("transition", reg, 2, None, groups, index)
        _same("global_position", reg, None, groups, index)
    for bad in (None, 3, "reg", []):
        _same("global_groups", bad)
        _same("transition", bad, 0)


# ------------------------------------------------------------------------------ the kept groups
def _norm(x, reg):
    """The state with id(reg) (in its key and reg) as a token: the two registries differ in id only."""
    if not isinstance(x, dict):
        return x
    s = dict(x)
    k = s.get("key")
    if isinstance(k, tuple) and k and k[0] == id(reg):
        s["key"] = ("REG",) + k[1:]
    if s.get("reg") == id(reg):
        s["reg"] = "REG"
    return s


def _call(fn, *args):
    try:
        return fn(*args)
    except Exception as e:      # noqa: BLE001 - compared
        return e


def _check_pair(sides, fn, vis, where, sigs=None):
    outs = []
    for mod, (reg, state, ver) in zip((ref, globaltl), sides):
        if fn == "kept_groups":
            outs.append(_call(mod.kept_groups, state, ver, reg, vis))
        else:
            outs.append(_call(mod.extend_groups, state, reg, vis, sigs(reg) if callable(sigs) else sigs))
    r, e = outs
    if isinstance(r, BaseException) or isinstance(e, BaseException):
        assert equiv._exc(r) == equiv._exc(e), f"{where}: reference {equiv._exc(r)}, engine {equiv._exc(e)}"
    else:
        w = equiv._diff(canon(r), canon(e))
        assert w is None, f"{where}: result differs at {w}"
    (rr, rs, rv), (er, es, ev) = sides
    w = equiv._diff(canon(_norm(rs, rr)), canon(_norm(es, er)))
    assert w is None, f"{where}: state differs at {w}"
    w = equiv._diff(canon(rr), canon(er))
    assert w is None, f"{where}: registry differs at {w}"
    assert rv == ev, f"{where}: version {rv} {ev}"
    if isinstance(rs, dict) and isinstance(es, dict):
        assert (r is rs.get("groups")) == (e is es.get("groups")), f"{where}: the kept list itself"


def _step(rng, reg, uid, op=None, kind="DELTA"):
    h = reg.histories[uid]
    meta = {"seq": reg.next_seq, "kind": kind, "mode": "SCULPT", "target": h.members[0]}
    if op is not None:
        meta["extra"] = {"op": op}
    h.entries.append(Entry(blob=b"x", meta=meta))
    h.cursor = len(h.entries)
    reg.next_seq += 1


def kept_run(seed, n_ops=80):
    """The same run of edits on two registries built alike, kept_groups after each (as the slider, the header and
    Movie Mode call it), extend_groups now and then with sigs of its own."""
    sides = []
    for _ in range(2):
        reg, _rng = world(seed)
        sides.append((reg, {}, [0]))
    rng = random.Random(seed + 1)
    members = sorted({m for h in sides[0][0].histories.values() for m in h.members})
    vis = None
    for k in range(n_ops):
        r = rng.random()
        uids = list(sides[0][0].histories)
        u = rng.choice(uids)
        if r < 0.45:                                      # a stroke at the end of one history
            for reg, _s, _v in sides:
                _step(rng, reg, u)
        elif r < 0.55:                                    # one operation on several histories
            pick = rng.sample(uids, rng.randint(1, len(uids)))
            op = sides[0][0].next_seq
            for reg, _s, _v in sides:
                for uu in pick:
                    _step(rng, reg, uu, op, "DATA")
        elif r < 0.6:                                     # a step joining an earlier operation
            op = rng.randint(1, max(1, sides[0][0].next_seq - 1))
            for reg, _s, _v in sides:
                _step(rng, reg, u, op, "DATA")
        elif r < 0.68:                                    # scrub back and record: later steps replaced
            n = rng.randint(0, len(sides[0][0].histories[u].entries))
            for reg, _s, _v in sides:
                del reg.histories[u].entries[n:]
                reg.histories[u].cursor = n
                _step(rng, reg, u)
        elif r < 0.72:                                    # the oldest steps dropped
            for reg, _s, _v in sides:
                del reg.histories[u].entries[:1]
        elif r < 0.75:                                    # a new history
            for reg, _s, _v in sides:
                h = History(f"n{k}", [f"m{k}"])
                reg.histories[h.uid] = h
                _step(rng, reg, h.uid)
            members.append(f"m{k}")
        elif r < 0.8:                                     # what is visible changes
            vis = rng.choice([None, set(rng.sample(members, rng.randint(0, len(members)))), set(members)])
        elif r < 0.83:                                    # a history gains an object
            for reg, _s, _v in sides:
                reg.histories[u].members.append(f"j{k}")
        elif r < 0.86:
            for reg, _s, _v in sides:
                reg.next_seq += 1
        elif r < 0.9:                                     # extend_groups on its own, with odd sigs
            sig = rng.choice([lambda reg: {h.uid: ref.hist_sig(h) for h in reg.histories.values()},
                              lambda reg: {h.uid: ref.hist_sig(h)[:3] for h in reg.histories.values()},
                              lambda reg: {h.uid: list(ref.hist_sig(h)) + [0] for h in reg.histories.values()},
                              lambda reg: {h.uid: 5 for h in reg.histories.values()}, {}, None])
            _check_pair(sides, "extend_groups", frozenset(vis) if vis is not None else None, f"extend {k}", sig)
        _check_pair(sides, "kept_groups", vis if vis is not None else members, f"op {k}")
        if rng.random() < 0.2:                            # asked again with nothing changed: the kept list
            _check_pair(sides, "kept_groups", vis if vis is not None else members, f"again {k}")


def test_kept_groups_runs():
    for seed in range(40):
        kept_run(seed)


def test_kept_groups_hostile():
    """Visible sets and states no caller makes."""
    for seed in range(6):
        reg, _ = world(seed)
        uid = next(iter(reg.histories))
        for vis in (None, 5, [["o0"]], "o0", {"o0": 1}):
            sides = [(world(seed)[0], {}, [0]) for _ in range(2)]
            _check_pair(sides, "kept_groups", vis, f"vis {vis!r}")
        for state, ver in (({"key": 1}, [0]), ({}, []), ({}, ["a"]), ({}, [1.5]), ({"sigs": {}, "vis": None}, [0]),
                           ({"sigs": {uid: (1, 2)}, "vis": frozenset(), "reg": 0}, [0])):
            sides = []
            for _ in range(2):
                w = world(seed)[0]
                s = dict(state)
                if s.get("reg") == 0:
                    s["reg"] = id(w)
                sides.append((w, s, list(ver)))
            _check_pair(sides, "kept_groups", frozenset(), f"state {state!r}")
            _check_pair(sides, "extend_groups", frozenset(), f"extend state {state!r}",
                        lambda r: {h.uid: ref.hist_sig(h) for h in r.histories.values()})


def main():
    for t in (test_globaltl_names_the_engine, test_worlds_by_seed, test_hostile_groups_and_indexes,
              test_kept_groups_runs, test_kept_groups_hostile, test_hypothesis_worlds):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
