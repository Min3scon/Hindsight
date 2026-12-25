"""cases.py ROOT [names]: ways of getting another mesh while nothing is recorded; what every position of the slider shows.
A line: the number of the state seen (in order) that each place shows, back and forward; "?" = a state nobody saw."""
import sys, traceback, hashlib, tempfile, os
sys.path.insert(0, sys.argv[1])
import bpy, bmesh
import numpy as np
from mathutils import Matrix
import tests.harness as H, hindsight
from tests import test_bl_paused_undo as P, test_bl_multires as T
from hindsight.bl import runtime, datarec, prefs, multires
C = bpy.context
print("FROM", hindsight.__file__, bpy.app.version_string, flush=True)
SEEN, MR = [], [False]

def ob(): return bpy.data.objects[T.NAME if MR[0] else P.NAME]
def look():
    o = ob()
    if MR[0]:
        return T.top_hash(o)
    if o.mode == "SCULPT" and o.use_dynamic_topology_sculpting:
        bpy.ops.ed.flush_edits()
    me = o.data
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
    v = [round(x, 4) for x in (*o.location, *o.rotation_euler, *o.scale)]
    return len(me.vertices), len(me.polygons), hashlib.sha1(np.round(co + 0.0, 4).tobytes() + repr(v).encode()).hexdigest()[:8]
def see():
    s = look()
    if not SEEN or SEEN[-1] != s: SEEN.append(s)
def off(): bpy.ops.hindsight.record_everything(on=False); runtime._tick_once()
def on(): bpy.ops.hindsight.record_everything(on=True); runtime._tick_once()
def mode(m): H.enter(ob(), m); P.push("mode"); runtime._tick_once()
def swap(k=2):
    o = ob().data.copy(); o.transform(Matrix.Diagonal((k, 1, 3, 1))); ob().data = o
    C.view_layer.update(); P.push("mesh"); see()
def stroke(i):
    H.fake_stroke(ob(), i, n=60); ob().data.update(); P.push("stroke"); runtime.commit(ob()); see()
def start():
    MR[0] = False; del SEEN[:]
    prefs.FORCE.pop("record_dyntopo", None)
    H.fresh(); bpy.context.scene.hindsight.use_global = False
    H.make_mesh(300, name=P.NAME); C.view_layer.objects.active = ob()
    prefs.FORCE["record_scope"], prefs.FORCE["record_kinds"] = "EVERYTHING", None
    datarec.set_tracked(ob(), True); P.push("start"); see()
    for f in (P.value, P.scale, P.geometry, P.turn): f(); P.push(f.__name__); see()
def report(name):
    h = runtime.history_of(ob())
    if ob().mode != "OBJECT": mode("OBJECT")
    ends = look()
    ex = [e.meta.get("extra") or {} for e in h.entries]
    ops = [x.get("op") or e.seq for e, x in zip(h.entries, ex)]
    where = [0] + [1 + max(i for i, o in enumerate(ops) if o == op) for op in dict.fromkeys(ops)]
    def at(p):
        runtime.goto(C, p); s = look()
        return SEEN.index(s) if s in SEEN else "?%s" % (s[0],)
    back = [at(p) for p in reversed(where)][::-1]; there = [at(p) for p in where]
    last = look() == ends
    print("DIAG", name, "| seen", len(SEEN), "| back", back, "| forward", there, "| not shown", [i for i in range(len(SEEN)) if i not in there],
          "| last right" if last else "| LAST WRONG", "|", [e.meta.get("label") for e in h.entries][4 if not MR[0] else 0:], flush=True)

def slider_first():
    start(); off(); swap(); mode("SCULPT")
    for p in (2, 99): runtime.goto(C, min(p, len(runtime.history_of(ob()).entries))); runtime._tick_once()
    see(); stroke(80); stroke(81); mode("OBJECT"); on()
def slider_first_object():
    start(); off(); swap()
    for p in (2, 99): runtime.goto(C, min(p, len(runtime.history_of(ob()).entries))); runtime._tick_once()
    mode("SCULPT"); stroke(80); mode("OBJECT"); on()
def back_first():
    start(); off(); bpy.ops.hindsight.step_back(); runtime._tick_once(); swap(); mode("SCULPT"); stroke(80); stroke(81); mode("OBJECT"); on()
def undo_past():
    start(); off(); swap(); mode("SCULPT"); stroke(80); P.ctrl("zzz")
    print("   after ctrl+z:", ob().mode, SEEN.index(look()) if look() in SEEN else look(), len(runtime.history_of(ob()).entries))
    if ob().mode != "SCULPT": mode("SCULPT")
    stroke(82); mode("OBJECT"); on()
