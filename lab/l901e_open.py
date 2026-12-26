"""Opens the files other systems made (made_SYSTEM_VERSION.txt, base64)."""
import base64, glob, io, os, sys, tempfile, zipfile
FLUID = 'fluid' in sys.argv
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import datarec
said, plain = [], datarec._diff
def leaves(o, n, at):
    if isinstance(o, dict) and isinstance(n, dict): return [x for k in {**o, **n} for x in leaves(o.get(k, "NONE"), n.get(k, "NONE"), f"{at}.{k}")]
    return [] if o == n else [f"{at}: {ascii(o)[:50]} -> {ascii(n)[:50]}"]
def loud(*a, **k):
    r = plain(*a, **k)
    if r: said.extend(x for k, (o, n) in r.items() for x in leaves(o, n, k[-1]) if x not in said)
    return r
datarec._diff = loud
print("RESULT", bpy.app.version_string, hindsight.__file__)
n = bad_n = turned_n = 0
for z in sorted(glob.glob(os.path.dirname(os.path.abspath(__file__)) + "/made_*.txt")):
    system, ver = os.path.basename(z)[5:-4].split("_")
    if tuple(map(int, ver.split("."))) > bpy.app.version[:2]: continue
    X = tempfile.mkdtemp(); zipfile.ZipFile(io.BytesIO(base64.b64decode(open(z).read()))).extractall(X)
    bads = []
    for f in sorted(glob.glob(X + "/*.blend")):
        if ("fluid" in os.path.basename(f)) != FLUID: continue
        said.clear()
        base = os.path.basename(f); kind = base.split("-")[0].replace("_", " "); _m, get, name, near, value = T.KINDS[kind]
        H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=f); T.tick(); at_open = list(said)
        was, places = eval(open(f + ".txt").read()); bad = []
        if T.steps() != was: bad.append(f"opened: made {len(set(T.steps()) - set(was))} gone {len(set(was) - set(T.steps()))}")
        if T.cursors() != places: bad.append("the slider moved")
        for at in (0, T.END, 1, T.END, 2, T.END):
            T.slider(at)
            if T.steps() != was: bad.append(f"slider {at}: made {len(set(T.steps()) - set(was))} gone {len(set(was) - set(T.steps()))}")
        try: p = getattr(get(), name)
        except Exception as e: p = "gone " + str(e)
        other = "/" if system != "win32" else "\\"
        if p.replace("\\", "/") != "/tmp/a/" or p[:4] == "gone" or getattr(get(), near) != value: bad.append(f"values {p!a} ")
        n += 1; bad_n += bool(bad); turned_n += other not in p
        if bad: bads.append((base, bad[:2], at_open[:9]))
    print("RESULT cross", system, "own" if system == sys.platform else "other", ver, "ok" if not bads else f"{len(bads)} bad, first {bads[0]}", flush=True)
print("RESULT end files", n, "bad", bad_n, "paths Blender turned", turned_n, flush=True); H.finish()
