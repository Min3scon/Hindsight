"""sign-924, 877d233c: attack 1 (odd paths x kinds), attack 2 (linked library, moved folder), crafted values (audit). Both trees, rows compared."""
import os, sys, subprocess
if "GO" not in os.environ:
    rows = {}
    for tree in ("new", "base"):
        w, e = (os.environ["HS_W"], os.environ["HS_ENG"]) if tree == "new" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
        env = dict(os.environ, GO=tree, PYTHONPATH=w + os.pathsep + e, W=w, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, os.path.abspath(__file__)], env=env, cwd=w, capture_output=True, text=True, encoding="utf-8", errors="replace")
        rows[tree] = dict(l[4:].split(" => ", 1) for l in r.stdout.splitlines() if l.startswith("ROW ") and " => " in l)
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith(("RESULT", "Traceback", "AssertionError")):
                print("SUM", tree, l[:700], flush=True)
        print("SUM", tree, "exit", r.returncode, "rows", len(rows[tree]), flush=True)
        with open(os.path.join(os.environ["HS_OUT"], "all_" + tree + ".txt"), "w", encoding="utf-8") as f:
            f.write(r.stdout + r.stderr)
    n, b = rows["new"], rows["base"]
    for k in n.keys() | b.keys():
        pass
    same = [k for k in n if n[k] == b.get(k)]
    print("SUM same", len(same), "of", len(n), "same with a made or cut step:", sorted(k for k in same if "made" in n[k])[:60], flush=True)
    for k in sorted(n.keys() | b.keys()):
        if n.get(k) != b.get(k):
            print("DIFF", k, "| new", n.get(k), "| base", b.get(k), flush=True)
    sys.stdout.flush()
    os._exit(0)
sys.path.insert(0, os.environ["W"])
import shutil, tempfile, traceback
import tests.harness as H
import bpy
import hindsight
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters import core
print("RESULT", hindsight.__file__, bpy.app.version_string, sys.platform)
END, LIN = 10 ** 6, os.sep == "/"
F = ""


def tick():
    for _ in range(2):
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick(flush=True)


def steps():
    return {(h.uid, str(e.meta.get("seq")), str(e.meta.get("label"))) for h in runtime.reg().histories.values() for e in h.entries}


def cursors():
    return sorted((h.uid, h.cursor) for h in runtime.reg().histories.values())


def slider(at):
    runtime.global_goto(bpy.context, at)
    tick()


def load(f, change=None):
    @bpy.app.handlers.persistent
    def first(*_a):
        change()
    if change:
        bpy.app.handlers.load_post.insert(0, first)
    bpy.ops.wm.open_mainfile(filepath=f)
    if change:
        bpy.app.handlers.load_post.remove(first)
    tick()


def fresh():
    global F
    F = os.path.join(tempfile.mkdtemp(), "ä b", "s.blend")
    os.makedirs(os.path.dirname(F))
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.context.scene.hindsight.use_global = True
    bpy.ops.wm.save_as_mainfile(filepath=F)
    load(F)


def cube():
    bpy.ops.mesh.primitive_cube_add()
    return bpy.context.object


def cache(name="m"):
    cube().modifiers.new(name, "MESH_CACHE")


def image(used):
    im = bpy.data.images.new("I", 4, 4)
    im.source, im.use_fake_user = "FILE", True
    if used:
        m = bpy.data.materials.new("M")
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeTexImage").image = im
        cube().data.materials.append(m)


def ies():
    m = bpy.data.materials.new("M")
    m.use_nodes = True
    n = m.node_tree.nodes.new("ShaderNodeTexIES")
    n.name, n.mode = "ies", "EXTERNAL"
    cube().data.materials.append(m)


def particles():
    o = cube()
    o.modifiers.new("p", "PARTICLE_SYSTEM")
    o.particle_systems[0].point_cache.use_external = True


