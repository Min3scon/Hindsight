"""#308, #312: nobody loses steps or sculpting without choosing it. Resuming a paused recording (or saving while it is
paused) in the middle of the history keeps the paused work and every later step; Clear history and Delete earlier steps
ask first, with what goes, and don't ask when nothing goes."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import tempfile
from types import SimpleNamespace
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import datarec, guard, joinsep, morph, persistence, prefs, runtime, ui_menu
from hindsight.core import globaltl, persist

C = bpy.context


def kept_and_back(h, seqs, after=1):
    """The history holds the steps it had, by id and in order, then one "Back to step N", then `after` new steps."""
    got = [(e.seq, globaltl.back_number(e) is not None) for e in h.entries]
    assert [q for q, _ in got[:len(seqs)]] == list(seqs), ("an older step is gone", seqs, got)
    assert [b for _, b in got[len(seqs):]] == [True] + [False] * after, ("not one Back and then the new ones", len(seqs), got)


def paused_in_the_middle(steps, at, work=True):
    """An object with `steps` recorded strokes, put at step `at` and paused; with work, one stroke made while paused.
    Returns the object, its history and the mesh at every position."""
    H.fresh()
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(steps):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    runtime.goto(C, at)
    runtime.turn_off(C, ob)
    if work:
        H.fake_stroke(ob, 500, n=60)
        assert runtime.commit(ob) is None, "paused: not recorded"
        states.append(H.snapshot(ob))
    return ob, runtime.history_of(ob), states


def everything_is_there(ob, h, states):
    H.assert_same(H.snapshot(ob), states[-1], "the mesh stays as it was sculpted while paused")
    assert len(h.entries) == len(states) - 1, f"{len(h.entries)} steps, expected {len(states) - 1}"
    assert h.cursor == len(h.entries) and h.entries[-1].load().label == "Changes While Off"
    for i in [*range(len(states) - 1, -1, -1), len(states) - 1]:
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def test_resume_with_many_later_steps():
    ob, h, states = paused_in_the_middle(20, 5)
    runtime.turn_on(C, ob)
    everything_is_there(ob, h, states)


def test_resume_with_a_few_later_steps():
    ob, h, states = paused_in_the_middle(4, 1)
    runtime.turn_on(C, ob)
    everything_is_there(ob, h, states)


def test_resume_after_ctrl_z_while_paused():
    ob, h, states = paused_in_the_middle(4, 1)
    runtime._NATIVE_PENDING.update(runtime._STATES)      # what Blender's undo leaves (_after_native_undo)
    runtime.turn_on(C, ob)
    everything_is_there(ob, h, states)


def test_resume_with_nothing_changed():
    ob, h, states = paused_in_the_middle(4, 1, work=False)
    runtime.turn_on(C, ob)
    assert (h.cursor, len(h.entries)) == (1, 4), (h.cursor, len(h.entries))
    H.assert_same(H.snapshot(ob), states[1])


def back_and_sculpt(steps, at, save=False, again=1):
    """`steps` strokes, the slider to `at`, then `again` strokes with the default preferences: every one is a step, no
    later step goes, and every position shows what it showed."""
    H.fresh()
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(steps):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    if save:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "many.blend"))
    runtime.goto(C, at)
    for s in range(again):
        H.fake_stroke(ob, 700 + s, n=60)
        done = H.snapshot(ob)
        step = runtime.commit(ob)
        H.assert_same(H.snapshot(ob), done, "the stroke stays on the mesh")
        assert step is not None, "the stroke is recorded"
        states.append(done)
    H.went_back(steps, at, after=again)
    states.insert(steps + 1, states[at])
    for i in [*range(len(states) - 1, -1, -1), len(states) - 1]:
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def test_sculpt_after_going_back_over_many_steps():
    back_and_sculpt(25, 1)


def test_sculpt_after_going_back_over_exactly_ten_steps():
    back_and_sculpt(11, 1, again=2)


def test_sculpt_after_going_back_to_the_start_and_a_save():
    back_and_sculpt(21, 0, save=True, again=3)


def test_sculpt_after_going_back_over_many_steps_with_global_history():
    H.fresh()
    C.scene.hindsight.use_global = True
    obs = [H.make_mesh(400, name=n) for n in ("A", "B")]
    states = [[H.snapshot(o) for o in obs]]
    for s in range(24):
        ob = obs[s // 12]
        if s % 12 == 0:
            H.enter(obs[0], "OBJECT")
            H.enter(ob, "SCULPT")
        H.fake_stroke(ob, s, n=40)
        assert runtime.commit(ob) is not None
        states.append([H.snapshot(o) for o in obs])
    runtime.goto(C, 1)
    H.enter(obs[0], "SCULPT")
    H.fake_stroke(obs[0], 700, n=40)
    done = [H.snapshot(o) for o in obs]
    assert runtime.commit(obs[0]) is not None, "the stroke is recorded"
    count = runtime.scrub_info(C)["len"]
    assert count >= 25 and runtime.scrub_info(C)["pos"] == count, runtime.scrub_info(C)
    for i, want in [*enumerate(states), (count, done), (3, states[3]), (count, done)]:
        runtime.goto(C, i)
        for o, w in zip(obs, want):
            H.assert_same(H.snapshot(o), w, f"position {i}, {o.name}")


def short_of_memory(h, how="raise"):
    """The way to the end of h can't be played. Returns what makes it work again."""
    def no(*a, **k):
        raise (ValueError if how == "value" else MemoryError)("planted")
    name = "cross" if how == "cross" else "goto"
    setattr(h, name, (lambda *a, **k: 0) if how == "cross" else no)
    return lambda: vars(h).pop(name, None)


def timer(n):
    for _ in range(n):
        for dirty in (runtime._DIRTY, datarec._DIRTY):
            dirty.update(dict.fromkeys(dirty, 0.0))
        runtime._tick_once()
        datarec.tick()


def far_and_short(how, use_global, way, after=3):
    """A far stroke on A while the way to the end can't be played, noticed by `way`; then memory is back."""
    guard.reset()
    a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
    if not use_global:
        C.scene.hindsight.use_global = False
        runtime.goto(C, 1)
        H.fake_stroke(a, 900, n=40)
    h, n = runtime.history_of(a), len(runtime.history_of(a).entries)
    seqs = [e.seq for e in h.entries]
    runtime._DIRTY[runtime.obj_uid(a)] = 0.0
    told, tell = [], runtime.tell
    runtime.tell = lambda why, *x, **k: told.append(why)
    again = short_of_memory(h, how)
    try:
        way(a)
    finally:
        again()
        runtime.tell = tell
    what = f"{how}, global {use_global}"
    assert not guard.failed(), (what, "the recorder is off", guard.failed())
    assert told.count(runtime.PUT_BACK_TEXT) == 1, (what, told)
    assert [e.seq for e in h.entries] == seqs and not h.waits, (what, len(h.entries), n, h.waits)
    a = bpy.data.objects["A"]
    shapes = [H.snapshot(a)]
    h.enabled = True                    # turn_off is one of the ways
    for i in range(after):
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 300 + i, n=40)
        shapes.append(H.snapshot(a))
        runtime._DIRTY[runtime.obj_uid(a)] = 0.0
        timer(2)
        kept_and_back(runtime.history_of(a), seqs, i + 1)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_far_"), "after.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    timer(2)
    a = bpy.data.objects["A"]
    kept_and_back(runtime.history_of(a), seqs, after)
    places = []
    for i in range(runtime.scrub_info(C)["len"] + 1):
        runtime.goto(C, i)
        places.append(H.snapshot(a))
    for i, x in enumerate(shapes):      # the Back place shows A as it was put back, then each stroke has its place
        H.assert_same(places[i - len(shapes)], x, f"{what}, shape {i}")


