"""lab part TREE: what the opening of a file writes on Linux: every step it makes, its label and what it holds."""
import os, shutil, subprocess, sys
if len(sys.argv) == 2:
    e = os.environ
    for tag, tree, eng in (("new", e["HS_W"], e["HS_ENG"]), ("base", e["HS_BASE"], e["HS_BASE_ENG"])):
        r = subprocess.run([sys.executable, os.path.abspath(__file__), tag, os.path.join(e["HS_W"], "tests", "fixtures", "older-blender")], capture_output=True, text=True, env={**e, "PYTHONPATH": tree + os.pathsep + eng}, cwd=e["HS_OUT"])
        print("\n".join(l for l in r.stdout.splitlines() if l.startswith("RESULT")) or "BAD " + (r.stdout + r.stderr)[-1500:], flush=True)
    sys.exit()
import tests.harness as H, bpy, hindsight
from hindsight.bl import datarec, prefs, runtime
tag, FIX = sys.argv[1:]
print("RESULT", tag, bpy.app.version_string, hindsight.__file__)
def look():
    datarec.tick(flush=True)
    for x in (*bpy.data.objects, *bpy.data.scenes, *bpy.data.materials): x.update_tag()
    bpy.context.view_layer.update(); datarec.tick(flush=True)
def all_(): return {(h.uid, e.seq): (h, e) for h in runtime.reg().histories.values() for e in h.entries}
def show(what, was):
    now = all_(); print("RESULT", tag, what, "steps", len(was), "->", len(now), "lost", len(was.keys() - now.keys()))
    for k in sorted(now.keys() - was.keys(), key=lambda k: k[1]):
        h, e = now[k]; st = e.step or h.step(h.entries.index(e))
        ch = [f"{r.adapter}.{p}={str(v)[:110]}" for r in getattr(st, "records", ()) or () for p, v in r.changes.items()]
        print("RESULT  ", tag, k, repr(e.meta.get("label")), "kind", e.meta.get("kind"), "n", len(ch), " | ".join(ch[:3])[:380])
for name in ("moves", "light", "sculpt"):
    for jump in (False, True):
        f = os.path.abspath(f"{tag}_{name}_{jump}.blend"); shutil.copy(os.path.join(FIX, name + "_global.blend"), f)
        H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.ops.wm.open_mainfile(filepath=f)
        was = all_(); look(); show(f"{name} first open", was); was = all_()
        if jump: runtime.global_goto(bpy.context, 0); look(); show(f"{name} slider to 0", was); was = all_()
        bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f)
        show(f"{name} jump={jump} opened again", was); was = all_(); look(); show(f"{name} jump={jump} looked", was)
sys.stdout.flush(); os._exit(0)
