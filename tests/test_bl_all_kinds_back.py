"""#809: every kind of object the Add menu makes comes back with its data when the Global slider goes before the step
that added it and forward again, and no step is cut; Grease Pencil also saved and opened in between (the other kinds:
test_bl_kinds_saved)."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import bar
from hindsight.core import globaltl
from hindsight.bl import datarec, idmap, runtime
from hindsight.bl.adapters import loose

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
    "lattice": (lambda: add(type="LATTICE"), seti("data.points_u", 3)),
    "empty": (lambda: add(type="EMPTY"), seti("empty_display_size", 2.0)),
    "image empty": (lambda: bpy.ops.object.empty_add(type="IMAGE"), seti("empty_image_depth", "BACK")),
    "light": (lambda: bpy.ops.object.light_add(type="SPOT"), seti("data.energy", 500.0)),
    "probe sphere": (lambda: bpy.ops.object.lightprobe_add(type="SPHERE"), seti("data.influence_distance", 4.0)),
    "probe plane": (lambda: bpy.ops.object.lightprobe_add(type="PLANE"), seti("data.influence_distance", 4.0)),
    "probe volume": (lambda: bpy.ops.object.lightprobe_add(type="VOLUME"), seti("data.influence_distance", 4.0)),
    "camera": (bpy.ops.object.camera_add, seti("data.lens", 70.0)),
    "speaker": (bpy.ops.object.speaker_add, seti("data.volume", 0.5)),
    "force field": (lambda: bpy.ops.object.effector_add(type="WIND"), seti("empty_display_size", 2.0)),   # its settings: #747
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
            if ob.type in ("GPENCIL", "GREASEPENCIL"):
                s["mats"] = [m and (m.name, O.rna_dump(m.grease_pencil, 0)) for m in d.materials]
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
        for opened in (False, True) if kind.startswith("gp") else (False,):
            try:
                w = back(kind, opened)
            except Exception as e:
                w = f"raised {type(e).__name__}: {e}"[:170]
            if w:
                wrong[kind, opened] = w
                print("RESULT", bpy.app.version_string[:4], kind, "| opened" if opened else "| session", "|", w, flush=True)
    assert not wrong, f"{len(wrong)} of {len(KINDS)} wrong"


def settle():
    """What the timer does once a jump's own updates have settled."""
    datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()


def steps():
    hs = runtime.reg().histories
    return [(g[0][0], hs[g[0][1]].entries[g[0][2]].meta["label"]) for g in runtime._groups(runtime._visible_uids())]


def start(make=None):
    H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick()
    if make:
        make(); tick(); L.tick_like("Add"); tick()


def step(label, run=None):
    if run:
        run()
    for ob in C.scene.objects:
        ob.update_tag()
    tick(); L.tick_like(label); tick()


def way(c, pos):
    here = runtime.scrub_info(c)["pos"]
    return [*range(here, pos, 1 if pos > here else -1), pos]


def there_and_back(c, pos):
    p = way(c, pos)
    bar(p + p[::-1] + p)


def test_no_step_cut_with_grease_pencil():
    """By hand in 5.3.1: monkey added and moved, armature added and moved, text added; to 0 and to the end, as clicks and
    as drags of the timeline bar (press, every place, release)."""
    bad = []
    for name, move in (("goto", runtime.goto), ("global_goto", runtime.global_goto), ("drag", lambda c, n: bar(way(c, n))),
                       ("there and back", there_and_back), ("operator", lambda c, n: bpy.ops.hindsight.goto(position=n))):
        start(gp("MONKEY")); step("Move", lambda: seti("location", (2, 0, 0))(C.object))
        step("Add", bpy.ops.object.armature_add); step("Move", lambda: seti("location", (4, 0, 0))(C.object))
        step("Add", bpy.ops.object.text_add)
        was, seen = steps(), look()
        assert [l for _s, l in was] == ["Add", "Move", "Add", "Move", "Add"], was
        for pos in (0, 5):
            move(C, pos); tick(); settle()
            assert runtime.scrub_info(C)["pos"] == pos, (name, pos, runtime.scrub_info(C)["pos"])
            if steps() != was or look() != (seen if pos else {}):
                bad.append((name, pos, [l for _s, l in steps()], O.diff(seen if pos else {}, look())[:3]))
                break
    assert not bad, bad


