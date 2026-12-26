"""Tier 1: changes Hindsight didn't see, headless.

D46: changes made while Record everything was off for an object, while its history was paused, or
in a session without Hindsight weren't recorded: switching back on, resuming or reopening gave a
history whose positions match no real state. Now they become one step (values and mesh) when
recording resumes; on opening, values changed outside Hindsight become one step, and an object whose
mesh changed outside Hindsight (which the history can't rebuild) has its history left out with a
message instead of being played back onto the wrong mesh. Saving and reopening normally, in every
mode, never raises that alarm.

R060: the mesh fingerprints saved are xxh3-128 ("x3:" + 32 hex digits). A file saved by a build before
R060 holds blake2b values without a tag: opened, it behaves exactly as it did (the mesh is hashed the
way the value was made). A tag this build doesn't know is never taken as a change.

Run: blender -b --factory-startup --python tests/test_bl_t1_outside.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import pickle
import re
import signal
import subprocess
import tempfile
import time
import types

import bpy

import hindsight
import tests.harness as H
from tests import oracle as O
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.f5_unknown import as_encoding, steps, swap_step
from hindsight.core.types import SETTINGS
from hindsight.bl import datarec, idmap, persistence, runtime
from hindsight.bl import prefs

C = bpy.context


def setup():
    L.fresh_scene()
    L.track_all()
    runtime.reg().preserve_modes = False
    # #128 made Unsaved steps the default. Here register() reads the file and then it is opened again, which
    # with Unsaved steps replays the first read's RESET (D82): these tests are about one open. Crash recovery's
    # side of a change made without Hindsight is test_bl_recovery's.
    SETTINGS.crash_recovery = "LAST_SAVED"


def op(o):
    o.run()
    L.tick_like(o.label)


def state(name="A"):
    return O.object_state(bpy.data.objects[name], derived=False)


def every_position_existed(name, states):
    h = runtime.history_of(bpy.data.objects[name])
    for pos in range(len(h.entries) + 1):
        runtime._goto_history(h, pos, True)
        assert state(name) in states, f"{name} at position {pos} is a state that never existed"
    runtime._goto_history(h, len(h.entries), True)


def test_record_everything_switched_off_and_on():
    setup()
    a = bpy.data.objects["A"]
    states = [state()]
    for o in (T.translate("A", (1, 0, 0)), T.resize("A", 1.5)):
        op(o)
        states.append(state())
    datarec.set_tracked(a, False)
    for o in (T.translate("A", (0, 3, 0)), T.apply_transform("A", "scale")):
        op(o)
        states.append(state())
    datarec.set_tracked(a, True)
    L.tick_like("switched on")
    op(T.rotate("A", 0.5))
    states.append(state())
    labels = [e.meta.get("label") for e in runtime.history_of(a).entries]
    assert labels[2] == datarec.CHANGES_WHILE_OFF and len(labels) == 4, labels
    every_position_existed("A", states)


def test_paused_and_resumed():
    setup()
    a = bpy.data.objects["A"]
    states = [state()]
    for o in (T.translate("A", (1, 0, 0)), T.resize("A", 1.5)):
        op(o)
        states.append(state())
    runtime.turn_off(C, a)
    for o in (T.translate("A", (0, 3, 0)), T.apply_transform("A", "scale")):
        op(o)
        states.append(state())
    runtime.turn_on(C, a)
    L.tick_like("resumed")
    op(T.rotate("A", 0.5))
    states.append(state())
    every_position_existed("A", states)


def test_excluded_by_collection_filtering():
    """D54: an object excluded by Collection Filtering records nothing (it used to record object
    steps, not its mesh); when the filter no longer excludes it, what changed meanwhile is one step,
    so every position of its history is a state that existed."""
    setup()
    sh = C.scene.hindsight
    a = bpy.data.objects["A"]
    states = [state()]
    op(T.move_to_collection("A", "Props"))
    states.append(state())
    h = runtime.history_of(a)
    n = len(h.entries)
    sh.filter_mode = "BLACKLIST"
    sh.filter_collections.add().collection = bpy.data.collections["Props"]
    try:
        for o in (T.translate("A", (0, 2, 0)), T.resize("A", 2.0), T.apply_transform("A", "scale")):
            op(o)
            states.append(state())
        assert len(h.entries) == n, "something was recorded for an excluded object"
    finally:
        sh.filter_mode = "NONE"
    L.tick_like("filter changed")
    labels = [e.meta.get("label") for e in h.entries]
    assert labels[-1] == datarec.CHANGES_WHILE_EXCLUDED and len(labels) == n + 1, labels
    op(T.rotate("A", 0.3))
    states.append(state())
    every_position_existed("A", states)


def test_hidden_in_another_view_layer():
    """D56: hidden (H) is per view layer. A hidden in the first view layer, then the window shows a
    second view layer (A visible there) and A is moved: the move is one step holding only the move
    (it also recorded A as shown, read in the second layer), and going back over it leaves A hidden
    in the first layer and shown in the second. Going back over the hiding shows A in both."""
    setup()
    vl1 = C.scene.view_layers[0]
    vl2 = C.scene.view_layers.new("Second")
    a = bpy.data.objects["A"]
    with C.temp_override(view_layer=vl1):
        a.hide_set(True)
        L.tick_like("hide A")
    h = runtime.history_of(a)
    n = len(h.entries)
    with C.temp_override(view_layer=vl2):
        a.location.x += 1.0
        L.tick_like("move A")
        assert len(h.entries) == n + 1, [e.meta.get("label") for e in h.entries]
        keys = {(r.adapter, p) for r in h.entries[-1].load().records for p in r.changes}
        assert keys == {("rna", "location")}, keys
        runtime._goto_history(h, n, True)
        assert a.hide_get(view_layer=vl1) and not a.hide_get(view_layer=vl2)
        runtime._goto_history(h, n - 1, True)
        assert not a.hide_get(view_layer=vl1) and not a.hide_get(view_layer=vl2)
        runtime._goto_history(h, n + 1, True)
        assert a.hide_get(view_layer=vl1) and not a.hide_get(view_layer=vl2)


def blake2b_print(ob):
    """The fingerprint a build before R060 saved: meshio.fingerprint(..., algo="blake2b"), no tag."""
    return runtime.mesh_fingerprint(ob, "blake2b")


@contextlib.contextmanager
def saved_prints_as(make):
    """Saves inside the block write make(ob) as each recorded mesh's fingerprint (the form another build
    wrote) instead of this build's value."""
    real = runtime.saved_prints

    def other_build():
        out = real()
        for u, rec in out.items():
            if isinstance(rec, dict) and "mesh" in rec:
                rec["mesh"] = make(idmap.find(u) or runtime.find_object(u))
        return out
    runtime.saved_prints = other_build
    try:
        yield
    finally:
        runtime.saved_prints = real


def loaded_prints(form):
    """The fingerprints the opened file holds (runtime.reg().saved) all have this form."""
    vals = [r["mesh"] for r in runtime.reg().saved.values() if isinstance(r, dict) and "mesh" in r]
    assert vals and all(re.fullmatch(form, v) for v in vals), (form, vals)


