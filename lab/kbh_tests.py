"""#944: a value that has keyframes, changed by hand without setting a key, is a step, once; what the animation does is none."""
import os, sys, tempfile, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C, D = bpy.context, bpy.data


def timer():
    C.view_layer.update()
    for _ in range(100):
        runtime._tick_once()
        datarec.tick()
        if not datarec._DIRTY:
            return
        time.sleep(0.01)
    raise AssertionError("still waiting")


def hist():
    return next(h for h in runtime.reg().histories.values() if h.entries)


def steps():
    """Which steps there are, and what they hold."""
    return sorted((e.seq, h.step(i).label, repr(h.step(i).extra), repr([(r.adapter, sorted(r.changes.items())) for r in h.step(i).records or ()])) for h in runtime.reg().histories.values() for i, e in enumerate(h.entries))


def frame(n):
    C.scene.frame_set(n)
    timer()


def at(idb, path):
    v = idb().path_resolve(path)
    return v if isinstance(v, str) else [round(x, 3) for x in v] if hasattr(v, "__len__") else round(v, 3)


def cube(name="Cube"):
    bpy.ops.mesh.primitive_cube_add()
    C.object.name = name
    return lambda: D.objects[name]


def light():
    bpy.ops.object.light_add(type="POINT")
    return (lambda: D.objects["Point"].data), "energy", (10.0, 100.0), 55.0


def material():
    ob = cube()()
    ob.data.materials.append(D.materials.new("M"))
    D.materials["M"].use_nodes = True
    D.materials["M"].node_tree.nodes.new("ShaderNodeMath").name = "X"
    return (lambda: D.materials["M"].node_tree), 'nodes["X"].inputs[0].default_value', (1.0, 2.0), 7.0


def shape_key():
    ob = cube()()
    ob.shape_key_add(name="Basis")
    ob.shape_key_add(name="A")
    return (lambda: D.objects["Cube"].data.shape_keys), 'key_blocks["A"].value', (0.0, 1.0), 0.3


def bone():
    bpy.ops.object.armature_add()
    bpy.ops.object.mode_set(mode="POSE")
    return (lambda: D.objects["Armature"]), 'pose.bones["Bone"].location', ((0, 0, 0), (1, 2, 3)), (5.0, 6.0, 7.0)


def quat():
    get = cube()
    get().rotation_mode = "QUATERNION"
    return get, "rotation_quaternion", ((1, 0, 0, 0), (0, 1, 0, 0)), (0.0, 0.0, 1.0, 0.0)


def modifier():
    get = cube()
    get().modifiers.new("S", "SUBSURF")
    return get, 'modifiers["S"].show_viewport', (False, True), True


def custom():
    get = cube()
    get()["p"] = 1.0
    return get, '["p"]', (1.0, 2.0), 5.0


KINDS = {"switch": lambda: (cube(), "hide_render", (False, True), True), "modifier switch": modifier, "custom property": custom,
         "enum": lambda: (cube(), "display_type", ("WIRE", "BOUNDS"), "SOLID"), "whole number": lambda: (cube(), "pass_index", (1, 9), 20), "location": lambda: (cube(), "location", ((0, 0, 0), (9, 9, 9)), (5.0, 6.0, 7.0)),
         "euler": lambda: (cube(), "rotation_euler", ((0, 0, 0), (1, 1, 1)), (0.5, 0.6, 2.0)),
         "quaternion": quat, "scale": lambda: (cube(), "scale", ((1, 1, 1), (2, 2, 2)), (3.0, 4.0, 5.0)),
         "light": light, "material": material, "shape key": shape_key, "bone": bone}


def half(v):
    return not v if isinstance(v, bool) else "WIRE" if isinstance(v, str) else v // 2 if isinstance(v, int) else v / 2 if isinstance(v, float) else [x / 2 for x in v]


def put(idb, path, v):
    if path.startswith('["'):
        idb()[path[2:-2]] = v
        idb().update_tag()
        return timer()
    owner, _dot, name = path.rpartition(".")
    setattr(idb().path_resolve(owner) if owner else idb(), name, v)
    timer()


def ready(kind="location", index=-1):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    idb, path, keys, hand = KINDS[kind]()
    datarec.set_file_tracked(True)
    timer()
    for f, v in zip((1, 21), keys):
        C.scene.frame_set(f)
        put(idb, path, v)
        idb().keyframe_insert(path, index=index, frame=f)
        timer()
    frame(5)
    return idb, path, hand


def one(act, n=1, what=""):
    datarec._RECENT.clear()     # (as if the last act was a while ago: what comes at once goes on with its step)
    was = steps()
    act()
    timer()
    now = steps()
    assert now[:len(was)] == was and len(now) == len(was) + n, (what, len(was), len(now), [(a, b) for a, b in zip(was, now) if a != b][:1] or [s[3][:300] for s in now[len(was):]])
    timer()
    assert steps() == now


