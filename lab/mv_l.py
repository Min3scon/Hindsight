# mv_l.py ours|base : is a change made just before a slider move recorded? File of this version and of 4.2; ways: script (nothing between),
# update (depsgraph updated), push (an undo push too); slider back from the end, forward from the middle
import os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] != "in":
    t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    for f in ("same", "of42"):
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", f], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=850)
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith("ML") or "Error" in l: print(l[:300].replace("ML ", "ML %s " % sys.argv[1], 1), flush=True)
        if "ML END" not in r.stdout: print("ML NOTHING", f, r.returncode, (r.stdout + r.stderr)[-900:])
    sys.exit(0)
sys.path.insert(0, os.getcwd()); sys.path.insert(0, HERE)
import bpy
import tests.harness as H
from hindsight.bl import runtime, datarec, prefs
def tick():
    for _ in range(2): bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
blend = os.path.join(tempfile.mkdtemp(), "scene.blend")
if sys.argv[2] == "same":
    import mv_make
    mv_make.make(blend, tick)
else:
    shutil.copyfile(os.environ["HS_W"] + "/tests/fixtures/other_version/saved_by_42.blend", blend)
D = bpy.data
THINGS = {"colour": (lambda: D.materials["Paint"].diffuse_color[1], lambda v: setattr(D.materials["Paint"], "diffuse_color", (0, v, 0, 1))),
          "place": (lambda: D.objects["O"].location.z, lambda v: setattr(D.objects["O"].location, "z", v)),
          "light": (lambda: D.lights["Its light"].energy, lambda v: setattr(D.lights["Its light"], "energy", v)),
          "modifier": (lambda: D.objects["O"].modifiers["Bevel"].width, lambda v: setattr(D.objects["O"].modifiers["Bevel"], "width", v))}
def keys(): return {(h.uid, e.seq) for h in runtime.reg().all() for e in h.entries}
def n(): return runtime.scrub_info(bpy.context)["len"]
for way in ("script", "update", "quiet"):
    for name, (get, put) in THINGS.items():
        for where in ("back", "forward"):
            H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
            f = os.path.join(tempfile.mkdtemp(), "scene.blend"); [shutil.copy2(blend + x, f + x) for x in ("", ".hindsight") if os.path.exists(blend + x)]
            bpy.ops.wm.open_mainfile(filepath=f); bpy.context.scene.hindsight.use_global = True; tick()
            for q in [*range(n(), -1, -1), *range(n() + 1)]: runtime.goto(bpy.context, q); tick()    # (what a version makes is made)
            if way == "quiet":      # hidden: Blender tells nobody of a change in what it doesn't show
                for x in ("O", "Lamp"): D.objects[x].hide_viewport = True
                bpy.context.view_layer.update(); datarec.finish_operation("Hide")
            if where == "forward": runtime.goto(bpy.context, n() - 1 if way == "quiet" else 6); tick()
            held, pushed = keys(), ""
            put(0.875)
            if way != "script": bpy.context.view_layer.update()
            if way == "push":
                try: pushed = bpy.ops.ed.undo_push(message="x")
                except Exception as x: pushed = str(x)[:60]
            runtime.goto(bpy.context, 0 if where == "back" else n()); tick()
            now, seen = keys(), []
            for q in range(n() + 1):
                runtime.goto(bpy.context, q); tick()
                if name in ("modifier",) and "Bevel" not in D.objects["O"].modifiers: continue
                if abs(get() - 0.875) < 1e-4: seen.append(q)
            print("ML LOST" if not seen else "ML KEPT", sys.argv[2], bpy.app.version_string[:5], way, name, where, "made", len(now - held), "cut", len(held - now), "seen at", seen, "of", n(), pushed, flush=True)
print("ML END"); sys.stdout.flush(); os._exit(0)
