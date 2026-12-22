"""The time lapse's camera, measured in the rendered frames.

Every frame holds the whole model with a margin. The camera stands perfectly still while the model's size
changes less than about 3 times; for a bigger change it eases, without a jump or a shake. A huge floor or
backdrop is shown whole on the steps that add or edit it; then the camera eases in to what is built on it.
The model glows red, so its pixels are told from the floor's.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile
import types

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import camrig, movie, runtime

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hs_moviecam_")
PICS = os.environ.get("HS_MOVIE_PICS")          # keep the rendered frames here to look at them
W_PX, H_PX, FPS = 96, 64, 24


def add(name, op, **kw):
    """One recorded step: an object added. The model glows red."""
    getattr(bpy.ops.mesh, op)(**kw)
    ob = C.active_object
    ob.name = name
    if not name.startswith("Floor"):
        mat = bpy.data.materials.get("Red") or bpy.data.materials.new("Red")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        em, out = nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeOutputMaterial")
        em.inputs[0].default_value = (1.0, 0.0, 0.0, 1.0)
        nt.links.new(em.outputs[0], out.inputs[0])
        ob.data.materials.append(mat)
    L.tick_like("Add " + name)
    return ob


def shape(name, fn):
    """One recorded step: the vertices moved by fn."""
    ob = bpy.data.objects[name]
    C.view_layer.objects.active = ob
    H.enter(ob, "SCULPT")
    me = ob.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    me.vertices.foreach_set("co", np.asarray(fn(co.reshape(-1, 3)), np.float32).ravel())
    me.update()
    assert H.commit(ob)
    H.enter(ob, "OBJECT")


def start():
    H.fresh()
    L.track_all()
    runtime.set_global(C, True)


def _camera(sc):
    """The camera as the render has it: the render plays its keys on a copy, the object itself stays put."""
    cam = sc.camera
    m = cam.matrix_world.copy()
    if cam.animation_data is not None:
        for fc in movie.action_fcurves(cam.animation_data):
            if fc.data_path == "location":
                m[fc.array_index][3] = fc.evaluate(sc.frame_current)
    return types.SimpleNamespace(matrix_world=m, data=cam.data)


def film(name, frames_per_step):
    """Render the time lapse. Per frame: the camera's place, what is projected where, and the picture."""
    sc = C.scene
    r = sc.render
    r.engine, sc.cycles.samples, sc.cycles.device = "CYCLES", 1, "CPU"
    r.resolution_x, r.resolution_y, r.resolution_percentage, r.fps = W_PX, H_PX, 100, FPS
    r.film_transparent = True
    r.image_settings.file_format, r.image_settings.color_mode = "PNG", "RGBA"
    r.filepath = os.path.join(tempfile.mkdtemp(dir=TMP), "f_")
    sc.view_settings.view_transform = "Standard"
    sc.hindsight.frames_per_step = frames_per_step
    assert bpy.ops.hindsight.create_time_lapse() == {"FINISHED"}
    seen = []

    def look(scene, *_):
        cam, box = _camera(scene), {}
        for ob in scene.objects:
            if ob.type == "MESH":
                p = [world_to_camera_view(scene, cam, ob.matrix_world @ v.co) for v in ob.data.vertices]
                box["floor" if ob.name.startswith("Floor") else "model"] = (
                    min(min(q.x, q.y, 1 - q.x, 1 - q.y) for q in p),                    # room to the edge
                    max(max(q.x for q in p) - min(q.x for q in p), max(q.y for q in p) - min(q.y for q in p)))
        mid = np.zeros(3)
        if "Model" in scene.objects:
            mid = np.array(scene.objects["Model"].matrix_world.translation)
        at = np.array(cam.matrix_world.translation)
        seen.append({"f": scene.frame_current, "step": scene.hindsight.movie_step, "at": at,
                     "far": float(np.linalg.norm(at - mid)), **box})

    bpy.app.handlers.render_pre.append(look)
    try:
        assert bpy.ops.hindsight.render_time_lapse() == {"FINISHED"}
    finally:
        bpy.app.handlers.render_pre.remove(look)
    folder = os.path.dirname(r.filepath)
    files = sorted(os.listdir(folder))
    assert len(files) == len(seen), (len(files), len(seen))
    for s, f in zip(seen, files):
        img = bpy.data.images.load(os.path.join(folder, f))
        a = np.empty(W_PX * H_PX * 4, np.float32)
        img.pixels.foreach_get(a)
        bpy.data.images.remove(img)
        a = a.reshape(H_PX, W_PX, 4)
        for what, on in (("model px", (a[..., 0] > 0.5) & (a[..., 1] < 0.2) & (a[..., 3] > 0.5)), ("any px", a[..., 3] > 0.05)):
            ys, xs = np.nonzero(on)
            s[what] = (min(xs.min(), W_PX - 1 - xs.max(), ys.min(), H_PX - 1 - ys.max()),
                       max((np.ptp(xs) + 1) / W_PX, (np.ptp(ys) + 1) / H_PX)) if len(xs) else None
        if PICS:
            shutil.copy(os.path.join(folder, f), os.path.join(PICS, f"{name}_{f}"))
    move = [float(np.linalg.norm(b["at"] - a["at"])) for a, b in zip(seen, seen[1:])]
    print(f"{name}: {len(seen)} frames, the camera moves on {sum(m > 0 for m in move)}, "
          f"distance {seen[0]['far']:.4g} to {seen[-1]['far']:.4g}")
    return seen


