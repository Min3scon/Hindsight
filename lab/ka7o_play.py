"""ka7o_play.py all PLAYS GLOBS | one TREE PLAY on|off : acts, slider to the end, every place up and down, going on, save and reopen"""
import json, os, subprocess, sys, tempfile, zlib
PLAYS = {
 "s1": "scene T1,add TB,delsc T1,move Z,undo,undo,move TB,stroke A", "s3": "scene T1,delsc T1,undo,move A", "s4": "move A,move Z,undo,move A",
 "obj": "move A,move Z,undo,move C", "obj2": "move A,move Z,undo,undo,move C", "obj3": "move A,move Z,undo,move C,undo,undo,stroke A",
 "mz": "move A,link A Z,undo,move A", "mr": "move A,link A Z,undo,redo,move A,undo,undo,undo,stroke A",
 "mc": "stroke A,copy A,stroke A,back 1,stroke A,undo,undo,redo,redo,move A", "mc2": "stroke A,copy A,stroke A,undo,undo,stroke A,undo,redo,stroke A",
 "rm": "stroke A,stroke A,back 1,remesh A,stroke A", "rmz": "stroke A,remesh A,undo,stroke A,undo,redo,move A",
 "md": "link Z A,stroke A,stroke A,back 2,mod A,stroke A", "cv": "stroke A,stroke A,back 1,conv A,stroke A", "cvz": "stroke A,conv A,undo,stroke A"}
if sys.argv[1] == "all":
    W, B, h = os.environ["HS_W"], os.environ["HS_BASE"], os.environ.get("PYTHONHASHSEED") or "7"
    print("hash", h)
    for p in sys.argv[2].split(","):
        for g in sys.argv[3].split(","):
            for t, tree, eng in (("ours", W, "HS_ENG"), ("base", B, "HS_BASE_ENG")):
                e = dict(os.environ, PYTHONPATH=tree + os.pathsep + os.environ[eng], PYTHONHASHSEED=h, BROWSER="true", BLENDER_USER_RESOURCES=f"{tempfile.gettempdir()}/r{t}{p}{g}")
                os.makedirs(e["BLENDER_USER_RESOURCES"], exist_ok=True)
                r = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), "one", tree, p, g], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=300)
                txt = r.stdout + r.stderr
                l = [x for x in txt.splitlines() if x.startswith("RESULT")] or [f"RESULT DIED rc {r.returncode} " + " / ".join(txt.splitlines()[-6:])[-700:]]
                print(p, g, t, "|", "\n     ".join(x[7:] for x in l), flush=True)
    sys.exit(0)
TREE, PLAY, GLOB = sys.argv[2], sys.argv[3], sys.argv[4] == "on"
sys.path.insert(0, TREE)
import bpy, numpy as np
import hindsight
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(TREE)), hindsight.__file__
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
C, D = bpy.context, bpy.data
datarec.PUSH_IN_BACKGROUND[0] = True
datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))


def tick():
    runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()


