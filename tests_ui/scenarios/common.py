"""Helpers shared by the real-UI scenarios (run inside Blender)."""
import hashlib
import importlib
import math
import os
import subprocess

import bpy

PKG = "bl_ext.user_default.hindsight"


def mod(name):
    return importlib.import_module(f"{PKG}.bl.{name}")


def enabled():
    return PKG in bpy.context.preferences.addons


def install_like_user(d, zip_path=None):
    zip_path = zip_path or d.spec["zip"]
    with d.override():
        return bpy.ops.extensions.package_install_files(filepath=zip_path, repo="user_default",
                                                        enable_on_install=True)


def dismiss_splash(d):
    d.key("ESC")


def fresh_sphere(d, name="Blob", segments=96, rings=48, radius=1.2):
    """Replace the default scene's objects with one smooth sphere, active and selected."""
    with d.override():
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for ob in list(bpy.data.objects):
            if ob.type == "MESH":
                bpy.data.objects.remove(ob)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings, radius=radius)
        ob = bpy.context.active_object
        ob.name = name
        bpy.ops.object.shade_smooth()
    return ob


PLAIN = """
import bpy, sys
path, name, segments, rings = sys.argv[-4:]
assert not [a for a in bpy.context.preferences.addons.keys() if "hindsight" in a.lower()]
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    bpy.data.objects.remove(ob)
bpy.ops.mesh.primitive_uv_sphere_add(segments=int(segments), ring_count=int(rings), radius=1.2)
bpy.context.active_object.name = name
bpy.ops.object.shade_smooth()
bpy.ops.wm.save_as_mainfile(filepath=path)
"""


def open_plain_sphere(d, name="Blob", segments=96, rings=48):
    """fresh_sphere in a file with no step: made and saved by the same Blender without the add-on, then opened here.
    Made here, the sphere is step 1: a save records it (#591), and "Clear all histories" leaves it (#315)."""
    path = os.path.join(d.out, "scene.blend")
    subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", PLAIN,
                    "--", path, name, str(segments), str(rings)], check=True, timeout=120)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)


def frame_view(d):
    with d.override():
        bpy.ops.view3d.view_selected()


def set_mode(d, mode):
    with d.override():
        bpy.ops.object.mode_set(mode=mode)


def stroke_pts(reg, k=0, n=26, span=0.22):
    """A gently curved stroke across the middle of the viewport (region coords)."""
    cx, cy = reg.width * 0.5, reg.height * 0.5
    w = reg.width * span
    off = (k % 5 - 2) * reg.height * 0.05
    return [(cx - w + 2 * w * i / (n - 1), cy + off + math.sin(i / (n - 1) * math.pi) * 18)
            for i in range(n)]


