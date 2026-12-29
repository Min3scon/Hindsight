"""satread_play.py all SEED : every case in its own process on both trees | one CASE. Prints RESULT lines."""
import os, subprocess, sys, tempfile
CASES = ("swap", "swapfast", "objoff", "onoffon", "onofffast", "globalonoff", "addonswap", "offnew", "offnewfast", "back", "newfile", "newfile0", "two", "addonmid", "scopemid",
         "full", "linked", "sceneonly", "delete", "append", "play", "u_sus", "allnew", "mainoff", "allfast", "neverfast", "scopeload", "scopeswitch")
if sys.argv[1] == "price": CASES = ("price200", "price5000") * 5
W, B = os.environ["HS_W"], os.environ.get("HS_BASE")
DR, PS = "hindsight/bl/datarec.py", "hindsight/bl/persistence.py"
VARS = {
 "g1file": (DR, "        _scenes_there()\n    _rt()._journal(", "    _rt()._journal("),
 "g2obj": (DR, "        refresh_mesh_users()\n        _scenes_there()\n\n\n", "        refresh_mesh_users()\n\n\n"),
 "g3load": (PS, "        datarec._scenes_there()\n", ""),
 "g4idle": (DR, "        _SCENES_SEEN[1] = None      # look again when recording goes on\n", "        pass\n"),
 "g5tick": (DR, "        if _SCENES_SEEN[1] != len(bpy.data.scenes):\n", "        if False:\n"),
 "g6reset": (DR, "        _SCENES_SEEN[0] = None\n        _scenes_made([])", "        _scenes_made([])"),
 "g7guard": (DR, "    if not any(map(uid_tracked, _SCENES_SEEN[0] or ())):\n", "    if _SCENES_SEEN[0] is None:\n"),
}
if sys.argv[1] == "var":
    import shutil
    for v in sys.argv[3:] or VARS:
        d = os.path.join(tempfile.mkdtemp(), "v_" + v)
        for k in ("hindsight", "tests"): shutil.copytree(os.path.join(W, k), os.path.join(d, k))
        f, a, b = VARS[v]; f = os.path.join(d, f); t = open(f, encoding="utf-8").read()
        assert t.count(a) == 1, (v, t.count(a)); open(f, "w", encoding="utf-8").write(t.replace(a, b))
        for c in CASES:
            e = dict(os.environ, SAT_TREE=d, PYTHONPATH=d + os.pathsep + os.environ["HS_ENG"], PYTHONHASHSEED=sys.argv[2], BROWSER="true", BLENDER_USER_RESOURCES=os.path.abspath("r"))
            q = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), "one", c], env=e, capture_output=True, text=True, errors="replace", timeout=200)
            l = [x for x in q.stdout.splitlines() if x.startswith("RESULT")] or [f"RESULT DIED {c} " + (q.stdout + q.stderr)[-200:].replace("\n", " ")]
            print(f"{l[0]} [{v} seed {sys.argv[2]}]", flush=True)
    os._exit(0)
if sys.argv[1] in ("all", "price"):
    s = sys.argv[2]
    CASES = sys.argv[3:] or CASES
    for c in CASES:
        for t, w, eng in (("ours", W, os.environ["HS_ENG"]), ("base", B, os.environ["HS_BASE_ENG"])):
            e = dict(os.environ, SAT_TREE=w, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=s, BROWSER="true", BLENDER_USER_RESOURCES=os.path.abspath("r"))
            try:
                r = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), "one", c], env=e, capture_output=True, text=True, errors="replace", timeout=200)
                out = r.stdout + r.stderr
            except subprocess.TimeoutExpired:
                out = "TIMEOUT"
            l = [x for x in out.splitlines() if x.startswith("RESULT")] or [f"RESULT DIED {c} " + " | ".join([x for x in out.splitlines() if "Error" in x or "line " in x][-3:])]
            print("\n".join(f"{x} [{t} seed {s}]" for x in l), flush=True)
    os._exit(0)
