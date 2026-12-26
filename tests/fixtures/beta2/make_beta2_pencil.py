"""Make pencil_42.blend (or pencil_53.blend: the Blender it runs in) for tests/test_bl_beta2_pencil.py: recorded and saved
by the real 1.0.0-beta.2 code with Record everything on, the history inside the file.

    PYTHONPATH=<a checkout of the tag v1.0.0-beta.2> python make_beta2_pencil.py OUT_FOLDER     (a Python with bpy)

Steps: a Grease Pencil object is added, drawn on, moved; a second one is added and deleted; a cube is added and moved.
SHOWN, printed at the end: what beta 2 itself shows at every place, in the session and after opening the file.
"""
import os
import sys

import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl
from hindsight.core.types import SETTINGS

C, D = bpy.context, bpy.data
OLD = bpy.app.version < (4, 3)


def look():
    """{object: (x, its strokes' points per layer and frame, its materials)}"""
    out = {}
    for ob in C.scene.objects:
        layers = {}
        for l in ob.data.layers if ob.type in ("GPENCIL", "GREASEPENCIL") else ():
            for f in l.frames:
                strokes = f.strokes if OLD else f.drawing.strokes
                layers[f"{l.info if OLD else l.name} {f.frame_number}"] = [len(s.points) for s in strokes]
        out[ob.name] = [round(ob.location.x, 3), layers, [m and m.name for m in ob.data.materials] if layers else []]
    return out


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def steps():
    return [[e.meta.get("label") for e in h.entries] for h in runtime.reg().histories.values()]


def step(label, f):
    f(); tick(); datarec.finish_operation(label); tick()


def draw(ob, frame):
    f = ob.data.layers[0].frames.new(frame)
    if OLD:
        st = f.strokes.new(); st.points.add(3); pts = st.points
    else:
        f.drawing.add_strokes([3]); pts = f.drawing.strokes[0].points
    for i, p in enumerate(pts):
        setattr(p, "co" if OLD else "position", (i, frame, 1))
    ob.data.update_tag()


def walk(what):
    n = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    was = steps()
    for p in [*range(n, -1, -1), *range(1, n + 1)]:
        runtime.global_goto(C, p); tick(); tick()
        print("RESULT", what, p, look(), "" if steps() == was else f"CUT {steps()}")


def main():
    add = lambda kind: (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type=kind)
    H.fresh()
    for o in list(D.objects):
        D.objects.remove(o)
    SETTINGS.save_mode = "EMBED"
    datarec.FORCE_SCOPE[0] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    for x in (*D.objects, *D.scenes):
        datarec.set_tracked(x, True)
    datarec.finish_operation("set up")
    runtime.set_global(C, True); tick()
    step("Add", lambda: add("STROKE"))
    pen = C.object
    pen.name = "Pen"
    step("Draw", lambda: draw(pen, 10))
    step("Move", lambda: setattr(pen, "location", (2, 0, 0)))
    step("Add", lambda: add("STROKE"))
    C.object.name = "Gone"
    tick()
    step("Delete", bpy.ops.object.delete)
    step("Add", bpy.ops.mesh.primitive_cube_add)
    step("Move", lambda: setattr(C.object, "location", (4, 0, 0)))
    path = os.path.join(sys.argv[-1], "pencil_%d%d.blend" % bpy.app.version[:2])
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True)
    print("RESULT made", steps(), look())
    walk("SHOWN session")
    bpy.ops.wm.open_mainfile(filepath=path); tick(); tick()
    print("RESULT opened", steps(), look())
    walk("SHOWN opened")


if __name__ == "__main__":
    try:
        main()
    finally:
        import traceback
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(0)
