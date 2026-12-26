# h840c_walk.py mine|base cases|panel|ids|price|monkey [SEED0 N] : B1, B2, B3, lead b and the price of PR 840
import os, sys, zlib, time, random, tempfile, statistics, subprocess, traceback
TREE, MODE = sys.argv[1], sys.argv[2]
if MODE == "price" and TREE == "both":
    got = {"mine": [], "base": []}
    for _ in range(5):
        for t in ("base", "mine"):
            r = subprocess.run([sys.executable, os.path.abspath(__file__), t, "price"], capture_output=True, text=True)
            got[t] += [l.split()[2:] for l in r.stdout.splitlines() if l.startswith("PRICE")]
    for t, rows in got.items():
        for who in ("Ball", "B500"):
            v = [float(x[1]) for x in rows if x[0] == who]
            print("RESULT price", t, "stroke on", who, "ms middle", statistics.median(v) if v else "none", v, flush=True)
    os._exit(0)
mine = TREE == "mine"
W = os.environ.get("HS_W" if mine else "HS_BASE") or os.getcwd(); E = os.environ.get("HS_ENG" if mine else "HS_BASE_ENG")
sys.path[:0] = [p for p in (W, E) if p]
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, runtime
C = bpy.context; V = bpy.app.version_string[:3]
O = lambda n: bpy.data.objects[n]
uid = lambda o: runtime.obj_uid(o) or o.name
def crc(coll, attr, n, t, r=None):
    a = np.empty(len(coll) * n, t); coll.foreach_get(attr, a)
    return zlib.crc32(np.ascontiguousarray(a if r is None else (np.round(a, r) + 0.0)))
def pic():
    C.view_layer.update(); dg = C.evaluated_depsgraph_get(); out = {}; use = {}
    for o in bpy.data.objects:
        if o.type == "MESH": use.setdefault(o.data.as_pointer(), set()).add(uid(o))
    for o in bpy.data.objects:
        if o.type != "MESH": continue
        me = o.data; ev = None
        if o.name in C.view_layer.objects and o.modifiers:
            e = o.evaluated_get(dg); m = e.to_mesh(); ev = (len(m.vertices), crc(m.vertices, "co", 3, np.float32, 4)); e.to_mesh_clear()
        out[uid(o)] = (len(me.vertices), crc(me.vertices, "co", 3, np.float32), crc(me.loops, "vertex_index", 1, np.int32), ev, frozenset(use[me.as_pointer()]))
    return out
