"""evening.py run|make|back DIR own|global SEED0 N : random evenings of one person. RESULT one JSON a seed."""
import builtins, json, os, random, sys, uuid
import bpy
import tests.harness as H, re
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
MODE, DIR, TL, S0, N = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
V = "%d%d" % bpy.app.version[:2]
R = random.Random()
IDS = random.Random()
uuid.uuid4 = lambda: uuid.UUID(int=IDS.getrandbits(128), version=4)
clock = [100.0]
datarec._now = lambda: clock[0]
D = lambda: bpy.data
C = lambda: bpy.context
def wait(dt=1.2):
    end = clock[0] + dt
    while clock[0] < end - 1e-9:
        clock[0] = min(end, clock[0] + 0.3); runtime._tick_once(); datarec.tick()
def upd(): C().view_layer.update(); wait()
def steps(): return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values()}
def mine(coll): return [x for x in coll if x.library is None and x.name != "Hindsight History" and not x.name.startswith(".")]
def pick(c): c = list(c); return R.choice(c) if c else None
K = [0]
def nn(p): K[0] += 1; return f"{p}{K[0]}"
# ---- what the person does
def ob_new():
    o = bpy.data.objects.new(nn("Ob"), pick(mine(D().meshes)) if R.random() < .3 and D().meshes else bpy.data.meshes.new(nn("Me")))
    if not len(o.data.vertices): o.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    pick(D().scenes).collection.objects.link(o)
def ob_light(): C().scene.collection.objects.link(bpy.data.objects.new(nn("Li"), bpy.data.lights.new(nn("Li"), "POINT")))
def ob_del():
    if len(D().objects) > 1: bpy.data.objects.remove(pick(D().objects))
def ob_move(): pick(D().objects).location = [round(R.uniform(-5, 5), 2) for _ in range(3)]
def ob_name(): pick(D().objects).name = nn("Rn")
def ob_prop(): pick(D().objects)[pick(["note", "tag"])] = R.randint(1, 99)
def ob_prop_del():
    o = pick([o for o in D().objects if "note" in o])
    if o: del o["note"]
def ob_mod(): o = pick([o for o in D().objects if o.type == "MESH"]); o and setattr(o.modifiers.new("B", "BEVEL"), "width", round(R.random(), 2))
def ob_con(): pick(D().objects).constraints.new("COPY_LOCATION").target = pick(D().objects)
def ob_key(): o = pick(D().objects); o.keyframe_insert("location", frame=R.randint(1, 20))
def ob_shared():
    o = pick(D().objects); s = pick(D().scenes)
    if o.name not in s.collection.objects: s.collection.objects.link(o)
def sc_new(): bpy.data.scenes.new(nn("Sc"))
def sc_copy(): s = pick(D().scenes).copy(); s.name = nn("Cp")
def sc_full():
    s = pick(D().scenes); t = bpy.data.scenes.new(nn("Fu"))
    for o in list(s.collection.objects)[:3]:
        c = o.copy(); c.data = o.data.copy() if o.data else None; t.collection.objects.link(c)
def sc_del():
    c = [s for s in D().scenes if s != C().scene]
    if c: bpy.data.scenes.remove(pick(c))
def sc_name(): pick(D().scenes).name = nn("Sn")
def sc_set(): s = pick(D().scenes); s.render.resolution_x = R.randint(100, 2000)
def sc_exp(): s = pick(D().scenes); s.view_settings.exposure = round(R.random(), 2)
def sc_prop(): pick(D().scenes)["snote"] = R.randint(1, 99)
def vl_new(): pick(D().scenes).view_layers.new(nn("VL"))
def vl_del():
    s = pick([s for s in D().scenes if len(s.view_layers) > 1 and s != C().scene])
    if s: s.view_layers.remove(s.view_layers[-1])
