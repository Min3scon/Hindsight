import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A file recorded by an older Hindsight (tests/fixtures/old_records) lacks what is recorded since: mirror, the data's
name, shadows, Pin to Last, mist, ambient occlusion, bake settings, Use Nodes. Lacking means unknown, not changed: no step
nobody made on opening, in the first edit or in a jump over the old steps; and from then on they are steps."""
import shutil
import tempfile

import bpy

import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime

FILES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "old_records")
D = bpy.data


def steps() -> list:
    es = sorted((e for h in runtime.reg().histories.values() for e in h.entries), key=lambda e: e.seq)
    return [(e.seq, e.meta.get("label")) for e in es]


def values(seq) -> list:
    """What a step holds: (path, what differs), to see in the log why there is a step nobody made."""
    e = next(e for h in runtime.reg().histories.values() for e in h.entries if e.seq == seq)
    return [(p, _differs(a, b)) for r in e.load().records for p, (a, b) in r.changes.items()]


def _differs(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: _differs(a.get(k, "LACKS"), b.get(k, "LACKS")) for k in {**a, **b} if a.get(k) != b.get(k)}
    return f"{a!r:.60} -> {b!r:.60}"


def tick(label="Change"):
    bpy.context.view_layer.update()
    L.tick_like(label)


def new_values() -> tuple:
    o, s = D.objects["O"], bpy.context.scene
    return (o.use_mesh_mirror_x, o.data.use_mirror_y, o.data.name, o.display.show_shadows,
            o.modifiers["Bevel"].use_pin_to_last, s.world.mist_settings.start, s.world.light_settings.distance,
            s.render.bake.margin)


def opened(name):
    at = os.path.join(tempfile.mkdtemp(prefix="hs_old_"), name)
    shutil.copy(os.path.join(FILES, name), at)
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    prefs.FORCE["record_kinds"] = None
    bpy.ops.wm.open_mainfile(filepath=at)
    tick()


def check(name):
    opened(name)
    first, had, bad = steps(), new_values(), []
    print("    opened:", [x for _s, x in first])
    if len(first) != 8:
        bad.append(("opening made or lost steps", first[8:] or len(first)))
        for seq, _label in first[8:]:
            print("    WHY", seq, *values(seq), sep="\n        ")
    n = len(first)
    for p in (n - 1, 0, 3, n):                      # over every old step, both ways
        runtime.global_goto(bpy.context, p)
        tick()
        if steps() != first:
            bad.append((f"jump to {p}", [x for x in steps() if x not in first], len(first) - len(steps())))
            break
        if new_values() != had:
            bad.append((f"jump to {p} changed", new_values(), had))
    for what, change in (
            ("Move", lambda: setattr(D.objects["O"].location, "y", 2.0)),
            ("lamp", lambda: setattr(D.objects["Lamp"].data, "energy", 70.0)),
            ("sky", lambda: setattr(bpy.context.scene.world, "color", (0, 0, 1))),
            ("mirror", lambda: setattr(D.objects["O"], "use_mesh_mirror_x", False)),
            ("mesh name", lambda: setattr(D.objects["O"].data, "name", "Other")),
            ("pin", lambda: setattr(D.objects["O"].modifiers["Bevel"], "use_pin_to_last", False)),
            ("mist", lambda: setattr(bpy.context.scene.world.mist_settings, "start", 9.0)),
            ("bake", lambda: setattr(bpy.context.scene.render.bake, "margin", 9))):
        was = steps()
        change()
        tick()
        new = [x for x in steps() if x not in was]
        print(f"    {what}: {[x for _s, x in new]}")
        if len(new) != 1:
            bad.append((what, "steps", new))
    assert not bad, bad


def make(name):
    def test():
        check(name)
    test.__name__ = "test_" + name.replace(".blend", "").replace(".", "_").replace("-", "_")
    return test


OUTSIDE = "Changes Outside Hindsight"


def outside_labels() -> list:
    return [x for _s, x in steps() if x == OUTSIDE]


def changed_without_hindsight(name, change):
    """The file, changed and saved in a session without Hindsight, opened again with it."""
    at = os.path.join(tempfile.mkdtemp(prefix="hs_old_"), os.path.basename(name))
    shutil.copy(os.path.join(FILES, name), at)
    H.fresh()
    hindsight.unregister()
    try:
        bpy.ops.wm.open_mainfile(filepath=at)
        change()
        bpy.context.view_layer.update()
        bpy.ops.wm.save_mainfile()
    finally:
        bpy.ops.wm.read_factory_settings(use_empty=True)    # (switched on with the file open, it would record there)
        hindsight.register()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    prefs.FORCE["record_kinds"] = None
    bpy.ops.wm.open_mainfile(filepath=at)
    tick()


def test_settings_changed_outside_are_taken_over():
    def change():
        D.objects["O"].modifiers["Bevel"].width = 0.7
        D.objects["Lamp"].data.energy = 90.0
        bpy.context.scene.render.resolution_x = 800

    def now():
        return (round(D.objects["O"].modifiers["Bevel"].width, 3), D.objects["Lamp"].data.energy,
                bpy.context.scene.render.resolution_x)
    changed_without_hindsight("land_bpy42.blend", change)
    assert now() == (0.7, 90.0, 800), now()
    assert len(steps()) == 8 and not outside_labels(), steps()


def test_an_object_added_or_deleted_outside_is_one_step():
    def add():
        bpy.context.scene.collection.objects.link(D.objects.new("New", None))
    bad = []
    for what, change in (("added", add), ("deleted", lambda: D.objects.remove(D.objects["Lamp"]))):
        changed_without_hindsight("land_bpy42.blend", change)
        if len(outside_labels()) != 1:
            bad.append((what, [[p for p, _d in values(s)] for s, x in steps() if x == OUTSIDE]))
    assert not bad, bad


def file_of_an_older_hindsight() -> str:
    """A curve moved once, in a file that says another Hindsight saved it."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    prefs.FORCE["record_kinds"] = None
    cu = D.curves.new("Wire", "CURVE")
    cu.splines.new("POLY").points.add(3)
    ob = D.objects.new("Wire", cu)
    bpy.context.scene.collection.objects.link(ob)
    datarec.set_tracked(ob, True)
    datarec.finish_operation("baseline")
    ob.location.x = 1.0
    tick("Move")
    at = os.path.join(tempfile.mkdtemp(prefix="hs_old_"), "curve.blend")
    was = runtime._made_by
    runtime._made_by = lambda: ["0.9.0", [4, 2, 0]]
    try:
        bpy.ops.wm.save_as_mainfile(filepath=at)
    finally:
        runtime._made_by = was
    return at


