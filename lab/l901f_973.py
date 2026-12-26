"""#973: which values are in the steps an older version's file gets as it opens. Files made on this system."""
import base64, collections, glob, io, os, sys, tempfile, zipfile
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import runtime
def leaves(o, n, at):
    if isinstance(o, dict) and isinstance(n, dict): return [x for k in {**o, **n} for x in leaves(o.get(k, "NONE"), n.get(k, "NONE"), f"{at}.{k}")]
    return [] if o == n else [(at, ascii(o)[:40], ascii(n)[:40])]
print("RESULT", bpy.app.version_string, hindsight.__file__)
for z in sorted(glob.glob(os.path.dirname(os.path.abspath(__file__)) + f"/made_{sys.platform}_*.txt")):
    ver = os.path.basename(z)[5:-4].split("_")[1]
    if tuple(map(int, ver.split("."))) >= bpy.app.version[:2]: continue
    X = tempfile.mkdtemp(); zipfile.ZipFile(io.BytesIO(base64.b64decode(open(z).read()))).extractall(X)
    f = sorted(glob.glob(X + "/render*.blend"))[0]
    H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.open_mainfile(filepath=f); T.tick()
    was = {(u, q) for u, q, _l in eval(open(f + ".txt").read())[0]}
    for h in runtime.reg().histories.values():
        for e in h.entries:
            if (h.uid, str(e.meta.get("seq"))) in was: continue
            for r in e.records:
                ls = [x for v in vars(r).values() if isinstance(v, dict) for k, t in v.items() if isinstance(t, tuple) and len(t) == 2 for x in leaves(*t, str(k))] if hasattr(r, "__dict__") else [("?", type(r).__name__, str(getattr(r, "__slots__", "")))]
                new, gone = [a for a, o, _n in ls if o == ascii("NONE")], [a for a, _o, n in ls if n == ascii("NONE")]
                both = [x for x in ls if x[0] not in new and x[0] not in gone]
                print("RESULT 973", ver, "step", e.meta.get("label"), type(r).__name__, "BOTH", both[:12], flush=True)
                print("RESULT 973", ver, "  NEW", len(new), " ".join(new)[:330], flush=True)
                print("RESULT 973", ver, "  GONE", len(gone), " ".join(gone)[:330], flush=True)
H.finish()
