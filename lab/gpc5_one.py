"""gpc5_one.py run old|bool|lost|price : the parent starts itself once a tree; make/play/... are the children"""
import json, os, subprocess, sys, tempfile, time
me = os.path.abspath(__file__); a = sys.argv[1:]; E = os.environ
TREES = {"W": ("HS_W", "HS_ENG"), "B": ("HS_BASE", "HS_BASE_ENG")}
KINDS = ("text MESH", "text CURVE", "curve MESH", "meta MESH", "mesh CURVE")
if a[0] == "run":
    def go(t, *b):
        w, e = (E[x] for x in TREES[t])
        p = subprocess.run([sys.executable, me, *b], env=dict(E, GPC_T=w, PYTHONPATH=w + os.pathsep + e), capture_output=True, text=True, errors="replace")
        ls = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
        if not ls or "ENDED" not in ls[-1]: ls.append("RESULT NOT ENDED " + str(p.returncode) + " " + " / ".join((p.stdout + p.stderr).splitlines()[-5:])[-600:])
        for l in ls: print(t, " ".join(b)[:22], l[:420], flush=True)
    d = tempfile.mkdtemp()
    if a[1] == "old":
        for i, k in enumerate(KINDS):
            f = f"{d}/{i}.blend"; go("B", "make", *k.split(), f)
            for t in "WB": go(t, "play", *k.split(), f)
    elif a[1] == "price":
        for n in range(5):
            for t in "WB": go(t, "price", "x")
    else:
        for k in KINDS:
            for t in ("WB" if a[1] == "bool" else "W"): go(t, a[1], *k.split())
    sys.exit()
