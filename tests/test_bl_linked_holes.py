"""#597: what the guard on linked copies does not hold yet, each with the fewest actions. A mesh step may only be applied to
the exact state it was made against; and no recorded step may get out of reach."""
import os, random, signal, subprocess, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, persistence, prefs, runtime
from hindsight.core import journal
from hindsight.core.types import SETTINGS
from tests.test_bl_linked_dup import linked_dup, stroke

C = bpy.context


def two_lists(save=None):
    """Alt+D, both moved, one stroke on the copy, one on the first object: two histories on one mesh."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    c, a = H.make_mesh(1500, name="C", location=(9, 0, 0)), H.make_mesh(1500, name="A")
    runtime.set_global(C, False)
    H.enter(a, "SCULPT")                            # Blender 4.2 makes its brush here
    H.enter(a, "OBJECT")
    datarec.set_file_tracked(True)
    datarec.finish_operation("Start")
    b = linked_dup(a)
    datarec.finish_operation("Duplicate Linked")
    for ob in (b, a):                               # a step of its own each: neither joins the other's history
        select(ob)
        bpy.ops.transform.translate(value=(3, 0, 0))
        datarec.finish_operation("Move")
    shapes = [co(a)]
    if save:
        bpy.ops.wm.save_as_mainfile(filepath=save)
    for k, ob in enumerate((b, a)):
        stroke(ob, 1 + k, [])
        H.enter(ob, "OBJECT")
        shapes.append(co(ob))
        datarec.finish_operation("Object Mode")
    assert runtime.history_of(a) is not runtime.history_of(b), "the test needs two histories on one mesh"
    return a, b, c, shapes


def co(ob):
    v = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", v)
    return v


def off(ob, shapes):
    """How far ob's mesh is from the nearest shape it really had (0: it is one)."""
    now = co(ob)
    return min(float(np.abs(now - s).max()) if now.shape == s.shape else float("inf") for s in shapes)


def select(active, *others):
    for o in C.view_layer.objects:
        o.select_set(o in (active, *others))
    C.view_layer.objects.active = active


def walk(ob, shapes):
    """The object's slider to every position and back: (position asked for, where it stopped, how far the mesh is off)"""
    h, bad = runtime.history_of(ob), []
    n = len(h.entries)
    for p in [*range(n, -1, -1), *range(n + 1)]:
        runtime._goto_history(h, p, True)
        d = off(ob, shapes)
        if h.cursor != p or d:
            bad.append((p, h.cursor, round(d, 4)))
    return bad


def reopen(name, older=False):
    """older: a file as an older build saves it, without the kept states (under a name nothing knows)."""
    path, key = os.path.join(tempfile.mkdtemp(), "holes.blend"), persistence.OWN_KEY
    persistence.OWN_KEY = "unknown" if older else key
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path)
    finally:
        persistence.OWN_KEY = key
    bpy.ops.wm.open_mainfile(filepath=path)
    return bpy.data.objects[name]


def test_1_first_object_deleted():
    a, b, _c, shapes = two_lists()
    select(a)
    bpy.ops.object.delete()
    datarec.finish_operation("Delete")
    bad = walk(b, shapes)
    assert not bad, f"(asked, stopped at, mesh off by) {bad}"


def linked_to_another_mesh(who, own_step):
    a, b, c, shapes = two_lists()
    b = {"kept": b, "shown": a}[who]            # the object with the older stroke, or the one with the newest
    if own_step:                                # the other mesh is recorded by its own object
        stroke(c, 3, [])
        H.enter(c, "OBJECT")
        datarec.finish_operation("Object Mode")
    before = co(c)
    select(c, b)
    bpy.ops.object.make_links_data(type="OBDATA")
    datarec.finish_operation("Link Object Data")
    assert b.data == c.data
    bad = walk(b, [*shapes, before])
    d = off(c, [before])
    assert not bad and not d, f"the other object's mesh is off by {d:.4f}; (asked, stopped at, mesh off by) {bad}"


