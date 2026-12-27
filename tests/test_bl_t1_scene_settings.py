"""D116: with Record everything, the scene's settings are recorded in the scene's history: render and
output settings, frame range, units, colour management, EEVEE and Workbench settings, the active camera,
and the world (its settings and node tree). The current frame, the 3D cursor and tool settings are not
part of it (no step). While Movie Mode is on nothing is recorded; what a person changed meanwhile is one step when it
goes off (#989), what Movie Mode set itself is none."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

C = bpy.context


def _r(v):
    return tuple(round(x, 5) for x in v) if hasattr(v, "__len__") else round(v, 5)


def _bg(w):
    return next(n for n in w.node_tree.nodes if n.bl_idname == "ShaderNodeBackground")


def state():
    sc = C.scene
    w = sc.world
    return (sc.render.resolution_x, sc.render.fps, sc.frame_end, sc.render.engine,
            _r(sc.unit_settings.scale_length), sc.view_settings.view_transform,
            sc.render.image_settings.file_format, sc.camera.name if sc.camera else None,
            _r(tuple(_bg(w).inputs["Color"].default_value)), _r(_bg(w).inputs["Strength"].default_value))


def _len(idb):
    h = runtime.history_of(idb)
    return len(h.entries) if h is not None else 0


def setup():
    L.fresh_scene()
    sc = C.scene
    if sc.world is None:
        sc.world = bpy.data.worlds.new("World")
    if bpy.app.version < (5, 0, 0):
        sc.world.use_nodes = True
    if sc.camera is None:
        bpy.ops.object.camera_add(location=(0, -8, 2))
        sc.camera = C.active_object
    bpy.ops.object.camera_add(location=(8, 0, 2))
    C.active_object.name = "Cam2"
    L.track_all()
    L.tick_like("baseline")


def test_scene_settings_come_back():
    setup()
    sc = C.scene
    states = [state()]
    eng = "BLENDER_WORKBENCH" if sc.render.engine != "BLENDER_WORKBENCH" else "CYCLES"
    for label, fn in (
            ("resolution", lambda: setattr(sc.render, "resolution_x", 1280)),
            ("fps", lambda: setattr(sc.render, "fps", 30)),
            ("frame end", lambda: setattr(sc, "frame_end", 120)),
            ("engine", lambda: setattr(sc.render, "engine", eng)),
            ("units", lambda: setattr(sc.unit_settings, "scale_length", 0.01)),
            ("view transform", lambda: setattr(sc.view_settings, "view_transform", "Standard")),
            ("file format", lambda: setattr(sc.render.image_settings, "file_format", "JPEG")),
            ("camera", lambda: setattr(sc, "camera", bpy.data.objects["Cam2"])),
            ("world colour", lambda: setattr(_bg(sc.world).inputs["Color"], "default_value", (0.2, 0.4, 0.8, 1))),
            ("world strength", lambda: setattr(_bg(sc.world).inputs["Strength"], "default_value", 2.5))):
        fn()
        L.tick_like(label)
        states.append(state())
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(sc)
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert state() in states, (pos, state())
    runtime._goto_history(h, 0, True)
    assert state() == states[0], (state(), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert state() == states[-1], (state(), states[-1])


def test_frame_cursor_and_tools_are_not_steps():
    setup()
    sc = C.scene
    n = _len(sc)
    sc.frame_set(17)
    L.tick_like("frame")
    sc.cursor.location = (1, 2, 3)
    L.tick_like("cursor")
    sc.tool_settings.use_snap = not sc.tool_settings.use_snap
    L.tick_like("snap")
    sc.frame_preview_start = 3
    L.tick_like("preview range")
    assert _len(sc) == n, (_len(sc), n)


def _changed(a, b, at=""):
    """The settings two recorded values differ in: {path: (old, new)}."""
    if isinstance(a, dict) and isinstance(b, dict):
        return {p: v for k in {**a, **b} for p, v in _changed(a.get(k), b.get(k), f"{at}/{k}").items()}
    return {} if a == b else {at: (a, b)}


def test_movie_mode_records_only_what_a_person_changed():
    """#989: nothing is recorded while Movie Mode is on; a setting the person changed meanwhile is one step when it goes off.
    What Movie Mode sets itself (camera, frame range, Lock Interface, the action for its keys) is none."""
    for lapse in (False, True):
        for change in (False, True):
            setup()
            sc = C.scene
            sc.hindsight.use_global = True
            bpy.data.objects["Cam2"].location.x += 1
            L.tick_like("move")
            ids = lambda: {(h.uid, e.seq): e for h in runtime.reg().histories.values() for e in h.entries}
            what, old, was, y = (lapse, change), ids(), sc.camera, sc.render.resolution_y
            if lapse:
                bpy.ops.hindsight.create_time_lapse()
            else:
                sc.hindsight.movie_mode = True
            L.tick_like("movie on")
            assert sc.camera != was, "Movie Mode's own camera"
            if change:
                sc.render.resolution_y = 600
            L.tick_like("while on")
            for f in (sc.frame_start, sc.frame_end) if lapse else ():
                sc.frame_set(f)
                L.tick_like("frame")
            assert ids().keys() == old.keys(), (what, "a step while Movie Mode is on")
            sc.hindsight.movie_mode = False
            L.tick_like("movie off")
            now = ids()
            made = [e for k, e in now.items() if k not in old]
            assert not old.keys() - now.keys(), (what, "a step is gone")
            assert [e.meta["label"] for e in made] == ["Change"] * change, (what, [e.meta["label"] for e in made])
            assert sc.camera == was and sc.render.resolution_y == (600 if change else y), what
            if not change:
                continue
            diff = {p: v for r in made[0].step.records for k, (a, b) in r.changes.items() for p, v in _changed(a, b, k).items()}
            assert diff == {"settings/render/resolution_y": (y, 600)}, (what, diff)
            h = runtime.history_of(sc)
            n = len(h.entries)
            for pos, value in ((n - 1, y), (n, 600), (0, y), (n, 600)):
                runtime._goto_history(h, pos, True)
                assert sc.render.resolution_y == value, (what, pos, sc.render.resolution_y)
            assert ids().keys() == now.keys(), (what, "the slider made or cut a step")
            sc.render.resolution_y = 700
            L.tick_like("after")
            assert _len(sc) == n + 1, (what, _len(sc), n)


def test_view_layer_settings():
    """D128: view layer passes and switches, and an add-on's view layer data, are recorded."""
    setup()
    sc = C.scene
    vl = C.view_layer
    read = lambda: (vl.use_pass_z, vl.use_pass_mist, vl.use_freestyle, vl.samples)
    states = [read()]
    for label, fn in (("z pass", lambda: setattr(vl, "use_pass_z", not vl.use_pass_z)),
                      ("mist", lambda: setattr(vl, "use_pass_mist", True)),
                      ("freestyle", lambda: setattr(vl, "use_freestyle", not vl.use_freestyle)),
                      ("samples", lambda: setattr(vl, "samples", 7))):
        fn()
        L.tick_like(label)
        states.append(read())
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(sc)
    runtime._goto_history(h, h.cursor - 4, True)
    assert read() == states[0], (read(), states[0])
    runtime._goto_history(h, h.cursor + 4, True)
    assert read() == states[-1], (read(), states[-1])