def coll(): c = bpy.data.collections.new(nn("Co")); pick(D().scenes).collection.children.link(c); o = pick(D().objects); c.objects.link(o)
def tx_new(): bpy.data.texts.new(nn("Tx")).write("hello")
def tx_edit(): t = pick(mine(D().texts)); t and t.write(nn("w"))
def tx_del(): t = pick(mine(D().texts)); t and bpy.data.texts.remove(t)
def ma_new(): m = bpy.data.materials.new(nn("Ma")); m.use_fake_user = True; m["n"] = 1
def ma_use(): o = pick([o for o in D().objects if o.type == "MESH"]); m = pick(mine(D().materials)); o and m and o.data.materials.append(m)
def ma_slot(): o = pick([o for o in D().objects if o.type == "MESH"]); o and o.data.materials.append(bpy.data.materials.new(nn("Ms")))
def ma_unuse(): o = pick([o for o in D().objects if o.type == "MESH" and len(o.data.materials)]); o and o.data.materials.clear()
def ma_set(): m = pick(mine(D().materials)); m and setattr(m, "roughness", round(R.random(), 2))
def ma_del(): m = pick(mine(D().materials)); m and bpy.data.materials.remove(m)
def wo_new(): w = bpy.data.worlds.new(nn("Wo")); w.use_fake_user = True
def wo_use(): pick(D().scenes).world = pick(mine(D().worlds))
def wo_set(): w = pick(mine(D().worlds)); w and setattr(w, "color", [round(R.random(), 2)] * 3)
def wo_del(): w = pick([w for w in D().worlds if not any(s.world == w for s in D().scenes)]); w and bpy.data.worlds.remove(w)
def ng_new(): g = bpy.data.node_groups.new(nn("Ng"), "GeometryNodeTree"); g.nodes.new("NodeGroupInput")
def ng_use():
    o = pick([o for o in D().objects if o.type == "MESH"]); g = pick([g for g in D().node_groups if g.bl_idname == "GeometryNodeTree"])
    if o and g: o.modifiers.new("GN", "NODES").node_group = g
def ng_unuse():
    o = pick([o for o in D().objects if o.modifiers]); o and o.modifiers.clear()
def ng_del(): g = pick(mine(D().node_groups)); g and bpy.data.node_groups.remove(g)
def ac_new(): bpy.data.actions.new(nn("Ac")).use_fake_user = True
def ac_del(): a = pick(mine(D().actions)); a and bpy.data.actions.remove(a)
def ac_use(): a = pick(mine(D().actions)); o = pick(D().objects); a and setattr(o.animation_data_create(), "action", a)
def ac_unuse(): o = pick([o for o in D().objects if o.animation_data and o.animation_data.action]); o and setattr(o.animation_data, "action", None)
DO = [v for k, v in list(globals().items()) if k[:3] in ("ob_", "sc_", "vl_", "tx_", "ma_", "wo_", "ng_", "ac_") or k == "coll"] + [ob_move] * 3 + [sc_new, sc_del, tx_new, ma_new]
def fp():
    out = {"scenes": {s.name: [sorted(o.name for o in s.collection.all_objects), [v.name for v in s.view_layers], s.render.resolution_x, round(s.view_settings.exposure, 3),
                               s.world.name if s.world else None, s.get("snote")] for s in D().scenes},
           "obs": {o.name: [[round(x, 3) for x in o.location], [m.name for m in o.modifiers], [m.name if m else None for m in getattr(o.data, "materials", ())], o.get("note"), o.get("tag"),
                            len(o.constraints), o.animation_data.action.name if o.animation_data and o.animation_data.action else None] for o in D().objects}}
    for k in ("texts", "materials", "worlds", "node_groups", "actions"): out[k] = sorted(x.name for x in mine(getattr(D(), k)) if x.users or k == "texts")
    return json.loads(json.dumps(out))
