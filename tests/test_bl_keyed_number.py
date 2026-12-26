"""#912: the number of a keyed Value node. What a person types is one step and comes back; what only the curve computed is no
step, and a slider move never cuts one (WHICH steps exist is compared, not how many)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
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


def there_and_back():
    """The slider to 0 and to the end, twice: no step made, none cut."""
    before = steps()
    for _ in range(2):
        for end in (False, True):
            if C.scene.hindsight.use_global:
                runtime.goto(C, runtime.scrub_info(C)["len"] if end else 0)
            else:
                for h in list(runtime.reg().histories.values()):
                    runtime._goto_history(h, len(h.entries) if end else 0, True)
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


if __name__ == "__main__":
    for test in (test_a_drag_and_then_its_key_stay, test_the_curves_number_typed_after_a_slider_move_is_a_step,
                 test_the_number_shown_typed_on_a_hidden_object_makes_no_step):
        H.run(test)
    H.finish()
