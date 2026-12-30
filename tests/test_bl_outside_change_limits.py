"""#309: what opening a changed file may cost, and that no mesh that doesn't add up and no note that can't be read is
taken for a good one."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import json
import struct
import tempfile
import time
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import meshio, runtime
from hindsight.core import codec, persist, step
from tests.test_bl_one_door import older_switch
from tests.test_bl_no_silent_loss_outside import reopen, saved, walls
from tests.test_bl_outside_backup import NAME, setup
from tests.test_bl_outside_change_cases import stroke, without_hindsight
from tests.test_bl_outside_change_records import edit_copy, first_step, resave

C = bpy.context
MANY = 300


def move_all(_ob):
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.data.vertices[0].co.x += 1.0


def drop_ids(_ob):
    for o in bpy.data.objects:
        if runtime.UID_PROP in o:
            del o[runtime.UID_PROP]


def test_many_changed_objects_open_as_fast_with_a_copy():
    took, loads = {}, {}
    load = runtime._copy_meshes if hasattr(runtime, "_copy_meshes") else None
    for how in ("no copy", "copy", "copy without ids") * 3:     # the best of three: one slow moment of the machine is no fault
        setup()
        obs = [H.make_mesh(300, name=NAME if not i else f"{NAME}{i}") for i in range(MANY)]
        for i, ob in enumerate(obs):
            stroke(ob, i)
        path = os.path.join(tempfile.mkdtemp(prefix="hs_many_"), "many.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        without_hindsight(path, move_all, backup=how != "no copy")
        if how == "copy without ids":
            edit_copy(path, drop_ids)
        calls = loads.setdefault(how, [])
        if load:
            runtime._copy_meshes = lambda ids, calls=calls: calls.append(1) or load(ids)
        t = time.perf_counter()
        try:
            _ob, h = reopen(path)
        finally:
            if load:
                runtime._copy_meshes = load
        took[how] = min(took.get(how, 999), round(time.perf_counter() - t, 2))
        assert bool(walls(h)) == (how != "copy"), (how, walls(h))
    print("SECONDS to open", MANY, "changed objects:", took, flush=True)
    assert max(took.values()) <= took["no copy"] + 0.5, took
    assert [len(x) for x in loads.values()] == [3, 3, 3], loads


def test_a_copy_much_bigger_than_the_file_is_left_alone():
    path, _s = saved("big")
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup=True)
    edit_copy(path, lambda _o: bpy.data.meshes.new("Big").vertices.add(4_000_000) or [
        setattr(m, "use_fake_user", True) for m in bpy.data.meshes])
    size = runtime._blend_size(path + "1")
    assert size > 40e6, size
    _ob, h = reopen(path)
    assert walls(h) == [3], walls(h)


def test_a_table_of_parts_that_blender_refuses_gives_no_size():
    n = 100                     # more parts than there are bytes for: Blender then unpacks without the table
    parts = struct.pack("<II", 1, 5) + struct.pack("<II", 0, 5) * (n - 1)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_table_"), "x.blend")
    with open(path, "wb") as f:
        f.write(b"\x28" + struct.pack("<II", 0x184D2A5E, 8 * n + 9) + parts + struct.pack("<IBI", n, 0, 0x8F92EAB1))
    assert runtime._blend_size(path) is None


def broken(ob):
    odd = meshio.read_snapshot(ob.data).copy()
    odd.arrays[meshio.CORNER_VERT_KEY] = odd.arrays[meshio.CORNER_VERT_KEY].copy()
    odd.arrays[meshio.CORNER_VERT_KEY][:50] = 5_000_000
    return odd


def test_no_jump_writes_a_mesh_that_does_not_add_up():
    path, _s = saved("faces")
    ob, h = reopen(path)
    first_step(h, runtime.obj_uid(ob), broken(ob))
    h.entries.append(h.entries.pop(0))          # the last step now, the cursor after it
    assert h.cursor == 4
    now = H.snapshot(ob)
    runtime.goto(C, 1)
    assert h.cursor == 4 and "damaged" in runtime._refused(h, 1), (h.cursor, runtime._refused(h, 1))
    after = H.snapshot(ob)
    assert all((now[k] == after[k]).all() for k in now), "a refused jump wrote the mesh"


def jumps_beside(tag, topo, at):
    """The step at `at` can't be read: a jump over it stops beside it and says so, the first time and every time
    after, and the mesh is always the one of its position."""
    got = []
    for forward in (True, False):
        _path, states = saved(tag, topo)
        ob, last = bpy.data.objects[NAME], len(states) - 1
        h = runtime.history_of(ob)
        near, far, stop = (0, last, at) if forward else (last, 0, at + 1)
        runtime.goto(C, near)
        e = h.entries[at]
        e.pack()
        e.blob = e.blob[:len(e.blob) // 2]
        for pos, want in ((far, stop), (far, stop), (near, near), (stop, stop), (far, stop), (near, near)):
            runtime._TOLD[:] = "", 0.0, False
            raised = ""
            try:
                runtime.goto(C, pos)
            except Exception as x:
                raised = type(x).__name__
            now = H.snapshot(ob)
            right = all(np.array_equal(now[k], states[h.cursor][k]) for k in now)
            said = "damaged" in runtime._TOLD[0]
            if (h.cursor, right, raised, said) != (want, True, "", pos == far):
                got.append(f"{near}: to {pos}, at {h.cursor} (not {want}), mesh right {right}, said {said} {raised}")
    assert not got, "; ".join(got)


def test_a_whole_mesh_that_cannot_be_read_is_never_crossed():
    jumps_beside("unread", True, 1)


def test_a_stroke_that_cannot_be_read_is_never_crossed():
    jumps_beside("stroke", False, 1)


def test_a_jump_that_fails_leaves_position_and_mesh_together():
    """A stroke that can be read but doesn't fit the mesh ends the jump with an error; a step further on can't be read.
    The position stays that of the mesh, and jumps that don't cross the stroke are still right."""
    got = []
    for near, far, odd, beside in ((0, 4, 0, None), (4, 0, 2, 3)):
        _path, states = saved("fit", True)
        ob, h = bpy.data.objects[NAME], runtime.history_of(bpy.data.objects[NAME])
        runtime.goto(C, near)
        e = h.entries[odd]
        bad = e.load()
        d = bad.deltas[0]
        d.idx = d.idx + np.uint32(10_000_000)
        e.step = bad
        e.pack()
        e = h.entries[1]
        e.pack()
        e.blob = e.blob[:len(e.blob) // 2]
        for pos in (far, far, beside, near, far):
            if pos is None:
                continue
            raised = ""
            try:
                runtime.goto(C, pos)
            except Exception as x:
                raised = type(x).__name__
            now, want = H.snapshot(ob), near if pos == far else pos
            right = all(np.array_equal(now[k], states[h.cursor][k]) for k in now)
            if (h.cursor, right, bool(raised)) != (want, True, pos == far):
                got.append(f"{near}: to {pos}, at {h.cursor} (not {want}), mesh right {right} {raised}")
    assert not got, "; ".join(got)


def test_a_switch_of_mesh_that_cannot_be_read_is_never_crossed():
    """The step that can't be read is itself the change of mesh, or the switch an older build made behind it (#157)."""
    from tests import t1_gate_lib as L, t1_ops as T

    def link_data():
        bpy.data.objects["E"].data = bpy.data.objects["B"].data
        return {"FINISHED"}

    def move_a_vertex():
        me = bpy.data.objects["E"].data
        me.vertices[0].co.x += 0.25
        me.update()
        return {"FINISHED"}
    for older in (False, True):
        L.Run([T.edit("E", "grab", lambda: bpy.ops.transform.translate(value=(0, 0, 0.5))), T.leave_edit("E"),
               T.duplicate("B", linked=True), T.Op("E.data = B.data", link_data, ["E"]), T.delete(["B", "B.001"]),
               T.Op("a script moves a vertex of E's mesh", move_a_vertex, ["E"])])
        ob = bpy.data.objects["E"]
        h = runtime.history_of(ob)
        i = next(i for i in range(len(h.entries)) if any(r.adapter == "rna" and "data" in r.changes for r in h.step(i).records))
        if older:
            older_switch(h, i)
            i += 1
        last = len(h.entries)
        whole, got = h.entries[i].to_bytes(), []
        for near, far, stop in ((last, 0, i + 1), (0, last, i)):
            e = h.entries[i]
            e.step, e.blob, e.sound, h.unknown, h._span = None, whole, None, 0, None
            runtime._goto_history(h, near, True)
            assert h.cursor == near, (h.cursor, near)
            e.blob, e.sound = whole[:len(whole) // 2], None        # not looked at since
            for pos, want in ((far, stop), (far, stop), (near, near), (far, stop)):
                runtime._TOLD[:] = "", 0.0, False
                raised = ""
                try:
                    runtime._goto_history(h, pos, True)
                except Exception as x:
                    raised = type(x).__name__
                said = "damaged" in runtime._TOLD[0]
                if (h.cursor, raised, said) != (want, "", pos == far):
                    got.append(f"{near}: to {pos}, at {h.cursor} (not {want}), said {said} {raised}")
        assert not got, (older, "; ".join(got))


def test_no_step_after_the_cursor_is_taken_unseen_when_opening():
    for backup in (False, True):
        path, _s = saved("later")
        ob, h = reopen(path)
        first_step(h, runtime.obj_uid(ob), broken(ob))
        h.entries.append(h.entries.pop(0))
        h.cursor -= 1                           # saved before the step
        bpy.ops.wm.save_mainfile()
        without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup=backup)
        ob, h = reopen(path)
        assert walls(h), (backup, len(h.entries))
        runtime.goto(C, len(h.entries) - 1)
        assert int(H.snapshot(ob)[meshio.CORNER_VERT_KEY].max()) < len(ob.data.vertices), backup


def test_a_note_that_says_nothing_counts_as_changed():
    for how in ("unknown kind", "zero", "no mesh", "none", "missing"):
        path, _s = saved("note")
        ob, _h = reopen(path)
        uid = runtime.obj_uid(ob)

        def change(d, how=how, uid=uid):
            if how == "missing":
                del d[uid]
            elif how == "none":
                d[uid] = None
            elif how == "no mesh":
                del d[uid]["mesh"]
            else:
                d[uid]["mesh"] = 0 if how == "zero" else "x9:" + "0" * 32
            return d or {"other": {}}
        resave(change)
        without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
        _ob, h = reopen(path)
        assert walls(h) == [3], (how, walls(h))


def test_an_object_without_a_note_is_compared_with_its_own_steps():
    for changed in (False, True):
        path, _s = saved("own", topo=True)
        ob, _h = reopen(path)
        uid = runtime.obj_uid(ob)
        resave(lambda d, uid=uid: d.pop(uid) and {"other": {}})
        if changed:
            without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
        _ob, h = reopen(path)
        assert bool(walls(h)) == changed, (changed, walls(h))


def from_before_notes(path):
    """Open a file as if it was written before there were notes."""
    was = persist._settings_from_doc

    def settings(reg, doc, found):
        doc.pop("saved")
        return was(reg, doc, found)
    persist._settings_from_doc = settings
    try:
        return reopen(path)
    finally:
        persist._settings_from_doc = was


def cut(ob):
    """Fewer points than the steps know."""
    ob.data.clear_geometry()
    ob.data.vertices.add(10)


def test_a_file_from_before_there_were_notes_keeps_its_steps_unless_the_mesh_does_not_fit():
    for topo in (False, True):
        for change, locked in ((None, False), (cut, True)):
            path, states = saved("old", topo=topo)
            if change:
                without_hindsight(path, change)
            ob, h = from_before_notes(path)
            told = [t for _s, t in runtime.load_notes if "can't go back" in t]
            assert bool(walls(h)) == bool(told) == locked, (topo, locked, walls(h), told)
            if locked:
                assert "they stay in the file" in told[0] and "notes about" not in told[0], told
            else:
                runtime.goto(C, 0)
                now = H.snapshot(bpy.data.objects[NAME])
                assert h.cursor == 0 and all((now[k] == states[0][k]).all() for k in states[0]), (topo, h.cursor)


def test_the_size_of_a_step_in_the_first_format_is_known_before_it_is_taken():
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "beta1_format1.hsr"), "rb") as f:
        reg = persist.registry_from_bytes(f.read())
    old = [bytes(e.blob[:]) for h in reg.histories.values() for e in h.entries if step.unpacked_size(e.blob) is None]
    assert old
    for b in old:
        size = step.old_size(b, 1 << 30)
        assert size > 0 and step.old_size(b, size) == size and step.old_size(b, size - 1) is None, size
        end = 8 + struct.unpack_from("<I", b, 4)[0]
        head = json.loads(b[8:end])
        head["before"] = (head.get("before") or 0) - 1          # says one byte less than there is
        said = json.dumps(head).encode()
        try:
            step.old_size(b[:4] + struct.pack("<I", len(said)) + said + b[end:], 1 << 30)
        except codec.CorruptBlob:
            continue
        raise AssertionError("a header that says too little was believed")


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_") and t.__module__ == __name__:
            H.run(t)
    H.finish()
