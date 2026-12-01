"""#140 (24.12b): the slider's layout and shapes in the engine. bl/scrubber.py's layout, pos_from_x, x_from_pos, hit_test,
_geo_track, _geo_core, _geo_fill, _geo_handle, _geo_tick, _morph_x, geometry and _layout_cached (the engine's) against
tests/reference/scrubber_shapes.py, bit for bit through tests/equiv.py (the same result, the same exception class and
message): seeded and hypothesis region sizes, UI scales, preferences, panels and digits, every x across the bar and
around the dot, every position, hover and morph tick; the layout cache's hits, bound and contents; then hostile input
(ints, huge ints, NaN and infinity, strings, None, lists, cut or overlong tuples, missing keys, things that aren't
dicts, objects whose float(), int(), comparisons or attributes raise).
Run: <bpy python> tests/test_bl_scrubber_engine.py"""
import os
import random
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from tests import equiv  # noqa: E402
from tests.reference import scrubber_shapes as ref  # noqa: E402
from hindsight.core.native import ENGINE as N  # noqa: E402

GEO = ("_geo_track", "_geo_core", "_geo_fill", "_geo_handle", "_geo_tick")
HOVERS = (None, "dot", "bar", "other")


def _s():
    from hindsight.bl import scrubber
    return scrubber


def test_names_the_engine():
    S = _s()
    assert S.layout.func is N.scrub_layout and S.layout.args == (S.DEFAULTS,)
    assert S._layout_cached.func is N.scrub_layout_cached and S._layout_cached.args == (S.DEFAULTS, S._LAYOUTS)
    for name in ("pos_from_x", "x_from_pos", "hit_test", "geometry", "_morph_x") + GEO:
        assert getattr(S, name) is getattr(N, "scrub" + ("_" if name[0] != "_" else "") + name), name


def _prefs(rng):
    p = SimpleNamespace()
    for name, lo, hi in (("scrub_height", 2, 64), ("scrub_margin", 0, 200), ("scrub_width_pct", 1, 100)):
        r = rng.random()
        if r < 0.7:
            setattr(p, name, rng.randint(lo, hi))
        elif r < 0.85:
            setattr(p, name, rng.uniform(lo - 5, hi + 5))
        elif r < 0.93:
            setattr(p, name, None)                      # None: the default
    if rng.random() < 0.9:
        p.scrub_show_counter = rng.choice((True, False, 0, 1, None))
    return rng.choice((p, p, p, None))


def _layout_args(rng):
    insets = tuple(rng.choice((0.0, 0, rng.uniform(0, 400), rng.randint(0, 400), -3.0)) for _ in range(3))
    return (rng.randint(1, 4000), rng.randint(1, 2400), rng.choice((1.0, 2.0, 0.5, 1.25, 0, -1.0, None, 3)),
            _prefs(rng), insets, rng.choice((3, 4, 5, 9, 16, 0, -2)))


def _layouts(n, seed):
    rng = random.Random(seed)
    for _ in range(n):
        yield ref.layout(*_layout_args(rng))


def test_layout_by_seed():
    S, rng = _s(), random.Random(1)
    for _ in range(1500):
        args = _layout_args(rng)
        equiv.check(ref.layout, S.layout, *args)
        equiv.check(ref.layout, S.layout, *args[:4])                 # the default panels and digits
        equiv.check(ref.layout, S.layout, *args[:4], digits=args[5])


def test_layout_hypothesis():
    from hypothesis import given, settings, strategies as st
    S = _s()
    num = st.one_of(equiv.floats(st), st.integers(-10**6, 10**6), st.integers(-2**80, 2**80), st.none(), st.booleans())

    @settings(max_examples=400, deadline=None, derandomize=True)
    @given(num, num, num, st.tuples(num, num, num), st.integers(-10**30, 10**30), num, num, num, num)
    def run(w, h, scale, insets, digits, ph, pm, pw, pc):
        prefs = SimpleNamespace(scrub_height=ph, scrub_margin=pm, scrub_width_pct=pw, scrub_show_counter=pc)
        equiv.check(ref.layout, S.layout, w, h, scale, prefs, insets, digits)
    run()


