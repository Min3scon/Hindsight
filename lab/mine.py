"""mine.py S 0-10 | mine.py B : both trees of lab.py. Child: mine.py s SEED WAY | mine.py b CASE WAY. Line: RES what way | verdict | log"""
import os, sys, subprocess, tempfile, time
ME = os.path.abspath(__file__); HERE = os.path.dirname(ME)
WAYS = ("ox", "oe", "gx", "ge"); CASES = ("timer", "timer_new", "jumps200", "undo30", "obj500", "crafted", "library", "pick_slider_stroke", "pick_stroke")
if sys.argv[1] in "SB":
    if sys.argv[1] == "S": a, b = map(int, sys.argv[2].split("-")); jobs = [("s", str(s), WAYS[s % 4]) for s in range(a, b)]
    else: jobs = [("b", c, w) for c in CASES for w in WAYS]
    for j in jobs:
        for name, w, eng in (("tip", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            d = tempfile.mkdtemp(); env = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, w)), TMPDIR=d, TEMP=d, HOME=d, HS_D=d, HS_TEST_TMP_OWNER="1")
            try: r = subprocess.run([sys.executable, ME, *j], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=280); o, rc = r.stdout + r.stderr, r.returncode
            except subprocess.TimeoutExpired as x: o, rc = str(x.stdout)[-3000:], "HANG"
            open(os.path.join(os.environ["HS_OUT"], f"{name}-{j[1]}-{j[2]}.txt"), "w").write(o[-60000:])
            l = [l for l in o.splitlines() if l.startswith("RES")]
            print(name, l[-1][:900] if l else f"RES {j[1]} {j[2]} | DIED {rc} | {o[-300:]!r}", flush=True)
    sys.exit()
what_, name, way = sys.argv[1:4]
sys.argv = [ME, name if what_ == "s" else "1", way, "1"]
src = open(os.path.join(HERE, "b1.py"), encoding="utf-8").read()
exec(compile(src.split("\ndef pos()")[0] + "\n" + next(l for l in src.splitlines() if l.startswith("def setup()")), "b1_head", "exec"), globals())
BAD, LOG, SIG, FULL = [], [], {}, [E]
pos = lambda: (lambda i: (i["pos"], i["len"]))(rt.scrub_info(C) or {"pos": 0, "len": 0})
def bad(k, w=""): BAD.append((k, len(LOG), LOG[-1] if LOG else "", str(w)[:150]))
def key():
    if G: return tuple(sorted((u, hid(h, h.cursor)) for u, h in hs().items()))
    a = C.view_layer.objects.active; h = rt.history_of(a) if a else None
    return next(((u, hid(x, x.cursor)),) for u, x in rt._REG.histories.items() if x is h) if h and h.entries else None
def sig():
    obs = [o for o in D.objects if o.type == "MESH" and o.users_scene] if G else [C.view_layer.objects.active]
    if FULL[0]: return tuple(sorted((o.name, crc(o.data), tuple(round(x, 4) for x in o.location), tuple((m.type, getattr(m, "levels", 0)) for m in o.modifiers)) for o in obs))
    return tuple(sorted((o.name, crc(o.data)) for o in obs))
def note(force=False):
    """what the screen shows at this place: the same as when the place was made"""
    k = key()
    if k is None: return
    if force or k not in SIG: SIG[k] = sig()
    elif SIG[k] != sig(): bad("WRONG", [x for x in sig() if x not in SIG[k]][:1] + [x for x in SIG[k] if x not in sig()][:1])
def go(to, drag=False):
    tick(); p, n = pos(); to = max(0, min(n, to)); LOG.append(f"go {p}->{to}/{n}{'d' if drag else ''}")
    if drag:
        if hasattr(rt, "begin_drag"): rt.begin_drag()
        for k in range(1, 5): rt.goto(C, p + round((to - p) * k / 5), final=False)
        rt.goto(C, to, final=True)
        if getattr(rt, "_DRAGGED", None) is not None: rt.end_drag()
    else: rt.goto(C, to, final=True)
    tick("Select"); p2, n2 = pos()
    if n2 != n: bad("LOST" if n2 < n else "MADE", (n, n2))
    if p2 != to: bad("REFUSED" if any("another mesh" in t for t in TOLD[-2:]) else "PLACE", (to, p2))
    note()
