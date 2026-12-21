"""4K time-lapse export speed: where the time goes from the click to a finished file (frozen baseline).

    <venv>/python bench/bench_video_speed.py all OUTDIR --scene SCENE.blend [--gui-exe blender.exe]
        everything below in turn, then the table (OUTDIR/baseline.md). Run it alone on the PC.
    <venv>/python bench/bench_video_speed.py case OUTDIR SECONDS (still|moving) --scene SCENE.blend
                  [--sample] [--changes] [--samples] [--geometry] [--no-gpu] [--tag NAME]
        one fresh process: a history of SECONDS (30 fps, the default 2 frames per step), Create time lapse,
        render at 4K, twice for 10 s (cold, then warm). --sample renders 5 windows of 12 frames instead of
        every frame and multiplies up. --changes also renders losslessly and counts repeated frames and
        changed 16x16 blocks. --samples times one frame at 1, 16 and 64 EEVEE samples. --geometry writes
        scene.npz for the floors. --no-gpu hides the graphics card from Blender, CUDA and Vulkan
    <venv>/python bench/bench_video_speed.py gui OUTDIR --gui-exe blender.exe --scene SCENE.blend
        the same 10 s export in a real Blender window: how long the app is frozen
    python bench/bench_video_speed.py table OUTDIR        baseline.md again from the JSON files

The history is bench_video_size's: real_dab strokes, seed 174, on the scene's two biggest meshes. The stages:
replay (Hindsight's frame handler), scene (Blender's own update after it), draw + read back (a render without
a file), encode + write (the rest of the frame), start-up (click to the first frame, less one frame), finish
(closing the file). bench_video_floors.py measures the bare limit of each.
"""
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
FPS, SIZE = 30, (3840, 2160)
WINDOWS, WINDOW = 5, 12
now = time.perf_counter


