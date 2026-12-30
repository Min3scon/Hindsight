"""#110: with Record everything, making and deleting a scene is taken back. Going back over its making
removes it (what only it held stays in the file, as Blender's own deletion leaves it); going back over its
deletion makes it again exactly (its settings, view layers, world, collections and objects) with its id, so
its own history carries on; forward the other way round. Hindsight's own scene settings (Use Global,
Preserve Modes, Movie Mode) aren't recorded, so a scene made again has them at their defaults. The window
layout (workspaces, screens) is never recorded: Blender's Python API can't put a screen's areas back, and
Blender's own undo leaves the layout alone too."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import adapters, datarec, idmap, log, prefs, runtime


def _r(v):
    return tuple(round(x, 4) for x in v)


def read():
    """What a user sees of the scene "Made" (None: there is none)."""
    sc = bpy.data.scenes.get("Made")
    if sc is None:
        return None
    tri = bpy.data.objects.get("MadeTri")
    return (idmap.uid_of(sc), sc.frame_end, sc.render.resolution_x, sc.get("note"),
            sc.world.name if sc.world else None,
            tuple((v.name, v.use_pass_z) for v in sc.view_layers),
            tuple(sorted((o.name, _r(o.location)) for o in sc.objects)),
            tuple(c.name for c in sc.collection.children),
            tuple(sorted(o.name for o in sc.collection.objects)),
            tuple(_r(v.co) for v in tri.data.vertices) if tri is not None and tri.users else None)


def make():
    sc = bpy.data.scenes.new("Made")
    sc.frame_end = 50
    sc.render.resolution_x = 640
    sc["note"] = "hi"
    sc.world = bpy.data.worlds.new("MadeWorld")
    sc.view_layers[0].use_pass_z = True
    ob = bpy.data.objects.new("MadeEmpty", None)
    ob.location = (1, 2, 3)
    sc.collection.objects.link(ob)
    c = bpy.data.collections.new("MadeColl")
    sc.collection.children.link(c)
    me = bpy.data.meshes.new("MadeMesh")
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    c.objects.link(bpy.data.objects.new("MadeTri", me))


def change():
    sc = bpy.data.scenes["Made"]
    sc.frame_end = 77
    sc.view_layers.new("Second")
    bpy.data.objects["MadeEmpty"].location.x = 5


def delete():
    bpy.data.scenes.remove(bpy.data.scenes["Made"])


OPS = (("New Scene", make), ("change", change), ("Delete Scene", delete))


def _run(ops=OPS, look=read):
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    states, seqs = [look()], [L.max_seq()]
    for label, fn in ops:
        fn()
        L.tick_like(label)
        states.append(look())
        seqs.append(L.max_seq())
    return states, seqs


def _walk(states, seqs, where="", look=read):
    errors, keep = [], log.error_once
    log.error_once = lambda key, text, exc=None: errors.append(text)
    try:
        for i in list(range(len(states) - 1, -1, -1)) + list(range(len(states))):
            L.goto_after(seqs[i])
            assert look() == states[i], (where, i, look(), states[i])
    finally:
        log.error_once = keep
    assert not errors, errors


def test_a_scene_made_changed_and_deleted():
    states, seqs = _run()
    assert states[0] is None and states[-1] is None and None not in states[1:3] and states[1] != states[2], states
    assert len(set(seqs)) == len(seqs), seqs          # making and deleting are steps
    _walk(states, seqs)


def test_a_window_that_shows_the_scene_gets_another_one():
    """Going back over a scene's making removes it. Every window that showed it shows another scene then: one left
    without a scene crashes Blender 4.2 (its own remove only looks after the window in use)."""
    states, seqs = _run(OPS[:1])
    win = bpy.context.window_manager.windows[0]
    win.scene = bpy.data.scenes["Made"]
    steps = {(u, e.seq) for u, h in runtime.reg().histories.items() for e in h.entries}
    L.goto_after(seqs[0])
    assert read() is None and win.scene == bpy.data.scenes["Scene"], (read(), win.scene)
    L.goto_after(seqs[1])
    assert read() == states[1], (read(), states[1])
    assert {(u, e.seq) for u, h in runtime.reg().histories.items() for e in h.entries} == steps


def test_a_scene_made_again_keeps_its_history():
    """Going back over the deletion makes the scene again with its id: its history goes on from there."""
    states, seqs = _run()
    uid = states[1][0]
    h = runtime.reg().history_for(uid)
    assert h is not None, uid
    L.goto_after(seqs[2])
    assert read() == states[2], (read(), states[2])
    assert runtime.reg().history_for(idmap.uid_of(bpy.data.scenes["Made"])) is h
    bpy.data.scenes["Made"].frame_end = 99
    L.tick_like("change again")
    assert h.cursor == len(h.entries) and read()[1] == 99, (h.cursor, len(h.entries), read())
    L.goto_after(seqs[2])
    assert read() == states[2], (read(), states[2])


def test_a_movie_keeps_the_scene_it_goes_back_over():
    """A render waits for Movie Mode's jump, and Blender's removal of a scene waits for the render: it hung for good.
    And Create time lapse in a scene that was made as a step removed the scene under itself."""
    from hindsight.bl import runtime
    states, seqs = _run(OPS[:2])
    steps = lambda: sorted((h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries)
    was = steps()
    for _ in range(2):
        for seq, want in ((seqs[0], ()), (seqs[-1], ("MadeEmpty", "MadeTri"))):
            runtime.goto._movie = True          # as Movie Mode shows a frame
            try:
                L.goto_after(seq)
            finally:
                runtime.goto._movie = False
            sc = bpy.data.scenes.get("Made")
            assert sc is not None and tuple(sorted(o.name for o in sc.objects)) == want, (sc, want)
            L.tick_like("look")
            assert steps() == was, "looking at the kept scene made or cut a step"
    assert read() == states[-1], (read(), states[-1])
    _walk(states, seqs, "after the movie")      # any other jump removes it and makes it again


def test_blenders_undo_and_redo_of_a_movies_way_over_a_kept_scene():
    """Blender's undo of Create time lapse in a scene that was made as a step: an object with one step of its own took
    it for that step and Blender's redo couldn't take it back, so the last frame showed the object without it."""
    states, seqs = _run(OPS[:2])
    steps = lambda: sorted((h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries)
    was = steps()
    bpy.ops.ed.undo_push(message="before")
    runtime.goto._movie = True          # as Movie Mode shows a frame
    try:
        L.goto_after(seqs[0])
        bpy.ops.ed.undo_push(message="Create time lapse")
        L.tick_like("first frame")
        for go in (bpy.ops.ed.undo, bpy.ops.ed.redo):
            go()
            L.tick_like("look")
        L.goto_after(seqs[-1])
    finally:
        runtime.goto._movie = False
    L.tick_like("last frame")
    assert steps() == was, "a step was made or lost"
    assert read() == states[-1], (read(), states[-1])


def test_a_change_after_blenders_undo_of_create_time_lapse_cuts_no_step():
    """The cursors stayed at the start with everything shown, so the next change of an object cut all its steps. Also
    when frames were played in between, which move the cursors on, and in a scene that was made as a step."""
    for own in (False, True):
        L.fresh_scene()
        L.track_all()
        L.tick_like("baseline")
        if own:
            bpy.context.window.scene = bpy.data.scenes.new("Own")
            L.tick_like("New Scene")
        bpy.context.scene.hindsight.use_global = True
        bpy.ops.mesh.primitive_cube_add()
        cube = bpy.context.object.name
        L.tick_like("Add Cube")
        for x in (1.0, 2.0):
            bpy.data.objects[cube].location.x = x
            L.tick_like("Move")
        steps = lambda: {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
        was = steps()
        bpy.ops.ed.undo_push(message="before")
        assert bpy.ops.hindsight.create_time_lapse() == {"FINISHED"}
        bpy.ops.ed.undo_push(message="Create time lapse")
        for frame in (1, 3):
            bpy.context.scene.frame_set(frame)
            bpy.ops.ed.undo()
            L.tick_like("look")
            assert steps() == was and bpy.data.objects[cube].location.x == 2.0, (own, frame)
            assert all(h.cursor == len(h.entries) for h in runtime.reg().histories.values()), (own, frame)
            bpy.ops.ed.redo()
            L.tick_like("look")
            assert steps() == was and runtime.scrub_info(bpy.context)["pos"] == 0, (own, frame)
        bpy.ops.ed.undo()
        bpy.data.objects[cube].location.z = 3.0
        L.tick_like("a change")
        assert was < steps() and len(steps()) == len(was) + 1, (own, was - steps())


def _lapse_of(change, shape, n=5):
    """n changes of a cube that was there from the start, then Create time lapse with a step on each frame. What the
    cube showed at every step."""
    L.fresh_scene()
    bpy.ops.mesh.primitive_cube_add()
    bpy.context.object.name = "Filmed"
    L.track_all()
    L.tick_like("baseline")
    bpy.context.scene.hindsight.use_global = True
    bpy.context.scene.hindsight.frames_per_step = 1
    shows = [shape()]
    for i in range(n):
        change(i)
        L.tick_like("Change")
        shows.append(shape())
    assert runtime.scrub_info(bpy.context)["len"] == n, runtime.scrub_info(bpy.context)
    bpy.ops.ed.undo_push(message="before")
    assert bpy.ops.hindsight.create_time_lapse() == {"FINISHED"}
    bpy.ops.ed.undo_push(message="Create time lapse")
    return shows


def _undo_of_frames(change, shape):
    n = 5
    for frames in ((2,), (4,), (6, 3, 1, 5)):
        shows = _lapse_of(change, shape, n)
        ids = {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}

        def right(want, what):
            bpy.context.view_layer.update()
            L.tick_like("look")
            pos = runtime.scrub_info(bpy.context)["pos"]
            assert (pos, shape()) == (want, shows[want]), (frames, what, "slider", pos, "not", want, shape())

        for f in frames:
            bpy.context.scene.frame_set(f)
            bpy.ops.ed.undo_push(message="Change Frame")
            right(f - 1, f"frame {f}")
        back = (1, *frames)
        for f in reversed(back[:-1]):
            bpy.ops.ed.undo()
            right(f - 1, f"Ctrl+Z to frame {f}")
        bpy.ops.ed.undo()
        right(n, "Ctrl+Z of Create time lapse")
        bpy.ops.ed.redo()
        right(0, "Create time lapse again")
        for f in frames:
            bpy.ops.ed.redo()
            right(f - 1, f"Ctrl+Shift+Z to frame {f}")
        for f in range(1, n + 2):
            bpy.context.scene.frame_set(f)
            right(f - 1, f"the film's frame {f}")
        assert ids == {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}, "the steps"


def test_blenders_undo_of_a_frame_takes_slider_and_strokes_together():
    """A stroke changes no recorded value, so the undo of any frame was taken for the undo of Create time lapse: the
    slider went to the end and the mesh to an earlier step, and later frames showed shapes it never had."""
    def stroke(i):
        me = bpy.data.objects["Filmed"].data
        me.vertices[i].co.z += 1.0
        me.update()

    _undo_of_frames(stroke, lambda: [round(v.co.z, 3) for v in bpy.data.objects["Filmed"].data.vertices])


def test_blenders_undo_of_a_frame_over_several_steps_takes_the_slider_along():
    """A frame two or more steps away is beside no neighbour of the cursor: it stayed, and the next change cut steps
    that were shown."""
    def move(i):
        bpy.data.objects["Filmed"].location.x = i + 1.0

    _undo_of_frames(move, lambda: bpy.data.objects["Filmed"].location.x)


def test_blenders_undo_of_a_frame_goes_to_the_step_the_scene_says():
    """There and back, two steps look the same: the slider went to the wrong one of the two."""
    def move(i):
        bpy.data.objects["Filmed"].location.x = 1.0 + i % 2

    _undo_of_frames(move, lambda: bpy.data.objects["Filmed"].location.x)


def test_create_time_lapse_in_a_new_file_shows_the_step_of_its_frame():
    """What Movie Mode noted of the last file was taken for this one's when its registry stood at the same address: the
    slider stayed at the end, and Blender's undo and redo of a frame brought it back there."""
    from hindsight.bl import movie
    movie.id = lambda _r: 1         # every registry at the same address: else it is up to Python's memory
    try:
        for n in (3, 5):
            shows = _lapse_of(lambda i: setattr(bpy.data.objects["Filmed"].location, "x", i + 1.0), lambda: bpy.data.objects["Filmed"].location.x, n)
            seen = [runtime.scrub_info(bpy.context)["pos"]]
            bpy.context.scene.frame_set(3)
            bpy.ops.ed.undo_push(message="Change Frame")
            for go in (None, bpy.ops.ed.undo, bpy.ops.ed.redo, bpy.ops.ed.undo):
                go and go()
                bpy.context.view_layer.update()
                L.tick_like("look")
                seen += [runtime.scrub_info(bpy.context)["pos"], bpy.data.objects["Filmed"].location.x]
            assert seen == [0, 2, shows[2], 0, shows[0], 2, shows[2], 0, shows[0]], seen
            bpy.context.scene.frame_set(1)      # the first step: what the next file's film starts with
    finally:
        del movie.id


