"""What a time-lapse export costs on a PC, stage by stage (video-speed). One file, needs only Blender.

    python bench/bench_video_cpu.py run --plan ci --out results.json [--blender PATH] [--ffmpeg PATH]
        no --blender: the Python running this must have the bpy module. Every line of the plan runs in a
        fresh Blender, so a crash or a time-out costs one line, not the run.
    python bench/bench_video_cpu.py selfcheck

Next to a Hindsight checkout the frames come from a recorded history and Create time lapse ("history": "hindsight").
Alone (the one-click benchmark) the same strokes are played by a plain frame handler ("history": "synthetic").

Tests in a plan:
    export  ENGINE WxH FRAMES      today's export (render animation to H.264), wall and processor time per stage;
                                   with "1 0 keep" after it, with Blender's Persistent Data on
    parts   ENGINE WxH STEPS       whole picture against only the changed rectangle, drawn with Blender's render border
                                   and as a small picture of its own (camera shift): time and pixel difference
    slices  ENGINE WxH FRAMES N    the same export cut in N pieces, N Blenders at once
    encode  WxH                    parts with Workbench, then its frames through ffmpeg's encoders (x264 and the graphics card's)
"""
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TAG = "##BENCH "
STEPS, SIDE = 12, 200           # 12 strokes, two 200 x 200 vertex plates; every stroke is held for 2 frames
PLANS = {
    "smoke": ["export BLENDER_WORKBENCH 320x180 5", "parts BLENDER_WORKBENCH 320x180 1",
              "slices BLENDER_WORKBENCH 320x180 6 2", "encode 320x180"],
    "ci": ["export BLENDER_WORKBENCH 64x36 25", "export BLENDER_WORKBENCH 1920x1080 25",
           "export BLENDER_WORKBENCH 3840x2160 25", "parts BLENDER_WORKBENCH 1920x1080 3",
           "parts BLENDER_WORKBENCH 3840x2160 3",
           "slices BLENDER_WORKBENCH 3840x2160 24 1", "slices BLENDER_WORKBENCH 3840x2160 24 2",
           "slices BLENDER_WORKBENCH 3840x2160 24 4",
           "encode 1920x1080", "encode 3840x2160",
           "export BLENDER_WORKBENCH 64x36 25 1 0 keep", "export BLENDER_WORKBENCH 1920x1080 25 1 0 keep",
           "export EEVEE 1920x1080 5 1 0 keep", "export EEVEE 64x36 7", "export EEVEE 1920x1080 5", "export EEVEE 3840x2160 3",
           "parts EEVEE 1920x1080 1",
           "export CYCLES 64x36 5", "export CYCLES 1920x1080 2", "parts CYCLES 1920x1080 1",
           "export CYCLES 3840x2160 1"],
    "rect": ["parts BLENDER_WORKBENCH 1920x1080 3", "parts BLENDER_WORKBENCH 3840x2160 3", "parts CYCLES 1920x1080 1",
             "parts EEVEE 1920x1080 1"],
    "oneclick": ["export BLENDER_WORKBENCH 1920x1080 9", "export BLENDER_WORKBENCH 3840x2160 9", "encode 3840x2160",
                 "slices BLENDER_WORKBENCH 3840x2160 8 2", "export EEVEE 1920x1080 3", "export EEVEE 3840x2160 3"],
}
LIMIT_S = {"ci": 2400, "rect": 2400, "oneclick": 150, "smoke": 300}
TOTAL_S = {"oneclick": 270}      # someone is waiting: what does not fit is left out, and the file says so


def emit(**kw):
    print(TAG + json.dumps(kw), flush=True)


def peak_mb():
    if os.name != "nt":
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(r / (1 << 20 if sys.platform == "darwin" else 1 << 10))
    import ctypes
    from ctypes import wintypes as w

    class Pmc(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(f"s{i}", ctypes.c_size_t) for i in range(8)]
    c = Pmc(cb=ctypes.sizeof(Pmc))
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = w.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
    k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return round(c.s0 / (1 << 20))


