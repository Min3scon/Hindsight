"""#1121: the slider beside a scene Ctrl+Z brought back makes and cuts no step, and hiding an object in any scene and
view layer is one."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L, t1_ops as T
from tests.t1_real_undo import RealUndo
from tests.test_bl_evening_rest import CLOCK, look
from hindsight.bl import datarec, prefs, runtime


def check(what, ok):
    assert ok, what


def steps():
    return {(h.uid, e.seq): h.step(i).label for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


def contents():
    """the steps' ids with what is in them: a cut beside a made step leaves their number as it was"""
    return sorted((h.uid, e.seq, repr(e.meta)) for h in runtime.reg().histories.values() for e in h.entries)


def length():
    return runtime.scrub_info(bpy.context)["len"]


def act(f):
    """(the labels of the steps f made, how many it cut)"""
    was = steps()
    f()
    look()
    now = steps()
    return sorted({now[k] for k in now if k not in was}), len([k for k in was if k not in now])


def start(wide=True):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    L.track_all()
    datarec.finish_operation("set up")
    look()
    bpy.context.scene.hindsight.use_global = wide
    for _ in range(3):
        move()


def move():
    T.translate("O", (1, 0, 0)).run()
    datarec.finish_operation("Move")
    look()


def show(name):
    bpy.context.window.scene = bpy.data.scenes[name]


def jump(g):
    runtime.global_goto(bpy.context, g, True)
    look()


def seen():
    """the scenes; every object's place and the view layers it is hidden in"""
    return sorted(bpy.data.scenes.keys()), {ob.name: (round(ob.location.x, 3), sorted(f"{s.name}/{v.name}" for s in bpy.data.scenes for v in s.view_layers
                                                                                      if ob.name in v.objects and ob.hide_get(view_layer=v))) for ob in bpy.data.objects}


def work(places, label, f):
    """a person's act with its entry on Blender's undo: the steps it made and cut; places: what each place of the bar shows"""
    made = act(lambda: (f(), bpy.context.view_layer.update(), datarec.finish_operation(label), bpy.ops.ed.undo_push(message=label)))
    n = runtime.scrub_info(bpy.context)["pos"]
    for k in [k for k in places if k > n]:
        del places[k]
    places[n] = seen()
    return made


def walk(places, what, bad):
    was, top, places = contents(), length(), dict(places)
    for n in (*range(top, -1, -1), *range(top + 1)):
        jump(n)
        if contents() != was:
            bad.append((what, n, "the slider made, cut or changed a step"))
            was = contents()
        if seen() != places.setdefault(n, seen()):       # (one it knows nothing of: the same up as down)
            bad.append((what, n, seen(), "instead of", places[n]))


def shift(name):
    return lambda: setattr(bpy.data.objects[name].location, "x", bpy.data.objects[name].location.x + 1)


def test_the_slider_beside_a_scene_ctrl_z_brought_back():
    """a jump over the scene's making gives every object's Hidden its view layer: the jump's own, no step, and the
    person's last step stays. "A1" sorts before "Scene", "T1" after it"""
    bad = []
    for name in ("A1", "T1"):
        start()
        places, u = {}, RealUndo()
        try:
            work(places, "scene", lambda: bpy.data.scenes.new(name))
            work(places, "add", lambda: H.make_mesh(8, name="B"))
            work(places, "delete", lambda: bpy.data.scenes.remove(bpy.data.scenes[name]))
            work(places, "move", shift("O"))
            for _ in "12":
                check((name, "Ctrl+Z: no step"), act(bpy.ops.ed.undo) == ([], 0))
            check((name, "the scene is back"), name in bpy.data.scenes)
            bad += [(name, x, made) for x in "BO" if len((made := work(places, "move " + x, shift(x)))[0]) != 1]
            walk({}, name, bad)             # (the deletion Ctrl+Z took back stays ahead on the bar while only objects are worked on)
            for _ in "12":                  # work goes on
                made = work(places, "move B", shift("B"))
                made == (["move B"], 0) or bad.append((name, "B", made))
            jump([n for n in range(length()) if (jump(n), name in bpy.data.scenes)[1]][-1])
            for v in (77, 88):
                made = work(places, "end", lambda: setattr(bpy.data.scenes[name], "frame_end", v))
                made[0] == ["end"] and (v == 77 or not made[1]) or bad.append((name, v, made))      # (the first takes the place of what is ahead)
            walk({}, name + " after work", bad)
        finally:
            u.close()
        was = steps()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "f.blend"))
            bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "f.blend"))
            look()
            steps() == was or bad.append((name, "saved and opened: other steps"))
            walk({}, name + " opened", bad)
            made = work(places, "move B", shift("B"))
            made == (["move B"], 0) or bad.append((name, "opened, B", made))
    check(bad, not bad)


def test_hiding_in_any_scene_is_a_step():
    """what the jump gives an object's Hidden is no step; what a person hides there always is one"""
    bad = []
    for how in ("made", "ctrl+z", "ctrl+z, worked in", "slider"):        # how the second scene came to be there
        for name, layer, shown in (("A1", 0, True), ("T1", 0, False), ("T1", 1, False), ("Scene", 1, True)):
            what = (how, name, layer, shown)
            start()
            other = "A1" if name == "Scene" else name
            places, u = {}, RealUndo()
            try:
                if layer:
                    work(places, "layer", lambda: bpy.context.scene.view_layers.new("Two"))
                work(places, "scene", lambda: bpy.data.scenes.new(other))
                work(places, "link", lambda: (bpy.data.scenes[other].collection.objects.link(bpy.data.objects["O"]),
                                              layer and bpy.data.scenes[other].view_layers.new("Two")))
                if "ctrl+z" in how:
                    work(places, "delete", lambda: bpy.data.scenes.remove(bpy.data.scenes[other]))
                    act(bpy.ops.ed.undo)
                    "worked" in how and work(places, "end", lambda: setattr(bpy.data.scenes[other], "frame_end", 77))
                elif how == "slider":
                    top = length()
                    jump(0)
                    jump(top)
                if shown and name != "Scene":
                    show(name)
                    bpy.context.scene.hindsight.use_global = True
                    look()
                for on in (True, False, True):
                    vl = bpy.data.scenes[name].view_layers[layer]
                    made = work(places, "Hide", lambda: bpy.data.objects["O"].hide_set(on, view_layer=vl))
                    made[0] == ["Hide"] or bad.append((what, on, made))
                walk({} if how == "ctrl+z" else places, what, bad)
                made = work(places, "move", shift("O"))
                made == (["move"], 0) or bad.append((what, "work after it", made))
            finally:
                u.close()
    check((len(bad), bad), not bad)


if __name__ == "__main__":
    datarec._now = lambda: CLOCK[0]
    for t in (test_the_slider_beside_a_scene_ctrl_z_brought_back, test_hiding_in_any_scene_is_a_step):
        H.run(t)
    H.finish()