def did(k, f, step, count=True):
    """one action of a person: one step at the end, the slider on it"""
    p, n = pos(); LOG.append(f"{k} @{p}/{n}"); old = {(u, e.seq): id(e) for u, h in hs().items() for e in h.entries}; f(); p2, n2 = pos(); LOG[-1] += f"={p2}/{n2}"
    new = {(u, e.seq) for u, h in hs().items() for e in h.entries if old.get((u, e.seq)) != id(e)}
    for x in [x for x in SIG if new & set(x)]: del SIG[x]        # a number used again is another step
    if G and p < n and step: count = n2 >= p + 1 and n2 <= n + 1 and None      # Global keeps later steps of the other objects
    if count is False and step and G and p < n: bad('COUNT', ((p, n), (p2, n2)))
    if count:
        want = (p + 1, p + 1) if step else (p, n)
        if (p2, n2) != want: bad("COUNT" + ("-" if n2 < want[1] else "+" if n2 > want[1] else "@"), ((p2, n2), "not", want))
    note(force=True)
def brush(n): mode("SCULPT"); H.fake_stroke(D.objects[n], rnd.randrange(10 ** 6), n=12); tick("Stroke"); mode("OBJECT")
def undo(redo=False):
    p, n = pos(); LOG.append(f"{'redo' if redo else 'undo'} @{p}/{n}")
    try: (O.ed.redo if redo else O.ed.undo)()
    except RuntimeError: return
    tick(); n2 = pos()[1]
    if G and n2 < n: bad("LOST", (n, n2))
    note()
def every(on): E_ = on; prefs.FORCE["record_scope"] = "EVERYTHING" if on else "SCULPT"; datarec.set_file_tracked(on); tick()
def reopen():
    n, s = pos(), sig(); LOG.append("save_open"); a = C.view_layer.objects.active.name
    O.wm.save_as_mainfile(filepath=BLEND); O.wm.open_mainfile(filepath=BLEND); rec = prefs.FORCE["record_scope"]; setup(); prefs.FORCE["record_scope"] = rec; tick(); pick(a)
    if pos() != n: bad("OPENED", (n, pos()))
    if sig() != s: bad("OPENPIC")
    note()
def end():
    kinds = {}
    for b in BAD: kinds[b[0]] = kinds.get(b[0], 0) + 1
    print("LOG", LOG); [print("BAD", b) for b in BAD]
    print(f"RES {name} {way} | {' '.join(f'{k}:{n}' for k, n in sorted(kinds.items())) or 'OK'} | at {pos()} actions {len(LOG)} places {len(SIG)} {EXTRA} | {[b for b in BAD if b[0] != 'REFUSED'][:2]}", flush=True); sys.stdout.flush(); os._exit(0)
