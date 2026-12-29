import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1073: something copied and put to use: the Global slider there and back twice makes and cuts no step (WHICH steps, not
how many), and what is used at a place is what was used there."""
import tempfile
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, seeded
from hindsight.bl import adapters, datarec, idmap, prefs, runtime

D, C, O = bpy.data, bpy.context, bpy.ops
which = lambda: {(h.uid, e.seq, e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}
count = lambda: len(runtime._groups(runtime._visible_uids()))


def tree(name, kind="ShaderNodeTree"):
    g = D.node_groups.new(name, kind)
    if kind == "ShaderNodeTree":
        g.nodes.new("ShaderNodeValue").name = "Value"
    return g


def put(nt, g):
    nt.nodes.new("ShaderNodeGroup").node_tree = g


def in_tree(nt):
    out = []
    for n in sorted(nt.nodes, key=lambda n: n.name):
        if getattr(n, "node_tree", None):
            out += [n.node_tree.name, in_tree(n.node_tree)]
        elif getattr(n, "image", None):
            out.append(n.image.name)
    return out


def used():
    ob = D.objects["O"]
    return ([(s.material.name, in_tree(s.material.node_tree)) for x in "OP" for s in D.objects[x].material_slots if s.material],
            [m.node_group.name for m in ob.modifiers if m.node_group], C.scene.world.name)


def start(seed):
    seeded(-seed - 1000)        # the new file's scene takes its id from here: one of the last file's ids comes again below, and two things had one
    H.fresh()
    seeded(seed)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for n, mat in (("O", "Paint"), ("P", "Second")):
        O.mesh.primitive_cube_add()
        C.object.name = n
        m = D.materials.new(mat)
        m.use_nodes = True
        C.object.data.materials.append(m)
    put(D.materials["Paint"].node_tree, tree("Grp"))
    t = D.materials["Paint"].node_tree.nodes.new("ShaderNodeTexImage")
    t.name, t.image = "Tex", D.images.new("Img", 4, 4)
    D.objects["O"].modifiers.new("N", "NODES").node_group = tree("Geo", "GeometryNodeTree")
    C.scene.world = D.worlds.new("Sky")
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    look()


def copied(what, seed, *more, before=lambda: None):
    start(seed)
    before()
    seen = {count(): used()}
    for f in (lambda: D.objects["O"].location.__setitem__(0, 2.0), what, *more):
        was, n = which(), count()
        act(f)
        assert count() - n == 1 and which() > was, (n, count(), sorted(which() ^ was, key=str))
        seen[count()] = used()
    was, n = which(), count()
    low = min(seen)
    for k in (*range(n, low - 1, -1), *range(low, n + 1), low, n, low, n):
        goto("global", k)
        datarec.finish_operation("Change")
        look()
        assert which() == was, (k, n, sorted(x[2] for x in was - which()), sorted(x[2] for x in which() - was))
        assert seen.setdefault(k, used()) == used(), (k, seen[k], used())


def copy_of(coll, name):
    c = coll[name].copy()
    c.name = "Copy"
    return c


def test_group_in_the_material():
    copied(lambda: put(D.materials["Paint"].node_tree, copy_of(D.node_groups, "Grp")), 1)


def test_group_in_two_materials():
    def both():
        c = copy_of(D.node_groups, "Grp")
        for m in ("Paint", "Second"):
            put(D.materials[m].node_tree, c)
    copied(both, 2)


def test_group_in_a_group():
    def inside():
        outer = tree("Outer")
        put(outer, copy_of(D.node_groups, "Grp"))
        put(D.materials["Paint"].node_tree, outer)
    copied(inside, 3)


def test_group_in_the_group_already_there():
    copied(lambda: put(D.node_groups["Grp"], copy_of(D.node_groups, "Grp")), 4)


def key(name, v, frame=None):
    out = D.node_groups[name].nodes["Value"].outputs[0]
    out.default_value = v
    out.keyframe_insert("default_value", frame=frame or C.scene.frame_current)


def keyed():
    act(lambda: (key("Grp", 0.0, 1), key("Grp", 1.0, 20)))


def test_keyed_group():
    copied(lambda: put(D.materials["Paint"].node_tree, copy_of(D.node_groups, "Grp")), 10, before=keyed)


def test_keyed_copy_with_its_own_action():
    def own():
        ad = D.node_groups["Copy"].animation_data
        ad.action = ad.action.copy()
    copied(lambda: put(D.materials["Paint"].node_tree, copy_of(D.node_groups, "Grp")), 11, own, lambda: key("Copy", 0.2),
           lambda: (C.scene.frame_set(14), D.objects["O"].location.__setitem__(1, 3.0)), before=keyed)


def test_the_keys_belong_to_the_one_in_use():
    start(14)
    keyed()
    nt = lambda: D.materials["Paint"].node_tree
    act(lambda: put(nt(), copy_of(D.node_groups, "Grp")))
    act(lambda: nt().nodes.remove(next(n for n in nt().nodes if getattr(n, "node_tree", None) == D.node_groups["Copy"])))
    was = which()
    act(lambda: key("Grp", 0.5, 10))
    of = {h.uid: idmap.find(h.members[0]).name for h in runtime.reg().histories.values()}
    assert [of[x[0]] for x in which() - was] == ["O"], "the scene took them too, for the copy nobody uses"
    was, n = which(), count()
    for k in (n - 1, n - 3, n):          # (from before the first key the copy comes back without its action: older, its own cause)
        goto("global", k)
        datarec.finish_operation("Change")
        look()
        assert which() == was, (k, sorted(which() ^ was, key=str))
    assert len(D.actions["GrpAction"].fcurves[0].keyframe_points if hasattr(D.actions["GrpAction"], "fcurves") else
               D.actions["GrpAction"].layers[0].strips[0].channelbags[0].fcurves[0].keyframe_points) == 3


def key_of(x, v, frame=None):
    out = x.node_tree.nodes["Value"].outputs[0]
    out.default_value = v
    out.keyframe_insert("default_value", frame=frame or C.scene.frame_current)


def keyed_in(coll, name):          # (the collection by its name: a new file has another one)
    def f():
        getattr(D, coll)[name].use_nodes = True
        getattr(D, coll)[name].node_tree.nodes.new("ShaderNodeValue").name = "Value"
        key_of(getattr(D, coll)[name], 0.0, 1)
        key_of(getattr(D, coll)[name], 1.0, 20)
    return lambda: act(f)


def test_keyed_material():
    copied(lambda: setattr(D.objects["O"].material_slots[0], "material", copy_of(D.materials, "Paint")), 12,
           before=keyed_in("materials", "Paint"))


def test_keyed_world():
    copied(lambda: setattr(C.scene, "world", copy_of(D.worlds, "Sky")), 13, before=keyed_in("worlds", "Sky"))


def test_keyed_world_with_fake_user():
    def use():
        w = copy_of(D.worlds, "Sky")
        w.use_fake_user = True
        C.scene.world = w
    copied(use, 13, before=keyed_in("worlds", "Sky"))


def test_material():
    copied(lambda: setattr(D.objects["O"].material_slots[0], "material", copy_of(D.materials, "Paint")), 6)


def test_world():
    copied(lambda: setattr(C.scene, "world", copy_of(D.worlds, "Sky")), 7)


def test_image():
    copied(lambda: setattr(D.materials["Paint"].node_tree.nodes["Tex"], "image", copy_of(D.images, "Img")), 8)


def test_a_group_a_person_leaves_unused_is_a_step():
    copied(lambda: tree("Alone"), 9)


def number(name="Idle"):
    return round(D.node_groups[name].nodes["Value"].outputs[0].default_value, 3)


def in_a_step(v, name="Idle"):
    k = adapters.keys.NG_PREFIX + idmap.uid_of(D.node_groups[name])
    out = lambda rec: isinstance(rec, dict) and rec["tree"]["node"]["Value"].get("out")
    return any(isinstance(x := out(rec), float) and round(x, 3) == v for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)
               for r in (e.step or h.step(i)).records for p, ch in (getattr(r, "changes", None) or {}).items() if p == k for rec in ch)


def idle(shared=False):
    c = copy_of(D.node_groups, "Grp")
    c.name, c.use_fake_user = "Idle", True
    if not shared:
        c.animation_data.action = c.animation_data.action.copy()


def back(n):
    runtime.goto(C, n - 1)


def dragged(n):
    seen = []
    for k, final in ((n - 1, False), (n, False), (n - 1, False), (n - 1, True)):
        runtime.goto(C, k, final=final, compared=seen)
    runtime.push_drag(C)


def reopened():
    path = os.path.join(tempfile.mkdtemp(), "idle.blend")
    O.wm.save_as_mainfile(filepath=path)
    O.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    look()


def typed_there(seed, jump=back, last=lambda: None, first=idle, more=None, before=lambda n: None):
    """0.77 typed into a keyed group, a jump over another group's key: what the group holds after the jump, at the newest place, after the
    next operator and in the file; does a step hold it; the steps cut."""
    start(seed)
    keyed()
    for f in (first, *filter(None, (more,)), lambda: (key("Grp", 0.4, 12), last())):
        act(f)
    n = count()
    before(n)
    D.node_groups["Idle"].nodes["Value"].outputs[0].default_value = 0.77
    C.view_layer.update()
    O.ed.undo_push(message="typed")
    was = which()
    jump(n)
    look()
    out = [number()]
    goto("global", count())
    out.append(number())
    act(lambda: D.objects["O"].location.__setitem__(1, 3.0))
    out += [number(), in_a_step(0.77), len(was - which())]
    reopened()
    return [*out[:3], number(), *out[3:]]


def outer():
    g = tree("Outer")
    g.use_fake_user = True
    put(g, D.node_groups["Idle"])


def nobodys():
    m = D.materials.new("Nobody")
    m.use_nodes = m.use_fake_user = True
    put(m.node_tree, D.node_groups["Idle"])


TYPED = {
    "right_before": {},
    "shared_action": dict(first=lambda: idle(True)),
    "half_a_second_before": dict(jump=lambda n: (look(), back(n))),
    "second_jump": dict(jump=lambda n: runtime.goto(C, n), before=back),
    "drag": dict(jump=dragged),
    "after_a_reopen": dict(before=lambda n: reopened()),
    "in_an_unused_group": dict(more=outer),
    "jump_takes_its_unused_group": dict(last=outer),
    "jump_takes_its_unused_material": dict(last=nobodys),
    "jump_leaves_it_unused": dict(last=lambda: put(D.materials["Paint"].node_tree, D.node_groups["Idle"])),
}


def typed_stays(name):
    """What a person types into a keyed group nobody uses is told to nobody: a jump may not write the recorded number over it."""
    got = typed_there(41, **TYPED[name])
    if name == "jump_leaves_it_unused":     # (used, so told: its own step; the jump goes back over it, and in the file its curve plays)
        got[0] = got[3] = 0.77
    assert got == [0.77, 0.77, 0.77, 0.77, True, 0], got


for _n in TYPED:
    globals()["test_typed_" + _n] = lambda n=_n: typed_stays(n)

if __name__ == "__main__":
    for f in [f for n, f in sorted(globals().items()) if n.startswith("test_")]:
        H.run(f)
    H.finish()
