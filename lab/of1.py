"""of1.py make KIND FILE | open FILE: an older product makes and saves, another opens and walks the slider. RESULT lines only."""
import json, os, random, sys, tempfile, uuid, zlib
import bpy
import numpy as np
import tests.harness as H
import hindsight
from hindsight.bl import datarec, prefs, runtime
from hindsight.core import globaltl
from hindsight.core.step import step_from_bytes
from hindsight.core.types import SETTINGS
C, D, O = bpy.context, bpy.data, bpy.ops
B2 = not hasattr(datarec, "set_file_tracked")
say = lambda *a: print("RESULT", *a, flush=True)
def tick():
    for _ in range(2): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def entries(): return {(h.uid, e.seq, str((e.meta or {}).get("label")), e.kind): e for h in runtime.reg().histories.values() for e in h.entries}
def steps(): return sorted(entries())
OWN = [False]
def length():
    if not OWN[0]: return globaltl.global_length(runtime.reg(), runtime._visible_uids())
    C.view_layer.objects.active = D.objects["e"]; return len(getattr(runtime.history_of(D.objects["e"]), "entries", ()))
def what(e):
    s = e.step or step_from_bytes(e.blob)
    return [s.label, s.kind, [(r.adapter, {k: [str(x)[:150] for x in v] for k, v in r.changes.items()}) for r in s.records or []], [d.key for d in s.deltas]]
def crc(col, prop, width, t=np.float32):
    a = np.empty(len(col) * width, t); col.foreach_get(prop, a)
    return [int(a.size), zlib.crc32((a.round(4) + 0.0 if t is np.float32 else a).tobytes())]
def fp(o):
    if o.type != "MESH": return [o.type, [round(x, 3) for x in o.location]]
    if o.mode == "EDIT": o.update_from_editmode()
    m = o.data.copy()       # (a mesh in Edit Mode reads its UV maps as empty)
    try: return mesh(o, m)
    finally: D.meshes.remove(m)
def mesh(o, m):
    k = o.data.shape_keys
    return [len(m.vertices), len(m.polygons), crc(m.vertices, "co", 3), crc(m.loops, "vertex_index", 1, np.int32), crc(m.edges, "use_seam", 1, bool),
            [[u.name, crc(u.data, "uv", 2)] for u in m.uv_layers], [s.name if s else None for s in m.materials], [[b.name, round(b.value, 3), crc(b.data, "co", 3)] for b in k.key_blocks] if k else None,
            [[x.name, x.type] for x in o.modifiers], [round(x, 3) for x in o.location]]
def look(): return {o.name: fp(o) for o in sorted(D.objects, key=lambda o: o.name)}
def did(name, f):
    f(); C.view_layer.update()
    if B2: [runtime.commit(o) for o in D.objects if o.type == "MESH"]
    datarec.finish_operation(name); tick()
def act(n): O.object.select_all(action="DESELECT"); C.view_layer.objects.active = D.objects[n]; D.objects[n].select_set(True)
def edit(n, *ops):
    act(n); O.object.mode_set(mode="EDIT"); O.mesh.select_all(action="SELECT")
    for f in ops: f()
    O.object.mode_set(mode="OBJECT")
def move(n): D.objects[n].location.x += 1
subd = lambda: O.mesh.subdivide()
seam = lambda: O.mesh.mark_seam()
push = lambda: O.transform.translate(value=(0, 0, 1))
def cube(): O.mesh.primitive_cube_add(); C.object.name = "e"
def obj(uv=False):
    p = os.path.join(tempfile.mkdtemp(prefix="hs_obj_"), "e.obj")
    open(p, "w").write("o e\nv 0 0 0\nv 1 0 0\nv 0 1 0\n" + ("vt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n" if uv else "f 1 2 3\n")); O.wm.obj_import(filepath=p)
def seamlist(): obj(); m = D.objects["e"].data; [m.edges.foreach_set("use_seam", [v] * len(m.edges)) for v in (True, False)]; m.update()
def empty(): D.objects.new("e", D.meshes.new("e")); C.scene.collection.objects.link(D.objects["e"])
def dot(): m = D.meshes.new("h"); m.from_pydata([(0, 0, 0)], [], []); D.objects.new("h", m); C.scene.collection.objects.link(D.objects["h"])
def r14(f):
    def g(): dot(); f()
    return g
def two(): cube(); o = D.objects["e"]; n = D.objects.new("f", o.data); C.scene.collection.objects.link(n)
def pair(): cube(); O.mesh.primitive_uv_sphere_add(segments=8, ring_count=6); C.object.name = "f"
START = dict(r14cube=r14(cube), r14obj=r14(obj), r14empty=r14(empty), dotmoves=r14(cube), cube=cube, obj=obj, objuv=lambda: obj(True), seamlist=seamlist, empty=empty, shared=two, pair=pair, mods=cube, mats=cube, keys=cube, sculpt=cube, moves=cube)
def mat():
    m = D.materials.new("Ma"); D.objects["e"].data.materials.append(m)
