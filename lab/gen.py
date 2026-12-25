"""gen.py FROM TO glob|own [@base]: random chains of (another mesh, stroke, Edit Mode change, slider, Ctrl+Z) on two objects.
One RESULT line a chain with a fault, last line RESULT SUM. The truth is what stood on screen right after each action.
points: another number of points than then. shape: as many points, another shape. cut: a step gone. refused: the slider stands elsewhere than asked.
lost: a stroke or change that made no step. error: an exception."""
import faulthandler, os, random, sys, time
_o = [0.0]
for _n in ("time", "monotonic", "perf_counter"):
    setattr(time, _n, (lambda g: lambda: g() + _o[0])(getattr(time, _n)))
time.sleep = lambda x: _o.__setitem__(0, _o[0] + x)
base = sys.argv[-1] == "@base"
if base: sys.argv.pop()
TREE = os.environ["HS_BASE" if base else "HS_W"]
sys.path[:0] = [TREE, os.environ["HS_BASE_ENG" if base else "HS_ENG"]]
import bpy, bmesh, numpy as np
import tests.harness as H
from hindsight.bl import datarec, runtime
assert os.path.realpath(runtime.__file__).startswith(os.path.realpath(TREE)), runtime.__file__
C, D = bpy.context, bpy.data
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))


def tick():
    C.view_layer.update()
    for _ in range(3): time.sleep(.32); runtime._tick_once(); datarec.tick()


def act(n):
    if C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.objects.active = D.objects[n]


def did(): bpy.ops.ed.undo_push(message="step"); tick()
def seqs(): return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in (*h.entries, *getattr(h, "loose", ()), *getattr(h, "half", ()))}


def pos():
    i = runtime.scrub_info(C)
    return (int(i["pos"]), int(i["len"])) if i else (0, 0)


def look():
    for n in "AB":
        ob, h = D.objects[n], runtime.history_of(D.objects[n])
        co = np.empty(len(ob.data.vertices) * 3, np.float32); ob.data.vertices.foreach_get("co", co)
        yield (n, h.entries[h.cursor - 1].seq if h and h.cursor else 0), (len(co) // 3, co.tobytes())


def chain(n, glob):
    r = random.Random(n); bad = {}; seen = {}; done = []
    H.fresh(); C.preferences.edit.undo_steps = 256
    H.make_mesh(50, "A"); H.make_mesh(62, "B")
    for x in "AB": act(x); datarec.set_tracked(D.objects[x], True)
    C.scene.hindsight.use_global = glob
    bpy.ops.ed.undo_push(message="Add"); tick()
    seen.update(look())

    def fault(k): bad.setdefault(k, len(done))

    def check():
        for k, v in look():
            if k in seen and seen[k] != v: fault("points" if seen[k][0] != v[0] else "shape")

    def slide(p):
        had = seqs()
        runtime.goto(C, p); tick()
        if had - seqs(): fault("cut")
        if pos()[0] != p: fault("refused")
        check()

    def do(what, x, k):
        done.append(f"{what}:{x}:{k}"); act(x); had = seqs()
        if what == "slider":
            tick(); slide(k % (pos()[1] + 1)); return
        if what == "undo":
            tick(); bpy.ops.ed.undo(); tick()
            if had - seqs(): fault("cut")
            check(); return
        ob = D.objects[x]
        if what == "mesh":
            t = H.make_mesh((40, 74, 100)[k % 3], "T"); me = t.data; D.objects.remove(t); act(x); ob.data = me
        elif what == "stroke": H.fake_stroke(ob, 1000 * n + len(done), n=20)
        else:
            bpy.ops.object.mode_set(mode="EDIT"); bm = bmesh.from_edit_mesh(ob.data); bm.verts.ensure_lookup_table()
            v = bm.verts[k % len(bm.verts)]
            if k % 2: v.co.z += .3 + k * .01
            else: bmesh.ops.delete(bm, geom=[v], context="VERTS")
            bmesh.update_edit_mesh(ob.data); bpy.ops.object.mode_set(mode="OBJECT")
        did(); now = seqs()
        if had - now: fault("cut")
        if not now - had: fault("lost")
        for a, v in look(): seen.setdefault(a, v)

    try:
        for _ in range(r.randint(4, 9)):
            do(r.choice(("mesh", "stroke", "stroke", "edit", "slider", "undo")), r.choice("AB"), r.randint(0, 40))
        for x in ("B",) if glob else "AB":
            act(x); tick(); L = pos()[1]; done.append(f"sweep:{x}")
            for p in (0, L, 0, *range(L + 1), *range(L, -1, -1)): slide(p)
    except Exception as e:
        fault("error"); done.append(f"{type(e).__name__}: {str(e)[:120]}")
    return bad, done


if __name__ == "__main__":
    a, b, glob = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3] == "glob"
    tot = {}
    for n in range(a, b):
        faulthandler.dump_traceback_later(240, exit=True)
        bad, done = chain(n, glob)
        for k in bad: tot[k] = tot.get(k, 0) + 1
        if bad: print("RESULT", n, bad, " ".join(done), flush=True)
    print("RESULT SUM", "base" if base else "ours", sys.argv[3], bpy.app.version_string, f"{a}-{b}", dict(sorted(tot.items())), flush=True)
    sys.stdout.flush(); os._exit(0)
