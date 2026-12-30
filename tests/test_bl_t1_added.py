"""Tier 1: objects that come and go while the scene is recorded, headless.

D36: an object added or duplicated while the scene is recorded is recorded fully from the start.
Before, only its adding was recorded: scrubbing the global history back past it and forward again
brought it back as it was when added, and every later change to it was lost.
D37: an object's own history can't bring back an object it referred to (its parent, a constraint
target) that is deleted now. That reference stays empty, everything else is restored exactly, and
the sidebar says which object it was and that the global history brings it back.

Run: blender -b --factory-startup --python tests/test_bl_t1_added.py (or tests/run_tests.py).
"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests import t1_ops as T
from hindsight.core import globaltl
from hindsight.bl import datarec, idmap, runtime
from hindsight.bl import prefs
from hindsight.bl import warnings as W

C = bpy.context


def setup():
    L.fresh_scene()
    L.track_all()


def constraint_with_target(name, ctype, target):
    """Shift+Ctrl+C with the target selected too (Add Constraint (with Targets))."""
    return T.Op(f"add {ctype} to {name} targeting {target}", T._sel_then(
        [name, target], lambda: bpy.ops.object.constraint_add_with_targets(type=ctype), active=name), [name])


def glen():
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def everything():
    return {ob.name: O.object_state(ob, derived=False) for ob in C.scene.objects}


def test_added_object_is_recorded_fully():
    setup()
    T.add_primitive("cube", (0, -5, 0)).run()
    L.tick_like("add a cube")
    cube = C.active_object
    assert datarec.is_tracked(cube), "an object added while the scene is recorded is recorded"
    assert not any(t == W.TXT_EV_NOT_ON for _s, t in W.everything_notes(C, cube))
    T.translate(cube.name, (2, 0, 0)).run()
    L.tick_like("move the cube")
    h = runtime.reg().history_for(idmap.uid_of(cube))
    assert h is not None and len(h.entries) == 1, "moving it is a step in its own history"
    end = everything()
    runtime.global_goto(C, 0, True)
    assert "Cube" not in C.scene.objects
    runtime.global_goto(C, glen(), True)
    assert everything() == end, O.diff(end, everything())[:4]


def test_duplicate_of_a_child_keeps_its_changes():
    """The shrunk Hypothesis case: Shift+D of a child, then Set Origin on its parent (Blender moves
    the children to compensate). Every global position is exact."""
    setup()
    ops = [T.parent("Pivot", "B", False), T.add_constraint("A", "COPY_LOCATION"), T.duplicate("Pivot", False),
           T.edit_ops("E", 0)[0], T.rotate("A", 0.0, "X"), T.origin_to_geometry("B")]
    r = L.Run(ops)
    L.check_global(r, full=True)
    L.check_object_histories(r, full=True)


def test_reference_to_a_deleted_object():
    setup()
    ops = [T.parent("B", "A", False), constraint_with_target("C", "COPY_LOCATION", "A"), T.delete(["A"])]
    r = L.Run(ops)
    b, c = bpy.data.objects["B"], bpy.data.objects["C"]
    hb = runtime.reg().history_for(idmap.uid_of(b))
    runtime._goto_history(hb, 1, True)                     # B parented to A, but A is deleted now
    assert b.parent is None
    notes = " ".join(t for _s, t in W.everything_notes(C, b))
    assert "refers to A" in notes and "global history" in notes, notes
    hc = runtime.reg().history_for(idmap.uid_of(c))
    runtime._goto_history(hc, len(hc.entries) - 1, True)   # the constraint as it was, targeting A
    assert "refers to A" in " ".join(t for _s, t in W.everything_notes(C, c))
    # the global history brings A back: the references are set and the notes go
    runtime.global_goto(C, 2, True)
    assert b.parent == bpy.data.objects["A"], b.parent
    assert c.constraints[0].target == bpy.data.objects["A"]
    assert "refers to" not in " ".join(t for _s, t in W.everything_notes(C, b))
    assert "refers to" not in " ".join(t for _s, t in W.everything_notes(C, c))
    # and the per-object check of the gate accepts exactly this, nothing more
    runtime.global_goto(C, glen(), True)
    L.check_object_histories(r, full=True)


def test_restoring_a_parent_keeps_its_inverse():
    """D38: Blender resets the parent inverse whenever the parent is set. Deleting a parent changes
    only the child's parent (Blender keeps its inverse); going back over the deletion must give the
    recorded inverse again."""
    r = L.Run([T.parent("B", "A", False), T.delete(["A"])])
    b = bpy.data.objects["B"]
    kept = [tuple(row) for row in b.matrix_parent_inverse]      # the deletion kept the inverse
    assert b.parent is None and kept != [tuple(row) for row in __import__("mathutils").Matrix.Identity(4)]
    runtime.global_goto(C, 1, True)                       # back over the deletion: A comes back
    assert b.parent == bpy.data.objects["A"]
    assert [tuple(row) for row in b.matrix_parent_inverse] == kept, "the inverse is the recorded one"
    runtime.global_goto(C, glen(), True)
    L.check_global(r, full=True)
    L.check_object_histories(r, full=True)


def test_first_edit_visit_is_a_step():
    """D50: with Edit Mode step by step off, or on a mesh over the step-by-step limit, an Edit Mode
    visit on a recorded object with no history yet is one step (it used to be lost)."""
    from tests import oracle as O
    for how in ("edit steps off", "big mesh"):
        L.fresh_scene()
        L.track_all()
        orig_max = runtime.SETTINGS.edit_steps_max
        if how == "edit steps off":
            from hindsight.bl import adapters
            prefs.FORCE["record_kinds"] = set(adapters.KINDS) - {"edit_steps"}
        else:
            runtime.SETTINGS.edit_steps_max = 10        # stands in for a mesh over 300,000 vertices
        try:
            a = bpy.data.objects["A"]
            before = O.read_mesh(a, O.mesh_state)
            T.select("A")
            bpy.ops.object.mode_set(mode="EDIT")
            runtime.check_mode_transition()
            L.tick_like("Toggle Edit Mode")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.transform.translate(value=(0, 0, 0.5))
            L.tick_like("Move")
            bpy.ops.object.mode_set(mode="OBJECT")
            runtime.check_mode_transition()
            L.tick_like("Toggle Edit Mode")
            after = O.read_mesh(a, O.mesh_state)
            h = runtime.history_of(a)
            assert h is not None and len(h.entries) == 1, f"{how}: {None if h is None else len(h.entries)}"
            runtime._goto_history(h, 0, True)
            assert O.read_mesh(a, O.mesh_state) == before, how
            runtime._goto_history(h, 1, True)
            assert O.read_mesh(a, O.mesh_state) == after, how
        finally:
            runtime.SETTINGS.edit_steps_max = orig_max
            prefs.FORCE["record_kinds"] = None


def test_dragging_while_a_linked_duplicate_is_in_edit_mode():
    """D51: the global slider dragged (and released) while a linked duplicate of a recorded mesh is
    in Edit Mode: the shared mesh is written (Edit Mode is left and entered again around it), no
    error in the middle of the jump, cursors and mesh agree."""
    from tests import oracle as O
    L.fresh_scene()
    L.track_all()
    runtime.reg().preserve_modes = False
    start = O.read_mesh(bpy.data.objects["A"], O.mesh_state)
    for o in [T.duplicate("A", linked=True), T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))),
              T.leave_edit("A"), T.translate("B", (0, 1, 0))]:
        o.run()
        L.tick_like(o.label)
    T.select("A.001")
    bpy.ops.object.mode_set(mode="EDIT")
    runtime.check_mode_transition()
    L.tick_like("Toggle Edit Mode")
    runtime.global_goto(C, 2, final=False)             # dragging (position 1: the duplicate, not the grab)
    runtime.global_goto(C, 1, final=False)
    runtime.global_goto(C, 1, final=True)              # released
    a = bpy.data.objects["A"]
    assert bpy.data.objects["A.001"].mode == "EDIT", "Edit Mode is kept"
    assert O.read_mesh(a, O.mesh_state) == start, "before the grab the shared mesh is as at the start"
    runtime.global_goto(C, glen(), final=True)
    h = runtime.history_of(a)
    assert h.cursor == len(h.entries)


def _single_user(name):
    def run():
        T.select(name)
        return bpy.ops.object.make_single_user(object=False, obdata=True)
    return T.Op(f"make single user {name}", run, [name])


def _apply_isolated(name):
    def run():
        T.select(name)
        return bpy.ops.object.transform_apply(location=False, rotation=False, scale=True, isolate_users=True)
    return T.Op(f"apply scale {name}, isolate users", run, [name])


def test_a_linked_duplicate_gets_its_own_mesh():
    """D44: Alt+D, an edit through the original, then the duplicate gets its own mesh (Make Single
    User, or Apply Scale with isolate users) and changes it. Which mesh an object uses is recorded,
    the duplicate records its new mesh from that mesh as it is, and every history and the global
    timeline are exact at every position."""
    for last in (_single_user, _apply_isolated):
        ops = [T.duplicate("A", linked=True), T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.7))),
               T.leave_edit("A"), T.resize("A.001", 2.0), last("A.001"), T.shade("A.001", True),
               T.translate("A.001", (0, 1, 0))]
        r = L.Run(ops)
        a, a1 = bpy.data.objects["A"], bpy.data.objects["A.001"]
        assert a.data != a1.data, last
        L.check_object_histories(r, full=True)
        L.check_global(r, full=True)


def test_the_owner_of_a_shared_mesh_deleted():
    """D44: the object that records a shared mesh is deleted; the other one records it from then on,
    starting from the mesh as it is."""
    ops = [T.duplicate("A", linked=True), T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))),
           T.leave_edit("A"), T.delete(["A"]),
           T.edit("A.001", "scale", lambda: bpy.ops.transform.resize(value=(1.5, 1.5, 1.5))), T.leave_edit("A.001")]
    r = L.Run(ops)
    L.check_global(r, full=True)
    L.check_object_histories(r, full=True)


def test_the_owner_of_a_shared_mesh_deleted_by_the_operation_that_ends_a_visit():
    """D189 (#151): Alt+D, an Edit Mode step through the original, then one operation that ends a visit through
    the duplicate and deletes the original (a script; Tab then Delete before the timer runs). The owner
    records such a visit when it ends (D39), but it is gone by then: the duplicate, now the owner, records
    the visit as its step in that operation (it used to start from the mesh as it is, and the visit was
    in no history). Then an edit through the duplicate. Every history and the global timeline are exact
    at every position (the middle of the visit isn't one: the visit is one step, taken on leaving)."""
    scale = T.edit("A.001", "scale", lambda: bpy.ops.transform.resize(value=(1.5, 1.5, 1.5)))
    delete = T.delete(["A"])
    r = L.Run([T.duplicate("A", linked=True),
               T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))), T.leave_edit("A"),
               T.Op("edit A.001: scale, then delete A", lambda: (scale.run(), delete.fn())[1], ["scene", "A.001"]),
               T.edit("A.001", "grab", lambda: bpy.ops.transform.translate(value=(0.5, 0, 0))), T.leave_edit("A.001")])
    L.check_steps(r)
    L.check_global(r, full=True)
    L.check_object_histories(r, full=True)


