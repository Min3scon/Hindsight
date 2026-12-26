"""l_save.py text|curve MESH|CURVE: saved at the start, opened, one jump to each place: who doesn't make the object"""
import os, sys, tempfile
W = os.environ["HS_W"]; sys.path[:0] = [W, os.environ["HS_ENG"]]
import bpy, hindsight
print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
from tests import test_bl_convert_kinds as T
from hindsight.bl import runtime, datarec, adapters, idmap, log
from hindsight.bl.adapters import objects as O, scene as S
C, D = bpy.context, bpy.data
T.H.fresh(); T.L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
T.tick(); T.L.tick_like("Start"); T.tick()
glen = lambda: T.globaltl.global_length(runtime.reg(), runtime._visible_uids())
low = glen()
def act(l, f): f(); T.tick(); T.L.tick_like(l); T.tick(); print("RESULT step", l, glen(), flush=True)
def add(): (bpy.ops.object.text_add if sys.argv[1] == "text" else bpy.ops.curve.primitive_bezier_circle_add)(); C.object.name = "Thing"
act("Add", add); act("Move", lambda: setattr(D.objects["Thing"].location, "x", 1.0))
act("Convert", lambda: bpy.ops.object.convert(target=sys.argv[2])); act("Move2", lambda: setattr(D.objects["Thing"].location, "x", 2.0))
top = glen(); runtime.global_goto(C, low); T.tick()
p = tempfile.mkdtemp() + "/a.blend"; bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); T.tick(); T.tick()
short = lambda b: isinstance(b, dict) and {k: str(b.get(k))[:40] for k in ("name", "type", "data", "data_type", "data_name", "mesh")}
def wrap(m, n, say):
    f = getattr(m, n)
    def g(*a, **k):
        r = f(*a, **k); print("RESULT   ", n, say(*a), "->", getattr(r, "name", r), flush=True); return r
    setattr(m, n, g)
wrap(S, "_recreate_object", lambda s, u, b, snap=None: (short(b), type(snap).__name__))
wrap(datarec, "remake_mesh", lambda h, u, back: (u[:8], back))
wrap(datarec, "write", lambda ob, st, keys, shape=False: (ob.name, {a: sorted(x)[:12] for a, x in keys.items()}, str(st.values.get(("rna", "data")))[:8]))
for n in ("warn", "error_once"):
    if hasattr(log, n): wrap(log, n, lambda *a: str(a)[:300])
for q in (3, 4, 1, 4):
    if q <= top:
        print("RESULT GO", q, flush=True); runtime.global_goto(C, q); T.tick()
        print("RESULT at", q, [(o.name, o.type, o.data and o.data.name, len(getattr(o.data, "vertices", ()))) for o in D.objects], "meshes", [(m.name, m.users) for m in D.meshes], flush=True)
print("RESULT ENDED", flush=True); sys.stdout.flush(); os._exit(0)
