"""#15 (found by the MeasureIt add-on of the harness): MeasureIt's "add segment" (measureit.addsegment) adds an item
to the object's own property group (Object.MeasureGenerator, measureit_num 0 -> 1). Going back and forward to the step
must show measureit_num 1 again and so must a save and reopen; today the group reads measureit_num 0 (see the issue).
A FAILING test until that is fixed. MeasureIt needs Blender 5.0 or newer (its own minimum): on 4.2 nothing to do."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy

import tests.harness as H
from tests import addon_harness as AH
from tests.addons import fetch_addons


def test_add_segment_goes_back_and_forward():
    if bpy.app.version < (5, 0, 0):
        print("measureit needs Blender 5.0+; this is %s: not applicable" % bpy.app.version_string)
        return
    zips = fetch_addons.fetch(os.path.join(tempfile.mkdtemp(prefix="hs_fetch_"), "dl"), ["measureit"])
    folder = tempfile.mkdtemp(prefix="hs_addon_dir_")
    shutil.copy(zips[0], folder)
    (mod, src), = AH.find_addons(folder)
    res = AH.run_addon(mod, src, sweep=False)
    assert res["status"] == "pass", res["problems"]
    assert res["ops"] == 1 and res["steps"] >= 1, res


if __name__ == "__main__":
    H.run(test_add_segment_goes_back_and_forward)
    H.finish()