OLD_FORM, X3_FORM = r"[0-9a-f]{32}", r"x3:[0-9a-f]{32}"


def save_and_change_outside(path, change, keep_backup=True, prints=None, fault=contextlib.nullcontext):
    """Save with Hindsight, then without it change the file and save again, then open it with
    Hindsight. keep_backup=False: Blender's backup copy (.blend1, D107) is removed first. prints: the
    first save writes prints(ob) as each mesh's fingerprint (see saved_prints_as). fault: planted while it opens."""
    T.select()
    with saved_prints_as(prints) if prints else contextlib.nullcontext():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    hindsight.unregister()
    H._registered[0] = False
    # A session without Hindsight starts by opening the file: Blender holds the history parts only as read from
    # disk (format 5: after a save Hindsight holds them, not Blender)
    bpy.ops.wm.open_mainfile(filepath=path)
    change()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    outside = state()
    if not keep_backup and os.path.isfile(path + "1"):
        os.remove(path + "1")
    hindsight.register()
    H._registered[0] = True
    with fault():
        bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    return outside


def test_values_changed_without_hindsight():
    setup()
    for o in (T.translate("A", (1, 0, 0)), T.resize("A", 1.5)):
        op(o)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside.blend")

    def change():
        T.select("A")
        bpy.ops.transform.translate(value=(0, 5, 0))
    outside = save_and_change_outside(path, change)
    a = bpy.data.objects["A"]
    assert state() == outside
    h = runtime.history_of(a)
    assert [e.meta.get("label") for e in h.entries][-1] == runtime.OUTSIDE_LABEL
    runtime._goto_history(h, 0, True)
    runtime._goto_history(h, len(h.entries), True)
    assert state() == outside, "back to the start and forward again keeps the change made outside Hindsight"


def test_mesh_changed_without_hindsight():
    setup()
    for o in (T.translate("A", (1, 0, 0)), T.edit_ops("A", 2)[0], T.leave_edit("A")):
        op(o)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside_mesh.blend")

    outside = save_and_change_outside(path, move_a_vertex, keep_backup=False)
    a = bpy.data.objects["A"]
    h = runtime.history_of(a)
    assert h is not None and h.entries[-1].meta["label"] == runtime.OUTSIDE_WALL_LABEL and h.reach()[0] == len(h.entries)
    assert any("A was changed" in t and "stay in the file" in t for _s, t in runtime.load_notes), runtime.load_notes
    assert state() == outside


def bridged_case_states():
    """A fresh scene with three steps on A; the mesh at every position, the cursor left at the end."""
    setup()
    for o in (T.translate("A", (1, 0, 0)), T.edit_ops("A", 2)[0], T.leave_edit("A")):
        op(o)
    states = [state()]
    h = runtime.history_of(bpy.data.objects["A"])
    for pos in range(len(h.entries) + 1):
        runtime._goto_history(h, pos, True)
        states.append(state())
    runtime._goto_history(h, len(h.entries), True)
    return states


def move_a_vertex():
    a = bpy.data.objects["A"]
    a.data.vertices[0].co.x += 1.0
    a.data.update()


def test_mesh_changed_without_hindsight_bridged_by_the_backup():
    """D107: Blender's backup copy (.blend1) holds the mesh exactly as Hindsight saved it, so the change
    made without Hindsight becomes one step and the history goes on; every position existed."""
    states = bridged_case_states()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside_bridged.blend")

    outside = save_and_change_outside(path, move_a_vertex)
    a = bpy.data.objects["A"]
    h = runtime.history_of(a)
    assert h is not None and h.entries[-1].load().label == runtime.OUTSIDE_LABEL, "one step for the change"
    assert state() == outside
    every_position_existed("A", states + [outside])


def test_saving_normally_never_raises_the_alarm():
    """Saved and reopened with Hindsight in Object, Sculpt and Edit Mode (with a sculpt history, Edit
    Mode steps and recorded values): nothing is left out, no step is added."""
    for mode in ("OBJECT", "SCULPT", "EDIT"):
        setup()
        op(T.translate("A", (1, 0, 0)))
        sculpt = H.make_mesh(800, name="Clay")
        H.enter(sculpt, "SCULPT")
        H.fake_stroke(sculpt, 3)
        H.commit(sculpt)
        H.enter(sculpt, "OBJECT")
        for o in T.edit_ops("E", 4)[:2]:
            op(o)
        T.select()
        target = {"OBJECT": None, "SCULPT": "Clay", "EDIT": "E"}[mode]
        if target:
            T.select(target)
            bpy.ops.object.mode_set(mode=mode)
        before = {h.uid: len(h.entries) for h in runtime.reg().histories.values()}
        path = os.path.join(tempfile.mkdtemp(prefix="hs_normal_"), f"normal_{mode.lower()}.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        after = {h.uid: len(h.entries) for h in runtime.reg().histories.values()}
        assert after == before, (mode, before, after)
        assert not any("wasn't running" in t for _s, t in runtime.load_notes), (mode, runtime.load_notes)


def test_blake2b_prints_saved_normally_never_raise_the_alarm():
    """R060: a file saved by a build before R060 (fingerprints blake2b, no tag) in Object, Sculpt and Edit
    Mode, opened with this build: nothing is left out, no step is added. Saved again by this build, the
    values are "x3:", and opening that is quiet too."""
    for mode in ("OBJECT", "SCULPT", "EDIT"):
        setup()
        op(T.translate("A", (1, 0, 0)))
        sculpt = H.make_mesh(800, name="Clay")
        H.enter(sculpt, "SCULPT")
        H.fake_stroke(sculpt, 3)
        H.commit(sculpt)
        H.enter(sculpt, "OBJECT")
        for o in T.edit_ops("E", 4)[:2]:
            op(o)
        T.select()
        target = {"OBJECT": None, "SCULPT": "Clay", "EDIT": "E"}[mode]
        if target:
            T.select(target)
            bpy.ops.object.mode_set(mode=mode)
        before = {h.uid: len(h.entries) for h in runtime.reg().histories.values()}
        path = os.path.join(tempfile.mkdtemp(prefix="hs_oldprints_"), f"old_prints_{mode.lower()}.blend")
        with saved_prints_as(blake2b_print):
            bpy.ops.wm.save_as_mainfile(filepath=path)
        for form in (OLD_FORM, X3_FORM):
            bpy.ops.wm.open_mainfile(filepath=path)
            prefs.FORCE["record_scope"] = "EVERYTHING"
            loaded_prints(form)
            after = {h.uid: len(h.entries) for h in runtime.reg().histories.values()}
            assert after == before, (mode, form, before, after)
            assert not any("wasn't running" in t for _s, t in runtime.load_notes), (mode, form, runtime.load_notes)
            bpy.ops.wm.save_as_mainfile(filepath=path)        # this build's values from here on


def test_mesh_changed_without_hindsight_against_blake2b_prints():
    """R060: as test_mesh_changed_without_hindsight, the file saved by a build before R060."""
    setup()
    for o in (T.translate("A", (1, 0, 0)), T.edit_ops("A", 2)[0], T.leave_edit("A")):
        op(o)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside_mesh_old.blend")

    outside = save_and_change_outside(path, move_a_vertex, keep_backup=False, prints=blake2b_print)
    loaded_prints(OLD_FORM)
    a = bpy.data.objects["A"]
    h = runtime.history_of(a)
    assert h is not None and h.entries[-1].meta["label"] == runtime.OUTSIDE_WALL_LABEL and h.reach()[0] == len(h.entries)
    assert any("A was changed" in t and "stay in the file" in t for _s, t in runtime.load_notes), runtime.load_notes
    assert state() == outside


def test_bridged_by_the_backup_against_blake2b_prints():
    """R060: as test_mesh_changed_without_hindsight_bridged_by_the_backup, the file saved by a build
    before R060: the backup copy's mesh is hashed with blake2b too, matches, and the change is one step."""
    states = bridged_case_states()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside_bridged_old.blend")

    outside = save_and_change_outside(path, move_a_vertex, prints=blake2b_print)
    loaded_prints(OLD_FORM)
    a = bpy.data.objects["A"]
    h = runtime.history_of(a)
    assert h is not None and h.entries[-1].load().label == runtime.OUTSIDE_LABEL, "one step for the change"
    assert any(runtime.OUTSIDE_BRIDGED_TEXT.format(name="A") == t for _s, t in runtime.load_notes), runtime.load_notes
    assert state() == outside
    every_position_existed("A", states + [outside])


def test_an_unknown_tag_counts_as_changed():
    """R060, #309: a fingerprint with a tag this build doesn't know (written by a newer build) says nothing, so the
    mesh counts as changed, also when it isn't (these steps hold no whole mesh, so it can't be told): the old steps stay
    in the file behind one that can't be crossed, and that is said once."""
    for changed in (False, True):
        setup()
        for o in (T.translate("A", (1, 0, 0)), T.edit_ops("A", 2)[0], T.leave_edit("A")):
            op(o)
        n = len(runtime.history_of(bpy.data.objects["A"]).entries)
        path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), f"unknown_tag_{changed}.blend")

        def change():
            if changed:
                a = bpy.data.objects["A"]
                a.data.vertices[0].co.x += 1.0
                a.data.update()
        outside = save_and_change_outside(path, change, keep_backup=False, prints=lambda ob: "zz:" + "0" * 32)
        loaded_prints(r"zz:0{32}")
        h = runtime.history_of(bpy.data.objects["A"])
        labels = h and [e.meta.get("label") for e in h.entries]
        assert h is not None and len(h.entries) == n + 1, (changed, labels)
        assert labels[n] == runtime.OUTSIDE_WALL_LABEL and labels.count(labels[n]) == 1, (changed, labels)
        assert h.reach()[0] == n + 1, (changed, h.reach())
        told = [t for _s, t in runtime.load_notes if "can't go back" in t]
        assert told == [runtime.OUTSIDE_RECORD_TEXT.format(name="A", n=n, s="s")], (changed, runtime.load_notes)
        assert state() == outside


