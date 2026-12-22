import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#19: the add-on's timer hands freed heap memory back to the system between strokes, at most once a second.

Recording 100,000 strokes on a 1M-vertex mesh held 5.6 GB of RSS for 0.7 GB of history: glibc keeps the freed
reads and raw steps (packed since) in its arenas. malloc_trim(0) gives them back without touching the history."""
import sys as _sys

import tests.harness as H
from hindsight.bl import runtime


def test_idle_tick_trims_the_heap_at_most_once_a_second():
    calls = []
    saved = list(runtime._TRIM)
    try:
        runtime._TRIM[0] = lambda pad: calls.append(pad) or 1
        runtime._TRIM[1] = -1e9
        runtime._maybe_pack()
        assert calls == [0], calls
        runtime._maybe_pack()
        assert calls == [0], "trimmed again within a second"
        runtime._TRIM[1] -= runtime.TRIM_EVERY_S
        runtime._maybe_pack()
        assert calls == [0, 0], calls
    finally:
        runtime._TRIM[:] = saved


def test_trim_is_found_on_linux_and_skipped_elsewhere():
    f = runtime._trim_fn()
    if _sys.platform.startswith("linux"):
        assert callable(f), f
        assert f(0) in (0, 1)
    else:
        assert f is False, f


if __name__ == "__main__":
    for t in (test_idle_tick_trims_the_heap_at_most_once_a_second, test_trim_is_found_on_linux_and_skipped_elsewhere):
        H.run(t)
    H.finish()
