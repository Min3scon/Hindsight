"""#309: each object is compared with its own record and its own backup copy after a file is opened. A record or a copy
that can't be read or doesn't fit puts that object's old steps behind the wall, never another object's."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile
import time
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import meshio, runtime
from hindsight.core import delta
from hindsight.core.history import History
from hindsight.core.step import WALL, step_to_bytes, unpacked_size, with_encoding
from hindsight.core.types import DELTA, TOPO, Entry, Snapshot, Step
from tests.test_bl_no_silent_loss_outside import reopen, saved, walls
from tests.test_bl_outside_backup import NAME, setup
from tests.test_bl_outside_change_cases import stroke, weights, without_hindsight

C = bpy.context
KINDS = ("objects", "meshes", "materials", "texts", "actions", "node_groups", "collections", "scenes", "images")


def names():
    return {k: sorted(d.name for d in getattr(bpy.data, k)) for k in KINDS}


def resave(change):
    """Save again with change(records) applied to what is noted of each object, or with what it returns."""
    was = runtime.saved_prints

    def prints():
        d = was()
        return change(d) or d
    runtime.saved_prints = prints
    try:
        bpy.ops.wm.save_mainfile()
    finally:
        runtime.saved_prints = was


def edit_copy(path, change):
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path + "1")
    change(bpy.data.objects[NAME])
    bpy.ops.wm.save_as_mainfile(filepath=path + ".tmp.blend", copy=True)
    shutil.copyfile(path + ".tmp.blend", path + "1")
    setup()


def grouped():
    setup()
    ob = H.make_mesh(600, name=NAME)
    for g, r, w in (("A", range(0, 100), 0.25), ("B", range(200, 300), 0.75)):
        ob.vertex_groups.new(name=g).add(list(r), w, "REPLACE")
    runtime.ensure_state(ob, refresh=True)
    stroke(ob, 1)
    stroke(ob, 2)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_rec_"), "groups.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def of_group(ob, name):
    i = ob.vertex_groups[name].index
    return sorted(v.index for v in ob.data.vertices for g in v.groups if g.group == i and g.weight > 0)


def test_a_group_removed_outside_leaves_the_other_groups_alone():
    path = grouped()

    def change(o):
        o.vertex_groups.remove(o.vertex_groups["A"])
        H.fake_stroke(o, 92, n=60)
    without_hindsight(path, change, backup=True)
    ob, h = reopen(path)
    assert walls(h) == [], walls(h)
    b = of_group(ob, "B")
    assert b == list(range(200, 300)), b[:3]
    for i in (h.cursor - 1, 0, len(h.entries)):
        runtime.goto(C, i)
        assert h.cursor == i and of_group(ob, "B") == b, (i, h.cursor, of_group(ob, "B")[:3])


def test_weights_nobody_can_check_are_not_taken_from_the_copy():
    path = grouped()
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup=True)
    edit_copy(path, lambda o: o.vertex_groups["A"].add(range(len(o.data.vertices)), 1.0, "REPLACE"))
    ob, h = reopen(path)
    w = weights(ob)
    runtime.goto(C, h.cursor - 1)
    assert weights(ob) == w, f"walls {walls(h)}: weights of the copy taken"


def test_a_record_that_cannot_be_read_stops_only_its_own_object():
    for bad in ({"values": [["x"]]}, {"values": [[["x"], "y", 1]]}, {"values": 5}, {"mesh": 5}):
        path, _s = saved("record")
        reopen(path)
        other = H.make_mesh(300, name="Other")
        runtime.ensure_state(other, refresh=True)
        stroke(other, 5)
        stroke(other, 6)
        first = runtime.obj_uid(bpy.data.objects[NAME])
        resave(lambda d: d[first].update(bad))
        without_hindsight(path, lambda o: [H.fake_stroke(x, 92, n=60) for x in (o, bpy.data.objects["Other"])])
        ob, h = reopen(path)
        ho = runtime.history_of(bpy.data.objects["Other"])
        assert walls(h) and walls(ho), (bad, walls(h), walls(ho))
        assert any(NAME in t and "can't be read" in t for _sev, t in runtime.load_notes), (bad, runtime.load_notes)


def test_notes_that_are_no_notes_at_all_count_for_every_object():
    for bad in (5, ["x"], "x"):
        path, _s = saved("notes")
        reopen(path)
        other = H.make_mesh(300, name="Other")
        runtime.ensure_state(other, refresh=True)
        stroke(other, 5)
        resave(lambda d: bad)
        without_hindsight(path, lambda o: [H.fake_stroke(x, 92, n=60) for x in (o, bpy.data.objects["Other"])])
        ob, h = reopen(path)
        ho = runtime.history_of(bpy.data.objects["Other"])
        assert walls(h) and walls(ho), (bad, walls(h), walls(ho))


def test_a_copy_far_bigger_than_the_file_is_not_read():
    cap = runtime.OPENING_COPY
    for compress in (False, True):
        for limit, table in ((cap, True), (-1 << 40, True), (cap, False)):
            path, _s = saved("copy")
            bpy.ops.wm.save_mainfile(compress=compress)
            without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup=True)
            with open(path + "1", "r+b") as f:
                assert (f.read(7) != b"BLENDER") == compress
                if not table:                       # the last number of parts, or for a plain file its last bytes
                    f.seek(-9, 2)
                    f.write(bytes(4))
            runtime.OPENING_COPY = limit
            try:
                ob, h = reopen(path)
            finally:
                runtime.OPENING_COPY = cap
            assert bool(walls(h)) == (limit < 0 or compress and not table), (compress, limit, table, walls(h))


def test_a_step_is_held_to_the_most_it_can_take():
    key = "mark|POINT|BOOLEAN"
    n = 1_000_000
    d = delta.diff(key, np.zeros(n, np.uint8), np.ones(n, np.uint8))
    s = Step(seq=0, label="T", mode="OBJECT", target="u", time=time.time(), kind=DELTA, deltas=[d])
    b = step_to_bytes(s)
    body, most = unpacked_size(b)
    took = sum(x.idx.nbytes + x.vals.nbytes for x in Entry(blob=b, meta=s.meta()).load().deltas)
    assert body < took <= most, (body, took, most)
    for left, ok in ((most - 1, False), (most, True)):
        got = [left]
        assert runtime._take(got, [Entry(blob=b, meta=s.meta())]) == ok and got == [left - body * ok], (left, got)


def test_nothing_of_the_copy_stays_in_the_session():
    path, _s = saved("stay")
    ob, h = reopen(path)
    other = H.make_mesh(300, name="Other")
    runtime.ensure_state(other, refresh=True)
    stroke(other, 5)
    m = bpy.data.materials.new("M")
    m.use_nodes = True
    m.node_tree.nodes.new("ShaderNodeTexCoord").object = other
    m.node_tree.nodes.new("ShaderNodeScript").script = bpy.data.texts.new("note")
    ob.data.materials.append(m)
    bpy.ops.wm.save_mainfile()
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup=True)
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    want = names()
    setup()
    ob, h = reopen(path)
    assert walls(h) == [], walls(h)
    got = names()
    assert got == want, {k: (want[k], got[k]) for k in got if got[k] != want[k]}


def test_two_names_swapped_outside_still_find_their_own_mesh():
    """The object is known by its id: the copy has another object under the name it has now (#309)."""
    path, s = saved("swap")
    reopen(path)
    H.make_mesh(300, name="Other")
    bpy.ops.wm.save_mainfile()

    def change(o):
        bpy.data.objects["Other"].name = "Elsewhere"
        o.name = "Other"
        H.make_mesh(200, name=NAME)
        H.fake_stroke(o, 92, n=60)
    without_hindsight(path, change, backup=True)
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = C.view_layer.objects.active = bpy.data.objects["Other"]       # a jump is the active object's
    h, now = runtime.history_of(ob), H.snapshot(ob)
    assert walls(h) == [] and len(h.entries) == len(s), (walls(h), len(h.entries))
    others = {o.name: H.snapshot(o) for o in bpy.data.objects if o != ob}
    for i in range(len(s) - 1, -1, -1):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), s[i], f"position {i}")
    runtime.goto(C, len(s))
    H.assert_same(H.snapshot(ob), now, "back at the end")
    for name, was in others.items():
        H.assert_same(H.snapshot(bpy.data.objects[name]), was, name)


