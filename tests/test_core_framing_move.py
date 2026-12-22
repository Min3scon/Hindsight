"""#138 (24.10): Movie Mode framing and the Morph History brush's target run in the engine. hindsight/core/framing.py,
core/morph.py, bl/morph.py's `_target_positions` and the matrix math of bl/camrig.py's `_bone_scale` (the engine's)
against tests/reference/framing.py, morph.py and bone_scale.py, bit for bit through tests/equiv.py (result, what is
written in place, exception class and message): input drawn by hypothesis (numbers, arrays of any float or other
dtype and shape, NaN and infinities, junk), the histories test_core_framing builds walked from every kind of cursor,
and hostile input. The framing functions' results compare a NaN as NaN (equiv.nan_as_nan): on Python 3.13 the
reference's own NaN bits change once CPython specialises its x * y.
Run: <bpy python> tests/test_core_framing_move.py"""
import copy
import faulthandler
import math
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import tests.runner as H  # noqa: E402
from tests import equiv  # noqa: E402
from tests.reference import bone_scale as ref_bone, framing as ref, morph as ref_morph  # noqa: E402
from hindsight.core import framing as F, morph as M  # noqa: E402
from hindsight.core.native import ENGINE  # noqa: E402
import test_core_framing as T  # noqa: E402

from hypothesis import HealthCheck, given, settings, strategies as hs  # noqa: E402

FUNCS = ("view_basis", "lens_tangents", "shrink", "extents", "shifted", "merge", "fit", "bounds", "merge_bounds",
         "light_rig", "extents_multi", "plus", "ball_extents", "box_from_extents", "envelope", "directions", "reach",
         "extents_radii", "history_vertex_reach", "history_extents_multi")
CONSTS = ("KEY_AZIMUTH", "KEY_ELEVATION", "KEY_STRENGTH", "KEY_ANGLE", "KEY_COLOR", "FILL_AZIMUTH", "FILL_ELEVATION",
          "FILL_STRENGTH", "FILL_ANGLE", "FILL_COLOR", "RIM_AZIMUTH", "RIM_ELEVATION", "RIM_STRENGTH", "RIM_ANGLE",
          "RIM_COLOR", "LIGHT_DISTANCE", "MAX_MARGIN", "MAX_GROUPS", "MAX_OFFSETS", "_START", "_LIGHTS")
SET = settings(max_examples=300, deadline=None, suppress_health_check=list(HealthCheck))

num = hs.one_of(equiv.floats(hs), equiv.floats(hs, -10, 10), hs.integers(-4, 4), hs.just(None), hs.just("0.5"), hs.just("x"),
                hs.just(np.float32(0.25)))
real = hs.one_of(equiv.floats(hs, -10, 10), equiv.floats(hs, allow_nan=False, width=32), hs.sampled_from([0.0, -0.0, 1e-300]))
odd = hs.sampled_from([None, "abc", 3, [1, 2], b"xy", np.zeros(0), np.zeros((2, 2), np.int8)])


@hs.composite
def arr(draw, n=None, shape=None):
    """An array of floats (any width, NaN and infinities among them), ints or bools, or a list, or junk."""
    k = draw(hs.integers(0, 15)) if n is None else n
    vals = draw(hs.lists(hs.one_of(real, equiv.floats(hs)), min_size=k, max_size=k))
    dt = draw(hs.sampled_from([np.float64, np.float32, np.float16, np.int32, np.bool_, "list"]))
    with np.errstate(all="ignore"):
        a = list(vals) if dt == "list" else np.array(vals, np.float64).astype(dt)
    if shape is not None and dt != "list" and draw(hs.booleans()):
        a = a.reshape(shape)
    return a


mat3 = hs.one_of(arr(9, (3, 3)), arr(9, (3, 3)), arr(), odd)
ext6 = hs.one_of(arr(6), arr(6), arr(), odd)


