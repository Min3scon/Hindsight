"""multi.py make|open SCENARIO: one operation on several objects; every record damaged in 3 ways; what comes back per history and object"""
import hashlib, json, os, shutil, struct, sys, time
W = os.environ["HS_W"]; sys.path.insert(0, W)
import bpy
import tests.harness as H
from hindsight.bl import persistence as P, prefs, runtime, datarec
from tests import test_bl_recovery as R
from tests import t1_gate_lib as L
from hindsight.core import globaltl
mode, sc = sys.argv[1:3]
D = os.environ["HS_OUT"] + "/%s_%d%d" % (sc, *bpy.app.version[:2])
WHO = os.environ["WHO"]
path = os.path.normpath(D + "/%s/e.blend" % ("made" if mode == "make" else WHO))
HEAD = struct.Struct("<4sBIQ")
def tick():
    for _ in range(3):
        bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
def look():
    """per object: a digest of its corners in the world"""
    bpy.context.view_layer.update()
    dig = lambda m, o: hashlib.md5(repr(sorted([round(x, 2) + 0.0 for x in m @ v.co] for v in o.data.vertices)).encode()).hexdigest()[:6]
    return {o.name: [dig(o.matrix_world, o), dig((o.parent.matrix_world.inverted() if o.parent else o.matrix_world.__class__()) @ o.matrix_world, o)]
            for o in bpy.context.scene.objects if o.type == "MESH"}
def walk(low=0):
    """every global position from the lowest one, back to the first: {name: [looks]}, and what failed"""
    seen, bad = {}, set()
    count = lambda: len(globaltl.global_groups(runtime.reg(), runtime._visible_uids()))
    for g in [*range(low, count() + 1)]:
        try: runtime.global_goto(bpy.context, g, failed=bad)
        except Exception as e: bad.add(repr(e)[:80])
        for n, d in look().items():
            if d not in seen.setdefault(n, []): seen[n].append(d)
    return seen, len(bad)
def names(): return {u: [o.name for m in h.members if (o := runtime.find_object(m))] for u, h in runtime._REG.histories.items()}
def state(): return {u: [e.seq for e in h.entries[:h.cursor]] for u, h in runtime._REG.histories.items()}
def full(): return {u: [e.seq for e in h.entries] for u, h in runtime._REG.histories.items()}
def done(s): print("RESULT", s); sys.stdout.flush(); os._exit(0)
def pick(*names):
    if bpy.context.object and bpy.context.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    for n in names: bpy.data.objects[n].select_set(True)
    bpy.context.view_layer.objects.active = bpy.data.objects[names[0]]
def recs(b):
    at, out = 0, []
    while at < len(b):
        _m, c, h, p = HEAD.unpack_from(b, at); out.append((at, c, h, p, at + 21 + h + p)); at += 21 + h + p
    return out