def first_step(h, uid, snap):
    s = Step(seq=0, label="T", mode="OBJECT", target=uid, time=time.time(), kind=TOPO, before=snap, after=snap)
    h.entries.insert(0, Entry(blob=step_to_bytes(s), meta=s.meta()))
    h.cursor += 1


def test_a_step_far_bigger_than_the_mesh_is_not_unpacked_when_opening():
    for n, read in ((40_000_000, False), (2_000_000, True)):      # the second fits, so it is looked at
        path, _s = saved("size")
        ob, h = reopen(path)
        real = meshio.read_snapshot(ob.data)
        arrays = {k: np.zeros(n * 3 if k == meshio.POSITION_KEY else 0, a.dtype) for k, a in real.arrays.items()}
        first_step(h, runtime.obj_uid(ob), Snapshot({k: n if k == "POINT" else 0 for k in real.counts}, arrays))
        del arrays
        bpy.ops.wm.save_mainfile()
        without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
        was, sizes = Entry.load, []

        def load(e):
            s = was(e)
            sizes.append(sum(a.nbytes for x in (s.before, s.after) if x is not None for a in x.arrays.values()))
            return s
        Entry.load = load
        try:
            ob, h = reopen(path)
        finally:
            Entry.load = was
        assert walls(h) and (max(sizes, default=0) > 40e6) == read, (n, walls(h), max(sizes, default=0))


