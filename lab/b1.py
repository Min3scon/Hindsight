"""b1.py SEEDS [TREE ENG]: a student's hour, twenty sessions a way (own/Global, Everything on/off), contents compared.
Without TREE: both trees of lab.py. Lines: RES seed way | verdict | what"""
import os, sys, subprocess, json, tempfile
ME = os.path.abspath(__file__)
if len(sys.argv) < 3:
    for name, w, eng in (("tip", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
        a, b = map(int, sys.argv[1].split("-"))
        for s in range(a, b):
            for g in "og":
                for e in "xe":
                    d = tempfile.mkdtemp(); env = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, w)), TMPDIR=d, TEMP=d, HOME=d, HS_D=d, HS_TEST_TMP_OWNER="1")
                    for part in "12":
                        try:
                            r = subprocess.run([sys.executable, ME, str(s), g + e, part], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=240)
                            o = r.stdout + r.stderr
                        except subprocess.TimeoutExpired as x: o = f"RES {s} {g+e} {part} | HANG | " + str(x.stdout)[-200:]
                        open(os.path.join(os.environ["HS_OUT"], f"{name}-{s}-{g+e}-{part}.txt"), "w").write(o[-60000:])
                        l = [l for l in o.splitlines() if l.startswith("RES")]
                        print(name, l[-1][:1500] if l else f"RES {s} {g+e} {part} | DIED | {o[-500:]!r}", flush=True)
    sys.exit()
import random, traceback, zlib, hashlib, pickle, math
import bpy, numpy as np
import tests.harness as H
from hindsight.bl import datarec, prefs, persistence, runtime as rt
from hindsight.core.types import SETTINGS
seed, way, part = int(sys.argv[1]), sys.argv[2], sys.argv[3]
G, E = way[0] == "g", way[1] == "e"
C, D, O = bpy.context, bpy.data, bpy.ops
DIR = os.environ["HS_D"]; BLEND, NOTE = os.path.join(DIR, "s.blend"), os.path.join(DIR, "note.pkl")
rnd = random.Random(f"{seed}{way}{part}")
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="Hindsight jump": bool(O.ed.undo_push(message=message))
rt.DEBOUNCE, datarec._settle_time = 0, lambda: 0
SETTINGS.crash_recovery = "INTERRUPTED"
TOLD = []; tell = rt.tell
rt.tell = lambda t, *a, **k: (TOLD.append(str(t)[:90]), tell(t, *a, **k))[1]
DBG = []
BAD, LOG, SEEN, CNT = [], [], {}, {"slides": 0, "compared": 0, "stopped": 0}
hs = lambda: {u: h for u, h in rt._REG.histories.items() if h.entries}
def bad(kind, what): BAD.append((kind, len(LOG), LOG[-1] if LOG else "", str(what)[:160]))
def dig(x, m):
    if isinstance(x, np.ndarray): m.update(str(x.dtype).encode()); m.update(np.ascontiguousarray(x).tobytes())
    elif isinstance(x, dict):
        for k in sorted(x, key=repr): m.update(repr(k).encode()); dig(x[k], m)
    elif isinstance(x, (list, tuple)):
        for y in x: dig(y, m)
        m.update(b";")
    elif hasattr(x, "__dataclass_fields__"):
        for k in x.__dataclass_fields__: dig(getattr(x, k), m)
    else: m.update(repr(x).encode())
def sha(h, i):
    m = hashlib.sha1(); dig(h.step(i), m); return m.hexdigest()[:10]
def what(h, i):
    x = h.step(i); m = hashlib.sha1()
    if x is None: return 'UNREAD', h.entries[i].meta.get('label'), i, h.reach(), h.cursor, len(h.entries), h.entries[i].sound, str((h.entries[i].meta.get('extra') or {}).get('mesh')), h.entries[i].meta.get('kind')
    dig([x.label, x.kind, x.target, x.deltas, x.before, x.after, x.records], m); return x.label, x.kind, m.hexdigest()[:8]