W = os.environ["SAT_TREE"]; sys.path.insert(0, W)
import bpy, hindsight
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
C, D, V = bpy.context, bpy.data, sys.argv[2]
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))
tree = hindsight.__file__.replace(os.sep, "/").split("/")[-3]
bad, log, want = [], [], {}
glob = V != "globaloff"
NOA = V in ("swap", "swapfast", "addonswap", "objoff", "sceneonly", "offnew", "offnewfast", "back")   # A isn't recorded there
AN, MN = ("Cube", "Scene") if V.startswith("newfile") else ("A", "Main")


def win(): return C.window_manager.windows[0]
def tick(): runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()
def owner(h): return next((u for u in runtime.reg().by_object if runtime.reg().history_for(u) is h), "?")
def steps(): return {e.seq: (e.meta.get("label"), e.kind, repr(e.meta.get("extra"))) for h in runtime.reg().all() for e in h.entries}
def places(): return (runtime.scrub_info(C) or {"len": 0})["len"]
def shown(): C.view_layer.update(); return sorted((s.name, sorted((o.name, tuple(round(v, 3) for v in o.location)) for o in s.collection.all_objects if not (NOA and o.name == AN))) for s in D.scenes)
def end(name): C.view_layer.update(); bpy.ops.ed.undo_push(message=name); datarec.finish_operation(name); tick()
def allglobal():
    for s in D.scenes: s.hindsight.use_global = glob


def did(name, f, n=1):
    was, p = steps(), places()
    if name == "Move A":
        n = 0 if NOA else n
        log.append("rec " + ",".join(f"{x.name}={int(datarec.is_tracked(x))}" for x in (D.objects[AN], *D.scenes)) + f" all={int(datarec.file_tracked())}")
    f(); allglobal(); end(name)
    if name == "Move A":
        log.append("of " + ",".join(sorted(f"{getattr(idmap.find(owner(h)), 'name', '?')}:{e.meta.get('extra')} { {k: str(getattr(e, k, None))[:120] for k in (getattr(e, '__slots__', None) or vars(e)) if k not in ('meta', 'step', 'sound', 'seq')} if NOA else ''}"[:420] for h in runtime.reg().all() for e in h.entries if e.seq not in was)))
    now, m = steps(), places() - p
    gone = [k for k in was if now.get(k) != was[k]]
    log.append(f"{name} {m}({len(now) - len(was)})")
    if gone: bad.append(f"{name}: {len(gone)} older gone or changed")
    if glob and m != n: bad.append(f"{name}: {m} places, not {n}")
    want[places()] = shown()


def quiet(tag, k=6):
    was = steps()
    for _ in range(k): tick()
    if steps() != was: bad.append(f"{tag}: steps nobody made {len(steps()) - len(was)}")


def began():
    if steps(): bad.append(f"starting to record made {len(steps())} steps: " + ",".join(sorted(str(getattr(idmap.find(owner(h)), "name", "?")) for h in runtime.reg().all() for e in h.entries)))


def new_scene(kind="NEW", name="T1"):
    with C.temp_override(window=win()): bpy.ops.scene.new(type=kind)
    win().scene.name = name


def cube():
    T = D.scenes["T1"]; win().scene = T
    with C.temp_override(window=win(), scene=T, view_layer=T.view_layers[0]): bpy.ops.mesh.primitive_cube_add()
    C.view_layer.update(); max(T.objects, key=lambda o: o.session_uid).name = "TB"


def move(): D.objects["TB"].location.x += 2
def move_a(): D.objects[AN].location.y += 1
def main_front(): win().scene = D.scenes[MN]; C.view_layer.update(); tick()
def three(): did("New Scene", new_scene); did("Add Cube", cube); did("Move", move)


