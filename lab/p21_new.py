"""p20_new.py new | restore | make FILE | open FILE: plays 2, 5 and 3 of paths20, for either tree (PYTHONPATH's last)"""
import os, sys, tempfile, time
TREE = os.environ["P21_TREE"]
sys.path.insert(0, os.environ["HS_W"]); sys.path.insert(0, TREE); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, tests.harness as H, tests
import hindsight.bl, types      # STUB
OURS = os.path.exists(TREE + "/hindsight/bl/paths.py")
if not OURS: hindsight.bl.paths = sys.modules["hindsight.bl.paths"] = types.ModuleType("paths")
tests.__path__.append(os.environ["HS_W"] + "/tests")
from tests.test_bl_evening_rest import look
from tests.test_bl_open_path import files
from tests import t1_gate_lib as L
from hindsight.bl import datarec, multires, prefs, runtime
from hindsight.core import globaltl
from p20_lib import beyond
D, C = bpy.data, bpy.context
if not OURS: beyond = lambda b: ()
say = lambda *x: print("RESULT", *x, flush=True)
say("product", runtime.__file__, bpy.app.version_string)
ents = lambda: sorted((h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries)
length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
PATHS = ("images", "sounds", "movieclips", "volumes", "libraries")


def begin():
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O"); L.track_all(); datarec.finish_operation("start"); C.scene.hindsight.use_global = True


def act(g, undo=True):
    g(); C.view_layer.update()
    if undo: bpy.ops.ed.undo_push(message="act")
    datarec.finish_operation("act"); look()


def seen():
    """every file the scene names: kind, name of the file, is it there"""
    out = [(k, os.path.basename(d.filepath) or repr(d.filepath), os.path.exists(bpy.path.abspath(d.filepath))) for k in PATHS for d in getattr(D, k) if d.filepath and "hindsight_mr_" not in d.filepath]
    o = D.objects.get("O")
    return sorted(out + [(m.name, os.path.basename(m.filepath) or repr(m.filepath), os.path.exists(bpy.path.abspath(m.filepath))) for m in o.modifiers if m.type == "MESH_CACHE"])


def walk(what):
    was, n, bad, got = ents(), length(), 0, []
    for k in [*range(n, -1, -1), *range(n + 1)]:
        runtime.global_goto(C, k); look(); s = seen(); got.append(s); bad += sum(not x[2] for x in s)
    say(what, "places", 2 * n + 2, "files not there", bad, sorted({x[:2] for s in got for x in s if not x[2]}), "at the end", len(got[-1]), "steps same", ents() == was)


def new():
    from tests import test_bl_no_paths as X
    for where in ("tex", "../up"):
        begin(); t = os.path.realpath(tempfile.mkdtemp(prefix="new_", dir=os.path.dirname(os.path.abspath(__file__)))).replace("\\", "/")
        files(t)
        p = os.path.normpath(f"{t}/p/{where}/a.png").replace("\\", "/"); d = os.path.dirname(p); os.makedirs(d, exist_ok=True)
        for x in ("v.vdb", "m.mdd"): open(f"{d}/{x}", "wb").close()
        act(lambda: X.add("image", p)); act(lambda: X.add("sound", p)); act(lambda: X.add("clip", p)); act(lambda: X.add("library", p))
        def vol(): v = D.volumes.new("V"); v.filepath = d + "/v.vdb"; v.use_fake_user = True
        def cache(): D.objects["O"].modifiers.new("Cache", "MESH_CACHE").filepath = d + "/m.mdd"
        act(vol); act(cache)
        act(lambda: D.images.remove(D.images[0])); act(lambda: D.volumes.remove(D.volumes["V"]))
        def save(what, f, **k):
            was = ents(); bpy.ops.wm.save_as_mainfile(filepath=f, compress=False, **k); look()
            say(where, what, "beyond, utf16", *beyond(open(f, "rb").read()), "steps", len(was), "same", ents() == was)
        save("first save", t + "/p/f.blend"); walk(where + " after it")
        save("Save Copy", t + "/copy.blend", copy=True)
        if OURS: D.libraries.write(t + "/auto.blend", {i for i in multires.every() if not isinstance(i, (bpy.types.Library, bpy.types.WindowManager, bpy.types.Screen, bpy.types.WorkSpace)) and not i.library} if hasattr(multires, "every") else set())
        if OURS: say(where, "memory without a save's hooks (as the autosave):", *beyond(open(t + "/auto.blend", "rb").read()))
        os.makedirs(t + "/e1"); os.makedirs(t + "/e2")
        save("Save As, remap", t + "/e1/g.blend", relative_remap=True); walk(where + " remapped")
        bpy.ops.wm.open_mainfile(filepath=t + "/p/f.blend"); look(); walk(where + " f opened")
        save("Save As, no remap", t + "/e2/g.blend", relative_remap=False); walk(where + " not remapped")
        bpy.ops.wm.open_mainfile(filepath=t + "/e1/g.blend"); look(); walk(where + " e1 opened")


def restore():
    keep = lambda: sorted((type(x).__name__, x.name) for k in dir(D) if isinstance(c := getattr(D, k), bpy.types.bpy_prop_collection) for x in c)
    for what in ("same name, fake user", "same name, no user", "removed since", "appended copy, fake user"):
        begin(); ob = D.objects["O"]; m = D.materials.new("M"); m.use_nodes = True
        g = D.node_groups.new("Grp", "ShaderNodeTree"); g.use_fake_user = True
        m.node_tree.nodes.new("ShaderNodeGroup").node_tree = g; ob.data.materials.append(m)
        arr = multires.pack(multires.snapshot_bytes(ob.data))
        m.node_tree.nodes.remove(m.node_tree.nodes[-1])
        if what == "same name, no user": g.use_fake_user = False
        if what == "removed since": D.node_groups.remove(g)
        if what.startswith("appended"):
            D.libraries.write("own.blend", {g}); D.node_groups.remove(g)
            with D.libraries.load("own.blend") as (a, b): b.node_groups = a.node_groups
            D.node_groups[0].use_fake_user = True
        for x in range(2): D.materials.new(f"Mine{x}").use_fake_user = bool(x)
        was = keep(); multires.restore(ob, arr); now = keep()
        say("restore:", what, "| the person's gone", [x for x in was if x not in now], "| left over", [x for x in now if x not in was])


def make(f):
    begin()
    for i in range(300):
        def pic():
            im = D.images.new(f"P{i}", 4, 4); im.source = "FILE"; im.use_fake_user = True; im.filepath_raw = f"/none/p{i}.png"
        act(pic, False)
    bpy.ops.wm.save_as_mainfile(filepath=f); say("made", len(ents()))


def opening(f):
    H.fresh(); T = []
    for _ in range(5):
        a = time.perf_counter(); bpy.ops.wm.open_mainfile(filepath=f); T.append(round(time.perf_counter() - a, 3))
    look(); say("opening", os.path.basename(f), "median", sorted(T)[2], T, "steps", len(ents()))


{"new": new, "restore": restore, "make": make, "open": opening}[sys.argv[1]](*sys.argv[2:])
say("END"); sys.stdout.flush(); os._exit(0)
