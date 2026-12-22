import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Every control the add-on registers is on the window harness's list (tests_ui/scenarios/controls.py)."""
import bpy

import hindsight
from hindsight.bl import prefs

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests_ui", "scenarios"))
import controls

hindsight.register()


def t_every_control_is_listed():
    have = controls.registered(prefs.HINDSIGHT_AP_prefs)
    assert len(have) > 60, have
    missing, stale = controls.missing_and_stale(have)
    assert not missing, f"new controls: add them to tests_ui/scenarios/controls.py: {missing}"
    if not any(k.startswith("key ") for k in have):          # no window, no keymaps: s_controls checks those
        stale = [s for s in stale if not s.startswith("key ")]
    assert not stale, f"listed, but the add-on has no such control: {stale}"
    assert not set(controls.COVERED) & set(controls.NOT_YET)


def t_a_new_button_is_noticed():
    class HINDSIGHT_OT_brand_new(bpy.types.Operator):
        bl_idname = "hindsight.brand_new"
        bl_label = "Brand new"

    bpy.utils.register_class(HINDSIGHT_OT_brand_new)
    try:
        missing, _ = controls.missing_and_stale(controls.registered(prefs.HINDSIGHT_AP_prefs))
        assert missing == ["hindsight.brand_new"], missing
    finally:
        bpy.utils.unregister_class(HINDSIGHT_OT_brand_new)


for fn in (t_every_control_is_listed, t_a_new_button_is_noticed):
    R.run(fn)
R.finish()
