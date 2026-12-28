"""Updating Hindsight while Blender runs (#396): the update switches the old version off and the new one on in the same
session. Steps made since the last save must still be there. Each case is a separate Blender process, because the add-on's
modules are thrown away and imported again, as Blender does. The locked engine itself needs a real Windows update of the
extension: tests/test_core_engine_build.py has the rules for it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import subprocess
import tempfile
import bpy
import tests.harness as H

PROBE = r'''
import os
import sys
sys.path.insert(0, ROOT)
import bpy
import tests.harness as H
from hindsight.bl import runtime
H.fresh()
ob = H.make_mesh(500)
if MODE == "saved":
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TMP, "u.blend"))
H.enter(ob, "SCULPT")
for seed in (1, 2):
    H.fake_stroke(ob, seed)
    H.commit(ob)
if MODE == "history saved":
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TMP, "u.blend"))
H.fake_stroke(ob, 3)
H.commit(ob)
print("BEFORE", [len(h.entries) for h in runtime.reg().histories.values()])
if MODE == "movie":
    bpy.context.scene.hindsight.movie_mode = True

import hindsight
hindsight.unregister()
for name in [n for n in sys.modules if n == "hindsight" or n.startswith("hindsight.")]:
    del sys.modules[name]
if PAUSED:              # the new version waits for the restart: the file is saved without it and opened after the restart
    path = os.path.join(TMP, "u.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.wm.open_mainfile(filepath=path)
import hindsight
real, bpy.data = bpy.data, object()     # as Blender switches every add-on on (its RestrictBlend misses the bpy module's own)
try:
    hindsight.register()
finally:
    bpy.data = real
from hindsight.bl import movie, persistence
for fn in (persistence.register, movie._on_load_post):      # background mode runs no timers
    if bpy.app.timers.is_registered(fn):
        bpy.app.timers.unregister(fn)
        fn()
if MODE == "movie":
    print("MOVIE", movie.on_frame_change in bpy.app.handlers.frame_change_post)
    sys.exit()
from hindsight.bl import runtime
ob = bpy.context.view_layer.objects.active
if ob.mode != "SCULPT":
    bpy.ops.object.mode_set(mode="SCULPT")
runtime.check_mode_transition()
ob.data.vertices[0].co.x += 0.5
runtime.commit(ob)                  # the first step after the update goes on the same history
print("AFTER", [len(h.entries) for h in runtime.reg().histories.values()])
'''


def _probe(mode, paused, want="AFTER [4]"):
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    tmp = tempfile.mkdtemp(prefix="hs_update_")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_update_probe_"), "probe.py")
    with open(path, "w") as f:
        f.write(f"ROOT = {root!r}\nTMP = {tmp!r}\nMODE = {mode!r}\nPAUSED = {paused}\n" + PROBE)
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python", path] if exe else [sys.executable, path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    tail = (r.stdout[-1500:], r.stderr[-1500:])
    assert "BEFORE [3]" in r.stdout, tail
    assert want in r.stdout, tail


def test_unsaved_steps_stay_in_a_file_whose_history_was_saved():
    _probe("history saved", False)


def test_unsaved_steps_stay_in_a_file_saved_without_history():
    _probe("saved", False)


def test_unsaved_steps_stay_in_a_file_never_saved():
    _probe("never saved", False)


def test_unsaved_steps_stay_when_the_file_is_saved_before_the_restart():
    for mode in ("history saved", "saved", "never saved"):
        _probe(mode, True)


def test_movie_mode_goes_on_after_the_update():
    """Movie Mode was on: the frame handler must be back without opening the file again."""
    _probe("movie", False, want="MOVIE True")


if __name__ == "__main__":
    H.run(test_unsaved_steps_stay_in_a_file_whose_history_was_saved)
    H.run(test_unsaved_steps_stay_in_a_file_saved_without_history)
    H.run(test_unsaved_steps_stay_in_a_file_never_saved)
    H.run(test_unsaved_steps_stay_when_the_file_is_saved_before_the_restart)
    H.run(test_movie_mode_goes_on_after_the_update)
    H.finish()
