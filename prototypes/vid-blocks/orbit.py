"""PROTOTYPE input: a real model with the camera circling it, and per 16x16 block the motion worked out from the camera.
  python orbit.py OUT.mkv OUT.mv FRAMES DEGREES_PER_FRAME"""
import math, sys, time
import bpy, numpy as np
from mathutils import Vector, Matrix

out, mvout, n, deg = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
W, H = 3840, 2160
bpy.ops.wm.open_mainfile(filepath=r"CLIPS\m01c\bedroom_ikea.blend")  # read only, never saved
sc = bpy.context.scene
dg = bpy.context.evaluated_depsgraph_get()
pts = np.array([o.matrix_world @ Vector(c) for o in sc.objects if o.type == "MESH" and o.visible_get() for c in o.bound_box])
lo, hi = np.percentile(pts, 10, axis=0), np.percentile(pts, 90, axis=0)
mid, rad = Vector((lo + hi) / 2), float(np.linalg.norm(hi - lo)) / 2
print("centre", mid, "radius", rad, "engine", sc.render.engine)
cam = bpy.data.objects.new("orbit", bpy.data.cameras.new("orbit"))
sc.collection.objects.link(cam)
cam.data.lens, cam.data.clip_end = 50, 10000
sc.camera = cam
sc.frame_start, sc.frame_end = 1, n
dist = rad / math.tan(cam.data.angle_y / 2) * 0.9
for f in range(1, n + 1):
    a, e = math.radians(35 + deg * f), math.radians(28)
    d = Vector((math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)))
    cam.location = mid + d * dist
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = d.to_track_quat("Z", "Y")
    cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_quaternion", frame=f)
r = sc.render
r.resolution_x, r.resolution_y, r.resolution_percentage, r.fps, r.fps_base = W, H, 100, 30, 1.0
r.use_motion_blur = False

def mats(f):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    c = cam.evaluated_get(dg)
    return np.array(c.calc_matrix_camera(dg, x=W, y=H) @ c.matrix_world.inverted()), dg, c.matrix_world.translation.copy()

bw, bh = W // 16, H // 16
offs = [(8, 8), (2, 2), (14, 2), (2, 14), (14, 14)]
all_mv, prev = [], mats(1)[0]
t = time.time()
for f in range(2, n + 1):
    vp, dg, org = mats(f)
    inv = np.linalg.inv(vp)
    mv = np.zeros((bh, bw, 2), "<i2")
    for by in range(bh):
        for bx in range(bw):
            for ox, oy in offs:                      # the block's middle, else a corner that shows something
                px, py = bx * 16 + ox, by * 16 + oy
                q = inv @ np.array([px / W * 2 - 1, 1 - py / H * 2, 1.0, 1.0])
                hit, loc, *_ = sc.ray_cast(dg, org, (Vector(q[:3] / q[3]) - org).normalized())
                if hit:
                    p = prev @ np.array([*loc, 1.0])
                    x, y = (p[0] / p[3] + 1) / 2 * W, (1 - p[1] / p[3]) / 2 * H
                    mv[by, bx] = np.clip([round((x - px) * 4), round((y - py) * 4)], -1000, 1000)
                    break
    all_mv.append(mv); prev = vp
print("motion worked out in", round(time.time() - t), "s for", n - 1, "frames")
np.stack(all_mv).tofile(mvout)
ims = r.image_settings
r.resolution_percentage = 12
r.filepath = out + ".png"
ims.file_format = "PNG"
sc.frame_set(1); bpy.ops.render.render(write_still=True)
r.resolution_percentage = 100
if hasattr(ims, "media_type"): ims.media_type = "VIDEO"
ims.file_format = "FFMPEG"
ff = r.ffmpeg
ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset, ff.audio_codec = "MKV", "H264", "LOSSLESS", "REALTIME", "NONE"
r.filepath, r.use_file_extension = out, False
t = time.time()
bpy.ops.render.render(animation=True)
print("DONE rendered", n, "frames in", round(time.time() - t), "s", flush=True)
