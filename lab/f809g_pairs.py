"""Every place from every place (all pairs), in the session, then saved at each place and opened: pencil added, drawn on, deleted, purged, cube; annotation drawn, unlinked, purged, cube.
Each place must look as when it was made (unused data aside) and no step may go. F809_ONLY=pencil|note"""
import os, sys, tempfile
wt = os.environ["F809_WT"]; sys.path.insert(0, wt)
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
from hindsight.core.types import SETTINGS
C, D = bpy.context, bpy.data
OLD = bpy.app.version < (4, 3)
def notes(): return D.annotations if hasattr(D, "annotations") else D.grease_pencils
def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def settle():
    datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
def steps():
    hs = runtime.reg().histories
    return [hs[g[0][1]].entries[g[0][2]].meta["label"] for g in runtime._groups(runtime._visible_uids())]
def ann(sc): return sc.annotation if hasattr(sc, "annotation") else sc.grease_pencil
def link(a): setattr(C.scene, "annotation" if hasattr(C.scene, "annotation") else "grease_pencil", a)
def strokes(g):
    if OLD or (len(g.layers) and hasattr(g.layers[0], "info")):
        return [(l.info, [len(f.strokes) for f in l.frames]) for l in g.layers]
    return [(l.name, [len(f.drawing.attributes["position"].data) if "position" in f.drawing.attributes else 0 for f in l.frames]) for l in g.layers]
def look():
    a = ann(C.scene)
    return (a and (a.name, strokes(a)), sorted((o.name, tuple(o.location), strokes(o.data) if "PENCIL" in o.type else "") for o in C.scene.objects))
def step(label, f):
    n = len(steps()); f(); tick(); L.tick_like(label); tick()
    if len(steps()) > n: SEEN.append(look())
    else: SEEN[-1] = look(); print("RESULT no step for", label)
def start():
    global SEEN
    H.fresh(); SETTINGS.save_mode = "EMBED"; L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick(); SEEN = [look()]
def check(what, p, was):
    now = look()
    if now != SEEN[p]: BAD.append(what); len(BAD) < 3 and print("RESULT BAD", what, "is", now, "was", SEEN[p])
    if steps() != was: BAD.append(what); print("RESULT CUT", what, steps()); return True
def go(p): runtime.goto(C, p); tick(); settle()
def pairs(what):
    was = steps(); n = len(was)
    for a in range(n + 1):
        for b in range(n + 1):
            go(a)
            if check(f"{what} to {a}", a, was): return
            go(b)
            if check(f"{what} {a}->{b}", b, was): return
def purge(): D.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
def pencil(): (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="STROKE")
def draw():
    f = C.object.data.layers[-1].frames[0]
    if OLD: f.strokes.new().points.add(7)
    else: f.drawing.add_strokes([7])
    C.object.data.update_tag()
def note():
    a = notes().new("Note"); l = a.layers.new("Lay"); f = l.frames.new(1)
    if hasattr(f.strokes, "new"): f.strokes.new().points.add(2)
    link(a)
def cube(): bpy.ops.mesh.primitive_cube_add()
def pen_steps(): step("Add", pencil); step("Draw", draw); step("Delete", lambda: bpy.ops.object.delete()); step("Purge", purge); step("Cube", cube)
def note_steps(): step("Cube", cube); step("Note", note); step("Unlink", lambda: link(None)); step("Purge", purge); step("Cube", cube)
BAD = []
for name, make in (("pencil", pen_steps), ("note", note_steps)):
    if os.environ.get("F809_ONLY", name) != name: continue
    start(); make(); print("RESULT", name, steps()); pairs(name)
    n = len(steps())
    for k in range(n + 1):
        start(); make(); go(k); was = steps()
        P = os.path.join(tempfile.mkdtemp(), "p.blend")
        bpy.ops.wm.save_as_mainfile(filepath=P); bpy.ops.wm.open_mainfile(filepath=P); C.view_layer.update(); tick(); settle()
        if check(f"{name} saved at {k}, opened", k, was): continue
        pairs(f"{name} saved at {k}")
print("RESULT", "all right" if not BAD else f"BAD {len(BAD)}: " + "; ".join(dict.fromkeys(BAD)))
H.finish()