def mod(t): D.objects["e"].modifiers.new(t, t)
def key(): act("e"); O.object.shape_key_add(from_mix=False)
def keyval(): D.objects["e"].active_shape_key_index = 1; D.objects["e"].data.shape_keys.key_blocks[1].value = 0.5
def sculpt():
    act("e"); O.object.mode_set(mode="SCULPT"); m = D.objects["e"].data; a = np.empty(len(m.vertices) * 3, np.float32); m.vertices.foreach_get("co", a); a[:3] += 0.25; m.vertices.foreach_set("co", a); m.update()
    runtime.commit(D.objects["e"]); O.object.mode_set(mode="OBJECT")
def acts(kind):
    e = lambda *f: lambda: edit("e", *f)
    last = "f" if kind in ("shared", "pair") else "e"
    base = [lambda: move("e"), lambda: edit("e", *([O.mesh.primitive_cube_add] if kind == "empty" else [push])), lambda: edit(last, seam), lambda: edit(last, subd), lambda: move("e")]
    if kind.startswith("r14"): return [e(O.mesh.primitive_cube_add), lambda: move("h"), e(seam), e(subd), lambda: move("h")]
    if kind == "dotmoves": return [lambda: move("e"), lambda: move("h")] * 2
    return {"mods": [lambda: mod("SUBSURF"), e(subd), lambda: mod("BEVEL"), lambda: setattr(D.objects["e"].modifiers[0], "levels", 2), lambda: move("e")],
            "mats": [mat, e(subd), lambda: setattr(D.materials["Ma"], "roughness", 0.2), lambda: move("e")],
            "keys": [key, key, keyval, e(push), lambda: move("e")],
            "sculpt": [sculpt, sculpt, lambda: move("e"), sculpt],
            "moves": [lambda: move("e")] * 4}.get(kind, base)
def make(kind, path):
    r = random.Random(5); uuid.uuid4 = lambda: uuid.UUID(int=r.getrandbits(128), version=4)
    H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; getattr(prefs, "FORCE", {})["record_scope"] = "EVERYTHING"
    if B2: datarec.FORCE_SCOPE[0] = "EVERYTHING"; SETTINGS.save_mode = "EMBED"
    runtime.set_global(C, True)
    if not B2: datarec.set_file_tracked(True)
    START[kind](); C.view_layer.update()
    if B2: [datarec.set_tracked(o, True) for o in D.objects]
    datarec.finish_operation("Start"); tick(); seen = {length(): look()}
    for f in acts(kind): did("Did", f); seen[length()] = look()
    s = steps(); O.wm.save_as_mainfile(filepath=path)
    say("made", kind, len(s), "steps", length(), "places", [x[2] for x in s])
    json.dump(dict(steps=s, look=look(), seen=seen), open(path + ".json", "w"))
def walk(places, was, tag, seen, bad):
    for k in places:
        runtime.goto(C, k); tick(); now = entries()
        if sorted(now) != was:
            say("CUT" if set(was) - set(now) else "ADDED", tag, "place", k, "gone", len([s for s in was if s not in now]), "made", [what(now[s]) for s in now if s not in was])
            return False
        l = look()
        if seen.setdefault(k, l) != l:
            w = seen[k]; bad.append(k); say("SHAPE", tag, k, {o: [(i, w[o][i], l[o][i]) for i in range(len(l[o])) if w[o][i] != l[o][i]] if o in w and o in l else "missing" for o in {*w, *l} if w.get(o) != l.get(o)}) if len(bad) < 4 else None
    return True
def opened(path):
    OWN[0] = True; m = json.load(open(path + ".json")); want = [tuple(s) for s in m["steps"]]
    H.fresh(); H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"
    O.wm.open_mainfile(filepath=path); a = steps(); on = runtime.reg().use_global; tick(); runtime.set_global(C, False); tick(); now = entries(); b = sorted(now)
    say("opened", len(a), len(b), "of", len(want), "global was", on, "gone", [s for s in want if s not in b], "extra", [what(now[s]) for s in b if s not in want], "look", "same" if json.loads(json.dumps(look())) == m["look"] else "OTHER")
    n = length(); seen, bad = {}, []; made = {int(k): v for k, v in m["seen"].items()}
    ok = walk([*range(n, -1, -1), *range(n + 1)], b, "first", seen, bad)
    if False: say("maker", [k for k in made if json.loads(json.dumps(seen[k])) != made[k]] or "same")
    if ok:
        did("New", lambda: move("e")); c = entries(); say("new act", [what(c[s])[:1] for s in c if s not in b], "gone", [s for s in b if s not in c])
        g = steps(); O.wm.save_as_mainfile(filepath=path + ".again.blend"); O.wm.open_mainfile(filepath=path + ".again.blend"); tick(); runtime.set_global(C, False); tick()
        d = entries(); say("again", "same" if sorted(d) == g else ["OTHER", [what(d[s]) for s in d if s not in g], [s for s in g if s not in d]])
        ok = walk([*range(length(), -1, -1), *range(length() + 1)], sorted(d), "again", seen, bad) and sorted(d) == g
    say("==", os.path.basename(path), "RIGHT" if ok and not bad and b == want else "WRONG", "steps ok" if ok else "STEPS", bad)
if __name__ == "__main__":
    say("product", os.path.dirname(hindsight.__file__), bpy.app.version_string)
    try: make(sys.argv[2], sys.argv[3]) if sys.argv[1] == "make" else opened(sys.argv[2])
    except Exception: import traceback; say("ERROR", traceback.format_exc()[-900:])
    sys.stdout.flush(); os._exit(0)
