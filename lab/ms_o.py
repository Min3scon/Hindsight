# ms_o.py STEPS PAIRS : a file saved by the main line, opened by ours with and without the three stamps, three times each, in turns
import os, subprocess, sys, tempfile, time
if sys.argv[1] != "in":
    f = tempfile.mkdtemp() + "/scene.blend"

    def go(tree, *a):
        t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if tree == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
        e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", *a], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=1500)
        L = [l[3:] for l in r.stdout.splitlines() if l.startswith("ML ")]
        return L[-1] if L else "NOTHING " + (r.stdout + r.stderr)[-400:].replace("\n", " / ")
    print("ML made", sys.argv[1:], go("base", "make", f, *sys.argv[1:]), flush=True)
    got = {"with": [], "without": []}
    for _ in range(3):
        for k in got: got[k].append(go("ours", k, f))
    for k in got: print("ML", k, got[k], flush=True)
    a, b = (min(float(x.split()[0]) for x in got[k]) for k in ("with", "without"))
    print("ML RATIO %.3f" % (a / b)); sys.exit(0)
sys.path.insert(0, os.getcwd())
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
C, D, mode, f = bpy.context, bpy.data, sys.argv[2], sys.argv[3]
if mode == "make":
    n, pairs = int(sys.argv[4]), int(sys.argv[5])
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True; obs = []
    for i in range(10):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, location=(3 * i, 0, 0)); o = C.object; obs.append(o)
        if i < pairs: q = o.copy(); C.collection.objects.link(q); q.location.y = 4; obs.append(q)
    datarec.set_file_tracked(True); runtime._tick_once(); datarec.finish_operation("Start")
    for i in range(n):
        o = obs[i % len(obs)]; C.view_layer.objects.active = o
        if i % 2: o.data.vertices[i % 50].co.z += 0.1; o.data.update()
        else: o.location.x += 0.1
        C.view_layer.update(); runtime._tick_once(); datarec.finish_operation("Step")
    bpy.ops.wm.save_as_mainfile(filepath=f)
else:
    spent = {}
    for k in ("stamp_old", "stamp_copies", "stamp_values"):
        def timed(*a, k=k, was=getattr(datarec, k)):
            t = time.perf_counter()
            try: return was(*a)
            finally: spent[k] = spent.get(k, 0) + time.perf_counter() - t
        setattr(datarec, k, timed if mode == "with" else lambda *a: None)
    H.fresh(); t = time.perf_counter(); bpy.ops.wm.open_mainfile(filepath=f); t = time.perf_counter() - t
    print("ML %.3f" % t, {k: round(v, 4) for k, v in spent.items()}, end=" ")
hs = runtime.reg().all()
print(("ML " if mode == "make" else "") + "steps %d lists %d members %s" % (sum(len(h.entries) for h in hs), len(hs), max([len(h.members) for h in hs] or [0])))
sys.stdout.flush(); os._exit(0)
