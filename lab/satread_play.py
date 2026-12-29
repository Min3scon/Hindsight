"""satread_play.py all SEED : every case in its own process on both trees | one CASE. Prints RESULT lines."""
import os, subprocess, sys, tempfile
CASES = ("newfile", "newfile0", "two", "addonmid", "scopemid", "mfull", "mlinked", "full", "linked", "sceneonly", "swap")
W, B = os.environ["HS_W"], os.environ.get("HS_BASE")
if sys.argv[1] == "all":
    s = sys.argv[2]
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
AN, MN = ("Cube", "Scene") if V.startswith("newfile") else ("A", "Main")


def win(): return C.window_manager.windows[0]
def tick(): runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()
def owner(h): return next((u for u in runtime.reg().by_object if runtime.reg().history_for(u) is h), "?")
def steps(): return {e.seq: (e.meta.get("label"), e.kind, repr(e.meta.get("extra"))) for h in runtime.reg().all() for e in h.entries}
def places(): return (runtime.scrub_info(C) or {"len": 0})["len"]
def shown(): C.view_layer.update(); return sorted((s.name, sorted((o.name, tuple(round(v, 3) for v in o.location)) for o in s.collection.all_objects)) for s in D.scenes)
def end(name): C.view_layer.update(); bpy.ops.ed.undo_push(message=name); datarec.finish_operation(name); tick()
def allglobal():
    for s in D.scenes: s.hindsight.use_global = glob


def did(name, f, n=1):
    was, p = steps(), places()
    f(); allglobal(); end(name)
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
    if hit: bad.append(f"places {sorted(hit)} of {n} wrong; first: want {want[min(hit)]} got-now-differs")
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
elif V == "sceneonly": datarec.set_file_tracked(False); datarec.set_tracked(D.scenes["Main"], True)
elif V in ("swap", "swapfast", "noidundo"):
    datarec.set_file_tracked(False); datarec.set_tracked(D.objects["A"], True)
    if V == "noidundo":
        datarec.set_tracked(D.scenes["Main"], True); x = D.scenes["X"]
        if idmap.UID_PROP in x: del x[idmap.UID_PROP]
else: datarec.set_file_tracked(True)
allglobal(); C.view_layer.update(); bpy.ops.ed.undo_push(message="start")
if V != "newfile0": quiet("start")
want[0] = shown()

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
print("RESULT", "BAD " if bad else "GOOD", bpy.app.version_string.split()[0], V, tree, "|", "; ".join(log), "|", "; ".join(bad[:6])[:700], flush=True)
os._exit(0)
