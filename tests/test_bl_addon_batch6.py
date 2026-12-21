"""#15 batch 6: ranks 31-42 of the #12 list that run headless: Autodesk 3DS, Tri-lighting,
Sun Position, Bsurfaces. Each is fetched (pinned hash) and run by the harness; 3DS and Tri-lighting have operator
scenarios (ops > 0 and a step each). Sun Position's Scene group has `coordinates`, a string whose getter formats latitude and
longitude (or returns the parse error of the last text set): a read, not file state, so the harness leaves it out of the group
and the real settings beside it (latitude, longitude) stay compared. Add Camera Rigs (a bone parent) and Camera Shakify (drivers that go invalid with the add-on off) have scenarios; both found Hindsight bugs, now fixed."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy

import tests.harness as H
from tests import addon_harness as AH
from tests.addons import fetch_addons


def _run(addon_id, **kw):
    zips = fetch_addons.fetch(os.path.join(tempfile.mkdtemp(prefix="hs_fetch_"), "dl"), [addon_id])
    folder = tempfile.mkdtemp(prefix="hs_addon_dir_")
    shutil.copy(zips[0], folder)
    (mod, src), = AH.find_addons(folder)
    return AH.run_addon(mod, src, **kw)


def _scenario(addon_id, min_ops, min_steps, min_version=(4, 2, 0)):
    if bpy.app.version < min_version:
        print("%s needs Blender %s+; this is %s: not applicable" % (addon_id, min_version, bpy.app.version_string))
        return
    res = _run(addon_id, sweep=False)
    assert res["status"] == "pass", res["problems"]
    assert res["ops"] >= min_ops and res["steps"] >= min_steps, res
    assert not [n for n in res["notes"] if n.startswith("op failed")], res["notes"]


def test_sun_position_coordinates_read_is_not_state():
    assert AH._drop_group_not_state("sun_pos_properties", {"coordinates": "x", "latitude": 1.0}) == {"latitude": 1.0}
    assert AH._drop_group_not_state("other", {"coordinates": "x"}) == {"coordinates": "x"}   # only Sun Position's group


def test_sun_position_sweep_passes():
    res = _run("sun_position")
    assert res["status"] == "pass", res["problems"]
    assert res["swept"] > 0, res


def test_3ds_export_and_import():
    _scenario("autodesk_3ds_format", 2, 1)


def test_tri_lighting():
    _scenario("tri_lighting", 1, 1)


def test_add_camera_rigs():
    _scenario("add_camera_rigs", 1, 1)


def test_camera_shakify():
    _scenario("camera_shakify", 1, 1, min_version=(4, 4, 0))


def test_bsurfaces_passes():
    if bpy.app.version < (4, 3, 0):
        print("bsurfaces needs Blender 4.3+; this is %s: not applicable" % bpy.app.version_string)
        return
    res = _run("bsurfaces_gpl_edition")
    assert res["status"] == "pass", res["problems"]


if __name__ == "__main__":
    H.run(test_sun_position_coordinates_read_is_not_state)
    H.run(test_sun_position_sweep_passes)
    H.run(test_3ds_export_and_import)
    H.run(test_tri_lighting)
    H.run(test_add_camera_rigs)
    H.run(test_camera_shakify)
    H.run(test_bsurfaces_passes)
    H.finish()