def nplaces(): return len(runtime._groups(runtime._visible_uids()))
class Ev:
    def __init__(s, seed): s.r = dict(seed=seed, tl=TL, lost=0, made=0, wrong=0, err=0, did=0, notes=[]); s.want = steps(); s.truth = {}
    def look(s, what):
        upd(); now = steps()
        a, b = {(u, q) for u, l in s.want.items() for q in l}, {(u, q) for u, l in now.items() for q in l}
        if a - b or b - a:
            s.r["lost"] += len(a - b); s.r["made"] += len(b - a); s.r["notes"].append(f"{what}: -{len(a-b)} +{len(b-a)}")
        s.want = now
    def key(s): return (TL,) + tuple(sorted((h.uid, h.entries[h.cursor - 1].seq if h.cursor else 0) for h in runtime.reg().histories.values()))
    def person(s, f):
        before = steps()
        try: f()
        except Exception as e: s.r["err"] += 1; s.r["notes"].append(f"{f.__name__} {e!r}"[:120])
        for x in (*D().objects, *D().scenes, *D().materials, *D().worlds, *D().node_groups): x.update_tag()
        C().view_layer.update(); wait(0.3); datarec.finish_operation(f.__name__); wait()
        s.want = steps(); s.r["did"] += s.want != before; s.truth[s.key()] = fp()
    def place(s, what):
        k = s.key()
        if k in s.truth:
            a, b = s.truth[k], fp()
            if a != b:
                s.r["wrong"] += 1
                s.r["notes"].append(f"{what} WRONG " + "; ".join(f"{n}.{m} {str(a[n].get(m))[:70]} -> {str(b[n].get(m))[:70]}" if isinstance(a[n], dict) else f"{n} {a[n]} -> {b[n]}"[:140]
                    for n in a for m in (sorted({*a[n], *b[n]}) if isinstance(a[n], dict) else [0]) if (a[n].get(m) != b[n].get(m) if isinstance(a[n], dict) else a[n] != b[n]))[:300])
        else: s.truth[k] = fp()
    def slide(s, p=None):
        if TL == "global":
            n = nplaces(); p = R.choice([0, 0, n, R.randint(0, n), R.randint(0, n)]) if p is None else p(n); what = f"g{p}/{n}"; runtime.global_goto(C(), p)
        else:
            hs = sorted((h for h in runtime.reg().histories.values() if h.entries), key=lambda h: h.uid)
            if not hs: return
            h = R.choice(hs + [h for h in hs if isinstance(idmap.find(h.members[0]), bpy.types.Scene)] * 3); n = len(h.entries)
            p = R.choice([0, 0, n, R.randint(0, n)]) if p is None else p(n); x = idmap.find(h.members[0]); what = f"{x.name if x else 'gone'} {p}/{n}"
            runtime._goto_history(h, p, True)
        s.place(what); s.look(what); s.place(what + " after a look")
    def end(s):
        if TL == "global": runtime.global_goto(C(), nplaces())
        else:
            for _ in (1, 2):
                for h in sorted(runtime.reg().histories.values(), key=lambda h: not isinstance(idmap.find(h.members[0]) if h.members else None, bpy.types.Scene)):
                    if h.cursor < len(h.entries): runtime._goto_history(h, len(h.entries), True)
        s.look("end")
    def file(s, path):
        bpy.ops.wm.save_as_mainfile(filepath=path, compress=True); s.look("save")
        bpy.ops.wm.open_mainfile(filepath=path); prefs.FORCE["record_scope"] = "EVERYTHING"; s.look("open")

from hindsight.core.history import History
from hindsight.core.types import MISSING
ROWS = os.environ.get("HS_ROWS"); NOW = {"slide": "-", "person": "", "seed": 0, "phase": ""}
WHO = {}
def short(v): return "MISSING" if v is MISSING else re.sub("[0-9a-f]{12,}", lambda m: m[0][:6], repr(v))[:int(os.environ.get("HS_LONG", 260))]
def namepath(p): return re.sub(r"[0-9a-f]{16,}", "#", str(p))
def nm(u): x = idmap.find(u); return f"{type(x).__name__}:{x.name}" if x is not None else f"gone:{u[:6]}"
def row(who, h, step, n):
    recs = getattr(step, "records", None) or []
    ch = [(r.adapter, namepath(p), short(o), short(w)) for r in recs for p, (o, w) in r.changes.items()]
    kinds = sorted({f"{a}/{p.split(':')[0] if p[:1] != '@' else p[:p.find('#')] if '#' in p else p}{'+' if o == 'MISSING' else '-' if w == 'MISSING' else '~'}" for a, p, o, w in ch})
    if ROWS: open(ROWS, "a", encoding="utf8").write(json.dumps(dict(v=V, mode=MODE, seed=NOW["seed"], slide=NOW["slide"], phase=NOW["phase"], person=NOW["person"], who=who, on=nm(h.members[0]) if h.members else "?",
        label=getattr(step, "label", ""), n=n, kinds=kinds, mesh=bool(getattr(step, "channels", None)), ch=ch[:12])) + "\n")