def walk(show, first=0):
    """Every place from `first` shows what it showed the first time (before it Blender doesn't play a light's keys after a jump); no jump makes, cuts or changes a step."""
    was, n, seen = steps(), len(steps()), {}
    for pos in [*range(n, 0, -1), *range(1, n + 1)] * 2:
        runtime.goto(C, pos)
        timer()
        assert steps() == was, pos
        assert pos < first or seen.setdefault(pos, show()) == show(), (pos, seen[pos], show())
    return seen


def kind(name):
    idb, path, hand = ready(name)
    show = lambda: at(idb, path)
    before, first = show(), len(steps())
    one(lambda: put(idb, path, hand))
    typed, n = show(), len(steps())
    seen = walk(show, first)
    assert (seen[n - 1], seen[n]) == (before, typed), (seen, before, typed)
    one(lambda: put(idb, path, half(hand)))
    one(lambda: idb().keyframe_insert(path))
    walk(show, first)
    one(lambda: (frame(9), frame(5)), 0)
    one(lambda: put(idb, path, hand))


def test_other_axis():
    idb, path, hand = ready(index=0)
    one(lambda: put(idb, "location", (idb().location.x, 3.0, 0.0)))
    one(lambda: put(idb, "location", (4.0, 3.0, 0.0)))
    walk(lambda: at(idb, path))


def test_same_number_at_another_frame():
    idb, path, hand = ready()
    one(lambda: put(idb, path, hand))
    frame(9)
    one(lambda: put(idb, path, hand))
    walk(lambda: at(idb, path))


def test_auto_key_and_two_at_once():
    idb, path, hand = ready()
    datarec._RECENT.clear()     # (as if the keys had been set a while ago: what comes at once goes on with that step)
    one(lambda: (setattr(idb(), "location", hand), idb().keyframe_insert("location")))
    other = cube("B")
    datarec.set_file_tracked(True)
    timer()
    for f in (1, 21):
        other().keyframe_insert("location", frame=f)
    timer()
    one(lambda: (setattr(idb(), "location", (1, 1, 1)), setattr(other(), "location", (2, 2, 2))), 2)
    walk(lambda: (at(idb, path), at(other, path) if D.objects.get("B") else None))


def test_the_animation_makes_none():
    idb, path, hand = ready()
    D.objects["Cube"].shape_key_add(name="Basis")
    D.objects["Cube"].shape_key_add(name="A")
    keys = D.objects["Cube"].data.shape_keys
    for f, v in ((1, 0.0), (21, 1.0)):
        keys.key_blocks["A"].value = v
        keys.keyframe_insert('key_blocks["A"].value', frame=f)
    from hindsight.bl import adapters
    c = adapters._fcurves(keys.animation_data.action, getattr(keys.animation_data, "action_slot", None))[0]
    c.keyframe_points[1].co[1] = 3.0        # above the slider's maximum
    c.update()
    timer()
    idb().hide_viewport = True
    timer()
    one(lambda: [frame(f) for f in (*range(1, 21), *range(20, 0, -1))], 0, "hidden, played")
    one(lambda: setattr(idb(), "hide_viewport", False), 0, "shown")
    one(lambda: [frame(f) for f in (*range(1, 21), *range(20, 0, -1))], 0, "shown, played")
    one(lambda: put(idb, path, hand), 1, "by hand")


def test_reopen():
    idb, path, hand = ready()
    one(lambda: put(idb, path, hand))
    p = os.path.join(tempfile.mkdtemp(), "x.blend")
    one(lambda: bpy.ops.wm.save_as_mainfile(filepath=p), 0)
    n = len(steps())
    bpy.ops.wm.open_mainfile(filepath=p)
    timer()
    frame(9)
    assert len(steps()) == n, (n, len(steps()))
    one(lambda: put(idb, path, hand))
    one(lambda: put(idb, "scale", (2, 2, 2)))
    walk(lambda: at(idb, path))


def test_reopen_and_changed_at_once():
    for name in ("location", "light"):
        idb, path, hand = ready(name)
        p = os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=p)
        timer()
        bpy.ops.wm.open_mainfile(filepath=p)
        timer()
        one(lambda: put(idb, path, hand), 1, name)
        one(lambda: put(idb, "scale" if name == "location" else "specular_factor", (2, 2, 2) if name == "location" else 0.5), 1, name)


def test_undo_and_redo():
    idb, path, hand = ready()
    bpy.ops.ed.undo_push(message="before")
    one(lambda: put(idb, path, hand))
    bpy.ops.ed.undo_push(message="by hand")
    typed = at(idb, path)
    bpy.ops.ed.undo()
    timer()
    assert at(idb, path) != typed, "undone"
    bpy.ops.ed.redo()
    timer()
    assert at(idb, path) == typed, (at(idb, path), typed)
    one(lambda: None, 0, "nothing after the redo")
    one(lambda: put(idb, path, (1, 2, 4)), 1, "a value after the redo")
    one(lambda: put(idb, "scale", (2, 2, 2)), 1, "a size after the redo")
    walk(lambda: at(idb, path))