def walked(ref_f, eng_f, h, st, *rest):
    """Each side on its own copy of the history and state: the same result or exception, and the history's cursor
    and entries and the state's counts and arrays the same afterwards (the engine's History has no ==)."""
    out = []
    for f in (ref_f, eng_f):
        hc, sc = copy.deepcopy((h, st))
        try:
            r = f(hc, sc, *rest)
        except Exception as e:
            r = equiv._exc(e)
        after = [getattr(hc, "cursor", None), len(getattr(hc, "entries", ()))]
        after += [dict(sc.counts), dict(sc.arrays)] if hasattr(sc, "arrays") else []
        out.append((r, after))
    where = equiv._diff(*out)
    assert where is None, f"{ref_f.__name__}: differs at {where}"


def same(name, *args, **kw):
    """NaN as NaN in the result: the reference's float arithmetic gives no fixed NaN bits (equiv.nan_as_nan)."""
    equiv.check(getattr(ref, name), getattr(F, name), *args, key=equiv.nan_as_nan, **kw)


def test_facade_holds_no_algorithm():
    """Every function of the facades is the engine's; the constants are the reference's."""
    for n in FUNCS:
        assert type(getattr(F, n)).__name__ == "builtin_function_or_method", n
        assert getattr(F, n) is getattr(ENGINE, "framing_" + n), n
    assert M.target_positions is ENGINE.morph_target_positions
    for n in CONSTS:
        assert equiv._diff(getattr(ref, n), getattr(F, n)) is None, n
    print("  test_facade_holds_no_algorithm")


def test_scalar_functions():
    @SET
    @given(num, num, num, num, num, num, num, num, hs.sampled_from(["VERTICAL", "HORIZONTAL", "AUTO", "vertical"]))
    def go(a, b, c, d, e, f, g, i, fit):
        same("view_basis", a, b)
        same("lens_tangents", a, b, c, d, e, f)
        same("lens_tangents", a, b, c, fit, e, f, g, i)
        same("shrink", a, b, c)
    go()
    nan = float("nan")
    for _ in range(3):      # CPython 3.13 specialises the reference's sa * ce, which then keeps the other NaN's bits
        ref.view_basis(nan, nan)
    same("view_basis", nan, nan)
    same("view_basis", -nan, nan)
    print("  test_scalar_functions")


def test_extents_and_merges():
    @SET
    @given(ext6, ext6, mat3, num, num, num, hs.one_of(arr(3), odd))
    def go(a, b, m, tx, ty, md, off):
        same("shifted", a, off, tx, ty)
        same("merge", a, b)
        same("plus", a, b)
        same("fit", a, m, tx, ty)
        same("fit", a, m, tx, ty, md)
        same("box_from_extents", a)
        same("ball_extents", tx, m, ty, md)
        same("light_rig", m, off, tx)
    go()

    @SET
    @given(arr(), arr(), mat3, num, num, hs.one_of(arr(), odd), hs.one_of(arr(), odd))
    def pts(p, q, m, tx, ty, bases, tans):
        same("extents", p, m, tx, ty)
        same("bounds", p)
        b1, b2 = ref.bounds(q), ref.bounds(p)
        same("merge_bounds", b1, b2)
        same("merge_bounds", None, b2)
        same("extents_multi", p, bases, tans)
        same("extents_multi", p, np.stack([ref.view_basis(0.3, 0.2), np.eye(3)]), [(0.4, 0.3), (tx, 0.1)])
        same("extents_radii", p, q, m, tx, ty)
        same("directions", p)
    pts()
    same("directions")
    print("  test_extents_and_merges")


mirror = hs.tuples(hs.just("MIRROR"), hs.tuples(hs.booleans(), hs.booleans(), hs.booleans()),
                   hs.one_of(hs.just(np.eye(4)), arr(16, (4, 4)).filter(lambda a: getattr(a, "shape", 0) == (4, 4))))
array_mod = hs.tuples(hs.just("ARRAY"), hs.integers(-1, 4), arr(3), arr(3))
stack = hs.lists(hs.one_of(mirror, array_mod, hs.just(("SUBSURF",))), max_size=5)


def test_envelope_and_reach():
    @SET
    @given(stack, arr(3), arr(3), hs.booleans(), arr(), arr(), hs.one_of(hs.none(), arr(), arr(9, (3, 3))))
    def go(st, lo, hi, exact, ev, bs, extra):
        same("envelope", st, lo, hi, exact)
        try:
            groups = ref.envelope(st, lo, hi, exact)
        except Exception:
            groups = None
        if groups:
            same("reach", ev, bs, groups)
            same("directions", extra)
            try:
                dirs = ref.directions(extra)
            except Exception:
                dirs = None
            same("reach", ev, bs, groups, dirs)
    go()
    print("  test_envelope_and_reach")


