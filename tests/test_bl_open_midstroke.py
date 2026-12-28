"""A file opened, or an operator that ends, in the middle of something never leaves recording switched off."""
import os, shutil, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from types import SimpleNamespace as NS
import bpy
import tests.harness as H
import hindsight
from hindsight.bl import camrig, datarec, movie, runtime
from hindsight.bl import morph as BM

print("PRODUCT", hindsight.__file__)
C = bpy.context
TMP = tempfile.mkdtemp()
BLEND = os.path.join(TMP, "other.blend")
datarec._settle_time = lambda: 0.0
runtime.DEBOUNCE = 0.0
FLAGS = {"_SESSION": lambda: bool(BM._SESSION), "_SUSPEND": lambda: runtime._SUSPEND[0], "_IN_UNDO": lambda: runtime._IN_UNDO[0],
         "IN_HANDLER": lambda: runtime.IN_HANDLER[0], "_BUSY": lambda: movie._BUSY[0], "_HOLD": lambda: camrig._HOLD[0],
         "LOADING": lambda: datarec.LOADING[0], "OP_GROUP": lambda: runtime.OP_GROUP[0], "_PAINTING": lambda: runtime._PAINTING[0]}


def timer():
    bpy.context.view_layer.update()
    runtime._tick_once()
    datarec.tick()


def steps():
    return {(h.uid, e.seq, e.meta.get("label")) for h in runtime.reg().all() for e in h.entries}


def on():
    return [n for n, f in FLAGS.items() if f()]


def begun():
    """A sphere in Sculpt Mode with a morph target and a stroke after it."""
    H.fresh()
    bpy.ops.wm.read_homefile()      # as Blender starts: the recorder begins with a file
    ob = H.make_mesh(500)
    timer()
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    H.commit(ob)
    runtime.set_morph_target(C)
    H.fake_stroke(ob, 2, n=100000)
    H.commit(ob)
    return ob


def half_a_stroke(ob):
    assert BM.begin(ob), BM.last_message[0]
    assert BM.apply_morph_at(ob, (0, 0, 1), 0.8, 0.5)


def acts():
    """What the person does next: which of a stroke, a move and a value got no step of its own."""
    lost = []
    ob = bpy.context.active_object if bpy.context.mode == "SCULPT" else H.make_mesh(500, "New")
    timer()

    def act(name, do):
        was = steps()
        do()
        timer()
        if len(steps() - was) != 1:
            lost.append((name, sorted(map(str, steps() - was))))

    def stroke():
        H.fake_stroke(ob, 7)
        ob.data.update()
        ob.update_tag()
    H.enter(ob, "SCULPT")
    timer()
    act("stroke", stroke)
    bpy.ops.object.mode_set(mode="OBJECT")
    timer()
    act("move", lambda: setattr(ob, "location", (1, 2, 3)))
    act("value", lambda: setattr(ob, "hide_render", True))
    return lost


STATES = {"morph": half_a_stroke, "slider": lambda ob: runtime.drag_goto(C, 1, "bar", True), "undo": lambda ob: runtime.before_undo(),
          "render": lambda ob: movie.on_render_pre(), "nothing": lambda ob: None}
def undone():
    for name in "ab":
        bpy.ops.ed.undo_push(message=name)
    bpy.ops.ed.undo()


OPENINGS = {"open": lambda: bpy.ops.wm.open_mainfile(filepath=BLEND), "new": lambda: bpy.ops.wm.read_homefile(),
            "revert": lambda: bpy.ops.wm.revert_mainfile(), "none": lambda: None, "undone": undone}


def test_opening_a_file_in_the_middle():
    begun()
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=BLEND)
    bad = []
    for state, start in STATES.items():
        for how, opening in OPENINGS.items():
            ob = begun()
            if how == "revert":
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TMP, "own.blend"))
                ob = bpy.context.active_object
            start(ob)
            opening()
            left, was = on(), steps()
            timer()
            made = steps() - was if how in ("open", "new", "revert") else set()     # what was painted before the timer came is a step
            after, lost = on(), acts()
            print("ROW", state, how, "after the opening:", left, "after the timer:", after, "lost:", lost, "made:", made)
            if left and how in ("open", "new", "revert") and state == "morph" or after or lost or made:
                bad.append((state, how, left, after, lost, made))
    assert not bad, bad


def cut_off(act, *want):
    """act ends the operator without its end: the timer ends the stroke, and what was painted is one step (want: the new steps)."""
    ob = begun()
    was = steps()
    act(ob)
    timer()
    assert not on(), on()
    new = sorted(label for _h, _s, label in steps() - was)
    assert new == sorted(want), new
    assert not acts()


def test_an_object_renamed_in_the_stroke():
    def act(ob):
        op = NS(_obj_name=ob.name)
        half_a_stroke(ob)
        ob.name = "Another"
        assert BM.HINDSIGHT_OT_morph_stroke._modal(op, C, None) == {"CANCELLED"}
    cut_off(act, BM.STROKE_LABEL, "Change")      # the new name is a step too


def test_an_error_at_the_first_dab():
    def act(ob):
        def dab(*_a):
            raise ValueError("planted")
        ctx = NS(area=NS(type="VIEW_3D"), region_data=1, active_object=ob)
        try:
            BM.HINDSIGHT_OT_morph_stroke.invoke(NS(_dab=dab, report=print), ctx, None)
        except ValueError:
            return
        raise AssertionError("the planted error didn't come through")
    cut_off(act)


def test_an_error_while_a_stroke_begins():
    def act(ob):
        kept = BM.np
        BM.np = NS(**{**vars(kept), "zeros": lambda *_a: 1 / 0})
        try:
            BM.begin(ob)
        except ZeroDivisionError:
            return
        finally:
            BM.np = kept
        raise AssertionError("the planted error didn't come through")
    cut_off(act)


for t in (test_opening_a_file_in_the_middle, test_an_object_renamed_in_the_stroke, test_an_error_at_the_first_dab,
          test_an_error_while_a_stroke_begins):
    H.run(t)
shutil.rmtree(TMP, ignore_errors=True)
H.finish()
