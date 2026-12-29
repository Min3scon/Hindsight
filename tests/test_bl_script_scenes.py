"""#972: a scene a script makes or deletes (no operator ends, Blender sends no update) is one step when it happens. It
used to wait for the next commit: a slider drag or Ctrl+Z then made a step nobody made."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L, t1_ops as T
from tests.t1_real_undo import RealUndo
from tests.test_bl_evening_rest import CLOCK, bar, look
from hindsight.bl import datarec, idmap, prefs, runtime

KINDS = ("NEW", "EMPTY", "LINK_COPY", "FULL_COPY")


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


def drag():
    n = length()
    bar([n, n - 1, n])


def test_every_kind_is_one_step_at_once():
    for wide in (True, False):
        for kind in KINDS:
            start(wide)
            first, n = bpy.context.scene.name, length()
            check(f"{kind} global={wide}: one step, at once", act(lambda: bpy.ops.scene.new(type=kind)) == (["New Scene"], 0))
            check(f"{kind} global={wide}: the slider makes and cuts nothing", (act(lambda: show(first)), act(drag)) == (([], 0),) * 2)
            check(f"{kind} global={wide}: at most one place on the bar", length() - n in ((1,) if wide else (0, 1)))


def test_forward_over_the_making():
    """#1040: a scene the slider makes anew has the colour curves of the one it was copied from"""
    for wide in (True, False):
        for kind in KINDS:
            start(wide)
            bpy.context.scene.view_settings.use_curve_mapping = True        # makes the curves; they stay when it is off
            bpy.context.scene.view_settings.use_curve_mapping = False
            datarec.finish_operation("curves")
            act(lambda: bpy.ops.scene.new(type=kind))
            check(f"{kind} global={wide}: back and forward twice", act(lambda: [runtime.global_goto(bpy.context, g, True) or look() for g in (0, 9, 0, 9)]) == ([], 0))
            check(f"{kind} global={wide}: the scene is there", len(bpy.data.scenes) == 2)


def test_a_scene_blenders_undo_brings_is_no_new_one():
    start()
    act(lambda: bpy.data.scenes.new("A"))
    real = datarec._on_undo

    def undone(direction):          # Blender's entry is older than the scene's id: it comes back without it
        sc = bpy.data.scenes["A"]
        idmap.unnote(sc)
        del sc[idmap.UID_PROP]
        return real(direction)
    datarec._on_undo = undone
    try:
        check("no step", act(lambda: datarec.on_undo("undo")) == ([], 0))
    finally:
        datarec._on_undo = real


def goes_on(name):
    """a person works on in that scene: two edits are two steps, the slider shows each, the scene is there once"""
    for v in (77, 88):
        made = act(lambda: (setattr(bpy.data.scenes[name], "frame_end", v), datarec.finish_operation("Frame End")))
        check(("an edit in it is one step", v, made), made == (["Frame End"], 0))
    k, seen = length(), []
    for g in (k - 1, k):
        runtime.global_goto(bpy.context, g, True)
        look()
        seen.append(bpy.data.scenes[name].frame_end)
    check(("the slider shows both edits", seen), seen == [77, 88])
    bar([k, 0, k])
    check(("neither doubled nor lost", bpy.data.scenes.keys()), len(bpy.data.scenes) == 2 and name in bpy.data.scenes)


def scene_op():
    was = set(bpy.data.scenes.keys())
    bpy.ops.scene.new(type="EMPTY")
    bpy.ops.ed.undo_push(message="New Scene")
    return (set(bpy.data.scenes.keys()) - was).pop()


def test_work_in_a_scene_ctrl_z_brought_back():
    start()
    u = RealUndo()
    try:
        name = scene_op()
        look()
        bar([length(), length() - 1])
        check("the slider took it away", name not in bpy.data.scenes)
        made = act(bpy.ops.ed.undo)
        check(("Ctrl+Z brings it, with no step", made), name in bpy.data.scenes and made == ([], 0))
        goes_on(name)
    finally:
        u.close()