class D:
    def __init__(s, everywhere):
        H.fresh(); s.ev, s.truth, s.known, s.strokes, s.errs = everywhere, {}, set(), [], []
        s.push = datarec.push_undo; datarec.PUSH_IN_BACKGROUND[0] = True
        datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
        for n, k in (("Ball", 60), ("Cube", 174), ("Spare", 100)): H.make_mesh(k, n)
        datarec.set_file_tracked(True); runtime.set_global(C, everywhere); s.act_on("Ball"); s.did("Add")
        for n in ("B1", "B2"): s.sel("Ball"); bpy.ops.object.duplicate(linked=True); C.view_layer.objects.active.name = n; s.did("Duplicate Linked")
    def close(s): datarec.push_undo = s.push; datarec.PUSH_IN_BACKGROUND[0] = False
    def act_on(s, n): C.view_layer.objects.active = O(n)
    def sel(s, *n):
        for x in C.view_layer.objects: x.select_set(x.name in n)
        s.act_on(n[0])
    def tick(s): C.view_layer.update(); runtime._tick_once(); datarec.tick()
    def did(s, what):
        bpy.ops.ed.undo_push(message=what); C.view_layer.update(); datarec.finish_operation(what); s.tick(); s.learn()
    def keys(s):
        k = {h.uid: (h.entries[h.cursor - 1].seq if h.cursor else 0) for h in runtime.reg().all()}
        return [("all", tuple(sorted((a, b) for a, b in k.items() if b)))] if s.ev else list(k.items())
    def learn(s):
        p = pic(); s.known |= {v[:3] for v in p.values()}
        for k in s.keys(): s.truth.setdefault(k, []).append(p)
    def steps(s): return sorted(e.seq for h in runtime.reg().all() for e in h.entries)
    def mesh(s): return sum(e.kind in ("DELTA", "TOPO") for h in runtime.reg().all() for e in h.entries)
    def stroke(s, n):
        s.act_on(n); a = s.mesh(); H.enter(O(n), "SCULPT"); s.did("Mode")
        H.fake_stroke(O(n), len(s.strokes) + 7); s.did("Stroke"); H.enter(O(n), "OBJECT"); s.did("Mode")
        s.strokes.append(s.mesh() - a)
    def undo(s, n=3, op=None):
        for _ in range(n):
            if (op or bpy.ops.ed.undo).poll(): (op or bpy.ops.ed.undo)(); s.tick()
        if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT"); s.did("Mode")
        s.learn()
    def wrong(s, h):
        now = pic()
        if strange := [k for k, v in now.items() if v[:3] not in s.known]: return "a shape it never had: " + ",".join(getattr(runtime.find_object(u), "name", u) for u in strange)
        k = s.keys()[0] if s.ev else (h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0)
        then = s.truth.get(k)
        if not then: s.unseen += 1; return ""
        mem = set(now) | set(then[-1]) if s.ev else {m for m in h.members if m in now}
        cut = lambda p: {m: (p[m][:4], frozenset(p[m][4] & mem)) for m in mem if m in p}
        if cut(now) in [cut(p) for p in (then[-1:] if s.ev else then)]: return ""
        p, n = cut(then[-1]), cut(now)
        return "not as it was: " + ",".join(f"{getattr(runtime.find_object(m), 'name', 'gone')}{'' if m in p and m in n and p[m][0] == n[m][0] else ' shape'}" for m in sorted(mem) if p.get(m) != n.get(m))
    def walk(s):
        was, s.unseen, s.places, bad = s.steps(), 0, 0, []
        for h in ([None] if s.ev else list(runtime.reg().all())):
            if h is not None:
                m = next((o for o in map(runtime.find_object, h.members) if o is not None and o.name in C.view_layer.objects), None)
                if m is None: continue
                C.view_layer.objects.active = m
            vis = runtime._visible_uids(); end = len(runtime._groups(vis)) if s.ev else len(h.entries)
            for p in [*range(end, -1, -1), *range(1, end + 1), 0, end]:
                runtime.goto(C, p, True); s.tick(); s.places += 1
                if w := s.wrong(h): bad.append(f"at {p} of {end}: {w}")
                if s.steps() != was: bad.append(f"at {p}: the steps changed"); was = s.steps()
        return bad
S = lambda *a: [lambda d, n=n: d.stroke(n) for n in a]
def op(what, f, *sel):
    def g(d): d.sel(*sel); f(); d.did(what)
    return g
def pick(n, m):
    def g(d): O(n).data = d.old if m == "old" else O(m).data; d.did("Mesh")
    return g
def keep(d): d.old = O("Ball").data
def edit(n, sep=False):
    def g(d):
        d.sel(n); H.enter(O(n), "EDIT"); d.did("Mode"); bpy.ops.mesh.select_all(action="SELECT")
        if sep: bpy.ops.mesh.select_all(action="DESELECT"); import bmesh; b = bmesh.from_edit_mesh(O(n).data); b.faces.ensure_lookup_table(); [b.faces[i].select_set(True) for i in range(6)]; bmesh.update_edit_mesh(O(n).data); bpy.ops.mesh.separate(type="SELECTED"); d.did("Separate")
        else: bpy.ops.transform.translate(value=(0, 0, .3)); d.did("Move")
        H.enter(O(n), "OBJECT"); d.did("Mode")
    return g
