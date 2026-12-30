"""#901: Blender writes the paths of a file from another system with this one's slashes as it opens the file. That is no
change: no step, at the opening or when the slider moves later. Blender itself turns the paths here: they are set with the
other system's slashes, saved and opened. Slashes changed in any other text, or in a path by hand, are a change.
#971: the same for the number of cores, which Blender counts itself while the threads are on Auto-Detect."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
from hindsight.bl.adapters import objects, scene

OTHER = "\\" if os.sep == "/" else "/"
F = os.path.join(tempfile.mkdtemp(), "slashes.blend")
PATHS = [p.replace("/", OTHER) for p in ("/tmp/", "//pc/x/a.png", "/my dir/a b.png")] + ["//tex" + OTHER + "a.png"]
END = 10 ** 6


def tick():
    for _ in range(2):
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick(flush=True)


def steps():
    """Which steps there are, not how many."""
    return sorted((h.uid, str(e.meta.get("seq")), str(e.meta.get("label"))) for h in runtime.reg().histories.values() for e in h.entries)


def cursors():
    return sorted((h.uid, h.cursor) for h in runtime.reg().histories.values())


def slider(at):
    runtime.global_goto(bpy.context, at)
    tick()


def reopen(change=None):
    """Saved and opened; change: what is done to the file before Hindsight looks, as without Hindsight."""
    @bpy.app.handlers.persistent
    def first(*_a):
        change()
    bpy.ops.wm.save_as_mainfile(filepath=F)
    if change:
        bpy.app.handlers.load_post.insert(0, first)
    bpy.ops.wm.open_mainfile(filepath=F)
    if change:
        bpy.app.handlers.load_post.remove(first)
    tick()


def fresh():
    global F
    F = os.path.join(tempfile.mkdtemp(), "slashes.blend")      # its own: 5.3 brings the steps of the file saved over
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.context.scene.hindsight.use_global = True       # one position for all: only then does an opening ask _back_together
    reopen()


def modifier(kind):
    bpy.ops.mesh.primitive_cube_add()
    m = bpy.context.object.modifiers.new("m", kind)
    if kind == "FLUID":
        m.fluid_type = "DOMAIN"


def held():
    m = bpy.data.objects["Cube"].modifiers["m"]
    return m.domain_settings if m.type == "FLUID" else m


KINDS = {"render": (lambda: None, lambda: bpy.context.scene.render, "filepath", "resolution_x", 640),
         "mesh cache": (lambda: modifier("MESH_CACHE"), held, "filepath", "frame_start", 5),
         "ocean": (lambda: modifier("OCEAN"), held, "filepath", "random_seed", 7),
         "fluid": (lambda: modifier("FLUID"), held, "cache_directory", "resolution_max", 40)}


def test_turned_slashes_make_no_step():
    for kind, (make, get, name, near, value) in KINDS.items():
        for path in PATHS:
            fresh()
            make()
            setattr(get(), name, path)
            tick()
            setattr(get(), near, value)         # a step of its own, in the same recorded value as the path
            tick()
            bpy.context.scene.frame_end = 77            # another history with a step ahead: it stays where it is (_back_together)
            tick()
            was = steps()
            for at in (0, 1, 2, END):       # (0 first: the object is made again at 1 with its paths as recorded; 2: only the other history is back)
                slider(at)
                for o in bpy.data.objects:
                    o.update_tag()
                tick()
                assert steps() == was, (kind, path, "to", at, set(steps()) ^ set(was))
                place = cursors()
                reopen()
                assert steps() == was, (kind, path, at, "opened", set(steps()) ^ set(was))
                assert cursors() == place, (kind, path, at, "the slider moved")
            now = getattr(get(), name)
            assert now != path and now.replace("\\", "/") == path.replace("\\", "/"), ("Blender turns it", now, path)
            for at in (0, 1, END, 0, 2, END, 1, END):       # (0 to 1: made again, and no later step writes its paths)
                slider(at)
                for o in bpy.data.objects:      # looked at again: an object made again has its paths as recorded
                    o.update_tag()
                tick()
                assert steps() == was, (kind, path, "slider", at, set(steps()) ^ set(was))
            assert getattr(get(), name).replace("\\", "/") == path.replace("\\", "/"), (kind, getattr(get(), name))
            assert getattr(get(), near) == value, (kind, near)


def moved():
    bpy.data.objects["Cube"].location = (1, 2, 3)


def width():
    bpy.context.scene.render.resolution_x = 321


def two_modifiers_and_width():
    mods = bpy.data.objects["Cube"].modifiers
    mods["b"].filepath, mods["a"].frame_start = "/other/x.mdd", 9
    width()


def test_a_change_after_the_opening_stays():
    """The slider makes the object again with its paths as recorded, not as Blender turned them: no step, and the change
    made since the opening is not cut."""
    def now():
        ob = bpy.data.objects["Cube"]
        return [(getattr(m, "filepath", "").replace("\\", "/"), getattr(m, "frame_start", 0)) for m in ob.modifiers], tuple(ob.location), bpy.context.scene.render.resolution_x

    def caches():
        bpy.ops.mesh.primitive_cube_add()
        for n in "ab":
            bpy.context.object.modifiers.new(n, "MESH_CACHE").filepath = PATHS[0] + "a"

    def one(kind, name):
        modifier(kind)
        setattr(held(), name, PATHS[0] + "a")
    wrong = []
    for make, change in ((caches, moved), (caches, width), (caches, two_modifiers_and_width), (lambda: one("OCEAN", "filepath"), moved),
                         (lambda: one("FLUID", "cache_directory"), moved), (lambda: one("NODES", "bake_directory"), moved)):
        for outside in (False, True):       # with Hindsight running, or before it looks
            fresh()
            make()
            bpy.context.scene.render.filepath = PATHS[0] + "a"
            tick()
            bpy.context.scene.frame_end = 77
            tick()
            before = steps()
            reopen(change if outside else None)
            if not outside:
                change()
                bpy.data.objects["Cube"].update_tag()
                tick()
            was, want, kind = steps(), now(), bpy.data.objects["Cube"].modifiers[0].type
            assert set(before) < set(was), (change.__name__, outside, "no step for the change")
            for at in (0, 1, END, 0, END):
                slider(at)
                if steps() != was:
                    wrong.append((kind, change.__name__, outside, at, set(steps()) ^ set(was)))
                    break
            slider(END)
            if now() != want:
                wrong.append((kind, change.__name__, outside, "lost", want, now()))
    assert not wrong, wrong


def test_an_object_made_again_and_gone_ends_no_jump():
    """The file has it no more as the jump ends, or nothing is known of it: the jump goes on."""
    fresh()
    modifier("MESH_CACHE")
    tick()
    uid, states = idmap.uid_of(bpy.context.object), runtime._STATES
    states["gone"] = states.pop(uid)        # one known and not in the file, one in the file and not known
    objects.AGAIN.update(("gone", uid))
    datarec.resolve_missing_refs()
    assert not objects.AGAIN


def test_other_text_is_a_change():
    fresh()
    bpy.ops.mesh.primitive_cube_add()
    bpy.context.object["note"] = "a" + OTHER + "b"
    tick()
    was = steps()
    reopen(lambda: bpy.data.objects["Cube"].__setitem__("note", "a" + os.sep + "b"))
    assert len(set(steps()) - set(was)) == 1 and set(was) <= set(steps()), (was, steps())


def real_changes():
    """What is made, how it is read and set, before, after: changed without Hindsight, each is a step."""
    net, beside = "\\\\nas\\out\\a.png", "//nas/out/a.png"
    for kind in ("render", "mesh cache"):
        make, get, name, *_x = KINDS[kind]
        for a, b in ((net, beside), (beside, net), ("//tex/A.png", "//tex/a.png"), ("//tex/a.png", "/tex/a.png")):
            yield make, (lambda g=get, n=name: getattr(g(), n)), (lambda v, g=get, n=name: setattr(g(), n, v)), a, b
    cube, cores = bpy.ops.mesh.primitive_cube_add, lambda: bpy.context.scene.render
    for name in ("filepath", "path", "directory", "cache_directory"):
        for a, b in (("a/b", "a\\b"), ("a\\b", "a/b")):
            yield cube, (lambda n=name: bpy.data.objects["Cube"][n]), (lambda v, n=name: bpy.data.objects["Cube"].__setitem__(n, v)), a, b
    for a, b in (("a/b", "a\\b"), ("a\\b", "a/b")):        # Blender's own text that is no path
        yield (lambda: None), (lambda: cores().stamp_note_text), (lambda v: setattr(cores(), "stamp_note_text", v)), a, b
    yield (lambda: setattr(cores(), "threads_mode", "FIXED")), (lambda: cores().threads), (lambda v: setattr(cores(), "threads", v)), 4, 5


def test_real_changes_without_hindsight_are_a_step():
    for make, get, put, a, b in real_changes():
        for back in (False, True):      # the slider at the end, or one back
            fresh()
            make()
            tick()
            put(a)
            if "Cube" in bpy.data.objects:
                bpy.data.objects["Cube"].update_tag()       # (a property set by a script alone is only seen later, after the slider moved)
            tick()
            bpy.context.scene.frame_end = 77
            tick()
            if back:
                slider(L.max_seq() - 1)
            was = steps()
            assert get() == a, (a, get())
            assert any(h.cursor < len(h.entries) for h in runtime.reg().all()) == back, (a, b, back, was)
            reopen(lambda: put(b))
            now = steps()
            backs = {s for s in set(now) - set(was) if s[2].startswith("Back to ")}      # (one back: the change comes after Back to that place)
            assert len(set(now) - set(was) - backs) == 1 and bool(backs) == back and set(was) <= set(now), (a, b, back, set(now) ^ set(was))
            for at in (0, END):
                slider(at)
                assert steps() == now, (a, b, back, at, set(steps()) ^ set(now))
            assert get() == b, (a, b, back, get())


def test_slashes_changed_by_hand_are_a_step():
    for kind, (make, get, name, *_x) in KINDS.items():
        fresh()
        make()
        a, b = "/x/y", "/x\\y"
        setattr(get(), name, a)
        tick()
        bpy.context.scene.frame_end = 77        # (two changes of one value in a row can be one step)
        tick()
        was = steps()
        setattr(get(), name, b)
        if kind != "render":
            bpy.data.objects["Cube"].update_tag()        # (an ocean's path set alone is not looked at, without #901 either)
        tick()
        assert len(set(steps()) - set(was)) == 1 and set(was) <= set(steps()), (kind, was, steps())
        was = steps()
        for at, path in ((1, a), (END, b), (0, None), (END, b)):
            slider(at)
            assert path is None or getattr(get(), name) == path, (kind, at, getattr(get(), name))
            assert steps() == was, (kind, at)


def test_another_number_of_cores_makes_no_step():
    plain, render = scene.scene_settings, lambda: bpy.context.scene.render

    def other(sc):          # as a computer with more cores reads it
        out = plain(sc)
        out["render"]["threads"] += 3 * (sc.render.threads_mode == "AUTO")
        return out
    try:
        for at in (1, 2, 3, 4, END):
            fresh()
            scene.scene_settings = other
            reopen()
            for name, value in (("resolution_x", 640), ("threads_mode", "FIXED"), ("threads", 5), ("threads_mode", "AUTO"), ("resolution_x", 700)):
                setattr(render(), name, value)
                tick()
                bpy.context.scene.frame_end += 1        # (two changes of one value in a row can be one step)
                tick()
            was = steps()
            slider(at)
            place = cursors()
            reopen(lambda: setattr(scene, "scene_settings", plain))
            assert steps() == was, (at, "opened", set(steps()) ^ set(was))
            assert cursors() == place, (at, "the slider moved")
            fixed = set()
            for to in (0, END, *range(12), END):
                slider(to)
                assert steps() == was, (at, "slider", to, set(steps()) ^ set(was))
                fixed.add((render().threads_mode, render().threads))
            assert ("FIXED", 5) in fixed and render().threads_mode == "AUTO" and render().resolution_x == 700, fixed
            for name, value in (("threads_mode", "FIXED"), ("threads", 7)):         # by hand: recorded as before
                was = steps()
                setattr(render(), name, value)
                tick()
                bpy.context.scene.frame_end += 1
                tick()
                assert len(set(steps()) - set(was)) == 2 and set(was) <= set(steps()), (at, name, set(steps()) ^ set(was))
    finally:
        scene.scene_settings = plain


def test_a_deleted_scene_comes_back_on_another_computer():
    plain = scene.scene_settings

    def other(sc):          # as a computer with more cores reads it
        out = plain(sc)
        out["render"]["threads"] += 3 * (sc.render.threads_mode == "AUTO")
        return out
    try:
        for gone in (True, False):          # deleted when the file is opened, or there
            fresh()
            scene.scene_settings = other
            L.track_all()
            L.tick_like("baseline")
            sc = bpy.data.scenes.new("Second")
            sc.render.filepath, sc.render.resolution_x = PATHS[0], 640
            L.tick_like("New Scene")
            sc.frame_end = 77
            L.tick_like("change")
            there = L.max_seq()
            bpy.data.scenes.remove(sc)
            L.tick_like("Delete Scene")
            tick()
            was = steps()
            assert L.max_seq() > there > 1 and "Second" not in bpy.data.scenes, was
            if not gone:
                slider(there)
                assert "Second" in bpy.data.scenes
            place = cursors()
            reopen(lambda: setattr(scene, "scene_settings", plain))
            assert steps() == was and cursors() == place, (gone, "opened", set(steps()) ^ set(was))
            seen = set()
            for to in (END, *range(there + 2), END, there, 0, END):
                slider(to)
                assert steps() == was, (gone, "slider", to, there, set(steps()) ^ set(was))
                s = bpy.data.scenes.get("Second")
                seen.add(s and (s.render.resolution_x, s.render.filepath.replace("\\", "/")))
            assert None in seen and (640, PATHS[0].replace("\\", "/")) in seen and "Second" not in bpy.data.scenes, (gone, seen)
    finally:
        scene.scene_settings = plain


if __name__ == "__main__":
    H.run(test_turned_slashes_make_no_step)
    H.run(test_a_change_after_the_opening_stays)
    H.run(test_an_object_made_again_and_gone_ends_no_jump)
    H.run(test_other_text_is_a_change)
    H.run(test_real_changes_without_hindsight_are_a_step)
    H.run(test_slashes_changed_by_hand_are_a_step)
    H.run(test_another_number_of_cores_makes_no_step)
    H.run(test_a_deleted_scene_comes_back_on_another_computer)
    H.finish()
