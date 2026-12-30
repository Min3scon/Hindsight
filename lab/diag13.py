# diag12.py [TREE NAME CASE]: D lines, short. Run for base and ours: the deleted file's places; Morph against the own slider in the strokes file and in one recorded now
import base64, hashlib, json, os, shutil, subprocess, sys, tempfile
if len(sys.argv) < 4:
    for n, t, g in (("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), ("ours", os.environ["HS_W"], os.environ["HS_ENG"])):
        for c in ("now",):
            e = dict(os.environ, PYTHONPATH=t + os.pathsep + g, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
            r = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), t, n, c], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=600)
            ls = [l for l in r.stdout.splitlines() if l.startswith("D ")]
            print("\n".join(ls) if ls else f"D {n} {c} ERR " + (r.stdout + r.stderr)[-300:].replace("\n", " / "), flush=True)
    for f in ("test_core_native_steps", "test_bl_two_lists", "test_bl_morph", "test_bl_morph_target_cache", "test_bl_mesh_kin", "test_bl_beta2_upgrade", "test_bl_no_silent_loss", "test_bl_t1_added", "test_core_framing", "test_core_framing_engine"):
        t = os.environ["HS_W"]; e = dict(os.environ, PYTHONPATH=t + os.pathsep + os.environ["HS_ENG"], BROWSER="true", HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        r = subprocess.run([sys.executable, "-u", f"{t}/tests/{f}.py"], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=1200)
        o = (r.stdout + r.stderr).splitlines()
        print("T", f, "rc", r.returncode, [l.strip()[:70] for l in o if l.startswith("FAIL")][:4], [l.strip()[:170] for l in o if l.startswith(("AssertionError", "TypeError", "KeyError"))][:3], flush=True)
    sys.exit(0)
tree, name, case = sys.argv[1:]; sys.path.insert(0, tree)
import bpy, numpy as np, tests.harness as H
from hindsight.bl import datarec, morph, prefs, runtime
C = bpy.context
def tick(): C.view_layer.update(); runtime._tick_once()
def pts(o): a = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", a); return a.tobytes()
H.fresh(); prefs.FORCE["record_scope"] = "SCULPT"
if case == "now":
    H.make_mesh(80, name="B", location=(3, 0, 0)); E = H.make_mesh(30, name="E"); C.scene.hindsight.use_global = True; bpy.data.objects["B"].data = E.data
    for k, o in enumerate("BEBE"):
        o = bpy.data.objects[o]; C.view_layer.objects.active = o; H.enter(o, "SCULPT"); H.fake_stroke(o, k + 3, n=9); H.commit(o); H.enter(o, "OBJECT"); tick()
else:
    d = tempfile.mkdtemp() + "/x"; shutil.copytree(os.environ["HS_W"] + "/tests/fixtures/two_lists/" + case, d)
    want = json.load(open(d + "/expect.json"))["places"]; bpy.ops.wm.open_mainfile(filepath=d + "/scene.blend"); tick(); C.scene.hindsight.use_global = True
if case == "deleted":
    along = {h.uid for h in runtime._along(None)}
    for q in range(runtime.scrub_info(C)["len"], -1, -1):
        runtime.goto(C, q); tick()
        ls = [(h.uid[:3], "moves" if h.uid in along else "NOT", [e.seq for e in h.entries], h.cursor) for h in runtime.reg().all()]
        print("D", name, case, "place", q, ls, {o.name: [k for k, v in want.items() if o.name in v and base64.b64decode(v[o.name]) == pts(o)] for o in C.scene.objects}, flush=True)
else:
    C.scene.hindsight.use_global = False
    for nm in "BE":
        ob = bpy.data.objects[nm]; C.view_layer.objects.active = ob; uid, h = runtime.obj_uid(ob), runtime.history_of(ob); n = len(h.entries); shown = {}; wrong = []; ok = 0
        for q in range(n, -1, -1): runtime._goto_history(h, q, True); shown[q] = pts(ob)
        for q in shown:
            runtime._goto_history(h, q, True); st = runtime.ensure_state(ob)
            for t in shown:
                h.morph_target = t; morph._TARGETS.clear(); g = morph._target_positions(h, st, uid)
                if g is not None and t != q: ok += g.tobytes() == shown[t]; wrong += [(q, t)] if g.tobytes() != shown[t] else []
            h.morph_target = None
        print("D", name, case, nm, "rows", [e.seq for e in h.entries], "Morph as the slider", ok, "other shape (from, to)", wrong, flush=True)
os._exit(0)
