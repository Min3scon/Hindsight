"""jc3_play.py TREE OUT acts|eve [SEED] : plays on the product in t/TREE (PYTHONPATH set by jc3_run.py). One JSON line per play in OUT."""
import os, sys, json, random, tempfile, traceback, zlib
os.environ["BROWSER"] = "cmd /c rem %s"
TREE, OUT, WHAT = sys.argv[1:4]
SEED = int(sys.argv[4]) if len(sys.argv) > 4 else 0
import bpy, hindsight
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime, datarec, idmap, prefs
ROOT = os.path.dirname(os.path.abspath(__file__))
assert os.path.normcase(hindsight.__file__).startswith(os.path.normcase(os.path.join(ROOT, "t", TREE))), hindsight.__file__
D, C = bpy.data, bpy.context
CLOCK = [100.0]
SAID = set()
datarec._now = lambda: CLOCK[0]
RND = random.Random(SEED)
for mod in (idmap,):            # the same ids on every tree
    for n in ("uuid4", "token_hex"):
        if hasattr(mod, n): setattr(mod, n, (lambda k=8: "%032x" % RND.getrandbits(128)))
import uuid, secrets
uuid.uuid4 = lambda: uuid.UUID(int=RND.getrandbits(128), version=4)
secrets.token_hex = lambda k=16: "%0*x" % (2 * k, RND.getrandbits(8 * k))


def tick():
    for _ in range(3):
        CLOCK[0] += 1.0
        C.view_layer.update(); runtime._tick_once(); datarec.tick()
r3 = lambda v: [round(float(x), 3) for x in v]
crc = lambda b: zlib.crc32((np.round(np.asarray(b, np.float32), 2) + 0.0).tobytes())
def co(vs):
    a = np.empty(len(vs) * 3, np.float32); vs.foreach_get("co", a); return [len(vs), crc(a + 0.0)]
def curves(x):
    ad = getattr(x, "animation_data", None)
    if ad is None: return None
    a = ad.action; sl = getattr(ad, "action_slot", None)
    fcs = [] if a is None else a.fcurves if hasattr(a, "fcurves") else [f for l in a.layers for s in l.strips for b in s.channelbags if b.slot == sl for f in b.fcurves]
    return [sorted([f.data_path, f.driver.expression, [t.id.name if t.id else None for v in f.driver.variables for t in v.targets]] for f in ad.drivers),
            sorted([f.data_path, [r3(k.co) for k in f.keyframe_points]] for f in fcs)]
def tree(nt):
    return [sorted([n.name, getattr(getattr(n, "node_tree", None), "name", None)] for n in nt.nodes), sorted(round(n.outputs[0].default_value, 3) for n in nt.nodes if n.type == "VALUE"), curves(nt)]
def one(o):
    d, out = o.data, {"loc": r3(o.location), "data": o.data.name if o.data else None, "drv": curves(o)}
    if o.type == "MESH":
        k = d.shape_keys
        out.update(co=co(d.vertices), vg=[g.name for g in o.vertex_groups], prop=d.get("p"), mats=[m.name if m else None for m in d.materials],
                   sk=k and [[b.name, round(b.value, 3), co(b.data)] for b in k.key_blocks], skd=k and curves(k))
    if o.type == "ARMATURE": out.update(pose=[[b.name, r3(b.location), [c.name for c in b.constraints]] for b in o.pose.bones], bones=len(d.bones))
    return out
def look():
    out = {"ob " + o.name: one(o) for s in D.scenes for o in s.objects}
    for s in D.scenes: out["sc " + s.name] = [sorted(o.name for o in s.objects), s.camera.name if s.camera else None]
    used = {n.node_tree.name for m in D.materials if m.node_tree for n in m.node_tree.nodes if getattr(n, "node_tree", None)}
    for m in D.materials:
        if m.node_tree: out["mat " + m.name] = tree(m.node_tree)
    for g in D.node_groups: out[("grp " if g.name in used else "idle ") + g.name] = tree(g)
    return json.loads(json.dumps(out))
def steps():
    out = {}
    for u, h in runtime.reg().histories.items():
        for e in h.entries:
            m = dict(e.meta); x = m.get("extra")
            if isinstance(x, dict): m["extra"] = {k: v for k, v in x.items() if k != "_snapshots"}
            out[e.seq] = zlib.crc32(repr((e.target, m)).encode())
    return out
