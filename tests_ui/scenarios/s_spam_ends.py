"""Are all objects back at the last step after the slider went to the start? --arg setup=script_late (as in s_spam:
the objects made by script, recording switched on after it), script_early, user_late, user_early (Blender's own
operators with their undo step, one by one); --arg via=goto or mouse. Logs the steps, and the objects at each stop."""
import bpy

import common as C
from s_spam import goto, scene


def names():
    return sorted(o.name for o in bpy.data.objects)


def by_hand(d):
    ex = ("EXEC_DEFAULT", True)
    for op, kw in ((bpy.ops.object.select_all, {"action": "SELECT"}), (bpy.ops.object.delete, {}),
                   (bpy.ops.mesh.primitive_uv_sphere_add, {}), (bpy.ops.object.light_add, {"type": "SPOT"}),
                   (bpy.ops.object.camera_add, {}), (bpy.ops.object.empty_add, {})):
        with d.override():
            op(*ex, **kw)
        yield 1.0


def by_script(d):
    with d.override():
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete()
        scene()
    yield 1.5


def stop(d, where):
    i = C.info(d) or {}
    d.log("ENDS", where, "pos", i.get("pos"), "len", i.get("len"), "objects", names())


def run(d):
    setup, via = d.args.get("setup", "script_late"), d.args.get("via", "goto")
    undone = []
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        h.append(lambda *_a: undone.append(1))
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    d.log("ENDS", setup, via, bpy.app.version_string, "recording before:", C.mod("datarec").file_tracked())
    make = by_script if setup.startswith("script") else by_hand
    if setup.endswith("late"):
        yield from make(d)
    C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    bpy.context.scene.hindsight.use_global = True
    stop(d, "before recording on")
    with d.override():
        bpy.ops.hindsight.record_file(on=True)
    yield 1.5
    if setup.endswith("early"):
        yield from make(d)
    ob = next(o for o in bpy.data.objects if o.type == "MESH")
    with d.override():
        ob.location.x = 2.0
        bpy.ops.ed.undo_push(message="Move")
    yield 1.5
    want = names()
    with d.override():
        steps = C.mod("runtime").step_list(bpy.context, 60)
    d.log("ENDS steps, newest first:", [(p, l) for p, l, _c in steps])
    stop(d, "made")
    n = (C.info(d) or {}).get("len", 0)
    if via == "mouse":
        yield from C.drag_slider_to(d, 0)
    else:
        goto(d, 0)
    yield 1.0
    stop(d, "at the start")
    for k in range(1, n):
        goto(d, k)
        yield 0.2
        stop(d, "on the way up")
    goto(d, n)
    yield 0.5
    stop(d, "at the last step")
    d.log("ENDS Blender undos seen:", len(undone))
    d.check(f"every object is back at the last step ({setup}, {via})", names() == want, f"{names()} instead of {want}")
