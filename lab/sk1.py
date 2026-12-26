"""sk1.py NAME...|all: shape key cases, each unsaved and saved+opened, own history and Global. One RESULT row per case."""
import json, os, random, sys, tempfile, uuid
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import of1
from of1 import *
rows = []


def act_(n="e"): of1.act(n)
def addkey(): act_(); O.object.shape_key_add(from_mix=False)
def mixkey(): act_(); O.object.shape_key_add(from_mix=True)
def ob(): return D.objects["e"]
def kb(i): return ob().data.shape_keys.key_blocks[i]
def active(i): return lambda: setattr(ob(), "active_shape_key_index", i)
def val(i, v=0.5): return lambda: setattr(kb(i), "value", v)
def both(*f): return lambda: [g() for g in f]
def ed(*f): return lambda: of1.edit("e", *(f or (of1.push,)))
def mv(): of1.move("e")
def sculpt(): of1.sculpt()
def ren(): kb(1).name = "Smile"
def rem(): act_(); O.object.shape_key_remove(all=False)
def up(): act_(); O.object.shape_key_move(type="UP")
def rel(): kb(2).relative_key = kb(1)
def mute(): kb(1).mute = True
def nonrel(): ob().data.shape_keys.use_relative = False


CASES = {
    "issue": [addkey, addkey, both(active(1), val(1)), ed(), mv],
    "novalue": [addkey, addkey, active(1), ed(), mv],
    "value0_edit_basis": [addkey, addkey, active(0), ed(), mv],
    "value_edit_basis": [addkey, addkey, both(active(0), val(1)), ed(), mv],
    "onekey": [addkey, ed(), mv],
    "noedit": [addkey, addkey, both(active(1), val(1)), mv],
    "sculptkey": [addkey, addkey, both(active(1), val(1)), sculpt, mv],
    "sculptbasis": [addkey, addkey, both(active(0), val(1)), sculpt, mv],
    "twoedits": [addkey, addkey, both(active(1), val(1)), ed(), ed(), active(0), ed(), mv],
    "rename": [addkey, addkey, both(active(1), val(1)), ed(), ren, ed(), mv],
    "remove": [addkey, addkey, both(active(1), val(1)), ed(), rem, mv],
    "moveup": [addkey, addkey, addkey, both(active(2), val(2)), ed(), up, ed(), mv],
    "addlater": [addkey, addkey, both(active(1), val(1)), ed(), addkey, ed(), mv],
    "mixlater": [addkey, addkey, both(active(1), val(1)), ed(), mixkey, mv],
    "relkey": [addkey, addkey, addkey, rel, both(active(2), val(2)), ed(), mv],
    "mute": [addkey, addkey, both(active(1), val(1)), ed(), mute, mv],
    "absolute": [addkey, addkey, nonrel, active(1), ed(), mv],
    "subdiv": [addkey, addkey, both(active(1), val(1)), ed(of1.subd), mv],
}
LOOK = {}


def walk(tag, was, seen, n):
    for k in [*range(n, -1, -1), *range(n + 1)]:
        runtime.goto(C, k); tick(); now = entries()
        if sorted(now) != was:
            return "CUT at %d gone %s made %s" % (k, [s[2] for s in was if s not in now], [str(what(now[s]))[:170] for s in now if s not in was])
        l = look()
        if k in seen and seen[k] != l:
            w, x = seen[k].get("e"), l.get("e")
            return "SHAPE at %d %s" % (k, [(i, w[i], x[i]) for i in range(len(x)) if w[i] != x[i]] if w and x else (bool(w), bool(x)))
    return "ok"


def run(name, saved, own):
    r = random.Random(5); uuid.uuid4 = lambda: uuid.UUID(int=r.getrandbits(128), version=4)
    H.fresh(); SETTINGS.crash_recovery = "INTERRUPTED"; prefs.FORCE["record_scope"] = "EVERYTHING"
    of1.OWN[0] = own; runtime.set_global(C, not own); datarec.set_file_tracked(True)
    of1.cube(); C.view_layer.update(); datarec.finish_operation("Start"); tick()
    seen = {length(): look()}; did = []
    for f in CASES[name]:
        n = length(); of1.did("Did", f); did.append(length() - n); seen[length()] = look()
    if saved:
        p = os.path.join(tempfile.mkdtemp(prefix="sk1_"), "a.blend"); O.wm.save_as_mainfile(filepath=p); O.wm.open_mainfile(filepath=p); tick()
    n = length(); seen.pop(0, None) if own else None
    return "%s steps per act %s" % (walk(name, sorted(entries()), seen, n), did)


if __name__ == "__main__":
    say("product", os.path.dirname(hindsight.__file__), bpy.app.version_string)
    names = list(CASES) if sys.argv[1:] in ([], ["all"]) else sys.argv[1:]
    good = 0
    for c in names:
        for saved in (False, True):
            for own in (True, False):
                try: x = run(c, saved, own)
                except Exception: import traceback; x = "ERROR " + traceback.format_exc()[-500:]
                good += x.startswith("ok"); say(c, "saved" if saved else "live", "own" if own else "global", x)
    say("SUM", good, "of", len(names) * 4, "ok", bpy.app.version_string)
    sys.stdout.flush(); os._exit(0)
