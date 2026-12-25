"""h.py ROOT KIND SEED MODE NACT  env ACTS="strok:B dyn:A swap:A:B sl:A:3" SL="3,2,1" V=1: f.py replayable"""
import faulthandler; faulthandler.dump_traceback_later(int(__import__('os').environ.get('TMO', 100)), exit=True)
import os, subprocess, sys
root, kind, seed, mode, nact = sys.argv[1:6]; seed = int(seed); nact = int(nact); sys.argv = sys.argv[:1]; sys.path.insert(0, root)
import time as _t
_off = [0.0]
if not os.environ.get("REAL"):
    for _n in ("time", "monotonic", "perf_counter"):
        def _mk(g): return lambda: g() + _off[0]
        setattr(_t, _n, _mk(getattr(_t, _n)))
    _t.sleep = lambda x: _off.__setitem__(0, _off[0] + x)
import bpy, numpy as np, time, random, tempfile, collections
ARG = [None]; VB = os.environ.get("V")
def pick(f):
    v = f() if ARG[0] is None else ARG[0]
    trace[-1] += f":{v}"; return v
def say(*a):
    if VB: print("RESULT  ", *a, flush=True)
import tests.harness as H
from hindsight.bl import datarec, runtime
C = bpy.context; R = random.Random(seed); TAG = os.environ["TAG"]; V = bpy.app.version_string[:3]
said = []; tell = runtime.tell; runtime.tell = lambda w, *a, **k: (said.append(str(w)[:90]), tell(w, *a, **k))[1]
bad = collections.OrderedDict(); trace = []; look = collections.defaultdict(lambda: collections.defaultdict(set)); stats = collections.Counter()
def fail(c, t): bad.setdefault(c, []).append(f"@{len(trace)} {t}")
def ob(n): return bpy.data.objects[n]
def tick(w=None):
    SHARED.update(frozenset((x, y)) for x in names for y in names if x < y and x in bpy.data.objects and y in bpy.data.objects and ob(x).data == ob(y).data)
    if w: bpy.ops.ed.undo_push(message=w)
    C.view_layer.update()
    for _ in range(2): time.sleep(.32); runtime._tick_once(); datarec.tick()
    runtime._tick_once(); datarec.tick()
def hist(n): return runtime.history_of(ob(n))
def ids(n): h = hist(n); return [e.seq for e in h.entries] if h else []
def at(n): h = hist(n); return h.entries[h.cursor - 1].seq if h and h.cursor else 0
def shape(n):
    me = ob(n).data; a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a); a = a.reshape(-1, 3); return hash(a[np.lexsort(a.T)].tobytes())
def vals(n): o = ob(n); return tuple((m.name, round(m.strength, 4) if m.type == "DISPLACE" else 0) for m in o.modifiers)
def sig(n): return shape(n), vals(n)
names = ["A", "B", "C"]; SHARED = set()
def note():
    for n in names: look[n][at(n)].add(sig(n))
def pos():
    i = runtime.scrub_info(C); return (int(i["pos"]), int(i["len"])) if i else (0, 0)
def act(n):
    if C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.objects.active = ob(n)
