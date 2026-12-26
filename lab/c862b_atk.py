"""h862_atk.py TREE(W|BASE) SCENARIO...  ; without a scenario: starts itself once per scenario and tree, compares"""
import os, sys, subprocess, time, pickle, signal
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("HS_OUT", HERE)
ALL = ['person', 'person2', 'conv', 'joinsep', 'ref', 'lib', 'emptyf', 'curves', 'fake', 'annot', 's5000', 'own_person', 'save_person', 'save_person2', 'save_conv', 'save_joinsep', 'save_ref', 'save_lib', 'save_emptyf', 'save_curves', 'save_fake', 'undoP', 'killP', 'oldP', 'oldC', 'undo', 'kill', 'delete', 'linked', 'save_shared', 'save_dup', 'own_attrs', 'after']
if len(sys.argv) < 3:
    from concurrent.futures import ThreadPoolExecutor
    def one(a):
        t, s = a
        try:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), t, s], capture_output=True, text=True, timeout=900)
            ls = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
            ok = any("ENDED" in l for l in ls)
            if not ok:
                ls.append(f"RESULT {t} {s} NOT ENDED code {p.returncode} " + (p.stderr.strip().splitlines() or ["?"])[-1][-200:])
            return a, ls
        except subprocess.TimeoutExpired:
            return a, [f"RESULT {t} {s} HANGS"]
    want = sys.argv[1].split(",") if len(sys.argv) > 1 else ALL
    with ThreadPoolExecutor(3) as ex:
        for a, ls in ex.map(one, [(t, s) for s in want for t in ("W", "BASE")]):
            print("\n".join(ls), flush=True)
    sys.exit()

TREE, NAME = sys.argv[1], sys.argv[2]
root, eng = os.environ["HS_" + TREE], os.environ["HS_ENG" if TREE == "W" else "HS_BASE_ENG"]
sys.path[:0] = [root, eng]
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
import hindsight
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime, scrubber
C, D = bpy.context, bpy.data
OLD = bpy.app.version < (4, 3)
T = f"RESULT {bpy.app.version_string[:3]} {TREE} {NAME}"
print(T, "FROM", os.path.dirname(hindsight.__file__), flush=True)

def rnd(v):
    if isinstance(v, float): return round(v, 4)
    if isinstance(v, (int, str, bool)) or v is None: return v
    if isinstance(v, bpy.types.ID): return v.name
    if isinstance(v, set): return tuple(sorted(v))
    try: return tuple(rnd(x) for x in v)
    except TypeError: return type(v).__name__
def dump(s, skip=()):
    o = {}
    for p in s.bl_rna.properties:
        i = p.identifier
        if i in ("rna_type", "select", "is_expanded", "show_expanded", "active_frame", "session_uid", "is_active", "persistent_uid", "execution_time") or i in skip: continue
        if p.type == "COLLECTION": continue
        if p.is_readonly and p.type != "POINTER": continue
        try: v = getattr(s, i)
        except Exception: continue
        if p.type == "POINTER":
            v = getattr(v, "name", None) if v is not None else None
        o[i] = rnd(v)
    return o
KEY = {"FLOAT_VECTOR": ("vector", 3), "FLOAT2": ("vector", 2), "FLOAT_COLOR": ("color", 4), "BYTE_COLOR": ("color", 4),
       "INT32_2D": ("value", 2), "INT16_2D": ("value", 2), "QUATERNION": ("value", 4), "FLOAT4X4": ("value", 16)}
def bulk(a, k, w, fl=True):
    b = [0.0 if fl else 0] * (len(a) * w)
    if b: a.foreach_get(k, b)
    return tuple(round(x, 4) for x in b) if fl else tuple(b)
