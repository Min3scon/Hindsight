"""make DIR NAME: a file with keyed values, typed over, moved, saved. open DIR NAME WHO: the slider everywhere, then goes on working; saved again as NAME-by-WHO."""
import importlib.util, json, os, sys, traceback
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, runtime
s = importlib.util.spec_from_file_location("kbh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kbh_tests.py")); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
C, D = bpy.context, bpy.data; V = bpy.app.version_string[:3]; what, d, name, *who = sys.argv[1:]
TREE = os.path.basename(hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0]); P = os.path.join(d, name)
from hindsight.bl import prefs
if not hasattr(prefs, 'FORCE'): prefs.FORCE = {}
def show():
    c, l = D.objects["Cube"], D.objects["Point"].data
    return [[round(x, 3) for x in c.location], [round(x, 3) for x in c.scale], round(l.energy, 3), round(c.modifiers["B"].width, 3)]
def ids(): return [list(x[:2]) for x in m.steps()]
def walk(tag, n0):
    seen, was = {}, m.steps(); n = len(m.hist().entries); bad = []
    for p in [*range(n, n0 - 1, -1), *range(n0, n + 1)]: runtime.goto(C, p); m.timer()     # (a frame was played before: once through first)
    for _ in range(2):
        for p in [*range(n, n0 - 1, -1), *range(n0, n + 1)]:
            runtime.goto(C, p); m.timer()
            if m.steps() != was: bad.append(("steps by a jump", p)); was = m.steps()
            if seen.setdefault(p, show()) != show(): bad.append(("place", p, seen[p], show()))
    return seen, bad[:3]
try:
    if what == "make":
        idb, path, hand = m.ready("location"); c = idb(); c.modifiers.new("B", "BEVEL"); bpy.ops.object.light_add(type="POINT"); l = D.objects["Point"].data; datarec.set_file_tracked(True); m.timer()
        for f, e, w in ((1, 10.0, 0.1), (21, 100.0, 0.9)):
            m.frame(f); l.energy = e; l.keyframe_insert("energy"); c.modifiers["B"].width = w; c.keyframe_insert('modifiers["B"].width'); m.timer()
        m.frame(5); n0 = len(m.hist().entries); acts = [lambda: setattr(c, "location", (5, 6, 7)), lambda: setattr(c, "scale", (2, 2, 2)), lambda: setattr(l, "energy", 55.0), lambda: setattr(c.modifiers["B"], "width", 0.4),
            lambda: m.frame(9), lambda: setattr(c, "location", (1, 2, 4)), lambda: c.keyframe_insert("location", frame=9), lambda: setattr(c, "scale", (3, 3, 3))]
        live = {}
        for f in acts: f(); m.timer(); datarec._RECENT.clear(); live[len(m.hist().entries)] = show()
        seen, bad = walk("made", n0); bpy.ops.wm.save_as_mainfile(filepath=P + ".blend")
        json.dump([n0, {str(k): v for k, v in seen.items()}, ids()], open(P + ".json", "w"))
        print("RESULT", V, "MAKE", name, "tree", TREE, "steps", len(seen), "first", n0, "bad", bad, "differs from live", [(k, live[k], seen[k]) for k in live if seen.get(k) != live[k]][:3])
    else:
        m.H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
        src = P if os.path.exists(P + ".json") else P[:P.index("-by-")]; n0, want, was = json.load(open(src + ".json"))
        bpy.ops.wm.open_mainfile(filepath=P + ".blend"); D.objects; m.timer(); now = ids(); at = show(); seen, bad = walk("opened", n0)
        print("RESULT", V, "OPEN", name, "tree", TREE, "| same steps", now[:len(was)] == was, len(was), len(now), "| bad", bad, "| places differ", [(k, v, seen.get(int(k))) for k, v in want.items() if seen.get(int(k)) != v][:5], "warnings", len(runtime.reg().__dict__.get("warnings", ())))
        runtime.goto(C, len(m.hist().entries)); m.timer(); datarec._RECENT.clear(); a = ids(); D.objects["Cube"].scale = (4, 4, 4); m.timer(); b = ids(); datarec._RECENT.clear(); D.objects["Cube"].location = (8, 8, 8); m.timer()
        print("RESULT", V, "OPEN", name, "tree", TREE, "goes on: scale", len(b) - len(a), "keyed location", len(ids()) - len(b), "old kept", ids()[:len(a)] == a)
        bpy.ops.wm.save_as_mainfile(filepath=P + "-by-" + who[0] + ".blend")
except Exception as e:
    print("RESULT", V, what, name, TREE, "WRONG", type(e).__name__, str(e)[:300].replace("\n", " "), "line", traceback.extract_tb(e.__traceback__)[-1].lineno)
sys.stdout.flush(); os._exit(0)
