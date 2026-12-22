"""What one 4K time-lapse frame costs to draw, by every way Blender offers, and how each picture compares
with today's. Needs a real window (draw_view3d has none in the background):

  python bench/bench_video_draw.py OUT --blender blender.exe --scene file.blend [--steps 150] [--n 12]

Writes OUT/draw.json (after every stage, so a crash keeps what was measured) and the pictures.
"""
import ctypes
import json
import os
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import bench_video_speed as V  # noqa: E402

W, H = V.SIZE
now, _arg = time.perf_counter, V._arg
D = {"stages": {}}


def stats(v):
    v = sorted(v)
    return {"n": len(v), "min": round(v[0] * 1000, 2), "median": round(V.med(v) * 1000, 2), "max": round(v[-1] * 1000, 2)}


def ram():
    """This process's private memory, GB."""
    c = (ctypes.c_size_t * 10)()
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()), ctypes.byref(c), ctypes.sizeof(c))
    return c[9] / 2**30         # PrivateUsage


class Stage:
    """Times by name, with the card's load and memory sampled five times a second."""
    def __init__(self, out, name):
        self.out, self.name, self.t, self.ram = out, name, {}, 0

    def __enter__(self):
        self.f = open(os.path.join(self.out, "smi.txt"), "w+")
        self.p = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits",
                                   "-lms", "200"], stdout=self.f, creationflags=0x08000000)
        return self

    def clock(self, what, f, *a, **k):
        t = now()
        r = f(*a, **k)
        self.t.setdefault(what, []).append(now() - t)
        self.ram = max(self.ram, ram())
        return r

    def __exit__(self, et, e, tb):
        self.p.kill()
        self.p.wait()
        self.f.seek(0)
        s = [tuple(map(int, x.split(","))) for x in self.f.read().splitlines() if x.count(",") == 1 and x[-1:].isdigit()]
        self.f.close()
        d = {k: {"cold": round(v[0] * 1000, 2), "warm": stats(v[1:] or v)} for k, v in self.t.items()}
        d.update(ram_gb=round(self.ram, 2), gpu_load=V.med([a for a, _ in s]), gpu_load_max=max([a for a, _ in s], default=None),
                 vram_mb=max([b for _, b in s], default=None))
        if et:
            d["error"] = f"{et.__name__}: {e}"[:300]
            traceback.print_exc()
        D["stages"][self.name] = d
        with open(os.path.join(self.out, "draw.json"), "w") as f:
            json.dump(D, f, indent=1)
        print("STAGE", self.name, json.dumps(d), flush=True)
        return et is not None and issubclass(et, Exception)


def png(path, a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{a.shape[1]}x{a.shape[0]}",
                    "-i", "-", "-vf", "vflip,format=rgb24", path], input=a.tobytes(), check=True)


