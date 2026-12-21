"""#174: Create time lapse sets a compact video output, so the movie is small enough not to worry about.

The owner's budgets for a ~3 minute time lapse: at most 10 MB at 720p, 50 MB at 1080p and 100 MB at 4K
(bench/bench_video_size.py measures the real 3 minutes: 9.7 and 1.4 MB at 1080p, 30.7 and 4.2 MB at 4K, Blender default and
ours, R109). Here: the settings
Create time lapse leaves on the scene, and short time lapses rendered with them at 720p, 1080p and 4K, which must
stay within each budget's bytes per second and look close to a lossless render of the same frames.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import json
import shutil
import subprocess
import tempfile

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import runtime

C = bpy.context
BUDGET_720P = 10e6 / 180         # bytes per second: 10 MB for 3 minutes
BUDGET_1080P = 50e6 / 180
BUDGET_4K = 100e6 / 180
SSIM_FLOOR = 0.99                # luma SSIM against the lossless render (0.9955 measured with CRF 26)
# Blender's own FFmpeg Video output (4.2 to 5.3): the "before" of R097
BLENDER_DEFAULT = {"format": "MKV", "codec": "H264", "constant_rate_factor": "MEDIUM", "ffmpeg_preset": "GOOD",
                   "gopsize": 18, "use_max_b_frames": False}
SHARE_OF_BEFORE = 0.4            # at most this share of the default video (0.25 measured)
TMP = tempfile.mkdtemp(prefix="hs_video_")


def _offered(prop):
    return {i.identifier for i in bpy.types.FFmpegSettings.bl_rna.properties[prop].enum_items}


def bump(ob, rng, share=0.01, height=0.03):
    """A smooth brush dab: lift the vertices near a random one along their normals."""
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32)
    me.attributes["position"].data.foreach_get("vector", co)
    co = co.reshape(-1, 3)
    nrm = co / np.linalg.norm(co, axis=1, keepdims=True)
    c = nrm[rng.integers(n)]
    r = (4 * share) ** 0.5           # a cap holding `share` of a unit sphere's surface
    d = np.linalg.norm(nrm - c, axis=1)
    m = d < r
    co[m] += nrm[m] * (height * (0.5 + 0.5 * np.cos(np.pi * d[m] / r)))[:, None]
    me.attributes["position"].data.foreach_set("vector", co.reshape(-1))
    me.update()


def time_lapse(steps):
    H.fresh()
    ob = H.make_mesh(20_000, "Model")
    H.enter(ob, "SCULPT")
    rng = np.random.default_rng(174)
    for _ in range(steps):
        bump(ob, rng)
        assert H.commit(ob) is not None
    H.enter(ob, "OBJECT")
    runtime.set_global(C, True)
    sc = C.scene
    sc.render.fps, sc.render.fps_base = 30, 1.0
    sc.frame_start = sc.frame_end = 1
    sc.hindsight.frames_per_step = 1
    assert bpy.ops.hindsight.create_time_lapse() == {'FINISHED'}
    return sc


def test_create_time_lapse_sets_the_compact_video():
    sc = time_lapse(3)
    im, ff = sc.render.image_settings, sc.render.ffmpeg
    assert getattr(im, "media_type", "VIDEO") == "VIDEO" and im.file_format == "FFMPEG", im.file_format
    got = {k: getattr(ff, k) for k in ("format", "codec", "audio_codec", "gopsize", "ffmpeg_preset")}
    # H.264 everywhere: smaller than H.265 on time lapses (R099) and it plays in every player
    assert got == {"format": "MPEG4", "codec": "H264", "audio_codec": "NONE", "gopsize": 500,
                   "ffmpeg_preset": "GOOD"}, got
    assert im.color_depth == "8", im.color_depth        # 8-bit 4:2:0 plays everywhere
    if "CUSTOM" in _offered("constant_rate_factor"):    # 5.1+
        assert (ff.constant_rate_factor, ff.custom_constant_rate_factor) == ("CUSTOM", 26), ff.constant_rate_factor
    else:                                               # 4.2 and 5.0: Blender's LOW is CRF 26
        assert ff.constant_rate_factor == "LOW", ff.constant_rate_factor


def _ssim(dist, ref):
    out = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-i", dist, "-i", ref, "-lavfi",
                          "[0:v]format=yuv420p[d];[1:v]format=yuv420p[r];[d][r]ssim", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    line = [s for s in out.splitlines() if "SSIM Y:" in s][-1]
    return float(line.split("Y:")[1].split()[0])


def _render_clip(steps, width, height, with_before):
    """Render a time lapse with Create time lapse's output at width x height (Workbench), plus a lossless render of the
    same frames; return (sc, small, ref, before) with `before` None unless asked for."""
    sc = time_lapse(steps)
    sc.render.engine = "BLENDER_WORKBENCH"     # Cycles on the CPU took over 20 minutes here; 5.3's module
    sc.display.shading.show_shadows = sc.display.shading.show_cavity = True    # crashes at exit after it (139)
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = width, height, 100
    sc.render.use_file_extension = False
    small = os.path.join(TMP, f"small{height}.mp4")
    sc.render.filepath = small
    bpy.ops.render.render(animation=True)
    ff = sc.render.ffmpeg
    before = None
    if with_before:
        for k, v in BLENDER_DEFAULT.items():     # what the output was before #174
            setattr(ff, k, v)
        before = os.path.join(TMP, f"before{height}.mkv")
        sc.render.filepath = before
        bpy.ops.render.render(animation=True)
    ff.format, ff.codec, ff.constant_rate_factor, ff.ffmpeg_preset = "MKV", "H264", "LOSSLESS", "REALTIME"
    ref = os.path.join(TMP, f"ref{height}.mkv")
    sc.render.filepath = ref
    bpy.ops.render.render(animation=True)
    return sc, small, ref, before


def _check_clip(sc, small, ref, budget):
    seconds = (sc.frame_end - sc.frame_start + 1) / 30
    size = os.path.getsize(small)
    print(json.dumps({"bytes": size, "budget": round(budget * seconds), "seconds": round(seconds, 2)}))
    assert size <= budget * seconds, (size, budget * seconds)
    if shutil.which("ffmpeg") is None:
        print("SKIP the quality floor: no ffmpeg on PATH")
        return
    s = _ssim(small, ref)
    print(json.dumps({"ssim_y": s}))
    assert s >= SSIM_FLOOR, (s, SSIM_FLOOR)


def test_a_720p_time_lapse_stays_within_the_budget_and_looks_right():
    sc, small, ref, before = _render_clip(150, 1280, 720, True)
    was = os.path.getsize(before)
    print(json.dumps({"before": was}))
    assert os.path.getsize(small) <= was * SHARE_OF_BEFORE, (os.path.getsize(small), was, SHARE_OF_BEFORE)
    _check_clip(sc, small, ref, BUDGET_720P)


def test_a_1080p_and_a_4k_time_lapse_stay_within_their_budgets_and_look_right():
    for steps, w, h, budget in ((60, 1920, 1080, BUDGET_1080P), (30, 3840, 2160, BUDGET_4K)):
        _check_clip(*_render_clip(steps, w, h, False)[:3], budget)


def _scene_at(w, h, frames, fps=30):
    sc = C.scene
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
    sc.render.fps, sc.render.fps_base = fps, 1.0
    sc.frame_start, sc.frame_end = 1, frames
    return sc


def test_the_budget_follows_the_resolution_and_the_length():
    """#174 (decision 28, as for Unity): a miss is told, so the budget is known per resolution tier and per second."""
    from hindsight.bl import movie
    H.fresh()
    for (w, h), mb in (((1280, 720), 10), ((1920, 1080), 50), ((3840, 2160), 100), ((854, 480), 10)):
        assert movie.video_budget(_scene_at(w, h, 5400)) == mb * 1e6, (w, h)
    assert movie.video_budget(_scene_at(1280, 720, 2700)) == 5e6      # half the frames, half the bytes
    sc = _scene_at(1920, 1080, 5400)
    sc.render.resolution_percentage = 50                              # 960x540: the 720p budget
    assert movie.video_budget(sc) == 10e6
    assert movie.video_budget(_scene_at(1080, 1920, 5400)) == 50e6    # a phone's 1080p is 1080p
    sc = _scene_at(1280, 720, 5400)
    sc.frame_step = 2                                                 # every other frame: half the movie
    assert movie.video_budget(sc) == 5e6


