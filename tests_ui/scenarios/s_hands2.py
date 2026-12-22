"""Hurried sculptor 2: two objects and views, modes, delete and undo, save and reopen, add-on off and on."""
import bpy

import common as C
import hands as H


def pick(d, name):
    with d.override():
        if bpy.context.object and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        ob = bpy.data.objects[name]
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.view3d.view_selected()
        bpy.ops.ed.undo_push(message="Pick " + name)   # a click pushes one; a scripted operator does not


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    C.fresh_sphere(d, "Two")
    C.fresh_sphere(d, "One")
    d.note("objects", [o.name for o in bpy.data.objects])
    with d.override():
        if "Two" not in bpy.data.objects:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, location=(4, 0, 0))
            bpy.context.object.name = "Two"
    pick(d, "One")
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 1.0
    m = d.console_mark()
    for k in range(4):
        yield from C.real_stroke(d, k)
    pick(d, "Two")                               # straight after a stroke
    C.set_mode(d, "SCULPT")
    yield 0.5
    d.shot("second_object")
    for k in range(3):
        yield from C.real_stroke(d, k)
    yield from H.walk(d, "second object")
    pick(d, "One")
    C.set_mode(d, "SCULPT")
    yield from H.walk(d, "first object again")
    n, end = C.info(d)["len"], H.h()
    C.set_mode(d, "EDIT")
    yield 0.3
    C.set_mode(d, "SCULPT")
    yield 0.5
    d.check("a visit to Edit Mode keeps the mesh", H.h() == end, C.info(d))
    pick(d, "One")
    yield 0.3
    yield from H.press(d, "X")
    yield from H.press(d, "RET", wait=0.6)
    gone = "One" not in bpy.context.scene.objects
    yield from H.press(d, "Z", 1, ctrl=True)
    yield 1.0
    back = "One" in bpy.context.scene.objects
    d.check("X deletes the object and Ctrl+Z brings it back", gone and back, (gone, back))
    if not back:
        return
    if back:
        pick(d, "One")
        yield 0.3
        d.check("the object brought back has its mesh and history",
                H.h() == end and C.info(d)["len"] >= n, (n, C.info(d)))
    with d.override():
        bpy.ops.screen.area_split(direction="VERTICAL", factor=0.5)
    yield 0.6
    d.note("areas", [a.type for a in bpy.context.window_manager.windows[0].screen.areas])
    pick(d, "One")
    C.set_mode(d, "SCULPT")
    yield 0.4
    d.shot("two_views")
    yield from H.walk(d, "two 3D views")
    end, n = H.h(), C.info(d)["len"]
    path = H.PATH(d, "hands2.blend")
    H.goto(d, 2)
    yield 0.3
    mid = H.h()
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 2.0
    pick(d, "One")
    C.set_mode(d, "SCULPT")
    yield 0.6
    i = C.info(d)
    d.check("saved in the middle, reopened: same mesh, place and length",
            H.h() == mid and i["pos"] == 2 and i["len"] == n, (n, i))
    H.goto(d, n)
    yield 0.4
    d.check("the end is still there after reopening", H.h() == end, C.info(d))
    yield from H.walk(d, "after reopening")
    C.set_mode(d, "OBJECT")
    with d.override():
        bpy.ops.preferences.addon_disable(module=C.PKG)
    yield 0.5
    with d.override():
        bpy.ops.preferences.addon_enable(module=C.PKG)
    yield 1.0
    pick(d, "One")
    C.set_mode(d, "SCULPT")
    yield 0.6
    d.note("after off and on", str(C.info(d)))
    d.check("add-on off and on keeps the history", (C.info(d) or {}).get("len") == n, (n, C.info(d)))
    yield from C.real_stroke(d, 2)
    yield from H.walk(d, "after add-on off and on")
    d.shot("end")
    H.clean(d, "session 2", m)
