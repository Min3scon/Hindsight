"""What is a step and what isn't. A change in any tab of the Properties editor is one step, named after
what changed, and going back undoes it. Hindsight's own settings and what only the interface shows are
never a step."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime

C = bpy.context


def hists():
    reg = runtime.reg()
    return {u: h for u in reg.everything for h in [reg.history_for(u)] if h is not None}


def total():
    return sum(len(h.entries) for h in hists().values())


def ui(fn):
    """One change through the interface: the value, Blender's undo push, then Hindsight's timer.
    Returns [(history, step)] for the steps it made."""
    before = {u: len(h.entries) for u, h in hists().items()}
    fn()
    C.view_layer.update()
    datarec.tick(flush=True)
    return [(h, e.load()) for u, h in hists().items() for e in h.entries[before.get(u, 0):]]


def own_operator(idname, fn):
    """An operator of Hindsight that ends: the timer finds a new last operator in Blender's list."""
    class Op:
        bl_idname, bl_label = idname, "Hindsight's own"

    class WM:
        operators = [Op]

    class Ctx:
        window_manager = WM

        def __getattr__(self, k):
            return getattr(C, k)
    real, marker = datarec.bpy, datarec._ops_marker

    class Bpy:
        context = Ctx()

        def __getattr__(self, k):
            return getattr(real, k)
    datarec._OPS["marker"] = (1, 1)
    datarec.bpy, datarec._ops_marker = Bpy(), lambda: (2, 2)
    try:
        return ui(fn)
    finally:
        datarec.bpy, datarec._ops_marker = real, marker


def setup():
    L.fresh_scene()
    sc = C.scene
    if sc.world is None:
        sc.world = bpy.data.worlds.new("World")
    ob = bpy.data.objects.new("Crate", bpy.data.meshes.new("Crate"))
    ob.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    sc.collection.objects.link(ob)
    ob.modifiers.new("Bevel", 'BEVEL')
    ob.modifiers.new("Array", 'ARRAY')
    ob.constraints.new('LIMIT_LOCATION')
    m = bpy.data.materials.new("Paint")
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    ob.data.materials.append(m)
    for name, data in (("Lamp", bpy.data.lights.new("Lamp", 'SPOT')), ("Cam", bpy.data.cameras.new("Cam")),
                       ("Curve", bpy.data.curves.new("Curve", 'CURVE'))):
        sc.collection.objects.link(bpy.data.objects.new(name, data))
    C.view_layer.objects.active = ob
    L.track_all()
    L.tick_like("baseline")
    ui(lambda: None)
    return ob


def places(ob):
    """(tab, struct) for the tabs of the Properties editor."""
    sc, ds = C.scene, bpy.data.objects
    out = [("render", sc.render), ("render", sc.eevee), ("render", sc.display), ("render", sc.view_settings),
           ("render", sc.display_settings), ("render", sc.sequencer_colorspace_settings),
           ("render", sc.render.bake), ("output", sc.render.image_settings), ("output", sc.render.ffmpeg),
           ("view layer", C.view_layer), ("view layer", getattr(C.view_layer, "eevee", None)),
           ("scene", sc), ("scene", sc.unit_settings), ("world", sc.world),
           ("world", getattr(sc.world, "light_settings", None)), ("world", getattr(sc.world, "mist_settings", None)),
           ("object", ob), ("object", ob.display), ("modifiers", ob.modifiers[0]), ("modifiers", ob.modifiers[1]),
           ("constraints", ob.constraints[0]), ("data", ob.data), ("data", ds["Lamp"].data),
           ("data", ds["Cam"].data), ("data", ds["Cam"].data.dof), ("data", ds["Curve"].data),
           ("material", ob.data.materials[0])]
    if hasattr(sc, "cycles"):
        out.append(("render", sc.cycles))
    return [(t, s) for t, s in out if s is not None]


# what only the interface shows, or isn't a setting of the project
VIEW_ONLY = {"frame_current", "frame_subframe", "frame_float", "name", "tag", "use_fake_user", "use_extra_user",
             "show_expanded", "is_active", "active_shape_key_index", "active_material_index", "use_nodes",
             "show_subframe", "use_preview_range", "frame_preview_start", "frame_preview_end", "use_preview_adjustment"}


def other(st, p):
    v = getattr(st, p.identifier)
    if p.type == 'BOOLEAN' and not p.is_array:
        return not v
    if p.type == 'ENUM' and not p.is_enum_flag:
        return next((i.identifier for i in p.enum_items if i.identifier != v), None)
    if p.type in ('INT', 'FLOAT') and not p.is_array:
        for w in (v + 1, v - 1, v / 2):
            w = int(w) if p.type == 'INT' else w
            if p.hard_min <= w <= p.hard_max and w != v:
                return w
    if p.type == 'FLOAT' and p.is_array and p.subtype != 'MATRIX' and p.array_dimensions[1] == 0:
        return tuple(x + 0.25 if x + 0.25 <= p.hard_max else x - 0.25 for x in v)
    return None


def same(a, b):
    f = lambda v: tuple(round(x, 4) for x in v) if hasattr(v, "__len__") and not isinstance(v, str) else (
        round(v, 4) if isinstance(v, float) else v)
    return f(a) == f(b)


