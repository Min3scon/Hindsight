"""#169 (24.15): the last value walks under hindsight/bl/ run in the engine (native/src/walks.rs): adapters/core.py's
`same` and `_without_animated`, adapters/idprops.py's `_mark_animated`, datarec.py's `split_keys` and persistence.py's
`_since_save`, against tests/reference/value_walks.py through tests/equiv.py: the same result or exception (class
and message), the arguments changed in place the same way, and the same calls on the values (==, !=, truth, hash,
len, get, [], in, item assignment), with the same arguments, in the same order.

Inputs: hypothesis (values of every kind: -0.0, NaNs of every bit pattern, big ints, built strings, nested lists,
dicts and tuples, ANIMATED whole and per item, the same object on both sides; property trees and RNA paths of every
shape; changed keys; journal records and save ids); the corpus's journals (`_since_save`); and hostile input
(subclasses, objects lying about their class, values whose ==, !=, truth, hash, len or get log, raise or answer
with something odd; paths cut short, non-ASCII, with lone surrogates, not str; nesting at and past the engine's walk
and past the recursion limit).
Run: <bpy python> tests/test_bl_walks_engine.py (or tests/run_tests.py)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ast
import copy
import inspect
import os
import shutil
import struct
import tempfile
import textwrap

import tests.harness as H
from tests import corpus as C, equiv
from tests.reference import value_walks as ref
from hindsight.bl import adapters, datarec, persistence
from hindsight.bl.adapters import core, idprops
from hindsight.bl.adapters.keys import ANIMATED
from hindsight.core import native

MOVED = ((core, "same", "adapters_same"), (core, "_without_animated", "adapters_without_animated"),
         (idprops, "_mark_animated", "idprops_mark_animated"), (datarec, "split_keys", "datarec_split_keys"),
         (persistence, "_since_save", "journal_since_save"))
HOME = {name: mod for mod, name, _ in MOVED}
LOG = []
JUDGING = [False]   # while equiv compares the two sides' arguments: Loud compares by its fields, Liar stops lying


# ------------------------------------------------------------------------------------------------ the check
def side(f):
    """f(args): the call, with what the values logged meanwhile."""
    def run(args):
        LOG.clear()
        JUDGING[0] = False
        try:
            out = ("ok", f(*args))
        except Exception as e:          # noqa: BLE001 - compared
            out = ("raised", type(e).__qualname__, str(e))
        finally:
            JUDGING[0] = True
        return out + (list(LOG),)
    return run


def same(name, *args):
    """Reference and engine agree on name(*args) (one deep copy of all the arguments per side: an object on both
    sides stays one)."""
    return equiv.check(side(getattr(ref, name)), side(getattr(HOME[name], name)), args)


def same_nocopy(name, make):
    """For input deepcopy can't take (nesting past the recursion limit): each side gets make()'s own. A RecursionError
    is compared by its class and the start of its message: the rest names the operation that crossed the limit, which
    turns on how deep the caller's stack is (on Python 3.11 the reference's own message changes from one level of
    caller to the next, in a cycle of three)."""
    outs = [side(getattr(mod, name))(make()) for mod in (ref, HOME[name])]
    outs = [(o[0], repr(o[1])[:200], o[2]) if o[0] == "ok" else
            (o[0], o[1], "maximum recursion depth exceeded", o[3]) if o[1] == "RecursionError"
            and o[2].startswith("maximum recursion depth exceeded") else o for o in outs]
    assert outs[0] == outs[1], (name, outs)


# ------------------------------------------------------------------------------------------------ the values
def _nan(bits, sign=False):
    """The NaN with these 52 mantissa bits (not 0), quiet or signalling, of either sign."""
    return struct.unpack("<d", struct.pack("<Q", (1 << 63) * sign | 0x7FF0000000000000 | bits))[0]


def _built(s):
    """s as a new, not interned str object."""
    return "".join(list(s)) if len(s) > 1 else s


def _r(o):
    return o.tag if isinstance(o, Loud) else type(o).__name__


class Loud:
    """==, != and hash log; how: "no" (equal to nothing), "eq" (equal to everything), "raise", "list" (answers with a
    list), "bad" (answers with an object whose truth raises)."""

    def __init__(self, tag, how="no"):
        self.tag, self.how = tag, how

    def _answer(self, op, other):
        if JUDGING[0]:
            return (type(other) is Loud and (other.tag, other.how) == (self.tag, self.how)) == (op == "eq")
        LOG.append((op, self.tag, _r(other)))
        if self.how == "raise":
            raise ValueError(f"{op} on {self.tag}")
        if self.how == "list":
            return [1] if op == "eq" else []
        if self.how == "bad":
            return Truth(self.tag + "?", "raise")
        return (self.how == "eq") == (op == "eq")

    def __eq__(self, other):
        return self._answer("eq", other)

    def __ne__(self, other):
        return self._answer("ne", other)

    def __hash__(self):
        if JUDGING[0]:
            return hash(self.tag)
        LOG.append(("hash", self.tag))
        if self.how == "raise":
            raise TypeError(f"hash of {self.tag}")
        return hash(self.tag)

    def __repr__(self):
        return f"Loud({self.tag!r})"


class Truth:
    """Its truth logs and is `how` (True, False or "raise")."""

    def __init__(self, tag, how):
        self.tag, self.how = tag, how

    def __bool__(self):
        LOG.append(("bool", self.tag))
        if self.how == "raise":
            raise RuntimeError(f"truth of {self.tag}")
        return self.how

    def __eq__(self, other):
        LOG.append(("eq", self.tag, _r(other)))
        return isinstance(other, Truth) and other.tag == self.tag

    __hash__ = object.__hash__


class LoudDict(dict):
    def get(self, k, default=None):
        LOG.append(("get", k))
        return super().get(k, default)

    def __getitem__(self, k):
        LOG.append(("getitem", k))
        return super().__getitem__(k)

    def __contains__(self, k):
        LOG.append(("in", k))
        return super().__contains__(k)

    def __setitem__(self, k, v):
        LOG.append(("setitem", k))
        super().__setitem__(k, v)


class LoudList(list):
    def __len__(self):
        LOG.append(("len", super().__len__()))
        return super().__len__()

    def __iter__(self):
        LOG.append(("iter",))
        return super().__iter__()

    def __contains__(self, x):
        LOG.append(("in", _r(x)))
        return super().__contains__(x)

    def __getitem__(self, i):
        LOG.append(("getitem", repr(i)))
        return super().__getitem__(i)


class LoudTuple(tuple):
    def __getitem__(self, i):
        LOG.append(("getitem", repr(i)))
        return super().__getitem__(i)

    def __len__(self):
        LOG.append(("len",))
        return super().__len__()


class Liar:
    """isinstance says it is a dict, a list and a tuple (through __class__); it is none of them."""

    def __init__(self, cls):
        self.cls = cls

    @property
    def __class__(self):
        return Liar if JUDGING[0] else self.cls

    def __eq__(self, other):
        if JUDGING[0]:
            return type(other) is Liar and other.cls is self.cls
        LOG.append(("eq", "liar", _r(other)))
        return False

    __hash__ = object.__hash__


class F(float):
    pass


class S(str):
    pass


def _deep(n, leaf, kind=list):
    v = leaf
    for _ in range(n):
        v = [v] if kind is list else {"k": v} if kind is dict else (v, [])
    return v


def _strategies():
    from hypothesis import strategies as st
    nan = st.builds(_nan, st.integers(1, 2 ** 52 - 1), st.booleans())
    leaf = st.one_of(st.floats(), nan, st.sampled_from([0.0, -0.0, float("inf"), -float("inf")]),
                     st.integers(), st.integers(2 ** 64, 2 ** 70), st.booleans(), st.none(),
                     st.text(max_size=4), st.text(max_size=4).map(_built), st.just(ANIMATED),
                     st.just(_built(ANIMATED)))
    key = st.one_of(st.text(max_size=3), st.integers(-3, 3))
    value = st.recursive(leaf, lambda c: st.one_of(st.lists(c, max_size=4), st.dictionaries(key, c, max_size=3),
                                                   st.tuples(c), st.tuples(c, c)), max_leaves=12)
    pair = st.one_of(st.tuples(value, value), value.map(lambda v: (v, v)), value.map(lambda v: (v, copy.deepcopy(v))),
                     st.tuples(st.lists(value, max_size=4), st.lists(value, max_size=4)).map(
                         lambda p: (p[0] + [ANIMATED], [ANIMATED] + p[1])))
    name = st.sampled_from(["a", "b", "é", "", "a.b", "a[0]", '"', "c"])
    tree = st.recursive(st.dictionaries(name, leaf, max_size=3),
                        lambda c: st.dictionaries(name, st.one_of(leaf, c), max_size=3), max_leaves=8)
    path = st.one_of(st.text(alphabet='ab.["]0é', max_size=10),
                     st.lists(st.sampled_from(["a", "b", "é", "c", "a[0]", ""]), min_size=1, max_size=4).map(
                         lambda ps: ".".join(ps)),
                     st.tuples(name, st.lists(st.sampled_from(["a", "b", "c", "é"]), max_size=3)).map(
                         lambda t: '["' + t[0] + '"]' + "".join("." + x for x in t[1])))
    anim = st.lists(path, max_size=5)
    hkey = st.one_of(st.integers(-2, 50),
                     st.tuples(st.just("@"), st.sampled_from(["rna", "idp", "m"]), st.text(max_size=3)),
                     st.tuples(st.sampled_from(["@", "x", 1])), st.just(()),
                     st.tuples(st.just("@"), st.text(max_size=2)),
                     st.tuples(st.sampled_from(["@", "x"]), st.integers(0, 3), st.integers(0, 3), st.integers(0, 3)),
                     st.just(("@", "a", (1, 2))), nan, st.text(max_size=2))
    meta = st.dictionaries(st.sampled_from(["parts", "hist", "resync", "s"]),
                           st.sampled_from([None, 0, 1, "", "id1", "id2", True, False, (), (1,)]), max_size=4)
    rec = st.tuples(st.sampled_from(["SAVE", "META", "STEP", "CURSOR", "META_EVERYTHING"]), meta)
    recs = st.one_of(st.lists(rec, max_size=8), st.lists(rec, max_size=8).map(tuple),
                     st.lists(rec.map(list), max_size=6))
    sid = st.sampled_from([None, "", "id1", "id2", 0, 1, False])
    return pair, tree, anim, st.lists(hkey, max_size=8), recs, sid


# ------------------------------------------------------------------------------------------------ the tests
def test_the_walks_are_the_engines():
    """Each of the five names is the engine's function, or one `return _ENGINE.<it>(...)` that passes it a global
    (ANIMATED, DATA_MARK); the package exports the same objects."""
    for mod, name, eng in MOVED:
        f, e = getattr(mod, name), getattr(native.ENGINE, eng)
        if f is e:
            continue
        body = ast.parse(textwrap.dedent(inspect.getsource(f))).body[0].body
        if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]
        ok = (len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.Call)
              and ast.unparse(body[0].value.func) == f"_ENGINE.{eng}")
        assert ok, (name, ast.unparse(ast.Module(body=body, type_ignores=[])))
    for name in ("same", "_without_animated", "_mark_animated"):
        assert getattr(adapters, name) is getattr(HOME[name], name), name


def test_same():
    """same over chosen values: floats by bits, NaNs of every kind, ints and bools, nested lists and dicts, tuples,
    subclasses, and values whose == logs, raises or answers oddly."""
    n1, n2 = _nan(1), _nan(1)
    vals = [0.0, -0.0, 1.0, float("inf"), n1, n2, _nan(1, True), _nan(1 << 51), _nan(5), _nan(2 ** 52 - 1, True),
            1, True, 0, False, None, 2 ** 80, "a", _built("ab"), "ab", [], [1.0], [n1], {}, {"a": n1}, {1: 2},
            (n1,), (1, "a"), (1, [2]), ([n1],), F(1.0), F(n1), S("a"), b"a", {1, 2}, frozenset(), [[[]]],
            {"a": {"b": [1, -0.0]}}, {"a": 1, "b": 2}, {"b": 2, "a": 1}, {(1, 2): 3}, {1.5: 1}, {n1: 1}]
    for a in vals:
        for b in vals:
            same("same", a, b)
    for how in ("no", "eq", "raise", "list", "bad"):
        x, y = Loud("x", how), Loud("y", how)
        for a, b in ((x, y), (x, x), ([1, x], [1, y]), ({"k": x}, {"k": y}), ({x: 1}, {y: 1}), ({x: 1}, {x: 1}),
                     ((x,), (y,)), ([2, x], [3, y]), ({"a": 1, "k": x}, {"a": 2, "k": y}), ({"k": 1}, {x: 1})):
            same("same", a, b)
    same("same", Liar(list), Liar(list))
    same("same", LoudList([1, 2]), LoudList([1, 2]))
    same("same", LoudDict(a=1), LoudDict(a=1))


def test_same_deep():
    """Nesting at and past the engine's walk (64 levels) and past the recursion limit; the deepest values equal or
    not, of other types, of a type only Python compares."""
    for n in (1, 60, 63, 64, 65, 66, 70, 200):
        for kind in (list, dict, tuple):
            for leaf_a, leaf_b in ((1.0, 1.0), (1.0, -1.0), (1.0, 1), (Loud("a"), Loud("b")), (F(0.0), F(0.0))):
                same("same", _deep(n, leaf_a, kind), _deep(n, leaf_b, kind))
                same("_without_animated", _deep(n, leaf_a, kind), _deep(n, leaf_b, kind))
    for n in (2000, 50000):
        for kind in (list, dict):
            same_nocopy("same", lambda: (_deep(n, 1.0, kind), _deep(n, 1.0, kind)))
            same_nocopy("same", lambda: ([1, _deep(n, 1.0, kind)], [2, _deep(n, 1.0, kind)]))
            same_nocopy("_without_animated", lambda: ([ANIMATED, _deep(n, 1.0, kind)], [1, _deep(n, 2.0, kind)]))


def test_without_animated():
    """_without_animated: ANIMATED whole or per item on either side, lengths that differ, lists of other kinds,
    values whose == and != log, raise or answer oddly, objects lying about being a list."""
    A, n = ANIMATED, _nan(3)
    vals = [A, _built(A), S(A), 1.0, -0.0, n, [A], [1.0, A], [A, 2.0], [1.0, 2.0], [-0.0, A], [0.0, A], [n, A],
            [A, A], [], [1.0], [[1.0], A], [[A], 1.0], "x", (A,), {A: 1}, None]
    for a in vals:
        for b in vals:
            same("_without_animated", a, b)
    for how in ("no", "eq", "raise", "list", "bad"):
        x, y = Loud("x", how), Loud("y", how)
        for a, b in ((x, y), (x, A), (A, x), ([x, A], [y, 1]), ([1, x], [A, y]), ([x, y], [y, x]), ([x], [A]),
                     ([A, x, 1], [2, y, A])):
            same("_without_animated", a, b)
    same("_without_animated", LoudList([1.0, A]), LoudList([2.0, 3.0]))
    same("_without_animated", LoudList([1.0, A]), [1.0, 3.0])
    same("_without_animated", Liar(list), [A])
    same("_without_animated", [A], Liar(list))


def test_mark_animated():
    """_mark_animated: the property paths of every shape (quoted, cut short, dotted, indexed, empty, non-ASCII, lone
    surrogates, not str), in trees with groups, leaves and lists, dict subclasses that log, objects lying about being
    a dict, the paths given as a list, a set, a tuple or a generator."""
    def tree():
        return {"a": 1, "b": {"c": {"d": 2.0}, "e": [1]}, "é": {"ü": 3}, "": 4, "x.y": 5, '"': 6, "g[0]": 7,
                "lst": [{"q": 1}], "n": None}
    paths = ['["a"]', '["b"].c.d', '["b"].c', '["b"].e', '["b"].c.d.z', '["b"].z', '["b"]..c', '["b"].c[0]', 'b.c',
             'b.c.d', 'b[0].c', 'b', 'a.b', 'zz', 'zz.a', '["zz"]', '["', '["a', '["a"', '["a"]x', '[""]', '[""].a', "",
             ".", "..", "a..", ".a", "[", '["é"].ü', 'é.ü', '["é"]', '"', '["x.y"]', 'x.y', '["g[0]"]', 'g[0]', 'g',
             '["lst"].q', 'lst.q', '["n"].a', "\ud800", '["\ud800"]', "a\udfff.b", '["b"]\ud800.c', 'b.\ud800',
             S('["a"]'), 1, None, b'["a"]', ("a",), ["a"], '["b"].c.d.', '["b"]...c.d', 'b.c.d[1]', '["b"]["c"]']
    for p in paths:
        same("_mark_animated", tree(), [p])
    same("_mark_animated", tree(), paths)
    same("_mark_animated", tree(), list(reversed(paths)))
    same("_mark_animated", tree(), ('["a"]', "b.c.d"))
    same("_mark_animated", tree(), {"b.c.d"})
    same_nocopy("_mark_animated", lambda: (tree(), (p for p in ('["b"].c', "a", 7, "b.c.d"))))
    same_nocopy("_mark_animated", lambda: (tree(), (p for p in ('["b"].c', "zz", "a"))))
    same("_mark_animated", tree(), 5)
    same("_mark_animated", tree(), None)
    same("_mark_animated", [1, "a"], ["a"])
    same("_mark_animated", "abc", ["a"])
    same("_mark_animated", None, ["a"])
    same("_mark_animated", {}, [])
    loud = LoudDict(a=1, b=LoudDict(c=LoudDict(d=2), e=Liar(dict)), f=Liar(dict))
    for p in ('["a"]', 'b.c.d', 'b.c', 'b.e', 'b.e.x', 'f.x', 'zz', 'b.zz.q', '["b"].c.d.q'):
        same("_mark_animated", loud, [p])
    same("_mark_animated", {"a": {Loud("k", "raise"): 1, "b": 1}}, ["a.b"])
    same("_mark_animated", {Loud("a", "eq"): 1}, ["a"])
    same("_mark_animated", {Loud("a", "raise"): 1}, ["a.b"])


def test_split_keys():
    """split_keys: mesh keys and data keys, tuples cut short, of other kinds, unhashable parts, tuple subclasses that
    log, objects lying about being a tuple, keys whose == logs or raises, things that aren't iterable."""
    keys = [1, 2, 3, ("@", "rna", "location"), ("@", "rna", "scale"), ("@", "idp", "x"), ("@", "rna", "location"),
            ("x", "rna", "p"), (), ("@",), ("@", "a", "b", "c"), (1, 2), "@", "@ab", 2.5, _nan(4), None, True,
            ("@", 1, 2), (_built("@"), "rna", "p"), (S("@"), "rna", "q"), frozenset([1])]
    same("split_keys", keys)
    same("split_keys", keys[::-1])
    same("split_keys", set(k for k in keys if k != ()))
    same("split_keys", tuple(keys))
    same("split_keys", {1: 2, ("@", "a", "b"): 3})
    for bad in ([("@", "a")], [("@", ["l"], "p")], [("@", "a", ["l"])], [[1]], [{}], [1, [2]], 5, None,
                [LoudTuple(("@", "a", "b"))], [LoudTuple(())], [LoudTuple(("x",))], [Liar(tuple)],
                [(Loud("m", "eq"), "a", "b")], [(Loud("m", "no"), "a", "b")], [(Loud("m", "raise"), "a", "b")],
                [(Loud("m", "bad"), "a", "b")], [Loud("k")], [("@", Loud("aid"), "p"), ("@", Loud("aid"), "q")],
                [("@", "a", Loud("p", "raise"))], [("@", Loud("aid", "raise"), "p")]):
        same("split_keys", bad)
    same_nocopy("split_keys", lambda: ((k for k in (1, ("@", "a", "b"), [2])),))