def test_render_and_frames_played():
    idb, path, hand = ready()
    r = C.scene.render
    r.engine, r.resolution_x, r.resolution_y, C.scene.cycles.samples = "CYCLES", 8, 8, 1
    bpy.ops.object.camera_add()
    C.scene.camera = C.object
    timer()
    one(lambda: put(idb, path, hand))
    one(lambda: bpy.ops.render.render(), 0, "a render")
    one(lambda: put(idb, "scale", (2, 2, 2)))
    one(lambda: [frame(f) for f in range(5, 25)], 0, "20 frames played")
    one(lambda: put(idb, path, hand))
    one(lambda: put(idb, "scale", (3, 3, 3)))
    walk(lambda: at(idb, path))


def test_excluded_shown_and_moved_at_once():
    idb, path, hand = ready()
    col = D.collections.new("Out")
    C.scene.collection.children.link(col)
    ob = idb()
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    col.objects.link(ob)
    timer()
    lay = C.view_layer.layer_collection.children["Out"]
    lay.exclude = True
    timer()
    frame(9)
    datarec._RECENT.clear()     # (as if it had been out for a while: out and in at once takes its own step back)
    was = len(steps())
    lay.exclude = False
    timer()
    shown = len(steps()) - was      # (showing it again by itself)
    lay.exclude = True
    timer()
    frame(12)
    datarec._RECENT.clear()
    was = steps()
    lay.exclude = False
    C.view_layer.update()       # (each act in the window sends one; the add-on's timer has not run yet)
    idb().location = hand
    C.view_layer.update()
    timer()
    assert steps()[:len(was)] == was and len(steps()) == len(was) + shown + 1, (shown, [(s[1], s[3][:200]) for s in steps()[len(was):]])
    typed, n = at(idb, path), len(steps())
    walk(lambda: at(idb, path) if idb() else None, n)
    assert at(idb, path) == typed
    one(lambda: put(idb, path, (1, 2, 4)))


def test_typed_then_out_or_hidden():
    for out in (True, False):
        for name in ("location", "light"):
            idb, path, hand = ready(name)
            col = D.collections.new("Out")
            C.scene.collection.children.link(col)
            ob = C.view_layer.objects.active
            for c in list(ob.users_collection):
                c.objects.unlink(ob)
            col.objects.link(ob)
            timer()
            frame(9)
            datarec._RECENT.clear()
            one(lambda: put(idb, path, hand), 1, (out, name))
            typed, n = at(idb, path), len(steps())
            datarec._RECENT.clear()
            one(lambda: (setattr(C.view_layer.layer_collection.children["Out"], "exclude", True) if out else setattr(ob, "hide_viewport", True), frame(10)), 1, (out, name))      # (taking it out tells the timer nothing by itself)
            for _ in range(2):
                for pos in (n, n + 1, n - 1, n, n + 1):
                    was = steps()
                    runtime.goto(C, pos)
                    timer()
                    assert steps() == was and (pos != n or at(idb, path) == typed), (out, name, pos, at(idb, path), typed)
            runtime.goto(C, n)
            timer()
            one(lambda: put(idb, path, half(hand)), 1, (out, name))
            datarec._RECENT.clear()
            lay = C.view_layer.layer_collection.children["Out"]
            was = steps()
            lay.exclude = True
            timer()
            lay.exclude = False
            timer()
            assert not [s for s in steps()[len(was):] if path in s[3]], "out and in: Blender plays its keyframes, nobody changed it"


def test_slow_drag_is_like_one_without_keys():
    made = []
    for name, keyed in (("light", False), ("light", True), ("location", False), ("location", True)):
        idb, path, hand = ready(name)
        if not keyed:
            idb().animation_data_clear()
            timer()
        datarec._RECENT.clear()
        was = steps()
        for i in range(6):
            put(idb, path, hand + i if name == "light" else [x + i for x in hand])
        made.append(len(steps()) - len(was))
        assert steps()[:len(was)] == was
    assert made == [1] * 4, made


def test_played_away_and_back():
    idb, path, hand = ready()
    before = at(idb, path)
    one(lambda: put(idb, path, hand))
    typed, n = at(idb, path), len(steps())
    one(lambda: (frame(9), frame(5)), 0)
    assert at(idb, path) == before
    runtime.goto(C, 1)      # (at its own place the frames played over it)
    timer()
    seen = walk(lambda: at(idb, path))
    assert (seen[n - 1], seen[n]) == (before, typed), (seen, before, typed)
    one(lambda: put(idb, path, (1, 2, 4)))


if __name__ == "__main__":
    for name in KINDS:
        test = lambda name=name: kind(name)
        test.__name__ = "test_" + name.replace(" ", "_")
        H.run(test)
    for t in (test_other_axis, test_same_number_at_another_frame, test_auto_key_and_two_at_once, test_the_animation_makes_none, test_reopen, test_reopen_and_changed_at_once, test_undo_and_redo,
              test_render_and_frames_played, test_excluded_shown_and_moved_at_once, test_typed_then_out_or_hidden, test_slow_drag_is_like_one_without_keys, test_played_away_and_back):
        H.run(t)
    H.finish()
