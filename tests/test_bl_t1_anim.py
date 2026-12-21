"""D120: with Record everything, animation is recorded: inserting keyframes, moving them, changing
their interpolation, deleting keyframes and F-curves, and which action the object plays. Going back
over the first keyframe takes the animation off; going forward brings the action back, made again if
it was gone from the file. Changing the frame is never a step."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import adapters, runtime
from hindsight.core import globaltl

C = bpy.context


def fcurves(ob):
    ad = ob.animation_data
    if ad is None or ad.action is None:
        return []
    return adapters._fcurves(ad.action, getattr(ad, "action_slot", None))


def anim_state(ob):
    ad = ob.animation_data
    act = ad.action.name if ad is not None and ad.action is not None else None
    rows = []
    for fc in sorted(fcurves(ob), key=lambda f: (f.data_path, f.array_index)):
        rows.append((fc.data_path, fc.array_index,
                     tuple((round(k.co[0], 4), round(k.co[1], 4), k.interpolation) for k in fc.keyframe_points)))
    return (act, tuple(rows))


def fc_of(ob, path, index):
    return next(f for f in fcurves(ob) if f.data_path == path and f.array_index == index)


def test_keyframes_come_back():
    L.fresh_scene()
    a = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")
    C.scene.frame_set(1)
    states = [anim_state(a)]

    def op(label, fn):
        fn()
        L.tick_like(label)
        states.append(anim_state(a))
    op("key 1", lambda: a.keyframe_insert("location", frame=1))

    def key10():
        a.location.x += 2
        a.keyframe_insert("location", index=0, frame=10)
    op("key 10", key10)
    op("move key", lambda: setattr(fc_of(a, "location", 0).keyframe_points[1], "co", (12.0, 3.0)))
    op("interpolation", lambda: setattr(fc_of(a, "location", 0).keyframe_points[0], "interpolation", "LINEAR"))
    op("key scale", lambda: a.keyframe_insert("scale", index=2, frame=5))

    def del_key():
        fc = fc_of(a, "location", 0)
        fc.keyframe_points.remove(fc.keyframe_points[0])
    op("delete key", del_key)

    def del_curve():
        fc = fc_of(a, "location", 1)
        coll = adapters._fcurve_coll(a.animation_data.action,
                                     getattr(getattr(a.animation_data, "action_slot", None), "identifier", None),
                                     create=False)[0]
        coll.remove(fc)
    op("delete curve", del_curve)
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(a)
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert anim_state(a) in states, (pos, anim_state(a))
    runtime._goto_history(h, 0, True)
    assert anim_state(a) == states[0], (anim_state(a), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert anim_state(a) == states[-1], (anim_state(a), states[-1])


def test_frame_change_is_not_a_step_and_gone_action_is_made_again():
    L.fresh_scene()
    a = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")
    a.keyframe_insert("location", frame=1)
    a.location.z += 1
    a.keyframe_insert("location", frame=20)
    L.tick_like("keys")
    keyed = anim_state(a)
    h = runtime.history_of(a)
    n = len(h.entries)
    for f in (5, 10, 15):
        C.scene.frame_set(f)
        L.tick_like("frame")
    assert len(h.entries) == n, "the frame isn't a step"
    runtime._goto_history(h, 0, True)
    assert anim_state(a)[0] is None
    # D162: the jump takes away the action the keys made, as Blender's undo (and saving and opening) does
    assert not [x.name for x in bpy.data.actions if x.users == 0], [x.name for x in bpy.data.actions]
    runtime._goto_history(h, len(h.entries), True)
    assert anim_state(a) == keyed, (anim_state(a), keyed)


def _handles(ob):
    out = []
    for fc in fcurves(ob):
        kp = fc.keyframe_points
        for f in ("co", "handle_left", "handle_right"):
            buf = [0.0] * (2 * len(kp))
            kp.foreach_get(f, buf)
            out.append(tuple(round(x, 5) for x in buf))
    return out


def test_keys_an_importer_added_come_back_as_they_were():
    """D224 (s_addon_bundled): keys added the way an importer adds them (BVH: keyframe_points.add, then their
    co), whose handles were never worked out, are put back as they were: going back over them and forward again
    gives the same handles, and the walk makes no step of its own."""
    L.fresh_scene()
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    L.track_all()
    L.tick_like("baseline")

    def import_keys():
        a.keyframe_insert("location", index=2, frame=1)
        kp = fc_of(a, "location", 2).keyframe_points
        kp.add(2)
        kp.foreach_set("co", [1.0, 0.0, 2.0, 0.5, 3.0, 1.0])
    import_keys()
    L.tick_like("import")
    keyed = _handles(a)
    assert keyed[1] != tuple(round(x, 5) for x in _recalculated(a)), "the handles were worked out"
    b.location.x = 4
    L.tick_like("move")
    groups = len(globaltl.global_groups(runtime.reg(), runtime._visible_uids()))
    before = L.lengths()
    for pos in list(range(groups, -1, -1)) + list(range(groups + 1)):
        runtime.global_goto(C, pos)
    assert _handles(a) == keyed, (_handles(a), keyed)
    L.tick_like("after the walk")
    assert L.lengths() == before, (before, L.lengths())


def _recalculated(ob):
    """The left handles the F-curve's keys would have once Blender works them out (on a copy)."""
    act = ob.animation_data.action.copy()
    try:
        slot = getattr(ob.animation_data, "action_slot", None)
        fc = next(f for f in adapters._fcurves(act, slot) if f.data_path == "location" and f.array_index == 2)
        fc.update()
        buf = [0.0] * (2 * len(fc.keyframe_points))
        fc.keyframe_points.foreach_get("handle_left", buf)
        return buf
    finally:
        bpy.data.actions.remove(act)