def join_into():
    start(); H.make_mesh(300, name="Other", location=(3, 0, 0)); P.pause(); swap()
    bpy.ops.object.select_all(action="DESELECT"); bpy.data.objects["Other"].select_set(True); ob().select_set(True); C.view_layer.objects.active = ob()
    bpy.ops.object.join(); P.push("Join"); see(); P.resume(); mode("SCULPT"); stroke(80); mode("OBJECT")
def join_off():
    start(); H.make_mesh(300, name="Other", location=(3, 0, 0)); off(); swap()
    bpy.ops.object.select_all(action="DESELECT"); bpy.data.objects["Other"].select_set(True); ob().select_set(True); C.view_layer.objects.active = ob()
    bpy.ops.object.join(); P.push("Join"); see(); mode("SCULPT"); stroke(80); mode("OBJECT"); on()
def edit_resumed_undone():
    start(); P.pause(); swap(); H.enter(ob(), "EDIT"); P.push("mode"); runtime._tick_once(); P.resume(); P.push("resume"); mode("OBJECT")
    h = runtime.history_of(ob()); print("   steps", [(e.meta.get("label"), "mesh_now" in (e.meta.get("extra") or {})) for e in h.entries][4:])
    P.ctrl("zzzz"); print("   meshes", [m.name for m in bpy.data.meshes], "cursor", h.cursor, len(h.entries), "mode", ob().mode)
def linked():
    start(); o = H.make_mesh(500, name="B", location=(3, 0, 0)); C.view_layer.objects.active = ob(); P.push("B"); was = [v.co.copy() for v in o.data.vertices]
    P.pause(); ob().data = o.data; C.view_layer.update(); P.push("link"); see(); mode("SCULPT"); P.resume(); P.push("resume"); runtime._tick_once(); mode("OBJECT")
    print("   B whole:", len(o.data.vertices) == len(was) and all((v.co - w).length < 1e-5 for v, w in zip(o.data.vertices, was)))
def dyn():
    start(); prefs.FORCE["record_dyntopo"] = True; off(); swap(); mode("SCULPT"); bpy.ops.sculpt.dynamic_topology_toggle(); P.push("dyntopo"); runtime._tick_once()
    def s(k):
        with runtime.suspended():
            bpy.ops.object.mode_set(mode="OBJECT"); bm = bmesh.new(); bm.from_mesh(ob().data)
            bmesh.ops.subdivide_edges(bm, edges=bm.edges[:12 + k], cuts=1, use_grid_fill=True); bm.to_mesh(ob().data); bm.free()
            bpy.ops.object.mode_set(mode="SCULPT")
            if not ob().use_dynamic_topology_sculpting: bpy.ops.sculpt.dynamic_topology_toggle()
        P.push("stroke"); runtime.commit(ob()); see()
    s(1); s(5); mode("OBJECT"); on()

def mstart():
    MR[0] = True; del SEEN[:]
    prefs.FORCE.pop("record_scope", None)
    T.setup(); C.scene.hindsight.use_global = False; datarec.set_file_tracked(True); see(); T.visit(ob(), 1); see(); T.settle(ob())
    off()
def mswap():
    o = ob().data.copy(); o.transform(Matrix.Diagonal((2, 1, 3, 1))); ob().data = o; C.view_layer.update(); see()
def shape(i):
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT"); T.reshape(ob(), i); bpy.ops.object.mode_set(mode="SCULPT")
    see()
def leave(): H.enter(ob(), "OBJECT"); runtime._tick_once()
def go_in(): H.enter(ob(), "SCULPT"); runtime._tick_once()
def m_swap_inside():
    mstart(); go_in(); mswap(); runtime._tick_once(); shape(2); leave(); go_in(); shape(3); leave()
def m_save_inside():
    mstart(); mswap(); go_in(); shape(2); P.save(); runtime._tick_once(); shape(3); leave(); go_in(); shape(4); leave()
def m_undo_inside():
    mstart(); bpy.ops.ed.undo_push(message="a"); mswap(); bpy.ops.ed.undo_push(message="mesh"); go_in(); bpy.ops.ed.undo_push(message="mode")
    shape(2); bpy.ops.ed.undo_push(message="s2"); shape(3); bpy.ops.ed.undo_push(message="s3")
    P.ctrl("z"); print("   after ctrl+z:", ob().mode, SEEN.index(look()) if look() in SEEN else look()); leave(); go_in(); shape(4); leave()

ALL = [slider_first, slider_first_object, back_first, undo_past, join_into, join_off, edit_resumed_undone, linked, dyn, m_swap_inside, m_save_inside, m_undo_inside]
def run():
    for f in ALL:
        if sys.argv[2:] and f.__name__ not in sys.argv[2:]: continue
        try: f(); report(f.__name__)
        except Exception: print("DIAG", f.__name__, "RAISED", traceback.format_exc()[-500:], flush=True)
H.run(run)
sys.stdout.flush()