def look():
    C.view_layer.update()
    out = {"sc " + s.name: s.frame_end for s in D.scenes}
    for s in D.scenes:
        for o in s.objects:
            if o.type == "MESH":
                a = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", a)
                out["ob " + o.name] = [[round(x, 2) for x in o.location], len(a) // 3, zlib.crc32(a.round(3).tobytes()) % 9999, [m.name for m in o.modifiers], sorted(x.name for x in D.scenes if o.name in x.objects)]
    return out


def diff(a, b):
    return {k: (a.get(k), b.get(k)) for k in {**a, **b} if a.get(k) != b.get(k)}


def steps():
    return {(h.uid, e.seq): (str(e.meta.get("label")), e.kind, zlib.crc32(repr(e.meta.get("extra")).encode())) for h in runtime.reg().all() for e in h.entries}


def info():
    i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
    return i["pos"], i["len"]


def stand():
    return " ".join(f"{getattr(datarec.idmap.find(h.members[0]), 'name', '?') if h.members else '-'}:{h.cursor}/{len(h.entries)}" for h in runtime.reg().all() if h.entries)


def act(a):
    op, *x = a.split(); o = D.objects.get(x[0]) if x and x[0] in D.objects else None
    if op in ("undo", "redo"):
        getattr(bpy.ops.ed, op)(); tick(); return
    if op == "back":
        runtime.goto(C, BASE + int(x[0]), final=True); tick(); return
    if o is not None and op not in ("undo", "redo") and o.name in C.view_layer.objects:
        for q in C.view_layer.objects: q.select_set(q == o)
        C.view_layer.objects.active = o
    if op == "move": o.location.x += 1
    elif op == "stroke":
        for v in list(o.data.vertices)[:9]: v.co.y += .31
        o.data.update(); o.update_tag()
    elif op == "scene": D.scenes.new(x[0]).hindsight.use_global = GLOB
    elif op == "delsc": D.scenes.remove(D.scenes[x[0]])
    elif op == "add":
        n = D.objects.new(x[0], D.objects["C"].data.copy()); D.scenes["T1"].collection.objects.link(n)
    elif op == "link": o.data = D.objects[x[1]].data
    elif op == "copy": o.data = o.data.copy()
    elif op == "remesh": o.data.remesh_voxel_size = .4; assert bpy.ops.object.voxel_remesh() == {"FINISHED"}
    elif op == "mod": o.modifiers.new("S", "SUBSURF"); assert bpy.ops.object.modifier_apply(modifier="S", single_user=True) == {"FINISHED"}
    elif op == "conv": o.modifiers.new("S", "SUBSURF"); assert bpy.ops.object.convert(target="MESH") == {"FINISHED"}
    C.view_layer.update(); bpy.ops.ed.undo_push(message=op); L.tick_like(op); tick()


bad, WANT = [], {}


def do(a):
    pre, was, (p0, n0) = look(), steps(), info()
    act(a); now, (p, n) = look(), info()
    if a.split()[0] in ("undo", "redo", "back"):
        if WANT.get(p) != now: bad.append(f"after {a}: at {p} of {n}, not what was there")
        if steps() != was: bad.append(f"{a} changed the steps: {sorted(set(x[0] for x in steps().values()) ^ set(x[0] for x in was.values()))}")
        print("RESULT   after", a, "at", p, "of", n, "|", stand()); return
    if lost := [was[k][0] for k in was if steps().get(k) != was[k]]: bad.append(f"{a} lost or changed {lost}")
    if p != n: bad.append(f"{a}: at {p} of {n}")
    if n - n0 > 1: WANT[n - 1] = pre
    if n - n0 not in (1, 2): bad.append(f"{a}: {n0} to {n} places")
    WANT[n] = now


def walk(tag, d=True):
    was, n = steps(), info()[1]
    for i in [*range(n, BASE - 1, -1), *range(BASE, n + 1)]:
        runtime.goto(C, i, final=True); tick()
        if i in WANT and d and (x := diff(WANT[i], look())): bad.append(f"{tag} place {i} of {n}: {str(x)[:170]}")
    if steps() != was: bad.append(f"{tag}: the walk changed steps {[(was.get(k), steps().get(k)) for k in {**was, **steps()} if was.get(k) != steps().get(k)][:2]}")


L.fresh_scene()
for n, x in (("A", 0), ("Z", 4), ("C", 8)):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5 + (n == "Z"), location=(x, 0, 0)); C.object.name = n
C.scene.hindsight.use_global = GLOB; C.view_layer.objects.active = D.objects["A"]
L.track_all(); bpy.ops.ed.undo_push(message="start"); L.tick_like("start"); tick()
BASE = info()[0]; WANT[BASE] = look()
for a in PLAYS[PLAY].split(","): do(a)
person, n = look(), info()[1]
print("RESULT end", info(), "base", BASE, "rows", [x[0] for k, x in sorted(steps().items(), key=lambda x: x[0][1])][-9:])
runtime.goto(C, n, final=True); tick()
print("RESULT AT THE END:", "as the person had it" if look() == person else diff(person, look()))
walk("walk")
do("move A"); do("stroke Z"); do("stroke A"); walk("going on")
person, n = look(), info()[1]
f = os.path.join(tempfile.gettempdir(), f"ka7o_{os.getpid()}.blend")
bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f); C.view_layer.update(); tick(); tick()
if x := diff(person, look()): bad.append(f"open: {str(x)[:170]}")
walk("reopened"); do("move C"); walk("reopened, going on")
print("RESULT", "GREEN" if not bad else f"RED {len(bad)}", " ;; ".join(bad[:7]), flush=True)
os._exit(0)
