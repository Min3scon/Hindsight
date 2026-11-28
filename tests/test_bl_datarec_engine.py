"""#139 (24.11): the data recorder's comparisons run in the engine. hindsight/bl/datarec.py's _same_values,
_fast_diff_ok, _diff, _data_diff and _moves_only (the engine's, native/src/datarec.rs) against
tests/reference/datarec_compare.py, bit for bit through tests/equiv.py: the same result or exception (class and
message), the same calls to each adapter's own `changed` with the same values in the same order, the same adapters
switched off (the name, exception and place guard.fail is given), and the arguments unchanged.

Inputs: hypothesis (recorded values of every kind: -0.0, NaN payloads, interned and built strings, nested lists,
dicts and tuples, refs, the same object on both sides, MISSING, keys in another order, paths of every prefix, the
material slots); worlds (only exact adapters, one with its own `changed` that logs, raises or answers with a list,
one declared exact, one gone, one switched off, kinds switched off); every DataChange of the corpus's steps
(tests/corpus.py); and hostile input (other types, keys of other shapes, values marshal can't write or whose == raises,
nesting past the engine's walk and past marshal's).
Run: <bpy python> tests/test_bl_datarec_engine.py (or tests/run_tests.py)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ast
import contextlib
import functools
import random
import struct

import tests.harness as H
from tests import corpus as C, equiv
from tests.reference import datarec_compare as ref
from hindsight.bl import adapters, datarec, guard
from hindsight.core import native, step
from hindsight.core.types import MISSING

MOVED = ("_same_values", "_fast_diff_ok", "_diff", "_data_diff", "_moves_only")
LOG = []


# ------------------------------------------------------------------------------------------------ the world
class Stop(BaseException):
    """Not an Exception: the comparisons let it through."""


def _is(v, s):
    return type(v) is str and v == s


class Own(adapters.Adapter):
    """Its own comparison: logs each call; "boom" raises, "stop" raises Stop, a path ending in L answers with a list."""
    id = "t_own"

    def changed(self, path, old, new):
        LOG.append(("changed", self.id, path, old, new))
        if _is(old, "boom") or _is(new, "boom"):
            raise ValueError(f"boom at {path}")
        if _is(old, "stop") or _is(new, "stop"):
            raise Stop(path)
        d = repr(old) != repr(new)
        return [1] * d if path.endswith("L") else d


class Eq(adapters.Adapter):
    """Its own comparison, declared exact (identical values are never a change): logs each call."""
    id = "t_eq"

    def changed(self, path, old, new):
        LOG.append(("changed", self.id, path, old, new))
        if _is(old, "boom") or _is(new, "boom"):
            raise KeyError(path)
        return not adapters.same(old, new)

    changed.equal_means_unchanged = True


class Base(adapters.Adapter):
    """The base comparison (Adapter.changed)."""
    id = "t_base"


WORLDS = {                      # extra adapters, kinds switched on (None: all)
    "exact": ((Base, Eq), None),
    "own": ((Base, Eq, Own), None),
    "kinds": ((Base, Eq), {"visibility"}),
}
AIDS = ["rna", "object", "scene", "t_base", "t_eq", "t_own", "t_gone", "t_off"]
PATHS = ["location", "hide", "collections", "constraints", "slots", "body:x", "@mat:M1|color", "@mat:M2|x",
         "@matp:M1|y", "@mata:M2|anim", "@act:A", "@act:B|x", "data.size", "data.anim", "anim", "settings", "pL", "p1"]


def _fail(name, exc, where=""):
    LOG.append(("fail", name, type(exc).__qualname__, str(exc), where))
    guard._FAILED[name] = (0.0, f"{type(exc).__name__}: {exc}")


@contextlib.contextmanager
def world(name="exact"):
    extra, kinds = WORLDS[name]
    saved = dict(adapters.ADAPTERS), adapters.core.ENABLED_KINDS[0], guard.fail, dict(guard._FAILED)
    adapters.ADAPTERS.update({a.id: a() for a in extra})
    adapters.core.ENABLED_KINDS[0] = kinds
    guard.fail = _fail
    try:
        yield
    finally:
        adapters.ADAPTERS.clear()
        adapters.ADAPTERS.update(saved[0])
        adapters.core.ENABLED_KINDS[0], guard.fail = saved[1], saved[2]
        guard._FAILED.clear()
        guard._FAILED.update(saved[3])


def side(mod, name):
    """f(args): the call on a fresh guard (t_off switched off), with what it logged and switched off."""
    def run(args):
        guard._FAILED.clear()
        guard._FAILED["adapter:t_off"] = (0.0, "off")
        LOG.clear()
        try:
            out = ("ok", getattr(mod, name)(*args))
        except (Exception, Stop) as e:          # noqa: BLE001 - compared
            out = ("raised", type(e).__qualname__, str(e))
        return out + (list(LOG), sorted(guard._FAILED))
    return run


def same(name, *args, w="exact"):
    """Reference and engine agree on name(*args) (one deep copy per side: the same object on both sides stays so)."""
    with world(w):
        return equiv.check(side(ref, name), side(datarec, name), args)


def same_nocopy(name, make, w="exact"):
    """For input deepcopy can't take (nesting past the recursion limit): each side gets make()'s own; the result's
    keys and the exception are compared."""
    outs = []
    with world(w):
        for mod in (ref, datarec):
            r = side(mod, name)(make())
            outs.append((r[0], list(r[1]) if r[0] == "ok" and isinstance(r[1], dict) else r[1:3] if r[0] == "raised"
                         else r[1], [x[:2] for x in r[-2]], r[-1]))
    assert outs[0] == outs[1], (name, outs)


# ------------------------------------------------------------------------------------------------ the values
def _nan(bits):
    return struct.unpack("<d", struct.pack("<Q", 0x7FF8000000000000 | bits))[0]


def _built(s):
    """s as a new, not interned str object (marshal writes an interned one otherwise)."""
    return "".join(list(s)) if len(s) > 1 else s


def strategies():
    from hypothesis import strategies as st
    strs = st.sampled_from(["", "x", "ab", "boom", "stop", "~animated", "M1", "M2"]) | st.text(max_size=4)
    scal = st.one_of(st.none(), st.booleans(), st.integers(-2, 2), st.integers(),
                     st.sampled_from([0.0, -0.0, 1.0, float("inf"), _nan(0), _nan(1), _nan(7)]), st.floats(),
                     strs, strs.map(_built))
    val = st.recursive(scal, lambda c: st.lists(c, max_size=3) | st.tuples(c, c) | st.builds(lambda v: {"ref": v}, c)
                       | st.dictionaries(st.sampled_from(["a", "b", "ref", "x"]), c, max_size=3), max_leaves=8)
    slots = st.builds(lambda rows, i: [[link, m] for link, m in rows] + [i],
                      st.lists(st.tuples(st.sampled_from(["OBJECT", "DATA"]), st.sampled_from(["M1", "M2", None, ""])),
                               max_size=3), st.integers(0, 2))
    key = st.tuples(st.sampled_from(AIDS), st.sampled_from(PATHS))
    entry = st.tuples(key, val, st.sampled_from(["same", "copy", "new", "drop", "missing", "built"]), val)
    pair = st.builds(_pair, st.lists(entry, max_size=8), st.lists(st.tuples(key, val), max_size=3),
                     st.lists(st.tuples(slots, slots), max_size=1), st.integers(0, 3))
    changes = st.dictionaries(key, st.tuples(st.just(MISSING) | val, st.just(MISSING) | val), max_size=8)
    slotted = st.builds(_with_slots, changes, st.tuples(st.just(MISSING) | slots, st.just(MISSING) | slots))
    return pair, changes | slotted


def _pair(entries, extra, slots, order):
    old, new = {}, {}
    for k, v, op, w in entries:
        old[k] = v
        if op == "same":
            new[k] = v
        elif op == "copy":
            new[k] = __import__("copy").deepcopy(v)
        elif op == "new":
            new[k] = w
        elif op == "missing":
            old[k] = new[k] = MISSING
        elif op == "built":
            new[k] = _built(v) if isinstance(v, str) else w
    for k, v in extra:
        new.setdefault(k, v)
    for a, b in slots:
        old[("object", "slots")], new[("object", "slots")] = a, b
    if order & 1:
        new = dict(reversed(list(new.items())))
    if order & 2:
        old = dict(reversed(list(old.items())))
    return old, new


def _with_slots(changes, sl):
    changes[("object", "slots")] = sl
    return changes


# ------------------------------------------------------------------------------------------------ hostile input
class Weird:
    """== raises (or answers with something whose truth raises)."""
    def __init__(self, how="raise"):
        self.how = how

    def __eq__(self, other):
        if self.how == "raise":
            raise ArithmeticError("no ==")
        return Weird("raise") if self.how == "truth" else NotImplemented

    def __bool__(self):
        raise LookupError("no truth")

    __hash__ = object.__hash__


class Opaque:
    """Marshal can't write it; compared by its attributes."""
    def __init__(self):
        self.tag = 1


