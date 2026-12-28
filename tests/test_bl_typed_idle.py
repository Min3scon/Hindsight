"""#1021: a number typed into something Blender doesn't evaluate (only a hidden, an excluded or another scene's object uses it):
Blender keeps it but names nobody. It is one step, and no move of the slider writes over it or makes or cuts a step."""
import os, sys, tempfile; sys.path.insert(0, os.environ.get("TYPED_TREE") or os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C, D, O = bpy.context, bpy.data, bpy.ops
FILE = os.path.join(tempfile.mkdtemp(), "typed_idle.blend")
KINDS, PLACES, ACTS = ("group", "mat", "light", "world", "obj", "plain"), ("hide", "excl", "scene", "vis"), ("still", "jump", "told", "mid", "open")


def done(label=None):
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()
    if label:
        datarec.finish_operation(label)
    C.view_layer.update()


def steps():
    """The steps that exist, and what they hold."""
    return {(h.uid, h.step(i).seq): str([(r.adapter, r.changes) for r in h.step(i).records if hasattr(r, "changes")])
            for h in runtime.reg().histories.values() for i in range(len(h.entries))}


def tree(kind):
    return {"mat": lambda: D.materials["M"].node_tree, "light": lambda: D.lights["L"].node_tree,
            "world": lambda: D.worlds["W"].node_tree}.get(kind, lambda: D.node_groups["G"])()


def number(kind, v=None):
    if kind.startswith("obj"):
        if v is not None:
            D.objects["Kept"].location.x = v
        return round(D.objects["Kept"].location.x, 3)
    s = tree(kind).nodes["V"].outputs[0]
    if v is not None:
        s.default_value = v
    return round(s.default_value, 3)


def scene(kind, place):
    """The number is 0.0, keyed at frame 1 (plain: not keyed), and its user goes where Blender doesn't look."""
    H.fresh()
    O.mesh.primitive_cube_add()
    C.object.name = "Box"
    D.node_groups.new("G", "ShaderNodeTree")
    me = D.meshes.new("Kept")
    for new, name in ((D.materials.new, "M"), (D.worlds.new, "W"), (lambda n: D.lights.new(n, "POINT"), "L")):
        new(name).use_nodes = True
    D.worlds["W"].use_fake_user = True
    if not kind.startswith("obj"):
        n = tree(kind).nodes.new("ShaderNodeValue")
        n.name = "V"
        number(kind, 0.0)
        if kind != "plain":
            n.outputs[0].keyframe_insert("default_value", frame=1)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    datarec.set_file_tracked(True)
    done("Start")
    me.materials.append(D.materials["M"])
    if kind in ("group", "plain"):
        D.materials["M"].node_tree.nodes.new("ShaderNodeGroup").node_tree = D.node_groups["G"]
    to = D.scenes.new("Other") if place == "scene" else C.scene
    if place in ("scene", "vis"):
        to.world = D.worlds["W"]
    c = D.collections.new("Away")
    to.collection.children.link(c)
    for name, data in (("Kept", me), ("Lamp", D.lights["L"])):
        ob = D.objects.new(name, data)
        c.objects.link(ob)
        ob.hide_viewport = place == "hide"
    if kind == "objkey":        # (only for the table: a keyed place is no step, visible or not)
        D.objects["Kept"].keyframe_insert("location", frame=1)
    if place == "excl":
        C.view_layer.layer_collection.children["Away"].exclude = True
    done("Place")
    D.objects["Box"].location.y += 1
    done("Move")
    done()


def goto(at):
    runtime.goto(C, at)
    done()
    done()


def play(kind, place, act):
    """-> what is wrong"""
    scene(kind, place)
    if act == "open":
        O.wm.save_as_mainfile(filepath=FILE)
        O.wm.open_mainfile(filepath=FILE)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        done()
    end = len(runtime._groups(runtime._visible_uids()))
    if act == "mid":
        goto(end - 1)
    before, bad = steps(), []
    number(kind, .77)
    if act in ("still", "mid", "open"):
        done()
        done("Value")
    elif act == "told":
        done("Value")
    else:
        runtime.goto(C, end - 1)
        O.wm.save_as_mainfile(filepath=FILE)        # (what is neither active nor selected is a step when a jump writes it, or at a save)
    done()
    now = steps()
    made = now.keys() - before.keys()
    if len(made) != 1 or "0.77" not in str(now[min(made)]) and "0.769" not in str(now[min(made)]):
        bad.append(f"{len(made)} steps made")
    if act != "mid" and before.keys() - now.keys():
        bad.append("a step cut")
    end = len(runtime._groups(runtime._visible_uids()))
    for at in (end, end - 1, end, end - 2, end):
        goto(at)
        if at == end and number(kind) != .77:
            bad.append(f"{number(kind)} at the end")
        if at < end and made and number(kind) != 0.0:
            bad.append(f"{number(kind)} at {at - end}")
    if steps().keys() != now.keys():
        bad.append(f"the slider made {len(steps().keys() - now.keys())}, cut {len(now.keys() - steps().keys())}")
    elif steps() != now:
        bad.append("a step holds something else")
    O.wm.save_as_mainfile(filepath=FILE)
    O.wm.open_mainfile(filepath=FILE)
    if number(kind) != .77 and (place != "vis" or kind in ("obj", "plain")):      # (Blender plays a visible one's curve as it opens the file)
        bad.append(f"{number(kind)} in the file")
    return sorted(set(bad))


def cells(kinds=KINDS, places=PLACES, acts=ACTS):
    for kind in kinds:
        for place in places:
            for act in acts:
                yield kind, place, act, play(kind, place, act)


def test_a_number_typed_where_blender_does_not_look_is_a_step_and_stays():
    bad = [c for c in cells() if c[3] and c[:2] != ("light", "vis")]       # (#1033: no step for a visible light's keyed node)
    assert not bad, bad


def test_hidden_objects_are_marked_and_compared_when_a_jump_or_a_save_meets_them():
    """#1021: an update that names nobody compares what a person can have edited, not every hidden object (5,000: 2 to 3.5 s)."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    datarec.set_file_tracked(True)
    done("Start")
    obs = [D.objects.new(f"K{i}", None) for i in range(300)]
    for ob in obs:
        C.collection.objects.link(ob)
        ob.hide_viewport = True
    C.view_layer.objects.active = a = obs[0]
    b, c = obs[1:3]
    done("Add")
    b.location.x = 1
    done("Move")
    end, before, seen, real = len(runtime._groups(runtime._visible_uids())), steps(), [], datarec.capture

    def new():
        return [v for k, v in steps().items() if k not in before]

    datarec.capture = lambda idb, *x, **k: seen.append(idb.name) or real(idb, *x, **k)
    try:
        a.location.x, b.location.x, c.location.x = 5, 7, 9
        done()
        runtime.commit_waiting()                    # (the pause is over)
        assert len(seen) < 10, len(seen)
        assert len(new()) == 1 and "5.0" in new()[0], new()
        runtime.goto(C, end - 1)                    # writes b
        assert len(seen) < 30, len(seen)
    finally:
        datarec.capture = real
    done()
    assert len(new()) == 2 and any("7.0" in s for s in new()), new()
    O.wm.save_as_mainfile(filepath=FILE)
    now = steps()
    assert len(new()) == 3 and any("9.0" in s for s in new()) and before.items() <= now.items(), new()
    end = len(runtime._groups(runtime._visible_uids()))
    for at in (end, 1, end):
        goto(at)
    assert (a.location.x, b.location.x, c.location.x) == (5, 7, 9) and steps() == now, [o.location.x for o in (a, b, c)]


def test_a_save_that_ran_out_of_time_leaves_the_rest_marked():
    """#1021: what a save had no time for isn't known in the file: opened again, the change is still found."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    datarec.set_file_tracked(True)
    done("Start")
    ob = D.objects.new("K", None)
    C.collection.objects.link(ob)
    ob.hide_viewport = True
    done("Add")
    before, look = steps(), datarec.look
    ob.location.x = 9
    done()
    datarec.look = lambda moves=None: None
    try:
        O.wm.save_as_mainfile(filepath=FILE)
    finally:
        datarec.look = look
    assert datarec._MARKED and steps() == before
    O.wm.open_mainfile(filepath=FILE)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    done()
    now = steps()
    assert len(now) == len(before) + 1 and any("9.0" in now[k] for k in now.keys() - before.keys()), now.keys() - before.keys()


def test_a_mark_outlives_what_a_person_does_next():
    """#1021: a hidden object's new number is only marked: Ctrl+Z, another mode, scene, Global, or other kinds recorded take nothing over
    unseen; the number is one step, and what is done after it is recorded too."""
    bad = []
    for old in (False, True):                   # has it a step of its own already
        for act in ("undo", "undo it", "mode", "scene", "global off", "global on", "kinds"):
            H.fresh()
            C.preferences.edit.use_global_undo = True
            prefs.FORCE["record_scope"] = "EVERYTHING"
            C.scene.hindsight.use_global = act != "global on"
            datarec.set_file_tracked(True)
            O.mesh.primitive_cube_add()
            C.object.name = "Box"
            ob = D.objects.new("K", None)
            C.collection.objects.link(ob)
            ob.hide_viewport = True
            D.scenes.new("Other")
            C.view_layer.objects.active = D.objects["Box"]
            done("Start")
            if old:
                ob.location.x = 3
                done("Old")
            O.ed.undo_push(message="Start")
            before = steps()
            if act != "undo it":
                D.objects["K"].location.x = 9
                done()
                O.ed.undo_push(message="K")
            D.objects["Box"].location.x = 2
            done()
            runtime.commit_waiting()            # (an operator's end would compare everything)
            if act == "undo it":
                D.objects["K"].location.x = 9
                done()
            O.ed.undo_push(message="Box")
            marked = bool(datarec._MARKED)
            if act.startswith("undo"):
                O.ed.undo()
            elif act == "mode":
                O.object.mode_set(mode="EDIT")
                done()
                O.object.mode_set(mode="OBJECT")
            elif act == "scene":
                if C.window:
                    C.window.scene = D.scenes["Other"]
                done()
            elif act == "kinds":
                datarec.rebaseline()
            else:
                C.scene.hindsight.use_global = act == "global on"
            done()
            O.wm.save_as_mainfile(filepath=FILE)
            now = steps()
            made = [v for k, v in now.items() if k not in before and "9.0" in v]
            x = D.objects["K"].location.x
            if not marked or len(made) != 1 or x != (9 if act != "undo it" else 3 if old else 0) or before.items() - now.items():
                bad.append((old, act, "marked" if marked else "not marked", len(made), x))
            D.objects["K"].location.x = 11      # and on
            D.objects["Box"].location.y = 4
            done()
            O.wm.save_as_mainfile(filepath=FILE)
            now, end = steps(), len(runtime._groups(runtime._visible_uids()))
            if not all(any(w in v for k, v in now.items() if k not in before) for w in ("11.0", "4.0")):
                bad.append((old, act, "not recorded any more"))
            if C.scene.hindsight.use_global:
                for at in (end, 1, end):
                    goto(at)
            if D.objects["K"].location.x != 11 or steps() != now:
                bad.append((old, act, "the slider", D.objects["K"].location.x, len(steps()), len(now)))
    assert not bad, bad


def test_what_the_look_before_an_undo_had_no_time_for_is_still_a_step():
    """#1021: of many marked objects without a step the look before Ctrl+Z reaches some: the undo takes over none of the rest, whatever
    comes next, and each number is one step in the end."""
    bad, real, n = [], datarec.time, 9

    class Slow:                                 # a look's second is over after two datablocks
        at = 0.0

        def __getattr__(self, k):
            return getattr(real, k)

        def perf_counter(self):
            self.at += .4
            return self.at

    def undo(op=O.ed.undo):
        datarec.time = Slow()
        try:
            op()
        finally:
            datarec.time = real
        done()

    for act in ("undo", "twice", "redo", "jump", "open", "typed after", "again"):
        H.fresh()
        C.preferences.edit.use_global_undo = True
        prefs.FORCE["record_scope"] = "EVERYTHING"
        C.scene.hindsight.use_global = True
        datarec.set_file_tracked(True)
        O.mesh.primitive_cube_add()
        C.object.name = "Box"
        for i in range(n):
            ob = D.objects.new(f"K{i}", None)
            C.collection.objects.link(ob)
            ob.hide_viewport = True
        ob = D.objects.new("Lamp", D.lights.new("L", "POINT"))
        C.collection.objects.link(ob)
        ob.hide_viewport = True
        C.view_layer.objects.active = D.objects["Box"]
        done("Start")
        C.collection.objects.link(D.objects.new("New", None))       # (a step of the scene's: a jump over it compares every object)
        done("Add")
        for i in range(3):                      # (these have a step of their own)
            D.objects[f"K{i}"].location.y = 1
        done("Old")
        O.wm.save_as_mainfile(filepath=FILE)
        O.ed.undo_push(message="Start")
        before = steps()

        def kinds():
            return [D.objects[f"K{i}"] for i in range(n)]

        def typed(v):
            for ob in kinds():
                ob.location.x = v
            D.lights["L"].energy = v * 16
            done()

        if act != "typed after":
            typed(9)
            O.ed.undo_push(message="K")
        for x in (2, 3):
            D.objects["Box"].location.x = x
            done()
            runtime.commit_waiting()
            if act == "typed after" and x == 2:
                typed(9)
            O.ed.undo_push(message="Box")
        if act == "typed after":                # (the first undo keeps them, the second takes them back, the redo brings them)
            for op in (O.ed.undo, O.ed.undo, O.ed.redo):
                undo(op)
        else:
            undo()
        left = len(datarec._MARKED)
        if act == "twice":
            undo()
        elif act == "redo":
            undo(O.ed.redo)
        elif act == "jump":
            for _ in range(2):                  # (the first makes steps)
                goto(1)
                goto(len(runtime._groups(runtime._visible_uids())))
        elif act == "open":
            datarec.time = Slow()
            try:
                O.wm.save_as_mainfile(filepath=FILE)
            finally:
                datarec.time = real
            O.wm.open_mainfile(filepath=FILE)
            prefs.FORCE["record_scope"] = "EVERYTHING"
            done()
        elif act == "again":
            typed(9.5)
        want = 9.5 if act == "again" else 9
        O.wm.save_as_mainfile(filepath=FILE)
        now = steps()
        made = [v for k, v in now.items() if k not in before]
        held = sum(str(float(want)) in v for v in made), sum(str(want * 16.0) in v for v in made)
        got = [ob.location.x for ob in kinds()] + [D.lights["L"].energy / 16]
        if not left or got != [want] * (n + 1) or held != (n, 1) or before.items() - now.items():
            bad.append((act, left, held, got))
        typed(11)                               # and on
        D.objects["Box"].location.y = 4.25
        done()
        O.wm.save_as_mainfile(filepath=FILE)
        now, end = steps(), len(runtime._groups(runtime._visible_uids()))
        on = [sum(x in v for v in now.values()) for x in ("11.0", "4.25")]
        if on != [n, 1]:
            bad.append((act, "not recorded any more", on))
        for at in (end, 1, end):
            goto(at)
        if [ob.location.x for ob in kinds()] != [11] * n or steps() != now:
            bad.append((act, "the slider", len(steps()), len(now)))
    assert not bad, bad


def test_a_hidden_object_changed_along_with_a_visible_one_is_a_step():
    """A script, or Alt+Enter, sets a visible and a hidden object before one update: Blender names only the visible one."""
    bad = []
    for act in ("save", "jump", "undo"):
        for active in ("Hid", "Vis"):
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            C.scene.hindsight.use_global = True
            datarec.set_file_tracked(True)
            for n in ("Vis", "Hid"):
                O.mesh.primitive_cube_add()
                C.object.name = n
            D.objects["Hid"].hide_viewport = True
            C.view_layer.objects.active = D.objects[active]
            done("Start")
            done()
            O.ed.undo_push(message="Start")
            first = steps()
            for k, x in enumerate((7.25, 8.5, 9.75)):       # (the act comes after the first: the next ones go on from there)
                for n in ("Vis", "Hid"):
                    D.objects[n].location.x = x
                done("Value" if act == "undo" else None)
                O.ed.undo_push(message="Value")
                end = len(runtime._groups(runtime._visible_uids()))
                if act == "undo" and not k:
                    O.ed.undo()
                    done()
                    O.ed.redo()
                    done()
                elif act == "jump":
                    goto(0)
                    goto(len(runtime._groups(runtime._visible_uids())))
                else:
                    O.wm.save_as_mainfile(filepath=FILE)
                    done()
                got = {n: (D.objects[n].location.x, sum(str(x) in v for (h, _s), v in steps().items() if h == getattr(runtime.reg().history_for(datarec.idmap.uid_of(D.objects[n])), "uid", 0)))
                       for n in ("Vis", "Hid")}
                if got != {n: (x, 1) for n in got} or first.keys() - steps().keys():
                    bad.append((act, active, k, got))
            now = steps()
            for at in (0, end, 1, end + 1):
                goto(at)
            if steps() != now or [D.objects[n].location.x for n in ("Vis", "Hid")] != [9.75] * 2:
                bad.append((act, active, "the slider", len(now), len(steps())))
    assert not bad, bad


if __name__ == "__main__":
    if os.environ.get("TYPED_TREE"):            # the table beside another tree
        import hindsight
        print("RESULT", hindsight.__file__, bpy.app.version_string, os.environ.get("PYTHONHASHSEED"))
        for c in cells(*(a.split(",") for a in sys.argv[1:])):
            print("RESULT", *c, flush=True)
        os._exit(0)
    H.run(test_a_number_typed_where_blender_does_not_look_is_a_step_and_stays)
    H.run(test_hidden_objects_are_marked_and_compared_when_a_jump_or_a_save_meets_them)
    H.run(test_a_save_that_ran_out_of_time_leaves_the_rest_marked)
    H.run(test_a_mark_outlives_what_a_person_does_next)
    H.run(test_a_hidden_object_changed_along_with_a_visible_one_is_a_step)
    H.run(test_what_the_look_before_an_undo_had_no_time_for_is_still_a_step)
    H.finish()
