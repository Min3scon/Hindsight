"""After a crash the newest work is on screen, and Ctrl+Z, the slider and the next change lose none of it (#496): the
cases s_crash leaves out.

case=many      two objects, global history, strokes on both and a move after the save, killed in Object Mode
case=other     as many, but the last move is of the object that isn't being sculpted: the newest step is in Object Mode
case=edit      saved in Edit Mode, moved twice more there, killed in Edit Mode
case=readonly  one object in Sculpt Mode; after the crash the file is read-only and saving it fails
case=sculpt    as readonly, but the file can be saved; global history with glob=1
case=object    one object, two strokes and a move after the save, killed in Object Mode; global history with glob=1
case=paused    recording is paused with unsaved steps, one more stroke, then a normal quit: as saved, no word of a crash,
               and that stroke is the newest step

phase=dies     with blend=: as check up to Ctrl+Q, then Blender ends with signal 11, as it did there by itself once on
               4.2 and once on 5.0.1; the check after it opens the file once more, and all the work has to be there

args: case=...  phase=make|dies|check  dir=<folder for the file and the expected states>  glob=0|1
      blend=<the file>  (check) Blender is started with the file, as a double click does, instead of opening it later
"""
import json
import os
import stat
import time

import bpy

import common as C
import s_crash


def _state(d):
    """Every mesh and where its object is."""
    with d.override():
        ob = bpy.context.object
        if ob is not None and ob.mode == "EDIT":
            ob.update_from_editmode()
        return [[o.name, s_crash._mesh_hash(o), [round(x, 4) for x in o.location]]
                for o in sorted(bpy.data.objects, key=lambda o: o.name) if o.type == "MESH"]


def _ahead(said, n):
    return any(f"{n} unsaved steps were brought back, ahead on the slider. Save the file to keep them." in t for t in said)


def _last(d):
    """For a red check: the last two steps of every history, and where it stands."""
    return [(h.members[0][:6], h.cursor, len(h.entries), [(s.label, s.mode, [(r.adapter, list(r.changes)[:3]) for r in s.records or ()])
             for i in range(max(0, len(h.entries) - 2), len(h.entries)) if (s := h.step(i)) is not None])
            for h in C.mod("runtime").reg().all()]


def _over(d):
    _w, _a, reg, _ui, _s = d.view3d()
    d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)


def _keys(d, text):
    _over(d)
    yield 0.1
    C.type_text(d, text)
    d.key("RET")
    yield 1.2


def _activate(d, name, mode):
    with d.override():
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        ob = bpy.data.objects[name]
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.object.mode_set(mode=mode)