def check(seen, moves):
    """`moves`: the camera must move (True), stand still (False), or either (None)."""
    for s in seen:                                      # the whole model, with a margin, in every frame
        if "model" in s:
            assert s["model"][0] >= 0.03, f"frame {s['f']}: the model is cut or has no margin: {s['model']}"
            if s["model"][1] > 0.05:
                assert s["model px"] is not None and s["model px"][0] >= 1, f"frame {s['f']}: picture {s['model px']}"
    zoom = np.diff(np.log([s["far"] for s in seen]))    # by which factor the distance changes per frame
    if moves is None:
        return
    if not moves:
        assert all((s["at"] == seen[0]["at"]).all() for s in seen), "the camera moves"
        return
    assert abs(zoom).max() > 0, "the camera never moves"
    assert abs(zoom).max() < 0.35, f"a jump: {np.exp(abs(zoom).max()):.3g} times in one frame"
    assert abs(np.diff(zoom)).max() < 0.05, f"not smooth: {abs(np.diff(zoom)).max():.3f}"


def turns(seen):
    """How often the camera changes between going away and coming nearer."""
    zoom = np.diff(np.log([s["far"] for s in seen]))
    way = np.sign(zoom[abs(zoom) > 1e-6])
    return int((np.diff(way) != 0).sum())


def test_still_while_the_size_changes_less_than_3_times():
    start()
    add("Model", "primitive_uv_sphere_add", segments=12, ring_count=8, location=(4, -2, 1))
    for _ in range(4):
        shape("Model", lambda c: c * 1.25)
    seen = film("still", 6)
    check(seen, moves=False)
    assert max(s["model px"][1] for s in seen if s["model px"]) > 0.6


def _first(seen):
    return next(s for s in seen if "model" in s)        # the movie starts before the model is there


def _thousand(name, factor):
    start()
    add("Model", "primitive_uv_sphere_add", segments=12, ring_count=8, location=(40, -25, 9))
    shape("Model", lambda c: c * 1.1)
    shape("Model", lambda c: c * 1.1)
    shape("Model", lambda c: c * factor)
    shape("Model", lambda c: c * 1.1)
    shape("Model", lambda c: c * 1.1)
    seen = film(name, 24)
    check(seen, moves=True)
    assert turns(seen) == 0, "the camera goes back and forth"
    for s in (_first(seen), seen[-1]):                  # filled again once the ease is over
        assert s["model px"] is not None and s["model px"][1] > 0.5, (s["f"], s["model px"])
    return seen


def test_grows_1000_times():
    _thousand("grow1000", 1000.0)


def test_shrinks_1000_times():
    _thousand("shrink1000", 0.001)