def warm_up(d):
    """Generator: hover the viewport first. The first simulated press of a fresh window can be
    eaten by the window itself (focus), which would make the first stroke miss."""
    win, area, reg, ui, space = d.view3d()
    for k in range(4):
        d.ev("MOUSEMOVE", x=reg.x + reg.width // 2 + k * 5, y=reg.y + reg.height // 2)
        yield 0.05
    yield 0.2


def real_stroke(d, k=0):
    """Generator: one stroke with simulated mouse input, then wait for the recorder to commit."""
    win, area, reg, ui, space = d.view3d()
    if not getattr(d, "_warmed", False):
        d._warmed = True
        yield from warm_up(d)
    yield from d.drag(reg, stroke_pts(reg, k), step_wait=0.015)
    yield 0.45


def info(d):
    with d.override():
        return mod("runtime").scrub_info(bpy.context)


def slider_layout(d):
    win, area, reg, ui, space = d.view3d()
    sc = mod("scrubber")
    with d.override():
        return sc._layout_for(bpy.context, reg)


def drag_slider_to(d, pos):
    """Generator: drag the on-screen slider handle to history position `pos`."""
    win, area, reg, ui, space = d.view3d()
    sc = mod("scrubber")
    i = info(d)
    lay = slider_layout(d)
    x0 = sc.x_from_pos(i["pos"], lay, i["len"])
    x1 = sc.x_from_pos(pos, lay, i["len"])
    y = (lay["bar"][1] + lay["bar"][3]) / 2
    pts = [(x0 + (x1 - x0) * t / 10, y) for t in range(11)]
    yield from d.drag(reg, pts, step_wait=0.03)
    yield 0.3


def show_sidebar_tab(d, name="Undo History"):
    """Generator: open the sidebar and click down its tab strip until the tab is active."""
    win, area, reg, ui, space = d.view3d()
    space.show_region_ui = True
    yield 0.4
    win, area, reg, ui, space = d.view3d()
    if ui.active_panel_category == name:
        return
    x = ui.x + ui.width - 10
    top = ui.y + ui.height - 8
    for k in range(0, 60):
        y = top - k * 10
        if y < ui.y + 8:
            break
        d.ev("MOUSEMOVE", x=x, y=y)
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
        d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
        yield 0.06
        if ui.active_panel_category == name:
            d.ev("MOUSEMOVE", x=ui.x + 20, y=ui.y + 20)
            return
    d.log("could not switch the sidebar to", name, "now", ui.active_panel_category)


_DIGITS = ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE")


def type_text(d, text):
    for ch in text:
        key = {" ": "SPACE", "-": "MINUS", ".": "PERIOD"}.get(ch, ch.upper())
        if ch.isdigit():
            key = _DIGITS[int(ch)]
        d.ev(key, "PRESS", unicode=ch)
        d.ev(key, "RELEASE")


def keymap_hits(idname):
    kc = bpy.context.window_manager.keyconfigs.addon
    return [(km.name, kmi.type, kmi.ctrl, kmi.shift) for km in kc.keymaps for kmi in km.keymap_items
            if kmi.idname == idname]


def dyntopo_state(d):
    """The mesh as Dyntopo has it (written back first)."""
    with d.override():
        ob = bpy.context.active_object
        if ob.mode == "SCULPT" and ob.use_dynamic_topology_sculpting:
            bpy.ops.ed.flush_edits()
        me = ob.data
        co = [0.0] * (3 * len(me.vertices))
        me.vertices.foreach_get("co", co)
        cv = [0] * len(me.loops)
        me.loops.foreach_get("vertex_index", cv)
        h = hashlib.sha1(repr(([round(x, 5) for x in co], cv)).encode()).hexdigest()[:12]
        return (len(me.vertices), len(me.polygons), h)


def mesh_hash(ob):
    snap = mod("meshio").read_snapshot(ob.data, sculpt_only=False)
    h = hashlib.blake2b(digest_size=16)
    for k in sorted(snap.arrays):
        h.update(k.encode())
        h.update(snap.arrays[k].tobytes())
    return h.hexdigest()


def step_detail(st):
    """A step (or its packed bytes) as (label, mesh channels, [(adapter, target, {path: (old, new)})]): what a
    failed check prints, so a CI log says which step came and why."""
    try:
        if not hasattr(st, "records"):
            st = importlib.import_module(f"{PKG}.core.step").step_from_bytes(st)
        recs = [(r.adapter, r.target, {p: (repr(o)[:40], repr(n)[:40]) for p, (o, n) in sorted(r.changes.items())[:6]})
                for r in st.records[:6]]
        return st.label, [c.key for c in st.deltas][:6], recs
    except Exception as e:      # only a check's detail: never the reason a check fails
        return repr(e)


def steps_detail(d, ob=None):
    """The steps of the object's history (the active object's by default), each as step_detail gives it."""
    try:
        with d.override():
            h = mod("runtime").history_of(ob or bpy.context.active_object)
        return None if h is None else [step_detail(e.step if e.step is not None else e.blob) for e in h.entries]
    except Exception as e:
        return repr(e)
