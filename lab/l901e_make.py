"""Makes the files for the other systems: made_SYSTEM_VERSION.txt in HS_OUT."""
import base64, io, os, sys, tempfile, zipfile
import tests.harness as H
import bpy
import tests.test_bl_other_slashes as T
b = io.BytesIO(); z = zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED); X = tempfile.mkdtemp()
for kind, (make, get, name, near, value) in T.KINDS.items():
    if kind == "fluid": continue
    for at in (1, T.END):
        T.fresh(); make(); setattr(get(), name, "/tmp/a/".replace("/", os.sep)); T.tick(); setattr(get(), near, value); T.tick(); T.slider(at)
        f = f"{X}/{kind.replace(' ', '_')}-{min(at, 9)}.blend"; bpy.ops.wm.save_as_mainfile(filepath=f)
        z.write(f, os.path.basename(f)); z.writestr(os.path.basename(f) + ".txt", repr((T.steps(), T.cursors())))
z.close(); v = "%d.%d" % bpy.app.version[:2]
open(f"{os.environ['HS_OUT']}/made_{sys.platform}_{v}.txt", "w").write(base64.b64encode(b.getvalue()).decode())
print("RESULT made", sys.platform, v, bpy.context.scene.render.threads, "cores", flush=True); H.finish()
