"""The shared test loop, without bpy: tests/run_tests.py counts its `PASS name` / `FAIL name` lines.

    import runner as R
    R.run(test_a); R.run(test_b)
    R.finish()
"""
import os
import platform
import struct
import sys
import traceback

failures = []
on_finish = []      # callables run by finish() before it exits (harness.py removes its temporary folders)


class Skip(Exception):
    """Raise from a test that cannot run here: prints `SKIP name: reason`, counted neither as PASS nor FAIL."""


def ieee_floats():
    """Turns flush-to-zero and denormals-are-zero off in this thread if they are on; says whether they were.

    Blender 5.3.0's Linux binary starts Python with both on (MXCSR 0x9fe0; its own python3.13 and the 5.2 binary,
    the same Python and numpy, have neither), against IEEE-754: subnormals read as 0, and hypothesis's floats()
    raises FloatingPointError. The references and every other Blender assume IEEE floats, so the tests run with them.
    """
    if struct.unpack("<d", struct.pack("<q", 1))[0] != 0.0:
        return False
    import ctypes
    if sys.platform == "win32":
        ctypes.cdll.ucrtbase._controlfp(0, 0x03000000)                   # _DN_SAVE, _MCW_DN
    elif sys.platform.startswith("linux"):
        ctypes.CDLL("libm.so.6").fesetenv(ctypes.c_void_p(-1))         # glibc's FE_DFL_ENV
    # shortcut: macOS is left alone, no Blender there has been seen to flush; add its FE_DFL_ENV if one does.
    return True


def flush_subnormals():
    """Turns flush-to-zero and denormals-are-zero on in this thread, as Blender 5.3.0's Linux binary starts Python.
    False where this machine has no way to do it."""
    import ctypes
    if sys.platform == "win32":
        ctypes.cdll.ucrtbase._controlfp(0x01000000, 0x03000000)                 # _DN_FLUSH, _MCW_DN
    elif sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64"):
        libm, env = ctypes.CDLL("libm.so.6"), ctypes.create_string_buffer(64)
        libm.fegetenv(env)
        struct.pack_into("<I", env, 28, struct.unpack_from("<I", env.raw, 28)[0] | 0x8040)   # MXCSR's FTZ and DAZ
        libm.fesetenv(env)
    else:
        return False
    return True


# The FTZ tier (HINDSIGHT_FTZ=1, run_tests.py --ftz) runs every test as users of Blender 5.3's Linux binary run the
# add-on; every other run gets IEEE floats.
if os.environ.get("HINDSIGHT_FTZ") == "1":
    if not flush_subnormals():
        raise RuntimeError("HINDSIGHT_FTZ=1, but there is no way to flush subnormals on this machine")
else:
    ieee_floats()


def run(fn):
    try:
        fn()
        print("PASS", fn.__name__)
    except Skip as e:
        print(f"SKIP {fn.__name__}: {e}")
    except Exception:
        traceback.print_exc()
        print("FAIL", fn.__name__)
        failures.append(fn.__name__)


def chosen(tests, argv=None):
    """The tests named on the command line, or all of them. Other arguments are ignored: inside the Blender binary
    sys.argv is Blender's own (`blender -b ... --python file`)."""
    names = set((sys.argv if argv is None else argv)[1:]) & {t.__name__ for t in tests}
    return [t for t in tests if not names or t.__name__ in names]


def finish(code=None):
    if code is None:
        code = 1 if failures else 0
    if failures:
        print("FAILED:", ", ".join(failures))
    sys.stdout.flush()
    sys.stderr.flush()
    for f in on_finish:
        f()
    os._exit(code)
