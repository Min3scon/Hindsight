"""The fluid settings of test_bl_every_setting.py, in a Blender of their own (after all other modifiers the bpy module of 5.3 ended itself)."""
import os
import runpy

os.environ["RT_GROUPS"] = "fluid"
runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_bl_every_setting.py"), run_name="__main__")