def slide(p, why="slide"):
    said.clear(); b = pos(); sb = {n: sig(n) for n in names}; ib = {n: ids(n) for n in names}; a = C.view_layer.objects.active.name; ma = ob(a).data; exc = ""
    share = {n for n in names if ob(n).data == ma}
    try: runtime.goto(C, p)
    except Exception as e: exc = f"{type(e).__name__} {str(e)[:60]}"; fail("EXC", f"{b[0]}>{p}/{b[1]} {exc}")
    tick(); q = pos(); share |= {n for n in names if ob(n).data == ob(a).data}
    for n in names:
        i = ids(n)
        if set(i) - set(ib[n]): fail("MADE", f"{n} {b[0]}>{p} {len(ib[n])}->{len(i)}")
        if set(ib[n]) - set(i): fail("CUT", f"{n} {b[0]}>{p} {len(ib[n])}->{len(i)}")
        s = sig(n); known = look[n].get(at(n))
        if known and s not in known:
            all_ = set().union(*look[n].values()); w = "never" if s[0] not in {x[0] for x in all_} else "otherplace" if s[0] not in {x[0] for x in known} else "value"
            fail("WRONG" if n == a or mode == "glob" else "OTHER", f"{n} {b[0]}>{p} at {q[0]} {w}{' shared' if ob(n).data.users > 1 else ''}")
        elif not known: stats["unknown"] += 1
        if mode == "own" and n not in share and s != sb[n]: fail("OTHERMOVED" if frozenset((n, a)) in SHARED else "OTHERMOVED_NEVERSHARED", f"{n} {b[0]}>{p}")
    if q[0] != p and q[0] == b[0]:
        stats["refused"] += 1
        if not said and not exc and b[1]: fail("SILENT", f"{b[0]}>{p}/{b[1]}")
        if any(sig(n) != sb[n] for n in names): fail("REFUSEDBUTMOVED", f"{b[0]}>{p}")
    elif q[0] != p: stats["short"] += 1; (fail("SHORTSILENT", f"{b[0]}>{p} at {q[0]}/{q[1]}") if not said and not exc else None)
    else: stats["moved"] += 1
def did(n, f, w, must=True):
    ib = {k: set(ids(k)) for k in names}; IB = {k: (at(k), ids(k)) for k in names}; said.clear()
    try: f()
    except Exception as e: fail("ACTEXC", f"{w} {type(e).__name__} {str(e)[:60]}")
    tick(w); note()
    if must and all(not set(ids(k)) - ib[k] for k in names): fail("LOST", f"{w} {n} | before {IB} | after " + str({k: (at(k), ids(k)) for k in names}) + f" said {said[-2:]} users {ob(n).data.users} {ob(n).data.name}")
LIB = os.path.join(tempfile.gettempdir(), f"lib{os.getpid()}.blend"); k = [seed * 1000]
def rnd(): k[0] += 1; return k[0]
def stroke(n):
    act(n)
    if ob(n).data.library: return
    bpy.ops.object.mode_set(mode="SCULPT"); tick("Mode"); did(n, lambda: H.fake_stroke(ob(n), rnd(), n=20), "Stroke"); act(n); tick("Mode"); note()
def dyn(n):
    act(n)
    if ob(n).data.library or any(m.type == "MULTIRES" for m in ob(n).modifiers): return
    def f():
        bpy.ops.object.mode_set(mode="SCULPT"); bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True); tick("Dyn")
        act(n); H.fake_stroke(ob(n), rnd(), n=20); bpy.ops.object.mode_set(mode="SCULPT"); tick("DynStroke")
        if ob(n).use_dynamic_topology_sculpting: bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True)
        tick("DynOff"); act(n)
    did(n, f, "Dyntopo")
def swap(n): act(n); m = pick(lambda: R.choice([x for x in names if x != n])); same = ob(m).data == ob(n).data; did(n, lambda: setattr(ob(n), "data", ob(m).data), f"Swap{m}", not same)
def own(n): act(n); did(n, lambda: setattr(ob(n), "data", ob(n).data.copy()), "Own")
def big(n):
    act(n); t = H.make_mesh(int(pick(lambda: R.choice([40, 70, 100]))), "T"); me = t.data; bpy.data.objects.remove(t); C.view_layer.objects.active = ob(n); did(n, lambda: setattr(ob(n), "data", me), "Big")
def lib(n):
    act(n)
    def f():
        if not bpy.data.libraries:
            me = bpy.data.meshes.new("L"); me.from_pydata([(i, i * i % 5, 0) for i in range(30)], [], [(0, 1, 2), (3, 4, 5)]); bpy.data.libraries.write(LIB, {me}); bpy.data.meshes.remove(me)
            with bpy.data.libraries.load(LIB, link=True) as (a, b): b.meshes = ["L"]
        ob(n).data = next(m for m in bpy.data.meshes if m.library)
    did(n, f, "Lib", False)
def disp(n): return next((m for m in ob(n).modifiers if m.type == "DISPLACE"), None)
def mod(n):
    act(n)
    def f(): m = disp(n) or ob(n).modifiers.new("D", "DISPLACE"); m.strength = R.uniform(.1, 2)
    did(n, f, "Mod")
