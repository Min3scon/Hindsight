"""#989: Movie Mode on, playing and off again makes and cuts no step, wherever it goes off and however. The frames leave
the scene's settings alone, so where a setting was recorded they differ from the place shown: no change a person made.
Every check compares which steps exist, not how many. The first look after the last frame has to be the one after
Movie Mode went off: an operator in between hides the fault."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime
from tests import t1_gate_lib as L

C = bpy.context
BAD = []


def check(what, ok, seen=""):
    if not ok:
        BAD.append(what)
        print("  BAD", what, seen)


def all_good():
    bad = BAD[:]
    BAD.clear()
    assert not bad, bad


def beat(n=3):
    for _ in range(n):
        C.view_layer.update()
        datarec.finish_operation("op")
        runtime._tick_once()
        datarec.tick()


def steps():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def pos():
    i = runtime.scrub_info(C)
    return i["pos"], i["len"]


def res(s):
    s.render.resolution_x = 320


def world(s):
    s.world = bpy.data.worlds.new("W")
    beat()
    s.world.color = (.1, .2, .3)


def keyed_world(s):
    s.world = w = bpy.data.worlds.new("W")
    w.use_nodes = True
    n = w.node_tree.nodes.new("ShaderNodeValue")
    n.outputs[0].keyframe_insert("default_value", frame=1)
    beat()
    w.color = (.1, .2, .3)


def layer(s):
    C.view_layer.use_pass_z = not C.view_layer.use_pass_z


def engine(s):
    s.render.engine = "CYCLES" if s.render.engine != "CYCLES" else "BLENDER_WORKBENCH"


def scene_unit(s):
    s.unit_settings.scale_length = 2.0


def record(change):
    """Six steps with the change of a setting in the middle, then Create time lapse."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    L.track_all()
    runtime.set_global(C, True)
    beat()
    for i in range(3):
        bpy.ops.mesh.primitive_cube_add(location=(2 * i, 0, 0))
        beat()
        bpy.ops.transform.translate(value=(0, 0, 1))
        beat()
        if i == 1 and change is not None:
            n = pos()[1]
            change(C.scene)
            beat()
            check(f"{change.__name__}: the setting is a step", pos()[1] > n, pos())
    n, was = pos()[1], settings()
    bpy.ops.hindsight.create_time_lapse()
    beat()
    return n, was


def settings():
    r = C.scene.render
    return (r.resolution_x, r.engine, C.scene.unit_settings.scale_length, C.scene.camera, C.scene.frame_start,
            C.scene.frame_end, C.view_layer.use_pass_z)


def off(s):
    s.hindsight.movie_mode = False


def off_after_an_error(s):
    """A step that can't be shown in a frame: the frame ends with an error, Movie Mode goes off after it."""
    real, runtime.global_goto = runtime.global_goto, None
    try:
        s.frame_set(s.frame_current + 2)
        s.frame_set(s.frame_current - 2)
    finally:
        runtime.global_goto = real
    off(s)


