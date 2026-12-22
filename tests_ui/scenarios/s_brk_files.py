# SPDX-License-Identifier: GPL-3.0-or-later
"""Attack on files, by window (KEY brk-files3): what is left after a kill inside a brush drag, in an autosave, in
Recover Last Session, and in the autosave of a file that was never saved. Run `make` with --fresh, then `check`
with --no-install (the profile, with its crash journal, is kept).

args: case=drag|auto|quit|unsaved  phase=make|check  dir=<folder>
"""
import glob
import json
import os
import shutil

import bpy

import common as C
import s_crash as S


def notes():
    return [t for _s, t in C.mod("runtime").load_notes]


def make(d, case, folder):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "a.blend")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    S._set_recovery("INTERRUPTED")
    C.set_mode(d, "SCULPT")
    yield 0.6
    states = [S._state(d)]
    for k in range(5):
        yield from C.real_stroke(d, k)
        states.append(S._state(d))
        if k == 2 and case != "unsaved":
            with d.override():
                bpy.ops.wm.save_as_mainfile(filepath=path)
            yield 0.5
    i = C.info(d)
    ok = d.check(f"{case}: five strokes, five steps", i is not None and i["len"] == 5 and len(set(states)) == 6, i)
    exp = {"states": states, "file": path, "made_ok": ok, "auto": ""}
    if case in ("auto", "unsaved", "ctrl"):
        C.set_mode(d, "OBJECT")
        if case == "ctrl":                      # the same session, without Hindsight from here on
            name = next(k for k in bpy.context.preferences.addons.keys() if k.endswith("hindsight"))
            with d.override():
                bpy.ops.preferences.addon_disable(module=name)
        fp = bpy.context.preferences.filepaths
        fp.use_auto_save_temporary_files = True
        fp.auto_save_time = 1
        seen, pushes = {}, 0
        for f in glob.glob(os.path.join(os.path.dirname(bpy.app.tempdir.rstrip("/\\")), "*autosave.blend")):
            os.remove(f)                        # an earlier case's: this one's must be new
        for t in range(100):                    # Blender's own timer, one minute at the least
            yield 1.5
            seen = {f: os.path.getmtime(f) for f in glob.glob(os.path.join(os.path.dirname(
                bpy.app.tempdir.rstrip("/\\")), "*autosave.blend"))}
            if seen:
                break
            if t >= 50 and t % 5 == 0:          # Blender may put an autosave off until the next undo push
                pushes += 1
                with d.override():
                    bpy.ops.ed.undo_push(message="nudge")
        print(f"BRKUI {case} / make: autosave {'came' if seen else 'never came'} after {1.5 * (t + 1):.0f} s and {pushes} undo "
              f"pushes; modal {[o.bl_idname for o in bpy.context.window_manager.windows[0].modal_operators]}; {sorted(seen)}",
              flush=True)
        d.check(f"{case}: Blender wrote an autosave", bool(seen), sorted(seen))
        if seen:
            exp["auto"] = os.path.join(folder, "kept_autosave.blend")
            shutil.copyfile(max(seen, key=seen.get), exp["auto"])
    with open(os.path.join(folder, "expected.json"), "w", encoding="utf-8") as fh:
        json.dump(exp, fh)
        fh.flush()
        os.fsync(fh.fileno())
    if case == "quit":
        return                                  # the driver quits Blender the normal way: it writes quit.blend
    if case == "drag":
        _w, _a, reg, _u, _s = d.view3d()
        pts = C.stroke_pts(reg, 5)
        x, y = d.region_to_win(reg, *pts[0])
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.05
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
        yield 0.05
        for p in pts[1:max(3, len(pts) // 2)]:
            x, y = d.region_to_win(reg, *p)
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.03
        running = [o.bl_idname for o in bpy.context.window_manager.windows[0].modal_operators]
        d.check("drag: the brush is still down when Blender is killed", any("brush_stroke" in o.lower()
                for o in running), running)
    d.crash_now()


def check(d, case, folder):
    with open(os.path.join(folder, "expected.json"), encoding="utf-8") as fh:
        exp = json.load(fh)
    states = exp["states"]
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    S._set_recovery("INTERRUPTED")
    print(f"BRKUI {case} / on start: notes {notes()}", flush=True)

    def look(what, opener):
        with d.override():
            opener()
        yield 1.5
        with d.override():
            ob = bpy.data.objects.get("Blob") or bpy.context.active_object
            bpy.context.view_layer.objects.active = ob
        C.frame_view(d)
        C.set_mode(d, "SCULPT")
        yield 0.6
        i, now, said = C.info(d), S._state(d), notes()
        n = i["len"] if i else 0
        at = states.index(now) if now in states else "no known shape"
        print(f"BRKUI {case} / {what}: {n} of 5 steps, opened at the shape of {at}; notes {said}; "
              f"path {bpy.data.filepath!r}", flush=True)
        d.check(f"{case} / {what}: all five steps are there, or a note says why not", n == 5 or bool(said), (n, at, said))
        if n:
            for pos in range(n + 1):
                yield from C.drag_slider_to(d, pos)
                yield 0.4
                got = S._state(d)
                d.check(f"{case} / {what}: slider to {pos}", got == states[pos], (got, states[pos]))
        C.set_mode(d, "OBJECT")
        yield 0.3

    if case == "quit":
        yield from look("Recover Last Session", lambda: bpy.ops.wm.recover_last_session())
    if exp["auto"]:
        yield from look("Recover Auto Save", lambda: bpy.ops.wm.recover_auto_save(filepath=exp["auto"]))
    if case != "unsaved":
        yield from look("the saved file afterwards", lambda: bpy.ops.wm.open_mainfile(filepath=exp["file"]))


def run(d):
    a = d.args
    yield from (check if a.get("phase") == "check" else make)(d, a.get("case"), os.path.abspath(a.get("dir")))