def test_far_stroke_is_put_back_by_the_timer():
    for how in ("cross", "raise", "value"):
        for use_global in (False, True):
            for ticks in (1, 30):
                far_and_short(how, use_global, lambda a: timer(ticks))


def test_far_stroke_is_put_back_for_every_caller():
    def off(a):
        runtime.turn_off(C, a)

    def brush(a):
        runtime.history_of(a).morph_target = 0
        morph.begin(a)
        morph.end(a)

    def visit(a):
        H.enter(a, "OBJECT")
        runtime.check_mode_transition()

    def save(a):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_far_"), "far.blend"))
    for way in (off, brush, visit, save, lambda a: runtime.commit(a)):
        far_and_short("raise", False, way)


def test_only_the_far_stroke_is_put_back():
    """Another object's change that waits, a stroke or a script's, is recorded all the same, and nothing older goes."""
    for what in ("stroke", "move", "shape", "both"):
        a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
        ha, hb = (runtime.history_of(o) for o in (a, b))
        if what != "stroke":
            H.enter(b, "OBJECT")
            H.enter(a, "OBJECT")
            for o in (a, b):
                datarec.set_tracked(o, True)
            timer(2)
        runtime.goto(C, 1)
        timer(2)
        was, na = H.snapshot(a), [e.seq for e in ha.entries]
        first, nb = (H.snapshot(b), b.location.x), [e.seq for e in hb.entries]
        if what == "stroke":
            H.fake_stroke(b, 902, n=40)
        if what in ("move", "both"):
            b.location.x += 5
        if what in ("shape", "both"):
            b.data.vertices[5].co.z += 2
            b.data.update()
        C.view_layer.update()
        if what == "stroke":
            runtime._DIRTY[runtime.obj_uid(b)] = 0.0
        made = H.snapshot(b), b.location.x
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 901, n=40)
        again, told, tell = short_of_memory(ha), [], runtime.tell
        runtime.tell = lambda why, *x, **k: told.append(why)
        try:
            assert runtime.commit(a) is None, what
        finally:
            runtime.tell = tell
            again()
        assert told == ["The later steps can't be played right now, so your last change was put back. "
                        "Close something and make it again"], (what, told)
        if what == "stroke":                 # B is in Object Mode by now: the timer leaves its mesh alone
            assert runtime.obj_uid(b) in runtime._DIRTY, "it still waits"
            assert runtime.commit(b) is not None
        timer(3)
        H.assert_same(H.snapshot(a), was, what)
        assert [e.seq for e in ha.entries][:len(na)] == na, what      # B's change went to the end, A as on screen with it
        new = [e.seq for e in hb.entries if e.seq not in nb]
        assert len(new) == 2, (what, len(new))
        kept_and_back(hb, nb)
        H.assert_same(H.snapshot(b), made[0], what)
        assert b.location.x == made[1], what
        end = runtime.scrub_info(C)["len"]
        for at, (shape, x) in ((1, first), (end - 1, first), (end, made)):
            runtime.goto(C, at)
            H.assert_same(H.snapshot(a), was, (what, at, "A"))
            H.assert_same(H.snapshot(b), shape, (what, at))
            assert b.location.x == x, (what, at, b.location.x)


def test_sculpt_after_going_back_when_memory_is_short():
    """The later steps can't be played right now: the stroke is put back, and with memory back the next is the last step."""
    H.fresh()
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(12):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    runtime.goto(C, 1)
    h, was = runtime.history_of(ob), H.snapshot(ob)
    seqs = [e.seq for e in h.entries]
    H.fake_stroke(ob, 700, n=60)
    again = short_of_memory(h)
    assert runtime.commit(ob) is None
    again()
    H.assert_same(H.snapshot(ob), was, "the stroke is put back")
    assert (h.cursor, [e.seq for e in h.entries], h.waits) == (1, seqs, False), (h.cursor, len(h.entries), h.waits)
    H.fake_stroke(ob, 700, n=60)
    done = H.snapshot(ob)
    assert runtime.commit(ob) is not None
    assert (h.cursor, h.waits) == (14, False), (h.cursor, h.waits)
    kept_and_back(h, seqs)
    H.went_back(12, 1)
    for i, want in enumerate([*states, states[1], done]):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), want, f"place {i}")


def many_then_back(name="Cube"):
    """12 strokes, the slider to 1, a stroke that is not recorded yet."""
    ob = H.make_mesh(1500, name=name)
    H.enter(ob, "SCULPT")
    for s in range(12):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
    last = H.snapshot(ob)
    runtime.goto(C, 1)
    H.fake_stroke(ob, 700, n=60)
    return ob, runtime.history_of(ob), last


def test_the_status_bar_says_the_later_steps_are_kept():
    """The person reads that the later steps are kept, and the step has the name of the stroke."""
    H.fresh()
    ob, h, _last = many_then_back()
    said, was = [], runtime.flash_status
    runtime.flash_status = lambda text, *a, **k: said.append(text)
    try:
        assert runtime.commit(ob, label="Clay Strips") is not None
    finally:
        runtime.flash_status = was
    assert any("The later steps are kept" in t and "not at the end" not in t for t in said), said
    assert h.entries[-1].meta.get("label") == "Clay Strips", h.entries[-1].meta


def test_a_history_that_is_off_stays_where_it_is():
    """Global history, the other object's recording is off with later steps ahead: a stroke here leaves it alone."""
    H.fresh()
    C.scene.hindsight.use_global = True
    off, h_off, _last = many_then_back("Off")
    with runtime.suspended():
        H.enter(off, "OBJECT")
    h_off.enabled = False
    at, shown = h_off.cursor, H.snapshot(off)
    ob = H.make_mesh(1500, name="On")
    H.enter(ob, "SCULPT")
    for s in range(12):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
    h = runtime.history_of(ob)
    h.goto(1, {h.uid: runtime.ensure_state(ob)})
    with runtime.suspended():
        runtime._write_body(runtime.ensure_state(ob).mesh_id, {d.key for d in h.step(1).deltas})
    H.fake_stroke(ob, 700, n=60)
    assert runtime.commit(ob) is not None
    assert (h.cursor, len(h.entries)) == (14, 14), (h.cursor, len(h.entries))
    assert (h_off.cursor, len(h_off.entries), h_off.waits) == (at, 12, False), (h_off.cursor, h_off.waits)
    H.assert_same(H.snapshot(off), shown, "the object whose recording is off")
    C.scene.hindsight.use_global = False
    H.went_back(12, 1)


def test_steps_that_wait_still_wait_after_a_save():
    """Memory is short for the stroke and for the save: the file says from where the steps wait."""
    H.fresh()
    ob, h, _last = many_then_back()
    h.waits = h.entries[h.cursor]           # as after a crash

    def short(*a, **k):
        raise MemoryError("planted")
    h.goto = short
    try:
        runtime.commit(ob)
        raise AssertionError("the planted fault was not reached")
    except MemoryError:
        assert persist._hist_doc(h).get("waits") == 1, "the file does not say that they wait"
    finally:
        del h.goto


