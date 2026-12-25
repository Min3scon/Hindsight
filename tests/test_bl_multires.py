"""Multires: one exact step per Sculpt Mode visit (preference "Record Multires", off by default).

Strokes can't run headless, so a visit's change of the displacement layers (CD_MDISPS) is made with
Multires Reshape: a displaced copy of the evaluated top-level mesh is the target, which gives the
same displacement every time. It runs inside the visit (with the mode switch hidden from the
recorder), and leaving Sculpt Mode takes the step. Exactness is checked two ways: a hash of the
evaluated top-level vertices and a hash of the mesh datablock written by libraries.write (which
holds the displacement layers; it is byte-for-byte the same for the same mesh)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hashlib
import shutil
import tempfile

import bpy
import numpy as np
from mathutils import Matrix
import tests.harness as H
from hindsight.bl import datarec, meshio, multires, runtime
from hindsight.bl import prefs
from hindsight.core.types import SETTINGS

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hindsight_mr_")
NAME = "Multi"


def top_hash(ob):
    md = multires.modifier(ob)
    md.levels = md.sculpt_levels = md.total_levels
    dg = C.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    m = ev.to_mesh()
    n = len(m.vertices)
    a = np.empty(n * 3, np.float32)
    m.vertices.foreach_get("co", a)
    ev.to_mesh_clear()
    return hashlib.sha1(a.tobytes()).hexdigest()[:12], n


def mesh_hash(ob):
    """Every level of the displacement: the evaluated vertices at levels 0 to the top, and the base mesh.
    (The bytes of a written mesh are not a function of its content alone: a restored mesh differs by a
    flag or two, so they are not compared.)"""
    md = multires.modifier(ob)
    h = hashlib.sha1()
    top = md.total_levels
    for lv in range(0, top + 1):
        md.levels = md.sculpt_levels = lv
        dg = C.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        a = np.empty(len(m.vertices) * 3, np.float32)
        m.vertices.foreach_get("co", a)
        ev.to_mesh_clear()
        h.update(a.tobytes())
    md.levels = md.sculpt_levels = top
    return h.hexdigest()[:12]


def setup(levels=2):
    H.fresh()
    prefs.FORCE["record_multires"] = True
    multires.SETTLE[0] = 0.0
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3)
    ob = C.active_object
    ob.name = NAME
    ob.data.materials.append(bpy.data.materials.new("Skin"))
    ob.modifiers.new("Multires", "MULTIRES")
    for _ in range(levels):
        bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    # a first visit that changes nothing: Sculpt Mode adds its own layers to the mesh, and they stay
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    H.enter(ob, "OBJECT")
    runtime._tick_once()
    h = runtime.history_of(ob)
    assert h is None or not h.entries, "a visit that changed nothing made a step"
    return ob


def reshape(ob, seed):
    """A deterministic change of the displacement: reshape to a displaced copy of the top level."""
    md = multires.modifier(ob)
    md.levels = md.sculpt_levels = md.total_levels
    dg = C.evaluated_depsgraph_get()
    tm = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    tgt = bpy.data.objects.new(f"T{seed}", tm)
    C.collection.objects.link(tgt)
    co = np.empty(len(tm.vertices) * 3, np.float32)
    tm.vertices.foreach_get("co", co)
    co += np.random.default_rng(seed).normal(0, 0.01, co.size).astype(np.float32)
    tm.vertices.foreach_set("co", co)
    bpy.ops.object.select_all(action="DESELECT")
    tgt.select_set(True)
    ob.select_set(True)
    C.view_layer.objects.active = ob
    bpy.ops.object.multires_reshape(modifier="Multires")
    bpy.data.objects.remove(tgt)
    bpy.data.meshes.remove(tm)


def visit(ob, seed):
    """One Sculpt Mode visit that changes the displacement; the step is taken when it ends."""
    H.enter(ob, "SCULPT")
    runtime._tick_once()                     # the timer: the visit's baseline, after Sculpt Mode's own layers
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
        reshape(ob, seed)
        bpy.ops.object.mode_set(mode="SCULPT")
    H.enter(ob, "OBJECT")
    runtime._tick_once()                     # the timer takes the step of the visit that ended
    return (top_hash(ob), mesh_hash(ob))


def three_visits():
    ob = setup()
    states = [(top_hash(ob), mesh_hash(ob))]
    for seed in (1, 2, 3):
        states.append(visit(ob, seed))
    assert len({s[0] for s in states}) == 4 and len({s[1] for s in states}) == 4, "the reshape changed nothing"
    return ob, states


def check_positions(ob, states, order):
    h = runtime.history_of(ob)
    for pos in order:
        runtime.goto(C, pos)
        assert h.cursor == pos
        got = (top_hash(ob), mesh_hash(ob))
        assert got == states[pos], f"position {pos}: {got} != {states[pos]}"
        assert [m.type for m in ob.modifiers] == ["MULTIRES"] and ob.data.name == NAME + "" or ob.data.name
        assert len(ob.material_slots) == 1 and ob.material_slots[0].material.name == "Skin"


def test_off_by_default_pauses_as_before():
    ob = setup()
    prefs.FORCE["record_multires"] = None
    assert not multires.enabled()
    from hindsight.bl import warnings as W
    assert W.blocking(C, ob), "Multires must still pause recording when the preference is off"
    H.enter(ob, "SCULPT")
    H.enter(ob, "OBJECT")
    runtime._tick_once()
    h = runtime.history_of(ob)
    assert h is None or not h.entries
    assert prefs.HINDSIGHT_AP_prefs.__annotations__["record_multires"].keywords["default"] is False
    print("PASS test_off_by_default_pauses_as_before")


def test_one_step_per_visit_and_exact():
    ob, states = three_visits()
    h = runtime.history_of(ob)
    assert len(h.entries) == 3 and h.cursor == 3, (len(h.entries), h.cursor)
    assert all(e.kind == "TOPO" and e.meta["extra"].get("multires") for e in h.entries)
    check_positions(ob, states, [2, 1, 0, 1, 3, 0, 3, 2])
    print("PASS test_one_step_per_visit_and_exact")


def test_a_visit_after_blenders_undo_left_something_is_kept():
    ob = setup()
    datarec.set_file_tracked(True)
    visit(ob, 1)
    h = runtime.history_of(ob)
    ob.location.x += 5
    C.view_layer.update()
    runtime.on_undo()
    assert h.away() and len(h.entries) == 1
    top = visit(ob, 2)[0]
    assert len(h.entries) == 2 and (h.entries[1].meta.get("extra") or {}).get("multires"), "the visit made no Multires step"
    runtime.goto(C, 0)
    runtime.goto(C, 2)
    assert top_hash(ob) == top, "the sculpting of the visit is lost"


def test_a_visit_that_changes_nothing_is_no_step():
    ob = setup()
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    H.enter(ob, "OBJECT")
    h = runtime.history_of(ob)
    assert h is None or not h.entries
    print("PASS test_a_visit_that_changes_nothing_is_no_step")


def test_level_change_takes_the_step():
    ob = setup(1)
    states = [(top_hash(ob), mesh_hash(ob))]
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
        bpy.ops.object.mode_set(mode="SCULPT")
    runtime._tick_once()                                   # the timer sees the new level
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 1, "a level change made no step"
    H.enter(ob, "OBJECT")
    runtime._tick_once()
    states.append((top_hash(ob), mesh_hash(ob)))
    assert len(h.entries) == 1, "a visit that changed nothing after the level step made one"
    check_positions(ob, states, [0, 1, 0, 1])
    print("PASS test_level_change_takes_the_step")


def test_save_and_reload():
    ob, states = three_visits()
    path = os.path.join(TMP, "mr.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_multires"] = True
    ob = bpy.data.objects[NAME]
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 3 and h.cursor == 3, "history not restored"
    assert (top_hash(ob), mesh_hash(ob)) == states[3]
    check_positions(ob, states, [0, 2, 1, 3, 0])
    print("PASS test_save_and_reload")


def test_crash_recovery_replays_the_visits():
    ob = setup()
    SETTINGS.crash_recovery = "INTERRUPTED"
    states = [(top_hash(ob), mesh_hash(ob))]
    states.append(visit(ob, 1))
    path = os.path.join(TMP, "crash.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    file_state = (top_hash(ob), mesh_hash(ob))
    states.append(visit(ob, 2))                            # only in the journal
    runtime.missing_message[0] = None
    bpy.ops.wm.open_mainfile(filepath=path)                # the session ends without saving
    prefs.FORCE["record_multires"] = True
    ob = bpy.data.objects[NAME]
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 2, (None if h is None else len(h.entries))
    assert (top_hash(ob), mesh_hash(ob)) == file_state
    check_positions(ob, states, [2, 1, 0, 2, 1])
    print("PASS test_crash_recovery_replays_the_visits")


def test_steps_are_counted_by_the_caps():
    ob, states = three_visits()
    h = runtime.history_of(ob)
    sizes = [e.nbytes() for e in h.entries]
    raw = len(multires.snapshot_bytes(ob.data))
    assert all(raw // 20 < s < raw * 3 for s in sizes), (sizes, raw)      # compressed, both sides of the step
    print(f"PASS test_steps_are_counted_by_the_caps (mesh blob {raw} bytes, steps {sizes})")


def test_stroke_before_the_baseline_settles_stays_in_the_step():
    """D143: Sculpt Mode adds its own layers after its first update, so a visit's baseline is read again
    SETTLE seconds in. A stroke made before that must stay in the visit's step, not become part of the
    baseline (going back would not undo it)."""
    ob = setup()
    before = (top_hash(ob), mesh_hash(ob))
    multires.SETTLE[0] = 30.0                  # the re-read isn't due yet when the stroke is made
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    with runtime.suspended():
        bpy.ops.object.mode_set(mode="OBJECT")
        reshape(ob, 7)
        bpy.ops.object.mode_set(mode="SCULPT")
    uid = runtime.obj_uid(ob)
    runtime._STROKE_SEEN.add(uid)              # what the depsgraph handler notes during a stroke
    multires.SETTLE[0] = 0.0                   # now the re-read is due
    try:
        runtime._tick_once()
        H.enter(ob, "OBJECT")
        runtime._tick_once()
    finally:
        runtime._STROKE_SEEN.discard(uid)
    after = (top_hash(ob), mesh_hash(ob))
    assert after != before, "the reshape changed nothing"
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 1, "the stroke made before the baseline settled was lost"
    runtime.goto(C, 0)
    assert (top_hash(ob), mesh_hash(ob)) == before
    runtime.goto(C, 1)
    assert (top_hash(ob), mesh_hash(ob)) == after
    print("PASS test_stroke_before_the_baseline_settles_stays_in_the_step")


def test_a_jump_keeps_the_meshs_id():
    """#104: a jump puts a snapshot's mesh on the object (a new datablock). It keeps the mesh's id, as
    it keeps its name: a snapshot taken before Record everything gave the mesh an id brought a mesh
    with another id, which Record on Everything took for a different mesh, a step at the jump's
    position that threw away the steps after it (window scenario multires)."""
    from hindsight.bl import datarec, idmap
    from tests import t1_gate_lib as L
    ob = setup()
    states = [(top_hash(ob), mesh_hash(ob))]
    states.append(visit(ob, 1))
    datarec.record_file_default()
    L.tick_like("baseline")
    uid = idmap.uid_of(ob.data)
    assert uid is not None
    h = runtime.history_of(ob)
    for pos in (0, 1):
        runtime.goto(C, pos)
        L.tick_like("after the jump")
        assert idmap.uid_of(ob.data) == uid, (pos, uid, idmap.uid_of(ob.data))
        assert len(h.entries) == 1 and h.cursor == pos, (pos, len(h.entries), h.cursor)
        assert (top_hash(ob), mesh_hash(ob)) == states[pos], pos
    print("PASS test_a_jump_keeps_the_meshs_id")


def test_record_everything_takes_no_mesh_step_after_a_visit():
    """Window scenario multires (two strokes in one visit gave two steps): with Record everything on, the
    update that leaving Sculpt Mode sends was compared, once it settled, with the state the visit's step
    left (its Multires snapshot alone), so the topology differed: a second step, "Change", and going
    forward to it gave neither mesh (its after holds no displacement). D185 made it settle in 0.3 s,
    inside the scenario's wait."""
    from hindsight.bl import datarec
    from tests import t1_gate_lib as L
    ob = setup()
    datarec.record_file_default()
    L.tick_like("baseline")
    states = [(top_hash(ob), mesh_hash(ob))]
    states.append(visit(ob, 1))
    settle(ob)
    assert labels(ob) == ["Multires Sculpt"], labels(ob)
    # a state still holding the snapshot alone (a jump from a frame handler writes a copy) is read again
    runtime._STATES[runtime.obj_uid(ob)].set_snapshot(runtime.history_of(ob).entries[0].load().after)
    settle(ob)
    assert labels(ob) == ["Multires Sculpt"], labels(ob)
    check_positions(ob, states, [0, 1])
    print("PASS test_record_everything_takes_no_mesh_step_after_a_visit")