def test_2_linked_to_another_mesh():
    linked_to_another_mesh("kept", False)


def test_2_with_the_newest_stroke():
    linked_to_another_mesh("shown", False)


def test_2_kept_onto_a_recorded_mesh():
    linked_to_another_mesh("kept", True)


def test_2_newest_onto_a_recorded_mesh():
    linked_to_another_mesh("shown", True)


def test_3_a_stroke_on_the_older_one_after_opening():
    _a, _b, _c, shapes = two_lists()
    b = reopen("B")
    n = len(runtime.history_of(b).entries)
    stroke(b, 3, [])
    H.enter(b, "OBJECT")
    shapes.append(co(b))
    datarec.finish_operation("Object Mode")
    h = runtime.history_of(b)
    assert len(h.entries) > n, "the stroke has no step"
    bad = walk(b, shapes)
    assert not bad, f"{h.reach()} of {len(h.entries)} in reach; (asked, stopped at, mesh off by) {bad}"


def test_4_kept_states_are_saved():
    _a, _b, _c, shapes = two_lists()
    bad = walk(reopen("B"), shapes)
    assert not bad, f"(asked, stopped at, mesh off by) {bad}"


def test_5_global_moves_the_others():
    """One history whose start isn't known stays where it is; the jump moves the others and says so once."""
    _a, _b, _c, shapes = two_lists()
    b = reopen("B", older=True)
    a, told, tell = bpy.data.objects["A"], [], runtime.tell
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    assert runtime._kept(runtime.obj_uid(b)) and runtime.own_state(runtime.obj_uid(b)) is None, "the test needs a start that isn't known"
    runtime.tell = told.append
    try:
        runtime.global_goto(C, 0)
        at = ha.cursor, hb.cursor, len(set(told))       # runtime.tell says the same text only once
        runtime.global_goto(C, 99)
    finally:
        runtime.tell = tell
    assert at == (0, len(hb.entries), 1), f"A's and B's place, told: {at}, {told}"
    assert ha.cursor == len(ha.entries) and not off(a, shapes[-1:]), (ha.cursor, off(a, shapes[-1:]))


def child(form, path):
    """Another process: saves, records strokes the file doesn't have, and is killed."""
    a, b, _c, shapes = two_lists(path if form == "before" else None)
    if form == "after":                             # B's state is kept in the file, A's only since B's next stroke
        bpy.ops.wm.save_as_mainfile(filepath=path)
        stroke(b, 3, [])
        H.enter(b, "OBJECT")
        shapes.append(co(b))
        datarec.finish_operation("Object Mode")
    persistence.drain_journal_writer()
    np.save(path + ".npy", np.array(shapes))
    os.kill(os.getpid(), signal.SIGTERM if os.name == "nt" else signal.SIGKILL)


def crash(form):
    """The file of a Blender that was killed (child)."""
    path, exe = os.path.join(tempfile.mkdtemp(), "killed.blend"), bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python", os.path.abspath(__file__), "--"] if exe else [sys.executable, os.path.abspath(__file__)]
    subprocess.run([*cmd, "child", form, path], timeout=100)
    return path


def killed(form):
    path = crash(form)
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    bpy.ops.wm.open_mainfile(filepath=path)
    shapes, bad = list(np.load(path + ".npy")), {}
    steps = [len([e for e in runtime.history_of(bpy.data.objects[n]).entries if e.meta.get("kind") != "DATA"]) for n in "AB"]
    assert sum(steps) == len(shapes) - 1, f"steps of the mesh that came back: {steps}, strokes made: {len(shapes) - 1}"
    for n in "BAB":
        bad[n] = bad.get(n, []) + walk(bpy.data.objects[n], shapes)
    assert not any(bad.values()), f"(asked, stopped at, mesh off by) {bad}"


