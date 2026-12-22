"""Throwaway check of PR 344: what a user sees after another build changed the file. Real window."""
import importlib, os, subprocess
import bpy
from . import common as c
B2 = r"""
import sys, bpy
src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.context.preferences.filepaths.save_version = 1
bpy.ops.wm.open_mainfile(filepath=src)
for o in bpy.data.objects:
    if o.type == "MESH":
        for v in list(o.data.vertices)[:40]: v.co.z += 0.3
bpy.ops.wm.save_as_mainfile(filepath=dst)
"""


def run(d):
    yield 1.0
    c.dismiss_splash(d)
    yield 0.5
    c.fresh_sphere(d)
    yield 0.5
    c.set_mode(d, "SCULPT")
    yield 0.5
    for k in range(3):
        yield from c.real_stroke(d, k)
    pkg = "bl_ext.user_default.hindsight"
    rt = importlib.import_module(pkg + ".bl.runtime"); sc = importlib.import_module(pkg + ".bl.selfcheck")
    said = []; real = sc.flash_status
    def flash(text, seconds=12.0):
        said.append(text); real(text, seconds)
    sc.flash_status = flash
    script = os.path.join(d.out, "other.py"); open(script, "w").write(B2)
    p1 = os.path.join(d.out, "one.blend"); p2 = os.path.join(d.out, "other.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=p1)
    yield 0.5
    for tag, dst in (("saveas", p2), ("over", p1)):
        r = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python", script, "--", p1, dst], capture_output=True, text=True)
        said.clear()
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=dst)
        yield 2.5
        h = next(iter(rt.reg().histories.values()), None)
        d.note(tag, {"rc": r.returncode, "notes": [list(n) for n in rt.load_notes], "status": list(said), "steps": h and len(h.entries), "reach": h and list(h.reach()),
                     "sidebar": [a.spaces.active.show_region_ui for a in bpy.context.window_manager.windows[0].screen.areas if a.type == "VIEW_3D"]})
        d.check(tag + ": steps are there", h is not None and len(h.entries) == 4, h and len(h.entries))
        d.check(tag + ": the status bar says it", bool(said), said)
        d.shot(tag + "_1_opened")
        said.clear()
        with d.override():
            for _ in range(6):
                try: bpy.ops.hindsight.step_back("INVOKE_DEFAULT")
                except Exception as e: said.append("step_back: " + str(e)[:120])
        yield 1.0
        d.note(tag + " after six steps back", {"cursor": h and h.cursor, "status": list(said)})
        d.shot(tag + "_2_back")
        with d.override():
            c.show_sidebar_tab(d)
        yield 1.0
        d.shot(tag + "_3_tab")
        with d.override():
            bpy.ops.ed.undo(); bpy.ops.ed.undo()
        yield 1.0
        h = next(iter(rt.reg().histories.values()), None)
        d.check(tag + ": Blender's undo keeps the steps", h is not None and len(h.entries) >= 4, h and (len(h.entries), h.cursor))