def whats(): return {u: (h.cursor, [what(h, i) for i in range(len(h.entries))]) for u, h in hs().items()}
def contents(): return {u: [(e.seq, e.meta.get("label"), sha(h, i)) for i, e in enumerate(h.entries)] for u, h in hs().items()}
def crc(me):
    a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a); return len(me.vertices), hashlib.sha1(a.tobytes()).hexdigest()[:10]
def scene(): return {o.name: (o.data.as_pointer(), crc(o.data)) for o in D.objects if o.type == "MESH" and o.users_scene}
def tick(what=None):
    C.view_layer.update()
    if what:
        O.ed.undo_push(message=what)
        if what != 'Stroke': datarec.finish_operation(what)
    rt._tick_once(); rt._tick_once()
def names(): return sorted(o.name for o in C.view_layer.objects if o.type == "MESH")
def mode(m):
    if C.view_layer.objects.active and C.mode != m and C.view_layer.objects.active.mode != m: O.object.mode_set(mode=m); tick("Mode")
def pick(n, *more):
    mode("OBJECT")
    for o in C.view_layer.objects: o.select_set(o.name == n or o.name in more)
    C.view_layer.objects.active = D.objects[n]; tick("Select"); return D.objects[n]
hid = lambda h, c: h.entries[c - 1].seq if c else 0
def look():
    """the shape of an object at the place its history stands at is always the one seen there first"""
    DBG.append([(u, h.enabled, len(h.members), h.cursor, list(h.members)) for u, h in hs().items()])
    for u, h in hs().items():
        o = rt.find_object(list(h.members)[0]) if h.members else None
        if isinstance(o, bpy.types.Object) and o.type == "MESH" and o.data.users == 1 and h.enabled and len(h.members) == 1 and not (hasattr(h, "away") and h.away()):
            k = (u, hid(h, h.cursor)); CNT["compared"] += 1
            if SEEN.setdefault(k, crc(o.data)) != crc(o.data): bad("PICTURE", (o.name, k[1], SEEN[k], crc(o.data)))
def slide(to, drag=False):
    i = rt.scrub_info(C)
    if not i: return
    tick(); rt.bridge_paused(list(rt.reg().all())); i = rt.scrub_info(C); n = i["len"]; to = max(0, min(n, round(to * n)))
    LOG.append(f"slide {i['pos']}->{to}/{n}{'d' if drag else ''}"); CNT["slides"] += 1
    was, sc, cur = contents(), scene(), {u: h.cursor for u, h in hs().items()}
    act = C.view_layer.objects.active; ap = act.data.as_pointer() if act and act.type == "MESH" else 0; t0 = len(TOLD)
    if drag:
        if hasattr(rt, 'begin_drag'): rt.begin_drag()
        for k in range(1, 5): rt.goto(C, i["pos"] + round((to - i["pos"]) * k / 5), final=False)
        rt.goto(C, to, final=True)
        if getattr(rt, '_DRAGGED', None) is not None and hasattr(rt, "end_drag"): rt.end_drag()
    else: rt.goto(C, to, final=True)
    CNT["stopped"] += any("another mesh" in t for t in TOLD[t0:])
    tick("Select"); now, sn = contents(), scene()
    for u in was:
        a, b = was[u], now.get(u, [])
        if [x[0] for x in a] != [x[0] for x in b[:len(a)]]: bad("LOST", (rt.reg().histories[u].uid if u in rt.reg().histories else u, [x[:2] for x in a if x not in b], len(a), len(b)))
        elif a != b[:len(a)]: bad("CHANGED", [x[:2] for x, y in zip(a, b) if x != y])
        elif len(b) > len(a): bad("NEW", [x[:2] for x in b[len(a):]])
    moved = {p for u, h in hs().items() if cur.get(u) != h.cursor for m in h.members for o in [rt.find_object(m)] if isinstance(o, bpy.types.Object) and o.type == "MESH" for p in [o.data.as_pointer()]}
    moved |= {ap} | {sc[o.name][0] for u, h in hs().items() if cur.get(u) != h.cursor for m in h.members for o in [rt.find_object(m)] if isinstance(o, bpy.types.Object) and o.name in sc}
    for n_ in sc:
        if n_ in sn and sn[n_] != sc[n_] and sc[n_][0] not in moved and sn[n_][0] not in moved: bad("OTHER", (n_, sc[n_][1], sn[n_][1]))
    look()