def test_undo_over_the_deleted_owner_of_a_shared_mesh():
    """Blender's undo of the edit through the duplicate, then of the delete, then of the edit through
    the original: the original records the shared mesh again once it is back, so every cursor follows
    (and redo the other way)."""
    for after in ([], [T.edit("A.001", "scale", lambda: bpy.ops.transform.resize(value=(1.5, 1.5, 1.5))),
                       T.leave_edit("A.001")]):
        r = L.Run([T.duplicate("A", linked=True),
                   T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))),
                   T.leave_edit("A"), T.delete(["A"])] + after)
        T.select()
        L.check_undo_matching(r)



def test_an_owner_that_comes_back_after_an_undo_then_is_deleted_again():
    """Blender's undo brings back the deleted owner of a shared mesh, which owns it again (D187); a new
    edit through it, then its delete again: the duplicate takes the mesh over as the owner recorded it
    (D189), not as the duplicate last read it. So an Object Mode change to the mesh after that is a step
    of its own: going back one global position leaves the mesh as it was after the delete, with the
    edit made through the owner after the undo (it used to lose that edit: the duplicate kept the mesh
    state it read before the undo)."""
    r = L.Run([T.duplicate("A", linked=True),
               T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))), T.leave_edit("A"),
               T.delete(["A"]),
               T.edit("A.001", "scale", lambda: bpy.ops.transform.resize(value=(1.5, 1.5, 1.5))),
               T.leave_edit("A.001")])
    T.select()
    for _ in range(2):                                  # Ctrl+Z over the scale, then over the delete
        reg, vis = runtime.reg(), runtime._visible_uids()
        L._emulate_blender_undo(globaltl.global_groups(reg, vis)[globaltl.global_position(reg, vis) - 1], "undo")
    assert "A" in bpy.data.objects and not datarec.mesh_owned_elsewhere(bpy.data.objects["A"])
    for op in (T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0.3, 0, 0))), T.leave_edit("A"),
               T.delete(["A"])):
        r.add(op)
    a1 = bpy.data.objects["A.001"]
    want = [O.read_mesh(a1, O.mesh_state)]

    def move_a_vertex():
        a1.data.vertices[0].co.x += 0.25
        a1.data.update()
        return {"FINISHED"}
    r.add(T.Op("a script moves a vertex of A.001", move_a_vertex, ["A.001"]))
    want.append(O.read_mesh(a1, O.mesh_state))
    sp = C.scene.hindsight
    sp.use_global = True
    try:
        end = globaltl.global_position(runtime.reg(), runtime._visible_uids())
        for k, i in ((1, 0), (0, 1)):
            runtime.global_goto(C, end - k)
            got = O.read_mesh(a1, O.mesh_state)
            assert got == want[i], f"global position {end - k} of {end}: {O.diff(want[i], got)[:4]}"
    finally:
        sp.use_global = False


def test_linking_an_edited_objects_data_onto_a_shared_mesh():
    """#156: an Edit Mode grab on E, Alt+D on B, then E.data = B.data (Ctrl+L, Link Object Data) and a script
    moves a vertex of the shared mesh. E's steps are of its old mesh, so B keeps recording the shared mesh,
    and every history and the global timeline are exact at every position (E used to take the mesh over and
    play the grid's arrays onto the cylinder: index 80 out of range (32))."""
    def link_data():
        bpy.data.objects["E"].data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def move_a_vertex():
        me = bpy.data.objects["B"].data
        me.vertices[0].co.x += 0.25
        me.update()
        return {"FINISHED"}
    r = L.Run([T.edit("E", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))), T.leave_edit("E"),
               T.duplicate("B", linked=True), T.Op("E.data = B.data", link_data, ["E"]),
               T.Op("a script moves a vertex of B's mesh", move_a_vertex, ["B"])])
    assert datarec.mesh_owner_name(bpy.data.objects["E"]) == "B"
    L.check_object_histories(r, full=True)
    L.check_global(r, full=True)
    import tempfile                                     # the change of mesh is in the saved history too
    path = os.path.join(tempfile.mkdtemp(prefix="hs_link_"), "link.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.refresh_mesh_users()
    assert datarec.mesh_owner_name(bpy.data.objects["E"]) == "B", "after a reload"
    # #160: back past the change of mesh after the reload too (the grid has no users, so Blender didn't save it;
    # E's mesh state was read from the cylinder: index 80 out of range (32))
    L.check_object_histories(r, full=True)
    L.check_global(r, full=True)


def test_an_object_takes_over_a_shared_mesh_after_linking_its_data():
    """#157: #156's scenario, then B and its linked duplicate are deleted, so E takes the cylinder over (D189),
    and a script moves a vertex of it. E's history holds the grid's steps, the change of mesh, then the
    cylinder's: every history and the global timeline are exact at every position (one mesh state played both
    meshes' steps: index 80 out of range (32))."""
    def link_data():
        bpy.data.objects["E"].data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def move_a_vertex():
        me = bpy.data.objects["E"].data
        me.vertices[0].co.x += 0.25
        me.update()
        return {"FINISHED"}
    r = L.Run([T.edit("E", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))), T.leave_edit("E"),
               T.duplicate("B", linked=True), T.Op("E.data = B.data", link_data, ["E"]), T.delete(["B", "B.001"]),
               T.Op("a script moves a vertex of E's mesh", move_a_vertex, ["E"])])
    assert datarec.mesh_owner_name(bpy.data.objects["E"]) == "E"
    L.check_object_histories(r, full=True)
    L.check_global(r, full=True)
    # E's history back to right behind the change of mesh, then a new edit: going back past the edit puts the cylinder
    # back (it was the grid's 81 vertices written onto the cylinder: E's state was taken as the cylinder's)
    e = bpy.data.objects["E"]
    h = runtime.reg().history_for(idmap.uid_of(e))
    acts = [bool((x.meta.get("extra") or {}).get("mesh")) for x in h.entries]
    assert acts == [False, True, False], acts       # the grab, the change of mesh, the vertex: one step for each act
    s, n0, latest = 2, len(h.entries), L._own(O.object_state(e, derived=False))
    runtime._goto_history(h, s - 1, True)
    left = L._own(O.object_state(e, derived=False))
    assert len(e.data.vertices) == 81, "the grid"
    runtime._goto_history(h, s, True)
    assert len(e.data.vertices) == 32, "the cylinder"
    datarec.refresh_mesh_users()
    bpy.data.objects["A"].location.x += 1.0     # D196: an operation on another object leaves E's future as it was
    L.tick_like("move A")
    assert len(h.entries) == n0, [x.meta.get("extra") for x in h.entries[s:]]
    runtime._goto_history(h, n0, True)
    assert L._own(O.object_state(e, derived=False)) == latest, "E's latest state"
    runtime._goto_history(h, s, True)
    then = L._own(O.object_state(e, derived=False))
    move_a_vertex()
    L.tick_like("a script moves a vertex of E's mesh")
    moved = L._own(O.object_state(e, derived=False))
    extra = [x.meta.get("extra") or {} for x in h.entries[n0:]]
    assert len(extra) == 2 and "back" in extra[0] and "back" not in extra[1], extra     # no step is replaced: Back, the edit
    for pos, shows in ((n0 + 1, then), (s, then), (s - 1, left), (n0, latest), (n0 + 2, moved)):
        runtime._goto_history(h, pos, True)
        assert L._own(O.object_state(e, derived=False)) == shows, pos
    runtime._goto_history(h, 0, True)
    assert L._own(O.object_state(e, derived=False)) == L._own(r.states[0]["E"], r.renames)
    n = len(h.entries)                  # forward past the switch again: E records the cylinder from its state
    runtime._goto_history(h, n, True)
    move_a_vertex()
    L.tick_like("a script moves a vertex of E's mesh")
    assert len(h.entries) == n + 1, "the edit is a step"
    last = L._own(O.object_state(e, derived=False))
    runtime._goto_history(h, n, True)
    assert L._own(O.object_state(e, derived=False)) == moved
    import tempfile                                     # the switch is in the saved history too
    path = os.path.join(tempfile.mkdtemp(prefix="hs_switch_"), "switch.blend")
    runtime._goto_history(h, n + 1, True)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    e = bpy.data.objects["E"]
    h = runtime.reg().history_for(idmap.uid_of(e))
    for pos, want in ((s, then), (s - 1, left), (s, then), (n + 1, last)):
        runtime._goto_history(h, pos, True)
        assert L._own(O.object_state(bpy.data.objects["E"], derived=False)) == want, f"after a reload, at {pos}"
    # #160: and back past the change of mesh to its start (the grid had no users, so Blender didn't save it)
    for pos, want in ((0, L._own(r.states[0]["E"], r.renames)), (n + 1, last)):
        runtime._goto_history(h, pos, True)
        assert L._own(O.object_state(bpy.data.objects["E"], derived=False)) == want, f"after a reload, at {pos}"