# ---------------------------------------------------------------- inside Blender

def plate(bpy, name, x):
    """A flat grid of SIDE x SIDE vertices, 1 unit wide (bench_movie.grid_mesh, repeated so this file stands alone)."""
    import numpy as np
    n = SIDE
    ys, xs = np.mgrid[0:n, 0:n].astype(np.float32)
    a = (np.arange(n - 1)[None, :] + n * np.arange(n - 1)[:, None]).reshape(-1)
    me = bpy.data.meshes.new(name)
    me.vertices.add(n * n)
    me.vertices.foreach_set("co", np.stack([xs / n, ys / n, 0 * xs], -1).reshape(-1).astype(np.float32))
    me.loops.add(4 * len(a))
    me.loops.foreach_set("vertex_index", np.stack([a, a + 1, a + n + 1, a + n], -1).reshape(-1).astype(np.int32))
    me.polygons.add(len(a))
    me.polygons.foreach_set("loop_start", np.arange(0, 4 * len(a), 4, dtype=np.int32))
    me.update(calc_edges=True)
    ob = bpy.data.objects.new(name, me)
    ob.location.x = x
    bpy.context.scene.collection.objects.link(ob)
    return ob


def stroke(ob, rng, share=0.01, height=0.012):
    """bench_video_size.stroke: a round patch of 1% of the vertices, raised."""
    import numpy as np
    me = ob.data
    co = np.empty(SIDE * SIDE * 3, np.float32)
    me.attributes["position"].data.foreach_get("vector", co)
    co = co.reshape(-1, 3)
    r = (share * SIDE * SIDE / np.pi) ** 0.5
    cx, cy = rng.uniform(r, SIDE - r, 2)
    ys, xs = np.divmod(np.arange(SIDE * SIDE), SIDE)
    d = np.hypot(xs - cx, ys - cy)
    m = d < r
    co[m, 2] += (height * (0.5 + 0.5 * np.cos(np.pi * d[m] / r))).astype(np.float32)
    me.attributes["position"].data.foreach_set("vector", co.reshape(-1))
    me.update()
    return co.copy()


