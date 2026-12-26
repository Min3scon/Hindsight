"""lab part: long GAP N POINTS MESH ORDER | undo | kill   (ORDER e.g. LWLWm: L next-all, W #878, m #878 with 128 MB)"""
import os, sys, time, subprocess, zlib, random, signal
A = sys.argv[1:]; ON = A[0] == "in"
if ON:
    import resource
    import bpy, hindsight, numpy as np
    import tests.harness as H
    from hindsight.bl import runtime as rt, datarec
    from hindsight.core import store
    from hindsight.core.types import SETTINGS
    role, d = A[1], A[2]; p = d + "/k.blend"
    def crc(x):
        if isinstance(x, dict): return hash(tuple((k, crc(v)) for k, v in sorted(x.items(), key=str)))
        if isinstance(x, (tuple, list)): return hash(tuple(crc(v) for v in x))
        return zlib.crc32(x.tobytes()) if hasattr(x, "tobytes") else hash(str(x))
    say = lambda *a: print("RESULT", bpy.app.version_string.split()[0], hindsight.__file__.split("/")[-3], role, *a, flush=True)
    med = lambda x: round(sorted(x)[len(x) // 2], 1) if x else None
    pend = lambda: rt.packer.pending()
    def tk(): bpy.context.view_layer.update(); rt.tick()
    def start(n, mode="SCULPT"):
        H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; H.make_mesh(n, name="W"); bpy.ops.wm.save_as_mainfile(filepath=p)
        ob = bpy.data.objects["W"]; H.enter(ob, mode); return ob
    def wrong(T, idx):
        bad = 0
        for i in idx:
            rt.goto(bpy.context, i); ob = bpy.data.objects["W"]; bad += rt.history_of(ob).cursor != i or crc(H.snapshot(ob)) != T[i - 1]
        return bad
    if role == "long":
        gap, n, pts, mesh, mx = float(A[3]), int(A[4]), int(A[5]), int(A[6]), A[7]
        if mx == "m": store.WAITING_MAX[0] = 128 << 20
        ob = start(mesh); ms, tm, at = [], [], None
        def one(s):
            H.fake_stroke(ob, 10 + s, n=pts); t = time.perf_counter(); assert H.commit(ob) is not None; r = (time.perf_counter() - t) * 1000
            t = time.perf_counter(); tk(); tm.append((time.perf_counter() - t) * 1000); end = time.perf_counter() + gap
            while time.perf_counter() < end: time.sleep(0.05); rt.tick()
            return r
        for s in range(n):
            ms.append(one(s))
            if at is None and rt.packer.packed: at = s
        w = pend(); size = sum(e.nbytes() for e in rt.history_of(ob).entries) >> 20
        t = time.perf_counter(); bpy.ops.wm.save_mainfile(); s1 = time.perf_counter() - t; w1 = pend(); ob = bpy.data.objects["W"]
        one(n); t = time.perf_counter(); bpy.ops.wm.save_mainfile(); s2 = time.perf_counter() - t
        say(mx, "gap", gap, f"{n}x{pts} of {mesh}", "steps", len(rt.history_of(bpy.data.objects["W"]).entries), "waiting", w, "after save", w1, "MB", size, "first packed at", at, "| commit ms first50", med(ms[:50]),
            "last50", med(ms[-50:]), "max of them", round(max(ms[-50:]), 1), "worst tick", round(max(tm), 1), "| SAVE s", round(s1, 2), "next", round(s2, 2), "file MB", os.path.getsize(p) >> 20, "peak MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 10)
    elif role == "undo":
        SETTINGS.raw_steps = 2; mode = A[3]; ob = start(60000, mode); datarec.PUSH_IN_BACKGROUND[0] = True; T = []
        bpy.ops.ed.undo_push(message="start"); tk()
        for s in range(30):
            ob = bpy.data.objects["W"]; H.fake_stroke(ob, 10 + s, n=20000); bpy.ops.ed.undo_push(message="stroke"); ob = bpy.data.objects["W"]; assert H.commit(ob) is not None; tk(); T.append(crc(H.snapshot(ob)))
        w0 = pend(); bad = []; look = lambda want, k: (lambda o, h: bad.append((k, h.cursor, want, len(h.entries), crc(H.snapshot(o)) == T[want - 1])) if h.cursor != want or len(h.entries) != 30 or crc(H.snapshot(o)) != T[want - 1] else None)(bpy.data.objects["W"], rt.history_of(bpy.data.objects["W"]))
        for k in range(10): bpy.ops.ed.undo(); tk(); tk(); look(29 - k, "undo")
        w1 = pend()
        for k in range(10): bpy.ops.ed.redo(); tk(); tk(); look(21 + k, "redo")
        say(mode, "steps", len(rt.history_of(bpy.data.objects["W"]).entries), "waiting", w0, w1, pend(), "10 undo + 10 redo wrong:", len(bad), bad[:3], "then every place by the slider, wrong:", wrong(T, range(30, 0, -1)))
    elif role == "work":
        SETTINGS.raw_steps = 2; ob = start(60000); T = []
        for s in range(142): H.fake_stroke(ob, 10 + s, n=20000); assert H.commit(ob) is not None; tk(); T.append(crc(H.snapshot(ob)))
        np.save(d + "/t.npy", np.array(T)); a = pend()
        for _ in range(40): rt.packer._run(once=True)
        print("ready", a, pend(), flush=True)
        while pend(): os.write(1, b"P"); rt.packer._run(once=True); os.write(1, b"p")
        time.sleep(99)
    elif role == "back":
        H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"
        bpy.ops.wm.open_mainfile(filepath=p); ob = bpy.data.objects["W"]; H.enter(ob, "SCULPT")
        for _ in range(3): tk()
        T = [int(x) for x in np.load(d + "/t.npy")]; n = len(rt.history_of(ob).entries); say("steps back", n, "of", len(T), "wrong", wrong(T, range(n, 0, -1)))
    os._exit(0)
import tempfile
E = os.environ
def go(base, *a, pipe=False):
    d = tempfile.mkdtemp(); t = E["HS_BASE" if base else "HS_W"]; eng = E["HS_BASE_ENG" if base else "HS_ENG"]
    env = dict(E, PYTHONPATH=f"{t}:{eng}", BLENDER_USER_RESOURCES=d + "/user", PYTHONHASHSEED="0")
    return lambda role, dd=d, **k: ([sys.executable, os.path.abspath(__file__), "in", role, dd, *a], dict(env=dict(env, TMPDIR=dd, HS_TEST_TMP_OWNER="1"), cwd=t, **k))
def run(base, role, *a):
    c, k = go(base, *a)(role); r = subprocess.run(c, capture_output=True, text=True, **k); o = r.stdout + r.stderr; L = [x for x in o.splitlines() if x.startswith("RESULT")]
    print("\n".join(L) or f"RESULT NONE exit {r.returncode} " + o[-900:].replace("\n", " / "), flush=True)
if A[0] == "long":
    for q in A[5]: run(q == "L", "long", *A[1:5], q)
elif A[0] == "undo":
    for m in "OBJECT", "SCULPT":
        for b in 1, 0: run(b, "undo", m)
elif A[0] == "kill":
    random.seed(7)
    for i in range(4):
        d = tempfile.mkdtemp(); mk = go(0); c, k = mk("work", d); w = subprocess.Popen(c, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **k); line = b""
        while b"ready" not in line:
            line = w.stdout.readline()
            if not line: print("RESULT NONE work died", w.wait(), flush=True); break
        if not line: continue
        time.sleep(random.random() * 0.3); w.send_signal(signal.SIGKILL); o = w.stdout.read(); w.wait()
        print("RESULT killed:", line.decode().strip(), "packed after it", o.count(b"p"), "in the middle of a packing:", o[-1:] == b"P", flush=True)
        c, k = mk("back", d); r = subprocess.run(c, capture_output=True, text=True, **k); x = [l for l in r.stdout.splitlines() if l.startswith("RESULT")]
        print("\n".join(x) or "RESULT NONE back " + (r.stdout + r.stderr)[-500:].replace("\n", " / "), flush=True)
print("RESULT END", *A, flush=True)
