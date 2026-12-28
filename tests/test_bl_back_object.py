"""#532: an object deleted, back by Ctrl+Z, then sculpted, moved or edited: at the slider's end it is there with that work."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()


def look():
    ob = bpy.data.objects["Ball"]
    return tuple(round(x, 3) for v in (ob.location, ob.rotation_euler, ob.scale, *(v.co for v in ob.data.vertices)) for x in v)


def play(kind, everywhere):
    H.fresh()
    push, datarec.PUSH_IN_BACKGROUND[0] = datarec.push_undo, True
    datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
    try:
        H.make_mesh(60, "Ball")
        datarec.set_file_tracked(True)
        assert runtime.on_undo in bpy.app.handlers.undo_post, "Blender's undo doesn't reach Hindsight here"
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Add")
        datarec.finish_operation("Add")
        C.scene.hindsight.use_global = everywhere
        bpy.ops.ed.undo_push(message="Global")
        bpy.data.objects["Ball"].select_set(True)
        bpy.ops.object.delete()
        bpy.ops.ed.undo_push(message="Delete")
        datarec.finish_operation("Delete")
        tick()
        bpy.ops.ed.undo()
        tick()
        ob = C.view_layer.objects.active = bpy.data.objects["Ball"]
        if kind == "stroke":
            for v in ob.data.vertices:
                v.co.x += 1
            ob.data.update()
        else:
            ob.location.x += 1
        C.view_layer.update()
        bpy.ops.ed.undo_push(message=kind)
        H.commit(ob) if kind == "stroke" else datarec.finish_operation(kind)
        tick()
        now = look()
        C.scene.hindsight.use_global = True
        size = len(runtime._groups(runtime._visible_uids()))
        for p in (*range(size, -1, -1), *range(size + 1)):
            runtime.goto(C, p, True)
            tick()
        assert "Ball" in C.scene.objects, f"{kind}: the object is gone at the slider's end"
        assert look() == now, f"{kind}: it is not as it was"
    finally:
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = push, False


def test_stroke_global_on(): play("stroke", True)
def test_move_global_on(): play("move", True)
def test_stroke_global_off(): play("stroke", False)
def test_move_global_off(): play("move", False)


if __name__ == "__main__":
    for t in (test_stroke_global_on, test_move_global_on, test_stroke_global_off, test_move_global_off):
        H.run(t)
    H.finish()
