"""jump_ended: the slider back over "Clear animation" of a keyed modifier: at another frame, from inside a handler, and its time"""
import os, statistics, subprocess, sys, time
if len(sys.argv) == 1:
    for side, w, e in (("new", "HS_W", "HS_ENG"), ("base", "HS_BASE", "HS_BASE_ENG")):
        for what in ("frame", "handler", "time"):
            q = subprocess.run([sys.executable, __file__, what], env=dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[e]), cwd=os.environ[w], capture_output=True, text=True, errors="replace")
            print("\n".join(l for l in q.stdout.splitlines() if l.startswith("RESULT")).replace("RESULT", f"RESULT {side} {what}") or f"RESULT {side} {what} NOTHING exit {q.returncode} " + " / ".join(q.stderr.splitlines()[-3:])[:400], flush=True)
    sys.exit()
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
C, D, what = bpy.context, bpy.data, sys.argv[1]
N, K = (1000, 100) if what == "time" else (2, 1)


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick()


def done(label):
    tick(); datarec.finish_operation(label); tick()


def steps():
    return sorted(e.seq for h in runtime._REG.histories.values() for e in h.entries)


H.fresh()
prefs.FORCE["record_scope"] = "EVERYTHING"
C.scene.hindsight.use_global = True
me = D.meshes.new("M"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
obs = [D.objects.new(f"O{i:04d}", me.copy()) for i in range(N)]
for o in obs:
    C.scene.collection.objects.link(o); o.modifiers.new("Bevel", "BEVEL").width = 0.25
C.view_layer.objects.active = obs[0]
C.scene.frame_set(1)
tick(); datarec.set_file_tracked(True); done("Start")
for o in obs[:K]:
    for f, w in ((1, 0.25), (11, 1.25)):
        o.modifiers["Bevel"].width = w; o.modifiers["Bevel"].keyframe_insert("width", frame=f)
C.scene.frame_set(1); done("Keys")
keyed = len(runtime._groups(runtime._visible_uids()))
for o in obs[:K]:
    o.animation_data_clear()
done("Clear")
obs[-1].location.x = 5; done("Move")
end = len(runtime._groups(runtime._visible_uids()))
width = lambda: round(D.objects["O0000"].modifiers["Bevel"].width, 3)
if what == "time":
    t = {keyed: [], end: []}
    for _ in range(5):
        for p in (keyed, end):
            a = time.perf_counter(); runtime.goto(C, p); t[p].append(time.perf_counter() - a); tick()
    print("RESULT places", keyed, end, "back, median ms %.0f" % (1000 * statistics.median(t[keyed])), "forward %.0f" % (1000 * statistics.median(t[end])))
else:
    was, said = steps(), []
    if what == "frame":
        C.scene.frame_set(6); done("Frame")
        said.append(f"made by the frame change {len(steps()) - len(was)}"); was = steps()
        runtime.goto(C, keyed)
    else:
        def on(scene, dg=None):
            bpy.app.handlers.frame_change_post.remove(on); runtime.goto(C, keyed)
        bpy.app.handlers.frame_change_post.append(on); C.scene.frame_set(6)
    ad = D.objects["O0000"].animation_data
    said.append(f"action back {bool(ad and ad.action)}, width at 6 {width()} (0.75 by the keys)")
    done("Select")
    for f in (7, 6, 1):
        C.scene.frame_set(f); tick(); datarec.finish_operation("Frame"); said.append(f"at {f} {width()}")
    print("RESULT places", keyed, end, "|", "; ".join(said), "| steps lost", len(set(was) - set(steps())), "new", len(set(steps()) - set(was)))