class F(float):
    pass


class L(list):
    pass


class D(dict):
    pass


def _deep(n, leaf=1.0):
    v = leaf
    for _ in range(n):
        v = [v]
    return v


def hostile_pairs():
    k, k2 = ("object", "location"), ("t_own", "pL")
    vals = [Opaque(), {1, 2}, frozenset({3}), b"ab", bytearray(b"x"), 1j, F(1.0), L([1]), D(a=1), Weird(),
            Weird("truth"), Weird("ni"), (1.0, -0.0), (Weird(),), [Weird()], {"a": Weird()}, _deep(70), _deep(200),
            {1: 2}, {(1,): 2}, [float("nan")], range(3)]
    out = [(None, {}), ({}, None), (1, 2), ([], []), ([k], {k: 1}), ("ab", "ab"), ([(k, 1)], [(k, 1)]),
           (D({k: 1}), {k: 2}), ({k: 1}, D({k: 1})), ({1: 1}, {1: 2}), ({"ab": 1}, {"ab": 2}), ({(k[0],): 1}, {}),
           ({k + ("z",): 1}, {}), ({(1, "x"): 1}, {(1, "x"): 2}), ({("rna", 5): 1}, {("rna", 5): 2}),
           ({k: MISSING}, {k: MISSING}), ({}, {("object", "body:x"): 1}), ({k: 1}, {}), ({k: [1]}, {k: L([1])})]
    for v in vals:
        for kk in (k, k2, ("rna", "p1"), ("t_eq", "p1"), ("t_base", "p1"), ("t_gone", "p1")):
            out.append(({kk: v}, {kk: v}))                       # the same object
            out.append(({kk: v}, {kk: __import__("copy").deepcopy(v)}))
            out.append(({kk: v, ("object", "hide"): 1.0}, {kk: 1.0, ("object", "hide"): v}))
    return out


