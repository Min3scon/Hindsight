"""A normal quit without saving is no crash (#496).

phase=make: s_crash's strokes and save, but Blender is quit through its own operator with unsaved strokes (what
"Don't Save" does). phase=check: opened again, the file stands as it was saved, the unsaved steps are ahead and
nothing says that Blender closed unexpectedly; the same after File > New and after opening the file over itself.

args: phase=make|check  dir=<folder for the file and the expected states>
"""
import json
import os

import bpy

import common as C
import s_crash
from s_crash_more import _ahead


def check(d, folder):
    exp = json.load(open(os.path.join(folder, "expected.json"), encoding="utf-8"))
    yield 1.0
    C.dismiss_splash(d)
    for how in ("a normal quit", "File > New", "opening it over itself"):
        s_crash._set_recovery("INTERRUPTED")
        if how == "File > New":
            with d.override():
                bpy.ops.wm.read_homefile(use_empty=False)
            yield 1.0
            s_crash._set_recovery("INTERRUPTED")
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=exp["file"])
        yield 1.5
        with d.override():
            bpy.context.view_layer.objects.active = bpy.data.objects.get("Blob") or bpy.context.active_object
        i, said = C.info(d), [t for _sev, t in C.mod("runtime").load_notes]
        d.check(f"after {how}: as saved, the unsaved steps ahead, no word of a crash",
                i is not None and i["len"] == 7 and i["pos"] == exp["saved_at"]
                and s_crash._state(d) == exp["states"][exp["saved_at"]]
                and not any("unexpectedly" in t for t in said) and _ahead(said, 7 - exp["saved_at"]), (i, said))


def run(d):
    folder = os.path.abspath(d.args.get("dir", ".tmp/quit"))
    yield from check(d, folder) if d.args.get("phase") == "check" else s_crash.make(d, folder, kill=False)