def test_a_stroke_far_back_is_one_place_in_global_history():
    """Four objects, back at place 2, a stroke on A: one new place, with the others as they were on screen; one Ctrl+Z takes
    all of it back, and every place shows what it showed before, also after save and open."""
    H.fresh()
    C.scene.hindsight.use_global = True
    names = "ABCD"
    for n in names:
        H.make_mesh(300, name=n)
    shown = [{n: H.snapshot(bpy.data.objects[n]) for n in names}]

    def stroke(n, seed):
        ob = bpy.data.objects[n]
        if ob.mode != "SCULPT" or C.view_layer.objects.active != ob:
            H.enter(ob, "SCULPT")
        H.fake_stroke(ob, seed, n=40)
        assert runtime.commit(ob, label="Sculpt") is not None
        shown.append({n: H.snapshot(bpy.data.objects[n]) for n in names})
    for i in range(13):
        stroke("A", i)
        for n in "BCD" if i in (4, 6) else "":
            stroke(n, 50 + i)
    assert runtime.scrub_info(C)["len"] == 19
    own = {n: len(runtime.history_of(bpy.data.objects[n]).entries) for n in names}
    runtime.goto(C, 2)
    stroke("A", 900)
    H.went_back(19, 2)
    shown.insert(20, shown[2])
    assert all(H.snapshot(bpy.data.objects[n])[k].tobytes() == v.tobytes() for n in "BCD" for k, v in shown[2][n].items())

    def check(where):
        info = runtime.scrub_info(C)
        assert info["len"] == 21, (where, info)
        for i in [*range(21, -1, -1), *range(22)]:
            runtime.goto(C, i)
            for n in names:
                H.assert_same(H.snapshot(bpy.data.objects[n]), shown[i][n], f"{where}, place {i}, {n}")
        assert runtime.step_list(C)[0][:2] == (21, "Sculpt"), runtime.step_list(C)[0]
    assert (info := runtime.scrub_info(C))["pos"] == info["len"] == 21, info
    last = {n: runtime.history_of(bpy.data.objects[n]).entries[-1].meta["label"] for n in names}
    assert last == {"A": "Sculpt", **dict.fromkeys("BCD", "Back to step 2")}, last
    assert all(len(runtime.history_of(bpy.data.objects[n]).entries) == own[n] + 1 + (n == "A") for n in names)
    for back, place in ((-1, 20), (1, 21)):         # one Ctrl+Z, one redo
        assert runtime.step(C, back) and runtime.scrub_info(C)["pos"] == place
        for n in names:
            H.assert_same(H.snapshot(bpy.data.objects[n]), shown[place][n], f"after {back}, {n}")
    check("now")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "global.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    check("after save and open")


def test_a_recorded_scene_with_later_steps_goes_along():
    """Global history and Record everything: the later steps move B and change the scene. A stroke on A far back is one
    place, nothing more comes at the next look, and every place shows the scene and B as they were."""
    H.fresh()
    C.scene.hindsight.use_global = True
    a, b = (H.make_mesh(300, name=n) for n in "AB")
    for x in (a, b, C.scene):
        datarec.set_tracked(x, True)
    datarec.commit()

    def shot():
        return C.scene.frame_end, tuple(bpy.data.objects["B"].location), H.snapshot(bpy.data.objects["A"])
    shown = [shot()]

    def stroke(seed):
        ob = bpy.data.objects["A"]
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, seed, n=40)
        done = shot()
        assert runtime.commit(ob, label="Sculpt") is not None
        shown.append(done)
    for i in range(12):
        stroke(i)
        if i in (4, 7):
            H.enter(a, "OBJECT")
            b.location.x += 1
            datarec.commit("Move", uids={runtime.obj_uid(b)})
            shown.append(shot())
            C.scene.frame_end += 10
            datarec.commit("Frames", uids={datarec.idmap.uid_of(C.scene)})
            shown.append(shot())
    end = len(shown) - 1
    assert runtime.scrub_info(C)["len"] == end == 16, (runtime.scrub_info(C), end)
    runtime.goto(C, 2)
    stroke(900)
    assert runtime.scrub_info(C)["len"] == end + 2, runtime.scrub_info(C)
    datarec.commit()
    assert runtime.scrub_info(C)["len"] == end + 2, ("a step nobody made", runtime.scrub_info(C))
    H.went_back(end, 2)
    shown.insert(end + 1, shown[2])
    end += 1
    for i in [*range(end + 1, -1, -1), *range(end + 2)]:
        runtime.goto(C, i)
        now = shot()
        assert now[:2] == shown[i][:2], (i, now[:2], shown[i][:2])
        H.assert_same(now[2], shown[i][2], f"place {i}, A")


def far_back_with_b(edit_b):
    """Global history: A has 12 strokes, B two steps between them (edit_b(B, 0 and 1)); the slider to 1."""
    H.fresh()
    C.scene.hindsight.use_global = True
    a, b = (H.make_mesh(300, name=n) for n in "AB")
    shown = [[H.snapshot(o) for o in (a, b)]]
    for i in range(12):
        for ob, change in [(a, lambda: H.fake_stroke(a, i, n=40)), *([(b, lambda: edit_b(b, i - 4))] if i in (4, 5) else [])]:
            H.enter(ob, "SCULPT")
            change()
            assert runtime.commit(ob, label="Sculpt") is not None
            shown.append([H.snapshot(o) for o in (a, b)])
    runtime.goto(C, 1)
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 900, n=40)
    shown.append([H.snapshot(o) for o in (a, b)])
    return a, b, shown


def test_an_object_that_ends_as_it_is_on_screen_gets_no_step():
    """B's later steps lead back to the shape it has at the place: the stroke on A makes no step on B."""
    def there_and_back(b, k):
        if k == 0:
            H.fake_stroke(b, 50, n=40)
        else:
            b.data.vertices.foreach_set("co", start)
            b.data.update()
    make = H.make_mesh
    start = [c for v in make(300, name="Start").data.vertices for c in v.co]
    a, b, shown = far_back_with_b(there_and_back)
    assert runtime.commit(a, label="Sculpt") is not None
    h = runtime.history_of(b)
    assert (h.cursor, len(h.entries), h.waits) == (3, 3, False), (h.cursor, len(h.entries), h.waits)      # its two and "Back to step 1"
    H.went_back(14, 1)
    shown.insert(15, shown[1])
    for i in [*range(16, -1, -1), *range(17)]:
        runtime.goto(C, i)
        for o, w in zip((a, b), shown[i]):
            H.assert_same(H.snapshot(o), w, f"place {i}, {o.name}")


def test_another_object_with_a_step_that_cannot_be_read():
    """B's later steps can't be played: the stroke on A is recorded, B stays as it is on screen with all its steps, they
    wait, and the log says it."""
    a, b, shown = far_back_with_b(lambda b, k: H.fake_stroke(b, 50 + k, n=40))
    h, said, was, flash, shown_text = runtime.history_of(b), [], runtime.log.error_once, runtime.flash_status, []

    def no(*_a, **_k):
        raise ValueError("planted: damaged")
    h.goto, runtime.log.error_once = no, lambda key, text, *_a: said.append(text)
    runtime.flash_status = lambda text, *_a, **_k: shown_text.append(text)
    try:
        assert runtime.commit(a, label="Sculpt") is not None, "the stroke on A is recorded"
    finally:
        del h.goto
        runtime.log.error_once, runtime.flash_status = was, flash
    at = runtime.scrub_info(C)
    assert at["pos"] < at["len"], at
    assert len(shown_text) == 1 and "slider is not at the end" in shown_text[0] and "'B'" in shown_text[0], shown_text
    assert any("could not play the steps of" in t and "B" in t for t in said), said
    assert (h.cursor, len(h.entries)) == (0, 2) and h.waits, (h.cursor, len(h.entries), h.waits)
    for o, w in zip((a, b), shown[-1]):
        H.assert_same(H.snapshot(o), w, f"on screen, {o.name}")
    C.scene.hindsight.use_global = False
    H.went_back(12, 1)


