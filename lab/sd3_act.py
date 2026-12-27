"""sd3_act.py ACT ALL(0/1) COPIES(B|BC) [2 FILE]: one act on the tree in PYTHONPATH; last line: RESULT {json}"""
import hashlib, json, os, pickle, sys, tempfile
os.environ["BROWSER"] = "true"
T = os.environ["HS_T"]
sys.path.insert(0, T)
import bpy
import hindsight
import tests.harness as H
from hindsight.bl import datarec, persistence, runtime
from hindsight.core import globaltl
assert os.path.abspath(hindsight.__file__).startswith(os.path.abspath(T)), hindsight.__file__
C = bpy.context
ACT, ALL, COPIES = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
R = dict(nostep=[], extra=[], cut=[], jumpchanged=[], doubled=[], wrong=[], stuck=[], errors=[], places=0, right=0, note=[])
SHAPE, HASH = {}, {}           # step -> shape after it, contents


def ob(n): return bpy.data.objects.get(n)


def timer():
    for _ in range(2):
        C.view_layer.update(); runtime._tick_once(); datarec.tick()


def dig(h, i):
    ds = getattr(h.step(i), "deltas", None) or ()
    return hashlib.md5(b"".join(d.key.encode() + d.idx.tobytes() + d.vals.tobytes() for d in ds)).hexdigest()[:8] if ds else ""


def steps(): return {(e.seq, e.target): (e.meta.get("kind") == datarec.DATA, dig(h, i), str(h.uid)) for h in runtime.reg().all() for i, e in enumerate(h.entries)}


def ours(s): return {k: v for k, v in s.items() if not v[0]}


def check(tag, was, now, new):
    a, b = ours(was), ours(now)
    if len(b.keys() - a.keys()) < new: R["nostep"].append(tag)
    if len(b.keys() - a.keys()) > new: R["extra"].append((tag, len(b.keys() - a.keys()) - new))
    if a.keys() - b.keys(): R["cut"].append((tag, len(a.keys() - b.keys())))
    ch = [k for k in a.keys() & b.keys() if a[k][1] != b[k][1]]
    if ch: R["cut"].append((tag + " contents changed", len(ch)))
    n = sum(len(h.entries) for h in runtime.reg().all())
    if n != len(now): R["doubled"].append((tag, n - len(now)))
    hs = [v[1] for v in b.values() if v[1]]
    if len(hs) != len(set(hs)): R["doubled"].append((tag + " contents", len(hs) - len(set(hs))))


def active(o):
    if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    for x in C.view_layer.objects: x.select_set(x == o)
    C.view_layer.objects.active = o


def quiet(f, tag):
    try: return f()
    except Exception as e: R["errors"].append((tag, type(e).__name__ + ": " + str(e)[:150]))


SEED = [int(sys.argv[4]) * 50 if len(sys.argv) > 4 else 0]
def stroke(n, count=True):
    SEED[0] += 1; tag = f"{n}{SEED[0]}"
    def go():
        o = ob(n); active(o); timer()
        was = steps()
        H.enter(o, "SCULPT"); timer(); H.fake_stroke(o, SEED[0], n=60); runtime.commit(o); timer(); H.enter(o, "OBJECT"); timer()
        now = steps(); check(tag, was, now, 1)
        for k in ours(now).keys() - ours(was).keys(): SHAPE[k] = H.snapshot(o)
    quiet(go, tag)


def other(tag, f, new=0):
    def go():
        was = steps(); f(); timer(); check(tag, was, steps(), new)
    quiet(go, tag)


def same(a, b):
    try: H.assert_same(a, b); return True
    except AssertionError: return False


def walk(tag, *names):
    for n in names:
        o = ob(n)
        if o is None: R["note"].append(f"{tag}: no {n}"); continue
        active(o); timer()
        h = runtime.history_of(o)
        if h is None: R["note"].append(f"{tag}: {n} has no history"); continue
        was, end = steps(), len(h.entries)
        for i in [*range(end, -1, -1), *range(end + 1)]:
            def go():
                runtime.goto(C, i); timer(); now = steps()
                if now != was: R["jumpchanged"].append((tag, n, i, len(now) - len(was), [k for k in now.keys() ^ was.keys()][:3]))
                hh = runtime.history_of(ob(n))
                if hh.cursor != i: R["stuck"].append((tag, n, i, hh.cursor))
                last = next(((e.seq, e.target) for e in reversed(hh.entries[:i]) if e.meta.get("kind") != datarec.DATA), None)
                if last in SHAPE:
                    R["places"] += 1
                    if same(H.snapshot(ob(n)), SHAPE[last]): R["right"] += 1
                    else: R["wrong"].append((tag, n, i, last[0]))
            quiet(go, f"{tag} {n} at {i}")
            if len(R["jumpchanged"]) > 5: return


def delete(n):
    active(ob(n)); bpy.ops.object.delete()
    C.view_layer.objects.active = ob("B"); timer()


def reopen(path=None):
    path = path or os.path.join(tempfile.mkdtemp(), "f.blend")
    active(ob("B")); bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path); timer()


