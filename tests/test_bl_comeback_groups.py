"""#360: a deleted node group comes back whole, in the modifiers, materials and groups that used it, and goes again
going forward; the same for particle settings. As in test_bl_comeback_data.py every position is visited back and forth
and the whole scene compared."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import runtime
from tests import t1_gate_lib as L
from tests.test_bl_comeback_data import D, drive, move, ob, replay


def group_input(m, name, *value):
    """A Geometry Nodes modifier's value for the group's input of that name; with a value, sets it first."""
    i = next(x.identifier for x in m.node_group.interface.items_tree
             if x.item_type == "SOCKET" and x.in_out == "INPUT" and x.name == name)
    inputs = getattr(getattr(m, "properties", None), "inputs", None)        # Blender 5.2 and later
    if value and inputs is not None:
        getattr(inputs, i).value = value[0]
    elif value:
        m[i] = value[0]
    return round(getattr(inputs, i).value if inputs is not None else m[i], 4)


def group(name="GN", kind="GeometryNodeTree", inside=None, amount=0.25):
    """Amount in, Value out, through a Math node or the group inside; a value of its own with a driver. A panel, and
    a gap in Blender's numbers for the sockets: one was deleted."""
    g = D.node_groups.new(name, kind)
    g.interface.new_socket("Amount", in_out="INPUT", socket_type="NodeSocketFloat")
    g.interface.remove(g.interface.new_socket("Gone", in_out="INPUT", socket_type="NodeSocketFloat"))
    g.interface.new_socket("Value", in_out="OUTPUT", socket_type="NodeSocketFloat")
    panel = g.interface.new_panel("More", default_closed=True)
    g.interface.new_socket("Extra", in_out="INPUT", socket_type="NodeSocketFloat", parent=panel)
    g.interface.new_socket("Last", in_out="INPUT", socket_type="NodeSocketFloat", parent=panel)
    first, last = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    if inside is None:
        mid = g.nodes.new("ShaderNodeMath")
    else:
        mid = g.nodes.new(kind.replace("Tree", "Group"))
        mid.node_tree = inside
    mid.inputs[0].default_value = amount
    g.links.new(first.outputs[0], mid.inputs[0])
    g.links.new(mid.outputs[0], last.inputs[0])
    g.nodes.new("ShaderNodeValue").name = "Own"
    drive(g, 'nodes["Own"].outputs[0].default_value')
    return g


def use(name, g):
    m = ob(name).modifiers.new("GN", "NODES")
    m.node_group = g
    group_input(m, "Amount", 0.5), group_input(m, "Last", 0.125)