def cleared_while_steps_wait(short):
    """Steps ahead wait (memory was short for a stroke, or a crash was just before), then Clear: strokes are recorded."""
    H.fresh()
    ob, h, _last = many_then_back()
    if short:
        again = short_of_memory(h)
        assert runtime.commit(ob) is None
        again()
    else:
        h.waits = h.stuck = h.entries[h.cursor]     # what opening after a crash leaves (_leave_as_saved)
        assert h.waits, "nothing waits: proves nothing"
    runtime.reset_history(C, ob)
    assert not h.waits and h.stuck is None, (h.waits, h.stuck)
    for i in range(4):
        H.fake_stroke(ob, i, n=60)
        assert runtime.commit(ob) is not None and len(h.entries) == h.cursor == i + 1, (i, h)


def test_clear_while_memory_is_short():
    cleared_while_steps_wait(True)


def test_clear_while_steps_wait_after_a_crash():
    cleared_while_steps_wait(False)


def test_save_while_paused():
    ob, h, states = paused_in_the_middle(4, 1)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "paused.blend"))
    assert not h.enabled, "still paused"
    everything_is_there(ob, h, states)


def click(name):
    """What a click on a button does: invoke where there is one, else execute. Returns the question asked, or None."""
    cls = getattr(ui_menu, name)
    op = SimpleNamespace(report=lambda *a: None)
    op.execute = lambda context: cls.execute(op, context)
    asked, real = [], ui_menu._confirm
    ui_menu._confirm = lambda op, context, event, message: asked.append(message) or {'CANCELLED'}
    try:
        (cls.invoke(op, C, None) if hasattr(cls, "invoke") else cls.execute(op, C))
    finally:
        ui_menu._confirm = real
    return asked[0] if asked else None


def three_steps():
    H.fresh()
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    for s in range(3):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
    return runtime.history_of(ob)


def test_clear_history_asks():
    h = three_steps()
    asked = click("HINDSIGHT_OT_reset_history")
    assert len(h.entries) == 3, "one click, and the steps are gone"
    assert asked == "Delete 3 steps of Cube? This can't be undone.", asked
    assert bpy.ops.hindsight.reset_history() == {'FINISHED'} and not h.entries
    assert click("HINDSIGHT_OT_reset_history") is None, "nothing to lose, no question"


def test_delete_earlier_steps_asks():
    h = three_steps()
    runtime.goto(C, 1)
    asked = click("HINDSIGHT_OT_delete_past")
    assert len(h.entries) == 3, "one click, and the step is gone"
    assert asked == "Delete 1 earlier step of Cube? This can't be undone.", asked
    assert bpy.ops.hindsight.delete_past() == {'FINISHED'} and (h.cursor, len(h.entries)) == (0, 2)
    assert click("HINDSIGHT_OT_delete_past") is None, "nothing to lose, no question"


def test_every_kind_of_history_goes_back_with_a_far_stroke():
    """Global history and Record everything: each kind of object moves in the later steps, and so do the values of the
    world, the material and the scene. A stroke on A far back is one place, and every place shows all of them as seen."""
    D = bpy.data
    kinds = {"MESH": lambda: D.meshes.new("k"), "CURVE": lambda: D.curves.new("k", "CURVE"),
             "SURFACE": lambda: D.curves.new("k", "SURFACE"), "FONT": lambda: D.curves.new("k", "FONT"),
             "META": lambda: D.metaballs.new("k"), "ARMATURE": lambda: D.armatures.new("k"),
             "LATTICE": lambda: D.lattices.new("k"), "EMPTY": lambda: None, "LIGHT": lambda: D.lights.new("k", "POINT"),
             "CAMERA": lambda: D.cameras.new("k"), "SPEAKER": lambda: D.speakers.new("k"),
             "LIGHT_PROBE": lambda: D.lightprobes.new("k", "SPHERE"), "VOLUME": lambda: D.volumes.new("k"),
             "CURVES": lambda: D.hair_curves.new("k"), "POINTCLOUD": lambda: D.pointclouds.new("k")}
    H.fresh()
    C.scene.hindsight.use_global = True
    a = H.make_mesh(300, name="A")
    for k, make in kinds.items():
        C.scene.collection.objects.link(D.objects.new(k, make()))
        assert D.objects[k].type == k, (k, D.objects[k].type)
    C.scene.world = C.scene.world or D.worlds.new("W")
    a.data.materials.append(D.materials.new("M"))
    for x in (*D.objects, C.scene):
        datarec.set_tracked(x, True)
    datarec.commit()

    def shot():
        r = {k: D.objects[k].location.x if k in D.objects else None for k in (*kinds, "late")}
        return {**r, "energy": D.objects["LIGHT"].data.energy, "lens": D.objects["CAMERA"].data.lens,
                "text": D.objects["FONT"].data.body, "world": tuple(C.scene.world.color),
                "material": tuple(D.materials["M"].diffuse_color), "scene": C.scene.frame_end}
    shown = [shot()]

    def stroke(seed):
        H.enter(a, "SCULPT")
        H.fake_stroke(a, seed, n=40)
        want = shot()
        assert runtime.commit(a, label="Sculpt") is not None
        assert shot() == want
        shown.append(want)
    for i in range(12):
        stroke(i)
        if i in (4, 7):
            H.enter(a, "OBJECT")
            if i == 4:      # one that isn't there yet at the place of the stroke, and has later steps of its own
                C.scene.collection.objects.link(D.objects.new("late", D.lights.new("late", "POINT")))
                datarec.commit()
                shown.append(shot())
            for k in (*kinds, "late"):
                D.objects[k].location.x += 1
            D.objects["LIGHT"].data.energy += 5
            D.objects["CAMERA"].data.lens += 5
            D.objects["FONT"].data.body += "x"
            C.scene.world.color[0] += 0.25
            D.materials["M"].diffuse_color[0] -= 0.25
            C.scene.frame_end += 10
            C.view_layer.update()
            datarec.commit("Move")
            n = runtime.scrub_info(C)["len"]
            shown += [None] * (n - len(shown)) + [shot()]       # operations without a group: only the last place is known
    end = len(shown) - 1
    runtime.goto(C, 2)
    stroke(900)
    datarec.commit()
    H.went_back(end, 2)
    H.went_back(end, 2, look=shot)
    shown.insert(end + 1, shown[2])
    end += 1
    for i in [*range(end + 1, -1, -1), *range(end + 2)]:
        runtime.goto(C, i)
        now = shot()
        assert shown[i] is None or now == shown[i], (i, {k: (now[k], v) for k, v in shown[i].items() if now[k] != v})


def test_back_stays_with_the_stroke_it_belongs_to():
    """A far stroke on A, one place back, another change (a stroke, a move, a join): the first one stays, and B's "Back" with
    it. Each place shows what it showed."""
    def stroke(a, b):
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 901, n=40)
        assert runtime.commit(a, label="Sculpt") is not None

    def move(a, b):
        H.enter(a, "OBJECT")
        datarec.set_tracked(a, True)
        a.location.x += 5
        bpy.context.view_layer.update()
        assert datarec.commit("Move"), "nothing recorded: proves nothing"

    def join(a, b):
        H.enter(a, "OBJECT")
        c = H.make_mesh(300, name="C")
        for o in (a, b, c):
            o.select_set(o is not b)
        C.view_layer.objects.active = a
        assert joinsep.join_with_history(C), "not joined: proves nothing"

    for change in (stroke, move, join):
        a, b, shown = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
        assert runtime.commit(a, label="Sculpt") is not None
        shown.insert(-1, shown[1])          # "Back to step 1", then the far stroke
        end, hists = runtime.scrub_info(C)["len"], [runtime.history_of(o) for o in (a, b)]
        assert len(shown) == end + 1, (len(shown), end)
        had = [[e.seq for e in h.entries] for h in hists]
        assert (hists[1].entries[-1].meta.get("extra") or {}).get("back") == 1, "B has no Back to step 1"
        runtime.step(C, -1)
        change(a, b)
        shown[end + 1:] = [shown[end - 1], [H.snapshot(o) for o in (a, b)]]
        assert [[e.seq for e in h.entries][:len(w)] for h, w in zip(hists, had)] == had, change
        info = runtime.scrub_info(C)
        assert info["pos"] == info["len"] == end + 2, (change, info)
        for i, want in reversed(list(enumerate(shown))):
            runtime.goto(C, i)
            for o, w in zip((a, b), want):
                H.assert_same(H.snapshot(o), w, f"{change.__name__}, place {i}, {o.name}")


