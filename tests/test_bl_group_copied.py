import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1073: something copied and put to use: the Global slider there and back twice makes and cuts no step (WHICH steps, not
how many), and what is used at a place is what was used there."""
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, seeded
from hindsight.bl import datarec, idmap, prefs, runtime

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


def test_material():
    copied(lambda: setattr(D.objects["O"].material_slots[0], "material", copy_of(D.materials, "Paint")), 6)


def test_world():
    copied(lambda: setattr(C.scene, "world", copy_of(D.worlds, "Sky")), 7)


def test_image():
    copied(lambda: setattr(D.materials["Paint"].node_tree.nodes["Tex"], "image", copy_of(D.images, "Img")), 8)


def test_a_group_a_person_leaves_unused_is_a_step():
    copied(lambda: tree("Alone"), 9)


if __name__ == "__main__":
    for f in [f for n, f in sorted(globals().items()) if n.startswith("test_")]:
        H.run(f)
    H.finish()