_push, _trunc, IN = History.push, History.truncate_future, [0]
def push(self, step):
    IN[0] += 1
    try: d = _push(self, step)
    finally: IN[0] -= 1
    if d or not NOW["person"]: row("commit", self, step, len(d))
    return d
def trunc(self):
    d = _trunc(self)
    if d and not IN[0]: row("truncate", self, None, len(d))
    return d
History.push, History.truncate_future = push, trunc
_slide, _person, _file, _end, _place = Ev.slide, Ev.person, Ev.file, Ev.end, Ev.place
import zlib
def place3(s, what):
    NOW["slide"] = what.replace(" after a look", ""); k = s.key(); had = k in s.truth; w = s.r["wrong"]; now = fp()
    _place(s, what); look = what.endswith(" after a look")
    ch = "; ".join(f"{n}.{m} {str(PRE[0][n].get(m))[:60]} -> {str(now[n].get(m))[:60]}" if isinstance(now[n], dict) else f"{n} {PRE[0][n]} -> {now[n]}"[:120]
        for n in now for m in (sorted({*now[n], *PRE[0][n]}) if isinstance(now[n], dict) else [0]) if (now[n].get(m) != PRE[0][n].get(m) if isinstance(now[n], dict) else now[n] != PRE[0][n]))[:300] if look and PRE[0] != now else ""
    PRE[0] = now
    s.r.setdefault("pl", []).append([what, zlib.crc32(repr(k).encode()), int(had), s.r["wrong"] - w, ch, zlib.crc32(json.dumps(now, sort_keys=True).encode())])
PRE = [None]
def person3(s, f):
    NOW["person"] = f.__name__; b, n = fp(), steps()
    try: _person(s, f)
    finally: NOW["person"] = ""
    if fp() != b and steps() == n: s.r["missed"] = s.r.get("missed", 0) + 1; s.r["notes"].append(f"MISSED {f.__name__}")
def file3(s, p): NOW["phase"] = "file"; _file(s, p); NOW["phase"] = ""
def end3(s):
    NOW["slide"] = "end"; _end(s)
Ev.place, Ev.person, Ev.file, Ev.end = place3, person3, file3, end3
os.makedirs(DIR, exist_ok=True)
for seed in range(S0, S0 + N):
    NOW.update(seed=seed, slide="-", person="", phase=""); R.seed(seed); IDS.seed(seed + (10**6 if MODE == "back" else 0)); K[0] = 0; H.fresh(); builtins.HS_HITS = []
    path = f"{DIR}/{TL}_{seed}.blend"; prefs.FORCE["record_scope"] = "EVERYTHING"
    if MODE == "back":
        bpy.ops.wm.open_mainfile(filepath=path); prefs.FORCE["record_scope"] = "EVERYTHING"; upd()
        e = Ev(seed); e.want = steps(); e.truth[e.key()] = fp()
        for i in range(2):
            e.slide(lambda n: 0); e.file(path + ".b.blend"); e.end(); e.person(ob_move); e.slide(lambda n: n // 2); e.slide(); e.end()
    else:
        H.make_mesh(8, name="O"); H.make_mesh(8, name="S"); C().view_layer.update()
        NOW["person"] = "setup"; L.track_all(); datarec.finish_operation("set up"); wait()
        C().scene.hindsight.use_global = TL == "global"; NOW["person"] = ""
        e = Ev(seed)
        for i in range(30):
            x = R.random()
            if x < .68 or MODE == "make": e.person(R.choice(DO))
            elif x < .92: e.slide(); (R.random() < .75) and e.end()
            else: e.file(path)
        if MODE == "make": e.file(path)
        else: e.slide(lambda n: 0); e.file(path); e.end()
    e.r["steps"] = sum(map(len, e.want.values())); hh = builtins.HS_HITS; e.r["hits"] = {k: hh.count(k) for k in sorted(set(hh))}
    print("RESULT " + json.dumps(e.r), flush=True)
sys.stdout.flush(); os._exit(0)
