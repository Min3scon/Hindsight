"""Are all objects back at the last step after the slider went to the start? --arg setup=script_late (as in s_spam:
the objects made by script, recording switched on after it), script_early, user_late, user_early (Blender's own
operators with their undo step, one by one); --arg via=goto, mouse or down (step by step). --arg touch= what the
scenario sets by itself, of global,scope,file (use_global, record_scope, the switch Record everything), all by default,
none = the add-on as installed. Logs the steps, and the objects and what is recorded at each stop."""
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


def by_hand_part(d, setup):
    """delete_all, delete_cube, add: one operator only"""
    with d.override():
        if setup == "delete_cube":
            bpy.ops.object.select_all(action="DESELECT")
            bpy.data.objects["Cube"].select_set(True)
        if setup == "add":
            bpy.ops.mesh.primitive_uv_sphere_add("EXEC_DEFAULT", True)
        else:
            if setup == "delete_all":
                bpy.ops.object.select_all(action="SELECT")
            bpy.ops.object.delete("EXEC_DEFAULT", True)
    yield 1.5
    with d.override():                                           # and one step after it
        bpy.ops.object.empty_add("EXEC_DEFAULT", True)
    yield 1.5


def kept(d):
    return [f"{e.seq}:{e.load().label}" for h in C.mod("runtime").reg().histories.values() for e in h.entries]


def by_script(d):
    with d.override():
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete()
        scene()
    yield 1.5


def stop(d, where):
    i = C.info(d) or {}
    reg, dr = C.mod("runtime").reg(), C.mod("datarec")
    d.log("ENDS", where, "pos", i.get("pos"), "len", i.get("len"), "global", i.get("global"), "objects", names(), "recorded",
          len(dr.tracked_uids()), "file", dr.file_tracked(), "steps kept", sum(len(h.entries) for h in reg.histories.values()),
          "scene", any(dr._is_scene_uid(u) for u in dr.tracked_uids()))


def run(d):
    setup, via = d.args.get("setup", "script_late"), d.args.get("via", "goto")
    undone = []
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        h.append(lambda *_a: undone.append(1))
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    d.log("ENDS", setup, via, bpy.app.version_string, "recording before:", C.mod("datarec").file_tracked())
    make = by_script if setup.startswith("script") else by_hand if setup.startswith("user") else lambda d: by_hand_part(d, setup)
    if setup.endswith("late"):
        yield from make(d)
    touch = d.args.get("touch", "global,scope,file").split(",")
    d.log("ENDS as installed: scope", C.mod("prefs").get_prefs().record_scope, "global", bpy.context.scene.hindsight.use_global)
    if "scope" in touch:
        C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    if "global" in touch:
        bpy.context.scene.hindsight.use_global = True
    stop(d, "before recording on")
    if "file" in touch:
        with d.override():
            bpy.ops.hindsight.record_file(on=True)
    yield 1.5
    if not setup.endswith("late"):
        yield from make(d)
    want = names()
    with d.override():
        steps = C.mod("runtime").step_list(bpy.context, 60)
    d.log("ENDS steps, newest first:", [(p, l) for p, l, _c in steps])
    stop(d, "made")
    n = (C.info(d) or {}).get("len", 0)
    if via == "mouse":
        yield from C.drag_slider_to(d, 0)
    elif via == "down":
        for k in range(n - 1, -1, -1):
            with d.override():
                bpy.ops.hindsight.goto(position=k)
            d.log("ENDS right after the jump to", k, "steps", kept(d))
            yield 0.5
            d.log("ENDS half a second later", kept(d))
            stop(d, "on the way down")
    else:
        goto(d, 0)
    yield 1.0
    stop(d, "at the start")
    if via == "mouse":
        yield from C.drag_slider_to(d, (C.info(d) or {}).get("len") or 0)
    else:
        with d.override():
            bpy.ops.hindsight.goto(position=n)
    yield 1.0
    stop(d, "at the last step")
    d.log("ENDS Blender undos seen:", len(undone))
    d.check(f"every object is back at the last step ({setup}, {via})", names() == want, f"{names()} instead of {want}")