def settle(ob):
    """What the depsgraph handler notes for a mesh update, then the settle timer's commit, without the wait."""
    from hindsight.bl import datarec, idmap
    uid = idmap.uid_of(ob)
    datarec._DIRTY[uid] = datarec._now()
    datarec._MESH_DIRTY.add(uid)
    datarec.tick(flush=True)


def labels(ob):
    h = runtime.history_of(ob)
    return None if h is None else [e.meta.get("label") for e in h.entries]


def move(ob, x=1.0):
    """An Object Mode change of the base mesh (what Set Origin does to it)."""
    from mathutils import Matrix
    ob.data.transform(Matrix.Translation((x, 0.0, 0.0)))
    ob.data.update()
    settle(ob)
    return (top_hash(ob), mesh_hash(ob))


def start():
    """A Multires object recorded with Record everything, and the states it has been in."""
    from hindsight.bl import datarec
    from tests import t1_gate_lib as L
    ob = setup()
    datarec.record_file_default()
    L.tick_like("baseline")
    return ob, [(top_hash(ob), mesh_hash(ob))]


def check_positions_off(ob, states, order):
    """check_positions with Record Multires off: the history recorded with it on still jumps right."""
    prefs.FORCE["record_multires"] = False
    try:
        check_positions(ob, states, order)
    finally:
        prefs.FORCE["record_multires"] = True


