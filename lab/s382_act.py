"""s382_act.py TREE ACT do|reopen|price OUT: one act on one tree; which steps, what each place shows, which datablocks. RESULT lines."""
import os, sys, json, random, time, traceback, uuid
TREE, ACT, HOW, OUT = sys.argv[1:5]
sys.path[:0] = [TREE]
random.seed(382)
_r = random.Random(382 if HOW != "reopen" else 383)
uuid.uuid4 = lambda: uuid.UUID(int=_r.getrandbits(128), version=4)
import bpy
import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime
assert os.path.abspath(hindsight.__file__).startswith(os.path.abspath(TREE)), hindsight.__file__
import importlib.util
spec = importlib.util.spec_from_file_location("s382_t", os.environ["HS_W"] + "/tests/test_bl_comeback_data.py")
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
sys.path.pop(0)                                     # it put the product's tree first
C, D, O, ob = bpy.context, bpy.data, bpy.ops, T.ob
FILE = f"{OUT}/{ACT}.blend"
KINDS = [k for k in ("objects", "meshes", "curves", "armatures", "lights", "cameras", "lattices", "shape_keys", "actions",
                     "materials", "node_groups", "fonts", "collections", "scenes") if hasattr(D, k)]


def facts():
    out = T.look()
    out["markers"] = [(m.name, m.camera and m.camera.name) for m in C.scene.timeline_markers]
    out["scenes"] = {s.name: (sorted(o.name for o in s.objects), s.camera and s.camera.name) for s in D.scenes}
    for o in D.objects:
        s, d = out[o.name], o.data
        s["con"] = [(c.name, getattr(c, "target", None) and c.target.name, round(c.influence, 3)) for c in o.constraints]
        s["mods"] = [(m.name, getattr(m, "object", None) and m.object.name) for m in o.modifiers]
        s["library"] = bool(d and d.library)
        if o.type == "ARMATURE":
            s["pose"] = [(b.name, [round(x, 3) for r in b.matrix_basis for x in r],
                          [(c.name, getattr(c, "target", None) and c.target.name, round(c.influence, 3)) for c in b.constraints]) for b in o.pose.bones]
            s["bcolls"] = [(c.name, sorted(b.name for b in c.bones)) for c in d.collections]
        if o.type == "CURVE": s["pts"] = [[[round(x, 3) for x in p.co] for p in (q.bezier_points or q.points)] for q in d.splines]
        if o.type == "LATTICE": s["pts"] = [d.points_u, [[round(x, 3) for x in p.co_deform] for p in d.points]]
        if o.type == "FONT": s["text"] = (d.body, d.font and d.font.name)
        if o.type == "MESH" and d.shape_keys: s["key values"] = [(k.name, round(k.value, 3), k.slider_max) for k in d.shape_keys.key_blocks]
    return json.loads(json.dumps(out))


def blocks(): return {k: sorted(x.name for x in getattr(D, k)) for k in KINDS}
def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
def steps(): return {f"{u}|{e.seq}": f"{e.target} {e.meta!r}" for u, h in runtime.reg().histories.items() for e in h.entries}
def sel(*names):
    O.object.select_all(action="DESELECT")
    for n in names: ob(n).select_set(True)
    C.view_layer.objects.active = ob(names[0])
def delete(*names):
    def go(): sel(*names); O.object.delete()
    return "Delete " + names[0], go
def purge(): return "Purge", lambda: D.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
def undo(): return "Undo", lambda: O.ed.undo()
def add(name, data):
    o = D.objects.new(name, data); C.scene.collection.objects.link(o); return o
def scene2():
    s = D.scenes.get("S2") or D.scenes.new("S2"); return s