def reopen():
    """Save and open again: Blender drops what nothing uses, and Hindsight knows only what the file holds."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "saved.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)


def every(cases):
    """Run them all, also after a red one."""
    bad = []
    for name, go in cases:
        try:
            go()
        except Exception as e:
            bad.append(f"[{name}] {type(e).__name__}: {str(e)[:500]}")
    assert not bad, " ## ".join(bad)


def delete(*names):
    return "Delete " + " and ".join(names), lambda: D.batch_remove([D.node_groups[n] for n in names])


def after(*left):
    """At the newest step: only the groups left there, and the jumps made no step of their own."""
    assert sorted(g.name for g in D.node_groups) == sorted(left), [g.name for g in D.node_groups]
    seq = L.max_seq()
    L.tick_like("Nothing")
    assert L.max_seq() == seq, "a step of its own after the jumps"


def test_group_of_modifiers():
    def setup():
        g = group()
        use("A", g), use("Z", g)
    replay(setup, move("A"), delete("GN"), move("Z"))
    after()


def tinted():
    m = D.materials.new("Red")
    m.use_nodes = True
    n = m.node_tree.nodes.new("ShaderNodeGroup")
    n.node_tree = group("Tint", "ShaderNodeTree")
    n.inputs[0].default_value = 0.75
    shader = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
    m.node_tree.links.new(n.outputs[0], shader.inputs["Roughness"])
    ob("A").data.materials.append(m)


def test_group_of_a_material():
    replay(tinted, move("A"), delete("Tint"), move("Z"))
    after()


def test_group_in_a_group():
    """Each deleted alone and both at once. Either object records the inner one: the first by name that uses it."""
    def case(gone, left, inner_too):
        def setup():
            inner = group("In")
            use("Z" if inner_too == "A" else "A", group("Out", inside=inner))
            if inner_too:
                use(inner_too, inner)
        replay(setup, move("A"), delete(*gone), move("Z"))
        after(*left)
    every([((gone, inner_too), lambda a=(gone, left, inner_too): case(*a))
           for gone, left in ((("In",), ("Out",)), (("Out",), ("In",)), (("In", "Out"), ()))
           for inner_too in ("", "A", "Z")])


def test_saved_and_reopened_before_every_jump():
    nested = lambda: use("A", group("Out", inside=group("In")))
    unused = "Remove the modifier", lambda: ob("A").modifiers.clear()

    def case(setup, op):
        replay(setup, move("A"), op, move("Z"), between=reopen)
        reopen()
        after()
    every([(name, lambda a=(setup, op): case(*a)) for name, setup, op in (
                            ("modifier", lambda: use("A", group()), delete("GN")), ("material", tinted, delete("Tint")),
                            ("nested", nested, delete("In", "Out")), ("unused", lambda: use("A", group()), unused),
                            ("nested, unused", nested, unused))])


def dust(*names):
    """One particle system on each, all with the same settings."""
    for n in names:
        ob(n).modifiers.new("Dust", "PARTICLE_SYSTEM")
        ob(n).particle_systems[0].settings = ob(names[0]).particle_systems[0].settings
    st = ob(names[0]).particle_systems[0].settings
    st.name, st.count, st.frame_end = "Dust", 37, 12.0
    drive(st, "normal_factor")


def test_particle_settings():
    gone = "Delete the settings", lambda: D.batch_remove([D.particles["Dust"]])
    unused = "Remove the modifier", lambda: ob("A").modifiers.clear()

    def case(names, op, between):
        replay(lambda: dust(*names), move("A"), op, move("Z"), between=between or (lambda: None))
        seq = L.max_seq()
        L.tick_like("Nothing")
        assert L.max_seq() == seq, "a step of its own after the jumps"
    every([((a[0], a[1][0], bool(a[2])), lambda a=a: case(*a)) for a in ((("A",), gone, None), (("A", "Z"), gone, None), (("A",), gone, reopen),
                               (("A",), unused, None), (("A",), unused, reopen))])


def test_renaming_a_node_group_is_no_step():
    """Its name is recorded to make it again with (older files have none): not a change of its own."""
    replay(lambda: use("A", group()), move("A"))
    seq = L.max_seq()
    D.node_groups["GN"].name = "Renamed"
    L.tick_like("Rename")
    assert L.max_seq() == seq
    D.batch_remove([D.node_groups["Renamed"]])
    L.tick_like("Delete the group")
    L.goto_after(seq)
    assert ob("A").modifiers["GN"].node_group.name == "Renamed"


def test_older_file():
    """It has no snapshot of a group: opening it makes no step, and a group deleted from now on comes back."""
    replay(lambda: use("A", group()), move("A"))
    older = []
    for st in runtime._STATES.values():
        for (_adapter, path), v in st.values.items():
            if path.startswith("@ls:") and v[0] == "node_groups":
                older.append((st, (_adapter, path)))
    assert older
    for st, k in older:
        del st.values[k]
    seq = L.max_seq()
    reopen()
    L.tick_like("Nothing")
    new = [str(e.load())[:1500] for h in runtime.reg().histories.values() for e in h.entries if e.seq > seq]
    assert not new, f"opening it made a step: {new}"
    D.batch_remove([D.node_groups["GN"]])
    L.tick_like("Delete the group")
    assert L.max_seq() > seq
    L.goto_after(seq)
    assert ob("A").modifiers["GN"].node_group.name == "GN"
    assert len(ob("A").modifiers["GN"].node_group.links) == 2


def test_reading_a_keyed_group_leaves_its_keyframes():
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    m = D.materials.new("Ma")
    m.use_nodes = True
    bpy.context.object.data.materials.append(m)
    g = D.node_groups.new("Grp", "ShaderNodeTree")
    v = g.nodes.new("ShaderNodeValue").outputs[0]
    m.node_tree.nodes.new("ShaderNodeGroup").node_tree = g
    for f, x in ((1, 0.0), (20, 1.0)):
        v.default_value = x
        v.keyframe_insert("default_value", frame=f)
    L.track_all()                                   # the first read
    a = g.animation_data.action
    curves = [c for l in a.layers for s in l.strips for b in s.channelbags for c in b.fcurves] if hasattr(a, "layers") else a.fcurves
    assert [[tuple(k.co) for k in c.keyframe_points] for c in curves] == [[(1.0, 0.0), (20.0, 1.0)]]


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