def test_a_morph_target_on_a_back_step_stays():
    a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
    assert runtime.commit(a, label="Sculpt") is not None
    hb = runtime.history_of(b)
    C.scene.hindsight.use_global = False
    H.enter(b, "SCULPT")
    runtime.set_morph_target(C)
    assert hb.morph_target == len(hb.entries) == 3, (hb.morph_target, len(hb.entries))
    C.scene.hindsight.use_global = True
    runtime.step(C, -1)
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 901, n=40)
    assert runtime.commit(a, label="Sculpt") is not None
    assert len(hb.entries) >= 3 and hb.morph_target == 3, (len(hb.entries), hb.morph_target)


def test_a_deleted_object_that_cannot_be_played_does_not_stop_a_far_stroke():
    a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
    ha, hb = (runtime.history_of(o) for o in (a, b))
    bpy.data.objects.remove(b)
    C.view_layer.update()
    again = short_of_memory(hb, "value")
    try:
        assert runtime.commit(a, label="Sculpt") is not None, "the stroke on A is recorded"
    finally:
        again()
    assert (len(ha.entries), len(hb.entries), bool(hb.waits), hb.enabled) == (14, 2, True, True), (len(ha.entries), len(hb.entries), hb.waits, hb.enabled)


def test_steps_that_waited_before_a_put_back_still_wait():
    """B's steps wait since a far stroke that could not play them. After a put-back on A they do: a stroke on B cuts none."""
    a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
    ha, hb = (runtime.history_of(o) for o in (a, b))
    again = short_of_memory(hb, "value")
    assert runtime.commit(a, label="Sculpt") is not None
    runtime.goto(C, 1)
    again()
    seqs = [e.seq for e in hb.entries]
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 901, n=40)
    again = short_of_memory(ha)
    try:
        assert runtime.commit(a) is None
    finally:
        again()
    H.enter(b, "SCULPT")
    H.fake_stroke(b, 902, n=40)
    runtime._DIRTY[runtime.obj_uid(b)] = 0.0
    timer(2)
    kept_and_back(hb, seqs)


def test_a_stroke_after_an_applied_modifier_is_one_step():
    """An applied Remesh among the later steps: the new step holds the mesh and the values, and one Ctrl+Z takes it back."""
    H.fresh()
    ob = H.make_mesh(400)
    datarec.set_tracked(ob, True)
    datarec.commit()
    for i in range(13):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, i, n=40)
        runtime.commit(ob, label="Stroke")
        if i == 5:
            H.enter(ob, "OBJECT")
            m = ob.modifiers.new("R", "REMESH")
            m.mode, m.octree_depth = "SMOOTH", 4
            bpy.ops.object.modifier_apply(modifier="R")
            assert datarec.commit("Apply"), "nothing recorded: proves nothing"
    h = runtime.history_of(ob)
    n, last, seqs = len(h.entries), H.snapshot(ob), [e.seq for e in h.entries]
    runtime.goto(bpy.context, 1)
    first = H.snapshot(ob)
    H.fake_stroke(ob, 90, n=40)
    now = H.snapshot(ob)
    runtime.commit(ob, label="Stroke")
    kept_and_back(h, seqs)
    H.went_back(n, 1)
    for pos, want in ((1, first), (n, last), (n + 1, first), (n + 2, now)):
        runtime.goto(bpy.context, pos)
        H.assert_same(H.snapshot(ob), want, pos)


def test_a_history_without_members_does_not_stop_a_far_stroke():
    a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
    runtime.history_of(b).members[:] = []
    seqs = [e.seq for e in runtime.history_of(a).entries]
    assert runtime.commit(a, label="Sculpt") is not None
    kept_and_back(runtime.history_of(a), seqs)
    H.went_back(len(seqs), 1)


def after_a_crash(names, act, closed=False):
    """Save, act(), and the file is opened again without a save: every history has the steps it had. Returns the objects.
    closed: not a crash, a person closed it without saving: every saved step is there, and no step nobody made (#670)."""
    path = os.path.join(tempfile.mkdtemp(prefix="hs_cut_"), "cut.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    saved = {n: [e.seq for e in runtime.history_of(bpy.data.objects[n]).entries] for n in names}
    act()
    want = {n: [e.seq for e in runtime.history_of(bpy.data.objects[n]).entries] for n in names}
    with contextlib.nullcontext() if closed else mock.patch.object(persistence, "_left", lambda: None):
        bpy.ops.wm.open_mainfile(filepath=path)
    timer(2)
    got = {n: [e.seq for e in runtime.history_of(bpy.data.objects[n]).entries] for n in names}
    if closed:
        assert all(got[n][:len(saved[n])] == saved[n] and set(got[n]) <= {*saved[n], *want[n]} for n in names), (got, saved, want)
    else:
        assert got == want, (got, want)
    return [bpy.data.objects[n] for n in names]


def test_a_crash_after_a_far_stroke_was_put_back():
    """B's "Back" was written to the journal before A couldn't be played: it is taken out there too, and nothing waits."""
    a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
    again = short_of_memory(runtime.history_of(a))
    assert runtime.commit(a, label="Sculpt") is None

    def act():
        H.fake_stroke(a, 901, n=40)
        assert runtime.commit(a, label="Sculpt") is None
        again()
        assert not [x for x in runtime._REG.all() if x.waits], "a history still waits"
    after_a_crash("AB", act)


def test_a_crash_after_back_stayed_with_its_stroke():
    for closed in (False, True):
        a, b, _ = far_back_with_b(lambda b, k: H.fake_stroke(b, 60 + k, n=40))
        runtime.goto(C, 1)                      # what far_back_with_b changed is recorded: a save while it is not would do that
        runtime.commit(a)
        runtime.goto(C, 1)

        def act():
            for ob, at in ((a, 1), (a, runtime.scrub_info(C)["len"])):
                runtime.goto(C, at)
                H.enter(ob, "SCULPT")
                H.fake_stroke(ob, 910 + at, n=40)
                assert runtime.commit(ob, label="Sculpt") is not None
            assert runtime.history_of(b).entries[-1].meta["label"] == "Back to step 16", "no Back: proves nothing"
            while runtime.history_of(b).future_count() == 0:
                runtime.step(C, -1)
            had = [e.seq for e in runtime.history_of(b).entries]
            H.enter(a, "SCULPT")
            H.fake_stroke(a, 990, n=40)
            assert runtime.commit(a, label="Sculpt") is not None
            assert [e.seq for e in runtime.history_of(b).entries][:len(had)] == had
        after_a_crash("AB", act, closed)


def test_a_crash_after_a_stroke_behind_an_applied_modifier():
    """The step that holds the mesh and the values is written after the two it replaces are cut."""
    H.fresh()
    ob = H.make_mesh(400, name="A")
    datarec.set_tracked(ob, True)
    datarec.commit()
    for i in range(13):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, i, n=40)
        runtime.commit(ob, label="Stroke")
        if i == 5:
            H.enter(ob, "OBJECT")
            m = ob.modifiers.new("R", "REMESH")
            m.mode, m.octree_depth = "SMOOTH", 4
            bpy.ops.object.modifier_apply(modifier="R")
            assert datarec.commit("Apply"), "nothing recorded: proves nothing"
    seqs = [e.seq for e in runtime.history_of(ob).entries]
    runtime.goto(C, 1)
    now, first = [], H.snapshot(ob)

    def act():
        H.fake_stroke(ob, 90, n=40)
        now.append(H.snapshot(ob))
        runtime.commit(ob, label="Stroke")
        kept_and_back(runtime.history_of(ob), seqs)
    ob, = after_a_crash("A", act)
    H.enter(ob, "SCULPT")
    for i, want in ((1, first), (len(seqs) + 1, first), (len(seqs) + 2, now[0])):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), want, f"place {i} after the crash")