def arm():
    O.object.armature_add(); a = C.active_object; a.name = a.data.name = "Rig"
    O.object.mode_set(mode="EDIT"); e = a.data.edit_bones.new("Tip"); e.head, e.tail = (0, 0, 1), (0, 0, 2); e.parent = a.data.edit_bones[0]
    O.object.mode_set(mode="OBJECT")
    a.data.collections.new("Face").assign(a.data.bones["Tip"]); a.data["note"] = 5
    b = a.pose.bones["Tip"]; c = b.constraints.new("COPY_LOCATION"); c.target = ob("Z"); c.influence = 0.4
    T.drive(a, 'pose.bones["Tip"].constraints["Copy Location"].influence'); b.rotation_mode = "XYZ"
    ob("A").parent = a; ob("A").modifiers.new("Arm", "ARMATURE").object = a; ob("A").vertex_groups.new(name="Tip").add([0, 1], 0.7, "REPLACE")
def pose(): return "Pose", lambda: setattr(ob("Rig").pose.bones["Tip"], "rotation_euler", (0.5, 0.2, 0))
def cam():
    c = add("Cam", D.cameras.new("Cam")); c.data.lens = 85; C.scene.camera = c; m = C.scene.timeline_markers.new("M", frame=5); m.camera = c
def path():
    c = D.curves.new("P", "CURVE"); s = c.splines.new("BEZIER"); s.bezier_points.add(2); s.bezier_points[1].co = (3, 1, 0); c.use_path = True
    add("P", c); k = ob("A").constraints.new("FOLLOW_PATH"); k.target = ob("P"); ob("A").constraints.new("LIMIT_SCALE"); T.drive(c, "eval_time", "3.0")
def three():
    l = D.lattices.new("La"); l.points_u = 3; add("La", l); l.points[0].co_deform = (2, 2, 2); ob("A").modifiers.new("Lat", "LATTICE").object = ob("La")
    li = D.lights.new("Li", "SPOT"); li.energy = 77; add("Li", li); t = D.curves.new("Tx", "FONT"); t.body = "Hi"; t.font = D.fonts.load("<builtin>"); add("Tx", t)
def shared(flip, other_scene=False):
    def go():
        T.dressed(); b = D.objects.new("B", ob("A").data); (scene2() if other_scene else C.scene).collection.objects.link(b)
        for n, c in zip("AB", "ba" if flip else "ab"): ob(n)[idmap.UID_PROP] = c + "0" * 31
    return go
def both(): T.dressed(); scene2().collection.objects.link(ob("A"))
def lib():
    m = ob("A").data.copy(); m.name = "LM"; m.use_fake_user = True; p = OUT + "/lib.blend"; D.libraries.write(p, {m}); D.meshes.remove(m)
    with D.libraries.load(p, link=True) as (_f, t): t.meshes = ["LM"]
    add("LO", D.meshes["LM"])
def fake(): T.dressed(); ob("A").data.use_fake_user = True
def new_a(): return "New A", lambda: T.cube("A", 2.0)
rm, mv = T.remove_data, T.move
ACTS = {"keys": (T.dressed, mv("A"), rm("A"), mv("Z")), "armature": (arm, pose(), rm("Rig"), mv("Z")),
        "camera": (cam, mv("Cam"), delete("Cam"), purge(), mv("Z")), "path": (path, mv("P"), rm("P"), mv("Z")),
        "three": (three, mv("La"), rm("La"), rm("Li"), rm("Tx"), mv("Z")),
        "sharedone": (shared(0), mv("A"), delete("A"), mv("B"), rm("B"), mv("Z")), "sharedflip": (shared(1), mv("A"), delete("A"), mv("B"), rm("B"), mv("Z")),
        "purge": (T.dressed, mv("A"), delete("A"), purge(), mv("Z")), "undo": (T.dressed, mv("A"), delete("A"), undo(), delete("A"), mv("Z")),
        "onescene": (both, mv("A"), delete("A"), mv("Z")), "scenes": (shared(0, True), mv("A"), rm("A"), mv("Z")),
        "scenesflip": (shared(1, True), mv("A"), rm("A"), mv("Z")), "library": (lib, mv("LO"), ("Remove LM", lambda: D.batch_remove([D.meshes["LM"]])), mv("Z")),
        "samename": (fake, mv("A"), rm("A"), new_a(), mv("Z"))}


