"""Hurried sculptor 3: Movie Mode on and off beside the user's own camera and lights, a time lapse, reopening unsaved."""
import bpy

import common as C
import hands as H


def own():
    sc = bpy.context.scene
    return (sc.camera and sc.camera.name, sc.frame_start, sc.frame_end, sc.frame_current, sc.render.filepath,
            sorted((o.name, o.type, tuple(round(v, 4) for r in o.matrix_world for v in r), o.hide_render,
                    o.hide_viewport) for o in sc.objects if o.type in {"CAMERA", "LIGHT"}))


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    C.fresh_sphere(d)
    with d.override():
        bpy.ops.object.light_add(type="AREA", location=(3, -3, 4))
        bpy.context.object.name = "My lamp"
        bpy.ops.object.camera_add(location=(0, -8, 1), rotation=(1.45, 0, 0))
        bpy.context.object.name = "My camera"
        bpy.context.scene.camera = bpy.context.object
        bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 1.0
    m = d.console_mark()
    for k in range(6):
        yield from C.real_stroke(d, k)
    before, end, sh = own(), H.h(), bpy.context.scene.hindsight
    path = H.PATH(d, "hands3.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    for n in range(3):
        for on in (True, False):
            d.log("toggle", n, on, "global", sh.use_global)
            sh.movie_mode = on
            yield 0.4
            d.log("PROBE", n, on, "camera", bpy.context.scene.camera, "remembered", sh.movie_user_camera,
                  [o.name for o in bpy.data.objects if o.type == "CAMERA"])
    d.check("Movie Mode on and off three times leaves camera, lights and frames as they were", own() == before,
            (before, own()))
    d.check("and the mesh", H.h() == end, C.info(d))
    sh.use_global = True                         # the time lapse needs it
    yield 0.4
    sh.movie_mode = sh.movie_camera = sh.movie_lighting = True
    yield 0.8
    d.shot("movie")
    d.note("movie on", str(own()))
    for s in (1, 5, 2, 6, 0, 6):
        sh.movie_step = s
        yield 0.1
    yield from C.real_stroke(d, 2)
    yield 0.8
    d.note("a stroke in Movie Mode", (str(C.info(d)), sh.movie_step))
    with d.override():
        bpy.ops.hindsight.create_time_lapse()
    yield 1.0
    sc = bpy.context.scene
    d.note("time lapse frames", (sc.frame_start, sc.frame_end))
    shown = set()
    for f in range(sc.frame_start, min(sc.frame_end, sc.frame_start + 60) + 1):
        sc.frame_set(f)
        ob = bpy.data.objects.get("Blob")
        shown.add(C.mesh_hash(ob) if ob else "no Blob")
    d.check("playing the time lapse shows the steps", len(shown) >= 6, len(shown))
    bpy.context.scene.hindsight.movie_mode = False
    yield 0.8
    got = own()
    d.log("PROBE active after the time lapse", bpy.context.view_layer.objects.active,
          [o.name for o in bpy.context.view_layer.objects])
    if bpy.context.view_layer.objects.active is None and "Blob" in bpy.context.view_layer.objects:
        bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
    d.check("Movie Mode off gives back the own camera and lights", (got[0], got[5]) == (before[0], before[5]),
            (before, got))
    d.note("frames and output after the time lapse", (before[1:5], got[1:5]))
    yield from H.walk(d, "after the time lapse")
    d.shot("after_movie")
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)   # everything since the save is thrown away
    yield 2.0
    C.set_mode(d, "SCULPT") if bpy.context.object.mode != "SCULPT" else None
    yield 0.5
    d.check("reopened without saving: the saved mesh, history and scene",
            H.h() == end and C.info(d)["len"] == 6 and own() == before, (C.info(d), own()))
    yield from H.walk(d, "after reopening unsaved")
    H.clean(d, "session 3", m)