def test_a_mesh_left_twice_is_made_again_as_the_step_crossed_left_it():
    """D198: E leaves the grid (no users), picks it back (the mesh browser), a script moves a vertex, E leaves it
    again. Save, reload: back one position, the grid is made again as the second change of mesh left it (it was
    made from the first: vertex 0 x -1.0, want -0.75). Saved one position further back (the grid not saved), forward
    one: the grid is made as the first change of mesh left it."""
    import tempfile
    grid = []

    def link_data():
        e = bpy.data.objects["E"]
        if not grid:
            grid.append(e.data.name)
        e.data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def grid_back():
        bpy.data.objects["E"].data = bpy.data.meshes[grid[0]]
        return {"FINISHED"}

    def move_a_vertex():
        me = bpy.data.objects["E"].data
        me.vertices[0].co.x += 0.25
        me.update()
        return {"FINISHED"}
    r = L.Run([T.Op("E.data = B.data", link_data, ["E"]), T.Op("E.data = the grid", grid_back, ["E"]),
               T.Op("a script moves a vertex of E's mesh", move_a_vertex, ["E"]),
               T.Op("E.data = B.data again", link_data, ["E"])])
    uid = idmap.uid_of(bpy.data.objects["E"])
    path = os.path.join(tempfile.mkdtemp(prefix="hs_twice_"), "twice.blend")

    def reload_at(pos):
        h = runtime.reg().history_for(uid)
        runtime._goto_history(h, pos, True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        datarec.refresh_mesh_users()
        return runtime.reg().history_for(uid)

    def at(h, pos):
        runtime._goto_history(h, pos, True)
        return L._own(O.object_state(bpy.data.objects["E"], derived=False))
    h = reload_at(4)
    assert at(h, 3) == L._own(r.states[3]["E"], r.renames), "back one after a reload"
    h = reload_at(1)
    assert grid[0] not in bpy.data.meshes, "the grid had no users, so it wasn't saved"
    assert at(h, 2) == L._own(r.states[2]["E"], r.renames), "forward one after a reload"


def _left_and_made_again(dress, own=False, in_op=None, before_save=None, flush=True):
    """#163: E's grid, dressed by dress(E) before recording, is left with no users by E.data = B.data (so Blender
    won't save it). E's history back one position and forward one, then saved, reloaded and the same again (the grid
    is made again, #160): E is as it was at each, and B and its mesh are untouched (they took the grid's material
    slots before). own: E gets a copy of B's mesh instead, which nothing else records (so the step keeps the grid
    as it is, not E's state). in_op(E) runs in that operation before the change of mesh, before_save() after the
    walk before the reload. Returns the grid made again (E's mesh back there). #164: flush False leaves the
    dressing's depsgraph update to reach Hindsight after E is recorded (a geometry update of the grid pending at the
    change of mesh)."""
    import tempfile

    def setup():
        L.fresh_scene()
        dress(bpy.data.objects["E"])
        if flush:
            bpy.context.view_layer.update()     # the dressing's updates reach Hindsight before E is recorded

    def link_data():
        me = bpy.data.objects["B"].data
        if in_op:
            in_op(bpy.data.objects["E"])
        bpy.data.objects["E"].data = me.copy() if own else me
        return {"FINISHED"}
    r = L.Run([T.Op("E.data = B.data", link_data, ["E"])], setup=setup)
    uid = idmap.uid_of(bpy.data.objects["E"])
    path = os.path.join(tempfile.mkdtemp(prefix="hs_dressed_"), "dressed.blend")

    def walk(when):
        h = runtime.reg().history_for(uid)
        E, B = bpy.data.objects["E"], bpy.data.objects["B"]
        for pos, where in ((0, f"back one {when}"), (1, f"forward one {when}")):
            runtime._goto_history(h, pos, True)
            assert L._own(O.object_state(E, derived=False)) == L._own(r.states[pos]["E"], r.renames), where
            assert L._own(O.object_state(B, derived=False)) == L._own(r.states[pos]["B"], r.renames), "B, " + where
            assert not [k for k in B.data.keys() if "hindsight" not in k], "B's mesh has no custom properties, " + where
            if pos == 0:
                grid = E.data
        return grid
    walk("before a reload")
    if before_save:
        before_save()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.refresh_mesh_users()
    assert not any(me.users == 0 for me in bpy.data.meshes), "the grid had no users, so it wasn't saved"
    return walk("after a reload")


def test_a_mesh_made_again_keeps_its_materials():
    """#163: E's grid has a material in a slot linked to the mesh (the only user of that material). After a save, a
    reload and a walk back past E.data = B.data, the grid made again had an empty slot."""
    def dress(e):
        e.data.materials.append(bpy.data.materials.new("Grid red"))
    grid = _left_and_made_again(dress)
    assert [m.name if m else None for m in grid.materials] == ["Grid red"]


def test_a_mesh_made_again_keeps_its_shape_keys():
    """#163: E's grid has shape keys (a Basis and a raised one at 0.3, relative to the Basis). After a save, a reload
    and a walk back past E.data = B.data, the grid made again had none. The same with a copy of B's mesh (the
    positions are then read from the grid, not E's state)."""
    def dress(e):
        e.shape_key_add(name="Basis", from_mix=False)
        kb = e.shape_key_add(name="Raised", from_mix=False)
        for p in kb.data:
            p.co.z += 0.5
        kb.value, kb.slider_max = 0.3, 2.0
    for own in (False, True):
        grid = _left_and_made_again(dress, own)
        assert grid.shape_keys is not None and [k.name for k in grid.shape_keys.key_blocks] == ["Basis", "Raised"]
        kb = grid.shape_keys.key_blocks["Raised"]
        assert (round(kb.value, 6), kb.slider_max, kb.relative_key.name) == (0.3, 2.0, "Basis"), own
        assert all(abs(p.co.z - 0.5) < 1e-6 for p in kb.data), own


def _dress_red(e):
    e.data.materials.append(bpy.data.materials.new("Grid red"))


def _dress_keys(e):
    e.shape_key_add(name="Basis", from_mix=False)
    kb = e.shape_key_add(name="Raised", from_mix=False)
    for p in kb.data:
        p.co.z += 0.5


def test_a_change_of_mesh_with_an_update_of_the_mesh_it_leaves():
    """#164: the dressing's geometry update of E's grid reaches Hindsight with E.data = B.data (one operation). E's
    step was a mesh step of the mesh it uses now (B's mesh compared with the grid), so after a reload E took B's mesh
    and back one wrote the grid's 81 vertices onto it."""
    for dress in (_dress_red, _dress_keys):
        grid = _left_and_made_again(dress, flush=False)
        assert len(grid.vertices) == 81, dress.__name__


def test_a_script_edits_the_mesh_it_leaves_and_changes_mesh():
    """#164: one operation moves a vertex of E's grid, then sets E.data = B.data. The move is E's step with the
    change of mesh (a mesh step of the grid): back one, the grid is as before the move, before and after a reload,
    and B's mesh is untouched. Forward one again, the grid (no users) is as the operation left it."""
    def move_a_vertex(e):
        e.data.vertices[0].co.x += 0.25
        e.data.update()
    grid = _left_and_made_again(lambda e: None, in_op=move_a_vertex)
    assert abs(grid.vertices[0].co.x + 0.75) < 1e-6, grid.vertices[0].co.x


def test_a_mesh_left_by_that_step_is_made_again_as_it_left_it():
    """#164: as above, then E picks the grid back (the mesh browser). Saved between the two (the grid not saved),
    reloaded, forward one: the grid is made again as the first operation left it (vertex 0 x -0.75), not as E's
    state was before its move (-1.0)."""
    import tempfile
    grid = []

    def move_and_link():
        e = bpy.data.objects["E"]
        grid.append(e.data.name)
        e.data.vertices[0].co.x += 0.25
        e.data.update()
        e.data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def grid_back():
        bpy.data.objects["E"].data = bpy.data.meshes[grid[0]]
        return {"FINISHED"}
    r = L.Run([T.Op("move a vertex of E's mesh, E.data = B.data", move_and_link, ["E"]),
               T.Op("E.data = the grid", grid_back, ["E"])])
    uid = idmap.uid_of(bpy.data.objects["E"])
    runtime._goto_history(runtime.reg().history_for(uid), 1, True)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_leftmoved_"), "leftmoved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.refresh_mesh_users()
    assert grid[0] not in bpy.data.meshes, "the grid had no users, so it wasn't saved"
    h = runtime.reg().history_for(uid)
    runtime._goto_history(h, len(h.entries), True)      # (picking the grid back is two steps: #157's switch too)
    now = L._own(O.object_state(bpy.data.objects["E"], derived=False))
    assert now == L._own(r.states[2]["E"], r.renames), O.diff(now, L._own(r.states[2]["E"], r.renames))[:4]


def test_two_changes_of_mesh_in_a_row():
    """D203 (review of #166): E.data = B.data, then E.data = C.data (two operations, Ctrl+L twice). The second took
    the mesh E's state is of from the mesh E used (B's), so it compared B's mesh with E's state of the grid (#156)
    and made that its mesh step ("left"): E back one wrote the grid's 81 vertices onto B's mesh, and Blender's undo
    of the second no longer matched the history."""
    def link(src):
        def run():
            bpy.data.objects["E"].data = bpy.data.objects[src].data
            return {"FINISHED"}
        return T.Op(f"E.data = {src}.data", run, ["E"])
    r = L.Run([link("B"), link("C")])
    L.check_undo_matching(r)
    h = runtime.reg().history_for(idmap.uid_of(bpy.data.objects["E"]))
    for pos in (1, 0, 2):
        runtime._goto_history(h, pos, True)
        assert len(bpy.data.objects["B"].data.vertices) == 32, (pos, len(bpy.data.objects["B"].data.vertices))
        for name in ("E", "B", "C"):
            now = L._own(O.object_state(bpy.data.objects[name], derived=False))
            want = L._own(r.states[pos][name], r.renames)
            assert now == want, (name, pos, O.diff(now, want)[:4])


def test_an_edit_with_a_change_of_mesh_after_one_onto_a_mesh_nothing_records():
    """D230 (D203's limit): E.data = a copy of A's cube, a mesh nothing else records (E's state is read again from
    it), then one operation moves vertex 0 of the copy and sets E.data = B.data. D203 took E's state to be of a mesh
    an earlier change of mesh left, so the second change of mesh made no mesh step of the copy: back one, the copy
    kept the move. With and without a mesh step of the grid before (a move of vertex 3, so #157 switches E's state)."""
    import tempfile
    for step_before in (False, True):
        def move3():
            me = bpy.data.objects["E"].data
            me.vertices[3].co.z = 0.5
            me.update()
            return {"FINISHED"}

        def own_copy():
            bpy.data.objects["E"].data = bpy.data.objects["A"].data.copy()
            bpy.data.objects["E"].data.name = "Copy"
            return {"FINISHED"}

        def move_and_link():
            me = bpy.data.objects["E"].data
            me.vertices[0].co.x += 0.25
            me.update()
            bpy.data.objects["E"].data = bpy.data.objects["B"].data
            return {"FINISHED"}
        ops = [T.Op("move vertex 3 of E's grid", move3, ["E"])] if step_before else []
        r = L.Run(ops + [T.Op("E.data = a copy of A's mesh", own_copy, ["E"]),
                         T.Op("move vertex 0 of the copy, E.data = B.data", move_and_link, ["E"])])
        L.check_undo_matching(r)
        uid = idmap.uid_of(bpy.data.objects["E"])
        n = len(r.states) - 1
        path = os.path.join(tempfile.mkdtemp(prefix="hs_copyleft_"), "copyleft.blend")
        for when in ("before a reload", "after a reload"):
            if when == "after a reload":
                bpy.ops.wm.save_as_mainfile(filepath=path)
                bpy.ops.wm.open_mainfile(filepath=path)
                prefs.FORCE["record_scope"] = "EVERYTHING"
                datarec.refresh_mesh_users()
            h = runtime.reg().history_for(uid)
            lens = L.lengths()
            for pos in (n - 1, n, n - 1, 0, n):
                runtime._goto_history(h, r.lens[pos][uid], True)      # (#157: the switch is a step too)
                L.tick_like("tick")
                for name in ("E", "B", "A"):
                    now = L._own(O.object_state(bpy.data.objects[name], derived=False))
                    want = L._own(r.states[pos][name], r.renames)
                    assert now == want, (step_before, when, name, pos, O.diff(now, want)[:4])
                assert L.lengths() == lens, (step_before, when, pos, "a step was recorded")


def _ids():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def test_a_linked_duplicate_keeps_its_edits_of_the_mesh_left():
    """D204 (review of #166): F is a linked duplicate of E's grid. One operation moves vertex 0 and sets E.data =
    B.data (a "left" step of the grid, #164), so F records the grid and moves vertex 5 (a step of F's). E back one
    wrote E's whole state of the grid, which never saw F's move: vertex 5 went back, and the next tick made that a
    step of F's. The same with the move and the change of mesh as two operations (#156), and after a reload.
    F's move came after E's steps of the one mesh: it goes back and comes with them, and stays F's step."""
    import tempfile
    for one_op in (True, False):
        def setup():
            L.fresh_scene()
            f = bpy.data.objects.new("F", bpy.data.objects["E"].data)
            bpy.context.scene.collection.objects.link(f)

        def move0():
            me = bpy.data.objects["E"].data
            me.vertices[0].co.x += 0.25
            me.update()
            return {"FINISHED"}

        def link():
            if one_op:
                move0()
            bpy.data.objects["E"].data = bpy.data.objects["B"].data
            return {"FINISHED"}

        def move5():
            me = bpy.data.objects["F"].data
            me.vertices[5].co.z = 1.0
            me.update()
            return {"FINISHED"}
        ops = [] if one_op else [T.Op("move vertex 0 of E's mesh", move0, ["E"])]
        L.Run(ops + [T.Op("E.data = B.data", link, ["E"]), T.Op("move vertex 5 of F's mesh", move5, ["F"])],
              setup=setup)
        uid, fu = idmap.uid_of(bpy.data.objects["E"]), idmap.uid_of(bpy.data.objects["F"])
        path = os.path.join(tempfile.mkdtemp(prefix="hs_dupleft_"), "dupleft.blend")
        was = _ids()
        for when in ("before a reload", "after a reload"):
            if when == "after a reload":
                bpy.ops.wm.save_as_mainfile(filepath=path)
                bpy.ops.wm.open_mainfile(filepath=path)
                prefs.FORCE["record_scope"] = "EVERYTHING"
                datarec.refresh_mesh_users()
            h, f = runtime.reg().history_for(uid), runtime.reg().history_for(fu)
            for pos, x0 in ((0, -1.0), (len(h.entries), -0.75)):
                runtime._goto_history(h, pos, True)
                L.tick_like("tick")
                v = bpy.data.objects["F"].data.vertices
                where = f"one_op {one_op}, E at {pos} {when}"
                assert abs(v[0].co.x - x0) < 1e-6, (where, v[0].co.x)
                assert abs(v[5].co.z - (pos != 0)) < 1e-6, (where, "F's move of vertex 5", v[5].co.z)
                assert (f.cursor == len(f.entries)) == (pos != 0), (where, "F's cursor", f.cursor)
                assert _ids() == was, (where, "a step was made or cut")


def _with_f():
    L.fresh_scene()
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("F", bpy.data.objects["E"].data))


