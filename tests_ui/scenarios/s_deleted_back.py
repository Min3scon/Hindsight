"""#500: an object deleted at step 1 stands at step 2 after Blender's undo; dragging the slider back over the Delete
brings it back as step 2 has it, and records nothing by itself (it dropped the last step)."""
import os

import bpy

import common as C


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, "A", segments=32, rings=16)
    with d.override():          # saved and opened, or making the scene is step 1 itself
        bpy.context.scene.hindsight.use_global = True
        path = os.path.join(d.out, "scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    yield 1.0
    yield from C.warm_up(d)
    R = C.mod("runtime")
    win, area, reg, ui, space = d.view3d()
    at = dict(x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)

    def keys(*ks, **mods):
        d.ev("MOUSEMOVE", **at)
        yield 0.2
        for k in ks:
            C.type_text(d, k[1:]) if k[0] == "=" else d.key(k, **mods)
            yield 0.9 if mods else 0.25
        yield 1.0

    def steps():
        return {u: [e.seq for e in h.entries] for u, h in R._REG.histories.items()}

    yield from keys("G", "=x0.1", "RET")
    yield from keys("S", "=1.2", "RET")
    yield from C.drag_slider_to(d, 1)
    yield 0.6
    yield from keys("DEL")
    yield from keys("Z", "Z", "Z", ctrl=True)
    yield from keys("Z", ctrl=True, shift=True)
    yield from keys("G", "=x0.4", "RET")
    was = steps()
    d.check("four steps", sum(map(len, was.values())) == 4 and C.info(d)["len"] == 4, was)
    for p in (4, 3, 2, 1, 0, 4):
        yield from C.drag_slider_to(d, p)
        yield 0.6
        d.check(f"slider at {p}: no step came or went", steps() == was, steps())
        a = bpy.data.objects.get("A")
        if p in (2, 1):
            d.check(f"slider at {p}: the object is as that step has it",
                    a is not None and abs(a.scale[0] - (1.2 if p == 2 else 1.0)) < 1e-4, a and list(a.scale))
        elif p == 3:
            d.check("slider at 3: deleted", a is None)
    d.shot("end")