S = lambda n: D.objects.get(n)
def link(o): C.scene.collection.objects.link(o); return o
def mode(o, m):
    if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    H.enter(o, m)
def stroke(n, seed=1):
    o = S(n); mode(o, "SCULPT"); H.fake_stroke(o, seed, n=30); runtime.commit(o); mode(o, "OBJECT"); return "own"
def move(n): S(n).location.x += 1
def dup(a, b): c = S(a).copy(); c.name = b; link(c)
def dele(*ns):
    for n in ns:
        d = S(n).data; D.objects.remove(S(n))
        if d is not None and d.users == 0: D.batch_remove([d])
def rig():
    a = D.armatures.new("Arm"); r = link(D.objects.new("X", a)); mode(r, "EDIT"); b = a.edit_bones.new("Bone"); b.tail = (0, 0, 1); mode(r, "OBJECT")
def keys(n):
    o = S(n); o.shape_key_add(name="Basis"); k = o.shape_key_add(name="K"); k.data[0].co.z += .7
def drive(n):
    f = S(n).data.shape_keys.driver_add('key_blocks["K"].value').driver; v = f.variables.new(); v.name, v.type = "x", "TRANSFORMS"
    v.targets[0].id, v.targets[0].bone_target, v.targets[0].transform_space = S("X"), "Bone", "LOCAL_SPACE"; f.expression = "0.25 + x"
def pose(v): S("X").pose.bones["Bone"].location.x = v
def paint(n, m):
    x = D.materials.get(m) or D.materials.new(m); x.use_nodes = True; S(n).data.materials.append(x)
def group(g, v=.3):
    t = D.node_groups.new(g, "ShaderNodeTree"); n = t.nodes.new("ShaderNodeValue"); n.outputs[0].default_value = v
def put(m, g): n = D.materials[m].node_tree.nodes.new("ShaderNodeGroup"); n.node_tree = D.node_groups[g]
def unput(m, g):
    t = D.materials[m].node_tree
    for n in [n for n in t.nodes if getattr(n, "node_tree", None) == D.node_groups[g]]: t.nodes.remove(n)
val = lambda g: next(n for n in D.node_groups[g].nodes if n.type == "VALUE").outputs[0]
def key(g, v, f=1): val(g).default_value = v; val(g).keyframe_insert("default_value", frame=f)
def num(g, v): val(g).default_value = v
def cp(a, b): c = D.node_groups[a].copy(); c.name = b; ad = c.animation_data; ad and ad.action and setattr(ad, "action", ad.action.copy())
def reads(g, n):
    f = val(g).driver_add("default_value").driver; v = f.variables.new(); v.name = "k"; v.targets[0].id_type = "KEY"; v.targets[0].id = S(n).data.shape_keys; v.targets[0].data_path = 'key_blocks["K"].value'; f.expression = "k + 1"
def cam(n="Cam"): C.scene.camera = link(D.objects.new(n, D.cameras.new(n)))
def second():
    s = D.scenes.get("Two") or D.scenes.new("Two"); [s.collection.objects.link(o) for o in C.scene.objects if o.name not in s.collection.objects]; datarec.set_tracked(s, True)