def test_another_object_that_was_played_already_is_as_on_screen():
    """B is at its end in memory when recording it fails: its shape and values are read again, and B's next stroke is right."""
    def edit_b(b, k):
        if k:
            c = H.make_mesh(300, name="C")          # played after B: it only waits when B fails
            H.enter(c, "SCULPT")
            H.fake_stroke(c, 70, n=40)
            assert runtime.commit(c, label="Sculpt") is not None
            H.enter(b, "SCULPT")
            b.location.x += 2
            assert datarec.commit("Move"), "nothing recorded: proves nothing"
        else:
            datarec.set_tracked(b, True)
            datarec.commit()
        H.fake_stroke(b, 60 + k, n=40)
    a, b, _ = far_back_with_b(edit_b)
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    n, shape, place, real = (len(ha.entries), len(hb.entries)), H.snapshot(b), tuple(b.location), datarec.catch_up
    failed = []

    def catch_up(ob, *x, **k):
        if ob == b:
            failed.append(hb.cursor)
            raise MemoryError("planted")
        return real(ob, *x, **k)
    datarec.catch_up = catch_up
    try:
        assert runtime.commit(a, label="Sculpt") is None
    finally:
        datarec.catch_up = real
    assert failed and failed[0] == n[1] + 1, "B was not at its end, its new Back to step: proves nothing"
    assert not [x for x in runtime._REG.all() if x.waits], "a history still waits"
    timer(3)
    assert (len(ha.entries), len(hb.entries)) == n, ("a step nobody made", len(ha.entries), len(hb.entries), n)
    H.assert_same(H.snapshot(b), shape, "B on screen")
    H.enter(b, "SCULPT")
    H.fake_stroke(b, 902, n=40)
    want = H.snapshot(b)
    assert runtime.commit(b, label="Sculpt") is not None
    end = runtime.scrub_info(C)["len"]
    for i, w in ((1, shape), (end, want)):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(b), w, f"B, place {i} of {end}")
        assert tuple(b.location) == place, (tuple(b.location), place)


def test_shared_data_with_its_first_user_switched_off_and_on_again():
    """#780: A and B use one light, A is switched off, B changes it (a step), A is switched on again: no step nobody
    made, and Global shows at every place the value it had there."""
    D, C = bpy.data, bpy.context
    H.fresh()
    d = D.lights.new("X", "POINT")
    d.energy = 3.0
    for x in "AB":
        C.scene.collection.objects.link(D.objects.new(x, d))
    for x in "AB":
        datarec.set_tracked(D.objects[x], True)
    C.view_layer.objects.active = D.objects["B"]

    def settle(label):
        C.view_layer.update()
        datarec.finish_operation(label)
        runtime._tick_once()
        datarec.tick()
        return sum(len(h.entries) for h in runtime.reg().all())
    settle("Look")
    d.energy = 7.0
    n = settle("Set")
    assert n == 1, f"{n} steps after the first change"
    datarec.set_tracked(D.objects["A"], False)
    settle("Off")
    d.energy = 11.0
    n = settle("Set")
    assert n == 2, f"{n} steps after the second change"
    datarec.set_tracked(D.objects["A"], True)
    n = settle("Look")
    runtime.set_global(C, True)
    runtime.global_goto(C, 2)
    assert (n, d.energy) == (2, 11.0), f"{n} steps for 2 changes, place 2 shows {d.energy}, it was 11"


def test_changes_of_shared_data_by_hand_are_steps_of_the_right_object():
    """#780: A is renamed and the camera A, B and C share is changed; B is active and the voxel size of the mesh it
    shares with A is changed (Blender tells nobody); a linked duplicate that comes first by name is made of B; only the
    objects are recorded and their Grease Pencil's property is changed: each change is one step, Back brings it back."""
    D, C = bpy.data, bpy.context

    def settle(label="Set"):
        C.view_layer.update()
        datarec.finish_operation(label)
        runtime._tick_once()
        datarec.tick()
        return sum(len(h.entries) for h in runtime.reg().all())

    def build(make, names, active):
        H.fresh()
        d = make()
        for x in names:
            C.scene.collection.objects.link(D.objects.new(x, d))
        C.view_layer.update()
        C.view_layer.objects.active = D.objects[active]
        for x in names:
            datarec.set_tracked(D.objects[x], True)
        settle("Look")
        return d
    d = build(lambda: D.cameras.new("X"), "ABC", "A")
    d.lens = 60.0
    settle()
    D.objects["A"].name = "Z"
    n = settle("Rename")
    d.lens = 70.0
    assert settle() == n + 1, "renamed: the change of the camera is no step"
    C.view_layer.objects.active = D.objects["B"]
    runtime.goto(C, 0)
    assert d.lens == 60.0, ("renamed", d.lens)

    d = build(lambda: D.meshes.new("X"), "AB", "B")
    n = settle("Look")
    d.remesh_voxel_size = 0.5
    assert settle() == n + 1, "the voxel size changed on the second user is no step"

    d = build(lambda: D.meshes.new("X"), "B", "B")
    for v in (0.5, 0.25):
        d.remesh_voxel_size = v
        settle()
    o = D.objects.new("A", d)
    C.scene.collection.objects.link(o)
    datarec.set_tracked(o, True)
    n = settle("Duplicate Linked")
    d.remesh_voxel_size = 0.75
    assert settle() == n + 1, "duplicated: the change of the mesh is no step"
    runtime.goto(C, n)
    assert d.remesh_voxel_size == 0.25, ("duplicated: B's own Back", d.remesh_voxel_size)

    d = build(lambda: getattr(D, "grease_pencils_v3", D.grease_pencils).new("X"), "AB", "A")
    d["k"] = 1
    n = settle()
    d["k"] = 2
    assert settle() == n + 1, "only the objects are recorded: the Grease Pencil's property is no step"


def test_a_custom_property_of_a_shared_grease_pencil_is_one_step():
    """#780: two objects use one Grease Pencil: its own history records the property, not an object too."""
    D, C = bpy.data, bpy.context
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    d = getattr(D, "grease_pencils_v3", D.grease_pencils).new("X")
    d["k"] = 1
    for x in "AB":
        C.scene.collection.objects.link(D.objects.new(x, d))
    C.view_layer.objects.active = D.objects["B"]
    datarec.set_file_tracked(True)
    datarec.finish_operation("Look")
    n = sum(len(h.entries) for h in runtime.reg().all())
    d["k"] = 2
    C.view_layer.update()
    datarec.finish_operation("Set")
    m = sum(len(h.entries) for h in runtime.reg().all())
    assert m == n + 1, f"{m - n} steps for one change"


