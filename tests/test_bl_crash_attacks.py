"""#628, what a person can do while the steps of one object wait after a crash, and real crashes without any error.
Each case is a row of letters: a, b, c a stroke on A, B, C; v A moved; s save, o open again, x a second crash; z the slider to 0,
e to its end; E the error goes or comes back; m the file moved to another folder; k Delete Earlier Steps; p paused, a stroke,
on again; j B joined into A; g global history on or off; w the crash record made read-only; d a copy of A with a stroke;
h A moved in a Blender without Hindsight; t another Blender opens the same file, makes a stroke on C and is killed."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import glob
import hashlib
import pickle
import shutil
import stat
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, guard, idmap, joinsep, persistence, prefs, runtime
from hindsight.core import globaltl
from hindsight.core.history import Entry, History
from hindsight.core.types import SETTINGS
from tests import test_bl_crash_objects as T
from tests import test_bl_crash_waits as W
from tests.test_bl_no_silent_loss import kept_and_back

MOVED = """import sys, bpy
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1])
bpy.data.objects["A"].location.z += 5
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


STEP = History.step      # without a planted error


# ------------------------------------------------------------------ what is in every step
def digest():
    """{number of a step: (its object, name, everything in it)} of every step there is."""
    out = {}
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            step = STEP(h, i)
            if step is None and not (e._bc and runtime.is_wall(e._bc[0])):
                step = e.load()     # the slider can't get there, it is in the file all the same
            if step is None:        # a wall holds nothing
                out[e.seq] = (tuple(h.members), "wall", "")
                continue
            data = runtime.step_to_bytes(step, runtime.JOURNAL_CODEC, 0)
            out[e.seq] = (tuple(h.members), step.label, hashlib.sha1(data).hexdigest())
    return out


def keep(path):
    with open(path + ".digest", "wb") as fh:
        pickle.dump(digest(), fh)
    T.leave(path, {o.name: H.snapshot(o) for o in bpy.data.objects if o.type == "MESH"})


def differ(was, now, new=0):
    assert was and all(now.get(s) == d for s, d in was.items()), \
        {s: (d[1], now.get(s, ("", "GONE"))[1]) for s, d in was.items() if now.get(s) != d}
    assert len(now) == len(was) + new, (len(was), len(now), [d[1] for s, d in now.items() if s not in was])


