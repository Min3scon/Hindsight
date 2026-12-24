"""#592: a file saved without any step, three real strokes, Blender killed; the file opened again has them.

args: phase=make|check|autosave|recover  dir=<folder for the file and the expected states>  start=plain|added|other
  make      plain: the file is made by a Blender without the add-on, then opened here
            added: a sphere is added here and saved at once, which is a step in the file (#591)
            other: like plain, with the preference Record: Sculpting only; then a stroke on a second object and a save;
                   the three strokes are on the first (#607). With Everything all objects have an id in the file
  check     opens it with File > Open, or finds it open when blend=<file> gave it at the start (the double click)
  autosave  waits for the file Blender writes on its own timer (the shortest is one minute) before the kill
  recover   File > Recover > Auto Save of that one, a stroke, a save; the file saved before it still gets its steps
"""
import glob
import json
import os
import subprocess
import time

import bpy

import common as C
import s_crash as S


# both run by the same Blender with --factory-startup, so without the add-on (which gives ids as soon as it opens a file)
PLAIN = """
import bpy, sys
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    bpy.data.objects.remove(ob)
for name, x in (("Before", 30), ("Blob", 0)):      # Before: far out of the view, only start=other works on it
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.2, location=(x, 0, 0))
    bpy.context.active_object.name = name
bpy.ops.object.shade_smooth()
assert not [a for a in bpy.context.preferences.addons.keys() if "hindsight" in a.lower()]
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""
HOLDS = """
import bpy, sys
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1])
of = [i for c in (bpy.data.texts, bpy.data.scenes, bpy.data.objects, bpy.data.meshes) for i in c]
print("HOLDS", [i.name for i in of if "hindsight" in " ".join((i.name, *i.keys())).lower()], "of", len(of))
"""


def factory(code, path):
    out = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", code,
                          "--", path], check=True, timeout=120, capture_output=True, text=True, errors="replace").stdout
    return [line for line in out.splitlines() if line.startswith("HOLDS")]


def steps():
    return sum(len(h.entries) for h in C.mod("runtime").reg().all())


def pick(d, name):
    with d.override():
        for ob in bpy.data.objects:
            ob.select_set(ob.name == name)
        bpy.context.view_layer.objects.active = bpy.data.objects[name]


def make(d, folder, autosave=False, added=False, other=False):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "first.blend")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    if autosave:
        paths = bpy.context.preferences.filepaths
        paths.use_auto_save_temporary_files, paths.auto_save_time = True, 1
    if other:
        C.mod("prefs").get_prefs().record_scope = "SCULPT"
        with d.override():
            bpy.ops.wm.save_userpref()          # phase=check has it from the start, as a person's Blender does
    began = time.time()
    if added:
        C.fresh_sphere(d, segments=48, rings=24)
        with d.override():
            bpy.ops.wm.save_as_mainfile(filepath=path)
        held, holds, name = steps(), factory(HOLDS, path), C.mod("persistence").TEXT_NAME
        d.check("added and saved at once: a step in the file", held > 0 and len(holds) == 1 and repr(name) in holds[0],
                (held, holds))
    else:
        factory(PLAIN, path)
        holds = factory(HOLDS, path)
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=path)
        held = steps()
        d.check("made by a Blender without the add-on: no Hindsight data in the file",
                held == 0 and len(holds) == 1 and holds[0].startswith("HOLDS [] of "), (held, holds))
    if other:
        pick(d, "Before")
        yield 1.0
        C.frame_view(d)
        C.set_mode(d, "SCULPT")
        yield 0.6
        yield from C.real_stroke(d, 0)
        C.set_mode(d, "OBJECT")
        with d.override():
            bpy.ops.wm.save_mainfile()
        held, holds = steps(), factory(HOLDS, path)
        d.check("saved with a step of the other object, and nothing in the file says anything of Blob",
                held == 1 and len(holds) == 1 and "'Before'" in holds[0] and "'Blob'" not in holds[0], (held, holds))
        pick(d, "Blob")
    yield 1.5
    C.frame_view(d)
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
    total = steps() - held
    d.check("at least three strokes, a step for each",
            i is not None and i["len"] == total == n and len(set(states)) > 3, (total, i, states))
    if autosave:
        C.set_mode(d, "OBJECT")             # one that is due in Sculpt Mode is written on leaving it
        while not auto and time.time() - began < 180:
            yield 2.0
            auto = glob.glob(pattern)
        d.check("Blender wrote its autosave", len(auto) == 1, (pattern, auto))
    with open(os.path.join(folder, "expected.json"), "w", encoding="utf-8") as fh:
        json.dump({"states": states, "file": path, "auto": auto, "total": total, "held": held}, fh)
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
            and steps() == exp["held"] + total and any(text in t for t in said), (i, steps(), S._state(d), states, said))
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
        yield from make(d, folder, phase == "autosave", d.args.get("start") == "added", d.args.get("start") == "other")