def test_a_mesh_that_does_not_add_up_is_not_taken():
    path, _s = saved("faces")
    ob, h = reopen(path)
    uid = runtime.obj_uid(ob)
    odd = meshio.read_snapshot(ob.data).copy()
    odd.arrays[meshio.CORNER_VERT_KEY] = odd.arrays[meshio.CORNER_VERT_KEY].copy()
    odd.arrays[meshio.CORNER_VERT_KEY][:50] = 5_000_000
    del h.entries[:]
    h.cursor = 0
    first_step(h, uid, odd)
    fp = meshio.digest(odd.counts, {k: (lambda a=a: a) for k, a in odd.arrays.items()}, "x3")
    fp = fp if fp.startswith(meshio.X3) else meshio.X3 + fp
    resave(lambda d: d[uid].update(mesh=fp))
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
    ob, h = reopen(path)
    assert walls(h) == [1], walls(h)


def test_many_walls_are_looked_through_once():
    path, _states = saved("many")
    ob, h = reopen(path)
    e = h.entries[-1]
    h.entries[:0] = [Entry(blob=with_encoding(e._bc[0], WALL), meta=dict(e.meta)) for _ in range(20000)]
    h.cursor = len(h.entries)
    h.unknown = 20000
    n = len(h.entries)
    assert h.reach() == (20000, n), h.reach()
    t = time.perf_counter()
    for _ in range(100):
        h.reach()
    assert time.perf_counter() - t < 0.05, "looked through again"
    h.cursor = 5                                     # between two walls
    assert h.reach() == (5, 5), h.reach()
    h.cursor = n
    del h.entries[:1]
    h.unknown, h.cursor = 19999, n - 1
    assert h.reach() == (19999, n - 1), h.reach()
    assert isinstance(h, History)


def test_the_status_bar_says_once_that_steps_are_out_of_reach():
    from hindsight.bl import selfcheck
    path, _s = saved("bar")
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
    said, was = [], selfcheck.flash_status
    selfcheck.flash_status = lambda text, *a, **k: said.append(text)
    try:
        ob, h = reopen(path)
        assert walls(h) and len([t for t in said if "can't go back" in t]) == 1, said
        bpy.ops.wm.save_mainfile()
        del said[:]
        reopen(path)
        assert not [t for t in said if "can't go back" in t], said
    finally:
        selfcheck.flash_status = was


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_") and t.__module__ == __name__:
            H.run(t)
    H.finish()
