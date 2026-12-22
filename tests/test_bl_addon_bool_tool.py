"""#15 (found by the bool_tool add-on of the harness): Bool Tool's "Auto Difference" (object.boolean_auto_difference,
A minus B) must be one step that goes back and forward and survives a save and reopen, like every other operator.
The add-on is fetched with tests/addons/fetch_addons.py (sha256 pinned) into a fresh folder and installed by
Blender's own API; it needs Blender 4.5 or newer (its own minimum), so on 4.2 it can't be installed and the test
says so and does nothing."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy

import tests.harness as H
from tests import addon_harness as AH
from tests.addons import fetch_addons


def test_auto_difference_goes_back_and_forward():
    if bpy.app.version < (4, 5, 0):
        print("bool_tool needs Blender 4.5+; this is %s: not applicable" % bpy.app.version_string)
        return
    zips = fetch_addons.fetch(os.path.join(tempfile.mkdtemp(prefix="hs_fetch_"), "dl"), ["bool_tool"])
    folder = tempfile.mkdtemp(prefix="hs_addon_dir_")
    shutil.copy(zips[0], folder)
    (mod, src), = AH.find_addons(folder)
    res = AH.run_addon(mod, src, sweep=False)
    assert res["status"] == "pass", res["problems"]
    assert res["ops"] == 1 and res["steps"] >= 1, res


if __name__ == "__main__":
    H.run(test_auto_difference_goes_back_and_forward)
    H.finish()