def _keys(x):
    ad = getattr(x, "animation_data", None)
    if ad is None or ad.action is None:
        return 0
    from hindsight.bl import adapters
    return sum(len(f.keyframe_points) for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None))
               if not f.data_path.startswith("hindsight."))


def test_scene_and_world_animation():
    """D125: keyframes on the scene's settings and on the world's node inputs are recorded in the
    scene's history; Movie Mode's own keys aren't."""
    setup()
    sc = C.scene
    read = lambda: (_keys(sc), _keys(sc.world.node_tree))
    states = [read()]
    for label, fn in (("scene key", lambda: sc.keyframe_insert("audio_volume", frame=1)),
                      ("world key", lambda: _bg(sc.world).inputs["Strength"].keyframe_insert("default_value", frame=1))):
        fn()
        L.tick_like(label)
        states.append(read())
    assert states == [(0, 0), (1, 0), (1, 1)], states
    h = runtime.history_of(sc)
    runtime._goto_history(h, h.cursor - 2, True)
    assert read() == (0, 0), read()
    runtime._goto_history(h, h.cursor + 2, True)
    assert read() == (1, 1), read()


if __name__ == "__main__":
    H.run(test_scene_settings_come_back)
    H.run(test_frame_cursor_and_tools_are_not_steps)
    H.run(test_movie_mode_records_only_what_a_person_changed)
    H.run(test_scene_and_world_animation)
    H.run(test_view_layer_settings)
    H.finish()
