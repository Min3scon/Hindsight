"""b2.py NAMES: attacks on ids, meta, handlers and modes, one process an attack, both trees of lab.py. Lines: RES name way | verdict"""
import os, sys, subprocess, tempfile
ME = os.path.abspath(__file__); HERE = os.path.dirname(ME)
NAMES = ["id_copied", "id_copied_mid", "id_missing", "id_missing_all", "id_two", "id_odd", "id_swapped", "stands", "stands_odd", "object_id_copied",
         "on_odd", "on_other", "on_gone", "mesh_kind_odd", "mesh_now_odd", "handler", "handler_topology", "render", "playback", "movie", "modal", "handler_goto", "plain"]
if len(sys.argv) == 4 and sys.argv[1] == "rep":
    todo, WAYS = [sys.argv[2]] * int(sys.argv[3]), ("ox",)
else: WAYS = ("ge", "oe", "gx", "ox")
if len(sys.argv) == 2 or sys.argv[1] == "rep":
    if len(sys.argv) == 2: todo = NAMES if sys.argv[1] == "all" else sys.argv[1].split(",")
    for n in todo:
        for way in WAYS:
            for name, w, eng in (("tip", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
                d = tempfile.mkdtemp()
                env = dict(os.environ, PYTHONPATH=os.pathsep.join((eng, w)), TMPDIR=d, HOME=d, HS_D=d, HS_TEST_TMP_OWNER="1")
                try:
                    r = subprocess.run([sys.executable, ME, "7", way, n], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=100)
                    o = r.stdout + r.stderr
                except subprocess.TimeoutExpired as x: o = f"RES {n} {way} | HANG | {str(x.stdout)[-300:]}"
                open(os.path.join(os.environ["HS_OUT"], f"{name}-{n}-{way}.txt"), "w").write(o[-60000:])
                l = [l for l in o.splitlines() if l.startswith("RES")]
                print(name, l[-1][:900] if l else f"RES {n} {way} | DIED {r.returncode} | {o[-400:]!r}", flush=True)
    sys.exit()
src = open(os.path.join(HERE, "b1.py"), encoding="utf-8").read()
src = src.split("\ndef pos()")[0] + "\n" + next(l for l in src.splitlines() if l.startswith("def setup()"))
exec(compile(src, "b1_head", "exec"), globals())
from hindsight.bl import idmap
name = sys.argv[3]; UID, STANDS = idmap.UID_PROP, "_hindsight_stands"
rnd = random.Random(way)
EXTRA = []
_slide = slide
shared = lambda: {o.data.as_pointer() for o in D.objects if o.type == "MESH" and o.data.users - o.data.use_fake_user > 1}
def slide(to, drag=False):
    """and: an object whose own history stands still keeps its shape, whatever mesh the mover uses"""
    tick(); rt.bridge_paused(list(rt.reg().all()))
    sc, cur, sh = scene(), {u: h.cursor for u, h in hs().items()}, shared()
    who = {o.name: u for u, h in hs().items() for m in h.members for o in [rt.find_object(m)] if isinstance(o, bpy.types.Object)}
    act = C.view_layer.objects.active
    try: _slide(to, drag)
    except Exception as e:
        t = traceback.extract_tb(e.__traceback__); bad("ERROR", f"{type(e).__name__} {str(e)[:80]} {[f'{os.path.basename(x.filename)}:{x.lineno}' for x in t[-3:]]}")
    now, h2 = scene(), hs(); sh |= shared()
    for n in sc:
        u = who.get(n)
        if n in now and now[n][1] != sc[n][1] and n != (act.name if act else "") and (u is None or u in h2 and h2[u].cursor == cur[u]): bad("VICTIM_SHARED" if {sc[n][0], now[n][0]} & sh else "VICTIM", (n, sc[n][1], now[n][1]))
def stroke(n):
    ob = pick(n); mode("SCULPT"); H.fake_stroke(ob, rnd.randrange(10 ** 6), n=12); tick("Stroke"); mode("OBJECT")
def walk(n="A"):
    if sum(len(h.entries) for h in hs().values()) < 9:      # a stroke at the end of the last walk cut them
        slide(1); [stroke_at(x) for x in (n, 'Z', 'B', n, 'Z')]
    pick(n)
    for to in (.6, .2, 1, 0, .5, .8, 1): slide(to)
    slide(.3, True); stroke_at(n); slide(1); slide(0); slide(1)
def stroke_at(n):
    try: stroke(n)
    except Exception as e: bad("ERROR", f"stroke {type(e).__name__} {str(e)[:80]}")
def metas(n): return [e.meta for h in hs().values() for e in h.entries if e.target in {D.objects[n].get(UID), None}]
def setx(m, **kw): m["extra"] = dict(m.get("extra") or {}, **kw)
def link(a, b): pick(a); D.objects[a].data = D.objects[b].data; tick("Mesh")
H.fresh(); setup()
for i, n in enumerate("ABZ"): H.make_mesh(80, name=n, location=(3 * i, 0, 0))
if E: datarec.set_file_tracked(True)
tick("Start")
for _ in range(3):
    for n in "ABZ": stroke(n)
A, B, Z = (D.objects[n] for n in "ABZ")
ODD = (5, 1.5, "", "x" * 300, "é\U0001f600", [1, 2, 3], {"a": 1}, True)
if name == "id_copied": Z.data[UID] = A.data.get(UID) or "aa"; link("A", "Z"); walk(); walk("Z")
elif name == "id_copied_mid": slide(.4); Z.data[UID] = A.data.get(UID) or "aa"; link("A", "Z"); walk(); walk("Z")
elif name == "id_missing": A.data.pop(UID, None); tick(); walk(); link("A", "Z"); Z.data.pop(UID, None); walk()
elif name == "id_missing_all":
    for m in D.meshes: m.pop(UID, None)
    idmap.forget(); tick(); walk(); link("A", "Z"); walk(); walk("Z")
elif name == "id_two":
    m = A.data.copy(); A.data[UID] = A.data.get(UID) or "aa"; m[UID] = A.data[UID]; pick("B"); B.data = m; tick("Mesh"); stroke("B"); walk("B"); walk("A"); walk("Z")
elif name == "id_odd":
    for v in ODD:
        try: A.data[UID] = v
        except Exception: continue
        link("B", "A"); walk("A"); slide(1)
elif name == "id_swapped": a, z = A.data.get(UID) or "aa", Z.data.get(UID) or "zz"; A.data[UID], Z.data[UID] = z, a; tick(); walk(); link("A", "Z"); walk(); walk("Z")
elif name == "stands": Z.data[STANDS] = f"{A.get(UID)}:{A.data.get(UID)}"; link("A", "Z"); walk(); walk("Z")
elif name == "stands_odd":
    for v in ODD:
        Z.data[STANDS] = v; link("A", "Z"); walk(); slide(1)
elif name == "object_id_copied": B[UID] = A.get(UID); tick(); walk(); walk("B"); walk("Z")
elif name in ("on_odd", "mesh_kind_odd", "mesh_now_odd"):
    if name == "mesh_now_odd": m = A.data.copy(); pick("A"); A.data = m; tick("Mesh"); stroke("A")
    k = {"on_odd": "on", "mesh_kind_odd": "mesh", "mesh_now_odd": "mesh_now"}[name]
    for v in (*ODD, None):
        old = [dict(m.get("extra") or {}) for m in metas("A")]
        for m in metas("A"):
            if name != "mesh_now_odd" or "mesh_now" in (m.get("extra") or {}): setx(m, **{k: v})
        pick("A"); [slide(t) for t in (.6, .1, 1)]
        for m, o in zip(metas("A"), old): m["extra"] = o
        slide(1)
    walk("Z")
elif name == "on_other": [setx(m, on=Z.data.get(UID)) for m in metas("A")]; walk(); link("A", "Z"); walk(); walk("Z")
elif name == "on_gone": [setx(m, on="0123456789abcdef") for m in metas("A")]; walk(); walk("Z")
elif name in ("handler", "handler_topology", "handler_goto"):
    busy = [0]; count = [0]
    def h(sc, dg=None):
        if busy[0]: return
        busy[0] = 1; count[0] += 1
        try:
            if name == "handler": B.data.vertices[0].co.z += .001
            elif name == "handler_topology" and count[0] < 200 and B.mode == "OBJECT": B.data.vertices.add(1)
            elif name == "handler_goto" and count[0] < 60: rt.goto(C, count[0] % 5, final=True)
        finally: busy[0] = 0
    bpy.app.handlers.depsgraph_update_post.append(h); tick(); walk(); walk("Z"); bpy.app.handlers.depsgraph_update_post.remove(h); tick("After"); walk(); EXTRA.append(f"handler ran {count[0]}")
elif name == "render":
    s = C.scene; s.render.engine = "CYCLES"; s.cycles.samples = 1; s.cycles.device = "CPU"; s.render.resolution_x = s.render.resolution_y = 16; s.render.filepath = os.path.join(DIR, "r.png")
    c = D.objects.new("Cam", D.cameras.new("Cam")); C.collection.objects.link(c); s.camera = c; tick("Camera"); ran = []
    def during(*a):
        for t in (0, 2, 9): rt.goto(C, t, final=True); ran.append(t)
    pick("A")
    for hd in ("render_pre", "render_post", "render_init", "render_complete"):
        L = getattr(bpy.app.handlers, hd); L.append(during)
        try: O.render.render(write_still=True)
        except Exception as e: bad("ERROR", f"{hd} {str(e)[:90]}")
        L.remove(during); tick()
    EXTRA.append(f"jumps in render {len(ran)}"); walk(); walk("Z")
elif name == "playback":
    A.keyframe_insert("location", frame=1); A.location.x = 4; A.keyframe_insert("location", frame=20); tick("Key"); n = [0]
    def fc(s, dg=None): n[0] += 1; rt.goto(C, n[0] % 9, final=n[0] % 2 == 0)
    bpy.app.handlers.frame_change_post.append(fc)
    for f in range(1, 40): C.scene.frame_set(f)
    bpy.app.handlers.frame_change_post.remove(fc); EXTRA.append(f"frames {n[0]}"); tick(); walk(); walk("Z")
elif name == "movie":
    p = C.scene.hindsight; p.movie_mode = True; tick()
    for t in (.2, .9, .5): slide(t)
    stroke_at("B"); slide(.4); p.movie_mode = False; tick(); walk(); walk("Z")
elif name == "modal":
    real = datarec._operation_running; datarec._operation_running = lambda *a, **k: True; walk(); datarec._operation_running = real; tick(); walk(); walk("Z")
elif name.startswith("left_"):
    datarec.set_file_tracked(False); tick()
    M = A.data; new = Z.data.copy(); keep = crc(M)
    if name == "left_keys": A.shape_key_add(name="Basis"); A.shape_key_add(name="K").data[0].co.z += 1; tick("Key")
    if name == "left_topology": stroke("A"); pick("A"); M.vertices.add(2); tick("Verts"); stroke_at("A")
    pick("A"); slide(.4); at = crc(M)
    if name == "left_shared": o = D.objects.new("O", M); C.collection.objects.link(o); tick("Copy")
    a = rt.scrub_info(C); pick("A"); A.data = new; tick("Mesh"); now0 = crc(new)
    for t in (0, .5, 1, .2, 1): slide(t)
    b = rt.scrub_info(C); left = crc(M); stroke_at("A"); slide(0); slide(1); e = rt.scrub_info(C)
    EXTRA.append(f"list {a['len']}>{b['len']}>{e['len']} the left mesh kept {left == at} told {TOLD[-1:]}")
elif name == "plain": walk(); link("A", "Z"); walk(); walk("Z"); walk("B")
else: raise SystemExit("no such attack " + name)
kinds = {}
for b in BAD: kinds[b[0]] = kinds.get(b[0], 0) + 1
print("LOG", LOG); [print("BAD", b) for b in BAD]
print(f"RES {name} {way} | {' '.join(f'{k}:{n}' for k, n in sorted(kinds.items())) or 'OK'} | {CNT} steps {sum(len(h.entries) for h in hs().values())} {EXTRA} | {[b for b in BAD if b[0] not in ('NEW', 'PICTURE')][:2]}", flush=True)
sys.stdout.flush(); os._exit(0)
