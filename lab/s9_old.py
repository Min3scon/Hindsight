"""s9_old.py files | price plain|physics.
files: HS_BASE (the line or beta 2) records a scene of every group and saves it, HS_W opens it: no step at opening, none by the first slider moves, none cut.
price: ms of datarec.finish_operation after moving one object / all, both trees in turn, five times each."""
import json, os, statistics, subprocess, sys, time
E = os.environ; HERE = os.path.dirname(os.path.abspath(__file__))
TREES = {"N": (E["HS_W"], E["HS_ENG"]), "L": (E["HS_BASE"], E["HS_BASE_ENG"])}


def one(t, *a):
    w, e = TREES[t]
    r = subprocess.run([sys.executable, __file__, "--one", t, *a], env=dict(E, PYTHONPATH=os.pathsep.join((w, e)), PYTHONHASHSEED="0"), cwd=w, capture_output=True, text=True, errors="replace")
    L = (r.stdout + r.stderr).splitlines(); keep = [x for x in L if x.startswith("RESULT")]
    print(t, *a, "exit", r.returncode, *(keep if any("END" in x for x in keep) else keep + L[-7:]), sep="\n  ", flush=True)
    return keep


if sys.argv[1] == "files":
    for g in "data modifiers constraints animation nodes scene compositor fluid".split():
        one("L", "write", g); one("N", "open", g)
    sys.exit()
if sys.argv[1] == "price":
    got = {"N": [], "L": []}
    for _ in range(5):
        for t in "LN":
            got[t].append(json.loads(next(x for x in one(t, "price", sys.argv[2]) if "MS" in x).split("MS ")[1]))
    for k in got["N"][0]:
        l, n = (statistics.median(x[k] for x in got[t]) for t in "LN")
        print("RESULT PRICE", sys.argv[2], k, "line", round(l, 2), "new", round(n, 2), "ms, dearer", round(n - l, 2), "ms", round(100 * (n / l - 1)), "%", flush=True)
    sys.exit()
_, _, t, what, group = sys.argv
import bpy, hindsight
print("RESULT FROM", hindsight.__file__, bpy.app.version_string, flush=True)
import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime
C, D = bpy.context, bpy.data
path = os.path.join(E["HS_OUT"], f"old_{group}.blend")
lens = lambda: {u: len(h.entries) for u, h in runtime.reg().histories.items()}
def tick(label="Change"): C.view_layer.update(); datarec.finish_operation(label); runtime._tick_once(); datarec.tick()      # the whole timer
def track():
    if hasattr(prefs, "FORCE"): prefs.FORCE["record_scope"] = "EVERYTHING"; prefs.FORCE["record_kinds"] = None
    for o in C.scene.objects: datarec.set_tracked(o, True)
    datarec.set_tracked(C.scene, True); tick("set up")
def test_source():
    src = open(os.path.join(HERE, "test_bl_every_setting.py"), encoding="utf-8").read().replace("from tests import t1_gate_lib as L", "")
    g = {"__name__": "old", "__file__": os.path.join(os.getcwd(), "tests", "x.py")}
    exec(compile(src[:src.index("\ngroups = os.environ")], "every", "exec"), g); return g
def move(step, only=None):
    for o in only or C.scene.objects: o.location.x += step
def end(): print("RESULT END", flush=True); sys.stdout.flush(); os._exit(0)
if what == "write":
    g = test_source(); H.fresh(register=True)
    for make in g["GROUPS"][group]: make()
    C.view_layer.update(); track()
    for i in (1, 2, 3): move(i); C.scene.frame_step += 1; tick(f"Move {i}")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    json.dump(lens(), open(path + ".json", "w")); print("RESULT wrote", len(lens()), "histories", sum(lens().values()), "steps"); end()
if what == "open":
    H.fresh(register=True); prefs.FORCE["record_scope"] = "EVERYTHING"; prefs.FORCE["record_kinds"] = None
    bpy.ops.wm.open_mainfile(filepath=path); want = json.load(open(path + ".json"))
    def diff(why):
        now = lens(); bad = [(getattr(idmap.find(u), "name", u), want.get(u, 0), now.get(u, 0)) for u in {*want, *now} if want.get(u, 0) != now.get(u, 0)]
        print("RESULT", why, "same" if not bad else ("CHANGED", len(bad), bad[:4], [getattr(h.entries[-1].step, "label", None) for u, h in runtime.reg().histories.items() if now[u] > want.get(u, 0)][:3]), flush=True)
    for _ in range(3): tick("Idle")
    diff("opening"); print("RESULT histories", len(want), "steps", sum(want.values()))
    for why, d in ("slider back 1", 1), ("back 2", 2), ("forward", 0):
        for u, h in list(runtime.reg().histories.items()):
            if h.entries: runtime._goto_history(h, max(0, want.get(u, 0) - d), True)
        tick("Idle"); tick("Idle"); diff(why)
    end()
H.fresh(register=True)
me = D.meshes.new("M"); me.from_pydata([(x, y, 0) for x in range(4) for y in range(4)], [], [(4 * x + y, 4 * x + y + 1, 4 * x + y + 5, 4 * x + y + 4) for x in range(3) for y in range(3)])
for i in range(1000 if group == "plain" else 200):
    o = D.objects.new(f"O{i}", me.copy()); C.scene.collection.objects.link(o); o.location = (i * 5, 0, 0)
    if group == "physics":
        o.modifiers.new("C", "CLOTH"); o.modifiers.new("S", "SOFT_BODY"); o.modifiers.new("P", "PARTICLE_SYSTEM"); o.particle_systems[0].settings.count = 1; o.modifiers.new("K", "COLLISION")
track(); obs = list(C.scene.objects)
def cost(only):
    ts = []
    for i in range(9):
        move(0.5, only); C.view_layer.update(); t0 = time.perf_counter(); datarec.finish_operation("Move"); ts.append(1000 * (time.perf_counter() - t0))
    return statistics.median(ts[2:])
print("RESULT MS", json.dumps({"one moved": cost(obs[:1]), "all moved": cost(None)}), flush=True); end()
