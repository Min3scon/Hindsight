"""#654: memory that is short for a moment while a changed file is opened puts no step out of reach. The history waits, the
person is told, and the next look (or the next opening) compares again."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from contextlib import contextmanager
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core.history import Entry, History
from tests.test_bl_no_silent_loss_outside import reopen, saved, walls
from tests.test_bl_outside_backup import NAME, setup
from tests.test_bl_outside_change_cases import stroke, without_hindsight

C = bpy.context
SHORT = runtime.LATE_TEXT.split("{")[0]


@contextmanager
def short(times=1, owner=Entry, name="load", when=lambda *_a: True):
    """The first `times` calls of owner.name find no memory."""
    real, left = getattr(owner, name), [times]

    def call(*a, **k):
        if left[0] > 0 and when(*a):
            left[0] -= 1
            raise MemoryError
        return real(*a, **k)
    with mock.patch.object(owner, name, call):
        yield left


class But:
    """thing, with other values for some of its names."""
    def __init__(self, thing, **other):
        self.__dict__.update(other, _thing=thing)

    def __getattr__(self, name):
        return getattr(self._thing, name)


def notes():
    return [t for _s, t in runtime.load_notes] + [runtime._TOLD[0]]


def changed(tag, **kw):
    path, states = saved(tag, topo=True, **kw)
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
    return path, states


def everything_in_reach(ob, h, states, what="", now=None):
    now = now or H.snapshot(ob)
    assert not walls(h) and h.reach() == (0, len(states)), (what, walls(h), h.reach(), len(states))
    for pos in range(len(states) + 1):
        runtime.goto(C, pos)
        assert h.cursor == pos, (what, pos, h.cursor, notes())
        H.assert_same(H.snapshot(ob), now if pos == len(states) else states[pos], f"{what}: position {pos}")


def test_a_step_with_no_memory_at_opening_gets_no_wall():
    """The next look is a jump, a stroke, a save, or the timer; or it is the next opening."""
    looks = {"jump": lambda ob, _p: runtime.step(C, -1), "timer": lambda ob, _p: (runtime._LOOK_AT.__setitem__(0, 0.0), runtime._tick_once()),
             "save": lambda ob, _p: bpy.ops.wm.save_mainfile(), "stroke": lambda ob, _p: stroke(ob, 7),
             "opening": lambda ob, p: reopen(p), "saved and opened": lambda ob, p: save_short(p)}
    for how, look in looks.items():
        path, states = changed("short")
        with short() as left:
            ob, h = reopen(path)
        assert left == [0]
        assert not walls(h) and len(h.entries) == len(states) - 1, (how, walls(h), len(h.entries), notes())
        assert any(SHORT in t for t in notes()), (how, notes())
        now = H.snapshot(ob)
        look(ob, path)
        ob = bpy.data.objects[NAME]
        h = runtime.history_of(ob)
        assert not any(SHORT in t for _s, t in runtime.load_notes), (how, runtime.load_notes)
        if how == "stroke":                 # a step of its own, after the one for the change made without Hindsight
            everything_in_reach(ob, h, [*states, now], how)
        else:
            everything_in_reach(ob, h, states, how, now)


def save_short(path):
    with short(99) as left:
        bpy.ops.wm.save_mainfile()
        assert not walls(runtime.history_of(bpy.data.objects[NAME])) and left[0] < 99
    reopen(path)


def test_while_it_waits_nothing_is_jumped_recorded_or_cut():
    path, states = changed("waits")
    with short(99):
        ob, h = reopen(path)
        now, n = H.snapshot(ob), len(h.entries)
        runtime._TOLD[0] = ""
        runtime.goto(C, 1)
        assert SHORT in runtime._TOLD[0] and h.cursor == n, (runtime._TOLD, h.cursor)
        H.assert_same(H.snapshot(ob), now, "the refused jump")
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 7, n=80)
        assert runtime.commit(ob) is None
        H.enter(ob, "OBJECT")
        now = H.snapshot(ob)
        assert len(h.entries) == n and not walls(h)
    runtime.commit_waiting()
    everything_in_reach(ob, h, states, "after the stroke", now)


def test_a_damaged_step_still_gets_the_wall():
    path, _states = changed("damaged")
    real = Entry.load

    def load(e):
        if e.kind == "TOPO":
            raise ValueError("damaged")
        return real(e)
    with mock.patch.object(Entry, "load", load):
        _ob, h = reopen(path)
    assert walls(h), notes()
    assert not any(SHORT in t for _s, t in runtime.load_notes), runtime.load_notes


def test_no_memory_while_a_state_is_built():
    """In numpy, or anywhere on the way: a call that finds no memory."""
    places = [(runtime.MeshState, "set_snapshot"), (runtime.meshio, "digest"), (runtime, "_observe"), (runtime, "mesh_changed"),
              (History, "cross"), (runtime, "_outside_step"), (runtime, "_blend_size")]
    for backup in (False, True):
        for owner, name in places:
            path, states = saved("built", topo=True)
            without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60), backup=backup)
            with short(1, owner, name) as left:
                ob, h = reopen(path)
            what = f"{name}, backup {backup}"
            if left[0]:
                print("not on the way:", what)
                continue
            assert not walls(h) and any(SHORT in t for t in notes()), (what, notes())
            runtime.commit_waiting()
            everything_in_reach(ob, h, states, what)


def two(tag, back):
    """Two objects with steps, both changed without Hindsight; back: saved one position back in the global history."""
    path, states = saved(tag, topo=True)
    ob, h = reopen(path)
    other = H.make_mesh(300, name="Other")
    runtime.ensure_state(other, refresh=True)
    datarec.flush_pending()
    mine = [H.snapshot(other)]
    H.enter(other, "SCULPT")
    for s in (5, 6):
        H.fake_stroke(other, s, n=40)
        runtime.commit(other)
        mine.append(H.snapshot(other))
    H.enter(other, "OBJECT")
    runtime.set_global(C, back is not None)
    if back:
        runtime.goto(C, len(runtime._groups(runtime._visible_uids())) - back)
    bpy.ops.wm.save_mainfile()

    def change(ob):
        H.fake_stroke(ob, 92, n=60)
        H.fake_stroke(bpy.data.objects["Other"], 93, n=30)
    without_hindsight(path, change, backup=True)
    return path, states, mine


def test_only_the_object_that_was_hit_waits():
    for back in (None, 0, 1, 2):
        path, _s, _m = two("two", back)
        reopen(path)
        want = ends()                       # as it is with memory enough
        for at in range(1, 5):
            for owner, name in ((runtime.meshio, "digest"), (runtime, "mesh_changed"), (runtime, "_play_alone"), (Entry, "load")):
                setup()
                count = [0]

                def nth(*_a, count=count, at=at):
                    count[0] += 1
                    return count[0] == at
                with short(1, owner, name, nth) as left:
                    reopen(path)
                if left[0]:
                    continue
                what = (back, at, name)
                hists = [runtime.history_of(bpy.data.objects[n]) for n in (NAME, "Other")]
                late = [bool(h.late) for h in hists]
                assert not any(map(walls, hists)), (what, notes())
                if not back:
                    assert late.count(True) <= 1, (what, late)
                runtime.commit_waiting()
                assert ends() == want, (what, late, ends(), want)


def test_the_timer_waits_for_a_move_and_says_it_once():
    path, states = changed("timer")
    with short(10 ** 9), mock.patch.object(runtime.log, "warn") as warn:
        ob, h = reopen(path)
        for _ in range(5):
            runtime._LOOK_AT[0] = runtime._TOLD[1] = 0.0
            runtime._tick_once()
        assert h.late and runtime._LOOK_AT[0] >= runtime.time.monotonic() + 4
        assert not [c for c in warn.call_args_list if SHORT in str(c)], warn.call_args_list      # the opening said it
    runtime._tick_once()
    assert h.late                           # not at every tick
    runtime._LOOK_AT[0] = 0.0
    for owner, name in ((datarec, "_operation_running"), (runtime, "stroke_running")):
        with mock.patch.object(owner, name, lambda *_a, **_k: True):
            runtime._tick_once()
            assert h.late, name
    with mock.patch.object(runtime, "bpy", But(bpy, app=But(bpy.app, is_job_running=lambda t: t == "RENDER"))):
        runtime.look_again(timer=True)
        assert h.late, "render"
    runtime._tick_once()
    everything_in_reach(ob, h, states)


def test_a_stroke_that_becomes_part_of_the_step_is_told():
    path, states = changed("told")
    with short(10 ** 9):
        ob, h = reopen(path)
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 7, n=80)
        runtime._TOLD[:] = "", 0.0, False
        assert runtime.commit(ob) is None and runtime._TOLD[0] == runtime.LATE_TEXT.format(name=NAME), runtime._TOLD
    H.enter(ob, "OBJECT")
    runtime.commit_waiting()
    everything_in_reach(ob, h, states)


def test_no_memory_after_the_step_was_made_makes_no_second_one():
    path, states = changed("after")
    with short():
        ob, h = reopen(path)
    with short(1, runtime, "saved_prints") as left:
        runtime.look_again()
    assert left == [0]
    runtime.commit_waiting()
    everything_in_reach(ob, h, states)


def test_what_is_changed_while_it_waits_is_a_step():
    """Anything but the mesh, also where the note has no values (the file was saved before the first look at them)."""
    def new_material(ob):
        ob.data.materials.append(bpy.data.materials.new("Mine"))
    does = {"moved": (lambda ob: setattr(ob, "location", (5, 0, 0)), lambda ob: round(ob.location.x)),
            "modifier": (lambda ob: ob.modifiers.new("Mine", "BEVEL"), lambda ob: len(ob.modifiers)),
            "renamed": (lambda ob: setattr(ob, "name", "Mine"), lambda ob: ob.name),
            "material": (new_material, lambda ob: [m and m.name for m in ob.data.materials])}
    for noted in (True, False):
        for what, (do, read) in does.items():
            path, states = saved("while", topo=True)
            if noted:
                noted_values(path)
            without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
            with short(10 ** 9):
                ob, h = reopen(path)
                assert bool(h.late[runtime.obj_uid(ob)][0].get("values")) == noted
                was = read(ob)
                do(ob)
                datarec.commit(uids={runtime.obj_uid(ob)})
                assert h.late and len(h.entries) == len(states) - 1
            now, n = read(ob), len(states)
            assert now != was
            runtime.commit_waiting()
            assert len(h.entries) == n + 1, (noted, what, [e.meta["label"] for e in h.entries], notes())
            for pos in (*range(n, -1, -1), n + 1):
                runtime.goto(C, pos)
                assert h.cursor == pos and read(ob) == (now if pos > n else was), (noted, what, pos, h.cursor, read(ob), notes())
            everything_in_reach(ob, h, [*states, H.snapshot(ob)], (noted, what))


def noted_values(path):
    reopen(path)
    datarec.flush_pending()
    bpy.ops.wm.save_mainfile()


def test_deleted_while_it_waits():
    """The step that deleted it brings it back, and then it is compared: none of its steps is played onto another mesh.
    Also when the file was saved and opened in between."""
    for opened in (0, 1, 2):
        path, states = saved("gone", topo=True)
        noted_values(path)
        without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
        with short(10 ** 9):
            ob, _h = reopen(path)
            now = H.snapshot(ob)
            bpy.data.objects.remove(ob)
            C.view_layer.update()
            datarec.flush_pending()
        runtime.commit_waiting()
        assert NAME not in bpy.data.objects
        for _ in range(opened):
            bpy.ops.wm.save_mainfile()
            setup()
            bpy.ops.wm.open_mainfile(filepath=path)
            assert not any(SHORT in t for _s, t in runtime.load_notes), runtime.load_notes      # there is memory now
        runtime.set_global(C, True)             # with nothing active only this one has the deletion
        assert runtime.step(C, -1), notes()
        runtime.set_global(C, False)
        ob = C.view_layer.objects.active = bpy.data.objects[NAME]
        H.assert_same(H.snapshot(ob), now, "brought back")
        runtime.commit_waiting()
        everything_in_reach(ob, runtime.history_of(ob), states, f"brought back, opened {opened} times", now)


def test_one_of_two_linked_objects_deleted_while_it_waits():
    """The one that is left is compared at the next opening, and doesn't wait for the other to come back."""
    path, _states = saved("linked", topo=True)
    ob, _h = reopen(path)
    twin = ob.copy()
    twin.name = "Twin"
    C.collection.objects.link(twin)
    C.view_layer.update()
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 7, n=80)
    assert runtime.commit(ob) is not None
    H.enter(ob, "OBJECT")
    assert len(runtime.history_of(ob).members) == 2
    bpy.ops.wm.save_mainfile()
    without_hindsight(path, lambda o: H.fake_stroke(o, 92, n=60))
    with short(10 ** 9):
        ob, h = reopen(path)
        assert h.late
        kept = runtime.find_object(h.entries[-1].target).name       # the steps are recorded on this one
        bpy.data.objects.remove(bpy.data.objects[NAME if kept == "Twin" else "Twin"])
        C.view_layer.update()
        datarec.flush_pending()
        bpy.ops.wm.save_mainfile()
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects[kept])
    assert not h.late and h.reach() == (0, len(h.entries)), (h.late, h.reach(), notes())