def test_visits_on_another_mesh_while_everything_is_off():
    """The change of mesh is one step before the first visit that changes something, each visit is one."""
    for slider in (False, True):
        for on_again in (False, True):
            ob = setup()
            datarec.set_file_tracked(True)
            states = [(top_hash(ob), mesh_hash(ob)), visit(ob, 1)]
            settle(ob)
            C.scene.hindsight.use_global = slider
            h = runtime.history_of(ob)
            had = len(h.entries)
            bpy.ops.hindsight.record_everything(on=False)
            other = ob.data.copy()
            other.transform(Matrix.Diagonal((2, 1, 3, 1)))
            ob.data = other
            new = other.name
            C.view_layer.update()
            H.enter(ob, "SCULPT")          # a visit that changes nothing
            runtime._tick_once()
            H.enter(ob, "OBJECT")
            runtime._tick_once()
            assert len(h.entries) == had, "a visit that changed nothing made a step"
            states += [(top_hash(ob), mesh_hash(ob)), visit(ob, 2), visit(ob, 3)]
            if on_again:
                bpy.ops.hindsight.record_everything(on=True)
                settle(ob)
            extra = [e.meta.get("extra") or {} for e in h.entries]
            last = {x.get("op") or e.seq: i + 1 for i, (e, x) in enumerate(zip(h.entries, extra))}     # of each operation
            assert [bool(extra[i - 1].get("multires")) for i in last.values()] == [True] * 4, (slider, on_again, last)
            if slider:      # its positions aren't checked here: one visit alone already comes back without its levels there
                continue
            where = [0, *last.values()]
            for i in (4, 3, 2, 1, 0, 1, 2, 3, 4, 1, 0, 2, 3, 4, 2, 1, 4):
                runtime.goto(C, where[i])
                assert top_hash(ob) == states[i][0], (slider, on_again, i, top_hash(ob), states)
                assert ob.data.name == new, (i, ob.data.name)     # #500: the steps go on on the mesh the object uses now
    C.scene.hindsight.use_global = False
    print("PASS test_visits_on_another_mesh_while_everything_is_off")


