# mv_w.py ours|main [two] : two = only the begin_visit lines put into _switch_to; the play up to the main line's cut: 3 visits, back 1, (a) Sculpt Mode left by hand: a step? (b) a visit there, every place walked
import os, shutil, subprocess, sys, tempfile
if sys.argv[1] != "in":
    W, B = os.environ["HS_W"], os.environ["HS_BASE"]
    t, eng = (W, os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (B, os.environ["HS_BASE_ENG"])
    if "two" in sys.argv:
        f = t + "/hindsight/bl/runtime.py"; s = open(f, encoding="utf-8").read(); x = "    _TRACK.update(name=ob.name, uid=obj_uid(ob), mode=ob.mode)\n    if ob.mode in TRACK_MODES:\n"
        assert s.count(x) == 1 and "def _switch_to" in s[:s.index(x)][-1300:]
        open(f, "w", encoding="utf-8").write(s.replace(x, '    if ob.mode == "SCULPT" and multires.active(ob):\n        multires.begin_visit(ob)\n' + x))
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "in"], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=900)
    L = [l for l in r.stdout.splitlines() if l.startswith("ML")]
    print("ML ==", *sys.argv[1:], "|", "\n".join(x[:300] for x in L) or "NOTHING " + (r.stdout + r.stderr)[-700:].replace("\n", " / "), flush=True)
    sys.exit(0)
sys.path.insert(0, os.getcwd())
import tests.harness as H
H.run, H.finish = (lambda *a, **k: None), (lambda *a, **k: None)
import bpy
from tests import test_bl_multires as M, t1_gate_lib as L
from hindsight.bl import datarec, runtime
C = bpy.context


class T:
    def tick():
        runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()

    def info():
        i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
        return i["pos"], i["len"]

    def base_visit(ob, seed):
        H.enter(ob, "SCULPT"); T.tick()
        with runtime.suspended():
            bpy.ops.object.mode_set(mode="OBJECT")
            for v in ob.data.vertices[seed * 12:seed * 12 + 30]: v.co *= 1.1
            ob.data.update(); bpy.ops.object.mode_set(mode="SCULPT")
        H.enter(ob, "OBJECT"); T.tick()


def seen(ob):
    if ob.mode != "SCULPT": return M.mesh_hash(ob)
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT"); x = M.mesh_hash(ob); bpy.ops.object.mode_set(mode="SCULPT")
    return x


for glob in (True, False):
    for track in (True, False):
        for by_hand in (True, False):
            ob = M.setup(); C.scene.hindsight.use_global = glob
            if track: L.track_all()
            T.tick(); base = T.info()[0]; shown = [seen(ob)]
            for i, do in enumerate((T.base_visit, M.visit, M.visit), 1):
                do(ob, i); C.view_layer.update(); L.tick_like(do.__name__); T.tick(); shown.append(seen(ob))
            tag = ("ML", "Global" if glob else "own", "Everything" if track else "sculpts")
            runtime.goto(C, base + 1, final=True); T.tick(); was = T.info(); mode = ob.mode
            if by_hand:
                H.enter(ob, "OBJECT"); T.tick(); T.tick()
                print(*tag, mode, "left by hand: list", was, "->", T.info(), "shape right" if seen(ob) == shown[1] else "SHAPE WRONG"); continue
            M.visit(ob, 7); C.view_layer.update(); L.tick_like("visit"); T.tick(); new = seen(ob); end = T.info(); out = []
            for p in (*range(end[1] - base, -1, -1), *range(end[1] - base + 1)):
                runtime.goto(C, base + p, final=True); T.tick(); x = seen(ob); out.append((p, "new" if x == new else shown.index(x) if x in shown else "NONE"))
            print(*tag, "a visit there: list", end, "places show", out)