def pencil():
    """The pencil object as seen now, with its materials."""
    out = look()
    for ob in C.scene.objects:
        out["mats", ob.name] = [m and (m.name, O.rna_dump(m.grease_pencil, 0)) for m in ob.data.materials]
    return out


def draw(ob, frame):
    l = ob.data.layers[0]
    f = l.frames.new(frame)
    if OLD:
        st = f.strokes.new(); st.points.add(3); pts = st.points
    else:
        f.drawing.add_strokes([3]); pts = f.drawing.strokes[0].points
    for i, p in enumerate(pts):
        setattr(p, "co" if OLD else "position", (i, frame, 1))


def count(ob, own):
    h = runtime.history_of(ob)
    return len(steps()) if not own else len(h.entries) if h else 0


def test_grease_pencil_at_every_place():
    for own in (False, True):
        start(gp("STROKE"))
        ob = C.object
        seen = [{("mats"): None}, pencil()] if not own else [pencil()]
        runtime.set_global(C, not own)
        for label, run in (("Layer", lambda: ob.data.layers.new("Second")), ("Draw", lambda: draw(ob, 10)),
                           ("Opacity", lambda: setattr(ob.data.layers[0], "opacity", 0.5))):
            before = count(ob, own)
            step(label, run); seen.append(pencil())
            now = count(ob, own)
            assert now - before == 1, (own, label, before, now)
        n = len(seen) - 1
        for pos in [*range(n, -1, -1), *range(1, n + 1), 0, n, 2, n]:
            runtime.goto(C, pos); tick(); settle()
            want = {} if pos == 0 and not own else seen[pos]
            assert pencil() == want, (own, pos, [str(x)[:200] for x in O.diff(want, pencil())[:3]])


def test_own_history_every_kind():
    wrong = {}
    for kind, (make, change) in KINDS.items():
        if kind == "force field":
            continue            # #747: a change of its settings makes no step
        start(make)
        ob, a = C.object, look()
        runtime.set_global(C, False)
        n = runtime.history_of(ob); n = len(n.entries) if n else 0
        step("Change", lambda: change(ob)); b = look()
        for pos, want in ((n, a), (n + 1, b), (0, a if not n else None), (n + 1, b)):
            runtime.goto(C, pos); tick(); settle()
            if want is not None and look() != want:
                wrong[kind] = f"at {pos}: " + "; ".join(str(x)[-120:] for x in O.diff(want, look())[:2])
                print("RESULT", bpy.app.version_string[:4], "own", kind, "|", wrong[kind], flush=True)
                break
    assert not wrong, list(wrong)


def test_no_kind_of_object_data_is_missing_from_the_lists():
    """The next kind Blender adds: red here, not a cut history."""
    of = {p.fixed_type.identifier: p.identifier for p in bpy.types.BlendData.bl_rna.properties if p.type == "COLLECTION"}
    for kind, (make, _change) in KINDS.items():
        start(make)
        d = C.object.data
        coll = next((of[t.identifier] for t in (d.bl_rna, d.bl_rna.base, d.bl_rna.base and d.bl_rna.base.base)
                     if t is not None and t.identifier in of), None) if d is not None else None
        if coll in (None, "images", "grease_pencils", "grease_pencils_v3"):       # an image is file data; pencils: loose.flush_loose_removals
            assert d is None or coll in idmap.COLLECTIONS, (kind, coll)
            continue
        assert coll in idmap.COLLECTIONS and coll in loose._DATA_COLLS, (kind, coll)
    assert len(set(loose._SNAP_COLLS)) == len(loose._SNAP_COLLS), "a kind listed twice is in the inventory twice"


if __name__ == "__main__":
    for t in (test_no_step_cut_with_grease_pencil, test_grease_pencil_at_every_place, test_own_history_every_kind,
              test_no_kind_of_object_data_is_missing_from_the_lists, test_every_kind_comes_back):
        H.run(t)
    H.finish()
