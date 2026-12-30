# mv_k.py : the shape of the records (field names, no values) of the measuring file, in this Blender
import os, sys, tempfile
W = os.environ["HS_W"]; os.environ.setdefault("BROWSER", "true"); os.environ["BLENDER_USER_RESOURCES"] = tempfile.mkdtemp()
sys.path[:0] = [W, os.path.dirname(os.path.abspath(__file__))]; os.chdir(W)
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
import bpy, mv_make
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
mv_make.make(tempfile.mkdtemp() + "/a.blend", lambda: None)
def shape(v, d=0):
    if isinstance(v, dict): return "{%s}" % ", ".join("%s%s" % (str(k)[:24], (":" + shape(x, d + 1)) if isinstance(x, (dict, list, tuple)) and d < 5 else "") for k, x in list(v.items())[:14])
    if isinstance(v, (list, tuple)): return "[%d %s]" % (len(v), next((shape(x, d + 1) for x in v if isinstance(x, (dict, list, tuple)) and x), ""))
    return "."
for n in ("O", "Scene", "Sun"):
    ob = bpy.data.objects.get(n) or bpy.context.scene
    for (a, p), v in datarec.capture(ob).items():
        if isinstance(v, dict) and v: print("ML SHAPE", bpy.app.version_string[:3], n, a, p[:30], shape(v)[:900])
os._exit(0)