def look():
    out, datas = {}, []
    for ob in sorted((o for o in C.scene.objects if o.type in ("GPENCIL", "GREASEPENCIL")), key=lambda o: o.name):
        n, d = ob.name, ob.data
        if d not in datas: datas.append(d)
        out[n, "data"] = datas.index(d)
        out[n, "loc"] = rnd(ob.location)
        out[n, "mats"] = tuple((m and m.name, m and m.grease_pencil and rnd(m.grease_pencil.color)) for m in d.materials)
        for i, m in enumerate([*ob.modifiers, *getattr(ob, "grease_pencil_modifiers", ())]): out[n, "mod", i] = dump(m)
        for i, m in enumerate(ob.shader_effects): out[n, "fx", i] = dump(m)
        out[n, "layers"] = tuple(l.info if OLD else l.name for l in d.layers)
        out[n, "groups"] = tuple((g.name, g.parent_group and g.parent_group.name) for g in getattr(d, "layer_groups", ()))
        for l in d.layers:
            ln = l.info if OLD else l.name
            for k, v in dump(l).items(): out[n, "L", ln, k] = v
            out[n, "L", ln, "masks"] = tuple((m.name, m.hide if hasattr(m, "hide") else m.invert) for m in l.mask_layers)
            out[n, "L", ln, "frames"] = tuple(sorted(f.frame_number for f in l.frames))
            for f in l.frames:
                k = (n, "F", ln, f.frame_number)
                out[k + ("kt",)] = f.keyframe_type
                if OLD:
                    out[k + ("sizes",)] = tuple(len(s.points) for s in f.strokes)
                    for i, s in enumerate(f.strokes):
                        out[k + (i, "st")] = dump(s, ("select_index",))
                        for a, w in (("co", 3), ("pressure", 1), ("strength", 1), ("vertex_color", 4), ("uv_rotation", 1), ("uv_factor", 1), ("time", 1)):
                            out[k + (i, a)] = bulk(s.points, a, w)
                else:
                    dr = f.drawing
                    out[k + ("sizes",)] = tuple(len(s.points) for s in dr.strokes) if len(dr.strokes) < 500 else len(dr.strokes)
                    for a in dr.attributes:
                        if a.name.startswith(".") or a.data_type == "STRING": continue
                        kk, w = KEY.get(a.data_type, ("value", 1))
                        out[k + (a.name, a.domain, a.data_type)] = bulk(a.data, kk, w, "FLOAT" in a.data_type or a.data_type in ("QUATERNION", "BYTE_COLOR"))
    out["mesh"] = tuple((o.name, len(o.data.vertices), round(sum(sum(map(abs, v.co)) for v in o.data.vertices), 2)) for o in sorted(C.scene.objects, key=lambda o: o.name) if o.type == "MESH")
    out["curves"] = tuple((o.name, o.type, tuple((q.type, tuple(rnd(p.co) for p in (q.bezier_points if q.type == "BEZIER" else q.points))) for q in o.data.splines)) for o in sorted(C.scene.objects, key=lambda o: o.name) if o.type in ("CURVE", "SURFACE"))
    out["fakes"] = tuple(sorted((g.name, g.use_fake_user) for c in ("grease_pencils", "grease_pencils_v3") for g in getattr(D, c, ()) if g.use_fake_user or g.name.startswith("Fake")))
    out["libs"] = tuple(sorted(o.name for o in C.scene.objects if o.library or (o.data and o.data.library)))
    out["cubes"] = tuple(sorted(o.name for o in C.scene.objects if o.type == "MESH"))
    return out
def diff(a, b):
    ks = [k for k in {**a, **b} if a.get(k, "MISSING") != b.get(k, "MISSING")]
    if not ks: return None
    f = lambda v: str({x: v[x] for x in list(v)[:0]} if isinstance(v, dict) else v)[:40]
    s = []
    for k in ks[:3]:
        x, y = a.get(k, "MISSING"), b.get(k, "MISSING")
        if isinstance(x, dict) and isinstance(y, dict): x, y = [{q: v.get(q) for q in x if x.get(q) != y.get(q)} for v in (x, y)]
        s.append(f"{k}: {str(x)[:45]} -> {str(y)[:45]}")
    return f"{len(ks)} keys; " + "; ".join(s)

def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def settle():
    datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
glen = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
CLOCK = [0.0]
def bar(path):
    d = scrubber._Drag(None, runtime.scrub_info(C))
    old = scrubber.pos_from_x, scrubber._clock, datarec._operation_running
    def beat():
        CLOCK[0] += 0.05; C.view_layer.update(); runtime._tick_once(); datarec.tick()
    scrubber.pos_from_x, scrubber._clock = lambda x, lay, n: max(0, min(x, n)), lambda: CLOCK[0]
    datarec._operation_running = lambda own=False: True
    try:
        d.begin(C, path[0]); beat()
        for x in path[1:]: d.move(C, x); beat()
        d.end(C, False); beat()
    finally:
        scrubber.pos_from_x, scrubber._clock, datarec._operation_running = old
    beat()

OWN = "own_" in NAME; SAVE = NAME.startswith("save_"); KIND = NAME.split("_")[-1]
SEEN, LABELS, NOTES = {}, [], []
OB = lambda n="GP": D.objects[n]
def length():
    if not OWN: return glen()
    h = runtime.history_of(OB()); return len(h.entries) if h else 0
