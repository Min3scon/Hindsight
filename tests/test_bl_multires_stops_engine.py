"""#141 owner point 7: bl/runtime.py's `_multires_stops` (D221) runs in the engine (native/src/multires.rs's
`multires_stops`), against tests/reference/multires_stops.py: the same result or exception (class and message), and
the same calls on the history, its entries, their meta and the values in it (attribute reads, [], get, truth, ==,
isinstance's __class__), with the same arguments, in the same order. `_goto_history` still asks the module's
`_multires_stops`, so a test that patches it is seen.

Inputs: hypothesis (histories of Multires, TOPO, DELTA and other steps, metas and extras that are not dicts, cursors
and positions inside, at and past both ends, negative); the engine's own History; hostile input (a history whose
cursor and entries log, entries and metas that log every call, a meta lying about its class, extra, multires and kind
values whose truth and == log, raise or answer oddly, a position whose > answers oddly, cursors that are not ints,
ints past an index).
Run: <bpy python> tests/test_bl_multires_stops_engine.py (or tests/run_tests.py)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tests.harness as H
from tests.reference import multires_stops as ref
from hindsight.bl import runtime
from hindsight.core import native
from hindsight.core.history import History

LOG = []


def same(make):
    """Reference and engine agree on _multires_stops(*make()); each side gets make()'s own input."""
    outs = []
    for f in (ref._multires_stops, runtime._multires_stops):
        LOG.clear()
        try:
            out = ("ok", repr(f(*make())))
        except Exception as e:          # noqa: BLE001 - compared
            out = ("raised", type(e).__qualname__, str(e))
        outs.append(out + (list(LOG),))
    assert outs[0] == outs[1], outs
    return outs[0]


# ------------------------------------------------------------------------------------------------ the values
class Hist:
    """A history whose cursor and entries are read through logging properties."""

    def __init__(self, cursor, entries):
        self._cursor, self._entries = cursor, entries

    @property
    def cursor(self):
        LOG.append("cursor")
        return self._cursor

    @property
    def entries(self):
        LOG.append("entries")
        return self._entries


class Plain:
    def __init__(self, cursor, entries):
        self.cursor, self.entries = cursor, entries


class Entries(list):
    def __getitem__(self, i):
        LOG.append(("[]", i))
        return super().__getitem__(i)


class Ent:
    def __init__(self, meta):
        self._meta = meta

    @property
    def meta(self):
        LOG.append("meta")
        return self._meta


class Meta(dict):
    def get(self, k, default=None):
        LOG.append(("get", k))
        return super().get(k, default)


class Truth:
    """Its truth logs and is `how` (True, False or "raise"); get logs and answers `inner`."""

    def __init__(self, tag, how, inner=None):
        self.tag, self.how, self.inner = tag, how, inner

    def __bool__(self):
        LOG.append(("bool", self.tag))
        if self.how == "raise":
            raise RuntimeError(f"truth of {self.tag}")
        return self.how

    def get(self, k):
        LOG.append(("get", self.tag, k))
        return self.inner


class Loud:
    """== logs; how: "no", "eq", "raise" or "bad" (answers with an object whose truth raises)."""

    def __init__(self, tag, how):
        self.tag, self.how = tag, how

    def __eq__(self, other):
        LOG.append(("eq", self.tag, other))
        if self.how == "raise":
            raise ValueError(f"eq on {self.tag}")
        if self.how == "bad":
            return Truth(self.tag + "?", "raise")
        return self.how == "eq"

    __hash__ = object.__hash__


class Liar:
    """isinstance says it is a dict (through __class__); it is not, and has no get."""

    @property
    def __class__(self):
        LOG.append("__class__")
        return dict


class Pos(int):
    """A position whose > answers with a Truth that logs."""

    def __gt__(self, other):
        LOG.append(("gt", other))
        return Truth("fwd", int(self) > other)


def mr(on=True):
    return {"extra": {"multires": on}}


def loud(metas, cursor, pos):
    """The input through logging history, entries and metas: every call reaches the log."""
    return lambda: (Hist(cursor, Entries(Ent(Meta(m) if type(m) is dict else m) for m in metas)), pos)


# ------------------------------------------------------------------------------------------------ the tests
def test_stops_are_the_engines():
    """runtime._multires_stops is the engine's function."""
    assert runtime._multires_stops is native.ENGINE.multires_stops, runtime._multires_stops


def test_goto_history_sees_a_patched_stops():
    """_goto_history asks the module's _multires_stops each time: a test that patches it is seen."""
    real = runtime._multires_stops

    class Seen(Exception):
        pass

    def patched(h, pos):
        raise Seen(pos)
    runtime._multires_stops = patched
    try:
        runtime._goto_history(object(), 7, True)
        raise AssertionError("the patched _multires_stops was not called")
    except Seen as e:
        assert e.args == (7,), e.args
    finally:
        runtime._multires_stops = real