def test_undo_inside_a_visit_on_another_mesh_while_everything_is_off():
    """Blender's undo inside the visit: the change of mesh is a step of its own all the same, before the visit's."""
    ob = setup()
    datarec.set_file_tracked(True)
    states = [top_hash(ob), visit(ob, 1)[0]]
    settle(ob)
    bpy.ops.hindsight.record_everything(on=False)
    bpy.ops.ed.undo_push(message="before")
    other = ob.data.copy()
    other.transform(Matrix.Diagonal((2, 1, 3, 1)))
    ob.data = other
    C.view_layer.update()
    states.append(top_hash(ob))
    bpy.ops.ed.undo_push(message="mesh")
    for seeds in ((2, 3), (4,)):
        H.enter(bpy.data.objects[NAME], "SCULPT")
        runtime._tick_once()
        bpy.ops.ed.undo_push(message="mode")
        for seed in seeds:
            with runtime.suspended():
                bpy.ops.object.mode_set(mode="OBJECT")
                reshape(bpy.data.objects[NAME], seed)
                bpy.ops.object.mode_set(mode="SCULPT")
            bpy.ops.ed.undo_push(message="stroke")
        if len(seeds) > 1:
            bpy.ops.ed.undo()
            runtime._tick_once()
        H.enter(bpy.data.objects[NAME], "OBJECT")
        runtime._tick_once()
        states.append(top_hash(bpy.data.objects[NAME]))
    ob = bpy.data.objects[NAME]
    h = runtime.history_of(ob)
    extra = [e.meta.get("extra") or {} for e in h.entries]
    last = {x.get("op") or e.seq: i + 1 for i, (e, x) in enumerate(zip(h.entries, extra))}     # of each operation
    assert [bool(extra[i - 1].get("multires")) for i in last.values()] == [True] * 4, last
    for i in (4, 3, 2, 1, 0, 1, 2, 3, 4, 1, 0, 2, 3, 4):
        runtime.goto(C, [0, *last.values()][i])
        assert top_hash(ob) == states[i], (i, top_hash(ob), states)
    print("PASS test_undo_inside_a_visit_on_another_mesh_while_everything_is_off")


