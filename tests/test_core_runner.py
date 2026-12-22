"""tests/runner.py is the one test loop: PASS / FAIL lines that run_tests.py counts, no bpy. harness.py re-exports it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import struct
import io

import tests.runner as R


def test_pass_and_fail_lines():
    def passes():
        pass

    def fails():
        raise ValueError("boom")

    out, err = io.StringIO(), io.StringIO()
    before = list(R.failures)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            R.run(passes)
            R.run(fails)
        assert out.getvalue().splitlines() == ["PASS passes", "FAIL fails"], out.getvalue()
        assert "ValueError: boom" in err.getvalue()
        assert R.failures == before + ["fails"]
    finally:
        R.failures[:] = before


def test_skipped_test_prints_skip_not_pass():
    def skips():
        raise R.Skip("no hypothesis")

    out = io.StringIO()
    before = list(R.failures)
    with contextlib.redirect_stdout(out):
        R.run(skips)
    assert out.getvalue().splitlines() == ["SKIP skips: no hypothesis"], out.getvalue()
    assert R.failures == before


def test_hypothesis_tests_skip_without_hypothesis():
    import importlib
    saved = sys.modules.get("hypothesis")
    sys.modules["hypothesis"] = None   # makes `import hypothesis` raise ImportError
    try:
        for name, fn in (("tests.test_core_same_values", "test_hypothesis"),
                         ("tests.test_core_native_steps", "test_property")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                R.run(getattr(importlib.import_module(name), fn))
            assert "PASS" not in out.getvalue() and out.getvalue().startswith("SKIP " + fn + ":"), (name, out.getvalue())
    finally:
        if saved is None:
            del sys.modules["hypothesis"]
        else:
            sys.modules["hypothesis"] = saved


def test_needs_no_bpy():
    with open(R.__file__, encoding="utf-8") as f:
        assert "bpy" not in f.read().replace("without bpy", "")


def test_harness_re_exports_it():
    with open(os.path.join(os.path.dirname(__file__), "harness.py"), encoding="utf-8") as f:
        assert "run, finish = runner.run, runner.finish" in f.read()


def test_chosen_ignores_blenders_own_arguments():
    """Inside the Blender binary sys.argv is Blender's command line: datarec_engine and walks_engine took it for test
    names and ran nothing there (pass=0 fail=0 on every Linux binary)."""
    def test_a():
        pass

    def test_b():
        pass

    both = [test_a, test_b]
    blender = ["/b/blender", "-b", "--factory-startup", "--python-exit-code", "1", "--python", "tests/test_x.py"]
    assert R.chosen(both, blender) == both
    assert R.chosen(both, ["tests/test_x.py"]) == both
    assert R.chosen(both, ["tests/test_x.py", "test_b"]) == [test_b]
    assert R.chosen(both, blender + ["--", "test_a"]) == [test_a]


TIER = os.environ.get("HINDSIGHT_FTZ") == "1"     # this run is the FTZ tier (run_tests.py --ftz)
tiny = lambda: struct.unpack("<d", struct.pack("<q", 1))[0]  # noqa: E731   the smallest subnormal, 0.0 when flushed


def _runner_copy(ftz):
    """Imports tests/runner.py afresh (as every test file's first import does) with HINDSIGHT_FTZ set or not."""
    old = os.environ.pop("HINDSIGHT_FTZ", None)
    if ftz:
        os.environ["HINDSIGHT_FTZ"] = "1"
    try:
        exec(compile(open(R.__file__, encoding="utf-8").read(), R.__file__, "exec"), {"__name__": "runner_copy"})
    finally:
        os.environ.pop("HINDSIGHT_FTZ", None)
        if old is not None:
            os.environ["HINDSIGHT_FTZ"] = old


def _flush_subnormals():
    """What Blender 5.3's Linux binary does before Python starts: flush-to-zero and denormals-are-zero on."""
    if not R.flush_subnormals():
        raise R.Skip("no way to set flush-to-zero here")


def _as_this_run():
    R.flush_subnormals() if TIER else R.ieee_floats()


def test_floats_are_ieee_where_blender_flushes_subnormals():
    """Blender 5.3's Linux binary starts Python with MXCSR 0x9fe0: subnormals read as 0 and hypothesis's floats()
    raises FloatingPointError, which failed seven files there. Importing the runner puts IEEE floats back."""
    _flush_subnormals()
    try:
        assert tiny() == 0.0
        _runner_copy(ftz=False)
        assert tiny() != 0.0
        assert R.ieee_floats() is False
        try:
            from hypothesis import strategies as st
        except ImportError:
            return
        st.floats().validate()
        st.floats(-10, 10, width=32).validate()
    finally:
        _as_this_run()


def test_ftz_tier_keeps_subnormals_flushed():
    """The FTZ tier (HINDSIGHT_FTZ=1, run_tests.py --ftz) runs every test as Blender 5.3's Linux binary runs the
    add-on: importing the runner flushes subnormals (on Windows it sets them so) instead of putting IEEE floats back."""
    _flush_subnormals()
    try:
        R.ieee_floats()
        assert tiny() != 0.0
        _runner_copy(ftz=True)
        assert tiny() == 0.0
    finally:
        _as_this_run()
    assert (tiny() == 0.0) == TIER


def test_equiv_floats_draw_subnormals_also_under_ftz():
    """equiv.floats(st) is what the equivalence tests draw floats with: subnormals among them in both tiers, from
    their bits where hypothesis cannot make them (FTZ on)."""
    try:
        from hypothesis import given, settings, strategies as st
    except ImportError:
        raise R.Skip("hypothesis not installed")
    from tests import equiv
    _flush_subnormals()
    try:
        for ftz in (False, True):
            R.flush_subnormals() if ftz else R.ieee_floats()
            seen = []

            @settings(max_examples=400, deadline=None, derandomize=True)
            @given(equiv.floats(st), equiv.floats(st, 0, 1), equiv.floats(st, allow_nan=False, width=32))
            def draw(x, p, w):
                seen.append(0 < struct.unpack("<Q", struct.pack("<d", x))[0] & (2 ** 63 - 1) < 2 ** 52)
            draw()
            assert any(seen), ftz
    finally:
        _as_this_run()


def test_no_file_filters_on_raw_argv():
    here = os.path.dirname(__file__)
    raw = [f for f in sorted(os.listdir(here)) if f.startswith("test_") and f.endswith(".py")
           and f != os.path.basename(__file__) and "in sys.argv[1:]" in open(os.path.join(here, f), encoding="utf-8").read()]
    assert raw == [], raw


if __name__ == "__main__":
    for t in (test_pass_and_fail_lines, test_skipped_test_prints_skip_not_pass, test_hypothesis_tests_skip_without_hypothesis,
              test_needs_no_bpy, test_harness_re_exports_it, test_chosen_ignores_blenders_own_arguments,
              test_no_file_filters_on_raw_argv, test_floats_are_ieee_where_blender_flushes_subnormals,
              test_ftz_tier_keeps_subnormals_flushed, test_equiv_floats_draw_subnormals_also_under_ftz):
        R.run(t)
    R.finish()
