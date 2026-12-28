"""which keyed values, changed by hand without a key, make a step (each kind by itself)"""
import importlib.util, os, sys
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
s = importlib.util.spec_from_file_location("kbh", os.environ["HS_W"] + "/tests/test_bl_keyed_by_hand.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
D, C = bpy.data, bpy.context
print("RESULT", hindsight.__file__, bpy.app.version_string)
def data(col, typ, path, keys, hand):
    def f():
        d = getattr(D, col).new("Dt", *typ); C.collection.objects.link(D.objects.new("Ob", d))
        return (lambda: getattr(D, col)["Dt"]), path, keys, hand
    return f
def on(prep, path, keys, hand):
    def f():
        get = m.cube(); prep(get()); return get, path, keys, hand
    return f
def world():
    w = D.worlds.new("W"); C.scene.world = w; w.use_nodes = True; w.node_tree.nodes.new("ShaderNodeMath").name = "X"
    return (lambda: D.worlds["W"].node_tree), 'nodes["X"].inputs[0].default_value', (1.0, 2.0), 7.0
def worldc():
    w = D.worlds.new("W"); C.scene.world = w; w.use_nodes = False
    return (lambda: D.worlds["W"]), "color", ((0.1, 0.1, 0.1), (0.9, 0.9, 0.9)), (0.3, 0.4, 0.5)
def mat():
    m.cube()().data.materials.append(D.materials.new("M")); return (lambda: D.materials["M"]), "roughness", (0.1, 0.9), 0.3
def geo():
    g = D.node_groups.new("G", "GeometryNodeTree"); g.nodes.new("ShaderNodeMath").name = "X"; m.cube()().modifiers.new("GN", "NODES").node_group = g
    return (lambda: D.node_groups["G"]), 'nodes["X"].inputs[0].default_value', (1.0, 2.0), 7.0
m.KINDS.update({"camera lens": data("cameras", (), "lens", (20.0, 90.0), 33.0), "curve bevel": data("curves", ("CURVE",), "bevel_depth", (0.1, 0.9), 0.3),
    "light colour": data("lights", ("POINT",), "color", ((0, 0, 0), (1, 1, 1)), (0.1, 0.9, 0.3)), "speaker": data("speakers", (), "volume", (0.1, 0.9), 0.3),
    "modifier": on(lambda o: o.modifiers.new("B", "BEVEL"), 'modifiers["B"].width', (0.1, 0.9), 0.3),
    "constraint": on(lambda o: o.constraints.new("LIMIT_LOCATION"), 'constraints[0].influence', (0.1, 0.9), 0.3),
    "object colour": on(lambda o: None, "color", ((0, 0, 0, 1), (1, 1, 1, 1)), (0.1, 0.9, 0.3, 1.0)), "delta": on(lambda o: None, "delta_location", ((0, 0, 0), (1, 1, 1)), (3.0, 4.0, 5.0)),
    "hide (switch)": on(lambda o: None, "hide_render", (False, True), True), "world nodes": world, "world colour": worldc, "material itself": mat, "geometry nodes": geo})
for k in list(m.KINDS):
    try:
        idb, path, hand = m.ready(k); was = m.steps(); m.put(idb, path, hand); m.timer(); a = len(m.steps()) - len(was); typed = m.at(idb, path); n = len(m.hist().entries)
        kept = m.steps()[:len(was)] == was
        m.frame(9); m.frame(5); b = len(m.steps()) - len(was)
        print("RESULT KIND", k, "| steps by hand", a, "after frames", b, "| old steps kept", kept, "| typed", typed)
    except Exception as e:
        print("RESULT KIND", k, "ERROR", repr(e)[:200])
sys.stdout.flush(); os._exit(0)