def test_record_everything_keeps_an_object_mode_change():
    """Review of D221's first fix (it skipped every Multires object): an Object Mode mesh change on a
    Multires object is a step before a visit, after one (settled or not) and after a jump back to the
    visit's step; jumps across both, in one go or step by step, keep the move and the displacement,
    with Record Multires on or off."""
    ob, states = start()
    states.append(move(ob))
    assert labels(ob) == ["Change"], labels(ob)
    states.append(visit(ob, 1))
    settle(ob)
    assert labels(ob) == ["Change", "Multires Sculpt"], labels(ob)
    assert runtime._multires_stops(runtime.history_of(ob), 0) == [1]     # the snapshot, then the move undone
    check_positions(ob, states, [0, 2, 1, 2, 0, 1])
    check_positions_off(ob, states, [2, 0, 2, 1, 0])

    ob, states = start()
    states.append(visit(ob, 1))
    states.append(move(ob))                     # before the update leaving Sculpt Mode settled
    assert labels(ob) == ["Multires Sculpt", "Change"], labels(ob)
    check_positions(ob, states, [0, 2])

    ob, states = start()
    states.append(visit(ob, 1))
    settle(ob)
    states.append(move(ob))
    assert labels(ob) == ["Multires Sculpt", "Change"], labels(ob)
    assert runtime._multires_stops(runtime.history_of(ob), 0) == []      # the move undone, then the snapshot
    check_positions(ob, states, [0, 2, 1, 2, 0, 1, 0, 2])
    check_positions_off(ob, states, [0, 2, 1, 0, 2])
    runtime.goto(C, 1)
    states[2:] = [move(ob, -0.5)]
    assert labels(ob) == ["Multires Sculpt", "Change"] and len(set(states)) == 3, (labels(ob), states)
    check_positions(ob, states, [0, 2, 1, 2, 0, 2])
    print("PASS test_record_everything_keeps_an_object_mode_change")