def diff(w, g, pre=""):
    if isinstance(w, dict) and isinstance(g, dict):
        return [x for k in sorted({*w, *g}) for x in diff(w.get(k), g.get(k), f"{pre}/{k}")]
    return [] if w == g else [f"{pre}: want {w!r:.900} got {g!r:.900}"]


def walk(seen, tag):
    before, wrong, blk = steps(), {}, {}
    n = len(seen)
    for i in [*range(n)][::-1] + [*range(1, n)] + [*range(n)][::-1] + [0, n - 1]:
        try: L.goto_after(seen[i][0]); tick(); got = facts()
        except Exception: got = {}; wrong[f"{i} raised {traceback.format_exc()[-200:]!r}"] = 1
        for x in diff(seen[i][1], got): wrong[f"at {i} {x}"] = 1
        for x in diff(seen[i][2], blocks()): blk[f"at {i} {x}"] = 1
    tick(); L.tick_like("after"); after = steps()
    ch = [k for k in {**before, **after} if before.get(k) != after.get(k)]
    print("RESULT", json.dumps({"act": ACT, "tag": tag, "steps": len(after), "changed": len(ch), "which": [str((before.get(k), after.get(k)))[:240] for k in ch[:2]],
                                "wrong": list(wrong), "blocks": list(blk), "hs": hindsight.__file__}), flush=True)


def start(setup):
    L.fresh_scene()
    for o in list(D.objects): D.objects.remove(o)
    T.cube("A"), T.cube("Z", 5.0); setup(); L.track_all(); tick(); L.tick_like("baseline")


if HOW == "do":
    setup, *ops = ACTS[ACT]; start(setup); O.ed.undo_push(message="start")
    seen = [[L.max_seq(), facts(), blocks()]]
    for label, fn in ops:
        fn()
        if label != "Undo": O.ed.undo_push(message=label)
        tick(); L.tick_like(label); row = [L.max_seq(), facts(), blocks()]
        if row[0] > seen[-1][0]: seen.append(row)
        else: print("NOSTEP", label)
    walk(seen, "walk"); L.goto_after(seen[1][0]); tick()
    json.dump(seen, open(FILE + ".json", "w")); O.wm.save_as_mainfile(filepath=FILE); os._exit(9)    # no clean end: as a kill after a save
elif HOW == "reopen":
    H.fresh(); O.wm.open_mainfile(filepath=FILE); n = steps(); assert n, 'the opened file has no steps'; tick(); L.tick_like("opened"); m = steps()
    print("RESULT", json.dumps({"act": ACT, "tag": "opening", "steps": len(m), "changed": sum(n.get(k) != m.get(k) for k in {**n, **m}), "wrong": [], "blocks": []}), flush=True)
    walk(json.load(open(FILE + ".json")), "reopened")
else:                                               # price: ACT is "ops" (their meshes stay) or "data" (they go too)
    def many():
        me = ob("A").data
        for i in range(int(os.environ.get('S382_N', 1000))): add(f"o{i:04d}", me.copy()).location.x = i
    start(many); s0 = L.max_seq(); names = [o.name for o in D.objects if o.name[0] == "o"]
    ms = [ob(n).data for n in names]; t = time.perf_counter()
    if ACT == "ops": delete(*names)[1]()
    else: D.batch_remove(ms)
    t1 = time.perf_counter(); L.tick_like("Delete"); rec = time.perf_counter() - t1; s1 = L.max_seq(); back = []; fwd = []
    for _ in range(4):
        t = time.perf_counter(); L.goto_after(s0); back.append(time.perf_counter() - t); n = len(D.objects); t = time.perf_counter(); L.goto_after(s1); fwd.append(time.perf_counter() - t)
    print("RESULT", json.dumps({"price": ACT, "record": rec, "back": sorted(back)[1], "forth": sorted(fwd)[1], "objects back": n}), flush=True)
os._exit(0)
