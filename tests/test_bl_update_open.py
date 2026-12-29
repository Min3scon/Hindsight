import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#1109, #396: an update (or switching on) in a running Blender: bpy.data is closed inside register(). The open file's history
is read before the first step or save; one that can't be read stays in the file, beside the new steps; a half removed
engine is unpacked again."""
import pathlib
import tempfile
import types

import bpy

import tests.harness as H
import hindsight
from hindsight.bl import persistence, runtime

TMP = tempfile.mkdtemp(prefix="hs_update_")


def steps():
    return {e.seq: e.kind for h in runtime.reg().all() for e in h.entries}


def off_and_closed_on(name, n=3):
    """A saved file with n strokes; Hindsight goes off and on again as an update does it."""
    H.fresh()
    ob = H.make_mesh(500, name="S")
    H.enter(ob, "SCULPT")
    for i in range(n):
        H.fake_stroke(ob, i)
        H.commit(ob)
    path = os.path.join(TMP, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    old = steps()
    update()
    assert len(old) >= n and not steps()
    return ob, path, old


def update(off=lambda: None):
    persistence.unregister()
    off()
    persistence._OFF_IN[0] = set()              # the new version's module has never seen this file
    runtime.set_registry(persistence.Registry())
    real = persistence.bpy
    persistence.bpy = types.SimpleNamespace(data=object(), app=real.app, context=real.context)
    try:
        persistence.register()
    finally:
        persistence.bpy = real


def in_file(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    return steps()


def test_a_save_before_any_timer_keeps_the_old_steps():
    _ob, path, old = off_and_closed_on("save")
    bpy.ops.wm.save_mainfile()
    got = in_file(path)
    assert old.items() <= got.items(), (old, got)


def test_steps_before_any_timer_come_after_the_old_ones():
    ob, path, old = off_and_closed_on("steps")
    for i in (20, 21):
        H.fake_stroke(ob, i)
        bpy.context.view_layer.update()
        H.commit(ob)
    now = steps()
    assert old.items() <= now.items() and len(now) >= len(old) + 2, (old, now)
    bpy.ops.wm.save_mainfile()
    assert in_file(path) == now


def test_a_history_that_cant_be_read_stays_in_the_file():
    ob, path, old = off_and_closed_on("fails")
    real = persistence._new_session

    def fail():
        raise RuntimeError("planted")
    persistence._new_session = fail
    try:
        bpy.context.view_layer.update()
        H.enter(ob, "OBJECT")
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 20)
        bpy.context.view_layer.update()
        H.commit(ob)
        new = steps()
        bpy.ops.wm.save_mainfile()
    finally:
        persistence._new_session = real
    assert new, "the new step was not recorded"
    assert ("ERROR", persistence.UNREADABLE_EMBED_TEXT) in runtime.load_notes, runtime.load_notes
    assert in_file(path) == new
    text = bpy.data.texts[persistence.TEXT_NAME]
    kept = text[persistence.UNREADABLE_PARTS_PROP]
    reg = persistence.persist.registry_from_format5(kept.get("index"), kept.get("index_copy"),
                                                    lambda uid, i: kept[uid].get(str(i)))
    assert {e.seq: e.kind for h in reg.all() for e in h.entries} == old


def test_undo_to_a_moment_hindsight_was_off_is_no_unreadable_history():
    H.fresh()
    ob = H.make_mesh(500, name="S")
    bpy.ops.ed.undo_push(message="start")
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    H.commit(ob)
    H.enter(ob, "OBJECT")
    path = os.path.join(TMP, "undo.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    persistence.unregister()
    bpy.ops.ed.undo_push(message="off")         # the Text holds the history here
    persistence.register()
    bpy.ops.wm.save_mainfile()
    bpy.ops.ed.undo_push(message="on")
    old = steps()
    bpy.ops.ed.undo()
    text = bpy.data.texts[persistence.TEXT_NAME]
    assert persistence.PARTS_PROP in text, "the undo didn't bring the moment back"
    ob = bpy.data.objects["S"]
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 2)
    H.commit(ob)
    now = steps()
    bpy.ops.wm.save_mainfile()
    assert not runtime.load_notes and persistence.UNREADABLE_PARTS_PROP not in text, runtime.load_notes
    assert old and len(now) > len(old) and old.items() <= now.items() and in_file(path) == now, (old, now)


def test_undo_to_an_old_format_already_read_is_no_unreadable_history():
    H.fresh()
    ob = H.make_mesh(500, name="S")
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    H.commit(ob)
    H.enter(ob, "OBJECT")
    path = os.path.join(TMP, "old_format.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    text, old = bpy.data.texts[persistence.TEXT_NAME], steps()
    text.pop(persistence.DATA_PROP, None)
    text[persistence.DATA_BIN_PROP] = persistence.persist.registry_to_bytes(runtime.reg())      # as formats 1 to 4: no save id
    bpy.ops.ed.undo_push(message="old version")
    persistence.on_load_post()
    assert steps() == old
    bpy.ops.ed.undo_push(message="read")
    bpy.ops.ed.undo()
    text = bpy.data.texts[persistence.TEXT_NAME]
    assert persistence.DATA_BIN_PROP in text, "the undo didn't bring the moment back"
    ob = bpy.data.objects["S"]
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 2)
    H.commit(ob)
    now = steps()
    bpy.ops.wm.save_mainfile()
    text = bpy.data.texts[persistence.TEXT_NAME]
    assert not runtime.load_notes and persistence.UNREADABLE_PROP not in text, runtime.load_notes
    assert old and len(now) > len(old) and old.items() <= now.items() and in_file(path) == now, (old, now)


def test_turning_off_a_file_never_saved_keeps_its_steps():
    H.fresh()
    ob = H.make_mesh(500, name="S")
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    H.commit(ob)
    old = steps()
    persistence.unregister()
    persistence._OFF_IN[0] = set()
    runtime.set_registry(persistence.Registry())
    persistence.register()
    assert old and steps() == old, (old, steps())


def test_a_half_removed_engine_is_unpacked_again():
    import addon_utils
    ext = pathlib.Path(TMP, "ext")
    (ext / ".cache").mkdir(parents=True)
    calls, real = [], (bpy.utils.user_resource, getattr(addon_utils, "extensions_refresh", None), hindsight.__package__)
    engine = sys.modules.pop("hindsight_native", None)
    bpy.utils.user_resource = lambda *_a, **_k: str(ext)
    addon_utils.extensions_refresh = lambda *_a, **_k: calls.append(1)
    find = hindsight.importlib.metadata.distributions
    try:
        for there, package, want in (((), "bl_ext.user_default.hindsight", 1), ((1,), "bl_ext.user_default.hindsight", 0),
                                     ((), "hindsight", 0)):
            hindsight.importlib.metadata.distributions = lambda **_k: there
            hindsight.__package__ = package
            cache = ext / ".cache" / "compat.dat"
            cache.write_bytes(b"x")
            calls.clear()
            hindsight._mend_engine()
            assert (len(calls), cache.exists()) == (want, not want), (there, package, calls)
    finally:
        hindsight.importlib.metadata.distributions = find
        bpy.utils.user_resource, addon_utils.extensions_refresh, hindsight.__package__ = real
        if engine is not None:
            sys.modules["hindsight_native"] = engine


def test_an_update_while_hindsight_is_off_leaves_no_old_code():
    """#1109: Blender reloads only the package then. The old code went on, and its first save wrote the history away."""
    import importlib
    bpy.ops.wm.read_homefile(use_empty=True)
    kept = {n: m for n, m in sys.modules.items() if n.startswith("hindsight.")}
    top, had, off, box = dict(vars(hindsight)), persistence.has_data, persistence._OFF_IN[0], persistence._OFF_IN
    try:
        persistence.has_data = lambda: False        # another file was opened while it was off
        importlib.reload(hindsight)
        assert not [n for n in kept if n in sys.modules], "the old code goes on after an update"
        sys.modules.update(kept)
        persistence.has_data = lambda: True         # the file it was turned off in: only the old code holds its steps
        persistence._OFF_IN[0] = {s.session_uid for s in bpy.data.scenes}
        importlib.reload(hindsight)
        assert sys.modules["hindsight.bl.persistence"] is persistence, "steps no save has written went with the old code"
        assert hindsight._restart, "nothing says that the old code goes on"
        del persistence._OFF_IN     # beta 2 has none
        importlib.reload(hindsight)
        assert sys.modules["hindsight.bl.persistence"] is persistence, "beta 2's steps of a file never saved went"
        del persistence.has_data    # nothing an old version lacks stops the start
        importlib.reload(hindsight)
        assert "hindsight.bl.persistence" not in sys.modules and not hindsight._restart
    finally:
        sys.modules.update(kept)
        vars(hindsight).update(top)
        persistence.has_data, persistence._OFF_IN = had, box
        box[0] = off


