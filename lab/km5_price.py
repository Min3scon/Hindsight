"""price: a frame change, the look after it and a quiet tick with 300 animated objects. HS_T: the tree measured."""
import cProfile, importlib.util, io, os, pstats, statistics, sys, time
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, runtime
s = importlib.util.spec_from_file_location("kbh", os.environ["HS_W"] + "/tests/test_bl_keyed_by_hand.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
m.ready(); me = bpy.data.objects["Cube"].data
for i in range(300):
    o = bpy.data.objects.new("o%d" % i, me); bpy.context.collection.objects.link(o)
    for f in (1, 21):
        o.location = (i, f, f); o.keyframe_insert("location", frame=f)
datarec.set_file_tracked(True); m.timer()


def ms(f):
    a = time.perf_counter(); f(); return (time.perf_counter() - a) * 1000


def tick():
    runtime._tick_once(); datarec.tick()


fr, tk, qu, pl = [], [], [], []
hs = [h for h in bpy.app.handlers.frame_change_post if h.__name__ == "frame_played"]
for r in range(6):
    for n in range(1, 21):
        fr.append(ms(lambda: bpy.context.scene.frame_set(n))); tk.append(ms(m.timer)); qu.append(ms(tick))
        if hs: pl.append(ms(lambda: hs[0](bpy.context.scene, bpy.context.evaluated_depsgraph_get())))
print("RESULT", datarec.__file__, "steps", len(m.steps()), "frame %.2f look %.2f quiet %.3f played %.2f" % tuple(map(statistics.median, (fr, tk, qu, pl or [0]))))
if os.environ.get("HS_PROF"):
    for what in ("frame", "look"):
        p = cProfile.Profile()
        for n in range(1, 21):
            if what == "frame": p.enable()
            bpy.context.scene.frame_set(n)
            p.disable()
            if what == "look": p.enable()
            m.timer(); p.disable()
        t = io.StringIO(); pstats.Stats(p, stream=t).sort_stats("tottime").print_stats(9)
        print("\n".join("RESULT " + what + " " + x[:150] for x in t.getvalue().splitlines() if "{" in x or ".py" in x))
sys.stdout.flush(); os._exit(0)