def hostile_changes():
    k, s = ("object", "@mat:M1|x"), ("object", "slots")
    rows = [[["L", "M1"], 0], [["L", 5], 0], [["L", ["M1"]], 0], [[5], 0], [5, 0], "ab", [], [["L"]], (("L", "M1"), 0),
            L([["L", "M1"], 0]), [L(["L", "M1"]), 0], [["L", Weird()], 0]]
    out = [None, [], 5, "ab", [(k, (1, MISSING))], {k: 5}, {k: (1,)}, {k: (1, 2, 3)}, {k: [MISSING, 1]},
           {(1, 2): (MISSING, 1)}, {("object", 5): (MISSING, 1)}, {k[1]: (MISSING, 1)}, {k + ("z",): (MISSING, 1)},
           D({k: (MISSING, 1)}), {s: 5}, {s: (MISSING,)}, {s: (MISSING, MISSING, MISSING)}, {s: [MISSING, MISSING]},
           {("object", "anim"): (MISSING, 1), ("object", "@act:A"): (1, MISSING)}]
    for r in rows:
        out += [{s: (r, MISSING), k: (MISSING, 1)}, {k: (1, MISSING), s: (MISSING, r)}, {s: (r, [[["L", "M2"], 0]])}]
    return out


# ------------------------------------------------------------------------------------------------ the tests
def test_the_comparisons_are_the_engines():
    """The five names are the engine's, given this module; datarec.py defines none of them, and the reference calls
    none of the facades."""
    for n in MOVED:
        f = getattr(datarec, n)
        assert isinstance(f, functools.partial) and f.func is getattr(native.ENGINE, "datarec" + n), (n, f)
        assert f.args == (datarec,) and not f.keywords, n
    src = open(datarec.__file__, encoding="utf-8").read()
    defs = {n.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)}
    assert not defs & set(MOVED), defs & set(MOVED)
    tree = ast.parse(open(ref.__file__, encoding="utf-8").read())
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "hindsight.bl.datarec"
             for a in n.names}
    assert names and not names & set(MOVED), names