def _move(name, i, axis, value):
    def run():
        me = bpy.data.objects[name].data
        setattr(me.vertices[i].co, axis, value)
        me.update()
        return {"FINISHED"}
    return run


def test_a_topology_change_of_the_mesh_left_and_a_linked_duplicates_edits():
    """D232 (D204's limit): F is a linked duplicate of E's grid. E deletes a face of the grid and sets E.data = B.data
    (one operation, a "left" step, or two, #156), so F records the grid. D204 merges only what E's steps change, which
    it can't across a topology change, so E back one wrote E's whole state onto F's grid: F's move of vertex 5 since
    was lost and F's next tick made that a step of F's (without F's move, the tick still recorded the face coming
    back as F's). Now the grid is at every place of E as it was then, and F's history goes along."""
    import bmesh

    def delete_a_face():
        me = bpy.data.objects["E"].data
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.faces[0]], context="FACES_ONLY")
        bm.to_mesh(me)
        bm.free()
        me.update()
        return {"FINISHED"}
    for one_op in (True, False):
        for f_edits in (True, False):
            def link():
                if one_op:
                    delete_a_face()
                bpy.data.objects["E"].data = bpy.data.objects["B"].data
                return {"FINISHED"}
            ops = [] if one_op else [T.Op("delete a face of E's mesh", delete_a_face, ["E"])]
            ops += [T.Op("E.data = B.data", link, ["E"])]
            if f_edits:
                ops += [T.Op("move vertex 5 of F's mesh", _move("F", 5, "z", 1.0), ["F"])]
            L.Run(ops, setup=_with_f)
            uid = idmap.uid_of(bpy.data.objects["E"])
            h, n = runtime.reg().history_for(uid), L.lengths()
            bpy.context.view_layer.objects.active = bpy.data.objects["E"]
            for pos in (0, len(h.entries), 0):
                runtime.goto(bpy.context, pos)
                L.tick_like("tick")
                me, where = bpy.data.objects["F"].data, (one_op, f_edits, pos)
                assert L.lengths() == n, (where, "a step was recorded")
                assert bpy.data.objects["E"].data == (me if pos == 0 else bpy.data.objects["B"].data), where
                assert len(me.polygons) == (64 if pos == 0 else 63), (where, len(me.polygons))
                if f_edits:         # F's move came after E's steps: it goes and comes with them
                    assert abs(me.vertices[5].co.z - (pos != 0)) < 1e-6, (where, me.vertices[5].co.z)


def test_a_linked_duplicate_keeps_its_edits_across_a_switch():
    """D233 (D204's limit): F is a linked duplicate of E's grid. E moves vertex 0, then sets E.data = a copy of A's
    cube (#157's switch with it, D231), moves vertex 0 of the copy, and F moves vertex 5 of the grid. E back to the
    start crossed the switch, and E used a mesh of its own, so D204 merged nothing: E's whole state was written onto
    F's grid, vertex 5 went back and F's next tick made that a step of F's. Now F's step goes and comes with E's."""
    def own_copy():
        bpy.data.objects["E"].data = bpy.data.objects["A"].data.copy()
        bpy.data.objects["E"].data.name = "Copy"
        return {"FINISHED"}
    L.Run([T.Op("move vertex 0 of E's grid", _move("E", 0, "x", -0.75), ["E"]),
           T.Op("E.data = a copy of A's mesh", own_copy, ["E"]),
           T.Op("move vertex 0 of the copy", _move("E", 0, "x", 0.5), ["E"]),
           T.Op("move vertex 5 of F's mesh", _move("F", 5, "z", 1.0), ["F"])], setup=_with_f)
    uid, fu = idmap.uid_of(bpy.data.objects["E"]), idmap.uid_of(bpy.data.objects["F"])
    h, f, was = runtime.reg().history_for(uid), runtime.reg().history_for(fu), _ids()
    for pos, x0, copy_x0 in ((0, -1.0, None), (len(h.entries), -0.75, 0.5), (0, -1.0, None)):
        runtime._goto_history(h, pos, True)
        L.tick_like("tick")
        v = bpy.data.objects["F"].data.vertices
        assert abs(v[0].co.x - x0) < 1e-6, (pos, v[0].co.x)
        assert abs(v[5].co.z - (pos != 0)) < 1e-6, (pos, "F's move of vertex 5", v[5].co.z)
        assert (f.cursor == len(f.entries)) == (pos != 0), (pos, "F's cursor", f.cursor)
        assert _ids() == was, (pos, "a step was made or cut")
        if copy_x0 is not None:
            assert abs(bpy.data.objects["E"].data.vertices[0].co.x - copy_x0) < 1e-6, pos