def histories():
    """(history, state at its cursor) from test_core_framing's histories, at cursors start, inside and end."""
    for seed in range(1, 5):
        h, st0 = T.build_history(seed)
        n = len(h.entries)
        for c in sorted({0, 1, n // 3, n // 2, n - 1, n}):
            hc, sc = copy.deepcopy(h), copy.deepcopy(st0)
            hc.cursor = 0
            hc.goto(c, {T.A: sc})
            yield hc, sc


def test_history_walks():
    bases = np.stack([ref.view_basis(0.3, 0.2), np.eye(3), ref.view_basis(-2.0, -0.5)])
    tans = np.array([(0.4, 0.3), (0.0, 0.0), (1.2, 0.7)])
    k = 0
    for h, st in histories():
        for uid in (T.A, T.B, "nobody"):
            walked(ref.history_extents_multi, F.history_extents_multi, h, st, uid, bases, tans)
            walked(ref.history_vertex_reach, F.history_vertex_reach, h, st, uid)
            for mt in (None, -1, 0, len(h.entries) // 2, len(h.entries), len(h.entries) + 1, "2"):
                h.morph_target = mt
                walked(ref_morph.target_positions, M.target_positions, h, st, uid)
                k += 1
    print(f"  test_history_walks ({k} morph targets)")


def _cached(f, walk):
    def run(h, st, uid, plan):
        run.__name__ = f.__name__
        targets, out = {}, []
        for cur, mt in plan:
            h.cursor, h.morph_target = cur, mt
            r = f(h, st, uid, targets, walk)
            out.append((r, sorted((k, v[0]() is h, v[1], v[2]) for k, v in targets.items())))
        return out
    return run


def test_cached_target():
    """bl/morph.py's `_target_positions`: the same calls keep and hand back the same targets."""
    for h, st in histories():
        n = len(h.entries)
        c = int(h.cursor)
        for uid in (T.A, T.B):
            plan = [(c, 0), (c, 0), (c, n // 2), (c, n // 2), (n, n // 2), (0, n // 2), (c, None), (c, n + 3)]
            walked(_cached(ref_morph.cached_target_positions, ref_morph.target_positions),
                   _cached(ENGINE.morph_cached_target, M.target_positions), h, st, uid, plan)
    print("  test_cached_target")


def test_hostile_history_input():
    class Junk:
        entries = [1, 2]
        cursor = "a"
        morph_target = 1
    bases, tans = np.eye(3)[None], [(0.1, 0.1)]
    h, st = next(histories())
    for args in [(None, None, T.A), (Junk(), st, T.A), (h, None, T.A), (h, Junk(), T.A), (h, st, None), (1, 2, 3)]:
        walked(ref.history_extents_multi, F.history_extents_multi, *args, bases, tans)
        walked(ref.history_vertex_reach, F.history_vertex_reach, *args)
        walked(ref_morph.target_positions, M.target_positions, *args)
        walked(ref_morph.cached_target_positions, ENGINE.morph_cached_target, *args, {}, ref_morph.target_positions)
    walked(ref.history_extents_multi, F.history_extents_multi, h, st, T.A, None, tans)
    walked(ref.history_extents_multi, F.history_extents_multi, h, st, T.A, bases, "x")
    print("  test_hostile_history_input")


def test_hostile_arguments():
    """What hypothesis never draws: pairs that are not pairs, a fit string with a lone surrogate, a chunk past
    64 bits."""
    rng = np.random.default_rng(5)
    p, r = rng.normal(size=(5, 3)), rng.uniform(0, 1, 5)
    eye4 = np.eye(4)
    for g in (1, None, 2.5, (eye4,), (eye4, eye4, eye4), "ab", [eye4]):
        same("reach", p, p, [g])
        equiv.check(ref_bone.bone_scale, ENGINE.camrig_bone_scale, [g])
    for fit in ("\ud800", "vertical\udfff", "HORIZONTAL", b"VERTICAL"):
        same("lens_tangents", 50, 36, 24, fit, 1920, 1080)
    m = ref.view_basis(0.3, 0.2)
    for chunk in (2**63, 2**64, 2**63 - 1, 3, -(2**63)):
        same("extents_radii", p, r, m, 0.4, 0.3, chunk=chunk)
    print("  test_hostile_arguments")


def test_bone_scale():
    m4 = hs.one_of(arr(16, (4, 4)), arr(16, (4, 4)), arr(9, (3, 3)), hs.just(np.eye(4)), odd)

    @SET
    @given(hs.lists(hs.tuples(m4, m4), max_size=4))
    def go(pairs):
        equiv.check(ref_bone.bone_scale, ENGINE.camrig_bone_scale, pairs)
    go()
    rng = np.random.default_rng(3)
    pairs = [(rng.normal(size=(4, 4)), rng.normal(size=(4, 4))) for _ in range(20)]
    equiv.check(ref_bone.bone_scale, ENGINE.camrig_bone_scale, pairs)
    print("  test_bone_scale")


def test_similarity_error():
    """Whole-branch review of #144, problem 2: `_bone_scale`'s last factor (from the armature's and the mesh's world
    matrices, how much the change between their spaces stretches one direction against another) is the engine's
    too, against tests/reference/bone_scale.py."""
    m4 = hs.one_of(arr(16, (4, 4)), arr(16, (4, 4)), arr(9, (3, 3)), hs.just(np.eye(4)), odd)

    @SET
    @given(m4, m4)
    def go(a, b):
        equiv.check(ref_bone.similarity_error, ENGINE.camrig_similarity_error, a, b)
    go()
    rng = np.random.default_rng(4)
    eye4, flat = np.eye(4), np.diag([2.0, 2.0, 1e-13, 1.0])
    for a, b in [(rng.normal(size=(4, 4)), rng.normal(size=(4, 4))) for _ in range(20)] + [
            (eye4, eye4), (eye4 * 3, eye4), (eye4, flat), (flat, eye4), (eye4, np.zeros((4, 4)))]:
        equiv.check(ref_bone.similarity_error, ENGINE.camrig_similarity_error, a, b)
    print("  test_similarity_error")


def test_non_finite_never_reaches_the_svd():
    """#144's CI hang: with numpy 2.4.6 (Python 3.11 on Linux x86_64 and macOS) LAPACK's SVD inside pinv looped
    forever on a matrix with one infinity that hypothesis drew. A NaN or an infinity in a matrix, or in the product
    an SVD would get (here 1e-300 and 1e300 scales overflow it), gives inf first, in the engine and the reference
    alike. A hang ends the run after 120 s instead of the CI job's timeout."""
    faulthandler.dump_traceback_later(120, exit=True)
    eye, tiny, huge = np.eye(4), np.eye(4) * 1e-300, np.eye(4) * 1e300
    for v in (np.nan, np.inf, -np.inf):
        bad = eye.copy()
        bad[2, 0] = v                       # the shape that hung: one infinity below the diagonal
        for a, b in ((bad, eye), (eye, bad), (bad.astype(np.float32), eye), (bad.tolist(), eye)):
            assert equiv.check(ref_bone.similarity_error, ENGINE.camrig_similarity_error, a, b) == math.inf
        for pairs in ([(eye, bad)], [(bad, eye)], [(eye, eye), (eye, bad)]):
            assert equiv.check(ref_bone.bone_scale, ENGINE.camrig_bone_scale, pairs) == math.inf
    assert equiv.check(ref_bone.similarity_error, ENGINE.camrig_similarity_error, tiny, huge) == math.inf
    assert equiv.check(ref_bone.bone_scale, ENGINE.camrig_bone_scale, [(huge, tiny)]) == math.inf
    faulthandler.cancel_dump_traceback_later()
    print("  test_non_finite_never_reaches_the_svd")


for t in (test_facade_holds_no_algorithm, test_scalar_functions, test_extents_and_merges, test_envelope_and_reach,
          test_history_walks, test_cached_target, test_hostile_history_input, test_hostile_arguments, test_bone_scale,
          test_similarity_error, test_non_finite_never_reaches_the_svd):
    H.run(t)
H.finish()