def _render_and_read_the_log(sc, **kw):
    """Render through Blender's own operator; return the lines Hindsight put in the console meanwhile."""
    from hindsight.bl import log, movie
    if bpy.app.timers.is_registered(movie._tell):
        bpy.app.timers.unregister(movie._tell)
    before = len(log._LINES)
    bpy.ops.render.render(**kw)
    return list(log._LINES)[before:], bpy.app.timers.is_registered(movie._tell)


def test_every_render_of_a_time_lapse_over_its_budget_tells_the_user():
    """#174: a miss is never silent. Only a movie just rendered, of a time lapse, is measured."""
    sc = time_lapse(3)
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 160, 90, 100
    sc.render.filepath = os.path.join(TMP, "budget") + os.sep       # Blender names the file, as by default
    assert _render_and_read_the_log(sc, animation=True) == ([], False), "a tiny clip is within its budget"
    [name] = os.listdir(sc.render.filepath)
    sc.render.fps = 4000            # 4 frames in a millisecond: 10 MB for 3 minutes is 56 bytes for these
    for _ in range(2):              # every time, not only the first
        lines, popup = _render_and_read_the_log(sc, animation=True)
        size = os.path.getsize(os.path.join(sc.render.filepath, name))
        assert len(lines) == 1 and popup, (lines, popup)
        assert f"{size / 1e6:.2f} MB" in lines[0] and "over its budget" in lines[0] and "90p" in lines[0], lines
    assert _render_and_read_the_log(sc) == ([], False), "a still wrote no movie: the old file isn't measured again"
    sc.hindsight.movie_mode = False
    sc.camera = bpy.data.objects.new("Mine", bpy.data.cameras.new("Mine"))      # the time lapse's went with Movie Mode
    sc.collection.objects.link(sc.camera)
    assert _render_and_read_the_log(sc, animation=True) == ([], False), "the user's own animation has no budget"


def test_a_movie_that_cannot_be_measured_is_reported_too():
    sc = time_lapse(3)
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 160, 90, 100
    sc.render.filepath = os.path.join(TMP, "moved") + os.sep

    def rename(scene, *_a):         # the output path changes under the render, so the movie isn't where it says
        scene.render.filepath = os.path.join(TMP, "elsewhere") + os.sep
    bpy.app.handlers.render_complete.insert(0, rename)
    try:
        lines, _popup = _render_and_read_the_log(sc, animation=True)
    finally:
        bpy.app.handlers.render_complete.remove(rename)
    assert len(lines) == 1 and "could not be checked" in lines[0], lines


if __name__ == "__main__":
    H.run(test_create_time_lapse_sets_the_compact_video)
    H.run(test_a_720p_time_lapse_stays_within_the_budget_and_looks_right)
    H.run(test_a_1080p_and_a_4k_time_lapse_stay_within_their_budgets_and_look_right)
    H.run(test_the_budget_follows_the_resolution_and_the_length)
    H.run(test_every_render_of_a_time_lapse_over_its_budget_tells_the_user)
    H.run(test_a_movie_that_cannot_be_measured_is_reported_too)
    shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
