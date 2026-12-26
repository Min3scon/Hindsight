"""Both trees in turn, five times: a stroke on 1M faces (small, big), 100 quick operations, the timer's worst tick, 1,000 strokes' unpacked steps."""
import os, subprocess, sys, time, json, statistics as st
if len(sys.argv) < 2 or sys.argv[1] != "one":
    got = {"w": [], "l": []}
    for i in range(5):
        for t, w, e in (("w", os.environ["HS_W"], os.environ["HS_ENG"]), ("l", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            r = subprocess.run([sys.executable, __file__, "one"], cwd=w, env=dict(os.environ, PYTHONPATH=w + os.pathsep + e), capture_output=True, text=True)
            l = [x for x in r.stdout.splitlines() if x.startswith("ONE ")]
            print("RESULT", t, l[-1] if l else r.stderr[-600:], flush=True)
            if l: got[t].append(json.loads(l[-1][4:])["ms"])
    for k in (got["w"][0] if got["w"] else ()): print("RESULT middle", k, *(f"{t} {st.median(x[k] for x in got[t]):.2f}" for t in got if got[t]), flush=True)
    sys.exit()
import numpy as np, bpy, hindsight
import tests.harness as H
from hindsight.bl import runtime, datarec
from hindsight.core.types import SETTINGS
def tick():
    t = time.perf_counter(); runtime.tick(); return (time.perf_counter() - t) * 1e3
def strokes(ob, n, pts, pause):
    r, worst = [], 0.0
    for s in range(n):
        H.fake_stroke(ob, 10 + s, n=pts); t = time.perf_counter(); assert H.commit(ob) is not None; r.append((time.perf_counter() - t) * 1e3)
        if pause: time.sleep(0.35)
        worst = max(worst, tick())
    return st.median(r), worst
H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; SETTINGS.raw_steps = 2; o = {}
ob = H.make_mesh(1000 * 1000, name="W"); H.enter(ob, "SCULPT")
for name, pts in (("20k", 20000), ("400k", 400000)): o["stroke " + name], o["worst tick " + name] = strokes(ob, 8, pts, True)
H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; SETTINGS.raw_steps = 2
ob = H.make_mesh(20000, name="S"); H.enter(ob, "SCULPT")
t = time.perf_counter(); strokes(ob, 100, 200, False); o["100 quick"] = (time.perf_counter() - t) * 1e3
strokes(ob, 1000, 200, False); o["unpacked after 1000"] = sum(not e.is_packed() for e in runtime.history_of(ob).entries)
print("ONE " + json.dumps({"file": hindsight.__file__, "faces": len(ob.data.polygons), "py": sys.version.split()[0], "ms": o}), flush=True); os._exit(0)