def drv_state(ob):
    ad = ob.animation_data
    if ad is None:
        return ((), ())
    drv = tuple((f.data_path, f.array_index, f.driver.type, f.driver.expression,
                 tuple((v.name, v.type, tuple((t.id.name if t.id else None, t.data_path) for t in v.targets))
                       for v in f.driver.variables)) for f in ad.drivers)
    nla = tuple((t.name, t.mute, tuple((s.name, round(s.frame_start, 3), s.action.name if s.action else None)
                                       for s in t.strips)) for t in ad.nla_tracks)
    return (drv, nla)


def test_drivers_and_nla():
    L.fresh_scene()
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    act = bpy.data.actions.new("Walk")
    act.use_fake_user = True
    L.track_all()
    L.tick_like("baseline")
    states = [drv_state(a)]

    def op(label, fn):
        fn()
        L.tick_like(label)
        states.append(drv_state(a))

    def add_driver():
        fc = a.driver_add("scale", 0)
        v = fc.driver.variables.new()
        v.name = "x"
        v.targets[0].id = b
        v.targets[0].data_path = "location.x"
        fc.driver.expression = "x * 2"
    op("driver", add_driver)
    op("expression", lambda: setattr(a.animation_data.drivers[0].driver, "expression", "x + 1"))

    def add_var():
        v = a.animation_data.drivers[0].driver.variables.new()
        v.name = "y"
        v.targets[0].id = b
        v.targets[0].data_path = "location.y"
    op("variable", add_var)

    def strip():
        t = a.animation_data.nla_tracks.new()
        t.name = "Base"
        t.strips.new("Walk", 1, act)
    op("strip", strip)
    op("mute track", lambda: setattr(a.animation_data.nla_tracks[0], "mute", True))
    op("remove driver", lambda: a.animation_data.drivers.remove(a.animation_data.drivers[0]))
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(a)
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert drv_state(a) in states, (pos, drv_state(a))
    runtime._goto_history(h, 0, True)
    assert drv_state(a) == states[0], (drv_state(a), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert drv_state(a) == states[-1], (drv_state(a), states[-1])


def _fc_count(x):
    ad = getattr(x, "animation_data", None)
    if ad is None or ad.action is None:
        return 0
    return sum(len(f.keyframe_points) for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None)))