def key(n):
    act(n); m = disp(n)
    if m is None or ob(n).animation_data and ob(n).animation_data.drivers: return
    def f():
        for fr in (1, 20): m.strength = R.uniform(.1, 2); m.keyframe_insert("strength", frame=fr)
    did(n, f, "Key")
def unkey(n):
    act(n)
    if ob(n).animation_data: did(n, lambda: ob(n).animation_data_clear(), "Unkey")
def drv(n):
    act(n)
    if ob(n).animation_data and (ob(n).animation_data.drivers or ob(n).animation_data.action): return
    did(n, lambda: setattr(ob(n).driver_add("location", 0).driver, "expression", f"{R.random():.3f}+1"), "Driver")
def frame(n): C.scene.frame_set(int(pick(lambda: R.randint(1, 20)))); tick(); note()
def move(n): act(n); did(n, lambda: setattr(ob(n), "location", [R.random() for _ in range(3)]), "Move")
def sl(n): act(n); t = pos()[1]; slide(min(t, int(pick(lambda: R.randint(0, t))))) if t else None
def undo(n):
    act(n); tick(); ib = {x: ids(x) for x in names}
    vc = lambda: {x: len(ob(x).data.vertices) for x in names if x in bpy.data.objects}
    if os.environ.get("UV"): print("RESULT UV before", vc(), "steps", C.preferences.edit.undo_steps, flush=True)
    if (os.environ.get("RAW") and n == "B"):
        for h in (bpy.app.handlers.undo_post, bpy.app.handlers.undo_pre, bpy.app.handlers.depsgraph_update_post): h.clear()
    if bpy.ops.ed.undo.poll(): bpy.ops.ed.undo()
    if os.environ.get("UV"): print("RESULT UV after", vc(), flush=True)
    if (os.environ.get("RAW") and n == "B"): sys.stdout.flush(); os._exit(0)
    tick()
    for x in names:
        if x not in bpy.data.objects: raise SystemExit(print("RESULT", TAG, V, kind, seed, mode, "undone away"))
        if set(ids(x)) - set(ib[x]): fail("UNDOMADE", x)
        kn = look[x].get(at(x))
        if kn and sig(x)[0] not in {s[0] for s in kn}: fail("UNDOWRONG", x)
    note()
def undostroke(n):      # point 2: undo on n, at once a stroke on another
    act(n); stroke(n); act(n)
    if bpy.ops.ed.undo.poll(): bpy.ops.ed.undo()
    m = pick(lambda: R.choice([x for x in names if x != n and not ob(x).data.library] or [n])); act(m)
    if not ob(m).data.library: did(m, lambda: (bpy.ops.object.mode_set(mode="SCULPT"), H.fake_stroke(ob(m), rnd(), n=20)), "AfterUndo"); act(m); tick("Mode"); note()
def saveopen(n):
    act(n); p = os.path.join(tempfile.gettempdir(), f"s{os.getpid()}.blend"); ib = {x: ids(x) for x in names}
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); tick(); act(n); tick()
    for x in names:
        if ids(x) != ib[x]: fail("SAVECHANGED", f"{x} {len(ib[x])}->{len(ids(x))}")
    note()

KEEP = {}
def save(n): KEEP[n] = (ob(n).data.name, np.array([c for v in ob(n).data.vertices for c in v.co], np.float32))
def once(n):            # control: the shape the mesh had at save, so the stroke is crossed only once
    nm, a = KEEP[n]; bpy.data.meshes[nm].vertices.foreach_set("co", a); bpy.data.meshes[nm].update()
if os.environ.get("TR"):
    from hindsight.core.history import History
    _c = History._cross
    def _tr(entry, step, forward, st, *a):
        o = next((n for n in names if n in bpy.data.objects and str(entry.target) in (n, runtime.history_of(ob(n)) and str(getattr(runtime.history_of(ob(n)), "target", "")))), None)
        used = {n: ob(n).data.name for n in names if n in bpy.data.objects}
        print("RESULT     CROSS", "fwd" if forward else "back", "step", entry.seq, str(getattr(entry, "kind", ""))[-5:], "of", str(entry.meta.get("target"))[:12], entry.meta.get("label", ""), "uses", used, flush=True)
        if entry.seq == int(os.environ.get("SKIP") or -1): return print("RESULT     SKIPPED", entry.seq, flush=True)
        return _c(entry, step, forward, st, *a)
    History._cross = staticmethod(_tr)