def test_blenders_undo_of_that_jump():
    """D204: as above (one operation), with Blender's real undo of E's jump back one, then its redo: F's move of
    vertex 5 comes back, goes again with the redo, and nothing is recorded. D205: the cursor follows
    both, with and without F (it stayed: the jump noted the fingerprint of the grid it wrote under E, and after the
    undo E uses B's mesh). D206: Ctrl+Z of E's step after that, see test_blenders_undo_of_that_step."""
    from tests import t1_real_undo as RU
    for with_f in (True, False):
        L.fresh_scene()
        if with_f:
            bpy.context.scene.collection.objects.link(bpy.data.objects.new("F", bpy.data.objects["E"].data))
        L.track_all()
        u = RU.RealUndo()
        try:
            def move_and_link():
                me = bpy.data.objects["E"].data
                me.vertices[0].co.x += 0.25
                me.update()
                bpy.data.objects["E"].data = bpy.data.objects["B"].data

            def move5():
                me = bpy.data.objects["F"].data
                me.vertices[5].co.z = 1.0
                me.update()
            u.op("move vertex 0 of E's mesh, E.data = B.data", move_and_link)
            if with_f:
                u.op("move vertex 5 of F's mesh", move5)
            runtime._goto_history(runtime.reg().history_for(idmap.uid_of(bpy.data.objects["E"])), 0, True)
            was = _ids()
            for direction in ("undo", "redo", "undo"):
                label, problems = u.move(direction)
                L.tick_like("tick")
                assert not problems, (with_f, direction, label, problems)
                assert _ids() == was, (with_f, direction, "a step was made or cut")
                if with_f:
                    v = bpy.data.objects["F"].data.vertices
                    assert abs(v[5].co.z - (direction == "undo")) < 1e-6, (direction, "F's move of vertex 5", v[5].co.z)
        finally:
            u.close()


def test_blenders_undo_of_that_step():
    """D206: Ctrl+Z and Ctrl+Shift+Z of E's one-operation step (vertex 0 of the grid moved and E.data = B.data, a
    "left" step), with and without F, with and without Blender's undo of E's jump back one first. The cursor didn't
    follow: back on the grid, E owned it again and read its state from it, so the undo found no change of the grid to
    match (and the next tick recorded #157's switch); with F, or for the redo, E's mesh was another object's and
    nothing compared the grid. After, E's jumps write the grid as recorded and leave B's mesh alone."""
    from tests import t1_real_undo as RU
    for with_f in (True, False):
        for jump in (False, True):
            L.fresh_scene()
            if with_f:
                bpy.context.scene.collection.objects.link(bpy.data.objects.new("F", bpy.data.objects["E"].data))
            L.track_all()
            u = RU.RealUndo()
            try:
                def move_and_link():
                    me = bpy.data.objects["E"].data
                    me.vertices[0].co.x += 0.25
                    me.update()
                    bpy.data.objects["E"].data = bpy.data.objects["B"].data
                u.op("move vertex 0 of E's mesh, E.data = B.data", move_and_link)
                h = runtime.reg().history_for(idmap.uid_of(bpy.data.objects["E"]))
                grid = bpy.data.objects["F"].data.name if with_f else None
                n0 = RU.lengths()
                moves = ("undo", "redo", "undo")
                if jump:
                    runtime._goto_history(h, 0, True)
                    moves = ("undo",) + moves
                for direction in moves:
                    label, problems = u.move(direction)
                    L.tick_like("tick")
                    where = (with_f, jump, direction, label)
                    assert not problems, (where, problems)
                    assert RU.lengths() == n0, (where, "a step was recorded", RU.lengths(), n0)
                for pos, x0 in ((1, -0.75), (0, -1.0)):
                    runtime._goto_history(h, pos, True)
                    assert len(bpy.data.objects["B"].data.vertices) == 32, (with_f, jump, pos)
                    me = bpy.data.objects["E"].data if pos == 0 else bpy.data.meshes.get(grid or "")
                    if me is not None:
                        assert abs(me.vertices[0].co.x - x0) < 1e-6, (with_f, jump, pos, me.vertices[0].co.x)
            finally:
                u.close()


def test_blenders_undo_of_a_change_of_mesh():
    """D207: a vertex of E's grid moved, then E.data = B.data (two operations, #156; B's mesh a copy of the grid with
    its own positions). After Ctrl+Z of the second, Blender's undo read E's state of the grid again (E owns it again)
    and queued #157's switch as if E's steps up to its cursor were of another mesh, from its cursor before the undo:
    the next tick recorded it and cut the redo. After Ctrl+Shift+Z, E back one wrote the grid onto B's mesh."""
    from tests import t1_real_undo as RU
    L.fresh_scene()
    b = bpy.data.objects["B"]
    b.data = bpy.data.objects["E"].data.copy()
    for v in b.data.vertices:
        v.co.z += 2.0
    L.track_all()
    mine = [tuple(v.co) for v in b.data.vertices]
    u = RU.RealUndo()
    try:
        def move0():
            me = bpy.data.objects["E"].data
            me.vertices[0].co.x += 0.25
            me.update()

        def link():
            bpy.data.objects["E"].data = bpy.data.objects["B"].data
        u.op("move vertex 0 of E's mesh", move0)
        u.op("E.data = B.data", link)
        h = runtime.reg().history_for(idmap.uid_of(bpy.data.objects["E"]))
        n0, seqs = RU.lengths(), [e.meta.get("seq") for e in h.entries]
        for direction in ("undo", "redo"):
            label, problems = u.move(direction)
            L.tick_like("tick")
            assert not problems, (direction, label, problems)
            assert RU.lengths() == n0, (direction, "a step was recorded", RU.lengths(), n0)
            assert [e.meta.get("seq") for e in h.entries] == seqs, (direction, "E's steps changed")
        for pos in (0, 1, 2):
            runtime._goto_history(h, pos, True)
            assert [tuple(v.co) for v in bpy.data.objects["B"].data.vertices] == mine, (pos, "B's mesh was written")
    finally:
        u.close()


def test_blenders_undo_of_a_change_of_mesh_onto_a_mesh_nothing_records():
    """D231: a vertex of E's grid moved, E.data = a copy of A's cube (E's state read from it: #157's switch, recorded
    after the change of mesh), then a vertex of the copy moved with E.data = B.data. Ctrl+Z three times and
    Ctrl+Shift+Z three times: E's cursor follows each (the switch with its change of mesh), nothing is recorded, and
    E's jumps after it write each mesh as recorded."""
    from tests import t1_real_undo as RU
    L.fresh_scene()
    L.track_all()
    u = RU.RealUndo()
    try:
        def move3():
            me = bpy.data.objects["E"].data
            me.vertices[3].co.z = 0.5
            me.update()

        def own_copy():
            bpy.data.objects["E"].data = bpy.data.objects["A"].data.copy()
            bpy.data.objects["E"].data.name = "Copy"

        def move_and_link():
            me = bpy.data.objects["E"].data
            me.vertices[0].co.x += 0.25
            me.update()
            bpy.data.objects["E"].data = bpy.data.objects["B"].data
        u.op("move vertex 3 of E's grid", move3)
        u.op("E.data = a copy of A's mesh", own_copy)
        u.op("move vertex 0 of the copy, E.data = B.data", move_and_link)
        h = runtime.reg().history_for(idmap.uid_of(bpy.data.objects["E"]))
        n0, seqs = RU.lengths(), [e.meta.get("seq") for e in h.entries]
        for direction in ("undo",) * 3 + ("redo",) * 3:
            label, problems = u.move(direction)
            L.tick_like("tick")
            assert not problems, (direction, label, problems)
            assert RU.lengths() == n0, (direction, label, "a step was recorded")
            assert [e.meta.get("seq") for e in h.entries] == seqs, (direction, label, "E's steps changed")
        for pos, mesh, z3, x0 in ((0, "Grid", 0.0, -1.0), (len(h.entries), "Cylinder", 0.5, -0.75),
                                  (1, "Grid", 0.5, -1.0), (len(h.entries), "Cylinder", 0.5, -0.75)):
            runtime._goto_history(h, pos, True)
            assert bpy.data.objects["E"].data.name == mesh, (pos, bpy.data.objects["E"].data.name)
            got = bpy.data.meshes["Grid"].vertices[3].co.z, bpy.data.meshes["Copy"].vertices[0].co.x
            assert abs(got[0] - z3) < 1e-6 and abs(got[1] - x0) < 1e-6, (pos, got)
    finally:
        u.close()


def test_a_mesh_made_again_keeps_its_custom_properties():
    """#163: E's grid has custom properties of its own. After a save, a reload and a walk back past E.data = B.data,
    the grid made again had none."""
    def dress(e):
        e.data["note"] = "the grid's own"
        e.data["weights"] = [0.25, 0.5]
    grid = _left_and_made_again(dress)
    assert (grid.get("note"), list(grid.get("weights", ()))) == ("the grid's own", [0.25, 0.5])


def test_a_mesh_made_again_leaves_images_alone():
    """D210: E's grid has a shape key and a material whose Image Texture node uses a packed image (pixels 0.2), and
    E's state has read its baseline (as entering Texture Paint does) before E.data = B.data. The image is then
    painted to 0.8 outside E's history, saved and reloaded: walking back past the change of mesh made the grid again
    and wrote the baseline back onto the image (0.2 at both ends, the paint gone)."""
    import numpy as np

    def dress(e):
        img = bpy.data.images.new("Tex", 4, 4)
        img.pixels.foreach_set(np.full(64, 0.2, np.float32))
        img.pack()
        mat = bpy.data.materials.new("Grid tex")
        mat.use_nodes = True
        mat.node_tree.nodes.new("ShaderNodeTexImage").image = img
        e.data.materials.append(mat)
        e.shape_key_add(name="Basis", from_mix=False)

    def paint():
        img = bpy.data.images["Tex"]
        px = np.full(64, 0.8, np.float32)
        px[3::4] = 1.0
        img.pixels.foreach_set(px)
        img.pack()

    def mean():
        px = np.empty(64, np.float32)
        bpy.data.images["Tex"].pixels.foreach_get(px)
        return float(px.mean())
    _left_and_made_again(dress, in_op=runtime.refresh_images, before_save=paint)
    assert abs(mean() - 0.85) < 0.01, mean()


