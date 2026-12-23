import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#569: a file beta 2 saved, the slider two steps back and let go. This build records more than beta 2 did (modifiers,
slots, UV maps, settings ...): what an old step never recorded was taken for a change of the user's, a step nobody
made was written and the steps ahead were cut. The same steps in a file this build made are the control.

The files were saved by the real beta 2 (fixtures/beta2/make_beta2_files.py, make_rich_file.py).
Run: blender -b --factory-startup --python tests/test_bl_beta2_jump.py
"""
import shutil
import tempfile

import bpy

import hindsight
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C = bpy.context
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "beta2")
TMP = tempfile.mkdtemp(prefix="hindsight_beta2_jump_")
print("ADDON", hindsight.__file__, bpy.app.version_string)


def steps():
    return {u: [e.seq for e in h.entries] for u, h in runtime.reg().histories.items() if h.entries}


def let_go():
    """What the add-on's timer does once the slider is let go: compares, and records what differs."""
    C.view_layer.update()
    datarec.tick(True)
    datarec.finish_operation("Select")


def made_here():
    """The rich file's objects and moves, made and saved by this build."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    rich = H.make_mesh(60, name="Rich")
    rich.modifiers.new("Bevel", "BEVEL").width = 0.25
    rich.data.materials.append(bpy.data.materials.new("Paint"))
    lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
    C.scene.collection.objects.link(lamp)
    datarec.set_file_tracked(True)
    datarec.prime()
    for ob, n in ((rich, 4), (lamp, 3)):
        for _ in range(n):
            ob.location.x += 1.0
            C.view_layer.update()
            datarec.finish_operation("Move")
    path = os.path.join(TMP, "here", "scene.blend")
    os.mkdir(os.path.dirname(path))
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def one(path, name, whole):
    """What goes wrong for object `name` of the file, with Global history on (whole) or off."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    own = tempfile.mkdtemp(dir=TMP)     # a place of its own: unsaved steps of the last try would come back here
    shutil.copytree(os.path.dirname(path), own, dirs_exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(own, os.path.basename(path)))
    ob = bpy.data.objects[name]
    C.view_layer.objects.active = ob
    runtime.set_global(C, whole)
    let_go()
    first = steps()
    n = sum(map(len, first.values())) if whole else len(runtime.history_of(ob).entries)
    runtime.goto(C, n, True)
    end = tuple(ob.location)
    for at, what in ((n - 2, "two back"), (n, "two forward")):
        runtime.goto(C, at, True)
        let_go()
        if steps() != first:
            return f"{what} of {n}: {sum(map(len, first.values()))} steps became {sum(map(len, steps().values()))}"
    if tuple(ob.location) != end:
        return f"at the end again {name} is at {tuple(ob.location)}, not {end}"
    if datarec.is_tracked(ob):
        ob.location.y += 7.0
        let_go()
    else:                       # "S": beta 2 recorded its strokes only
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 90, n=40)
        H.commit(ob)
    now = steps()
    kept = all(now.get(u, [])[:len(s)] == s for u, s in first.items())
    came = sum(map(len, now.values())) - sum(map(len, first.values()))
    return "" if kept and came == 1 else f"a change at the end: {came} new steps, the old ones kept: {kept}"


def run(files):
    wrong = []
    for label, path, names in files:
        for name in names:
            for whole in (True, False):
                bad = one(path, name, whole)
                print("ROW", label, name, "global" if whole else "object", bad or "ok")
                wrong += [f"{label} {name}: {bad}"] if bad else []
    assert not wrong, wrong


def test_beta_2_files_keep_their_steps_when_the_slider_goes_back():
    files = []
    for case, names in (("embed", "SO"), ("folder", "SO"), ("rich", ("Rich", "Lamp"))):
        shutil.copytree(os.path.join(FIX, case), os.path.join(TMP, case))
        files.append((case, os.path.join(TMP, case, "scene.blend"), names))
    run(files)


def test_the_same_steps_in_a_file_made_here():
    run([("here", made_here(), ("Rich", "Lamp"))])


if __name__ == "__main__":
    try:
        for t in (test_beta_2_files_keep_their_steps_when_the_slider_goes_back, test_the_same_steps_in_a_file_made_here):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
