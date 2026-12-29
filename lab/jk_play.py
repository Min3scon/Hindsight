"""jc4_play.py TREE OUT PLAY SEED on|off : ONE play in ONE process (PLAY = a number of ACTS, or eve). One JSON line in OUT."""
import os, sys, json, random, traceback
__file__ = os.path.abspath(__file__)
PLAY, EVERY = sys.argv[3], sys.argv[5] == "on"
SRC = open(os.path.join(os.path.dirname(__file__), "jc3_play.py")).read().split("def evening(seed)")[0]
exec(compile(SRC, "jc3_play.py", "exec"))          # asserts that the loaded product lies in t/TREE beside this file
from types import SimpleNamespace as NS
from hindsight.bl import morph as BM
O, look3, one3 = bpy.ops, look, one
SEEN, STACK, POS = [], [], [0]
RES = dict(made=set(), cut=set(), changed=set(), wrong={}, garbage=set(), never=set(), silent=[], undo=[], raised=[], say=[], jumps=0, undos=0)
HAD = set()
def one(o):
    d, x = o.data, one3(o)
    x.update(rot=r3(o.rotation_euler), sca=r3(o.scale), par=o.parent and o.parent.name, hid=o.hide_render, mods=[[m.name, m.type, getattr(m, "levels", None)] for m in o.modifiers])
    if o.type == "LIGHT": x["energy"] = round(d.energy, 2)
    if o.type == "CAMERA": x["lens"] = round(d.lens, 2)
    if o.type == "MESH":
        x["smooth"] = bool(len(d.polygons) and d.polygons[0].use_smooth); x["polys"] = len(d.polygons)
        for n in ("Col", ".sculpt_mask"):
            a = d.attributes.get(n)
            if a and len(a.data):
                k = "color" if n == "Col" else "value"; v = np.empty(len(a.data) * (4 if n == "Col" else 1), np.float32); a.data.foreach_get(k, v); x[n] = crc(v)
    return x
def look():
    g = look3(); mats = {m.name for s in D.scenes for o in s.objects if o.type == "MESH" for m in o.data.materials if m}
    out = {("idle " + k if k.startswith("mat ") and k[4:] not in mats else k): v for k, v in g.items()}
    for m in D.materials:
        p = m.node_tree and m.node_tree.nodes.get("Principled BSDF")
        if p and m.name in mats: out["pbr " + m.name] = [r3(p.inputs["Base Color"].default_value), round(p.inputs["Roughness"].default_value, 3)]
    for s in D.scenes:
        for o in s.objects:
            if o.type == "MESH" and len(o.data.vertices):
                a = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", a)
                if not np.isfinite(a).all() or np.abs(a).max() > 50: out["ob " + o.name]["GARBAGE"] = 1
    return json.loads(json.dumps(out))
def diff(a, b): return [k for k in {**a, **b} if a.get(k) != b.get(k) and not k.startswith('idle ')]
def push(message=""):
    r = bpy.ops.ed.undo_push(message=message) == {"FINISHED"}
    if r: del STACK[UP[0] + 1:]; STACK.append([POS[0], look()]); UP[0] = len(STACK) - 1
    return r
UP = [-1]
datarec.push_undo = push; datarec.PUSH_IN_BACKGROUND[0] = True
LOSTT = [set()]
def untracked(n):
    now = {o.name for sc in D.scenes for o in sc.objects if not datarec.is_tracked(o)} | {"scene " + sc.name for sc in D.scenes if not datarec.is_tracked(sc)}
    if now != LOSTT[0]: print("SIL", TREE, SEED, "UNTRACKED", "after", n, "| place", POS[0], "of", len(SEEN) - 1, "|", sorted(now), "| jump", RES["jumps"], "undo", RES["undos"], flush=True)
    LOSTT[0] = now