def pos(): return (rt.scrub_info(C) or {"pos": 0})["pos"], (rt.scrub_info(C) or {"len": 0})["len"]
def stroke(n):
    ob = pick(n)
    if len(ob.data.vertices) == 0: return
    mode("SCULPT"); H.fake_stroke(ob, rnd.randrange(10 ** 6), n=12); tick("Stroke")
    if rnd.random() < .3: H.fake_stroke(ob, rnd.randrange(10 ** 6), n=5); tick("Stroke")
    mode("OBJECT")
def act(k):
    N = names()
    if not N: return
    n = rnd.choice(N); m = rnd.choice([x for x in N if x != n] or [n]); r = rnd.random()
    LOG.append(f"{k} {n} {m}" if k in ("link", "join") else f"{k} {n}")
    if k == "stroke": stroke(n)
    elif k == "turns":
        for x in (N * 2)[:3]: stroke(x)
    elif k == "move": pick(n); O.transform.translate(value=(r, 0, 0)); tick("Move")
    elif k == "back_stroke_forward":
        slide(r); stroke(n); slide(1.0)
    elif k == "slider":
        slide(r); slide(rnd.random(), True)
    elif k == "end": slide(1.0)
    elif k == "delete":
        if len(N) > 1: pick(n); O.object.delete(); tick("Delete"); slide(r); slide(1.0)
    elif k == "undo_redo":
        slide(r)
        for _ in range(rnd.randint(1, 4)): O.ed.undo(); tick()
        if r < .5: slide(rnd.random())
        else:
            for _ in range(rnd.randint(1, 4)): O.ed.redo(); tick()
        slide(rnd.random())
    elif k == "dup": pick(n); O.object.duplicate(); tick("Duplicate"); stroke(C.view_layer.objects.active.name)
    elif k == "alt+d": pick(n); O.object.duplicate(linked=True); tick("Duplicate Linked"); slide(r); slide(1.0)
    elif k == "link":
        if n != m: pick(n, m); O.object.make_links_data(type="OBDATA"); tick("Link Object Data"); slide(r); slide(1.0)
    elif k == "single": pick(n); O.object.make_single_user(object=False, obdata=True); tick("Make Single User"); stroke(n); slide(r)
    elif k == "join":
        if n != m and len(N) > 2: pick(n, m); (O.hindsight.join() if hasattr(O.hindsight, "join") and "hindsight.join" in OPS else O.object.join()); tick("Join"); stroke(n); slide(r); slide(1.0)
    elif k == "separate":
        ob = pick(n); half = len(ob.data.vertices) // 2
        if half < 9: return
        co = [v.co.x for v in ob.data.vertices]; mid = sorted(co)[half]
        for f in ob.data.polygons: f.select = all(co[v] < mid for v in f.vertices)
        for v in ob.data.vertices: v.select = co[v.index] < mid
        mode("EDIT"); O.mesh.select_mode(type="FACE")
        try: O.mesh.separate(type="SELECTED"); tick("Separate")
        finally: mode("OBJECT")
        slide(r); slide(1.0)
    elif k == "pause": pick(n); O.hindsight.turn_off(); tick(); stroke(n); slide(r); pick(n) if n in names() else None; OFF.add(n)
    elif k == "resume":
        for x in sorted(OFF):
            if x in N: pick(x); O.hindsight.turn_on(); tick()
        OFF.clear(); stroke(n); slide(r)
    elif k == "save": O.wm.save_as_mainfile(filepath=BLEND); tick()
    elif k == "save_open":
        O.wm.save_as_mainfile(filepath=BLEND); was = whats(); O.wm.open_mainfile(filepath=BLEND); setup(); tick(); same_steps(was, "OPENED")
    else: raise ValueError(k)
    look()
