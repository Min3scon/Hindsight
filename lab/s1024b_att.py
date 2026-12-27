"""attacks on STEPS on the tree HS_TREE; argv: attack own(0/1); prints ROW lines"""
import os, sys, tempfile
tree = os.environ["HS_TREE"]; sys.path.insert(0, tree)
src = open(os.path.join(os.environ["HS_NEW"], "tests/test_bl_keyed_number.py"), encoding="utf-8").read()
src = src[:src.index("@both\n")].replace("from hindsight.bl.adapters import keyed\n", "")
g = {"__file__": os.path.join(tree, "tests", "x.py"), "__name__": "x"}
exec(compile(src, "helpers", "exec"), g)
import bpy, hindsight
from hindsight.bl import datarec, guard, log, runtime
from hindsight.bl.adapters import __name__ as _n
keyed = sys.modules.get("hindsight.bl.adapters.keyed")
C, D, PATH, done, steps, start = bpy.context, bpy.data, g["PATH"], g["done"], g["steps"], g["start"]
print("LOADED", hindsight.__file__, bpy.app.version_string)
what, own = sys.argv[1], sys.argv[2] == "1"
ERR = []
old = log.error_once
def noted(key, text, *a, **k): ERR.append(str(text)[:110]); return old(key, text, *a, **k)
log.error_once = noted
def val(): return round(NT.nodes["Value"].outputs[0].default_value, 3)
def act(name, f, label=None):
    before = steps(); f(); done(label); done()
    print("ROW", what, "own" if own else "global", name, "made", len(steps() - before), "cut", len(before - steps()), "value", val(), "faults", sorted(guard._FAILED), "errors", ERR[-1:], flush=True)
def slide(d):
    if own:
        h = next(h for h in runtime.reg().histories.values() if BOX.get("_hindsight_uid") in h.members or h.uid == runtime.idmap.uid_of(BOX))
        runtime.goto_history(h, max(0, h.cursor + d)) if hasattr(runtime, "goto_history") else runtime._goto_history(h, max(0, h.cursor + d), True)
        if not hasattr(runtime, "goto_history"): datarec.resolve_missing_refs()
    else:
        runtime.goto(C, max(0, runtime.scrub_info(C)["pos"] + d))
def put(v): NT.nodes["Value"].outputs[0].default_value = v
def frame(f): return lambda: C.scene.frame_set(f)
def nothing(): pass
def move(): BOX.location.x += 1
start(own); BOX = C.object; NT = D.materials["Paint"].node_tree
def idle_then_back():
    act("typed 0.7", lambda: put(.7), "Value")
    act("moved", move, "Move")
    for f in (10, 15, 5): act("frame %d" % f, frame(f)); act("an operator that changed nothing", nothing, "Select")
    act("slider one back", lambda: slide(-1))
    act("frame 12", frame(12)); act("an operator that changed nothing, slider back", nothing, "Select")
    act("slider one on", lambda: slide(1))
if what in ("influence", "solo"):
    ad = NT.animation_data; tr = ad.nla_tracks.new(); a = D.actions.new("Other")
    m2 = D.materials.new("Tmp"); m2.use_nodes = True; m2.node_tree.nodes.new("ShaderNodeValue").inputs
    m2.node_tree.nodes["Value"].outputs[0].keyframe_insert("default_value", frame=1); tr.strips.new("S", 1, m2.node_tree.animation_data.action)
    if what == "influence": tr.mute = True; ad.action_influence = 0.0
    else: tr.strips[0].mute = True; tr.is_solo = True
    act("prepared", nothing, "NLA"); idle_then_back()
elif what == "modifier":
    G = D.node_groups.new("Geo", "GeometryNodeTree")
    for io in ("INPUT", "OUTPUT"): G.interface.new_socket("Geometry", in_out=io, socket_type="NodeSocketGeometry")
    i, o = G.nodes.new("NodeGroupInput"), G.nodes.new("NodeGroupOutput"); G.links.new(i.outputs[0], o.inputs[0]); G.nodes.new("ShaderNodeValue"); NT = G
    for f, v in ((1, 0.0), (20, 1.0)): put(v); G.keyframe_insert(PATH, frame=f)
    mo = BOX.modifiers.new("Geo", "NODES"); mo.node_group = G; C.scene.frame_set(1); act("modifier", nothing, "Add Modifier")
    act("modifier off in the viewport", lambda: setattr(mo, "show_viewport", False), "Toggle"); idle_then_back()
elif what == "autokey":
    act("frame 10", frame(10))
    def f(): put(.9); NT.keyframe_insert(PATH, frame=10)
    act("typed 0.9 with auto keying", f, "Value"); act("moved", move, "Move")
    for n, d in (("back", -1), ("back", -1), ("on", 1), ("on", 1)): act("slider " + n, lambda: slide(d))
    act("frame 1", frame(1)); act("typed 0.3 with auto keying", lambda: (put(.3), NT.keyframe_insert(PATH, frame=1)), None); act("slider back", lambda: slide(-1)); act("slider on", lambda: slide(1))
elif what == "linked":
    p = os.path.join(tempfile.mkdtemp(), "lib.blend"); m = D.materials["Paint"]; D.libraries.write(p, {m}); m.name = "Paint2"
    with D.libraries.load(p, link=True) as (a, b): b.materials = ["Paint"]
    BOX.data.materials.append(b.materials[0]); act("linked in", nothing, "Add"); act("typed 0.7", lambda: put(.7), "Value")
    act("hidden", lambda: BOX.hide_set(True), "Hide"); act("moved", move, "Move"); act("moved again", move, "Move")
    for n, d in (("back", -1), ("back", -2), ("on", 1), ("on", 2)): act("slider " + n, lambda: slide(d))
    act("shown", lambda: BOX.hide_set(False), "Show"); act("typed 0.4", lambda: put(.4), "Value")
elif what in ("raise", "raise_noguard") and keyed:
    def boom(vals, changes): raise RuntimeError("planted")
    keyed.own_numbers = boom if what == "raise_noguard" else guard.guarded("keyed")(boom)
    for v in (.7, .6, .5): act("typed %s" % v, lambda: put(v), "Value"); act("moved", move, "Move")
    act("slider back", lambda: slide(-1)); act("moved", move, "Move")
elif what == "gone":
    act("typed 0.7", lambda: put(.7), "Value"); act("moved", move, "Move")
    sizes = lambda t: print("ROW", what, own, t, {n: len(getattr(keyed, n)) for n in ("_NOTED", "_LEFT", "_OWN", "_END", "_TOUCHED", "_WHOLE")} if keyed else "", flush=True)
    for _ in range(3): slide(-1); done(); slide(1); done()
    sizes("after 3 times back and on")
    for i in range(60): slide(-1); done(); slide(1); done(); C.scene.frame_set(1 + i % 20); done()
    sizes("after 60 more, with frames")
    act("keyed node deleted", lambda: NT.nodes["Value"].id_data.nodes["Value"].outputs[0].id_data and None, "Nothing")
    val = lambda: "-"
    act("material deleted", lambda: D.materials.remove(D.materials["Paint"]), "Delete"); act("slider back", lambda: slide(-1)); act("slider on", lambda: slide(1))
    act("object deleted", lambda: D.objects.remove(BOX), "Delete"); sizes("all deleted")
    if not own: act("slider back", lambda: slide(-1)); act("slider on", lambda: slide(1))
    g["H"].fresh(); sizes("new file")
print("END", what); sys.stdout.flush(); os._exit(0)