def book(was, n):                  # what a jump, Ctrl+Z or redo did to the steps
    untracked(n); now = steps(); lab = {e.seq: (getattr(idmap.find(e.target), 'name', None), e.meta.get('label'), e.meta.get('kind')) for h in runtime.reg().histories.values() for e in h.entries}
    if set(now) != set(was): RES['say'].insert(0, f'STEPS at {n} (jump {RES["jumps"]}, undo {RES["undos"]}): made {[(k, lab[k]) for k in set(now) - set(was)]} cut {sorted(set(was) - set(now))}'[:260])
    RES["made"] |= set(now) - set(was); RES["cut"] |= set(was) - set(now); RES["changed"] |= {k for k in now if k in was and now[k] != was[k]}
def bad(want, got, where):
    ks = diff(want, got)
    for k in ks:
        a, b = want.get(k), got.get(k)
        f = [(x, a.get(x), b.get(x)) for x in {**a, **b} if a.get(x) != b.get(x)][:2] if isinstance(a, dict) and isinstance(b, dict) else [a, b]
        if len(RES["say"]) < 40: RES["say"].append(f"{where} {k}: {f}"[:200])
        if isinstance(b, dict) and b.get("GARBAGE"): RES["garbage"].add(f"{where} {k}")
        if isinstance(b, dict) and "co" in b and str(b["co"]) not in HAD: RES["never"].add(f"{where} {k}")
    return ks
def jump(i):
    was = steps(); POS[0] = i; C.scene.hindsight.use_global = True; RES["jumps"] += 1
    try: L.goto_after(SEEN[i]["seq"])
    except Exception as e: RES["raised"].append(f"jump {i} {e!r:.120}")
    tick(); book(was, i); ks = bad(SEEN[i]["look"], look(), SEEN[i]["n"])
    for k in ks: RES["wrong"].setdefault(str(SEEN[i]["n"]), set()).add(k)
def undo(d, n=1):
    for _ in range(n):
        at = UP[0] + (-1 if d == "undo" else 1)
        if not 0 <= at < len(STACK): return
        was = steps(); UP[0] = at; RES["undos"] += 1
        try: getattr(bpy.ops.ed, d)()
        except RuntimeError as e: RES["raised"].append(f"{d} {e!r:.100}"); return
        tick(); book(was, d); POS[0] = min(STACK[at][0], len(SEEN) - 1)
        ks = bad(STACK[at][1], look(), f"{d} to {STACK[at][0]}")
        if ks: RES["undo"].append([len(SEEN), d, ks[:4]])
def note(n, op, before, err=""):
    lk = look(); new = set(steps()) - before; at = POS[0]
    if err and not new and (SEEN and SEEN[at]["look"] == lk): return
    if SEEN and not new and diff(SEEN[at]["look"], lk): RES["silent"].append([n, op])
    del SEEN[at + 1:]; HAD.update(str(v["co"]) for v in lk.values() if isinstance(v, dict) and "co" in v)
    SEEN.append(dict(n=n, op=op, seq=L.max_seq(), look=lk, new=len(new), err=err)); POS[0] = len(SEEN) - 1
RES.update(real=[], cont=[], keyed=[]); SAY, UPD, HID = [], set(), {}
for _n in ("tell",):
    _t = getattr(runtime, _n); setattr(runtime, _n, lambda text, *a, _t=_t, **k: (SAY.append(str(text)[:90]), _t(text, *a, **k))[1])
_d0 = datarec._diff
def _d1(old, new, hidden=None):
    hidden = {} if hidden is None else hidden
    c = _d0(old, new, hidden)
    for k in hidden: HID[str(k)[:60]] = str(hidden[k])[:60]
    return c
datarec._diff = _d1
@bpy.app.handlers.persistent
def _upd(sc, dg): UPD.update(u.id.name for u in dg.updates)
def short(a, b):
    out = []
    for k in diff(a, b):
        x, y = a.get(k), b.get(k)
        out.append([k, [(i, x.get(i), y.get(i)) for i in {**x, **y} if x.get(i) != y.get(i)][:3] if isinstance(x, dict) and isinstance(y, dict) else "there" if x is None else "gone" if y is None else "other"])
    return out
