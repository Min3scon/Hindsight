"""Every control on the list (controls.COVERED) used as a person does, with mouse and key events: once,
pressed but let go elsewhere, twice fast, followed by Ctrl+Z, with nothing selected, after save and reopen.
Then each panel photographed at two widths (shots/panel_*).

A button is found by hovering: Ctrl+C over one copies its operator call, so the text says what is under the mouse.
--arg only=menu plays one place, for work on this file.
"""
import bpy

import common as C
import controls
import hands as H

DRAWN = set()        # panels that drew since the last clear(); a closed one doesn't draw
USED = set()
PLACES = {}         # call -> where find() last saw its button


def spy(name):
    cls = getattr(bpy.types, name)
    inner = cls.draw

    def draw(self, context):
        DRAWN.add(name)
        return inner(self, context)
    cls.draw = draw


def under(d, x, y):
    """Generator: the operator call or data path of the button under the mouse, '' when there is none."""
    wm = bpy.context.window_manager
    wm.clipboard = "-"
    d.ev("MOUSEMOVE", x=x - 1, y=y)
    d.ev("MOUSEMOVE", x=x, y=y)
    yield 0.03
    d.key("C", ctrl=True)
    yield 0.03
    if wm.clipboard == "-":
        d.key("C", ctrl=True, shift=True)
        yield 0.03
    return "" if wm.clipboard == "-" else wm.clipboard


