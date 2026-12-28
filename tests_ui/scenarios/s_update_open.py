"""#1109: the add-on is updated in a running Blender (Install from Disk) with a file open that holds ten steps.

--zip is the OLD add-on, --arg new=PATH the new one (none: no update, the control). At once after the install a move and
Ctrl+S, one more move, Ctrl+Z, a move, Ctrl+S, all by real key events; the file opened again holds every step, old and
new, at its place, and is worked on. --arg way=offon: Hindsight is switched off and on again BEFORE the update, and
Ctrl+Z goes back past that moment. way=off: it is off at the update, and the file was opened while it was off.
way=render: the update comes while a render window runs.
"""
import json
import os
import tempfile

import bpy

import common as C
from s_quick_save import _change


def _steps():
    return {(str(u), e.seq): e.kind for u, h in C.mod("runtime").reg().histories.items() for e in h.entries}


def _said():
    rt, text = C.mod("runtime"), bpy.data.texts.get(C.mod("persistence").TEXT_NAME)
    notes = [t for _s, t in rt.load_notes if not t.startswith("The history is now inside the .blend.")]     # wanted after beta 2
    notes += [t for t in rt.missing_message if t]
    return notes, [k for k in text.keys() if "unreadable" in k] if text else []


def _place():
    return round(bpy.data.objects["Blob"].location.length, 3)


def run(d):
    new, way = d.args.get("new", "none"), d.args.get("way", "plain")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, segments=24, rings=12)
    prefs = bpy.context.preferences.addons[C.PKG].preferences
    if getattr(prefs, "record_scope", "EVERYTHING") != "EVERYTHING":
        prefs.record_scope = "EVERYTHING"           # beta 2 records a move only after both of these switches
        with d.override():
            bpy.ops.hindsight.record_everything(on=True)
    C.frame_view(d)
    yield 0.5
    yield from C.warm_up(d)
    reg = d.view3d()[2]
    path = os.path.join(tempfile.mkdtemp(prefix="hs_upd_"), "f.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.5
    out, places = {}, [_place()]

    def move():
        yield from _change(d, reg, "move", 1)      # always the same way: every place is another one

    def key(k):
        d.key(k, ctrl=True)
        yield 0.6
    for _ in range(10):
        yield from move()
        yield 0.5
        places.append(_place())
    if way == "offon":
        with d.override():
            bpy.ops.preferences.addon_disable(module=C.PKG)
        yield 0.3
        yield from move()
        yield 0.5
        with d.override():
            bpy.ops.preferences.addon_enable(module=C.PKG)
        yield 0.8
        yield from move()
        yield 0.6
        places.append(_place())
    if way == "render":
        sc = bpy.context.scene
        sc.render.engine, sc.cycles.samples, sc.frame_end = "CYCLES", 64, 8
        sc.render.filepath = os.path.join(os.path.dirname(path), "r_")
        yield 0.6
    yield from key("S")
    old = _steps()
    out["old"] = len(old)
    d.check("the old add-on recorded ten steps", len(old) >= 10, len(old))
    if way == "off":
        with d.override():
            bpy.ops.preferences.addon_disable(module=C.PKG)
            bpy.ops.wm.open_mainfile(filepath=path)
        yield 0.8
        reg = d.view3d()[2]
    if way == "render":
        with d.override():
            bpy.ops.render.render("INVOKE_DEFAULT", animation=True)
        yield 1.5
        d.check("the render runs at the update", bpy.app.is_job_running("RENDER"))
    if new != "none":
        with d.override():
            out["install"] = str(C.install_like_user(d, new))
    for _ in range(240):
        if not bpy.app.is_job_running("RENDER"):
            break
        yield 0.5
    yield from move()                               # at once
    yield from key("S")
    places.append(_place())
    out["after"] = len(_steps())
    yield from move()
    yield 0.6
    for _ in range(4 if way == "offon" else 1):
        yield from key("Z")
    out["undone to"] = _place()
    # the next change takes the place of the undone steps, as in Blender: those may go, no other one
    ahead = {(str(u), e.seq) for u, h in C.mod("runtime").reg().histories.items() for e in h.entries[h.cursor:]}
    for _ in range(2 if way == "offon" else 1):
        yield from move()
        yield 0.6
        places.append(_place())
    now = _steps()
    yield from key("S")
    out["said"], out["aside"] = _said()
    d.shot("after_update")
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 0.8
    there = _steps()
    out["said again"], out["aside again"] = _said()
    out["n"], out["undone old"] = len(there), len(old.keys() & ahead)
    out["old lost"], out["lost"] = len(old.keys() - there.keys() - ahead), len(now.keys() - there.keys())
    info, track = C.info(d) or {"len": 0}, []
    for pos in range(info["len"] + 1):
        with d.override():
            C.mod("runtime").goto(bpy.context, pos)
        yield 0.2
        track.append(_place())
    out["track"], out["places"] = track, places
    reg = d.view3d()[2]                             # the opened file has a new window: the old region is gone
    yield from move()
    yield 0.8
    out["moved"] = _place() != track[-1]
    out["one more"] = len(_steps()) - len(there)
    d.log("UPDATE OUTCOME", json.dumps(out))
    d.shot("reopened")
    d.check("no step recorded before the update is lost", not out["old lost"], out["old lost"])
    d.check("the file holds every step of the session", not out["lost"], out["lost"])
    d.check("no message and nothing set aside", not (out["said"] or out["aside"] or out["said again"] or out["aside again"]),
            [out["said"], out["aside"], out["said again"], out["aside again"]])
    if way == "plain":
        d.check("every step is at its place", track == places, [track, places])
    d.check("the opened file is recorded on", out["moved"] and out["one more"] == 1, [out["moved"], out["one more"]])