def same_steps(was, kind):
    now = whats()
    for u in now:
        un = [x for x in now[u][1] if x[0] == 'UNREAD']
        if un: bad('UNREAD', (kind, u[:4], sum(x[0] == 'UNREAD' for x in was.get(u, (0, []))[1]), 'before', un[:2]))
    for u in was:
        a, b = was[u][1], now.get(u, (0, []))[1]
        if a != b[:len(a)]: bad(kind, (u[:4], len(a), was[u][0], len(b), "gone", [x for x in a if x not in b][:4], "new", [x for x in b if x not in a][:3]))
def setup(): SETTINGS.crash_recovery = 'INTERRUPTED'; rt.DEBOUNCE = 0; rt.set_global(C, G); prefs.FORCE["record_scope"] = "EVERYTHING" if E else "SCULPT"
OPS = {f"hindsight.{x}" for x in dir(O.hindsight)}
OFF = set()
KINDS = ["turns", "back_stroke_forward", "slider", "delete", "undo_redo", "dup", "alt+d", "link", "single", "join", "separate", "pause", "resume", "save_open", "stroke", "move", "end", "undo_redo", "back_stroke_forward"]
def hour(first, kinds):
    for k in first + kinds:
        try: act(k)
        except Exception as e:
            t = traceback.extract_tb(e.__traceback__); bad("ERROR", f"{type(e).__name__} {str(e)[:70]} {[f'{os.path.basename(x.filename)}:{x.lineno}' for x in t[-3:]]}")
            try: mode("OBJECT")
            except Exception: pass
def out():
    kinds = {}
    for b in BAD: kinds[b[0]] = kinds.get(b[0], 0) + 1
    print("DBG", DBG[:3]); print("LOG", LOG); [print("BAD", b) for b in BAD]
    print(f"RES {seed} {way} {part} | {' '.join(f'{k}:{n}' for k, n in sorted(kinds.items())) or 'OK'} | {CNT} steps {sum(len(h.entries) for h in hs().values())} | {[b for b in BAD if b[0] != 'NEW'][:3]}", flush=True)
if part == "1":
    H.fresh(); setup()
    for i, n in enumerate("ABC"): H.make_mesh(80 + (40 * i if seed % 2 else 0), name=n, location=(3 * i, 0, 0)); 
    if E: datarec.set_file_tracked(True)
    tick("Start"); k = KINDS[:]; rnd.shuffle(k)
    hour(["turns", "slider", "end"], k[:12]); act("save"); hour([], ["stroke", *(k[12:16] if seed % 2 else ["turns", "end", "slider", "end", "turns"]), "stroke"])
    tick(); persistence.current_journal().flush(); print('JOURNAL', SETTINGS.crash_recovery, persistence.journal_dir(), [(f, os.path.getsize(os.path.join(r, f))) for r, _, fs in os.walk(persistence.journal_dir()) for f in fs])
    pickle.dump((whats(), {n: s[1] for n, s in scene().items()}, SEEN, sorted(OFF)), open(NOTE, "wb")); out()
    sys.stdout.flush(); os.kill(os.getpid(), 9) if os.name != "nt" else os._exit(9)
else:
    from tests import test_bl_crash_objects as T
    was, shapes, SEEN_, off = pickle.load(open(NOTE, "rb")); H.fresh(); setup()
    LOG.append("open after the crash"); T.opened(BLEND); setup(); tick(); same_steps(was, "CRASH")
    got = {n: s[1] for n, s in scene().items()}
    if got != shapes: bad("CRASHPIC", [(n, shapes.get(n), got.get(n)) for n in sorted({*got, *shapes}) if got.get(n) != shapes.get(n)])
    OFF |= set(off)
    k = KINDS[:]; rnd.shuffle(k); hour(["slider", "end"], ["resume", *k[:8]])
    for i in range(0, 21, 4):
        try: slide(i / 20)
        except Exception as e:
            t = traceback.extract_tb(e.__traceback__); bad('ERROR', f"{type(e).__name__} {str(e)[:70]} {[f'{os.path.basename(x.filename)}:{x.lineno}' for x in t[-3:]]}")
    out(); sys.stdout.flush(); os._exit(0)
