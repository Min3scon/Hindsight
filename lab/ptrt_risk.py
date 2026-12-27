"""ptrcopy2_risk.py ACT : one act, one walk of the slider; RESULT lines"""
import os, sys, random, uuid
T = os.environ["HS_T"]; sys.path.insert(0, T); case = sys.argv[1]
RNG = random.Random(5); uuid.uuid4 = lambda: uuid.UUID(int=RNG.getrandbits(128))
import bpy, hindsight
import tests.harness as H
from tests import test_bl_evening_rest as E, t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime
D, O = bpy.data, bpy.ops
def out(*a): print("RESULT", case, *a, flush=True)
def st():
    r = {}
    for n in ("Source", "Copy", "Third"):
        o = D.objects.get(n)
        if o and o.name in bpy.context.scene.objects:
            d = o.data; r[n] = (getattr(d.bevel_object, "name", None), round(d.bevel_depth, 2), d.name[:8], d.get("mine"), d.users, d.use_fake_user)
    return r
def steps(): return {(h, e.meta.get("label"), e.meta.get("t"), i) for h, x in runtime.reg().histories.items() for i, e in enumerate(x.entries)}
def pos(): return (runtime.scrub_info(bpy.context) or {"pos": 0})["pos"]
def one(n):
    for o in bpy.context.scene.objects: o.select_set(o.name == n)
    bpy.context.view_layer.objects.active = D.objects[n]
def add(f, n): f(); bpy.context.object.name = n
def bev(): d = D.objects["Source"].data; d.bevel_mode = "OBJECT"; d.bevel_object = D.objects["Target"]
def dup(): one("Source"); O.object.duplicate(); bpy.context.object.name = "Copy"
def depth(n, v): D.objects[n].data.bevel_depth = v
def kill(n): D.objects.remove(D.objects[n])
def third(): o = D.objects.new("Third", D.objects["Copy"].data); bpy.context.scene.collection.objects.link(o)
def move(n, v): D.objects[n].location.x = v
circle = O.curve.primitive_bezier_circle_add
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; L.track_all(); datarec.finish_operation("set up"); E.look()
bpy.context.scene.hindsight.use_global = True
seen, bad = {}, []; low = pos()
def act(f): E.act(f); seen[pos()] = st()
for f in (lambda: add(circle, "Target"), lambda: add(circle, "Source"), bev, dup, lambda: move("Copy", 3)): act(f)
out("FILE", os.path.basename(os.path.dirname(os.path.dirname(hindsight.__file__))), bpy.app.version_string)
if case == "off":           # recording of the object off, a script changes its data, on again
    datarec.set_tracked(D.objects["Copy"], False); depth("Copy", .7); E.look(); datarec.set_tracked(D.objects["Copy"], True); E.look(); act(lambda: move("Copy", 4))
if case == "back":          # the data changed while its object isn't there
    c = D.objects["Copy"].data; E.goto("global", 3); E.look(); c.bevel_depth = .7; E.look()
if case == "fake": D.objects["Copy"].data.use_fake_user = True; E.look(); act(lambda: move("Copy", 4)); act(lambda: depth("Copy", .3)); act(lambda: kill("Copy"))
if case in ("shared", "sharedown"):
    act(third); act(lambda: depth("Third", .4)); act(lambda: kill("Copy")); act(lambda: depth("Third", .6)); act(lambda: kill("Third"))
if case == "link":          # Link Object Data: the copy gets the source's data, its own stays without a user
    act(lambda: depth("Copy", .4)); act(lambda: setattr(D.objects["Copy"], "data", D.objects["Source"].data)); act(lambda: depth("Source", .2)); act(lambda: kill("Copy"))
if case == "unrecorded": D.objects["Copy"].data.name = "Mine"; D.objects["Copy"].data["mine"] = 5; E.look(); act(lambda: move("Copy", 4))
if case == "undo": O.ed.undo_push(message="a"); act(lambda: depth("Copy", .4)); O.ed.undo_push(message="b"); act(lambda: depth("Copy", .5)); O.ed.undo_push(message="c")
if case == "ownsimple": act(lambda: depth("Copy", .4))
if case == "ownthird": act(third); act(lambda: depth("Third", .4))
was, top = steps(), max(seen)
if case in ("sharedown", "ownsimple", "ownthird"):
    scene = [h for h in runtime.reg().histories.values() if isinstance(runtime.idmap.find(h.members[0]), bpy.types.Scene)]
    for h in scene if case != "sharedown" else sorted(runtime.reg().histories.values(), key=lambda h: h.uid):
        for k in (*range(len(h.entries) - 1, -1, -1), *range(1, len(h.entries) + 1)):
            runtime._goto_history(h, k, True); E.look(); out("own", len(h.entries), k, st())
else:
    for p in [*range(top - 1, low - 1, -1), *range(low + 1, top + 1), low, top, low, top - 1, top]:
        E.goto("global", p); E.look()
        if p in seen and st() != seen[p]: bad.append(f"place {p} of {top}: {st()} was {seen[p]}")
if case == "undo":
    E.goto("global", top - 3); E.look(); O.ed.undo_push(message="slider"); E.goto("global", top); E.look(); O.ed.undo_push(message="slider2")
    for i in range(3):
        try: O.ed.undo(); E.look(); out("after undo", i, pos(), st())
        except Exception as e: out("undo", i, repr(e)[:150])
    O.ed.redo(); E.look(); out("after redo", pos(), st())
datarec.commit(label="Change", uids=None, mesh=True, settled=True); E.look()
out("steps gone", sorted(str(s[1]) for s in was - steps()), "made", sorted(str(s[1]) for s in steps() - was), "end", st())
for b in dict.fromkeys(bad): out("DIFF", b)
out("ENDED"); sys.stdout.flush(); os._exit(0)
