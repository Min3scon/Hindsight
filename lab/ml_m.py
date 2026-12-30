# ml_m.py ours|main GLOB TRACK [early] : the first part of the Multires test, everything printed at every place, before and after going back
import hashlib, os, shutil, subprocess, sys, tempfile
if sys.argv[1] != "in":
    W, B = os.environ["HS_W"], os.environ["HS_BASE"]
    t, eng = (W, os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (B, os.environ["HS_BASE_ENG"])
    if t == B:
        for f in ("test_bl_back_place.py", "t1_gate_lib.py"): shutil.copy(W + "/tests/" + f, B + "/tests/" + f)
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", *sys.argv[2:]], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=900)
    L = [l for l in r.stdout.splitlines() if l.startswith("ML")]
    print("ML ==", *sys.argv[1:], "|", "\n".join(x[:420] for x in L) or "NOTHING " + (r.stdout + r.stderr)[-700:].replace("\n", " / "), flush=True)
    sys.exit(0)
sys.path.insert(0, os.getcwd())
import numpy as np
import tests.harness as H
H.run, H.finish = (lambda *a, **k: None), (lambda *a, **k: None)
import bpy
from tests import test_bl_back_place as T, test_bl_multires as M, t1_gate_lib as L
from hindsight.bl import multires, runtime, datarec
C, GLOB, TRACK = bpy.context, sys.argv[2] == "1", sys.argv[3] == "1"


def co(vs):
    a = np.empty(len(vs) * 3, np.float32); vs.foreach_get("co", a); return hashlib.sha1(a.tobytes()).hexdigest()[:5], round(float(np.abs(a).sum()), 3)


def seen(ob):
    """no write at all: what is drawn as it is, then each level"""
    md = multires.modifier(ob); C.view_layer.update(); dg = C.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg); m = ev.to_mesh(); now = (len(m.vertices), *co(m.vertices)); ev.to_mesh_clear()
    st = runtime._STATES.get(runtime.obj_uid(ob)); a = st.arrays.get("position") if st is not None and hasattr(st, "arrays") else None
    if a is None and st is not None:
        a = next((v for k, v in st.to_snapshot().arrays.items() if "position" in str(k)), None)
    stc = None if a is None else (hashlib.sha1(np.asarray(a, np.float32).tobytes()).hexdigest()[:5], round(float(np.abs(a).sum()), 3))
    b = multires._BASE.get(runtime.obj_uid(ob))
    return dict(mode=ob.mode, lv=(md.levels, md.sculpt_levels, md.render_levels, md.total_levels), drawn=now, base=co(ob.data.vertices), state=stc,
                blob=multires.hash_of(multires._mesh_bytes(ob)).hex()[:6], BASE=b and b[0].hex()[:6], me=ob.data.name)


def levels(ob):
    md = multires.modifier(ob); was = md.levels, md.sculpt_levels; out = []
    for lv in range(md.total_levels + 1):
        md.levels = md.sculpt_levels = lv; ev = ob.evaluated_get(C.evaluated_depsgraph_get()); m = ev.to_mesh(); out.append(co(m.vertices)); ev.to_mesh_clear()
    md.levels, md.sculpt_levels = was
    return out


ob = M.setup(); C.scene.hindsight.use_global = GLOB
if len(sys.argv) > 4: C.scene.hindsight.use_global = GLOB
if TRACK: L.track_all()
T.tick(); bpy.ops.ed.undo_push(message="start"); base = T.info()[0]
print("ML start", T.info(), M.mesh_hash(ob), seen(ob), levels(ob))
for i, do in enumerate((T.base_visit, M.visit, T.base_visit), 1):
    do(ob, i); C.view_layer.update(); L.tick_like(do.__name__); T.tick(); bpy.ops.ed.undo_push(message=do.__name__)
    print("ML made", i, T.info(), M.mesh_hash(ob), seen(ob), levels(ob))
for h in runtime.reg().all():
    for i, e in enumerate(h.entries):
        s = h.step(i); x = [multires.hash_of(multires.unpack(z.arrays[multires.MR_KEY])).hex()[:6] if z is not None and multires.MR_KEY in z.arrays else z and sorted(map(str, z.arrays))[:3] for z in (getattr(s, "before", None), getattr(s, "after", None))]
        print("ML step", str(h.uid)[:6], i, e.kind, e.meta.get("label"), x, [(r.adapter if hasattr(r, "adapter") else "?", [str(k)[:60] for k in r.changes][:5]) for r in getattr(s, "records", None) or ()][:4])
for p in (2, 1, 2, 1, 0, 3, 1):
    runtime.goto(C, base + p, final=True)
    print("ML went", p, T.info(), "at once", seen(ob))
    T.tick(); print("ML went", p, T.info(), M.mesh_hash(ob), seen(ob), levels(ob))
sys.stdout.flush(); os._exit(0)
