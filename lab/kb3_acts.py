"""kb3_acts.py NAME: one act, one process."""
import importlib.util, os, sys, tempfile, traceback
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, runtime
s = importlib.util.spec_from_file_location("kbh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kbh_tests.py")); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
PUSH = bpy.ops.ed.undo_push; C, D = bpy.context, bpy.data; V = bpy.app.version_string[:3]; NAME = sys.argv[1]
TREE = os.path.basename(hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0])
def say(*a): print("RESULT", V, NAME, TREE, *a); sys.stdout.flush()
def new(f):
    datarec._RECENT.clear(); was = m.steps(); f(); m.timer(); now = m.steps()
    return len(now) - len(was), "kept" if now[:len(was)] == was else "CHANGED", [x[3][:420] for x in now[len(was):]][:2]
def cur(): h = m.hist(); return h.cursor, len(h.entries)
def places(show, first):
    was = m.steps(); n = len(was); seen, bad = {}, []
    for p in [*range(n, first - 1, -1), *range(first, n + 1)] * 2:
        runtime.goto(C, p); m.timer()
        if m.steps() != was: bad.append(("steps", p)); was = m.steps()
        if seen.setdefault(p, show()) != show(): bad.append((p, seen[p], show()))
    return seen, bad[:3]
def undo():
    for keyed in (False, True):
        idb, path, hand = m.ready("location")
        if not keyed: idb().animation_data_clear(); m.timer()
        push = bpy.ops.ed.undo_push; push(message="a"); a = cur(); say("keyed", keyed, "typed", new(lambda: setattr(idb(), path, hand))[:2]); push(message="b"); b = cur(); ids = [x[:2] for x in m.steps()]
        for _ in range(2):
            bpy.ops.ed.undo(); m.timer(); u = cur(); us = m.at(idb, path); bpy.ops.ed.redo(); m.timer()
            say("keyed", keyed, "cursor", a, b, "undone", u, us, "redone", cur(), m.at(idb, path), "same ids", ids == [x[:2] for x in m.steps()])
        say("keyed", keyed, "scale after", new(lambda: setattr(idb(), "scale", (2, 2, 2)))[:2], "typed after", new(lambda: setattr(idb(), path, (1, 2, 4)))[:2], places(lambda: m.at(idb, path), len(ids) - 1))
        push(message="c"); bpy.ops.ed.undo(); m.timer(); say("keyed", keyed, "undone again", cur(), m.at(idb, path), "then typed", new(lambda: setattr(idb(), path, (3, 3, 3)))[:2], cur(), m.at(idb, path))
def shared():
    for kind in ("material", "light"):
        for keyed in (False, True):
            idb, path, hand = m.ready(kind)
            if not keyed: idb().animation_data_clear(); m.timer()
            o = C.view_layer.objects.active; b = o.copy(); b.name = "Zwei"; C.scene.collection.objects.link(b); datarec.set_file_tracked(True); m.timer()
            n = len(m.steps()); r = new(lambda: m.put(idb, path, hand)); say(kind, "keyed", keyed, "typed", r, "again", new(lambda: m.put(idb, path, m.half(hand)))[:2], "frames", new(lambda: [m.frame(f) for f in (9, 10, 5)])[:2])
            say(kind, "keyed", keyed, "places", places(lambda: m.at(idb, path), n), "goes on", new(lambda: m.put(idb, path, hand))[:2], "other", new(lambda: setattr(b, "location", (1, 1, 1)))[:2])
def hidden():
    idb, path, hand = m.ready("location"); say("typed", new(lambda: setattr(idb(), path, hand))[:2]); say("hidden", new(lambda: (setattr(idb(), "hide_viewport", True), PUSH(message="Hide")))[:2])
    say("frames", new(lambda: m.frame(11))[:2], "operator", new(lambda: bpy.ops.object.empty_add())[:2], "shown", new(lambda: (setattr(idb(), "hide_viewport", False), PUSH(message="Show"))), m.at(idb, path)); say("frames", new(lambda: [m.frame(f) for f in (12, 13)]), "typed", new(lambda: setattr(idb(), path, (1, 1, 2)))[:2])
    say(places(lambda: (m.at(idb, path), idb().hide_viewport), 3))
def hidden_typed():
    idb, path, hand = m.ready("location"); say("hidden", new(lambda: setattr(idb(), "hide_viewport", True))[:2], "typed", new(lambda: setattr(idb(), path, hand)), "frame", new(lambda: m.frame(11))[:2], "operator", new(lambda: bpy.ops.object.empty_add())[:2], "typed again", new(lambda: setattr(idb(), path, (1, 1, 3)))[:2], "shown", new(lambda: setattr(idb(), "hide_viewport", False)), m.at(idb, path))