def which():
    if OWN:
        h = runtime.history_of(OB()); es = list(h.entries)
    else:
        hs = runtime.reg().histories; es = [hs[u].entries[i] for g in runtime._groups(runtime._visible_uids()) for _q, u, i in [x[:3] for x in g]]
    return tuple((str(e.meta.get("label")), str(e.meta.get("t", e.meta.get("time"))), str(getattr(e, "id", getattr(e, "uid", "")))) for e in es)
def step(label, run):
    b = length()
    try: run()
    except Exception as e: NOTES.append(f"{label} raised {type(e).__name__} {str(e)[:120]}"); return
    for ob in C.scene.objects: ob.update_tag(); ob.data and ob.data.update_tag()
    tick(); L.tick_like(label); tick()
    n = length(); LABELS.append((label, n - b)); SEEN[n] = look()
    if n == b: NOTES.append(f"NO STEP for {label}")

# ---- drawing
def layer(d, n): return d.layers.new(n)
def lname(l): return l.info if OLD else l.name
def fr(l, n): return next((f for f in l.frames if f.frame_number == n), None) or l.frames.new(n)
def strokes(f, sizes, seed=0):
    if OLD:
        for z in sizes:
            s = f.strokes.new(); s.points.add(z); s.line_width = 20 + seed
            s.points.foreach_set("co", [((i * 7 + seed) % 97) / 9 for i in range(z * 3)])
            s.points.foreach_set("pressure", [0.5 + (i % 5) / 10 for i in range(z)])
    else:
        d = f.drawing; o = len(d.attributes["position"].data) if "position" in d.attributes else 0
        d.add_strokes(list(sizes)); a = d.attributes["position"].data; v = [0.0] * (len(a) * 3); a.foreach_get("vector", v)
        v[o * 3:] = [((i * 7 + seed) % 97) / 9 for i in range(len(v) - o * 3)]; a.foreach_set("vector", v)
def add(name="GP"):
    (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="STROKE"); C.object.name = name
def only(*obs):
    for o in C.scene.objects: o.select_set(o in obs)
    C.view_layer.objects.active = obs[0]
def stroke2(n="GP", at=1, seed=3): strokes(fr(OB(n).data.layers[0], at), [5, 3], seed)
def s200(): strokes(fr(OB().data.layers[0], 1), [100] * 200)
def l35(): 
    for i in range(3):
        l = layer(OB().data, f"Lay{i}")
        for k in range(5): strokes(fr(l, 1 + k * 5), [4 + k, 3], i * 10 + k)
def pts(i=0): f = fr(OB().data.layers[0], 1); return f.strokes[i] if OLD else f.drawing.strokes[i]
def a_radius():
    for i, p in enumerate(pts().points): setattr(p, "pressure" if OLD else "radius", 0.1 + i / 50)
def a_opac():
    for i, p in enumerate(pts().points): setattr(p, "strength" if OLD else "opacity", 0.3 + (i % 6) / 10)
def a_vcol():
    for i, p in enumerate(pts().points): p.vertex_color = (i % 3 / 3, 0.5, 0.25, 0.75)
def a_rot():
    for i, p in enumerate(pts().points): setattr(p, "uv_rotation" if OLD else "rotation", 0.1 * (i % 9))
def a_fill():
    s = pts(); setattr(s, "vertex_color_fill" if OLD else "fill_color", (0.1, 0.9, 0.3, 0.8))
    if not OLD: s.fill_opacity = 0.4; s.softness = 0.3; s.start_cap = 1; s.end_cap = 1; s.aspect_ratio = 2.0
    else: s.hardness = 0.4; s.start_cap_mode = "FLAT"; s.aspect = (0.5, 1)
def a_cyc(): setattr(pts(), "use_cyclic" if OLD else "cyclic", True)
def mat2():
    m = D.materials.new("Second"); 
    if OLD: D.materials.create_gpencil_data(m)
    elif m.grease_pencil is None: D.materials.create_gpencil_data(m)
    m.grease_pencil.color = (0.9, 0.1, 0.2, 1); OB().data.materials.append(m)
def a_mat(): strokes(fr(OB().data.layers[0], 1), [6]); pts(-1 if OLD else len(fr(OB().data.layers[0], 1).drawing.strokes) - 1).material_index = 1
def a_bez(): fr(OB().data.layers[0], 1).drawing.set_types(type="BEZIER")
def twol(): 
    for n in ("Aa", "Bb"): strokes(fr(layer(OB().data, n), 1), [4], len(n))
def setl(k, v):
    def r():
        l = OB().data.layers["Aa"]; setattr(l, k, v() if callable(v) else v)
    return r