def test_geometry_changed_outside_is_one_step():
    def mesh():
        D.objects["O"].data.vertices[0].co.z += 1.0

    def curve():
        D.objects["Wire"].data.splines[0].points[1].co = (5, 0, 0, 1)
    bad = []
    for what, name, change, z in (
            ("mesh", "land_bpy42.blend", mesh, lambda: round(D.objects["O"].data.vertices[0].co.z, 4)),
            ("curve", file_of_an_older_hindsight(), curve, lambda: D.objects["Wire"].data.splines[0].points[1].co.x)):
        changed_without_hindsight(name, change)
        at = [i for i, (_s, x) in enumerate(steps()) if x == OUTSIDE]
        after, n, jumped = z(), len(steps()), None
        if len(at) == 1:                        # the step goes back and forward
            runtime.global_goto(bpy.context, at[0])
            before = z()
            runtime.global_goto(bpy.context, n)
            tick()
            jumped = (before != after, z() == after, len(steps()) == n)
        if jumped != (True, True, True):
            bad.append((what, steps(), jumped))
    assert not bad, bad


def test_blenders_undo_after_a_jump_makes_no_step():
    opened("land_bpy42.blend")
    first = steps()
    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        bpy.ops.ed.undo_push(message="start")
        had = [(new_values(), D.objects["O"].location.x)]
        runtime.global_goto(bpy.context, 0)
        tick()
        had.append((new_values(), D.objects["O"].location.x))
        for what, op, want in (("undo", bpy.ops.ed.undo, 0), ("redo", bpy.ops.ed.redo, 1), ("undo again", bpy.ops.ed.undo, 0)):
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
                op()
            tick()
            now = (new_values(), D.objects["O"].location.x)
            assert steps() == first and now == had[want], (what, steps(), now, had[want])
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False
    D.objects["O"].location.y = 3.0
    tick("Move")
    assert len(steps()) == len(first) + 1, steps()


if __name__ == "__main__":
    H.run(test_geometry_changed_outside_is_one_step)
    H.run(test_blenders_undo_after_a_jump_makes_no_step)
    H.run(test_settings_changed_outside_are_taken_over)
    H.run(test_an_object_added_or_deleted_outside_is_one_step)
    files = sorted(f for f in os.listdir(FILES) if f.endswith(".blend"))
    assert files, "no files"
    for f in files:
        if "bpy53" in f and bpy.app.version < (5, 3, 0):
            continue                # Blender 4.2 doesn't open a file of 5.3
        H.run(make(f))
    H.finish()