def test_a_step_made_in_movie_mode_stays_after_an_undo_of_a_later_frame():
    """Blender keeps its undo before the timer moves the Step value onto the new step: the slider went one step short,
    and the next change cut the new one."""
    def move():
        bpy.data.objects["Filmed"].location.y += 7.0

    def stroke():
        me = bpy.data.objects["Filmed"].data
        me.vertices[7].co.z += 3.0
        me.update()

    def shape():
        ob = bpy.data.objects["Filmed"]
        return ob.location.x, ob.location.y, ob.data.vertices[7].co.z

    for act in (move, stroke):
        for back in (2, 5):
            _lapse_of(lambda i: setattr(bpy.data.objects["Filmed"].location, "x", i + 1.0), shape)
            bpy.context.scene.frame_set(6)
            bpy.ops.ed.undo_push(message="Change Frame")
            L.tick_like("look")
            act()
            bpy.context.view_layer.update()
            bpy.ops.ed.undo_push(message="Change")
            L.tick_like("Change")
            want = shape()
            bpy.context.scene.frame_set(back)
            bpy.ops.ed.undo_push(message="Change Frame")
            L.tick_like("look")
            bpy.ops.ed.undo()
            bpy.context.view_layer.update()
            L.tick_like("look")
            ids = {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
            assert (runtime.scrub_info(bpy.context)["pos"], shape()) == (6, want), (act.__name__, back, runtime.scrub_info(bpy.context), shape())
            bpy.data.objects["Filmed"].location.z = 5.0
            L.tick_like("Later")
            assert ids <= {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}, (act.__name__, back, "a step is gone")


def test_a_change_after_blenders_undo_of_a_frame_change_cuts_no_shown_step():
    """Frame 1 stands before the scene was made. Blender's undo of going there brings a later step back, and the cursors
    stayed at the start: the next change of an object cut the steps it shows."""
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    bpy.context.window.scene = bpy.data.scenes.new("Own")
    L.tick_like("New Scene")
    bpy.context.scene.hindsight.use_global = True
    bpy.context.scene.hindsight.frames_per_step = 1
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.object.name
    L.tick_like("Add Cube")
    for x in (1.0, 2.0):
        bpy.data.objects[cube].location.x = x
        L.tick_like("Move")
    bpy.ops.ed.undo_push(message="before")
    assert bpy.ops.hindsight.create_time_lapse() == {"FINISHED"}
    bpy.ops.ed.undo_push(message="Create time lapse")
    n = runtime.scrub_info(bpy.context)["len"]
    bpy.context.scene.frame_set(n)      # the last step but one
    bpy.ops.ed.undo_push(message="Change Frame")
    L.tick_like("look")
    shown = {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries[:h.cursor]}
    assert bpy.data.objects[cube].location.x == 1.0
    bpy.context.scene.frame_set(1)
    bpy.ops.ed.undo_push(message="Change Frame")
    L.tick_like("look")
    bpy.ops.ed.undo()
    L.tick_like("look")
    assert bpy.data.objects[cube].location.x == 1.0
    bpy.data.objects[cube].location.z = 3.0
    L.tick_like("a change")
    left = {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
    assert shown <= left, shown - left


def test_the_first_scene_deleted():
    """Deleting the file's first scene ("First": it sorts before "Made", so it holds the data no object uses,
    adapters.scene_loose) and going back: a text nothing uses keeps its contents at every step."""
    def edit():
        bpy.data.texts["Loose"].from_string("after")

    def delete_first():
        if bpy.context.window:
            bpy.context.window.scene = bpy.data.scenes["Made"]
        bpy.data.scenes.remove(bpy.data.scenes["First"])

    def seen():
        sc, t = bpy.data.scenes.get("First"), bpy.data.texts.get("Loose")
        return (None if sc is None else (idmap.uid_of(sc), sc.frame_end,
                                         tuple(sorted((o.name, _r(o.location)) for o in sc.objects))), read(),
                t and t.as_string())
    L.fresh_scene()
    bpy.data.scenes["Scene"].name = "First"
    bpy.data.texts.new("Loose").from_string("before")
    L.track_all()
    L.tick_like("baseline")
    make()
    L.tick_like("New Scene")
    assert adapters.scene_loose(bpy.data.scenes["First"]) and not adapters.scene_loose(bpy.data.scenes["Made"])
    states, seqs = [seen()], [L.max_seq()]
    for label, fn in (("edit the text", edit), ("Delete Scene", delete_first)):
        fn()
        L.tick_like(label)
        states.append(seen())
        seqs.append(L.max_seq())
    assert sorted(s.name for s in bpy.data.scenes) == ["Made"] and states[0][2] == "before", states
    assert states[0][0][2] and states[2][0] is None and states[0][1] == states[2][1], states
    assert states[1][2] == states[2][2] == "after" and len(set(seqs)) == 3, (states, seqs)
    for i in (0, 2, 1, 0, 2, 1, 2):
        L.goto_after(seqs[i])
        assert seen() == states[i], (i, seen(), states[i])


def test_a_deleted_scene_comes_back_after_save_and_reload():
    """The file is saved after the deletion (Blender drops what only the scene held) and opened again."""
    tmp = tempfile.mkdtemp(prefix="hs_scenes110_")
    try:
        states, seqs = _run()
        path = os.path.join(tmp, "f.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        assert bpy.data.objects.get("MadeEmpty") is None, "Blender keeps what the scene alone held"
        _walk(states, seqs, "reopened")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_a_scene_made_again_while_another_holds_its_name():
    """#123: after the deletion the user makes another "Made" while Record everything is off, so no jump
    takes it away. Going back over the deletion makes the scene again as "Made.001" (with its id), and the
    next commit records nothing: Blender's name is taken as the recorded one (D47)."""
    states, seqs = _run()
    prefs.FORCE["record_scope"] = "SCULPT"
    other = bpy.data.scenes.new("Made")
    L.tick_like("other")
    prefs.FORCE["record_scope"] = "EVERYTHING"
    L.tick_like("on again")
    L.goto_after(seqs[2])
    back = bpy.data.scenes.get("Made.001")
    assert back is not None and idmap.uid_of(back) == states[2][0] and bpy.data.scenes["Made"] == other, \
        [s.name for s in bpy.data.scenes]
    s = L.max_seq()
    L.tick_like("next")
    assert L.max_seq() == s and back.name == "Made.001", (L.max_seq(), s, back.name)


def test_an_object_another_scene_uses_comes_back_in_its_collection():
    """#123: MadeTri is also in the first scene, so it stays in the file after save and reopen, and since #838 the
    collection only "Made" had stays too. Going back over the deletion puts it in that collection
    again, not in the scene's own collection."""
    def share():
        bpy.data.scenes["Scene"].collection.objects.link(bpy.data.objects["MadeTri"])

    def look():
        sc = bpy.data.scenes.get("Made")
        return (read(), sorted(o.name for o in bpy.data.scenes["Scene"].collection.objects),
                sc and tuple((c.name, tuple(o.name for o in c.objects)) for c in sc.collection.children))
    tmp = tempfile.mkdtemp(prefix="hs_scenes123_")
    try:
        states, seqs = _run(OPS[:1] + (("share", share), OPS[2]), look)
        path = os.path.join(tmp, "f.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        assert bpy.data.objects.get("MadeTri") and bpy.data.collections.get("MadeColl"), "what the save kept (#838)"
        assert states[2][2] == (("MadeColl", ("MadeTri",)),) and "MadeTri" in states[3][1], states
        _walk(states, seqs, "reopened", look)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_an_object_still_in_the_file_is_linked_where_it_was_recorded():
    """#123: making a scene again links an object still in the file into the collections it was recorded in,
    not into the scene's own collection (the test above passes only because resolve_missing_refs moved it
    afterwards)."""
    L.fresh_scene()
    sc, c = bpy.data.scenes.new("Made"), bpy.data.collections.new("MadeColl")
    sc.collection.children.link(c)
    first = bpy.data.scenes["Scene"]
    ob = bpy.data.objects.new("Shared", None)
    first.collection.objects.link(ob)
    body = {"collections": [idmap.claim(c), "scene:" + idmap.claim(first)]}
    assert adapters._recreate_object(sc, idmap.claim(ob), body, None) is ob
    assert sorted(x.name for x in ob.users_collection) == ["MadeColl", "Scene Collection"], ob.users_collection
    assert ob.name not in sc.collection.objects


def test_going_over_a_step_of_an_object_in_another_scene():
    """The step crossed is of an object the window's scene doesn't hold: Follow object leaves the selection."""
    def move():
        bpy.data.objects["MadeEmpty"].location.x = 7
    _walk(*_run(OPS[:1] + (("move", move),)))


def test_blenders_undo_and_redo_of_a_making():
    """Blender's own undo of New Scene takes the scene away and its redo brings it back: the history's
    cursor follows, and no deletion (or second making) is recorded."""
    states, _seqs = _run(OPS[:1])
    h = runtime.reg().history_for(states[1][0])
    for direction, want in (("undo", 0), ("redo", 1), ("undo", 0)):
        L._emulate_blender_undo([(h.entries[0].meta["seq"], h.uid, 0)], direction)
        assert h.cursor == want and read() == states[want], (direction, h.cursor, read())
        L.tick_like("next")
        assert len(h.entries) == 1 and h.cursor == want, [e.meta["label"] for e in h.entries]


def test_blenders_undo_and_redo_of_global_jumps_over_a_making_and_a_deletion():
    """#123: a global jump back over the deletion and the change makes the scene again, one forward over them
    takes it away. Blender's undo of both and its redo of both follow the jumps (several steps each, so a
    one-step match is not enough): every cursor is where the jump left it, and nothing is recorded."""
    states, seqs = _run()
    reg = runtime.reg()

    def cursors():
        return {hid: h.cursor for hid, h in reg.histories.items()}

    def lengths():
        return {hid: len(h.entries) for hid, h in reg.histories.items()}

    def pos(seq):
        return sum(1 for g in globaltl.global_groups(reg, runtime._visible_uids()) if g[-1][0] <= seq)
    want = {3: cursors()}
    datarec.PUSH_IN_BACKGROUND[0] = True                      # headless: the jumps go on Blender's undo
    try:
        L.goto_after(seqs[1])
        want[1] = cursors()
        L.goto_after(seqs[3])
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False
    assert cursors() == want[3] and want[1] != want[3] and len(datarec._JUMPS) == 2, (cursors(), want)
    n = lengths()
    for direction, s in (("undo", 1), ("undo", 3), ("redo", 1), ("redo", 3)):
        at, saved = cursors(), {}
        for h in reg.histories.values():
            saved.update(L._saved_states(h))
        runtime.global_goto(bpy.context, pos(seqs[s]), False)   # the data Blender puts back
        for hid, c in at.items():
            reg.histories[hid].cursor = c
        L._restore_states(saved)
        mark = datarec.jump_mark() + (-1 if direction == "undo" else 1)
        for sc in bpy.data.scenes:
            sc.hindsight.jump_mark = mark                       # and the mark it carries
        runtime.UNDO_DIRECTION[0] = direction
        datarec.on_undo(direction)
        assert cursors() == want[s] and read() == states[s], (direction, s, cursors(), want[s], read())
        L.tick_like("next")
        assert lengths() == n and cursors() == want[s], (direction, s, lengths(), n)


def test_a_scene_and_its_view_layer_renamed():
    """Renaming a scene or one of its view layers is a step: going back gives the old names back (to the same
    view layer, which keeps what isn't recorded of it)."""
    def rename():
        sc = bpy.data.scenes["Made"]
        sc.view_layers[0].name = "Renamed"
        sc.name = "Kept"

    def names():
        sc = bpy.data.scenes.get("Made") or bpy.data.scenes["Kept"]
        return sc.name, [v.name for v in sc.view_layers], sc.view_layers[0].as_pointer()
    states, seqs = [], []
    for label, fn in (("New Scene", make), ("rename", rename)):
        if not states:
            L.fresh_scene()
            L.track_all()
            L.tick_like("baseline")
        fn()
        L.tick_like(label)
        states.append(names())
        seqs.append(L.max_seq())
    assert seqs[1] > seqs[0] and states[0][0] != states[1][0], (seqs, states)
    for i in (0, 1, 0, 1):
        L.goto_after(seqs[i])
        assert names() == states[i], (i, names(), states[i])


LINKED = ("LibPlain", "LibWithId", "LibColl")


def _with_linked(tmp, names=LINKED):
    """A scene, everything recorded, with these linked into it: an object with no id, one with its own file's id, a collection."""
    L.fresh_scene()
    a, b, c = (bpy.data.objects.new(n, None) for n in ("LibPlain", "LibWithId", "LibInside"))
    b[idmap.UID_PROP] = idmap.new_uid()
    coll = bpy.data.collections.new("LibColl")
    coll.objects.link(c)
    lib = os.path.join(tmp, "lib.blend")
    bpy.data.libraries.write(lib, {a, b, coll})
    L.fresh_scene()
    with bpy.data.libraries.load(lib, link=True) as (_src, dst):
        dst.objects, dst.collections = [n for n in names if n != "LibColl"], [n for n in names if n == "LibColl"]
    root = bpy.context.scene.collection
    for ob in dst.objects:
        root.objects.link(ob)
    for c in dst.collections:
        root.children.link(c)
    L.track_all()
    L.tick_like("baseline")


def _look_linked():
    sc = bpy.context.scene
    return sorted((o.name, o.library is not None) for o in sc.objects), sc.render.resolution_x


def _add_mine():
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("Mine", None))


def _steps(*ops):
    states, seqs = [_look_linked()], [L.max_seq()]
    for fn in ops:
        fn()
        L.tick_like("op")
        states.append(_look_linked())
        seqs.append(L.max_seq())
    assert len(set(seqs)) == len(seqs), seqs            # each one is a step
    return states, seqs


def test_a_jump_leaves_linked_objects_in_the_scene():
    """#521: a jump over adding or deleting an object took a linked object out of the scene, for good."""
    wrong = []
    for names in (*((n,) for n in LINKED), LINKED):
        tmp = tempfile.mkdtemp(prefix="hs_scenes_linked_")
        try:
            _with_linked(tmp, names)
            states, seqs = _steps(_add_mine, lambda: bpy.data.objects.remove(bpy.data.objects["Mine"]))
            assert sum(linked for _name, linked in states[0][0]) == len(names), states[0]
            for i in (2, 1, 0, 1, 2):
                L.goto_after(seqs[i])
                if _look_linked() != states[i]:
                    wrong.append((names, i, [n for n, _linked in _look_linked()[0] if n.startswith(("Lib", "Mine"))]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    assert not wrong, wrong


def test_a_scene_with_linked_objects_is_still_recorded_after_a_jump():
    """#521: a jump back over adding an object ended the recording of the scene for the session, when it held a linked
    object without an id: later steps were missing, and the file was saved with no note of the scene."""
    tmp = tempfile.mkdtemp(prefix="hs_scenes_linked_")
    try:
        _with_linked(tmp)
        states, seqs = _steps(_add_mine)
        L.goto_after(seqs[0])
        L.goto_after(seqs[1])

        def wider():
            bpy.context.scene.render.resolution_x = 321
        wider()
        L.tick_like("wider")
        states.append(_look_linked())
        seqs.append(L.max_seq())
        assert seqs[2] > seqs[1], "the change after the jump isn't recorded"
        assert runtime.saved_prints()[idmap.uid_of(bpy.context.scene)]["values"], "saved with no note of the scene"
        path = os.path.join(tmp, "f.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        assert L.max_seq() == seqs[2], (L.max_seq(), seqs)
        _walk(states, seqs, "reopened", look=_look_linked)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_new_objects_are_recorded_after_a_jump_over_a_new_scene():
    """A jump makes the scene (or the view layer) again and reads it at once, before Blender has its layer_collection:
    that switched off the recording of new and deleted objects for the session."""
    new = lambda: bpy.data.scenes.new("Made")
    for acts in ([new], [new, lambda: bpy.data.scenes["Made"].view_layers.new("Second")], [lambda: bpy.context.scene.copy()]):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="A")
        bpy.context.view_layer.update()
        L.track_all()
        L.tick_like("set up")
        for f in acts:
            s = L.max_seq()
            f()
            for sc in bpy.data.scenes:
                sc.update_tag()
            bpy.context.view_layer.update()
            L.tick_like("act")
            assert L.max_seq() > s, len(acts)
        for h in list(runtime.reg().histories.values()):
            for k in (0, len(h.entries)):
                runtime._goto_history(h, k, True)
                runtime._tick_once()
                datarec.tick()
        assert datarec.adapter_ok("scene"), len(acts)
        s = L.max_seq()
        H.make_mesh(8, name="B")
        L.tick_like("add")
        assert L.max_seq() > s, len(acts)


def test_the_tooltip_names_the_window_layout():
    text = bpy.ops.hindsight.record_file.get_rna_type().description
    assert "the window layout (workspaces, screens)" in text, text


def test_the_window_layout_cant_be_put_back():
    """Why the window layout isn't recorded (#110): Python can't make or remove a screen, and can't set an
    area's place or size or split and join areas (only operators can, in a real window, at mouse positions).
    If this fails, Blender has gained that API: look at recording the layout again."""
    assert not hasattr(bpy.data.screens, "new") and not hasattr(bpy.data.screens, "remove")
    assert not hasattr(bpy.data.workspaces, "new") and not hasattr(bpy.data.window_managers, "new")
    area = bpy.types.Area.bl_rna.properties
    assert all(area[k].is_readonly for k in ("x", "y", "width", "height"))
    assert bpy.types.Screen.bl_rna.properties["areas"].is_readonly


if __name__ == "__main__":
    H.run(test_a_scene_made_changed_and_deleted)
    H.run(test_a_window_that_shows_the_scene_gets_another_one)
    H.run(test_a_scene_made_again_keeps_its_history)
    H.run(test_a_movie_keeps_the_scene_it_goes_back_over)
    H.run(test_blenders_undo_and_redo_of_a_movies_way_over_a_kept_scene)
    H.run(test_a_change_after_blenders_undo_of_create_time_lapse_cuts_no_step)
    H.run(test_a_change_after_blenders_undo_of_a_frame_change_cuts_no_shown_step)
    H.run(test_blenders_undo_of_a_frame_takes_slider_and_strokes_together)
    H.run(test_blenders_undo_of_a_frame_over_several_steps_takes_the_slider_along)
    H.run(test_blenders_undo_of_a_frame_goes_to_the_step_the_scene_says)
    H.run(test_create_time_lapse_in_a_new_file_shows_the_step_of_its_frame)
    H.run(test_a_step_made_in_movie_mode_stays_after_an_undo_of_a_later_frame)
    H.run(test_the_first_scene_deleted)
    H.run(test_a_deleted_scene_comes_back_after_save_and_reload)
    H.run(test_a_scene_made_again_while_another_holds_its_name)
    H.run(test_an_object_another_scene_uses_comes_back_in_its_collection)
    H.run(test_an_object_still_in_the_file_is_linked_where_it_was_recorded)
    H.run(test_going_over_a_step_of_an_object_in_another_scene)
    H.run(test_blenders_undo_and_redo_of_a_making)
    H.run(test_blenders_undo_and_redo_of_global_jumps_over_a_making_and_a_deletion)
    H.run(test_a_scene_and_its_view_layer_renamed)
    H.run(test_new_objects_are_recorded_after_a_jump_over_a_new_scene)
    H.run(test_the_tooltip_names_the_window_layout)
    H.run(test_the_window_layout_cant_be_put_back)
    H.run(test_a_jump_leaves_linked_objects_in_the_scene)
    H.run(test_a_scene_with_linked_objects_is_still_recorded_after_a_jump)
    H.finish()