LAST = COPIES[-1]
def make():
    H.fresh()
    H.make_mesh(1500, name="A")
    for n in ("A",) + tuple(COPIES):
        if n != "A":
            active(ob("A")); bpy.ops.object.duplicate(linked=True); C.active_object.name = n
        if ALL: datarec.set_tracked(ob(n), True)
        timer(); stroke(n)
    stroke("A")
    active(ob("A")); bpy.ops.ed.undo_push(message="made")


def undo(times=1):
    for _ in range(times): bpy.ops.ed.undo()
    timer()


def end(): stroke("B"); stroke(LAST); walk("end", *COPIES)


def acts():
    if ACT in ("undo", "undo2", "undo3"):
        other("delete", lambda: (delete("A"), bpy.ops.ed.undo_push(message="deleted")))
        if ACT != "undo":
            stroke("B"); bpy.ops.ed.undo_push(message="B")
            if ACT == "undo3": stroke(LAST); bpy.ops.ed.undo_push(message="C")
        other("ctrlZ", lambda: undo({"undo": 1, "undo2": 2, "undo3": 3}[ACT]))
        R["note"].append(f"A back {ob('A') is not None}")
        walk("back", "A"); stroke("A"); stroke("B"); stroke("A"); walk("A owns", "A", *COPIES)
        other("delete again", lambda: delete("A")); end()
    if ACT == "slider":
        runtime.set_global(C, True)
        g0 = globaltl.global_length(runtime.reg())
        other("delete", lambda: delete("A")); stroke("B"); stroke(LAST)
        was, g = steps(), globaltl.global_length(runtime.reg())
        for i in [*range(g, max(0, g0 - 3), -1)]:
            quiet(lambda: (runtime.global_goto(C, i), timer()), f"all at {i}")
            if steps() != was: R["jumpchanged"].append(("all", i)); break
            if ob("A") is not None: break
        R["note"].append(f"A back {ob('A') is not None} at {i} of {g} (deleted at {g0})")
        for i in range(i, g + 1): quiet(lambda: (runtime.global_goto(C, i), timer()), f"all at {i}")
        if steps() != was: R["jumpchanged"].append(("all forward",))
        runtime.set_global(C, False); timer(); end()
    if ACT == "unlink":
        cs = list(ob("A").users_collection); a = ob("A")
        a.use_fake_user = True
        other("unlink", lambda: (active(ob("B")), [c.objects.unlink(a) for c in cs]))
        stroke("B"); stroke(LAST); stroke("B"); walk("out", *COPIES)
        other("link", lambda: ob("A").users_collection or cs[0].objects.link(ob("A"))); stroke("A"); stroke("B"); walk("in", "A", *COPIES)
    if ACT == "single":
        other("delete", lambda: delete("A")); stroke("B")
        def one():
            o = ob("B"); active(o); bpy.ops.object.make_single_user(object=True, obdata=True)
        other("single", one)
        stroke("B"); stroke(LAST); stroke("B"); stroke(LAST); walk("end", *COPIES)
    if ACT == "scenes":
        s1, s2 = C.scene, bpy.data.scenes.new("S2")
        s2.collection.objects.link(ob(LAST))
        for c in list(ob(LAST).users_collection):
            if LAST != "B" and c != s2.collection: c.objects.unlink(ob(LAST))
        timer(); other("delete", lambda: delete("A")); stroke("B")
        other("scene 2", lambda: setattr(C.window, "scene", s2)); stroke(LAST); walk("scene 2", LAST); stroke(LAST)
        other("scene 1", lambda: setattr(C.window, "scene", s1)); stroke("B"); walk("scene 1", "B")
    if ACT == "reopen":
        other("delete", lambda: delete("A")); stroke("B"); other("reopen", reopen)
        walk("first", *COPIES); stroke(LAST); stroke("B"); other("again", reopen); end()
    if ACT in ("crash", "crash2"):
        path = os.path.join(tempfile.mkdtemp(), "f.blend")
        if ACT == "crash": other("delete", lambda: delete("A")); stroke("B")
        active(ob("B")); bpy.ops.wm.save_as_mainfile(filepath=path); timer()
        if ACT == "crash2": other("delete", lambda: delete("A"))
        stroke(LAST); stroke("B"); stroke("B")
        persistence.current_journal().flush()
        with open(path + ".pkl", "wb") as f: pickle.dump((R, SHAPE, ours(steps())), f)
        print("CRASH", path, flush=True); sys.stdout.flush(); os._exit(9)


if len(sys.argv) > 5:                       # the session after the crash
    path = sys.argv[5]
    from tests import test_bl_crash_branch as B
    with open(path + ".pkl", "rb") as f: R, SHAPE, WAS = pickle.load(f)
    H.fresh(); quiet(lambda: B.opened(path), "open"); timer()
    now = ours(steps())
    if WAS.keys() - now.keys(): R["cut"].append(("crash", len(WAS.keys() - now.keys())))
    if now.keys() - WAS.keys(): R["extra"].append(("crash", len(now.keys() - WAS.keys())))
    if [k for k in now if k in WAS and now[k][1] != WAS[k][1]]: R["cut"].append(("crash contents changed", 1))
    walk("recovered", *COPIES); end()
else:
    quiet(make, "make"); quiet(acts, "act")
print("RESULT", json.dumps(R, default=str), flush=True); os._exit(0)