def reopen(d):
    p = os.path.join(tempfile.mkdtemp(), "a.blend"); old = d.old.name if getattr(d, "old", None) else None; bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); d.tick(); d.old = bpy.data.meshes.get(old) if old else None; d.learn()
def applied(d): d.sel("Ball"); O("Ball").modifiers.new("Sub", "DISPLACE").strength = .2; d.did("Add Modifier"); bpy.ops.object.modifier_apply(modifier="Sub", single_user=True); d.did("Apply Modifier")
def dyn(d): d.sel("Ball"); H.enter(O("Ball"), "SCULPT"); d.did("Mode"); bpy.ops.sculpt.dynamic_topology_toggle(); d.did("Dyntopo"); bpy.ops.sculpt.symmetrize(); d.did("Symmetrize"); bpy.ops.sculpt.dynamic_topology_toggle(); d.did("Dyntopo"); H.enter(O("Ball"), "OBJECT"); d.did("Mode")
def multi(d): d.sel("Ball"); O("Ball").modifiers.new("Multires", "MULTIRES"); bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK"); d.did("Subdivide")
def lib(d):
    p = os.path.join(tempfile.mkdtemp(), "l.blend"); bpy.data.libraries.write(p, {O("Spare").data}); 
    with bpy.data.libraries.load(p, link=True) as (a, b): b.meshes = a.meshes[:1]
    O("Ball").data = b.meshes[0]; d.did("Mesh")
def leftout(d):
    c = bpy.data.collections.new("Out"); C.scene.collection.children.link(c); c.objects.link(O("Ball")); C.scene.collection.objects.unlink(O("Ball")) if O("Ball").name in C.scene.collection.objects else None
    d.did("Move to Collection"); from hindsight.bl import filtering
    f = [n for n in dir(filtering) if "exclu" in n.lower()]; done = False
    for n in ("set_excluded", "exclude", "toggle_excluded"):
        if hasattr(filtering, n) and not done:
            try: getattr(filtering, n)(c, True); done = True
            except Exception as e: f.append(f"{n}: {e}")
    d.note = f"left out {runtime.is_excluded(O('Ball'))} {'' if done else f}"; d.did("Filter")
