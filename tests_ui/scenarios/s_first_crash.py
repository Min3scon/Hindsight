"""#592: a file saved without any step, three real strokes, Blender killed; the file opened again has them.

args: phase=make|check|autosave|recover  dir=<folder for the file and the expected states>
  check     opens it with File > Open, or finds it open when blend=<file> gave it at the start (the double click)
  autosave  waits for the file Blender writes on its own timer (the shortest is one minute) before the kill
  recover   File > Recover > Auto Save of that one, a stroke, a save; the file saved before it still gets its steps
"""
import glob
import json
import os
import time

import bpy

import common as C
import s_crash as S


def make(d, folder, autosave=False):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "first.blend")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    if autosave:
        paths = bpy.context.preferences.filepaths
        paths.use_auto_save_temporary_files, paths.auto_save_time = True, 1
    began = time.time()
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.5
    bare = "hindsight" not in " ".join(t.name.lower() for t in bpy.data.texts)
    C.set_mode(d, "SCULPT")
    yield 0.6
    states, auto = [S._state(d)], []
    pattern = os.path.join(os.path.dirname(bpy.app.tempdir.rstrip("/\\")), f"*{os.getpid()}_autosave.blend")
    while len(states) < 4 or (autosave and time.time() - began < 100):
        yield from C.real_stroke(d, (len(states) - 1) % 3)
        states.append(S._state(d))
        if autosave:
            yield 8.0
    n, i = len(states) - 1, C.info(d)
    # one more than the strokes: the sphere is added in the same moment as the save, and its step is made after it
    total = sum(len(h.entries) for h in C.mod("runtime").reg().all())
    d.check("saved without a step, then at least three strokes, a step for each",
            bare and i is not None and i["len"] == n and len(set(states)) > 3, (bare, i, states))
    if autosave:
        C.set_mode(d, "OBJECT")             # one that is due in Sculpt Mode is written on leaving it
        while not auto and time.time() - began < 180:
            yield 2.0
            auto = glob.glob(pattern)
        d.check("Blender wrote its autosave", len(auto) == 1, (pattern, auto))
    with open(os.path.join(folder, "expected.json"), "w", encoding="utf-8") as fh:
        json.dump({"states": states, "file": path, "auto": auto, "total": total}, fh)
    yield 0.3
    d.crash_now()


def notes():
    return [t for _sev, t in C.mod("runtime").load_notes]


def all_back(d, exp, how, crashed=True):
    """Every step is there, and the slider shows the mesh after each. After a crash they are played, else ahead."""
    with d.override():
        bpy.context.view_layer.objects.active = bpy.data.objects.get("Blob") or bpy.context.active_object
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    states, total, i, said = exp["states"], exp["total"], C.info(d), notes()
    n = len(states) - 1
    pos, text = ((n, f"{total} unsaved steps were brought back") if crashed
                 else (0, f"{total} unsaved steps of this file were found and brought back, ahead on the slider"))
    d.check(f"{how}: every step is back, and a message says so",
            i is not None and i["len"] == n and i["pos"] == pos and S._state(d) == states[pos]
            and any(text in t for t in said), (i, S._state(d), states, said))
    for pos in (0, 2, n):
        yield from C.drag_slider_to(d, pos)
        yield 0.5
        d.check(f"{how}, slider to {pos}: the mesh after {pos} strokes",
                C.info(d)["pos"] == pos and S._state(d) == states[pos], (pos, C.info(d), S._state(d), states[pos]))


def check(d, exp):
    given = bool(d.args.get("blend"))
    if not given:
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=exp["file"])
        yield 1.5
    d.check("the file is open", os.path.samefile(bpy.data.filepath, exp["file"]), bpy.data.filepath)
    yield from all_back(d, exp, "given at the start" if given else "File > Open")


def recover(d, exp):
    path, P = exp["file"], C.mod("persistence")
    with d.override():
        bpy.ops.wm.recover_auto_save(filepath=exp["auto"][0])
    yield 1.5
    state, said = S._state(d), notes()
    d.check("the autosave opens as the file itself, with a mesh the strokes made",
            os.path.abspath(bpy.data.filepath) == os.path.abspath(path) and state in exp["states"],
            (bpy.data.filepath, state, exp["states"]))
    d.check("no step is put on its mesh, and the message says where they are",
            not (C.info(d) or {}).get("len") and P.NO_PARTS_TEXT in said, (C.info(d), said))
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    yield from C.real_stroke(d, 1)
    with d.override():
        bpy.ops.wm.save_mainfile()              # the person goes on from the autosave
    yield 0.5
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 1.5
    d.check("going on from it: its own step is there, and a message says that others are kept",
            (C.info(d) or {}).get("len") == 1 and any(t.startswith(P.OTHER_SAVE_TEXT) for t in notes()), (C.info(d), notes()))
    d.check("Blender kept the save before it", os.path.isfile(path + "1"), os.listdir(os.path.dirname(path)))
    os.replace(path + "1", path)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 1.5
    yield from all_back(d, exp, "the save before the autosave", crashed=False)


def run(d):
    folder = os.path.abspath(d.args.get("dir") or os.path.join(d.out, "files"))
    phase = d.args.get("phase")
    if phase in ("check", "recover"):
        with open(os.path.join(folder, "expected.json"), encoding="utf-8") as fh:
            exp = json.load(fh)
        yield 1.0
        C.dismiss_splash(d)
        yield 0.3
        yield from (check if phase == "check" else recover)(d, exp)
    else:
        yield from make(d, folder, phase == "autosave")
