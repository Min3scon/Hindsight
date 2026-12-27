"""fx_table.py VERSIONTAG TREE SEEDS KIND...  (tree folder t/TREE beside this file, or HS_W / HS_BASE in the lab: TREE = new|base).
One RESULT line per kind: runs with changed steps in the session / after a reopen; what is there before the deletion: whole, away, PART."""
import os, sys, json, time, uuid, random, traceback
H0 = os.path.dirname(os.path.abspath(__file__)); tree, seeds = sys.argv[1], int(sys.argv[2])
root = os.environ.get({"new": "HS_W", "base": "HS_BASE"}.get(tree, "-")) or os.path.join(H0, "t", tree)
sys.path.insert(0, root)
OUT = os.environ.get("HS_OUT") or os.path.join(H0, "out"); os.makedirs(OUT, exist_ok=True)
import bpy, hindsight
from tests import t1_gate_lib as L
import importlib.util
sp = importlib.util.spec_from_file_location("cbt", os.path.join(os.environ.get("HS_W") or os.path.join(H0, "t", "new"), "tests", "test_bl_comeback_data.py"))
T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import runtime, datarec
assert os.path.normcase(os.path.abspath(hindsight.__file__)).startswith(os.path.normcase(os.path.abspath(root))), hindsight.__file__
D, C, ob, V = bpy.data, bpy.context, T.ob, "%d.%d" % bpy.app.version[:2]
def tick():
    for _ in range(6): runtime._tick_once(); datarec.tick(); time.sleep(0.06)
def look():
    s = T.look()
    for o in D.objects:
        d = o.data
        if o.type == "MESH":
            s[o.name]["attrs"] = sorted((a.name, a.data_type, a.domain, [round(getattr(x, "value"), 4) for x in a.data]) for a in d.attributes if a.data_type == "FLOAT" and not a.name.startswith("."))
            s[o.name]["normals"] = d.has_custom_normals and [T._r(n.vector) for n in d.corner_normals]
            s[o.name]["groups"] = [(g.name, g.lock_weight) for g in o.vertex_groups]
        if d is not None: s[o.name]["note"] = d.get("note")
    return json.loads(json.dumps(s))
def steps(): return {str((u, e.seq)): str((e.target, repr(e.meta))) for u, h in runtime.reg().histories.items() for e in h.entries}
def link(o): C.scene.collection.objects.link(o)
def arm(): bpy.ops.object.armature_add(); C.active_object.name = "X"
def two(): arm(); link(D.objects.new("Y", ob("X").data))
def scenes(): two(); D.scenes.new("Two").collection.objects.link(ob("Y")); C.scene.collection.objects.unlink(ob("Y")); datarec.set_tracked(D.scenes["Two"], True); datarec.set_tracked(ob("Y"), True)
def attr():
    a = ob("A").data.attributes.new("mine", "FLOAT", "POINT"); a.data.foreach_set("value", [0.5] * len(a.data))
def mats():
    for n in ("Red", "Blue"): ob("A").data.materials.append(D.materials.new(n))
def groups(): ob("A").vertex_groups.new(name="G").add([0, 1, 2], 0.5, "REPLACE"); ob("A").vertex_groups.new(name="Empty").lock_weight = True
def shared(): b = T.cube("B", 9.0); b.data = ob("A").data
def cam(): link(D.objects.new("X", D.cameras.new("Cam"))); C.scene.camera = ob("X")
K = {"plain": (T.nothing, "A"), "keys": (T.keys, "A"), "drivenkeys": (lambda: T.drive(T.keys(), 'key_blocks["Key 1"].value'), "A"),
     "groups": (groups, "A"), "attributes": (attr, "A"), "normals": (lambda: ob("A").data.normals_split_custom_set([(0, 0, 1)] * 24), "A"),
     "materials": (mats, "A"), "property": (lambda: ob("A").data.__setitem__("note", 7), "A"), "shared": (shared, "A"), "sharedkeys": (lambda: (T.keys(), shared()), "A"),
     "rig": (arm, "X"), "tworigs": (two, "X"), "rigs2scenes": (scenes, "X"), "camera": (cam, "X"),
     "curve": (lambda: T._other(bpy.ops.curve.primitive_bezier_curve_add, lambda d: None)(), "X"),
     "light": (lambda: T._other(lambda: bpy.ops.object.light_add(type="SPOT"), lambda d: None)(), "X"), "hair": (T._hair, "X")}
def begin(setup, name):
    L.fresh_scene()
    for sc in D.scenes[1:]: D.scenes.remove(sc)
    for o in list(D.objects): D.objects.remove(o)
    T.cube("A"); T.cube("Z", 5.0); setup(); L.track_all(); L.tick_like("baseline"); tick(); seen = [(L.max_seq(), look())]
    for label, fn in (T.move("Z"), T.move(name), T.remove_data(name), T.move("Z")):
        fn(); L.tick_like(label); tick(); seen.append((L.max_seq(), look()))
    return seen
def walk(seen):
    before, bad, st, had = steps(), [], [], set()
    for i in [3, 2, 1, 0, 1, 2, 3, 4] * 2:
        L.goto_after(seen[i][0]); tick(); now, want = look(), seen[i][1]
        if i < 3:
            gone = sorted(set(want) - set(now)); dif = T._diff(want, now)
            had.add("whole" if not dif else "away" if gone and all(x.split(":")[0] in gone + ["camera"] for x in dif) else "PART"); bad += dif if had - {"whole", "away"} else []
        now = steps(); st += [f"at {i}: {k} {before.get(k, 'NONE')[:90]} -> {now.get(k, 'NONE')[:90]}" for k in {**before, **now} if before.get(k) != now.get(k)]
    return st, had, bad
for k in sys.argv[3:]:
    n, h, first, err = [0, 0, 0], [set(), set(), set()], "", ""
    for seed in range(seeds):
        try:
            r = random.Random(seed); uuid.uuid4 = lambda: uuid.UUID(int=r.getrandbits(128), version=4)
            for x in 0, 1, 2:          # in the session; reopened at once; walked, then reopened
                seen = begin(*K[k])
                if x == 2: walk(seen)
                if x: p = os.path.join(OUT, f"{V}-{tree}-{k}.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); tick()
                st, had, bad = walk(seen); n[x] += bool(st); h[x] |= had; first = first or (st + bad + [""])[0]
        except Exception: err = traceback.format_exc()[-200:].replace("\n", " | ")
    print("RESULT", V, tree, k, f"steps changed {n[0]},{n[1]},{n[2]} of {seeds}; session {'+'.join(sorted(h[0]))}; reopened {'+'.join(sorted(h[1]))}; walked+reopened {'+'.join(sorted(h[2]))}", err, first[:170], flush=True)
print("ALLDONE", hindsight.__file__, flush=True); os._exit(0)