def scene(engine, size, threads=0):
    """The two plates with STEPS strokes keyed on the timeline, 2 frames each. Returns (scene, history kind)."""
    import bpy
    import numpy as np
    rng = np.random.default_rng(174)
    root = os.path.dirname(HERE)
    real = os.path.isfile(os.path.join(root, "tests", "harness.py"))
    if real:
        sys.path[:0] = [root, HERE]
        import tests.harness as H
        from hindsight.bl import runtime
        H.fresh()
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    objs = [plate(bpy, "A", 0.0), plate(bpy, "B", 1.2)]
    if real:
        for k in range(STEPS):
            ob = objs[(k // 3) % 2]
            H.enter(ob, "SCULPT")
            stroke(ob, rng)
            assert H.commit(ob) is not None
        H.enter(objs[0], "OBJECT")
        runtime.set_global(bpy.context, True)
        import bench_movie
        bench_movie.key_movie(fps_step=2)
    else:
        flat = np.empty(SIDE * SIDE * 3, np.float32)
        objs[0].data.attributes["position"].data.foreach_get("vector", flat)
        shown = [flat, flat]
        states = [tuple(shown)]
        for k in range(STEPS):
            i = (k // 3) % 2
            shown[i] = stroke(objs[i], rng).reshape(-1)
            states.append(tuple(shown))

        last = [None, None]

        def play(s, _dg=None):
            for i, co in enumerate(states[min(STEPS, s.frame_current // 2)]):
                if last[i] is not co:
                    objs[i].data.attributes["position"].data.foreach_set("vector", co)
                    objs[i].data.update()
                    last[i] = co
        bpy.app.handlers.frame_change_post.append(play)
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        cam.location, cam.rotation_euler = (1.1, -2.6, 2.6), (0.85, 0.0, 0.0)
        sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        sun.rotation_euler, sun.data.energy = (0.8, 0.4, 0.0), 3.0
        for ob in (cam, sun):
            sc.collection.objects.link(ob)
        sc.camera = cam
        sc.frame_start, sc.frame_end = 1, 2 * STEPS + 1
    engines = sc.render.bl_rna.properties["engine"].enum_items.keys()
    if engine == "EEVEE":           # BLENDER_EEVEE_NEXT only in 4.2 to 4.5
        engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
    if engine == "CYCLES" and "cycles" not in bpy.context.preferences.addons:
        import addon_utils
        addon_utils.enable("cycles")
    sc.render.engine = engine       # its own settings stay at Blender's defaults, as in a new file
    if engine == "BLENDER_WORKBENCH":
        sc.display.shading.show_shadows = sc.display.shading.show_cavity = True    # as bench_video_size
    sc.render.resolution_x, sc.render.resolution_y = (int(v) for v in size.split("x"))
    sc.render.resolution_percentage = 100
    if threads:
        sc.render.threads_mode, sc.render.threads = "FIXED", threads
    return sc, "hindsight" if real else "synthetic"


def video(sc, path):
    """What Create time lapse sets (movie.compact_video)."""
    im, ff = sc.render.image_settings, sc.render.ffmpeg
    if hasattr(im, "media_type"):
        im.media_type = "VIDEO"
    im.file_format, im.color_depth = "FFMPEG", "8"
    ff.format, ff.codec, ff.audio_codec = "MPEG4", "H264", "NONE"
    ff.gopsize, ff.use_max_b_frames, ff.ffmpeg_preset = 500, False, "GOOD"
    if "CUSTOM" in ff.bl_rna.properties["constant_rate_factor"].enum_items.keys():
        ff.constant_rate_factor, ff.custom_constant_rate_factor = "CUSTOM", 26
    else:
        ff.constant_rate_factor = "LOW"
    sc.render.filepath, sc.render.use_file_extension = path, False


def gpu_name():
    try:
        import gpu
        return f"{gpu.platform.backend_type_get()} {gpu.platform.renderer_get()} {gpu.platform.version_get()}"
    except Exception as e:                      # no graphics context (Cycles alone never makes one)
        return f"none: {type(e).__name__}"


def t_export(engine, size, frames, slices="1", index="0", keep="", tmp=None):
    import bpy
    slices, index, frames = int(slices), int(index), int(frames)
    sc, kind = scene(engine, size, max(1, os.cpu_count() // slices) if slices > 1 else 0)
    a = index * frames // slices
    b = (index + 1) * frames // slices
    sc.render.use_persistent_data = bool(keep)
    first = sc.frame_start
    sc.frame_start, sc.frame_end = first + a, first + b - 1
    out = os.path.join(tmp, f"part{index}.mp4")
    video(sc, out)
    log = []
    for name in ("render_init", "frame_change_pre", "frame_change_post", "render_pre", "render_post", "render_write",
                 "render_complete"):
        getattr(bpy.app.handlers, name).append(
            lambda *_a, name=name: log.append((name, time.perf_counter(), time.process_time())))
    if slices > 1:                              # all pieces start together, start-up not counted
        emit(ready=index)
        while not os.path.exists(os.path.join(tmp, "go")):
            time.sleep(0.005)
    t, c = time.perf_counter(), time.process_time()
    bpy.ops.render.render(animation=True)
    end = ("end", time.perf_counter(), time.process_time())
    log = [("start", t, c), *log, end]
    gaps = {}
    for p, q in zip(log, log[1:]):
        gaps.setdefault(f"{p[0]}>{q[0]}", []).append((q[1] - p[1], q[2] - p[2]))
    stages = {}
    for k, v in gaps.items():
        w = sorted(x[0] for x in v)
        stages[k] = {"n": len(v), "first_ms": round(v[0][0] * 1e3, 1), "median_ms": round(w[len(w) // 2] * 1e3, 1),
                     "sum_s": round(sum(w), 3), "cores": round(sum(x[1] for x in v) / max(1e-9, sum(w)), 2)}
    wall = end[1] - t
    emit(test="export", engine=sc.render.engine, size=size, frames=b - a, history=kind, persistent_data=bool(keep),
         wall_s=round(wall, 2),
         fps=round((b - a) / wall, 3), cores=round((end[2] - c) / wall, 2), peak_mb=peak_mb(),
         bytes=os.path.getsize(out), stages=stages, gpu=gpu_name(), blender=bpy.app.version_string)


def still(sc, path):
    """Draw the current frame; (seconds, its pixels as rows of BGR bytes, top row first)."""
    import bpy
    import numpy as np
    t = time.perf_counter()
    bpy.ops.render.render()
    t = time.perf_counter() - t
    bpy.data.images["Render Result"].save_render(path, scene=sc)
    raw = np.fromfile(path, np.uint8)
    os.remove(path)
    head, = raw[10:14].view("<u4")
    w, h = raw[18:26].view("<i4")
    px = int(raw[28]) // 8
    assert raw[:2].tobytes() == b"BM" and px in (3, 4) and h > 0
    rows = raw[head:].reshape(h, -1)[::-1, :w * px].reshape(h, w, px)
    return t, rows[:, :, :3].copy()


def changed(a, b):
    """The 16 x 16 blocks that differ between two pictures, as a boolean grid."""
    import numpy as np
    d = (a != b).any(-1)
    h, w = d.shape
    pad = np.zeros((-(-h // 16) * 16, -(-w // 16) * 16), bool)
    pad[:h, :w] = d
    return pad.reshape(pad.shape[0] // 16, 16, -1, 16).any((1, 3))


def difference(part, want):
    import numpy as np
    if part.shape != want.shape:
        return {"diff": f"rectangle came out {part.shape[1]}x{part.shape[0]}"}
    d = np.abs(part.astype(int) - want)
    return {"diff_max": int(d.max()), "diff_pixels": round(float((d.max(-1) > 0).mean()), 5)}


def own_picture(sc, bmp, x0, y0, x1, y1, pad=32):
    """The rectangle (from the top left) as a small picture of its own, pad pixels wider so that shadows and cavity
    near its edge see what they saw before. The camera is shifted, not moved, so every pixel keeps its ray."""
    r, cam = sc.render, sc.camera.data
    W, H = r.resolution_x, r.resolution_y
    assert cam.type == "PERSP" and W >= H and not (cam.shift_x or cam.shift_y)
    a0, b0 = max(0, x0 - pad) // 64 * 64, max(0, y0 - pad)      # cavity's noise repeats every 64 pixels, counted
    a1, b1 = min(W, x1 + pad), H - max(0, H - y1 - pad) // 64 * 64      # from the bottom left corner
    w, h = a1 - a0, b1 - b0
    old = cam.lens, cam.sensor_fit
    cam.sensor_fit, cam.lens = "HORIZONTAL", cam.lens * W / w
    cam.shift_x, cam.shift_y = (a0 + a1 - W) / 2 / w, (H - b0 - b1) / 2 / w
    r.resolution_x, r.resolution_y = w, h
    t, got = still(sc, bmp)
    r.resolution_x, r.resolution_y = W, H
    cam.lens, cam.sensor_fit = old
    cam.shift_x = cam.shift_y = 0.0
    return t, got[y0 - b0:y1 - b0, x0 - a0:x1 - a0]


def t_parts(engine, size, steps, tmp=None):
    import numpy as np
    sc, kind = scene(engine, size)
    im = sc.render.image_settings
    if hasattr(im, "media_type"):
        im.media_type = "IMAGE"
    im.file_format, im.color_mode = "BMP", "RGB"
    r = sc.render
    W, H = r.resolution_x, r.resolution_y
    bmp = os.path.join(tmp, "f.bmp")
    r.dither_intensity = 0.0                    # its noise moves with the rectangle; the export keeps it
    f = sc.frame_start + 3                      # Create time lapse shows step k on frames 2k - 1 and 2k
    sc.frame_set(f)
    still(sc, bmp)                              # warm: shaders and first upload
    _t, before = still(sc, bmp)
    twice = bool((still(sc, bmp)[1] == before).all())
    rows = []
    raw = open(os.path.join(tmp, f"frames_{size}.bgr"), "wb")
    raw.write(before.tobytes())
    for k in range(int(steps)):
        f += 2                                  # the next stroke; frame f + 1 shows the same step
        sc.frame_set(f)
        full_s, after = still(sc, bmp)
        raw.write(after.tobytes())
        sc.frame_set(f + 1)
        held = still(sc, bmp)[1]
        g = changed(before, after)
        ys, xs = np.nonzero(g.any(1))[0], np.nonzero(g.any(0))[0]
        row = {"full_ms": round(full_s * 1e3, 1), "blocks_changed": round(float(g.mean()), 4),
               "held_frame_identical": bool((held == after).all())}
        if len(ys):
            x0, x1 = xs[0] * 16, min(W, xs[-1] * 16 + 16)
            y0, y1 = ys[0] * 16, min(H, ys[-1] * 16 + 16)       # from the top
            r.use_border = r.use_crop_to_border = True
            r.border_min_x, r.border_max_x = x0 / W, x1 / W
            r.border_min_y, r.border_max_y = 1 - y1 / H, 1 - y0 / H
            part_s, part = still(sc, bmp)
            r.use_border = r.use_crop_to_border = False
            want = after[y0:y1, x0:x1]
            row.update(rect=f"{x1 - x0}x{y1 - y0}", rect_share=round((x1 - x0) * (y1 - y0) / (W * H), 4),
                       part_ms=round(part_s * 1e3, 1))
            own_s, own = own_picture(sc, bmp, x0, y0, x1, y1)
            row.update(difference(part, want), own_ms=round(own_s * 1e3, 1),
                       **{"own_" + k: v for k, v in difference(own, want).items()})
        rows.append(row)
        before = after
    raw.close()
    emit(test="parts", engine=r.engine, size=size, history=kind, same_frame_twice_identical=twice,
         steps=rows, peak_mb=peak_mb())


# ---------------------------------------------------------------- outside Blender

def encoders(ffmpeg, size, src, frames, end):
    """Each encoder on the same drawn frames, 8 times over; the first line only converts colour."""
    n = 8 * frames
    tries = [("convert only", ["-f", "null"]), ("convert only, 1 thread", ["-threads", "1", "-f", "null"])]
    for p in ("medium", "superfast", "ultrafast"):
        tries.append((f"x264 {p}", ["-c:v", "libx264", "-preset", p, "-crf", "26", "-g", "500", "-f", "mp4"]))
    tries.append(("x264 medium, 1 thread",
                  ["-c:v", "libx264", "-preset", "medium", "-crf", "26", "-g", "500", "-threads", "1", "-f", "mp4"]))
    for hw in ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf"):
        tries.append((hw, ["-c:v", hw, "-f", "mp4"]))
    rows = []
    for name, opts in tries:
        out = src + ".mp4"
        t = time.perf_counter()
        if t > end:
            rows.append({"encoder": name, "ok": False, "failed": "out of time"})
            continue
        p = subprocess.run([ffmpeg, "-v", "error", "-y", "-stream_loop", "7", "-f", "rawvideo", "-pix_fmt", "bgr24",
                            "-s", size, "-r", "30", "-i", src, "-pix_fmt", "yuv420p", *opts, out],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        t = time.perf_counter() - t
        row = {"encoder": name, "ok": p.returncode == 0}
        if p.returncode == 0:
            row.update(ms_per_frame=round(t * 1e3 / n, 2), fps=round(n / t, 1),
                       bytes=os.path.getsize(out) if os.path.exists(out) and "convert" not in name else None)
        rows.append(row)
    print(TAG + json.dumps({"test": "encode", "size": size, "frames": n, "encoders": rows}), flush=True)
    return {"test": "encode", "size": size, "frames": n, "encoders": rows}


def machine():
    """The PC, without anything that names its owner: no user, computer name, serial number or path."""
    cpu = platform.processor()
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    elif os.path.exists("/proc/cpuinfo"):
        cpu = re.search(r"model name\s*: (.*)", open("/proc/cpuinfo").read() + "\nmodel name : ?").group(1)
    return {"cpu": cpu, "threads": os.cpu_count(), "os": f"{platform.system()} {platform.release()}"}


def command(blender, args):
    if blender:
        return [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", os.path.abspath(__file__),
                "--", *args]
    return [sys.executable, os.path.abspath(__file__), *args]


def lines_of(text):
    return [json.loads(s[len(TAG):]) for s in text.splitlines() if s.startswith(TAG)]


def slices(blender, engine, size, frames, n, tmp, limit):
    n = int(n)
    env = {**os.environ, "LP_NUM_THREADS": str(max(1, os.cpu_count() // n))}    # Mesa's own threads
    t0 = time.perf_counter()
    logs = [open(os.path.join(tmp, f"log{i}.txt"), "w+") for i in range(n)]
    ps = [subprocess.Popen(command(blender, ["child", tmp, "export", engine, size, frames, str(n), str(i)]),
                           stdin=subprocess.DEVNULL, stdout=logs[i], stderr=subprocess.STDOUT, env=env)
          for i in range(n)]
    left = lambda: max(0.1, t0 + limit - time.perf_counter())      # noqa: E731
    try:
        while n > 1 and not all("ready" in open(f.name).read() for f in logs):
            if time.perf_counter() - t0 > limit or any(p.poll() is not None for p in ps):
                return {"test": "slices", "failed": "a piece never got ready"}
            time.sleep(0.02)
        t1 = time.perf_counter()
        open(os.path.join(tmp, "go"), "w").close()
        for p in ps:
            p.wait(timeout=left())
    except subprocess.TimeoutExpired:
        return {"test": "slices", "failed": f"over {limit} s"}
    finally:
        for p in ps:
            if p.poll() is None:
                p.kill()
                p.wait()
        for f in logs:
            f.close()
    got = [r for f in logs for r in lines_of(open(f.name, errors="replace").read()) if r.get("test")]
    if len(got) != n:
        return {"test": "slices", "failed": f"{n - len(got)} of {n} pieces gave no result"}
    wall = time.perf_counter() - t1 if n > 1 else got[0]["wall_s"]
    return {"test": "slices", "engine": got[0]["engine"], "size": size, "frames": int(frames), "pieces": n,
            "wall_s": round(wall, 2), "fps": round(int(frames) / wall, 3), "start_s": round(t1 - t0, 2) if n > 1 else None,
            "peak_mb_each": [r["peak_mb"] for r in got], "bytes": sum(r["bytes"] for r in got)}


def private(text):
    """The words that must never be in the result file: who is logged in, the computer's name, the home folder."""
    words = {os.environ.get(k, "") for k in ("USERNAME", "USER", "LOGNAME", "COMPUTERNAME", "HOSTNAME", "USERDOMAIN")}
    words |= {platform.node(), os.path.expanduser("~")}
    text = re.sub(r'"\w+":', "", text)          # a user called "test" or "size" is not named by our own keys
    return sorted(w for w in words if len(w) > 2 and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I))


def save(res, out):
    text = json.dumps(res, indent=1)
    assert not private(text), "the result would name this PC's owner; nothing written"
    with open(out, "w") as f:
        f.write(text)


def run(argv):
    opt = {argv[i]: argv[i + 1] for i in range(0, len(argv) - 1, 2)}
    plan, out, blender = opt.get("--plan", "oneclick"), opt["--out"], opt.get("--blender")
    beside = os.path.join(HERE, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    ffmpeg = opt.get("--ffmpeg") or (beside if os.path.isfile(beside) else None)
    end = time.perf_counter() + TOTAL_S.get(plan, 1e9)
    res = {"plan": plan, "machine": machine(), "results": []}
    for line in PLANS[plan]:
        name, *a = line.split()
        limit = round(min(LIMIT_S[plan], end - time.perf_counter()))
        if limit < 5:
            res["results"].append({"line": line, "took_s": 0, "test": name, "failed": "left out, out of time"})
            continue
        print("...", line, flush=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            t = time.perf_counter()
            if name == "slices":
                r = slices(blender, *a, tmp, limit)
            else:
                child = ["parts", "BLENDER_WORKBENCH", a[0], "3"] if name == "encode" else [name, *a]
                try:
                    p = subprocess.run(command(blender, ["child", tmp, *child]), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
                    text = p.stdout.decode(errors="replace")
                    got = [r for r in lines_of(text) if r.get("test")]
                    r = got[0] if got else {"test": name, "failed": f"exit code {p.returncode}"}
                    saving = [float(m[0]) * 60 + float(m[1]) for m in re.findall(r"\(Saving: (\d+):([\d.]+)\)", text)]
                    if saving:
                        r["saving_s"] = [min(saving), sorted(saving)[len(saving) // 2], max(saving)]
                    if not got:
                        print(text[-1500:], flush=True)         # on screen only: it can hold paths
                except subprocess.TimeoutExpired:
                    r = {"test": name, "failed": f"over {limit} s"}
                if name == "encode" and "failed" not in r:
                    r = {**(encoders(ffmpeg, a[0], os.path.join(tmp, f"frames_{a[0]}.bgr"), 4, end) if ffmpeg else
                            {"test": "encode", "failed": "no ffmpeg next to the benchmark"}), "parts": r}
            res["results"].append({"line": line, "took_s": round(time.perf_counter() - t, 1), **r})
            print(json.dumps(res["results"][-1]), flush=True)
        save(res, out)                          # after every line, so a closed window keeps what is done
    save(res, out)
    print("Done:", os.path.basename(out))
    return 0 if all("failed" not in r for r in res["results"]) else 1


def selfcheck():
    import numpy as np
    a = np.zeros((40, 50, 3), np.uint8)
    b = a.copy()
    b[33, 49, 1] = 1
    g = changed(a, b)
    assert g.shape == (3, 4) and g.sum() == 1 and g[2, 3]
    assert lines_of("Fra:1\n" + TAG + '{"test": 1}\nx') == [{"test": 1}]
    os.environ["USERNAME"] = "someone"
    assert private('{"cpu": "someone\'s"}') and not private(json.dumps(machine()).replace(platform.node(), ""))
    os.environ["USERNAME"] = "test"
    assert not private('{"test": "export"}') and private('{"gpu": "test"}')
    globals()["command"] = lambda *_: [sys.executable, "-c", "import time; time.sleep(60)"]
    TOTAL_S["smoke"] = 7                        # a PC where Blender hangs: the whole run still ends on time
    with tempfile.TemporaryDirectory() as tmp:
        t = time.perf_counter()
        assert run(["--plan", "smoke", "--out", os.path.join(tmp, "r.json")]) == 1 and time.perf_counter() - t < 15
        got = json.load(open(os.path.join(tmp, "r.json")))["results"]
        assert len(got) == len(PLANS["smoke"]) and "out of time" in got[-1]["failed"]
    print("selfcheck ok")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if argv[0] == "child":
        {"export": t_export, "parts": t_parts}[argv[2]](*argv[3:], tmp=argv[1])
        sys.stdout.flush()
        os._exit(0)                             # 5.0's and 5.3's bpy modules can crash on the way out
    sys.exit(run(argv[1:]) if argv[0] == "run" else selfcheck())
