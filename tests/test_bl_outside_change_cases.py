"""#309, the independent check of #344: a mesh changed in a session without Hindsight, and what the step or the wall
made for it does to other objects, linked duplicates, weights and shape keys, material slots, Join and the file size."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import datarec, persistence, prefs, runtime
from hindsight.core.types import SETTINGS
from tests.test_bl_no_silent_loss_outside import change_outside, reopen, saved, told, topo_step, walls
from tests.test_bl_outside_backup import NAME, setup

C = bpy.context


def stroke(ob, seed, states=None):
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed, n=60)
    assert runtime.commit(ob) is not None
    H.enter(ob, "OBJECT")
    if states is not None:
        states.append(H.snapshot(ob))


def walk(ob, h, states):
    lo, hi = h.reach()
    for i in [*range(hi, lo - 1, -1), *range(lo, hi + 1)]:
        runtime.goto(C, i)
        assert h.cursor == i, (h.cursor, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def without_hindsight(path, change, backup=False):
    """change(ob) and a save in a session without Hindsight; backup: keep the copy Blender makes of the file."""
    H.fresh(register=False)
    C.preferences.filepaths.save_version = int(backup)
    bpy.ops.wm.open_mainfile(filepath=path)
    change(bpy.data.objects[NAME])
    bpy.ops.wm.save_mainfile()
    if not backup and os.path.isfile(path + "1"):      # from an earlier save of the test
        os.remove(path + "1")
    assert os.path.isfile(path + "1") == backup
    setup()


def test_step_back_in_the_global_timeline_moves_the_other_object():
    path, _states = saved("global")
    reopen(path)
    other = H.make_mesh(300, name="Other")
    runtime.ensure_state(other, refresh=True)
    datarec.flush_pending()              # as the timer does: adding the object is a step before its strokes
    mine = [H.snapshot(other)]
    stroke(other, 5, mine)
    stroke(other, 6, mine)
    bpy.ops.wm.save_mainfile()
    change_outside(path, 90)
    ob, h = reopen(path)
    now = H.snapshot(ob)
    assert walls(h) == [3], walls(h)
    other = bpy.data.objects["Other"]
    ho = runtime.history_of(other)
    C.scene.hindsight.use_global = True
    try:
        for want in (1, 0):
            bpy.ops.hindsight.step_back()
            assert ho.cursor == want, (ho.cursor, want)
            H.assert_same(H.snapshot(other), mine[want], f"Other at {want}")
            H.assert_same(H.snapshot(ob), now, "the walled object")
        for there in (False, False, True):       # back past the step that added it, once more at the start, forward
            (bpy.ops.hindsight.step_forward if there else bpy.ops.hindsight.step_back)()
            assert ("Other" in bpy.data.objects) == there and ho.cursor == 0, (there, ho.cursor)
            H.assert_same(H.snapshot(bpy.data.objects[NAME]), now, "the walled object")
        for want in (1, 2):
            bpy.ops.hindsight.step_forward()
            assert ho.cursor == want, (ho.cursor, want)
        stroke(ob, 7)                    # a step after the wall is on the timeline, the wall still isn't
        bpy.ops.hindsight.step_back()
        assert (h.cursor, ho.cursor) == (4, 2), (h.cursor, ho.cursor)
        bpy.ops.hindsight.step_back()
        assert (h.cursor, ho.cursor) == (4, 1), (h.cursor, ho.cursor)
    finally:
        C.scene.hindsight.use_global = False


def linked(backup, moves):
    path, states = saved("linked", topo=True)
    ob, h = reopen(path)
    # both orders: the ids are random, and they decide which of the two is looked at first
    for k in range(4):
        dup = bpy.data.objects.new(f"Dup{k}", ob.data)
        C.collection.objects.link(dup)
        if moves:                        # a history of its own, with values only
            datarec.set_tracked(dup, True)
            dup.location.x += 1 + k
            datarec.catch_up(dup, "Move")
        else:
            stroke(dup, 20 + k, states)
            assert runtime.history_of(dup) is h
    bpy.ops.wm.save_mainfile()
    n = len(h.entries)
    without_hindsight(path, lambda o: H.fake_stroke(o, 91, n=60), backup)
    ob, h = reopen(path)
    states.append(H.snapshot(ob))
    assert walls(h) == [] and len(h.entries) == n + 1, (walls(h), n, len(h.entries))
    assert len(told()) == 1 and "goes on" in told()[0], told()
    if moves:
        for k in range(4):
            hd = runtime.history_of(bpy.data.objects[f"Dup{k}"])
            assert hd is not h and hd.reach() == (0, 1), (hd is h, hd.reach(), walls(hd))
    walk(ob, h, states)


def test_linked_duplicates_get_one_step_and_one_note():
    linked(False, False)


def test_a_linked_duplicates_later_stroke_and_the_topology_step_before_it():
    """#572: the duplicate's stroke is a later step of the one history both share, and in the file opened again the
    duplicate is the mesh's owner. The jump back past the topology step was refused for "the owner's own mesh steps", which were the
    steps being jumped. Every position has its own mesh, the last one the duplicate's stroke, global history off and on."""
    for use_global in (False, True):
        path, states = saved("own", topo=True)
        ob, h = reopen(path)
        dup = bpy.data.objects.new("Dup", ob.data)
        C.collection.objects.link(dup)
        stroke(dup, 20, states)
        assert runtime.history_of(dup) is h
        datarec.flush_pending()              # as the timer does
        bpy.ops.wm.save_mainfile()
        ob, h = reopen(path)
        dup, n = bpy.data.objects["Dup"], len(h.entries)
        runtime.ensure_state(dup, refresh=True)     # after opening the ids decide who the owner is: here the duplicate
        datarec._MESH_OWNER[ob.data.as_pointer()] = runtime.obj_uid(dup)
        C.view_layer.objects.active = ob
        C.scene.hindsight.use_global = use_global
        try:
            lo, hi = h.reach()
            for op, end in ((bpy.ops.hindsight.step_back, lo), (bpy.ops.hindsight.step_forward, hi)):
                for _ in range(20):
                    if h.cursor == end:
                        break
                    op()
                    H.assert_same(H.snapshot(bpy.data.objects[NAME]), states[h.cursor], f"{use_global}, at {h.cursor}")
                assert h.cursor == end, (use_global, h.cursor, end)
        finally:
            C.scene.hindsight.use_global = False
        assert len(h.entries) == n, "a jump recorded a step"