def test_a_mesh_made_again_keeps_its_vertex_group_weights():
    """D211: E's grid has a vertex group G (10 vertices at 0.7). After a save, a reload and a walk back past
    E.data = B.data, G came back with no members. The same with a copy of B's mesh (the weights are then read from
    the grid, not E's state)."""
    import numpy as np
    from hindsight.bl import meshio

    def dress(e):
        e.vertex_groups.new(name="G").add(list(range(10)), 0.7, "REPLACE")
    for own in (False, True):
        _left_and_made_again(dress, own)
        E = bpy.data.objects["E"]
        runtime._goto_history(runtime.reg().history_for(idmap.uid_of(E)), 0, True)
        w = meshio.read_weights(E, E.data).get(meshio.vg_key("G"))
        assert w is not None, own
        assert np.allclose(w[:10], 0.7) and np.isnan(w[10:]).all(), (own, w)


def test_a_mesh_made_again_keeps_its_animation():
    """D220: E's grid has a shape key whose value is keyed (0 at frame 1, 1 at frame 10) and an action of its own
    (its custom property glow, 0.1 at frame 1, 0.5 at frame 10). After a save, a reload and a walk back past
    E.data = B.data, the grid made again had neither action, so nothing played. The same with a copy of B's mesh."""
    def dress(e):
        e.shape_key_add(name="Basis", from_mix=False)
        kb = e.shape_key_add(name="Raised", from_mix=False)
        for f, v in ((1, 0.0), (10, 1.0)):
            kb.value = v
            kb.keyframe_insert("value", frame=f)
        for f, v in ((1, 0.1), (10, 0.5)):
            e.data["glow"] = v
            e.data.keyframe_insert('["glow"]', frame=f)
        # Raised starts at its keyframe's 0.0: the 1.0 typed last is gone at the next view layer update or frame change, and
        # before 5.0 a jump updates the view layer itself (#694), so nobody ever sees it at a place
        bpy.context.scene.frame_set(1)
        played[:] = [e.data.animation_data.action.name, e.data.shape_keys.animation_data.action.name]
    played = []
    for own in (False, True):
        grid = _left_and_made_again(dress, own)
        assert getattr(grid.animation_data, "action", None) is not None, own
        assert getattr(grid.shape_keys.animation_data, "action", None) is not None, own
        assert [grid.animation_data.action.name, grid.shape_keys.animation_data.action.name] == played, own
        E = bpy.data.objects["E"]
        runtime._goto_history(runtime.reg().history_for(idmap.uid_of(E)), 0, True)
        assert E.data == grid, own
        for f, k, glow in ((10, 1.0, 0.5), (1, 0.0, 0.1)):
            bpy.context.scene.frame_set(f)
            got = (round(grid.shape_keys.key_blocks["Raised"].value, 5), round(grid["glow"], 5))
            assert got == (k, glow), (own, f, got)
        bpy.context.scene.frame_set(1)


def test_a_mesh_made_again_keeps_its_drivers():
    """D222: E's grid has Raised at 0.7, a custom property glow at 0.4 and two driven shape keys: ByKey reads
    Raised's value (a target of type Key, the grid's own), ByMesh reads the grid's glow. After a save, a reload and a
    walk back past E.data = B.data, both drivers had no target and read 0.0. The same with a copy of B's mesh."""
    def drive(kb, id_type, idb, path):
        d = kb.driver_add("value").driver
        d.type = "AVERAGE"
        t = d.variables.new().targets[0]
        t.id_type, t.id, t.data_path = id_type, idb, path

    def dress(e):
        e.shape_key_add(name="Basis", from_mix=False)
        e.shape_key_add(name="Raised", from_mix=False).value = 0.7
        e.data["glow"] = 0.4
        drive(e.shape_key_add(name="ByKey", from_mix=False), "KEY", e.data.shape_keys, 'key_blocks["Raised"].value')
        drive(e.shape_key_add(name="ByMesh", from_mix=False), "MESH", e.data, '["glow"]')
    for own in (False, True):
        grid = _left_and_made_again(dress, own)
        E = bpy.data.objects["E"]
        runtime._goto_history(runtime.reg().history_for(idmap.uid_of(E)), 0, True)
        assert E.data == grid, own
        keys = grid.shape_keys
        ids = {fc.data_path: fc.driver.variables[0].targets[0].id for fc in keys.animation_data.drivers}
        assert ids == {'key_blocks["ByKey"].value': keys, 'key_blocks["ByMesh"].value': grid}, (own, ids)
        for raised, glow in ((0.7, 0.4), (0.3, 0.9)):     # the values kept, then new ones: the drivers follow
            keys.key_blocks["Raised"].value, grid["glow"] = raised, glow
            bpy.context.scene.frame_set(1)
            got = (round(keys.key_blocks["ByKey"].value, 5), round(keys.key_blocks["ByMesh"].value, 5))
            assert got == (raised, glow), (own, got)


def test_the_owner_after_a_reload_with_the_cursor_after_a_change_of_mesh():
    """D195: E gets a mesh of its own, a linked duplicate named D (first by name) shares it, a script moves a vertex
    (E's step), E's history back before that step, save, reload: E records the mesh (its steps are ahead of its
    cursor, D45), so a later edit goes into E's history and scrubbing E keeps it."""
    import tempfile

    def own_mesh():
        e = bpy.data.objects["E"]
        e.data = e.data.copy()
        return {"FINISHED"}

    def rename_dup():
        bpy.data.objects["E.001"].name = "D"
        return {"FINISHED"}

    def move_a_vertex():
        me = bpy.data.objects["E"].data
        me.vertices[0].co.x += 0.25
        me.update()
        return {"FINISHED"}
    L.Run([T.Op("E.data = a copy", own_mesh, ["E"]), T.duplicate("E", linked=True),
           T.Op("rename E.001 to D", rename_dup, ["E.001"]),
           T.Op("a script moves a vertex of E's mesh", move_a_vertex, ["E"])])
    h = runtime.history_of(bpy.data.objects["E"])
    last = max(i for i, x in enumerate(h.entries) if x.meta.get("kind") != "DATA")
    runtime._goto_history(h, last, True)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_d45_"), "d45.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.refresh_mesh_users()
    from tests import oracle as O
    e, d = bpy.data.objects["E"], bpy.data.objects["D"]
    assert datarec.mesh_owner_name(e) == "E", "after a reload"
    nd, kept = len(runtime.history_of(d).entries), [x.seq for x in runtime.history_of(e).entries]
    e.data.vertices[1].co.x += 0.5
    e.data.update()
    L.tick_like("a script moves vertex 1 of the shared mesh")
    h = runtime.history_of(e)
    assert len(kept) > last and [x.seq for x in h.entries[:-2]] == kept and "back" in h.entries[-2].meta["extra"], "after E's last step: Back, the edit"
    assert len(runtime.history_of(d).entries) == nd, "the edit is E's step"
    end = O.read_mesh(e, O.mesh_state)
    runtime._goto_history(h, 0, True)
    runtime._goto_history(h, len(h.entries), True)
    assert O.read_mesh(e, O.mesh_state) == end, "scrubbing E's history undid the later edit"


def test_the_owner_of_a_shared_mesh_after_a_reload():
    """D45: after a reload the object whose history holds the shared mesh's steps records it (not the
    first by name): an edit through the other one isn't undone by scrubbing the first one's history."""
    import os, tempfile
    from tests import oracle as O
    L.fresh_scene()
    L.track_all()
    for o in [T.duplicate("A", linked=True), T.edit("A", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))),
              T.leave_edit("A")]:
        o.run()
        L.tick_like(o.label)
    bpy.data.objects["A"].name = "Zed"                  # the duplicate's name sorts first now
    L.tick_like("rename")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_owner_"), "owner.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    zed, a1 = bpy.data.objects["Zed"], bpy.data.objects["A.001"]
    datarec.refresh_mesh_users()
    assert datarec.mesh_owned_elsewhere(a1) and not datarec.mesh_owned_elsewhere(zed)
    T.edit("A.001", "scale", lambda: bpy.ops.transform.resize(value=(1.5, 1.5, 1.5))).run()
    L.tick_like("scale")
    T.leave_edit("A.001").run()
    T.select()
    runtime.check_mode_transition()
    L.tick_like("leave")
    end = O.read_mesh(zed, O.mesh_state)
    h = runtime.history_of(zed)
    runtime._goto_history(h, 0, True)
    runtime._goto_history(h, len(h.entries), True)
    assert O.read_mesh(zed, O.mesh_state) == end, "scrubbing Zed's history undid the edit made through A.001"


def _scene_with_a_linked_rig():
    import os, tempfile
    lib = os.path.join(tempfile.mkdtemp(prefix="hs_lib_"), "rig_lib.blend")
    H.fresh(register=False)
    bpy.ops.object.empty_add(location=(5, 5, 5))
    C.active_object.name = "Rig"
    bpy.ops.wm.save_as_mainfile(filepath=lib)
    L.fresh_scene()
    with bpy.data.libraries.load(lib, link=True) as (_src, dst):
        dst.objects = ["Rig"]
    C.scene.collection.objects.link(dst.objects[0])


def _parent_to_rig(name, keep):
    def run():
        T.select(name)
        rig = next(o for o in bpy.data.objects if o.name == "Rig" and o.library is not None)
        rig.select_set(True)
        C.view_layer.objects.active = rig
        return bpy.ops.object.parent_set(type="OBJECT", keep_transform=keep)
    return T.Op(f"parent {name} to the linked rig", run, [name])


def _target_rig(name):
    def run():
        T.select(name)
        bpy.ops.object.constraint_add(type="COPY_ROTATION")
        bpy.data.objects[name].constraints[-1].target = next(o for o in bpy.data.objects if o.library is not None)
        return {"FINISHED"}
    return T.Op(f"constraint on {name} targeting the linked rig", run, [name])


