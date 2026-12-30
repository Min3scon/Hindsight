"""What the status bar says about unsaved steps after a crash, read where Blender gets it (#496).

case=aside    saved, saved again, three strokes, killed. Then the first save is put back under the file's name: the bar
              says that the steps are kept. Then the second one is: they are back, ahead on the slider, and the bar says
              so. The next stroke goes after them, behind a "Back to step N"
case=noundo   saved, three strokes with Blender's Global Undo off, killed; opened with it off: the strokes are played,
              the file counts as changed and the next stroke goes after them

args: case=...  phase=make|check  dir=<folder for the files>
"""
import json
import os
import shutil
import time

import blf
import bpy

import common as C
import s_crash
import s_crash_more as M
from s_round_b_features import mesh_hash


def _at():
    """Where the slider stands, and how many steps there are."""
    h = C.mod("runtime").history_of(bpy.data.objects["Blob"])
    return [h.cursor, len(h.entries)]


def _stroke(d, k):
    M._activate(d, "Blob", "SCULPT")
    yield 0.5
    yield from C.real_stroke(d, k)
    yield 0.7


def _save(d, path):
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.6


def _open(d, path):
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 6.0


def _seconds(bar, *words):
    """How long each text that says all of this stood in the bar (until the next one, or until now)."""
    ends = [t for t, _text in bar[1:]] + [time.monotonic()]
    return [round(end - t, 1) for (t, text), end in zip(bar, ends) if text and all(w in text for w in words)]


def _width(text):
    """Of a text in the status bar, in px at Blender's normal size (3% more than blf says, read from a screenshot)."""
    blf.size(0, 11)
    return blf.dimensions(0, text)[0] * 1.03


def make(d, path, case):
    C.fresh_sphere(d, segments=48, rings=24)
    with d.override():
        bpy.context.scene.hindsight.use_global = False
    C.frame_view(d)
    for k in range(3):
        yield from _stroke(d, k)
    yield from _save(d, path)
    first = _at()
    if case == "aside":
        shutil.copyfile(path, path + ".first")
        yield from _stroke(d, 0)
        yield from _save(d, path)
        shutil.copyfile(path, path + ".second")
    else:
        bpy.context.preferences.edit.use_global_undo = False
    saved = _at()
    shapes = [mesh_hash(bpy.data.objects["Blob"])]          # at the save, and after each stroke that is not saved
    for k in range(3):
        yield from _stroke(d, k)
        shapes.append(mesh_hash(bpy.data.objects["Blob"]))
    d.check("three strokes after the save are three steps", _at() == [saved[0] + 3] * 2 and saved[0] >= 2, (first, saved, _at()))
    with open(path + ".json", "w") as fh:
        json.dump([first, saved, C.places(d), shapes], fh)
    yield 0.5
    d.crash_now()


def check(d, path, case):
    with open(path + ".json") as fh:
        first, saved, made, shapes = json.load(fh)
    made = [(tuple(ids), label, at) for ids, label, at in made]
    bar, real = [], bpy.types.WorkSpace.status_text_set

    def told(self, text):
        bar.append((time.monotonic(), text))
        real(self, text)
    bpy.types.WorkSpace.status_text_set = told
    if case == "aside":
        shutil.copyfile(path + ".first", path)
        yield from _open(d, path)
        d.shot("kept")
        words = ("nsaved steps", "another save of this file", "kept on this computer", "To get them, open that save under this name")
        d.check("the first save has its own steps", _at() == first, (first, _at()))
        yield 12.0
        d.check("the bar says that the steps are kept, for 15 seconds",
                len(_seconds(bar, *words)) == 1 and _seconds(bar, *words)[0] >= 14, (_seconds(bar, *words), bar))
        longest = "Hindsight: " + C.mod("persistence").OTHER_SAVE_45_TEXT + " (1 more in Undo History)"
        d.check("the longest text about kept steps is whole in a window 1000 px wide", _width(longest) < 920, (_width(longest), longest))
        bar.clear()
        shutil.copyfile(path + ".second", path)
        yield from _open(d, path)
        d.shot("back")
        words = ("3 unsaved steps", "brought back, ahead on the slider", "Save the file to keep them.")
        d.check("the steps are back, ahead of where the file was saved", _at() == [saved[0], saved[0] + 3], (saved, _at()))
        M._activate(d, "Blob", "SCULPT")
        d.check("they are the steps that were made, by id and name", C.places(d) == made, (made, C.places(d)))
        yield 12.0
        d.check("the bar says that they are ahead, for 15 seconds",
                len(_seconds(bar, *words)) == 1 and _seconds(bar, *words)[0] >= 14, (_seconds(bar, *words), bar))
        yield from _stroke(d, 1)
        d.check("the next stroke is recorded after them and a Back to where the file was saved", C.went_after(d, made, saved[0]),
                (saved, _at(), made, C.places(d)))
        d.shot("stroke")
        ob, now, seen = bpy.data.objects["Blob"], C.places(d), []
        shapes += [shapes[0], mesh_hash(ob)]                # the Back, the stroke
        for pos in range(saved[0], len(now) + 1):
            with d.override():
                C.mod("runtime").goto(bpy.context, pos)
            seen.append(mesh_hash(ob))
            yield 0.05
        d.check("each of them shows what it showed before the crash, the Back what the save showed",
                seen == shapes and shapes[-1] != shapes[0] and C.places(d) == now, (seen, shapes, C.places(d)))
    else:
        bpy.context.preferences.edit.use_global_undo = False
        yield from _open(d, path)
        d.shot("recovered")
        words = "3 unsaved steps were brought back. Save the file to keep them."
        d.check("the bar says that the steps were brought back", len(_seconds(bar, words)) == 1, bar)
        d.check("the newest step is on screen", _at() == [saved[0] + 3] * 2, (saved, _at()))
        d.check("the file counts as changed", bpy.data.is_dirty)
        yield from _stroke(d, 1)
        d.check("the next stroke goes after them", _at() == [saved[0] + 4] * 2, (saved, _at()))
        bpy.context.preferences.edit.use_global_undo = True
    bpy.types.WorkSpace.status_text_set = real


def run(d):
    folder = os.path.abspath(d.args["dir"])
    os.makedirs(folder, exist_ok=True)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    s_crash._set_recovery("INTERRUPTED")
    yield from (make if d.args["phase"] == "make" else check)(d, os.path.join(folder, "a.blend"), d.args["case"])