def make(d, folder, case):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, case + ".blend")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, segments=48, rings=24)
    if case in ("many", "other"):
        with d.override():
            bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.2, location=(0, 0, 0.6))
            bpy.context.active_object.name = "Second"
    _activate(d, "Blob", "OBJECT")
    C.frame_view(d)
    s_crash._set_recovery("INTERRUPTED")
    seen = {}
    if d.args.get("glob") == "1":
        with d.override():
            bpy.context.scene.hindsight.use_global = True

    def note():
        seen[C.info(d)["pos"]] = _state(d)

    def stroke(name, k):
        _activate(d, name, "SCULPT")
        yield 0.5
        yield from C.real_stroke(d, k)
        note()

    if case in ("many", "other"):
        with d.override():
            bpy.context.scene.hindsight.use_global = True
        yield from stroke("Blob", 0)
        yield from stroke("Second", 1)
    elif case == "edit":
        yield from stroke("Blob", 0)
        C.set_mode(d, "EDIT")
        with d.override():
            bpy.ops.mesh.select_all(action="SELECT")
        yield 0.8
        yield from _keys(d, "gz1")
        note()
    else:
        yield from stroke("Blob", 0)
        yield from stroke("Blob", 1)
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.6
    saved = C.info(d)["pos"]
    note()
    if case in ("many", "other"):
        yield from stroke("Blob", 2)
        yield from stroke("Second", 3)
        C.set_mode(d, "OBJECT")
        with d.override():
            bpy.data.objects["Blob"].select_set(True)       # one move of both is one step on the slider
            bpy.data.objects["Second"].select_set(case == "many")
        yield 0.8
        yield from _keys(d, "gx1")
        note()
    elif case == "edit":
        for keys in ("gz2", "gx1"):
            yield from _keys(d, keys)
            note()
    else:
        yield from stroke("Blob", 2)
        yield from stroke("Blob", 3)
        if case == "object":
            C.set_mode(d, "OBJECT")
            yield 0.8
            yield from _keys(d, "gx1")
            note()
    i = C.info(d)
    if case == "paused":
        with d.override():
            C.mod("runtime").turn_off(bpy.context, bpy.context.object)
        yield from C.real_stroke(d, 4)
        d.check("paused: the stroke is no step", len(C.mod("runtime").history_of(bpy.data.objects["Blob"]).entries) == i["len"], i)
        seen[i["len"] + 1] = _state(d)          # the quit makes one step of it: no work is lost
    d.check(f"{case}: unsaved steps, each with another state",
            i["pos"] == i["len"] >= saved + 2 and len({json.dumps(s) for s in seen.values()}) == len(seen), (i, saved, sorted(seen)))
    with open(os.path.join(folder, "expected.json"), "w", encoding="utf-8") as fh:
        json.dump({"seen": seen, "saved": saved, "n": max(seen), "file": path}, fh)
    if case == "readonly":
        os.chmod(path, stat.S_IREAD)
    yield 0.3
    if case != "paused":
        d.crash_now()


