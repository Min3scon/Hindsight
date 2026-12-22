"""The memory limit never drops history; it only warns (decision 3, #283).

Before, a stroke past the limit dropped the oldest steps (and every stroke rescanned every step
when nothing could go). Now every step stays, the warning shows, and a stroke past the limit only
looks at its own history. The warning says how things are now: it shows as soon as the history is past
the limit (a file opened, the limit lowered) and goes as soon as it isn't.
Run: <bpy python> tests/test_bl_runtime_caps.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy  # noqa: E402
import tests.harness as H  # noqa: E402
from hindsight.bl import runtime  # noqa: E402
from hindsight.core.types import SETTINGS, Entry  # noqa: E402

C = bpy.context


class _count_reads:
    """Count Entry.nbytes calls on the given entries."""
    def __init__(self, entries):
        self.ids = {id(e) for e in entries}
        self.n = 0

    def __enter__(self):
        self.real = Entry.nbytes
        me = self

        def nbytes(e):
            if id(e) in me.ids:
                me.n += 1
            return me.real(e)
        Entry.nbytes = nbytes
        return self

    def __exit__(self, *a):
        Entry.nbytes = self.real


def _over_the_limit_scene():
    H.fresh()
    SETTINGS.memory_limit_mb = 4096
    a = H.make_mesh(30000, name="A")
    H.enter(a, "SCULPT")
    for i in range(12):
        H.fake_stroke(a, i + 1, n=20000)
        assert runtime.commit(a) is not None
    ha = runtime.history_of(a)
    H.enter(a, "OBJECT")
    b = H.make_mesh(3000, name="B", location=(4, 0, 0))
    H.enter(b, "SCULPT")
    from hindsight.core import store
    assert store.total_bytes(runtime.reg().all()) > (2 << 20)
    SETTINGS.memory_limit_mb = 1
    return a, ha, b


def _rows(ob):
    return [t for _, t in runtime.warnings_for(C, ob) if "Memory limit passed" in t]


def test_past_the_memory_limit_nothing_is_dropped_and_the_warning_shows():
    a, ha, b = _over_the_limit_scene()
    try:
        SETTINGS.memory_limit_mb = 4096
        assert not _rows(b)
        SETTINGS.memory_limit_mb = 1
        assert _rows(b), "the limit was lowered below the history's size"
        for i in range(6):
            H.fake_stroke(b, 100 + i)
            runtime.commit(b)
        assert len(runtime.history_of(b).entries) == 6, "B's steps are kept"
        assert len(ha.entries) == 12 and ha.cursor == 12, "A's steps are kept"
        assert _rows(b)
    finally:
        SETTINGS.memory_limit_mb = 4096


def test_stroke_past_the_limit_reads_only_its_history():
    a, ha, b = _over_the_limit_scene()
    try:
        H.fake_stroke(b, 99)
        runtime.commit(b)                            # the first pass finds out it is over
        for i in range(6):
            H.fake_stroke(b, 100 + i)
            with _count_reads(ha.entries) as c:
                runtime.commit(b)
                assert _rows(b)                      # the panel is drawn after every stroke
            assert c.n == 0, f"stroke {i}: A's {len(ha.entries)} steps were read {c.n} times"
    finally:
        SETTINGS.memory_limit_mb = 4096


def test_the_warning_goes_when_the_limit_is_raised():
    a, ha, b = _over_the_limit_scene()
    try:
        H.fake_stroke(b, 99)
        runtime.commit(b)
        assert _rows(b)
        SETTINGS.memory_limit_mb = 4096
        assert not _rows(b), f"the limit is 4096 MB now, and the panel says: {_rows(b)[0]}"
    finally:
        SETTINGS.memory_limit_mb = 4096


def test_the_warning_goes_when_earlier_steps_are_deleted():
    a, ha, b = _over_the_limit_scene()
    try:
        H.fake_stroke(b, 99)
        runtime.commit(b)
        assert _rows(b)
        assert runtime.delete_past(C, a) == 12
        assert not _rows(b), "one small step is left, and the panel says the limit is passed"
    finally:
        SETTINGS.memory_limit_mb = 4096


def test_a_file_past_the_limit_warns_when_it_is_opened():
    a, ha, b = _over_the_limit_scene()
    said = []
    real, runtime.flash_status = runtime.flash_status, lambda text, seconds=0: said.append(text)
    try:
        H.enter(b, "OBJECT")
        path = os.path.join(tempfile.mkdtemp(prefix="hs_caps_"), "big.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        said.clear()
        bpy.ops.wm.open_mainfile(filepath=path)
        a = bpy.data.objects["A"]
        assert len(runtime.history_of(a).entries) == 12, "every step came back"
        assert _rows(a), "no warning in the panel"
        assert len(said) == 1 and "Memory limit passed" in said[0], f"the status bar said {said}"
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 50)
        assert runtime.commit(a) is not None
        assert _rows(a) and len(said) == 1, "said once, not at every stroke"
    finally:
        runtime.flash_status = real
        SETTINGS.memory_limit_mb = 4096


for f in [test_past_the_memory_limit_nothing_is_dropped_and_the_warning_shows,
          test_stroke_past_the_limit_reads_only_its_history,
          test_the_warning_goes_when_the_limit_is_raised,
          test_the_warning_goes_when_earlier_steps_are_deleted,
          test_a_file_past_the_limit_warns_when_it_is_opened]:
    H.run(f)
H.finish()