def test_since_save():
    """_since_save: SAVE records, parts markers of this save and others, resync markers, histories' META, save ids
    of every truth; records and their dicts that log; short records, records without a dict, not a sequence."""
    S1 = [("STEP", {}), ("SAVE", {"save_id": "id1"}), ("META", {"hist": "h"}), ("META", {"resync": True}),
          ("META", {"parts": "id1"}), ("STEP", {"hist": "h"}), ("META", {"parts": "id2"}),
          ("META", {"hist": "h", "parts": "id1"}), ("CURSOR", {}), ("META", {"resync": False, "parts": ""})]
    for sid in (None, "", "id1", "id2", 0, 1):
        for recs in (S1, S1[:1], S1[2:], S1[::-1], [], [list(r) for r in S1], tuple(S1)):
            same("_since_save", recs, sid)
        same("_since_save", S1)
    t = Truth("sid", True)
    for recs, sid in ((S1, Truth("sid", True)), (S1, Truth("sid", False)), (S1, Truth("sid", "raise")),
                      ([("META", {"parts": t})], t), ([("META", {"parts": Truth("other", True)})], t),
                      ([("META", LoudDict(parts="id1", hist=None, resync=Truth("r", False)))], "id1"),
                      ([("META", LoudDict(parts=Truth("p", True)))], None),
                      ([("META", LoudDict(hist=Truth("h", "raise")))], None),
                      ([("META", LoudDict(resync=Truth("r", "raise")))], None),
                      ([LoudTuple(("SAVE", {})), LoudTuple(("META", LoudDict(resync=1)))], "id1"),
                      ([(Loud("k", "eq"), {}), (Loud("j", "no"), {})], "x"),
                      ([(Loud("k", "raise"), {})], None),
                      ([(Loud("k", "bad"), {})], None), ([(Loud("k", "list"), {})], "s"),
                      ([("META", {"parts": Loud("p", "raise")})], "id1"),
                      ([("META", {"parts": Loud("p", "bad")})], "id1"),
                      ([("SAVE",)], None), ([("META",)], None), ([("META", [1])], "id1"), ([("META", None)], None),
                      ([()], None), ([None], None), ([1], None), (None, None), (5, None), ("SAVE", None),
                      ({0: ("SAVE", {}), 1: ("STEP", {})}, None), (LoudList([("SAVE", {}), ("STEP", {})]), None),
                      ([("SAVE", {})] * 3 + [("META", {"resync": 1})], None)):
        same("_since_save", recs, sid)
    same_nocopy("_since_save", lambda: ((r for r in [("SAVE", {}), ("STEP", {})]), None))