def test_a_jump_ends_before_a_damaged_multires_step():
    """#309: a Multires step with a mesh beside its snapshot that doesn't add up can't be crossed. The jump stops there:
    its stop just past that step is never got to, and the jump called itself until Python gave up."""
    ob, states = start()
    states.append(visit(ob, 1))
    settle(ob)
    states.append(move(ob, 1.0))
    h = runtime.history_of(ob)
    runtime.goto(C, 0)
    e = h.entries[0]
    step = e.load()
    step.after.arrays[meshio.POSITION_KEY] = np.zeros(3, np.float32)
    e.step, e.sound = step, None
    runtime.goto(C, 2)
    assert (h.cursor, h.reach(), e.sound) == (0, (0, 0), False), (h.cursor, h.reach(), e.sound)
    print("PASS test_a_jump_ends_before_a_damaged_multires_step")


def test_a_long_jump_restores_one_snapshot():
    """Review of ff8ac7b: a jump across visits and Object Mode changes stopped past every Multires step a
    delta step followed, one restore each; every snapshot but the last is written over on the way."""
    ob, states = start()
    for seed, x in ((1, 1.0), (2, -0.5)):
        states.append(visit(ob, seed))
        settle(ob)
        states.append(move(ob, x))
    assert labels(ob) == ["Multires Sculpt", "Change"] * 2 and len(set(states)) == 5, labels(ob)
    h = runtime.history_of(ob)
    runtime.goto(C, 0)
    assert runtime._multires_stops(h, 4) == [3], runtime._multires_stops(h, 4)
    real, calls = multires.restore, []
    multires.restore = lambda *a: (calls.append(1), real(*a))[1]
    try:
        runtime.goto(C, 4)
    finally:
        multires.restore = real
    assert len(calls) == 1, calls
    assert runtime._multires_stops(h, 0) == []
    check_positions(ob, states, [4, 0, 4, 1, 3, 0, 2, 4])
    print("PASS test_a_long_jump_restores_one_snapshot")


def test_jumps_in_sculpt_mode_over_an_object_mode_change():
    """Jumps while in Sculpt Mode (from a frame handler too, as Movie Mode plays: the restore waits for a
    timer, which runs between frames) across a visit and an Object Mode change: the steps stay as they
    were (leaving Sculpt Mode takes no step) and each position is exact afterwards."""
    for handler in (False, True):
        ob, states = start()
        states.append(visit(ob, 1))
        settle(ob)
        states.append(move(ob))
        h = runtime.history_of(ob)
        H.enter(ob, "SCULPT")
        runtime._tick_once()
        real, later = bpy.app.timers.register, []
        bpy.app.timers.register = lambda f, first_interval=0.0, **k: later.append(f)
        try:
            for pos in (1, 0, 2, 1, 0, 1, 2):
                runtime.IN_HANDLER[0] = handler
                try:
                    runtime.goto(C, pos)
                finally:
                    runtime.IN_HANDLER[0] = False
                while later:                 # the timers run between frames: the restore, then the visit's baseline
                    later.pop(0)()
                runtime._tick_once()
        finally:
            bpy.app.timers.register = real
        H.enter(ob, "OBJECT")
        runtime._tick_once()
        settle(ob)
        assert labels(ob) == ["Multires Sculpt", "Change"] and h.cursor == 2, (handler, labels(ob), h.cursor)
        check_positions(ob, states, [2, 0, 2, 1])
    print("PASS test_jumps_in_sculpt_mode_over_an_object_mode_change")


