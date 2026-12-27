"""sp_att.py TREE CASE [B]: an act around copied keyed groups with previews on everything; which steps, and what each place shows at the same frames"""
import os, sys, json
TREE, CASE = sys.argv[1], sys.argv[2]
sys.path[:0] = [TREE]
import tests.test_bl_group_copied as T
import hindsight
from hindsight.bl import datarec, runtime, idmap, prefs
D, C, O, W = T.D, T.C, T.O, os.environ["LB4_OUT"].replace(os.sep, "/")
assert os.path.normcase(os.path.abspath(hindsight.__file__)).startswith(os.path.normcase(os.path.abspath(TREE))), hindsight.__file__
TAG = "t-%d%d" % bpy_v if (bpy_v := __import__("bpy").app.version[:2]) else ""
def pv():
    if os.environ.get("NOPV"): return
    for c in ("materials", "worlds", "images", "lights", "textures"):
        for i in getattr(D, c): i.preview_ensure()
_look = T.look
def look(): pv(); _look(); pv()
def act(f): pv(); T.act(f); pv(); O.ed.undo_push(message="act"); PLACE()
def curves(nt):
    a = nt.animation_data and nt.animation_data.action
    if not a: return []
    return list(a.fcurves) if hasattr(a, "fcurves") and not len(getattr(a, "slots", ())) else [f for l in a.layers for s in l.strips for b in s.channelbags if b.slot == nt.animation_data.action_slot for f in b.fcurves]
def num(nt):
    out = []
    for n in sorted(nt.nodes, key=lambda n: n.name):
        if n.bl_idname == "ShaderNodeValue":
            fc = [f for f in curves(nt) if '"%s"' % n.name in f.data_path]
            out.append((n.name, [round(f.evaluate(x), 3) for f in fc for x in (1, 5, 10, 20)] or round(n.outputs[0].default_value, 3)))
        elif getattr(n, "node_tree", None): out.append((n.node_tree.name, num(n.node_tree)))
    return out
def show():
    r = {o.name + "/" + s.material.name: num(s.material.node_tree) for o in D.objects for s in o.material_slots if s.material}
    r.update({o.name + "/" + m.name: (m.node_group.name, len(curves(m.node_group)), [round(f.evaluate(5), 3) for f in curves(m.node_group)]) for o in D.objects for m in o.modifiers if m.type == "NODES" and m.node_group})
    return json.loads(json.dumps(r))
def idle(): return {g.name: num(g) for g in D.node_groups if not g.users - g.use_fake_user}
SEEN = {}
def PLACE(): SEEN[T.count()] = (show(), idle())
mat = lambda n="Paint": D.materials[n].node_tree
def node(nt, g): return next(n for n in nt.nodes if getattr(n, "node_tree", None) == D.node_groups[g])
def cp(a, b): c = D.node_groups[a].copy(); c.name = b; return c
def own(g): ad = D.node_groups[g].animation_data; ad.action = ad.action.copy()
def use2(g, a, b): node(D.node_groups[g], a).node_tree = D.node_groups[b]
def key(g, v, f=10): T.key(g, v, f)
def use(m, a, b): node(mat(m), a).node_tree = D.node_groups[b]
move = lambda: D.objects["O"].location.__setitem__(1, D.objects["O"].location[1] + 1)
def gkey(g):
    nt = D.node_groups[g]
    if "V" not in nt.nodes: nt.nodes.new("ShaderNodeValue").name = "V"
    s = nt.nodes["V"].outputs[0]; s.default_value = .3; s.keyframe_insert("default_value", frame=1); s.default_value = .8; s.keyframe_insert("default_value", frame=20)
P = W + "/%s-%s.blend" % (TAG, CASE)
def reopen(save=True):
    if save: O.wm.save_as_mainfile(filepath=P)
    O.wm.open_mainfile(filepath=P); prefs.FORCE["record_scope"] = "EVERYTHING"; look()
