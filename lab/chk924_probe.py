"""#924: paths (every kind) and text in the other system's spelling, opened by the real Blender of this one."""
import os, struct, tempfile, wave
import tests.harness as H
import bpy, hindsight
from hindsight.bl import datarec, prefs, runtime as rt
print("RESULT", bpy.app.version_string, hindsight.__file__)
WIN = os.sep == "\\"
O, S = ("/", "\\") if WIN else ("\\", "/")
D = tempfile.mkdtemp()
F = os.path.join(D, "f.blend")
def tick():
    bpy.context.view_layer.update(); rt._tick_once(); datarec.tick(flush=True)
def state(): return {h.uid: (h.cursor, [(e.meta.get("seq"), e.meta.get("label")) for e in h.entries]) for h in rt.reg().histories.values()}
def steps(s): return sorted((u, x) for u, (_c, n) in s.items() for x in n)
def fresh():
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.save_as_mainfile(filepath=F); bpy.ops.wm.open_mainfile(filepath=F); tick()
def reopen(change=None):
    bpy.ops.wm.save_as_mainfile(filepath=F)
    if change:
        fn = bpy.app.handlers.persistent(lambda *_a: change())
        bpy.app.handlers.load_post.insert(0, fn)
    try: bpy.ops.wm.open_mainfile(filepath=F)
    finally:
        if change: bpy.app.handlers.load_post.remove(fn)
    tick(); tick()
W = os.path.join(D, "s.wav")
with wave.open(W, "wb") as w: w.setparams((1, 2, 8000, 0, "NONE", "")); w.writeframes(struct.pack("<h", 0) * 800)
def image(): i = bpy.data.images.new("im", 4, 4); i.source = "FILE"; return i
def cube(): bpy.ops.mesh.primitive_cube_add(); return bpy.context.object
def fluid():
    m = cube().modifiers.new("f", "FLUID"); m.fluid_type = "DOMAIN"; return m.domain_settings
def parts():
    o = cube(); o.modifiers.new("p", "PARTICLE_SYSTEM"); return o.particle_systems[0].point_cache
KINDS = {"render": (lambda: bpy.context.scene.render, "filepath"), "image": (image, "filepath"),
    "sound": (lambda: bpy.data.sounds.load(W), "filepath"), "volume": (lambda: bpy.data.volumes.new("v"), "filepath"),
    "mesh_cache": (lambda: cube().modifiers.new("m", "MESH_CACHE"), "filepath"), "ocean": (lambda: cube().modifiers.new("o", "OCEAN"), "filepath"),
    "fluid": (fluid, "cache_directory"), "point_cache": (parts, "filepath")}
PATHS = {"abs": "/tmp/", "rel": "//tex/a.png", "unc": "//server/share/a.png", "space": "/my dir/a b.png"}
PATHS = {k: v.replace("/", O) if k != "rel" else "//" + v[2:].replace("/", O) for k, v in PATHS.items()}
if WIN: PATHS["unc"] = "\\\\server/share/a.png"        # a UNC path as Linux leaves it
for kind, (make, attr) in KINDS.items():
    for name, p in PATHS.items():
        try:
            fresh(); d = make(); setattr(d, attr, p); path = repr(d); tick()
            bpy.context.scene.frame_end = 77; tick()
            n = len(steps(state())); at = getattr(eval(path), attr)
            rt.global_goto(bpy.context, 1); tick()
            res = []
            for back in (True, False):
                if not back: rt.global_goto(bpy.context, 10 ** 6); tick()
                was = state(); reopen(); now = state()
                gone, more = [x for x in steps(was) if x not in steps(now)], [x for x in steps(now) if x not in steps(was)]
                res.append("ok" if was == now else f"WRONG gone {len(gone)} made {[x[1][1] for x in more]} slider {'moved' if {u: c for u, (c, _n) in was.items()} != {u: c for u, (c, _n) in now.items()} else 'stays'}")
            s = steps(state()); rt.global_goto(bpy.context, 0); tick(); rt.global_goto(bpy.context, 10 ** 6); tick()
            left = getattr(eval(path), attr)
            print("RESULT path", kind, name, ascii(at), "->", ascii(left), "| back:", res[0], "| end:", res[1], "| slider", "ok" if steps(state()) == s else "WRONG", "steps", n)
        except Exception as e: print("RESULT path", kind, name, "ERROR", type(e).__name__, str(e)[:150])
def prop(): o = cube(); o["note"] = "x"; return o
def put(d, v): d["note"] = v
def text(): bpy.ops.object.text_add(); return bpy.context.object.data
def driver():
    o = cube(); f = o.driver_add("location", 0); return f.driver
def node():
    m = bpy.data.materials.new("m"); m.use_nodes = True; cube().data.materials.append(m); return m.node_tree.nodes[0]
def attr(a): return lambda d, v: setattr(d, a, v)
TEXT = {"custom property": (prop, put, "a{}b", lambda: bpy.context.object), "text body": (text, attr("body"), "a{}b", lambda: bpy.context.object.data),
    "object name": (cube, attr("name"), "a{}b", lambda: bpy.context.object), "driver": (driver, attr("expression"), "len('a{}b')", lambda: bpy.context.object.animation_data.drivers[0].driver),
    "node label": (node, attr("label"), "a{}b", lambda: bpy.context.object.active_material.node_tree.nodes[0]),
    "marker": (lambda: bpy.context.scene.timeline_markers.new("k", frame=3), attr("name"), "a{}b", lambda: bpy.context.scene.timeline_markers[0]),
    "scene property": (lambda: bpy.context.scene, put, "a{}b", lambda: bpy.context.scene), "render path": (lambda: bpy.context.scene.render, attr("filepath"), "x{}b", lambda: bpy.context.scene.render)}
for name, (make, put_, v, find) in TEXT.items():
    try:
        fresh(); put_(make(), v.format(O)); tick(); tick()
        a = steps(state()); reopen(lambda: put_(find(), v.format(S))); b = steps(state())
        off = [x[1][1] for x in b if x not in a]
        fresh(); put_(make(), v.format(O)); tick(); tick()
        a = steps(state()); put_(find(), v.format(S)); tick(); tick(); on = [x[1][1] for x in steps(state()) if x not in a]
        print("RESULT text", name, "| changed while off:", off or "NO STEP", "| while on:", on or "NO STEP")
    except Exception as e: print("RESULT text", name, "ERROR", type(e).__name__, str(e)[:150])

SUB = {}
for t in dir(bpy.types):
    for q in getattr(getattr(bpy.types, t), "bl_rna", bpy.types.Object.bl_rna).properties:
        if getattr(q, "subtype", "") in ("FILE_PATH", "DIR_PATH"): SUB.setdefault(q.identifier, []).append(t)
print("RESULT text subtypes", {k: v[:3] for k, v in SUB.items() if not k.startswith("filepath") and "_OT_" not in v[0]})
print("RESULT end", flush=True)
H.finish()