def test_linked_duplicates_with_a_backup_copy():
    linked(True, False)


def test_linked_duplicates_with_moves_of_their_own():
    linked(False, True)


def weights(ob):
    return [round(sum(g.weight for g in v.groups), 5) for v in ob.data.vertices]


def shape(ob):
    return [round(c, 5) for p in ob.data.shape_keys.key_blocks["K"].data for c in p.co]


def big(backup):
    setup()
    ob = H.make_mesh(600, name=NAME)
    g = ob.vertex_groups.new(name="G")
    g.add(list(range(100)), 0.5, "REPLACE")
    ob.shape_key_add(name="Basis")
    ob.shape_key_add(name="K").data[3].co.z += 2
    was, runtime.EXTRAS_TOPO_MAX = runtime.EXTRAS_TOPO_MAX, 100      # as if the mesh had more than 300,000 vertices
    try:
        runtime.ensure_state(ob, refresh=True)
        stroke(ob, 1)
        topo_step(ob)
        g.add(list(range(100, 200)), 0.25, "REPLACE")
        ob.data.shape_keys.key_blocks["K"].data[5].co.z += 3
        stroke(ob, 2)
        path = os.path.join(tempfile.mkdtemp(prefix="hs_case_"), f"big{int(backup)}.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup)
        ob, h = reopen(path)
        w, k, end = weights(ob), shape(ob), h.cursor
        assert any(w) and h.reach()[1] == end
        assert (walls(h) == []) == backup, walls(h)
        runtime.goto(C, end - 1)
        assert weights(ob) == w and shape(ob) == k, "lost one step back"
        runtime.goto(C, end)
        assert weights(ob) == w and shape(ob) == k, "lost after back and forward"
    finally:
        runtime.EXTRAS_TOPO_MAX = was


def test_weights_and_shape_keys_of_a_big_mesh_stay():
    big(False)


def test_weights_and_shape_keys_of_a_big_mesh_stay_with_a_backup_copy():
    big(True)


def faces(ob):
    return [p.material_index for p in ob.data.polygons]


def test_material_index_changed_outside():
    setup()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    try:
        ob = H.make_mesh(600, name=NAME)
        datarec.set_tracked(ob, True)
        H.enter(ob, "OBJECT")
        runtime.ensure_state(ob, refresh=True)
        stroke(ob, 1)
        path = os.path.join(tempfile.mkdtemp(prefix="hs_case_"), "mat.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)

        def change(o):
            for name in ("A", "B"):
                o.data.materials.append(bpy.data.materials.new(name))
            for p in o.data.polygons[:50]:
                p.material_index = 1
            o.data.update()
        without_hindsight(path, change)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        ob, h = reopen(path)
        want, end = faces(ob), h.cursor
        assert sum(want) == 50
        for i in (end - 1, end, h.reach()[0], end):
            runtime.goto(C, i)
            assert h.cursor == i, (h.cursor, i)
        assert faces(ob) == want, sum(faces(ob))
        bpy.ops.wm.save_mainfile()
        ob, h = reopen(path)
        assert faces(ob) == want, sum(faces(ob))
    finally:
        prefs.FORCE.pop("record_scope", None)


def join(active):
    path, _states = saved("join")
    reopen(path)
    z = H.make_mesh(300, name="Z")
    runtime.ensure_state(z, refresh=True)
    zs = [H.snapshot(z)]
    stroke(z, 1, zs)
    stroke(z, 2, zs)
    bpy.ops.wm.save_mainfile()
    change_outside(path, 93)
    ob, h = reopen(path)
    z = bpy.data.objects["Z"]
    now = H.snapshot(ob)
    H.enter(ob, "OBJECT")
    for o in (ob, z):
        o.select_set(True)
    C.view_layer.objects.active = z if active == "Z" else ob
    assert bpy.ops.hindsight.join("EXEC_DEFAULT") == {"FINISHED"}
    joined = C.view_layer.objects.active
    h, both = runtime.history_of(joined), H.snapshot(joined)
    end = len(h.entries)
    assert h.reach() == (end - 3, end), (h.reach(), end, [e.meta.get("label") for e in h.entries])
    for back, want in ((1, zs[2]), (2, zs[1]), (3, zs[0])):
        runtime.goto(C, end - back)
        H.assert_same(H.snapshot(bpy.data.objects["Z"]), want, f"Z, {back} back")
        H.assert_same(H.snapshot(bpy.data.objects[NAME]), now, f"the walled object, {back} back")
    runtime.goto(C, end)
    H.assert_same(H.snapshot(C.view_layer.objects.active), both, "joined again")


def test_join_after_a_wall_keeps_the_other_objects_steps():
    join(NAME)


def test_join_into_the_object_without_the_wall():
    join("Z")


def test_saved_with_the_cursor_back_and_a_backup_copy():
    """Strokes only: no step holds the whole mesh. The copy Blender keeps has it as it was saved, at any position."""
    for at in (0, 2):
        path, states = saved(f"back{at}")
        runtime.goto(C, at)
        bpy.ops.wm.save_as_mainfile(filepath=path[:-6] + "_b.blend")
        without_hindsight(path[:-6] + "_b.blend", lambda o: H.fake_stroke(o, 98, n=80), backup=True)
        ob, h = reopen(path[:-6] + "_b.blend")
        assert walls(h) == [] and len(h.entries) == h.cursor == 4, (at, walls(h), len(h.entries), h.cursor)
        assert len(told()) == 1 and "goes on" in told()[0], told()
        walk(ob, h, [*states, H.snapshot(ob)])


def test_steps_recovered_after_a_crash_and_a_backup_copy():
    """The steps since the last save are only in the journal; the copy holds the mesh of that save, before them."""
    path, states = saved("crashed")
    ob = bpy.data.objects[NAME]
    stroke(ob, 7, states)
    stroke(ob, 8, states)
    persistence.drain_journal_writer()
    journal = persistence.journal_path(path)
    shutil.copy(journal, journal + ".keep")
    without_hindsight(path, lambda o: H.fake_stroke(o, 98, n=80), backup=True)
    shutil.move(journal + ".keep", journal)
    SETTINGS.crash_recovery = "INTERRUPTED"
    ob, h = reopen(path)
    assert walls(h) == [] and len(h.entries) == h.cursor == 6, (walls(h), len(h.entries), h.cursor)
    walk(ob, h, [*states, H.snapshot(ob)])


def test_the_file_does_not_grow_by_a_mesh_at_every_change():
    setup()
    ob = H.make_mesh(20000, name=NAME)
    runtime.ensure_state(ob, refresh=True)
    states = [H.snapshot(ob)]
    stroke(ob, 1, states)
    topo_step(ob)
    states.append(H.snapshot(ob))
    path = os.path.join(tempfile.mkdtemp(prefix="hs_case_"), "grow.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    sizes = [os.path.getsize(path)]
    for r in range(5):
        change_outside(path, 100 + r)
        ob, h = reopen(path)
        assert walls(h) == [], walls(h)
        states.append(H.snapshot(ob))
        bpy.ops.wm.save_mainfile()
        sizes.append(os.path.getsize(path))
    print("sizes after each outside change:", sizes)
    walk(ob, h, states)
    assert sizes[-1] - sizes[0] < 500_000, sizes


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_") and t.__module__ == __name__:
            H.run(t)
    H.finish()
