"""#538: going back in a file an older Blender saved. The newer one reads some of the values recorded there back
differently (settings that are gone, new or converted); that was taken for a change of the user's: a step nobody made,
and everything ahead of the slider was gone. A real change during or after a jump must still be a step, every time.

The files are really saved by each older version (fixtures/versions/make_version_files.py); each Blender opens the
ones of its own version and older. Run: blender -b --factory-startup --python tests/test_bl_version_jump.py
"""
import glob
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, runtime

C = bpy.context
FILES = [p for p in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "versions",
                                                  "*.blend")))
         if tuple(map(int, os.path.basename(p).split("_")[0].split("."))) <= bpy.app.version[:2]]
OLDEST = next(p for p in FILES if p.endswith("4.2_moves.blend"))


def steps():
    return sorted(e.seq for h in runtime.reg().histories.values() for e in h.entries)


def look():
    """Every recorded datablock's values as Blender has them."""
    return {u: datarec.capture(idmap.find(u)) for u in datarec.tracked_uids() if idmap.find(u) is not None}


def differs(a, b):
    return [(u, k) for u in set(a) | set(b) for k in datarec._diff(a.get(u, {}), b.get(u, {}))]


def slider():
    """(position, positions) of the slider: with Global history one operation is one position, however many steps it made."""
    if runtime.use_global(C):
        vis = runtime._visible_uids()
        groups = runtime._groups(vis)
        return runtime._gpos(vis, groups), len(groups)
    h = runtime.history_of(C.view_layer.objects.active)
    return h.cursor, len(h.entries)


def select():
    """An operation that changes nothing: whatever it records is a change nobody made."""
    C.view_layer.update()
    datarec.finish_operation("Select")


def open_file(path):
    H.fresh()
    bpy.ops.wm.open_mainfile(filepath=path)
    C.view_layer.objects.active = bpy.data.objects["Head"]
    C.view_layer.update()


def there_and_back(name):
    """Back to the first position, forward, back again: no step comes or goes, each position is the same each time."""
    first, lost = steps(), []
    n = len(first)
    runtime.goto(C, n, True)        # (a file can be saved before its last step)
    end = look()
    seen = {n: end}
    for g in [*range(n - 1, -1, -1), *range(1, n + 1), *range(n - 1, -1, -1), n]:
        runtime.goto(C, g, True)
        C.view_layer.update()
        now = look()
        if differs(seen.setdefault(g, now), now):
            lost.append(f"{name}: position {g} is another: {differs(seen[g], now)[:3]}")
        select()
        if steps() != first:
            return [*lost, f"{name}: at {g} of {n}, {n} steps became {len(steps())}"]
    return lost


def test_a_file_of_an_older_version_keeps_its_steps_when_the_slider_goes_back():
    lost = []
    for path in FILES:
        name = os.path.basename(path)[:-6]
        open_file(path)
        bad = there_and_back(name)
        if not bad and name.endswith("moves"):
            for g, x in ((0, 0.0), (1, 1.5), (2, 3.0), (3, 4.5)):
                runtime.goto(C, g, True)
                if abs(bpy.data.objects["Head"].location.x - x) > 1e-6:
                    bad.append(f"{name}: Head at {bpy.data.objects['Head'].location.x} at {g}, not {x}")
        if not bad:         # saved by this version in the middle of it, and opened again
            runtime.goto(C, 1, True)
            n = len(steps())
            with tempfile.TemporaryDirectory() as d:
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "again.blend"))
                open_file(os.path.join(d, "again.blend"))
                if len(steps()) < n:
                    bad.append(f"{name}: saved again and opened: {n} steps became {len(steps())}")
                bad += there_and_back(name + " again")
        print("FILE", name, bad or "ok")
        lost += bad
    assert not lost, lost


def scenes():
    """The same three moves: made here, and from the oldest file (with values that read back differently)."""
    H.fresh()
    ob = H.make_mesh(60, name="Head")
    light = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
    C.scene.collection.objects.link(light)
    C.view_layer.objects.active = ob
    datarec.set_file_tracked(True)
    runtime.set_global(C, True)
    datarec.prime()
    for _ in range(3):
        ob.location.x += 1.5
        datarec.finish_operation("Move")
    yield "made here"
    open_file(OLDEST)
    yield "4.2 file"


