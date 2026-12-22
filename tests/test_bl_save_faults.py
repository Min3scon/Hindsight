"""Whatever fails inside Hindsight during a save: the .blend and its journal keep every step, every position is right,
and what the user is told is true, once. The last tests make every call of the save handlers, and every assignment to
what the .blend stores, fail one at a time: in a save, and in one Blender can't write."""
import ast
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile
import threading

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


def damage_first_step():
    """One byte of the first step goes bad in the step part the session holds."""
    p = next(iter(runtime.reg().parts.values()))[0]
    i = p.offs[0] + p.lens[0] // 2
    p.bytes = p.bytes[:i] + bytes([p.bytes[i] ^ 255]) + p.bytes[i + 1:]


def test_a_step_part_damaged_in_the_session_never_stops_a_save():
    """The step itself is still held unpacked: the save after it encodes it again and nothing is lost."""
    path = at("damaged.blend")
    states = two_steps(path)
    damage_first_step()
    save(path)
    assert not said(), said()
    n = opened(path, False)
    assert n == 2 and not wrong(states), (n, notes())
    stroke(3)
    states.append(shot())
    save(path)
    assert not said(), said()
    n = opened(path, False)
    assert n == 3 and not wrong(states), (n, notes())


def test_a_packed_step_damaged_in_the_session_is_the_only_one_lost_and_is_told():
    """A packed step is held only in its step part. The save that builds the part again must not pass the bad bytes
    off as whole: the step goes, in the session and in the .blend, and the user is told."""
    path = at("damaged_packed.blend")
    states = two_steps(path)
    first = runtime.history_of(bpy.data.objects["W"]).entries[0]
    first.pack()
    save(path)
    assert type(first._bc[0]) is persist.Slice, "the first step isn't read out of its step part"
    damage_first_step()
    del first
    stroke(3)
    states = [*states[1:], shot()]
    save(path)
    assert steps() == 2, steps()
    assert any("steps were lost" in f[2] for f in guard.failed()), guard.failed()
    n = opened(path, False)
    assert n == 2 and notes() and not wrong(states), (n, notes())
    stroke(4)
    states.append(shot())
    save(path)
    n = opened(path, False)
    assert n == 3 and not wrong(states), (n, notes())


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


def two_calls(fn, first, second=None):
    """As calls(), after `first` has failed: what is called from there on, or `second` failing too. An error raised in
    a profile function turns it off; the first thing the handlers do with one is guard.fail, which turns it on again."""
    seen, fired, real = {}, [], guard.fail

    def profile(frame, event, arg):
        if event == "c_call":
            caller, name = frame, getattr(arg, "__name__", "?")
        elif event == "call" and frame.f_back is not None:
            caller, name = frame.f_back, frame.f_code.co_name
        else:
            return
        if not caller.f_code.co_filename.endswith("persistence.py") or (
                name == "__exit__" and isinstance(getattr(arg, "__self__", None), type(threading.Lock()))):
            return              # a lock's release can't fail, and one that never came would stop the session for good
        key = (caller.f_code.co_name, caller.f_lineno, name)
        if fired:
            seen[key] = True
        if key == (second if fired else first) and len(fired) < 2:
            fired.append(key)
            raise RuntimeError("injected")

    def fail(*args, **kw):
        sys.setprofile(None)
        try:
            return real(*args, **kw)
        finally:
            if len(fired) < 2:
                sys.setprofile(profile)
    guard.fail = fail
    sys.setprofile(profile)
    try:
        fn()
    finally:
        sys.setprofile(None)
        guard.fail = real
    return list(seen), len(fired)


# What gives the message: list and string work of our own, with nothing after it that could still tell
TELLING = {("on_save_pre", "_holds_history"), ("on_save_pre", "_drop_save_notes"), ("on_save_pre", "_note"),
           ("_note", "append")}


def test_two_faults_in_the_same_save():
    """What only runs once something has failed fails too: each such call, after the first and the last fault that
    lead to it. The session keeps every step, the next save stores them all, and a file left without its history is
    never silent (that file, its journal and an autosave can be without it: the last save's couldn't go back in)."""
    path, pairs = at("two.blend"), {}
    two_steps(path)
    normal = calls(lambda: save(path))
    for first in normal:
        two_steps(path)
        for second in two_calls(lambda: save(path), first)[0]:
            if second not in normal:
                pairs.setdefault(second, []).append(first)
    todo, bad = [(f, s) for s, fs in pairs.items() for f in dict.fromkeys((fs[0], fs[-1]))], []
    assert len(todo) >= 10, f"only {len(todo)} pairs seen: is the way back still traced?"
    for first, second in todo:
        states = two_steps(path)
        n = two_calls(lambda: save(path), first, second)[1]
        wrongs = after_the_fault(path, states) if n == 2 else ["never reached"]
        wrongs = [w for w in wrongs if not w.startswith(("with its journal", "autosave"))
                  and not (w.startswith("file") and ("told []" not in w or second[::2] in TELLING))]
        if wrongs:
            bad.append(f"BAD {first} then {second}: {wrongs}")
    print(f"two faults: {len(todo)} pairs, bad {len(bad)}")
    print("\n".join(bad))
    assert not bad, f"{len(bad)} of {len(todo)}"


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