def back_at_the_first_step(mode="OBJECT"):
    """#459: steps of every kind on A, then back to the first: [A at each position], the labels."""
    setup()
    for o in (T.translate("A", (1, 0, 0)), T.edit_ops("A", 2)[0], T.leave_edit("A"), T.shade("A", True), T.resize("A", 1.5)):
        op(o)
    h = runtime.history_of(bpy.data.objects["A"])
    states = []
    for pos in range(len(h.entries) + 1):
        runtime._goto_history(h, pos, True)
        states.append(state())
    runtime._goto_history(h, 1, True)
    if mode != "OBJECT":
        T.select("A")
        bpy.ops.object.mode_set(mode=mode)
    return states, [e.meta.get("label") for e in h.entries]


def nothing_ahead_was_lost(states, labels, outside):
    h = runtime.history_of(bpy.data.objects["A"])
    assert h is not None, runtime.load_notes
    got = [e.meta.get("label") for e in h.entries]
    new = got[len(labels):]                # one for the mesh, one for the values
    assert got[:len(labels)] == labels and new and set(new) == {runtime.OUTSIDE_LABEL} and len(new) <= 2, \
        f"the steps ahead, then the change: {got}, not {labels}"
    assert state() == outside, "opening the file changes nothing in it"
    for pos in (len(labels), 1, 0, *range(len(labels) + 1)):
        runtime._goto_history(h, pos, True)
        assert state() == states[pos], f"position {pos} is not what it was"
    runtime._goto_history(h, len(h.entries), True)
    assert state() == outside, "forward to the change made without Hindsight"


def back_and_changed_outside(change, mode="OBJECT", **k):
    states, labels = back_at_the_first_step(mode)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside_back.blend")
    outside = save_and_change_outside(path, change, **k)
    nothing_ahead_was_lost(states, labels, outside)
    T.select("A")
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    op(T.translate("A", (0, 0, 2)))
    n = len(runtime.history_of(bpy.data.objects["A"]).entries)
    path = path.replace("back", "again")
    now = state()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects["A"])
    assert (len(h.entries), h.cursor, state()) == (n, n, now) and n > len(labels) + 1, "saved and opened again"


def move_outside():
    bpy.data.objects["A"].location.y += 5


def test_moved_without_hindsight_while_back_keeps_the_steps_ahead():
    back_and_changed_outside(move_outside)


def test_moved_in_sculpt_mode_while_back_keeps_the_steps_ahead():
    def change():
        T.select("A")
        move_outside()
        bpy.ops.object.mode_set(mode="SCULPT")
    back_and_changed_outside(change)


def test_mesh_changed_while_back_keeps_the_steps_ahead():
    back_and_changed_outside(move_a_vertex)


def test_mesh_and_values_changed_while_back_keep_the_steps_ahead():
    back_and_changed_outside(lambda: (move_a_vertex(), move_outside()))


def test_mesh_changed_while_back_without_a_backup_keeps_the_steps_ahead():
    """No step here holds the whole mesh, so it can't be built again: all steps stay, behind the one not to be crossed."""
    _states, labels = back_at_the_first_step()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "outside_back.blend")
    outside = save_and_change_outside(path, move_a_vertex, keep_backup=False)
    h = runtime.history_of(bpy.data.objects["A"])
    got = [e.meta.get("label") for e in h.entries]
    assert got[:len(labels) + 1] == [*labels, runtime.OUTSIDE_WALL_LABEL] and state() == outside, got


def test_mesh_switched_ahead_and_values_changed_while_back_keeps_the_steps():
    states, labels = back_at_the_first_step()
    h = runtime.history_of(bpy.data.objects["A"])
    runtime._goto_history(h, len(h.entries), True)

    def switch():
        bpy.data.objects["A"].data = bpy.data.objects["B"].data.copy()
    op(T.Op("other mesh", switch, ["A"]))
    n = len(h.entries)
    assert n > len(labels), "the switch is a step"
    runtime._goto_history(h, 1, True)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "switched.blend")
    outside = save_and_change_outside(path, move_outside)
    h = runtime.history_of(bpy.data.objects["A"])
    got = h and [e.meta.get("label") for e in h.entries]
    assert got and (len(got), got[-1], state()) == (n + 1, runtime.OUTSIDE_LABEL, outside), (n, got)