def mask():
    only(OB()); d = OB().data; d.layers.active = d.layers["Aa"]
    (bpy.ops.gpencil.layer_mask_add if OLD else bpy.ops.grease_pencil.layer_mask_add)(name="Bb"); d.layers["Aa"].use_mask_layer = True if OLD else None
def mask5():
    if OLD: return mask()
    only(OB()); d = OB().data; d.layers.active = d.layers["Aa"]; bpy.ops.grease_pencil.layer_mask_add(name="Bb"); d.layers["Aa"].use_masks = True
def onion():
    d = OB().data; d.layers["Aa"].use_onion_skinning = False
    if OLD: d.onion_factor = 0.3
    else: d.onion_factor = 0.3; d.ghost_before_range = 4
def grp(): d = OB().data; g = d.layer_groups.new("Grp"); d.layers.move_to_layer_group(d.layers["Aa"], g)
def lmove(): d = OB().data; (d.layers.move(d.layers["Bb"], "DOWN"))
def dele(*n):
    def r(): only(*[OB(x) for x in n]); bpy.ops.object.delete()
    return r
def dup(l, new):
    def r(): only(OB()); bpy.ops.object.duplicate(linked=l); C.object.name = new; C.object.location.x = 5
    return r
def join(): only(OB(), OB("Two")); bpy.ops.object.join()
def ren(): OB().name = "Renamed"; D.objects["Renamed"].data.name = "RenamedData"
def mod():
    o = OB()
    if OLD: m = o.grease_pencil_modifiers.new("Thick", "GP_THICK"); m.thickness_factor = 2.5
    else: m = o.modifiers.new("Off", "GREASE_PENCIL_OFFSET"); m.location = (1, 2, 3)
def fx(): e = OB().shader_effects.new("Blur", "FX_BLUR"); e.size = (12, 34)
def modv():
    o = OB()
    if OLD: o.grease_pencil_modifiers[0].thickness_factor = 1.5
    else: o.modifiers[0].location = (3, 3, 3)
def loc(n="GP"): OB(n).location.y += 1.5
def cube(): bpy.ops.mesh.primitive_cube_add(); 
def emptygp(): (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="EMPTY"); C.object.name = "GP"
def second(): add("Two"); C.object.location.x = 3
A = ("Add", add)
S = {
 "layers35": [A, ("Layers", l35), ("Stroke", stroke2), ("Move", loc)],
 "s200": [A, ("S200", s200), ("Stroke", stroke2), ("Move", loc)],
 "attrs": [A, ("Radius", a_radius), ("Opacity", a_opac), ("VCol", a_vcol), ("Rot", a_rot), ("Fill", a_fill), ("Cyclic", a_cyc), ("Mat", mat2), ("MatStroke", a_mat)] + ([] if OLD else [("Bezier", a_bez)]),
 "layerprops": [A, ("Two", twol), ("Blend", setl("blend_mode", "MULTIPLY")), ("Opac", setl("opacity", 0.35)), ("Mask", mask5), ("Lock", setl("lock", True)),
   ("Hide", setl("hide", True)), ("Onion", onion), ("Move", loc)],
 "order": [A, ("Two", twol), ("Order", (lambda: OB().data.layers.move(OB().data.layers["Aa"], "UP"))), ("Stroke", stroke2), ("Move", loc)],
 "parent": [A, ("Two", twol), ("Parent", setl("parent", lambda: D.objects["Before"])), ("Kt", lambda: setattr(OB().data.layers["Aa"].frames[0], "keyframe_type", "EXTREME")), ("Move", loc)],
 "groups": [A, ("Two", twol), ("Group", grp), ("Stroke", stroke2), ("Move", loc)],
 "delete": [A, ("Two", twol), ("Stroke", stroke2), ("Delete", dele("GP")), ("Cube", cube)],
 "dup": [A, ("Two", twol), ("Dup", dup(False, "Copy")), ("DrawCopy", lambda: stroke2("Copy")), ("DrawFirst", lambda: stroke2("GP", 7, 5)), ("DelFirst", dele("GP"))],
 "linked": [A, ("Two", twol), ("Dup", dup(True, "Copy")), ("DrawCopy", lambda: stroke2("Copy")), ("DrawFirst", lambda: stroke2("GP", 7, 5)), ("DelFirst", dele("GP")), ("DelCopy", dele("Copy"))],
 "join": [A, ("Two", twol), ("Second", second), ("StrokeTwo", lambda: stroke2("Two")), ("Join", join), ("Stroke", stroke2)],
 "rename": [A, ("Two", twol), ("Rename", ren), ("Stroke", lambda: stroke2("Renamed")), ("Del", dele("Renamed"))],
 "after": [A, ("Two", twol), ("Move", loc)],
 "shared": [A, ("Two", twol), ("Dup", dup(True, "Copy")), ("DelBoth", dele("GP", "Copy")), ("Cube", cube)],
 "modfx": [A, ("Mod", mod), ("ModValue", modv), ("Fx", fx), ("Stroke", stroke2), ("Move", loc)],
 "empty": [("AddEmpty", emptygp), ("Move", loc), ("Layer", lambda: (layer(OB().data, "New"), stroke2())), ("Cube", cube)],
}
def L_(n): return next(l for l in OB().data.layers if lname(l) == n)
def F_(n, k): return next(f for f in L_(n).frames if f.frame_number == k)
def draw(i): return (f"Draw{i}", lambda: strokes(fr(L_("Aa" if i % 2 else "Bb"), 1), [6 + i], i))
def erase():
    f = F_("Aa", 1); f.strokes.remove(f.strokes[2]) if OLD else f.drawing.remove_strokes(indices=(2,))