def test_work_in_a_scene_from_before_recording():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    u = RealUndo()
    try:
        name = scene_op()
        bpy.data.scenes.remove(bpy.data.scenes[name])
        bpy.ops.ed.undo_push(message="Delete Scene")
        L.track_all()
        datarec.finish_operation("set up")
        look()
        bpy.context.scene.hindsight.use_global = True
        move()
        bpy.ops.ed.undo_push(message="Move")
        for _ in range(2):
            made = act(bpy.ops.ed.undo)
            check(("Ctrl+Z makes no step", made), made == ([], 0))
        check("Ctrl+Z brings it", name in bpy.data.scenes)
        bpy.context.scene.hindsight.use_global = True
        goes_on(name)
    finally:
        u.close()


def test_two_scenes_are_two_steps():
    start()
    n = length()
    check("the first", act(lambda: bpy.data.scenes.new("A")) == (["New Scene"], 0))
    check("the second", act(lambda: bpy.data.scenes.new("B")) == (["New Scene"], 0))
    check("two places", length() == n + 2)
    bar([n + 2, n + 1])
    look()
    check("back one: only the second is gone", "A" in bpy.data.scenes and "B" not in bpy.data.scenes)
    bar([n + 1, n])
    look()
    check("back two: both are gone", "A" not in bpy.data.scenes)
    check("forward: both are there, no step made or cut", act(lambda: bar([n, n + 2])) == ([], 0) and "A" in bpy.data.scenes and "B" in bpy.data.scenes)


def test_deleted_by_a_script():
    start()
    act(lambda: bpy.data.scenes.new("A"))
    check("one step, at once", act(lambda: bpy.data.scenes.remove(bpy.data.scenes["A"])) == (["Delete Scene"], 0))
    check("the slider makes and cuts nothing", act(drag) == ([], 0))


def test_ctrl_z_makes_no_step():
    for kind in KINDS:
        start()
        u, first = RealUndo(), bpy.context.scene.name
        try:
            check(f"{kind}: one step", act(lambda: (bpy.ops.scene.new(type=kind), bpy.ops.ed.undo_push(message="New Scene"))) == (["New Scene"], 0))
            bpy.ops.ed.undo_push(message="Edit")
            check(f"{kind}: Ctrl+Z, the scene still there", act(lambda: bpy.ops.ed.undo()) == ([], 0) and len(bpy.data.scenes) == 2)
            check(f"{kind}: Ctrl+Z takes it away", act(lambda: bpy.ops.ed.undo()) == ([], 0) and [s.name for s in bpy.data.scenes] == [first])
            check(f"{kind}: Ctrl+Shift+Z", act(lambda: bpy.ops.ed.redo()) == ([], 0) and len(bpy.data.scenes) == 2)
        finally:
            u.close()


def test_made_while_the_slider_stands_in_the_past():
    start()
    n = length()
    bar([n, 1])
    look()
    check("one step", act(lambda: bpy.data.scenes.new("A"))[0] == ["New Scene"])
    check("the slider makes and cuts nothing", act(drag) == ([], 0) and "A" in bpy.data.scenes)


def test_save_and_open_and_a_scene_at_once():
    start()
    act(lambda: bpy.data.scenes.new("A"))
    p = os.path.join(tempfile.mkdtemp(), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p)
    was = sorted(steps().values())
    bpy.ops.wm.open_mainfile(filepath=p)
    look()
    check("opening makes and cuts nothing", sorted(steps().values()) == was)
    check("a scene right after opening is one step", act(lambda: bpy.data.scenes.new("B")) == (["New Scene"], 0))


def test_switched_off_and_on():
    start()
    prefs.FORCE["record_scope"] = "SCULPT"
    check("off: no step", act(lambda: bpy.data.scenes.new("A")) == ([], 0))
    prefs.FORCE["record_scope"] = "EVERYTHING"
    look()
    check("the next one is a step", act(lambda: bpy.data.scenes.new("B"))[0] == ["New Scene"])