def test_grows_steadily():
    start()
    add("Model", "primitive_uv_sphere_add", segments=12, ring_count=8)
    for _ in range(10):
        shape("Model", lambda c: c * 1.5)
    seen = film("steady", 12)
    check(seen, moves=True)
    assert turns(seen) == 0, "the camera goes back and forth"
    assert min(s["model px"][1] for s in seen if "model" in s) > 0.05


def test_floor():
    start()
    add("Floor", "primitive_grid_add", x_subdivisions=8, y_subdivisions=8, size=100)
    add("Model", "primitive_uv_sphere_add", segments=12, ring_count=8, location=(20, 10, 1))
    for _ in range(3):
        shape("Model", lambda c: c * 1.1)
    shape("Floor", lambda c: c + np.where(abs(c) > 49, 0, 1) * (0, 0, 0.0001))      # edited: whole again
    for _ in range(4):
        shape("Model", lambda c: c * 1.05)
    seen = film("floor", 30)
    check(seen, moves=True)
    steps = sorted({s["step"] for s in seen if "floor" in s})
    first, edited = steps[0], steps[0] + 5
    for s in seen:
        if "floor" in s and s["step"] in (first, edited):
            assert s["floor"][0] >= 0.03, f"frame {s['f']}: the floor is not whole: {s['floor']}"
            if s["step"] == first:
                assert s["any px"] is not None and s["any px"][0] >= 1 and s["any px"][1] > 0.5, (s["f"], s["any px"])
    near = [s for s in seen if s["step"] == first + 3]   # 2 s after the floor, 2 s before its edit
    assert near[0]["model px"] is not None and near[0]["model px"][1] > 0.4, f"not eased in: {near[0]['model px']}"
    assert seen[-1]["model px"][1] > 0.4, f"not eased in again: {seen[-1]['model px']}"


def test_moves_far():
    """The same size all the time, 30 times its size further on: not a speck in the picture."""
    start()
    add("Model", "primitive_uv_sphere_add", segments=12, ring_count=8)
    shape("Model", lambda c: c * 1.1)
    shape("Model", lambda c: c + (60, 0, 0))
    shape("Model", lambda c: c * 1.1)
    shape("Model", lambda c: c * 1.1)
    seen = film("far", 30)
    check(seen, moves=None)
    for s in (_first(seen), seen[-1]):
        assert s["model px"] is not None and s["model px"][1] > 0.4, (s["f"], s["model px"])


def test_a_table_top_is_no_floor():
    start()
    add("Top", "primitive_cube_add", size=1, scale=(6, 4, 0.2), location=(0, 0, 3))
    add("Cup", "primitive_uv_sphere_add", segments=12, ring_count=8, radius=0.3, location=(2, 1, 3.4))
    shape("Cup", lambda c: c * 1.1)
    add("Leg", "primitive_cube_add", size=1, scale=(0.2, 0.2, 2.9), location=(-2, -1, 1.45))
    check(film("table", 30), moves=False)


def test_what_counts_as_a_floor():
    start()
    dg = C.evaluated_depsgraph_get()

    def sheet(op, scale=(1, 1, 1), cut=None):
        getattr(bpy.ops.mesh, op)()
        ob = C.active_object
        ob.scale = scale
        if cut is not None:                             # keep the faces that cut says
            import bmesh
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if not cut(f.normal)], context="FACES")
            bm.to_mesh(ob.data)
            bm.free()
        dg.update()
        return camrig._is_sheet(ob, dg)
    assert sheet("primitive_plane_add", (50, 50, 1))
    assert sheet("primitive_cube_add", (50, 50, 0.1)), "a slab"
    assert sheet("primitive_cube_add", (50, 50, 50), lambda n: n.z < -0.5 or n.y > 0.5), "an L backdrop"
    assert not sheet("primitive_cube_add", (50, 50, 50)), "a solid model"
    assert not sheet("primitive_uv_sphere_add", (50, 50, 50)), "a solid model"


for f in [test_what_counts_as_a_floor, test_still_while_the_size_changes_less_than_3_times, test_grows_1000_times,
          test_shrinks_1000_times, test_grows_steadily, test_floor,
          test_moves_far, test_a_table_top_is_no_floor]:
    H.run(f)
shutil.rmtree(TMP, ignore_errors=True)
H.finish()