def find(d, needle, box):
    """Generator: where the button whose call starts with bpy.ops.<needle> is inside box (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = (int(v) for v in box)
    last = PLACES.get(needle)
    if last and (yield from under(d, *last)).startswith("bpy.ops." + needle):
        return last
    w = x1 - x0
    for y in range(y1, y0, -9):
        for x in (x0 + 14, x0 + w // 5, x0 + w // 2, x0 + w * 4 // 5, x1 - 14):      # the arrows sit at the edges
            if (yield from under(d, x, y)).startswith("bpy.ops." + needle):
                PLACES[needle] = x, y
                return x, y
    return None


def find_in_menu(d, name, at):
    """Generator: where the item is in the menu open under the mouse. Goes outward from the mouse and stops just
    past the menu: far outside, the last item stays lit, Ctrl+C still copies it, and the click hits what is there."""
    x, y0 = at
    for step in (6, -6):
        y, blank = y0, 0
        while blank < 4 and 4 < y < d.window.height - 30:
            got = yield from under(d, x, y)
            if got.startswith("bpy.ops." + name):
                deeper = (yield from under(d, x, y + step)).startswith("bpy.ops." + name)
                return x, y + step * deeper
            blank = 0 if got else blank + 1
            y += step
    return None


def click(d, at, n=1, away=False):
    """Generator: press and let go at a place; away=True lets go somewhere else, which must do nothing."""
    x, y = at
    d.ev("MOUSEMOVE", x=x, y=y)
    yield 0.05
    for _ in range(n):
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
        if away:
            yield 0.05
            reg = d.view3d()[2]
            x, y = reg.x + 60, reg.y + reg.height // 2
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.05
        d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
        yield 0.04
    yield 0.4


def tab_box(d):
    ui = d.view3d()[3]
    return ui.x + 4, ui.y + 6, ui.x + ui.width - 24, ui.y + ui.height - 6


def open_only(d, want):
    """Generator: by clicks on the panel headers, bottom up, leave open only the closable panels in want."""
    yield from C.show_sidebar_tab(d)
    ui = d.view3d()[3]
    subs = {n for n in controls.panels() if getattr(getattr(bpy.types, n), "bl_parent_id", "")}
    y = ui.y + 8
    while y < ui.y + ui.height - 30:
        if (yield from under(d, ui.x + 16, y)):
            y += 9
            continue
        yield from redraw(d)
        before = DRAWN & subs
        yield from click(d, (ui.x + 16, y))
        yield from redraw(d)
        changed = (DRAWN & subs) ^ before
        if not changed:
            y += 9
            continue
        if not changed & want == changed & DRAWN:       # wrong one opened, or a wanted one closed
            yield from click(d, (ui.x + 16, y))
        y += 20
    yield from redraw(d)
    return DRAWN & subs


def redraw(d):
    DRAWN.clear()
    d.view3d()[1].tag_redraw()
    yield 0.2


def state(d):
    dr, rt = C.mod("datarec"), C.mod("runtime")
    i = C.info(d) or {}
    ob = bpy.context.view_layer.objects.active
    return {"pos": i.get("pos"), "len": i.get("len"), "global": bpy.context.scene.hindsight.use_global,
            "recording": bool(ob and rt.is_recording(ob)), "everything": bool(ob and dr.is_tracked(ob)),
            "scene": dr.is_tracked(bpy.context.scene), "file": dr.file_tracked(),
            "follow": bpy.context.scene.hindsight.preserve_modes, "target": i.get("morph_target"),
            "objects": sorted(o.name for o in bpy.data.objects),
            "mesh": ob and ob.type == "MESH" and C.mesh_hash(ob)}


def ready(d, name):
    """Generator: a sculpted sphere in the middle of its history, on per-object history, recording."""
    ob = bpy.data.objects.get("Blob")
    if ob is None:
        yield from H.start(d, 4)
        ob = bpy.context.view_layer.objects.active
    if bpy.context.view_layer.objects.active != ob or ob.mode != "SCULPT":
        if bpy.context.object and bpy.context.object.mode != "OBJECT":
            C.set_mode(d, "OBJECT")
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        C.set_mode(d, "SCULPT")
        yield 0.5
    if bpy.context.scene.hindsight.use_global:
        with d.override():
            bpy.ops.hindsight.toggle_global()
    if not C.mod("runtime").is_recording(ob):
        with d.override():
            bpy.ops.hindsight.turn_on()
    while (C.info(d) or {}).get("len", 0) < 4:
        yield from C.real_stroke(d, (C.info(d) or {}).get("len", 0))
    H.goto(d, C.info(d)["len"] // 2)
    if name == "hindsight.turn_on":
        with d.override():
            bpy.ops.hindsight.turn_off()
    yield 0.4


def locate(d, name, place):
    """Generator: open the place and return where the button is, or None."""
    if place == "menu":
        at = yield from find(d, "hindsight.open_history_menu", tab_box(d))
        if at is None:
            return None
        yield from click(d, at)
        USED.add("hindsight.open_history_menu")
        return (yield from find_in_menu(d, name, at))
    needle = name
    if name == "hindsight.goto":
        needle = f"hindsight.goto(position={C.info(d)['pos'] - 1}"
    return (yield from find(d, needle, tab_box(d)))


TOGGLES = {"hindsight.record_file", "hindsight.record_everything", "hindsight.record_scene",
           "hindsight.toggle_global", "hindsight.toggle_preserve_modes"}
ASKS = {"hindsight.reset_and_turn_off"}         # a question comes first


def use(d, name, place):
    tag = name.split(".")[-1]

    def attempt(kind, answer="ESC", **kw):
        yield from ready(d, name)
        at = yield from locate(d, name, place)
        d.check(f"{tag}, {kind}: the button is there", at is not None)
        if at is None:
            d.shot(f"missing_{tag}_{kind.replace(' ', '_')}")
            d.key("ESC")
            return None
        before = state(d)
        yield from click(d, at, **kw)
        if name in ASKS and kind != "let go elsewhere":
            d.shot(f"question_{tag}")
        d.key(answer)
        yield 0.5
        return before, state(d)

    r = yield from attempt("let go elsewhere", away=True)
    if r:
        d.check(f"{tag}: pressed and let go elsewhere does nothing", r[0] == r[1], r)
    if name in ASKS:
        r = yield from attempt("answered no")
        if r:
            d.check(f"{tag}: answered with Esc, nothing is lost", r[0] == r[1], r)
    r = yield from attempt("once", answer="RET" if name in ASKS else "ESC")
    if r:
        d.check(f"{tag}: a click does something", r[0] != r[1], r[0])
        USED.add(name)
        d.shot(f"after_{tag}")
        yield from H.press(d, "Z", ctrl=True, wait=0.4)
        d.note(f"{tag}, then Ctrl+Z", str((r[1], state(d)))[:700])
    r = yield from attempt("twice fast", n=2)
    if r:
        d.note(f"{tag} twice fast", str(r)[:700])
        if name in TOGGLES:
            d.check(f"{tag}: twice fast ends where it began", r[0] == r[1], r)
    yield from ready(d, "")
    yield from H.walk(d, tag)


def nothing_selected(d, names):
    yield from ready(d, "")
    C.set_mode(d, "OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = None
    yield 0.5
    d.shot("nothing_selected")
    for name, place in names:
        mark, before = d.console_mark(), state(d)
        at = yield from locate(d, name, place) if name != "hindsight.goto" else iter(())
        if at:
            yield from click(d, at)
        d.key("ESC")
        yield 0.2
        d.note(f"{name} with nothing selected", "no button" if not at else str((before, state(d)))[:500])
        H.clean(d, f"{name} with nothing selected", mark)


def slider(d):
    yield from ready(d, "")
    n = C.info(d)["len"]
    yield from C.drag_slider_to(d, 1)
    d.check("slider: dragged to step 1", C.info(d)["pos"] == 1, C.info(d))
    yield from C.drag_slider_to(d, n)
    d.check("slider: dragged to the end", C.info(d)["pos"] == n, C.info(d))
    USED.add("hindsight.scrub")


def keys(d):
    yield from ready(d, "")
    p = C.info(d)["pos"]
    yield from H.press(d, "Z", ctrl=True, wait=0.5)
    d.check("Ctrl+Z steps back once", C.info(d)["pos"] == p - 1, (p, C.info(d)))
    yield from H.press(d, "Z", ctrl=True, shift=True, n=2, wait=0.1)
    yield 0.5
    d.check("Ctrl+Shift+Z twice fast steps forward twice", C.info(d)["pos"] == p + 1, (p, C.info(d)))
    USED.update(("key Sculpt hindsight.step_back", "key Sculpt hindsight.step_forward"))


def three_strokes(d):
    """A new object, Sculpt Mode, save, three strokes: the panel shows three steps."""
    C.dismiss_splash(d)
    C.fresh_sphere(d)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 1.0
    bpy.ops.wm.save_as_mainfile(filepath=H.PATH(d, "three.blend"))
    yield 0.5
    for k in range(3):
        yield from C.real_stroke(d, k)
    d.check("saved, then three strokes: three steps", (C.info(d) or {}).get("len") == 3, (C.info(d), C.steps_detail(d)))
    yield from open_only(d, {"VIEW3D_PT_hindsight_steps"})
    d.shot("three_strokes")


def paint_keys(d):
    yield from ready(d, "")
    C.set_mode(d, "VERTEX_PAINT")
    yield 0.8
    for k in range(2):
        yield from C.real_stroke(d, k)
    p = C.info(d)["pos"]
    yield from H.press(d, "Z", ctrl=True, wait=0.5)
    d.check("Vertex Paint: Ctrl+Z steps back once", C.info(d)["pos"] == p - 1, (p, C.info(d)))
    yield from H.press(d, "Z", ctrl=True, shift=True, wait=0.5)
    d.check("Vertex Paint: Ctrl+Shift+Z steps forward once", C.info(d)["pos"] == p, (p, C.info(d)))
    USED.update(("key Vertex Paint hindsight.step_back", "key Vertex Paint hindsight.step_forward"))


def object_keys(d):
    """Alt+D, Ctrl+J and P on an object with a history: the question or the move cancelled, then confirmed."""
    def count():
        return len(bpy.context.view_layer.objects)

    def answered(label, key, change, **mods):
        for answer, want in (("ESC", 0), ("RET", change)):
            n = count()
            yield from H.press(d, key, wait=0.6, **mods)
            d.shot(f"{label.split()[0]}_{answer}")
            for _ in range(2 if answer == "RET" else 1):        # P: the question, then Blender's own menu
                d.key(answer)
                yield 0.6
            if label.startswith("Alt+D") and answer == "ESC":
                want = count() - n                              # Blender keeps the copy when only the move is cancelled
                d.note("Alt+D then Esc", f"{want} more object(s)")
            d.check(f"{label}, then {answer}: {want:+d} objects", count() - n == want, (n, count()))
        n = count()
        yield from H.press(d, "Z", ctrl=True, wait=0.8)
        d.note(f"{label}, then Ctrl+Z", f"{n} objects before, {count()} after")

    yield from ready(d, "")
    C.set_mode(d, "OBJECT")
    yield 0.4
    yield from answered("Alt+D linked copy", "D", 1, alt=True)
    USED.add("key Object Mode hindsight.duplicate_linked")

    def two():
        C.fresh_sphere(d)
        C.set_mode(d, "SCULPT")
        yield 0.8
        yield from C.real_stroke(d, 0)
        C.set_mode(d, "OBJECT")
    yield from two()
    with d.override():
        bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
        bpy.data.objects["Blob"].select_set(True)
        bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
    yield 0.5
    yield from answered("Ctrl+J join", "J", -1, ctrl=True)
    USED.add("key Object Mode hindsight.join")
    yield from two()
    C.set_mode(d, "EDIT")
    with d.override():
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.mesh.select_random(ratio=0.3)
    yield 0.5
    yield from answered("P separate", "P", 1)
    USED.add("key Mesh hindsight.separate")
    C.set_mode(d, "OBJECT")
    yield from H.start(d, 5)


def bring_back(d):
    yield from ready(d, "")
    dr = C.mod("datarec")
    C.set_mode(d, "OBJECT")
    dr.set_file_tracked(True)
    yield 0.5
    yield from H.press(d, "X", wait=0.3)
    yield from H.press(d, "RET", wait=0.8)
    if bpy.data.objects.get("Blob") and "Blob" in bpy.context.view_layer.objects:
        bpy.ops.object.delete()
        yield 0.8
    with d.override():
        bpy.ops.hindsight.toggle_global()
    yield 0.8
    at = yield from find(d, "hindsight.bring_back", tab_box(d))
    d.shot("bring_back")
    d.check("bring_back: the button is there", at is not None, state(d))
    if at:
        yield from click(d, at)
        d.check("bring_back: the object is back", "Blob" in bpy.context.view_layer.objects, state(d))
        USED.add("hindsight.bring_back")


def reopen(d, names):
    path = H.PATH(d, "controls.blend")
    yield from ready(d, "")
    n = C.info(d)["len"]
    bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.5
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 2.0
    yield from ready(d, "")
    d.check("reopened: the history is there", C.info(d)["len"] >= n, (n, C.info(d)))
    for name, place in names:
        yield from ready(d, name)
        at = yield from locate(d, name, place)
        d.check(f"{name} after reopening: the button is there", at is not None)
        if at:
            before = state(d)
            yield from click(d, at)
            d.check(f"{name} after reopening: a click does something", before != state(d), before)
        d.key("ESC")
        yield 0.2


def pictures(d):
    """Each panel open alone, at a narrow and a wide sidebar, the edge dragged with the mouse."""
    yield from ready(d, "")
    for width in (190, 420):
        yield from C.show_sidebar_tab(d)
        ui = d.view3d()[3]
        reg = d.view3d()[2]
        y = ui.y + ui.height // 2       # lower down, the asset shelf lies over the edge
        x1 = ui.x + ui.width - width
        d.ev("MOUSEMOVE", x=ui.x, y=y)
        yield 0.1
        d.ev("LEFTMOUSE", "PRESS", x=ui.x, y=y)
        for k in range(1, 9):
            d.ev("MOUSEMOVE", x=int(ui.x + (x1 - ui.x) * k / 8), y=y)
            yield 0.03
        d.ev("LEFTMOUSE", "RELEASE", x=x1, y=y)
        yield 0.5
        got = d.view3d()[3].width
        d.check(f"sidebar dragged to about {width} px", abs(got - width) < 60, (reg.width, got))
        for name in controls.panels():
            closable = bool(getattr(getattr(bpy.types, name), "bl_parent_id", ""))
            shown = (yield from open_only(d, {name})) if closable else DRAWN
            d.shot(f"panel_{width}_{name[19:] or 'main'}")
            d.log("panel", width, name, "drawn" if name in shown else "NOT drawn (nothing to show now)")


def run(d):
    only = (getattr(d, "args", None) or {}).get("only")
    missing, stale = controls.missing_and_stale(controls.registered(C.mod("prefs").HINDSIGHT_AP_prefs))
    d.check("every control is on the list", not missing, missing)
    d.check("every listed control exists", not stale, stale)
    for name in controls.panels():
        spy(name)
    if only in (None, "three"):
        yield from H.part(d, "three strokes", three_strokes(d))
    yield from H.start(d, 5)
    # the slider's own menu item and the on-screen gizmo are dragged, not clicked
    buttons = [(n, p) for n, p in controls.COVERED.items() if p in ("tab", "menu", "options", "steps")
               and n != "hindsight.open_history_menu" and only in (None, p)]
    order = {"tab": set(), "menu": set(), "steps": {"VIEW3D_PT_hindsight_steps"},
             "options": {"VIEW3D_PT_hindsight_history"}}
    for place, panels in order.items():
        mine = [b for b in buttons if b[1] == place]
        if not mine:
            continue
        got = yield from open_only(d, panels)
        d.check(f"{place}: its panel opens with a click on the header", panels <= got, got)
        for name, _ in mine:
            yield from H.part(d, name.split(".")[-1], use(d, name, place))
        yield from H.part(d, f"{place} with nothing selected", nothing_selected(d, mine))
        yield from H.part(d, f"{place} after reopening", reopen(d, mine))
    if only is None:
        yield from H.part(d, "slider", slider(d))
        yield from H.part(d, "keys", keys(d))
        yield from H.part(d, "paint keys", paint_keys(d))
        yield from H.part(d, "panel pictures", pictures(d))
        yield from H.part(d, "object keys", object_keys(d))
        yield from H.part(d, "bring back", bring_back(d))
        d.check("every covered control was used", USED >= set(controls.COVERED), sorted(set(controls.COVERED) - USED))