def test_stops():
    """Chosen histories, through the logging history: forward and back, a Multires step a delta step follows, a whole
    mesh after it, Multires off, metas and extras that are not dicts, the ends and past them."""
    D, T, O = {"kind": "DELTA"}, {"kind": "TOPO"}, {"kind": "SNAP"}
    cases = [
        ([mr(), D], 0, 2), ([D, mr()], 2, 0), ([mr(), D, mr(), D], 0, 4), ([mr(), D, mr(), D], 4, 0),
        ([mr(), T, D], 0, 3), ([mr(), D, T], 0, 3), ([D, T, mr()], 3, 0), ([mr(False), D], 0, 2),
        ([mr(0), D], 0, 2), ([mr(""), D], 0, 2), ([mr(), O], 0, 2), ([{"extra": None}, D], 0, 2),
        ([{"extra": {}}, D], 0, 2), ([None, D], 0, 2), (["x", mr(), D], 0, 3), ([[], mr(), D], 0, 3),
        ([mr(), D], 1, 1), ([], 0, 0), ([mr(), D], 0, 5), ([mr(), D], 5, 0), ([mr(), D], 0, -1),
        ([mr(), D], -1, 2), ([D, mr()], 0, -3), ([mr(), D, mr()], 3, -1),
        ([{"extra": 1}, D], 0, 2), ([{"extra": "s"}, D], 0, 2), ([{"extra": [1]}, D], 0, 2),
        ([{"kind": "DELTA", "extra": {"multires": 1}}, D], 0, 2), ([D, D, mr(), D, D], 0, 5),
    ]
    for metas, cursor, pos in cases:
        same(loud(metas, cursor, pos))
        same(lambda: (Plain(cursor, [Ent(m) for m in metas]), pos))


def test_engine_history():
    """The engine's own History (an exact one: its fields read without a getattr of Python's)."""
    D = {"kind": "DELTA"}
    for metas, cursor, pos in (([mr(), D], 0, 2), ([D, mr(), D, mr()], 4, 0), ([mr(), D], 0, 3)):
        def make():
            h = History("u")
            h.entries = [Ent(m) for m in metas]
            h.cursor = cursor
            return h, pos
        out = same(make)
        assert out[0] == "raised" or out[1] in ("[1]", "[2]", "[]"), out


def test_hostile():
    """Values whose truth, == and get log, raise or answer oddly; a meta lying about its class; a position whose >
    answers oddly; cursors and positions that are not ints or are past an index; entries that aren't a list."""
    D = {"kind": "DELTA"}
    for how in (True, False, "raise"):
        same(loud([{"extra": Truth("x", how, Truth("m", True))}, D], 0, 2))
        same(loud([{"extra": Truth("x", True, Truth("m", how))}, D], 0, 2))
        same(loud([{"extra": {"multires": Truth("m", how)}}, D], 2, 0))
    same(loud([{"extra": Truth("x", True, None)}, D], 0, 2))
    for how in ("no", "eq", "raise", "bad"):
        same(loud([mr(), {"kind": Loud("k", how)}], 0, 2))
        same(loud([mr(), {"kind": Loud("k", how)}, D], 0, 3))
    same(loud([Liar(), D], 0, 2))
    same(loud([mr(), D], 0, Pos(2)))
    same(loud([D, mr()], 2, Pos(0)))
    same(loud([mr(), D, mr(), D], Pos(0), Pos(4)))
    for cursor, pos in ((1.5, 2), (0, 1.5), (None, 2), (0, None), ("1", 2), (True, 2), (0, True), (2, False),
                        (2 ** 70, 0), (0, 2 ** 70), (-2 ** 70, 0), (2 ** 64, 2 ** 64 + 2), (2 ** 63 - 2, 2 ** 63 - 1),
                        (2 ** 63 - 1, 2 ** 63), (-2 ** 63 + 1, -2 ** 63), (-2 ** 63, -2 ** 63 - 1), (5, -2 ** 63)):
        same(loud([mr(), D], cursor, pos))
    same(lambda: (Plain(0, None), 2))
    same(lambda: (Plain(0, {0: Ent(mr()), 1: Ent(D)}), 2))
    same(lambda: (Plain(0, [object(), Ent(D)]), 2))
    same(lambda: (object(), 2))


def test_random():
    """Hypothesis: histories of Multires, TOPO, DELTA and other steps, metas and extras of other kinds, cursors and
    positions anywhere, through the logging history and a plain one."""
    from hypothesis import HealthCheck, given, settings, strategies as st
    flag = st.sampled_from([True, False, 1, 0, "", "x", None, [], [0]])
    extra = st.one_of(st.none(), st.just({}), st.builds(lambda f: {"multires": f}, flag),
                      st.just({"scene": 1}), st.sampled_from([1, "s", [1], 0, ""]))
    kind = st.sampled_from(["TOPO", "DELTA", "SNAP", None, "topo", 1])
    meta = st.one_of(st.fixed_dictionaries({}, optional={"extra": extra, "kind": kind}),
                     st.sampled_from([None, 1, "x", [], ()]))
    cfg = settings(max_examples=600, deadline=None, suppress_health_check=list(HealthCheck), derandomize=True)

    @cfg
    @given(st.lists(meta, max_size=10), st.integers(-3, 13), st.integers(-3, 13))
    def histories(metas, cursor, pos):
        same(loud(metas, cursor, pos))
        same(lambda: (Plain(cursor, [Ent(m) for m in metas]), pos))

    histories()


def main():
    H.fresh()
    for t in (test_stops_are_the_engines, test_goto_history_sees_a_patched_stops, test_stops, test_engine_history,
              test_hostile, test_random):
        if not sys.argv[1:] or t.__name__ in sys.argv[1:]:
            H.run(t)
    H.finish()


if __name__ == "__main__":
    main()
