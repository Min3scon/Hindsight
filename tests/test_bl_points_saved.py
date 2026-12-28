"""What a step points at (node groups, pictures, collections, materials, ...) is back with its content when the file was
saved and opened twice with the slider before that step (#838): in the object's own history and in the Global one."""
import glob, os, sys, tempfile, wave; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import hindsight
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import datarec, persistence as ps, runtime

C, D = bpy.context, bpy.data
FOLDER = tempfile.mkdtemp(prefix="hs_points_")
WAV = os.path.join(FOLDER, "beep.wav")
with wave.open(WAV, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(bytes(1600))
cube = bpy.ops.mesh.primitive_cube_add
empty = lambda: bpy.ops.object.empty_add()


def group(tree, node):
    g = D.node_groups.new("Kept", tree)
    g.nodes.new(node).location = (7, 8)
    return g


def image():
    i = D.images.new("Kept", 4, 4)
    i.generated_color = (1, 0, 0, 1)
    return i


def material(name="Kept", **nodes):
    m = D.materials.new(name)
    m.use_nodes = True
    m.roughness = 0.125
    for kind, (attr, d) in nodes.items():
        setattr(m.node_tree.nodes.new(kind), attr, d)
    return m


def collection():
    c = D.collections.new("Kept")
    c.objects.link(D.objects.new("Inside", D.lights.new("Inside", "POINT")))
    return c


def other(data):
    ob = D.objects.new("Kept", data)
    C.scene.collection.objects.link(ob)
    return ob


def modifier(kind, attr, make):
    def point(ob):
        setattr(ob.modifiers.new("M", kind), attr, make())
    return point, lambda ob: [getattr(ob.modifiers["M"], attr)]


def attr(name, make):
    return lambda ob: setattr(ob, name, make()), lambda ob: [getattr(ob, name)]


def data(name, make):
    return lambda ob: setattr(ob.data, name, make()), lambda ob: [getattr(ob.data, name)]


def slots(make):
    return lambda ob: [ob.data.materials.append(m) for m in make()], lambda ob: [s.material for s in ob.material_slots]


def in_material(kind, attr, make):
    def get(ob):
        m = ob.material_slots[0].material
        return [m, m and next(getattr(n, attr) for n in m.node_tree.nodes if n.bl_idname == kind)]
    return slots(lambda: [material(**{kind: (attr, make())})])[0], get


def prop(coll, *new):
    return lambda ob: ob.__setitem__("points at", getattr(D, coll).new("Kept", *new)), lambda ob: [ob.get("points at")]


def particles(ob):
    ob.modifiers.new("P", "PARTICLE_SYSTEM")
    s = ob.particle_systems[0].settings
    s.name, s.count = "Kept", 33


def keys(ob):
    ob.location.x = 3
    ob.keyframe_insert("location", frame=1)


def font():
    return D.fonts.load(sorted(glob.glob(os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles", "fonts", "*.woff2")))[0])


def compositor(sc):
    g = group("CompositorNodeTree", "CompositorNodeBlur")
    if hasattr(sc, "compositing_node_group"):
        sc.compositing_node_group = g
    else:
        sc.use_nodes = True
        sc.node_tree.nodes.new("CompositorNodeGroup").node_tree = g


def composited(sc):
    if hasattr(sc, "compositing_node_group"):
        return [sc.compositing_node_group]
    return [n.node_tree for n in sc.node_tree.nodes if n.type == "GROUP"] if sc.node_tree else []


# what makes the owner, what points it at the data, what it points at
KINDS = {
    "geometry nodes": (cube, *modifier("NODES", "node_group", lambda: group("GeometryNodeTree", "GeometryNodeMeshCube"))),
    "shader group": (cube, *in_material("ShaderNodeGroup", "node_tree", lambda: group("ShaderNodeTree", "ShaderNodeEmission"))),
    "image empty": (empty, lambda ob: (setattr(ob, "empty_display_type", "IMAGE"), setattr(ob, "data", image())), lambda ob: [ob.data]),
    "image in a material": (cube, *in_material("ShaderNodeTexImage", "image", image)),
    "texture": (cube, *modifier("DISPLACE", "texture", lambda: D.textures.new("Kept", "CLOUDS"))),
    "collection instance": (empty, lambda ob: (setattr(ob, "instance_type", "COLLECTION"), setattr(ob, "instance_collection", collection())),
                            lambda ob: [ob.instance_collection, *(ob.instance_collection.objects if ob.instance_collection else ())]),
    "two materials": (cube, *slots(lambda: [material("One"), material("Two")])),
    "bevel object": (bpy.ops.curve.primitive_bezier_circle_add, *data("bevel_object", lambda: other(D.curves.new("Kept", "CURVE")))),
    "armature action": (bpy.ops.object.armature_add, keys, lambda ob: [ob.animation_data and ob.animation_data.action]),
    "lattice": (cube, *modifier("LATTICE", "object", lambda: other(D.lattices.new("Kept")))),
    "script in a material": (cube, *in_material("ShaderNodeScript", "script", lambda: D.texts.new("Kept"))),
    "sound": (bpy.ops.object.speaker_add, *data("sound", lambda: D.sounds.load(WAV))),
    "font": (bpy.ops.object.text_add, *data("font", font)),
    "particle settings": (cube, particles, lambda ob: [p.settings for p in ob.particle_systems]),
    **{"property: " + c: (cube, *prop(c, *new)) for c, *new in (
        ("brushes",), ("texts",), ("images", 4, 4), ("materials",), ("node_groups", "GeometryNodeTree"), ("collections",), ("worlds",),
        ("textures", "CLOUDS"), ("actions",), ("particles",), ("palettes",), ("linestyles",), ("masks",), ("curves", "CURVE"),
        ("lights", "POINT"), ("cameras",), ("armatures",), ("lattices",), ("meshes",), ("volumes",))},
}
SCENE = {"compositor group": (compositor, composited),
         "world": (lambda sc: setattr(sc, "world", D.worlds.new("Kept")), lambda sc: [sc.world])}


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def content(d):
    return d and (type(d).__name__, d.name, d.get("mark"), O.rna_dump(d, 1),
                  sorted((n.bl_idname, n.name, *n.location) for n in getattr(getattr(d, "node_tree", d), "nodes", None) or ()))


def save_open(name="points"):
    path = os.path.join(FOLDER, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, relative_remap=False)
    assert "hindsight_kept" not in D.texts[ps.TEXT_NAME]
    bpy.ops.wm.open_mainfile(filepath=path)
    assert "hindsight_kept" not in D.texts[ps.TEXT_NAME]
    tick(); tick()


def begin(kind, whole):
    """The step that points at the data: (place before it, its place, how long the history is, what is there)"""
    H.fresh()
    cube(); C.object.name = "Before"
    L.track_all(); datarec.set_file_tracked(True)
    runtime.set_global(C, whole)
    tick(); L.tick_like("Start"); tick()
    if kind in SCENE:
        point, get = SCENE[kind]
        see = lambda: get(C.scene)
        low = length(whole)
        point(C.scene); found = see()
    else:
        owner, point, get = KINDS[kind]
        see = lambda: get(D.objects["Owner"]) if "Owner" in D.objects else []
        if whole:
            low = length(whole)
        owner(); C.object.name = "Owner"
        if not whole:
            L.track_all()
            tick(); L.tick_like("Owner"); tick()
            low = length(whole)
        point(C.object); C.object.update_tag(); found = see()
    for d in found if MARK else ():
        d["mark"] = 7
    tick(); L.tick_like("Point"); tick()
    assert length(whole) > low, "no step"
    return low, length(whole), lambda: [content(d) for d in see()]


def length(whole):
    return (globaltl.global_length(runtime.reg(), runtime._visible_uids()) if whole
            else len(getattr(runtime.history_of(D.objects["Owner"]), "entries", ())))


def go(n):
    runtime.goto(C, n); tick(); tick()


def back(kind, whole, times=2):
    low, top, look = begin(kind, whole)
    was = look()
    assert was and all(was), was
    go(low)
    go(top)
    session = look()            # what the same session gives back: not the save's doing
    go(low)
    for i in range(times):
        save_open(f"points{i}")
        if length(whole) != top:
            return f"steps {top} -> {length(whole)} after save {i + 1}"
    go(top)
    try:
        got = look()
    except Exception as e:
        got = [f"{type(e).__name__}: {e}"]
    if got == session:
        return None if got == was else "(as in the same session) " + str(O.diff(was, got)[:1])[-150:]
    return "GONE" if not got or not all(got) else "differs: " + str(O.diff(session, got)[:2])[-200:]


# not back, on a1eb9452 too: whole -> kinds (meshes and volumes: #817 keeps them out of the save)
OPEN = {True: {"geometry nodes", "shader group", "collection instance", "bevel object", "lattice", "armature action", "sound",
               "property: actions", "property: brushes", "property: collections", "property: node_groups", "compositor group", "particle settings", "property: particles",
               "property: meshes", "property: volumes"},
        False: {"armature action", "particle settings", "property: particles", "property: brushes", "property: meshes", "property: volumes"}}


def all_kinds(whole):
    wrong = []
    kinds = [k for k in (*KINDS, *(SCENE if whole else ())) if not ONLY or k in ONLY]
    for kind in kinds:
        try:
            w = back(kind, whole)
        except Exception as e:
            w = f"raised {type(e).__name__}: {e}"[:200]
        if w:
            wrong.append(kind)
            print("RESULT", bpy.app.version_string[:4], "Global" if whole else "own", "|", kind, "|", w, flush=True)
    print("RESULT", bpy.app.version_string[:4], "Global" if whole else "own", f"{len(kinds) - len(wrong)} of {len(kinds)} back", flush=True)
    new = sorted(set(wrong) - OPEN[whole])
    assert not new, new


MARK = True
ONLY = [a for a in os.environ.get("HS_KINDS", "").split(",") if a]


def test_global():
    all_kinds(True)


def test_own():
    all_kinds(False)


def test_what_was_purged_or_no_step_names_leaves():
    for how in ("purged", "kept", "cut"):
        low, _top, _look = begin("two materials", True)
        go(low)
        save_open(how); save_open(how)      # the second one is where Blender left them out
        assert {"One", "Two"} <= set(D.materials.keys()), how
        if how == "purged":
            D.orphans_purge()
        elif how == "kept":         # a new step here: the steps after this place stay, and what they name
            cube(); tick(); L.tick_like("Cube"); tick()
            save_open(how + "2")
            assert {"One", "Two"} <= set(D.materials.keys()), how
            continue
        else:                       # an older version cut them
            assert sum(map(H.old_cut, list(runtime.reg().all())))
        save_open(how + "2")
        assert not {"One", "Two"} & set(D.materials.keys()), how
        sizes = []
        for i in range(20):
            save_open(how + "3")
            sizes.append(os.path.getsize(D.filepath))
        assert max(sizes) - min(sizes) < 4096, (how, sizes)


def test_a_group_whose_object_the_slider_takes_away():
    """The group has no object then and joins the scene's own list: no step, or "add cube" and all after it go."""
    H.fresh()
    datarec.set_file_tracked(True); runtime.set_global(C, True); tick()
    low = length(True)
    for label, do in (("Add", cube), ("Modifier", lambda: bpy.ops.object.modifier_add(type="NODES")),
                      ("New", bpy.ops.node.new_geometry_node_group_assign), ("Move", lambda: bpy.ops.transform.translate(value=(3, 0, 0)))):
        do(); tick(); L.tick_like(label); tick()
    top = length(True)
    for p in (low, top, low, low + 1, low + 2, low + 3, top):
        go(p)
        assert length(True) == top, (p, top, length(True))
        assert len(D.objects) == (p > low), p
    ob = D.objects[0]
    assert ob.modifiers[0].node_group and round(ob.location.x) == 3


if __name__ == "__main__":
    print("RESULT product", hindsight.__file__, flush=True)
    for t in (test_a_group_whose_object_the_slider_takes_away, test_global, test_own, test_what_was_purged_or_no_step_names_leaves):
        H.run(t)
    H.finish()
