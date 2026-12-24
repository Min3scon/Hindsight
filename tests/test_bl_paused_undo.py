"""#510: Blender's own undo and redo while the recording is paused. What is changed while paused has no step yet, so
neither may make it the state the next step starts from: resuming, a save or a slider move still gives it its step
"Changes While Off", and every earlier position is as it was.

Real undo and redo (bpy.ops.ed), pushed the way a window does it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
from mathutils import Matrix
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import joinsep, prefs, runtime
from hindsight.core import globaltl

C = bpy.context
NAME = "Cube"


def cube():
    return bpy.data.objects[NAME]


def state():
    """What a user sees of every mesh object, without the mode."""
    return {n: s for n, s in L.snap().items() if n != "__scene__"}


def push(what):
    bpy.ops.ed.undo_push(message=what)
    L.tick_like(what)


def recorded(names=(NAME,), scene=False):
    """Objects with four recorded steps on the first (move, scale, a mesh change, turn). Returns the states."""
    H.fresh()
    for i, n in enumerate(names):
        H.make_mesh(300, name=n, location=(3 * i, 0, 0))
    C.view_layer.objects.active = cube()
    prefs.FORCE["record_scope"], prefs.FORCE["record_kinds"] = "EVERYTHING", None
    if scene:
        L.track_all()
    else:
        for n in names:
            L.datarec.set_tracked(bpy.data.objects[n], True)
    push("start")
    states = [state()]
    for what in (value, scale, geometry, turn):
        what()
        push(what.__name__)
        states.append(state())
    return states


def value():
    cube().location.x += 1.25


def scale():
    cube().scale.z *= 0.5


def turn():
    cube().rotation_euler.z += 0.5


def geometry():
    me = cube().data
    for v in me.vertices:
        v.co.z *= 0.3
    me.update()


def edit():
    H.enter(cube(), "EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide()
    bpy.ops.transform.resize(value=(1, 1, 0.3))
    H.enter(cube(), "OBJECT")


def sculpt():
    H.enter(cube(), "SCULPT")
    H.fake_stroke(cube(), 77, n=60)


def sculpt_and_value():
    sculpt()
    value()


def modifier():
    cube().modifiers.new("Bevel", "BEVEL").width = 0.07


def pause():
    runtime.turn_off(C, cube())


def ctrl(keys):
    for k in keys:
        (bpy.ops.ed.undo if k == "z" else bpy.ops.ed.redo)()
        runtime._tick_once()


def resume():
    runtime.turn_on(C, cube())


def save():
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "p.blend"))


def slider():
    runtime.goto(C, 2)


def reopen():
    save()
    bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath)


def everything_is_there(states, move=None, new=1):
    """new: steps the paused work gets (two in Sculpt Mode, the mesh and the values, as without an undo)."""
    h = runtime.history_of(cube())
    labels = [e.meta.get("label") for e in h.entries]
    assert len(labels) == len(states) - 2 + new and labels[-new:] == ["Changes While Off"] * new, labels
    places = [*enumerate(states[:-1]), (len(labels), states[-1])]
    for i, there in [*reversed(places), places[-1]]:
        (move or (lambda p: runtime.goto(C, p)))(i)
        assert state() == there, f"position {i} isn't as it was"


def paused_work(works, keys, end, **kw):
    states = recorded(**kw)
    pause()
    for w in works:
        w()
        push(w.__name__)
    want = state()
    ctrl(keys)
    assert state() == want, "Blender's undo and redo themselves"
    assert len(runtime.history_of(cube()).entries) == 4, "still paused"
    end()
    return [*states, want]


def every(cases):
    bad = []
    for name, case in cases:
        try:
            case()
        except Exception as e:
            bad.append(f"{name}: {type(e).__name__} {str(e)[:110]}")
    assert not bad, f"{len(bad)} of {len(cases)}:\n  " + "\n  ".join(bad)


def test_one_undo_one_redo():
    every([(f"{w.__name__}, {keys or 'no undo'}, {end.__name__}", lambda w=w, keys=keys, end=end:
            everything_is_there(paused_work([w], keys, end), new=1 + (w is sculpt_and_value)))
           for w in (geometry, edit, sculpt, sculpt_and_value, value, modifier)
           for keys in ("", "zy") for end in (resume, save, slider, reopen)])


def test_several_and_past_the_pause():
    """zzzyyy goes back past the pause, over two recorded steps, and forward again."""
    every([(f"{'+'.join(w.__name__ for w in ws)}, {keys}, {end.__name__}",
            lambda ws=ws, keys=keys, end=end: everything_is_there(paused_work(ws, keys, end)))
           for ws, keys in (((geometry, value), "zzyy"), ((geometry, value), "zyzzyyzy"), ((geometry,), "zzzyyy"),
                            ((edit, modifier), "zzzzyyyy"), ((value,), "zzyzyy"))
           for end in (resume, slider)])


def test_what_the_undo_took_back_gets_no_step():
    states = recorded()
    pause()
    geometry()
    push("work")
    ctrl("z")
    resume()
    assert len(runtime.history_of(cube()).entries) == 4 and state() == states[-1]


def test_resumed_before_the_pause():
    """Undone past the pause and resumed there: what is on screen is a position, and no recorded one is lost."""
    for undos in (1, 2):
        states = recorded()
        pause()
        ctrl("z" * undos)
        assert state() == states[-1 - undos]
        resume()
        everything_is_there([*states, states[-1 - undos]])


def test_a_jump_while_paused_undone_and_redone():
    """The one thing that may move the paused position with Blender's undo: a jump of Hindsight itself."""
    states = paused_work([geometry], "zy", slider)
    runtime.goto(C, 5)
    ctrl("zy")
    everything_is_there(states)