def off_by_saved_file(s):
    p = os.path.join(tempfile.mkdtemp(), "m.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p)
    bpy.ops.wm.open_mainfile(filepath=p)
    C.scene.hindsight.movie_mode = False


def off_after_play(s):
    for f in range(s.frame_start, s.frame_end + 1):
        s.frame_set(f)
    s.frame_set(s.frame_start)
    s.hindsight.movie_mode = False


def off_without_global(s):
    s.hindsight.movie_mode = False
    runtime.set_global(C, False)
    beat()
    runtime.set_global(C, True)


def round_(name, change, at, way):
    n, was = record(change)
    a, s = steps(), C.scene
    lo, hi = s.frame_start, s.frame_end
    for f in (hi, lo, {"first": lo, "middle": (lo + hi) // 2, "last": hi}[at]):
        s.frame_set(f)
    way(s)
    beat()
    now = settings()
    b = steps()
    check(f"{name}: no step gone", not a - b, f"{len(a - b)} of {len(a)}")
    check(f"{name}: no step made", not b - a, len(b - a))
    check(f"{name}: settings as before", now == was, (was, now))
    runtime.goto(C, pos()[1])
    beat()
    check(f"{name}: every step at the end of the slider", steps() == a and pos() == (n, n), (pos(), n))


def every_place_and_setting():
    for change in (None, res, world, keyed_world, layer, engine, scene_unit):
        for at in ("first", "middle", "last"):
            round_(f"{getattr(change, '__name__', 'nothing')} at the {at} frame", change, at, off)
    all_good()


def every_way_out():
    for way in (off_after_an_error, off_by_saved_file, off_after_play, off_without_global):
        for at in ("first", "middle"):
            round_(f"{way.__name__} at the {at} frame", res, at, way)
    all_good()


def the_other_scene():
    """A scene Movie Mode isn't on in is on the same timeline: its settings are left alone too."""
    record(res)
    off(C.scene)
    beat()
    other = bpy.data.scenes.new("Other")
    beat()
    L.track_all()
    beat()
    m = steps()
    other.render.resolution_x = 640
    other.update_tag()
    datarec.commit("Resolution", uids=[idmap.uid_of(other)])
    h = runtime.reg().history_for(idmap.uid_of(other))
    k = len(h.entries) if h is not None else 0
    check("two scenes: the other scene's setting is a step", len(steps() - m) == 1 and k, (len(steps() - m), k))
    beat()
    bpy.ops.hindsight.create_time_lapse()
    beat()
    a, s = steps(), C.scene
    s.frame_set(s.frame_end)
    s.frame_set(s.frame_start)
    check("two scenes: the frames moved the other scene too", h.cursor < k, (h.cursor, k, pos()))
    off(s)
    beat()
    datarec.commit("look", uids=[idmap.uid_of(x) for x in bpy.data.scenes])
    check("two scenes: no step gone or made", steps() == a, (len(a - steps()), len(steps() - a)))
    all_good()


def play(s, last):
    for f in range(s.frame_start, s.frame_end + 1):
        s.frame_set(f)
    s.frame_set(last)


def one_step_at_the_end(name, a, sc, value=640):
    """The changed setting: one step more, the last one; the value stays, there and back too."""
    b, sc = steps(), sc.name

    def now():
        return bpy.data.scenes[sc].render.resolution_x
    made = [e for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) in b - a]
    check(f"{name}: no step gone", not a - b, f"{len(a - b)} of {len(a)}")
    check(f"{name}: one step made, the last", len(made) == 1 and made[0].seq == max(q for _u, q in b), len(made))
    check(f"{name}: at the end, the value there", pos()[0] == pos()[1] and now() == value, (pos(), now()))
    n = pos()[1]
    runtime.goto(C, n - 1)
    beat()
    before = now()
    runtime.goto(C, 0)
    beat()
    runtime.goto(C, n)
    beat()
    check(f"{name}: there again after the slider", now() == value and before != value, (before, now()))
    check(f"{name}: the slider makes and cuts nothing", steps() == b, (len(b), len(steps())))


def a_setting_changed_in_movie_mode():
    """The person sets the film's resolution while Movie Mode is on: one step at the end, none cut (#989)."""
    for change in (res, None):
        for at in ("first", "middle", "last"):
            for last in (True, False):
                record(change)
                a, s = steps(), C.scene
                play(s, {"first": s.frame_start, "middle": (s.frame_start + s.frame_end) // 2, "last": s.frame_end}[at])
                beat()
                s.render.resolution_x = 640
                beat()
                check("no step while Movie Mode is on", steps() == a, len(steps() ^ a))
                play(s, s.frame_end if last else s.frame_start)
                off(s)
                beat()
                one_step_at_the_end(f"{change and 'recorded'}, changed at the {at} frame, off at the {'last' if last else 'first'}", a, s)
    all_good()


def changed_before_the_next_look():
    """Movie Mode off and a setting changed at once, and a change before the first frame plays."""
    for first in (True, False):
        record(res)
        a, s = steps(), C.scene
        if not first:
            play(s, s.frame_start)
            off(s)
        s.render.resolution_x = 640
        if first:
            s.update_tag()
            play(s, s.frame_start)
            off(s)
        beat()
        one_step_at_the_end("before the first frame" if first else "right after it went off", a, s)
    all_good()


def another_scene_changed_meanwhile():
    """Of two scenes Movie Mode isn't on in one is changed while it plays, the other isn't. At the start they aren't made yet."""
    another_scene(False)
    another_scene(True)
    all_good()


def two_more_scenes():
    """A time lapse with two more scenes on its timeline, each with a setting of its own; the last frame shows them."""
    record(res)
    off(C.scene)
    beat()
    two = [bpy.data.scenes.new(n) for n in ("Changed", "Unchanged")]
    beat()
    L.track_all()
    for o in two:
        o.render.resolution_x = 320
        o.update_tag()
        datarec.commit("Resolution", uids=[idmap.uid_of(o)])
        beat()
    bpy.ops.hindsight.create_time_lapse()
    beat()
    a, s = steps(), C.scene
    play(s, s.frame_start)
    s.frame_set(s.frame_end)            # (at the start they are not made yet)
    return a, s


def another_scene(at_start):
    a, s = two_more_scenes()
    two = [bpy.data.scenes[n] for n in ("Changed", "Unchanged")]
    two[0].render.resolution_x = 640
    two[0].update_tag()
    beat()
    s.frame_set(s.frame_start if at_start else s.frame_end - 1)
    off(s)
    beat()
    datarec.commit("look", uids=[idmap.uid_of(x) for x in bpy.data.scenes])
    runtime.goto(C, pos()[1])           # (its step was made at once, at the last frame: at the start the scene isn't there)
    beat()
    two = [bpy.data.scenes[n] for n in ("Changed", "Unchanged")]
    check("the unchanged scenes stay", (s.render.resolution_x, two[1].render.resolution_x) == (320, 320))
    one_step_at_the_end(f"another scene, off at the start: {at_start}", a, two[0])


def another_scene_changed_in_movie_mode():
    """Movie Mode stays on: a setting of another scene is a step at once at the last frame, further back when Movie Mode
    goes off (the slider doesn't move before that). Looking at a scene the frames moved is none."""
    for at_end in (True, False):
        a, s = two_more_scenes()
        h = runtime.reg().history_for(idmap.uid_of(bpy.data.scenes["Changed"]))
        while not at_end and h.cursor == len(h.entries):
            s.frame_set(s.frame_current - 1)
        name = f"another scene in Movie Mode, at the end: {at_end}"
        datarec.commit("look", uids=[idmap.uid_of(x) for x in bpy.data.scenes])
        check(f"{name}: a look makes and cuts nothing", steps() == a, (len(a - steps()), len(steps() - a)))
        o = bpy.data.scenes["Changed"]
        o.render.resolution_x = 640
        o.update_tag()
        beat()
        if not at_end:
            off(s)
            beat()
        check(f"{name}: one step made, none gone", len(steps() - a) == 1 and not a - steps(), (len(a - steps()), len(steps() - a)))
        check(f"{name}: the value stays", bpy.data.scenes["Changed"].render.resolution_x == 640)
        off(s)
        beat()
    all_good()


def renamed_before_the_next_look():
    """An object renamed between two frames, or right after Movie Mode went off: the person's step, and the name stays."""
    for how in ("between two frames", "at the last frame", "right after it went off"):
        record(None)
        a, s = steps(), C.scene
        play(s, s.frame_end)
        if how == "between two frames":
            s.frame_set(s.frame_end - 1)
        elif how == "right after it went off":
            off(s)
        s.objects["Cube"].name = "Moon"
        if how == "between two frames":
            s.frame_set(s.frame_end)
        off(s)
        beat()
        runtime.goto(C, pos()[1])
        beat()
        b = steps()
        check(f"renamed {how}: one step made, none gone", len(b - a) == 1 and not a - b, (len(a - b), len(b - a)))
        runtime.goto(C, 0)
        beat()
        runtime.goto(C, pos()[1])
        beat()
        check(f"renamed {how}: the name is there again", "Moon" in s.objects and steps() == b, sorted(o.name for o in s.objects))
    all_good()


def save_and_open():
    p = os.path.join(tempfile.mkdtemp(), "m.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p)
    bpy.ops.wm.open_mainfile(filepath=p)
    beat()


def work_in_b(frame):
    """Movie Mode on in A, standing at its first or last frame; the person works in B, whose resolution went to 320."""
    record(res)
    a = C.scene.name
    off(C.scene)
    beat()
    bpy.ops.scene.new(type="NEW")
    C.scene.name = "B"
    beat()
    runtime.set_global(C, True)
    bpy.ops.mesh.primitive_cube_add()
    beat()
    C.scene.render.resolution_x = 320
    beat()
    bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
    beat()
    C.window.scene = bpy.data.scenes[a]
    beat()
    bpy.ops.hindsight.create_time_lapse()
    beat()
    s = C.scene
    last = s.frame_end
    for f in (last, s.frame_start, {"end": last, "back": last - 1}[frame]):
        s.frame_set(f)
    beat()
    C.window.scene = bpy.data.scenes["B"]
    runtime.set_global(C, True)
    beat()
    return a, steps()


def the_person_works_in_another_scene():
    """Movie Mode on in A is nothing to B: its settings are recorded, moved by the slider and saved as always."""
    for frame in ("end", "back"):
        a, had = work_in_b(frame)
        runtime.goto(C, pos()[1])
        beat()
        n = pos()[1]
        runtime.goto(C, n - 2)
        beat()
        there = pos(), C.scene.render.resolution_x
        off(bpy.data.scenes[a])
        beat()
        check(f"{frame}: slider back in B: no step", steps() == had, len(steps() ^ had))
        check(f"{frame}: slider back in B: it stays there", (pos(), C.scene.render.resolution_x) == there == ((n - 2, n), 1920), (there, pos()))
        for way in ("slider", "saved", "off"):
            a, had = work_in_b(frame)
            C.scene.render.resolution_x = 640
            beat()
            if way == "slider":
                runtime.goto(C, pos()[1] - 2)
                beat()
                runtime.goto(C, pos()[1])
                beat()
                check(f"{frame}, slider: 640 is back with Movie Mode still on", C.scene.render.resolution_x == 640)
            elif way == "saved":
                save_and_open()
            off(bpy.data.scenes[a])
            beat()
            one_step_at_the_end(f"{frame}: B set to 640, {way}", had, bpy.data.scenes["B"])
    all_good()


def saved_with_a_changed_setting():
    """One scene: changed, saved with Movie Mode on, opened, off: the one step comes all the same."""
    for at in ("first", "last"):
        record(res)
        a, s = steps(), C.scene
        s.render.resolution_x = 640
        beat()
        play(s, s.frame_start if at == "first" else s.frame_end)
        save_and_open()
        check(f"saved at the {at} frame: nothing at opening", steps() == a, len(steps() ^ a))
        off(C.scene)
        beat()
        one_step_at_the_end(f"saved at the {at} frame", a, C.scene)
    all_good()


def what_a_person_does_is_a_step():
    """An object moved while Movie Mode is on stays a step, and so does a setting changed right after it went off."""
    n, _was = record(res)
    a, s = steps(), C.scene
    s.frame_set(s.frame_start)
    s.frame_set(s.frame_end)
    ob = s.objects["Cube"]
    ob.location.x = 9
    ob.update_tag()
    datarec.commit("Move", uids=[idmap.uid_of(ob)])
    beat()
    check("a move in Movie Mode is a step", len(steps() - a) == 1 and not a - steps(), (len(steps() - a), len(a - steps())))
    off(s)
    beat()
    b = steps()
    s.render.resolution_x = 111
    beat()
    check("a setting changed after it is a step", len(steps() - b) == 1 and not b - steps(), (n, pos()))
    all_good()


if __name__ == "__main__":
    print("RESULT product", runtime.__file__)
    H.run(every_place_and_setting)
    H.run(every_way_out)
    H.run(the_other_scene)
    H.run(what_a_person_does_is_a_step)
    H.run(a_setting_changed_in_movie_mode)
    H.run(changed_before_the_next_look)
    H.run(another_scene_changed_meanwhile)
    H.run(another_scene_changed_in_movie_mode)
    H.run(renamed_before_the_next_look)
    H.run(the_person_works_in_another_scene)
    H.run(saved_with_a_changed_setting)
    H.finish()