def person(role, path):
    """After the save: strokes and moves on all three (C on A as its parent), D added, B deleted."""
    obs = [H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
    obs[2].parent = obs[0]
    runtime.set_global(bpy.context, "global" in role)
    if "alone" in role:
        for ob in obs:
            datarec.set_tracked(ob, True)
    else:
        datarec.set_file_tracked(True)
    for ob in obs:
        T.strokes(ob)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    for ob in obs:
        T.strokes(ob, 1)
        ob.location.y += 2
        T.record("Move")
        T.strokes(ob, 1)
    d = H.make_mesh(300, name="D", location=(9, 0, 0))
    if "alone" in role:
        datarec.set_tracked(d, True)
    datarec.commit("Add")
    T.strokes(d)
    bpy.data.objects.remove(obs[1])
    datarec.commit("Delete")
    keep(path)


def again(path):
    """The same file after the first crash: more of everything, then killed too."""
    T.opened(path)
    for n in [n for n in "AD" if n in bpy.data.objects]:
        T.strokes(bpy.data.objects[n], 1)
    bpy.data.objects["C"].location.x += 1
    T.record("Move")
    keep(path)


def saved_digest(path):
    with open(path + ".digest", "rb") as fh:
        return pickle.load(fh)


def test_two_real_crashes_without_an_error():
    for role in ("hard", "hard global", "hard alone"):
        with mock.patch.object(T, "__file__", os.path.abspath(__file__)):
            path = T.crash(role)
            T.opened(path)
            was = saved_digest(path)
            differ(was, digest())
            T.shapes(path, "BD" if "alone" in role else "")
            for name in ("C",) if "global" in role else "AC" if "alone" in role else "ACD":
                bpy.context.view_layer.objects.active = bpy.data.objects[name]
                runtime.goto(bpy.context, 0)
                if name in bpy.data.objects:
                    bpy.context.view_layer.objects.active = bpy.data.objects[name]
                runtime.goto(bpy.context, W.end())
            differ(was, digest())
            T.shapes(path, "BD" if "alone" in role else "")
            T.strokes(bpy.data.objects["C"], 1)
            now = digest()
            differ(was, now, 1)
            bpy.ops.wm.save_mainfile()
            T.opened(path)
            differ(now, digest())
            T.crash("again", path)
            T.opened(path)
            more = saved_digest(path)
            differ(now, more, 2 if "alone" in role else 3)
            differ(more, digest())
            T.shapes(path, "BD" if "alone" in role else "")
            print("SAY", role, len(more), "steps, all with the same content", flush=True)


# ------------------------------------------------------------------ attacks
def broken(names, at=3, reached=None):
    """Another error: step `at` of these objects can't be read, on the disk or in memory. With a list no error is raised
    (the slider stops before the step) and each time is noted there."""
    real = History.step

    def step(h, i):
        ob = runtime.find_object(h.members[0]) if h.members else None
        if i == at and ob is not None and ob.name in names:
            if reached is not None:
                return reached.append(i)
            raise ValueError("planted: unreadable")
        return real(h, i)
    return mock.patch.object(History, "step", step)


class both:
    """A can't be written, B can't be read."""
    def __init__(self, names):
        self.all = [T.failing("A"), broken("B")]

    def start(self):
        for p in self.all:
            p.start()

    def stop(self):
        for p in self.all:
            p.stop()


def attack(role, ops, plant=T.failing, bad="A"):
    first = path = W.left(role)
    error, on, out, touched, unsaved = plant(bad), True, [], set(bad), set()     # unsaved: deleted since the last save
    error.start()
    try:
        T.opened(path)
        assert any(h.waits for h in runtime.reg().all()), "nothing waits: proves nothing"
        error.stop()
        was = digest()          # what is in the steps, and not only that they are there
        error.start()
        for op in ops:
            before = W.by_object()
            cut = set()
            if op in "abcvpdj" and runtime.use_global():
                cut = {e.seq for h in runtime.reg().all() if not h.waits for e in h.entries[h.cursor:]}
            ob = bpy.data.objects["ABC"["abc".index(op)] if op in "abc" else "A"]
            if op not in "soxEmghwt":
                bpy.context.view_layer.objects.active = ob
                touched.add(ob.name)
            if op in "abc":
                T.strokes(ob, 1)
            elif op == "v":
                n = T.total()
                ob.location.y += 1
                bpy.context.view_layer.update()
                datarec.commit("Move")
                if T.total() + len(cut) <= n:
                    out.append("'v' was not recorded")
            elif op == "s":
                bpy.ops.wm.save_mainfile()
                unsaved = set()
            elif op == "o":
                T.opened(path)
            elif op in "xt":
                if op == "t":
                    with mock.patch.object(T, "__file__", os.path.abspath(__file__)), mock.patch.object(T.R, "setup", lambda: None):
                        T.crash("other", path)
                    touched.add("C")
                persistence.current_journal().flush()
                with mock.patch.object(persistence, "_left", lambda: None):
                    T.opened(path)
            elif op in "ze":
                W.slide(0 if op == "z" else W.end())
            elif op == "E":
                (error.stop if on else error.start)()
                on = not on
            elif op == "m":
                there = os.path.join(T.TMP, "moved")
                shutil.rmtree(there, ignore_errors=True)
                os.makedirs(there)
                for f in glob.glob(path[:-6] + "*"):
                    if not f.endswith((".shapes", ".saved")):
                        shutil.move(f, there)
                path = os.path.join(there, os.path.basename(path))
                T.opened(path)
            elif op == "k":
                cut = {e.seq for h in runtime.reg().all() for e in h.entries[:h.cursor]}
                assert bpy.ops.hindsight.delete_past() == {"FINISHED"}
            elif op == "p":
                runtime.turn_off(bpy.context, ob)
                ob.location.y += 1
                bpy.context.view_layer.update()
                runtime.turn_on(bpy.context, ob)
            elif op == "j":
                bpy.ops.object.select_all(action="DESELECT")
                ob.select_set(True), bpy.data.objects["B"].select_set(True)
                touched.add("B")
                assert joinsep.join_with_history(bpy.context), "not joined: proves nothing"
            elif op == "g":
                runtime.set_global(bpy.context, not runtime.use_global())
            elif op == "w":
                os.chmod(persistence.journal_path(path), stat.S_IREAD)
            elif op == "d":
                bpy.ops.object.select_all(action="DESELECT")
                ob.select_set(True)
                bpy.ops.object.duplicate()
                datarec.commit("Duplicate")
                T.strokes(bpy.context.view_layer.objects.active, 1)
            elif op == "h":
                T.plain(MOVED, path)
                T.opened(path)
            now = W.by_object()
            for m, seqs in before.items():
                here = {s for k, v in now.items() if set(m) & set(k) or op == "j" for s in v}
                if gone := set(seqs) - here - cut:
                    out.append(f"'{op}' lost {len(gone)} of {[runtime.find_object(u).name for u in m if runtime.find_object(u)]}")
            new = {s for v in now.values() for s in v} - {s for v in before.values() for s in v}
            if op == "k":
                unsaved = {s for v in before.values() for s in v} - {s for v in now.values() for s in v}
            elif op == "o":              # closed without saving: as saved, with what was deleted since (#670)
                if new != unsaved:
                    out.append(f"'o' brought back {len(new & unsaved)} of {len(unsaved)} deleted since the save")
                new, unsaved = new - unsaved, set()
            if op in "soxEgwzekm" and new:
                out.append(f"'{op}' made {len(new)}")
        if on:
            error.stop()
            on = False
        for n in "BC":
            if n not in touched and n in bpy.data.objects:
                bpy.context.view_layer.objects.active = bpy.data.objects[n]
                runtime.goto(bpy.context, W.end())
        now = digest()
        if other := [s for s in was if s in now and now[s][1:] != was[s][1:]]:
            out.append(f"{len(other)} steps have another content")
        try:
            T.shapes(first, touched)
        except AssertionError as e:
            out.append("shape " + str(e)[:80])
    finally:
        if on:
            error.stop()
        for f in glob.glob(persistence.journal_path(path) + "*"):
            os.chmod(f, stat.S_IREAD | stat.S_IWRITE)
    return "; ".join(out)


ATTACKS = [(T.failing, "A", c) for c in ("soEoa soEoEa soEoEsoa xExEa smoa smob sma wasoa wsoa kasoa skxa skoa soka pso psoa sopsoa "
                                         "gasoa sogsoa sogzgsoa dsoa sodsoa vsoa sovxa shsoa sotoa "
                                         "soxbxsoa").split()] \
    + [(broken, "A", c) for c in ("a asoa soa sosoa sobxa vxa soEoa soEa sopsoa").split()] \
    + [(both, "AB", c) for c in ("ab absoab soaxb sosoba soEoab soEoEab").split()]


def attacks(role):
    wrong = {}
    for plant, bad, ops in ATTACKS:
        name = f"{getattr(plant, '__name__', plant)} {ops}"
        try:
            said = attack(role, ops, plant, bad)
        except Exception as e:
            said = "raised " + repr(e)[:160]
        print("SAY", role, name, said or "held", flush=True)
        if said:
            wrong[name] = said
    assert not wrong, (role, wrong)


def test_what_a_person_does_while_steps_wait():
    attacks("kept")


def test_the_same_with_global_history():
    attacks("kept global")


def test_a_damaged_step_keeps_the_place_of_those_that_wait():
    """The first step of the saved ones is damaged: the place in the file counts from the start, the steps kept don't."""
    from hindsight.core import persist
    for bad, waits, want in ((0, 3, 2), (1, 3, 1), (None, 3, 3), (4, 3, 3), (3, 3, None), (0, True, None), (0, 99, None), (0, -1, None)):
        ob = H.make_mesh(8, name="W")
        T.strokes(ob, 5)
        h = runtime.history_of(ob)
        slots = list(h.entries)
        assert len(slots) == 5
        first = slots[3]
        if bad is not None:
            slots[bad] = None
        h.waits = False
        persist._put_history(runtime.reg(), h, {"cursor": 3, "waits": waits}, slots, {"damaged": []})
        assert h.waits_at() == want and (want is None or h.entries[want] is first), (bad, waits, want, h.waits_at())


def test_a_change_that_is_not_simply_recorded_is_told():
    told = runtime._TOLD
    with broken("A"):
        told[:] = "", 0.0, False
        assert not attack("kept", "soa", broken) and told[0].startswith("The steps of 'A' that came back"), told
    told[:] = "", 0.0, False
    try:
        with mock.patch.object(datarec, "_commit", side_effect=ValueError("planted")):
            datarec.commit("Move")
        assert "may not be recorded" in told[0], told
    finally:
        guard.reset()


def test_only_a_failed_recording_is_told_and_once():
    said, told = [], runtime._TOLD
    told[:] = "", 0.0, False
    try:
        with mock.patch.object(runtime.log, "warn", lambda x: said.append(x) if "may not be recorded" in x else None):
            for name, where in (("overlay", "draw"), ("morph", "stroke"), ("saving", "journal error on save")):
                guard.fail(name, ValueError("planted"), where)
            assert not said, said
            for name, where, start in (("recorder", "on_depsgraph", "Recording failed"), ("datarec", "", "Recording other data"),
                                       ("adapter:rna", "capture", "Recording transforms"),
                                       ("saving", "could not record the last change before saving", "Saving history failed")):
                for _ in range(3):
                    guard.fail(name, ValueError("planted"), where)
                assert len(said) == 1 and said.pop().startswith(start), (name, said)
                assert told[2], "never put in the status bar"
    finally:
        guard.reset()
        told[:] = "", 0.0, False


def test_a_history_without_members_does_not_stop_the_comparison():
    """A join leaves one behind; a file changed outside is still noted as it is now."""
    path = os.path.join(T.TMP, "outside.blend")
    os.makedirs(T.TMP, exist_ok=True)
    H.fresh()
    datarec.set_file_tracked(True)
    T.strokes(H.make_mesh(300, name="A"))
    bpy.ops.wm.save_as_mainfile(filepath=path)
    T.plain(MOVED, path)
    real, noted, journal = runtime._back_together, [], runtime._journal

    def back(*a):
        runtime.reg().create("left behind").members = []
        return real(*a)
    with (mock.patch.object(runtime, "_back_together", back),
          mock.patch.object(runtime, "_journal", lambda kind, d, *a: (noted.append(d), journal(kind, d, *a)))):
        T.opened(path)
    assert [d for d in noted if "file_at" in d], noted


def test_a_change_of_another_object_puts_no_wall_behind_steps_that_wait():
    path = W.left("kept global")
    with broken("A"):
        T.opened(path)
        bpy.ops.wm.save_mainfile()
        T.opened(path)
        h = runtime.history_of(bpy.data.objects["A"])
        n = len(h.entries)
        assert h.waits and h.stuck is None and runtime.use_global()
        T.strokes(bpy.data.objects["B"], 1)
        assert len(h.entries) == n and h.waits, (n, len(h.entries), h.waits)


def test_a_value_a_jump_cannot_put_back_is_told_as_it_is():
    """Nothing was being recorded, so nothing "may not be recorded": the object just didn't follow."""
    H.fresh()
    datarec.set_file_tracked(True)
    ob, told, said = H.make_mesh(300, name="A"), runtime._TOLD, []
    bpy.context.view_layer.objects.active = ob
    datarec.commit("Add")
    ob.location.x = 2
    bpy.context.view_layer.update()
    datarec.commit("Move")
    h = runtime.history_of(ob)
    n = len(h.entries)
    told[:] = "", 0.0, False
    try:
        with mock.patch.object(type(adapters.ADAPTERS["rna"]), "write", side_effect=ValueError("planted")), \
                mock.patch.object(runtime.log, "warn", said.append):
            runtime.goto(bpy.context, n - 1)
        assert (ob.location.x, len(h.entries), h.cursor) == (2, n, n - 1)
        assert told[0] == "Could not show this step on 'A': it stays as it was. No step is lost." and told[2], told
        assert not [x for x in said if "may not be recorded" in x], said
    finally:
        guard.reset()
        told[:] = "", 0.0, False


def test_after_a_jump_that_could_not_put_a_value_back_recording_goes_on():
    """What the person does next is recorded, and the difference the failed jump left is nobody's step."""
    def moved(ob):
        ob.location.x = 2

    def added(ob):
        ob.constraints.new("COPY_LOCATION")

    def removed(ob):
        ob.constraints.remove(ob.constraints[0])

    for aid, change in ("rna", moved), ("object", added), ("object", removed):
        H.fresh()
        datarec.set_file_tracked(True)
        ob = H.make_mesh(300, name="A")
        bpy.context.view_layer.objects.active = ob
        if change is removed:
            added(ob)
        datarec.commit("Add")
        change(ob)
        bpy.context.view_layer.update()
        datarec.commit("Change")
        h, uid = runtime.history_of(ob), idmap.uid_of(ob)
        n, there = len(h.entries), len(ob.constraints)
        try:
            with mock.patch.object(type(adapters.ADAPTERS[aid]), "write", side_effect=ValueError("planted")):
                runtime.goto(bpy.context, n - 1)
            assert (len(ob.constraints), h.cursor) == (there, n - 1), "the planted error was not met"
            assert not datarec.commit("Nobody", uids=[uid]), (change.__name__, "a step nobody made")
            assert (len(h.entries), h.cursor) == (n, n - 1), (change.__name__, "the step ahead was cut")
            runtime.goto(bpy.context, n)        # the next jump works again, both ways
            runtime.goto(bpy.context, n - 1)
            assert (ob.location.x, len(ob.constraints)) == (0, int(change is removed)), change.__name__
            runtime.goto(bpy.context, n)
            with mock.patch.object(type(adapters.ADAPTERS[aid]), "write", side_effect=ValueError("planted")):
                runtime.goto(bpy.context, n - 1)
            was, seqs = tuple(ob.location), [e.seq for e in h.entries]
            if aid == "rna":
                ob.location.y = 3
            else:
                ob.constraints.new("LIMIT_SCALE")
            bpy.context.view_layer.update()
            assert datarec.commit("The person"), (change.__name__, "not recorded")
            kept_and_back(h, seqs)
            assert h.cursor == n + 2, (change.__name__, "not after the last step")
            runtime.goto(bpy.context, n + 1)        # what was on screen before the person's change
            assert (tuple(ob.location), len(ob.constraints)) == (was, there), (change.__name__, "undo goes further", tuple(ob.location), len(ob.constraints), was, there)
            runtime.goto(bpy.context, n - 1)
            assert (ob.location.x, len(ob.constraints)) == (0, int(change is removed)), (change.__name__, "the step before")
            runtime.goto(bpy.context, n + 2)
            assert ob.location.y == 3 if aid == "rna" else ob.constraints[-1].type == "LIMIT_SCALE", change.__name__
        finally:
            guard.reset()
            runtime._TOLD[:] = "", 0.0, False


# ------------------------------------------------------------------ the single nets, each on its own
def waiting(name, at):
    """The history of a new object with 5 steps; those after `at` wait, as after a crash."""
    ob = H.make_mesh(300, name=name)
    everywhere = runtime.use_global(bpy.context)
    runtime.set_global(bpy.context, False)      # or these strokes take the others that wait to their end
    T.strokes(ob, 5)
    h = runtime.history_of(ob)
    assert len(h.entries) == 5
    runtime._goto_history(h, at, True)
    runtime.set_global(bpy.context, everywhere)
    h.waits = h.entries[at]
    return h


def test_steps_no_memory_can_play_go_on_waiting_after_a_crash():
    H.fresh()
    runtime.set_global(bpy.context, True)
    a, b = waiting("A", 2), waiting("B", 2)
    first, reached = a.entries[2], []
    with broken("A", 3, reached):
        runtime.after_recovered(b, force=True)
    assert reached and not b.future_count()
    assert (a.cursor, len(a.entries), a.waits is first, a.stuck) == (2, 5, True, None), (a.cursor, len(a.entries), a.waits)


def test_a_change_elsewhere_leaves_what_cannot_be_shown_after_a_crash():
    H.fresh()
    runtime.set_global(bpy.context, True)
    a, b = waiting("A", 2), waiting("B", 2)
    first = a.stuck = a.waits
    a._span = None
    runtime.after_recovered(b, force=True)
    assert not b.future_count()
    assert (a.cursor, len(a.entries), a.stuck is first) == (2, 5, True), (a.cursor, len(a.entries), a.stuck)


def test_the_first_that_waits_stays_the_first_after_a_crash():
    H.fresh()
    h = waiting("A", 2)
    runtime._wait_for({h.entries[4].seq})
    assert h.waits_at() == 2, h.waits_at()
    h.waits = False
    runtime._wait_for({h.entries[4].seq})
    assert h.waits_at() == 4, h.waits_at()


def test_the_object_goes_back_to_the_saved_step_after_a_crash():
    H.fresh()
    h = waiting("A", 5 - 1)
    runtime._goto_history(h, 5, True)
    runtime._leave_as_saved(h, 2)
    assert (h.cursor, len(h.entries), h.waits_at()) == (2, 5, 2) and h.stuck is h.entries[2], (h.cursor, len(h.entries))


def test_one_that_fails_does_not_end_the_jump_after_a_crash():
    H.fresh()
    runtime.set_global(bpy.context, True)
    a, b = waiting("A", 3), waiting("B", 3)
    a.waits = b.waits = False
    failed = set()
    with T.failing("A"):
        runtime.goto(bpy.context, len(runtime._groups(runtime._visible_uids())), failed=failed)
    assert failed == {a} and (a.cursor, b.cursor) == (3, 5), (failed, a.cursor, b.cursor)


def test_a_history_without_members_does_not_hide_the_lost_after_a_crash():
    H.fresh()
    h = waiting("A", 2)
    seqs = {e.seq for e in h.entries[2:]}
    runtime.reg().create("left behind").members = []
    bpy.data.objects.remove(bpy.data.objects["A"])
    assert runtime.say_nowhere(seqs, True) == seqs


def test_a_playback_that_stops_halfway_goes_back_after_a_crash():
    """No error, only a step in the middle that can't be read: the object is as saved, not between two."""
    reached = []
    with mock.patch.object(T, "__file__", os.path.abspath(__file__)):
        path = T.crash("hard")
    with broken("A", 3, reached):
        T.opened(path)
    h = runtime.history_of(bpy.data.objects["A"])
    assert reached and h.stuck is h.entries[2] and h.cursor == 2, (reached, h.cursor, h.waits_at(), len(h.entries))


def test_a_playback_that_never_began_leaves_the_steps_waiting_after_a_crash():
    with mock.patch.object(runtime, "bridge_paused", side_effect=ValueError("planted")) as planted:
        T.opened(W.left("kept"))
    left = [h for h in runtime.reg().all() if h.future_count()]
    assert planted.called and left and all(h.stuck is h.waits is h.entries[h.cursor] for h in left), [h.waits for h in left]


# ------------------------------------------------------------------ memory runs short for a moment
def back_after(h, seqs, at, shapes, after=1):
    """After one change behind steps that waited: these are all there, then "Back to step N" (N: place `at`), then `after` new steps; the
    slider reaches every place, at its end, and shapes = {place: mesh}: what was on screen there."""
    kept_and_back(h, seqs, after)
    n, ob = len(h.entries), runtime.find_object(h.members[0])
    assert globaltl.cursor_at(h, globaltl.back_number(h.entries[len(seqs)]), len(seqs)) == at, (h, globaltl.back_number(h.entries[len(seqs)]))
    assert (h.cursor, h.reach()) == (n, (0, n)), (h, h.reach())
    for place in (*shapes, n):
        runtime._goto_history(h, place, True)
        H.assert_same(H.snapshot(ob), shapes.get(place, shapes[max(shapes)]), f"{ob.name} at place {place}")


def short_once(place, everywhere):
    """Memory runs short during one look at a changed object whose steps wait; the next look, or the next change, has enough."""
    for more in (False, True):
        H.fresh()
        runtime.set_global(bpy.context, everywhere)
        other = waiting("B", 2) if everywhere else None
        h, met, said = waiting("A", 2), [], None
        ob = bpy.data.objects["A"]
        runtime._goto_history(h, 5, True)
        end = H.snapshot(ob)
        runtime._goto_history(h, 2, True)
        h.waits = h.entries[2]
        two = H.snapshot(ob)
        old = {x.uid: [e.seq for e in x.entries] for x in filter(None, (h, other))}
        there = H.snapshot(bpy.data.objects["B"]) if everywhere else None
        ob.data.vertices[0].co.z += 5
        ob.data.update()
        cross = History._cross

        def load(e):
            met.append(e)
            raise MemoryError

        def half(*a):           # the second state can't be built: the first one is
            met.append(a[0])
            if len(met) > 1:
                raise MemoryError
            cross(*a)
        with mock.patch.object(*((Entry, "load", load) if place == "load" else (History, "_cross", staticmethod(half)))):
            try:
                runtime.commit(ob)
            except MemoryError as e:
                said = str(e)
        where = (place, everywhere, more)
        assert met, "the planted lack was not met"
        for x in filter(None, (h, other)):
            assert not any(e._bc and runtime.is_wall(e._bc[0]) for e in x.entries), (where, "a wall for good")
            assert (len(x.entries), x.cursor, x.reach(), bool(x.waits)) == (5, 2, (0, 5), True), (where, x, x.reach(), x.waits)
        if more:
            ob.data.vertices[1].co.z += 5
            ob.data.update()
        now = H.snapshot(ob)
        assert runtime.commit(ob) is not None, (where, "not recorded")
        print("SAY", where, flush=True)
        back_after(h, old[h.uid], 2, {2: two, 5: end, 6: two, 7: now})
        if everywhere:
            back_after(other, old[other.uid], 2, {2: there, 6: there}, after=0)
        assert said == runtime.NO_MEMORY_TEXT.format(n=2), (where, said)


def test_a_step_that_memory_is_short_for_puts_no_wall_behind_those_that_wait():
    short_once("load", False)


def test_a_state_that_memory_is_short_for_puts_no_wall_behind_those_that_wait():
    short_once("state", False)


def test_short_of_memory_with_global_history_puts_no_wall_behind_those_that_wait():
    short_once("load", True)
    short_once("state", True)


def test_a_step_that_is_damaged_still_gets_the_wall_that_keeps_it():
    H.fresh()
    h = waiting("A", 2)
    ob = bpy.data.objects["A"]
    seqs, two = [e.seq for e in h.entries], H.snapshot(ob)
    ob.data.vertices[0].co.z += 5
    ob.data.update()
    now, waited, real = H.snapshot(ob), h.entries[2:], Entry.load

    def load(e):        # only those that wait: the person's own new step can be read
        if any(e is w for w in waited):
            raise ValueError("planted")
        return real(e)
    with mock.patch.object(Entry, "load", load):
        runtime.commit(ob)
    assert runtime.is_wall(h.entries[5]._bc[0]) and len(h.entries) == h.cursor == 8, (h, h.reach())
    kept_and_back(h, seqs + [h.entries[5].seq])
    H.assert_same(H.snapshot(ob), now)
    assert h.reach() == (6, 8), ("the change can't be undone", h, h.reach(), [e.sound for e in h.entries])
    for place, shape in (7, two), (8, now):
        runtime._goto_history(h, place, True)
        H.assert_same(H.snapshot(ob), shape, f"place {place}")


def test_short_of_memory_on_the_way_back_puts_no_wall_after_a_crash():
    """The steps that came back can't be shown, and the way back to the saved one can't be played for a moment either."""
    for name, owner in ("load", Entry), ("_cross", History):
        H.fresh()
        h = waiting("A", 4)
        ob = bpy.data.objects["A"]
        seqs, four = [e.seq for e in h.entries], H.snapshot(ob)
        with mock.patch.object(owner, name, side_effect=MemoryError) as planted:
            runtime._leave_as_saved(h, 2)
        assert planted.called and (len(h.entries), h.cursor) == (5, 4) and h.stuck is h.waits is h.entries[4], (name, h, h.waits)
        ob.data.vertices[0].co.z += 5
        ob.data.update()
        now = H.snapshot(ob)
        assert runtime.commit(ob) is not None, (name, "not recorded")
        back_after(h, seqs, 4, {4: four, 6: four, 7: now})


if __name__ == "__main__":
    if "child" in sys.argv:
        role, where = sys.argv[sys.argv.index("child") + 1:]
        H.fresh()
        SETTINGS.crash_recovery = "INTERRUPTED"
        prefs.FORCE["record_scope"] = "EVERYTHING"
        if role == "other":
            T.opened(where)
            T.strokes(bpy.data.objects["C"], 1)
            keep(where)
        again(where) if role == "again" else person(role, where) if role.startswith("hard") else T.child(role, where)
    only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""     # in Blender itself these are its own options
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn) and only in name:
                H.run(fn)
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    H.finish()
