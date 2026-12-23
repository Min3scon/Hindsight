"""Throwaway: what marking the file as changed does to Blender's undo and to the preferences, with and without it."""
import os
from types import SimpleNamespace
from unittest import mock

import bpy

import common as C
import s_crash


def look():
    ob = bpy.data.objects["Blob"]
    return [round(ob.location.x, 3), s_crash._mesh_hash(ob)]


def one(d, folder, name, how):
    """how: None, 'mark' or 'push'. Gives the trail of undo and redo."""
    prefs, datarec = bpy.context.preferences, C.mod("datarec")
    e = prefs.edit
    e.use_global_undo = name != "global_off"
    e.undo_steps = {"five": 5, "undo_off": 0}.get(name, 32)
    e.undo_memory_limit = 1 if name == "memory" else 0
    with d.override():
        bpy.ops.wm.read_homefile(app_template="")
    yield 1.0
    C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    yield 0.5
    if name == "sculpt":
        C.set_mode(d, "SCULPT")
        yield 0.5
        for k in range(3):
            yield from C.real_stroke(d, k)
    else:
        for i in range(1, 11):
            with d.override():
                bpy.data.objects["Blob"].location.x = i
                bpy.ops.ed.undo_push(message=str(i))
            yield 0.15
    yield 0.5
    if name == "middle":
        for _ in range(4):
            with d.override():
                bpy.ops.ed.undo()
            yield 0.2
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "mark.blend"))
    yield 0.5
    prefs.is_dirty = name == "prefs_changed"
    before = bpy.data.is_dirty, e.undo_steps, prefs.is_dirty
    with d.override():
        if how == "mark":
            datarec.mark_changed()
        elif how == "push":
            bpy.ops.ed.undo_push(message="Hindsight")
    now = bpy.data.is_dirty, e.undo_steps, prefs.is_dirty
    yield 0.6
    later = bpy.data.is_dirty, e.undo_steps, prefs.is_dirty
    if how == "mark":
        d.check(f"{name}: marked, settings as before", not before[0] and now == later == (True, *before[1:]), (before, now, later))
    trail = [look()]
    for op in (bpy.ops.ed.undo, bpy.ops.ed.redo):
        for _ in range(16):
            with d.override():
                if not op.poll():
                    break
                try:
                    op()
                except RuntimeError as err:
                    trail.append(str(err)[:60])
                    break
            yield 0.2
            trail.append(look())
        trail.append("turn")
    return trail


def run(d):
    folder = os.path.abspath(".tmp/mark")
    os.makedirs(folder, exist_ok=True)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    said = []
    for name in ("plain", "global_off", "memory", "five", "undo_off", "middle", "prefs_changed", "sculpt"):
        without = yield from one(d, folder, name, None)
        with_mark = yield from one(d, folder, name, "mark")
        d.check(f"{name}: the same undo and redo with the mark", without == with_mark, (without, with_mark))
        said.append(f"{name} {len(without)}/{len(with_mark)}")
    pushed = yield from one(d, folder, "plain", "push")
    said.append(f"plain with a push {len(pushed)}")
    prefs, datarec = bpy.context.preferences, C.mod("datarec")
    prefs.edit.undo_steps, prefs.is_dirty = 32, False
    push = mock.Mock(side_effect=RuntimeError("no"))
    fake = SimpleNamespace(data=SimpleNamespace(is_dirty=False), context=bpy.context,
                           ops=SimpleNamespace(ed=SimpleNamespace(undo_push=push)))
    with mock.patch.object(datarec, "bpy", fake):
        datarec.mark_changed()
    d.check("a push that fails: settings as before", push.called and (prefs.edit.undo_steps, prefs.is_dirty) == (32, False),
            (push.called, prefs.edit.undo_steps, prefs.is_dirty))
    d.check("ALL " + ", ".join(said), True)