def back_before_a_join():
    setup()
    op(T.translate("A", (1, 0, 0)))
    op(T.Op("join A+B", T._sel_then(["A", "B"], bpy.ops.object.join), ["A"]))
    op(T.translate("A", (0, 1, 0)))
    h = runtime.history_of(bpy.data.objects["A"])
    runtime._goto_history(h, 1, True)
    return h, len(h.entries)


def test_joined_ahead_and_values_changed_while_back_keeps_the_steps():
    _h, n = back_before_a_join()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "joined.blend")
    outside = save_and_change_outside(path, move_outside)
    h = runtime.history_of(bpy.data.objects["A"])
    got = h and [(e.meta.get("label"), e.kind == runtime.DATA) for e in h.entries]
    assert got and got[n:] == [(runtime.OUTSIDE_LABEL, False), (runtime.OUTSIDE_LABEL, True)], (n, got)     # mesh, values
    assert state() == outside


def test_joined_ahead_and_mesh_changed_while_back_keeps_the_steps():
    _h, n = back_before_a_join()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "joined.blend")
    outside = save_and_change_outside(path, move_a_vertex)
    h = runtime.history_of(bpy.data.objects["A"])
    assert h is not None and len(h.entries) > n and state() == outside, "no step was cut, one for the change"


def test_nothing_changed_while_back_stays_at_the_position():
    states, labels = back_at_the_first_step()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "back.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects["A"])
    assert (h.cursor, [e.meta.get("label") for e in h.entries], state()) == (1, labels, states[1])


def test_another_blenders_values_while_back_keep_the_steps_ahead():
    """What opening in another Blender version is: nobody changed anything, but the values the file was saved with aren't
    those this Blender reads (a setting it has not, one with another default)."""
    states, labels = back_at_the_first_step()
    real = runtime.saved_prints

    def other_version():
        out = real()
        for rec in out.values():
            if isinstance(rec, dict) and rec.get("values"):
                rec["values"] = [*rec["values"], ["rna", "a_setting_of_another_version", 1.0]]
        return out
    runtime.saved_prints = other_version
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "version.blend")
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path)
    finally:
        runtime.saved_prints = real
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects["A"])
    assert [e.meta.get("label") for e in h.entries][:len(labels)] == labels, [e.meta.get("label") for e in h.entries]
    assert state() == states[1]
    for pos in (len(labels), 0, *range(len(labels) + 1)):
        runtime._goto_history(h, pos, True)
        assert state() == states[pos], f"position {pos} is not what it was"


def test_objects_added_and_deleted_ahead_come_back_after_a_change_while_back():
    setup()
    for o in (T.translate("A", (1, 0, 0)), T.duplicate("A"), T.translate("A.001", (3, 0, 0)), T.delete(["B"]), T.translate("A", (0, 1, 0))):
        op(o)

    def scene_now():
        return {o.name: O.object_state(o, derived=False) for o in bpy.data.objects}
    last = max(e.seq for h in runtime.reg().histories.values() for e in h.entries)
    states = {}
    for n in range(1, last + 1):
        runtime.global_goto(C, n)
        states[n] = scene_now()
    assert len({tuple(sorted(s)) for s in states.values()}) == 3, "a position with the copy, one without B"
    runtime.global_goto(C, 1)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "scene.blend")

    def change():
        bpy.context.scene.render.resolution_x = 321
        move_outside()
    save_and_change_outside(path, change)
    now = scene_now()
    end = max(e.seq for h in runtime.reg().histories.values() for e in h.entries)
    assert end > last
    for n in (last, 1, *range(1, last + 1)):
        runtime.global_goto(C, n)
        got = scene_now()
        diff = [(k, p, got[k].get(p), v) for k in got.keys() & states[n].keys() for p, v in states[n][k].items() if got[k].get(p) != v]
        assert got == states[n], f"global position {n} is not what it was: {sorted(got)}, not {sorted(states[n])}; {str(diff)[:600]}"
    runtime.global_goto(C, end)
    assert scene_now() == now and bpy.context.scene.render.resolution_x == 321


def scene_states():
    return {o.name: O.object_state(o, derived=False) for o in bpy.data.objects}


def where():
    """(position of the global slider, its last position)."""
    vis = runtime._visible_uids()
    groups = runtime._groups(vis)
    return runtime._gpos(vis, groups), len(groups)


def positions():
    """Of every history: its first object, its position, its steps."""
    return [(getattr(idmap.find(h.members[0]), "name", None), h.members[0][:4], h.cursor, [(e.seq, e.kind) for e in h.entries])
            for h in runtime.reg().histories.values()]


def is_as(want, g, lost=()):
    """lost: deleted without Hindsight, so nothing has them any more; they may be missing, but not be wrong."""
    got = scene_states()
    want = {o: v for o, v in want.items() if o in got or o not in lost}
    assert got.keys() == want.keys(), f"global position {g}: {sorted(got)}, not {sorted(want)}"
    assert got == want, f"global position {g}: {O.diff(want, got)[:12]}; {runtime.load_notes}; " + str(
        [(h.uid[:4], h.members[0][:4], h.cursor, [(e.seq, (e.meta.get("extra") or {}).get("op"), e.kind, e.meta.get("label")) for e in h.entries])
         for h in runtime.reg().histories.values()])


def global_back_and_opened_again(make, p, change, new=True, lost=(), wrong=None, **k):
    """#459: global history on, the steps of make(), back to position p, saved, change() without Hindsight, opened. The
    slider is at what is on screen, the last position (new: one after all steps), and every position is as it was.
    wrong: a list, for an expected failure: the positions that aren't as they were go into it, with what is_as says."""
    setup()
    runtime.set_global(C, True)
    make()
    n = where()[1]
    states = []
    for g in range(n + 1):
        runtime.global_goto(C, g)
        states.append(scene_states())
    for g in (*range(n, -1, -1), *range(n + 1), p):         # right without saving and opening, too
        runtime.global_goto(C, g)
        is_as(states[g], g)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "global.blend")
    saved = {}

    def changed():
        change()
        bpy.context.view_layer.update()
        saved.update(scene_states())
    save_and_change_outside(path, changed, **k)
    end = (n + 1, n + 1) if new else (p, n)
    for again in (False, True):
        assert scene_states() == saved, "opening the file changes nothing in it"
        assert where() == end, f"the slider is at {where()}, not {end}; {runtime.load_notes}; {positions()}"
        for g in (n, *range(n, -1, -1), end[0], 0, *range(n + 1), end[0]):
            runtime.global_goto(C, g)
            try:
                is_as(saved if g == end[0] else states[g], g, lost)
            except AssertionError as e:
                if wrong is None:
                    raise
                wrong.append((again, g, str(e)))
        if not again:
            path = path.replace("global", "again")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)


def head_and_copy():
    """The five steps of the try by hand: the copy is the last."""
    for o in (T.translate("A", (1, 0, 0)), T.rotate("A", 0.5), T.resize("A", 1.5), T.shade("A", True), T.duplicate("A")):
        op(o)


def copy_with_steps_and_b_deleted():
    """Ahead: a copy with steps of its own (values and mesh), B moved and then deleted."""
    for o in (T.translate("A", (1, 0, 0)), T.duplicate("A"), T.translate("A.001", (3, 0, 0)), T.edit_ops("A.001", 2)[0],
              T.leave_edit("A.001"), T.translate("B", (0, 2, 0)), T.delete(["B"])):
        op(o)


