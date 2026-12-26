"""h862_atk.py TREE(W|BASE) SCENARIO...  ; without a scenario: starts itself once per scenario and tree, compares"""
import os, sys, subprocess, time, pickle, signal
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("HS_OUT", HERE)
ALL = ["layers35", "s200", "attrs", "layerprops", "order", "parent", "save_order", "save_parent", "save_groups", "save_s200", "save_linked", "save_join", "save_rename", "groups", "delete", "dup", "linked", "join", "rename", "after", "shared",
       "modfx", "empty", "undo", "own_layers35", "own_attrs", "own_layerprops", "own_modfx",
       "save_layers35", "save_attrs", "save_layerprops", "save_delete", "save_shared", "save_modfx", "save_empty", "save_dup", "save_after", "kill"]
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

OWN = NAME.startswith("own_"); SAVE = NAME.startswith("save_"); KIND = NAME.split("_", 1)[-1]
SEEN, LABELS, NOTES = {}, [], []
OB = lambda n="GP": D.objects[n]
def length():
    if not OWN: return glen()
    h = runtime.history_of(OB()); return len(h.entries) if h else 0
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
S["undo"] = S["kill"] = S["delete"]
ACTS = S[KIND]
H.fresh(); bpy.ops.mesh.primitive_cube_add(); C.object.name = "Before"
L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
if OWN:
    ACTS[0][1](); tick(); L.tick_like("Add"); tick(); only(OB()); runtime.set_global(C, False); ACTS = ACTS[1:]
    H0 = length(); SEEN[H0] = look()
else: SEEN[glen()] = look()
LOW = length()
if NAME == "undo": bpy.ops.ed.undo_push(message="start")
for a in ACTS:
    step(*a)
    if NAME == "undo": bpy.ops.ed.undo_push(message=a[0])
TOP = length(); bad = {}
print(T, "STEPS", LABELS, NOTES or "", flush=True)
def check(where, pos):
    if length() != TOP: bad[where, pos] = f"{'CUT' if length() < TOP else 'ADDED'} {TOP} -> {length()}"
    elif pos in SEEN and (x := diff(SEEN[pos], look())): bad[where, pos] = x
def go(where, pos, via=None):
    try:
        (via or runtime.goto)(C, pos); tick(); settle(); check(where, pos)
    except Exception as e: bad[where, pos] = f"RAISED {type(e).__name__}: {str(e)[:150]}"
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
if NAME == "undo":
    want = SEEN[TOP - 2]
    bpy.ops.ed.undo(); tick(); tick(); bpy.ops.ed.undo(); tick(); tick(); settle()
    if x := diff(want, look()): bad["ctrlz", 0] = x
    print(T, "AFTER 2x Ctrl+Z length", length(), "of", TOP, "pos", runtime.scrub_info(C)["pos"], flush=True)
    SEEN = {k: v for k, v in SEEN.items() if k <= length()}; TOP = length(); walk()
elif NAME == "kill":
    if os.environ.get("H862_CHILD"):
        bpy.ops.wm.save_as_mainfile(filepath=os.environ["H862_CHILD"]); pickle.dump(SEEN, open(os.environ["H862_CHILD"] + ".p", "wb"))
        print("READY", flush=True); time.sleep(60); os._exit(0)
    f = os.path.join(OUT, f"kill_{TREE}.blend")
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), TREE, NAME], env={**os.environ, "H862_CHILD": f}, stdout=subprocess.PIPE, text=True)
    while (q := p.stdout.readline()) and "READY" not in q: pass
    p.kill(); p.wait(); SEEN = pickle.load(open(f + ".p", "rb"))
    bpy.ops.wm.open_mainfile(filepath=f); tick(); tick(); settle()
    os.remove(f); os.remove(f + ".p"); check("opened", TOP); walk()
elif SAVE:
    go("start", LOW); reopen(); check("opened at start", LOW); walk("saved0 ")
    reopen(); check("opened at end", TOP); walk("savedN ")
    go("mid", (LOW + TOP) // 2); reopen(); check("opened mid", (LOW + TOP) // 2); walk("savedMid ")
else: walk()
if KIND == "after":
    go("b", LOW); go("b", TOP); OWN or None
    step("New stroke", lambda: stroke2("GP", 9, 11)); step("New stroke 2", lambda: stroke2("GP", 1, 12)); print(T, LABELS[-2:]); TOP = length(); walk("after ")
for (w, p), x in list(bad.items())[:4]: print(T, "WRONG", w, p, "|", x[:420], flush=True)
print(T, f"ENDED wrong={len(bad)} cuts={sum('CUT' in x for x in bad.values())} raised={sum('RAISED' in x for x in bad.values())}", flush=True)
sys.stdout.flush(); os._exit(0)
