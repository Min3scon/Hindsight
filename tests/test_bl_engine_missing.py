"""Without its Rust engine Hindsight must say so clearly and record nothing (owner decision: the
engine is required; #141: missing or the wrong version, no Python path). Each case runs in a separate
Blender process with hindsight_native blocked or replaced: registering doesn't raise, the sidebar
shows why, no recording handler is installed, the recorder never loads, and an edit, an undo push and
a save leave no history: no Text in the .blend and no file beside it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import subprocess
import tempfile
import bpy
import tests.harness as H

PROBE = r'''
import os
import sys
import types
sys.path.insert(0, ROOT)
if MODE == "missing":
    sys.modules["hindsight_native"] = None
else:                                   # the wrong version: an engine with another API number
    sys.modules["hindsight_native"] = types.SimpleNamespace(API=21, __file__="fake_native")
import bpy
import hindsight
hindsight.register()
from types import SimpleNamespace
from hindsight.bl import ui_panel


class FL:
    def __init__(s, log=None):
        s.__dict__["log"] = log if log is not None else []

    def __setattr__(s, k, v):
        s.__dict__[k] = v

    def __getattr__(s, n):
        def f(*a, **k):
            s.log.append((n, a, k))
            return FL(s.log)
        return f


lay = FL()
ui_panel.VIEW3D_PT_hindsight.draw(SimpleNamespace(layout=lay), bpy.context)
text = " ".join(" ".join(k.get("text", "") for n, a, k in lay.log).split())
print("ENGINE_TEXT_SHOWN", text.count(" ".join(ui_panel.ENGINE_TEXT.split()[:6])))
print("REASON_SHOWN", ("could not load" if MODE == "missing" else "found API 21") in text)
print("ENGINE_ERRORS", all(e.startswith("EngineMissing") for _n, e, _t in hindsight._errors), len(hindsight._errors) > 0)

# an edit, an undo push and a save: nothing may be recorded
bpy.ops.mesh.primitive_cube_add()
ob = bpy.context.object
ob.data.vertices[0].co.x += 1.0
ob.data.update()
bpy.context.view_layer.update()
try:
    bpy.ops.ed.undo_push(message="edit")
except Exception:
    pass
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TMP, "saved.blend"))
lists = [getattr(bpy.app.handlers, k) for k in dir(bpy.app.handlers) if not k.startswith("_")]
ours = [f for lst in lists if isinstance(lst, list) for f in lst if getattr(f, "__module__", "").startswith("hindsight")]
print("RECORDING_HANDLER", [f.__name__ for f in ours if f in bpy.app.handlers.depsgraph_update_post] != [])
print("HANDLERS", sorted(f"{f.__module__}.{f.__name__}" for f in ours))
print("RECORDER_LOADED", "hindsight.bl.runtime" in sys.modules or "hindsight.core.history" in sys.modules)
print("TEXTS", [t.name for t in bpy.data.texts])
print("FILES", sorted(os.listdir(TMP)))
'''


def _probe(mode):
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    tmp = tempfile.mkdtemp(prefix="hs_engine_")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_engine_probe_"), "probe.py")
    with open(path, "w") as f:
        f.write(f"ROOT = {root!r}\nTMP = {tmp!r}\nMODE = {mode!r}\n" + PROBE)
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python", path] if exe else [sys.executable, path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    out = r.stdout
    tail = (out[-2500:], r.stderr[-1500:])
    assert "ENGINE_TEXT_SHOWN 1" in out, tail          # one message, once
    assert "REASON_SHOWN True" in out, tail
    assert "ENGINE_ERRORS True True" in out, tail       # every part that failed failed for the engine
    assert "RECORDING_HANDLER False" in out, tail
    assert "HANDLERS []" in out, tail
    assert "RECORDER_LOADED False" in out, tail
    assert "TEXTS []" in out, tail
    assert "FILES ['saved.blend']" in out, tail


def test_missing_engine_is_said_and_nothing_records():
    _probe("missing")


def test_wrong_engine_version_is_said_and_nothing_records():
    _probe("wrong_api")


if __name__ == "__main__":
    H.run(test_missing_engine_is_said_and_nothing_records)
    H.run(test_wrong_engine_version_is_said_and_nothing_records)
    H.finish()