def test_global_values_changed_while_back():
    global_back_and_opened_again(head_and_copy, 2, move_outside)


def test_global_mesh_changed_while_back():
    global_back_and_opened_again(head_and_copy, 2, move_a_vertex)


def test_global_mesh_changed_while_back_without_a_backup():
    """No step and no backup copy holds the mesh as it was saved: A's steps stay behind one that isn't crossed (#309). The
    slider is at what is on screen all the same, and the copy added ahead comes and goes."""
    setup()
    runtime.set_global(C, True)
    head_and_copy()
    runtime.global_goto(C, 2)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "global.blend")
    save_and_change_outside(path, move_a_vertex, keep_backup=False)
    saved = scene_states()
    assert where() == (2, 2) and "A.001" not in saved, (where(), sorted(saved))
    assert any("A was changed" in text for _level, text in runtime.load_notes), runtime.load_notes
    runtime.global_goto(C, 1)
    assert "A.001" in bpy.data.objects and state() == saved["A"]
    runtime.global_goto(C, 2)
    assert scene_states() == saved


def test_global_mesh_and_values_changed_while_back():
    global_back_and_opened_again(head_and_copy, 2, lambda: (move_outside(), move_a_vertex()))


def test_global_nothing_changed_while_back():
    global_back_and_opened_again(head_and_copy, 2, lambda: None, new=False)


def test_global_only_an_inner_number_changed_while_back():
    """#496: every opening gives a datablock another session number, and Blender 4.2 notes in a line style a jump made
    again which temporary file it came from. Nobody changed anything: no step, and the slider stays where it was."""
    global_back_and_opened_again(kept_ones, 2, lambda: None, new=False)


def kept_ones():
    for kept in (bpy.data.palettes.new("Kept"), bpy.data.linestyles.new("Kept"), bpy.data.brushes.new("Kept", mode="SCULPT")):
        kept.use_fake_user = True
    head_and_copy()


def test_global_a_kept_one_really_changed_while_back():
    """The other side of the test above: what a person can change in a kept datablock is a step."""
    for coll, prop, v in (("brushes", "strength", 0.125), ("linestyles", "thickness", 7.0), ("palettes", "name", "Mine")):
        global_back_and_opened_again(kept_ones, 2, lambda: setattr(getattr(bpy.data, coll)["Kept"], prop, v))


def test_global_only_another_version_while_back():
    """Nobody changed anything, but this Blender reads a value the file wasn't saved with."""
    real, first = runtime.saved_prints, [True]

    def other_version():
        out = real()
        rec = out.get(runtime.obj_uid(bpy.data.objects["A"]))
        if first and rec and rec.get("values"):
            rec["values"] = [*rec["values"], ["rna", "a_setting_of_another_version", 1.0]]
        return out
    runtime.saved_prints = other_version
    try:
        global_back_and_opened_again(head_and_copy, 2, first.clear)
    finally:
        runtime.saved_prints = real


def test_global_objects_added_and_deleted_ahead_with_their_own_steps():
    global_back_and_opened_again(copy_with_steps_and_b_deleted, 1, move_outside)


def test_global_the_object_deleted_ahead_is_the_one_changed():
    def change():
        bpy.data.objects["B"].location.z += 4
    global_back_and_opened_again(copy_with_steps_and_b_deleted, 1, change)


def test_global_between_the_steps_of_the_copy():
    """The copy is in the file, with only some of its steps, and is what changed."""
    def change():
        bpy.data.objects["A.001"].location.z += 4
    global_back_and_opened_again(copy_with_steps_and_b_deleted, 3, change)


def test_global_joined_ahead_and_values_changed_while_back():
    def join():
        for o in (T.translate("A", (1, 0, 0)), T.Op("join A+B", T._sel_then(["A", "B"], bpy.ops.object.join), ["A"]),
                  T.translate("A", (0, 1, 0))):
            op(o)
    global_back_and_opened_again(join, 1, move_outside)


def weights():
    # a jump that puts Edit Mode back and the next one over the group is wrong before #459, too: see #497
    runtime._scene_props(C).preserve_modes = False
    op(T.translate("A", (1, 0, 0)))
    bpy.data.objects["A"].vertex_groups.new(name="g").add([0, 1], 0.5, "REPLACE")
    L.tick_like("weights")
    for o in (T.edit_ops("A", 2)[0], T.leave_edit("A"), T.duplicate("B")):
        op(o)


def copy_of_a_copy():
    """A has weights, A.001 is a copy of it, A.002 a copy of A.001, and A.001 is deleted."""
    runtime._scene_props(C).preserve_modes = False      # as weights()
    op(T.translate("A", (1, 0, 0)))
    bpy.data.objects["A"].vertex_groups.new(name="g").add([0, 1], 0.5, "REPLACE")
    L.tick_like("weights")
    for o in (T.duplicate("A"), T.duplicate("A.001"), T.delete(["A.001"]), T.translate("A.002", (3, 0, 0))):
        op(o)


def test_global_a_copy_of_a_copy_whose_first_is_deleted():
    """#459 and #497 together: the step made at opening takes the copies away as the steps that added them have them, whole."""
    global_back_and_opened_again(copy_of_a_copy, 2, move_outside)


def test_global_weights_and_mesh_steps_ahead():
    global_back_and_opened_again(weights, 2, move_outside)


def test_global_weights_nothing_changed():
    global_back_and_opened_again(weights, 2, lambda: None, new=False)


def test_global_shape_keys_nothing_changed():
    global_back_and_opened_again(shape_keys(), 2, lambda: None, new=False)


def painted(name, weight, group="g"):
    ob = bpy.data.objects[name]
    H.enter(ob, "WEIGHT_PAINT")
    ob.vertex_groups[group].add([0, 1, 2], weight, "REPLACE")
    ob.data.update()
    H.commit(ob)
    H.enter(ob, "OBJECT")
    L.tick_like("weights")


def without_names():
    """What each mesh object of the scene is, sorted: place, shape, weights, how many use its mesh. A copy that comes back
    can have the name of its twin, and that is no fault of these tests."""
    obs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    return sorted(repr(([round(x, 3) for x in o.location], [[round(x, 3) for x in v.co] for v in o.data.vertices],
                        [sorted((o.vertex_groups[g.group].name, round(g.weight, 3)) for g in v.groups) for v in o.data.vertices],
                        sum(x.data == o.data for x in obs))) for o in obs)


def weights_ahead_and_opened(make, keys=False):
    """Two groups on A, saved there with the steps of make() ahead, B moved without Hindsight, opened.
    -> {global position: what the scene was there when it was made}"""
    setup()
    runtime.set_global(C, True)
    runtime._scene_props(C).preserve_modes = False
    for g in "gh":
        bpy.data.objects["A"].vertex_groups.new(name=g).add([0, 1], 0.5, "REPLACE")
    for name in ("Basis", "Up") if keys else ():
        bpy.data.objects["A"].shape_key_add(name=name)
    L.tick_like("weights")
    first = where()[1]
    states = {first: without_names()}
    for step in make():
        step()
        states = {g: s for g, s in states.items() if g < where()[0]}
        states[where()[0]] = without_names()
    runtime.global_goto(C, first)
    save_and_change_outside(os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "weights.blend"),
                            lambda: setattr(bpy.data.objects["B"].location, "x", 9))
    return states


