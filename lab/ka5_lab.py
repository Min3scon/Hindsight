# ka5_lab.py suite prev|norm I N   |  act NAME  |  fault 1..4  |  big BACK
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
    def reopen(): f = os.path.abspath("ka5.blend"); bpy.ops.wm.save_as_mainfile(filepath=f); bpy.ops.wm.open_mainfile(filepath=f)
    def ten():
        for i in range(10): T.go(6); move()
    def move():
        A().location.x += .5; bpy.context.view_layer.update()
        for _ in range(3): T.tick()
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
