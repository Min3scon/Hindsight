"""Render time lapse leaves the user's scene exactly as it was, however the render ends.

Hindsight's camera and lights are in the scene only while the render runs and are used instead of the
user's. The scene here has the user's own camera, a second camera bound to a timeline marker, lights (one
switched off, one in an instanced collection), a world, a frame range, markers and render settings; all of
it is written out before and after a render that finishes, fails or is cancelled, after a file saved in
the middle of one (a crash) is opened, and after undo. The last tests look at the rendered frames: the
whole model, with a margin, in each.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import camrig, movie, rigmark, runtime

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hs_movie_")
PICS = os.environ.get("HS_MOVIE_PICS")          # keep the rendered frames here to look at them


def shape(ob, fn):
    """One recorded step: the model's vertices moved by fn."""
    me = ob.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    me.vertices.foreach_set("co", np.asarray(fn(co.reshape(-1, 3)), np.float32).ravel())
    me.update()
    assert H.commit(ob)


def light(name, energy=500.0, coll=None):
    ob = bpy.data.objects.new(name, bpy.data.lights.new(name, "POINT"))
    ob.data.energy = energy
    ob.location = (3.0, -3.0, 4.0)
    (coll or C.scene.collection).objects.link(ob)
    return ob


def camera(name, loc):
    ob = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    ob.location = loc
    C.scene.collection.objects.link(ob)
    return ob


def scene(steps=None, location=(0, 0, 0)):
    """A model with a history, and everything of the user's a render could disturb."""
    H.fresh()
    sc = C.scene
    ob = H.make_mesh(400, "Model", location)
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    assert H.commit(ob)
    for fn in steps or [lambda c: c * 1.1, lambda c: c * 1.1]:
        shape(ob, fn)
    H.enter(ob, "OBJECT")
    runtime.set_global(C, True)
    sc.camera = camera("MyCam", (0, -9, 1))
    other = camera("OtherCam", (0, 9, 1))
    light("MyLight")
    light("OffLight").hide_render = True
    inst = bpy.data.collections.new("Lamps")
    light("InstancedLight", coll=inst)
    empty = bpy.data.objects.new("LampsHere", None)
    empty.instance_type, empty.instance_collection = "COLLECTION", inst
    sc.collection.objects.link(empty)
    sc.world = bpy.data.worlds.new("MyWorld")
    sc.world.color = (0.1, 0.2, 0.3)
    sc.timeline_markers.new("cut", frame=13).camera = other
    sc.timeline_markers.new("note", frame=2)
    r = sc.render
    r.engine, sc.cycles.samples, sc.cycles.device = "CYCLES", 1, "CPU"
    r.resolution_x, r.resolution_y, r.resolution_percentage = 48, 32, 100
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.filepath = os.path.join(tempfile.mkdtemp(dir=TMP), "f_")
    sc.frame_start, sc.frame_end = 11, 13
    sc.hindsight.frames_per_step = 1
    assert bpy.ops.hindsight.create_time_lapse() == {"FINISHED"}
    sc.frame_set(12)
    return sc


def props(st):
    """Every plain setting of a Blender struct; what it points at by name."""
    out = {}
    for p in st.bl_rna.properties:
        k = p.identifier
        if k in ("rna_type", "session_uid") or p.type == "COLLECTION":
            continue
        v = getattr(st, k, None)
        if p.type == "POINTER":
            v = getattr(v, "name_full", v is not None)
        elif getattr(p, "is_array", False):
            v = [x for row in v for x in (row if hasattr(row, "__len__") else (row,))]
        out[k] = v
    return out


def written(sc) -> dict:
    """The user's project written out: every camera, light, world, object, marker and setting."""
    C.view_layer.update()
    out = {"scene": props(sc), "render": props(sc.render), "image": props(sc.render.image_settings),
           "cycles": props(sc.cycles), "hindsight": props(sc.hindsight), "keys": sorted(sc.keys()),
           "markers": [props(m) for m in sc.timeline_markers],
           "in collections": {c.name: sorted(o.name for o in c.objects)
                              for c in [sc.collection, *bpy.data.collections]}}
    for kind in ("objects", "cameras", "lights", "worlds", "collections", "actions", "scenes"):
        out[kind] = {i.name_full: props(i) for i in getattr(bpy.data, kind)}
    out["shape"] = [tuple(v.co) for v in bpy.data.objects["Model"].data.vertices]
    return out


def same(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), f"{path}: {sorted(set(a) ^ set(b))}"
        for k in a:
            same(a[k], b[k], f"{path}/{k}")
    else:
        assert a == b, f"{path}: {str(a)[:80]} -> {str(b)[:80]}"


SEEN = []


def _look(sc, *_):
    SEEN.append((sc.frame_current, rigmark.role_of(sc.camera), sorted(camrig.rig(sc)),
                 [o.name for o in bpy.data.objects if o.type == "LIGHT" and not o.hide_render
                  and not rigmark.is_rig(o)]))


