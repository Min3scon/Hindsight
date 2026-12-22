import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests.test_bl_outside_backup import test_moved_outside_with_the_cursor_back_keeps_every_step

if __name__ == "__main__":
    H.run(test_moved_outside_with_the_cursor_back_keeps_every_step)
    H.finish()