def where():
    L_ = [e.seq for h in runtime.reg().histories.values() for e in h.entries[:h.cursor]]
    return max(L_, default=0)
def told(n, op, pre, was, post, dirty, upd, place):
    untracked(f"{n} {op}"); now = steps(); new, cont = set(now) - set(was), [k for k in now if k in was and now[k] != was[k]]
    d = short(pre, post); d_old = short(place, post) if place else d
    if str(n) in os.environ.get("WATCH", "").split(",") and (new or not d):
        q = [(k[3:], datarec.is_tracked(S(k[3:])), sorted(datarec.adapters.animated_slots(S(k[3:])))) for k, _ in d if k.startswith("ob ") and S(k[3:])]
        print("SIL", TREE, SEED, n, op, "| MADE A STEP" if new else "| NOTHING CHANGED", len(new), "| changed (object, tracked, keyed)", q, json.dumps(d)[:200], "| at", POS[0], "of", len(SEEN) - 1, flush=True)
    if new or not (d or d_old): return
    kind = "CONT" if cont else "REAL" if d else "OLDCOUNT-ONLY"
    if d and not cont: RES["real"].append([n, op])
    if d and cont: RES["cont"].append([n, op])
    facts, keyed_only = [], bool(d)
    for k, fs in d:
        o = S(k[3:]) if k.startswith("ob ") else None
        if o is None or not isinstance(fs, list): keyed_only = False; facts.append([k, "no object now"]); continue
        u = idmap.uid_of(o); hh = u and runtime.reg().history_for(u)
        slots = {p: sorted(x) if x and not isinstance(x, bool) else x for p, x in datarec.adapters.animated_slots(o).items()}
        keyed_only = keyed_only and all(f[0] in ("loc",) for f in fs) and "location" in slots
        facts.append([k, "uid", bool(u), "tracked", datarec.is_tracked(o), "hist", hh and [len(hh.entries), hh.cursor, hh.enabled], "held state", u in runtime._STATES, "keyed", str(slots)[:80], "slider user", o.name in C.view_layer.objects])
    if keyed_only: RES.setdefault("keyed", []).append([n, op])
    o = C.view_layer.objects.active; h = o and runtime.reg().history_for(idmap.uid(o) if hasattr(idmap, "uid") else o.get("hindsight_uid"))
    print("SIL", TREE, SEED, n, op, "|", kind + (" KEYED" if keyed_only else ""), "| facts", json.dumps(facts, default=str)[:330], "| real", json.dumps(d)[:230], "| place-vs-before", json.dumps(short(place, pre) if place else None)[:200], "| at", POS[0], "of", len(SEEN) - 1, "applied to", where(), "max", L.max_seq(),
      "| upd", sorted(upd)[:5], "| dirty", dirty, "| hidden", dict(HID), "| shown", len(datarec._SHOWN), "| said", SAY[-2:], flush=True)
def do(n, op, f, *a):
    if _upd not in bpy.app.handlers.depsgraph_update_post: bpy.app.handlers.depsgraph_update_post.append(_upd)
    pre, was, place = look(), steps(), SEEN[POS[0]]["look"] if SEEN else None; UPD.clear(); HID.clear(); SAY.clear()
    before, err = set(steps()), ""
    try: f(*a)
    except (AttributeError, KeyError, ValueError, StopIteration, TypeError, ReferenceError, RuntimeError, AssertionError, IndexError) as e: err = repr(e)[:80]
    if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.update(); at = POS[0]; POS[0] = at + 1; push(op); POS[0] = at
    dirty, upd = sorted(str(getattr(idmap.find(u), "name", None)) for u in datarec._DIRTY), set(UPD)
    L.tick_like(op); tick(); told(n, op, pre, was, look(), dirty, upd, place); note(n, op, before, err)
