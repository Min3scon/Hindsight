"""#912: the number of a keyed Value node. What a person types is one step and comes back; what only the curve computed is no
step, and a slider move never cuts one (WHICH steps exist is compared, not how many)."""
import contextlib, os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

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


def start(own):
    """0.0 keyed at frame 1 and 1.0 at frame 20, recorded at frame 1."""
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
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = not own
    datarec.set_file_tracked(True)
    C.scene.frame_set(1)
    done("Start")
    done("Start")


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


if __name__ == "__main__":
    for test in (test_a_drag_and_then_its_key_stay, test_the_curves_number_typed_after_a_slider_move_is_a_step,
                 test_the_number_shown_typed_on_a_hidden_object_makes_no_step, test_a_key_on_the_number_shown_keeps_it,
                 test_the_number_shown_typed_comes_back, test_the_last_number_typed_again_after_a_frame_change_is_a_step,
                 test_what_only_the_curve_plays_is_no_step,
                 test_a_number_blender_clamps_is_the_curves, test_a_jump_that_fails_leaves_no_old_number):
        H.run(test)
    H.finish()
