"""Fewest steps: two weight steps in this very Blender, Edit Mode, slider to 0 and to the end, Object Mode, slider to 0."""
import os, sys, traceback
sys.path.insert(0, os.getcwd())
import bpy
import hindsight, tests.harness as H
from hindsight.bl import datarec, runtime
print("USES", hindsight.__file__, bpy.app.version_string)
C = bpy.context; RES = []
steps = lambda: [e.seq for h in runtime.reg().histories.values() for e in h.entries]
def n():
    if runtime.use_global(C): return len(runtime._groups(runtime._visible_uids()))
    h = runtime.history_of(C.view_layer.objects.active); return len(h.entries) if h else 0
def go(g): runtime.goto(C, max(0, min(g, n())), True); C.view_layer.update()
def rest(): C.view_layer.update(); datarec.finish_operation("Select")
def mode(m): bpy.ops.object.mode_set(mode=m)
def weigh(ob, k, name="Group"):
    g = ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)
    g.add(list(range(k * 5, k * 5 + 20)), 0.3 + 0.1 * k, "REPLACE"); ob.data.update(); datarec.finish_operation("Paint")
def key(ob, k):
    if ob.data.shape_keys is None: ob.shape_key_add(name="Basis")
    b = ob.shape_key_add(name=f"Key {k}"); b.data[0].co.x += 1; ob.data.update(); datarec.finish_operation("Shape key")
def move(ob, k): ob.location.x += 1; datarec.finish_operation("Move")
for kind, op in (("weights", weigh), ("shape keys", key), ("moves", move)):
    for everything in (True, False):
        for way in ("edit", "object"):
            try:
                H.fresh(); ob = H.make_mesh(60, name="Head"); C.view_layer.objects.active = ob; ob.select_set(True)
                datarec.set_file_tracked(True); runtime.set_global(C, everything); datarec.prime()
                op(ob, 0); op(ob, 1); a = steps()
                if way == "edit": mode("EDIT")
                go(0); mid = steps(); go(n())
                if way == "edit": mode("OBJECT")
                rest(); b = steps(); go(0); rest(); c = steps(); go(n()); rest(); d = steps()
                off = not datarec.adapter_ok("object")
                RES.append((kind, "global" if everything else "object", way, "ok" if a == mid == b == c == d and not off else f"BAD {a} in edit {mid} back {b} at 0 {c} end {d}" + (" ADAPTER OFF" if off else "")))
            except Exception: RES.append((kind, everything, way, "ERROR " + traceback.format_exc()[-200:]))
print("OUTCOMES t2", bpy.app.version_string, os.path.basename(os.getcwd()), sum(r[-1] == "ok" for r in RES), "of", len(RES), "ok;", [r for r in RES if r[-1] != "ok"])