if mode == "make":
    shutil.rmtree(D, True); os.makedirs(os.path.dirname(path)); H.fresh(); R.setup(); prefs.FORCE["record_scope"] = "EVERYTHING"; seen = {}
    for i, n in enumerate("ABC"):
        ob = H.make_mesh(200, name=n); ob.location.x = 3 * i
        H.enter(ob, "SCULPT"); R.stroke(ob, 1, {}); H.enter(ob, "OBJECT")
    if sc == "parent": bpy.data.objects["B"].parent = bpy.data.objects["A"]
    live = list("ABC")
    if sc == "shared":
        o = bpy.data.objects.new("D", bpy.data.objects["C"].data); bpy.context.collection.objects.link(o); o.location.x = 12; live.append("D")
    L.track_all(); L.tick_like('baseline'); tick(); bpy.ops.wm.save_as_mainfile(filepath=path); tick(); log = []
    def note(what):
        datarec.finish_operation(what); tick(); log.append(what)
        for n, d in look().items(): seen.setdefault(n, []).append(d)
    def stroke(n, k):
        pick(n); ob = bpy.data.objects[n]; H.enter(ob, "SCULPT"); R.stroke(ob, k, {}); H.enter(ob, "OBJECT"); note("stroke" + n)
    def move(): pick(*live); bpy.ops.transform.translate(value=(0, .5, 0)); note("move")
    def scale(): pick(*live); bpy.ops.transform.resize(value=(1.2, 1, 1)); note("scale")
    def edit():
        pick(*live); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); tick()
        bpy.ops.transform.translate(value=(0, 0, .3)); tick(); bpy.ops.object.mode_set(mode="OBJECT"); note("edit")
    note("saved"); stroke("B", 5)
    if sc in ("move", "shared"): move(); stroke("A", 6); stroke("C", 7); move()
    if sc in ("edit", "shared"): edit(); stroke("C", 8); edit()
    if sc in ("apply", "parent"):
        scale(); pick(*live); bpy.ops.object.transform_apply(location=False, rotation=False, scale=True); note("apply"); stroke("B", 6); move()
    if sc == "delete": move(); pick(*live); bpy.ops.object.delete(); note("delete")
    if sc == "join": move(); pick("A", "B"); bpy.ops.object.join(); live.remove("B"); note("join"); stroke("A", 6); move()
    if sc == "separate":
        pick("A", "B"); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="DESELECT"); bpy.ops.object.mode_set(mode="OBJECT")
        for n in "AB":
            for v in bpy.data.objects[n].data.vertices: v.select = v.index < 60
        bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.separate(type="SELECTED"); bpy.ops.object.mode_set(mode="OBJECT"); note("separate"); stroke("C", 6)
    if sc == "reparent":
        move(); pick("A", "B"); bpy.ops.object.parent_set(type="OBJECT", keep_transform=True); note("parentset"); stroke("C", 6); move(); stroke("B", 7)
    P.drain_journal_writer(); P.current_journal().flush(); rec = P.current_journal().path
    shutil.copy(rec, D + "/rec.hsj"); shutil.copy(path, D + "/e.blend")
    json.dump({"log": log, "seen": seen, "full": full(), "names": names(), "walk": walk()}, open(D + "/made.json", "w"))
    b = open(D + "/rec.hsj", "rb").read()
    done("made %s: %s; records %d bytes %d '\"op\"' %d histories %s" % (sc, " ".join(log), len(recs(b)), len(b), b.count(b'"op"'), [len(s) for s in full().values()]))
os.makedirs(os.path.dirname(path), exist_ok=True); H.fresh(); R.setup(); prefs.FORCE["record_scope"] = "EVERYTHING"
b0 = open(D + "/rec.hsj", "rb").read(); rs = recs(b0); jd = P.journal_dir(); out = {}
def opened(b):
    bpy.ops.wm.read_homefile(use_empty=True)
    shutil.copy(D + "/e.blend", path); os.makedirs(jd, exist_ok=True)
    for f in os.listdir(jd):
        try: os.remove(os.path.join(jd, f))
        except OSError: pass
    open(P.journal_path(path), "wb").write(b)
    bpy.ops.wm.open_mainfile(filepath=path); tick()
    r = {"full": full(), "cur": state(), "look": look(), "n": R.notes(), "names": names()}
    r["walk"] = walk(runtime._gpos(runtime._visible_uids(), globaltl.global_groups(runtime.reg(), runtime._visible_uids())))
    return r
PART = (sys.argv[3] if len(sys.argv) > 3 else "0/1").split("/")
out["whole"] = opened(b0); t0 = time.time(); left = 0
for how in ("pay", "head", "len"):
    for k, (at, c, h, p, e) in enumerate(rs):
        N = N + 1 if "N" in globals() else 0
        if N % int(PART[1]) != int(PART[0]): continue
        if time.time() - t0 > 700: left += 1; continue
        b = bytearray(b0)
        if how == "pay": b[(at + 17 + h + p // 2) if p else at + 17 + h // 2] ^= 0x41
        elif how == "head": b[at + 17 + h // 3] ^= 0x03
        else: b[at + 9:at + 17] = struct.pack("<Q", 2 ** 63 + 7)
        out["%s %d %d" % (how, k, c)] = opened(bytes(b))
json.dump(out, open(D + "/%s%s.json" % (WHO, "" if PART[1] == "1" else "-" + PART[0]), "w"))
done("%s %s variants %d left %d in %.0f s, records %d" % (WHO, sc, len(out) - 1, left, time.time() - t0, len(rs)))
