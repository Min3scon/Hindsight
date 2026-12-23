"""The number of steps changes while Blender still holds the slider: in the header's open popover, under the mouse,
in the middle of a drag, in the middle of typing a number. Any of them could end Blender (access violation in
bpy_prop_int_get_fn). Run it with MALLOC_PERTURB_=165 MALLOC_CONF=junk:true: freed memory is then overwritten at
once, which makes a crash likelier, not certain: tests/test_bl_slider_range.py is the one that fails every time."""
import bpy

import common as C

ROUNDS = 12


def _flip():
    """This object's steps, or everybody's: another number. The timer that follows it gets its turn right away."""
    sh = bpy.context.scene.hindsight
    sh.use_global = not sh.use_global
    C.mod("slider_prop").sync()


def _under_mouse(d):
    """Name of our property under the mouse in the sidebar, or None."""
    try:
        with d.override(region_type="UI"):
            path = bpy.context.property[1]
        return path if path.startswith("hindsight_step") else None
    except Exception:
        return None


def _over(d, at):
    for dx in (4, 0):       # a button takes a press or a key only after the mouse has come over it
        d.ev("MOUSEMOVE", x=at[0] + dx, y=at[1])
        yield 0.1


def _find(d):
    ui = d.view3d()[3]
    x, y = ui.x + ui.width // 2 - 20, ui.y + ui.height - 30
    while y > ui.y + 8:
        yield from _over(d, (x, y))
        if _under_mouse(d):
            return x, y
        y -= 9
    return None


def _range_is_right(d, at, when):
    yield 0.3
    yield from _over(d, at)
    name, n = _under_mouse(d), C.mod("slider_prop").length()
    top = bpy.types.WindowManager.bl_rna.properties[name].hard_max if name else None
    d.check(f"{when}: Blender is still there and the slider ends at the last step", n > 0 and top == n, (name, top, n))


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    for k in range(2):
        yield from C.real_stroke(d, k)
    C.set_mode(d, "OBJECT")
    with d.override():
        bpy.ops.object.duplicate_move_linked()
        bpy.ops.object.make_single_user(object=True, obdata=True)
    C.set_mode(d, "SCULPT")
    yield 0.6
    for k in range(3):
        yield from C.real_stroke(d, k)
    slider = C.mod("slider_prop")
    seen = set()
    for _k in range(2):
        seen.add(slider.length())
        _flip()
    d.check("this object and all objects have different numbers of steps", len(seen) == 2, seen)

    win = d.window
    x, y = win.width // 3, win.height // 2
    for k in range(ROUNDS):
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        with d.override():
            bpy.ops.wm.call_panel(name="VIEW3D_PT_hindsight_popover", keep_open=True)
        yield 0.3
        for turn in range(4):
            _flip()
            for dy in (0, -25, -50, -75, -100, -50, 0):     # each button the mouse comes to draws the popover again
                d.ev("MOUSEMOVE", x=x + turn, y=y + dy)
                yield 0.04
            if k == 0:
                d.shot(f"popover_{turn}")
        d.key("ESC")
        yield 0.2
    d.check("popover: Blender is still there", True)

    yield from C.show_sidebar_tab(d, "Undo History")
    yield 0.5
    at = yield from _find(d)
    d.check("the slider in the sidebar is found", at is not None, at)
    if at is None:
        return
    for k in range(ROUNDS):
        _flip()
        for dx in (1, 2, 3, 0):
            d.ev("MOUSEMOVE", x=at[0] + dx, y=at[1])
            yield 0.03
    yield from _range_is_right(d, at, "mouse over it")
    d.shot("hover")
    for k in range(ROUNDS):
        yield from _over(d, at)
        d.ev("LEFTMOUSE", "PRESS", x=at[0], y=at[1])
        yield 0.05
        for i in range(1, 9):
            d.ev("MOUSEMOVE", x=at[0] + (i * 8 if k % 2 else -i * 8), y=at[1])
            if i in (3, 6):
                _flip()
            yield 0.04
        d.ev("LEFTMOUSE", "RELEASE")
        yield 0.2
    yield from _range_is_right(d, at, "in the middle of a drag")
    d.shot("drag")
    for k in range(ROUNDS):
        yield from _over(d, at)
        d.key("RET")
        yield 0.1
        d.ev("ONE", "PRESS", unicode="1")
        d.ev("ONE", "RELEASE")
        _flip()
        yield 0.15
        if k % 2:                   # half the time the mouse moves before Enter
            d.ev("MOUSEMOVE", x=at[0] + 3, y=at[1])
            yield 0.1
        d.key("RET")
        yield 0.2
        d.key("ESC")
        yield 0.1
    yield from _range_is_right(d, at, "in the middle of typing")
    d.shot("typing")
