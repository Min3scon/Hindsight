import os, sys; W = os.environ["HS_W"]; sys.path[:0] = [W, W + "/tests"]
import bpy
import tests.harness as H, tests.test_bl_undone_delete as T
from tests.test_bl_undone_delete import *
dup = lambda d, n: operator(d, (n,), bpy.ops.object.duplicate, "Duplicate Objects")
smooth = lambda d, n: operator(d, (n,), bpy.ops.object.shade_smooth, "Shade Smooth")
def end(d, was): nothing_lost(was); last_is_the_screen(d)
def try_01_two_deletes_two_undos_other_moved():
    with desk("A", "B", "D") as d:
        d.change("location", "A"); deleted(d, "A"); deleted(d, "B"); d.native("undo", 2); was = steps()
        d.change("stroke", "D"); end(d, was); d.change("scale", "A"); last_is_the_screen(d)
def try_02_copy_back_smooth_deleted_undone_moved():
    with desk(*HEAD) as d:
        dup(d, "Ball"); deleted(d, "Ball.001"); go(1, True); smooth(d, "Ball.001"); deleted(d, "Ball.001"); undo_once(d); was = steps()
        d.change("location", "Ball.001"); end(d, was)
def try_03_change_undone_and_redone():
    with desk(*HEAD) as d:
        d.change("location"); delete_ball(d); undo_once(d); was = steps(); move_ball(d); d.native("undo"); d.native("redo"); end(d, was)
def try_04_change_undone_then_another():
    with desk(*HEAD) as d:
        d.change("location"); delete_ball(d); undo_once(d); move_ball(d); d.native("undo"); d.change("stroke", "Head"); last_is_the_screen(d)
def try_05_child_deleted_and_back():
    with desk(*HEAD) as d:
        def par(): bpy.data.objects["Ball"].parent = bpy.data.objects["Head"]
        operator(d, ("Ball",), par, "Parent"); d.learn(); delete_ball(d); undo_once(d); was = steps(); d.change("location", "Head"); end(d, was)
def try_06_shared_mesh():
    with desk(*HEAD) as d:
        operator(d, ("Ball",), lambda: bpy.ops.object.duplicate(linked=True), "Duplicate Linked"); deleted(d, "Ball.001"); undo_once(d); was = steps()
        d.change("stroke", "Ball"); end(d, was)
def try_07_slider_far_back_change_saved():
    with desk(*HEAD) as d:
        for k in ("location", "scale", "stroke"): d.change(k, "Ball"); d.change(k, "Head")
        delete_ball(d); go(2, True); d.change("location", "Head"); last_is_the_screen(d)
        p = os.path.join(tempfile.mkdtemp(), "t7.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); last_is_the_screen(d)
def try_08_global_off_between():
    with desk(*HEAD) as d:
        d.change("location"); C.scene.hindsight.use_global = False; delete_ball(d); undo_once(d); C.scene.hindsight.use_global = True; was = steps()
        move_ball(d); end(d, was)
def try_09_slider_to_zero_copy_changed():
    with desk(*HEAD) as d:
        dup(d, "Ball"); d.change("location", "Ball.001"); deleted(d, "Ball", "Ball.001"); go(1, True); was = steps()
        smooth(d, "Ball.001"); nothing_lost({u: [s for s in i if s in steps().get(u, i)] for u, i in was.items()}); last_is_the_screen(d)
def try_10_five_rounds():
    with desk(*HEAD) as d:
        for k in range(5):
            delete_ball(d); (undo_once(d) if k % 2 else go(size() - 1, True)); d.change(("location", "stroke", "scale")[k % 3], "Ball"); last_is_the_screen(d)
if __name__ == "__main__":
    for n in sorted(k for k in globals() if k.startswith("try_")): H.run(globals()[n])
    H.finish()