mod = lambda: bpy.data.objects["Cube"].modifiers[0]
KINDS = {
    "render": (lambda: None, lambda: bpy.context.scene.render, "filepath"),
    "cache": (cache, mod, "filepath"),
    "cache called custom": (lambda: cache("custom"), mod, "filepath"),
    "cache called filepath": (lambda: cache("filepath"), mod, "filepath"),
    "cache called render": (lambda: cache("render"), mod, "filepath"),
    "image used": (lambda: image(True), lambda: bpy.data.images["I"], "filepath"),
    "image unused": (lambda: image(False), lambda: bpy.data.images["I"], "filepath"),
    "ies node": (ies, lambda: bpy.data.materials["M"].node_tree.nodes["ies"], "filepath"),
    "text": (lambda: bpy.data.texts.new("T"), lambda: bpy.data.texts["T"], "filepath"),
    "volume": (lambda: bpy.context.collection.objects.link(bpy.data.objects.new("V", bpy.data.volumes.new("V"))), lambda: bpy.data.volumes["V"], "filepath"),
    "particle cache": (particles, lambda: bpy.data.objects["Cube"].particle_systems[0].point_cache, "filepath"),
}
WIN = {"mixed": "//sub\\a/b\\c.png", "network": "\\\\server\\share dir\\Jörg ß\\a.png",
       "on purpose": "/tmp/a\\b c.png", "up": "//..\\tex\\ü.png", "many": "/tmp\\\\a\\/b.png"}
LINUX = {"mixed": "//sub/a\\b/c.png", "network": "\\\\server/share dir/Jörg ß/a.png",
         "on purpose": "/tmp/a/b c.png", "up": "//../tex/ü.png", "many": "/tmp//a/\\b.png"}


def diff(was):
    now = steps()
    m, g = sorted(x[2] for x in now - was), sorted(x[2] for x in was - now)
    return ("made " + repr(m) if m else "") + ("cut made " + repr(g) if g else "") or "ok"


def row(name, f):
    try:
        out = f()
    except Exception as e:
        out = "ERROR " + type(e).__name__ + " " + str(e)[:160] + " line " + str(traceback.extract_tb(e.__traceback__)[-1].lineno)
    print("ROW", ascii(name), "=>", ascii(out), flush=True)


def one(kind, path, at):
    make, get, prop = KINDS[kind]
    fresh()
    make()
    tick()
    setattr(get(), prop, path)
    for o in bpy.data.objects:
        o.update_tag()
    tick()
    typed = getattr(get(), prop)
    bpy.context.scene.frame_end = 77
    tick()
    out, was = [], steps()
    slider(0), slider(END)
    out.append("typed kept" if getattr(get(), prop) == typed else "TYPED CHANGED " + getattr(get(), prop))
    out.append("same session " + diff(was))
    was = steps()
    slider(at)
    bpy.ops.wm.save_as_mainfile(filepath=F)
    place = cursors()
    load(F)
    out += ["opened " + diff(was), "place " + ("kept" if cursors() == place else "MOVED")]
    was = steps()
    for to in (0, 1, END):
        slider(to)
        for o in bpy.data.objects:
            o.update_tag()
        tick()
    out += ["slider " + diff(was), "path " + ("as typed" if getattr(get(), prop) == typed else getattr(get(), prop))]
    was = steps()
    other = os.path.join(os.path.dirname(os.path.dirname(F)), "else", "deep", "s2.blend")        # Save As into another folder
    os.makedirs(os.path.dirname(other), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=other, relative_remap=True)
    load(other)
    out.append("save as " + diff(was))
    was = steps()
    slider(0), slider(END)
    out.append("slider there " + diff(was))
    return "; ".join(out)


def both(at):
    """Turned slashes on one modifier, a real change on another and a value beside the path, all without Hindsight: one step, it stays."""
    fresh()
    p = (WIN if LIN else LINUX)["on purpose"]
    o = cube()
    for n in ("a", "b"):
        o.modifiers.new(n, "MESH_CACHE").filepath = p
    bpy.context.scene.render.filepath = p
    tick()
    bpy.context.scene.frame_end = 77
    tick()
    slider(at)
    bpy.ops.wm.save_as_mainfile(filepath=F)
    was = steps()

    def change():
        bpy.data.objects["Cube"].modifiers["b"].filepath = "/other/x.mdd"
        bpy.data.objects["Cube"].modifiers["a"].frame_start = 9
        bpy.context.scene.render.resolution_x = 321
    load(F, change)
    out = [diff(was)]
    was = steps()
    for to in (0, 1, END):
        slider(to)
    m = bpy.data.objects["Cube"].modifiers
    return "; ".join(out + ["slider " + diff(was), m["b"].filepath, str(m["a"].frame_start), str(bpy.context.scene.render.resolution_x)])


