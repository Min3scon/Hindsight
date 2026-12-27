"""#868: a material and an action a person kept with a fake user are in the file, fake user on, after the object's own
timeline went to its start (which uses them) and back to its end, and in the saved file; not so what they cleared or deleted at the start.

Run: blender -b --factory-startup --python tests/test_bl_unused_kept.py (or tests/run_tests.py).
"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from hindsight.bl import adapters, datarec, idmap, prefs, runtime


def done(label=None):
    for _ in (0, 1):
        bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
        label and datarec.finish_operation(label)


def start(kind, use, unuse):
    H.fresh(); bpy.ops.mesh.primitive_cube_add(); ob = bpy.context.object
    prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.context.scene.hindsight.use_global = False; use(ob)
    datarec.set_file_tracked(True); done("Start")          # it was there before the first step
    unuse(ob); getattr(bpy.data, kind)["Kept"].use_fake_user = True; done("Unlink")
    return ob, runtime.reg().history_for(idmap.uid_of(ob))


def walk(kind, use, unuse):
    count = lambda: sum(len(h.entries) for h in runtime.reg().all())
    h = start(kind, use, unuse)[1]; n = count()
    for pos in (0, len(h.entries), 0, len(h.entries)):
        runtime._goto_history(h, pos, True); done("Look")          # (the next operation reads what is unused again)
        assert "Kept" in getattr(bpy.data, kind), f"{kind}: gone at {pos}"
        assert n == count(), f"{kind}: a step nobody made at {pos}"
    assert getattr(bpy.data, kind)["Kept"].use_fake_user, f"{kind}: its fake user is off"
    path = os.path.join(tempfile.mkdtemp(), "kept.blend"); bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path)
    assert "Kept" in getattr(bpy.data, kind), f"{kind}: not in the saved file"
    done("Look"); assert n == count(), f"{kind}: opening the file made a step"


MAT = "materials", lambda ob: ob.data.materials.append(bpy.data.materials.new("Kept")), lambda ob: ob.data.materials.clear()


def test_a_material_kept_with_a_fake_user(): walk(*MAT)


def test_cleared_or_deleted_at_the_start_wins():
    for act in (MAT[2], lambda ob: bpy.data.materials.remove(bpy.data.materials["Kept"])):
        ob, h = start(*MAT); runtime._goto_history(h, 0, True); done(); act(ob); done("Act")
        for pos in (0, len(h.entries)): runtime._goto_history(h, pos, True); done()
        m = bpy.data.materials.get("Kept"); assert m is None or act is MAT[2] and not m.use_fake_user, "back by itself"


def test_one_held_drag_there_and_back():
    h, c = start(*MAT)[1], []; end = len(h.entries)
    for pos, final in ((0, False), (end, False), (end, True)): runtime.goto(bpy.context, pos, final=final, compared=c); done()
    assert bpy.data.materials["Kept"].use_fake_user and len(h.entries) == end


def test_an_action_kept_with_a_fake_user():
    walk("actions", lambda ob: (ob.keyframe_insert("location", frame=1), setattr(ob.animation_data.action, "name", "Kept")), lambda ob: setattr(ob.animation_data, "action", None))
    ob = bpy.context.object; ob.animation_data.action = a = bpy.data.actions["Kept"]; adapters.loose._KEPT[idmap.claim(a)] = False
    adapters.loose._queue_left_action(ob, lambda path: []); assert not adapters.loose._LOOSE_GONE, "goes with its object"


there = lambda: (m := bpy.data.materials.get("Kept")) and (m.use_fake_user, m.users - m.use_fake_user)      # (kept, used by)
steps = lambda: sorted((h.uid, e.seq) for h in runtime.reg().all() for e in h.entries)


def test_global_history_takes_a_kept_material_away_before_its_making():
    for made in (True, False):             # made by a step; there, kept and unused, before the first one
        H.fresh(); bpy.ops.mesh.primitive_cube_add(); ob = bpy.context.object; mats = ob.data.materials
        prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.context.scene.hindsight.use_global = True
        if not made: bpy.data.materials.new("Kept").use_fake_user = True
        datarec.set_file_tracked(True); done("Start")
        mats.append(bpy.data.materials.new("Kept") if made else bpy.data.materials["Kept"]); bpy.data.materials["Kept"].use_fake_user = False; done("Use")
        mats.clear(); bpy.data.materials["Kept"].use_fake_user = True; done("Keep")
        end, was, first, seen = runtime.scrub_info(bpy.context)["len"], steps(), None if made else (True, 0), []

        def go(pos, final=True, c=False):
            runtime.goto(bpy.context, pos, final=final, compared=c); done()
            want = first if pos == 0 else (True, 0) if pos == end else None
            if pos in (0, end) and there() != want: seen.append((pos, there()))
            assert steps() == was, f"steps cut or made at {pos}"
            return there()

        assert (False, 1) in [go(p) for p in range(end - 1, -1, -1)], "not used at its making"
        for p in range(1, end + 1): go(p)
        go(0); go(end)
        held = []; [go(p, False, held) for p in (*range(end - 1, -1, -1), *range(1, end + 1))]; go(end, True, held)
        for pos, other in ((0, end), (end, 0)):
            go(pos); path = os.path.join(tempfile.mkdtemp(), "kept.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path); done("Look"); go(pos); go(other); go(pos)
        assert not seen, f"made by a step: {made}; wrong at {seen}"


def test_a_scene_step_made_while_the_object_stands_back_keeps_it():
    ob, h = start(*MAT); end = len(h.entries); runtime._goto_history(h, 0, True); done()
    bpy.data.texts.new("Note"); done("Text"); sc = runtime.reg().history_for(idmap.uid_of(bpy.context.scene)); n = len(sc.entries)
    was = steps()
    for pos in (n - 1, n, n - 1): runtime._goto_history(sc, pos, True); done()
    runtime._goto_history(h, end, True); done()
    assert there() == (True, 0) and steps() == was, there()


def test_global_history_keeps_an_asset_mark():
    H.fresh(); bpy.ops.mesh.primitive_cube_add(); mats = bpy.context.object.data.materials
    prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.context.scene.hindsight.use_global = True; datarec.set_file_tracked(True); done("Start")
    mats.append(bpy.data.materials.new("Kept")); done("Use"); bpy.data.materials["Kept"].asset_mark(); done("Mark"); mats.clear(); done("Clear")
    end, was = runtime.scrub_info(bpy.context)["len"], steps()
    for p in (*range(end - 1, -1, -1), *range(1, end + 1)): runtime.goto(bpy.context, p); done()
    assert there() == (True, 0) and bpy.data.materials["Kept"].asset_data and steps() == was, there()


for fn in (test_a_material_kept_with_a_fake_user, test_one_held_drag_there_and_back, test_cleared_or_deleted_at_the_start_wins, test_an_action_kept_with_a_fake_user,
           test_global_history_takes_a_kept_material_away_before_its_making, test_a_scene_step_made_while_the_object_stands_back_keeps_it,
           test_global_history_keeps_an_asset_mark):
    H.run(fn)
H.finish()
