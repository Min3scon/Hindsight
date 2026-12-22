"""Updating Hindsight over itself while Blender runs, as Install from Disk does it (#396).

The same engine again: the session goes on with its steps by itself, read by the timer once bpy.data is open (background
mode runs no timers). Another engine: nothing is recorded, and the popup and the panel ask for a restart.
"""
import base64
import hashlib
import io
import os
import zipfile

import common as C

LINE = b"# another build\n"


def _other_engine(path, out):
    """The same zip with other engine wheels: one more line in the engine's __init__.py, and its new hash in RECORD."""
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for n in src.namelist():
            data = src.read(n)
            if os.path.basename(n).startswith("hindsight_native-"):
                buf = io.BytesIO()
                with zipfile.ZipFile(io.BytesIO(data)) as w, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as o:
                    init = "hindsight_native/__init__.py"
                    new = w.read(init) + LINE
                    row = "%s,sha256=%s,%d" % (init, base64.urlsafe_b64encode(hashlib.sha256(new).digest()).rstrip(b"=").decode(), len(new))
                    for m in w.namelist():
                        body = w.read(m)
                        if m == init:
                            body = new
                        elif m.endswith(".dist-info/RECORD"):
                            body = "\n".join(row if r.startswith(init + ",") else r for r in body.decode().splitlines()).encode() + b"\n"
                        o.writestr(w.getinfo(m), body)
                data = buf.getvalue()
            dst.writestr(n, data)
    return out


def _steps():
    return [len(h.entries) for h in C.mod("runtime").reg().histories.values()]


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d)
    C.set_mode(d, "SCULPT")
    yield 0.5
    for k in range(2):
        yield from C.real_stroke(d, k)
    before = _steps()
    d.check("strokes are steps", len(before) == 1 and before[0] >= 2, str(before))

    d.note("same engine", str(C.install_like_user(d)))
    yield 1.5
    rt = C.mod("runtime")
    d.check("the history is read without a stroke", rt.resume_hook is None)
    d.check("the steps are still there", _steps() == before, f"{before} -> {_steps()}")
    yield from C.show_sidebar_tab(d)
    yield 0.5
    d.shot("same_engine_panel")
    yield from C.real_stroke(d, 2)
    d.check("the next stroke goes on the same history", _steps() == [before[0] + 1], str(_steps()))

    other = _other_engine(d.spec["zip"], os.path.join(d.shots_dir, "other_engine.zip"))
    d.note("other engine", str(C.install_like_user(d, other)))
    yield 1.5
    d.shot("restart_popup")                # the popup itself can't be read by a script: look at this picture
    from bl_ext.user_default.hindsight.core.enginebuild import RESTART
    said = C.mod("ui_panel").engine_error()
    d.check("the panel asks for a restart", said == RESTART, said)
    d.key("ESC")
    yield 0.5
    d.shot("restart_panel")