def test_14_a_half_written_note_costs_only_itself():
    """Killed while the note beside A's first stroke was written: B's stroke before it comes back, and its slider
    shows only shapes the mesh had."""
    path = crash("before")
    record, shapes = persistence.journal_path(path), list(np.load(path + ".npy"))
    with open(record, "rb") as f:
        whole = f.read()
    with open(path, "rb") as f:
        blend = f.read()
    with open(record, "rb") as f:
        start, end, head = next((r[0], r[1], len(r[3])) for r in journal._scan(f, len(whole), True) if b'"made_on"' in r[3])
    fixed, bad = journal._HEAD.size, {}
    cuts = [1, fixed - 1, fixed, fixed + head // 2, fixed + head, end - start - 1]
    for n in (*cuts, end - start):                  # the last one: all of the note, and nothing of the stroke
        H.fresh()
        SETTINGS.crash_recovery = "INTERRUPTED"
        for name, data in ((path, blend), (record, whole[:start + n])):
            with open(name, "wb") as f:
                f.write(data)
        bpy.ops.wm.open_mainfile(filepath=path)
        a, b = (bpy.data.objects[x] for x in "AB")
        steps = [len([e for e in getattr(runtime.history_of(o), "entries", ()) if e.meta.get("kind") != "DATA"]) for o in (a, b)]
        seen = walk(b, shapes[:2]), off(b, shapes[1:2])
        if steps != [0, 1] or seen != ([], 0):
            bad[n] = steps, seen
    assert not bad, f"bytes of the note -> steps of A and B, B's slider: {bad}"


def test_13_kept_states_are_packed_once():
    """The same bytes while nothing kept changed; new ones when a kept state changed in place."""
    a, b, _c, _shapes = two_lists()
    blob = runtime.own_to_bytes()
    h, uid = runtime.history_of(b), runtime.obj_uid(b)
    assert runtime._kept(uid), "the test needs a kept state"
    assert runtime.own_to_bytes() is blob, "packed again, and nothing had changed"
    was = runtime.own_state(uid)
    runtime.walk_own(h, h.cursor - 1)
    assert runtime.own_state(uid) is was, "the test needs a state changed in place"
    again = runtime.own_to_bytes()
    runtime._OWN_BLOB[:] = None, None
    assert again != blob and again == runtime.own_to_bytes(), "the file would get the state of before"
    if runtime.packer is not None:
        runtime.packer.drain(5)


def test_3_after_a_crash():
    killed("after")


def test_4_after_a_crash():
    killed("before")


def without_hindsight(code):
    """The file of two_lists, changed and saved by a Blender without Hindsight, opened again: A, B, C, the shapes."""
    _a, _b, c, shapes = two_lists()
    path, exe = os.path.join(tempfile.mkdtemp(), "other.blend"), bpy.app.binary_path
    bpy.ops.wm.save_as_mainfile(filepath=path)
    with open(path + ".py", "w") as f:
        f.write(f"import bpy\nbpy.ops.wm.open_mainfile(filepath={path!r})\nD = bpy.data\n{code}\n"
                f"bpy.ops.wm.save_as_mainfile(filepath={path!r})\n")
    subprocess.run([*([exe, "-b", "--factory-startup", "--python"] if exe else [sys.executable]), path + ".py"], timeout=100)
    was = co(c)
    bpy.ops.wm.open_mainfile(filepath=path)
    return *(bpy.data.objects[n] for n in "ABC"), shapes, was


def test_10_the_mesh_was_renamed():
    """Its old name is another mesh's now, with as many points."""
    a, b, c, shapes, was = without_hindsight("m = D.objects['A'].data; n = m.name; m.name = 'X'; D.objects['C'].data.name = n")
    assert a.data == b.data != c.data and a.data.name == "X", "the test needs a renamed mesh"
    bad = walk(b, shapes), walk(a, shapes)
    assert not off(c, [was]), "the kept state went onto another mesh"
    assert not any(bad), f"(asked, stopped at, mesh off by) {bad}"


def test_11_the_mesh_was_purged():
    """A and B use another mesh with its name and as many points: it stays as it is."""
    a, b, c, _shapes, was = without_hindsight(
        "m = D.objects['A'].data; n = m.name; o = D.objects['C'].data.copy(); o.pop('_hindsight_uid', None)\n"
        "o.vertices[0].co.x += 5; D.objects['A'].data = D.objects['B'].data = o; D.meshes.remove(m); o.name = n")
    mesh = co(b)
    assert a.data == b.data != c.data and off(b, [was]) > 4, "the test needs another mesh"
    assert runtime.own_state(runtime.obj_uid(b)) is None, "the kept state was taken for another mesh's"
    h = runtime.history_of(b)
    runtime._goto_history(h, 0, True)
    runtime._goto_history(h, len(h.entries), True)
    assert not off(b, [mesh]) and not off(c, [was]), "the kept state went onto another mesh"


def session(clicks, users=2, other=False, to=None, wrong=("never", "stopped")):
    """A session of test_bl_shared_random, cut down to its fewest actions. to: where its slider click goes."""
    import tests.test_bl_shared_random as R         # here: it changes the recorder's waiting time
    with R.same_ids():
        s = R.Session(random.Random(1), False, True, users, other)
        goto = s.goto
        s.goto = lambda act, pos: goto(act, to if act == "slider" else pos)
        found = s.run([tuple(c.split()) for c in clicks.split(", ")])
    assert not set(wrong) & set(found), found


def test_6_a_step_beside_which_nothing_is_noted():
    """Seed 51: two objects' steps in one history; the state of one is the other's edit, and nothing is noted there."""
    session("move C, delete A, stroke B 4, edit C, slider C", users=3, to=7)


def test_7_what_is_written_is_what_was_checked():
    """Seed 49: a step's difference was put on another user's state, which the step wasn't made against."""
    session("stroke B 4, join A B, copy B, delete B, slider C", to=4)


def test_8_no_step_for_the_mesh_it_was_linked_to():
    """G2: Ctrl+L crossed forward; the other mesh's object took the state of the mesh that was left."""
    session("stroke B, link B Z, start B, ends B, sweep", other=True, wrong=("never", "two", "stopped"))


def test_9_a_recovered_step_goes_with_the_deleted_object():
    """Seed 3: a step that came back after a crash was crossed while its object was joined away; the object came back
    without it, and the step was undone from a shape it wasn't made against."""
    session("stroke C 4, crash B, join A Z, slider B", users=3, other=True, to=4)


def test_12_global_history_after_opening_and_a_delete():
    """Two strokes on the copy, saved, opened, the original deleted, Global history: the slider stopped with an error."""
    from tests import test_bl_shared_random as R
    with R.same_ids():
        found = R.Session(random.Random(1), False, True, 2, True).run(
            [("stroke", "B", "2"), ("reopen", "A", None), ("delete", "A", None), ("sweep", None, None)])
    found.pop("two", None)              # one step too many: #499
    assert not found, found


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[-2:])
    for t in (test_1_first_object_deleted, test_2_linked_to_another_mesh, test_2_with_the_newest_stroke,
              test_2_kept_onto_a_recorded_mesh, test_2_newest_onto_a_recorded_mesh,
              test_3_a_stroke_on_the_older_one_after_opening, test_4_kept_states_are_saved, test_3_after_a_crash, test_4_after_a_crash, test_10_the_mesh_was_renamed, test_11_the_mesh_was_purged, test_5_global_moves_the_others,
              test_6_a_step_beside_which_nothing_is_noted, test_7_what_is_written_is_what_was_checked,
              test_8_no_step_for_the_mesh_it_was_linked_to, test_9_a_recovered_step_goes_with_the_deleted_object, test_12_global_history_after_opening_and_a_delete,
              test_13_kept_states_are_packed_once, test_14_a_half_written_note_costs_only_itself):
        H.run(t)
