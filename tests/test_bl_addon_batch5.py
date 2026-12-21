"""#15 batch 5: the next add-ons of the #12 list (ranks 25-30): EdgeFlow, Align Tools, Curve Tools, Magic UV, Screencast Keys,
3D Viewport Pie Menus. Each is fetched (pinned hash), enabled and run by the harness; EdgeFlow and Align Tools have operator
scenarios (ops > 0). Magic UV has a Scene property whose getter reads the UV Editor's cursor and raises with no editor open
(headless): that read is not document state, so the harness leaves it out and the rest of Magic UV's data is compared.
Pie Menus is left out of the run on purpose: it does not register again after being switched off and on in one session (its
register() skips when its own flag says done and falls back to a timer), which the add-on-missing phase needs; the
add-on's, not Hindsight's (research/COMMON_ADDONS.md). Blender 4.2 cannot run those that need a newer Blender."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile


import tests.harness as H
from tests import addon_harness as AH
from tests.addons import fetch_addons


def _run(addon_id, **kw):
    zips = fetch_addons.fetch(os.path.join(tempfile.mkdtemp(prefix="hs_fetch_"), "dl"), [addon_id])
    folder = tempfile.mkdtemp(prefix="hs_addon_dir_")
    shutil.copy(zips[0], folder)
    (mod, src), = AH.find_addons(folder)
    return AH.run_addon(mod, src, **kw)


def test_magic_uv_cursor_read_is_not_state():
    assert AH._not_state("scenes", "muv_align_uv_cursor_cursor_loc")
    assert not AH._not_state("scenes", "muv_align_uv_cursor_enabled")      # its other settings stay compared
    assert not AH._not_state("objects", "muv_align_uv_cursor_cursor_loc")  # only on scenes


def test_magic_uv_runs_headless():
    res = _run("magic_uv", sweep=False, ops=[])
    assert res["status"] == "pass", res["problems"]


def test_edgeflow_operators_go_back_and_forward():
    res = _run("EdgeFlow", sweep=False)
    assert res["status"] == "pass", res["problems"]
    assert res["ops"] >= 4 and res["steps"] >= 3, res


def test_align_tools_goes_back_and_forward():
    res = _run("align_tools", sweep=False)
    assert res["status"] == "pass", res["problems"]
    assert res["ops"] >= 2 and res["steps"] >= 1, res


def test_curve_tools_passes():
    res = _run("curve_tools")
    assert res["status"] == "pass", res["problems"]
    assert res["ops"] > 0, res


if __name__ == "__main__":
    H.run(test_magic_uv_cursor_read_is_not_state)
    H.run(test_magic_uv_runs_headless)
    H.run(test_edgeflow_operators_go_back_and_forward)
    H.run(test_align_tools_goes_back_and_forward)
    H.run(test_curve_tools_passes)
    H.finish()
