"""tests/runner.py is the one test loop: PASS / FAIL lines that run_tests.py counts, no bpy. harness.py re-exports it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import platform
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


def _flush_subnormals():
    """What Blender 5.3's Linux binary does before Python starts: flush-to-zero and denormals-are-zero on."""
    import ctypes
    if sys.platform == "win32":
        ctypes.cdll.ucrtbase._controlfp(0x01000000, 0x03000000)     # _DN_FLUSH, _MCW_DN
    elif sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64"):
        libm, env = ctypes.CDLL("libm.so.6"), ctypes.create_string_buffer(64)
        libm.fegetenv(env)
        struct.pack_into("<I", env, 28, struct.unpack_from("<I", env.raw, 28)[0] | 0x8040)   # MXCSR's FTZ and DAZ
        libm.fesetenv(env)
    else:
        raise R.Skip("no way to set flush-to-zero here")


def test_floats_are_ieee_where_blender_flushes_subnormals():
    """Blender 5.3's Linux binary starts Python with MXCSR 0x9fe0: subnormals read as 0 and hypothesis's floats()
    raises FloatingPointError, which failed seven files there. Importing the runner puts IEEE floats back."""
    tiny = lambda: struct.unpack("<d", struct.pack("<q", 1))[0]  # noqa: E731
    _flush_subnormals()
    try:
        assert tiny() == 0.0
        exec(compile(open(R.__file__, encoding="utf-8").read(), R.__file__, "exec"), {"__name__": "runner_copy"})
        assert tiny() != 0.0
        try:
            from hypothesis import strategies as st
        except ImportError:
            return
        st.floats().validate()
        st.floats(-10, 10, width=32).validate()
    finally:
        R.ieee_floats()
    assert R.ieee_floats() is False


def test_no_file_filters_on_raw_argv():
    here = os.path.dirname(__file__)
    raw = [f for f in sorted(os.listdir(here)) if f.startswith("test_") and f.endswith(".py")
           and f != os.path.basename(__file__) and "in sys.argv[1:]" in open(os.path.join(here, f), encoding="utf-8").read()]
    assert raw == [], raw


if __name__ == "__main__":
    for t in (test_pass_and_fail_lines, test_skipped_test_prints_skip_not_pass, test_hypothesis_tests_skip_without_hypothesis,
              test_needs_no_bpy, test_harness_re_exports_it, test_chosen_ignores_blenders_own_arguments,
              test_no_file_filters_on_raw_argv, test_floats_are_ieee_where_blender_flushes_subnormals):
        R.run(t)
    R.finish()