def test_data_shape_key_and_material_animation():
    """D125: keyframes on a light's energy, a shape key's value and a material's node input are
    recorded with the object, and going back takes them off again."""
    L.fresh_scene()
    a = bpy.data.objects["A"]
    a.shape_key_add(name="Basis")
    smile = a.shape_key_add(name="Smile")
    m = bpy.data.materials.new("Keyed")
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    a.data.materials.append(m)
    bsdf = next(n for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    bpy.ops.object.light_add(type="POINT", location=(0, 0, 3))
    lamp = C.active_object
    L.track_all()
    L.tick_like("baseline")
    read = lambda: (_fc_count(lamp.data), _fc_count(a.data.shape_keys), _fc_count(m.node_tree))
    states = [read()]
    for label, fn in (("light key", lambda: lamp.data.keyframe_insert("energy", frame=1)),
                      ("light key 2", lambda: lamp.data.keyframe_insert("energy", frame=10)),
                      ("shape key", lambda: smile.keyframe_insert("value", frame=1)),
                      ("node key", lambda: bsdf.inputs["Roughness"].keyframe_insert("default_value", frame=1))):
        fn()
        L.tick_like(label)
        states.append(read())
    assert states == [(0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 1, 0), (2, 1, 1)], states
    hists = [runtime.history_of(lamp), runtime.history_of(a)]
    for h in hists:
        while h.cursor > 0:
            runtime._goto_history(h, h.cursor - 1, True)
    assert read() == states[0], read()
    for h in hists:
        runtime._goto_history(h, len(h.entries), True)
    assert read() == states[-1], read()


_MOD_SKIP = frozenset({"rna_type", "show_expanded", "active"})
_FRAMES = (0.0, 0.5, 1.0, 3.5, 7.0, 12.0, 25.0)


def _r(v):
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, (set, frozenset)):
        return tuple(sorted(v))
    if hasattr(v, "__len__") and not isinstance(v, str):
        return tuple(_r(x) for x in v)
    return v


def mod_state(fc):
    """Every value of an F-curve's modifiers, an Envelope's control points too, and the curve evaluated at
    several frames (its modifiers included)."""
    mods = []
    for m in fc.modifiers:
        vals = tuple((p.identifier, _r(getattr(m, p.identifier))) for p in m.bl_rna.properties
                     if not p.is_readonly and p.type not in ("COLLECTION", "POINTER")
                     and p.identifier not in _MOD_SKIP)
        pts = tuple((_r(p.frame), _r(p.min), _r(p.max)) for p in getattr(m, "control_points", ()))
        mods.append((m.type, vals, pts))
    return (fc.data_path, fc.array_index, tuple(mods), tuple(round(fc.evaluate(f), 4) for f in _FRAMES))


def set_points(m, *frames, tag=None, **values):
    """Add control points to an Envelope at frames and set every point's min and max. Through foreach_set: a
    point's own min and max setters crash Blender in these tests (4.2). foreach_set sends no update, so tag:
    the datablock a change in the Graph Editor would tag (what makes it a step)."""
    for f in frames:
        m.control_points.add(f)
    for k, v in values.items():
        m.control_points.foreach_set(k, v)
    if tag is not None:
        tag.update_tag()


def _modifier_steps(ob, read, ops):
    """Run each op as its own step (each must be one) and return {history length: read()}."""
    steps = lambda: len(getattr(runtime.history_of(ob), "entries", ()))
    states = {steps(): read(ob)}
    for label, fn in ops:
        n = steps()
        fn()
        L.tick_like(label)
        assert steps() == n + 1, (label, "no step", n, steps())
        states[n + 1] = read(ob)
        assert states[n + 1] != states[n], (label, "nothing changed", states[n])
    return states


def _walk(ob, read, states):
    h = runtime.history_of(ob)
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        if pos in states:
            assert read(ob) == states[pos], (pos, read(ob), states[pos])


