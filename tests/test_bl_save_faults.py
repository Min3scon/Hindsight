"""Whatever fails inside Hindsight during a save: the .blend and its journal keep every step, every position is right,
and what the user is told is true, once. The last test makes every call of the save handlers fail, one at a time."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bmesh
import bpy
import tests.harness as H
from hindsight.bl import guard, persistence, runtime
from hindsight.core import persist
from hindsight.core.types import SETTINGS
from tests.test_bl_save_guards import fails, notes, save, steps, stroke

TMP = tempfile.mkdtemp(prefix="hindsight_save_faults_")
_N = [0]


def at(name):
    return os.path.join(TMP, name)


def shot():
    return H.snapshot(bpy.data.objects["W"])


def two_steps(path):
    """1 step saved at `path`, a 2nd recorded since: the mesh at each position."""
    H.fresh()
    guard.reset()
    runtime.load_notes.clear()
    SETTINGS.crash_recovery = "INTERRUPTED"
    H.enter(H.make_mesh(600, name="W"), "SCULPT")
    states = [shot()]
    for seed in (1, 2):
        stroke(seed)
        states.append(shot())
        if seed == 1:
            save(path)
    return states


def opened(path, journal):
    """`path` as another PC opens it (without the journal), or as this one does after a crash."""
    _N[0] += 1
    other = at(f"open{_N[0]}.blend")
    if journal:
        persistence.drain_journal_writer()
        if os.path.isfile(persistence.journal_path(path)):
            shutil.copyfile(persistence.journal_path(path), persistence.journal_path(other))
    shutil.copyfile(path, other)
    bpy.ops.wm.open_mainfile(filepath=other)
    os.remove(other)
    return steps()


def wrong(states):
    """The positions whose mesh isn't what it was, back from the end and forward again."""
    bpy.context.view_layer.objects.active = bpy.data.objects["W"]
    bad = []
    for i in [*range(len(states) - 1, -1, -1), *range(len(states))]:
        runtime.goto(bpy.context, i)
        try:
            H.assert_same(shot(), states[i])
        except AssertionError:
            bad.append(i)
    return bad


def said():
    return [t for t in notes() if t in persistence._SAVE_NOTES]


def after_the_fault(path, states):
    """What is wrong after a save in which something failed (nothing: an empty list)."""
    out, told = [], said()
    if len(told) != len(set(told)) or len(told) > 1:
        out.append(f"told {len(told)} times")
    kept, new = at("kept.blend"), at("next.blend")
    journal = persistence.journal_path(path)
    persistence.drain_journal_writer()
    shutil.copyfile(path, kept)
    if os.path.isfile(journal):
        shutil.copyfile(journal, persistence.journal_path(kept))
    elif os.path.isfile(persistence.journal_path(kept)):
        os.remove(persistence.journal_path(kept))
    held = steps()
    if held != 2:
        out.append(f"session {held}/2")
    stroke(3)
    states = [*states, shot()]
    save(path)
    if said():
        out.append("the next save still says it")
    shutil.copyfile(path, new)
    n = opened(new, False)
    if n != 3 or wrong(states):
        out.append(f"next save {n}/3")
    n = opened(kept, True)
    if n != 2 or wrong(states[:3]):
        out.append(f"with its journal {n}/2")
    n = opened(kept, False)
    if persistence.KEPT_LAST_SAVE_TEXT not in told and (n != 2 or wrong(states[:3])):
        out.append(f"file {n}/2, told {[t[:30] for t in told]}")
    return out


def test_a_change_that_cannot_be_recorded_is_a_step_when_the_file_is_opened():
    for topology in (False, True):
        states = two_steps(at("missed.blend"))
        ob = bpy.data.objects["W"]
        runtime.turn_off(bpy.context, ob)
        H.fake_stroke(ob, 500, n=60)
        if topology:
            H.enter(ob, "OBJECT")
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.subdivide_edges(bm, edges=list(bm.edges)[:40], cuts=1)
            bm.to_mesh(ob.data)
            bm.free()
            H.enter(ob, "SCULPT")
        states.append(shot())
        with fails(persistence, "_bridge_paused"):
            save(at("missed.blend"))
        assert said() == [persistence.MISSED_TEXT], f"topology={topology}: {notes()}"
        for journal in (False, True):
            n = opened(at("missed.blend"), journal)
            bad = wrong(states[:n + 1])
            assert n == 3 and not bad, f"topology={topology}, journal={journal}: {n} of 3 steps, wrong {bad}, {notes()}"


def _one_fails(owner, name):
    path = at("one.blend")
    states = two_steps(path)
    with fails(owner, name):
        save(path)
    bad = after_the_fault(path, states)
    assert not bad, f"{name}: {bad}"


def test_the_prints_fail():
    _one_fails(runtime, "saved_prints")


def test_the_question_whether_anything_is_saved_fails():
    _one_fails(persistence, "_writes_anything")


def test_taking_the_steps_back_fails():
    _one_fails(persist, "take_back")


def test_a_step_part_that_did_not_arrive_keeps_the_last_save():
    path, real = at("part.blend"), persist.hand_over
    states = two_steps(path)
    persist.hand_over = lambda reg, parts, put: real(reg, parts, lambda u, i, b: put(u, i, b[:-1] + b"?"))
    try:
        save(path)
    finally:
        persist.hand_over = real
    bad = after_the_fault(path, states)
    assert not bad, bad


def calls(fn, target=None):
    """Run fn. No target: every call persistence.py makes, as (function, line, what it calls), once each. Else the first
    call that matches fails."""
    seen = {}

    def profile(frame, event, arg):
        if event == "c_call":
            caller, name = frame, getattr(arg, "__name__", "?")
        elif event == "call" and frame.f_back is not None:
            caller, name = frame.f_back, frame.f_code.co_name
        else:
            return
        if not caller.f_code.co_filename.endswith("persistence.py"):
            return
        key = (caller.f_code.co_name, caller.f_lineno, name)
        if target is None:
            seen[key] = True
        elif key == target and not seen:
            seen[key] = True
            raise RuntimeError("injected")
    sys.setprofile(profile)
    try:
        fn()
    finally:
        sys.setprofile(None)
    return list(seen)


def test_every_call_of_a_save_fails_once():
    path = at("every.blend")
    two_steps(path)
    sites, bad, told = calls(lambda: save(path)), [], 0
    assert len(sites) > 40, f"only {len(sites)} calls seen: is the save still traced?"
    for site in sites:
        states = two_steps(path)
        fired = calls(lambda: save(path), site)
        told += bool(said())
        wrongs = after_the_fault(path, states) if fired else ["never reached"]
        if wrongs:
            bad.append(f"{site}: {wrongs}")
    print(f"calls that failed: {len(sites)}, told {told}, bad {len(bad)}")
    print("\n".join(bad)[-3500:])
    assert not bad, f"{len(bad)} of {len(sites)} calls"


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