def walk():
    n, was, hit = places(), steps(), set()
    for p in (*range(n, -1, -1), *range(n + 1), 0, n):
        runtime.goto(C, p, final=True); tick(); s = shown()
        if p in want and s != want[p]: hit.add(p)
        if steps() != was: bad.append(f"walk at {p}: steps changed"); break
    if hit:
        k = min(hit); runtime.goto(C, k, final=True); tick(); a, b = dict(want[k]), dict(shown())
        bad.append(f"places {sorted(hit)} of {n} wrong; at {k}: scenes gone {sorted(set(a) - set(b))} more {sorted(set(b) - set(a))} " + str([(x, sorted(set(a[x]) ^ set(b[x]))[:3]) for x in a if x in b and a[x] != b[x]])[:200])
        runtime.goto(C, n, final=True); tick()
    log.append(f"walk {n}")


def undo(k=1):
    for _ in range(k): bpy.ops.ed.undo(); tick()


L.fresh_scene(); bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5); C.object.name = "A"; C.scene.name = "Main"
prefs.FORCE["record_scope"] = "EVERYTHING"
OFF = [i[0] for i in prefs.RECORD_SCOPE_ITEMS if i[0] != "EVERYTHING"][0]
if V in ("delete", "noidundo"): D.scenes.new("X").collection.objects.link(D.objects.new("XO", None))
lib = os.path.join(tempfile.gettempdir(), f"satread_{os.getpid()}.blend")
if V == "append":
    x = D.scenes.new("X"); x.collection.objects.link(D.objects.new("XO", None)); D.libraries.write(lib, {x})
    o = D.objects["XO"]; D.scenes.remove(x); D.objects.remove(o)
if V.startswith("newfile"):
    bpy.ops.wm.read_homefile(use_factory_startup=True)
    log.append(f"handler {any(f is runtime.on_load_post for f in bpy.app.handlers.load_post)} global by itself {C.scene.hindsight.use_global}")
    allglobal()
elif V in ("sceneonly", "offnew", "offnewfast", "back"): datarec.set_file_tracked(False); datarec.set_tracked(D.scenes["Main"], True)
elif V in ("swap", "swapfast", "noidundo", "addonswap", "price200"):
    datarec.set_file_tracked(False); datarec.set_tracked(D.objects["A"], True)
    if V == "noidundo":
        datarec.set_tracked(D.scenes["Main"], True); x = D.scenes["X"]
        if idmap.UID_PROP in x: del x[idmap.UID_PROP]
else: datarec.set_file_tracked(True)
allglobal(); C.view_layer.update(); bpy.ops.ed.undo_push(message="start")
if V != "newfile0": quiet("start")
want[0] = shown()
if V.startswith("price"):
    import time
    if V == "price200":
        for k in range(199): D.scenes.new(f"S{k}")
    else:
        me = D.meshes.new("m")
        for k in range(5000): C.scene.collection.objects.link(D.objects.new(f"O{k}", me))
        datarec.set_file_tracked(True)
    tick(); quiet("price"); t = []
    for _ in range(400):
        a = time.perf_counter(); datarec.tick(); t.append(time.perf_counter() - a)
    t.sort(); print("RESULT", "GOOD", bpy.app.version_string.split()[0], V, tree, "| tick ms median", round(t[200] * 1000, 4), "max", round(t[-1] * 1000, 3), "| steps", len(steps()), flush=True); os._exit(0)

if V == "globaloff":
    C.view_layer.objects.active = D.objects["A"]; i = runtime.scrub_info(C)
    did("Move A", move_a); a0, was = runtime.scrub_info(C), steps()
    did("New Scene", new_scene)
    for h in runtime.reg().all():
        for e in h.entries:
            if e.seq not in was:
                x = idmap.find(owner(h)); d = {k: str(getattr(e, k, None))[:150] for k in (getattr(e, "__slots__", None) or vars(e)) if k not in ("meta", "step", "sound")}
                if x is not None and x.name in ("A", "T1"): log.append(f"ENTRY of {x.name}: {e.meta.get('label')} {e.meta.get('extra')} {d}")
    log.append("entries in " + ",".join(sorted(str(getattr(idmap.find(owner(h)), "name", "?")) for h in runtime.reg().all() for e in h.entries if e.seq not in was)))
    main_front(); C.view_layer.objects.active = D.objects["A"]; a1 = runtime.scrub_info(C)
    log.append(f"A's own slider {a0 and (a0['pos'], a0['len'])} -> {a1 and (a1['pos'], a1['len'])}"); was = shown()
    runtime.goto(C, a1["len"] - 1, final=True); tick(); log.append(f"one back on A changes what is seen: {shown() != was}")
    runtime.goto(C, a1["len"], final=True); tick()
    if shown() != was: bad.append("A's slider back and forward: not the same")