def test_global_weights_ahead_on_a_mesh_two_objects_use():
    """#497: A and its linked copy have one mesh, A is deleted ahead with weights painted after going back. What the copy's
    own step has of the weights is older than its steps, so the opening leaves them out: the first positions stay right."""
    back = lambda: runtime.global_goto(C, where()[1] - 1)       # noqa: E731
    states = weights_ahead_and_opened(lambda: (
        lambda: op(T.duplicate("A", linked=True)), lambda: painted("A", .3), lambda: op(T.delete(["A"])), back,
        lambda: painted("A", .9), lambda: painted("A", .6, "h"), lambda: op(T.delete(["A"]))))
    assert {1, 2} <= states.keys(), sorted(states)
    for g in range(where()[1], 0, -1):
        runtime.global_goto(C, g)
        assert g > 2 or without_names() == states[g], f"global position {g}: {without_names()}, not {states[g]}"


def test_global_weights_ahead_on_a_copy_with_its_own_mesh():
    """#497: nothing else uses the copy's mesh, so its weights are taken back with it: every position is right, both ways."""
    states = weights_ahead_and_opened(lambda: (
        lambda: op(T.duplicate("A")), lambda: painted("A.001", .3), lambda: op(T.translate("A.001", (0, 2, 0))),
        lambda: painted("A.001", .9), lambda: op(T.duplicate("B"))))
    assert len(states) == 6, sorted(states)
    assert not runtime._NAMED, "what an opening noted isn't kept after it"
    for g in (*sorted(states, reverse=True), *sorted(states)):
        runtime.global_goto(C, g)
        assert without_names() == states[g], f"global position {g}: {without_names()}, not {states[g]}"


def test_global_what_a_step_on_a_shared_mesh_leaves_out():
    """#497: as above, with shape keys: the step made at opening has neither weights nor shape keys where the copy came."""
    back, made = lambda: runtime.global_goto(C, where()[1] - 1), []         # noqa: E731
    with swapped("_append_outside", lambda real: lambda h, step, *a: made.append(step) or real(h, step, *a)):
        weights_ahead_and_opened(lambda: (
            lambda: op(T.duplicate("A", linked=True)), lambda: painted("A", .3), lambda: op(T.delete(["A"])), back,
            lambda: painted("A", .9), lambda: painted("A", .6, "h"), lambda: op(T.delete(["A"]))), keys=True)
    after = [s.after.arrays for s in made if s.kind == runtime.TOPO]
    assert after and all(after), [s.kind for s in made]
    kept = [k for arrays in after for k in arrays if k.startswith((runtime.meshio.VG_PREFIX, runtime.meshio.SK_PREFIX))]
    assert not kept, kept


def test_global_an_object_that_takes_the_copys_mesh_in_a_step_that_changes_its_own():
    """#497: B's mesh is changed and B gets the copy's mesh, in one operation: that is one step, and not one of data only.
    The copy's mesh isn't the copy's alone then."""
    seen, ids, kinds = [], {}, []

    def both():
        a, b = bpy.data.objects["A.001"], bpy.data.objects["B"]
        b.data.vertices[0].co.z += 1
        b.data.update()
        b.data = a.data
        L.tick_like("both")
        ids.update(copy=idmap.uid_of(a), b=idmap.uid_of(b), mesh=idmap.uid_of(a.data))
        h = runtime.reg().history_for(ids["b"])
        kinds.extend((e.kind, (e.meta.get("extra") or {}).get("mesh")) for e in h.entries)
    with swapped("_mesh_users", lambda real: lambda *a: seen.append(real(*a)) or seen[-1]):
        weights_ahead_and_opened(lambda: (lambda: op(T.duplicate("A")), lambda: painted("A.001", .3), both))
    assert any(kind != runtime.DATA and mesh for kind, mesh in kinds), kinds
    assert seen and all(s and s[ids["mesh"]] == {ids["copy"], ids["b"]} for s in seen), (seen, ids, kinds)


def test_who_uses_a_mesh_by_the_file_and_the_steps():
    """#497: _mesh_users, step by step. One object too few and old weights come back on a mesh others use, one too many
    and the copy's weights don't come back; a step that can't be read, or for which there is no room, gives no answer."""
    setup()
    a, b = (idmap.uid_of(bpy.data.objects[n]) for n in "AB")
    mesh, other = (idmap.uid_of(bpy.data.objects[n].data) for n in "AB")
    none = datarec.MISSING

    class Entry:
        def __init__(self, seq, target, path, was, now, kind=runtime.DATA, extra=None):
            self.seq, self.target, self.kind, self.meta = seq, target, kind, {"extra": extra and {"mesh": extra}}
            self.records = [runtime.DataChange("scene" if ":" in path else "rna", target, {path: (was, now)})]

    def history(*entries):
        return types.SimpleNamespace(entries=entries, step=lambda i: None if entries[i] is unread else entries[i])
    use = {"data": mesh}
    scene = history(Entry(1, "S", "body:earlier", use, none), Entry(3, "S", "body:new", none, use),
                    Entry(5, "S", "body:deleted", use, none), Entry(8, "S", "body:new", {"data": other}, none))
    steps_of = history(Entry(2, "left before", "data", other, "x"), Entry(4, "came", "data", {"linked": 1}, mesh),
                       Entry(6, "left", "data", mesh, "x", runtime.TOPO, "left"), Entry(7, "drawn on", "data", mesh, "x", runtime.TOPO))
    unread = None

    def users(room=99, added=("new",), noted=False):
        if not noted:
            runtime._NAMED.clear()
        left = [room]
        out = runtime._mesh_users(scene, added, left)
        assert left == [room], "the steps ahead need that room"
        return out

    def take(left, entries):
        left[0] -= len(entries)
        return left[0] >= 0
    want = {mesh: {a, "new", "deleted", "came", "left"}, other: {b, "new"}}
    try:
        with swapped("_take", lambda real: take), swapped("_REG", lambda real: types.SimpleNamespace(
                histories={"scene": scene, "other": steps_of})):
            got = users()
            assert {m: got[m] for m in want} == want, got
            assert users(room=0, noted=True) == got, "what is noted already needs no room"
            assert users(room=0) is None
            assert users(added=("new", "never came")) is None
            for unread in (scene.entries[2], steps_of.entries[1]):
                assert users() is None, unread.seq
    finally:
        runtime._NAMED.clear()


def deleted(name):
    ob = bpy.data.objects[name]
    me = ob.data
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)


def test_global_an_object_with_steps_ahead_is_deleted():
    """Nothing has it any more, so it can't come back; its steps and every other object's do."""
    global_back_and_opened_again(copy_with_steps_and_b_deleted, 1, lambda: deleted("B"), lost=("B",))


