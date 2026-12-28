"""#871, #892: a click on the global timeline gives what was recorded there for node groups too, from whichever place it
comes: every pair of places of a short history, then the same after saving and reopening, then two more changes."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec
from hindsight.bl.movie import action_fcurves

C, D = bpy.context, bpy.data


def ob(name):
    return D.objects[name]


def real(p):
    return os.path.normcase(os.path.realpath(bpy.path.abspath(p))).replace(os.path.normcase(os.path.realpath(tempfile.gettempdir())), "TMP")


def tree(nt):
    act = nt.animation_data and nt.animation_data.action
    return {n.name: [getattr(n, "node_tree", None) and n.node_tree.name] for n in nt.nodes if n.type in ("GROUP", "VALUE")} | {
        "number " + n.name: round(n.outputs[0].default_value, 3) for n in nt.nodes if n.type == "VALUE" and not act} | {
        "picture " + n.name: n.image and (real(n.image.filepath), n.image.size[0]) for n in nt.nodes if n.type == "TEX_IMAGE"} | {
        "file " + n.name: real(n.filepath) for n in nt.nodes if n.type == "TEX_IES"} | {
        "keys": [[round(x, 3) for k in f.keyframe_points for x in k.co] for f in action_fcurves(nt.animation_data)] if act else []}


def look():
    out = {"group " + g.name: tree(g) for g in D.node_groups}
    for o in C.scene.objects:
        out["object " + o.name] = [round(o.location.x, 3), [(m.name, m.node_group and m.node_group.name) for m in o.modifiers], [
            s.material and [s.material.name, tree(s.material.node_tree)] for s in o.material_slots]]
    return out


def steps():
    return {(u, e.seq): (e.target, repr(e.meta)) for u, h in L.runtime.reg().histories.items() for e in h.entries}


def tick():
    settle, datarec._settle_time = datarec._settle_time, lambda: 0.0
    try:
        for _ in range(3):
            C.view_layer.update()
            L.runtime._tick_once()
            datarec.tick()
    finally:
        datarec._settle_time = settle


def cube(name, x):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
    C.active_object.name = C.active_object.data.name = name


def paint(mat, name="A"):
    def go():
        m = D.materials.new(mat)
        m.use_nodes = True
        ob(name).data.materials.append(m)
    return f"Paint {mat}", go


def group(name, kind="ShaderNodeTree", fake=False):
    def go():
        g = D.node_groups.new(name, kind)
        g.nodes.new("ShaderNodeValue").outputs[0].default_value = 0.2
        g.use_fake_user = fake
    return f"Group {name}", go


def put(owner, name):
    def go():
        nt = D.materials[owner].node_tree if owner in D.materials else D.node_groups[owner]
        nt.nodes.new("ShaderNodeGroup").node_tree = D.node_groups[name]
    return f"Put {name} in {owner}", go


def key(name, v, frame):
    def go():
        s = D.node_groups[name].nodes["Value"].outputs[0]
        s.default_value = v
        s.keyframe_insert("default_value", frame=frame)
    return f"Key {name} {frame}", go


def pictures(name, folder):
    """A picture, and a node that holds a path itself."""
    def go():
        os.makedirs(folder)
        i = D.images.new("made", 4, 4)
        i.filepath_raw, i.file_format = folder + "/pic.png", "PNG"
        i.save(); D.images.remove(i)
        ns = D.node_groups[name].nodes
        ns.new("ShaderNodeTexImage").image = D.images.load(folder + "/pic.png")
        n = ns.new("ShaderNodeTexIES")
        n.mode, n.filepath = "EXTERNAL", folder + "/lamp.ies"
    return f"Pictures in {name}", go


def move(x, name="Z"):
    return f"Move {name}", lambda: setattr(ob(name).location, "x", x)


def geometry():
    g = D.node_groups.new("Geometry Nodes", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    ob("A").modifiers.new("GeometryNodes", "NODES").node_group = g


def did(label, act):
    act()
    C.view_layer.update()
    L.tick_like(label)
    tick()


def pairs(seen, what, left=()):
    """Walks to a place one by one, jumps from there to another one, for every two places. The wrong ones."""
    was, bad, at, n = steps(), [], len(seen) - 1, 0

    def go(i):
        L.goto_after(seen[i][0])
        tick()
        if steps() != was:
            bad.append(f"{what}: at {i} steps made or cut: {sorted(set(steps()) ^ set(was))}")
            was.clear(), was.update(steps())
    for a in range(len(seen)):
        for b in range(len(seen)):
            while at != a:
                at += 1 if a > at else -1
                go(at)
            go(b)
            at, n, want = b, n + 1, seen[b][1]
            now = {k: v for k, v in look().items() if k in want or k not in left or D.node_groups[k[6:]].users}
            if now != want:
                bad.append(f"{what}: {a} -> {b}: " + "; ".join(f"{k}: {want.get(k)} -> {now.get(k)}" for k in {**want, **now} if want.get(k) != now.get(k)))
    go(len(seen) - 1)
    print(f"PAIRS {what} {n - sum(' -> ' in x.split(': ')[1] for x in bad)} of {n}", flush=True)
    return bad


def play(name, *ops, left=(), saves=1):
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    cube("A", 0), cube("Z", 5)
    L.track_all()
    L.tick_like("baseline")
    seen = [(L.max_seq(), look())]
    for op in ops:
        did(*op)
        assert L.max_seq() > seen[-1][0], f"{op[0]} made no step"
        seen.append((L.max_seq(), look()))
    if os.environ.get("HS_PROBE"):
        return seen
    bad = pairs(seen, name, left)
    for i in range(saves):      # each into another folder
        path = os.path.join(tempfile.mkdtemp(), "again.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        tick()
        bad += pairs(seen, f"{name}, reopened {i}", left)
    for x in (8.0, 9.0):        # a person goes on: one step each
        n = len(steps())
        did(*move(x))
        if len(steps()) != n + 1:
            bad.append(f"{name}: move Z to {x} made {len(steps()) - n} steps")
        seen.append((L.max_seq(), look()))
    for x in bad[:6]:
        print("WRONG", x[:400], flush=True)
    assert not bad, f"{len(bad)} wrong, the first: {bad[0][:300]}"


def test_group_in_a_material():
    play("plain", paint("M"), group("G"), put("M", "G"), move(6))


def test_keyed_group_in_a_material():
    play("keyed", paint("M"), group("G"), put("M", "G"), key("G", 0.3, 1), key("G", 0.9, 20), move(6))


def test_group_in_two_materials():
    play("two", paint("M"), group("G"), put("M", "G"), paint("N", "Z"), put("N", "G"), move(6))


def test_group_in_a_group():
    play("nested", paint("M"), group("G"), group("H"), put("G", "H"), put("M", "G"), key("H", 0.3, 1), move(6))


def test_geometry_nodes_beside_an_unused_group():
    play("geometry", ("Geometry", geometry), group("U", fake=True), move(6), left={"group Geometry Nodes"})     # (unused at the start, as after walking there: no step holds it)


def test_group_with_a_picture_from_a_folder():
    """A group made again straight out of the steps has the path of its picture and of a node that holds one itself (mode first)."""
    folder = os.path.join(tempfile.mkdtemp(), "zz-testperson").replace("\\", "/")
    play("picture", paint("M"), group("G"), pictures("G", folder), put("M", "G"), move(6), saves=2)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_") and os.environ.get("HS_ONLY", "") in n:
            H.run(f)
    H.finish()