def recorded(what, had, get, old, new):
    """The change is one new step (had: the steps before it): the value is old up to it and new from it on."""
    select()
    assert abs(get() - new) < 1e-5, f"{what}: {get()}, not {new}"
    n, came = len(steps()), set(steps()) - set(had)
    assert len(came) == 1, f"{what}: {len(came)} new steps, not 1"
    values = []
    for g in range(n + 1):          # steps of other datablocks that were ahead can come after it (#464)
        runtime.goto(C, g, True)
        values.append(round(get(), 4))
    at = values.index(new)
    assert at and values[at - 1] == round(old, 4) and set(values[at:]) == {new}, f"{what}: {values}, not {old} then {new}"
    select()
    assert set(steps()) - set(had) == came, f"{what}: another step came"


def test_the_slider_moved_while_record_everything_is_off_makes_no_step():
    lost = []
    for path in FILES:
        name = os.path.basename(path)[:-6]
        open_file(path)
        first = steps()
        datarec.set_file_tracked(False)
        runtime.goto(C, 1, True)
        C.view_layer.update()
        datarec.set_file_tracked(True)
        select()
        if steps() != first:
            lost.append(f"{name}: {len(first)} steps became {len(steps())}")
    assert not lost, lost


def test_a_change_right_after_a_jump_is_a_step():
    for what in scenes():
        had = steps()
        ob, lamp = bpy.data.objects["Head"], bpy.data.objects["Lamp"].data
        runtime.goto(C, 2, True)
        ob.location.x = 9.0         # the very value the jump wrote
        datarec.finish_operation("Move")
        recorded(what + ", move", had, lambda: ob.location.x, 3.0, 9.0)
        had = steps()
        runtime.goto(C, 1, True)
        was = lamp.energy
        lamp.energy = 77.0
        datarec.finish_operation("Change")
        recorded(what + ", light", had, lambda: lamp.energy, was, 77.0)


def test_a_change_two_steps_back_goes_behind_the_position():
    """Two steps back in an older file, an object moved: one step, behind the position on that object's own steps, and no
    step of another object goes. (Where it stands among the steps of others is no matter of versions: a new file too.)"""
    wrong = []
    beta2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "beta2", "rich", "scene.blend")
    for path, which in ((p, w) for p in [*FILES, beta2] for w in (0, -1)):
        H.fresh()
        bpy.ops.wm.open_mainfile(filepath=path)
        C.view_layer.update()
        tracked = [o for o in C.view_layer.objects if idmap.uid_of(o) in datarec.tracked_uids()]
        C.view_layer.objects.active = tracked[which if runtime.use_global(C) else 0]
        first, n = steps(), slider()[1]
        runtime.goto(C, n - 2, True)
        C.view_layer.update()
        ob = tracked[which]
        if ob.name not in C.view_layer.objects:
            continue
        C.view_layer.objects.active = ob
        select()
        there, mine = steps(), runtime.reg().history_for(idmap.uid_of(ob))
        kept = sorted(e.seq for h in runtime.reg().histories.values()
                      for e in h.entries[:h.cursor if h is mine else None])
        ob.location.z += 2
        C.view_layer.update()
        datarec.finish_operation("Move")
        got, mine = steps(), runtime.reg().history_for(idmap.uid_of(ob))      # (its first step can be this one)
        if there != first or got[:-1] != kept or mine.cursor != len(mine.entries) or mine.entries[-1].seq != got[-1]:
            wrong.append(f"{path[-24:]}: {len(there)} of {len(first)} steps two back; {ob.name} moved: {len(got)} steps "
                         f"where {len(kept) + 1} are right, its own at {mine.cursor} of {len(mine.entries)}")
    assert not wrong, "\n".join(wrong)


def on_record(uid, k):
    """What the steps themselves say k is at the position (None: no step has it)."""
    h = runtime.reg().history_for(uid)
    for i, side in [*((i, 1) for i in range(h.cursor - 1, -1, -1)), *((i, 0) for i in range(h.cursor, len(h.entries)))]:
        for r in h.step(i).records or ():
            if r.target == uid and r.adapter == k[0] and k[1] in r.changes:
                return r.changes[k[1]][side]