def test_references_to_linked_objects():
    """D48: a parent and a constraint target linked from another file are recorded (as library,
    type and name) and put back; they used to be recorded as empty and cleared by any scrub."""
    ops = [_parent_to_rig("A", True), _target_rig("A"), T.translate("A", (0, 1, 0)), T.unparent("A", "CLEAR")]
    r = L.Run(ops, setup=_scene_with_a_linked_rig)
    L.check_object_histories(r, full=True)
    L.check_global(r, full=True)
    h = runtime.history_of(bpy.data.objects["A"])
    runtime._goto_history(h, 2, True)
    a = bpy.data.objects["A"]
    assert a.parent is not None and a.parent.library is not None and a.constraints[-1].target is not None


def test_deleted_objects_come_back_complete():
    """D49: objects brought back by the global timeline come back with their modifiers (and their
    settings), custom properties (groups too), object-linked material slots, display settings and
    hidden state; they used to lose them."""
    def scene():
        L.fresh_scene()
        a = bpy.data.objects["A"]
        a.modifiers.new("Bevel", "BEVEL").width = 0.123
        a.modifiers.new("Sub", "SUBSURF").levels = 2
        a.data.materials.append(bpy.data.materials.new("Red"))
        a.material_slots[0].link = "OBJECT"
        a.material_slots[0].material = bpy.data.materials.new("ObjLevel")
        a["group"] = {"k": 1.5, "s": "x"}
        a["arr"] = [1.0, 2.0, 3.0]
        a.color = (0.1, 0.2, 0.3, 1.0)
        a.display_type = "WIRE"
        a.vertex_groups.new(name="VG").add([0, 1, 2], 0.5, "REPLACE")
        p = bpy.data.objects["Pivot"]
        p.empty_display_size = 2.5
        p["note"] = "hello"
        b = bpy.data.objects["B"]
        b.hide_set(True)
    def delete_hidden(name):
        def run():
            ob = bpy.data.objects[name]
            with C.temp_override(selected_objects=[ob], selected_editable_objects=[ob], active_object=ob):
                return bpy.ops.object.delete()       # what the Outliner's Delete does on a hidden object
        return T.Op(f"delete hidden {name}", run, ["scene"])
    r = L.Run([T.delete(["A"]), T.delete(["Pivot"]), delete_hidden("B")], setup=scene)
    L.check_global(r, full=True)


def _whole_after_opening(o, at):
    """The object that operation o adds or deletes isn't in the file saved at position `at`, so Blender saves nothing of
    it or its mesh. Opened again, every position still has it with its weights, shape keys, materials and properties."""
    setup()
    a = bpy.data.objects["A"]
    a.vertex_groups.new(name="Arm").add([0, 1], 0.5, "REPLACE")
    _dress_keys(a)
    a.data.shape_keys.key_blocks["Raised"].value = 0.25
    _dress_red(a)
    a.data["note"] = "hello"
    L.tick_like("dress")
    runtime.set_global(C, True)
    for x in (T.translate("A", (1, 0, 0)), o):
        x.run()
        L.tick_like(x.label)
    n = glen()
    states = []
    for g in range(n + 1):
        runtime.global_goto(C, g)
        states.append(everything())
    runtime.global_goto(C, n + at)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_whole_"), "whole.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    wrong = {}
    for g in (*range(n, -1, -1), *range(n + 1)):
        runtime.global_goto(C, g)
        got = everything()
        if got != states[g]:
            wrong.setdefault(g, O.diff(states[g], got)[:8])
    assert not wrong, wrong


def test_an_object_added_ahead_of_the_saved_position_comes_whole():
    _whole_after_opening(T.duplicate("A"), -1)


def test_an_object_deleted_before_saving_comes_back_whole():
    _whole_after_opening(T.delete(["A"]), 0)


def test_a_vertex_group_made_by_a_step_goes_with_it_after_opening():
    """Saved right after the step that made the group; opened again, the position before it has no group."""
    setup()
    runtime.set_global(C, True)
    T.translate("A", (1, 0, 0)).run()
    L.tick_like("move")
    before = everything()
    bpy.data.objects["A"].vertex_groups.new(name="Arm").add([0, 1], 0.5, "REPLACE")
    L.tick_like("weights")
    n, after = glen(), everything()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_group_"), "group.blend")
    for opened in (False, True):
        if opened:
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
        for g, want in ((n - 1, before), (n, after), (n - 1, before), (n, after)):
            runtime.global_goto(C, g)
            got = everything()
            assert got == want, (opened, g, n, O.diff(want, got)[:6])


def test_deleted_object_comes_back_as_last_seen():
    """D149 (found by test_bl_t1_prop in the Blender 5.3 binary on CI): hidden, shown again, then deleted, an
    object came back hidden: its kept body (what brings it back) was read again only when the depsgraph
    reported the object, and hiding sends nothing. The body is read again whenever a step changes it."""
    def hide(name, state):
        def run():
            T.select(name)
            bpy.data.objects[name].hide_set(state)
            return {"FINISHED"}
        return T.Op(f"hide {name} {state}", run, [name])
    r = L.Run([hide("E", True), hide("E", False), T.delete(["E"])], setup=L.fresh_scene)
    L.check_global(r, full=True)


def test_several_objects_in_edit_mode():
    """D52: with A and B in Edit Mode together, each operation is one step in each of them and one
    position on the global timeline, exact both ways."""
    from tests import oracle as O
    from hindsight.core import globaltl
    L.fresh_scene()
    L.track_all()
    runtime.reg().preserve_modes = False
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    states = [(O.read_mesh(a, O.mesh_state), O.read_mesh(b, O.mesh_state))]
    T.select("A", "B", active="B")
    bpy.ops.object.mode_set(mode="EDIT")
    runtime.check_mode_transition()
    L.tick_like("Toggle Edit Mode")
    bpy.ops.mesh.select_all(action="SELECT")
    for fn in (lambda: bpy.ops.transform.translate(value=(0, 0, 0.5)),
               lambda: bpy.ops.transform.resize(value=(1.5, 1.5, 1.5))):
        fn()
        L.tick_like("edit")
        states.append((O.read_mesh(a, O.mesh_state), O.read_mesh(b, O.mesh_state)))
    bpy.ops.object.mode_set(mode="OBJECT")
    runtime.check_mode_transition()
    L.tick_like("Toggle Edit Mode")
    for ob in (a, b):
        assert len(runtime.history_of(ob).entries) == 2, (ob.name, [e.meta.get("label") for e in runtime.history_of(ob).entries])
    groups = globaltl.global_groups(runtime.reg(), runtime._visible_uids())
    assert len(groups) == 2, len(groups)
    for g in (1, 0, 2, 1):
        runtime.global_goto(C, g, True)
        assert (O.read_mesh(a, O.mesh_state), O.read_mesh(b, O.mesh_state)) == states[g], g


def test_separate_is_one_operation():
    """D58: P (Separate) in Edit Mode: the new object (scene) and the source's Edit Mode step are one
    position on the global timeline."""
    from hindsight.core import globaltl
    L.fresh_scene()
    L.track_all()
    b = bpy.data.objects["B"]
    T.select("B")
    bpy.ops.object.mode_set(mode="EDIT")
    runtime.check_mode_transition()
    L.tick_like("Toggle Edit Mode")
    bpy.ops.mesh.select_all(action="DESELECT")
    T._select_faces(3)(b)
    bpy.ops.mesh.separate(type="SELECTED")
    runtime.check_mode_transition()
    L.tick_like("Separate")
    bpy.ops.object.mode_set(mode="OBJECT")
    runtime.check_mode_transition()
    L.tick_like("Toggle Edit Mode")
    groups = globaltl.global_groups(runtime.reg(), runtime._visible_uids())
    assert len(groups) == 1, [[s for s, _h, _i in g] for g in groups]


def _lengths():
    return {hid: len(h.entries) for hid, h in runtime.reg().histories.items()}


def test_a_name_another_object_holds():
    """D47: A renamed X, then B renamed A; X's own history back to before its rename can't call it A
    (B is A now): Blender calls it A.001, the sidebar says why, and the next unrelated operation
    records nothing on X (it used to record 'A' to 'A.001' and cut X's steps). Forward again, X."""
    from hindsight.bl import warnings as W
    L.fresh_scene()
    L.track_all()
    ua = idmap.uid_of(bpy.data.objects["A"])
    for name, new in (("A", "X"), ("B", "A")):
        T.select(name)
        bpy.data.objects[name].name = new
        L.tick_like(f"rename {name}")
    h = runtime.reg().history_for(ua)
    n = len(h.entries)
    runtime._goto_history(h, 0, True)
    x = idmap.find(ua)
    assert x.name == "A.001", x.name
    notes = " ".join(t for _s, t in W.everything_notes(C, x))
    assert "called A" in notes and "A.001" in notes, notes
    before = _lengths()
    T.translate("C", (0, 0, 1)).run()
    L.tick_like("move C")
    changed = {k for k, v in _lengths().items() if before.get(k) != v}
    assert changed == {runtime.reg().history_for(idmap.uid_of(bpy.data.objects["C"])).uid}, changed
    assert len(h.entries) == n and h.cursor == 0, "X's history was cut"
    runtime._goto_history(h, n, True)
    assert x.name == "X" and not any("called" in t for _s, t in W.everything_notes(C, x))


def test_a_deleted_object_back_while_its_name_is_taken():
    """D47: C deleted, then an object that isn't recorded (and was there before) takes the name C;
    going back over the deletion brings C back as C.001, and nothing is recorded for the name."""
    L.fresh_scene()
    L.track_all()
    uc = idmap.uid_of(bpy.data.objects["C"])
    holder = bpy.data.objects["Pivot"]                  # there from the start, not recorded
    datarec.set_tracked(holder, False)
    T.delete(["C"]).run()
    L.tick_like("delete C")
    holder.name = "C"
    L.tick_like("rename the holder")
    runtime.global_goto(C, 0, True)
    back = idmap.find(uc)
    assert back is not None and back.name == "C.001", getattr(back, "name", None)
    before = _lengths()
    T.translate("A", (0, 0, 1)).run()
    L.tick_like("move A")
    changed = {k: [e.load().label for e in runtime.reg().histories[k].entries[before.get(k, 0):]] for k, v in _lengths().items() if before.get(k) != v}
    ha, hs = (runtime.history_of(o) for o in (bpy.data.objects["A"], C.scene))
    assert changed == {ha.uid: ["move A"], hs.uid: ["Back to the start"]}, (changed, ha.uid, hs and hs.uid)