def _arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def med(v):
    v = sorted(v)
    return v[len(v) // 2] if v else None


def spread(v):
    """[lowest tenth, median, highest tenth]"""
    v = sorted(v)
    return [round(v[int(q * (len(v) - 1))], 5) for q in (.1, .5, .9)] if v else None


def save(out, name, d):
    with open(os.path.join(out, name + ".json"), "w") as f:
        json.dump(d, f, indent=1)
    print("RESULT", name, json.dumps(d)[:1500], flush=True)


# ------------------------------------------------------------------------------ in Blender
def history(scene, steps):
    import bpy
    import numpy as np
    import tests.harness as H
    from bench_video_size import real_dab, stroke
    from hindsight.bl import runtime
    H.fresh()
    if scene == "plates":           # bench_video_size's other history: it fills the picture, every stroke shows
        import bench_movie
        dab, objs = stroke, [bench_movie.grid_mesh(40_000, f"M{k}", 1.2 * k) for k in range(2)]
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.display.shading.show_shadows = sc.display.shading.show_cavity = True
        sc.world = sc.world or bpy.data.worlds.new("World")
        sc.world.color = (0.05, 0.05, 0.05)
    else:
        bpy.ops.wm.open_mainfile(filepath=scene)
        dab, objs = real_dab, sorted((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: -len(o.data.vertices))[:2]
    rng = np.random.default_rng(174)
    for k in range(steps):
        ob = objs[(k // 10) % 2]
        if k % 10 == 0:
            H.enter(ob, "SCULPT")
        dab(ob, rng)
        assert H.commit(ob) is not None
    H.enter(objs[0], "OBJECT")
    runtime.set_global(bpy.context, True)
    sc = bpy.context.scene
    sc.render.fps, sc.render.fps_base = FPS, 1.0
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = *SIZE, 100
    sc.render.use_file_extension = False
    sc.frame_start, sc.frame_end = 1, 2
    return objs


def click(sc):
    """Create time lapse with its defaults. Returns the seconds it blocked."""
    import bpy
    t = now()
    assert bpy.ops.hindsight.create_time_lapse() == {'FINISHED'}
    return now() - t


def orbit(sc):
    """The hard case: the user's own camera, turning around the model once in 30 s. It starts as a copy of
    Hindsight's camera, so both cases show the same picture on frame 1."""
    import math

    import bpy
    from mathutils import Matrix

    from hindsight.bl import movie, rigmark
    cam = sc.camera.copy()
    cam.data = sc.camera.data.copy()
    cam.animation_data_clear()
    rigmark.unmark(cam)
    cam.name = "Turntable"
    m = sc.camera.matrix_world.copy()
    pts = [o.matrix_world @ v.co for o in bpy.data.objects if o.type == "MESH" for v in o.data.vertices[:1]]
    centre = sum(pts, m.translation * 0) / len(pts)
    pivot = bpy.data.objects.new("Pivot", None)
    pivot.location = centre
    for o in (pivot, cam):
        sc.collection.objects.link(o)
    cam.parent = pivot
    cam.matrix_parent_inverse = Matrix.Translation(centre).inverted()
    cam.matrix_basis = m
    sc.hindsight.movie_camera = False       # Hindsight's camera goes, the user's stays
    sc.camera = cam
    turns = (sc.frame_end - sc.frame_start) / (30 * FPS)
    for f, a in ((sc.frame_start, 0.0), (sc.frame_end, 2 * math.pi * turns)):
        pivot.rotation_euler.z = a
        pivot.keyframe_insert("rotation_euler", index=2, frame=f)
    for fc in movie.action_fcurves(pivot.animation_data):
        for kp in fc.keyframe_points:
            kp.interpolation = 'LINEAR'


EVENTS = []


def listen():
    import bpy
    h = bpy.app.handlers
    for name in ("render_init", "render_pre", "frame_change_pre", "render_stats", "render_post", "render_write",
                 "render_complete", "render_cancel"):
        getattr(h, name).append(lambda *a, n=name: EVENTS.append((n, now(), next((x for x in a if isinstance(x, str)), ""))))
    h.frame_change_post.insert(0, lambda *a: EVENTS.append(("ours", now(), "")))
    h.frame_change_post.append(lambda *a: EVENTS.append(("ours_end", now(), "")))


def lossless(sc):
    im, ff = sc.render.image_settings, sc.render.ffmpeg
    if hasattr(im, "media_type"):
        im.media_type = 'VIDEO'
    im.file_format = 'FFMPEG'
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset, ff.audio_codec = \
        "MKV", "H264", "LOSSLESS", "REALTIME", "NONE"


def windows(sc, sample):
    f0, f1 = sc.frame_start, sc.frame_end
    if not sample:
        return [(f0, f1)]
    # odd starts, so each window holds both a step's first frame and its repeat, as the whole movie does
    return [(a, a + WINDOW - 1) for a in (f0 + 2 * int((f1 - f0 - WINDOW) * i / (WINDOWS - 1) / 2) for i in range(WINDOWS))]


def render(sc, path, wins):
    """Render the windows, one file each. Per window: seconds from the call to the first frame written, the
    time of every later frame, the time to close the file, and the stages the handlers can see."""
    import bpy
    r = {"first": [], "frame": [], "finish": [], "replay": [], "scene": [], "wall": [], "files": []}
    f0, f1 = sc.frame_start, sc.frame_end
    for i, (a, b) in enumerate(wins):
        out = path if len(wins) == 1 else f"{path[:-4]}-{i}{path[-4:]}"
        sc.frame_start, sc.frame_end, sc.render.filepath = a, b, out
        del EVENTS[:]
        t = now()
        bpy.ops.render.render(animation=True)
        end = now()
        done = [e[1] for e in EVENTS if e[0] == "render_write"]
        r["first"].append(done[0] - t)
        r["frame"] += [y - x for x, y in zip(done, done[1:])]
        r["finish"].append(end - done[-1])
        r["wall"].append(end - t)
        r["files"].append({"path": out, "frames": b - a + 1})
        pre = None
        for n, s, _ in EVENTS:
            if n == "frame_change_pre":
                pre, own = s, None
            elif n == "ours":
                own = s
            elif n == "ours_end" and own:
                r["replay"].append(s - own)
                r["scene"].append(own - pre)
    sc.frame_start, sc.frame_end = f0, f1
    return r


def check(files):
    """Frames really in each file, and decoder errors."""
    from bench_video_size import _probe
    got = errors = 0
    for f in files:
        got += _probe(f["path"]).get("frames", 0)
        errors += len(subprocess.run(["ffmpeg", "-v", "error", "-i", f["path"], "-f", "null", "-"],
                                     capture_output=True, text=True).stderr.splitlines())
    return {"frames_expected": sum(f["frames"] for f in files), "frames_written": got, "errors": errors,
            "bytes": sum(os.path.getsize(f["path"]) for f in files)}


def frames_of(path, w=SIZE[0], h=SIZE[1]):
    import numpy as np
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "yuv444p", "-"],
                         stdout=subprocess.PIPE)
    while len(buf := p.stdout.read(w * h * 3)) == w * h * 3:
        yield np.frombuffer(buf, np.uint8).reshape(3, h, w)
    p.wait()


def blocks(a, b):
    """The share of 16x16 blocks that differ at all, and by more than 2 of 255 in some pixel."""
    import numpy as np
    d = np.maximum(a, b) - np.minimum(a, b)
    d = d.max(axis=0)
    d = np.maximum.reduceat(np.maximum.reduceat(d, range(0, d.shape[0], 16), 0), range(0, d.shape[1], 16), 1)
    return float((d > 0).mean()), float((d > 2).mean())


def changes(files):
    import numpy as np
    pairs = []
    for f in files:
        last = None
        for fr in frames_of(f["path"]):
            if last is not None:
                pairs.append((0.0, 0.0) if np.array_equal(last, fr) else blocks(last, fr))
            last = fr
    new = [p for p in pairs if p[0] > 0]
    return {"pairs": len(pairs), "repeats": len(pairs) - len(new),
            **{f"{n}_{w}": (max if w == "worst" else med)([p[k] for p in new] or [0.0])
               for k, n in enumerate(("any", "visible")) for w in ("median", "worst")}}


def geometry(out, objs):
    """scene.npz: the whole scene's triangles in the camera's clip space, and what each step moves."""
    import bpy
    import numpy as np
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    pos, tri, base, first = [], [], 0, {}
    for inst in dg.object_instances:
        ob = inst.object
        if ob.type != "MESH":
            continue
        me = ob.data
        n = len(me.vertices)
        me.calc_loop_triangles()
        co = np.empty(n * 3, np.float32)
        me.vertices.foreach_get("co", co)
        t = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", t)
        m = np.array(inst.matrix_world, np.float32)
        if ob.original in objs:
            first[ob.original.name] = base
        pos.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
        tri.append(t + base)
        base += n
    cam = sc.camera
    mvp = cam.calc_matrix_camera(dg, x=SIZE[0], y=SIZE[1]) @ cam.matrix_world.inverted()
    moved, last = [], None
    for f in range(sc.frame_start, min(sc.frame_end, sc.frame_start + 2 * 150) + 1, 2):
        sc.frame_set(f)
        cur = []
        for ob in objs:
            co = np.empty(len(ob.data.vertices) * 3, np.float32)
            ob.data.attributes["position"].data.foreach_get("vector", co)
            cur.append(co.reshape(-1, 3))
        if last:
            moved.append(np.concatenate([np.flatnonzero((a != b).any(1)) + first[o.name]
                                         for a, b, o in zip(last, cur, objs)]))
        last = cur
    np.savez(os.path.join(out, "scene.npz"), pos=np.concatenate(pos), tri=np.concatenate(tri),
             mvp=np.array(mvp, np.float32), moved=np.concatenate(moved), counts=[len(m) for m in moved])
    return {"vertices": base, "triangles": int(sum(len(t) for t in tri) // 3),
            "moved_per_step": spread([len(m) for m in moved])}


def case(out, seconds, camera):
    import bpy
    steps = seconds * FPS // 2
    name = f"{seconds}s-{camera}" + ("-" + _arg("--tag") if "--tag" in sys.argv else "")
    path = os.path.join(out, name + ".mp4")
    t = now()
    objs = history(_arg("--scene"), steps)
    sc = bpy.context.scene
    sh = sc.hindsight
    d = {"seconds": seconds, "camera": camera, "steps": steps, "build_s": round(now() - t, 1),
         "blender": bpy.app.version_string, "engine": sc.render.engine, "samples": sc.eevee.taa_render_samples,
         "gpu_off": "--no-gpu" in sys.argv,
         "defaults": {k: sh.bl_rna.properties[k].default for k in ("frames_per_step", "movie_steps_per_frame", "movie_camera")}}
    listen()
    d["click_s"] = click(sc)
    if camera == "moving":
        orbit(sc)
    sample = "--sample" in sys.argv
    wins = windows(sc, sample)
    d["frames"] = sc.frame_end - sc.frame_start + 1
    d["sampled"] = sum(b - a + 1 for a, b in wins)
    try:
        d["cold"] = render(sc, path, wins)
        d["events"] = [(n, round(s - EVENTS[0][1], 4), i) for n, s, i in EVENTS[:40]]
        d["check"] = check(d["cold"]["files"])
        if seconds == 10:
            d["warm"] = render(sc, path, [(1, WINDOW)])      # same process: shaders and encoder already seen
        # the same frames without a file: draw + read back
        bare = []
        for f in range(1, d["frames"], max(1, d["frames"] // 12)):
            sc.frame_set(f)
            t = now()
            bpy.ops.render.render()
            bare.append(now() - t)
        d["no_file"] = bare
        if "--samples" in sys.argv:
            d["by_samples"] = {}
            for n in (1, 16, 64):
                sc.eevee.taa_render_samples = n
                v = []
                for _ in range(6):
                    t = now()
                    bpy.ops.render.render()
                    v.append(now() - t)
                d["by_samples"][n] = v[1:]
            sc.eevee.taa_render_samples = d["samples"]
        if "--geometry" in sys.argv:
            d["geometry"] = geometry(out, objs)
        if "--changes" in sys.argv:
            lossless(sc)
            r = render(sc, path[:-4] + "-lossless.mkv", wins)
            d["changes"] = changes(r["files"])
    except Exception as e:                  # a machine without a card: say what Blender said
        d["error"] = f"{type(e).__name__}: {e}"[:400]
    save(out, name, d)


def gui(out):
    """Inside a real Blender window: a 10 ms heartbeat while the render job runs. A gap is a frozen app."""
    import bpy
    beats, state = [], {}

    def beat():
        beats.append(now())
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
        if state.get("end"):
            frozen = [b - a for a, b in zip(beats, beats[1:]) if b - a > 0.1]
            save(out, "gui", {"blender": bpy.app.version_string, "click_s": state["click"], "frames": state["n"],
                              "export_s": state["end"] - state["start"], "frozen_s": sum(frozen),
                              "longest_s": max(frozen, default=0), "gaps_over_100ms": len(frozen),
                              "written": sum(e[0] == "render_write" for e in EVENTS)})
            os._exit(0)
        return 0.01

    def go():
        history(_arg("--scene"), 150)
        sc = bpy.context.scene
        listen()
        bpy.app.handlers.render_complete.append(lambda *a: state.update(end=now()))
        bpy.app.handlers.render_cancel.append(lambda *a: state.update(end=now()))
        bpy.context.preferences.view.render_display_type = 'NONE'
        state["click"] = click(sc)
        sc.frame_end = 60
        state["n"] = sc.frame_end - sc.frame_start + 1
        sc.render.filepath = os.path.join(out, "gui.mp4")
        del beats[:]
        bpy.app.timers.register(beat, persistent=True)
        state["start"] = now()
        with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
            print("RENDER", bpy.ops.render.render('INVOKE_DEFAULT', animation=True), flush=True)

    bpy.app.timers.register(go, first_interval=1.0, persistent=True)


# ------------------------------------------------------------------------------ outside Blender
def no_gpu_env(env):
    """Hide the card: no CUDA device, and no Vulkan driver file."""
    return {**env, "CUDA_VISIBLE_DEVICES": "-1", "VK_DRIVER_FILES": os.devnull, "VK_ICD_FILENAMES": os.devnull}


def everything(out):
    os.makedirs(out, exist_ok=True)
    me, scene = os.path.abspath(__file__), ["--scene", _arg("--scene")]

    def go(*a, env=None, exe=(sys.executable,)):
        print(">>", *a, flush=True)
        code = subprocess.run([*exe, *map(str, a)], env=env or os.environ, cwd=ROOT).returncode
        if code and a[1] == "case":         # Blender died before it could write its result: that is the result
            name = f"{a[3]}s-{a[4]}" + (f"-{a[a.index('--tag') + 1]}" if "--tag" in a else "")
            save(out, name, {"error": f"Blender crashed, exit code {code & 0xffffffff:#x}"})

    go(me, "case", out, 10, "still", *scene, "--changes", "--samples", "--geometry")
    go(me, "case", out, 10, "moving", *scene, "--changes")
    for i in range(2, 2 + int(_arg("--again", 4))):      # alternating, fresh processes: the spread
        for cam in ("still", "moving"):
            go(me, "case", out, 10, cam, *scene, "--sample", "--tag", f"run{i}")
    for cam in ("still", "moving"):
        go(me, "case", out, 10, cam, "--scene", "plates", "--sample", "--changes", "--tag", "plates")
    for s in (30, 180):
        for cam in ("still", "moving"):
            go(me, "case", out, s, cam, *scene, "--changes", *(() if "--full" in sys.argv else ("--sample",)))
    go(me, "case", out, 10, "still", *scene, "--sample", "--no-gpu", "--tag", "nogpu", env=no_gpu_env(os.environ))
    if _arg("--gui-exe"):
        import tests_ui.hs_ui as ui
        go("--window-geometry", 0, 0, 960, 540, "--no-window-focus", "--python-use-system-env", "--python", me, "--", "gui", out, *scene,
           env=ui.sandbox_env("video-speed"), exe=(_arg("--gui-exe"),))
    go(os.path.join(HERE, "bench_video_floors.py"), out)
    table(out)


def totals(d):
    """One export in seconds, by stage. A sampled case is its start-up plus frames x the mean frame."""
    c, n = d["cold"], d["frames"]
    mean = lambda v: sum(v) / len(v) if v else 0.0  # noqa: E731
    frame, bare, own, scene = mean(c["frame"]), mean(d["no_file"]), mean(c["replay"]), mean(c["scene"])
    start = d["click_s"] + c["first"][0] - frame
    t = {"total": start + n * frame + c["finish"][-1], "start-up": start, "replay": n * own, "scene": n * scene,
         "draw + read back": n * bare, "encode + write": n * (frame - bare - own - scene), "finish": c["finish"][-1]}
    if d["sampled"] == n:
        t["total"] = d["click_s"] + sum(c["wall"])
    return t


def table(out):
    got = {os.path.basename(p)[:-5]: json.load(open(p)) for p in glob.glob(os.path.join(out, "*.json"))}
    cases = [(f"{s} s{tag.replace('-', ', ')}", cam, got.get(f"{s}s-{cam}{tag}"))
             for s, tag in ((10, ""), (30, ""), (180, ""), (10, "-plates")) for cam in ("still", "moving")]
    cases = [c for c in cases if c[2]]
    fl = got.get("floors", {})
    g, enc = fl.get("graphics", {}), fl.get("encode", {})
    L = ["# 4K time-lapse export: the baseline", ""]
    for _, _, d in cases[:1]:
        L += [f"Blender {d['blender']}, {d['engine']} at {d['samples']} samples, {SIZE[0]}x{SIZE[1]}, {FPS} fps. Defaults: "
              f"{d['defaults']['frames_per_step']} frames per step, {d['defaults']['movie_steps_per_frame']} step per frame, "
              f"Hindsight's own camera (still) {'on' if d['defaults']['movie_camera'] else 'off'}; the frame rate is the "
              "scene's own (24 in a new Blender file).", ""]
    names = ("total", "start-up", "replay", "scene", "draw + read back", "encode + write", "finish")
    L += ["## Today's export, seconds", "", "| Video | Camera | Frames | Rendered | " + " | ".join(names) + " | Frames/s |",
          "|---|---|---|---|" + "---|" * (len(names) + 1)]
    for s, cam, d in cases:
        if "no_file" not in d:
            L.append(f"| {s} | {cam} | failed: {d['error'][:90]} |")
            continue
        t = totals(d)
        L.append(f"| {s} | {cam} | {d['frames']} | {'all' if d['sampled'] == d['frames'] else str(d['sampled']) + ' (rest estimated)'} | "
                 + " | ".join(f"{t[n]:.2f}" for n in names) + f" | {d['frames'] / t['total']:.2f} |")
    L += ["", "## Pictures and errors", "",
          "| Video | Camera | Frames expected | Written | Errors | MB | Pairs compared | Exact repeats | Blocks changed, median / worst "
          "| Visibly (over 2 of 255), median / worst |", "|" + "---|" * 10]
    for s, cam, d in cases:
        k, c = d.get("check"), d.get("changes")
        if k and c:
            L.append(f"| {s} | {cam} | {k['frames_expected']} | {k['frames_written']} | {k['errors'] + ('error' in d)} | {k['bytes'] / 1e6:.2f} | "
                     f"{c['pairs']} | {c['repeats']} | {c['any_median']:.1%} / {c['any_worst']:.1%} | "
                     f"{c['visible_median']:.1%} / {c['visible_worst']:.1%} |")
    runs = {cam: [v for k, v in sorted(got.items()) if k.startswith(f"10s-{cam}") and not k.endswith(("nogpu", "plates")) and "cold" in v and "no_file" in v]
            for cam in ("still", "moving")}
    L += ["", "## Click to the first finished frame, and spread over fresh processes", "",
          "| Camera | Runs | Create time lapse, s | First frame, cold, s | First frame, warm, s | A later frame, s (each run's median) |",
          "|" + "---|" * 6]
    for cam, v in runs.items():
        rng = lambda x: f"{med(x):.2f} ({min(x):.2f} to {max(x):.2f})" if x else "-"  # noqa: E731
        L.append(f"| {cam} | {len(v)} | {rng([d['click_s'] for d in v])} | {rng([d['cold']['first'][0] for d in v])} | "
                 f"{rng([d['warm']['first'][0] for d in v if 'warm' in d])} | {rng([med(d['cold']['frame']) for d in v])} |")
    u = got.get("gui")
    if u:
        L += ["", f"In a real window (Blender {u['blender']}, {u['frames']} frames, {u['written']} written): export {u['export_s']:.1f} s, app frozen "
              f"{u['frozen_s']:.1f} s of it ({u['frozen_s'] / u['export_s']:.0%}, {u['gaps_over_100ms']} gaps over 0.1 s, longest "
              f"{u['longest_s']:.2f} s), after {u['click_s']:.2f} s frozen in the Create time lapse click."]
    no = got.get("10s-still-nogpu")
    if no:
        L += ["", "Without the graphics card (--no-gpu): " + (no.get("error") or f"{med(no['cold']['frame']):.2f} s a frame, "
              f"{no['check']['frames_written']} of {no['check']['frames_expected']} frames written")]
    first = got.get("10s-still", {})
    L += ["", "## The bare limit of each stage", "", "| Stage | Fastest | Median | Slowest |", "|---|---|---|---|"]
    rows = [(f"{k} ({g.get('card')})" if k == "draw_ms_1x" else k, v) for k, v in g.items() if k.endswith(("x", "ram", "rgba8", "size", "only", "buffer"))]
    rows += [(f"{k}, frames/s", v["fps"]) for k, v in enc.items() if isinstance(v, dict)]
    rows += [(f"{k}, s to open and code 60 frames", v["first_60_s"]) for k, v in enc.items() if isinstance(v, dict)]
    rows += [(f"EEVEE frame at {n} samples, ms", [1000 * x for x in (min(v), med(v), max(v))]) for n, v in first.get("by_samples", {}).items()]
    rows += [(k, v) for k, v in fl.get("write", {}).items()]
    L += [f"| {k} | {v[0]:.3g} | {v[1]:.3g} | {v[2]:.3g} |" for k, v in rows if isinstance(v, list)]
    L += [f"\n{k}: {v['error']}" for k, v in fl.items() if isinstance(v, dict) and "error" in v]
    if g and "error" not in g:
        L.append(f"\nThe scene: {g['vertices']:,} vertices, {g['triangles']:,} triangles; a step moves up to {g['moved_worst_step']:,} vertices. "
                 f"The flat picture covers {g['draw_covers']:.0%} of the frame; OpenGL errors: {g['gl_errors']}.")
        L += arithmetic(cases, g, enc, first)
    notes = os.path.join(out, "notes.md")
    if os.path.exists(notes):
        L += ["", open(notes, encoding="utf-8").read()]
    open(os.path.join(out, "baseline.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


def arithmetic(cases, g, enc, first):
    """What each stage alone would take at its limit, against the target. Under 1 fits; the stages can overlap, so
    each one has to fit by itself, and all of them together if they can't."""
    ms = {"draw, flat": g["draw_ms_1x"][1], "read back, 8-bit RGBA": g["read_ms_rgba8"][1], "read back, NV12": g["read_ms_nv12_size"][1],
          "update moved vertices": g["update_ms_moved_only"][1]}
    for n, v in first.get("by_samples", {}).items():
        ms[f"draw + read back, EEVEE at {n} samples"] = 1000 * med(v)
    for k, v in enc.items():
        if isinstance(v, dict) and k in ("nvenc_p1_card_memory", "nvenc_p1_ram", "x264_ultrafast"):
            ms[f"encode whole frames, {k}"] = 1000 / v["fps"][1]
    goal = {10: .3, 30: 1.0, 180: 5.0}
    L = ["", "## Arithmetic: stage limit against the target", "",
         "Seconds for the whole video at each stage's median limit, and how many times too slow that is (1.0 or less fits). "
         "Still: only the distinct pictures (the frames less the exact repeats). Moving: every frame.", "",
         "| Stage at its limit | ms each | " + " | ".join(f"{s} {c} (target {goal[d['seconds']]:g} s)" for s, c, d in cases) + " |",
         "|" + "---|" * (2 + len(cases))]
    for k, v in ms.items():
        cells = []
        for s, cam, d in cases:
            c = d.get("changes") or {"repeats": 0, "pairs": 1}
            n = d["frames"] * (1 - c["repeats"] / c["pairs"])
            cells.append(f"{n * v / 1000:.2f} s, x{n * v / 1000 / goal[d['seconds']]:.1f}")
        L.append(f"| {k} | {v:.3g} | " + " | ".join(cells) + " |")
    return L


def selftest():
    """The counting, on made-up frames and times: python bench/bench_video_speed.py selftest"""
    from types import SimpleNamespace

    import numpy as np
    a = np.zeros((3, 2160, 3840), np.uint8)
    b = a.copy()
    b[1, 0, 0], b[2, 2159, 3839] = 1, 9             # one faint block, one visible block, of 240 x 135
    assert blocks(a, a) == (0.0, 0.0)
    assert blocks(a, b) == (2 / 32400, 1 / 32400)
    wins = windows(SimpleNamespace(frame_start=1, frame_end=5401), True)
    assert len(wins) == WINDOWS and wins[0][0] == 1 and all(s % 2 and e - s + 1 == WINDOW and e <= 5401 for s, e in wins), wins
    d = {"frames": 100, "sampled": 10, "click_s": 1.0, "no_file": [.5],
         "cold": {"first": [3.0], "frame": [1.0] * 9, "finish": [.25], "replay": [.1], "scene": [.1], "wall": [12.25]}}
    t = totals(d)
    assert abs(t["total"] - (3 + 100 + .25)) < 1e-9 and abs(t["total"] - sum(v for k, v in t.items() if k != "total")) < 1e-9, t
    print("ok")


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    out = os.path.abspath(a[1]) if len(a) > 1 else ""
    if a[0] == "selftest":
        selftest()
    elif a[0] == "case":
        case(out, int(a[2]), a[3])
    else:
        {"all": everything, "gui": gui, "table": table}[a[0]](out)
