"""The slider in the sidebar and in the header's popover: its range follows the number of steps, and a property
an open popover may still show is never replaced (Blender keeps its address and crashed on the next redraw)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import runtime, slider_prop, ui_panel

WM = bpy.types.WindowManager
STATE = {"pos": 0, "len": 0, "locked": False, "global": False}


class Layout:
    """Stands in for Blender's layout: any call gives a layout back, and the slider's property is written down."""
    shown = []

    def __getattr__(self, _name):
        return lambda *a, **kw: self

    def prop(self, data, name, **kw):
        if kw.get("slider"):
            Layout.shown.append(name)


def drawn(n, pos=0):
    """The name and definition of the property the panel shows with n steps."""
    STATE.update(len=n, pos=pos)
    slider_prop.sync()
    ui_panel._draw_slider(Layout(), bpy.context, STATE)
    name = Layout.shown[-1]
    return name, WM.bl_rna.properties[name]


def ours():
    return [p for p in WM.bl_rna.properties.keys() if p.startswith("hindsight")]


def test_a_shown_property_is_never_replaced():
    held = {}
    for n in (0, 1, 2, 3, 2, 40, 0, 3, 700, 2, 5000, 40):
        name, p = drawn(n)
        assert p.hard_min == 0 and p.soft_min == 0 and p.hard_max == p.soft_max, (n, p.hard_max, p.soft_max)
        if n <= 255:
            assert p.hard_max == max(1, n), (n, p.hard_max)
        held.setdefault(name, (p.as_pointer(), p.hard_max))
        for old, was in held.items():
            q = WM.bl_rna.properties[old]
            assert (q.as_pointer(), q.hard_max) == was, f"{old} was replaced when the history got {n} steps"
    print("PASS test_a_shown_property_is_never_replaced")


def test_five_thousand_steps_make_few_properties():
    for n in range(5001):
        _name, p = drawn(n)
        assert max(1, n) <= p.hard_max <= max(1, n * 1.01), (n, p.hard_max)
    assert len(ours()) < 1000, len(ours())
    print("PASS test_five_thousand_steps_make_few_properties", len(ours()))


def test_it_reads_and_sets_the_position():
    wm, went = bpy.context.window_manager, []
    old, runtime.goto = runtime.goto, lambda _c, pos, **_kw: went.append(pos)
    try:
        for n, pos in ((3, 2), (5000, 4999)):
            name, _p = drawn(n, pos)
            assert getattr(wm, name) == wm.hindsight_step == pos, (getattr(wm, name), wm.hindsight_step)
            setattr(wm, name, 1)
            setattr(wm, name, 10 ** 6)          # past the end: the last step
            setattr(wm, name, pos)              # already there: nothing to do
            wm.hindsight_step = n
            assert went == [1, n, n], went
            went.clear()
        name3, _p = drawn(3)
        drawn(2)
        setattr(wm, name3, 3)                   # a popover opened with 3 steps, used now that there are 2
        assert went == [2], went
    finally:
        runtime.goto = old
    print("PASS test_it_reads_and_sets_the_position")


def test_nothing_stays_after_turning_off():
    drawn(7)
    slider_prop.unregister()
    assert ours() == [], ours()
    slider_prop.register()
    assert drawn(7)[1].hard_max == 7
    print("PASS test_nothing_stays_after_turning_off")


if __name__ == "__main__":
    H.fresh()
    slider_prop._info = lambda: STATE
    H.run(test_a_shown_property_is_never_replaced)
    H.run(test_five_thousand_steps_make_few_properties)
    H.run(test_it_reads_and_sets_the_position)
    H.run(test_nothing_stays_after_turning_off)
    H.finish()