def test_a_deletion_ctrl_z_took_back():
    """the deletion is a step already; the scene Ctrl+Z brings back over it stays, with what is done in it"""
    def frame_end(v):
        bpy.data.scenes["A"].frame_end = v
        datarec.finish_operation("Frame End")

    for then in ("two edits", "nothing", "deleted again"):
        start()
        u = RealUndo()
        try:
            act(lambda: (bpy.data.scenes.new("A"), bpy.ops.ed.undo_push(message="A")))
            bpy.ops.ed.undo_push(message="X")
            check("no push of its own: Ctrl+Z goes past it", act(lambda: frame_end(99)) == (["Frame End"], 0))
            check("one step", act(lambda: bpy.data.scenes.remove(bpy.data.scenes["A"])) == (["Delete Scene"], 0))
            check("Ctrl+Z: no step", act(lambda: bpy.ops.ed.undo()) == ([], 0) and "A" in bpy.data.scenes)
            if then == "two edits":
                for v in (77, 88):
                    check(f"{v}: one step", act(lambda: frame_end(v)) == (["Frame End"], 0))
            elif then == "deleted again":
                check("deleted again: a step", "Delete Scene" in act(lambda: bpy.data.scenes.remove(bpy.data.scenes["A"]))[0])
                check("what the undo showed is its making", any(
                    [(e.meta.get("extra") or {}).get("scene") for e in h.entries][-2:] == ["made", "deleted"] for h in runtime.reg().histories.values() if len(h.entries) > 2))
            bar([length(), 0])      # (nothing done: what the undo showed becomes its step here, as for an object, #1018)
            look()
            check(f"{then}: the end, no step made or cut", act(lambda: bar([0, length()])) == ([], 0))
            check(f"{then}: the scene", ("A" in bpy.data.scenes) == (then != "deleted again"))
            check(f"{then}: its value", then != "two edits" or bpy.data.scenes["A"].frame_end == 88)
        finally:
            u.close()


def test_sculpting_only_after_ctrl_z():
    """#1112: what Ctrl+Z showed of a scene, then Record "Sculpting only": the slider moves, and on again all goes on"""
    def frame_end(name, v):
        bpy.data.scenes[name].frame_end = v
        datarec.finish_operation("Frame End")

    for name in ("A", "Scene"):
        start()
        u = RealUndo()
        try:
            if name == "A":
                act(lambda: (bpy.data.scenes.new("A"), bpy.ops.ed.undo_push(message="A")))
            else:
                act(lambda: (frame_end(name, 10), bpy.ops.ed.undo_push(message="10")))
            bpy.ops.ed.undo_push(message="X")
            for v in (20, 30):
                act(lambda: frame_end(name, v))
            if name == "A":
                act(lambda: bpy.data.scenes.remove(bpy.data.scenes["A"]))
            check("Ctrl+Z: no step", act(bpy.ops.ed.undo) == ([], 0) and bpy.data.scenes[name].frame_end in (10, 250))
            prefs.FORCE["record_scope"] = "SCULPT"
            check(f"{name}: the slider makes and cuts nothing", act(lambda: bar([length(), 0, length()])) == ([], 0))
            prefs.FORCE["record_scope"] = "EVERYTHING"
            look()
            for v in (77, 88):
                check(f"{name} {v}: one step", act(lambda: frame_end(name, v)) == (["Frame End"], 0))
            check(f"{name}: there and back", act(lambda: (bar([length(), 0]), look(), bar([0, length()]))) == ([], 0))
            check(f"{name}: its value", bpy.data.scenes[name].frame_end == 88)
        finally:
            u.close()