def nudge(n, k, by):
    f = F_(n, k); q = f.strokes[1].points if OLD else f.drawing.strokes[1].points
    for p in list(q)[1:4]:
        a = "co" if OLD else "position"; v = getattr(p, a).copy(); v.z += by; setattr(p, a, v)
def editp():
    only(OB()); bpy.ops.object.mode_set(mode="EDIT_GPENCIL" if OLD else "EDIT"); nudge("Aa", 1, 0.4); bpy.ops.object.mode_set(mode="OBJECT")
def setl2(n, k, v): return lambda: setattr(L_(n), ("info" if OLD and k == "name" else k), v)
def kins(): strokes(fr(L_("Aa"), 10), [7], 4)
def kmove():
    if OLD: F_("Aa", 10).frame_number = 14
    else: L_("Aa").frames.move(10, 14)
def kdup():
    if OLD: g = L_("Aa").frames.copy(F_("Aa", 14)); g.frame_number = 20
    else: L_("Aa").frames.copy(14, 20)
def kdel(): L_("Aa").frames.remove(F_("Aa", 14) if OLD else 14)
def kref(): L_("Aa").frames.copy(1, 8, **({} if OLD else {"instance_drawing": True})) if not OLD else None
def sep():
    only(OB()); bpy.ops.object.mode_set(mode="EDIT_GPENCIL" if OLD else "EDIT")
    try:
        if OLD: bpy.ops.gpencil.select_all(action="SELECT"); bpy.ops.gpencil.stroke_separate(mode="LAYER")
        else: bpy.ops.grease_pencil.select_all(action="SELECT"); bpy.ops.grease_pencil.separate(mode="LAYER")
    finally: bpy.ops.object.mode_set(mode="OBJECT")
def conv(): only(OB()); bpy.ops.object.convert(target="MESH")
def lib():
    bpy.ops.object.gpencil_add(type="STROKE") if OLD else bpy.ops.object.grease_pencil_add(type="STROKE")
    o = C.object; o.name = "LibGP"; p = os.path.join(OUT, f"lib_{NAME}_{TREE}_{os.getpid()}.blend"); D.libraries.write(p, {o}); g = o.data; D.objects.remove(o)
    getattr(D, "grease_pencils_v3", D.grease_pencils).remove(g)
    with D.libraries.load(p, link=True) as (a, b): b.objects = ["LibGP"]
    C.scene.collection.objects.link(b.objects[0])
def nofr(): layer(OB().data, "NoFrames"); fr(layer(OB().data, "NoStrokes"), 3)
def fillno(): strokes(fr(L_("NoStrokes"), 3), [4, 1, 2], 2)
def clearno():
    f = F_("NoStrokes", 3); [f.strokes.remove(x) for x in list(f.strokes)] if OLD else f.drawing.remove_strokes()
def bez(): bpy.ops.curve.primitive_bezier_circle_add(); C.object.name = "Bez"
def nurb(): bpy.ops.curve.primitive_nurbs_path_add(); C.object.name = "Nurb"
def surf(): bpy.ops.surface.primitive_nurbs_surface_torus_add(); C.object.name = "Surf"
def sub(): only(D.objects["Bez"]); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.curve.select_all(action="SELECT"); bpy.ops.curve.subdivide(); bpy.ops.object.mode_set(mode="OBJECT")
def delmany(*n):
    def r(): only(*[D.objects[x] for x in n]); bpy.ops.object.delete()
    return r
def fk():
    g = D.grease_pencils.new("FakeOld"); g.use_fake_user = True
    strokes(fr(g.layers.new("X", set_active=True), 1), [4]) if OLD else None
    if hasattr(D, "grease_pencils_v3"): D.grease_pencils_v3.new("FakeNew").use_fake_user = True