def test_two_scenes_and_a_picture_in_a_node_group():
    """the seam with #1067: unregister() cleans the table of paths, and no after-save half follows it"""
    from hindsight.bl import datarec, prefs
    from tests import t1_gate_lib as L
    from tests.test_bl_no_paths import WHO, raw_names
    from tests.test_bl_script_scenes import look
    t = os.path.realpath(tempfile.mkdtemp(prefix=WHO.decode())).replace("\\", "/")
    f, pic = f"{t}/p/f.blend", f"{t}/up/pic.png"
    os.makedirs(f"{t}/p"), os.makedirs(f"{t}/up")
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    i = bpy.data.images.new("made", 4, 4)
    i.filepath_raw, i.file_format = pic, "PNG"
    i.save()
    bpy.data.images.remove(i)

    def did(what):
        what()
        bpy.context.view_layer.update()
        datarec.finish_operation("act")
        look()

    def picture():
        n = bpy.data.node_groups.new("G", "ShaderNodeTree").nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(bpy.path.relpath(pic))

    def held():
        return {(h.uid, e.seq): repr(e.meta) for h in runtime.reg().all() for e in h.entries}

    def right():
        q = bpy.data.node_groups["G"].nodes[0].image.filepath
        assert q[:2] == "//" and os.path.samefile(bpy.path.abspath(q), pic), q
    try:
        L.track_all()
        datarec.finish_operation("start")
        look()
        bpy.ops.wm.save_as_mainfile(filepath=f, compress=False)
        did(lambda: setattr(bpy.data.objects["O"].location, "x", 1.0))
        did(lambda: bpy.data.scenes.new("Second"))
        did(picture)
        did(lambda: setattr(bpy.data.scenes["Second"], "frame_end", 99))
        old = held()
        assert len(old) >= 4 and runtime.reg().files, (len(old), "no step names the picture")
        own = {(c, x) for c, _a, x in raw_names(f)}

        def off():      # Blender's own save, while Hindsight is off
            bpy.ops.wm.save_mainfile(compress=False)
            assert {(c, x) for c, _a, x in raw_names(f)} <= own, ("off", sorted(raw_names(f))[:2])
        update(off)
        look()
        bpy.ops.wm.save_mainfile(compress=False)
        assert not {x for x in raw_names(f) if x[0] != b"GLOB"}, sorted(raw_names(f))[:2]
        bpy.ops.wm.open_mainfile(filepath=f)
        look()
        now = held()
        assert old.items() <= now.items() and len(now) == len(old), (len(old), len(now), "steps lost, changed or made")
        right()
        for g in (0, 99):
            runtime.global_goto(bpy.context, g, True)
            look()
            assert held() == now, (g, "the slider made, cut or changed a step")
        right()
        assert bpy.data.scenes["Second"].frame_end == 99
        for v in (77, 88):
            n = len(held())
            did(lambda: setattr(bpy.data.scenes["Second"], "frame_end", v))
            assert len(held()) == n + 1 and now.items() <= held().items(), (v, "an edit after it is one step")
    finally:
        prefs.FORCE.pop("record_scope", None)


for fn in [f for n, f in list(globals().items()) if n.startswith("test_")]:
    H.run(fn)
H.finish()