rec = lambda on: lambda d: (datarec.set_file_tracked(on), d.did("Everything"))
und = lambda d: d.undo(3); redo = lambda d: d.undo(3, bpy.ops.ed.redo); far = lambda d: d.undo(9); farre = lambda d: d.undo(9, bpy.ops.ed.redo)
away, back = pick("Ball", "Spare"), pick("Ball", "old"); ob = bpy.ops.object
su = lambda n: op("Make Single User", lambda: ob.make_single_user(object=True, obdata=True), n)
CASES = {
 "s1": [keep, *S("Ball", "B1"), away, back, edit("B1"), *S("Ball", "B1")], "s2": [keep, *S("Ball", "B1"), away, back, edit("Ball"), *S("Ball", "B1")],
 "c1": [keep, *S("Ball", "B1"), away, *S("B1"), back, edit("B1"), *S("Ball", "B1", "Ball")], "c2": [keep, *S("Ball", "B1"), away, *S("B1"), back, *S("Ball", "B1", "Ball")],
 "c3": [keep, *S("Ball", "B1"), away, *S("B1"), back, *S("B1", "Ball", "B1")], "c4": [keep, *S("Ball", "B1"), away, *S("B1"), back, *S("B2", "Ball", "B1")],
 "turns": S("Ball", "B1", "B2", "Ball", "B1"), "single B1": [*S("Ball", "B1"), su("B1"), *S("B1", "Ball", "B2")], "single owner": [*S("Ball", "B1"), su("Ball"), *S("Ball", "B1", "B2")],
 "convert": [*S("Ball", "B1"), op("Convert", lambda: ob.convert(target="MESH"), "B1"), *S("B1", "Ball")], "apply": [*S("Ball", "B1"), applied, *S("Ball", "B1", "B2")],
 "join": [*S("Ball", "B1"), op("Join", lambda: ob.join(), "Ball", "Cube"), *S("B1", "Ball")], "separate": [*S("Ball", "B1"), edit("Ball", True), *S("B1", "Ball")],
 "delete owner": [*S("Ball", "B1"), op("Delete", lambda: ob.delete(), "Ball"), *S("B1", "B2")], "undo between": [*S("Ball", "B1"), und, *S("B2"), away, *S("Ball"), und, *S("B1", "Ball")],
 "save open": [keep, *S("Ball", "B1"), away, *S("Ball"), reopen, back, *S("Ball", "B1")], "picked with steps": [*S("Spare", "Ball"), away, *S("Ball", "Spare", "Ball")],
 "far undo": [*S("Spare", "Ball"), away, *S("Ball"), far, farre, *S("Ball", "Spare")], "far undo 2": [*S("Spare", "Ball"), away, *S("Ball", "Ball"), far, *S("Ball", "Spare")],
 "dyntopo": [*S("Spare", "Ball"), away, dyn, *S("Ball", "Spare")], "multires": [*S("Spare", "Ball"), away, multi, *S("Spare")], "left out": [*S("Ball", "B1"), leftout, *S("B1", "B2")],
 "fake user": [keep, *S("Ball"), lambda d: setattr(d.old, "use_fake_user", True), away, *S("Ball"), back, *S("Ball", "B1")], "library": [keep, *S("Ball", "B1"), lib, *S("B1"), back, *S("Ball", "B1")],
 "record off on": [keep, *S("Spare", "Ball"), rec(False), away, *S("Ball"), rec(True), *S("Ball", "Spare"), back, *S("Ball", "B1")],
}
def run(name, acts, everywhere):
    d = D(everywhere); d.note = ""; i = -1; bad = []; n0 = 0
    try:
        for i, f in enumerate(acts): f(d)
        bad = d.walk()
    except BaseException as e: w = traceback.extract_tb(e.__traceback__); bad = [f"{'walk' if hasattr(d, 'unseen') else 'act'} {i}: {type(e).__name__} {str(e)[:60]} " + " < ".join(f"{x.name}:{x.lineno}" for x in w[-1:-9:-1])]
    finally: d.close()
    print("RESULT", V, TREE, name, "Global" if everywhere else "own", "strokes", d.strokes, "wrong", len(bad), "of", getattr(d, "places", 0), "unseen", getattr(d, "unseen", 0), d.note, "|", *bad[:2], flush=True)
if MODE == "cases":
    for n, a in CASES.items():
        if len(sys.argv) < 4 or n in sys.argv[3].split(","):
            for ev in (False, True): run(n, a, ev)
elif MODE == "panel":
    from hindsight.bl import ui_panel, warnings as hw
    def lines(n):
        got = []
        class L:
            def __getattr__(s, k): return lambda *a, **kw: (got.append(kw["text"]) if kw.get("text") else None, L())[1]
            def __setattr__(s, k, v): pass
        d.act_on(n)
        for k in dir(ui_panel):
            P = getattr(ui_panel, k)
            if isinstance(P, type) and issubclass(P, bpy.types.Panel) and "draw" in vars(P):
                class Me: layout = L()
                try:
                    if not hasattr(P, "poll") or P.poll(C): P.draw(Me(), C)
                except Exception as e: got.append(f"<{k}: {type(e).__name__} {e}>"[:80])
        return [t for t in got if "mesh" in t.lower() or "history" in t.lower() or t[0] == "<"][:6]
    for on in (True, False):
        d = D(False); datarec.set_file_tracked(on); told = []; t0 = runtime.tell
        runtime.tell = lambda t, *a, **k: (told.append(t), t0(t, *a, **k))[1]
        d.stroke("Spare"); d.stroke("Cube"); O("Spare").data = O("Cube").data; d.did("Mesh"); d.stroke("Spare"); d.act_on("Spare")
        own = [(getattr(runtime.find_object(e.target), "name", "?"), e.kind) for e in runtime.history_of(O("Spare")).entries]
        print("RESULT", V, TREE, "panel, everything", on, "strokes", d.strokes, "Spare's History", own, "told", told, "| lines", lines("Spare"), "| collect", [t for _k, t in hw.collect(C, O("Spare")) if "mesh" in t][:2] if hasattr(hw, "collect") else [n for n in dir(hw) if "l" in n][:9], flush=True)
        runtime.tell = t0; d.close()
