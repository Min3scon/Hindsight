"""Controls for three BAD lines of atk.py."""
import os, sys
T = sys.argv[sys.argv.index("--") + 1]
sys.path[:0] = [T, os.path.join(T, "tests")]
import bpy
from chk_help import C, runtime, say, at, save, opened, nsteps, notes, new, stroke


def five(p):
    ob = new("Cube")
    for s in range(5):
        stroke(ob, s)
    save(at(p))
    return ob


for act in ("nothing", "a stroke", "clear"):
    ob = five("a.blend")
    if act == "a stroke":
        stroke(ob, 9)
    if act == "clear":
        C.view_layer.objects.active = ob
        bpy.ops.hindsight.reset_history('EXEC_DEFAULT')
    bpy.ops.wm.read_homefile(app_template="")
    opened(at("a.blend"))
    n, t = nsteps(), notes()
    bpy.ops.wm.save_mainfile()
    opened(at("a.blend"))
    say(f"5 steps saved, {act}, New File without saving, open again", n >= 5, f"{n} steps, notes {t}; saved and opened again {nsteps()}")
for pause in (False, True):
    ob = five("b.blend")
    if pause:
        runtime.turn_off(C, ob)
    bpy.ops.wm.revert_mainfile()
    ob = bpy.data.objects["Cube"]
    C.view_layer.objects.active = ob
    r = stroke(ob, 9)
    say(f"Revert, paused before {pause}, stroke", nsteps() == 6, f"{nsteps()} of 6; paused now {runtime.is_paused(runtime.obj_uid(ob))}; commit {r}")
ob = five("c.blend")
stroke(ob, 9)
save(at("c2.blend"))
opened(at("c.blend"))
say("5 steps saved, a stroke, Save As, open the first file (no pause)", nsteps() == 5, f"{nsteps()} of 5, notes {notes()}")
os._exit(0)
