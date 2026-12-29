"""make DIR NAME | open DIR NAME WHO MODE: what stands in the list after opening, and after one change; every step told apart by what it holds."""
import importlib.util, json, os, sys, traceback
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, prefs, runtime
if not hasattr(prefs, "FORCE"): prefs.FORCE = {}
if hasattr(datarec, "FORCE_SCOPE"): datarec.FORCE_SCOPE[0] = "EVERYTHING"
s = importlib.util.spec_from_file_location("kbh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kbh_tests.py")); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
C, D = bpy.context, bpy.data; V = bpy.app.version_string[:3]; what, d, name, *a = sys.argv[1:]; P = os.path.join(d, name)
TREE = os.path.basename(hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0]); RECENT = getattr(datarec, "_RECENT", {})
def say(*x): print("RESULT", V, what, name, *a, "tree", TREE, "seed", os.environ.get("PYTHONHASHSEED"), "|", *x, flush=True)
def short(x): return x[0], x[1], x[3][:170]
def act(tag, f):
    RECENT.clear(); was = m.steps(); h = m.hist(); c = (h.cursor, len(h.entries), len(runtime.reg().histories)); f(); m.timer(); now = m.steps(); h = m.hist()
    say(tag, "cursor", c, (h.cursor, len(h.entries)), "steps", len(was), len(now), "GONE", [short(x) for x in was if x not in now][:3], "NEW", [short(x) for x in now if x not in was][:3])
try:
    if what == "make":
        idb, path, hand = m.ready("location"); c = idb()
        for f in (lambda: setattr(c, "location", (5, 6, 7)), lambda: setattr(c, "scale", (2, 2, 2)), lambda: bpy.ops.object.empty_add(), lambda: setattr(c, "scale", (3, 3, 3))): act("made", f)
        bpy.ops.wm.save_as_mainfile(filepath=P + ".blend"); json.dump(m.steps(), open(P + ".json", "w"))
    else:
        who, mode = a
        if hasattr(m.H, "fresh"): m.H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.ops.wm.open_mainfile(filepath=P + ".blend"); m.timer(); now = [list(x) for x in m.steps()]; h = m.hist()
        was = json.load(open(P.split("-by-")[0] + ".json"))
        say("OPENED cursor", h.cursor, len(h.entries), "steps", len(was), len(now), "GONE", [short(x) for x in was if x not in now][:3], "NEW", [short(x) for x in now if x not in was][:3], "at", m.at(lambda: D.objects["Cube"], "location"))
        if mode == "slider":
            for p in (h.cursor - 1, h.cursor): act("slider %d" % p, lambda: runtime.goto(C, p))
        act("scale", lambda: setattr(D.objects["Cube"], "scale", (4, 4, 4))); act("location", lambda: setattr(D.objects["Cube"], "location", (8, 8, 8)))
        act("slider back", lambda: runtime.goto(C, m.hist().cursor - 2)); act("slider there", lambda: runtime.goto(C, len(m.hist().entries)))
        if mode == "direct": bpy.ops.wm.save_as_mainfile(filepath=P + "-by-" + who + ".blend")
except Exception as e:
    say("WRONG", type(e).__name__, str(e)[:300].replace("\n", " "), "line", traceback.extract_tb(e.__traceback__)[-1].lineno)
sys.stdout.flush(); os._exit(0)