def test_a_change_of_data_two_objects_use_is_one_step():
    """#780: a light, a camera, ... two objects use: each change is one step, own and Global Back bring the value
    back, also when the object that records it is hidden, renamed or deleted; no step nobody made."""
    D, C = bpy.data, bpy.context
    kinds = {"light": (lambda: D.lights.new("X", "POINT"), "energy", (3.0, 7.0)),
             "camera": (lambda: D.cameras.new("X"), "lens", (20.0, 90.0)),
             "speaker": (lambda: D.speakers.new("X"), "volume", (0.5, 0.25)),
             "probe": (lambda: D.lightprobes.new("X", "SPHERE"), "clip_end", (9.0, 5.0)),
             "curve": (lambda: D.curves.new("X", "CURVE"), "bevel_depth", (0.5, 0.25)),
             "surface": (lambda: D.curves.new("X", "SURFACE"), "resolution_u", (5, 7)),
             "text": (lambda: D.curves.new("X", "FONT"), "size", (2.0, 3.0)),
             "metaball": (lambda: D.metaballs.new("X"), "threshold", (0.5, 0.25)),
             "lattice": (lambda: D.lattices.new("X"), "interpolation_type_u", ("KEY_LINEAR", "KEY_CARDINAL")),
             "armature": (lambda: D.armatures.new("X"), "display_type", ("STICK", "WIRE")),
             "volume": (lambda: D.volumes.new("X"), "velocity_scale", (0.5, 0.25)),
             "point cloud": (lambda: D.pointclouds.new("X"), '["k"]', (1, 2)),
             "hair curves": (lambda: D.hair_curves.new("X"), "surface_uv_map", ("a", "b")),
             "grease pencil": (lambda: getattr(D, "grease_pencils_v3", D.grease_pencils).new("X"), "stroke_depth_order", ("3D", "2D")),
             "mesh": (lambda: D.meshes.new("X"), "remesh_voxel_size", (0.5, 0.25))}

    def total():
        return sum(len(h.entries) for h in runtime.reg().all())

    def settle(label=None):
        C.view_layer.update()
        if label:
            datarec.finish_operation(label)
        runtime._tick_once()
        datarec.tick()

    def build(make, prop, first, n):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        d = make()
        put(d, prop, first)
        for x in "ABC"[:n]:
            C.scene.collection.objects.link(D.objects.new(x, d))
        C.view_layer.objects.active = D.objects["B"]
        datarec.set_file_tracked(True)
        settle()

    def put(d, prop, v):
        if prop[0] == "[":
            d["k"] = v
        else:
            setattr(d, prop, v)

    def value():
        return d_["k"] if (d_ := D.objects["B"].data) and prop[0] == "[" else getattr(d_, prop)
    for kind, (make, prop, (one, two)) in kinds.items():
        for glob in (False, True):
            build(make, prop, one, 2)
            put(D.objects["B"].data, prop, two)
            n = total()
            settle("Set")
            assert total() == n + 1, (kind, glob, total() - n)
            if glob:
                runtime.set_global(C, True)
            C.view_layer.objects.active = D.objects["A"]
            (runtime.global_goto if glob else runtime.goto)(C, 0)
            assert value() == one, (kind, glob, value())
            n = total()
            settle("Look")
            assert total() == n, (kind, glob, "a step nobody made")
    for how in ("hidden", "renamed", "deleted"):
        build(*kinds["light"][:2], 3.0, 3)
        if how == "hidden":
            D.objects["A"].hide_viewport = True
        elif how == "renamed":
            D.objects["B"].name = "0"
        else:
            D.objects.remove(D.objects["A"])
        settle(how)
        n = total()
        D.objects["C"].data.energy = 7.0
        C.view_layer.update()
        datarec.tick(True)
        assert total() == n + 1, (how, total() - n)


def test_first_change_of_a_shared_material_is_a_step():
    """Two materials, each used by two objects: the first change after the button or after opening the file is a step,
    and Back gives the value the file had."""
    def rough():
        return round(bpy.data.materials["M1"].roughness, 4)
    for how in ("button", "open"):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        for i in range(4):
            me = bpy.data.meshes.new(f"O{i}")
            me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
            me.materials.append(bpy.data.materials.get(f"M{i // 2}") or bpy.data.materials.new(f"M{i // 2}"))
            bpy.context.scene.collection.objects.link(bpy.data.objects.new(f"O{i}", me))
        if how == "button":
            datarec.set_file_tracked(True)
        else:
            f = os.path.join(tempfile.mkdtemp(), "x.blend")
            bpy.ops.wm.save_as_mainfile(filepath=f)
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            bpy.ops.wm.open_mainfile(filepath=f)
        bpy.context.view_layer.update()
        datarec.tick()
        was = rough()
        for v in (0.1, 0.9):
            bpy.data.materials["M1"].roughness = v
            bpy.context.view_layer.update()
            steps = datarec.finish_operation("Roughness")
            assert len(steps) == 1, (how, v, len(steps))
        ob = bpy.data.objects["O2"]
        bpy.context.view_layer.objects.active = ob
        assert len(runtime.history_of(ob).entries) == 2, how
        runtime.goto(bpy.context, 0)
        assert rough() == was, (how, rough(), was)


def test_a_shared_material_changed_while_off_is_taken_in():
    """One of two objects that share a material has a history and is switched off; the material changes, then the whole
    file is switched on: that history takes the change in, whichever of the two comes first by name."""
    for a, b in (("cube", "Sphere"), ("Cube", "Sphere"), ("Sphere", "Cube")):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        m = bpy.data.materials.new("M")
        for n in (a, b):
            me = bpy.data.meshes.new(n)
            me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
            me.materials.append(m)
            bpy.context.scene.collection.objects.link(bpy.data.objects.new(n, me))
        ob = bpy.data.objects[a]
        bpy.context.view_layer.objects.active = ob
        datarec.set_tracked(ob, True)
        m.roughness = 0.3
        bpy.context.view_layer.update()
        assert len(datarec.finish_operation("Roughness")) == 1, a
        datarec.set_tracked(ob, False)
        m.roughness = 0.77
        bpy.context.view_layer.update()
        datarec.set_file_tracked(True)
        h = runtime.history_of(ob)
        assert [h.step(i).label for i in range(len(h.entries))] == ["Roughness", datarec.CHANGES_WHILE_OFF], a
        for at, want in ((1, 0.3), (2, 0.77)):
            runtime.goto(bpy.context, at)
            assert round(bpy.data.materials["M"].roughness, 4) == want, (a, at)


def _two_recorded_one_after_the_other(a, b, kind):
    """Two objects share a mesh and its material; each is recorded alone for one change (0.1, then 0.3) and off again.
    Gives put(value), get(), and what each place of each history showed."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    m, me = bpy.data.materials.new("M"), bpy.data.meshes.new("X")
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    me.materials.append(m)
    for n in (a, b):
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(n, me))

    def put(v):
        if kind == "mesh":
            bpy.data.meshes["X"].vertices[0].co.x = v
            bpy.data.meshes["X"].update()
        else:
            bpy.data.materials["M"].roughness = v
        bpy.context.view_layer.update()

    def get():
        return round(bpy.data.meshes["X"].vertices[0].co.x if kind == "mesh" else bpy.data.materials["M"].roughness, 3)
    was = {}
    for n, v in ((a, 0.1), (b, 0.3)):
        ob = bpy.data.objects[n]
        bpy.context.view_layer.objects.active = ob
        datarec.set_tracked(ob, True)
        put(v)
        assert len(datarec.finish_operation("Change")) == 1, (n, kind)
        was[n] = _shown(ob, get)
        datarec.set_tracked(ob, False)
    return put, get, was


def _shown(ob, get):
    """What get() gives at every place of ob's history; back at the place it was."""
    bpy.context.view_layer.objects.active = ob
    h = runtime.history_of(ob)
    at, out = h.cursor, []
    for i in range(len(h.entries) + 1):
        runtime.goto(bpy.context, i)
        out.append(get())
    runtime.goto(bpy.context, at)
    return out