def test_every_property_is_one_step():
    ob = setup()
    seen, wrong = 0, []
    for tab, st in places(ob):
        print(f"  {tab}/{st.bl_rna.identifier}: {seen} so far, {len(wrong)} wrong", flush=True)
        for p in st.bl_rna.properties:
            if p.is_readonly or p.is_hidden or p.identifier in VIEW_ONLY or p.identifier in ("rna_type", "hindsight"):
                continue
            where = f"{tab}/{st.bl_rna.identifier}.{p.identifier}"
            try:
                old, new = getattr(st, p.identifier), other(st, p)
                old = tuple(old) if hasattr(old, "__len__") and not isinstance(old, str) else old
                if new is None:
                    continue
                made = ui(lambda: setattr(st, p.identifier, new))
                if same(getattr(st, p.identifier), old):
                    continue
            except (TypeError, AttributeError, RuntimeError):
                continue
            seen += 1
            if len(made) != 1:
                wrong.append(f"{where}: {len(made)} steps {[s.label for _h, s in made]}")
            elif made[0][1].label == "Change":
                wrong.append(f"{where}: called Change")
            for h, _s in made:
                runtime._goto_history(h, h.cursor - 1, True)
            if made and not same(getattr(st, p.identifier), old):
                wrong.append(f"{where}: going back left {getattr(st, p.identifier)!r}, was {old!r}")
            if not made:
                setattr(st, p.identifier, old)
            ui(lambda: None)
    print(f"WHAT-COUNTS {bpy.app.version_string}: {seen} properties, {len(wrong)} wrong")
    assert seen > 300, seen
    assert not wrong, f"{len(wrong)} of {seen} wrong:\n" + "\n".join(wrong)


def test_names_say_what_changed():
    ob = setup()
    sc = C.scene
    for fn, want in ((lambda: setattr(ob, "location", (0, 0, 3)), "Location"),
                     (lambda: setattr(sc.render, "resolution_x", 1280), "Render: Resolution X"),
                     (lambda: setattr(sc.render, "fps", 30), "Render: FPS"),
                     (lambda: setattr(ob.modifiers["Bevel"], "width", 0.5), "Bevel: Width")):
        got = [s.label for _h, s in ui(fn)]
        assert got == [want], (got, want)


def test_own_settings_are_never_a_step():
    ob = setup()
    ob.location.x = 2
    ui(lambda: None)
    n = total()
    for on in (False, True):
        own_operator("HINDSIGHT_OT_record_everything", lambda: datarec.set_tracked(ob, on))
        own_operator("HINDSIGHT_OT_record_scene", lambda: datarec.set_tracked(C.scene, on))
    assert total() == n, [(h.uid, [e.load().label for e in h.entries]) for h in hists().values()]
    for on in (True, False):
        own_operator("HINDSIGHT_OT_toggle_global", lambda: runtime.set_global(C, on))
        own_operator("HINDSIGHT_OT_toggle_preserve_modes", lambda: runtime.set_preserve_modes(C, on))
    s = C.scene.hindsight
    for p in s.bl_rna.properties:
        new = None if p.is_readonly or p.identifier in ("rna_type", "movie_mode") else other(s, p)
        if new is not None:
            old = getattr(s, p.identifier)
            ui(lambda: setattr(s, p.identifier, new))
            ui(lambda: setattr(s, p.identifier, old))
    assert total() == n, [(h.uid, [e.load().label for e in h.entries]) for h in hists().values()]


def test_own_operator_never_names_a_step():
    """What the last operator of Hindsight finds changed was changed before it: named after that."""
    ob = setup()
    made = own_operator("HINDSIGHT_OT_toggle_global", lambda: setattr(ob, "location", (0, 0, 5)))
    assert [s.label for _h, s in made] == ["Location"], [s.label for _h, s in made]


def test_interface_is_never_a_step():
    ob = setup()
    sc, ts, n = C.scene, C.scene.tool_settings, total()
    for st, p in [(ts, p) for p in ts.bl_rna.properties] + [(sc.cursor, p) for p in sc.cursor.bl_rna.properties] \
            + [(sc, sc.bl_rna.properties[k]) for k in ("frame_current", "use_preview_range", "show_subframe")]:
        if p.is_readonly or p.identifier == "rna_type":
            continue
        try:
            new = other(st, p)
            made = ui(lambda: setattr(st, p.identifier, new)) if new is not None else ()
        except (TypeError, AttributeError, RuntimeError):
            continue
        assert not made, (st.bl_rna.identifier, p.identifier, [s.label for _h, s in made])
    for m in list(ob.modifiers) + list(ob.constraints):
        assert not ui(lambda: setattr(m, "show_expanded", not m.show_expanded)), m.name
    for o in sc.objects:
        assert not ui(lambda: o.select_set(not o.select_get())), o.name
        assert not ui(lambda: setattr(C.view_layer.objects, "active", o)), o.name
    assert total() == n


def test_a_visit_to_edit_mode_without_a_change_is_no_step():
    ob = setup()
    dup = ob.copy()                       # Alt+D: the same mesh
    C.scene.collection.objects.link(dup)
    L.track_all()
    runtime.set_global(C, True)
    ui(lambda: None)
    for o in (ob, dup):
        C.view_layer.objects.active = o
        o.select_set(True)
        n = total()
        for _ in range(5):
            for mode in ('EDIT', 'OBJECT'):
                bpy.ops.object.mode_set(mode=mode)
                runtime._tick_once()
                L.tick_like("Toggle Edit Mode")
        got = [e.load().label for h in hists().values() for e in h.entries]
        assert total() == n, (o.name, n, got)


if __name__ == "__main__":
    H.run(test_a_visit_to_edit_mode_without_a_change_is_no_step)
    H.run(test_names_say_what_changed)
    H.run(test_own_settings_are_never_a_step)
    H.run(test_own_operator_never_names_a_step)
    H.run(test_interface_is_never_a_step)
    H.run(test_every_property_is_one_step)
    H.finish()
