"""One file under two core counts (Linux, a shim for sysconf): every recorded value that differs."""
import json, os, subprocess, sys, tempfile
if len(sys.argv) == 1:
    X = tempfile.mkdtemp(); open(X + "/s.c", "w").write('#define _GNU_SOURCE\n#include <dlfcn.h>\n#include <stdlib.h>\n#include <unistd.h>\nlong sysconf(int n){static long(*r)(int);if(!r)r=dlsym(RTLD_NEXT,"sysconf");if(n==_SC_NPROCESSORS_ONLN||n==_SC_NPROCESSORS_CONF)return atol(getenv("CORES"));return r(n);}')
    subprocess.check_call(["gcc", "-shared", "-fPIC", "-o", X + "/s.so", X + "/s.c", "-ldl"]); bad = 0
    for mode, cores in (("save", "2"), ("open2", "2"), ("open6", "6")):
        r = subprocess.run([sys.executable, __file__, mode, X], env={**os.environ, "LD_PRELOAD": X + "/s.so", "CORES": cores}, capture_output=True, text=True)
        print("\n".join(l for l in r.stdout.splitlines() if l.startswith("RESULT")) or r.stderr[-600:], flush=True); bad |= "made 0 gone 0" not in r.stdout and mode != "save"
    a, b = (json.load(open(f"{X}/{m}.json")) for m in ("open2", "open6"))
    print("RESULT recorded values", len(a), "differ with the cores:", [(k, a.get(k), b.get(k)) for k in sorted({*a, *b}) if a.get(k) != b.get(k)][:12], flush=True); sys.exit(bad)
import tests.harness as H
import bpy
import tests.test_bl_other_slashes as T
from hindsight.bl import datarec
mode, X = sys.argv[1:]
def leaves(o, at, out):
    if isinstance(o, (dict, list, tuple)):
        for k, v in (o.items() if isinstance(o, dict) else enumerate(o)): leaves(v, f"{at}.{k}", out)
    else: out[at] = repr(o)[:80]
if mode == "save":
    T.fresh()
    try: bpy.ops.preferences.addon_enable(module="cycles")
    except Exception as e: print("RESULT no cycles", e)
    bpy.ops.mesh.primitive_cube_add(); bpy.ops.object.light_add(); bpy.ops.object.camera_add(); w = bpy.data.worlds.new("w"); bpy.context.scene.world = w; m = bpy.data.materials.new("m"); bpy.data.objects["Cube"].data.materials.append(m)
    T.tick(); bpy.context.scene.render.resolution_x = 640; T.tick(); bpy.ops.wm.save_as_mainfile(filepath=X + "/a.blend"); open(X + "/s.txt", "w").write(repr(T.steps()))
    print("RESULT saved", bpy.context.scene.render.threads, "cores, cycles", hasattr(bpy.context.scene, "cycles")); H.finish()
H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.ops.wm.open_mainfile(filepath=X + "/a.blend"); T.tick(); was = eval(open(X + "/s.txt").read()); out = {}
for i in [*bpy.data.scenes, *bpy.data.objects]: leaves(datarec.capture(i), i.name, out)
json.dump(out, open(f"{X}/{mode}.json", "w"))
print("RESULT opened with", bpy.context.scene.render.threads, "cores: made", len(set(T.steps()) - set(was)), "gone", len(set(was) - set(T.steps())), flush=True); H.finish()