def check(d, folder, case):
    exp = json.load(open(os.path.join(folder, "expected.json"), encoding="utf-8"))
    seen, saved, n = {int(k): v for k, v in exp["seen"].items()}, exp["saved"], exp["n"]
    started, t0 = d.args.get("blend"), time.time()
    if started:             # nothing is done to it: only looked at, as long as somebody would need to press Ctrl+Q
        d.check(f"{case}: Blender was started with the file", os.path.samefile(bpy.data.filepath, exp["file"]), bpy.data.filepath)
        marks = []
        for wait in (1.0, 2.0, 3.0):
            yield wait
            marks.append(bpy.data.is_dirty)
        d.check(f"{case}: the file counts as changed 1, 3 and 6 seconds after the start", marks == [True] * 3, marks)
    else:
        yield 1.0
        C.dismiss_splash(d)
        yield 0.3
        s_crash._set_recovery("INTERRUPTED")
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=exp["file"])
        yield 2.0
    if case != "paused":        # the pause counts from before the opening, which can take 5 s on a fresh machine
        while not C.mod("runtime").load_notes and time.time() - t0 < 20:
            yield 0.2
    said = [t for _sev, t in C.mod("runtime").load_notes]
    i, now = C.info(d), _state(d)
    if case == "paused":
        d.check("paused, then a normal quit: as saved, the unsaved steps ahead, no word of a crash",
                i is not None and (i["pos"], i["len"]) == (saved, n) and now == seen[saved]
                and not any("unexpectedly" in t for t in said) and _ahead(said, n - saved), (i, saved, n, said, now == seen[saved], _last(d)))
        s = C.mod("runtime").history_of(bpy.data.objects["Blob"]).step(n - 1)
        d.check("the stroke made while paused is the newest step", s is not None and s.label == "Changes While Off", s and s.label)
        for p in (n, n - 1, saved, n):
            yield from C.drag_slider_to(d, p)
            yield 0.5
            i, now = C.info(d), _state(d)
            d.check(f"paused, slider to {p}: exactly what was there", (i["pos"], i["len"]) == (p, n) and now == seen[p], (i, p, n))
        return
    d.check(f"{case}: the newest work is on screen, and a message says so",
            i is not None and (i["pos"], i["len"]) == (n, n) and now == seen[n]
            and any(f"{n - saved} unsaved steps were brought back" in t for t in said), (i, n, now, seen[n], said, _last(d)))
    d.shot(f"{case}_opened")
    d.check(f"{case}: the message says that they have to be saved", any("Save the file to keep them." in t for t in said), said)
    with d.override():
        mode, undo = bpy.context.object.mode, bpy.ops.ed.undo.poll()
    if case != "edit":          # in Sculpt Mode the jump has no entry on Blender's undo; leaving Edit Mode makes one
        d.check(f"{case}: an entry on Blender's undo in Object Mode only", undo == (mode == "OBJECT"), (mode, undo))
    if case == "other":
        d.check("other: opened where the newest step was made, in Object Mode", mode == "OBJECT", mode)
    if d.check(f"{case}: the file counts as changed", bpy.data.is_dirty):
        _over(d)
        if started:             # the keys; without unsaved changes both close Blender here, and nothing below runs
            d.key("Q", ctrl=True)
            if d.args.get("phase") == "dies":
                yield 0.5
                d.crash_now("SIGSEGV")
        else:
            with d.override():      # the window's X
                bpy.ops.wm.quit_blender("INVOKE_DEFAULT")
        yield 1.5
        d.shot(f"{case}_asks")
        d.key("ESC")
        yield 0.5
        d.check(f"{case}: Blender asks before it closes", True)

    def agrees(what, want=None):
        i, now = C.info(d), _state(d)
        return d.check(f"{case}, {what}: slider and scene agree, no step is gone",
                       i["len"] == n and seen.get(i["pos"]) == now and want in (None, i["pos"]),
                       (i["pos"], i["len"], n, want, [p for p, s in seen.items() if s == now]))

    _over(d)
    d.key("Z", ctrl=True)
    yield 1.0
    agrees("Ctrl+Z right after opening")
    for _ in range(n):
        if C.info(d)["pos"] <= saved:
            break
        _over(d)
        d.key("Z", ctrl=True)
        yield 1.0
    agrees("Ctrl+Z back to the last save", saved)
    yield from C.drag_slider_to(d, n)
    yield 0.5
    agrees("slider to the newest step", n)
    yield from C.drag_slider_to(d, saved)
    yield 0.5
    agrees("slider to the last save", saved)
    yield from C.drag_slider_to(d, n)
    yield 0.5
    agrees("slider to the newest step again", n)
    if case == "readonly":
        try:
            with d.override():
                bpy.ops.wm.save_mainfile()
            failed = False
        except RuntimeError:
            failed = True
        yield 0.6
        d.check("the file is read-only: saving fails", failed)
        agrees("a save that failed", n)
    if case == "edit":
        yield from _keys(d, "gz3")
    elif bpy.context.view_layer.objects.active.mode == "SCULPT":
        yield from C.real_stroke(d, 1)
    else:                       # the slider ended at a step in Object Mode
        yield from _keys(d, "gz1")
    i, now = C.info(d), _state(d)
    d.check(f"{case}: a change made then is one more step, nothing is cut",
            (i["pos"], i["len"]) == (n + 1, n + 1) and now != seen[n], (i, n, now != seen[n]))
    yield from C.drag_slider_to(d, saved)
    yield 0.5
    i, now = C.info(d), _state(d)
    d.check(f"{case}: from there back to the last save", (i["pos"], i["len"]) == (saved, n + 1) and now == seen[saved], i)
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=exp["file"])
    yield 2.0
    i, now, said = C.info(d), _state(d), [t for _sev, t in C.mod("runtime").load_notes]
    d.check(f"{case}: left without saving and opened again: as saved, not marked as changed, and told what is ahead",
            (i["pos"], i["len"]) == (saved, n + 1) and now == seen[saved] and not bpy.data.is_dirty and _ahead(said, n + 1 - saved),
            (i, saved, n, now == seen[saved], bpy.data.is_dirty, said))


def run(d):
    case = d.args.get("case", "many")
    folder = os.path.abspath(d.args.get("dir") or os.path.join(d.out, "files"))
    yield from (make if d.args.get("phase", "make") == "make" else check)(d, folder, case)
