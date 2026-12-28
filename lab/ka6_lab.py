# ka6_lab.py suite prev|norm I N   |  act NAME  |  fault 1..4  |  big BACK
import glob, os, subprocess, sys, time
W = os.environ["HS_W"]
sys.path.insert(0, W)
def run(f, env=None, tree=W, sec=1500):
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + os.environ.get("HS_ENG", ""), **(env or {}))
    try:
        r = subprocess.run([sys.executable, f], cwd=tree, capture_output=True, text=True, errors="replace", timeout=sec, env=e)
        o, rc = (r.stdout + r.stderr).splitlines(), r.returncode
    except subprocess.TimeoutExpired:
        o, rc = [], "TIMEOUT"
    bad = [l.strip()[:200] for l in o if l.lstrip().startswith("FAIL")]
    return rc, sum(l.lstrip().startswith("PASS") for l in o), bad
what = sys.argv[1]
if what == "suite":
    i, n = int(sys.argv[3]), int(sys.argv[4])
    for f in sorted(glob.glob(W + "/tests/test_*.py"))[i::n]:
        rc, ok, bad = run(f, {"HS_PREVIEWS": "1"} if sys.argv[2] == "prev" else None)
        if rc or bad:
            print("RESULT RED", sys.argv[2], os.path.basename(f), "rc", rc, "pass", ok, "|", " || ".join(bad)[:900], flush=True)
    print("RESULT END suite", *sys.argv[2:])
elif what == "fault":
    import shutil
    F = [("joinsep.py", "st.values[key] = sorted(", "sorted("), ("joinsep.py", "not (forward and target in states", "not (False and target in states"),
         ("joinsep.py", "me.materials.append(_material(n, target)", "me.materials.append(bpy.data.materials.get(n)"),
         ("runtime.py", "return not _GOING[0] and use_global", "return False and use_global")][int(sys.argv[2]) - 1]
    shutil.copytree(W, "planted", dirs_exist_ok=True)
    p = "planted/hindsight/bl/" + F[0]; s = open(p, encoding="utf-8").read(); assert s.count(F[1]) == 1, F
    open(p, "w", encoding="utf-8").write(s.replace(F[1], F[2]))
    rc, ok, bad = run(os.path.abspath("planted/tests/test_bl_keep_picture.py"), tree=os.path.abspath("planted"))
    print("RESULT fault", sys.argv[2], "NOTICED" if bad else "NOT NOTICED", "rc", rc, "pass", ok, "red", len(bad), bad[:2])