def test_the_recorded_value_stays_when_blender_reads_it_back_differently():
    """The places are recorded as 2.1, 3.1, ...: Blender has none of these among its numbers, so in every version, also
    in the one that saved the file, there is a value that reads back differently."""
    for what in scenes():
        kept = 0
        entry = type(next(e for h in runtime.reg().histories.values() for e in h.entries))
        load = entry.load

        def odd(e):
            step = load(e)
            for r in step.records or ():
                if "location" in r.changes:
                    r.changes["location"] = tuple((round(v[0]) + 0.1, *v[1:]) for v in r.changes["location"])
            return step
        entry.load = odd
        try:
            for g in (1, 2, len(steps())):
                runtime.goto(C, g, True)
                for uid, keys in datarec._READS_AS.items():
                    held = datarec._state(uid).values
                    for k, pairs in keys.items():
                        was = on_record(uid, k)
                        if was is not None and k in held:
                            assert datarec._same_value(held[k], was), f"{what}, at {g}: {k} is no longer what was recorded"
                            kept += datarec._packed(was) in pairs
        finally:
            entry.load = load
        assert kept, f"{what}: no value reads back differently: this test checks nothing"


def test_an_object_that_comes_back_after_opening_keeps_what_is_done_to_it():
    """The copy isn't in the scene when the file is opened: a move of it right after it came back is a step."""
    open_file(os.path.join(os.path.dirname(OLDEST), "4.2_kept.blend"))
    runtime.goto(C, 1, True)
    with tempfile.TemporaryDirectory() as d:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(d, "again.blend"))
        open_file(os.path.join(d, "again.blend"))
        assert "Head.001" not in bpy.data.objects
        runtime.goto(C, 3, True)
        had, ob = steps(), bpy.data.objects["Head.001"]
        was = ob.location.y
        ob.location.y = 9.0
        datarec.finish_operation("Move")
        select()
        assert len(set(steps()) - set(had)) == 1, f"{len(set(steps()) - set(had))} new steps, not 1"
        runtime.goto(C, 3, True)
        assert abs(bpy.data.objects["Head.001"].location.y - was) < 1e-5, "the move can't be taken back"


def test_a_move_right_after_a_drag_of_the_slider_is_a_step():
    for what in scenes():
        had = steps()
        ob = bpy.data.objects["Head"]
        for i, g in enumerate((3, 2, 1, 2, 1)):
            runtime.goto(C, g, False, i > 0)
        runtime.goto(C, 1, True, True)
        ob.location.x = 9.0
        datarec.finish_operation("Move")
        recorded(what, had, lambda: ob.location.x, 1.5, 9.0)


def test_what_another_addon_writes_during_a_jump_is_a_step():
    """Its handler runs in the middle of the jump and changes the value the jump has just written."""
    after = runtime._after_mesh_write

    def handler(scene, *_):
        ob = bpy.data.objects["Head"]
        if abs(ob.location.x - 1.5) < 1e-6:
            ob.location.x = 7.0

    def drawn(ob):
        after(ob)
        C.view_layer.update()
    for what in scenes():
        had = steps()
        ob = bpy.data.objects["Head"]
        bpy.app.handlers.depsgraph_update_post.append(handler)
        runtime._after_mesh_write = drawn
        try:
            runtime.goto(C, 1, True)
        finally:
            runtime._after_mesh_write = after
            bpy.app.handlers.depsgraph_update_post.remove(handler)
        assert ob.location.x == 7.0, "the handler didn't run in the jump"
        recorded(what, had, lambda: ob.location.x, 1.5, 7.0)


def test_what_a_driver_changes_in_a_jump_is_no_step_and_a_move_after_it_is():
    for what in scenes():
        ob, lamp = bpy.data.objects["Head"], bpy.data.objects["Lamp"]
        runtime.goto(C, 2, True)
        d = lamp.driver_add("location", 2).driver       # follows Head, so each jump moves it
        d.type = "SUM"
        v = d.variables.new()
        v.targets[0].id, v.targets[0].data_path = ob, "location.x"
        C.view_layer.update()
        datarec.finish_operation("Add Driver")
        ob.location.x = 6.0
        C.view_layer.update()
        datarec.finish_operation("Move")
        had = steps()
        n = len(had)
        runtime.goto(C, n - 1, True)
        select()
        assert len(steps()) == n, f"{what}: the driver made {len(steps()) - n} steps"
        assert abs(lamp.location.z - 3.0) < 1e-5, lamp.location.z
        ob.location.y = 4.0
        datarec.finish_operation("Move")
        recorded(what + ", driver", had, lambda: ob.location.y, 0.0, 4.0)