def _save_reload_walk(name, read, states):
    import shutil, tempfile
    from hindsight.bl import prefs
    tmp = tempfile.mkdtemp(prefix="hs_ffmod_")
    try:
        path = os.path.join(tmp, "f.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        ob = bpy.data.objects[name]
        h = runtime.history_of(ob)
        assert h is not None and read(ob) == states[len(h.entries)], ("reload", read(ob))
        _walk(ob, read, states)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_action_fcurve_modifiers_come_back():
    """#15 (PR #192's note): an action's F-curve modifiers (Noise, Cycles, Generator, Envelope, Limits, Stepped,
    Built-in function) were not recorded, a driver's were: adding, editing or removing one was no step, and
    walking history lost it. A legacy action on 4.2, a slot's channelbag on 4.4+."""
    L.fresh_scene()
    a = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")
    C.scene.frame_set(1)
    for f, x in ((1, 0.0), (10, 2.0)):
        a.location, a.scale = (x, x, x), (1.0 + x, 1.0, 1.0)
        a.keyframe_insert("location", frame=f)
        a.keyframe_insert("scale", index=0, frame=f)
    L.tick_like("keys")

    def read(ob):
        return tuple(mod_state(fc) for fc in sorted(fcurves(ob), key=lambda f: (f.data_path, f.array_index)))

    def fc(i, path="location"):
        return fc_of(a, path, i)

    def mod(i, k=0, path="location"):
        return fc(i, path).modifiers[k]

    def add(i, kind, path="location", **values):
        m = fc(i, path).modifiers.new(kind)
        for k, v in values.items():
            setattr(m, k, v)
        return m

    def envelope():
        set_points(add(1, "ENVELOPE", reference_value=0.5), 1.0, 10.0, min=(-1.0, 0.0), max=(1.0, 3.0))

    def edit_values():
        set_points(mod(1), min=(-2.0, 0.2, 0.0), max=(1.0, 0.8, 5.0), tag=a.animation_data.action)

    def generator():
        m = add(2, "GENERATOR", poly_order=2)
        m.coefficients = (0.5, 1.0, -0.25)

    ops = [("noise", lambda: add(0, "NOISE", strength=2.0, scale=3.0)),
           ("envelope", envelope),
           ("generator", generator),
           ("edit noise", lambda: [setattr(mod(0), "strength", 0.5), setattr(mod(0), "phase", 2.0)]),
           ("add an envelope point", lambda: set_points(mod(1), 5.0)),
           ("edit envelope points", edit_values),
           ("edit generator coefficients", lambda: setattr(mod(2), "coefficients", (1.0, -0.5, 0.125))),
           ("cycles", lambda: add(0, "CYCLES", "scale", mode_before="REPEAT_OFFSET", mode_after="MIRROR")),
           ("limits", lambda: add(1, "LIMITS", use_max_y=True, max_y=1.5)),
           ("stepped", lambda: add(2, "STEPPED", frame_step=3.0)),
           ("function", lambda: add(0, "FNGENERATOR", "scale", function_type="SIN", amplitude=0.5,
                                    use_additive=True)),
           ("edit function", lambda: setattr(mod(0, 1, "scale"), "amplitude", 2.0)),
           ("remove noise", lambda: fc(0).modifiers.remove(mod(0))),
           ("remove an envelope point", lambda: mod(1).control_points.remove(mod(1).control_points[1]))]
    states = _modifier_steps(a, read, ops)
    _walk(a, read, states)
    _save_reload_walk("A", read, states)


def test_driver_envelope_points_come_back():
    """#15: a driver's F-curve modifiers were recorded but an Envelope's control points weren't: editing them
    was no step, and walking history left them as they were."""
    L.fresh_scene()
    a = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")

    def read(ob):
        ad = ob.animation_data
        return tuple(mod_state(fc) for fc in (ad.drivers if ad is not None else ()))

    def env():
        return next(m for m in a.animation_data.drivers[0].modifiers if m.type == "ENVELOPE")

    def driver():
        fc = a.driver_add("location", 2)
        fc.driver.type, fc.driver.expression = "SCRIPTED", "0.5"
        set_points(fc.modifiers.new("ENVELOPE"), 0.0, 1.0, min=(-1.0, 0.0), max=(1.0, 3.0))

    ops = [("driver with an envelope", driver),
           ("add an envelope point", lambda: set_points(env(), 0.5)),
           ("edit envelope points", lambda: set_points(env(), min=(-3.0, 0.25, 0.0), tag=a)),
           ("move an envelope point", lambda: set_points(env(), frame=(0.0, 0.5, 2.0), tag=a)),
           ("remove an envelope point", lambda: env().control_points.remove(env().control_points[0]))]
    states = _modifier_steps(a, read, ops)
    _walk(a, read, states)
    _save_reload_walk("A", read, states)


if __name__ == "__main__":
    H.run(test_keys_an_importer_added_come_back_as_they_were)
    H.run(test_keyframes_come_back)
    H.run(test_frame_change_is_not_a_step_and_gone_action_is_made_again)
    H.run(test_drivers_and_nla)
    H.run(test_data_shape_key_and_material_animation)
    H.run(test_action_fcurve_modifiers_come_back)
    H.run(test_driver_envelope_points_come_back)
    H.finish()