def mesh_steps(ob) -> int:
    h = runtime.reg().history_for(idmap.uid_of(ob))
    return 0 if h is None else sum(1 for e in h.entries if e.meta.get("kind") != "DATA")


def test_linked_duplicates_record_their_mesh_once():
    """D39: Alt+D, then Edit Mode through the original and through the duplicate. The shared mesh is
    recorded once, in the original's history (its owner); the duplicate records its own object data
    and says where its mesh is recorded. Every history is exact, nothing is read in the middle of an
    Edit Mode visit, and the global timeline is exact at every operation."""
    r = L.Run([T.duplicate("B", True), T.edit_ops("B", 0)[0], T.translate("B.001", (0, 2, 0))])
    T.select()
    L.tick_like("leave Edit Mode")
    b, b1 = bpy.data.objects["B"], bpy.data.objects["B.001"]
    assert b1.data == b.data and datarec.is_tracked(b1)
    assert mesh_steps(b1) == 0, "the duplicate recorded the shared mesh too"
    notes = " ".join(t for _s, t in W.everything_notes(C, b1))
    assert "Shares its mesh with B" in notes, notes
    n = mesh_steps(b)
    r.add(T.edit_ops("B.001", 5)[0])                       # Edit Mode through the duplicate
    T.select()
    L.tick_like("leave Edit Mode")
    assert mesh_steps(b1) == 0 and mesh_steps(b) == n + 1, (mesh_steps(b1), mesh_steps(b), n)
    r.states[-1] = L.snap()                                # the visit is one step, taken on leaving
    r.lens[-1] = L.lengths()
    r.seqs[-1] = L.max_seq()
    L.check_global(r, full=True)
    L.check_object_histories(r, full=True)


def test_a_deleted_collection_comes_back():
    """D55: A in a new collection Outer, Outer deleted the way the outliner does it (A goes to the
    Scene Collection), then C in a new collection that takes the name Outer. The global history back
    and forward again matches every real state: A goes back into Outer once Outer exists again
    (it stayed in the Scene Collection), Outer gets its own name back (it was Outer.001), and no
    empty collection is left over when it's deleted again. A's own history can't bring Outer back
    and says so."""
    setup()
    states, seqs = [L.snap()], [L.max_seq()]

    def step(o):
        o.run() if isinstance(o, T.Op) else o()
        L.tick_like("step")
        states.append(L.snap())
        seqs.append(L.max_seq())
    step(T.move_to_collection("A", "Outer", new=True))

    def delete_outer():
        outer = bpy.data.collections["Outer"]
        for ob in list(outer.objects):
            if ob.name not in C.scene.collection.objects:
                C.scene.collection.objects.link(ob)
        bpy.data.collections.remove(outer)
    step(delete_outer)
    step(T.move_to_collection("C", "Outer", new=True))
    step(T.translate("A", (0, 0, 1)))
    for i in list(range(len(seqs)))[::-1] + list(range(len(seqs))):
        L.goto_after(seqs[i])
        d = O.diff(states[i], L.snap())
        assert not d, (i, d[:3])
    assert not [c.name for c in bpy.data.collections if c.users == 0], "an empty collection was left over"
    a = bpy.data.objects["A"]
    h = runtime.history_of(a)
    runtime._goto_history(h, 0, True)
    runtime._goto_history(h, 1, True)                   # A in the deleted Outer
    assert [c.name for c in a.users_collection] == ["Scene Collection"]
    notes = " ".join(t for _s, t in W.everything_notes(C, a))
    assert "the collection Outer" in notes, notes
    runtime._goto_history(h, len(h.entries), True)
    assert not any("deleted now" in t for _s, t in W.everything_notes(C, a))


def _b_back_to_its_parenting():
    """B parented to A, A deleted, B's own history back to the parenting (A can't come back that way)."""
    setup()
    for o in (T.parent("B", "A", False), T.delete(["A"])):
        o.run()
        L.tick_like(o.label)
    b = bpy.data.objects["B"]
    runtime._goto_history(runtime.history_of(b), 1, True)
    return b


def _notes(ob) -> str:
    return " ".join(t for _s, t in W.everything_notes(C, ob))


def test_the_next_operation_while_a_reference_waits():
    """D60: while B's parent A is deleted, the next operation on B (a move) records only the move (it
    also recorded the parent as cleared); back over the move, B is where it was and still waits for
    A. Parenting B to C yourself ends the wait: the note goes."""
    b = _b_back_to_its_parenting()
    hb = runtime.history_of(b)
    T.translate("B", (0, 0, 1)).run()
    L.tick_like("move B")
    keys = {(r.adapter, p) for r in hb.entries[-1].load().records for p in r.changes}
    assert keys == {("rna", "location")}, keys
    assert "refers to A" in _notes(b)
    loc = tuple(b.location)
    runtime._goto_history(hb, len(hb.entries) - 1, True)
    assert b.parent is None and tuple(b.location) != loc and "refers to A" in _notes(b)
    runtime._goto_history(hb, len(hb.entries), True)
    assert tuple(b.location) == loc
    T.parent("B", "C", False).run()
    L.tick_like("parent B to C")
    assert b.parent == bpy.data.objects["C"] and "refers to" not in _notes(b), _notes(b)


def test_a_reference_that_waits_after_a_reload():
    """D57: B waiting for its deleted parent A, saved and reopened: the sidebar still says B refers to A
    (it said nothing), and the global history brings A back with B parented to it (B stayed without a
    parent). Parented to C in a session without Hindsight in between, the wait is over: no note, and C
    stays B's parent."""
    import tempfile
    import hindsight
    for outside in (False, True):
        _b_back_to_its_parenting()
        T.select()
        path = os.path.join(tempfile.mkdtemp(prefix="hs_wait_"), "wait.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        if outside:
            hindsight.unregister()
            H._registered[0] = False
            bpy.data.objects["B"].parent = bpy.data.objects["C"]
            bpy.ops.wm.save_as_mainfile(filepath=path)
            hindsight.register()
            H._registered[0] = True
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        b = bpy.data.objects["B"]
        if outside:
            assert "refers to" not in _notes(b) and b.parent == bpy.data.objects["C"], _notes(b)
            continue
        assert "refers to A" in _notes(b), _notes(b)
        assert b.parent is None
        runtime.global_goto(C, 1, True)
        assert b.parent == bpy.data.objects["A"], b.parent
        assert "refers to" not in _notes(b)
        runtime.global_goto(C, glen(), True)
        assert "A" not in bpy.data.objects and b.parent is None and "refers to" not in _notes(b)


for fn in (test_added_object_is_recorded_fully, test_duplicate_of_a_child_keeps_its_changes,
           test_reference_to_a_deleted_object, test_restoring_a_parent_keeps_its_inverse,
           test_linked_duplicates_record_their_mesh_once, test_first_edit_visit_is_a_step,
           test_dragging_while_a_linked_duplicate_is_in_edit_mode, test_a_linked_duplicate_gets_its_own_mesh,
           test_the_owner_of_a_shared_mesh_deleted,
           test_the_owner_of_a_shared_mesh_deleted_by_the_operation_that_ends_a_visit,
           test_undo_over_the_deleted_owner_of_a_shared_mesh,
           test_an_owner_that_comes_back_after_an_undo_then_is_deleted_again,
           test_linking_an_edited_objects_data_onto_a_shared_mesh,
           test_an_object_takes_over_a_shared_mesh_after_linking_its_data,
           test_a_mesh_left_twice_is_made_again_as_the_step_crossed_left_it,
           test_a_mesh_made_again_keeps_its_materials, test_a_mesh_made_again_keeps_its_shape_keys,
           test_a_mesh_made_again_keeps_its_custom_properties, test_a_mesh_made_again_leaves_images_alone,
           test_a_mesh_made_again_keeps_its_vertex_group_weights, test_a_mesh_made_again_keeps_its_animation,
           test_a_mesh_made_again_keeps_its_drivers, test_a_change_of_mesh_with_an_update_of_the_mesh_it_leaves,
           test_a_script_edits_the_mesh_it_leaves_and_changes_mesh,
           test_a_mesh_left_by_that_step_is_made_again_as_it_left_it, test_two_changes_of_mesh_in_a_row,
           test_an_edit_with_a_change_of_mesh_after_one_onto_a_mesh_nothing_records,
           test_a_linked_duplicate_keeps_its_edits_of_the_mesh_left,
           test_a_topology_change_of_the_mesh_left_and_a_linked_duplicates_edits,
           test_a_linked_duplicate_keeps_its_edits_across_a_switch, test_blenders_undo_of_that_jump,
           test_blenders_undo_of_that_step, test_blenders_undo_of_a_change_of_mesh,
           test_blenders_undo_of_a_change_of_mesh_onto_a_mesh_nothing_records,
           test_the_owner_after_a_reload_with_the_cursor_after_a_change_of_mesh,
           test_the_owner_of_a_shared_mesh_after_a_reload,
           test_a_name_another_object_holds, test_a_deleted_object_back_while_its_name_is_taken,
           test_references_to_linked_objects, test_deleted_objects_come_back_complete,
           test_an_object_added_ahead_of_the_saved_position_comes_whole,
           test_an_object_deleted_before_saving_comes_back_whole,
           test_a_vertex_group_made_by_a_step_goes_with_it_after_opening,
           test_deleted_object_comes_back_as_last_seen,
           test_several_objects_in_edit_mode, test_separate_is_one_operation,
           test_a_deleted_collection_comes_back, test_the_next_operation_while_a_reference_waits,
           test_a_reference_that_waits_after_a_reload):
    H.run(fn)
H.finish()