def reopen():
    p = os.path.join(tempfile.gettempdir(), f"jc4_{TREE}_{os.getpid()}.blend"); was = steps()
    O.wm.save_as_mainfile(filepath=p); O.wm.open_mainfile(filepath=p); tick(); book(was, "open"); os.remove(p)
    STACK.clear(); UP[0] = -1; push("opened")
    for k in bad(SEEN[POS[0]]["look"], look(), "open"): RES["wrong"].setdefault("open", set()).add(k)
def walk(twice=True):
    n = len(SEEN); way = list(range(n))[::-1] + list(range(n))
    for i in way * (2 if twice else 1) + [0, n - 1] * 2: jump(i)
def begin():
    L.fresh_scene(); CLOCK[0] += 50
    for o in list(D.objects): D.objects.remove(o)
    H.make_mesh(200, name="A"); H.make_mesh(200, name="Z", location=(5, 0, 0)); RND.seed(SEED); L.track_all()
    if not EVERY: prefs.FORCE["record_scope"] = next(i[0] for i in prefs.RECORD_SCOPE_ITEMS if i[0] != "EVERYTHING")
    C.scene.hindsight.use_global = EVERY; L.tick_like("baseline"); tick(); push("start"); note(0, "start", set())
# --- the ten acts
def full(a, b): c = S(a).copy(); c.data = c.data.copy(); c.name = b; link(c)
def rename(a, b): S(a).name = b
def rig2(): r = link(D.objects.new("Y", S("X").data)); r.location.x = 3
def drivenby(n): drive(n)
def sk(n, v): S(n).data.shape_keys.key_blocks["K"].value = v
def movie(v): C.scene.hindsight.movie_mode = bool(v)
def broken(a, b):
    o = S(a); mode(o, "SCULPT"); H.fake_stroke(o, 1); runtime.commit(o); runtime.set_morph_target(C); H.fake_stroke(o, 2, n=100000); runtime.commit(o)
    assert BM.begin(o), BM.last_message[0]
    assert BM.apply_morph_at(o, (0, 0, 1), .8, .5)
    o.name = b
    try: BM.HINDSIGHT_OT_morph_stroke._modal(NS(_obj_name=a), C, None)
    except Exception: pass
    tick()
def fake(g): D.node_groups[g].use_fake_user = True
def gname(a, b): D.node_groups[a].name = b
def gprop(a): D.node_groups[a]['mine'] = 5
def okey(n, v, f=1): S(n).location.x = v; S(n).keyframe_insert("location", frame=f)
def scal(n): S(n).scale.x += 1
def frame(f): C.scene.frame_set(f)
F.update(okey=okey, scal=scal, frame=frame, gname=gname, gprop=gprop, full=full, rename=rename, rig2=rig2, sk=sk, movie=movie, broken=broken, fake=fake)
K = "paint A M|group G|put M G|key G .3 1|key G .9 20|"
ACTS4 = {
 "1": "keys A|rig|drive A|" + K + "stroke A 1|stroke A 2|cp G H|put M H|key H .8 10|move A|dele A|move Z",
 "2": "rig|" + K + "cp G H|fake H|key H .4 5|reads H A|pose .5|dele X|move Z|num H .77|move Z",
 "3": "movie 1|cam|movie 0|move Cam|movie 1|move Z|movie 0|dele Cam|stroke A 1|move Z",
 "4": "stroke A 1|broken A N|stroke N 3|move N|dele N|stroke Z 4|move Z",
 "5": "paint A M|group G|put M G|key G .3 1|stroke A 1|dele A|move Z|stroke Z 2|num G .6",
 "6": "second|keys A|" + K + "full A B|stroke B 2|cp G H|put M H|key H .8 4|dele B|move A|stroke A 3",
 "7": "keys A|rig|rig2|drive A|pose .5|sk Z 1|dele Y|pose .2|dele X|stroke A 3|move Z",
 "8": "cam|rig|keys A|drive A|full A B|" + K + "stroke B 1|dele Cam X|dele B|num G .55|stroke A 2|move A",
 "9": K + "cp G H|fake H|unput M G|put M H|num H .66|move A|key H .5 3|drop G|dele A|broken Z N|move N",
 "10": "keys A|cam|movie 1|rig|drive A|full A B|" + K + "cp G H|unput M G|num G .45|dele A|broken B N|stroke N 3|dele X|dele Cam|movie 0|move Z",
}
ACTS4.update(json.load(open(os.path.join(os.path.dirname(__file__), 'wa_forms.json'))))
def act_():
    n = 0
    for op in ACTS4[PLAY].split("|"):
        w = op.split(); n += 1
        do(n, op, F[w[0]], *[float(x) if x.startswith(".") else int(x) if x.isdigit() else x for x in w[1:]])
    undo("undo", 3); undo("redo", 3)
    if EVERY: walk(); jump(0); undo("undo"); undo("redo"); jump(len(SEEN) - 1)
    else: own()
    reopen()
    if EVERY: jump(max(0, len(SEEN) - 3)); jump(len(SEEN) - 1)
    do(n + 1, "move Z", lambda: move(next(o.name for o in C.scene.objects if o.type == "MESH"))); do(n + 2, "stroke", lambda: stroke(next(o.name for o in C.scene.objects if o.type == "MESH"), 77))
    undo("undo"); undo("redo")
    walk(False) if EVERY else own()