def render(sc):
    SEEN.clear()
    bpy.app.handlers.render_pre.append(_look)
    try:
        return bpy.ops.hindsight.render_time_lapse()
    finally:
        bpy.app.handlers.render_pre.remove(_look)


def test_create_time_lapse_adds_nothing_and_keeps_the_range():
    sc = scene()
    assert not [o for o in bpy.data.objects if rigmark.is_rig(o)]
    # OtherCam: the user's own marker takes over on the frame_set in scene()
    assert (sc.camera.name, sc.frame_start, sc.frame_end) == ("OtherCam", 11, 13)


def test_movie_mode_on_and_off_leaves_the_scene():
    """#324: the user's camera was gone after three times on and off."""
    sc = scene()
    for m in sc.timeline_markers:
        m.camera = None
    sc.camera = bpy.data.objects["MyCam"]
    sc.hindsight.movie_mode = False
    before = written(sc)
    for _ in range(3):
        sc.hindsight.movie_mode = True
        assert not [o for o in bpy.data.objects if rigmark.is_rig(o)] and sc.camera.name == "MyCam"
        sc.hindsight.movie_mode = False
        same(before, written(sc))


def test_render_that_finishes():
    sc = scene()
    steps = runtime.reg()
    n = {h.uid: (len(h), h.cursor) for h in steps.all()}
    before = written(sc)
    assert render(sc) == {"FINISHED"}
    first, last = movie._keyed_frames(sc)
    assert [s[0] for s in SEEN] == list(range(first, last + 1)), SEEN       # all of it, not the user's range
    for frame, role, pieces, theirs in SEEN:                              # also past the marker at 13
        assert role == "camera" and pieces == sorted(rigmark.ROLES) and theirs == [], (frame, role, pieces, theirs)
    same(before, written(sc))
    assert {h.uid: (len(h), h.cursor) for h in steps.all()} == n          # no step recorded


def test_render_with_the_users_camera_and_lights():
    sc = scene()
    sc.hindsight.movie_camera = sc.hindsight.movie_lighting = False
    before = written(sc)
    assert render(sc) == {"FINISHED"}
    assert SEEN[0][1:] == (None, [], ["MyLight", "InstancedLight"]) or \
        set(SEEN[0][3]) == {"MyLight", "InstancedLight"} and SEEN[0][1] is None and SEEN[0][2] == []
    same(before, written(sc))


def _pictures(sc):
    assert render(sc) == {"FINISHED"}
    folder, out = os.path.dirname(sc.render.filepath), []
    for f in sorted(os.listdir(folder)):
        img = bpy.data.images.load(os.path.join(folder, f))
        a = np.empty(len(img.pixels), np.float32)
        img.pixels.foreach_get(a)
        bpy.data.images.remove(img)
        out.append(a)
    return np.array(out)


def test_the_users_lights_and_world_do_not_tint_it():
    """A red lamp and a bright blue world: the pictures are those of a scene that never had them."""
    pics = []
    for tinted in (True, False):
        sc = scene()
        w = sc.world
        if bpy.app.version < (5, 0, 0):
            w.use_nodes = True
        nt = w.node_tree
        nt.nodes.clear()
        bg, out = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeOutputWorld")
        bg.inputs[0].default_value, bg.inputs[1].default_value = (0.0, 0.1, 1.0, 1.0), 3.0
        nt.links.new(bg.outputs[0], out.inputs[0])
        bpy.data.objects["MyLight"].data.color = (1.0, 0.0, 0.0)
        if not tinted:
            sc.world = None
            for ob in [o for o in bpy.data.objects if o.type == "LIGHT"]:
                bpy.data.objects.remove(ob)
        before = written(sc)
        pics.append(_pictures(sc))
        same(before, written(sc))
    assert pics[1].max() > 0.2, "nothing lit"
    assert abs(pics[0] - pics[1]).max() < 0.02, f"tinted: {abs(pics[0] - pics[1]).max():.2f}"


def test_render_that_fails():
    sc = scene()
    blocker = os.path.join(TMP, "a_file")
    open(blocker, "w").close()
    sc.render.filepath = os.path.join(blocker, "f_")          # a folder that can't be made
    before = written(sc)
    try:
        render(sc)
    except RuntimeError:                                      # how a script sees an operator's error report
        pass
    same(before, written(sc))


def test_setting_up_that_fails():
    sc = scene()
    before = written(sc)
    real, camrig.frame = camrig.frame, lambda s: 1 / 0
    try:
        bpy.ops.hindsight.render_time_lapse()
    except RuntimeError:
        pass
    finally:
        camrig.frame = real
    same(before, written(sc))


def _start(sc):
    """What the button does up to the render job, which only a window can run."""
    camrig.begin(sc, *movie._keyed_frames(sc), runtime._position(*movie._vis_groups()))
    assert set(camrig.rig(sc)) == set(rigmark.ROLES) and sc.render.use_lock_interface


