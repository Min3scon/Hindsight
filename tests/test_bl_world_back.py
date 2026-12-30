"""#1131: a scene's World is never lost on the way over the slider: every place shows the World the scene had there, by name
and by content, from every way there; also when the same jump crosses the making of a text or a picture.
#1132: nor is a material that only a node or a modifier's input uses."""
import contextlib, os, shutil, sys, tempfile, uuid; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import adapters, datarec, prefs, runtime
from hindsight.bl.adapters import loose, scene
from hindsight.core import registry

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


def node(kind="ShaderNodeValue"):
    nt = D.materials["Ma"].node_tree
    return next((n for n in nt.nodes if n.bl_idname == kind), None) or nt.nodes.new(kind)


def keys(x, path):
    """keyframes at 1 and 20; the person's own number comes back at frame 1"""
    x.keyframe_insert(path, frame=1)
    v = getattr(x, path) if path[0] != "[" else x["p"]
    new = [0.9, *v[1:]] if hasattr(v, "__len__") else 0.9
    x.__setitem__("p", new) if path[0] == "[" else setattr(x, path, new)
    x.keyframe_insert(path, frame=20)
    C.scene.frame_set(1)


def keyed_prop():
    D.materials["Ma"]["p"] = 0.5
    keys(D.materials["Ma"], '["p"]')


def driver():
    node("ShaderNodeBsdfPrincipled").inputs["Roughness"].driver_add("default_value").driver.expression = "frame * 0.01"


KEYS = {"keyed colour": lambda: keys(D.materials["Ma"], "diffuse_color"), "keyed node": lambda: keys(node().outputs[0], "default_value"),
        "keyed input": lambda: keys(node("ShaderNodeBsdfPrincipled").inputs["Roughness"], "default_value"), "keyed property": keyed_prop, "driver": driver}


def plays():
    """a frame change, one and then an operation, Play over 20 frames: no step"""
    for f in (7, 3):
        C.scene.frame_set(f)
        look()
        datarec.finish_operation("Select")
        look()
    for f in (*range(1, 21), 1):
        C.scene.frame_set(f)
        datarec.tick()
    datarec.finish_operation("Select")
    look()


def held():
    """an add-on's own material in the window manager, a screen and a workspace: no part of any scene"""
    for name, coll in (("WindowManager", D.window_managers), ("Screen", D.screens), ("WorkSpace", D.workspaces)):
        setattr(getattr(bpy.types, name), "test_held", bpy.props.PointerProperty(type=bpy.types.Material))
        for x in coll[:1]:
            x.test_held = D.materials.new("." + name)
    datarec.finish_operation("Select")
    look()


def played():
    """the keyframes and drivers of the material"""
    m, out = D.materials.get("Ma"), []
    for x in (m, m.node_tree) if m else ():
        if ad := x and x.animation_data:
            out += [(f.data_path, f.array_index, len(f.keyframe_points)) for f in (adapters._fcurves(ad.action, getattr(ad, "action_slot", None)) if ad.action else ())]
            out += [(d.data_path, d.driver.expression) for d in ad.drivers]
    return sorted(out, key=str)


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
    ACTS |= {f"material by {how}, {n}": [one, k, both(plays, T)] for n, k in KEYS.items()}
ACTS |= {f"kept material, {n}": [lambda: mat(fake=True) and None, k, both(plays, T)] for n, k in KEYS.items()}
ACTS["an add-on's in a window"] = [both(held, T), T]

# what a file made before #1131 and #1132 is played with (its steps hold no World a scene got, no material only a node uses)
OLD = ("later", "swapped", "had one, swapped", "changed later", "first", "kept, then used", *(f"material by {h}, {n}" for h in ("node", "input") for n in (
    "later", "in a slot too", "with Fake User", "kept, then used")))
# known limit: the older version wrote that a kept material was gone when a node or an input began to use it, and no later step makes it again
OLD_LOST = {"material by node, kept, then used", "material by input, kept, then used"}


def shown():
    w = C.scene.world
    return (round(D.objects["O"].location.x, 3), w and (w.name, [round(v, 3) for v in w.color], sorted(
        (n.name, round(n.outputs[0].default_value, 3) if n.type == "VALUE" else 0) for n in w.node_tree.nodes) if w.node_tree else None), mats(), played())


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
            now, nga = loose.scene_loose, adapters.keys.NGA_PREFIX
            for x in (adapters, scene):         # (it didn't record how a loose material plays its animation)
                older.enter_context(mock.patch.object(x, "scene_loose", lambda *a, **k: {p: v for p, v in now(*a, **k).items() if not p.startswith(nga)}))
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


