"""sc_play.py PLAY: runs PLAY on both trees, each in its own process. sc_play.py one PLAY TREE [stage]: one of them."""
import os, sys, subprocess, json, time, traceback, importlib.util
W, BASE, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
os.environ.update(HS_PREVIEWS="1", BROWSER="true")
ME = os.path.abspath(__file__)

def sub(play, tree, stage="-", keep=True):
    root, eng = (W, os.environ["HS_ENG"]) if tree == "new" else (BASE, os.environ["HS_BASE_ENG"])
    p = subprocess.run([sys.executable, ME, "one", play, tree, stage], env={**os.environ, "PYTHONPATH": root + os.pathsep + eng},
                       capture_output=True, text=True, timeout=1500)
    if keep:
        open(os.path.join(OUT, f"{play}-{tree}-{stage}.txt"), "w").write(p.stdout + p.stderr)
    for l in p.stdout.splitlines():
        if l.startswith("RESULT"): print(l, flush=True)
    if "ALLDONE" not in p.stdout: print("RESULT", play, tree, stage, "DIED rc", p.returncode, p.stderr[-200:].replace("\n", " | "), flush=True)
    return "ALLDONE" in p.stdout

if sys.argv[1] != "one":
    play = sys.argv[1]
    if play == "crash":
        ok = sum(sub(play, "new", str(i), i < 1) for i in range(20))
        print("RESULT crash repeats clean", ok, "of 20")
    elif play == "old":
        sub(play, "base", "make"); sub(play, "new", "open"); sub(play, "base", "open")
    else:
        sub(play, "new"); sub(play, "base")
    sys.exit()

_x, play, tree, stage = sys.argv[1:5]
import bpy, hindsight
import tests.harness as H
from tests import t1_gate_lib as L
spec = importlib.util.spec_from_file_location("cb", os.path.join(W, "tests", "test_bl_comeback_data.py"))
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
from hindsight.bl import runtime, datarec, idmap, adapters
D, C, ob = bpy.data, bpy.context, T.ob
print("PRODUCT", hindsight.__file__)
assert hindsight.__file__.startswith(W if tree == "new" else BASE)
KINDS = ("objects", "meshes", "armatures", "shape_keys", "actions", "materials", "cameras", "scenes", "collections")
def blocks(): return sorted(f"{k}:{x.name}" for k in KINDS for x in getattr(D, k) if not x.name.startswith("."))
def tick():
    for _ in 1, 2: runtime._tick_once(); datarec.tick()
def values():
    C.view_layer.update()
    return {o.name: [round(b.value, 4) for b in o.data.shape_keys.key_blocks] for o in D.objects if o.type == "MESH" and o.data.shape_keys}
def look(): return json.loads(json.dumps([T.look(), values()]))
def diff(w, g): return T._diff(w[0], g[0]) + ([f"values {w[1]} got {g[1]}"[:160]] if w[1] != g[1] else [])
def visit(seen, order):
    bad = []
    for i in order:
        try: L.goto_after(seen[i][0])
        except Exception as e: bad.append(f"at {i} RAISED {e!r:.80}")
        bad += [f"at {i}: {x}" for x in diff(seen[i][1], look())]
    return bad
def order(n):
    a = list(range(n)); return (a[::-1] + a[1:]) * 2 + [0, n - 1] * 2
def reopen(name):
    p = os.path.join(OUT, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); tick()
def begin(setup, ops):
    L.fresh_scene()
    for o in list(D.objects): D.objects.remove(o)
    T.cube("A"); T.cube("Z", 5.0); setup(); L.track_all(); L.tick_like("baseline")
    seen = [(L.max_seq(), look(), blocks())]
    for label, fn in ops:
        fn(); L.tick_like(label); seen.append((L.max_seq(), look(), blocks()))
    return seen
def cmpsteps(a, b): return [f"{k}: {str(a.get(k))[:70]} -> {str(b.get(k))[:70]}" for k in {**a, **b} if a.get(k) != b.get(k)]
def report(name, seen, before, bad, extra=""):
    now = blocks(); o = cmpsteps(before, T.steps())
    left, lost = sorted({*now} - {*seen[-1][2]}), sorted({*seen[-1][2]} - {*now})
    print("RESULT", play, tree, name, "wrong", len(bad), "steps", len(o), "left", left[:3], "lost", lost[:3], extra, "|", (bad + o + [""])[0][:170], flush=True)
def full(setup, ops, name):
    seen = begin(setup, ops); before = T.steps()
    report(name, seen, before, visit(seen, order(len(seen))))
    reopen(f"{play}-{tree}"); before = T.steps()
    report(name + "-reopened", seen, before, visit(seen, order(len(seen))))
    return seen