W = E["GPC_T"]; sys.path.insert(0, W)
import bpy, hindsight
from tests import harness as H, t1_gate_lib as L
sys.path.insert(0, W)
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime, idmap, log
C, D = bpy.context, bpy.data
print("RESULT product", hindsight.__file__, bpy.app.version_string)
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def steps(): return sorted((h.uid, e.meta.get("label"), e.meta.get("seq"), e.meta.get("t")) for h in runtime.reg().histories.values() for e in h.entries)
def glen(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def look():
    out = {}
    for o in D.objects:
        d = o.data; n = len(d.vertices) if o.type == "MESH" else [len(s.bezier_points) or len(s.points) for s in d.splines] if o.type in ("CURVE", "FONT") else 0
        co = round(sum(abs(c) for v in d.vertices for c in v.co), 2) if o.type == "MESH" else getattr(d, "resolution_u", 0) if o.type != "EMPTY" else 0
        out[o.name] = [o.type, round(o.location.x, 3), n if o.type != "FONT" else d.body, co, [[m.type, getattr(getattr(m, "object", None), "name", None)] for m in o.modifiers]]
    return out
def goto(q, final=True): runtime.global_goto(C, q, final=final); tick()
def check(name, places, seen, was):
    bad = []
    for q in places:
        goto(q); datarec.commit(label="Change", uids=None, mesh=True); tick()
        now = steps()
        if now != was: bad.append([q, "gone", [x[1] for x in was if x not in now], "made", [x[1] for x in now if x not in was]])
        if str(q) in seen and look() != seen[str(q)]: bad.append([q, "want", {k: v for k, v in seen[str(q)].items() if look().get(k) != v}, "is", {k: v for k, v in look().items() if seen[str(q)].get(k) != v}])
    print("RESULT", name, "wrong", len(bad), json.dumps(bad[:2])[:330])
def record(kind, target, boolean=False):
    H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
    tick(); L.tick_like("Start"); tick(); seen = {}
    def act(l, f): f(); tick(); L.tick_like(l); tick(); seen[str(glen())] = look()
    T = lambda: D.objects["Thing"]
    add = {"text": bpy.ops.object.text_add, "curve": bpy.ops.curve.primitive_bezier_circle_add, "meta": bpy.ops.object.metaball_add, "mesh": bpy.ops.mesh.primitive_plane_add}[kind]
    def named(): add(); C.object.name = "Thing"
    def cutter():
        bpy.ops.mesh.primitive_cube_add(); o = C.object; o.name = "Cut"; m = o.modifiers.new("Boolean", "BOOLEAN")
        if kind == "mesh": m.object = T()
    def convert():
        for o in C.scene.objects: o.select_set(o.name == "Thing")
        C.view_layer.objects.active = T(); bpy.ops.object.convert(target=target); C.object.name = "Thing"
    def aim(): D.objects["Cut"].modifiers[0].object = T()
    def edit():
        if target == "MESH": T().data.vertices[0].co.x += 3.0; T().data.update()
        else: T().data.resolution_u = 5
    act("Add", named)
    if boolean: act("Cutter", cutter)
    act("Move", lambda: setattr(T().location, "x", 1.0)); act("Convert", convert)
    if boolean and target == "MESH": act("Aim", aim)
    act("Edit", edit); act("Move2", lambda: setattr(T().location, "x", 2.0))
    return seen
ways = lambda low, top: [*range(top - 1, low - 1, -1), *range(low + 1, top + 1), low, top]
if a[0] == "make":
    seen = record(a[1], a[2]); bpy.ops.wm.save_as_mainfile(filepath=a[3]); json.dump(seen, open(a[3] + ".json", "w")); print("RESULT made", glen(), sorted(map(int, seen)))
elif a[0] == "play":
    seen = json.load(open(a[3] + ".json")); low, top = min(map(int, seen)) - 1, max(map(int, seen))
    def op(f): H.fresh(); bpy.ops.wm.open_mainfile(filepath=f); tick(); tick()
    op(a[3]); was = steps(); print("RESULT opened", len(was), glen(), "of", top, "as it was", look() == seen[str(top)]); check("slider", ways(low, top), seen, was)
    op(a[3]); goto(low); f = a[3] + E["GPC_T"][-4:].replace("/", "_") + ".blend"; bpy.ops.wm.save_as_mainfile(filepath=f)
    op(f); bpy.ops.wm.save_mainfile(); op(f); check("saved at start twice, opened", [top, low, top], seen, was)
elif a[0] == "bool":
    seen = record(a[1], a[2], True); low, top, was = min(map(int, seen)) - 1, glen(), steps()
    check("click", ways(low, top), seen, was)
    for q in ways(low, top): goto(q, False)
    check("dragged there and back", [top], seen, was)
    for q in range(top - 1, low - 1, -1): goto(q, False)
    check("dragged to start", [low, top], seen, was)
elif a[0] == "lost":
    seen = record(a[1], a[2]); top, was, said = glen(), steps(), []
    real = log.warn; log.warn = lambda m, *x: (said.append(str(m)[:160]), real(m, *x))[1]
    at = [int(k) for k, v in seen.items() if v["Thing"][0] == ("MESH" if a[2] == "MESH" else "CURVE") and v["Thing"][1] == 1.0][0]
    goto(at - 1)
    for coll in (D.meshes, D.curves):
        for d in [d for d in coll if not d.users or d.users == d.use_fake_user]: coll.remove(d)
    goto(top); now = steps()
    print("RESULT lost", "steps same", now == was, "look right", look() == seen[str(top)], look().get("Thing"), "SAID", said, "text", runtime._TOLD[0][:160])
elif a[0] == "price":
    from hindsight.bl import persistence as P
    H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
    bpy.ops.curve.primitive_bezier_circle_add(); C.object.name = "Thing"; tick(); L.tick_like("Add"); tick(); low = glen()
    bpy.ops.object.convert(target="MESH"); tick(); L.tick_like("Convert"); tick()
    for i in range(5000): C.object.location.x = i + 1.0; datarec.commit(label="Move %d" % i, uids=None, mesh=False)
    tick(); f = tempfile.mkdtemp() + "/p.blend"; bpy.ops.wm.save_as_mainfile(filepath=f)
    def med(name):
        ts, hs = [], []; real = P._hold_unused
        def h(t): s = time.perf_counter(); real(t); hs.append(time.perf_counter() - s)
        P._hold_unused = h
        for i in range(15): s = time.perf_counter(); bpy.ops.wm.save_mainfile(); ts.append(time.perf_counter() - s)
        P._hold_unused = real; print("RESULT price", name, "steps", glen(), "save ms", round(sorted(ts)[7] * 1e3, 2), "hold ms", round(sorted(hs)[7] * 1e3, 3), "bytes", os.path.getsize(f))
    med("end"); runtime.global_goto(C, low); tick(); med("before Convert")
print("RESULT ENDED", flush=True); sys.stdout.flush(); os._exit(0)