def library(at, how):
    """A material from a library in another folder. how: the folder stays, is moved, or the path has the other slashes."""
    H.fresh()
    d = os.path.join(tempfile.mkdtemp(), "one")
    os.makedirs(os.path.join(d, "lib dir"))
    lib, f = os.path.join(d, "lib dir", "l.blend"), os.path.join(d, "s.blend")
    bpy.data.libraries.write(lib, {bpy.data.materials.new("LM")}, fake_user=True)
    fresh()
    bpy.ops.wm.save_as_mainfile(filepath=f)
    o = cube()
    tick()
    with bpy.data.libraries.load(lib, link=True, relative=True) as (_a, b):
        b.materials = ["LM"]
    o.data.materials.append(bpy.data.materials["LM"])
    tick()
    bpy.context.scene.frame_end = 77
    tick()
    slider(at)
    if how == "slashes" and bpy.data.libraries:
        x = bpy.data.libraries[0]
        x.filepath = x.filepath.replace("/", "\\") if LIN else x.filepath.replace("\\", "/")
    was, place = steps(), cursors()
    bpy.ops.wm.save_as_mainfile(filepath=f)
    if how == "moved":
        H.fresh()
        shutil.move(d, d + " two")
        f = os.path.join(d + " two", "s.blend")
    load(f)
    out = ["opened " + diff(was), "place " + ("kept" if cursors() == place else "MOVED")]
    was = steps()
    for to in (0, END):
        slider(to)
        o = bpy.data.objects.get("Cube")
        out.append(f"at {'start' if not to else 'end'}: " + (repr([m and (m.name, bool(m.library)) for m in o.data.materials]) if o else "no cube"))
    return "; ".join(out + ["slider " + diff(was)])


P = WIN if LIN else LINUX
if not LIN:
    P = {**P, "drive": tempfile.gettempdir().replace(os.sep, "/") + "/Büro groß/a b.png"}
for kind in KINDS:
    for name, path in P.items():
        for at in ((1, END) if kind in ("render", "cache", "image used") else (END,)):
            row(f"{kind}, {name}, saved at {'end' if at == END else at}", lambda: one(kind, path, at))
for at in (1, END):
    row(f"both, saved at {at}", lambda: both(at))
    for how in ("stays", "moved", "slashes"):
        row(f"library {how}, saved at {at}", lambda: library(at, how))

if os.environ["GO"] == "new":
    # crafted values: does turned() open anything, end, and what does it raise that _diff on b825fb8b's way doesn't?
    seen, on = [], [False]
    sys.addaudithook(lambda ev, a: seen.append((ev, repr(a)[:80])) if on[0] and ev.startswith(("open", "os.", "socket.", "subprocess.", "shutil.", "exec", "import", "ctypes")) else None)
    deep = cur = {}
    for _ in range(100000):
        cur["filepath"] = {}
        cur = cur["filepath"]
    real = datarec.capture(bpy.context.scene)
    odd = {"network": "\\\\evil\\share\\x.png", "device": "/dev/zero", "up": "..\\..\\etc/passwd", "nul": "a\0b\\c", "surrogate": "\udcff\\x", "long": "\\" * 30_000_000}
    for n, v in odd.items():
        on[0] = True
        a, b = runtime.turned({("x", "filepath"): v}, {("x", "filepath"): v.replace("\\", "/")}), runtime.turned({"filepath": [v, (v,)]}, {"filepath": [v, (1,)]})
        on[0] = False
        print("RESULT crafted", n, "taken" if a[("x", "filepath")] != v else "kept as it was", b["filepath"][1] == (v,), "opened", seen)
    for n, was, now in (("deep against a real value", {k: deep for k in real}, real), ("empty key", {(): 1}, {(): 1}), ("empty key against a real value", {(): 1}, real),
                        ("render without threads", {("scene", "render"): {"threads_mode": "AUTO"}}, {("scene", "render"): {"threads_mode": "AUTO"}}),
                        ("render as text", {k: "x" for k in real}, real), ("lists for dicts", {k: [1] for k in real}, real)):
        for f in (runtime.turned, datarec._diff):
            try:
                on[0] = True
                f(was, now)
                r = "ends"
            except BaseException as e:
                r = type(e).__name__ + " " + str(e)[:60]
            on[0] = False
            print("RESULT crafted", n, f.__name__, r, "opened", seen)
    other = sorted({(t.bl_rna.identifier, p.identifier) for t in bpy.types.bpy_struct.__subclasses__() + bpy.types.ID.__subclasses__() for t in [t, *t.__subclasses__()]
                    for p in t.bl_rna.properties if p.type == "STRING" and p.identifier in core.PATHS and not p.is_readonly and p.subtype not in ("FILE_PATH", "DIR_PATH")})
    print("RESULT names", sorted(core.PATHS), "same name but not marked as a path:", other[:25])
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
