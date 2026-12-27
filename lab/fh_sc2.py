"""sc2_all.py PY: every play, one process each. sc2_all.py one PLAY TREE ARG: one of them. Trees: t/new t/base t/rel (tests of new)."""
import time, os, sys, subprocess, json, traceback
H0 = os.path.dirname(os.path.abspath(__file__)); ENG = os.environ.get("HS_ENG", "")
V = f"{sys.version_info[0]}{sys.version_info[1]}"; OUT = os.path.join(H0, "out" + V); os.makedirs(OUT, exist_ok=True)
if sys.argv[1] != "one":
    J = [("act", t, a) for a in ("two", "mesh") for t in ("new", "base")] + [("make", t, "-") for t in ("base", "rel")] + \
        [("open", t, m) for m in ("base", "rel") for t in ("new", "base")]
    for j in J if sys.argv[1] == "all" else [a for a in J if a[0] in sys.argv[1:]]:
        root = os.path.join(H0, "t", j[1])
        p = subprocess.run([sys.executable, __file__, "one", *j], env={**os.environ, "PYTHONPATH": root + os.pathsep + ENG, "PYTHONHASHSEED": "0"},
                           capture_output=True, text=True, timeout=400)
        open(os.path.join(OUT, "-".join(j) + ".txt"), "w").write(p.stdout + p.stderr)
        for l in p.stdout.splitlines():
            if l.startswith("RESULT"): print(l, flush=True)
        if "ALLDONE" not in p.stdout: print("RESULT", *j, "DIED rc", p.returncode, p.stderr[-250:].replace("\n", " | "), flush=True)
    sys.exit()
_x, play, tree, arg = sys.argv[1:5]
import bpy, hindsight
from tests import t1_gate_lib as L, test_bl_comeback_data as T
from hindsight.bl import runtime, datarec
D, C, ob = bpy.data, bpy.context, T.ob
assert os.path.normcase(os.path.abspath(hindsight.__file__)).startswith(os.path.normcase(os.path.join(H0, "t", tree))), hindsight.__file__
def tick():
    for _ in range(6): runtime._tick_once(); datarec.tick(); time.sleep(0.06)
def counts():
    return {p.identifier: len(getattr(D, p.identifier)) for p in D.bl_rna.properties if p.type == "COLLECTION" and len(getattr(D, p.identifier))}
def look(): return json.loads(json.dumps(T.look()))
def steps(): return {str((u, e.seq)): str((e.target, repr(e.meta))) for u, h in runtime.reg().histories.items() for e in h.entries}
def rig():
    bpy.ops.object.armature_add(); C.active_object.name = "X"
    T.keys(); d = D.objects["A"].data.shape_keys.driver_add('key_blocks["Key 1"].value').driver
    v = d.variables.new(); v.name, v.type = "x", "TRANSFORMS"
    v.targets[0].id, v.targets[0].bone_target, v.targets[0].transform_space = ob("X"), "Bone", "LOCAL_SPACE"
    d.expression = "0.25 + x"
    y = D.objects.new("Y", ob("X").data); C.scene.collection.objects.link(y)
    c = D.objects.new("Cam", D.cameras.new("Cam")); C.scene.collection.objects.link(c); C.scene.camera = c
def pose(): ob("X").pose.bones["Bone"].location.x = 0.5
OPS = [("Pose", pose), T.move("Z"), T.remove_data("X"), T.remove_data("A"), T.remove_data("Cam"), T.move("Z")]
def begin():
    L.fresh_scene()
    for o in list(D.objects): D.objects.remove(o)
    T.cube("A"); T.cube("Z", 5.0); rig(); L.track_all(); L.tick_like("baseline")
    seen = [(L.max_seq(), look())]
    for label, fn in OPS:
        fn(); L.tick_like(label); tick(); seen.append((L.max_seq(), look()))
    return seen
def dif(a, b):
    if "NONE" in (a, b): return " -> ".join(x if x == "NONE" else x[21:75] for x in (a, b))
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b))); return f"@{i} of {len(a)},{len(b)}: {a[max(0, i-50):i+40]} => {b[max(0, i-10):i+40]}"
def jump(seen, i, before, bad, st):
    try: L.goto_after(seen[i][0])
    except Exception as e: bad.append(f"at {i} RAISED {e!r:.90}")
    tick()
    bad += [f"at {i}: {x}" for x in T._diff(seen[i][1], look())]
    now = steps()
    st += [f"at {i}: {k} {dif(before.get(k, 'NONE'), now.get(k, 'NONE'))}" for k in {**before, **now} if before.get(k) != now.get(k)]
