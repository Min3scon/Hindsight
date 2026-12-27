"""gr_guard.py TREE: what a person does right after a jump is always exactly one step that holds it, 0.0 s and 0.3 s later"""
import os, sys, time
TREE = sys.argv[1]; sys.path[:0] = [TREE]
import tests.test_bl_group_copied as T
import hindsight
from hindsight.bl import datarec, runtime
D, O = T.D, T.O
print("RESULT", hindsight.__file__, __import__("bpy").app.version_string)
mat = lambda: D.materials["Paint"].node_tree
def cp(): c = D.node_groups["Grp"].copy(); c.name = "Copy"; T.put(mat(), c)
def own(): ad = D.node_groups["Copy"].animation_data; ad.action = ad.action.copy()
def val(nt, v):
    if "Mine" not in nt.nodes: nt.nodes.new("ShaderNodeValue").name = "Mine"
    nt.nodes["Mine"].outputs[0].default_value = v
def typed(): D.objects["O"].location[0] += 1.5
def oper():
    o = D.objects["O"]; __import__("bpy").context.view_layer.objects.active = o; o.select_set(True); O.transform.translate(value=(0, 0, 1))
ACTS = {"typed value": (typed, lambda: round(D.objects["O"].location[0], 3)), "operator": (oper, lambda: round(D.objects["O"].location[2], 3)),
        "number in the material": (lambda: val(mat(), .5 + T.count() / 100), lambda: "Mine" in mat().nodes and round(mat().nodes["Mine"].outputs[0].default_value, 3)),
        "key in the group": (lambda: T.key("Grp", .33, 7), lambda: len(D.node_groups["Grp"].nodes)),
        "group's name": (lambda: setattr(D.node_groups["Grp"], "name", "Grp"), None),
        "node taken out": (lambda: mat().nodes.remove([n for n in mat().nodes if getattr(n, "node_tree", None)][0]), lambda: len(mat().nodes)),
        "fake user": (lambda: setattr(D.materials["Paint"], "use_fake_user", not D.materials["Paint"].use_fake_user), lambda: D.materials["Paint"].use_fake_user)}
def tick():
    runtime._tick_once(); datarec.tick()
good = bad = 0
for wait in (0.0, 0.3):
    for name, (f, read) in ACTS.items():
        if read is None: continue
        T.start(31)
        T.act(lambda: (T.key("Grp", 0.0, 1), T.key("Grp", 1.0, 20)))
        for a in (cp, own, lambda: T.key("Copy", .2, 10)): T.act(a)
        n = T.count(); T.goto("global", n - 2); T.goto("global", n)
        was, there = T.which(), read()
        if wait: time.sleep(wait); tick()
        f(); name == "fake user" and datarec.finish_operation("Change"); __import__("bpy").context.view_layer.update(); now = read()
        time.sleep(.6); tick(); tick(); datarec.flush_pending()
        same = T.which()
        new = len(same - was); ok = new == 1 and same >= was
        m = T.count(); T.goto("global", m - 1); back = read(); T.goto("global", m); again = read()
        held = back == there and again == now and T.which() == same
        good += ok and held; bad += not (ok and held)
        print("RESULT guard", wait, name, "steps", new, "cut", len(was - same), "held", held, (there, now, back, again) if not held else "")
print("RESULT guards good", good, "bad", bad)
sys.stdout.flush(); os._exit(0)
