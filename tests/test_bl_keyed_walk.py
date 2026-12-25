"""A value that its curve gives at the frame shown is nobody's change: after a slider jump and another frame, selecting
or a stroke puts no keyed value in a step, and Select All keeps the steps ahead (#723). The person's changes are steps."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C, D = bpy.context, bpy.data
A = lambda: D.objects["A"]
NODES = lambda: D.materials["Paint"].node_tree
GN = 'modifiers["GN"].properties.inputs.Socket_%d.value' if bpy.app.version >= (5, 2) else 'modifiers["GN"]["Socket_%d"]'
KINDS = {            # what is keyed -> datablock, path, item
    "Bevel": (A, 'modifiers["Bevel"].width'),
    "Bevel in percent": (A, 'modifiers["Bevel"].width_pct'),
    "Geometry Nodes input": (A, GN % 2),
    "Location X": (A, "location", 0),
    "influence": (A, 'constraints["Limit"].influence'),
    "shape key": (lambda: A().data.shape_keys, 'key_blocks["Up"].value'),
    "colour": (NODES, 'nodes["RGB"].outputs[0].default_value', 0),
}
BESIDE = ("location[1]", "location[2]", "scale[0]", 'modifiers["Bevel"].segments', 'modifiers["Bevel"].profile',
          'modifiers["Solidify"].thickness', 'modifiers["Solidify"].offset', GN % 3, 'constraints["Limit"].max_x', "pass_index")


def put(idb, path, v):
    if path.endswith('"]') and path.startswith("modifiers"):         # 4.2: an input is a custom property
        idb.modifiers["GN"][path.split('"')[3]] = v
    elif path.endswith("]"):
        idb.path_resolve(path[:path.rindex("[")])[int(path[path.rindex("[") + 1:-1])] = v
    else:
        st, _, name = path.rpartition(".")
        setattr(idb.path_resolve(st) if st else idb, name, v)
    idb.update_tag()


def do(label, fn):
    fn()
    C.view_layer.update()
    datarec.finish_operation(label, select_only=label == "Select", topology=label != "Move")
    for _ in range(3):
        C.view_layer.update(); runtime._tick_once(); datarec.tick()


def steps():
    return {(u, e.seq): sorted(str(c[1])[:12] for r in h.step(i).records for c in r.changes)
            for u, h in runtime._REG.histories.items() for i, e in enumerate(h.entries)}


def scene(kind, scope):
    """The value keyed at 1 and 11, two moves, one step back, frame 6."""
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = scope == "Global"
    bpy.ops.mesh.primitive_cube_add(); a = C.object; a.name = "A"
    a.modifiers.new("Bevel", "BEVEL").offset_type = "PERCENT" if "percent" in kind else "OFFSET"
    a.modifiers.new("Solidify", "SOLIDIFY"); a.constraints.new("LIMIT_LOCATION").name = "Limit"
    a.shape_key_add(name="Basis"); a.shape_key_add(name="Up")
    m = D.materials.new("Paint"); m.use_nodes = True; m.node_tree.nodes.new("ShaderNodeRGB").name = "RGB"; a.data.materials.append(m)
    g = D.node_groups.new("Grp", "GeometryNodeTree"); new = g.interface.new_socket
    new("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"); new("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    new("F", in_out="INPUT", socket_type="NodeSocketFloat"); new("G", in_out="INPUT", socket_type="NodeSocketFloat")
    g.links.new(g.nodes.new("NodeGroupInput").outputs[0], g.nodes.new("NodeGroupOutput").inputs[0])
    a.modifiers.new("GN", "NODES").node_group = g
    C.scene.frame_set(1); datarec.set_file_tracked(True)
    idb, path, *i = KINDS[kind]

    def keys():
        for f, v in ((1, 0.25), (11, 0.75)):
            put(idb(), f"{path}[{i[0]}]" if i else path, v)
            idb().keyframe_insert(path, index=i[0] if i else -1, frame=f)
        C.scene.frame_set(1)
    do("Keys", keys)
    for v in ((0, 1, 0), (0, 0, 1)):
        do("Move", lambda v=v: bpy.ops.transform.translate(value=v))
    if scope == "Global":
        runtime.global_goto(C, len(runtime._groups(runtime._visible_uids())) - 1, True)
    else:
        runtime.goto(C, runtime.history_of(A()).cursor - 1, True)
    C.scene.frame_set(6)
    v = idb().path_resolve(path)
    assert abs((v[i[0]] if i else v) - 0.5) < 1e-5, (kind, "not the curve's at 6", v)


def test_what_a_curve_gives_is_no_step():
    bad = []
    for scope in ("own", "Global"):
        for kind in KINDS:
            scene(kind, scope); was = steps()
            do("Select", lambda: bpy.ops.object.select_all(action="SELECT"))
            if steps() != was:
                bad.append((scope, kind, "select", len(set(was) - set(steps())), [v for k, v in steps().items() if k not in was]))
    print("RESULT nobody's", 2 * len(KINDS) - len(bad), "of", 2 * len(KINDS))
    assert not bad, bad


def test_what_the_person_changes_is_a_step():
    bad = []
    for kind in ("Bevel", "Geometry Nodes input"):
        scene(kind, "own")
        for path in (*BESIDE, KINDS[kind][1]):          # the last: the keyed value itself, off its curve
            was = steps(); do("Own", lambda: put(A(), path, 3 if path.endswith(("segments", "index")) else 0.9)); now = steps()
            if len(set(now) - set(was)) != 1:
                bad.append((kind, path, [v for k, v in now.items() if k not in was]))
    print("RESULT the person's", 22 - len(bad), "of", 22)
    assert not bad, bad


def test_the_persons_value_and_the_curves():
    """Off the curve by hand and back on it at the same frame: two steps. The curve takes it back at another frame: none."""
    bad = []
    for kind in ("Bevel", "Geometry Nodes input"):
        scene(kind, "own"); path = KINDS[kind][1]; n = [len(steps())]
        for v in (0.9, 0.5, 0.9):
            do("Own", lambda: put(A(), path, v)); n.append(len(steps()))
        C.scene.frame_set(8); do("Select", lambda: bpy.ops.object.select_all(action="SELECT")); n.append(len(steps()))
        if [b - a for a, b in zip(n[1:], n[2:])] != [1, 1, 0]:
            bad.append((kind, n))
    print("RESULT hand and curve", 2 - len(bad), "of 2", bad)
    assert not bad, bad


def test_a_jump_shows_what_the_curve_gives_now():
    """The person's own 0.9 at frame 6 stays theirs; one step back the curve's value is shown, at the frame shown then."""
    bad = []
    for scope in ("own", "Global"):
        for kind in ("Bevel", "Bevel in percent", "Geometry Nodes input"):
            scene(kind, scope); path = KINDS[kind][1]; get = lambda: round(A().path_resolve(path), 3); seen = []
            do("Own", lambda: put(A(), path, 0.9))

            def go(d):
                if scope == "Global":
                    runtime.global_goto(C, len(runtime._groups(runtime._visible_uids())) - (d < 0), True)
                else:
                    runtime.goto(C, runtime.history_of(A()).cursor + d, True)
                seen.append(get()); was = steps(); do("Select", lambda: bpy.ops.object.select_all(action="SELECT"))
                seen.append(get()); assert steps() == was, (scope, kind, "a step nobody made")
            go(-1); go(1); C.scene.frame_set(8); at8 = get(); go(-1); go(1)
            if at8 in (0.5, 0.9) or seen != [0.5, 0.5, 0.9, 0.9, at8, at8, 0.9, 0.9]:
                bad.append((scope, kind, seen))
    print("RESULT jumps", 6 - len(bad), "of 6", bad)
    assert not bad, bad


if __name__ == "__main__":
    H.run(test_what_a_curve_gives_is_no_step)
    H.run(test_what_the_person_changes_is_a_step)
    H.run(test_the_persons_value_and_the_curves)
    H.run(test_a_jump_shows_what_the_curve_gives_now)
    H.finish()
