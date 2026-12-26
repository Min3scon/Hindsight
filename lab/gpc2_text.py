"""what Hindsight holds of a text object before and after Object > Convert, and what Blender does to its data"""
import os, sys
sys.path.insert(0, os.environ["HS_W"])
import bpy
import tests.harness as H, hindsight
from hindsight.bl import datarec, runtime, idmap
from tests import t1_gate_lib as L
C, D = bpy.context, bpy.data
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def P(*a): print("RESULT", *a, flush=True)
def show(w):
    o = D.objects["GP"]
    P(w, o.type, o.data.bl_rna.identifier, o.data.name, "id", o.data.as_pointer() % 100000, "users", o.data.users, "curves", [(c.name, type(c).__name__, c.users, str(idmap.uid_of(c))[:6]) for c in D.curves], "meshes", len(D.meshes))
P("FROM", hindsight.__file__, bpy.app.version_string)
for target in ("MESH", "CURVE"):
    H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
    bpy.ops.object.text_add(); C.object.name = "GP"; D.objects["GP"].data.size = 1.5; tick(); L.tick_like("Add"); tick(); show("before " + target)
    bpy.ops.object.convert(target=target); show("after"); tick(); L.tick_like("Convert"); tick()
    for u, h in runtime.reg().histories.items():
        for n, e in enumerate(h.entries):
            for r in h.step(n).records:
                ch = {k: v for k, v in r.changes.items() if not str(k).startswith("data.") or n and "Conv" in str(e.meta.get("label"))}
                P(target, u[:6], n, e.meta.get("label"), r.adapter, len(r.changes), [(str(k)[:34], str(a)[:46], str(b)[:46]) for k, (a, b) in list(ch.items())[:14]])
    st = datarec.state_at(D.objects["GP"], 0) if hasattr(datarec, "state_at") else None
    P("STATE", st and [k for k in st.values][:40])
P("ENDED"); os._exit(0)