def test_global_the_copy_with_steps_ahead_is_deleted():
    """At position 3 the copy is in the file and has steps on both sides. Expected failure, #503: going forward again the copy
    has another shape at 2 to 6. Everything else is checked, and one wrong position more or less fails: then change #503, too."""
    wrong = []
    global_back_and_opened_again(copy_with_steps_and_b_deleted, 3, lambda: deleted("A.001"), lost=("A.001",), wrong=wrong)
    assert [w[:2] for w in wrong] == [(again, g) for again in (False, True) for g in range(2, 7)], wrong
    for _, _, said in wrong:            # the copy's shape and nothing else
        assert re.match(r"global position \d: \['/A\.001/mesh/co: [^']*'\]; ", said), said


def test_global_two_scenes():
    """Steps in two scenes, those ahead in both; the change is in the one that isn't open."""
    def make():
        op(T.translate("A", (1, 0, 0)))
        first, ob = C.scene, bpy.data.objects.new("Other", bpy.data.meshes["Cube"].copy())
        second = bpy.data.scenes.new("Second")
        second.collection.objects.link(ob)
        datarec.set_tracked(second, True)
        datarec.set_tracked(ob, True)
        L.tick_like("another scene")
        for scene, way in ((first, 2), (second, 3), (first, 4), (second, 5)):
            C.window.scene = scene
            name = "A" if scene == first else "Other"
            bpy.data.objects[name].location.z += way
            C.view_layer.update()
            L.tick_like("move")
        C.window.scene = first

    def change():
        bpy.data.objects["Other"].location.x += 7
    global_back_and_opened_again(make, 3, change)


def shape_keys(o=None):
    def make():
        ob = bpy.data.objects["A"]
        ob.shape_key_add(name="Basis")
        ob.shape_key_add(name="Up").data[0].co.z += 1
        L.tick_like("shape keys")
        for x in (T.translate("A", (1, 0, 0)), *(T.edit_ops("A", 2)[:1] + [T.leave_edit("A")] if o else ()), T.shade("A", True),
                  T.duplicate("B")):
            op(x)
    return make


def test_global_shape_keys():
    global_back_and_opened_again(shape_keys(), 2, move_outside)


def test_global_shape_keys_and_mesh_steps_ahead():
    global_back_and_opened_again(shape_keys("mesh"), 2, move_outside)


def test_global_opening_with_many_objects():
    """#459: comparing the file with how it was saved, once for all objects, makes opening at most 5% slower."""
    setup()
    me = bpy.data.meshes["Cube"]
    for i in range(5000):
        C.scene.collection.objects.link(bpy.data.objects.new(f"many{i}", me.copy()))
    L.track_all()
    runtime.set_global(C, True)
    op(T.translate("A", (1, 0, 0)))
    op(T.translate("A", (1, 0, 0)))
    runtime.global_goto(C, where()[1] - 1)
    before = where()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "many.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)      # the first opening is always the quickest: it may not count for one side
    real, calls, took = runtime._back_together, [], {True: [], False: []}
    try:
        for compared in (False, True) * 4:
            runtime._back_together = (lambda *a: calls.append(1) or real(*a)) if compared else lambda *a: []
            t = time.perf_counter()
            bpy.ops.wm.open_mainfile(filepath=path)
            took[compared].append(time.perf_counter() - t)
            assert where() == before
    finally:
        runtime._back_together = real
    assert len(calls) == 4
    print("opening, without and with the comparison:", [[f"{x:.2f}" for x in took[c]] for c in (False, True)])
    assert min(took[True]) <= 1.05 * min(took[False]), took


def test_global_saved_in_edit_mode_while_back():
    """#459: A's mesh steps ahead can't be played onto a mesh in Edit Mode as they are for others; A gets to its end
    the way a paused object does."""
    def make():
        for o in (T.translate("A", (1, 0, 0)), T.edit_ops("A", 2)[0], T.leave_edit("A"), T.duplicate("A")):
            op(o)

    def change():
        T.select("A")
        move_outside()
        bpy.ops.object.mode_set(mode="EDIT")
    global_back_and_opened_again(make, 1, change)


def a_and_b():
    for o in (T.translate("A", (1, 0, 0)), T.translate("B", (0, 1, 0)), T.translate("A", (0, 0, 1)),
              T.translate("B", (0, 0, 2))):
        op(o)


def a_and_b_then_pause_b():
    a_and_b()
    runtime.history_of(bpy.data.objects["B"]).enabled = False


def test_global_one_paused():
    """#459: each history on its own: B is paused, and what was changed on A is still a step."""
    global_back_and_opened_again(a_and_b_then_pause_b, 2, move_outside)
    assert not runtime.history_of(bpy.data.objects["B"]).enabled, "the pause stays"


def test_global_appended_and_linked_ahead():
    def make():
        lib = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "lib.blend")
        o = bpy.data.objects.new("Lib", bpy.data.objects["B"].data.copy())
        bpy.data.libraries.write(lib, {o})
        bpy.data.objects.remove(o)
        op(T.translate("A", (1, 0, 0)))
        for link in (False, True):
            with bpy.data.libraries.load(lib, link=link) as (_src, dst):
                dst.objects = ["Lib"]
            C.scene.collection.objects.link(dst.objects[0])
            L.tick_like("lib")
        op(T.translate("A", (0, 1, 0)))
    global_back_and_opened_again(make, 1, move_outside)


@contextlib.contextmanager
def swapped(name, value, where=runtime):
    real = getattr(where, name)
    setattr(where, name, value(real))
    try:
        yield
    finally:
        setattr(where, name, real)


def test_global_a_fault_after_the_outside_step_was_added():
    """#459: the step for A's mesh is in the history when reading A goes wrong: no locked step after it."""
    added, hit = [], []

    def adds(real):
        def append(h, step):
            real(h, step)
            added.append(h.members[0])
        return append

    def breaks(real):
        def refs(u, miss):
            if u in added and not hit:
                hit.append(u)
                raise ValueError("planted")
            real(u, miss)
        return refs

    @contextlib.contextmanager
    def fault():
        with swapped("_append_outside", adds), swapped("_restore_missing_refs", breaks):
            yield
    global_back_and_opened_again(head_and_copy, 2, lambda: (move_outside(), move_a_vertex()), fault=fault)
    assert len(hit) == 1, hit


def locked_after_an_end_out_of_reach(around=contextlib.nullcontext, fault=contextlib.nullcontext):
    """a_and_b, back to 1, saved, A moved without Hindsight, opened; A can't get to its end. The change is a locked step
    after all of A's, every step is still in the file, the sentence says so, and B's steps still play."""
    setup()
    runtime.set_global(C, True)
    b = bpy.data.objects["B"].location.copy()
    a_and_b()
    runtime.global_goto(C, 1)
    before = {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values()}
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "locked.blend")
    with around():
        outside = save_and_change_outside(path, move_outside, fault=fault)
    assert any("A was changed" in x and "can't go back to the" in x for _level, x in runtime.load_notes), runtime.load_notes
    for again in (False, True):
        assert state() == outside, "opening the file changes nothing in it"
        hs = runtime.reg().histories
        assert all([e.seq for e in hs[u].entries][:len(was)] == was for u, was in before.items()), (before, positions())
        h = runtime.history_of(bpy.data.objects["A"])
        assert len(h.entries) == len(before[h.uid]) + 1 == h.cursor == h.reach()[0], (h.reach(), positions())
        if not again:
            path = path.replace("locked", "again")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
    runtime.set_global(C, False)
    T.select("B")
    for i, by in ((0, (0, 0, 0)), (1, (0, 1, 0)), (2, (0, 1, 2)), (0, (0, 0, 0))):
        runtime.goto(C, i)
        got = bpy.data.objects["B"].location - b
        assert (got - type(got)(by)).length < 1e-5, (i, tuple(got), by)


