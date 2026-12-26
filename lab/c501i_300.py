"""lab: 300 strokes without a pause (a tick after each), then a save; both trees in turn, 5 rounds: time, peak memory, jobs waiting. ARG = points a stroke"""
import os, subprocess, sys, time, json, statistics as st
if sys.argv[1] != "one":
    got = {"new": [], "base": []}
    for i in range(5):
        for t, w, e in (("new", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            r = subprocess.run([sys.executable, __file__, "one", sys.argv[1]], cwd=w, env=dict(os.environ, PYTHONPATH=w + os.pathsep + e), capture_output=True, text=True)
            l = [x for x in r.stdout.splitlines() if x.startswith("ONE ")]; print("RESULT", t, l[-1] if l else r.stderr[-500:], flush=True)
            if l: got[t].append(json.loads(l[-1][4:])["m"])
    for k in (got["new"] or got["base"] or [{}])[0]: print("RESULT middle", sys.argv[1], k, *(f"{t} {st.median(m[k] for m in got[t]):.1f}" for t in got if got[t]), flush=True)
    sys.exit()
import bpy, hindsight, tempfile
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import native, step as stepmod
from hindsight.core.types import SETTINGS
mem = lambda k: int(next(x for x in open("/proc/self/status") if x.startswith(k)).split()[1]) / 1024
H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; SETTINGS.raw_steps = 2
bpy.ops.mesh.primitive_grid_add(x_subdivisions=999, y_subdivisions=999); ob = bpy.context.object; H.enter(ob, "SCULPT")
C, T, J, m0, t00 = [], [], [], mem("VmRSS"), time.perf_counter()
for s in range(300):
    H.fake_stroke(ob, 10 + s, n=int(sys.argv[2])); t = time.perf_counter(); assert H.commit(ob) is not None; C.append((time.perf_counter() - t) * 1e3)
    t = time.perf_counter(); runtime.tick(); T.append((time.perf_counter() - t) * 1e3); J.append((runtime.packer.pending(), len(persistence._JW.get("jobs", ()))))
all_s, peak, rss = time.perf_counter() - t00, mem("VmHWM"), mem("VmRSS")
t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "f.blend")); sv = (time.perf_counter() - t) * 1e3
print("ONE " + json.dumps({"file": hindsight.__file__, "api": native.ENGINE.API, "verify": stepmod.VERIFY, "steps": len(runtime.history_of(ob).entries), "m": {"commit middle ms": st.median(C), "commit worst ms": max(C[1:]), "tick middle ms": st.median(T), "tick worst ms": max(T[1:]), "strokes s": all_s, "save ms": sv,
    "peak over start MB": peak - m0, "at the end over start MB": rss - m0, "peak with the save MB": mem("VmHWM") - m0, "packs waiting, most": max(a for a, b in J), "records waiting, most": max(b for a, b in J)}}), flush=True); os._exit(0)
