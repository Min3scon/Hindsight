"""the not-tried list: e817_a.py TREE CASE... ; as a lab part without TREE it runs each case on both trees"""
import os, subprocess, sys, tempfile
E = os.environ; HERE = os.path.dirname(os.path.abspath(__file__))
if not os.path.isdir(sys.argv[1]):
    if sys.argv[1] == "fault": sys.exit(subprocess.call([sys.executable, HERE + "/l817.py", *sys.argv[1:]]))
    for c in sys.argv[1:]:
        for tree, eng in ((E["HS_W"], "HS_ENG"), (E["HS_BASE"], "HS_BASE_ENG")):
            r = subprocess.run([sys.executable, __file__, tree, c], env=dict(E, PYTHONPATH=tree + os.pathsep + E[eng], T817=E["HS_W"] + "/tests/test_bl_kinds_saved.py"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            ls = [l[:700] for l in r.stdout.splitlines() if "RESULT" in l]
            print(*(ls or ["RESULT " + os.path.basename(tree) + " " + c + " NOTHING exit " + str(r.returncode) + r.stdout[-500:]]), sep="\n", flush=True)
    sys.exit()
W, how = sys.argv[1:3]; sys.path.insert(0, W); sys.argv = sys.argv[:1]
import importlib.util, bpy, shutil, traceback
sp = importlib.util.spec_from_file_location("T817", E["T817"]); T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import persistence as ps, runtime, datarec
D, C, O = bpy.data, bpy.context, bpy.ops; F = tempfile.mkdtemp(); V = bpy.app.version_string[:3]
tag = "line" if os.path.basename(W) == "base" or "evening" in W else "ours"
p = lambda n: os.path.join(F, n + ".blend")
def step(n): T.tick(); T.L.tick_like(n); T.tick()
def seen(): return sorted((s.name, o.name, o.type, o.data.name if o.data else None, len(o.pose.bones) if o.pose else 0, tuple(round(x, 2) for x in o.location)) for s in D.scenes for o in s.objects)
def say(ok, *a): print("RESULT", V, tag, how, ok, *a, flush=True)
def out(was, n0, *a): say("SAME" if seen() == was else "DIFFERS", "steps", n0, T.length(), *a, "now", [x for x in seen() if x not in was], "missing", [x for x in was if x not in seen()])
def opened(f): O.wm.open_mainfile(filepath=f); T.tick(); T.tick()
def arm(): O.object.armature_add(location=(1, 2, 3)); step("Arm")
try:
    if how in ("linked", "override"):
        O.wm.read_homefile(use_empty=True); O.object.armature_add(); C.object.name = "LArm"; C.object.data.name = "LData"; O.wm.save_as_mainfile(filepath=p("lib"))
    T.begin("empty"); low = T.length(); base = low
    if how == "linked":
        with D.libraries.load(p("lib"), link=True) as (a, b): b.armatures = ["LData"]
        C.scene.collection.objects.link(D.objects.new("Uses", b.armatures[0])); step("Link")
    elif how == "override":
        with D.libraries.load(p("lib"), link=True) as (a, b): b.objects = ["LArm"]
        C.scene.collection.objects.link(b.objects[0]); b.objects[0].override_create(remap_local_usages=True); step("Over")
    elif how in ("beta2_one", "beta2_two", "beta2_embed"): pass
    elif how == "everything2":
        s1 = C.scene; arm(); n1 = T.length(); C.window.scene = D.scenes.new("Two"); runtime.set_global(C, True); T.tick(); step("Scene"); low2 = T.length(); arm(); n2 = T.length()
    else: arm()
    if how.startswith("beta2"):
        src = {"beta2_one": "beta2/one_scene.blend", "beta2_two": "beta2/two_scenes.blend"}.get(how)
        fx = W + "/tests/fixtures/"; src = fx + src if src else [os.path.join(r, f) for r, _d, fs in os.walk(fx + "beta2/embed") for f in fs if f.endswith(".blend")][0]
        shutil.copy(src, p("b2")); opened(p("b2")); was, top = seen(), T.length()
        T.go(0); O.wm.save_as_mainfile(filepath=p("b3")); u = {k: len(getattr(D, k)) for k in ("armatures", "curves", "lights")}
        opened(p("b3")); O.wm.save_as_mainfile(filepath=p("b3")); opened(p("b3")); T.go(top); out(was, top, u)
    elif how == "everything2":
        was = seen(); T.go(low2); C.window.scene = D.scenes["Scene"]; T.tick(); T.go(low); mid = len(D.objects); O.wm.save_as_mainfile(filepath=p("x")); opened(p("x"))
        C.window.scene = D.scenes["Scene"]; T.tick(); T.go(T.length()); C.window.scene = D.scenes["Two"]; T.tick(); T.go(n2); out(was, n2, "objects at the start", mid)
    else:
        was, top = seen(), T.length()
        if how == "pending":
            T.go(low); D.objects["Before"].location.x = 7; T.runtime.goto(C, top); T.tick(); T.L.tick_like("P"); T.tick()
            n = T.length(); x = D.objects["Before"].location.x; T.go(low); say("INFO", "steps", top, n, "x", x, "x at low", D.objects["Before"].location.x, "objects", len(was), len(D.objects)); os._exit(0)
        T.go(low); f = p("x"); note = ""
        if how == "render":
            done = []
            def rp(*a):
                if not done: done.append(1); O.wm.save_as_mainfile(filepath=f)
            bpy.app.handlers.render_pre.append(rp); C.scene.render.resolution_x = C.scene.render.resolution_y = 16
            C.scene.render.engine = "CYCLES"; C.scene.cycles.samples = 1; O.object.camera_add(); C.scene.camera = C.object
            try: O.render.render()
            except Exception as e: note = repr(e)[:90]
            bpy.app.handlers.render_pre.remove(rp); note += " saved " + str(bool(done) and os.path.exists(f))
        elif how == "autosave":             # Blender calls no save handlers for one
            h = bpy.app.handlers; keep = [(x, list(x)) for x in (h.save_pre, h.save_post)]; [x.clear() for x, _ in keep]
            O.wm.save_as_mainfile(filepath=f, copy=True); [x.extend(y) for x, y in keep]
        elif how == "over":
            O.wm.save_as_mainfile(filepath=p("other")); T.go(top); O.wm.save_as_mainfile(filepath=f); T.go(low); O.wm.save_as_mainfile(filepath=p("other")); f = p("other")
        elif how == "copy":
            O.wm.save_as_mainfile(filepath=p("first")); O.wm.save_as_mainfile(filepath=f, copy=True); T.go(top); note = "session " + str(seen() == was); T.go(low)
        elif how in ("renamed", "deleted"):
            O.wm.save_as_mainfile(filepath=f); t = D.texts[ps.TEXT_NAME]
            if how == "renamed": t.name = "mine"
            else: D.texts.remove(t)
            O.wm.save_as_mainfile(filepath=f); note = str([(t.name, sorted(t.keys())) for t in D.texts])
        elif how == "purgeundo":
            O.ed.undo_push(message="a"); O.outliner.orphans_purge(do_recursive=True); O.ed.undo_push(message="purge"); O.ed.undo(); T.tick(); note = "arms " + str(len(D.armatures)); O.wm.save_as_mainfile(filepath=f)
        elif how == "linkfrom":
            O.wm.save_as_mainfile(filepath=f); O.wm.read_homefile(use_empty=True)
            with D.libraries.load(f, link=True) as (a, b): b.objects = a.objects; b.texts = a.texts
            [C.scene.collection.objects.link(o) for o in b.objects]; T.tick(); O.wm.save_as_mainfile(filepath=p("user")); opened(p("user"))
            say("INFO", "objects", sorted(o.name for o in D.objects), "arms", len(D.armatures), "texts", [(t.name, bool(t.library), sorted(t.keys())) for t in D.texts], "steps", T.length()); os._exit(0)
        else: O.wm.save_as_mainfile(filepath=f)
        opened(f); n = T.length(); T.go(top); out(was, top, "opened", n, note)
except Exception as e: say("ERROR", repr(e)[:250], traceback.extract_tb(e.__traceback__)[-1].lineno)
os._exit(0)