def own():                         # "Record everything" off: each object's own slider there and back, the steps and the end as before
    C.scene.hindsight.use_global = False; end = look()
    for nm in [o.name for o in C.scene.objects if o.type == "MESH"]:
        h = runtime.history_of(S(nm)); mode(S(nm), "OBJECT")
        for i in ([] if h is None else [*range(len(h.entries), -1, -1), *range(len(h.entries) + 1)]):
            was = steps(); runtime.goto(C, i); tick(); book(was, nm); RES["jumps"] += 1
    for k in bad(end, look(), "own end"): RES["wrong"].setdefault("own", set()).add(k)
exec(compile(open(os.path.join(os.path.dirname(__file__), "jk_acts.py")).read(), "jk_acts.py", "exec"))
# --- the evening
def evening_():
    pick = lambda r, t="MESH": r.choice(sorted(o.name for o in C.scene.objects if t is None or o.type == t))
    def sel(n):
        for o in C.scene.objects: o.select_set(o.name == n)
        C.view_layer.objects.active = S(n); return S(n)
    def edit(f): return lambda r, o: (mode(o, "EDIT"), O.mesh.select_all(action="SELECT"), f(r), O.object.mode_set(mode="OBJECT"))
    def mat(r, o): m = D.materials.new("Paint"); m.use_nodes = True; o.data.materials.clear(); o.data.materials.append(m)
    def pbr(r, o, k): next(m for m in o.data.materials if m).node_tree.nodes["Principled BSDF"].inputs[k].default_value = (r.random(), r.random(), .5, 1) if k == "Base Color" else r.random()
    def paint_(r, o, ch, m): mode(o, m); H.fake_stroke(o, r.randrange(999), n=40, channel=ch); runtime.commit(o)
    def mod(r, o): t = r.choice(["SUBSURF", "BEVEL", "MIRROR", "SOLIDIFY"]); len(o.data.vertices) < 3000 and o.modifiers.new(t.title(), t)
    setl = lambda k: lambda r, o: setattr(o, k, tuple(round(r.uniform(.5, 2), 2) for _ in "xyz"))
    ops = {"stroke": (9, "MESH", lambda r, o: paint_(r, o, "position", "SCULPT")), "mask": (2, "MESH", lambda r, o: paint_(r, o, "mask", "SCULPT")), "colour": (3, "MESH", lambda r, o: paint_(r, o, "color", "VERTEX_PAINT")),
           "cube": (2, 0, lambda r, o: O.mesh.primitive_cube_add(location=(r.random(), 2, 0))), "sphere": (2, 0, lambda r, o: O.mesh.primitive_uv_sphere_add(segments=12, ring_count=8)),
           "move": (6, None, setl("location")), "rot": (3, None, setl("rotation_euler")), "scale": (3, None, setl("scale")), "dup": (2, "MESH", lambda r, o: O.object.duplicate()), "delete": (4, None, lambda r, o: O.object.delete()),
           "subdivide": (2, "MESH", edit(lambda r: len(C.object.data.vertices) < 900 and O.mesh.subdivide())), "extrude": (2, "MESH", edit(lambda r: O.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, r.random())}))),
           "smooth": (2, "MESH", lambda r, o: O.object.shade_smooth()), "mat": (3, "MESH", mat), "base": (3, "MESH", lambda r, o: pbr(r, o, "Base Color")), "rough": (3, "MESH", lambda r, o: pbr(r, o, "Roughness")),
           "light": (2, 0, lambda r, o: O.object.light_add(type=r.choice(["POINT", "SUN", "AREA"]))), "energy": (2, "LIGHT", lambda r, o: setattr(o.data, "energy", r.randrange(10, 900))),
           "camera": (2, 0, lambda r, o: (O.object.camera_add(), setattr(C.scene, "camera", C.object))), "lens": (2, "CAMERA", lambda r, o: setattr(o.data, "lens", r.randrange(20, 99))),
           "keyframe": (4, None, lambda r, o: (setattr(o, "location", (r.random(), 0, 1)), o.keyframe_insert("location", frame=r.randrange(1, 30)))), "mod": (3, "MESH", mod), "apply": (2, "MESH", lambda r, o: O.object.modifier_apply(modifier=o.modifiers[0].name)),
           "key": (1, "MESH", lambda r, o: (o.shape_key_add(name="Basis"), o.shape_key_add(name="K"))), "keyval": (2, "MESH", lambda r, o: setattr(o.data.shape_keys.key_blocks["K"], "value", r.random())), "rename": (1, None, lambda r, o: setattr(o, "name", f"N{r.randrange(99)}"))}
    names = [k for k, v in ops.items() for _ in range(v[0])] + ["undo"] * 6 + ["redo"] * 3 + ["back"] * 3 + ["there"] * 3
    for n in range(1, int(os.environ.get("JC4_N", 80)) + 1):
        r = random.Random(SEED * 1000 + n); k = r.choice(names)
        if n in (30, 60): reopen()
        if k in ("undo", "redo"): undo(k, r.randrange(1, 4)); continue
        if k in ("back", "there"):
            end = POS[0]; jump(r.randrange(len(SEEN)))
            if k == "there": jump(end)
            continue
        t = ops[k][1]
        try: nm = "" if t == 0 else pick(r, t)
        except IndexError: continue
        do(n, f"{k} {nm}".strip(), lambda: (nm and sel(nm), ops[k][2](r, nm and S(nm))))
    walk(False); reopen(); do(901, "move", lambda: setl("location")(random.Random(1), S(pick(random.Random(1), None)))); do(902, "stroke", lambda: paint_(random.Random(2), sel(pick(random.Random(2))), "position", "SCULPT")); walk(False)
err = ""
try: begin(); evening_() if PLAY == "eve" else act_()
except Exception: err = traceback.format_exc()[-500:]
alive = set(steps())
row = dict(tree=TREE, play=PLAY, seed=SEED, all=EVERY, hash=os.environ.get("PYTHONHASHSEED"), ver=bpy.app.version_string, prev=os.environ.get("HS_PREVIEWS"), file=hindsight.__file__, error=err,
           places=[[s["n"], s["op"], s["new"], s["err"]] for s in SEEN], steps=len(alive), **{k: sorted(v) if isinstance(v, set) else v for k, v in RES.items() if k != "wrong"}, wrong={k: sorted(v) for k, v in RES["wrong"].items()})
open(OUT, "a").write(json.dumps(row) + "\n"); print("RESULT", TREE, PLAY, SEED, EVERY, len(SEEN), "places", err[-200:]); sys.stdout.flush(); os._exit(0)