def test_random_values():
    """Hypothesis: value pairs and changes in each world, through all five."""
    from hypothesis import HealthCheck, given, settings
    pair, changes = strategies()
    for w in WORLDS:
        @settings(max_examples=400, deadline=None, suppress_health_check=list(HealthCheck), derandomize=True)
        @given(pair, changes)
        def prop(p, ch):
            same("_same_values", *p, w=w)
            same("_diff", *p, w=w)
            same("_data_diff", *p, w=w)
            same("_moves_only", ch, w=w)
            same("_fast_diff_ok", w=w)
        prop()


def test_seeded_bulk():
    """Many cheaper examples (a seeded random, as test_bl_datarec_fast_paths draws them): 3,000 pairs per world."""
    for w in WORLDS:
        rng = random.Random(139)
        for _ in range(3000):
            p = _rand_pair(rng)
            same("_diff", *p, w=w)
            same("_same_values", *p, w=w)
            same("_data_diff", *p, w=w)
            same("_moves_only", {k: (p[0].get(k, MISSING), p[1].get(k, MISSING)) for k in {**p[0], **p[1]}}, w=w)


def _rand_val(rng, d=0):
    r = rng.random()
    if r < 0.5 or d > 2:
        return rng.choice([None, True, False, 0, 1, -1, 2 ** 70, 0.0, -0.0, 1.5, _nan(3), "", "x", "boom", "M1",
                           _built("ab"), "ab"])
    if r < 0.7:
        return [_rand_val(rng, d + 1) for _ in range(rng.randint(0, 3))]
    if r < 0.8:
        return (_rand_val(rng, d + 1), _rand_val(rng, d + 1))
    if r < 0.9:
        return {"ref": rng.choice(["M1", "M2", None])}
    return {rng.choice("abc"): _rand_val(rng, d + 1) for _ in range(rng.randint(0, 2))}


def _rand_pair(rng):
    keys = {(rng.choice(AIDS), rng.choice(PATHS)) for _ in range(rng.randint(0, 10))}
    old = {k: _rand_val(rng) for k in keys}
    new = {}
    for k, v in old.items():
        r = rng.random()
        new[k] = v if r < 0.4 else _rand_val(rng) if r < 0.7 else __import__("copy").deepcopy(v) if r < 0.9 else MISSING
        if r > 0.97:
            del new[k]
    if rng.random() < 0.3:
        old[("object", "slots")] = [[["L", rng.choice(["M1", "M2", None])]], 0]
        new[("object", "slots")] = [[["L", rng.choice(["M1", "M2", None])]], 0]
    if rng.random() < 0.2:
        new = dict(reversed(list(new.items())))
    return old, new


