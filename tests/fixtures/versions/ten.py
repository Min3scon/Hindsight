"""Throwaway: ten tries by a careless user, in files of older versions: ten.py FIXTURES"""
import os, shutil, sys, tempfile, traceback
sys.path.insert(0, os.getcwd())
import bpy
import hindsight, tests.harness as H
from hindsight.bl import datarec, runtime
print("USES", hindsight.__file__, bpy.app.version_string)
C, T = bpy.context, tempfile.mkdtemp(); V = T + "/files"; shutil.copytree(sys.argv[-1], V)     # its own copy
KEEP = T + "/keep"; shutil.copytree(V, KEEP)
FILES = [V + "/versions/4.2_kept.blend", V + "/versions/4.2_moves.blend", V + "/beta2/rich/scene.blend"]
steps = lambda: {e.seq for h in runtime.reg().histories.values() for e in h.entries}
def n():
    if runtime.use_global(C): return len(runtime._groups(runtime._visible_uids()))
    h = runtime.history_of(C.view_layer.objects.active); return len(h.entries) if h else 0
def go(g, final=True): runtime.goto(C, max(0, min(g, n())), final); C.view_layer.update()
def rest(label="Select"): C.view_layer.update(); datarec.finish_operation(label)
def ob(): return C.view_layer.objects.active
def opened(p):
    bpy.ops.wm.open_mainfile(filepath=p); m = [o for o in C.view_layer.objects if o.type == "MESH"]
    C.view_layer.objects.active = bpy.data.objects.get("Head") or m[0]; C.view_layer.update(); return steps()
def saved(name): p = os.path.join(T, name + ".blend"); bpy.ops.wm.save_as_mainfile(filepath=p); return p
def move(o, x=7.25): o.location.x += x; rest("Move")
# each returns how many new steps are right (None: any number)
def fast_drag():
    for g in [*range(n(), -1, -1), *range(n()), 0, n(), 1, 3, 2]: go(g, False)
    go(1); rest(); return 0
def everything_off_no_change():
    datarec.set_file_tracked(False); go(1); datarec.set_file_tracked(True); rest(); return 0
def pause(on):
    (runtime.turn_off if on else runtime.turn_on)(C, ob())
def pause_no_change(): go(1); pause(True); rest(); pause(False); rest(); return 0
def pause_and_move(): go(1); pause(True); ob().location.x += 3; rest(); pause(False); rest(); return None
def rename_to_the_same(): go(1); ob().name = ob().name; rest("Rename"); return 0
def save_in_the_middle():
    go(1); rest(); p = saved("mid"); a = steps(); b = opened(p); rest(); assert a <= b, f"{len(a)} steps saved, {len(b)} opened"; go(n()); rest(); return None
def undo_after_a_jump():
    bpy.ops.ed.undo_push(message="a"); go(1); rest(); bpy.ops.ed.undo_push(message="b"); bpy.ops.ed.undo(); rest(); go(1); rest(); return 0
def paused_move():
    datarec.set_file_tracked(False); go(1); ob().location.x += 3; datarec.set_file_tracked(True); rest(); return None
def rename_in_the_middle(): go(1); ob().name = "Other name \u00e9"; rest("Rename"); go(n()); go(0); rest(); return 1
def same_place_twice():
    for g in (1, 1, 0, 0, n(), n(), 1): go(g); rest(); rest()
    return 0
def edit_mode():
    go(1); bpy.ops.object.mode_set(mode="EDIT"); go(2); go(0); go(n())
    if ob().mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    rest(); return 0
def global_off_and_on():
    runtime.set_global(C, False); go(1); rest(); go(0); go(n()); rest(); runtime.set_global(C, True); go(1); rest(); return 0
def other_file_between():
    a = opened(FILES[1]); go(1); rest(); assert steps() == a, "the other file's steps"
    p = CUR[0]; b = opened(p); go(1); rest(); assert steps() == b, "back in the first file"; return 0
def value_set_back():
    go(1); x = ob().location.x; ob().location.x = x + 2; ob().location.x = x; rest(); move(ob()); ob().location.x = x; rest("Move back"); return 2
CUR, out = [""], []
for t in (fast_drag, save_in_the_middle, undo_after_a_jump, paused_move, rename_in_the_middle, everything_off_no_change, pause_no_change, pause_and_move, rename_to_the_same, same_place_twice, edit_mode, global_off_and_on, other_file_between, value_set_back):
    for p in FILES:
        CUR[0] = p; r = "ok"
        try:
            H.fresh(); shutil.rmtree(V); shutil.copytree(KEEP, V); had = opened(p); right = t(); now = steps(); lost, new = had - now, now - had
            if lost: r = f"LOST {len(lost)} of {len(had)}, {len(new)} new"
            elif right is not None and len(new) != right: r = f"NEW {len(new)}, not {right}"
            else:
                for g in (*range(n(), -1, -1), n()): go(g); rest()
                if steps() != now: r = f"AFTERWARDS {len(now)} became {len(steps())}"
        except Exception: r = "ERROR " + traceback.format_exc()[-260:].replace("\n", " / ")
        out.append((t.__name__, os.path.basename(p)[:8], r))
print("OUTCOMES ten", bpy.app.version_string, os.path.basename(os.getcwd()), sum(r == "ok" for *_x, r in out), "of", len(out), "ok;", [o for o in out if o[2] != "ok"])