def test_brought_back_then_switched_off_and_on():
    """A scene's deletion is recorded, Ctrl+Z brings it back, and it is switched off and on under Record: it stays"""
    def frame_end(v):
        bpy.data.scenes["A"].frame_end = v
        datarec.finish_operation("Frame End")

    def places():
        """frame_end of A at every place, up and down"""
        up, down = [], []
        for out, way in ((down, range(length(), -1, -1)), (up, range(length() + 1))):
            for i in way:
                bar([i])
                look()
                out.append(bpy.data.scenes["A"].frame_end if "A" in bpy.data.scenes else None)
        check("the same up and down", up == down[::-1])
        return up

    for slid in (True, False):
        start()
        u = RealUndo()
        try:
            act(lambda: (bpy.data.scenes.new("A"), bpy.ops.ed.undo_push(message="A")))
            bpy.ops.ed.undo_push(message="X")
            act(lambda: frame_end(99))
            act(lambda: bpy.data.scenes.remove(bpy.data.scenes["A"]))
            check("Ctrl+Z: no step", act(bpy.ops.ed.undo) == ([], 0) and "A" in bpy.data.scenes)
            check("off: no step", act(lambda: datarec.set_tracked(bpy.data.scenes["A"], False)) == ([], 0))
            if slid:
                check("the slider: no step", act(lambda: bar([length(), 0, length()])) == ([], 0))
            check("on: one step", act(lambda: datarec.set_tracked(bpy.data.scenes["A"], True)) == ([datarec.CHANGES_WHILE_OFF], 0))
            for v in (77, 88):
                check(f"{v}: one step", act(lambda: frame_end(v)) == (["Frame End"], 0))
            seen = []
            check("every place: no step", act(lambda: seen.append(places())) == ([], 0))
            check("what it was before and after", seen[0][-6:] == [250, 99, None, 250, 77, 88])
            path = os.path.join(tempfile.mkdtemp(), "a.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            look()
            check("opened: the same places", act(lambda: seen.append(places())) == ([], 0) and seen[1] == seen[0])
            check("a change after it: one step", act(lambda: frame_end(66)) == (["Frame End"], 0))
        finally:
            u.close()


def world(name):
    """a script's new scene: in it an object, on it a material, in that a node group whose value has two keys"""
    sc, me = bpy.data.scenes.new(name), bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    sc.collection.objects.link(bpy.data.objects.new(name, me))
    g, ma = bpy.data.node_groups.new(name, "ShaderNodeTree"), bpy.data.materials.new(name)
    ma.use_nodes = True
    ma.node_tree.nodes.new("ShaderNodeGroup").node_tree = g
    me.materials.append(ma)
    out = g.nodes.new("ShaderNodeValue").outputs[0]
    for v, frame in ((0.25, 1), (0.75, 20)):
        out.default_value = v
        out.keyframe_insert("default_value", frame=frame)


def jump(g):
    runtime.global_goto(bpy.context, g, True)
    look()


def test_a_scene_with_a_driver_after_a_jump_that_ran_drivers():
    """seam of let_drivers_run (it makes a state for every scene it asks) and _scenes_undone (a scene with a state was
    switched off): deleted by a script and brought back by Ctrl+Z, the scene is still recorded"""
    for before in (False, True):            # the scene is older than the recording
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        u = RealUndo()
        try:
            def scene():
                bpy.data.scenes.new("A").driver_add("gravity", 2).driver.expression = "-3"
            if before:
                scene()
            L.track_all()
            datarec.set_file_tracked(True)      # track_all leaves a scene that is there already off
            datarec.finish_operation("set up")
            look()
            bpy.context.scene.hindsight.use_global = True
            move()
            if not before:
                act(scene)
            act(lambda: world("B"))
            top = length()
            was = contents()
            jump(0)
            jump(top)
            check((before, "the slider: no step"), contents() == was)
            bpy.ops.ed.undo_push(message="B")
            made = act(lambda: bpy.data.scenes.remove(bpy.data.scenes["A"]))
            check((before, "deleted: one step", made), made == (["Delete Scene"], 0))
            made = act(bpy.ops.ed.undo)
            check((before, "Ctrl+Z: back, no step", made), made == ([], 0) and "A" in bpy.data.scenes)
            i = runtime.scrub_info(bpy.context)
            ahead = i["len"] - i["pos"]         # Ctrl+Z put the slider back over the deletion: work there takes its place
            for v in (77, 88):
                made = act(lambda: (setattr(bpy.data.scenes["A"], "frame_end", v), datarec.finish_operation("Frame End")))
                check((before, v, "still recorded", made, ahead), made == (["Frame End"], ahead))
                ahead = 0
            was, top = contents(), length()
            for g, end in ((top - 1, 77), (top, 88)):
                jump(g)
                check((before, g, "the slider shows it"), contents() == was and bpy.data.scenes["A"].frame_end == end)
        finally:
            u.close()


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
    for t in (test_every_kind_is_one_step_at_once, test_forward_over_the_making, test_a_scene_blenders_undo_brings_is_no_new_one,
              test_two_scenes_are_two_steps, test_deleted_by_a_script, test_ctrl_z_makes_no_step,
              test_made_while_the_slider_stands_in_the_past, test_save_and_open_and_a_scene_at_once, test_switched_off_and_on,
              test_work_in_a_scene_ctrl_z_brought_back, test_work_in_a_scene_from_before_recording, test_a_deletion_ctrl_z_took_back,
              test_sculpting_only_after_ctrl_z, test_brought_back_then_switched_off_and_on,
              test_a_scene_with_a_driver_after_a_jump_that_ran_drivers,
              test_the_slider_beside_a_scene_ctrl_z_brought_back, test_hiding_in_any_scene_is_a_step):
        H.run(t)
    H.finish()
