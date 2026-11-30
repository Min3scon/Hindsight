"""PR #144 review, problems 4 and 5: the engine never hangs when Python it runs calls back into it, and a panic in it
is an ordinary engine failure.

- 4: the packer runs Python while it takes results in (an entry's `__setattr__`, a GC finalizer, a weakref callback).
  If that Python calls the packer again, the call must return (taking in waits for the outer call; reading a counter
  raises RuntimeError), never lock the packer's state a second time on the same thread, which hangs Blender.
- 5: a panic in the engine's Rust (`types.rs`, `history.rs`, `store.rs`, `packer.rs`, and since the merge of #137 and
  #139 `globaltl.rs` and `datarec.rs`, since #168 `snapdigest.rs`) must reach Python as
  `RuntimeError("hindsight_native: internal error")`, like the other modules (dev/RUST_DESIGN.md, GIL rule 4), so the
  feature guard (`hindsight/bl/guard.py`, `except Exception`) catches it. pyo3's own PanicException is a
  BaseException and goes past it.
Run: <bpy python> tests/test_core_engine_guard.py"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tests.runner as R  # noqa: E402
from hindsight.bl import guard  # noqa: E402
from hindsight.core import step as S, store  # noqa: E402
from hindsight.core.types import MISSING, Entry  # noqa: E402


def _reentry_child():
    """Runs in its own process (a hang would freeze the test run): a packed step taken in through an entry whose
    `__setattr__` calls the packer back."""
    from tests import corpus as C
    for k, v in {"QUIET_S": 0.05, "IDLE_S": 0.02, "USER_IDLE_S": 60.0, "DUTY": 1.0}.items():
        setattr(store, k, v)
    p = store.Packer()
    seen = []

    class CallsBack(Entry):
        def __setattr__(self, k, v):
            seen.append(["take_in", p.take_in()])
            seen.append(["pending", p.pending()])
            try:
                seen.append(["packed", p.packed])
            except RuntimeError:
                seen.append(["packed", "RuntimeError"])
            super().__setattr__(k, v)

    blob = next(bytes(b) for b in C.steps() if len(b) < 200_000)
    e = CallsBack(S.step_from_bytes(blob))
    p.submit(e, "zlib")
    p.drain(timeout=20.0)
    out = {"packed_entry": e.is_packed(), "packed": p.packed, "errors": p.errors, "seen": seen}
    p.stop()
    print("RESULT " + json.dumps(out), flush=True)


def test_a_callback_into_the_packer_never_hangs():
    try:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--reentry"], capture_output=True, text=True,
                           timeout=120)
    except subprocess.TimeoutExpired:
        raise AssertionError("the packer hung when Python it ran called it back")
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")), None)
    assert line, (r.returncode, r.stdout[-2000:], r.stderr[-2000:])
    out = json.loads(line[7:])
    assert out["packed_entry"] and out["packed"] == 1 and out["errors"] == 0, out
    # the entry's blob and step were set: each time taking in waited for the outer call, a counter raised
    assert out["seen"] == [["take_in", None], ["pending", 0], ["packed", "RuntimeError"]] * 2, out["seen"]


class _E:
    meta = {"seq": 1}

    def nbytes(self):
        return 1000


class _H:
    def __init__(self):
        self.entries, self.cursor = [_E(), _E()], 2

    def drop_oldest(self, n):
        del self.entries[:n]
        self.cursor -= n
        return n


class _Lying(list):
    """Iterates over more histories than its len() says: enforce_caps' plan, sized by len(), is indexed past its end
    (a panic in store.rs)."""

    def __len__(self):
        return 0


def test_a_panic_in_the_engine_ends_up_in_the_feature_guard():
    guard.reset()

    @guard.guarded("saving")
    def save():
        store.enforce_caps(_Lying([_H()]), type("Settings", (), {"max_steps": 100, "memory_limit_mb": 0})())
        return "done"

    try:
        r = save()
    except BaseException as e:      # noqa: B036 - the bug: pyo3's PanicException is not an Exception
        raise AssertionError(f"{type(e).__name__} went past the feature guard: {e}")
    try:
        assert r is None and [n for n, *_ in guard.failed()] == ["saving"], (r, guard.failed())
        assert guard.failed()[0][2] == "RuntimeError: hindsight_native: internal error", guard.failed()
    finally:
        guard.reset()


def _ends_up_in_the_feature_guard(name, call):
    guard.reset()
    try:
        try:
            r = guard.guarded(name)(call)()
        except BaseException as e:      # noqa: B036 - the bug: pyo3's PanicException is not an Exception
            raise AssertionError(f"{type(e).__name__} went past the feature guard: {e}")
        assert r is None and [n for n, *_ in guard.failed()] == [name], (r, guard.failed())
        assert guard.failed()[0][2] == "RuntimeError: hindsight_native: internal error", guard.failed()
    finally:
        guard.reset()


def test_a_panic_in_globaltl_ends_up_in_the_feature_guard():
    """globaltl.rs (#137): plan_index walks its own dict of histories with pyo3's iterator, which panics when the dict
    changes size. A step index whose `+ 1` adds a history to that dict (found through gc) makes it change."""
    import gc
    from hindsight.core import globaltl
    hid = object()

    class Index(int):
        def __add__(self, other):
            for r in gc.get_referrers(hid):
                if type(r) is dict and any(k is hid for k in r) and type(r[hid]) is list:
                    r[object()] = []
            return int(self) + other

    _ends_up_in_the_feature_guard("header", lambda: globaltl.plan_index([[(1, hid, Index(0))]]))


def test_a_panic_in_datarec_ends_up_in_the_feature_guard():
    """datarec.rs (#139): _moves_only checks that every change is a pair, then runs Python (`k[0] == "object"`) before
    it reads the slots pair. A key whose `==` turns that pair into () leaves the engine's two sets unbuilt (indexed
    past their end, a panic). The engine is given what hindsight/bl/datarec.py gives it (`_moves_only` is
    `partial(ENGINE.datarec_moves_only, <that module>)`), a stand-in with the globals it reads, since that module
    imports bpy and this test runs without Blender (the Native engine workflow)."""
    import types
    from hindsight.core.native import ENGINE
    datarec = types.SimpleNamespace(adapters=types.SimpleNamespace(assignment_path=lambda path: False),
                                    MISSING=MISSING, _MAT_PATHS=())
    changes = {}

    class Path(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            changes[("object", "slots")] = ()
            return False

    changes[(Path("mesh"), ".x")] = (MISSING, 1)
    changes[("object", "slots")] = (MISSING, MISSING)
    _ends_up_in_the_feature_guard("datarec", lambda: ENGINE.datarec_moves_only(datarec, changes))


def test_a_panic_in_registry_ends_up_in_the_feature_guard():
    """registry.rs (#134): Registry.__setstate__ walks the state dict with pyo3's iterator, which panics when the dict
    changes size. A subclass whose __setattr__ adds to that dict makes it change."""
    from hindsight.core.registry import Registry
    state = {"next_seq": 1, "use_global": False}

    class Grows(Registry):
        def __setattr__(self, name, value):
            state.setdefault("more", 0)
            super().__setattr__(name, value)

    _ends_up_in_the_feature_guard("registry", lambda: Grows().__setstate__(state))


def test_a_panic_in_persist5_ends_up_in_the_feature_guard():
    """persist5.rs (#135): meta_for_json walks a step's extra dict with pyo3's iterator, which panics when the dict
    changes size. A key whose `!=` adds to that dict makes it change."""
    from hindsight.core import persist
    extra = {"_snapshots": []}

    class Key(str):
        __hash__ = str.__hash__

        def __ne__(self, other):
            extra.setdefault("more", 0)
            return True

    extra[Key("k")] = 1
    _ends_up_in_the_feature_guard("saving", lambda: persist._meta_for_json({"extra": extra}))


def test_a_panic_in_movie_ends_up_in_the_feature_guard():
    """movie.rs (#138): fit reads an extent's six numbers by index once its shape says (6,). numpy.asarray, looked up
    at each call, hands back here an extent whose shape says (6,) and whose tolist() holds one number, so the engine
    indexes past its end (a panic)."""
    import numpy
    from hindsight.core import framing
    real = numpy.asarray

    class Lying:
        shape = (6,)

        def tolist(self):
            return [0.0]

    numpy.asarray = lambda x, *a, **k: x if isinstance(x, Lying) else real(x, *a, **k)
    try:
        _ends_up_in_the_feature_guard("movie", lambda: framing.fit(Lying(), numpy.eye(4), 1.0, 1.0))
    finally:
        numpy.asarray = real


def test_a_panic_in_snapdigest_ends_up_in_the_feature_guard():
    """snapdigest.rs (#168): _digest numbers the blocks in the order numpy.argsort, looked up at each call, gives their
    addresses. An argsort that hands back an index past the blocks makes the engine index past their end (a panic).
    The engine functions are called as bl/multires.py's `blend_blocks` and bl/adapters/snapdigest.py's `_digest` call
    them, since those modules import bpy and this test runs without Blender (the Native engine workflow)."""
    import numpy
    from hindsight.core.native import ENGINE
    raw = (b"BLENDER-v402" + b"DATA" + (8).to_bytes(4, "little") + (7).to_bytes(8, "little") + bytes(8) + bytes(8)
           + b"ENDB" + bytes(20))
    blocks = ENGINE.multires_blend_blocks(raw)
    assert len(blocks) == 2, blocks
    real = numpy.argsort
    numpy.argsort = lambda a, *x, **k: numpy.full(len(a), 10 ** 6)
    try:
        _ends_up_in_the_feature_guard("loose", lambda: ENGINE.snapdigest_digest(raw, blocks, (-1, {})))
    finally:
        numpy.argsort = real


def test_a_failure_inside_set_snapshot_reaches_python():
    """PR #144 review of the fix branches: `MeshState.set_snapshot` dropped `set_arrays`' result, so when setting the
    arrays failed it carried on and returned success with the old arrays kept. Here `set_arrays` fails because a second
    thread holds the state (its own `set_arrays` frees old arrays whose `__del__` waits); the failure must reach Python."""
    import threading
    from types import SimpleNamespace
    from hindsight.core import history
    ms = history.MeshState({}, {})
    go_b, in_del, release, b_done = (threading.Event() for _ in range(4))
    waits = []

    class HeldWhileFreed(dict):
        def __del__(self):          # thread B, inside its set_arrays: the state stays borrowed until this returns
            in_del.set()
            waits.append(release.wait(10))

    class FreedAtTheFailure:
        def __del__(self):          # thread A: the failed set_arrays lets go of the new arrays; B finishes meanwhile
            release.set()
            waits.append(b_done.wait(10))

    def items():
        go_b.set()
        waits.append(in_del.wait(10))
        yield ".x|POINT|FLOAT", [FreedAtTheFailure()]

    def b():
        waits.append(go_b.wait(10))
        ms.arrays = {}
        b_done.set()

    ms.arrays = HeldWhileFreed()
    tb = threading.Thread(target=b)
    tb.start()
    try:
        ms.set_snapshot(SimpleNamespace(counts={}, arrays=SimpleNamespace(items=items)))
        got = None
    except RuntimeError as e:
        got = str(e)
    tb.join(30)
    assert waits == [True] * 4, waits
    assert got == "hindsight_native: internal error", got


if __name__ == "__main__":
    if "--reentry" in sys.argv:
        _reentry_child()
        sys.exit(0)
    for t in (test_a_callback_into_the_packer_never_hangs, test_a_panic_in_the_engine_ends_up_in_the_feature_guard,
              test_a_panic_in_globaltl_ends_up_in_the_feature_guard, test_a_panic_in_datarec_ends_up_in_the_feature_guard,
              test_a_panic_in_registry_ends_up_in_the_feature_guard, test_a_panic_in_persist5_ends_up_in_the_feature_guard,
              test_a_panic_in_movie_ends_up_in_the_feature_guard, test_a_panic_in_snapdigest_ends_up_in_the_feature_guard,
              test_a_failure_inside_set_snapshot_reaches_python):
        R.run(t)
    R.finish()