def pal(): D.palettes.new("Pal").use_fake_user = True
def palc(): D.palettes["Pal"].colors.new().color = (0.1, 0.5, 0.9)
def ann():
    if hasattr(D, "annotations"): C.scene.annotation = D.annotations.new("Ann"); g = C.scene.annotation
    else: C.scene.grease_pencil = g = D.grease_pencils.new("Ann")
    g.layers.new("Note", set_active=True).frames.new(1)
def s5000(): strokes(fr(OB().data.layers[0], 1), [20] * 5000)
S["person"] = [A, ("Two", twol), *map(draw, range(10)), ("Erase", erase), ("Fill", a_fill), ("Sculpt", lambda: nudge("Bb", 1, -0.3)), ("EditMode", editp),
  ("NewLayer", lambda: layer(OB().data, "Cc")), ("DrawCc", lambda: strokes(fr(L_("Cc"), 1), [5], 9)), ("HideL", setl2("Cc", "hide", True)), ("LockL", setl2("Bb", "lock", True)),
  ("RenameL", setl2("Cc", "name", "Dd")), ("DelL", lambda: OB().data.layers.remove(L_("Dd"))),
  ("KeyIns", kins), ("KeyMove", kmove), ("KeyDup", kdup), ("KeyDel", kdel), ("Mat", mat2), ("MatStroke", a_mat), ("VCol", a_vcol), ("Mod", mod), ("ModValue", modv), ("Move", loc), ("Cube", cube)]
S["person2"] = [A, ("Two", twol), ("Second", second), ("StrokeTwo", lambda: stroke2("Two")), ("Join", join), ("Separate", sep), ("Stroke", stroke2), ("Convert", conv), ("Cube", cube)]
S["conv"] = [A, ("Two", twol), ("Stroke", stroke2), ("Convert", conv), ("Cube", cube)]
S["joinsep"] = [A, ("Two", twol), ("Second", second), ("StrokeTwo", lambda: stroke2("Two")), ("Join", join), ("Separate", sep), ("Stroke", stroke2), ("Cube", cube)]
S["ref"] = [A, ("Two", twol), ("Ref", kref), ("Stroke8", lambda: strokes(fr(L_("Aa"), 8), [5], 2)), ("Stroke1", lambda: strokes(fr(L_("Aa"), 1), [3], 6)), ("Move", loc),
  ("Del1", lambda: L_("Aa").frames.remove(F_("Aa", 1) if OLD else 1)), ("Stroke8b", lambda: strokes(fr(L_("Aa"), 8), [4], 3)), ("Delete", dele("GP")), ("Cube", cube)]
S["lib"] = [A, ("Link", lib), ("Stroke", stroke2), ("Delete", dele("GP")), ("Cube", cube)]
S["emptyf"] = [A, ("Empties", nofr), ("Stroke", stroke2), ("FillNo", fillno), ("ClearNo", clearno), ("Move", loc), ("Delete", dele("GP")), ("Cube", cube)]
S["curves"] = [("Bez", bez), ("Nurb", nurb), ("Surf", surf), ("Sub", sub), ("AddGP", add), ("Stroke", stroke2), ("DelCurves", delmany("Bez", "Nurb", "Surf")), ("Delete", dele("GP")), ("Cube", cube)]
S["fake"] = [A, ("Two", twol), ("Fakes", fk), ("Pal", pal), ("PalChange", palc), ("Stroke", stroke2), ("Delete", dele("GP")), ("Cube", cube)]
S["annot"] = [A, ("Ann", ann), ("Stroke", stroke2), ("Move", loc), ("Delete", dele("GP")), ("Cube", cube)]
S["s5000"] = [A, ("S5000", s5000), ("Stroke", stroke2), ("Delete", dele("GP")), ("Cube", cube)]
_new = [A, ("Two", twol), ("NewLayer", lambda: layer(OB().data, "Cc")), ("DrawCc", lambda: strokes(fr(L_("Cc"), 1), [5], 9))]
_del, _end = ("DelL", lambda: OB().data.layers.remove(L_("Cc"))), [("Move", loc), ("Cube", cube)]
S["laydel"] = [*_new, _del, *_end]
S["laymove"] = [*_new, ("MoveL", lambda: OB().data.layers.move(L_("Cc"), "DOWN")), *_end]
S["laymovedel"] = [*_new, ("MoveL", lambda: OB().data.layers.move(L_("Cc"), "DOWN")), _del, *_end]
S["layhide"] = [*_new, ("HideL", setl2("Cc", "hide", True)), ("LockL", setl2("Bb", "lock", True)), ("RenameL", setl2("Cc", "name", "Dd")), *_end]
S["undoP"] = S["killP"] = S["oldP"] = S["person"]; S["oldC"] = S["curves"]
S["undo"] = S["kill"] = S["delete"]
S["convmin"] = [A, ("Convert", conv), ("Cube", cube)]; S["convnocube"] = [A, ("Convert", conv)]

