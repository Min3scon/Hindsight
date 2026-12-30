"""#912: the number of a keyed Value node. What a person types is one step and comes back; what only the curve computed is no
step, and a slider move never cuts one (WHICH steps exist is compared, not how many)."""
import contextlib, os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import datarec, log, prefs, runtime
from hindsight.bl.adapters import keyed
from hindsight.bl.adapters.drivers import _fcurves

C, D = bpy.context, bpy.data
PATH = 'nodes["Value"].outputs[0].default_value'


def out():
    return D.materials["Paint"].node_tree.nodes["Value"].outputs[0]


def done(label=None):
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()
    if label:
        datarec.finish_operation(label)
    C.view_layer.update()


def steps():
    """The steps that exist, by history and number."""
    return {(h.uid, h.step(i).seq) for h in runtime.reg().histories.values() for i in range(len(h.entries))}


def typed(v):
    """A person types it. -> the steps that made"""
    before = steps()
    out().default_value = v
    done("Value")
    done()
    assert before <= steps(), "typing cut a step"
    return len(steps() - before)


def start(own, first=None, more=None):
    """0.0 keyed at frame 1 and 1.0 at frame 20, recorded at frame 1 (first: a number typed there before that;
    more: done before recording)."""
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    C.object.name = "Box"
    m = D.materials.new("Paint")
    m.use_nodes = True
    C.object.data.materials.append(m)
    m.node_tree.nodes.new("ShaderNodeValue")
    for frame, v in ((1, 0.0), (20, 1.0)):
        out().default_value = v
        m.node_tree.keyframe_insert(PATH, frame=frame)
    if more:
        more()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = not own
    if first is not None:
        C.scene.frame_set(1)
        out().default_value = first
    datarec.set_file_tracked(True)
    if first is None:
        C.scene.frame_set(1)
    done("Start")
    done("Start")


def curve():
    nt = D.materials["Paint"].node_tree
    return next(iter(_fcurves(nt.animation_data.action, getattr(nt.animation_data, "action_slot", None))))


def go(at):
    """The slider to this place (None: the end, below 0: from the end)."""
    def place(n):
        return n if at is None else max(0, n + at) if at < 0 else min(at, n)
    if C.scene.hindsight.use_global:
        runtime.goto(C, place(runtime.scrub_info(C)["len"]))
    else:
        for h in list(runtime.reg().histories.values()):
            runtime._goto_history(h, place(len(h.entries)), True)


def there_and_back():
    """The slider to 0, the end, 1 and the end: no step made, none cut."""
    before = steps()
    for _ in range(2):
        for at in (0, None, 1, None):
            go(at)
            done()
            done()
            assert steps() == before, f"cut {before - steps()}, made {steps() - before}"


def shows(v):
    assert abs(out().default_value - v) < 1e-6, out().default_value


def both(test):
    def run():
        for own in (False, True):
            start(own)
            test()
    run.__name__ = test.__name__
    return run


@both
def test_a_drag_and_then_its_key_stay():
    assert typed(0.7) == 1
    D.materials["Paint"].node_tree.keyframe_insert(PATH, frame=1)
    done("Insert Keyframe")
    done()
    there_and_back()
    shows(0.7)


@both
def test_the_curves_number_typed_after_a_slider_move_is_a_step():
    assert typed(0.7) == 1
    there_and_back()
    shows(0.7)
    assert typed(0.0) == 1
    there_and_back()
    shows(0.0)


@both
def test_the_number_shown_typed_on_a_hidden_object_makes_no_step():
    D.objects["Box"].hide_viewport = True
    done("Hide")
    C.scene.frame_set(20)
    done()
    assert typed(1.0) == 0
    there_and_back()
    shows(1.0)


@both
def test_a_key_on_the_number_shown_keeps_it():
    C.scene.frame_set(10)
    done()
    v = out().default_value
    assert 0.0 < v < 1.0, v
    D.materials["Paint"].node_tree.keyframe_insert(PATH, frame=10)
    done("Insert Keyframe")
    done()
    there_and_back()
    shows(v)


@both
def test_the_number_shown_typed_comes_back():
    assert typed(0.7) == 1
    C.scene.frame_set(20)
    done()
    assert typed(1.0) == 0
    there_and_back()
    shows(1.0)


@both
def test_the_last_number_typed_again_after_a_frame_change_is_a_step():
    assert typed(0.7) == 1
    C.scene.frame_set(5)
    done()
    C.scene.frame_set(1)
    done()
    assert out().default_value == 0.0
    D.objects["Box"].location.x += 1
    done("Move")
    assert typed(0.7) == 1
    there_and_back()
    shows(0.7)


@both
def test_what_only_the_curve_plays_is_no_step():
    assert typed(0.7) == 1
    before = steps()
    there_and_back()
    for hide in (False, True):
        D.objects["Box"].hide_viewport = hide
        done("Hide")
        before = steps()
        for frame in (20, 7, 1, 20):
            C.scene.frame_set(frame)
            done()
            D.materials["Paint"].node_tree.update_tag()
            done()
            assert steps() == before, (hide, frame, steps() - before)