def prop(n, v): S(n).data["p"] = v
def drop(g): D.node_groups.remove(D.node_groups[g])
def dropmat(m): D.materials.remove(D.materials[m])
F = dict(stroke=stroke, move=move, dup=dup, dele=dele, rig=rig, keys=keys, drive=drive, pose=pose, paint=paint, group=group, put=put, unput=unput, key=key, num=num, cp=cp, reads=reads, cam=cam, second=second, prop=prop, drop=drop, dropmat=dropmat)
G = "paint A M|group G|put M G|key G .3|"
ACTS = {
 "91 no group at all": "dup A B|stroke B 1|stroke A 2|dele A|stroke B 3|move Z",
 "92 no stroke through the copy": "dup A B|stroke A 2|dele A|stroke B 3|move Z",
 "93 owner deleted, no stroke after": "dup A B|stroke B 1|dele A|move Z",
 "1 copy+keyed group, both deleted": G + "dup A B|stroke A 1|stroke B 2|cp G H|put M H|key H .8|dele A B|move Z",
 "2 rig drives linked key, both gone": "keys A|dup A B|rig|drive A|pose .5|stroke B 3|dele X|dele A B|move Z",
 "3 group only of a deleted mesh": G + "stroke A 1|dele A|dropmat M|drop G|move Z",
 "4 only user gone, number typed": G + "unput M G|dele A|num G .77|move Z|num G .66",
 "5 two scenes share it": G + "dup A B|second|stroke B 2|cp G H|put M H|dele A B|move Z",
 "6 owner gone, copy goes on": G + "dup A B|stroke A 1|dele A|stroke B 2|prop B 5|key G .6|dele B|move Z",
 "7 group reads a linked key": "keys A|dup A B|" + G.replace("key G .3|", "") + "reads G A|stroke B 2|stroke A 3|dele B A|move Z",
 "8 camera, rig, copy": "cam|rig|dup A B|stroke B 1|dele Cam X|stroke A 2|dele A B|num2|move Z".replace("num2|", ""),
 "9 copy, group missing, stroke": G + "dup A B|stroke B 1|unput M G|drop G|stroke A 2|dele A|stroke B 3|move Z",
 "10 idle copy of a group, linked keys": G + "keys A|dup A B|cp G H|stroke B 1|key H .5|dele A|num H .9|dele B|num H .4|move Z",
}
def evening(seed):
    r, ops, n = random.Random(seed), "keys A|dup A B|rig|drive A|" + G + "cam", [0]
    ops = ops.split("|")
    pool = ["stroke A", "stroke B", "stroke Z", "stroke C", "move A", "move B", "move Z", "dup B C", "dup A B", "dele A", "dele B", "dele A B", "dele C", "dele X", "dele Cam", "rig", "cam", "drive A", "pose", "num G", "num H",
            "key G", "key H", "cp G H", "put M H", "put M G", "unput M G", "unput M H", "drop H", "prop A", "prop B", "reads H B", "second", "keys Z", "paint Z M", "copyZ"]
    while len(ops) < 60:
        n[0] += 1; o = r.choice(pool)
        ops.append(o + f" {n[0]}" if o.startswith(("stroke", "prop")) else o + f" {r.random():.2f}" if o.startswith(("num", "key ", "pose")) else "dup Z A" if o == "copyZ" else o)
    return "|".join(ops)
def fits(op, a):        # the act can be done now (else it's left out, on every tree alike as long as they show the same)
    if op in ("dup",) and S(a[1]): return False
    if op == "rig" and S("X") or op == "cam" and S("Cam") or op == "cp" and a[1] in D.node_groups or op == "keys" and S(a[0]).data.shape_keys: return False
    if op == "drive" and curves(S("A").data.shape_keys): return False
    return True
def do(op, seen):
    w = op.split(); a = [float(x) if x.replace(".", "").isdigit() and "." in x else int(x) if x.isdigit() else x for x in w[1:]]
    m0, s0 = L.max_seq(), set(steps())
    try:
        if not fits(w[0], a): return
        F[w[0]](*a)
    except (AttributeError, KeyError, ValueError, StopIteration, TypeError, ReferenceError) as e:
        if WHAT == "acts": seen.append([op, L.max_seq(), look(), False, "CAN'T " + repr(e)[:60]])
        return
    C.view_layer.update(); L.tick_like(op); tick()
    seen.append([op, L.max_seq(), look(), len(set(steps()) - s0), ""])
def diff(a, b): return [k for k in {**a, **b} if a.get(k) != b.get(k) and not k.startswith("idle ")]
def jump(seen, i, st, res):
    C.scene.hindsight.use_global = True
    try: L.goto_after(seen[i][1])
    except Exception as e: res["raised"].append(f"{i} {e!r:.120}")
    tick(); now = steps()
    res["made"] |= set(now) - set(st); res["cut"] |= set(st) - set(now); res["changed"] |= {k for k in now if k in st and now[k] != st[k]}
    if os.environ.get("JC3_ONLY"):
        g = look()
        for k in diff(seen[i][2], g):
            a, b = seen[i][2].get(k), g.get(k)
            f = [(x, a.get(x), b.get(x)) for x in {**a, **b} if a.get(x) != b.get(x)] if isinstance(a, dict) and isinstance(b, dict) else [a, b]
            m = f"{k}: was {f}"
            if (i, m) not in SAID: SAID.add((i, m)); open(OUT + ".say", "a").write(f"at {i} {m}"[:230] + chr(10))
    for k in diff(seen[i][2], look()): res["wrong"].setdefault(str(i), set()).add(k)
