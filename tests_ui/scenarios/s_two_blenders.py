"""The same file in two real Blenders (#496, #333). The first one has three unsaved strokes and hangs; whoever opens the
file in a second one is told so and hears nothing of a crash. Once the first one is killed its strokes come back, and
strokes made after that, in Weight Paint and with Blender's Global Undo off, are recorded.

phase=first    saves two strokes, makes three more, waits for the file "kill", then ends as in a crash
phase=second   opens the file while the first one lives, then writes "kill"
phase=after    opens the file once the first one is gone

args: phase=...  glob=0|1 (global history)  dir=<folder both share>
"""
import os

import bpy

import common as C
import s_crash
import s_crash_more as M


def _until(path, tries=400):
    while not os.path.exists(path) and tries:
        tries -= 1
        yield 0.5


def _stroke(d, name, k):
    M._activate(d, name, "SCULPT")
    yield 0.5
    yield from C.real_stroke(d, k)
    yield 0.5


def _steps():
    return sum(len(h.entries) for h in C.mod("runtime").reg().all())


def _labels():
    return [getattr(e, "label", "") for h in C.mod("runtime").reg().all() for e in h.entries]


def run(d):
    folder, phase = os.path.abspath(d.args["dir"]), d.args["phase"]
    os.makedirs(folder, exist_ok=True)
    path, kill, ready = (os.path.join(folder, n) for n in ("two.blend", "kill", "ready"))
    if phase != "first":
        with open(ready) as fh:
            saved = int(fh.read())          # steps in the file: the two strokes, and what making the sphere recorded
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    s_crash._set_recovery("INTERRUPTED")
    if phase == "first":
        C.fresh_sphere(d, segments=48, rings=24)
        with d.override():
            bpy.context.scene.hindsight.use_global = d.args["glob"] == "1"
        C.frame_view(d)
        for k in range(5):
            if k == 2:
                with d.override():
                    bpy.ops.wm.save_as_mainfile(filepath=path)
                yield 0.6
                saved = _steps()
            yield from _stroke(d, "Blob", k % 3)
        d.check("three strokes after the save are three steps", _steps() == saved + 3 and saved >= 2, (saved, _labels()))
        yield 0.5
        with open(ready + ".new", "w") as fh:
            fh.write(str(saved))
        os.replace(ready + ".new", ready)
        yield from _until(kill)
        d.crash_now()
    shown, check = [], C.mod("selfcheck")
    flash = check.flash_status
    check.flash_status = lambda text, *a: (shown.append(text), flash(text, *a))
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 6.0
    notes = [t for _sev, t in C.mod("runtime").load_notes]
    d.shot(phase + "_opened")
    if phase == "second":
        d.check("the other Blender's three steps are named, once",
                [t for t in shown if "another Blender, with 3 unsaved steps" in t] == shown and len(shown) == 1, shown)
        d.check("no word of a crash and no lasting note while it lives", not notes, notes)
        d.check("only the saved steps are here", _steps() == saved, (saved, _labels()))
        open(kill, "w").close()
    else:
        d.check("the first one's three steps are back, with the message after a crash",
                _steps() == saved + 3 and any("unexpectedly" in t and "3 unsaved steps were brought back" in t for t in notes),
                (saved, _labels(), notes))
        d.check("no word of another Blender", not any("another Blender" in t for t in shown), shown)
        M._activate(d, "Blob", "WEIGHT_PAINT")
        yield 1.0
        before = _steps()
        yield from C.real_stroke(d, 0)
        yield 1.0
        d.check("a Weight Paint stroke after a recovery is recorded", _steps() > before, (before, _steps(), M._last(d)))
        bpy.context.preferences.edit.use_global_undo = False
        before = _steps()
        yield from _stroke(d, "Blob", 1)
        yield 1.0
        d.check("a stroke with Global Undo off is recorded", _steps() > before, (before, _steps(), M._last(d)))
        bpy.context.preferences.edit.use_global_undo = True
        d.shot("after_strokes")
    with d.override():
        bpy.ops.wm.quit_blender()
