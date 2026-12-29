"""sat_play.py all SEED [base] : every case in its own process | one CASE | ms N on|off . Prints RESULT lines."""
import os, subprocess, sys, tempfile, time
CASES = ("start", "manyfile", "globaloff", "later", "undo", "undo2", "noid", "offon")
W, B = os.environ["HS_W"], os.environ.get("HS_BASE")
if sys.argv[1] == "all":
    seed = sys.argv[2]
    jobs = [("one", c) for c in CASES] + [("ms", str(n), o) for n in (1, 20, 200) for o in ("on", "off")] * (3 if seed == "7" else 0)
    for j in jobs:
        for t, w, eng in (("ours", W, os.environ["HS_ENG"]), ("base", B, os.environ["HS_BASE_ENG"])):
            e = dict(os.environ, SAT_TREE=w, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true", BLENDER_USER_RESOURCES=os.path.abspath("r"))
            r = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), *j], env=e, capture_output=True, text=True, errors="replace", timeout=200)
            l = [x for x in r.stdout.splitlines() if x.startswith("RESULT")] or ["RESULT DIED " + (r.stdout + r.stderr)[-700:].replace("\n", " | ")]
            print("\n".join(f"{x} [{t} seed {seed}]" for x in l), flush=True)
    os._exit(0)
W = os.environ.get("SAT_TREE", W); sys.path.insert(0, W)
import bpy, hindsight
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
C, D = bpy.context, bpy.data
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))
ver, tree = bpy.app.version_string, hindsight.__file__.replace(os.sep, "/")[-45:]
def tick(): runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()
def steps(): return {(h.object_uid if hasattr(h, "object_uid") else i, e.seq): (e.meta.get("label"), e.kind, repr(e.meta.get("extra"))) for i, h in enumerate(runtime.reg().all()) for e in h.entries}
def allon(): prefs.FORCE["record_scope"] = "EVERYTHING"; datarec.set_file_tracked(True)

if sys.argv[1] == "ms":
    n, on = int(sys.argv[2]), sys.argv[3] == "on"
    L.fresh_scene()
    for i in range(n - 1): D.scenes.new(f"S{i}")
    allon(); obj = C.scene.objects[0]
    if not on:
        for sc in D.scenes: datarec.set_tracked(sc, False)
    C.view_layer.update(); t = []
    for i in range(200): a = time.perf_counter(); datarec.tick(); t.append((time.perf_counter() - a) * 1000)
    rest = sorted(t[1:]); obj.location.x += 1; C.view_layer.update(); a = time.perf_counter(); datarec.finish_operation("Move"); c = (time.perf_counter() - a) * 1000
    print(f"RESULT MS {ver} scenes {n} recorded {on}: first {t[0]:.3f} later {rest[len(rest) // 2]:.4f} first commit {c:.2f}", flush=True); os._exit(0)

V, bad, w = sys.argv[2], [], C.window_manager.windows[0]
main = [None]
def end(name): C.view_layer.update(); bpy.ops.ed.undo_push(message=name); datarec.finish_operation(name); tick()
told = set()
def places(): return (runtime.scrub_info(C) or {"len": 0})["len"]
def did(name, f, want=1):
    was = steps(); n0 = places(); f(); end(name); now = steps()
    gone = [k for k in was if now.get(k) != was[k]]; new = [now[k][0] for k in now if k not in was]
    m = places() - n0 if main[0] else len(new)
    log.append(f"{name} {m}({len(new)})")
    if len(new) > 1 and name not in told:
        told.add(name)
        for h in runtime.reg().all():
            for e in h.entries:
                if e.meta.get("label") == name: print("NEW", name, [getattr(idmap.find(u), "name", u) for u in runtime.reg().everything if runtime.reg().history_for(u) is h], repr(e.meta.get("extra"))[:80], str({k: str(v)[:160] for k, v in vars(e).items() if k not in ("meta",)} if hasattr(e, "__dict__") else {k: str(getattr(e, k, None))[:160] for k in getattr(e, "__slots__", ())})[:420])
    if gone: bad.append(f"{name}: {len(gone)} older gone or changed")
    if m != want: bad.append(f"{name}: {m} steps {new[:3]}")
