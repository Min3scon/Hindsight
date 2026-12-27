"""j4_play.py TREE pair NAME SEED | TREE price : one tree plays acts that need two or three of the joined cures at once.
After every jump, undo, save and opening the product's timer runs; WHICH steps exist, what they hold and what the scene shows are compared."""
import hashlib, json, os, statistics, sys, tempfile, time
W, mode, *a = sys.argv[1:]
sys.path[:0] = [W]
import bpy, hindsight, tests
import numpy as np
tests.__path__.append(os.environ["HS_W"] + "/tests")        # (the base has no test_bl_group_copied)
import tests.harness as H
import tests.test_bl_group_copied as G
from hindsight.bl import datarec, prefs, runtime
assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
D, C, O = bpy.data, bpy.context, bpy.ops


def dig(x):
    if isinstance(x, dict): return sorted((str(k), dig(v)) for k, v in x.items())
    if isinstance(x, (list, tuple)): return [dig(v) for v in x]
    if isinstance(x, np.ndarray): return hashlib.md5(x.tobytes()).hexdigest()
    return repr(x)


def steps():
    return {(h.uid, e.seq): hashlib.md5(repr([(type(r).__name__, dig(getattr(r, "changes", None) or {})) for r in (e.step or h.step(i)).records]).encode()).hexdigest()
            for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


def co(me):
    x = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", x)
    return hashlib.md5(np.round(x, 4).tobytes()).hexdigest()[:8]


def keys(g):        # a keyed value: its keys (the number shown waits for Blender's next frame)
    from hindsight.bl.adapters import animation
    ad = g.animation_data
    if not (ad and ad.action): return round(g.nodes["Value"].outputs[0].default_value, 3)
    fc = [c for l in getattr(ad.action, "layers", ()) for st in l.strips for b in st.channelbags if b.slot_handle == ad.action_slot_handle for c in b.fcurves] or list(getattr(ad.action, "fcurves", ()))
    return [(round(k.co[0], 2), round(k.co[1], 3)) for c in fc for k in c.keyframe_points]


def view():
    obs = {n: (round(o.location.z, 3), co(o.data), [(s.material.name, G.in_tree(s.material.node_tree)) for s in o.material_slots if s.material])
           for n in "OPB" if (o := C.scene.objects.get(n))}
    vals = {g.name: keys(g) for g in D.node_groups if g.users > g.use_fake_user and "Value" in g.nodes and g.nodes["Value"].type == "VALUE"}
    pics = {i.name: (os.path.basename(i.filepath.replace("\\", "/")), os.path.exists(bpy.path.abspath(i.filepath))) for i in D.images if i.source == "FILE" and i.users}
    return json.loads(json.dumps([obs, vals, pics]))


def look():
    if os.environ.get("HS_PREVIEWS"):
        for c in (D.materials, D.images):
            for i in c: i.preview_ensure()
    G.look()


if mode == "pair":
    name, seed = a[0], int(a[1])
    T = tempfile.mkdtemp(); os.makedirs(T + "/pics"); os.makedirs(T + "/one"); os.makedirs(T + "/two")
    im = D.images.new("tmp", 4, 4); im.filepath_raw, im.file_format = T + "/pics/a.png", "PNG"; im.save()
    G.start(seed)
    O.ed.undo_push(message="Original")
    shot, out = {G.count(): view()}, {"made": 0, "cut": 0, "changed": 0, "wrong": 0, "nostep": 0, "unjudged": 0}
    log = []

    def pos():
        s = runtime.scrub_info(C)
        return s["pos"] if s else G.count()

    def check(where, was):
        now = steps()
        for k, v in (("made", len(now.keys() - was.keys())), ("cut", len(was.keys() - now.keys())), ("changed", sum(was[x] != now[x] for x in was.keys() & now.keys()))):
            out[k] += v
            if v: log.append((where, k, v))
        p, v = pos(), view()
        if p not in shot: out["unjudged"] += 1
        elif v != shot[p]:
            out["wrong"] += 1
            log.append((where, "wrong at", p, [(x, y) for x, y in zip(v, shot.get(p) or [None] * 3) if x != y][:1]))

    def act(f):
        was = steps(); f(); C.view_layer.update()
        O.ed.undo_push(message="act")
        datarec.finish_operation("act"); look()
        now = steps()
        if not now.keys() - was.keys(): out["nostep"] += 1; log.append((f.__name__, "no step"))
        if was.keys() - now.keys(): out["cut"] += len(was.keys() - now.keys()); log.append((f.__name__, "cut"))
        shot[G.count()] = view()

    def jump(k):
        was = steps(); runtime.global_goto(C, k); look(); check("jump %d" % k, was)

    def walk():
        n = G.count()
        for k in (n - 1, n - 2, n, max(1, n - 4), n): jump(k)

    def undo(redo=False):
        was = steps(); getattr(O.ed, "redo" if redo else "undo")(); C.view_layer.update(); look(); check("redo" if redo else "undo", was)

    def save(where):
        was = steps(); O.wm.save_as_mainfile(filepath=f"{T}/{where}/x.blend"); look(); check("save " + where, was)

    def reopen():
        was = steps(); O.wm.open_mainfile(filepath=bpy.data.filepath); prefs.FORCE["record_scope"] = "EVERYTHING"
        O.ed.undo_push(message="Original"); look(); check("reopen", was)

    def pick(o):
        for x in C.view_layer.objects: x.select_set(x == o)
        C.view_layer.objects.active = o

    N = [0]
    def picture():
        D.materials["Paint"].node_tree.nodes["Tex"].image = D.images.load(T + "/pics/a.png")
    def inner():
        g = D.node_groups["Grp"]; g.nodes.new("ShaderNodeTexImage").image = D.images.load(T + "/pics/a.png")
    def linked():
        pick(D.objects["O"]); O.object.duplicate(linked=True); C.object.name = "B"
    def key():
        G.keyed()
    def copy():
        G.copy_of(D.node_groups, "Grp").name = "Copy"
        G.put(D.materials["Second"].node_tree, D.node_groups["Copy"])
    def typed():
        N[0] += 1; G.key("Copy", 0.77 + N[0], 1)
    def gone():
        D.objects.remove(D.objects["O"])
    def move():
        D.objects["P"].location.z += 1
    def stroke(n="B"):
        def stroked():
            N[0] += 1; o = D.objects[n]; pick(o); H.enter(o, "SCULPT"); H.fake_stroke(o, N[0], n=5); o.data.update(); runtime.commit(o); O.object.mode_set(mode="OBJECT")
        return stroked
    back = lambda: (undo(), undo(True), undo(), jump(G.count()))
    X = {"paths+undo": [picture, linked, stroke(), stroke("O"), walk, lambda: save("one"), lambda: save("two"), stroke(), back, reopen, walk, stroke(), back, walk, lambda: save("one"), reopen, walk],
         "paths+slider": [inner, key, copy, typed, move, walk, lambda: save("one"), lambda: save("two"), typed, back, reopen, walk, typed, back, walk, lambda: save("one"), reopen, walk],
         "undo+slider": [key, linked, copy, stroke(), typed, walk, back, stroke("O"), gone, walk, back, stroke(), typed, back, walk],
         "all": [picture, inner, key, linked, copy, stroke(), typed, walk, lambda: save("one"), stroke(), lambda: save("two"), back, reopen, walk, stroke("O"), typed, back, walk, gone, stroke(), back, walk, reopen, walk]}[name]
    ACTS = {"picture", "inner", "linked", "key", "copy", "typed", "gone", "move", "stroked"}
    for f in X:
        act(f) if f.__name__ in ACTS else f()
    print("PLAY", json.dumps({"n": len(steps()), "places": G.count(), **out, "log": log[:9]}), flush=True)
else:           # 500 objects with a history of their own: a stroke, a jump, an undo
    G.start(5)
    for i in range(500):
        me = D.meshes.new("m"); me.vertices.add(8)
        C.scene.collection.objects.link(D.objects.new("X%d" % i, me))
    G.L.track_all(); datarec.finish_operation("many"); G.look()
    for z in (1.0, 2.0):
        for o in D.objects: o.location.z = z
        C.view_layer.update(); O.ed.undo_push(message="move"); datarec.finish_operation("move"); G.look()
    hs, o = len([h for h in runtime.reg().histories.values() if h.entries]), D.objects["O"]
    t = lambda f: (time.perf_counter(), f(), time.perf_counter())
    ms = {"stroke": [], "jump": [], "undo": []}
    add = lambda k, f: ms[k].append((lambda r: (r[2] - r[0]) * 1000)(t(f)))
    C.view_layer.objects.active = o; H.enter(o, "SCULPT"); runtime.commit(o)
    for i in range(15):
        H.fake_stroke(o, i, n=5); add("stroke", lambda: runtime.commit(o))
    O.object.mode_set(mode="OBJECT"); G.look(); was, n = G.which(), G.count()
    for i in range(16):
        add("jump", lambda: (runtime.global_goto(C, n - 1 + i % 2), runtime._tick_once(), datarec.tick()))
    assert G.which() == was, "steps made or cut"
    for i in range(9):
        o = D.objects["O"]; o.location.x = i + 1; C.view_layer.update(); O.ed.undo_push(message="x"); datarec.finish_operation("x"); G.look()
        add("undo", lambda: (O.ed.undo(), C.view_layer.update(), runtime._tick_once(), datarec.tick())); G.look()
    print("ONE", json.dumps({"histories": hs, **{k: round(statistics.median(v), 3) for k, v in ms.items()}}), flush=True)
sys.stdout.flush(); os._exit(0)