elif V == "addonmid":
    hindsight.unregister(); new_scene(); hindsight.register(); allglobal(); bpy.ops.ed.undo_push(message="x"); main_front(); quiet("on again")
    want.clear(); want[places()] = shown(); did("Move A", move_a); did("Add Cube", cube); did("Move", move)
elif V == "scopemid":
    prefs.FORCE["record_scope"] = OFF; tick(); new_scene(); allglobal(); bpy.ops.ed.undo_push(message="x"); quiet("off")
    prefs.FORCE["record_scope"] = "EVERYTHING"; main_front(); quiet("on again")
    want.clear(); want[places()] = shown(); did("Move A", move_a); did("Add Cube", cube); did("Move", move)
elif V in ("full", "linked", "mfull", "mlinked"):
    if V[0] == "m": did("Move A", move_a)
    did("New Scene", lambda: new_scene("FULL_COPY" if "full" in V else "LINK_COPY")); did("Add Cube", cube); did("Move", move)
elif V == "append":
    did("Append", lambda: bpy.ops.wm.append(directory=lib + "/Scene/", filename="X")); log.append("X here " + str("X" in D.scenes))
    did("Move XO", lambda: setattr(D.objects["XO"].location, "x", 3)); three()
elif V == "two":
    def both():
        for k in ("T1", "T2"): D.scenes.new(k)
    did("Two Scenes", both); did("Add Cube", cube); did("Move", move)
elif V == "delete":
    def rem():
        win().scene = D.scenes["X"]
        with C.temp_override(window=win()): bpy.ops.scene.delete()
        win().scene = D.scenes["Main"]
    did("Delete Scene", rem); did("Move A", move_a); three()
elif V == "play":
    try:
        with C.temp_override(window=win(), screen=win().screen): bpy.ops.screen.animation_play()
    except Exception as e: log.append("animation_play " + str(e)[:60])
    log.append(f"playing {win().screen.is_animation_playing}")
    def frames(k):
        was = steps()
        for _ in range(k): C.scene.frame_set(C.scene.frame_current + 1); tick()
        if steps() != was: bad.append("Play made steps")
    frames(5); did("New Scene", new_scene); frames(5); did("Add Cube", cube); frames(3); did("Move", move)
elif V == "objoff":
    datarec.set_tracked(D.objects["A"], False); quiet("object off"); three()
elif V in ("allfast", "neverfast"):     # Everything on, and New Scene before the next tick
    datarec.set_file_tracked(False)
    if V == "neverfast": datarec.forget()
    quiet("off"); D.scenes.new("T0"); allglobal(); tick(); datarec.set_file_tracked(True); began()
    want.clear(); want[places()] = shown(); three()
