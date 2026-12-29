"""#1131: a scene's World is never lost on the way over the slider: every place shows the World the scene had there, by name
and by content, from every way there; also when the same jump crosses the making of a text or a picture.
#1132: nor is a material that only a node or a modifier's input uses."""
import contextlib, os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters import loose

C, D = bpy.context, bpy.data


def world(name="Wo", fake=False, red=0.25):
    w = D.worlds.new(name)
    w.color = (red, 0.5, 0.75)
    if not w.node_tree:
        w.use_nodes = True
    w.node_tree.nodes.new("ShaderNodeValue").outputs[0].default_value = red
    w.use_fake_user = fake
    return w


def S(name="Wo", **k):
    C.scene.world = world(name, **k)


def T():
    D.texts.new("Tx")


def picture():
    i = D.images.new("Pic", 4, 4)
    i.pack()
    i.use_fake_user = True


def operator():
    bpy.ops.world.new()
    C.scene.world = D.worlds[-1]


def drop():
    C.scene.world.use_fake_user = False
    C.scene.world = None


def both(*fs):
    def both():
        for f in fs:
            f()
    return both


def keep():
    world("Wo", fake=True)


def use():
    C.scene.world = D.worlds["Wo"]
    C.scene.world.use_fake_user = False


def red():
    C.scene.world.color = (0.9, 0.5, 0.75)


def glob():
    C.scene.hindsight.use_global = not C.scene.hindsight.use_global


def mat(name="Ma", fake=False, red=0.25):
    m = D.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = (red, 0.5, 0.75, 1)
    m.use_fake_user = fake
    return m


