"""Real files between two systems: writes cross_SYSTEM.zip (one file for each kind and position), opens those of the others."""
import glob, os, sys, tempfile, zipfile
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import runtime
HERE, OUT, D = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_OUT"], tempfile.mkdtemp()
print("RESULT", bpy.app.version_string, hindsight.__file__)
T.KINDS.pop("fluid")
if os.environ["HS_TAG"] == "with":
    for kind, (make, get, name, near, value) in T.KINDS.items():
        for at in (1, T.END):
            T.fresh(); make(); setattr(get(), name, os.sep + "tmp" + os.sep + "a" + os.sep); T.tick(); setattr(get(), near, value); T.tick(); T.slider(at)
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(D, f"{kind.replace(' ', '_')}-{at}.blend"))
            with open(os.path.join(D, f"{kind.replace(' ', '_')}-{at}.blend.txt"), "w") as f: f.write(repr((T.steps(), T.cursors())))
    with zipfile.ZipFile(os.path.join(OUT, f"cross_{sys.platform}.zip"), "w", zipfile.ZIP_DEFLATED) as z:
        for r, _d, fs in os.walk(D):
            for f in fs: z.write(os.path.join(r, f), os.path.relpath(os.path.join(r, f), D))
for z in glob.glob(HERE + "/cross_*.zip"):
    if sys.platform in z: continue
    X = tempfile.mkdtemp(); zipfile.ZipFile(z).extractall(X)
    for f in sorted(glob.glob(X + "/*.blend")):
        H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=f); T.tick()
        was = eval(open(f + ".txt").read()); now = (T.steps(), T.cursors()); bad = [] if now == was else [f"opened made {len(set(now[0]) - set(was[0]))} gone {len(set(was[0]) - set(now[0]))}"]
        for at in (0, T.END, 1, T.END):
            T.slider(at)
            if T.steps() != was[0]: bad.append(f"slider {at}")
        path = getattr(T.KINDS[os.path.basename(f).split("-")[0].replace("_", " ")][1](), T.KINDS[os.path.basename(f).split("-")[0].replace("_", " ")][2])
        print("RESULT cross", os.path.basename(z), os.path.basename(f), ascii(path), bad or "ok", flush=True)
print("RESULT end", flush=True); H.finish()
