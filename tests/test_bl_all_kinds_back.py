"""#809: every kind of object the Add menu makes comes back with its data when the Global slider goes before the step
that added it and forward again, in the same session and after saving and opening the file at the slider's start."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime

C, D = bpy.context, bpy.data
OLD = bpy.app.version < (4, 3)
add = bpy.ops.object.add


def gp(kind):
    return lambda: (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type=kind)


def put(coll, *new):
    """A kind whose own operator needs a file or a surface: made as an add-on makes it."""
    def run():
        ob = D.objects.new("Put", getattr(D, coll).new("Put", *new))
        C.scene.collection.objects.link(ob)
        C.view_layer.objects.active = ob
    return run


def instance():
    c = D.collections.get("Kept") or D.collections.new("Kept")
    bpy.ops.object.collection_instance_add(collection=c.name)


def seti(path, v):
    def run(ob):
        *head, last = path.split(".")
        for h in head:
            ob = ob[int(h)] if h.isdigit() else getattr(ob, h)
        setattr(ob, last, v)
    return run


KINDS = {
    "mesh": (bpy.ops.mesh.primitive_cube_add, seti("data.vertices.0.co", (3, 3, 3))),
    "curve": (bpy.ops.curve.primitive_bezier_circle_add, seti("data.bevel_depth", 0.25)),
    "surface": (bpy.ops.surface.primitive_nurbs_surface_sphere_add, seti("data.resolution_u", 7)),
    "metaball": (bpy.ops.object.metaball_add, seti("data.elements.0.radius", 1.5)),
    "text": (bpy.ops.object.text_add, seti("data.body", "Back")),
    "volume": (put("volumes"), seti("data.display.density", 0.5)),
    "gp empty": (gp("EMPTY"), seti("data.layers.0.opacity", 0.5)),
    "gp stroke": (gp("STROKE"), seti("data.layers.0.opacity", 0.5)),
    "gp monkey": (gp("MONKEY"), seti("data.layers.0.opacity", 0.5)),
    "armature": (bpy.ops.object.armature_add, seti("data.display_type", "STICK")),
    "lattice": (lambda: add(type="LATTICE"), seti("data.points_u", 3)),
    "empty": (lambda: add(type="EMPTY"), seti("empty_display_size", 2.0)),
    "image empty": (lambda: bpy.ops.object.empty_add(type="IMAGE"), seti("empty_image_depth", "BACK")),
    "light": (lambda: bpy.ops.object.light_add(type="SPOT"), seti("data.energy", 500.0)),
    "probe sphere": (lambda: bpy.ops.object.lightprobe_add(type="SPHERE"), seti("data.influence_distance", 4.0)),
    "probe plane": (lambda: bpy.ops.object.lightprobe_add(type="PLANE"), seti("data.influence_distance", 4.0)),
    "probe volume": (lambda: bpy.ops.object.lightprobe_add(type="VOLUME"), seti("data.influence_distance", 4.0)),
    "camera": (bpy.ops.object.camera_add, seti("data.lens", 70.0)),
    "speaker": (bpy.ops.object.speaker_add, seti("data.volume", 0.5)),
    "force field": (lambda: bpy.ops.object.effector_add(type="WIND"), seti("field.strength", 7.0)),
    "instance": (instance, seti("empty_display_size", 2.0)),
    "hair curves": (put("hair_curves"), seti("data.surface_uv_map", "Map")),
    "point cloud": (bpy.ops.object.pointcloud_random_add if hasattr(bpy.types, "OBJECT_OT_pointcloud_random_add")
                    else put("pointclouds"), lambda ob: ob.data.attributes.new("mine", "FLOAT", "POINT")),
}


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def look():
    """The added object: its settings, its data's, and the strokes, points or bones in it."""
    out = {}
    for ob in C.scene.objects:
        if ob.name == "Before":
            continue
        s = O.object_state(ob)
        s["field"] = O.rna_dump(ob.field, 0) if ob.field else None
        d = ob.data
        if d is not None and ob.type != "MESH":
            s["data"] = O.rna_dump(d, 1)
            for l in getattr(d, "layers", ()) if ob.type in ("GPENCIL", "GREASEPENCIL") else ():
                for f in l.frames:
                    strokes = f.strokes if OLD else f.drawing.strokes
                    s["f", O._norm(getattr(l, "info", l.name if not OLD else "")), f.frame_number] = [
                        [tuple(round(x, 5) for x in (p.co if OLD else p.position)) for p in st.points] for st in strokes]
        out[ob.name] = s
    return out


def back(kind, opened):
    """None, or what is wrong with the object when the slider is at the last step again."""
    make, change = KINDS[kind]
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    C.object.name = "Before"
    if kind == "instance":
        D.collections.new("Kept").use_fake_user = True
    L.track_all()
    datarec.set_file_tracked(True)
    runtime.set_global(C, True)
    tick(); L.tick_like("Start"); tick()
    length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
    low = length()
    make(); tick(); L.tick_like("Add"); tick()
    change(C.object); C.object.update_tag(); tick(); L.tick_like("Change"); tick()
    top, was = length(), look()
    if top == low or not was:
        return f"no step: {low} {top}"
    runtime.goto(C, low); tick(); tick()
    if look():
        return "still there before its step"
    if opened:
        path = os.path.join(tempfile.mkdtemp(prefix="hs_kinds_"), "kinds.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        tick(); tick()
    if length() != top:
        return f"steps {top} -> {length()}"
    runtime.goto(C, top); tick(); tick()
    got = look()
    return None if got == was else "GONE" if not got else "differs: " + "; ".join(str(x)[-90:] for x in O.diff(was, got)[:2])


def test_every_kind_comes_back():
    wrong = {}
    for kind in KINDS:
        for opened in (False, True):
            try:
                w = back(kind, opened)
            except Exception as e:
                w = f"raised {type(e).__name__}: {e}"[:170]
            if w:
                wrong[kind, opened] = w
                print("RESULT", bpy.app.version_string[:4], kind, "| opened" if opened else "| session", "|", w, flush=True)
    assert not wrong, f"{len(wrong)} of {2 * len(KINDS)} wrong"


if __name__ == "__main__":
    H.run(test_every_kind_comes_back)
    H.finish()
