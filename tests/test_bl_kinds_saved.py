"""Every kind of object the Add menu makes comes back with its data when the file was saved and opened with the slider
before the step that added it (Blender leaves data without a user out of a file)."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import cleanup, datarec, idmap, persistence as ps, runtime
from hindsight.core.step import ids_in
ps.READ_S = float("inf")      # every save reads every step, however slow the computer is; one test below sets it to 0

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


def drawn(ob):
    """A second layer, a second drawing, a second material slot: what a Grease Pencil object can lose."""
    l = ob.data.layers[0]
    ob.data.layers.new("Second")
    f = l.frames.new(10)
    if OLD:
        st = f.strokes.new(); st.points.add(3); pts = st.points
    else:
        f.drawing.add_strokes([3]); pts = f.drawing.strokes[0].points
    for i, p in enumerate(pts):
        setattr(p, "co" if OLD else "position", (i, 10, 1))
    ob.data.materials.append(ob.data.materials[0])     # not a new one: its colours aren't recorded (#820)
    l.opacity = 0.5


# not here: a force field's settings, lost in the same session too (#747)
KINDS = {
    "mesh": (bpy.ops.mesh.primitive_cube_add, seti("data.vertices.0.co", (3, 3, 3))),
    "curve": (bpy.ops.curve.primitive_bezier_circle_add, seti("data.bevel_depth", 0.25)),
    "surface": (bpy.ops.surface.primitive_nurbs_surface_sphere_add, seti("data.resolution_u", 7)),
    "metaball": (bpy.ops.object.metaball_add, seti("data.elements.0.radius", 1.5)),
    "text": (bpy.ops.object.text_add, seti("data.body", "Back")),
    "volume": (put("volumes"), seti("data.display.density", 0.5)),
    "gp empty": (gp("EMPTY"), drawn),
    "gp stroke": (gp("STROKE"), drawn),
    "gp monkey": (gp("MONKEY"), drawn),
    "armature": (bpy.ops.object.armature_add, seti("data.display_type", "STICK")),
    "posed armature": (bpy.ops.object.armature_add, lambda ob: setattr(ob.pose.bones[0], "location", (1, 2, 3))),
    "lattice": (lambda: add(type="LATTICE"), seti("data.points_u", 3)),
    "empty": (lambda: add(type="EMPTY"), seti("empty_display_size", 2.0)),
    "image empty": (lambda: bpy.ops.object.empty_add(type="IMAGE"), seti("empty_image_depth", "BACK")),
    "light": (lambda: bpy.ops.object.light_add(type="SPOT"), seti("data.energy", 500.0)),
    "probe sphere": (lambda: bpy.ops.object.lightprobe_add(type="SPHERE"), seti("data.influence_distance", 4.0)),
    "probe plane": (lambda: bpy.ops.object.lightprobe_add(type="PLANE"), seti("data.influence_distance", 4.0)),
    "probe volume": (lambda: bpy.ops.object.lightprobe_add(type="VOLUME"), seti("data.influence_distance", 4.0)),
    "camera": (bpy.ops.object.camera_add, seti("data.lens", 70.0)),
    "speaker": (bpy.ops.object.speaker_add, seti("data.volume", 0.5)),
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
        s["pose"] = [O.rna_dump(b, 0) for b in ob.pose.bones] if ob.pose else None
        d = ob.data
        if d is not None and ob.type != "MESH":
            s["data"] = O.rna_dump(d, 1)
            if ob.type in ("GPENCIL", "GREASEPENCIL"):
                s["mats"] = [m and (m.name, O.rna_dump(m.grease_pencil, 0)) for m in d.materials]
            for l in getattr(d, "layers", ()) if ob.type in ("GPENCIL", "GREASEPENCIL") else ():
                for f in l.frames:
                    strokes = f.strokes if OLD else f.drawing.strokes
                    s["f", O._norm(getattr(l, "info", l.name if not OLD else "")), f.frame_number] = [
                        [tuple(round(x, 5) for x in (p.co if OLD else p.position)) for p in st.points] for st in strokes]
        out[ob.name] = s
    return out


KEPT = getattr(ps, "KEPT_PROP", "hindsight_kept")       # (an older build has none)
FOLDER = tempfile.mkdtemp(prefix="hs_kinds_")
length = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())


def go(n):
    runtime.goto(C, n); tick(); tick()


def save_open(name="kinds", **kw):
    path = os.path.join(FOLDER, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, **kw)
    assert KEPT not in (D.texts.get(ps.TEXT_NAME) or ()), "the save left its users in the session"
    bpy.ops.wm.open_mainfile(filepath=path)
    assert KEPT not in (D.texts.get(ps.TEXT_NAME) or ()), "opening left the users of the save"
    tick(); tick()


def begin(kind):
    """(the last step before the object, the last step, how it looks there)"""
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
    low = length()
    make(); tick(); L.tick_like("Add"); tick()
    change(C.object); C.object.update_tag(); tick(); L.tick_like("Change"); tick()
    assert length() > low and look(), "no step"
    return low, length(), look()


def back(kind, at):
    """None, or what is wrong with the object at the last step after saving and opening at these places."""
    low, top, was = begin(kind)
    for i, place in enumerate(at):
        go({"start": 0, "before": low, "middle": top - 1}[place])
        if place != "middle" and look():
            return "still there before its step"
        save_open(f"kinds{i}")
        if length() != top:
            return f"steps {top} -> {length()}"
    go(top)
    got = look()
    return None if got == was else "GONE" if not got else "differs: " + "; ".join(str(x)[-90:] for x in O.diff(was, got)[:2])


def all_kinds(at):
    wrong = {}
    for kind in KINDS:
        if kind == "volume" and "middle" in at:
            continue        # #816: opening it makes a step, on some versions
        try:
            w = back(kind, at)
        except Exception as e:
            w = f"raised {type(e).__name__}: {e}"[:170]
        if w:
            wrong[kind] = w
            print("RESULT", bpy.app.version_string[:4], kind, "|", *at, "|", w, flush=True)
    assert not wrong, f"{len(wrong)} of {len(KINDS)} wrong"


def test_saved_before_the_step():
    all_kinds(["before"])


def test_saved_at_the_start_twice():
    all_kinds(["start", "before"])


def test_saved_in_the_middle():
    all_kinds(["middle"])


def test_saved_after_deleting():
    wrong = {}
    for kind in sorted(KINDS.keys() - {"posed armature"}):      # #830: its pose is lost, saved or not
        _low, top, was = begin(kind)
        D.objects.remove(C.object); tick(); L.tick_like("Delete"); tick()
        assert length() == top + 1 and not look(), (kind, length(), top)
        save_open("deleted")
        go(top)
        if look() != was:
            wrong[kind] = "GONE" if not look() else str(O.diff(was, look())[:2])[-170:]
        for n in (top + 1, top, top + 1, top):
            go(n)
            if length() != top + 1 or look() != (was if n == top else {}):
                wrong.setdefault(kind, f"at {n}: steps {top + 1} -> {length()}, {str(O.diff(was, look())[:2])[-170:]}")
        if kind in wrong:
            print("RESULT", bpy.app.version_string[:4], kind, "| deleted |", wrong[kind], flush=True)
    assert not wrong, f"{len(wrong)} of {len(KINDS)} wrong"


def bones():
    return [a.name for a in D.armatures]


def test_a_copy_leaves_the_session_as_it_was():
    low, top, was = begin("armature")
    go(low)
    users = [a.users for a in D.armatures]
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(FOLDER, "copy.blend"), copy=True)
    assert [a.users for a in D.armatures] == users == [0], [a.users for a in D.armatures]
    go(top)
    assert look() == was


def test_a_copy_with_the_same_id_is_not_kept_instead():
    low, top, was = begin("armature")
    go(low)
    twin = D.armatures[0].copy()        # as a save that failed leaves one: the last save's
    twin.name, twin.display_type = "Zz", "WIRE"
    save_open("twin")
    assert bones() == ["Armature"], bones()
    go(top)
    assert look() == was


def test_an_object_without_its_details_makes_no_step():
    from hindsight.bl.adapters import scene
    low, top, _was = begin("armature")
    go(low)
    here, real = {scene.idmap.uid_of(o) for o in D.objects}, scene._recreate_object
    scene._recreate_object = lambda sc, u, body, snap: real(sc, u, body if u in here else None, snap)
    try:
        for n in (top, low, top):
            go(n)
            assert length() == top, f"the slider made a step: {length()} for {top}"
    finally:
        scene._recreate_object = real


def test_two_at_once_and_a_second_scene():
    for second in (False, True):
        low, _top, _was = begin("armature")
        if second:
            C.window.scene = D.scenes.new("Two"); runtime.set_global(C, True); tick(); L.tick_like("Scene"); tick()
        else:
            go(low)
        low = length()
        for kind in ("armature", "hair curves", "mesh"):
            KINDS[kind][0](); tick(); L.tick_like(kind); tick()
        top, was = length(), look()
        go(low)
        assert not (second and look()), sorted(look())
        meshes = [m.name for m in D.meshes if m.users]
        save_open("two")
        assert [m.name for m in D.meshes] == meshes, "a mesh the history holds whole is in the file too"
        go(top)
        assert len(was) == 3 and look() == was, (second, sorted(was), sorted(look()))


def test_what_no_step_needs_leaves_the_file():
    for how in ("cut", "cleared"):
        low, top, was = begin("armature")
        go(low)
        save_open(how)
        assert len(bones()) == 1, bones()
        if how == "cut":            # a new step of the scene here: its steps after this place go
            bpy.ops.mesh.primitive_cube_add(); tick(); L.tick_like("Cube"); tick()
        else:
            cleanup.remove()
        save_open(how + "2")
        assert not bones(), (how, bones())


def held():
    """What a save made now would keep."""
    text = D.texts.get(ps.TEXT_NAME) or D.texts.new(ps.TEXT_NAME)
    ps._hold_unused(text)
    names = {d.name for d in (text.get(KEPT) or {}).values()}
    text.pop(KEPT, None)
    return names


def test_no_time_to_read_the_steps_keeps_everything():
    low, top, was = begin("armature")
    go(low)
    idmap.uid_of(D.armatures.new("Spare"), create=True)     # no step names it
    was_s, ps.READ_S = ps.READ_S, 0
    try:
        for _ in range(3):
            assert held() == {"Armature", "Spare"}, held()
        save_open("no time")
        assert len(D.armatures) == 2, D.armatures.keys()
    finally:
        ps.READ_S = was_s
    for _ in range(50):         # each save reads on
        names = held()
    assert names == {"Armature"}, names
    save_open("time")
    assert D.armatures.keys() == ["Armature"], D.armatures.keys()
    go(top)
    assert look() == was


def points_at(both):
    """A curve only a custom property uses, set alone or in one step with a change of the mesh: (before, after)"""
    begin("empty")
    bpy.ops.mesh.primitive_cube_add(); tick(); L.tick_like("Cube"); tick()
    ob, low = C.object, length()
    if both:
        ob.data.vertices[0].co.x += 1; ob.data.update()
    ob["points at"] = D.curves.new("Held", "CURVE")
    ob.update_tag(); tick(); L.tick_like("Points at"); tick()
    return low, length()


def test_data_only_a_property_uses():
    for both in (False, True):
        low, top = points_at(both)
        for packed in (False, True):
            if packed:
                runtime.packer.drain(30)
            go(low)
            save_open("property")
            go(top)
            got = [o.get("points at") for o in C.scene.objects if o.name == "Cube"]
            assert got and got[0] and got[0].name == "Held", (both, packed, got)


def test_kept_as_long_as_one_step_names_it():
    was_s, ps.READ_S = ps.READ_S, float("inf")      # every step is read, however slow the computer is
    try:
        kept_as_long_as_one_step_names_it()
    finally:
        ps.READ_S = was_s


def kept_as_long_as_one_step_names_it():
    for last_first in (False, True):
        low, top = points_at(False)
        ob, d = D.objects["Cube"], D.curves["Held"]
        del ob["points at"]; ob.update_tag(); tick(); L.tick_like("Gone"); tick()       # a second step that names it
        idmap.uid_of(D.armatures.new("Spare"), create=True)     # so every step is read
        naming = [(h, e) for h in runtime.reg().all() for e in h.entries if idmap.uid_of(d) in ids_in(e)]
        assert len(naming) == 2 and not d.users, (len(naming), d.users)
        for h, e in naming[::-1 if last_first else 1]:
            assert held() == {"Held"}, held()
            h.entries.remove(e)
        del e, naming
        assert held() == set(), held()


def test_data_that_is_gone_is_said_in_the_sidebar():
    low, top, _was = begin("armature")
    go(low)
    D.orphans_purge()
    runtime._TOLD[0] = ""
    for n in (top, low, top):
        go(n)
        assert length() == top, f"the slider made a step: {length()} for {top}"
        assert not look(), look()
    said = [t for _sev, t in runtime.load_notes if "its data is gone" in t]
    assert said == ["Armature can't be brought back: its data is gone"], said
    assert "Could not show" not in runtime._TOLD[0], runtime._TOLD[0]       # one message, the one with its name


if __name__ == "__main__":
    for t in (test_saved_before_the_step, test_saved_at_the_start_twice, test_saved_in_the_middle,
              test_saved_after_deleting, test_a_copy_leaves_the_session_as_it_was, test_two_at_once_and_a_second_scene,
              test_a_copy_with_the_same_id_is_not_kept_instead, test_an_object_without_its_details_makes_no_step, test_what_no_step_needs_leaves_the_file,
              test_data_that_is_gone_is_said_in_the_sidebar, test_no_time_to_read_the_steps_keeps_everything,
              test_data_only_a_property_uses, test_kept_as_long_as_one_step_names_it):
        H.run(t)
    H.finish()