def test_since_save_corpus():
    """_since_save over the corpus's journals (an old crash journal and today's with every record type), whole and
    cut at every record, with no save id, theirs and another."""
    from hindsight.core.journal import Journal
    for data in (C.payload("beta2/crash/scene.hsj", "journal"), C.make("every_record.hsj")):
        d = tempfile.mkdtemp(prefix="hs_walks_")
        try:
            p = os.path.join(d, "scene.hsj")
            with open(p, "wb") as fh:
                fh.write(data)
            recs = Journal(p).read()
        finally:
            shutil.rmtree(d, ignore_errors=True)
        assert recs
        ids = {None, "nope"} | {r[1].get("save_id") for r in recs if r[0] == "SAVE"}
        for sid in ids:
            for i in range(len(recs) + 1):
                same("_since_save", recs[:i], sid)
                same("_since_save", recs[i:], sid)


def test_random():
    """Hypothesis: value pairs through same and _without_animated, property trees and paths through _mark_animated,
    changed keys through split_keys, journal records and save ids through _since_save."""
    from hypothesis import HealthCheck, given, settings
    pair, tree, anim, hkeys, recs, sid = _strategies()
    cfg = settings(max_examples=500, deadline=None, suppress_health_check=list(HealthCheck), derandomize=True)

    @cfg
    @given(pair)
    def values(p):
        same("same", *p)
        same("_without_animated", *p)

    @cfg
    @given(tree, anim)
    def marks(t, a):
        same("_mark_animated", t, a)

    @cfg
    @given(hkeys)
    def keys(k):
        same("split_keys", k)

    @cfg
    @given(recs, sid)
    def saves(r, s):
        same("_since_save", r, s)

    for prop in (values, marks, keys, saves):
        prop()


def main():
    H.fresh()
    for t in (test_the_walks_are_the_engines, test_same, test_same_deep, test_without_animated, test_mark_animated,
              test_split_keys, test_since_save, test_since_save_corpus, test_random):
        if not sys.argv[1:] or t.__name__ in sys.argv[1:]:
            H.run(t)
    H.finish()


if __name__ == "__main__":
    main()