def walk(seen, res, twice=True):
    st, n = steps(), len(seen); way = list(range(n))[::-1] + list(range(n))
    for i in way * (2 if twice else 1) + [0, n - 1] * 2: jump(seen, i, st, res)
def per_object(res, tell):      # Record everything off: each object's own slider, its own look at each place
    C.scene.hindsight.use_global = False; st = steps()
    for n in [o.name for o in C.scene.objects if o.type == "MESH"]:
        o = S(n); mode(o, "OBJECT"); h = runtime.history_of(o)
        if h is None: continue
        k = len(h.entries)
        for i in list(range(k + 1))[::-1] * 1 + list(range(k + 1)):
            runtime.goto(C, i); tick()
            at = h.entries[i - 1].seq if i else -1
            if at in tell and n in tell[at] and tell[at][n] != one(S(n)).get("co"): res["wrong"].setdefault(f"own {n}", set()).add(at)
    now = steps(); res["made"] |= set(now) - set(st); res["cut"] |= set(st) - set(now); C.scene.hindsight.use_global = True
def play(name, text, everything=True, twice=True):
    L.fresh_scene(); CLOCK[0] += 50
    for o in list(D.objects): D.objects.remove(o)
    H.make_mesh(200, name="A"); H.make_mesh(200, name="Z", location=(5, 0, 0)); RND.seed(SEED); L.track_all()
    if not everything: prefs.FORCE["record_scope"] = next(i[0] for i in prefs.RECORD_SCOPE_ITEMS if i[0] != "EVERYTHING")
    C.scene.hindsight.use_global = everything; L.tick_like("baseline"); tick()
    seen, res = [["start", L.max_seq(), look(), 0, ""]], {k: set() for k in ("made", "cut", "changed")}; res.update(wrong={}, raised=[]); tell = {}
    def go(op):
        n = len(seen); do(op, seen)
        if len(seen) > n:
            for o in D.objects:
                if o.type == "MESH": tell.setdefault(seen[-1][1], {})[o.name] = one(o)["co"]
    f = lambda: walk(seen, res, twice) if everything else per_object(res, tell)
    for op in text.split("|"): go(op)
    f(); p = os.path.join(tempfile.gettempdir(), f"jc3_{TREE}_{os.getpid()}.blend"); st = steps()
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); tick(); now = steps()
    res["made"] |= set(now) - set(st); res["cut"] |= set(st) - set(now)
    if everything: jump(seen, max(0, len(seen) - 3), now, res)      # stands in the past, looked at, and back to the end before working on
    if everything: jump(seen, len(seen) - 1, now, res)
    first = len(seen); go("move Z"); go("stroke Z 77"); f()
    alive = set(steps()); os.remove(p)
    return dict(tree=TREE, play=name, all=everything, ops=[[s[0], s[1], s[3], s[1] in alive or i == 0, s[4]] for i, s in enumerate(seen)], after=[s[3] for s in seen[first:]],
                **{k: sorted(res[k]) for k in ("made", "cut", "changed")}, wrong={k: sorted(v) for k, v in res["wrong"].items()}, raised=res["raised"][:4])
def out(d): open(OUT, "a").write(json.dumps(d) + "\n")
if WHAT == "acts":
    for name, text in ACTS.items():
        if os.environ.get("JC3_ONLY") and name.split()[0] not in os.environ["JC3_ONLY"].split(","): continue
        for everything in (True, False):
            open(OUT + ".at", "w").write(f"{name} {everything}")
            try: out(play(name, text, everything))
            except Exception: out(dict(tree=TREE, play=name, all=everything, error=traceback.format_exc()[-500:]))
else:
    try: out(play(f"evening {SEED}", evening(SEED), True, False))
    except Exception: out(dict(tree=TREE, play=f"evening {SEED}", all=True, error=traceback.format_exc()[-500:]))
out(dict(tree=TREE, done=True, file=hindsight.__file__)); sys.stdout.flush(); os._exit(0)