def test_a_jump_that_fails_half_way_is_no_change_and_hides_none():
    write = datarec.write
    for nth, what in ((n, w) for n in (1, 2) for w in scenes()):      # either datablock's write can be the first
        ob, lamp = bpy.data.objects["Head"], bpy.data.objects["Lamp"]
        ob.location.x, lamp.location.x = 8.0, 5.0       # one step on two datablocks: two writes to go back over it
        datarec.finish_operation("Move")
        had = first = steps()
        calls = []

        def fails(*a):
            calls.append(a)
            if len(calls) == nth:
                raise MemoryError("planted")
            write(*a)
        datarec.write = fails
        try:
            runtime.goto(C, 1, True)
        except MemoryError:
            pass
        finally:
            datarec.write = write
        assert len(calls) >= nth, "nothing failed"
        select()
        assert steps() == first, f"{what}: {len(first)} steps became {len(steps())}"
        runtime.goto(C, 1, True)
        select()
        assert steps() == first, f"{what}: {len(first)} steps became {len(steps())} at the next jump"
        ob.location.x = 9.0
        datarec.finish_operation("Move")
        recorded(what, had, lambda: ob.location.x, 1.5, 9.0)

def test_a_jump_that_stops_at_a_step_it_cannot_read_is_no_change():
    """Short of memory at the change of mesh in the middle: the jump ends beside it, and the place written just before
    waited for that step's write to be read back. (The recorded place is one Blender makes another of: 0.1 has no equal among its
    numbers.)"""
    H.fresh()
    ob = H.make_mesh(60, name="Head")
    datarec.set_file_tracked(True)
    runtime.set_global(C, True)
    datarec.prime()

    def edit():
        ob.data.vertices[0].co.x += 1.0
        ob.data.update()
        runtime.commit(ob, label="Edit", mode="OBJECT")
    edit()
    ob.location.x = 0.75
    datarec.finish_operation("Move")
    ob.data, ob.location.x = ob.data.copy(), 0.25
    datarec.finish_operation("New Mesh")
    edit()
    h = runtime.history_of(ob)
    sets = [i for i in range(len(h.entries)) for r in h.step(i).records or () if "location" in r.changes]
    new, first = sets[1], steps()
    assert (h.entries[new].meta.get("extra") or {}).get("mesh"), "the move came with no change of mesh"
    load, asked = type(h.entries[0]).load, []

    def short(e):
        if e is h.entries[new] and datarec._LATER:      # asked what it writes, and now to be crossed
            asked.append(1)
            raise MemoryError("planted")
        step = load(e)
        for r in step.records or ():
            if "location" in r.changes:
                was, now = r.changes["location"]
                r.changes["location"] = ((0.1, *was[1:]), now) if e is h.entries[new] else (was, (0.1, *now[1:]))
        return step
    runtime.goto(C, 0, True)
    type(h.entries[0]).load = short
    try:
        runtime.goto(C, len(first), True)
        assert asked and h.cursor == new, f"stopped at {h.cursor}, not at {new}, beside the change of mesh"
        held, now = datarec._state(idmap.uid_of(ob)).values["rna", "location"], datarec.capture(ob)["rna", "location"]
        assert held[0] == 0.1 and not datarec._same_value(held, now), "nothing reads back differently"
        select()
        assert steps() == first, f"{len(first)} steps became {len(steps())}"
    finally:
        type(h.entries[0]).load = load


for fn in (test_a_file_of_an_older_version_keeps_its_steps_when_the_slider_goes_back,
           test_a_change_right_after_a_jump_is_a_step, test_a_change_two_steps_back_goes_behind_the_position,
           test_the_recorded_value_stays_when_blender_reads_it_back_differently,
           test_an_object_that_comes_back_after_opening_keeps_what_is_done_to_it,
           test_a_move_right_after_a_drag_of_the_slider_is_a_step,
           test_what_another_addon_writes_during_a_jump_is_a_step, test_what_a_driver_changes_in_a_jump_is_no_step_and_a_move_after_it_is,
           test_a_jump_that_fails_half_way_is_no_change_and_hides_none,
           test_a_jump_that_stops_at_a_step_it_cannot_read_is_no_change,
           test_the_slider_moved_while_record_everything_is_off_makes_no_step):
    H.run(fn)
H.finish()