elif MODE in ("ids", "monkey"):
    a, n = int(sys.argv[3]), int(sys.argv[4]); bad = 0; slow = 0
    for seed in range(a, a + n):
        r = random.Random(seed); d = D(r.random() < .5); log = []; names = ["Ball", "B1", "B2", "Cube", "Spare"]; none = 0
        try:
            for i in range(12):
                live = [x for x in names if x in bpy.data.objects]; x, y = r.choice(live), r.choice(live); k = r.choice("SSSSppeugmj" if MODE == "monkey" else "Sp"); log.append(k + x + (y if k in "pj" else ""))
                if MODE == "ids":
                    us = [runtime.obj_uid(o) for o in bpy.data.objects if runtime.obj_uid(o)] + ["made-up", "", "0" * 32]
                    for h in runtime.reg().all(): h.members[:] = r.sample(us, r.randint(1, 4))
                    for p in list(datarec._MESH_OWNER): datarec._MESH_OWNER[p] = r.choice(us)
                t = time.perf_counter()
                if k == "S": d.stroke(x)
                elif k == "p" and x != y: O(x).data = O(y).data; d.did("Mesh")
                elif k == "e": edit(x)(d)
                elif k == "u": d.undo(r.randint(1, 6))
                elif k == "g":
                    d.act_on(x); h = runtime.history_of(O(x)); e = len(runtime._groups(runtime._visible_uids())) if d.ev else len(h.entries) if h else 0
                    runtime.goto(C, r.randint(0, e), True); d.tick(); d.learn()
                elif k == "m": su(x)(d)
                elif k == "j" and x != y and len(live) > 3: op("Join", lambda: ob.join(), x, y)(d)
                slow = max(slow, time.perf_counter() - t)
                if k == "S" and d.strokes[-1] < 1: none += 1; print("RESULT", V, TREE, MODE, seed, "Global" if d.ev else "own", "stroke is no mesh step after", " ".join(log), flush=True) if MODE == "monkey" else None
        except BaseException as e:
            bad += 1; w = traceback.extract_tb(e.__traceback__)[-1]; print("RESULT", V, TREE, MODE, seed, "Global" if d.ev else "own", type(e).__name__, str(e)[:90], w.name, w.lineno, " ".join(log), flush=True)
        errs = [str(x)[:90] for x in list(getattr(runtime, "_ERRORS", {}) or [])[:2]]
        if errs: print("RESULT", V, TREE, MODE, seed, "errors", errs, " ".join(log), flush=True)
        d.close()
    print("RESULT", V, TREE, MODE, a, n, "ended with an error", bad, "slowest act s", round(slow, 2), flush=True)
elif MODE == "price":
    d = D(False); me = O("Ball").data
    for i in range(1000): o = bpy.data.objects.new(f"B{i + 10}", me); C.scene.collection.objects.link(o)
    d.did("Add"); d.stroke("Ball")
    for n in ("Ball", "B500"):
        d.act_on(n); H.enter(O(n), "SCULPT"); d.did("Mode"); v = []
        for i in range(25):
            H.fake_stroke(O(n), 100 + i); u = uid(O(n)); runtime._STROKE_SEEN.add(u); t = time.perf_counter(); runtime.commit(O(n)); v.append((time.perf_counter() - t) * 1000)
            if i % 5 == 4: d.tick()
        H.enter(O(n), "OBJECT"); d.did("Mode")
        print("PRICE", TREE, n, round(statistics.median(v), 3), flush=True)
os._exit(0)