EXTRA = []; H.fresh(); setup()
for i, n in enumerate("ABC"): H.make_mesh(80, name=n, location=(3 * i, 0, 0))
if E: datarec.set_file_tracked(True)
tick("Start"); pick("A"); note(force=True)
if what_ == "s":
    on = E; made = 0; pool = ["stroke"] * 8 + ["move"] * 3 + ["mod", "unmod", "delete", "dup", "undo", "undo", "redo", "slider", "slider", "drag", "back", "every", "reopen"] + (["mesh"] if seed >= 27 else [])
    for _ in range(45):
        k = rnd.choice(pool); N = names(); n = rnd.choice(N)
        try:
            if k in ("stroke", "move", "mod", "unmod", "delete", "dup", "mesh"): pick(n); note() if key() in SIG else note(True)
            ob = D.objects[n]
            if k == "stroke": did(f"stroke {n}", lambda: brush(n), True)
            elif k == "move": did(f"move {n}", lambda: (O.transform.translate(value=(rnd.random() + .1, 0, 0)), tick("Move")), on)
            elif k == "mod": did(f"mod {n}", lambda: (O.object.modifier_add(type="SUBSURF"), tick("Add Modifier")), on)
            elif k == "unmod" and ob.modifiers: did(f"unmod {n}", lambda: (O.object.modifier_remove(modifier=ob.modifiers[-1].name), tick("Remove Modifier")), on)
            elif k == "delete" and len(N) > 2: did(f"delete {n}", lambda: (O.object.delete(), tick("Delete"), pick(names()[0])), on, G and on)
            elif k == "dup" and len(N) < 6: did(f"dup {n}", lambda: (O.object.duplicate(), tick("Duplicate")), on, G and on)
            elif k == "mesh": did(f"mesh {n}", lambda: (setattr(ob, "data", ob.data.copy()), tick("Mesh")), on, False)
            elif k in ("undo", "redo"): [undo(k == "redo") for _ in range(rnd.randint(1, 3))]
            elif k in ("slider", "drag"): go(rnd.randint(0, max(1, pos()[1])), k == "drag"); go(pos()[1]) if rnd.random() < .6 else None
            elif k == "back": go(pos()[1] - 1); go(pos()[1])
            elif k == "every": on = not on; FULL[0] = False; SIG.clear(); LOG.append(f"every {on}"); every(on); note(True)
            elif k == "reopen": reopen()
        except Exception as e:
            t = traceback.extract_tb(e.__traceback__); bad("ERROR", f"{type(e).__name__} {str(e)[:60]} {[f'{os.path.basename(x.filename)}:{x.lineno}' for x in t[-3:]]}"); mode("OBJECT")
    for x in names():
        pick(x)
        for t in range(pos()[1], -1, -max(1, pos()[1] // 8)): go(t)
        go(pos()[1])
        if G: break
    end()
if what_ == "r":                                            # a list of actions: stroke:A,off,dup:B,del:B.001,on,go:0,end,undo,open
    on = E
    for x in name.split(","):
        k, _, n = x.partition(":")
        if k in ("stroke", "dup", "del", "move"): pick(n); note(True)
        if k == "stroke": did(x, lambda: brush(n), True)
        elif k == "dup": did(x, lambda: (O.object.duplicate(), tick("Duplicate")), on, on)
        elif k == "del": did(x, lambda: (O.object.delete(), tick("Delete"), pick(names()[0])), on, on)
        elif k == "move": did(x, lambda: (O.transform.translate(value=(1, 0, 0)), tick("Move")), on)
        elif k in ("on", "off"): on = k == "on"; FULL[0] = False; SIG.clear(); LOG.append(k); every(on); note(True)
        elif k == "go": go(int(n))
        elif k == "end": go(pos()[1])
        elif k == "undo": undo()
        elif k == "open": reopen()
        if k == "del" or x == name.split(",")[-1]: EXTRA.append(f"{x}: {names()}")
    end()
A = lambda: D.objects["A"]
def walk():
    pick("A"); n = pos()[1]
    for t in (n, 0, n // 2, n, 1, n): go(t)
def strokes(k, who="A"):
    for _ in range(k): pick(who); did(f"stroke {who}", lambda: brush(who), True)
strokes(4)
try:
    if name.startswith("timer"):
        real = tick; busy = [0, 0]
        def tick(what=None):                        # bpy has no window, so no timers run: the add-on's timer goes off before every tick
            if not busy[0] and C.mode == "OBJECT":
                busy[0] = 1; busy[1] += 1; b = D.objects["B"]
                if name == "timer_new" and busy[1] % 5 == 0: old = b.data; b.data = old.copy()
                b.data.vertices[busy[1] % 40].co.z += .01; b.data.update(); busy[0] = 0
            real(what)
        FULL[0] = False; SIG.clear(); _s = sig; sig = lambda: tuple(x for x in _s() if x[0] != "B")   # B is the add-on's own
        strokes(3); walk(); strokes(2, "C"); walk(); reopen(); walk(); EXTRA.append(f"timer {busy[1]}")
    elif name == "jumps200":
        n = pos()[1]; t0 = time.time()
        for k in range(200): rt.goto(C, (k * 7) % (n + 1), final=bool(k % 3))
        rt.goto(C, n, final=True); EXTRA.append(f"200 in {time.time() - t0:.1f}s"); tick(); note(); 
        if pos() != (n, n): bad("COUNT", (pos(), n))
        strokes(2); walk()
    elif name == "undo30":
        for k in range(8): strokes(1, "AB"[k % 2] if G else "A"); go(rnd.randint(0, pos()[1])); go(pos()[1])
        for _ in range(30): undo()
        for _ in range(30): undo(True)
        for _ in range(7): undo()
        strokes(1); walk()
    elif name == "obj500":
        for i in range(497): o = D.objects.new(f"O{i}", D.objects["C"].data.copy()); C.collection.objects.link(o); o.location = (i % 25 * 3, 5 + i // 25 * 3, 0)
        tick("Import"); SIG.clear(); pick("A"); note(True); n0 = pos()[1]; strokes(3); strokes(2, "O7"); strokes(1); t0 = time.time(); walk(); EXTRA.append(f"6 jumps {time.time() - t0:.1f}s, steps {n0}->{pos()[1]}"); undo(); undo(); walk(); reopen(); walk()
    elif name.startswith("crafted"):
        strokes(2, "B"); b0 = crc(D.objects["B"].data); ha, hb = rt.history_of(A()), rt.history_of(D.objects["B"]); on = [{e.meta.get("on") for e in h.entries} - {None} for h in (ha, hb)]; EXTRA.append(f"ids A {len(on[0])} B {len(on[1])} other {on[0] != on[1]}")
        if G: go(pos()[1])
        mine_, theirs = (list(x or {"x"})[0] for x in on)
        for q, e in enumerate(ha.entries):
            if (name == "crafted_all" or q == 1) and e.meta.get("on"): e.meta["on"] = theirs if e.meta["on"] == mine_ else mine_
        LOG.append("crafted"); walk()
        if not G and crc(D.objects["B"].data) != b0: bad("VICTIM", "B")
        pick("A"); go(pos()[1]); reopen(); walk()
        if crc(D.objects["B"].data) != b0: bad("VICTIM", "B at the end")
    elif name == "library":
        lib = os.path.join(DIR, "lib.blend"); m = D.objects["C"].data.copy(); m.name = "LibMesh"; D.libraries.write(lib, {m}); D.meshes.remove(m)
        with D.libraries.load(lib, link=True) as (a, b): b.meshes = ["LibMesh"]
        L = D.meshes["LibMesh"] if D.meshes["LibMesh"].library else next(x for x in D.meshes if x.library); c0 = crc(L); p = pick("A"); LOG.append("A gets the linked mesh"); p.data = L; tick("Mesh"); SIG.clear(); note(True); walk()
        if crc(next(x for x in D.meshes if x.library)) != c0: bad("VICTIM", "the linked mesh")
        strokes(2, "B"); reopen(); walk(); pick("B"); go(0); go(pos()[1])
        if crc(next(x for x in D.meshes if x.library)) != c0: bad("VICTIM", "the linked mesh at the end")
    else:
        if E: every(False)
        pick("A"); go(pos()[1] - 2); LOG.append("another mesh"); A().data = D.objects["C"].data.copy(); tick("Mesh"); new = crc(A().data); n = pos()[1]
        if name == "pick_slider_stroke": go(n); EXTRA.append(f"picked mesh still there: {crc(A().data) == new}")
        did("stroke A", lambda: brush("A"), True, False); EXTRA.append(f"steps {n}->{pos()[1]}")
except Exception as e:
    t = traceback.extract_tb(e.__traceback__); bad("ERROR", f"{type(e).__name__} {str(e)[:60]} {[f'{os.path.basename(x.filename)}:{x.lineno}' for x in t[-3:]]}")
end()
