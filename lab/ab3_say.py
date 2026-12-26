"""hack-912: is a PERSON's change swallowed? one line per case: steps each act made, then the slider there and back"""
import os, sys; W = os.environ["HS_TREE"]; sys.path.insert(0, W + "/tests"); sys.path.insert(0, W)
import bpy, hindsight, tests.harness as H
from hindsight.bl import datarec, prefs, runtime
print("RESULT file", hindsight.__file__, bpy.app.version_string)
C, D, P = bpy.context, bpy.data, 'nodes["Value"].outputs[0].default_value'
def done(l=None):
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
    if l: datarec.finish_operation(l)
    C.view_layer.update()
def size(): return sum(len(h.entries) for h in runtime.reg().histories.values())
def ids(): return {(getattr(st, "seq", None), h.uid) for h in runtime.reg().histories.values() for st in (h.step(i) for i in range(len(h.entries)))}
def T(): return D.materials["M"].node_tree
def TR(): return D.node_groups["G"] if "G" in D.node_groups else T()
def out(): return TR().nodes["Value"].outputs[0]
def fc(act=None):
    ad = TR().animation_data; a = act or ad.action
    return a.fcurves[0] if hasattr(a, "fcurves") else a.layers[0].strips[0].channelbags[0].fcurves[0]
def tag(): ad = TR().animation_data; ad.action and ad.action.update_tag(); TR().update_tag()
def typ(v): return ("type %s" % v, lambda: setattr(out(), "default_value", v))
def fr(n): return ("frame %d" % n, lambda: C.scene.frame_set(n))
def key(n): return ("key", lambda: TR().keyframe_insert(P, frame=n))
mv = ("move", lambda: setattr(D.objects["O"].location, "z", D.objects["O"].location.z + 1))
def f(l, g): return (l, lambda: (g(), tag()))
def ed(v):
    k = fc(); k.keyframe_points[0].co[1] = v; k.update()
def drv():
    d = TR().nodes["Value"].outputs[0].driver_add("default_value").driver; d.expression = "0.3"
def nla():
    ad = TR().animation_data; a = ad.action; s = ad.nla_tracks.new().strips.new("S", 1, a); ad.action = None
def nlam(): s = TR().animation_data.nla_tracks[0].strips[0]; s.frame_start += 5; s.frame_end += 5
def swap():
    ad = TR().animation_data; b = ad.action.copy(); fc(b).keyframe_points[0].co[1] = 0.25; ad.action = b
def swap2():
    ad = TR().animation_data; b = ad.action.copy(); fc(b).keyframe_points[0].co[1] = 0.25; fc(b).update(); ad.action = b
def off(): TR().animation_data.action = None
CASES = {
 "back to the curve's number": [typ(0.7), typ(0.0)],
 "the curve's number, a move between": [typ(0.7), mv, typ(0.0), mv],
 "old number at another frame": [fr(20), mv, typ(0.0)],
 "old number at another frame, no move": [fr(20), typ(0.0)],
 "curve number at another frame": [fr(20), mv, typ(0.4), typ(1.0)],
 "drag, frame, drag again": [typ(0.7), fr(5), fr(1), mv, typ(0.7)],
 "drag then key": [typ(0.7), key(1)],
 "key on the current number": [fr(10), key(10)],
 "key on an old key": [key(1)],
 "muted": [f("mute", lambda: setattr(fc(), "mute", True)), typ(0.7), typ(0.0)],
 "locked": [f("lock", lambda: setattr(fc(), "lock", True)), typ(0.7), typ(0.0)],
 "driver and key": [f("driver", drv), typ(0.7)],
 "curve edited": [f("edit", lambda: ed(0.5)), typ(0.7), typ(0.5)],
 "strip": [f("nla", nla), typ(0.7), f("strip moved", nlam)],
 "action swapped, updated": [f("swap", swap2), typ(0.7), typ(0.25)],
 "action swapped": [f("swap", swap), typ(0.7), typ(0.25)],
 "action unlinked": [f("off", off), typ(0.7), typ(0.0)],
 "unlinked after a drag": [typ(0.7), f("off", off)],
 "tiny number": [typ(5e-7)],
 "2b hidden, 1.0 typed": [("hide", lambda: setattr(D.objects["O"], "hide_viewport", True)), fr(20), typ(1.0)],
 "2d the shown number typed": [typ(0.7), fr(20), typ(1.0)],
 "group used twice": [typ(0.7), typ(0.0), fr(20), mv, typ(0.0)],
}
def movie():
    if os.environ.get('HS_MOVIE'): C.scene.hindsight.movie_mode = True; done(); done()
def begin(group, glob):
    H.fresh(); bpy.ops.mesh.primitive_cube_add(); C.object.name = "O"; m = D.materials.new("M"); m.use_nodes = True; C.object.data.materials.append(m)
    t = m.node_tree
    if group:
        g = D.node_groups.new("G", "ShaderNodeTree"); g.nodes.new("ShaderNodeValue")
        for _ in (0, 1): t.nodes.new("ShaderNodeGroup").node_tree = g
        t = g
    else: t.nodes.new("ShaderNodeValue")
    for fra, v in ((1, 0.0), (20, 1.0)): t.nodes["Value"].outputs[0].default_value = v; t.keyframe_insert(P, frame=fra)
    prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = glob; datarec.set_file_tracked(True); C.scene.frame_set(1); done("Start"); done("Start"); movie()
def slide():
    n = ids()
    if C.scene.hindsight.use_global:
        g = (runtime.scrub_info(C) or {"len": 0})["len"]
        for p in (0, g, 1, g): runtime.goto(C, p); done(); done()
    else:
        for h in list(runtime.reg().histories.values()):
            for p in (0, len(h.entries)):
                if h.entries: runtime._goto_history(h, p, True); done(); done()
    now = ids()
    for h in runtime.reg().histories.values():
        for i in range(len(h.entries)):
            if (getattr(h.step(i), "seq", None), h.uid) in now - n: print("RESULT MADE", h.step(i).label, repr(getattr(h.step(i), "changes", h.step(i).extra))[:500])
    return "same" if now == n else "CUT %d MADE %d" % (len(n - now), len(now - n))
for glob in (True, False):
    for name, acts in CASES.items():
        try:
            begin("group" in name, glob); r = []
            for l, g in acts:
                a = size(); g(); done(l.split()[0].title()); done(); r.append("%s=%d" % (l, size() - a))
            v = out().default_value; s = slide()
            print("RESULT", "global" if glob else "own", "|", name, "|", " ".join(r), "| slide", s, "| %.3g -> %.3g" % (v, out().default_value))
        except Exception as e: print("RESULT", "global" if glob else "own", "|", name, "| ERR", type(e).__name__, str(e)[:120])
b = size(); begin(False, True); b = size()
for i in range(1, 101): C.scene.frame_set(i); done()
print("RESULT playback 100 frames:", size() - b)
sys.stdout.flush(); H.finish()