elif V in ("scopeload", "scopeswitch"):     # a file opened, or Record switched, while the scope records strokes only
    prefs.FORCE["record_scope"] = OFF; tick()
    if V == "scopeload":
        f = os.path.join(tempfile.gettempdir(), f"satscope_{os.getpid()}.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); allglobal()
    else: datarec.set_file_tracked(False); datarec.set_file_tracked(True)
    quiet("scope off"); prefs.FORCE["record_scope"] = "EVERYTHING"; quiet("scope on"); began()
    want.clear(); want[places()] = shown(); three()
elif V in ("allnew", "mainoff"):
    sw = datarec.set_file_tracked if V == "allnew" else lambda on: datarec.set_tracked(D.scenes["Main"], on)
    sw(False); quiet("off"); D.scenes.new("T0"); allglobal(); sw(True); C.view_layer.update(); bpy.ops.ed.undo_push(message="x"); datarec.finish_operation("x"); quiet("on"); began()
    want.clear(); want[places()] = shown(); three()
elif V in ("onoffon", "onofffast"):
    for on in (False, True):
        datarec.set_file_tracked(on)
        if V == "onoffon": quiet(f"everything {on}")
    three()
elif V == "globalonoff":
    for on in (False, True):
        C.scene.hindsight.use_global = on; quiet(f"global {on}")
    three()
elif V == "addonswap":
    a, m = D.objects["A"], D.scenes["Main"]; datarec.set_tracked(a, False); quiet("nothing recorded")
    hindsight.unregister(); hindsight.register(); allglobal(); quiet("on again")
    datarec.set_file_tracked(False); datarec.set_tracked(m, True); quiet("scene on"); three()
elif V in ("offnew", "offnewfast"):
    m = D.scenes["Main"]; datarec.set_tracked(m, False)
    if V == "offnew": quiet("nothing recorded")
    D.scenes.new("T0"); allglobal(); datarec.set_tracked(m, True); C.view_layer.update(); bpy.ops.ed.undo_push(message="x"); datarec.finish_operation("x"); quiet("scene on"); began()
    want.clear(); want[places()] = shown(); three()
elif V == "back":     # only the made scene stays recorded, the slider takes it away and brings it back
    did("New Scene", new_scene); datarec.set_tracked(D.scenes["Main"], False); main_front(); n = places()
    was = steps(); runtime.goto(C, 0, final=True); tick(); quiet("gone"); datarec.finish_operation("x"); datarec.finish_operation("x"); tick()
    runtime.goto(C, n, final=True); tick(); quiet("back")
    if steps() != was: bad.append("back: steps changed")
    did("New Scene 2", lambda: new_scene(name="T2")); did("Add Cube", cube); did("Move", move)
elif V in ("swap", "swapfast"):
    a, m = D.objects["A"], D.scenes["Main"]
    datarec.set_tracked(a, False)
    if V == "swap": quiet("nothing recorded", 20)
    datarec.set_tracked(m, True); quiet("scene on"); three()
elif V == "noidundo":
    did("Move A", move_a); undo(); quiet("undone"); did("Move A", move_a); did("Move A", move_a)
elif V[:2] == "u_":     # m a move, s New Scene, u Ctrl+Z
    for ch in V[2:]:
        if ch == "m": did("Move A", move_a)
        elif ch == "s": did("New Scene", new_scene)
        else: undo()
        log.append(f"at {places()} scenes {len(D.scenes)}")
    if "T1" in D.scenes: did("Add Cube", cube); did("Move", move)
else: three()

if V != "globaloff":
    main_front(); walk(); did("Move A", move_a)
    if "TB" in D.objects: did("Move", move)
    walk()
    n, f = places(), os.path.join(tempfile.gettempdir(), f"satswap2_{os.getpid()}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); allglobal(); tick(); quiet("reopened")
    if places() != n: bad.append(f"reopened: {places()} places, not {n}")
    walk()
    if "TB" in D.objects: did("Move", move)
    def cube3():
        T = D.scenes["T3"]; win().scene = T; T.collection.objects.link(D.objects.new("O3", None)); C.view_layer.update()
    did("New Scene 3", lambda: new_scene(name="T3")); did("Add O3", cube3); did("Move O3", lambda: setattr(D.objects["O3"].location, "x", 5)); walk()
print("RESULT", "BAD " if bad else "GOOD", bpy.app.version_string.split()[0], V, tree, "|", "; ".join(log), "|", "; ".join(bad[:9])[:900], flush=True)
os._exit(0)
