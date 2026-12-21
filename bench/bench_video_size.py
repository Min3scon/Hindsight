"""Time-lapse video size (#174): file size, encode time and quality of a ~3 minute Create time lapse
movie at 720p, 1080p and 4K.

    <venv>/python bench/bench_video_size.py master OUT.mkv [--steps 5200] [--size 3840x2160]
        builds the fixed history (two 40k-vertex grids, 5,200 strokes of 1% of the vertices),
        keys it with Create time lapse (1 frame per step, 30 fps: 5,201 frames, 173 s) and renders it
        with Workbench to a lossless H.264 4:4:4 master, so every encode below starts from the same frames.
        --scene MODEL.blend dabs the two biggest meshes of a real model instead, in the model's own engine, materials and lights;
        --from 2600 --frames 500 renders only that part (500 frames are one key frame interval, so its bytes a second are
        the whole movie's)
    <venv>/python bench/bench_video_size.py history OUT.blend [--steps] [--size] [--scene]
        the same history and keys, saved instead of rendered
    <venv>/python bench/bench_video_size.py timing HISTORY.blend OUT.mp4 [--from 2600] [--frames 200]
        where the time of an export goes, over that many frames of a saved history, with Create time lapse's video
    python bench/bench_video_size.py scale MASTER.mkv OUT.mkv HEIGHT       a lossless, Lanczos-scaled copy
    <venv>/python bench/bench_video_size.py blender MASTER.mkv OUT.mp4 (default|hindsight)
        encodes the master with this Blender's own FFmpeg writer (the sequencer, nothing else on the
        frames): "default" is what Blender sets when the output becomes FFmpeg Video, "hindsight" what
        Create time lapse sets (movie.compact_video)
    python bench/bench_video_size.py ffmpeg MASTER.mkv OUT.mp4 -- <ffmpeg video options>
        the same with the ffmpeg on PATH (the A/B rounds that Blender's writer can't express)
    python bench/bench_video_size.py quality DIST.mp4 REF.mkv [--sub 5]     VMAF (every 5th frame) and size
    python bench/bench_video_size.py repeats MASTER.mkv      frames whose every pixel is the frame before's

Every command prints one JSON line. ffmpeg with libvmaf must be on PATH for scale, ffmpeg and quality.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
FPS = 30


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _history_args():
    return int(_arg("--steps", 5200)), _arg("--size", "3840x2160"), _arg("--scene", "plates")


def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                          "stream=codec_name,profile,pix_fmt,width,height,nb_read_packets:format=duration",
                          "-of", "json", path], capture_output=True, text=True).stdout
    try:
        d = json.loads(out)
        s = d["streams"][0]
        return {"codec": s.get("codec_name"), "profile": s.get("profile"), "pix_fmt": s.get("pix_fmt"),
                "size": f"{s.get('width')}x{s.get('height')}", "frames": int(s.get("nb_read_packets", 0)),
                "duration": float(d["format"]["duration"])}
    except (ValueError, KeyError, IndexError):
        return {}


def _result(path, t, **kw):
    r = {"file": os.path.basename(path), "bytes": os.path.getsize(path), "mb": round(os.path.getsize(path) / 1e6, 2),
         "encode_s": round(t, 1), **kw}
    r.update(_probe(path))
    print(json.dumps(r), flush=True)
    return r


def _video(im):
    if hasattr(im, "media_type"):       # 5.0+: a video is a media type first
        im.media_type = "VIDEO"
    im.file_format = "FFMPEG"


def stroke(ob, rng, share=0.01, height=0.012):
    """bench_movie's stroke, made visible: a round patch of `share` of the vertices raised by up to
    `height` (the grid is 1 unit wide), so a 5,200-stroke history grows a lit, shadowed relief."""
    import numpy as np
    me = ob.data
    n = len(me.vertices)
    side = int(round(n ** 0.5))
    co = np.empty(n * 3, np.float32)
    me.attributes["position"].data.foreach_get("vector", co)
    co = co.reshape(-1, 3)
    r = (share * n / np.pi) ** 0.5
    cx, cy = rng.uniform(r, side - r, 2)
    ys, xs = np.divmod(np.arange(n), side)
    d = np.hypot(xs - cx, ys - cy)
    m = d < r
    co[m, 2] += (height * (0.5 + 0.5 * np.cos(np.pi * d[m] / r))).astype(np.float32)
    me.attributes["position"].data.foreach_set("vector", co.reshape(-1))
    me.update()


def real_dab(ob, rng, share=0.01, height=0.01):
    """A brush dab on a real model: the vertices within a ball of 1/8 of the object's size around a random
    one are lifted along their normals (the ball and the lift scale with the object, so any model works)."""
    import numpy as np
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32)
    me.attributes["position"].data.foreach_get("vector", co)
    co = co.reshape(-1, 3)
    nrm = np.empty(n * 3, np.float32)
    me.vertex_normals.foreach_get("vector", nrm)
    nrm = nrm.reshape(-1, 3)
    size = float(np.linalg.norm(co.max(0) - co.min(0))) or 1.0
    d = np.linalg.norm(co - co[rng.integers(n)], axis=1)
    r = size / 8
    m = d < r
    co[m] += nrm[m] * (size * height * (0.5 + 0.5 * np.cos(np.pi * d[m] / r)))[:, None].astype(np.float32)
    me.attributes["position"].data.foreach_set("vector", co.reshape(-1))
    me.update()


def history(steps, size, scene):
    """Build, key and frame the time lapse; return its first and last frame."""
    import bpy
    import numpy as np
    import bench_movie as B          # its grid_mesh, so the history is the movie bench's kind
    import tests.harness as H
    from hindsight.bl import runtime
    C = bpy.context
    H.fresh()
    dab = stroke
    if scene.endswith(".blend"):      # a real model of the owner's (a copy, no history of its own): 5,200 dabs on its two biggest meshes
        bpy.ops.wm.open_mainfile(filepath=scene)
        dab = real_dab
        objs = sorted((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: -len(o.data.vertices))[:2]
    elif scene == "sphere":      # a 100k-vertex sphere dabbed all over (dabs at its poles grow spikes, so the camera frames it wide)
        from tests.test_bl_video_size import bump as dab
        objs = [H.make_mesh(100_000, "Model")] * 2
    else:
        objs = [B.grid_mesh(40_000, f"M{k}", 1.2 * k) for k in range(2)]
    rng = np.random.default_rng(174)
    k = 0
    while k < steps:
        ob = objs[(k // 10) % len(objs)]           # ten strokes on one object, then the other
        H.enter(ob, "SCULPT")
        for _ in range(min(10, steps - k)):
            dab(ob, rng)
            assert H.commit(ob) is not None
            k += 1
    H.enter(objs[0], "OBJECT")
    runtime.set_global(C, True)
    sc = C.scene
    sc.render.fps, sc.render.fps_base = FPS, 1.0
    f0, f1 = B.key_movie(fps_step=1)
    sc.frame_start, sc.frame_end = f0, f1
    if not scene.endswith(".blend"):    # a real model keeps its own engine, materials, lights and world
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.display.shading.show_shadows = sc.display.shading.show_cavity = True    # a clay look with detail
        sc.world = sc.world or bpy.data.worlds.new("World")
        sc.world.color = (0.05, 0.05, 0.05)
    w, h = (int(v) for v in size.split("x"))
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
    return f0, f1


def master(out, steps, size, scene):
    import bpy
    f0, f1 = history(steps, size, scene)
    sc = bpy.context.scene
    sc.frame_start = int(_arg("--from", f0))
    sc.frame_end = min(f1, sc.frame_start + int(_arg("--frames", f1)) - 1)
    _video(sc.render.image_settings)
    ff = sc.render.ffmpeg
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset = "MKV", "H264", "LOSSLESS", "REALTIME"
    ff.audio_codec = "NONE"
    sc.render.filepath = out
    sc.render.use_file_extension = False
    t = time.perf_counter()
    bpy.ops.render.render(animation=True)
    _result(out, time.perf_counter() - t, frames_keyed=f1 - f0 + 1, steps=steps, first=sc.frame_start)


def save_history(out, steps, size, scene):
    import bpy
    t = time.perf_counter()
    f0, f1 = history(steps, size, scene)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(out))
    print(json.dumps({"file": out, "steps": steps, "frames": f1 - f0 + 1, "build_s": round(time.perf_counter() - t, 1)}))


def timing(src, out, first, frames):
    """Seconds per frame of an export, split by Blender's own handlers: `evaluate` is Blender's update for the new frame,
    `replay` Hindsight's frame handler (the steps applied to the meshes). The same frames rendered without a file give
    `draw_and_read` (GPU and read-back, which Python can't tell apart), and the difference to the movie is `encode`
    (colour conversion on the CPU and FFmpeg). The first 5 frames warm up shaders and are left out."""
    import bpy
    import hindsight
    from hindsight.bl import movie
    hindsight.register()
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(src))
    sc = bpy.context.scene
    h, clock, marks = bpy.app.handlers, time.perf_counter, []
    movie.start()
    hooks = [(h.frame_change_pre, 0, "a"), (h.frame_change_post, 0, "b"), (h.frame_change_post, None, "c"),
             (h.render_post, None, "d")]
    fns = [(hl, at, lambda *_a, k=k: marks.append((k, clock()))) for hl, at, k in hooks]
    for hl, at, fn in fns:
        hl.insert(len(hl) if at is None else at, fn)
    movie.compact_video(sc)
    sc.frame_start, sc.frame_end = first, first + frames - 1
    sc.render.filepath, sc.render.use_file_extension = os.path.abspath(out), False

    def split():
        """[(evaluate, replay)] for each frame; a frame evaluated twice counts its longest replay's pass and adds up."""
        rows = []
        for k, t in marks:
            if k == "a":
                a = t
            elif k == "b":
                b = t
            elif k == "c":
                rows.append((b - a, t - b))
        return rows
    sc.frame_set(first)
    marks.clear()
    bpy.ops.render.render(animation=True)
    ends = [t for k, t in marks if k == "d"]
    movie_s = (ends[-1] - ends[4]) / (len(ends) - 5)
    rows = split()[-(len(ends) - 5):]
    evaluate, replay = (sum(r[i] for r in rows) / len(rows) for i in (0, 1))
    stills = []
    for f in range(first, first + frames):
        sc.frame_set(f)                     # the replay happens here, so the render below only draws
        marks.clear()
        t = clock()
        bpy.ops.render.render()
        stills.append(clock() - t - sum(map(sum, split())))
    draw = sum(stills[5:]) / len(stills[5:])
    r = {"file": os.path.basename(src), "blender": bpy.app.version_string, "engine": sc.render.engine, "frames": [first, first + frames - 1],
         "size": f"{sc.render.resolution_x}x{sc.render.resolution_y}", "movie_ms_per_frame": movie_s,
         "evaluate": evaluate, "replay": replay, "draw_and_read": draw, "encode": movie_s - evaluate - replay - draw}
    print(json.dumps({k: round(v * 1000, 2) if isinstance(v, float) else v for k, v in r.items()}))


def repeats(path):
    """How many frames of a lossless master are the frame before again, pixel for pixel."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-threads", "2", "-i", path, "-f", "framemd5", "-"], capture_output=True, text=True,
                         check=True).stdout
    md5 = [line.split(",")[-1].strip() for line in out.splitlines() if line and line[0] != "#"]
    print(json.dumps({"file": os.path.basename(path), "frames": len(md5), "repeats": sum(a == b for a, b in zip(md5, md5[1:]))}))


def blender(src, out, which):
    import bpy
    sc = bpy.context.scene
    info = _probe(src)
    w, h = (int(v) for v in info["size"].split("x"))
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
    sc.render.fps, sc.render.fps_base = FPS, 1.0
    sc.view_settings.view_transform = "Standard"      # the master's pixels pass through unchanged
    bpy.context.preferences.system.memory_cache_limit = 64     # the sequencer cache took 2.8 GB at 720p
    se = sc.sequence_editor_create()
    strips = se.strips if hasattr(se, "strips") else se.sequences
    st = strips.new_movie("m", src, 1, 1)
    sc.frame_start, sc.frame_end = 1, st.frame_final_duration
    _video(sc.render.image_settings)
    if which == "hindsight":
        from hindsight.bl import movie
        movie.compact_video(sc)
    elif which.startswith("{"):         # a round: '{"codec": "H265", "gopsize": 300, "color_depth": "10"}'
        for k, v in json.loads(which).items():
            setattr(sc.render.image_settings if k == "color_depth" else sc.render.ffmpeg, k, v)
    sc.render.ffmpeg.audio_codec = "NONE"
    sc.render.filepath = out
    sc.render.use_file_extension = False
    ff = sc.render.ffmpeg
    used = {k: getattr(ff, k) for k in ("format", "codec", "constant_rate_factor", "ffmpeg_preset", "gopsize",
                                         "max_b_frames", "use_max_b_frames", "custom_constant_rate_factor")
            if hasattr(ff, k)}
    used["color_depth"] = sc.render.image_settings.color_depth
    t = time.perf_counter()
    bpy.ops.render.render(animation=True)
    _result(out, time.perf_counter() - t, blender=bpy.app.version_string, settings=which, ffmpeg=used)


def ffmpeg(src, out, opts):
    t = time.perf_counter()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-an", *opts, out], check=True)
    _result(out, time.perf_counter() - t, opts=" ".join(opts))


def scale(src, out, height):
    ffmpeg(src, out, ["-vf", f"scale=-2:{height}:flags=lanczos", "-c:v", "libx264", "-qp", "0",
                      "-preset", "ultrafast", "-pix_fmt", "yuv444p"])


def quality(dist, ref, sub, fps=FPS):
    """VMAF (the default model, every `sub`th frame, luma) and the overall SSIM of the encode against its
    lossless reference at the same size."""
    log = os.path.abspath(dist) + ".vmaf.json"
    graph = (f"[0:v]setpts=PTS-STARTPTS,fps={fps},format=yuv420p[d];[1:v]setpts=PTS-STARTPTS,fps={fps},format=yuv420p[r];"
             f"[d][r]libvmaf=n_subsample={sub}:n_threads=2:log_fmt=json:log_path={os.path.basename(log)}")
    t = time.perf_counter()
    subprocess.run(["ffmpeg", "-v", "error", "-i", dist, "-i", ref, "-lavfi", graph, "-f", "null", "-"],
                   check=True, cwd=os.path.dirname(log))
    pooled = json.load(open(log))["pooled_metrics"]["vmaf"]
    _result(dist, time.perf_counter() - t, vmaf=round(pooled["mean"], 2), vmaf_min=round(pooled["min"], 2),
            vmaf_hmean=round(pooled["harmonic_mean"], 2))


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    cmd = sys.argv[1]
    if cmd == "master":
        master(sys.argv[2], *_history_args())
    elif cmd == "history":
        save_history(sys.argv[2], *_history_args())
    elif cmd == "timing":
        timing(sys.argv[2], sys.argv[3], int(_arg("--from", 2600)), int(_arg("--frames", 200)))
    elif cmd == "repeats":
        repeats(sys.argv[2])
    elif cmd == "scale":
        scale(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    elif cmd == "blender":
        blender(sys.argv[2], sys.argv[3], sys.argv[4])
    elif cmd == "ffmpeg":
        ffmpeg(sys.argv[2], sys.argv[3], a)
    elif cmd == "quality":
        quality(sys.argv[2], sys.argv[3], int(_arg("--sub", 5)), int(_arg("--fps", FPS)))