def test_a_file_version_d6a9357e_really_made():
    """a material with Fake User, and one only a node uses, its colour keyed: every step is there, none is made"""
    registry.uuid = uuid        # ids made at opening are new ones: a test's repeated ones can be the file's own, and hide its steps
    for how in ("kept", "node"):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        path = shutil.copy(os.path.join(os.path.dirname(__file__), "fixtures", "older_material", how + ".blend"), tempfile.mkdtemp())
        bpy.ops.wm.open_mainfile(filepath=path)
        look()
        look()
        steps = lambda: sorted((e.seq, e.meta["label"]) for h in runtime.reg().histories.values() for e in h.entries)
        shown = lambda: len(runtime._groups(runtime._visible_uids()))
        made = [(1, "move"), (2, how), (3, "move"), (4, "text"), (5, "move")]
        got, n = steps(), shown()
        # known limit: Blender 5.x opening a file of 4.2 makes one position of what it converted (d6a9357e too)
        assert got[:5] == made and {x[1] for x in got[5:]} <= {"Changes Outside Hindsight"} and n == 5 + (len(got) > 5), (how, got, n)
        assert bpy.app.version >= (4, 3, 0) or len(got) == 5, (how, got)
        assert len(played()) == 4, (how, played())
        plays()
        for p in (0, n, 2, n):
            goto("global", p)
        assert (steps(), shown()) == (got, n), (how, "after the slider", steps(), shown())


def test_made_without_hindsight_with_keyframes():
    """a node group, two materials and a World (Fake User, keyed) and a text, made without Hindsight in a file it knows: the slider brings them back with their keyframes"""
    def made():
        g = D.node_groups.new("Lo", "GeometryNodeTree")
        ms, w = [D.materials.new(n) for n in ("Node", "Colour")], D.worlds.new("Sky")
        ms[0].use_nodes = w.use_nodes = True
        for x in (g, *ms, w):
            x.use_fake_user = True
        for nt in (g, ms[0].node_tree, w.node_tree):
            keys(nt.nodes.new("ShaderNodeValue").outputs[0], "default_value")
        keys(ms[1], "diffuse_color")
        D.texts.new("Notes").write("hello")

    def there():
        xs = [D.node_groups.get("Lo"), D.materials.get("Node"), D.materials.get("Colour"), D.worlds.get("Sky")]
        ads = [ad for x in xs if x for y in (x, getattr(x, "node_tree", None)) if y and (ad := y.animation_data) and ad.action]
        return [bool(x) for x in xs], sum(len(f.keyframe_points) for ad in ads for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None))), "Notes" in D.texts

    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M")))
    L.track_all()
    datarec.finish_operation("start")
    act(move)
    path = os.path.join(tempfile.mkdtemp(), "p.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    made()
    bpy.ops.wm.save_mainfile()
    want = there()
    assert want == ([True] * 4, 14, True), want        # (a colour is four curves)
    H.fresh()
    steps = lambda: sorted((e.seq, e.meta["label"]) for h in runtime.reg().histories.values() for e in h.entries)
    first = None
    for time in ("opened", "opened again"):
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=path)
        look()
        look()
        C.scene.hindsight.use_global = True
        end, was = len(runtime._groups(runtime._visible_uids())), steps()
        first = first or was
        assert was == first and there() == want, (time, was, first, there())
        for n in (0, end, 0, end):
            goto("global", n)
            assert steps() == was and (there() == want if n else not there()[1]), (time, n, there(), steps())
        bpy.ops.wm.save_mainfile()


def test_a_property_of_the_scene_that_points_at_a_material():
    """#1132: a custom property of the scene (also one in a group of them) or of its World, and the view layer's own material, point at the
    material they had in every place: the material goes on the way back and comes again after the properties were written"""
    def pointing():
        C.scene["m"] = D.materials.new("InScene")

    def nested():
        C.scene["n"] = {"a": D.materials.new("Nested"), "b": 1}

    def in_world():
        C.scene.world["m"] = D.materials.new("InWorld")

    def layer():
        C.view_layer.material_override = D.materials.new("Layer")

    def there():
        name = lambda x: x and x.name
        n = C.scene.get("n")
        return [name(C.scene.get("m")), name(n and n.get("a")), name(C.scene.world.get("m")), name(C.view_layer.material_override)]

    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M")))
    S()
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    ends = lambda: len(runtime._groups(runtime._visible_uids()))
    places = {ends(): there()}
    for f in (pointing, T, nested, in_world, layer, move):
        act(f)
        places[ends()] = there()
    assert places[max(places)] == ["InScene", "Nested", "InWorld", "Layer"] and len(places) == 7, places
    for n in (min(places), max(places), *reversed(places), *places, min(places), max(places)):
        goto("global", n)
        assert there() == places[n] and ends() == max(places), (n, there(), places[n], ends())


if __name__ == "__main__":
    H.run(test_the_world_is_there_at_every_place)
    H.run(test_a_file_an_older_version_made)
    H.run(test_a_file_version_d6a9357e_really_made)
    H.run(test_made_without_hindsight_with_keyframes)
    H.run(test_a_property_of_the_scene_that_points_at_a_material)
    H.finish()