@both
def test_a_number_blender_clamps_is_the_curves():
    """The curves give 20000 and a colour below 0: Blender plays the nearest number it allows."""
    nt = D.materials["Paint"].node_tree
    rgb = nt.nodes.new("ShaderNodeRGB").name        # (5.x calls it "Color")
    path = PATH.replace("Value", rgb)
    nt.keyframe_insert(path, frame=1)
    nt.keyframe_insert(path, frame=20)
    a = nt.animation_data.action
    for f in a.fcurves if hasattr(a, "fcurves") else a.layers[0].strips[0].channelbags[0].fcurves:
        f.keyframe_points[1].co[1] = 20000.0 if f.data_path == PATH else -0.5
        f.update()
    nt.update_tag()
    done("Curves")
    done()
    before = steps()
    for frame in (20, 1, 20):
        C.scene.frame_set(frame)
        done()
        D.objects["Box"].update_tag()
        nt.update_tag()
        done()
        assert steps() == before, (frame, steps() - before)
    now = (out().default_value, tuple(nt.nodes[rgb].outputs[0].default_value))
    print("INFO played", now)
    there_and_back()
    assert (out().default_value, tuple(nt.nodes[rgb].outputs[0].default_value)) == now


@both
def test_a_jump_that_fails_leaves_no_old_number():
    assert typed(0.7) == 1
    D.objects["Box"].location.x += 1
    done("Move")
    with mock.patch.object(datarec, "write", side_effect=RuntimeError("no")) as write, contextlib.suppress(RuntimeError):
        go(0)
    assert write.called
    done()
    assert typed(0.3) == 1
    D.objects["Box"].location.x += 1
    done("Move")
    before = steps()
    go(-1)
    shows(0.3)
    done()
    go(None)
    done()
    shows(0.3)
    assert steps() == before


@both
def test_a_number_typed_comes_back_after_frame_changes_in_the_middle():
    assert typed(0.7) == 1
    D.objects["Box"].location.x += 1
    done("Move")
    before = steps()
    go(-1)
    done()
    for frame in (5, 1):
        C.scene.frame_set(frame)
        done()
    go(0)
    done()
    go(None)
    done()
    assert steps() == before
    shows(0.7)


@both
def test_the_number_of_an_object_hidden_later_comes_back():
    """Hidden, Blender doesn't play its keyframes; the slider shows it, and then it does."""
    assert typed(0.7) == 1
    D.objects["Box"].hide_viewport = True
    done("Hide")
    C.scene.frame_set(20)
    done()
    shows(0.7)
    before = steps()
    for at in (-1, None):       # (only the hiding is written: nothing says that its material is touched)
        go(at)
        done()
        done()
        shows(0.7)
    assert steps() == before
    there_and_back()
    shows(0.7)


@both
def test_the_slider_leaves_a_number_typed_while_hidden():
    """Blender tells nobody of it, so it may be in no step; the slider must not take it all the same."""
    D.objects["Box"].hide_viewport = True
    done("Hide")
    C.scene.frame_set(20)
    done()
    typed(0.3)
    there_and_back()
    shows(0.3)


@both
def test_an_error_while_a_number_is_recorded_costs_no_step():
    with mock.patch.object(keyed, "_curves", side_effect=RuntimeError(f"planted {C.scene.hindsight.use_global}")) as planted, \
            mock.patch.object(log, "_emit") as told:
        assert typed(0.7) == 1
        assert typed(0.6) == 1
    assert planted.call_count > 1
    assert len([c for c in told.call_args_list if "planted" in str(c) and "Keyed numbers" in str(c)]) == 1, told.call_args_list
    assert typed(0.5) == 1
    there_and_back()
    shows(0.5)


@both
def test_a_strip_at_half_strength_makes_no_step():
    """The number is a mix then: what the active action's curve gives is not what Blender plays."""
    ad = D.materials["Paint"].node_tree.animation_data
    s = ad.nla_tracks.new().strips.new("S", 1, ad.action)
    if hasattr(s, "action_slot"):
        s.action_slot = ad.action_slot
    ad.action_influence = 0.5
    ad.action.update_tag()
    done("Strip")
    done()
    typed(0.7)
    before = steps()
    for frame in (20, 7, 1):
        C.scene.frame_set(frame)
        done()
        D.objects["Box"].update_tag()
        D.materials["Paint"].node_tree.update_tag()
        done()
        assert steps() == before, (frame, steps() - before)


@both
def test_a_colour_with_one_channel_driven():
    nt = D.materials["Paint"].node_tree
    rgb = nt.nodes.new("ShaderNodeRGB").name
    path = PATH.replace("Value", rgb)
    for i in (1, 2, 3):
        nt.keyframe_insert(path, index=i, frame=1)
    nt.driver_add(path, 0).driver.expression = "0.25"
    done("Colour")
    done()
    nt.nodes[rgb].outputs[0].default_value[1] = 0.9
    done("Value")
    done()
    with mock.patch.object(log, "error_once") as told:
        there_and_back()
    assert not told.called, told.call_args
    assert abs(nt.nodes[rgb].outputs[0].default_value[1] - 0.9) < 1e-6


@both
def test_after_blenders_undo():
    bpy.ops.ed.undo_push(message="a")
    assert typed(0.7) == 1
    bpy.ops.ed.undo_push(message="b")
    D.objects["Box"].location.x += 1
    done("Move")
    bpy.ops.ed.undo_push(message="c")
    bpy.ops.ed.undo()
    before = steps()
    done()
    done()
    print("INFO undo", out().default_value, len(steps() - before), len(before - steps()))
    assert before == steps(), "Blender's undo made or cut a step"
    out().default_value = 0.0       # (the curve's own number; the undone Move ahead of it may go)
    done("Value")
    done()
    assert steps() - before, "no step"
    there_and_back()
    shows(0.0)


