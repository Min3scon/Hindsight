"""Whatever fails inside Hindsight during a save: the .blend and its journal keep every step, every position is right,
and what the user is told is true, once. The last tests make every call of the save handlers, and every assignment to
what the .blend stores, fail one at a time: in a save, and in one Blender can't write."""
import ast
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy
import bmesh          # after bpy: the module brings it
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


def autosave(path):
    lists = (bpy.app.handlers.save_pre, bpy.app.handlers.save_post, bpy.app.handlers.save_post_fail)
    were = [list(hs) for hs in lists]
    try:
        for hs in lists:
            hs.clear()
        save(path, copy=True)
    finally:
        for hs, was in zip(lists, were):
            hs.extend(was)


def said():
    return [t for t in notes() if t in persistence._SAVE_NOTES]


def after_the_fault(path, states, written=True):
    """What is wrong after a save in which something failed (nothing: an empty list). written: Blender wrote the file."""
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
    autosave(at("auto.blend"))              # Blender's own, without the save handlers
    stroke(3)
    states = [*states, shot()]
    save(path)
    if said():
        out.append("the next save still says it")
    shutil.copyfile(path, new)
    n = opened(new, False)
    if n != 3 or wrong(states):
        out.append(f"next save {n}/3")
    n = opened(at("auto.blend"), False)
    if (n != 2 or wrong(states[:3])) and (n or persistence.NO_PARTS_TEXT not in notes()):
        out.append(f"autosave {n}/2, {notes()}")
    n = opened(kept, True)
    if n != 2 or wrong(states[:3]):
        out.append(f"with its journal {n}/2")
    n = opened(kept, False)
    if written and persistence.KEPT_LAST_SAVE_TEXT not in told and (n != 2 or wrong(states[:3])):
        out.append(f"file {n}/2, told {[t[:30] for t in told]}")
    return out


def change_while_paused(topology):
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


def missed_save(path, topology, back=False):
    """2 steps, back to the 1st if asked, a change made while paused, a save that can't make it a step: the meshes."""
    states = two_steps(path)
    if back:
        runtime.goto(bpy.context, 1)
    change_while_paused(topology)
    states.append(shot())
    with fails(persistence, "_bridge_paused"):
        save(path)
    assert said() == [persistence.MISSED_TEXT], f"topology={topology}: {notes()}"
    return states


def test_a_change_that_cannot_be_recorded_is_a_step_when_the_file_is_opened():
    path, bad = at("missed.blend"), []
    for topology in (False, True):
        for back in (False, True):              # back: the later step stays, before the change
            states = missed_save(path, topology, back)
            for journal in (False, True):
                n = opened(path, journal)
                off = wrong(states[:n + 1])
                if n != 3 or off:
                    bad.append(f"topology={topology}, back={back}, journal={journal}: {n}/3, wrong {off}, {notes()}")
    assert not bad, "\n".join(bad)


def test_a_crash_after_a_missed_change_and_more_strokes():
    path, bad = at("crash.blend"), []
    for topology in (False, True):
        states = missed_save(path, topology)
        runtime.turn_on(bpy.context, bpy.data.objects["W"])         # the change is a step now, in the journal only
        for seed in (3, 4):
            stroke(seed)
            states.append(shot())
        n = opened(path, True)
        off = wrong(states)
        # one more step may lead from the last stroke to the mesh the .blend holds
        if n not in (5, 6) or off:
            bad.append(f"topology={topology}: {n}/5, wrong {off}, {notes()}")
    assert not bad, "\n".join(bad)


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


def test_a_step_part_damaged_in_the_session_never_stops_a_save():
    """The save after it stores what it can: only the damaged first step is lost, there and in the session."""
    path = at("damaged.blend")
    states = two_steps(path)
    ps = next(iter(runtime.reg().parts.values()))
    p = ps[0]
    i = p.offs[0] + p.lens[0] // 2
    p.bytes = p.bytes[:i] + bytes([p.bytes[i] ^ 255]) + p.bytes[i + 1:]
    save(path)
    assert not said(), said()
    n = opened(path, False)
    assert n == 1 and not wrong(states[1:]), (n, notes())
    stroke(3)
    states = [*states[1:], shot()]
    save(path)
    assert not said(), said()
    n = opened(path, False)
    assert n == 2 and not wrong(states), (n, notes())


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


def stored_lines():
    """The lines of persistence.py that assign or delete an item of what the .blend stores: no call, so calls() can't
    see them."""
    with open(persistence.__file__, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    return {node.lineno for node in ast.walk(tree) if isinstance(node, (ast.Assign, ast.Delete))
            for t in node.targets if isinstance(t, ast.Subscript)
            and ast.unparse(t).split("[")[0] in ("text", "group")}


def assigns(fn, target=None):
    """As calls(), for the lines of stored_lines()."""
    seen, wanted = {}, stored_lines()

    def trace(frame, event, _arg):
        if not frame.f_code.co_filename.endswith("persistence.py"):
            return None
        key = (frame.f_code.co_name, frame.f_lineno)
        if event == "line" and key[1] in wanted:
            if target is None:
                seen[key] = True
            elif key == target and not seen:
                seen[key] = True
                raise RuntimeError("injected")
        return trace
    sys.settrace(trace)
    try:
        fn()
    finally:
        sys.settrace(None)
    return list(seen)


def not_written(path):
    """A save Blender could not write: its handlers, and the .blend as it was."""
    for handlers in (bpy.app.handlers.save_pre, bpy.app.handlers.save_post_fail):
        for h in list(handlers):
            if h.__module__ == persistence.__name__:
                h(path)


def _each_fails(inject, run, least):
    path = at("every.blend")
    two_steps(path)
    sites, bad, told = inject(lambda: run(path)), [], 0
    assert len(sites) >= least, f"only {len(sites)} seen: is the save still traced?"
    for site in sites:
        states = two_steps(path)
        fired = inject(lambda: run(path), site)
        told += bool(said())
        wrongs = after_the_fault(path, states, run is save) if fired else ["never reached"]
        if wrongs:
            bad.append(f"BAD {site}: {wrongs}")
    print(f"failed one by one: {len(sites)}, told {told}, bad {len(bad)}")
    print("\n".join(bad)[-3500:])
    assert not bad, f"{len(bad)} of {len(sites)}: " + " | ".join(bad)[:1500]


def test_every_call_of_a_save_fails_once():
    _each_fails(calls, save, 41)


def test_every_assignment_of_a_save_fails_once():
    _each_fails(assigns, save, 4)


def test_every_call_fails_once_when_blender_cannot_write_the_file():
    _each_fails(calls, not_written, 30)


def test_every_assignment_fails_once_when_blender_cannot_write_the_file():
    _each_fails(assigns, not_written, 4)


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
