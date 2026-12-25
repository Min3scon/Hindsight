import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as RN
"""#500: runtime._goto_history knows a step that doesn't fit the mesh by the engine's words "out of range". If the engine
says it in other words, the user is told nothing: this fails first."""
import numpy as np

from hindsight.core import delta as D  # noqa: E402


def test_a_step_of_more_points_is_out_of_range():
    old = np.zeros((66, 3), np.float32)
    new = old.copy()
    new[65] = 1
    d = D.diff("position|POINT|FLOAT_VECTOR", old, new)
    for forward in (True, False):
        few = np.zeros((42, 3), np.float32)
        try:
            D.apply(few, d, forward)
        except ValueError as e:
            assert "out of range" in str(e), f"runtime._goto_history looks for 'out of range', the engine says: {e}"
        else:
            raise AssertionError("a step of 66 points went onto 42")
        assert not few.any(), "written in part"


if __name__ == "__main__":
    RN.run(test_a_step_of_more_points_is_out_of_range)
    RN.finish()