@both
def test_an_error_is_told_once_and_the_number_stays_recorded():
    assert typed(0.7) == 1
    before = steps()
    for name in ("touch", "settle_curves"):
        with mock.patch.object(keyed, name, side_effect=RuntimeError(f"planted {name} {C.scene.hindsight.use_global}")) as planted, \
                mock.patch.object(log, "_emit") as told:
            for at in (0, None, 0, None):
                go(at)
        assert planted.call_count > 1, name
        assert len([c for c in told.call_args_list if "planted" in str(c) and "keyed number" in str(c)]) == 1, told.call_args_list
        assert steps() == before
        go(0)
        go(None)
        shows(0.7)
    there_and_back()
    shows(0.7)


@both
def test_a_jump_that_fails_halfway_leaves_no_old_number():
    assert typed(0.7) == 1
    D.objects["Box"].location.x += 1
    done("Move")
    write = datarec.write

    def half(*a, **k):
        write(*a, **k)
        raise RuntimeError("no")
    with mock.patch.object(datarec, "write", side_effect=half) as wrote, contextlib.suppress(RuntimeError):
        go(0)
    assert wrote.called
    done()
    assert not keyed._WHOLE and not keyed._TOUCHED
    typed(0.3)
    there_and_back()
    shows(0.3)


@both
def test_a_number_typed_while_the_curve_is_muted_is_a_step():
    """A muted curve plays nothing, so its number typed is the person's."""
    curve().mute = True
    done("Mute")
    C.scene.frame_set(20)
    done()
    assert typed(1.0) == 1
    there_and_back()
    shows(1.0)


@both
def test_deleting_a_keyframe_keeps_the_number_typed_before():
    assert typed(0.7) == 1
    D.materials["Paint"].node_tree.keyframe_delete(PATH, frame=1)
    done("Delete Keyframe")
    done()
    go(-1)
    done()
    shows(0.7)


@both
def test_the_played_number_is_not_written_into_an_older_step():
    n = D.materials["Paint"].node_tree.nodes.new("ShaderNodeValue")
    n.name = "Driven"
    driver = n.outputs[0].driver_add("default_value").driver
    driver.expression = "frame * 0.01"
    done("Driver")
    done()
    assert typed(0.7) == 1
    C.scene.frame_set(10)
    done()
    driver.expression = "frame * 0.02"
    done("Driver")
    done()
    assert typed(0.3) == 1
    C.scene.frame_set(1)
    done()
    there_and_back()
    for at in (-3, -2):
        go(at)
        done()
        done()
    shows(0.7)


@both
def test_a_step_after_frame_changes_holds_only_what_was_done():
    """Blender plays the keyframes, but the record of the material is still the one from before."""
    assert typed(0.7) == 1
    there_and_back()
    for frame in (5, 1):
        C.scene.frame_set(frame)
        done()
    before = steps()
    D.objects["Box"].location.x += 1
    done("Move")
    new = steps() - before
    assert len(new) == 1
    held = repr([h.step(i).records for h in runtime.reg().histories.values() for i in range(len(h.entries)) if (h.uid, h.step(i).seq) in new])
    assert "location" in held and "roughness" not in held, held[:300]