base = [lambda: T.put(mat(), cp("Grp", "Copy")), lambda: own("Copy"), lambda: key("Copy", .2)]
def undo(): O.ed.undo(); look()
def redo(): O.ed.redo(); look()
CASES = {
 "copyofcopy": base + [lambda: use("Paint", "Copy", cp("Copy", "Copy2").name), lambda: own("Copy2"), lambda: key("Copy2", .7), move],
 "inunused": [lambda: T.put(T.tree("Outer"), cp("Grp", "Copy")), lambda: own("Copy"), lambda: key("Copy", .4), lambda: T.put(mat(), D.node_groups["Outer"]), lambda: key("Copy", .6, 5), move],
 "singletwice": [lambda: T.put(mat("Second"), D.node_groups["Grp"]), lambda: use("Paint", "Grp", cp("Grp", "S1").name), lambda: own("S1"), lambda: key("S1", .2), lambda: use("Second", "Grp", cp("Grp", "S2").name), lambda: own("S2"), lambda: key("S2", .9), move],
 "manyusers": [lambda: [T.put(mat(m), c) for c in [cp("Grp", "Copy")] for m in ("Paint", "Second")], lambda: gkey("Geo"), lambda: setattr(D.objects["P"].modifiers.new("N", "NODES"), "node_group", cp("Geo", "Geo2")), lambda: own("Geo2"), lambda: own("Copy"), lambda: key("Copy", .2), move],
 "deloriginal": base + [lambda: mat().nodes.remove(node(mat(), "Grp")), lambda: D.node_groups.remove(D.node_groups["Grp"]), lambda: key("Copy", .6, 5), move],
 "min0": base[:1],
 "groupin": [lambda: T.put(D.node_groups["Grp"], T.tree("Inner")), lambda: gkey("Inner"), lambda: T.put(mat(), cp("Grp", "Copy")), lambda: use2("Copy", "Inner", cp("Inner", "Inner2").name), lambda: own("Inner2"), lambda: gkey("Inner2"), move],
 "geomod": [lambda: gkey("Geo"), lambda: setattr(D.objects["O"].modifiers["N"], "node_group", cp("Geo", "Geo2")), lambda: own("Geo2"), lambda: gkey("Geo2"), lambda: D.node_groups.remove(D.node_groups["Geo"]), move],
 "min1": base[:2] + [lambda: use("Paint", "Copy", cp("Copy", "Copy2").name)],
 "min2": base[:1] + [lambda: use("Paint", "Copy", cp("Copy", "Copy2").name)],
 "min3": base[:1] + [lambda: use("Paint", "Copy", cp("Copy", "Copy2").name), lambda: own("Copy2")],
 "undoredo": base + ["u", "u", "r", "r", move, "u", "r"],
 "reopen": base + ["o", lambda: key("Copy", .6, 5), "o", move],
 "kill": base + [move, "k", lambda: key("Copy", .6, 5), move],
 "sharedkey": [lambda: T.put(mat(), cp("Grp", "Copy")), lambda: key("Copy", .2), move],
 "unusedkey": [lambda: cp("Grp", "Copy"), lambda: key("Copy", .2), lambda: own("Copy"), lambda: key("Copy", .9, 5), move],
 "fakenla": [lambda: setattr(D.node_groups["Grp"], "use_fake_user", True), lambda: T.put(mat(), cp("Grp", "Copy")), lambda: mat().nodes.remove(node(mat(), "Grp")), lambda: key("Copy", .2), lambda: key("Grp", .6, 5), move],
}
S = W + "/%s-%s.json" % (TAG, CASE)
w = lambda: sorted([str(x) for x in T.which()])
if "B" in sys.argv:
    T.H.fresh(); reopen(False); was, seen = json.load(open(S)); SEEN = {int(k): tuple(v) for k, v in seen.items()}
else:
    T.start(31); pv(); O.ed.undo_push(message="start"); PLACE(); act(lambda: (T.key("Grp", 0.0, 1), T.key("Grp", 1.0, 20)))
    quiet = []
    for i, f in enumerate(CASES[CASE]):
        if f == "k": O.wm.save_as_mainfile(filepath=P); json.dump((w(), SEEN), open(S, "w")); continue
        a, n = T.which(), T.count()
        if f in ("u", "r", "o"):
            {"u": undo, "r": redo, "o": reopen}[f]()
            if f == "o" and T.which() != a: quiet.append((i, f, "steps changed"))
            continue
        act(f)
        if T.count() - n != 1 or not T.which() >= a: quiet.append((i, "act", n, T.count()))
    was = w()
    print("RESULT", TAG, CASE, "acts without exactly one step:", quiet)
    if CASE == "kill": sys.stdout.flush(); os._exit(0)
made, cut, wrong, idles = set(), set(), {}, {}
n = T.count(); low = min(SEEN) + (0 if os.environ.get("LOW0") else 1)      # LOW0: also the place before the first keyframe (the older cause in finds.tsv)
late = {}
for r in (0, 1, 2):
    if r == 2: datarec.finish_operation("Change"); look(); reopen(); T.C.scene.hindsight.use_global = True; look(); n2 = T.count(); print("RESULT   reopened: steps", n2, "came", len(set(w()) - set(was) - made), "went", len(set(was) - set(w()) - cut)); n = min(n, n2)
    for k in (*range(n, low - 1, -1), *range(low, n + 1), low, n):
        T.goto("global", k)
        if r and not os.environ.get("NOFIN"): datarec.finish_operation("Change")
        look(); now = w()
        if set(now) != set(was) and not (made or cut): print("RESULT   first at", k, "of", n, "round", r, "came", [x[-40:] for x in now if x not in was][:4], "went", [x[-40:] for x in was if x not in now][:4])
        made |= set(now) - set(was); cut |= set(was) - set(now)
        if k in SEEN:
            if SEEN[k][0] != show(): (late if r == 2 else wrong).setdefault(k, (str(SEEN[k][0])[:230], str(show())[:230]))
            if {g: v for g, v in SEEN[k][1].items()} != {g: v for g, v in idle().items() if g in SEEN[k][1]}: idles.setdefault(k, (str(SEEN[k][1])[:120], str(idle())[:120]))
print("RESULT", TAG, CASE, "LOW0" if os.environ.get("LOW0") else "", "steps", len(was), "made", len(made), "cut", len(cut), "wrong places", sorted(wrong), "after reopening", sorted(late), "unused wrong", sorted(idles))
for x in (wrong, late):
    for k in sorted(x)[:int(os.environ.get("SHOWN", 1))]: print("RESULT   wrong", "late" if x is late else "", k, *x[k], sep="\n       ")
for k in sorted(idles)[:1]: print("RESULT   unused", k, *idles[k])
sys.stdout.flush(); os._exit(0)