def named(op, **k): op(**k); C.object.name = "GP"
def to(t): only(OB()); bpy.ops.object.convert(target=t)
def cv(first, t): return [("Add", first), ("Move", loc), ("Convert", lambda: to(t)), ("Move2", loc), ("Cube", cube)]
TXT = lambda: named(bpy.ops.object.text_add); CUR = lambda: named(bpy.ops.curve.primitive_bezier_circle_add)
MET = lambda: named(bpy.ops.object.metaball_add); MES = lambda: named(bpy.ops.mesh.primitive_monkey_add)
S.update(cvtext=cv(TXT, "MESH"), cvtextc=cv(TXT, "CURVE"), cvcurve=cv(CUR, "MESH"), cvmeta=cv(MET, "MESH"),
         cvm2c=cv(MES, "CURVE"), cvm2p=cv(MES, "GREASEPENCIL"), cvc2p=cv(CUR, "GREASEPENCIL"), cvc2h=cv(CUR, "CURVES"),
         cvp2m=cv(add, "MESH"), cvp2c=cv(add, "CURVE"), cvp2h=cv(add, "CURVES"))
_look = look
def look():
    out = _look()
    out["types"] = tuple((o.name, o.type, o.data.bl_rna.identifier, getattr(o.data, "body", None), rnd(o.location),
        tuple(rnd(e.co) for e in getattr(o.data, "elements", ()))) for o in sorted(C.scene.objects, key=lambda o: o.name) if o.data)
    return out
def trace():
    from hindsight.bl import idmap
    for coll in ("objects", "meshes", "curves", "metaballs", "grease_pencils", "grease_pencils_v3", "hair_curves"):
        for i in getattr(D, coll, ()): print(T, "ID", coll, i.name, "prop", str(i.get(idmap.UID_PROP))[:6], "uid_of", str(idmap.uid_of(i))[:6], "users", i.users, getattr(i, "type", ""), flush=True)
def steps():
    for u, h in runtime.reg().histories.items():
        o = idmap_find(u)
        for n, e in enumerate(h.entries):
            if "onvert" in str(e.meta.get("label")) or n == len(h.entries) - 1:
                for r in h.step(n).records: print(T, "REC", getattr(o, "name", "?"), u[:6], n, e.meta.get("label"), r.adapter, [(k[:22], str(a)[:26], str(b)[:26]) for k, (a, b) in list(r.changes.items())[:9]], flush=True)
def idmap_find(u):
    from hindsight.bl import idmap
    return idmap.find(u)
ACTS = S[KIND]
if os.environ.get("GPC_TRACE"):
    i = next(n for n, a in enumerate(ACTS) if a[0] == "Convert"); f0 = ACTS[i][1]
    ACTS[i] = ("Convert", lambda: (trace(), f0(), print(T, "CONVERTED", flush=True), trace()))
H.fresh(); bpy.ops.mesh.primitive_cube_add(); C.object.name = "Before"
L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
if OWN:
    ACTS[0][1](); tick(); L.tick_like("Add"); tick(); only(OB()); runtime.set_global(C, False); ACTS = [x for x in ACTS[1:] if x[0] != "Cube"]
    H0 = length(); SEEN[H0] = look()
else: SEEN[glen()] = look()
LOW = length()
if NAME in ("undo", "undoP"): bpy.ops.ed.undo_push(message="start")
for a in ACTS:
    step(*a)
    if NAME in ("undo", "undoP"): bpy.ops.ed.undo_push(message=a[0])
TOP = length(); bad = {}; WHICH = which(); print(T, 'WHICH', len(WHICH), WHICH[-1], flush=True)
print(T, "STEPS", LABELS, NOTES or "", flush=True)
if os.environ.get("GPC_TRACE"): print(T, "RECORDED", flush=True); trace(); steps()
TOLD = []
def told(where, pos):
    if TOLD: return
    TOLD.append(1)
    for u, h in runtime.reg().histories.items():
        o = idmap_find(u)
        for n, e in enumerate(h.entries):
            if e.meta.get("label") == "Change":
                for r in h.step(n).records:
                    for k, (x, y) in list(r.changes.items())[:6]: print(T, "MADE", where, pos, getattr(o, "name", "?"), u[:6], n, r.adapter, str(k)[:60], "|", str(x)[:140], "->", str(y)[:140], flush=True)