def test_corpus_records():
    """Every DataChange of the corpus's steps: its old values against its new ones (and each against itself)."""
    n = 0
    for b in C.steps():
        for rec in getattr(step.step_from_bytes(b), "records", None) or ():
            old = {(rec.adapter, p): o for p, (o, _n) in rec.changes.items() if o is not MISSING}
            new = {(rec.adapter, p): v for p, (_o, v) in rec.changes.items() if v is not MISSING}
            for w in ("exact", "own"):
                for p in ((old, new), (new, old), (old, dict(old))):
                    for name in ("_same_values", "_diff", "_data_diff"):
                        same(name, *p, w=w)
                same("_moves_only", {(rec.adapter, p): c for p, c in rec.changes.items()}, w=w)
            n += 1
    assert n >= 10, n
    print(f"  test_corpus_records ({n} records)")


def test_hostile_input():
    """Other types and shapes, values marshal can't write or whose == raises: the same answer or exception."""
    for w in WORLDS:
        for p in hostile_pairs():
            for name in ("_same_values", "_diff", "_data_diff"):
                same(name, *p, w=w)
        for ch in hostile_changes():
            same("_moves_only", ch, w=w)
    for args in ((), (1,), (1, 2, 3)):         # a wrong count of arguments: a TypeError on each side (its message
        for name in MOVED:                      # names the function, which is the engine's, given one more)
            with world():
                r = [side(m, name)(args) for m in (ref, datarec)]
            assert r[0][:2] == r[1][:2] and (r[0][1] == "TypeError") == (r[0][0] == "raised"), (name, args, r)
    for depth in (70, 900, 5000):        # past the engine's walk (64) and past marshal's (2000)
        for kk in (("t_own", "p1"), ("object", "p1")):
            if depth > 900 and kk[0] == "object":
                continue    # base Adapter.changed recurses past Python's limit (a RecursionError on each side)
            mk = (lambda kk=kk, depth=depth: ({kk: _deep(depth)}, {kk: _deep(depth, 2.0)}))
            for name in ("_same_values", "_diff", "_data_diff"):
                same_nocopy(name, mk, w="own")


def test_fast_diff_ok_worlds():
    """_fast_diff_ok over adapters whose `changed` is odd: a plain function, a class attribute that isn't callable, a
    property that raises, equal_means_unchanged of other types or whose truth raises."""
    def plain(path, old, new):
        return True

    class Prop(adapters.Adapter):
        id = "t_prop"

        @property
        def changed(self):
            raise AttributeError("no changed")

    class Bad(adapters.Adapter):
        id = "t_bad"

        @property
        def changed(self):
            raise ValueError("bad changed")

    flags = [0, 1, "yes", "", None, Weird()]
    with world("exact"):
        for f in flags:
            def fn(self, path, old, new):
                return False
            fn.equal_means_unchanged = f
            T = type("T", (adapters.Adapter,), {"id": "t_flag", "changed": fn})
            adapters.ADAPTERS["t_flag"] = T()
            same("_fast_diff_ok")
            del adapters.ADAPTERS["t_flag"]
        for a in (Prop(), Bad()):
            adapters.ADAPTERS[a.id] = a
            same("_fast_diff_ok")
            same("_diff", {(a.id, "p"): 1}, {(a.id, "p"): 2})
            del adapters.ADAPTERS[a.id]
        o = Own()
        o.changed = plain
        adapters.ADAPTERS["t_own"] = o
        same("_fast_diff_ok")
        same("_diff", {("t_own", "p"): 1}, {("t_own", "p"): 2})


def main():
    H.fresh()
    for t in (test_the_comparisons_are_the_engines, test_fast_diff_ok_worlds, test_hostile_input, test_corpus_records,
              test_random_values, test_seeded_bulk):
        if not sys.argv[1:] or t.__name__ in sys.argv[1:]:
            H.run(t)
    H.finish()


if __name__ == "__main__":
    main()