def test_a_shared_change_two_recorded_is_taken_in_once():
    """Two objects share a material, and both have a history. What changed on it while both were off is one step in
    all once the whole file is switched on, whichever of the two went on first."""
    for a, b in (("A", "B"), ("cube", "Sphere"), ("Sphere", "cube")):
        put, get, was = _two_recorded_one_after_the_other(a, b, "material")
        put(0.77)
        datarec.set_file_tracked(True)
        took = [h.step(i).label for h in runtime.reg().all() for i in range(len(h.entries))]
        assert took.count(datarec.CHANGES_WHILE_OFF) == 1, (a, b, took)


def test_a_shared_mesh_two_recorded_keeps_its_places():
    """Two objects share a mesh, and both have a history. After the mesh changed while both were off, each place of
    both lists shows the mesh as it was then, and the change is one step in one list; the file on at once, or one by one."""
    def steps():
        return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
    for a, b in (("A", "B"), ("B", "A"), ("cube", "Sphere"), ("Sphere", "cube")):
        for how in ("file", (a, b), (b, a)):
            put, get, was = _two_recorded_one_after_the_other(a, b, "mesh")
            assert was == {a: [0.0, 0.1], b: [0.1, 0.3]}, was
            old = steps()
            put(0.77)
            if how == "file":
                datarec.set_file_tracked(True)
            else:
                for n in how:
                    datarec.set_tracked(bpy.data.objects[n], True)
            assert old < steps() and len(steps()) == len(old) + 1, (a, b, how, len(old), len(steps()))
            now = [_shown(bpy.data.objects[n], get) for n in (a, b)]
            assert now in ([[0.0, 0.3, 0.77], [0.1, 0.77]], [[0.0, 0.77], [0.1, 0.3, 0.77]]), (a, b, how, now)


def test_next_change_of_a_shared_action_is_one_step():
    """Two objects play one action and share a material; only one has a history, and the action changes while that is
    off. Once the whole file is switched on, the action's next change is one step, whichever records it now."""
    for a, b in (("A", "B"), ("cube", "Sphere"), ("Sphere", "cube")):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        m = bpy.data.materials.new("M")
        for n in (a, b):
            me = bpy.data.meshes.new(n)
            me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
            me.materials.append(m)
            bpy.context.scene.collection.objects.link(bpy.data.objects.new(n, me))
        first, ob = bpy.data.objects[a], bpy.data.objects[b]
        first.keyframe_insert("location", index=0, frame=1)
        act = first.animation_data.action
        ob.animation_data_create().action = act
        if hasattr(act, "slots"):
            ob.animation_data.action_slot = act.slots[0]
        fc = act.layers[0].strips[0].channelbags[0].fcurves[0] if hasattr(act, "layers") else act.fcurves[0]

        def put(v):
            fc.keyframe_points[0].co.y = v
            act.update_tag()
            bpy.context.view_layer.update()
        bpy.context.view_layer.objects.active = ob
        datarec.set_tracked(ob, True)
        put(0.3)
        assert len(datarec.finish_operation("Key")) == 1, b
        datarec.set_tracked(ob, False)
        put(0.77)
        datarec.set_file_tracked(True)
        assert runtime.history_of(ob).step(1).label == datarec.CHANGES_WHILE_OFF, b
        put(0.55)
        assert len(datarec.finish_operation("Key")) == 1, (a, b)


def test_a_shared_group_and_particles_changed_while_off_are_taken_in():
    """Two objects use one node group (each in its own material) or one particle settings; one of them has a history,
    and the value changes while that is off. The whole file switched on: one step takes it in, the next change is one."""
    for kind in ("group", "particles"):
        for a, b in (("A", "B"), ("cube", "Sphere"), ("Sphere", "cube")):
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            g = bpy.data.node_groups.new("G", "ShaderNodeTree")
            g.nodes.new("ShaderNodeValue").name = "V"
            for n in (a, b):
                me = bpy.data.meshes.new(n)
                me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
                ob = bpy.data.objects.new(n, me)
                bpy.context.scene.collection.objects.link(ob)
                if kind == "group":
                    m = bpy.data.materials.new(n)
                    m.use_nodes = True
                    m.node_tree.nodes.new("ShaderNodeGroup").node_tree = g
                    me.materials.append(m)
                else:
                    ob.modifiers.new("P", "PARTICLE_SYSTEM")
                    if n == a:
                        ps = ob.particle_systems[0].settings
                    ob.particle_systems[0].settings = ps

            def put(v):
                if kind == "group":
                    g.nodes["V"].outputs[0].default_value = v
                else:
                    ps.normal_factor = v
                bpy.context.view_layer.update()
            ob = bpy.data.objects[b]
            bpy.context.view_layer.objects.active = ob
            datarec.set_tracked(ob, True)
            put(0.3)
            assert len(datarec.finish_operation("Change")) == 1, (kind, b)
            datarec.set_tracked(ob, False)
            put(0.77)
            datarec.set_file_tracked(True)
            h = runtime.history_of(ob)
            took = [h.step(i).label for i in range(len(h.entries))]
            assert took == ["Change", datarec.CHANGES_WHILE_OFF], (kind, a, b, took)
            put(0.55)
            assert len(datarec.finish_operation("Change")) == 1, (kind, a, b)


if __name__ == "__main__":
    for t in (test_resume_with_many_later_steps, test_resume_with_a_few_later_steps, test_resume_after_ctrl_z_while_paused,
              test_resume_with_nothing_changed, test_save_while_paused, test_clear_history_asks,
              test_delete_earlier_steps_asks, test_sculpt_after_going_back_over_many_steps,
              test_sculpt_after_going_back_over_exactly_ten_steps, test_sculpt_after_going_back_to_the_start_and_a_save,
              test_sculpt_after_going_back_over_many_steps_with_global_history,
              test_sculpt_after_going_back_when_memory_is_short, test_the_status_bar_says_the_later_steps_are_kept,
              test_a_history_that_is_off_stays_where_it_is, test_steps_that_wait_still_wait_after_a_save,
              test_a_stroke_far_back_is_one_place_in_global_history, test_clear_while_memory_is_short,
              test_clear_while_steps_wait_after_a_crash, test_a_recorded_scene_with_later_steps_goes_along,
              test_an_object_that_ends_as_it_is_on_screen_gets_no_step,
              test_another_object_with_a_step_that_cannot_be_read,
              test_every_kind_of_history_goes_back_with_a_far_stroke,
              test_back_stays_with_the_stroke_it_belongs_to,
              test_a_stroke_after_an_applied_modifier_is_one_step,
              test_a_history_without_members_does_not_stop_a_far_stroke, test_far_stroke_is_put_back_by_the_timer,
              test_far_stroke_is_put_back_for_every_caller, test_only_the_far_stroke_is_put_back,
              test_a_crash_after_a_far_stroke_was_put_back,
              test_a_crash_after_back_stayed_with_its_stroke,
              test_a_crash_after_a_stroke_behind_an_applied_modifier,
              test_another_object_that_was_played_already_is_as_on_screen,
              test_a_morph_target_on_a_back_step_stays,
              test_a_deleted_object_that_cannot_be_played_does_not_stop_a_far_stroke,
              test_steps_that_waited_before_a_put_back_still_wait,
              test_first_change_of_a_shared_material_is_a_step,
              test_a_shared_material_changed_while_off_is_taken_in,
              test_a_shared_change_two_recorded_is_taken_in_once,
              test_a_shared_mesh_two_recorded_keeps_its_places,
              test_next_change_of_a_shared_action_is_one_step,
              test_a_shared_group_and_particles_changed_while_off_are_taken_in,
              test_a_change_of_data_two_objects_use_is_one_step,
              test_shared_data_with_its_first_user_switched_off_and_on_again,
              test_a_custom_property_of_a_shared_grease_pencil_is_one_step,
              test_changes_of_shared_data_by_hand_are_steps_of_the_right_object):
        H.run(t)
    H.finish()