def rough():
    next(n for n in D.materials["Paint"].node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled").inputs["Roughness"].default_value = 0.9


def shown():
    return {(m.name, n.name): round(n.outputs[0].default_value, 4) for m in D.materials if m.name in ("Paint", "Two")
            for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeValue"}


def every_place(*acts, back=1, ways=(None, True)):
    """Each act (frame, what is done) is one step; its place shows what was there then, from the end and from the start, and
    the end what it showed (back: the frame the slider is moved at)."""
    was = []
    for frame, act in acts:
        if frame != C.scene.frame_current:      # (else Blender plays the curve over what was typed)
            C.scene.frame_set(frame)
            done()
        before = steps()
        act()
        done("Value")
        done()
        assert before < steps() and len(steps() - before) == 1, (before - steps(), steps() - before)
        was.append(shown())
    C.scene.frame_set(back)
    done()
    was[-1], all_steps, bad = shown(), steps(), []
    for way in ways:
        way = way and -len(acts)        # (the place before the first of them)
        for ahead in range(1, len(acts)):
            for at in (way, -ahead, None):
                go(at)
                done()
                done()
                if at != way and shown() != was[-1 - (ahead if at is not None else 0)]:
                    bad.append((way, ahead, at, shown()))
    assert not bad, (bad, was)
    assert steps() == all_steps, (all_steps - steps(), steps() - all_steps)


def number(v, name="Value", of="Paint"):
    return lambda: setattr(D.materials[of].node_tree.nodes[name].outputs[0], "default_value", v)


@both
def test_another_setting_after_a_frame_change():
    every_place((1, number(0.7)), (10, rough))


@both
def test_another_setting_seen_at_its_own_frame():
    every_place((1, number(0.7)), (10, rough), back=10)


@both
def test_another_setting_and_then_a_number():
    every_place((1, number(0.7)), (10, rough), (10, number(0.3)))


@both
def test_a_second_keyed_node():
    nt = D.materials["Paint"].node_tree
    nt.nodes.new("ShaderNodeValue").name = "B"
    for frame, v in ((1, 0.0), (20, 1.0)):
        nt.nodes["B"].outputs[0].default_value = v
        nt.keyframe_insert('nodes["B"].outputs[0].default_value', frame=frame)
    C.scene.frame_set(1)
    done("Ready")
    done()
    every_place((1, number(0.7)), (10, number(0.2, "B")))


@both
def test_there_and_back_and_then_another_setting():
    assert typed(0.7) == 1
    there_and_back()
    C.scene.frame_set(10)
    done()
    rough()
    done("Roughness")
    done()
    for way in (None, 0):
        go(way)
        done()
        go(-1)
        done()
        shows(0.7)


def test_two_materials_on_one_action():
    """From the start; from the end only the other material's steps are crossed (#1037)."""
    start(False)
    m = D.materials.new("Two")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeValue")
    of, ad = D.materials["Paint"].node_tree.animation_data, m.node_tree.animation_data_create()
    ad.action = of.action
    if hasattr(ad, "action_slot"):
        ad.action_slot = of.action_slot
    ob = D.objects.new("Box2", D.meshes.new("Box2"))
    C.collection.objects.link(ob)
    ob.data.materials.append(m)
    C.scene.frame_set(1)
    done("Ready")
    done()
    every_place((1, number(0.7)), (1, number(0.4, of="Two")), (20, number(0.2, of="Two")), ways=(True,))


def test_a_number_typed_on_a_hidden_object_in_the_middle_stays():
    """Typed while the slider stands back: one act at most, and the way to the end leaves it."""
    start(False)
    m = D.materials.new("Two")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeValue")
    ob = D.objects.new("Box2", D.meshes.new("Box2"))
    C.collection.objects.link(ob)
    ob.data.materials.append(m)
    done("Ready")
    done()
    assert typed(0.7) == 1
    D.objects["Box"].hide_viewport = True
    done("Hide")
    number(0.4, of="Two")()
    done("Value")
    done()
    C.scene.frame_set(1)
    done()
    go(-3)
    done()
    go(-1)
    done()
    done()
    before = steps()
    out().default_value = 0.3
    done("Value")
    done()
    made, cut = steps() - before, before - steps()
    assert len(made) <= 1 and (made or not cut), (made, cut)
    before = steps()
    for at in (None, -1, None):
        go(at)
        done()
        done()
        if at is None:
            shows(0.3)
    assert steps() == before, (before - steps(), steps() - before)


@both
def test_the_same_number_typed_again_at_another_frame():
    """Right from the start, no step made or cut. Two steps back from the END it shows 0.461: known, #1056."""
    every_place((1, number(0.7)), (10, number(0.7)), (20, number(0.2)), ways=(True,))
    there_and_back()
    before = steps()
    for at in (-1, -2, None):
        go(at)
        done()
        done()
        assert steps() == before, (at, before - steps(), steps() - before)


@both
def test_the_slider_at_another_frame_and_then_another_setting():
    """Right from the start, no step made or cut. One step back from the END it shows 0.461: known, #1056."""
    for frame in (10, 5):       # (there, and one frame change later)
        start(not C.scene.hindsight.use_global)
        assert typed(0.7) == 1
        C.scene.frame_set(10)
        done()
        there_and_back()
        C.scene.frame_set(frame)
        done()
        before = steps()
        rough()
        done("Roughness")
        done()
        assert before < steps() and len(steps() - before) == 1, (before - steps(), steps() - before)
        before = steps()
        for at in (-1, None, 0, -1):
            go(at)
            done()
            done()
            assert steps() == before, (at, before - steps(), steps() - before)
        shows(0.7)


def test_a_jump_over_another_material_keeps_what_the_steps_hold():
    """The jump writes the other one's record, and the object's values were a new dict after it (#924 with #1024)."""
    def second():
        D.materials.new("Red").use_nodes = True
        C.object.data.materials.append(D.materials["Red"])

    for own in (False, True):
        start(own, more=second)
        assert typed(0.7) == 1
        next(n for n in D.materials["Red"].node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled").inputs["Metallic"].default_value = 0.3
        done("Metallic")
        C.scene.frame_set(10)
        done()
        for at in (0, None, -1, None):
            go(at)
            done()
            done()
        before = steps()
        rough()
        done("Roughness")
        done()
        assert before < steps() and len(steps() - before) == 1, (before - steps(), steps() - before)
        held = [keyed._number(a, "Value") for h in runtime.reg().histories.values() for i in range(len(h.entries))
                if (h.uid, h.step(i).seq) not in before for r in h.step(i).records for a, _b in getattr(r, "changes", {}).values()
                if isinstance(a, dict) and "tree" in a]
        assert len(held) == 1 and abs(held[0] - 0.7) < 1e-6, held


def test_what_the_steps_hold_is_kept_until_the_next_step():
    """Straight on the two functions: a step's old side is the number of the step before, unless that one is typed again."""
    def rec(v):
        return {"tree": {"node": {"Value": {"out": v}}}}

    vals, k = {"k": rec(0.7)}, "k"
    keyed._OWN.clear()
    for played in (0.461, 0.2):         # (two frame changes, no step between)
        keyed._take("u", vals, k, {"Value": played})
    for new, old in ((rec(0.3), 0.7), (None, 0.7), (rec(0.7), 0.2)):       # (None: the material is gone)
        changes = {k: (vals[k], new)}
        keyed.own_numbers("u", vals, changes, {})
        assert keyed._number(changes[k][0], "Value") == old, (new, changes)
    keyed._OWN.clear()


def test_the_end_of_a_material_that_is_gone_is_left_alone():
    start(False)
    assert typed(0.7) == 1
    go(0)
    assert keyed._END
    for end, _nums, (_uid, k), st in list(keyed._END.values()):
        for gone in (None, "gone"):
            with mock.patch.dict(st.values, {k: gone}), mock.patch.object(keyed, "_WHOLE", [None, end[0]]):
                keyed._TOUCHED.clear()
                keyed.arrive()
                assert not keyed._TOUCHED


def test_a_jump_keeps_nothing_and_leaves_a_material_of_an_older_end():
    start(False)
    assert typed(0.7) == 1
    go(0)
    go(None)
    assert not keyed._WHOLE and keyed._OWN      # (before the timer runs)
    done()
    D.objects["Box"].location.x += 1
    done("Move")
    done()
    with mock.patch.object(keyed, "settle_curves", wraps=keyed.settle_curves) as looked:
        go(-1)
        go(None)
    assert not looked.called
    shows(0.7)
    datarec.forget()
    assert not keyed._OWN


def test_a_node_deleted_on_a_hidden_object_in_the_middle_stops_no_jump():
    start(False)
    assert typed(0.7) == 1
    D.objects["Box"].hide_viewport = True
    done("Hide")
    bpy.ops.mesh.primitive_cube_add()
    done("Add")
    done()
    go(-3)
    done()
    go(-1)
    done()
    nt, before = D.materials["Paint"].node_tree, steps()
    nt.nodes.remove(nt.nodes["Value"])
    go(None)
    done()
    assert before <= steps()


def test_a_number_typed_before_recording_began_stays():
    for own in (False, True):
        start(own, 0.7)
        shows(0.7)
        D.materials["Paint"].roughness = 0.9
        done("Roughness")
        go(-1)
        done()
        shows(0.7)
        go(None)
        done()
        shows(0.7)


def key_in_one_go(v, sock=out, path=PATH):
    sock().default_value = v
    D.materials["Paint"].node_tree.keyframe_insert(path, frame=C.scene.frame_current)


def places_of_a_key(v, sock=out, path=PATH, below=True):
    """Typed and keyed in one go is one step: the place before it shows what was there, to the last digit, from both ends."""
    def now():
        x = sock().default_value
        return x if isinstance(x, float) else list(x)
    was, before = now(), steps()
    key_in_one_go(v, sock, path)
    done("Value")
    done()
    assert before < steps() and len(steps() - before) == 1, (before - steps(), steps() - before)
    then = now()
    D.objects["Box"].location.x += 1
    done("Move")
    all_steps = steps()
    below = ((0, None), (-2, was), (-1, then), (0, None), (-1, then), (-2, was)) if below else ()
    for at, want in ((-1, then), (-2, was), (-1, then), (None, then), (-2, was), (None, then), *below):
        go(at)
        done()
        done()
        assert want is None or now() == want, (at, now(), want)
    assert steps() == all_steps, (all_steps - steps(), steps() - all_steps)


@both
def test_typed_and_keyed_in_one_go():
    C.scene.frame_set(10)
    done()
    assert 0.4 < out().default_value < 0.5
    places_of_a_key(0.9)


@both
def test_typed_then_typed_again_and_keyed_in_one_go():
    C.scene.frame_set(10)
    done()
    assert typed(0.7) == 1
    places_of_a_key(0.9)


@both
def test_a_colour_typed_and_keyed_in_one_go():
    nt = D.materials["Paint"].node_tree
    name = nt.nodes.new("ShaderNodeRGB").name
    path = f'nodes["{name}"].outputs[0].default_value'
    def sock():
        return D.materials["Paint"].node_tree.nodes[name].outputs[0]
    for frame, v in ((1, (0.0, 0.1, 0.2, 1.0)), (20, (1.0, 0.7, 0.4, 1.0))):
        C.scene.frame_set(frame)
        key_in_one_go(v, sock, path)
        done("Colour")
        done()
    C.scene.frame_set(10)
    done()
    assert 0.1 < sock().default_value[0] < 0.9
    places_of_a_key((0.9, 0.8, 0.3, 1.0), sock, path, below=False)      # (from below: the number it had at frame 20)


@both
def test_a_file_saved_and_opened_between_a_number_and_its_key():
    import tempfile
    C.scene.frame_set(10)
    done()
    assert typed(0.7) == 1
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "keyed.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
    done()
    done()
    assert 0.4 < out().default_value < 0.5      # (Blender plays the curve when it opens a file)
    places_of_a_key(0.9, below=False)       # (from below: the 0.7 its step recorded)


@both
def test_an_error_in_what_a_step_holds_costs_no_step():
    class Planted(dict):
        def get(self, *_):
            raise RuntimeError("planted")
    with mock.patch.object(keyed, "_OWN", Planted()), mock.patch.object(log, "_emit"):
        assert typed(0.7) == 1
        assert typed(0.6) == 1
    there_and_back()
    shows(0.6)


@both
def test_an_error_while_an_old_curve_is_worked_out_costs_no_step():
    C.scene.frame_set(10)
    done()
    before, files = steps(), {x.session_uid for x in D.user_map()}
    key_in_one_go(0.9)
    with mock.patch.object(keyed, "_at", side_effect=RuntimeError("planted")) as planted, mock.patch.object(log, "_emit"):
        done("Value")
        done()
    assert planted.called and len(steps() - before) == 1 and before < steps()
    assert {x.session_uid for x in D.user_map()} == files
    there_and_back()
    shows(0.9)


def ends_of_a_key(trees, first):
    """0.9 typed and keyed in the first tree is one step: place 0 shows what all trees had there at one time, the end the last."""
    def now():
        return [round(t().nodes["Value"].outputs[0].default_value, 3) for t in trees]
    before = steps()
    trees[0]().nodes["Value"].outputs[0].default_value = 0.9
    trees[0]().keyframe_insert(PATH, frame=C.scene.frame_current)
    done("Value")
    done()
    assert before < steps() and len(steps() - before) == 1, (before - steps(), steps() - before)
    last = now()
    D.objects["Box"].location.x += 1
    done("Move")
    all_steps = steps()
    for at in (0, None, -1, None, -1, -2, -3, 0, 1, None):
        go(at)
        done()
        done()
        assert now() in (first if at == 0 else [last] if at in (None, -1) else [now()]), (at, now())
    assert steps() == all_steps, (all_steps - steps(), steps() - all_steps)


def tree(name="Paint"):
    return D.materials[name].node_tree


def to_frame_10():
    C.scene.frame_set(10)
    done()
    done()


def test_a_node_in_a_group_typed_and_keyed_in_one_go():
    def group():
        g = D.node_groups.new("Grp", "ShaderNodeTree")
        g.nodes.new("ShaderNodeValue")
        tree().nodes.new("ShaderNodeGroup").node_tree = g
        for frame, v in ((1, 0.0), (20, 1.0)):
            g.nodes["Value"].outputs[0].default_value = v
            g.keyframe_insert(PATH, frame=frame)
    for own in (False, True):
        start(own, more=group)
        to_frame_10()
        ends_of_a_key([lambda: D.node_groups["Grp"]], [[0.0], [0.461]])


def test_one_of_two_materials_on_one_action_typed_and_keyed_in_one_go():
    """An action two materials play is in no step: their numbers are plain ones. Frames alone make no step, the act makes one."""
    def two():
        ob = D.objects.new("Box2", D.objects["Box"].data.copy())
        C.collection.objects.link(ob)
        m = D.materials["Paint"].copy()
        m.name = "Two"
        ob.data.materials[0] = m
    for own in (False, True):
        start(own, 0.0, two)
        before = steps()
        for frame in (2, 3, 4, 20, 1, 20, 10):
            C.scene.frame_set(frame)
            done()
            done()
        assert steps() == before, (before - steps(), steps() - before)
        tree("Two").nodes["Value"].outputs[0].default_value = 0.7
        done("Value")
        done()
        before = steps()
        out().default_value = 0.9
        tree().keyframe_insert(PATH, frame=10)
        done("Value")
        done()
        assert before < steps() and len(steps() - before) == 1, (own, before - steps(), steps() - before)
        shows(0.9)
        before = steps()
        for at in (0, None, -1, None):      # (which numbers the places between show: #1056)
            go(at)
            done()
            done()
        assert steps() == before, (own, before - steps(), steps() - before)


def test_the_first_keys_in_one_go_and_then_a_key():
    """Before its first keys the material has no action: no curve plays there."""
    for own in (False, True):
        start(own, 0.0, lambda: tree().animation_data_clear())
        for frame, v in ((1, 0.0), (20, 1.0)):
            out().default_value = v
            tree().keyframe_insert(PATH, frame=frame)
        out().default_value = 0.0
        done("Two keys")
        to_frame_10()
        assert round(out().default_value, 3) == 0.461
        ends_of_a_key([tree], [[0.0]])


@both
def test_the_action_taken_away_after_a_slider_move_at_another_frame():
    """The step that takes the action away holds the number typed at frame 1, not what the curve played at frame 10."""
    assert typed(0.7) == 1
    to_frame_10()
    there_and_back()
    before = steps()
    tree().animation_data_clear()
    done("Clear")
    done()
    assert before < steps(), before - steps()
    before = steps()
    go(-1)
    done()
    shows(0.7)
    assert steps() == before, (before - steps(), steps() - before)


@both
def test_the_place_before_a_key_at_another_frame_shows_the_curve():
    C.scene.frame_set(5)
    done()
    played = out().default_value
    to_frame_10()
    assert abs(out().default_value - played) > 0.1
    key_in_one_go(0.9)
    done("Value")
    done()
    C.scene.frame_set(5)
    done()
    before = steps()
    go(-1)
    done()
    shows(played)
    assert steps() == before, (before - steps(), steps() - before)


def test_a_colour_with_one_keyed_channel_typed_and_keyed_whole_in_one_go():
    """The channels no curve plays come back as they were typed."""
    def sock():
        return tree().nodes["RGB"].outputs[0]
    path = PATH.replace("Value", "RGB")
    def one_channel():
        tree().nodes.new("ShaderNodeRGB").name = "RGB"
        for frame, v in ((1, 0.0), (20, 1.0)):
            sock().default_value = (0.25, v, 0.75, 1.0)
            tree().keyframe_insert(path, index=1, frame=frame)
    for own in (False, True):
        start(own, more=one_channel)
        to_frame_10()
        places_of_a_key((0.9, 0.8, 0.3, 1.0), sock, path, below=False)


@both
def test_an_undo_no_step_shows_holds_the_number_of_the_step_before():
    """Two acts at two frames in one step, Ctrl+Z takes back one: no step shows that. Then the act again: "Undo in Blender"
    is a step first; the number typed is at its place, the curve plays at the others."""
    def metal(v):
        next(n for n in D.materials["Paint"].node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled").inputs["Metallic"].default_value = v
    assert typed(0.7) == 1
    was = [out().default_value]
    C.scene.frame_set(15)
    metal(0.2)
    bpy.ops.ed.undo_push(message="one")
    C.scene.frame_set(10)
    metal(0.4)
    bpy.ops.ed.undo_push(message="two")
    done("Both")
    done()
    was.append(out().default_value)
    before = steps()
    bpy.ops.ed.undo()
    done()
    done()
    assert before == steps(), "Blender's undo made or cut a step"
    was.append(out().default_value)
    metal(0.4)
    done("Value")
    done()
    labels = [h.step(i).label for h in runtime.reg().histories.values() for i in range(len(h.entries))]
    assert labels.count("Undo in Blender") == 1 and before < steps() and len(steps() - before) == 2, labels
    was.append(out().default_value)
    assert len({round(v, 3) for v in was[:3]}) == 3, was
    for at in (-1, -2, -3, None, -2, None):
        go(at)
        done()
        shows(0.7 if at == -3 else curve().evaluate(C.scene.frame_current))       # (what the curve plays now, not at the frame of the step)
    there_and_back()


@both
def test_the_slider_leaves_what_the_curve_plays_after_a_change_made_back():
    """A change made while the slider was back; then another frame: the slider put the number of the old frame on, and made a step of it."""
    C.scene.frame_set(2)
    done()
    D.materials["Paint"].node_tree.nodes.new("ShaderNodeMath")
    done("Node")
    for _ in range(2):
        D.objects["Box"].location.y += 0.3
        done("Move")
    go(-1)
    done()
    D.objects["Box"].location.x += 0.3
    done("Move")
    for frame, at in ((16, None), (8, None), (8, -1), (12, 1), (12, None)):
        C.scene.frame_set(frame)
        done()
        before = steps()
        go(at)
        if at is None:
            shows(curve().evaluate(frame))
        done()
        assert steps() == before, (frame, at, "cut", before - steps(), "made", steps() - before)



def keyed_thing(kind):
    """A keyed number of this kind, 0 to 1 over the frames 1 to 20 -> its owner's getter, its path, a tree to make a step in."""
    m, paint = D.materials.new("Paint"), None
    m.use_nodes = True
    C.object.data.materials.append(m)
    tree = lambda: D.materials["Paint"].node_tree       # noqa: E731
    own = tree
    if kind == "world":
        w = C.scene.world = C.scene.world or D.worlds.new("Sky")
        w.use_nodes, paint = True, w.name
        own = tree = lambda: D.worlds[paint].node_tree      # noqa: E731
    if kind == "group":
        D.node_groups.new("Group", "ShaderNodeTree")
        tree().nodes.new("ShaderNodeGroup").node_tree = D.node_groups["Group"]
        own = lambda: D.node_groups["Group"]        # noqa: E731
    if kind == "light":
        C.collection.objects.link(D.objects.new("Lamp", D.lights.new("Lamp", "POINT")))
        own, path = lambda: D.lights["Lamp"], "energy"
    elif kind == "object":
        own, path = lambda: D.objects["Box"], "location"
    else:
        node = own().nodes.new("ShaderNodeRGB" if kind == "rgb" else "ShaderNodeValue")
        node.name = "Keyed"
        path = 'nodes["Keyed"].outputs[0].default_value'
    holder, prop = own(), path
    if path.startswith("nodes"):
        holder, prop = own().nodes["Keyed"].outputs[0], "default_value"
    for frame, v in ((1, 0.0), (20, 1.0)):
        C.scene.frame_set(frame)
        setattr(holder, prop, v if isinstance(getattr(holder, prop), float) else (v,) * len(getattr(holder, prop)))
        own().keyframe_insert(path, frame=frame)
    return own, path, tree


def test_every_kind_shows_the_curve_at_every_place_and_frame():
    """Another object is moved: the jump plays an object that has nothing to do with the keyed number."""
    for kind in ("value", "rgb", "world", "group", "light", "object"):
        H.fresh()
        bpy.ops.mesh.primitive_cube_add()
        C.object.name = "Box"
        own, path, tree = keyed_thing(kind)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=6, ring_count=4)
        C.object.name = "Other"
        C.view_layer.objects.active = D.objects["Box"]
        prefs.FORCE["record_scope"] = "EVERYTHING"
        C.scene.hindsight.use_global = True
        datarec.set_file_tracked(True)
        C.scene.frame_set(1)
        done("Start")
        done("Start")

        def right(*where, own=own, path=path, kind=kind):
            ad = own().animation_data
            curves = [c for c in _fcurves(ad.action, getattr(ad, "action_slot", None)) if c.data_path == path]
            assert curves, (kind, where)
            for c in curves:
                v = own().path_resolve(path)
                v = v if isinstance(v, float) else v[c.array_index]
                assert abs(v - c.evaluate(C.scene.frame_current)) < 1e-4, (kind, where, "shows", v, "curve", c.evaluate(C.scene.frame_current))

        def move(axis):
            D.objects["Other"].location[axis] += 0.3
            done("Move")

        C.scene.frame_set(2)
        done()
        tree().nodes.new("ShaderNodeMath")
        done("Node")
        move(1)
        move(1)
        go(-1)
        done()
        move(0)
        made = steps()
        n = runtime.scrub_info(C)["len"]
        assert n >= 3, (kind, n)
        for frame in (2, 16, 7, 12):
            for at in (*range(n + 1), n, *reversed(range(n + 1)), None):
                C.scene.frame_set(frame if at != 1 else frame + 1)      # (the slider also right after a frame change)
                go(at)
                right(frame, at, "at once")
                done()
                right(frame, at, "later")
                assert steps() == made, (kind, frame, at, "cut", made - steps(), "made", steps() - made)


@both
def test_a_number_typed_shows_at_its_place_and_the_curve_at_the_others():
    """At frame 10 0.7 is typed, not keyed; then other frames and another setting: 0.7 is right at the place it was typed, at no other."""
    C.scene.frame_set(5)
    done()
    D.materials["Paint"].node_tree.nodes.new("ShaderNodeMath")
    done("Node")
    C.scene.frame_set(10)
    done()
    assert typed(0.7) == 1
    C.scene.frame_set(4)
    done()
    rough()
    done("Roughness")
    done()
    made = steps()
    for frame in (4, 15, 8):
        C.scene.frame_set(frame)
        done()
        for back in (-1, -2, None, -2, -1, None):       # (typed, before it, the last step)
            go(back)
            for _ in range(2):
                shows(0.7 if back == -1 else curve().evaluate(frame))
                done()
            assert steps() == made, (frame, back, "cut", made - steps(), "made", steps() - made)


if __name__ == "__main__":
    for test in (test_every_kind_shows_the_curve_at_every_place_and_frame, test_a_number_typed_shows_at_its_place_and_the_curve_at_the_others,
                 test_the_slider_leaves_what_the_curve_plays_after_a_change_made_back, test_a_drag_and_then_its_key_stay, test_the_curves_number_typed_after_a_slider_move_is_a_step,
                 test_the_number_shown_typed_on_a_hidden_object_makes_no_step, test_a_key_on_the_number_shown_keeps_it,
                 test_the_number_shown_typed_comes_back, test_the_last_number_typed_again_after_a_frame_change_is_a_step,
                 test_what_only_the_curve_plays_is_no_step,
                 test_a_number_blender_clamps_is_the_curves, test_a_jump_that_fails_leaves_no_old_number,
                 test_a_number_typed_comes_back_after_frame_changes_in_the_middle, test_the_number_of_an_object_hidden_later_comes_back,
                 test_the_slider_leaves_a_number_typed_while_hidden, test_an_error_while_a_number_is_recorded_costs_no_step,
                 test_a_strip_at_half_strength_makes_no_step, test_a_colour_with_one_channel_driven, test_after_blenders_undo, test_an_undo_no_step_shows_holds_the_number_of_the_step_before,
                 test_an_error_is_told_once_and_the_number_stays_recorded, test_a_jump_that_fails_halfway_leaves_no_old_number,
                 test_a_number_typed_while_the_curve_is_muted_is_a_step, test_deleting_a_keyframe_keeps_the_number_typed_before,
                 test_the_played_number_is_not_written_into_an_older_step, test_a_step_after_frame_changes_holds_only_what_was_done,
                 test_another_setting_after_a_frame_change, test_another_setting_seen_at_its_own_frame,
                 test_another_setting_and_then_a_number, test_a_second_keyed_node, test_there_and_back_and_then_another_setting,
                 test_two_materials_on_one_action, test_a_number_typed_on_a_hidden_object_in_the_middle_stays,
                 test_the_same_number_typed_again_at_another_frame, test_the_slider_at_another_frame_and_then_another_setting,
                 test_what_the_steps_hold_is_kept_until_the_next_step, test_the_end_of_a_material_that_is_gone_is_left_alone,
                 test_a_jump_keeps_nothing_and_leaves_a_material_of_an_older_end,
                 test_a_node_deleted_on_a_hidden_object_in_the_middle_stops_no_jump, test_a_number_typed_before_recording_began_stays,
                 test_typed_and_keyed_in_one_go, test_a_node_in_a_group_typed_and_keyed_in_one_go,
                 test_one_of_two_materials_on_one_action_typed_and_keyed_in_one_go, test_the_first_keys_in_one_go_and_then_a_key,
                 test_typed_then_typed_again_and_keyed_in_one_go,
                 test_a_colour_typed_and_keyed_in_one_go,
                 test_a_file_saved_and_opened_between_a_number_and_its_key,
                 test_an_error_in_what_a_step_holds_costs_no_step,
                 test_an_error_while_an_old_curve_is_worked_out_costs_no_step,
                 test_the_action_taken_away_after_a_slider_move_at_another_frame,
                 test_the_place_before_a_key_at_another_frame_shows_the_curve,
                 test_a_colour_with_one_keyed_channel_typed_and_keyed_whole_in_one_go):
        H.run(test)
    H.finish()
