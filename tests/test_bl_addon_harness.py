"""#15: the add-on harness (tests/addon_harness.py) itself. It is pointed at a folder holding an add-on
the way a downloaded one would be (the stand-in tests/addons/hs_fake_addon.py, wrapped as a package), so
the folder mode the owner's run uses is proven without fetching anything; and it must report a change
Hindsight did not record as a lost step, not pass it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from tests import addon_harness as AH
from hindsight.bl import datarec

C = bpy.context
DIR = tempfile.mkdtemp(prefix="hs_addon_dir_")
PKG = "hs_downloaded_fake"


def _folder():
    """The stand-in, as a downloaded add-on: a package with bl_info in a folder of add-ons."""
    os.makedirs(os.path.join(DIR, PKG), exist_ok=True)
    with open(os.path.join(DIR, PKG, "__init__.py"), "w") as f:
        f.write('bl_info = {"name": "HS fake", "blender": (4, 2, 0), "category": "Object"}\n'
                "from tests.addons.hs_fake_addon import register, unregister\n")
    return DIR


def _set_strength(v):
    return lambda: setattr(bpy.data.objects["A"].hsfake, "strength", v)


def test_folder_addon_passes():
    found = AH.find_addons(_folder())
    assert [m for m, _ in found] == [PKG], found
    res = AH.run_addon(PKG, found[0][1], max_props=12,
                       ops=[("set strength", _set_strength(0.6)), ("set strength again", _set_strength(0.3))])
    assert res["status"] == "pass", res
    assert res["steps"] >= 3 and res["swept"] >= 5, res               # the two ops, and the sweep of its settings
    assert set(res["phases"]) == {"record", "scrub", "reload", "addon missing", "addon state"}, res
    assert PKG not in bpy.context.preferences.addons                 # the harness switches it off again


def test_lost_step_is_reported():
    real = datarec.finish_operation

    def unrecorded():
        def once(label):                                  # the harness's tick after this op: no step
            datarec.finish_operation = real
        datarec.finish_operation = once
        _set_strength(0.9)()
    res = AH.run_addon(PKG, _folder(), max_props=0, sweep=False,
                       ops=[("set strength", _set_strength(0.6)), ("hidden", unrecorded)])
    assert res["status"] == "fail", res
    assert any("lost step" in p and "hidden" in p for p in res["problems"]), res["problems"]


if __name__ == "__main__":
    H.run(test_folder_addon_passes)
    H.run(test_lost_step_is_reported)
    H.finish()