def walk(seen, before):
    bad, st, n = [], [], len(seen)
    for i in (list(range(n))[::-1] + list(range(1, n))) * 2 + [0, n - 1] * 2: jump(seen, i, before, bad, st)
    return bad, st
def say(name, bad, st, extra=""):
    json.dump([bad, st], open(os.path.join(OUT, f"{play}-{tree}-{arg}-{name}.json"), "w"), indent=0)
    print("RESULT", V, play, tree, arg, name, "wrong", len(bad), "steps changed", len(st), extra, "|", (st + bad + [""])[0][:150], flush=True)
def reopen():
    p = os.path.join(OUT, f"{play}-{tree}-{arg}-again.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p)
def pile(seen, name):
    c0, before, bad, st, line = counts(), steps(), [], [], []
    for i in range(1, 51):
        jump(seen, 0, before, bad, st); jump(seen, len(seen) - 1, before, bad, st)
        if i in (1, 10, 50):
            c = counts(); line.append(f"{i}: " + str({k: c.get(k, 0) - c0.get(k, 0) for k in {**c0, **c} if c.get(k, 0) != c0.get(k, 0)}))
    say(name, bad, st, "more than before after " + "; ".join(line))
try:
    f = os.path.join(OUT, (tree if play == "make" else arg) + "-old")
    if play == "make":
        seen = begin(); json.dump([seen, steps()], open(f + ".json", "w")); bpy.ops.wm.save_as_mainfile(filepath=f + ".blend")
        print("RESULT", V, "made", tree, hindsight.__file__, "steps", len(steps()))
    elif play == "open":
        L.fresh_scene(); seen, made = json.load(open(f + ".json")); bpy.ops.wm.open_mainfile(filepath=f + ".blend"); now = steps(); tick()
        say("asmade", [], [f"{k} {made.get(k, 'NONE')[:80]} -> {now.get(k, 'NONE')[:80]}" for k in {**made, **now} if made.get(k) != now.get(k)], f"of {len(made)}")
        say("walk", *walk(seen, now)); now = steps(); reopen(); tick(); say("walk2", *walk(seen, now))
    elif play == "act":
        S = {"two": (lambda: (bpy.ops.object.armature_add(), setattr(C.active_object, "name", "X"), C.scene.collection.objects.link(D.objects.new("Y", ob("X").data))), "X"),
             "one": (lambda: (bpy.ops.object.armature_add(), setattr(C.active_object, "name", "X")), "X"), "mesh": (T.keys, "A"), "ctl": (T.keys, "A"),
             "cam": (lambda: (C.scene.collection.objects.link(D.objects.new("Cam", D.cameras.new("Cam"))), setattr(C.scene, "camera", ob("Cam"))), "Cam")}[arg]
        rig = S[0]; OPS = [T.move("Z"), T.remove_data(S[1]) if arg != "ctl" else ("Delete", lambda: D.objects.remove(ob("A"))), T.move("Z")]; r = []; first = ""
        for _ in range(6):
            seen = begin(); a = walk(seen, steps()); now = steps(); reopen(); tick(); b = walk(seen, now)
            r.append(f"{len(a[0])}/{len(a[1])} {len(b[0])}/{len(b[1])}"); first = first or str([x[:9] + x[40:] for x in a[1] + b[1] if "_snapshots" not in x][:3])[:330]
        print("RESULT", V, arg, tree, "wrong/steps before, after reopening:", r, first)
    else:
        seen = begin(); say("walk", *walk(seen, steps())); pile(seen, "pile")
        now = steps(); reopen(); tick(); c = counts(); print("RESULT", V, tree, "counts after reopening", c)
        say("walk2", *walk(seen, now)); pile(seen, "pile2"); reopen(); print("RESULT", V, tree, "counts after 2nd reopening", counts())
    print("ALLDONE", flush=True)
except BaseException:
    print("RESULT", V, play, tree, arg, "ERROR", traceback.format_exc()[-300:].replace("\n", " | "), flush=True)
finally:
    sys.stdout.flush(); os._exit(0)
