"""The slider dragged over 40 big strokes, both trees in turn, five times each. RESULT middle: ms for a goto."""
import os, sys, subprocess, statistics as st, time, re
if "--one" in sys.argv:
    tree, n = sys.argv[2], int(sys.argv[3])
    import bpy, hindsight
    import tests.harness as H
    from hindsight.bl import runtime
    from hindsight.core import native
    H.fresh(); ob = H.make_mesh(n, name="W"); H.enter(ob, "SCULPT")
    for s in range(40):
        H.fake_stroke(ob, 10 + s, n=n // 2); assert H.commit(ob) is not None; bpy.context.view_layer.update(); runtime.tick()
    runtime.packer.drain(60); t = []
    for i in list(range(39, 0, -1)) + list(range(2, 41)):
        a = time.perf_counter(); runtime.goto(bpy.context, i); t.append((time.perf_counter() - a) * 1000)
    print("ONE", hindsight.__file__, "api", native.API, "goto", st.median(t), max(t), flush=True); os._exit(0)
env = {k: v for k, v in os.environ.items() if k != "HINDSIGHT_VERIFY"}
for n in ("100000", "400000"):
    R = {"w": [], "l": []}
    for _ in range(5):
        for t, w, e in (("w", env["HS_W"], env["HS_ENG"]), ("l", env["HS_BASE"], env["HS_BASE_ENG"])):
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "--one", w, n], cwd=w, env=dict(env, PYTHONPATH=w + os.pathsep + e), capture_output=True, text=True)
            m = re.search(r"ONE (\S+) api (\d+) goto (\S+) (\S+)", r.stdout)
            if not m: print("RESULT", t, n, "FAILED", (r.stdout + r.stderr)[-300:]); continue
            R[t].append((float(m[3]), float(m[4]))); f = (m[1], m[2])
            if _ == 0: print("RESULT", t, *f, flush=True)
    for i, x in enumerate(("middle", "worst")):
        print("RESULT middle", n, "goto", x, *("%s %.2f" % (t, st.median(v[i] for v in R[t])) for t in R if R[t]), flush=True)