def test_render_job_cancelled():
    sc = scene()
    before = written(sc)
    _start(sc)
    sc.frame_set(movie._keyed_frames(sc)[0])                  # cancelled in the middle, on another step
    movie._BLOCKING[0] = True
    try:
        assert movie._watch_render() == 0.2                   # still rendering: hands off
        assert camrig.rig(sc)
    finally:
        movie._BLOCKING[0] = False
    assert movie._watch_render() is None
    same(before, written(sc))


def test_save_right_after_the_render():
    sc = scene()
    before = written(sc)
    _start(sc)
    path = os.path.join(TMP, "after.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False)
    same(before, written(C.scene))
    other = shutil.copy(path, os.path.join(TMP, "after_copy.blend"))      # the open file can't be read as a library
    with bpy.data.libraries.load(other) as (src, _dst):
        assert not [n for n in src.objects if n.startswith("Hindsight")], src.objects


def test_crash_then_open():
    sc = scene()
    before = written(sc)
    _start(sc)
    path = os.path.join(TMP, "crash.blend")
    movie._BLOCKING[0] = True                                 # saved in the middle of the render
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False)
    finally:
        movie._BLOCKING[0] = False
    bpy.ops.wm.open_mainfile(filepath=path)
    now = written(C.scene)
    for k in ("markers", "cameras", "lights", "worlds", "render", "in collections", "keys"):
        same(before[k], now[k], k)
    for k in ("camera", "world", "frame_start", "frame_end"):
        same(before["scene"][k], now["scene"][k], k)
    assert {n: o["hide_render"] for n, o in before["objects"].items()} == \
        {n: o["hide_render"] for n, o in now["objects"].items()}


def test_no_undo_step():
    scene()
    bpy.ops.ed.undo_push(message="before")
    before = written(C.scene)
    assert render(C.scene) == {"FINISHED"}
    bpy.data.worlds["MyWorld"].color = (0.9, 0.9, 0.9)
    bpy.ops.ed.undo_push(message="the user's own change")
    bpy.ops.ed.undo()
    same(before["cameras"], written(C.scene)["cameras"])
    same(before["scene"], written(C.scene)["scene"])
    assert not [o for o in bpy.data.objects if rigmark.is_rig(o)]


def _whole_in_every_frame(name, steps, location=(0, 0, 0), fills=0.3):
    sc = scene(steps, location)
    sc.render.resolution_x, sc.render.resolution_y = 240, 160
    assert render(sc) == {"FINISHED"}
    folder, seen = os.path.dirname(sc.render.filepath), []
    for f in sorted(os.listdir(folder)):
        img = bpy.data.images.load(os.path.join(folder, f))
        a = np.empty(240 * 160 * 4, np.float32)
        img.pixels.foreach_get(a)
        a = a.reshape(160, 240, 4)
        on = a[..., 3] > 0.05
        assert on.any(), f"{name} {f}: nothing there"
        ys, xs = np.nonzero(on)
        assert min(xs.min(), 239 - xs.max()) >= 5 and min(ys.min(), 159 - ys.max()) >= 5, f"{name} {f}: no margin"
        seen.append(max((xs.max() - xs.min()) / 240, (ys.max() - ys.min()) / 160))
        lum = a[..., :3][on].mean()
        assert 0.05 < lum < 0.98, f"{name} {f}: too dark or too bright ({lum:.2f})"
        if PICS:
            shutil.copy(os.path.join(folder, f), os.path.join(PICS, f"{name}_{f}"))
    assert max(seen) > fills, f"{name}: the model is small in every frame: {seen}"


def test_tiny():
    _whole_in_every_frame("tiny", [lambda c: c * 0.001, lambda c: c * 1.2], fills=0.0)


def test_huge():
    _whole_in_every_frame("huge", [lambda c: c * 1000.0, lambda c: c * 1.2])


def test_flat():
    # not squashed to 0: front and back faces in one place render black in Cycles, whatever lights them
    _whole_in_every_frame("flat", [lambda c: c * (1.0, 1.0, 0.001), lambda c: c * (1.5, 1.0, 1.0)])


def test_growing():
    _whole_in_every_frame("growing", [lambda c: c * 1.4] * 4)


def test_off_centre():
    _whole_in_every_frame("off_centre", [lambda c: c + (6.0, 0.0, 2.0), lambda c: c * 1.2], (40.0, -25.0, 9.0))


for f in [test_create_time_lapse_adds_nothing_and_keeps_the_range, test_movie_mode_on_and_off_leaves_the_scene, test_render_that_finishes,
          test_render_with_the_users_camera_and_lights, test_the_users_lights_and_world_do_not_tint_it,
          test_render_that_fails, test_setting_up_that_fails,
          test_render_job_cancelled, test_save_right_after_the_render, test_crash_then_open, test_no_undo_step,
          test_tiny, test_huge, test_flat, test_growing, test_off_centre]:
    H.run(f)
shutil.rmtree(TMP, ignore_errors=True)
H.finish()