def test_positions_and_hits():
    S = _s()
    for i, lay in enumerate(_layouts(120, 2)):
        x0, y0, x1, y1 = lay["bar"]
        cx, cy, r = lay["dot"]
        for length in (0, 1, 2, 7, 100, 12345, -3, 2**70):
            for x in (x0, x1, (x0 + x1) / 2, x0 - 50, x1 + 50, x0 + 0.3, int(x0) + 1, -1e308, 1e308):
                equiv.check(ref.pos_from_x, S.pos_from_x, x, lay, length)
            for pos in (0, 1, length, length // 2, -5, length + 9, 0.5, 2**70):
                equiv.check(ref.x_from_pos, S.x_from_pos, pos, lay, length)
                equiv.check(ref._morph_x, S._morph_x, lay, pos, length)
            equiv.check(ref._morph_x, S._morph_x, lay, None, length)
        for x in (cx, cx + r, cx + r + lay["dot_pad"], x0, x1, x0 - 10, x1 + 10, (x0 + x1) / 2, int(cx), 0, 5000):
            for y in (cy, cy + r, y0, y1, y0 - 9, y1 + 9, y0 - 11, y1 + 11, y0 - lay["hit_pad"], int(cy), 0, 900):
                equiv.check(ref.hit_test, S.hit_test, x, y, lay)
        if i % 3 == 0:
            short = {k: v for k, v in lay.items() if k not in ("dot_pad", "hit_pad", "hit_pad_x")}  # the defaults
            equiv.check(ref.hit_test, S.hit_test, cx, cy, short)
            equiv.check(ref.hit_test, S.hit_test, x0, y0 - 9.5, short)


class Fl(float):
    """A float whose arithmetic is its own: read as a plain float, x_from_pos would skip it."""
    def __sub__(self, o):
        return Fl(7.0)

    __rsub__ = __sub__

    def __add__(self, o):
        return Fl(9.0)


class In(int):
    """An int whose float() is its own."""
    def __float__(self):
        return 99.0


def test_positions_of_subclasses():
    """x_from_pos and _morph_x compute in f64 for exact floats and ints (#141's object-mode redraws); a float or int
    subclass keeps its own arithmetic and float(), as the Python does (red with the exact checks loosened)."""
    S = _s()
    lay = next(_layouts(1, 3))
    x0, y0, x1, y1 = lay["bar"]
    assert type(x0) is float and type(x1) is float, lay["bar"]     # what the fast path takes
    for bar in ((Fl(x0), y0, x1, y1), (x0, y0, Fl(x1), y1)):
        equiv.check(ref.x_from_pos, S.x_from_pos, 3, dict(lay, bar=bar), 10)
        equiv.check(ref._morph_x, S._morph_x, dict(lay, bar=bar), 3, 10)
    for pos, length in ((In(3), 10), (3, In(10)), (In(3), In(10)), (Fl(2.5), 10), (True, 10), (3, True)):
        equiv.check(ref.x_from_pos, S.x_from_pos, pos, lay, length)
        equiv.check(ref._morph_x, S._morph_x, lay, pos, length)


def test_shapes():
    S = _s()
    for i, lay in enumerate(_layouts(60, 3)):
        x0, y0, x1, y1 = lay["bar"]
        for hover in HOVERS:
            equiv.check(ref._geo_track, S._geo_track, lay)
            equiv.check(ref._geo_core, S._geo_core, lay, hover)
            for xp in (x0, x1, (x0 + x1) / 2, x0 - 3, x0 + 0.5):
                equiv.check(ref._geo_fill, S._geo_fill, lay, xp)
                equiv.check(ref._geo_handle, S._geo_handle, lay, xp, hover)
                equiv.check(ref._geo_tick, S._geo_tick, lay, xp)
            for length, pos, mt in ((10, 3, None), (10, 3, 7), (0, 0, 2), (1, 1, 0), (12345, 678, 12345), (5, 9, -1)):
                equiv.check(ref.geometry, S.geometry, lay, pos, length, mt, hover)
                equiv.check(ref.geometry, S.geometry, lay, pos, length, morph_target=mt, hover=hover)
        equiv.check(ref.geometry, S.geometry, lay, 1, 2)


def test_layout_cache():
    """The same layouts, the same hits (the very object kept), the same bound and the same keys in the same order."""
    S, rng = _s(), random.Random(4)
    mine = {}
    ref._LAYOUTS.clear()
    argsets = [_layout_args(rng) for _ in range(40)]
    for k in range(300):
        args = argsets[rng.randrange(len(argsets))]
        a = ref._layout_cached(*args)
        b = N.scrub_layout_cached(S.DEFAULTS, mine, *args)
        assert equiv._diff(a, b) is None, k
        assert N.scrub_layout_cached(S.DEFAULTS, mine, *args) is b
        assert equiv._diff(ref._LAYOUTS, mine) is None, k
        assert len(mine) <= 16
    # a preference change is a miss; the facade keeps its own cache, which _forget_cache empties
    p = SimpleNamespace(scrub_height=6)
    a = N.scrub_layout_cached(S.DEFAULTS, mine, 900, 600, 1.0, p, (0.0, 0.0, 0.0), 3)
    p.scrub_height = 7
    assert N.scrub_layout_cached(S.DEFAULTS, mine, 900, 600, 1.0, p, (0.0, 0.0, 0.0), 3) is not a
    S._layout_cached(900, 600, 1.0, p, (0.0, 0.0, 0.0), 3)
    assert S._LAYOUTS
    S._forget_cache()
    assert not S._LAYOUTS


class Boom:
    """Every read raises. (Its one attribute is what equiv compares it by, not its ==.)"""
    def __init__(self):
        self.tag = 1

    def __float__(self):
        raise RuntimeError("float")

    def __int__(self):
        raise RuntimeError("int")

    def __index__(self):
        raise RuntimeError("index")

    def __bool__(self):
        raise RuntimeError("bool")

    def __lt__(self, o):
        raise RuntimeError("lt")

    __gt__ = __le__ = __ge__ = __eq__ = __lt__
    __hash__ = object.__hash__

    def __add__(self, o):
        raise RuntimeError("add")

    __sub__ = __mul__ = __truediv__ = __radd__ = __rsub__ = __rmul__ = __rtruediv__ = __pow__ = __add__


class BadPrefs:
    def __init__(self):
        self.tag = 1

    def __getattr__(self, name):
        if name == "scrub_margin":
            raise ValueError("no margin")
        raise AttributeError(name)


class Gen:
    """An iterable that isn't a tuple: unpacked through iteration."""
    def __init__(self, *v):
        self.v = v

    def __iter__(self):
        return iter(self.v)


def test_layout_hostile():
    S = _s()
    good = (900, 600, 1.0, None, (0.0, 0.0, 0.0), 3)
    swaps = {0: [Boom(), "900", "x", None, [], float("nan"), float("inf"), -float("inf"), 2**2000, True, 9.7],
             1: [Boom(), "600", "x", None, float("nan"), float("inf"), 2**70, 1.9, -4.5],
             2: [Boom(), "2", "x", [], [1], 0, 0.0, -0.0, float("nan"), float("inf"), 2**2000, True, 1e308],
             3: [BadPrefs(), Boom(), SimpleNamespace(scrub_height="8"), SimpleNamespace(scrub_height="x"),
                 SimpleNamespace(scrub_show_counter=Boom()), SimpleNamespace(scrub_width_pct=float("nan")),
                 SimpleNamespace(scrub_height=float("inf")), SimpleNamespace(scrub_margin=-1e308),
                 SimpleNamespace(scrub_height=2**2000), 5],
             4: [(0.0, 0.0), (0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, "x"), (0.0, 0.0, 0.0, Boom()), (), None, 5, "abc",
                 "12", [1, 2, 3], Gen(1, 2, 3), Gen(1, 2), Gen(1, 2, 3, 4), (Boom(), 0, 0),
                 (float("nan"), -0.0, float("inf")), (2**2000, 0, 0), {1: 0, 2: 0, 3: 0}],
             5: [Boom(), "4", "x", 2**2000, -2**2000, 2**60, None, 4.9, True, float("nan")]}
    for i, vals in swaps.items():
        for v in vals:
            args = list(good)
            args[i] = v
            equiv.check(ref.layout, S.layout, *args)


def _hostile_lays():
    lay = ref.layout(900, 600, 1.0, None)
    x0, y0, x1, y1 = lay["bar"]
    cx, cy, r = lay["dot"]
    out = [None, 5, [], "bar", {}, {"bar": lay["bar"]}, {"dot": lay["dot"]}]
    for bar in ((int(x0), int(y0), int(x1), int(y1)), (x0, y0, x1), (x0, y0, x1, y1, 0.0), [x0, y0, x1, y1],
                Gen(x0, y0, x1, y1), Gen(x0, y0), (x1, y0, x0, y1), (x0, y0, x0, y1), ("a", y0, "b", y1),
                (x0, "y", x1, y1), (Boom(), y0, x1, y1), (x0, y0, x1, Boom()), (2**70, y0, 2**71, y1),
                (float("nan"), y0, x1, y1), (x0, y0, float("inf"), y1), None, 5, (True, False, 3, 2)):
        out.append(dict(lay, bar=bar))
    for dot in ((int(cx), int(cy), int(r)), (cx, cy), (cx, cy, r, 0.0), [cx, cy, r], Gen(cx, cy, r), ("a", cy, r),
                (cx, cy, Boom()), (cx, cy, -r), (2**70, cy, r), (cx, cy, float("nan")), None):
        out.append(dict(lay, dot=dot))
    for k, v in (("scale", "s"), ("scale", 2), ("scale", Boom()), ("scale", None), ("scale", 2**2000),
                 ("handle_r", "h"), ("handle_r", 4), ("dot_pad", "p"), ("hit_pad", None), ("hit_pad_x", Boom())):
        out.append(dict(lay, **{k: v}))
    return lay, out


def test_shapes_hostile():
    S = _s()
    lay, lays = _hostile_lays()
    x0, y0, x1, y1 = lay["bar"]
    for bad in lays:
        for x, y in ((x0, y0), (lay["dot"][0], lay["dot"][1]), (0, 0), ("x", 1), (Boom(), 1)):
            equiv.check(ref.hit_test, S.hit_test, x, y, bad)
        for length in (10, 0, "7", None, Boom(), 2.5):
            equiv.check(ref.pos_from_x, S.pos_from_x, x0 + 5, bad, length)
            equiv.check(ref.x_from_pos, S.x_from_pos, 3, bad, length)
            equiv.check(ref._morph_x, S._morph_x, bad, 3, length)
            equiv.check(ref.geometry, S.geometry, bad, 3, length, 4, "bar")
        equiv.check(ref._geo_track, S._geo_track, bad)
        for hover in ("dot", Boom()):
            equiv.check(ref._geo_core, S._geo_core, bad, hover)
            equiv.check(ref._geo_handle, S._geo_handle, bad, x0 + 4, hover)
        for xp in (x0 + 4, int(x0) + 4, "x", None, Boom(), float("nan"), 2**70):
            equiv.check(ref._geo_fill, S._geo_fill, bad, xp)
            equiv.check(ref._geo_tick, S._geo_tick, bad, xp)
    for x in ("x", None, Boom(), float("nan"), float("inf"), 2**2000, [1]):
        equiv.check(ref.pos_from_x, S.pos_from_x, x, lay, 10)
        equiv.check(ref.x_from_pos, S.x_from_pos, x, lay, 10)
        equiv.check(ref.geometry, S.geometry, lay, x, 10, x, None)
        equiv.check(ref.geometry, S.geometry, lay, 3, 10, None, x)
    for length in (2**2000, -2**2000, "x", Boom(), float("inf"), float("nan"), 1e308):
        equiv.check(ref.pos_from_x, S.pos_from_x, x1, lay, length)
        equiv.check(ref.x_from_pos, S.x_from_pos, 2, lay, length)
        equiv.check(ref._morph_x, S._morph_x, lay, 2, length)


def test_cache_hostile():
    S = _s()
    for args in ((900, 600, 1.0, None, [0.0, 0.0, 0.0], 3), (900, 600, 1.0, BadPrefs(), (0.0, 0.0, 0.0), 3),
                 (900, 600, 1.0, SimpleNamespace(scrub_height=[6]), (0.0, 0.0, 0.0), 3),
                 (900, 600, 1.0, None, (0.0, 0.0), 3), (Boom(), 600, 1.0, None, (0.0, 0.0, 0.0), 3)):
        ref._LAYOUTS.clear()
        mine = {}
        a = equiv._exc(_call(ref._layout_cached, *args))
        b = equiv._exc(_call(N.scrub_layout_cached, S.DEFAULTS, mine, *args))
        assert a == b, (args, a, b)
        assert equiv._diff(ref._LAYOUTS, mine) is None, args


def _call(f, *args):
    try:
        return f(*args)
    except Exception as e:  # noqa: BLE001 - the exception is what is compared
        return e


def main():
    for t in (test_names_the_engine, test_layout_by_seed, test_layout_hypothesis, test_positions_and_hits,
              test_positions_of_subclasses, test_shapes,
              test_layout_cache, test_layout_hostile, test_shapes_hostile, test_cache_hostile):
        R.run(t)
    R.finish()


if __name__ == "__main__":
    main()