elif what == "big":
    import time, bpy, hindsight
    from hindsight.bl import runtime, datarec
    from tests import harness as H
    print("RESULT", hindsight.__file__, bpy.app.version_string, sys.argv[1:])
    n, objs = int(sys.argv[2]), int(sys.argv[3])
    H.fresh(); C = bpy.context
    C.scene.hindsight.use_global = objs > 1
    obs = [H.make_mesh(n, name=f"O{i}") for i in range(objs)]
    k = max(1, 300 // objs) if objs > 1 else 300
    for i in range(k):
        for o in obs:
            H.enter(o, "SCULPT"); H.fake_stroke(o, i, n=40); runtime.commit(o, label="Sculpt")
            if objs > 1: H.enter(o, "OBJECT")
    a = obs[0]
    if objs > 1: H.enter(a, "SCULPT")
    for back in (0, 1, 30, 299):
        end = runtime.scrub_info(C)["len"]
        was = {e.seq for h in runtime.reg().all() for e in h.entries}
        runtime.goto(C, end - back)
        H.fake_stroke(a, 1000 + back, n=40)
        t = time.perf_counter(); runtime.commit(a, label="Sculpt"); ms = (time.perf_counter() - t) * 1000
        new = [e for h in runtime.reg().all() for e in h.entries if e.seq not in was]
        now = {e.seq for h in runtime.reg().all() for e in h.entries}
        print("RESULT big", n, "objects", objs, "back", back, "of", end, "ms", round(ms, 1), "new entries", len(new),
              "bytes", sum(e.nbytes() if callable(e.nbytes) else e.nbytes for e in new), "lost", len(was - now), flush=True)
    os._exit(0)
else:
    import bpy, hindsight
    import tests.test_bl_keep_picture as T
    from hindsight.bl import runtime
    print("RESULT", hindsight.__file__, bpy.app.version_string, what, sys.argv[2])
    A = lambda: bpy.data.objects["A"]
    def pick():
        bpy.context.view_layer.objects.active = A()
        for o in bpy.data.objects: o.select_set(o == A())
    def mode(m): bpy.ops.object.mode_set(mode=m)
    def edit(): mode("EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide(); mode("OBJECT")
    def remesh(): A().data.remesh_voxel_size = .3; bpy.ops.object.voxel_remesh()
    def multires(): A().modifiers.new("M", "MULTIRES"); bpy.ops.object.multires_subdivide(modifier="M")
    def colour(): A().data.color_attributes.new("Col", "FLOAT_COLOR", "POINT").data[0].color = (1, 0, 0, 1); A().data.update()
    def shape(): A().shape_key_add(name="Basis"); k = A().shape_key_add(name="K"); k.data[0].co.z += 1; k.value = .5
    def swap(): m = A().data.copy(); m.vertices[0].co.z += 1; A().data = m
    def scene_gone(): s = bpy.data.scenes.new("X"); T.tick(); T.tick(); bpy.data.scenes.remove(s)
    def reopen(): f = os.path.abspath("ka6.blend"); bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f)
    def ten():
        for i in range(10): T.go(6); move()
    def move():
        A().location.x += .5; bpy.context.view_layer.update()
        for _ in range(3): T.tick()
    def back(): assert bpy.ops.hindsight.step_back(native_fallback=False) == {"FINISHED"}; T.tick()
    def forth(): assert bpy.ops.hindsight.step_forward(native_fallback=False) == {"FINISHED"}; T.tick()
    def stroke(): T.stroke(A(), None, None)
    def undo3(): T.go(info()["len"]); back(); back(); back(); stroke()
    def redo(): T.go(info()["len"]); back(); back(); back(); forth(); stroke()
    def dyntopo():
        from tests.test_bl_dyntopo import dyntopo as dt
        mode("SCULPT"); dt(A()); T.H.fake_stroke(A(), 78, n=40); runtime.commit(A(), label="Sculpt"); dt(A(), False); mode("OBJECT")
    def vpaint():
        A().data.color_attributes.new("Col", "BYTE_COLOR", "CORNER"); mode("VERTEX_PAINT")
        A().data.color_attributes["Col"].data[0].color = (1, 0, 0, 1); A().data.update(); runtime.commit(A(), label="Paint"); mode("OBJECT")
    obs, shown = T.scene(6)
    had, shown = T.ids(), dict(shown); pick()
    info = lambda: runtime.scrub_info(bpy.context)
    def keep(tag):
        for _ in range(3): T.tick()
        assert had <= T.ids(), (tag, "LOST", len(had - T.ids()))
        shown[info()["pos"]] = T.picture(); had.update(T.ids())
    try:
        locals()[sys.argv[2]](); keep("act"); move(); keep("move 1"); move(); keep("move 2")
        n, end = len(had), info()["len"]; wrong = []
        for p in [*sorted(shown, reverse=True), end, *sorted(shown)]:
            T.go(p); T.tick()
            if T.picture() != shown[p]: wrong.append(p)
        print("RESULT act", sys.argv[2], "places", end, "wrong", wrong, "steps", n, "made", len(T.ids() - had), "lost", len(had - T.ids()))
    except Exception as e:
        print("RESULT act", sys.argv[2], "ERROR", type(e).__name__, str(e)[:300])
    sys.stdout.flush(); os._exit(0)
