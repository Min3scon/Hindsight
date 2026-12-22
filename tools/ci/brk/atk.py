"""Attacks on #328 + #350 that chk-saves did not try. argv: tree folder. Prints ok/BAD per check."""
import os, sys, stat, traceback
T = sys.argv[sys.argv.index("--") + 1]
sys.path[:0] = [T, os.path.join(T, "tests")]
import bpy
import chk_help as K
from chk_help import H, C, runtime, say, at, save, opened, nsteps, notes, crash, new, stroke, walk, paused


def rec(steps=5, name="Cube"):
    ob = new(name); st = [H.snapshot(ob)]
    for s in range(steps):
        stroke(ob, s); st.append(H.snapshot(ob))
    return ob, st


def more(ob, st, *seeds):
    for s in seeds:
        stroke(ob, s); st.append(H.snapshot(ob))


def judge(tag, st, want=None, name="Cube"):
    n = len(st) - 1 if want is None else want
    ob = bpy.data.objects.get(name)
    got = nsteps()
    where = [i for i, s in enumerate(st) if ob and K.same(H.snapshot(ob), s)]
    bad = walk(ob, st) if got == len(st) - 1 else "not walked"
    say(tag, got == n and not bad, f"{got} of {n} steps, opened at {where}, wrong {bad}, notes {notes()}")


def pwork(pos=3):
    ob, st = paused(5, pos)
    H.enter(ob, "SCULPT"); H.fake_stroke(ob, 77, n=60)
    return ob, st + [H.snapshot(ob)]


def op(name, ob):
    C.view_layer.objects.active = ob
    getattr(bpy.ops.hindsight, name)('EXEC_DEFAULT')


def clear_then_crash():
    ob, st = rec(); p = at("c1.blend"); save(p)
    op("reset_history", ob); a = nsteps()
    st2 = [H.snapshot(ob)]; more(ob, st2, 50, 51)
    crash(p, "c1x.blend")
    say("clear, 2 strokes, crash: something for the 2 strokes", nsteps() in (2, 7) or bool(notes()), f"{a} after clear; {nsteps()} steps, {notes()}")
    if nsteps() == 7: judge("clear, 2 strokes, crash: all 7", st + st2[1:])
    if nsteps() == 2: judge("clear, 2 strokes, crash: the 2", st2)


def delete_past_then_crash():
    ob, st = rec(); p = at("d1.blend"); save(p)
    runtime.goto(C, 3); op("delete_past", ob); a = nsteps(); runtime.goto(C, a)
    more(ob, st, 50); crash(p, "d1x.blend")
    say("delete earlier, stroke, crash", nsteps() in (3, 6) or bool(notes()), f"{a} after delete; {nsteps()} steps, {notes()}")
    if nsteps() == 6: judge("delete earlier, stroke, crash: all 6", st)
    if nsteps() == 3: judge("delete earlier, stroke, crash: the 3", st[-4:])


def clear_never_saved_reopen():
    ob, st = rec(); p = at("c2.blend"); save(p); op("reset_history", ob)
    bpy.ops.wm.read_homefile(app_template=""); opened(p); judge("clear, no save, New File, reopen: the 5 are in the file", st)


def save_copy_paused():
    ob, st = pwork(); p = at("s1.blend"); save(p, copy=True)
    runtime.turn_on(C, ob); judge("Save Copy while paused mid, resume", st)
    opened(p); judge("Save Copy while paused mid: the copy", st)


def save_as_paused_then_crash():
    ob, st = rec(); p, q = at("a1.blend"), at("a2.blend"); save(p); old = list(st)
    runtime.goto(C, 3); runtime.turn_off(C, ob)
    H.fake_stroke(ob, 77, n=60); st.append(H.snapshot(ob)); save(q)
    runtime.turn_on(C, ob); more(ob, st, 60); crash(q, "a2x.blend"); judge("Save As while paused, resume, stroke, crash: the new file", st)
    opened(p); judge("Save As while paused: the old file", old)


def incremental():
    ob, st = pwork(); p = at("inc1.blend"); save(p); runtime.turn_on(C, ob); more(ob, st, 60)
    bpy.ops.wm.save_mainfile(incremental=True); q = bpy.data.filepath; more(ob, st, 61)
    crash(q, "incx.blend"); judge("incremental save, stroke, crash", st)
    opened(p); judge("incremental save: the first file", st[:7])


def read_only_paused():
    ob, st = rec(); p = at("ro.blend"); save(p); runtime.goto(C, 3); runtime.turn_off(C, ob)
    H.fake_stroke(ob, 77, n=60); st.append(H.snapshot(ob)); os.chmod(p, stat.S_IREAD)
    try: bpy.ops.wm.save_mainfile(); said = "saved?!"
    except RuntimeError as e: said = str(e)[:80]
    runtime.turn_on(C, ob); judge(f"read-only file, save while paused fails ({said}), resume", st)
    more(ob, st, 60); q = at("ro2.blend"); save(q); opened(q); judge("then Save As", st)
    os.chmod(p, stat.S_IWRITE); opened(p); judge("the read-only file", st[:6])


def revert_paused():
    ob, st = rec(); p = at("rv.blend"); save(p); runtime.goto(C, 3); runtime.turn_off(C, ob); H.fake_stroke(ob, 77, n=60)
    bpy.ops.wm.revert_mainfile(); judge("Revert while paused with work", st)
    ob = bpy.data.objects["Cube"]; runtime.goto(C, 5); more(ob, st, 60); judge("Revert, then a stroke", st)


def rename_paused():
    ob, st = pwork(); ob.name = "Renamed"; runtime.turn_on(C, ob); judge("rename while paused, resume", st, name="Renamed")
    p = at("rn.blend"); save(p); opened(p); judge("rename while paused, saved, reopened", st, name="Renamed")


def duplicate_paused():
    ob, st = pwork(); H.enter(ob, "OBJECT"); d = ob.copy(); d.data = ob.data.copy(); C.collection.objects.link(d)
    C.view_layer.objects.active = ob; H.enter(ob, "SCULPT"); runtime.turn_on(C, ob)
    h = runtime.history_of(ob); n = len(h.entries) if h else 0
    say("duplicate while paused, resume the original", n == 6 and not walk(ob, st), f"{n} of 6")


for f in (clear_then_crash, delete_past_then_crash, clear_never_saved_reopen, save_copy_paused, save_as_paused_then_crash,
          incremental, read_only_paused, revert_paused, rename_paused, duplicate_paused):
    try: f()
    except Exception: say(f"{f.__name__} CRASHED", False, "|".join(traceback.format_exc().splitlines()[-4:]))
os._exit(0)
