import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests.test_bl_no_silent_drop import test_a_refused_jump_in_movie_mode_says_so_and_shows_its_step

if __name__ == "__main__":
    H.run(test_a_refused_jump_in_movie_mode_says_so_and_shows_its_step)
    H.finish()