def quiet(tag, n=8):
    was = steps()
    for _ in range(n): tick()
    now = steps()
    if now != was: bad.append(f"{tag}: steps nobody made {len(now) - len(was)}")
    log.append(f"{tag} {len(now) - len(was)}")
def new_scene():
    w = C.window_manager.windows[0]
    with C.temp_override(window=w): bpy.ops.scene.new(type="NEW")
    w.scene.name = "T1"; w.scene.hindsight.use_global = main[0]
def cube():
    T = D.scenes["T1"]; w = C.window_manager.windows[0]
    with C.temp_override(window=w, scene=T, view_layer=T.view_layers[0]): bpy.ops.mesh.primitive_cube_add()
    T.objects[0].name = "TB"
def move(): D.objects["TB"].location.x += 2
def move_a(): D.objects["A"].location.y += 1
def shown(): C.view_layer.update(); return sorted((s.name, sorted((o.name, tuple(round(v, 3) for v in o.location)) for o in s.collection.all_objects)) for s in D.scenes)
def three(): did("New Scene", new_scene); did("Add Cube", cube); did("Move", move)
def walk():
    if not main[0]: return
    n = runtime.scrub_info(C)["len"]; end_, was = shown(), steps()
    seen = {}
    for p in (*range(n, -1, -1), *range(n + 1), 0, n):
        runtime.goto(C, p, final=True); tick(); s = shown()
        if seen.setdefault(p, s) != s: bad.append(f"place {p} shows two things")
    if shown() != end_: bad.append("the end is not what it was")
    if steps() != was: bad.append("the walk changed the steps")
    log.append(f"walk {n}")
log = []
main[0] = V != "globaloff"
L.fresh_scene(); bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5); C.object.name = "A"; C.scene.name = "Main"
C.scene.hindsight.use_global = main[0]
if V == "manyfile":
    for i in range(19): D.scenes.new(f"S{i}")
if V == "later":
    prefs.FORCE["record_scope"] = "SCULPT" if "SCULPT" in str(prefs.RECORD_SCOPE_ITEMS) else [i[0] for i in prefs.RECORD_SCOPE_ITEMS if i[0] != "EVERYTHING"][0]
    for _ in range(3): move_a(); end("off")
    quiet("off")
if V == "noid":
    x = D.scenes.new("NoId")
allon()
if V == "noid":
    datarec.set_tracked(x, False); del x[idmap.UID_PROP]; C.view_layer.update()
bpy.ops.ed.undo_push(message="start")
if V != "noid" or True: dirty0 = len(datarec._DIRTY)
quiet("start of recording")
if V == "noid": log.append(f"id now {bool(x.get(idmap.UID_PROP))} changed {dirty0} -> {len(datarec._DIRTY)}"); did("Move A", move_a)
if V == "manyfile":
    did("Move A", move_a); f = os.path.join(tempfile.gettempdir(), f"sat_{os.getpid()}.blend")
    n0 = len(steps()); bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); w = C.window_manager.windows[0]
    if len(steps()) != n0: bad.append("the opened file has other steps")
    quiet("opening")
if V == "offon":
    datarec.set_file_tracked(False); new_scene(); end("off"); quiet("off"); allon(); bpy.ops.ed.undo_push(message="on"); quiet("on again")
    did("Add Cube", cube); did("Move", move)
else:
    if V == "undo2": did("Move A", move_a)
    three()
if V[:4] == "undo":
    for k in range(3): bpy.ops.ed.undo(); w = C.window_manager.windows[0]; quiet(f"undo {k}", 3) if False else tick()
    log.append("scenes " + ",".join(s.name for s in D.scenes))
    for k in range(3): bpy.ops.ed.redo(); w = C.window_manager.windows[0]; tick()
    did("Move", move)
    for k in range(4): bpy.ops.ed.undo(); w = C.window_manager.windows[0]; tick()
    log.append("scenes " + ",".join(s.name for s in D.scenes)); did("New Scene", new_scene, 1); did("Add Cube", cube); did("Move", move)
C.window_manager.windows[0].scene = D.scenes["Main"]; C.view_layer.update(); tick(); walk()
did("Move", move); did("Move A", move_a); walk()
print("RESULT", "BAD " if bad else "GOOD", ver, V, tree, "|", "; ".join(log), "|", "; ".join(bad[:6]), flush=True)
os._exit(0)
