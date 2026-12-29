"""A number Blender has several names for (a camera's lens and its angles, a bevel's width and percent, ...): keyed under one
name, no other name makes a step; changed by hand without a key, it is one step, right at every place."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs
from tests.test_bl_keyed_number import done, go, steps, there_and_back

C, D = bpy.context, bpy.data


def camera():
    return D.objects["Box"].data


def bevel():
    return D.objects["Box"].modifiers["M"]


def constraint():
    return D.objects["Box"].constraints["M"]


# keyed name, another name, the owner, its type, two keyed values, the other name by hand
KINDS = (("lens", "angle", camera, "", 20.0, 80.0, 0.5), ("lens", "angle_x", camera, "", 20.0, 80.0, 0.5),
         ("lens", "angle_y", camera, "", 20.0, 80.0, 0.5), ("sensor_width", "angle", camera, "", 20.0, 50.0, 0.5),
         ("sensor_height", "angle_y", camera, "", 10.0, 40.0, 0.5), ("sensor_fit", "angle", camera, "", "VERTICAL", "HORIZONTAL", 0.5),
         ("width", "width_pct", bevel, "BEVEL", 0.1, 0.9, 0.4), ("width_pct", "width", bevel, "BEVEL", 0.1, 0.9, 0.4),
         ("angle", "factor", bevel, "SIMPLE_DEFORM", 0.1, 0.9, 0.4), ("factor", "angle", bevel, "SIMPLE_DEFORM", 0.1, 0.9, 0.4),
         ("mute", "enabled", constraint, "COPY_ROTATION", False, True, False), ("enabled", "mute", constraint, "COPY_ROTATION", True, False, True),
         ("mix_mode", "use_offset", constraint, "COPY_ROTATION", "REPLACE", "ADD", True),
         ("use_offset", "mix_mode", constraint, "COPY_ROTATION", False, True, "ADD"))


def start(kind, keyed):
    name, _other, owner, of, a, b, _hand = kind
    H.fresh()
    if owner is camera:
        bpy.ops.object.camera_add()
    else:
        bpy.ops.mesh.primitive_cube_add()
    ob = C.object
    ob.name = "Box"
    if of:
        (ob.modifiers if owner is bevel else ob.constraints).new(name="M", type=of) if owner is bevel else setattr(ob.constraints.new(of), "name", "M")
    if keyed:
        for frame, v in ((1, a), (20, b)):
            setattr(owner(), name, v)
            owner().keyframe_insert(name, frame=frame)
    k = D.collections.new("Out")
    C.scene.collection.children.link(k)
    k.objects.link(ob)
    C.collection.objects.unlink(ob) if ob.name in C.collection.objects else None
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    datarec.set_file_tracked(True)
    C.scene.frame_set(1)
    done("Start")
    done("Start")


def quiet(frame):
    before = steps()
    C.scene.frame_set(frame)
    done("Select")
    done("Select")
    assert steps() == before, f"at frame {frame}: made {len(steps() - before)}, cut {len(before - steps())}"


def each(play):
    red = []
    for kind in KINDS:
        try:
            play(kind)
        except AssertionError as e:
            red.append(f"{kind[0]} ({kind[1]}): {str(e)[:120]}")
    assert not red, f"{len(red)} of {len(KINDS)}: " + "; ".join(red)


def keyed(kind):
    start(kind, True)
    quiet(9)
    C.scene.collection.objects.link(D.objects.new("E", None))
    before = steps()
    done("Add")
    assert len(steps() - before) == 1, f"an object added: {len(steps() - before)} steps"
    quiet(20)
    there_and_back()
    out = C.view_layer.layer_collection.children["Out"]
    before = steps()
    out.exclude = True
    done("Exclude")
    quiet(5)
    C.view_layer.layer_collection.children["Out"].exclude = False
    done("Show")
    assert len(steps() - before) <= 2, f"out and in: {len(steps() - before)} steps"
    quiet(14)
    with tempfile.TemporaryDirectory() as d:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "k.blend"))
        bpy.ops.wm.open_mainfile(filepath=os.path.join(d, "k.blend"))
    done()
    done()
    quiet(7)
    there_and_back()
    before = steps()
    D.objects["E"].location.x = 3
    done("Move")
    assert before < steps() and len(steps() - before) == 1, "the work after it is not one step"


def by_hand(kind):
    name, other, owner, _of, _a, _b, hand = kind
    start(kind, False)
    both = lambda: [getattr(owner(), n) for n in (name, other, "lens" if owner is camera else name)]
    was = both()
    if was[1] == hand:
        hand = not hand
    before = steps()
    setattr(owner(), other, hand)
    done("Hand")
    done()
    now = both()
    assert before < steps() and len(steps() - before) == 1, f"by hand: {len(steps() - before)} steps"
    there_and_back()
    for at, want in ((-1, was), (None, now), (0, None), (None, now), (-1, was), (None, now)):
        go(at)
        done()
        assert want is None or both() == want, f"at {at}: {both()}, not {want}"
    before = steps()
    setattr(owner(), other, was[1])
    done("Hand")
    assert before < steps() and len(steps() - before) == 1, f"by hand again: {len(steps() - before)} steps"


def test_keyed_under_one_name_no_other_name_makes_a_step():
    each(keyed)


def test_another_name_changed_by_hand_is_one_step():
    each(by_hand)


if __name__ == "__main__":
    for test in (test_keyed_under_one_name_no_other_name_makes_a_step, test_another_name_changed_by_hand_is_one_step):
        H.run(test)
    H.finish()
