"""40 strokes in 20 s on 1M points with Blender's timer: each commit and each tick, both trees in turn, 5 times. Then: killed in the middle of 20 strokes, how many records the journal holds."""
import os, subprocess, sys, time, json, statistics as st
if len(sys.argv) < 2:
    got = {"w": [], "l": []}
    for i in range(5):
        for t, w, e in (("w", os.environ["HS_W"], os.environ["HS_ENG"]), ("l", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            for what in ("20000", "100000", "400000"):
                r = subprocess.run([sys.executable, __file__, what], cwd=w, env=dict(os.environ, PYTHONPATH=w + os.pathsep + e), capture_output=True, text=True)
                l = [x for x in r.stdout.splitlines() if x.startswith("ONE ")]
                print("RESULT", t, what, l[-1] if l else r.stderr[-500:], flush=True)
                if l and what != "kill": got[t].append((what, json.loads(l[-1][4:])["ms"]))
    for what in ("20000", "100000", "400000"):
        for k in ("commit middle", "commit worst", "tick worst", "save"):
            print("RESULT middle", what, k, *(f"{t} {st.median(m[k] for w, m in got[t] if w == what):.2f}" for t in got if got[t]), flush=True)
    sys.exit()
import bpy, hindsight, tempfile
import tests.harness as H
from hindsight.bl import runtime, persistence
from hindsight.core.types import SETTINGS
H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; SETTINGS.raw_steps = 2
kill = sys.argv[1] == "kill"; pts = 400000 if kill else int(sys.argv[1])
bpy.ops.mesh.primitive_grid_add(x_subdivisions=999, y_subdivisions=999); ob = bpy.context.object; H.enter(ob, "SCULPT")
if kill: pts = 190000
C, T = [], []
for s in range(20 if kill else 40):
    t0 = time.perf_counter(); H.fake_stroke(ob, 10 + s, n=pts)
    t = time.perf_counter(); assert H.commit(ob) is not None; C.append((time.perf_counter() - t) * 1e3)
    if kill and s == 19:
        j = persistence._J["journal"]; p = j.path
        from hindsight.core import journal
        data = open(p, "rb").read()                    # what a killed Blender leaves: read before anything else is written
        print("ONE", json.dumps({"file": hindsight.__file__, "py": sys.version.split()[0], "made": 20, "STEP records on disk": data.count(b'"hist"'), "bytes": len(data)}), flush=True); os._exit(0)
    while time.perf_counter() - t0 < (0.1 if kill else 0.5):
        t = time.perf_counter(); runtime.tick(); T.append((time.perf_counter() - t) * 1e3); time.sleep(0.1)
n = sum(not e.is_packed() for e in runtime.history_of(ob).entries)
t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "f.blend")); sv = (time.perf_counter() - t) * 1e3
print("ONE " + json.dumps({"file": hindsight.__file__, "py": sys.version.split()[0], "unpacked": n, "ms": {"commit middle": st.median(C), "commit worst": max(C[1:]), "tick worst": max(T[1:]), "save": sv}}), flush=True); os._exit(0)