def run(out):
    import bpy
    import gpu
    import numpy as np
    from mathutils import Matrix
    steps, n = int(_arg("--steps", 150)), int(_arg("--n", 12))
    objs = V.history(_arg("--scene"), steps)
    sc = bpy.context.scene
    D["click_s"] = V.click(sc)
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    v3d, region = area.spaces.active, next(r for r in area.regions if r.type == "WINDOW")
    v3d.overlay.show_overlays = v3d.show_gizmo = False
    layer, eevee, today = win.view_layer, sc.eevee, sc.render.engine
    D.update(blender=bpy.app.version_string, backend=gpu.platform.backend_type_get(), card=gpu.platform.renderer_get(),
             engine=today, samples=eevee.taa_render_samples, steps=steps, frames=sc.frame_end - sc.frame_start + 1,
             view=sc.view_settings.view_transform, scene=os.path.basename(_arg("--scene")),
             viewport_differs=[o.name for o in bpy.data.objects if o.hide_render != o.hide_viewport or any(
                 m.show_render != m.show_viewport for m in o.modifiers)][:20])
    eevee.use_taa_reprojection = False

    def offscreen(kind, w=W, h=H, samples=None, box=None):
        """(draw, read) for one way of drawing; box = (x, y) of a w by h piece of the full picture."""
        ofs, px = gpu.types.GPUOffScreen(w, h, format="RGBA8"), np.empty((h, w, 4), np.uint8)
        buf, dot = gpu.types.Buffer("UBYTE", (h, w, 4), px), gpu.types.Buffer("UBYTE", (1, 1, 4))

        def draw():
            v3d.shading.type = kind
            if samples:
                eevee.taa_samples = samples
            cam = sc.camera
            proj = cam.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(), x=W, y=H)
            if box:
                sx, sy = W / w, H / h
                proj = Matrix(((sx, 0, 0, sx - 1 - 2 * box[0] / w), (0, sy, 0, sy - 1 - 2 * box[1] / h),
                               (0, 0, 1, 0), (0, 0, 0, 1))) @ proj
            ofs.draw_view3d(sc, layer, v3d, region, cam.matrix_world.inverted(), proj, do_color_management=True)
            with ofs.bind():                    # one pixel back, so the card has really finished
                gpu.state.active_framebuffer_get().read_color(0, 0, 1, 1, 4, 0, "UBYTE", data=dot)

        def read():
            with ofs.bind():
                gpu.state.active_framebuffer_get().read_color(0, 0, w, h, 4, 0, "UBYTE", data=buf)
            return px
        return draw, read, ofs

    # every step's picture: exact repeats and the share that changes, drawn by the fast ways
    seen = {}
    for kind in ("SOLID", "RENDERED"):
        with Stage(out, "scan_" + kind) as s:
            draw, read, ofs = offscreen(kind, samples=int(_arg("--scan-samples", 16)))
            last, pairs = None, []
            for f in range(sc.frame_start, sc.frame_end + 1):
                s.clock("frame_set", sc.frame_set, f)
                s.clock("draw", draw)
                a = s.clock("read", read)[..., :3].copy()
                if last is not None:
                    same = np.array_equal(a, last)
                    box = None
                    if not same:
                        d = (np.maximum(a, last) - np.minimum(a, last)).max(2) > 2
                        ys, xs = np.nonzero(d.any(1))[0], np.nonzero(d.any(0))[0]
                        box = [int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1] if len(xs) else None
                    pairs.append((f, *((0.0, 0.0) if same else V.blocks(a.transpose(2, 0, 1), last.transpose(2, 0, 1))), box))
                last = a
            ofs.free()
            seen[kind] = new = [p for p in pairs if p[1] > 0]
            D["change_" + kind] = {
                "pairs": len(pairs), "exact_repeats": len(pairs) - len(new), "any": V.spread([p[1] for p in new]),
                "visible": V.spread([p[2] for p in new]), "worst_visible": max([p[2] for p in new], default=0),
                "box_share": V.spread([(p[3][2] - p[3][0]) * (p[3][3] - p[3][1]) / W / H for p in new if p[3]])}
            print("CHANGE", kind, D["change_" + kind], flush=True)
    vis = [p for p in seen.get("RENDERED") or seen["SOLID"] if p[3]]
    vis = [vis[int(i * (len(vis) - 1) / (n - 1))] for i in range(n)]      # n visible steps spread over the video
    fr = [p[0] for p in vis]
    keep = {fr[0], fr[n // 2], fr[-1]}                      # three pictures each to look at and score
    D["picked"] = fr

    def final(name, frames=fr, **ims):
        with Stage(out, name) as s:
            for f in frames:
                s.clock("frame_set", sc.frame_set, f)
                s.clock("draw_and_read", bpy.ops.render.render)
                if f in keep:
                    im = sc.render.image_settings
                    if hasattr(im, "media_type"):
                        im.media_type = "IMAGE"
                    im.file_format, im.color_mode, im.color_depth = "PNG", "RGB", "8"
                    bpy.data.images["Render Result"].save_render(os.path.join(out, f"{name}-{f}.png"), scene=sc)
                    V_restore()

    im0 = {k: getattr(sc.render.image_settings, k) for k in ("media_type", "file_format", "color_mode") if hasattr(sc.render.image_settings, k)}

    def V_restore():
        for k, v in im0.items():
            setattr(sc.render.image_settings, k, v)

    def fast(name, kind, **k):
        with Stage(out, name) as s:
            draw, read, ofs = offscreen(kind, **k)
            for f in fr:
                s.clock("frame_set", sc.frame_set, f)
                s.clock("draw", draw)
                a = s.clock("read", read)
                if f in keep:
                    png(os.path.join(out, f"{name}-{f}.png"), a)
            ofs.free()

    final("today")
    final("today_again", fr[:4] + [f for f in fr[4:] if f in keep])       # how far today's export is from itself
    for k in (1, 16, D["samples"]):
        fast(f"view_rendered_{k}", "RENDERED", samples=k)
    fast("view_solid", "SOLID")
    fast("view_material", "MATERIAL", samples=16)

    # only the changed area, everything else as in the full picture: Blender's border render, and a cropped view
    def areas(name, make):
        with Stage(out, name) as s:
            for f, _, _, (x0, y0, x1, y1) in vis:
                x0, y0 = x0 // 64 * 64, y0 // 64 * 64
                w, h = min(W, -(-x1 // 64) * 64) - x0, min(H, -(-y1 // 64) * 64) - y0
                s.clock("frame_set", sc.frame_set, f)
                a = make(s, x0, y0, w, h, f)
                if f in keep and a is not None:
                    png(os.path.join(out, f"{name}-{f}.png"), a)
                D.setdefault("boxes", {})[f] = [x0, y0, w, h]

    def view_area(s, x, y, w, h, f):
        draw, read, ofs = offscreen("RENDERED", w, h, D["samples"], (x, y))
        s.clock("draw", draw)
        a = s.clock("read", read).copy()
        ofs.free()
        return a

    def border(s, x, y, w, h, f):
        r = sc.render
        r.use_border = r.use_crop_to_border = True
        r.border_min_x, r.border_max_x, r.border_min_y, r.border_max_y = x / W, (x + w) / W, y / H, (y + h) / H
        s.clock("draw_and_read", bpy.ops.render.render)
        if f in keep:
            r.image_settings.media_type = "IMAGE"
            r.image_settings.file_format = "PNG"
            bpy.data.images["Render Result"].save_render(os.path.join(out, f"today_area-{f}.png"), scene=sc)
            V_restore()
        r.use_border = r.use_crop_to_border = False

    areas("view_area", view_area)
    areas("today_area", border)
    sc.render.engine = "BLENDER_WORKBENCH"
    final("workbench_final")
    sc.render.engine = today

    # the real export of the same kind of frames, as the user runs it, and with Blender's own persistent data
    V.listen()
    for keepdata in (False, True):
        with Stage(out, f"export_persistent_{keepdata}") as s:
            sc.render.use_persistent_data = keepdata
            r = s.clock("all", V.render, sc, os.path.join(out, f"export{int(keepdata)}.mp4"), [(fr[0], fr[0] + 15)])
            D[f"export_{keepdata}"] = {"first": r["first"], "frame": stats(r["frame"]), "finish": r["finish"],
                                       "saving": [e[2] for e in V.EVENTS if "aving" in e[2]][:16]}
            print("EXPORT", keepdata, D[f"export_{keepdata}"], flush=True)
    sc.render.use_persistent_data = False

    with Stage(out, "object_only") as s:            # the changed object alone: every other mesh hidden
        for o in layer.objects:
            if o.type == "MESH" and o not in objs:
                o.hide_set(True)
        for kind, k in (("RENDERED", D["samples"]), ("SOLID", None)):
            draw, read, ofs = offscreen(kind, samples=k)
            for f in fr:
                sc.frame_set(f)
                s.clock("draw_" + kind, draw)
                if f in keep:
                    png(os.path.join(out, f"object_{kind}-{f}.png"), read())
            ofs.free()
        for o in layer.objects:
            o.hide_set(False)

    # the app while the normal export runs as a job: a gap between 10 ms beats is a frozen window
    beats, end = [], []
    del V.EVENTS[:]
    for h in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        h.append(lambda *a: end.append(now()))
    bpy.context.preferences.view.render_display_type = "NONE"
    sc.frame_start, sc.frame_end, sc.render.filepath = fr[0], fr[0] + 15, os.path.join(out, "job.mp4")

    def beat():
        beats.append(now())
        area.tag_redraw()
        if end:
            g = sorted(b - a for a, b in zip(beats, beats[1:]))
            D["freeze"] = {"export_s": end[0] - beats[0], "frozen_s": sum(x for x in g if x > .1), "longest_s": g[-1],
                           "gaps": sum(x > .1 for x in g), "slowest_1_in_100_ms": g[int(.99 * (len(g) - 1))] * 1000}
            print("FREEZE", D["freeze"], flush=True)
            finish(out)
        return 0.01
    bpy.app.timers.register(beat, persistent=True)
    with bpy.context.temp_override(window=win):
        bpy.ops.render.render("INVOKE_DEFAULT", animation=True)


def finish(out):
    with open(os.path.join(out, "draw.json"), "w") as f:
        json.dump(D, f, indent=1)
    print("DRAWDONE", flush=True)
    os._exit(0)


def start():
    try:
        run(sys.argv[sys.argv.index("--") + 1])
    except Exception:
        traceback.print_exc()
        finish(sys.argv[sys.argv.index("--") + 1])


if __name__ == "__main__":
    if "--" in sys.argv:
        import bpy
        bpy.app.timers.register(start, first_interval=1.0, persistent=True)
    else:
        import tests_ui.hs_ui as ui
        o = os.path.abspath(sys.argv[1])
        os.makedirs(o, exist_ok=True)
        sys.exit(subprocess.run([_arg("--blender"), "--window-geometry", "0", "0", "960", "540", "--no-window-focus",
                                 "--python-use-system-env", "--python", os.path.abspath(__file__), "--", o, *sys.argv[2:]],
                                env=ui.sandbox_env("video-draw"), timeout=1400).returncode)