def group():
    g = D.node_groups.new("Gr", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Ma", in_out="INPUT", socket_type="NodeSocketMaterial")
    g.nodes.new("GeometryNodeSetMaterial")
    D.objects["O"].modifiers.new("G", "NODES").node_group = g


def the_socket():
    return next(n for n in D.node_groups["Gr"].nodes if n.bl_idname == "GeometryNodeSetMaterial").inputs["Material"]


def the_input():
    md = D.objects["O"].modifiers["G"]
    key = next(i.identifier for i in md.node_group.interface.items_tree if i.name == "Ma")
    return (getattr(md.properties.inputs, key), "value") if bpy.app.version >= (5, 2, 0) else (md, key)


def by_node(m):
    the_socket().default_value = m


def by_input(m):
    o, key = the_input()
    setattr(o, key, m) if key == "value" else o.__setitem__(key, m)
    D.objects["O"].update_tag()


def mats():
    o, key = the_input()
    return [m and (m.name, [round(v, 3) for v in m.diffuse_color], m.node_tree and len(m.node_tree.nodes))
            for m in (the_socket().default_value, getattr(o, key) if key == "value" else o.get(key), *D.objects["O"].data.materials)]


def paint():
    D.materials["Ma"].diffuse_color = (0.9, 0.5, 0.75, 1)


def slot():
    D.objects["O"].data.materials.append(D.materials["Ma"])


second = lambda: S("Second", red=0.5)
ACTS = {"later": [S, T], "at once": [both(S, T)], "a picture": [S, picture], "at once, a picture": [both(S, picture)],
        "another loose World": [S, lambda: world("Loose", fake=True) and None], "operator": [operator, T],
        "swapped": [S, second, T], "had one, swapped": [None, S, T], "had one, a picture at once": [None, both(S, picture)],
        "taken off": [None, drop, T], "changed later": [S, T, red], "first": [T, S, red], "kept, then used": [keep, use, T],
        "with Fake User": [lambda: S(fake=True), T], "with Fake User alone": [lambda: S(fake=True)]}
for how, put in (("node", by_node), ("input", by_input)):
    one = lambda put=put, **k: put(mat(**k))
    ACTS |= {f"material by {how}, {n}": a for n, a in {
        "later": [one, T], "at once": [both(one, T)], "changed": [one, T, paint], "in a slot too": [one, slot, T],
        "swapped": [one, lambda one=one: one(name="Other", red=0.5), T], "with Fake User": [lambda one=one: one(fake=True), T],
        "kept, then used": [lambda: mat(fake=True) and None, lambda put=put: put(D.materials["Ma"]), T]}.items()}

# what a file made before #1131 and #1132 is played with (its steps hold no World a scene got, no material only a node uses)
OLD = ("later", "swapped", "had one, swapped", "changed later", "first", "kept, then used", *(f"material by {h}, {n}" for h in ("node", "input") for n in (
    "later", "in a slot too", "with Fake User", "kept, then used")))
# known limit: the older version wrote that a kept material was gone when a node or an input began to use it, and no later step makes it again
OLD_LOST = {"material by node, kept, then used", "material by input, kept, then used"}


def shown():
    w = C.scene.world
    return (round(D.objects["O"].location.x, 3), w and (w.name, [round(v, 3) for v in w.color], sorted(
        (n.name, round(n.outputs[0].default_value, 3) if n.type == "VALUE" else 0) for n in w.node_tree.nodes) if w.node_tree else None), mats())


def kept():
    return sorted(w.name for w in (*D.worlds, *D.materials) if w.use_fake_user and not w.name.startswith("."))


def play(name, seed, old=False):
    """the acts, then every way over the slider; what was wrong. old: a file an older version made, opened by this one"""
    H.fresh()
    seeded(seed)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M")))
    group()
    acts = list(ACTS[name])
    if acts[0] is None:
        C.scene.world = world("Before", red=0.125)
        acts = acts[1:]
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    was = [(shown(), kept())]
    with contextlib.ExitStack() as older:
        if old:
            older.enter_context(mock.patch.object(loose, "used_by_others", set))
            older.enter_context(mock.patch.object(datarec, "_worlds_changed", lambda ch: set()))
        for f in (move, *acts, move):
            act(f)
            was.append((shown(), kept()))
    end, bad = len(was) - 1, []
    count = lambda: len(runtime._groups(runtime._visible_uids()))
    if count() != end:
        bad.append(("steps made", count(), "not", end))
    walk = (*range(end, -1, -1), *range(end + 1))
    # known limit: a World made with its Fake User on stays in the file, unused, at the places before it was made
    # (an older version's step that uses a kept World doesn't say its Fake User went off: it is on after the slider was before it)
    stays = {"Wo"} if name.startswith("with Fake User") or old and name == "kept, then used" else set()

    def ways(part, first=0):
        for way, places in (("click", (0, end, 1, 2, 0, 2, 1, end, 0, end - 1, end)), ("walk", walk)):
            for p in places:
                goto("global", p)
                if p >= first and (shown() != was[p][0] or not set(was[p][1]) <= set(kept()) <= {*was[p][1], *stays}):
                    bad.append((part, way, p, shown(), kept(), "not", was[p]))
        if count() != end:
            bad.append((part, "steps nobody made", count(), "not", end))
    path = os.path.join(tempfile.mkdtemp(), "w.blend")
    if old:
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        look()
        ways("old", 3)               # (from the place where what was made is all there)
        return bad
    ways("open")
    if name != "operator":
        glob()
        for p in (0, 9, 0, 9):
            goto("own", p)
        if shown() != was[end][0]:
            bad.append(("Global off", shown(), "not", was[end][0]))
        glob()
        goto("global", end)
    for at in (0, 2, end):
        goto("global", at)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        look()
        ways(f"saved at {at}")
    return bad


def test_the_world_is_there_at_every_place():
    bad = {n: b[:2] + [len(b)] for n in ACTS for s in (1, 8) if (b := play(n, s))}
    assert not bad, "\n".join(f"{n}: {b}" for n, b in bad.items())


def test_a_file_an_older_version_made():
    bad = {n: b[:2] + [len(b)] for n in OLD for s in (1, 8) if (b := play(n, s, old=True))}
    assert bad.keys() == OLD_LOST, "\n".join(f"{n}: {b}" for n, b in bad.items())


if __name__ == "__main__":
    H.run(test_the_world_is_there_at_every_place)
    H.run(test_a_file_an_older_version_made)
    H.finish()