def names():
    idb, path, hand = m.ready("light"); bpy.ops.object.camera_add(); get = lambda: D.objects["Camera"].data; datarec.set_file_tracked(True); m.timer()
    for f, v in ((1, 20.0), (21, 80.0)): m.frame(f); get().lens = v; get().keyframe_insert("lens"); m.timer()
    m.frame(5); n = len(m.steps()); say("angle typed", new(lambda: setattr(get(), "angle", 1.0))[:2], "lens", new(lambda: setattr(get(), "lens", 35.0))[:2], "played", new(lambda: [m.frame(f) for f in (6, 5)])[:2], "angle", new(lambda: setattr(get(), "angle", 0.5))[:2]); say(places(lambda: (round(get().lens, 2), round(get().angle, 3)), n))
def key_undo():
    idb, path, hand = m.ready("location"); push = bpy.ops.ed.undo_push; push(message="0"); say("typed", new(lambda: setattr(idb(), path, hand))[:2]); push(message="a"); say("key", new(lambda: idb().keyframe_insert(path))[:2]); push(message="b"); n = cur()
    say("ctrl+z", new(lambda: bpy.ops.ed.undo())[:2], n, cur(), m.at(idb, path), "then an empty", new(lambda: bpy.ops.object.empty_add())); say("typed on", new(lambda: setattr(idb(), path, (1, 1, 2))))
def curve():
    idb, path, hand = m.ready("location"); from hindsight.bl import adapters
    def bend():
        ad = idb().animation_data
        for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None)): f.keyframe_points[0].co[1] += 2; f.update()
        ad.action.update_tag()
    say("curve bent", new(bend)[:2], "scale", new(lambda: setattr(idb(), "scale", (2, 2, 2))), "typed", new(lambda: setattr(idb(), path, hand))[:2]); n = len(m.steps()); say("bent under a typed value", new(bend)[:2], m.at(idb, path), "scale", new(lambda: setattr(idb(), "scale", (3, 3, 3)))); say(places(lambda: m.at(idb, path), n))
def first():
    """An object that is recorded for the first time with a typed value standing."""
    idb, path, hand = m.ready("location"); o = idb().copy(); o.name = "Neu"; o.animation_data_clear(); o.animation_data_create(); o.animation_data.action = idb().animation_data.action
    if hasattr(o.animation_data, "action_slot"): o.animation_data.action_slot = idb().animation_data.action_slot
    o.location = hand; say("linked", new(lambda: (C.scene.collection.objects.link(o), datarec.set_file_tracked(True)))[:2], m.at(lambda: o, path)); say("scale", new(lambda: setattr(o, "scale", (2, 2, 2))), "typed", new(lambda: setattr(o, path, (1, 1, 2)))[:2], "frames", new(lambda: m.frame(8))[:2], "scale", new(lambda: setattr(o, "scale", (3, 3, 3))))
def gone():
    """The warning texts: a typed value's step beside a deletion, played back and saved without the object."""
    from hindsight.bl import log, persistence
    said = []; real = {}
    for mod in (log, runtime):
        for f in ("warn", "warning", "say", "report", "notice", "message"):
            if callable(getattr(mod, f, None)): real[f] = getattr(mod, f); setattr(mod, f, lambda *a, _f=f, **k: (said.append((_f, str(a)[:160])), real[_f](*a, **k))[1])
    idb, path, hand = m.ready("location"); new(lambda: setattr(idb(), path, hand)); bpy.ops.object.select_all(action="SELECT"); say("deleted", new(lambda: bpy.ops.object.delete())[:2]); say(places(lambda: m.at(idb, path) if D.objects.get("Cube") else None, 5)[1])
    step = next((h.step(i) for h in runtime.reg().histories.values() for i in range(len(h.entries)) if any(r.adapter == "hand" for r in h.step(i).records or ())), None)
    import collections; once = collections.defaultdict(set); keep = persistence._once; persistence._once = lambda op: once; persistence._was_tied(step, None); persistence._once = keep; say("a typed step says gone:", once, "| said:", said[:6])
def strip():
    for how in ("influence", "nla"):
        idb, path, hand = m.ready("location"); ad = idb().animation_data
        if how == "influence": ad.action_influence = 0.5
        else: t = ad.nla_tracks.new(); a = ad.action; t.strips.new("s", 1, a); ad.action = None
        m.timer(); m.frame(6); say(how, "frames", new(lambda: [m.frame(f) for f in (7, 8, 5)])[:2], "typed", new(lambda: setattr(idb(), path, hand))[:2], "scale", new(lambda: setattr(idb(), "scale", (2, 2, 2)))[:2])
try: globals()[NAME]()
except Exception as e: say("WRONG", type(e).__name__, str(e)[:300].replace("\n", " "), "line", traceback.extract_tb(e.__traceback__)[-1].lineno)
sys.stdout.flush(); os._exit(0)