W = {"person": dict(stroke=8, dyn=2, swap=2, own=2, big=2, mod=3, key=2, unkey=1, drv=1, frame=1, move=2, sl=8, undo=3, saveopen=1),
     "mesh": dict(stroke=5, dyn=2, swap=4, own=4, big=2, lib=1, drv=1, mod=1), "meshu": dict(stroke=5, dyn=2, swap=4, own=4, big=2, undo=3, sl=4, drv=1),
     "other": dict(undostroke=6, stroke=2, sl=2, own=1, swap=1), "anim": dict(stroke=2, mod=4, key=4, unkey=4, frame=3, drv=2, sl=4)}[kind]
H.fresh(); C.preferences.edit.undo_steps = int(os.environ.get("US", 0 if seed % 5 == 4 else 256))
from hindsight.bl import prefs
if os.environ.get("PUSH", "1") == "1":      # as in Blender's window: each jump is on Blender's own undo (as tests/test_bl_jump_adds_nothing.py does it)
    runtime.SETTINGS.truncation_threshold = 0; prefs.FORCE['truncation_threshold'] = 0
    datarec.PUSH_IN_BACKGROUND[0] = True; datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
prefs.FORCE["record_dyntopo"] = bool(seed % 2)
for i, n in enumerate(names): H.make_mesh(50, n) if seed % 3 == 0 else H.make_mesh(50 + 12 * i, n)
act("A"); tick("Add")
for n in names: datarec.set_tracked(ob(n), True)
if mode == "glob": C.scene.hindsight.use_global = True
tick(); note(); nn = names if kind in ("person", "other") else ["A", "A", "A", "B"]
def state(w):
    say(w, "|", " ".join(f"{n}:{ob(n).data.name if n in bpy.data.objects else None}/{at(n)}/{len(ids(n))}/{abs(sig(n)[0]) % 9973}" for n in names), "pos", pos(), "said", said[-1:] )
state("start"); acts = os.environ.get("ACTS", "").split()
for _ in range(len(acts) or nact):
    if acts: f, n, *x = acts[_].split(":"); ARG[0] = x[0] if x else None
    else: f = R.choices(list(W), list(W.values()))[0]; n = R.choice(nn)
    trace.append(f"{f}:{n}")
    try: globals()[f](n); state(trace[-1])
    except SystemExit: raise
    except Exception as e: fail("SCRIPT", f"{f} {type(e).__name__} {str(e)[:80]}")
act("A"); tick(); note(); T = pos()[1]; trace.append("|END"); steps = {n: len(ids(n)) for n in names}
ps = list(range(T, -1, -1)) + list(range(T + 1)); jumps = [R.randint(0, T) for _ in range(12)]
if VB:
    for n in names:
        h = hist(n)
        for j, e in enumerate(h.entries if h else []): say("STEP", n, j + 1, e.seq, getattr(e, "label", ""), str(getattr(e, "kind", ""))[:30])
SLS = os.environ.get("SL"); full = ([T] + ps if T < 40 else [T] + ps[::3]) + [0, T] + jumps + [T]
for p in full if not SLS else [T] + ps if SLS == "ud" else [T + int(x) if x[0] == "-" else int(x) for x in SLS.split(",")]:
    nb = {c: len(v) for c, v in bad.items()}; slide(p); state(f"to {p}"); say("   NEW", {c: v[nb.get(c, 0):] for c, v in bad.items() if len(v) > nb.get(c, 0)}) if any(len(v) > nb.get(c, 0) for c, v in bad.items()) else None
if pos()[0] != T: fail("ENDNOTREACHED", f"{pos()}")
print("RESULT", TAG, V, kind, seed, mode, "steps", steps, dict(stats), "BAD" if bad else "CLEAN", {c: (len(v), v[:2]) for c, v in bad.items()}, "TRACE", " ".join(trace), flush=True)
