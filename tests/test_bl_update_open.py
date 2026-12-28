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
    persistence.unregister()
    persistence._OFF_IN[0] = set()              # the new version's module has never seen this file
    runtime.set_registry(persistence.Registry())
    real = persistence.bpy
    persistence.bpy = types.SimpleNamespace(data=object(), app=real.app, context=real.context)
    try:
        persistence.register()
    finally:
        persistence.bpy = real
    assert len(old) >= n and not steps()
    return ob, path, old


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


def unreadable_once(path):
    """The file is opened by a version that can't read the history in it."""
    real = persistence.persist.registry_from_format5

    def fail(*_a):
        raise ValueError("planted")
    persistence.persist.registry_from_format5 = fail
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    finally:
        persistence.persist.registry_from_format5 = real
    assert not steps() and ("ERROR", persistence.UNREADABLE_EMBED_TEXT) in runtime.load_notes, runtime.load_notes


def strokes_on(name, *seeds):
    ob = bpy.data.objects.get(name) or H.make_mesh(500, name=name)
    H.enter(ob, "SCULPT")
    for i in seeds:
        H.fake_stroke(ob, i)
        H.commit(ob)
    H.enter(ob, "OBJECT")



def test_an_unreadable_history_comes_back_at_the_next_opening():
    """Nothing done meanwhile; saved; then a version that can read it: every step is back, and what is made then too."""
    _ob, path, old = off_and_closed_on("again")
    unreadable_once(path)
    bpy.ops.wm.save_mainfile()
    assert in_file(path) == old and not persistence._aside(bpy.data.texts[persistence.TEXT_NAME]), (old, steps())
    assert not [t for s, t in runtime.load_notes if s != "INFO"], runtime.load_notes
    strokes_on("S", 30, 31)
    now = steps()
    assert old.items() < now.items()
    bpy.ops.wm.save_mainfile()
    assert in_file(path) == now


def test_an_unreadable_history_comes_back_beside_newer_steps():
    """Another object was worked on meanwhile: both histories are there, the old numbers lie before the new ones."""
    _ob, path, old = off_and_closed_on("beside")
    unreadable_once(path)
    strokes_on("T", 40, 41)
    new = steps()
    bpy.ops.wm.save_mainfile()
    assert min(new) > max(old), (old, new)
    assert old.items() <= in_file(path).items() and new.items() <= steps().items(), (old, new, steps())
    strokes_on("T", 42)
    now = steps()
    bpy.ops.wm.save_mainfile()
    assert in_file(path) == now


def test_two_unreadable_histories_are_both_kept():
    """The same object went on both times: its newest steps stay, the two older histories stay in the file, and it is said."""
    _ob, path, old = off_and_closed_on("two")
    for seed in (50, 60):
        unreadable_once(path)
        strokes_on("S", seed, seed + 1)
        new = steps()
        bpy.ops.wm.save_mainfile()
    for _again in range(2):
        assert in_file(path) == new, (new, steps())
        assert ("WARNING", persistence.ASIDE_TEXT.format(obj="S")) in runtime.load_notes, runtime.load_notes
        text = bpy.data.texts[persistence.TEXT_NAME]
        kept = [text[k] for k in persistence._aside(text)]
        regs = [persistence.persist.registry_from_format5(g.get("index"), g.get("index_copy"), lambda u, i, g=g: g[u].get(str(i)))
                for g in kept]
        assert len(regs) == 2 and {e.seq: e.kind for h in regs[0].all() for e in h.entries} == old, len(regs)
        bpy.ops.wm.save_mainfile()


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


for fn in [f for n, f in list(globals().items()) if n.startswith("test_")]:
    H.run(fn)
H.finish()
