"""A keyed modifier value, a slider jump back, a frame change, then a real operation: is the keyed value a step, are steps ahead cut?"""
import os, subprocess, sys, time
if len(sys.argv) == 1:
    for side, w, e in (("new", "HS_W", "HS_ENG"), ("base", "HS_BASE", "HS_BASE_ENG")):
        for glob in ("own", "glob"):
            for op in ("none", "select", "move", "other", "stroke", "nojump", "stay"):
                q = subprocess.run([sys.executable, __file__, glob, op], env=dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[e]), cwd=os.environ[w], capture_output=True, text=True, errors="replace")
                print("\n".join(l for l in q.stdout.splitlines() if l.startswith("RESULT")).replace("RESULT", f"RESULT {side}") or f"RESULT {side} {glob} {op} NOTHING exit {q.returncode} " + " / ".join(q.stderr.splitlines()[-3:])[:300], flush=True)
    sys.exit()
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
C, D, (glob, op) = bpy.context, bpy.data, sys.argv[1:3]


def tick(n=8):                         # as the timer: changes of values are recorded when they have settled
    for _ in range(n):
        time.sleep(0.1); C.view_layer.update(); runtime._tick_once(); datarec.tick()


def steps():
    return {e.seq: (e.meta.get("label"), sorted(c for r in h.step(i).records for c in r.changes)[:3]) for h in runtime._REG.histories.values() for i, e in enumerate(h.entries)}


def act(label, f):                    # an operation as Blender runs it: its undo push, then the timer
    f(); C.view_layer.update(); bpy.ops.ed.undo_push(message=label)
    if label != "Thickness":          # datarec.tick's own call for an operation that ended (no list of them without a window); a setting clicked is no operation
        datarec.finish_operation(label, select_only=label == "Select", topology=label != "Move")
    tick()


H.fresh()
prefs.FORCE["record_scope"] = "EVERYTHING"
C.scene.hindsight.use_global = glob == "glob"
bpy.ops.mesh.primitive_cube_add(); a = C.object; a.name = "A"
bpy.ops.object.modifier_add(type="BEVEL"); bpy.ops.object.modifier_add(type="SOLIDIFY")
C.scene.frame_set(1); tick(); datarec.set_file_tracked(True); tick()


def keys():
    for f, w in ((1, 0.25), (11, 1.25)):
        a.modifiers[0].width = w; a.modifiers[0].keyframe_insert("width", frame=f)
    C.scene.frame_set(1)


act("Keys", keys)
act("Move", lambda: bpy.ops.transform.translate(value=(1, 0, 0)))
act("Move", lambda: bpy.ops.transform.translate(value=(0, 1, 0)))
h = runtime.history_of(a); end = h.cursor
if op != "nojump":
    (runtime.global_goto if glob == "glob" else runtime.goto)(C, (len(runtime._groups(runtime._visible_uids())) if glob == "glob" else end) - 1, True); tick()
was, at = steps(), h.cursor
C.scene.frame_set(1 if op == "stay" else 6); tick()
a = D.objects["A"]
mid = steps()
if op in ("select", "stay"):
    act("Select", lambda: bpy.ops.object.select_all(action="SELECT"))
elif op in ("move", "nojump"):
    act("Move", lambda: bpy.ops.transform.translate(value=(0, 0, 1)))
elif op == "other":
    act("Thickness", lambda: setattr(a.modifiers[1], "thickness", 0.5))
elif op == "stroke":
    def dent():
        a.data.vertices[0].co.x += 0.3; a.data.update()
    act("Stroke", dent)
now = steps()
print("RESULT", glob, op, f"| cursor {end}->{at} of {end}, width at 6 {a.modifiers[0].width:.2f} | by the frame change: lost {len(set(was) - set(mid))} new {[mid[s] for s in mid if s not in was]}",
      f"| by the operation: lost {len(set(mid) - set(now))} new {[now[s] for s in now if s not in mid]}")