def test_a_global_position_is_the_one_on_screen():
    """The steps of an object that waited are put on the Global list by the jump's own look, before the row that was clicked."""
    for back in range(4):
        path, _states, mine = two("rows", 0)
        with short(10 ** 9, runtime, "mesh_changed", lambda ob, _fp: ob.name == NAME):
            setup()
            bpy.ops.wm.open_mainfile(filepath=path)
        hs = {n: runtime.history_of(bpy.data.objects[n]) for n in (NAME, "Other")}
        n, shown = len(hs[NAME].entries), runtime.scrub_info(C)
        assert hs[NAME].late and shown["pos"] == shown["len"] == 1 + len(hs["Other"].entries), shown
        runtime.goto(C, shown["len"] - back)
        got = {k: h.cursor for k, h in hs.items()}
        assert got == {NAME: n + (not back), "Other": len(hs["Other"].entries) - back}, (back, got)
        if back in (1, 2):
            H.assert_same(H.snapshot(bpy.data.objects["Other"]), mine[3 - back], f"{back} back")
        rows = [(hid, i) for g in runtime._groups(runtime._visible_uids()) for _s, hid, i in g]
        for h in hs.values():
            assert [i for u, i in rows if u == h.uid] == list(range(len(h.entries))), (back, rows)


def test_the_slider_is_right_after_a_look_that_finds_nothing():
    path, states = saved("same", topo=True)
    with short(10 ** 9, runtime, "mesh_changed"):
        _ob, h = reopen(path)
        assert h.late
    runtime.set_global(C, True)
    before = runtime.scrub_info(C, cached=True)
    runtime.look_again()
    assert not h.late and len(h.entries) == len(states) - 1
    now = runtime.scrub_info(C, cached=True)
    assert now and now["pos"] == now["len"] == len(states) - 1, (before, now)
    runtime.set_global(C, False)


def ends():
    return {n: (h.cursor, [e.meta["label"] for e in h.entries], h.reach()) for n in (NAME, "Other")
            for h in [runtime.history_of(bpy.data.objects[n])]}


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        H.run(t)
    H.finish()