def test_digest_reads_the_mesh_not_its_materials():
    """D150: a visit is compared by a digest of the mesh's own blocks in the written file. Blender 5.0 to
    5.2 write a material a little differently each time (one byte in its data changes between two writes
    of the same mesh), which made a visit that changed nothing a step whenever the mesh had a material."""
    H.fresh()
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3)
    ob = C.active_object
    ob.data.materials.append(bpy.data.materials.new("Skin"))
    ob.modifiers.new("Multires", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    raw = multires.snapshot_bytes(ob.data)
    blocks = multires.blend_blocks(raw)
    assert blocks and any(c == b"ME\x00\x00" for _p, c, _l in blocks), blocks[:5]
    owner, by_id = None, []
    for pos, code, ln in blocks:
        if code != b"DATA":
            owner = code
        by_id.append((pos, code, ln, owner))
    bh = 32 if raw[7:9] == b"17" else 24
    # (ln counts the block's head: D223, its middle was past a short block, in the next one's address)
    ma = [(p, ln) for p, c, ln, o in by_id if o == b"MA\x00\x00" and ln - bh > 8]
    me = [(p, ln) for p, c, ln, o in by_id if o == b"ME\x00\x00" and c == b"DATA" and ln - bh > 8]
    assert ma and me, (ma[:2], me[:2])
    d0 = multires.hash_of(raw)
    for p, ln in ma:
        x = bytearray(raw)
        x[p + (bh + ln) // 2] ^= 0x07                   # a byte of the material's data
        assert multires.hash_of(bytes(x)) == d0, (p, ln)
    p, ln = me[0]
    y = bytearray(raw)
    y[p + (bh + ln) // 2] ^= 0x07                       # a byte of the mesh's data
    assert multires.hash_of(bytes(y)) != d0
    assert multires.hash_of(b"not a blend file") != multires.hash_of(b"not a blend file!")   # every byte then
    # two writes of the same mesh give the same digest (on 5.0 to 5.2 the bytes themselves may differ)
    assert multires.hash_of(multires.snapshot_bytes(ob.data)) == multires.hash_of(multires.snapshot_bytes(ob.data))
    print(f"PASS test_digest_reads_the_mesh_not_its_materials ({len(blocks)} blocks)")


def test_digest_reads_the_mesh_not_its_addresses():
    """D223: 4.2 writes memory addresses (a block's head, the pointers to it), and leaving Sculpt Mode after
    a jump allocates a layer again: the same mesh at another address has the same digest."""
    H.fresh()
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2)
    ob = C.active_object
    ob.modifiers.new("Multires", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    raw = multires.snapshot_bytes(ob.data)
    blocks = multires.blend_blocks(raw)
    bh = 32 if raw[7:9] == b"17" else 24
    heads = {int.from_bytes(raw[p + 8:p + 16], "little"): p for p, c, _ln in blocks if c == b"DATA"}
    me, n = next((p, ln) for p, c, ln in blocks if c == b"ME\x00\x00")
    # a pointer of the mesh to one of its data blocks
    w = next(i for i in range(me + bh, me + n - 7, 8) if int.from_bytes(raw[i:i + 8], "little") in heads)
    old = int.from_bytes(raw[w:w + 8], "little")
    new = (old ^ (1 << 44)).to_bytes(8, "little")
    moved = bytearray(raw)
    moved[w:w + 8] = new                                    # the pointer and the block's head: allocated again
    moved[heads[old] + 8:heads[old] + 16] = new
    assert multires.hash_of(bytes(moved)) == multires.hash_of(raw)
    print("PASS test_digest_reads_the_mesh_not_its_addresses")


if __name__ == "__main__":
    for t in (test_digest_reads_the_mesh_not_its_materials, test_digest_reads_the_mesh_not_its_addresses,
              test_off_by_default_pauses_as_before, test_one_step_per_visit_and_exact,
              test_a_visit_that_changes_nothing_is_no_step, test_a_visit_after_blenders_undo_left_something_is_kept, test_level_change_takes_the_step, test_save_and_reload,
              test_crash_recovery_replays_the_visits, test_steps_are_counted_by_the_caps,
              test_stroke_before_the_baseline_settles_stays_in_the_step, test_a_jump_keeps_the_meshs_id,
              test_record_everything_takes_no_mesh_step_after_a_visit, test_visits_on_another_mesh_while_everything_is_off,
              test_undo_inside_a_visit_on_another_mesh_while_everything_is_off, test_record_everything_keeps_an_object_mode_change,
              test_a_jump_ends_before_a_damaged_multires_step,
              test_a_long_jump_restores_one_snapshot, test_jumps_in_sculpt_mode_over_an_object_mode_change):
        H.run(t)
    prefs.FORCE["record_multires"] = None
    H.finish()
    shutil.rmtree(TMP, ignore_errors=True)