def check(where, pos):
    now = which()
    if set(now) - set(WHICH): told(where, pos)
    if now != WHICH: bad[where, pos] = f"{'CUT' if set(WHICH) - set(now) else 'ADDED'} {TOP} -> {length()} gone {[x[0] for x in WHICH if x not in now][:4]} new {[x[0] for x in now if x not in WHICH][:4]}"
    elif pos in SEEN and (x := diff(SEEN[pos], look())): bad[where, pos] = x
def go(where, pos, via=None):
    try:
        (via or runtime.goto)(C, pos); tick(); settle(); check(where, pos)
    except Exception as e:
        import traceback
        if not any("RAISED" in x for x in bad.values()): print(T, "TB", " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(traceback.extract_tb(e.__traceback__)[-7:])), flush=True)
        bad[where, pos] = f"RAISED {type(e).__name__}: {str(e)[:150]}"
def way(c, pos):
    here = runtime.scrub_info(c)["pos"]; bar([*range(here, pos, 1 if pos > here else -1), pos])
def anyway(c, pos):
    here = runtime.scrub_info(c)["pos"]; p = [*range(here, pos, 1 if pos > here else -1), pos]; bar(p + p[::-1] + p)
def walk(w=""):
    for p in range(TOP - 1, LOW - 1, -1): go(w + "down", p)
    for p in range(LOW + 1, TOP + 1): go(w + "up", p)
    for p in (LOW, TOP, (LOW + TOP) // 2, TOP): go(w + "jump", p)
    for p in (LOW, TOP): go(w + "drag", p, way)
    for p in (LOW, TOP): go(w + "drag3", p, anyway)
def reopen():
    p = os.path.join(OUT, f"{NAME}_{TREE}_{os.getpid()}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); os.remove(p); tick(); tick(); settle()
if NAME in ("undo", "undoP"):
    want = SEEN[TOP - 2]
    bpy.ops.ed.undo(); tick(); tick(); bpy.ops.ed.undo(); tick(); tick(); settle()
    if x := diff(want, look()): bad["ctrlz", 0] = x
    print(T, "AFTER 2x Ctrl+Z length", length(), "of", TOP, "pos", runtime.scrub_info(C)["pos"], flush=True)
    SEEN = {k: v for k, v in SEEN.items() if k <= length()}; TOP = length(); WHICH = which(); walk()
elif NAME in ("kill", "killP", "oldP", "oldC"):
    if os.environ.get("H862_CHILD"):
        bpy.ops.wm.save_as_mainfile(filepath=os.environ["H862_CHILD"]); pickle.dump((SEEN, WHICH), open(os.environ["H862_CHILD"] + ".p", "wb"))
        print("READY", flush=True); time.sleep(60); os._exit(0)
    f = os.path.join(OUT, f"{NAME}_{TREE}.blend")
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "BASE" if NAME[:3] == "old" else TREE, NAME], env={**os.environ, "H862_CHILD": f}, stdout=subprocess.PIPE, text=True)
    while (q := p.stdout.readline()) and "READY" not in q: pass
    p.kill(); p.wait(); SEEN, WHICH = pickle.load(open(f + ".p", "rb"))
    bpy.ops.wm.open_mainfile(filepath=f); tick(); tick(); settle()
    os.remove(f); os.remove(f + ".p"); check("opened", TOP); walk()
elif SAVE:
    go("start", LOW); reopen(); check("opened at start", LOW); walk("saved0 ")
    reopen(); check("opened at end", TOP); walk("savedN ")
    go("mid", (LOW + TOP) // 2); reopen(); check("opened mid", (LOW + TOP) // 2); walk("savedMid ")
else: walk()
if KIND == "after":
    go("b", LOW); go("b", TOP); OWN or None
    step("New stroke", lambda: stroke2("GP", 9, 11)); step("New stroke 2", lambda: stroke2("GP", 1, 12)); print(T, LABELS[-2:]); TOP = length(); WHICH = which(); walk("after ")
for (w, p), x in list(bad.items())[:9] if os.environ.get('GPC_ALL') or NAME.startswith('cvtext') else [*list(bad.items())[:1], *[y for y in bad.items() if "CUT" in y[1]][:1], *[y for y in bad.items() if "RAISED" in y[1]][:1]]: print(T, "WRONG", w, p, "|", x[:420], flush=True)
print(T, f"ENDED wrong={len(bad)} cuts={sum('CUT' in x for x in bad.values())} raised={sum('RAISED' in x for x in bad.values())}", flush=True)
sys.stdout.flush(); os._exit(0)
