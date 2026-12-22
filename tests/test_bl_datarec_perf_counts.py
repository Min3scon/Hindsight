"""The data recorder's cost, as work counted rather than time (headless, so it holds on any machine).

  - Record set to Sculpting only: the timer reads nothing when an operator finishes or updates
    settle (no capture, no evaluation, no walk over the objects, no id lookups);
  - a depsgraph update with the scene recorded doesn't search for every recorded object's id;
  - one commit reads bpy.data.objects for its id lookups at most once;
  - prime() (after loading a file) reads each recorded mesh once;
  - an operator that only changes the selection (a click, box select, Select All) reads the selected,
    active and updated objects, not every recorded one, and in Edit Mode doesn't read the mesh (R048);
    the next operator that may change anything reads everything as before;
  - in Edit Mode a move, rotate or scale (TRANSFORM_OT_*) compares the element counts but doesn't read
    the edges and corners again: those operators change topology only by Auto Merge, which changes the
    counts (R050); any other operator reads them as before;
  - a drag of the global slider doesn't read every recorded value at each event; a final jump reads them
    before and after, in an id frame (R057);
  - recorded steps share their object id, mode and label strings (R058: Blender gives a new string
    each time they are read, about 150 bytes held per step);
  - a commit reads the Object rows that are numbers or flags (transforms, the parent inverse, hide flags)
    of every object at once, and what it reads that way is exactly what one object at a time reads (#18);
  - recording a duplicate costs per object in the scene and per duplicated object, never the one times the
    other (#364);
  - opening a file hashes each recorded mesh once to tell whether it changed without Hindsight (R045:
    it was hashed twice when unchanged, the usual case).

Timings for the same paths are in PERF_LOG.md ("Data recorder cost"); tests/test_bl_t1_perf.py holds
the time budgets.

Run: blender -b --factory-startup --python tests/test_bl_datarec_perf_counts.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
from hindsight.bl import prefs

C = bpy.context


@contextlib.contextmanager
def counting(*targets):
    """Count calls to module functions: targets are (module, name)."""
    counts = {}
    saved = []
    for mod, name in targets:
        orig = getattr(mod, name)
        saved.append((mod, name, orig))
        counts[name] = 0

        def wrap(*a, _orig=orig, _name=name, **k):
            counts[_name] += 1
            return _orig(*a, **k)
        setattr(mod, name, wrap)
    try:
        yield counts
    finally:
        for mod, name, orig in saved:
            setattr(mod, name, orig)


def scene(n, tracked: bool):
    H.fresh()
    for i in range(n):
        bpy.ops.mesh.primitive_cube_add(size=0.2, location=(i * 0.3, 0, 0))
        C.active_object.name = f"N{i}"
    prefs.FORCE["record_scope"] = "EVERYTHING"
    if tracked:
        for o in list(C.scene.objects):
            datarec.set_tracked(o, True)
        datarec.set_tracked(C.scene, True)
    datarec.finish_operation("baseline")


def test_sculpting_only_timer_reads_nothing():
    scene(60, tracked=True)
    prefs.FORCE["record_scope"] = "SCULPT"
    ob = C.scene.objects[0]
    with counting((datarec, "capture"), (datarec, "finish_operation"), (datarec, "refresh_mesh_users"),
                  (datarec, "commit"), (idmap, "find"), (datarec, "check_exclusion")) as n:
        real = datarec._ops_marker
        try:
            for k in range(5):
                ob.location.x += 0.1
                C.view_layer.update()
                datarec._OPS["marker"] = (0, 0)
                datarec._ops_marker = lambda k=k: (1, 1000 + k)     # an operator finished (the list gained one)
                datarec.tick()
                datarec._ops_marker = real
                datarec._DIRTY["x"] = 0.0                     # updates that settled
                datarec.tick()
        finally:
            datarec._ops_marker = real
    assert all(v == 0 for v in n.values()), n
    assert not datarec._DIRTY


def test_depsgraph_update_does_not_search_every_id():
    scene(120, tracked=True)
    ob = C.scene.objects[5]
    with counting((idmap, "find")) as n:
        for _ in range(3):
            ob.location.z += 0.1
            C.view_layer.update()                        # runtime.on_depsgraph -> datarec.on_update
    assert n["find"] <= 3, n                             # was one search per recorded id and update
    assert idmap.uid_of(ob) in datarec._DIRTY


def test_one_objects_read_per_commit():
    scene(80, tracked=True)
    built, calls = [], []
    orig = idmap._objects_index

    def spy():
        calls.append(1)
        if idmap._IDX[0] is None:
            built.append(1)
        return orig()
    idmap._objects_index = spy
    try:
        datarec.finish_operation("Select")
    finally:
        idmap._objects_index = orig
    assert len(calls) >= 80, len(calls)    # every recorded object was looked up through the index
    assert len(built) <= 3, built          # check_exclusion, refresh_mesh_users, commit: one each at most


def test_prime_reads_each_mesh_once():
    scene(30, tracked=True)
    for st in runtime._STATES.values():
        st.values = {}
    datarec.forget()
    idmap.forget()
    with counting((runtime, "read_mesh_snapshot")) as n:
        datarec.prime()
    meshes = sum(1 for o in C.scene.objects if o.type == "MESH")
    assert n["read_mesh_snapshot"] == meshes, (n, meshes)


def test_open_hashes_each_mesh_once():
    import tempfile
    H.fresh()
    obs = []
    for i in range(3):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, location=(i * 3, 0, 0))
        ob = C.active_object
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 1)
        assert runtime.commit(ob) is not None
        H.enter(ob, "OBJECT")
        obs.append(ob.name)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_fp_"), "fp.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    with counting((runtime, "mesh_fingerprint")) as n:
        bpy.ops.wm.open_mainfile(filepath=path)
    assert all(runtime.history_of(bpy.data.objects[nm]) is not None for nm in obs)
    assert not [x for x in runtime.load_notes if x[0] == "ERROR"], runtime.load_notes
    assert n["mesh_fingerprint"] == 3, n


def _end_operator(idname, k):
    """The timer sees one operator end: the list gained `idname` (fake pointers, as headless Blender
    registers no operators run from Python)."""
    real_marker, real_info = datarec._ops_marker, datarec._last_ops_info
    datarec._OPS["marker"] = (k, 1000 + k)
    datarec._ops_marker = lambda: (k + 1, 1001 + k)
    datarec._last_ops_info = lambda: (idname, 1000 + k, k + 1)
    try:
        datarec.tick()
    finally:
        datarec._ops_marker, datarec._last_ops_info = real_marker, real_info


def test_selection_only_operator_reads_the_selection():
    scene(80, tracked=True)
    obs = list(C.scene.objects)
    for o in obs:
        o.select_set(False)
    obs[7].select_set(True)
    C.view_layer.objects.active = obs[7]
    datarec._DIRTY.clear()
    total = lambda: sum(len(h.entries) for h in runtime.reg().histories.values())
    with counting((datarec, "capture")) as n:
        _end_operator("VIEW3D_OT_select", 3)
    assert n["capture"] <= 3, n                          # the selected and active object (was all 81)
    # the next operator that may change anything compares every recorded object, and a change made
    # before it on an object that isn't selected is recorded then
    before = total()
    obs[40].location.x += 0.5
    with counting((datarec, "capture")) as n:
        _end_operator("TRANSFORM_OT_translate", 4)
    assert n["capture"] >= 80, n
    assert total() == before + 1, (before, total())
    # two operators ended between two ticks, the last a selection: everything is read
    with counting((datarec, "capture")) as n:
        real_marker, real_info = datarec._ops_marker, datarec._last_ops_info
        datarec._OPS["marker"] = (5, 1005)
        datarec._ops_marker = lambda: (7, 1007)
        datarec._last_ops_info = lambda: ("VIEW3D_OT_select", 1006, 7)
        try:
            datarec.tick()
        finally:
            datarec._ops_marker, datarec._last_ops_info = real_marker, real_info
    assert n["capture"] >= 80, n


def test_selection_only_operator_in_edit_mode_reads_no_mesh():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = H.make_mesh(20_000, name="E")
    datarec.set_tracked(ob, True)
    datarec.finish_operation("baseline")
    H.enter(ob, "EDIT")
    datarec.finish_operation("edit")
    assert runtime.edit_steps_on(ob)
    with counting((runtime, "commit_edit")) as n:
        _end_operator("MESH_OT_select_all", 1)
        _end_operator("VIEW3D_OT_select", 2)
    assert n["commit_edit"] == 0, n
    with counting((runtime, "commit_edit")) as n:
        _end_operator("MESH_OT_delete", 3)                 # any other operator: the mesh is read
    assert n["commit_edit"] == 1, n


def test_transform_in_edit_mode_reads_no_topology():
    import bmesh
    from hindsight.bl import meshio
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = H.make_mesh(20_000, name="T")
    datarec.set_tracked(ob, True)
    datarec.finish_operation("baseline")
    H.enter(ob, "EDIT")
    datarec.finish_operation("edit")
    total = lambda: sum(len(h.entries) for h in runtime.reg().histories.values())
    bm = bmesh.from_edit_mesh(ob.data)
    for v in bm.verts:
        v.select = v.index % 7 == 0
    bmesh.update_edit_mesh(ob.data)
    n0 = total()
    bpy.ops.transform.translate(value=(0, 0, 0.05))
    with counting((meshio, "_corner_ints"), (meshio, "_edge_verts")) as n:
        _end_operator("TRANSFORM_OT_translate", 1)
    assert n["_corner_ints"] == 0 and n["_edge_verts"] == 0, n
    assert total() == n0 + 1, (n0, total())                        # the move is a step
    # Rotate Edge keeps the counts and changes the topology: any other operator still reads it
    bm = bmesh.from_edit_mesh(ob.data)
    for e in bm.edges:
        e.select = False
    bm.edges.ensure_lookup_table()
    inner = next(e for e in bm.edges if len(e.link_faces) == 2)
    inner.select = True
    bmesh.update_edit_mesh(ob.data)
    bpy.ops.mesh.edge_rotate(use_ccw=False)
    with counting((meshio, "_corner_ints")) as n:
        _end_operator("MESH_OT_edge_rotate", 2)
    assert n["_corner_ints"] >= 1, n
    h = runtime.history_of(ob)
    assert h.entries[-1].kind == "TOPO", h.entries[-1].kind
    # a move with Auto Merge that merges vertices changes the counts: recorded as a topology change
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    a, b = bm.verts[0], bm.verts[1]
    for v in bm.verts:
        v.select = False
    a.select = True
    bmesh.update_edit_mesh(ob.data)
    before = len(ob.data.vertices)
    C.scene.tool_settings.use_mesh_automerge = True
    try:
        off = (b.co - a.co)
        bpy.ops.transform.translate(value=tuple(off))
    finally:
        C.scene.tool_settings.use_mesh_automerge = False
    _end_operator("TRANSFORM_OT_translate", 3)
    ob.update_from_editmode()
    assert len(ob.data.vertices) == before - 1, (before, len(ob.data.vertices))      # merged
    assert h.entries[-1].kind == "TOPO", h.entries[-1].kind


def test_global_drag_reads_no_recorded_values():
    scene(40, tracked=True)
    obs = [o for o in C.scene.objects if o.type == "MESH"]
    for k, o in enumerate(obs[:6]):
        o.location.x += 0.1 * (k + 1)
        C.view_layer.update()
        datarec.finish_operation("Move")
    C.scene.hindsight.use_global = True
    vis = runtime._visible_uids()
    n = len(runtime._groups(vis))
    assert n >= 6, n
    with counting((datarec, "recorded_values")) as c:
        for g in (n - 2, 1, n - 1):
            runtime.global_goto(C, g, final=False)
    assert c["recorded_values"] == 0, c
    with counting((datarec, "recorded_values"), (idmap, "_objects_index")) as c:
        runtime.global_goto(C, n, final=True)
    assert c["recorded_values"] <= 2, c


def test_steps_share_their_strings():
    H.fresh()
    ob = H.make_mesh(2000, name="S")
    H.enter(ob, "SCULPT")
    for k in range(4):
        H.fake_stroke(ob, k + 1)
        assert runtime.commit(ob) is not None
    es = runtime.history_of(ob).entries
    assert len(es) == 4
    for key in ("target", "mode", "label"):
        vals = [e.meta[key] for e in es]
        assert all(v is vals[0] for v in vals), (key, [id(v) for v in vals])


def test_commit_reads_object_rows_in_one_batch():
    scene(80, tracked=True)
    from hindsight.bl.adapters import core
    got = []
    orig = core._read_batch
    core._read_batch = lambda: got.append(orig()) or got[-1]
    try:
        datarec.finish_operation("Select")
    finally:
        core._read_batch = orig
    assert len(got) == 1, got
    index, cols = got[0]                # not False: every batched row could be read at once
    assert len(index) == 80 and {"location", "matrix_parent_inverse", "hide_select"} <= set(cols), cols


def test_batched_rows_are_the_rows_read_one_at_a_time():
    import mathutils
    from hindsight.bl import adapters
    scene(40, tracked=False)
    obs = [o for o in C.scene.objects]
    ob = {o.name: o for o in obs}
    a = ob["N1"]
    a.parent = ob["N0"]
    a.parent_type = "VERTEX_3"
    a.parent_vertices = (0, 1, 2)
    ob["N2"].matrix_parent_inverse = mathutils.Matrix(((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (0, 0, 0, 1)))
    ob["N3"].keyframe_insert("location", index=1)
    ob["N4"].hide_select = True
    ob["N4"].hide_render = True
    ob["N5"].rotation_mode = "AXIS_ANGLE"
    ob["N5"].rotation_axis_angle = (0.3, 0.1, 1.0, 0.7)
    ob["N6"].scale = (0.1, 1 / 3, 1e-7)
    ob["N7"].delta_rotation_quaternion = (0.9, 0.1, 0.2, 0.3)
    for o in obs:
        datarec.set_tracked(o, True)
    datarec.set_tracked(C.scene, True)
    datarec.finish_operation("baseline")
    datarec.finish_operation("Select")
    rna = adapters.ADAPTERS["rna"]
    for o in obs:
        st = datarec._state(idmap.uid_of(o)).values
        one = rna.capture(o)            # outside a commit: one object at a time
        held = {p: st[("rna", p)] for p in one}
        assert datarec._STRICT_SAME(held, one), (o.name, held, one)
    ob["N20"].location.x += 0.25
    ob["N21"].hide_select = True        # tells the depsgraph nothing
    C.view_layer.update()
    steps = datarec.finish_operation("Move")
    assert len(steps) == 2, steps
    for name, path in (("N20", "location"), ("N21", "hide_select")):
        st = datarec._state(idmap.uid_of(ob[name])).values
        assert datarec._STRICT_SAME(st[("rna", path)], rna.capture(ob[name])[path]), name


def test_duplicate_costs_what_was_duplicated():
    """#364: a duplicate costs so much per object in the scene plus so much per duplicated object, never the
    one times the other (500 of 5,000 took 339 s). Counted in calls, Python's and Blender's."""
    def cost(n, k):
        scene(n, tracked=True)
        obs = list(C.scene.objects)
        for i, o in enumerate(obs):
            o.select_set(i < k)
        C.view_layer.objects.active = obs[0]
        datarec.finish_operation("select")
        bpy.ops.object.duplicate()
        calls = [0]

        def count(_frame, event, _arg):
            calls[0] += event in ("call", "c_call")
        with counting((datarec, "_refresh_mesh_users")) as c:
            sys.setprofile(count)
            try:
                steps = datarec.finish_operation("Duplicate Objects")
            finally:
                sys.setprofile(None)
        assert len(datarec.tracked_uids()) == len(obs) + k + 1, len(datarec.tracked_uids())
        assert any(len(p) == 2 for s in steps for r in s.records for p in r.changes.values()), steps
        return c["_refresh_mesh_users"], calls[0]
    (few, a), (many, b) = cost(40, 4), cost(40, 24)
    c, d = cost(160, 4)[1], cost(160, 24)[1]
    assert many == few, f"mesh owners worked out {few} times for 4 duplicates, {many} for 24"
    both = (d - c) - (b - a)        # what 20 more duplicates cost more among 120 more objects
    assert both < 20 * 120 / 4, f"{both} calls for 20 duplicates times 120 objects ({a}, {b}, {c}, {d})"


def test_a_frame_finds_what_replaced_a_datablock():
    """#364: the ids are read once per frame; a mesh rebuilt with its id inside the frame is found."""
    H.fresh()
    old = bpy.data.meshes.new("Old")
    u = idmap.uid_of(old, create=True)
    with idmap.frame():
        for _i in range(20):
            assert idmap.find(u) == old
        assert list(idmap._all_with(u)) == [old]
        bpy.data.meshes.remove(old)
        new = bpy.data.meshes.new("New")
        new[idmap.UID_PROP] = u
        idmap.note(new, u)
        assert idmap.find(u) == new, idmap.find(u)
        assert list(idmap._all_with(u)) == [new]


for fn in (test_sculpting_only_timer_reads_nothing, test_depsgraph_update_does_not_search_every_id,
           test_one_objects_read_per_commit, test_prime_reads_each_mesh_once,
           test_open_hashes_each_mesh_once, test_selection_only_operator_reads_the_selection,
           test_selection_only_operator_in_edit_mode_reads_no_mesh, test_transform_in_edit_mode_reads_no_topology,
           test_global_drag_reads_no_recorded_values, test_steps_share_their_strings,
           test_commit_reads_object_rows_in_one_batch, test_batched_rows_are_the_rows_read_one_at_a_time,
           test_duplicate_costs_what_was_duplicated, test_a_frame_finds_what_replaced_a_datablock):
    H.run(fn)
H.finish()
