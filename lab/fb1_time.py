"""fb1_time.py: one Ctrl+Z at the end of the slider, 300,000 and 1 million points, both trees in turn, five times"""
import os, statistics, subprocess, sys
if len(sys.argv) > 1 and sys.argv[1] == "in":
    import time
    tree, n, own = sys.argv[2], int(sys.argv[3]), sys.argv[4] == "1"
    sys.path[:0] = [tree]
    import bpy, numpy as np, hindsight, tests.harness as H
    from tests import t1_gate_lib as L
    from tests.t1_real_undo import RealUndo
    from tests.test_bl_evening_rest import look
    from hindsight.bl import datarec, prefs, runtime
    assert os.path.normcase(os.path.realpath(hindsight.__file__)).startswith(os.path.normcase(os.path.realpath(tree)))
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(int(n ** 0.5), name="O"); bpy.context.view_layer.update(); L.track_all(); datarec.finish_operation("set up"); look()
    def bump(i):
        o = bpy.data.objects["O"]; o.data.vertices[i].co.z += 0.5; o.data.update(); o.update_tag(); bpy.context.view_layer.update(); datarec.finish_operation("bump"); look()
    bpy.ops.ed.undo_push(message="start")
    for i in (5, 6): bump(i); bpy.ops.ed.undo_push(message="b")
    if not own: bump(7)
    t = time.perf_counter(); bpy.ops.ed.undo(); a = time.perf_counter() - t
    t = time.perf_counter(); look(); b = time.perf_counter() - t
    h = runtime.history_of(bpy.data.objects["O"])
    print("MS", round(a * 1000, 1), round(b * 1000, 1), len(bpy.data.objects["O"].data.vertices), h.cursor, len(h.entries)); sys.stdout.flush(); os._exit(0)
import bpy
if bpy.app.version[:2] != (5, 3): print("RESULT time: 5.3 only"); sys.stdout.flush(); os._exit(0)
T = {"new": (os.environ["HS_W"], os.environ["HS_ENG"]), "old": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
for n in (300000, 1000000):
    for own in "10":
        r = {"new": [], "old": []}
        for k in range(5):
            for w in (("new", "old") if k % 2 else ("old", "new")):
                p = subprocess.run([sys.executable, __file__, "in", T[w][0], str(n), own], env=dict(os.environ, PYTHONPATH=T[w][0] + os.pathsep + T[w][1]), capture_output=True, text=True, errors="replace")
                l = [x for x in p.stdout.splitlines() if x.startswith("MS")]
                if l: r[w].append([float(x) for x in l[0].split()[1:]])
                else: print("RESULT ERROR", w, n, (p.stdout + p.stderr)[-300:])
        for w in r:
            if r[w]: print("RESULT", n, "ordinary" if own == "1" else "no step beside it", w, "undo ms", statistics.median(x[0] for x in r[w]), "timer after ms", statistics.median(x[1] for x in r[w]), "points", r[w][0][2], "slider", r[w][0][3:], flush=True)
