"""#1026: Movie Mode's Step field typed, then Blender's undo and redo: no step goes or comes, and the slider, the
Step value and the scene agree after each. What a person does next is one step."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy
import bmesh

import tests.harness as H
from tests import t1_gate_lib as L
from tests import test_bl_evening_rest as E
from hindsight.bl import movie, runtime
from hindsight.core import globaltl

C, O = bpy.context, bpy.ops


def do(label, fn):
    fn()
    O.ed.undo_push(message=label)
    C.view_layer.update()
    if label == "Edit":
        runtime.commit_edit(C.object, label)
    elif label in ("Move", "Add Cube"):
        L.tick_like(label)
    look()


def look():
    E.look()
    movie.follow_new_steps()        # the timer's own last act
    E.look()


def ids():
    return {(h.uid, e.seq): str(e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}


def scene():
    out = {}
    for o in C.scene.objects:
        if o.type == "MESH":
            vs = bmesh.from_edit_mesh(o.data).verts if o.mode == "EDIT" else o.data.vertices
            out[o.name] = [round(x, 3) for x in o.location] + [round(x, 3) for v in vs for x in v.co]
    return out


def at():
    vis = runtime._visible_uids()
    return globaltl.global_position(runtime.reg(), vis), globaltl.global_length(runtime.reg(), vis)


def tab():
    O.object.mode_set(mode="EDIT" if C.object.mode == "OBJECT" else "OBJECT")


def edit():
    bm = bmesh.from_edit_mesh(C.object.data)
    next(iter(bm.verts)).co.z += 0.5
    bmesh.update_edit_mesh(C.object.data)


def last_frame():
    """Shift+Right Arrow: Blender keeps its undo entry (the new frame, the old Step and objects) before the frame is evaluated"""
    was = C.scene.hindsight.movie_step
    movie._BUSY[0] = True
    C.scene.frame_set(C.scene.frame_end)
    C.scene.hindsight.movie_step = was
    O.ed.undo_push(message="Jump to Endpoint")
    movie._BUSY[0] = False
    C.scene.frame_set(C.scene.frame_end)


def typed(value, edits=0, lapse=True, again=False):
    H.fresh()
    L.track_all()
    sh = C.scene.hindsight
    sh.use_global = True
    look()
    for x in (0, 4, 8):
        do("Add Cube", lambda: O.mesh.primitive_cube_add(location=(x, 0, 0)))
        do("Move", lambda: setattr(C.object.location, "y", 2.0))
    for i in range(edits):
        if not i:
            do("Toggle Edit Mode", tab)
        do("Edit", edit)
    if edits and lapse:
        do("Toggle Edit Mode", tab)
    n, shown = at()[1], {}
    for g in [*range(n), n]:
        runtime.global_goto(C, g, True)
        look()
        shown[g] = scene()
    steps = ids()
    if lapse:
        do("Create Time Lapse", O.hindsight.create_time_lapse)
        last_frame()
        look()
    else:
        do("Movie Mode", lambda: (setattr(sh, "movie_mode", True), setattr(sh, "movie_step", n)))
    if again:
        C.view_layer.objects.active = bpy.data.objects["Cube.002"]
        do("Toggle Edit Mode", tab)

    def check(what, g):
        look()
        assert ids() == steps, (what, "new", [v for k, v in ids().items() if k not in steps], "gone", [v for k, v in steps.items() if k not in ids()])
        got = at(), C.scene.hindsight.movie_step, sorted(scene()), scene() == shown[g]
        assert got == ((g, n), g, sorted(shown[g]), True), (what, got)

    check("before", n)
    do("Step", lambda: setattr(C.scene.hindsight, "movie_step", value))
    check("typed", value)
    for what, g in (("undo", n), ("redo", value), ("undo", n), ("redo", value), ("undo", n)):
        getattr(O.ed, what)()
        if lapse and what == "undo":        # the window evaluates the entry's frame now, and calls no frame handler
            movie._BUSY[0] = True
            C.scene.hindsight.movie_step = n
            movie._BUSY[0] = False
        check(what, g)
    ob = bpy.data.objects["Cube"]
    do("Move", lambda: setattr(ob.location, "z", 3.0))
    new = [v for k, v in ids().items() if k not in steps]
    assert steps.items() <= ids().items() and new == ["Move"] and at() == (n + 1, n + 1), ("a move", new, at())
    assert C.scene.hindsight.movie_step == n + 1 and ob.location.z == 3.0
    if C.object and C.object.mode == "EDIT":
        tab()


def test_typed_to_0():
    typed(0)


def test_typed_to_the_middle():
    typed(3)


def test_typed_to_0_with_edit_mode_steps():
    typed(0, edits=2)


def test_typed_between_edit_mode_steps():
    typed(7, edits=2)


def test_typed_to_0_in_edit_mode():
    typed(0, edits=2, again=True)


def test_typed_to_0_without_a_time_lapse():
    typed(0, lapse=False)


def test_typed_to_0_in_edit_mode_without_a_time_lapse():
    typed(0, edits=2, lapse=False)


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_typed")]:
        H.run(fn)
    H.finish()
