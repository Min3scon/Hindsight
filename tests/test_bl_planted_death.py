"""Throwaway: the second test kills its own Blender."""
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner as R  # noqa: E402


def test_lives():
    pass


def test_dies():
    os.kill(os.getpid(), signal.SIGSEGV)


R.run(test_lives)
R.run(test_dies)
R.finish()