def test_global_nothing_may_be_unpacked_while_opening():
    locked_after_an_end_out_of_reach(fault=lambda: swapped("OPENING_MAX", lambda _real: 0))


def test_global_opening_with_room_for_just_the_steps_ahead():
    """The steps ahead are read twice: what _back_together kept for a history is there again when it is its turn."""
    def just(real):
        def back_together(saved, changed, left, same):
            ahead = [runtime.unpacked_size(e.blob) for h in runtime.reg().histories.values() for e in h.entries[h.cursor:]]
            left[0] = sum(n for n, _most in ahead) + max(most for _n, most in ahead)
            return real(saved, changed, left, same)
        return back_together
    global_back_and_opened_again(a_and_b, 2, move_outside, fault=lambda: swapped("_back_together", just))


def test_global_a_step_of_a_newer_version_ahead():
    def newer(real):
        def later_build(*a, **k):           # A's second step as a later build may write it
            index, parts = real(*a, **k)
            uid = runtime.history_of(bpy.data.objects["A"]).uid
            return swap_step(index, parts, uid, 1, as_encoding(steps(parts[uid])[1]))
        return later_build
    locked_after_an_end_out_of_reach(lambda: swapped("registry_to_format5", newer, persistence.persist))


def paused_with_a_copy_ahead():
    a_and_b()
    op(T.duplicate("A"))
    runtime.history_of(bpy.data.objects["B"]).enabled = False


def crashed_after_opening(path):
    """In another process: changed without Hindsight while the position was back, opened, nothing saved, killed."""
    setup()
    SETTINGS.crash_recovery = "INTERRUPTED"
    runtime.set_global(C, True)
    paused_with_a_copy_ahead()
    for z in (2, -2):                       # at its end C is as in the file: no step for it, but its position moves
        op(T.translate("C", (0, 0, z)))
    states = []
    for g in range(where()[1] + 1):
        runtime.global_goto(C, g)
        states.append(scene_states())
    runtime.global_goto(C, 2)
    save_and_change_outside(path, move_outside)
    with open(path + ".states", "wb") as f:
        pickle.dump((states, scene_states()), f)
    os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))    # no exit handler runs, as in a crash


def test_global_a_crash_after_opening_loses_nothing():
    path = os.path.join(tempfile.mkdtemp(prefix="hs_outside_"), "crash.blend")
    exe = bpy.app.binary_path               # empty in the bpy module
    cmd = [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python"] if exe else [sys.executable]
    p = subprocess.run([*cmd, os.path.abspath(__file__), *(["--"] if exe else []), "crash", path], timeout=120,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert p.returncode == (15 if os.name == "nt" else -9), (p.returncode, p.stdout[-1500:])
    with open(path + ".states", "rb") as f:
        states, saved = pickle.load(f)
    setup()
    SETTINGS.crash_recovery = "INTERRUPTED"
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    n = len(states) - 1
    assert scene_states() == saved, "opening the file changes nothing in it"
    assert where() == (n + 1, n + 1), (where(), n, runtime.load_notes, positions())
    for g in (*range(n, -1, -1), *range(n + 1), n + 1):
        runtime.global_goto(C, g)
        is_as(saved if g > n else states[g], g)


if "crash" in sys.argv:
    crashed_after_opening(sys.argv[-1])


for fn in (test_record_everything_switched_off_and_on, test_paused_and_resumed, test_values_changed_without_hindsight,
           test_mesh_changed_without_hindsight, test_mesh_changed_without_hindsight_bridged_by_the_backup,
           test_saving_normally_never_raises_the_alarm,
           test_excluded_by_collection_filtering, test_hidden_in_another_view_layer,
           test_blake2b_prints_saved_normally_never_raise_the_alarm, test_mesh_changed_without_hindsight_against_blake2b_prints,
           test_bridged_by_the_backup_against_blake2b_prints, test_an_unknown_tag_counts_as_changed,
           test_moved_without_hindsight_while_back_keeps_the_steps_ahead,
           test_moved_in_sculpt_mode_while_back_keeps_the_steps_ahead,
           test_mesh_changed_while_back_keeps_the_steps_ahead,
           test_mesh_and_values_changed_while_back_keep_the_steps_ahead,
           test_mesh_changed_while_back_without_a_backup_keeps_the_steps_ahead,
           test_mesh_switched_ahead_and_values_changed_while_back_keeps_the_steps,
           test_joined_ahead_and_values_changed_while_back_keeps_the_steps,
           test_joined_ahead_and_mesh_changed_while_back_keeps_the_steps,
           test_nothing_changed_while_back_stays_at_the_position,
           test_another_blenders_values_while_back_keep_the_steps_ahead,
           test_objects_added_and_deleted_ahead_come_back_after_a_change_while_back,
           test_global_values_changed_while_back,
           test_global_mesh_changed_while_back,
           test_global_mesh_changed_while_back_without_a_backup,
           test_global_mesh_and_values_changed_while_back,
           test_global_nothing_changed_while_back,
           test_global_only_another_version_while_back,
           test_global_objects_added_and_deleted_ahead_with_their_own_steps,
           test_global_the_object_deleted_ahead_is_the_one_changed,
           test_global_between_the_steps_of_the_copy,
           test_global_an_object_with_steps_ahead_is_deleted,
           test_global_the_copy_with_steps_ahead_is_deleted,
           test_global_two_scenes, test_global_shape_keys,
           test_global_shape_keys_and_mesh_steps_ahead, test_global_opening_with_many_objects,
           test_global_joined_ahead_and_values_changed_while_back,
           test_global_a_copy_of_a_copy_whose_first_is_deleted,
           test_global_weights_and_mesh_steps_ahead, test_global_weights_nothing_changed,
           test_global_weights_ahead_on_a_mesh_two_objects_use, test_global_weights_ahead_on_a_copy_with_its_own_mesh,
           test_global_what_a_step_on_a_shared_mesh_leaves_out,
           test_global_an_object_that_takes_the_copys_mesh_in_a_step_that_changes_its_own,
           test_who_uses_a_mesh_by_the_file_and_the_steps,
           test_global_shape_keys_nothing_changed,
           test_global_saved_in_edit_mode_while_back, test_global_one_paused,
           test_global_appended_and_linked_ahead, test_global_a_fault_after_the_outside_step_was_added,
           test_global_nothing_may_be_unpacked_while_opening,
           test_global_opening_with_room_for_just_the_steps_ahead, test_global_a_step_of_a_newer_version_ahead,
           test_global_only_an_inner_number_changed_while_back, test_global_a_kept_one_really_changed_while_back,
           test_global_a_crash_after_opening_loses_nothing):
    H.run(fn)
H.finish()