def rig():
    bpy.ops.object.armature_add(); C.active_object.name = "X"
    T.keys(); d = D.objects["A"].data.shape_keys.driver_add('key_blocks["Key 1"].value').driver
    v = d.variables.new(); v.name, v.type = "x", "TRANSFORMS"
    v.targets[0].id, v.targets[0].bone_target, v.targets[0].transform_space = ob("X"), "Bone", "LOCAL_SPACE"
    d.expression = "0.25 + x"
def pose(): ob("X").pose.bones["Bone"].location.x = 0.5
RIG = [("Pose", pose), T.remove_data("X"), T.remove_data("A"), T.move("Z")]
def two_rigs():
    bpy.ops.object.armature_add(); C.active_object.name = "X"
    y = D.objects.new("Y", ob("X").data); C.scene.collection.objects.link(y)
def two_scenes():
    T.keys(); s = D.scenes.new("Second"); b = D.objects.new("B", ob("A").data); s.collection.objects.link(b)
def del_op(*names):
    def go():
        for n in names: D.objects.remove(ob(n))
    return "Delete " + ",".join(names), go

def raises(undo):
    ops = [T.move("Z"), T.remove_data("X"), T.remove_data("A"), T.move("Z")]
    seen = begin(rig, ops); before = T.steps()
    if undo:
        try: bpy.ops.ed.undo_push(message="before")
        except Exception as e: print("NOUNDO", e)
    mod, real, n = adapters.objects, adapters.objects._link_recorded, [0]
    def boom(*a, **k):
        n[0] += 1
        if n[0] == 2: raise KeyError("damaged record")
        return real(*a, **k)
    mod._link_recorded = boom; said = "no raise"
    try: L.goto_after(seen[0][0])
    except Exception as e: said = f"raised {type(e).__name__}"
    mod._link_recorded = real
    said += f" gone={len(getattr(idmap, '_gone', ()))} remade={len(getattr(mod, '_REMADE', ()))}"
    if undo:
        try: said += f" undo={bpy.ops.ed.undo()}"; idmap.restore_after_undo(); tick()
        except Exception as e: said += f" noundo {str(e)[:50]!r}"
    report("after", seen, before, visit(seen, order(len(seen))), said)

try:
    if play == "rig":
        for i in range(3): full(rig, RIG, f"rig{i}")
    elif play == "shared":
        for i in range(5): full(two_rigs, [T.remove_data("X"), T.move("Z")], f"tworigs{i}")
    elif play == "scenes":
        for i in range(3):
            full(two_scenes, [T.move("A"), del_op("A"), T.move("Z")], f"one{i}")
            full(two_scenes, [T.move("A"), T.remove_data("A"), T.move("Z")], f"data{i}")
    elif play == "raise":
        for i in range(3): raises(False)
    elif play == "undo":
        for i in range(3): raises(True)
    elif play == "crash":
        T.test_other_drivers_over_a_rebuild(); T.test_a_driven_constraint_the_slider_takes_away()
    elif play == "old":
        f, j = os.path.join(OUT, "old.blend"), os.path.join(OUT, "old.json")
        if stage == "make":
            seen = begin(rig, [("Subdivide A", lambda: T.subdivide("A"))] + RIG)
            json.dump(seen, open(j, "w")); bpy.ops.wm.save_as_mainfile(filepath=f)
        else:
            seen = json.load(open(j)); bpy.ops.wm.open_mainfile(filepath=f); before = T.steps(); tick()
            report("opened", seen, before, visit(seen, order(len(seen))))
            reopen("old-" + tree); report("again", seen, T.steps(), visit(seen, order(len(seen))))
    elif play == "price":
        def many():
            for i in range(400):
                me = D.meshes.new(f"m{i}"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
                o = D.objects.new(f"m{i}", me); C.scene.collection.objects.link(o)
                for k in "ab": o.shape_key_add(name=k, from_mix=False)
            for i in range(2500): C.scene.collection.objects.link(D.objects.new(f"e{i}", None))
            T.keys()
        seen = begin(many, [("Subdivide A", lambda: T.subdivide("A")), ("Delete 400", lambda: D.batch_remove([o for o in D.objects if o.name[0] == "m"])), T.move("Z")])
        t = {"topo": [], "back": []}
        for _ in range(5):
            for name, a, b in (("topo", 1, 0), ("back", 2, 1)):
                L.goto_after(seen[a][0]); s = time.perf_counter(); L.goto_after(seen[b][0]); t[name].append(time.perf_counter() - s)
        print("RESULT price", tree, {k: round(sorted(v)[2], 3) for k, v in t.items()})
    print("ALLDONE", flush=True)
except BaseException:
    print("RESULT", play, tree, stage, "ERROR", traceback.format_exc()[-260:].replace("\n", " | "), flush=True)
finally:
    sys.stdout.flush(); os._exit(0)
