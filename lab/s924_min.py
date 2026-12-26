"""The fewest acts of the finding of sign-924: turned slashes plus a change, then the slider. Both trees."""
import os, shutil, subprocess, sys
HERE = os.path.abspath(__file__)
if len(sys.argv) > 2 and sys.argv[1] == "plain":        # Blender without Hindsight in between: opens, changes, saves
    import bpy
    bpy.ops.wm.open_mainfile(filepath=sys.argv[2])
    bpy.data.objects["Cube"].modifiers["a"].frame_start = 9
    bpy.ops.wm.save_mainfile()
    sys.stdout.flush(); os._exit(0)
if "GO" not in os.environ:
    shutil.copy(os.environ["HS_W"] + "/tests/test_bl_other_slashes.py", os.environ["HS_BASE"] + "/tests")
    for tree, w, e in (("new", "HS_W", "HS_ENG"), ("base", "HS_BASE", "HS_BASE_ENG")):
        w, e = os.environ[w], os.environ[e]
        r = subprocess.run([sys.executable, HERE], env=dict(os.environ, GO=tree, PYTHONPATH=w + os.pathsep + e, PYTHONIOENCODING="utf-8"), cwd=w, capture_output=True, text=True, encoding="utf-8", errors="replace")
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith(("RESULT", "Traceback", "AssertionError")): print("SUM", tree, l[:330], flush=True)
    sys.stdout.flush(); os._exit(0)
import bpy, hindsight
import tests.test_bl_other_slashes as T
print("RESULT", hindsight.__file__, bpy.app.version_string)
TURNED, OWN = T.PATHS[0] + "a", T.PATHS[0].replace(T.OTHER, os.sep) + "a"
mod = lambda n="a": bpy.data.objects["Cube"].modifiers[n]
def beside(): mod().frame_start = 9
def other(): mod("b").filepath = "/other/x"
def moved(): bpy.data.objects["Cube"].location = (1, 2, 3)
def scene(): bpy.context.scene.render.resolution_x = 321
READ = {beside: lambda: mod().frame_start, other: lambda: mod("b").filepath, moved: lambda: tuple(bpy.data.objects["Cube"].location), scene: lambda: bpy.context.scene.render.resolution_x}
def case(name, path, act, how):
    T.fresh()
    bpy.ops.mesh.primitive_cube_add()
    for n in ("a", "b") if act is other else ("a",): bpy.context.object.modifiers.new(n, "MESH_CACHE").filepath = path
    bpy.context.scene.render.filepath = path
    T.tick(); bpy.context.scene.frame_end = 77; T.tick()
    if how == "hook": T.reopen(act)
    elif how == "with Hindsight": T.reopen(); act(); bpy.data.objects["Cube"].update_tag(); T.tick()
    else:
        bpy.ops.wm.save_as_mainfile(filepath=T.F)
        subprocess.run([sys.executable, HERE, "plain", T.F], check=True, capture_output=True, env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
        bpy.ops.wm.open_mainfile(filepath=T.F); T.tick()
    want, was, out = READ[act](), T.steps(), []
    n = len(was)
    for at in (0, T.END, 1, 2, T.END):
        T.slider(at)
        now = T.steps()
        if now != was: out.append(f"at {at}: cut {[x[2] for x in was if x not in now]} made {[x[2] for x in now if x not in was]}"); was = now
    print("RESULT", name, "| change", "kept" if READ[act]() == want else f"LOST {want} is {READ[act]()}", "|", out or "no step made or cut", "|", n, "steps", flush=True)
for act in (beside, other, moved, scene):
    for how in ("hook", "with Hindsight"):
        for path, p in ((TURNED, "turned"), (OWN, "own")):
            try: case(f"{act.__name__}, {how}, {p}", path, act, how)
            except Exception as e: print("RESULT", act.__name__, how, p, "ERROR", type(e).__name__, str(e)[:120], flush=True)
case("beside, plain Blender, turned", TURNED, beside, "plain")
print("RESULT end", flush=True); sys.stdout.flush(); os._exit(0)