def test_global_history():
    def to(p):
        runtime.global_goto(C, p, True)
    for w in (geometry, value):
        states = paused_work([w], "zy", resume, names=(NAME, "Other"), scene=True)
        assert globaltl.global_length(runtime.reg(), runtime._visible_uids()) == 5
        everything_is_there(states, to)


def test_joined_history():
    for w in (geometry, value):
        recorded(names=(NAME, "Other"))
        bpy.ops.object.select_all(action="SELECT")
        C.view_layer.objects.active = cube()
        assert joinsep.join_with_history(C) is True
        push("join")
        scale()
        push("scale")
        h = runtime.history_of(cube())
        n = len(h.entries)
        before = []
        for i in range(n + 1):
            runtime.goto(C, i)
            before.append(state())
        push("moved")
        pause()
        w()
        push("work")
        want = state()
        ctrl("zy")
        resume()
        everything_is_there([*before, want])


def test_the_other_object_goes_on():
    """One paused object doesn't keep Blender's undo from moving the history of one that records."""
    recorded(names=(NAME, "Other"))
    pause()
    geometry()
    push("work")
    other = bpy.data.objects["Other"]
    C.view_layer.objects.active = other
    other.location.y += 2
    push("other")
    h = runtime.history_of(other)
    assert (h.cursor, len(h.entries)) == (1, 1)
    ctrl("z")
    assert (h.cursor, len(h.entries)) == (0, 1), h.cursor
    ctrl("y")
    assert (h.cursor, len(h.entries)) == (1, 1), h.cursor


def test_another_mesh_resumed_in_any_mode():
    """The object got another mesh while paused. Resumed in another mode than Object Mode there were two steps, the
    first with the new mesh's shape on the old mesh: the slider then cut both and every later one."""
    for mode in ("OBJECT", "SCULPT", "EDIT", "WEIGHT_PAINT"):
        for on in (False, True):
            before = recorded()
            C.scene.hindsight.use_global = on
            pause()
            other = cube().data.copy()
            other.transform(Matrix.Diagonal((2, 1, 3, 1)))
            cube().data = other
            push("another mesh")
            if mode != "OBJECT":
                bpy.ops.object.mode_set(mode=mode)
                push("mode")
            resume()
            if mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
                push("mode")
            print("  ", mode, "global" if on else "own")
            everything_is_there([*before, state()])


if __name__ == "__main__":
    for t in (test_what_the_undo_took_back_gets_no_step, test_resumed_before_the_pause,
              test_a_jump_while_paused_undone_and_redone, test_global_history, test_joined_history,
              test_the_other_object_goes_on, test_several_and_past_the_pause, test_one_undo_one_redo,
              test_another_mesh_resumed_in_any_mode):
        H.run(t)
    H.finish()
