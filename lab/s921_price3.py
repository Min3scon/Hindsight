"""real playback and frame_set, 1,000 objects, 200 keyed: our two frame handlers in and out in ONE process, 40 pairs, the order swapped in every second pair"""
import gc, os, random, sys, time, traceback
sys.path[:0] = [os.environ["HS_W"], os.environ["HS_ENG"]]
import bpy, hindsight
from hindsight.bl import runtime, prefs
OUT = open(os.environ["FX_OUT"], "w", buffering=1); C = bpy.context
def say(*a): print("RESULT", *a, file=OUT); print("RESULT", *a, flush=True)
hindsight.register(); prefs.FORCE["record_scope"] = "EVERYTHING"
hc = bpy.app.handlers; G = []; t = [0.0]
def dummy(*a): pass
def gap(*a): n = time.perf_counter(); G.append((n - t[0]) * 1000); t[0] = n
FULL = runtime._HANDLERS; LESS = tuple(h for h in FULL if not h[0].startswith("frame_change"))
def ours(on):
    runtime._HANDLERS = FULL if on else LESS
    for l in (hc.frame_change_pre, hc.frame_change_post):
        while runtime.on_frame_change in l: l.remove(runtime.on_frame_change)
    if on: runtime.ensure_handlers()
    for l in (hc.frame_change_pre, hc.frame_change_post):
        if (runtime.on_frame_change in l) != on: say("WRONG: the handlers were not", on)
def mid(l): l = sorted(l); k = len(l); return (l[(k - 1) // 2] + l[k // 2]) / 2
def told(name, R, order):
    d = [a - b for a, b in zip(R[True], R[False])]; q = sorted(d); r = random.Random(1)
    b = sorted(mid([r.choice(d) for _ in d]) for _ in range(4000))
    say(name, "| with %.4f without %.4f ms a frame | median difference %.4f | quarter %.4f to %.4f | 95%% of the median %.4f to %.4f | least %.4f most %.4f | dearer in %d of %d" % (mid(R[True]), mid(R[False]), mid(d), q[len(q) // 4], q[3 * len(q) // 4], b[100], b[3899], q[0], q[-1], sum(x > 0 for x in d), len(d)))
    say(name, "| with first: %.4f, without first: %.4f" % (mid([x for x, o in zip(d, order) if o]), mid([x for x, o in zip(d, order) if not o])))
def run():
    s = C.scene; w = C.window_manager.windows[0]; yield 2.0
    say("LOADED", runtime.__file__, bpy.app.version_string)
    me = bpy.data.meshes.new("p")
    for i in range(1000):
        o = bpy.data.objects.new("p%d" % i, me); s.collection.objects.link(o)
        if i < 200: o.keyframe_insert("location", frame=1); o.location.x = i; o.keyframe_insert("location", frame=200)
    yield 8.0
    hc.frame_change_pre.append(dummy); hc.frame_change_post.append(gap); gc.collect(); gc.freeze()
    order = [i % 2 == 0 for i in range(40)]
    R = {True: [], False: []}
    for first in order:
        for on in (first, not first):
            ours(on); s.frame_set(1); L = []
            for f in range(2, 42): a = time.perf_counter(); s.frame_set(f); L.append((time.perf_counter() - a) * 1000)
            R[on].append(mid(L))
        yield 0.05
    told("frame_set", R, order)
    s.render.fps = 30000; s.sync_mode = "NONE"
    for x in w.screen.areas: x.type = "CONSOLE"      # nothing of the scene is drawn: software drawing took 62 ms a frame
    yield 1.0
    with C.temp_override(window=w): bpy.ops.screen.animation_play()
    yield 3.0
    R = {True: [], False: []}; k = []
    for first in order:
        for on in (first, not first):
            ours(on); yield 0.2
            G.clear(); yield 1.3
            R[on].append(mid(G[1:])); k.append(len(G))
    say("playing", w.screen.is_animation_playing, "frames in a turn, least and most", min(k), max(k))
    told("playback, no 3D view drawn, no cap", R, order)
g = run()
def step():
    try: return max(0.001, next(g))
    except StopIteration: say("END")
    except Exception: say("ERROR", traceback.format_exc())
    OUT.flush(); os._exit(0)
bpy.app.timers.register(step, first_interval=0.5, persistent=True)
