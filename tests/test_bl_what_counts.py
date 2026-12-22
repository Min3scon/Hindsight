"""What is a step and what isn't. A change in any tab of the Properties editor is one step, named after
what changed, and going back undoes it. Hindsight's own settings and what only the interface shows are
never a step."""
import os, re, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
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
    before = {u: list(h.entries) for u, h in hists().items()}     # not how many: after a jump back a new step replaces the undone ones
    fn()
    C.view_layer.update()
    datarec.tick(flush=True)
    return [(h, e.load()) for u, h in hists().items() for e in h.entries
            if not any(e is b for b in before.get(u, ()))]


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


def places():
    """(tab, function that gives the struct) for the tabs of the Properties editor. A function: a jump makes an
    add-on's group (sc.cycles) again, and Blender crashes on, or loses, what is written to the one before."""
    sc, ds = C.scene, bpy.data.objects
    ob = ds["Crate"]
    return [("render", lambda: sc.render), ("render", lambda: sc.eevee), ("render", lambda: sc.display),
            ("render", lambda: sc.view_settings), ("render", lambda: sc.display_settings),
            ("render", lambda: sc.sequencer_colorspace_settings), ("render", lambda: sc.render.bake),
            ("output", lambda: sc.render.image_settings), ("output", lambda: sc.render.ffmpeg),
            ("view layer", lambda: C.view_layer), ("view layer", lambda: C.view_layer.eevee),
            ("scene", lambda: sc), ("scene", lambda: sc.unit_settings), ("world", lambda: sc.world),
            ("world", lambda: sc.world.light_settings), ("world", lambda: sc.world.mist_settings),
            ("object", lambda: ob), ("object", lambda: ob.display), ("modifiers", lambda: ob.modifiers[0]),
            ("modifiers", lambda: ob.modifiers[1]), ("constraints", lambda: ob.constraints[0]),
            ("data", lambda: ob.data), ("data", lambda: ds["Lamp"].data), ("data", lambda: ds["Cam"].data),
            ("data", lambda: ds["Cam"].data.dof), ("data", lambda: ds["Curve"].data),
            ("material", lambda: ob.data.materials[0]), ("render", lambda: sc.cycles)]


# what only the interface shows, or isn't a setting of the project
VIEW_ONLY = {"frame_current", "frame_subframe", "frame_float", "tag", "use_extra_user",
             "show_expanded", "is_active", "active_shape_key_index", "active_material_index",
             "show_subframe", "use_preview_range", "frame_preview_start", "frame_preview_end", "use_preview_adjustment",
             # the timeline's own view and jumps
             "time_jump_unit", "time_jump_delta", "lock_frame_selection_to_range", "show_keys_from_selected_only",
             "wrap_timeline_navigation",
             # what the material preview shows, the slot painted on, what painting selects by, the shape key shown alone
             "preview_render_type", "use_preview_world", "paint_active_slot", "use_paint_mask", "use_paint_mask_vertex",
             "use_paint_bone_selection", "show_only_shape_key",
             "active",                              # which constraint is the active one
             "use_fake_user", "is_runtime_data"}    # what Blender keeps in the file, not how anything looks


def other(st, p):
    """Another value the property can have, or None."""
    v = getattr(st, p.identifier)
    if p.type == 'BOOLEAN':
        return (not v[0], *v[1:]) if p.is_array and p.array_dimensions[1] == 0 else None if p.is_array else not v
    if p.type == 'ENUM' and p.is_enum_flag:
        return next((v ^ {i.identifier} for i in p.enum_items), None)
    if p.type == 'ENUM':
        return next((i.identifier for i in p.enum_items if i.identifier != v), None)
    if p.type == 'STRING':
        return v + "1"
    if p.type in ('INT', 'FLOAT') and not p.is_array:
        for w in (v + 1, v - 1, v / 2):
            w = int(w) if p.type == 'INT' else w
            if p.hard_min <= w <= p.hard_max and w != v:
                return w
    if p.type in ('INT', 'FLOAT') and p.is_array and p.subtype != 'MATRIX' and p.array_dimensions[1] == 0:
        d = 1 if p.type == 'INT' else 0.25
        return tuple(x + d if x + d <= p.hard_max else x - d for x in v)
    return None


def same(a, b):
    f = lambda v: tuple(round(x, 4) for x in v) if hasattr(v, "__len__") and not isinstance(v, (str, set)) else (
        round(v, 4) if isinstance(v, float) else v)
    return f(a) == f(b)


def plain(v):
    return tuple(v) if hasattr(v, "__len__") and not isinstance(v, (str, set)) else v


def test_every_property_is_one_step():
    setup()
    seen = wrong = 0
    table, told = ["tab\tstruct\tproperty\ttype\tverdict\tlabels\tupdates"], set()

    def note(_scene, dg):
        told.update(type(u.id.original).__name__ for u in dg.updates)
    bpy.app.handlers.depsgraph_update_post.append(note)
    for tab, get in places():
        try:
            props = list(get().bl_rna.properties)
        except AttributeError:
            continue                                # not in this Blender, or without this add-on
        rows = {}                                   # what is wrong -> the properties, on one line: CI shows 30
        print(f"{tab}/{get().bl_rna.identifier}:", end=" ", flush=True)
        for p in props:
            if p.is_readonly or p.is_hidden or p.identifier in VIEW_ONLY or p.identifier in ("rna_type", "hindsight"):
                continue
            k = p.identifier

            def change():
                # the interface tags the datablock for every property; Python only for those with an update
                setattr(get(), k, new)
                get().id_data.update_tag()
            try:
                old, new = plain(getattr(get(), k)), other(get(), p)
                if new is None:
                    continue
                told.clear()
                made = ui(change)
                updates = sorted(told)
                now = plain(getattr(get(), k))
                if same(now, old):
                    continue
            except (TypeError, AttributeError, RuntimeError, ValueError):
                continue
            seen += 1
            bad = []
            if len(made) != 1:
                bad.append(f"{len(made)} steps" + "".join(f" [{s.label}]" for _h, s in made))
            elif re.search(r"^(Change$|Values\b)|\b[0-9a-f]{16}\b", made[0][1].label, re.I):
                bad.append("the name doesn't say what")
            for h, _s in made:
                runtime._goto_history(h, h.cursor - 1, True)
            C.view_layer.update()                   # an object's dimensions are read from its evaluated mesh
            back = plain(getattr(get(), k))
            if made and not same(back, old):
                bad.append("going back changed nothing" if same(back, now) else f"going back gave {back!r} for {old!r}")
            for b in bad:
                rows.setdefault(b, []).append(k)
            wrong += bool(bad)
            table.append("\t".join((tab, get().bl_rna.identifier, k, p.type, "; ".join(bad) or "good",
                                    " | ".join(s.label for _h, s in made), " ".join(updates))))
            if not made:
                setattr(get(), k, old)
            ui(lambda: None)
        print("; ".join(f"{b}: {' '.join(ks)}" for b, ks in rows.items()) or "good", flush=True)
    bpy.app.handlers.depsgraph_update_post.remove(note)
    path = os.path.join(os.path.dirname(__file__), "..", ".tmp", "results", f"what_counts-{bpy.app.version_string.split()[0]}.tsv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:            # every row; CI keeps it as an artifact
        f.write("\n".join(table) + "\n")
    print(f"WHAT-COUNTS {bpy.app.version_string}: {seen} properties, {wrong} wrong", flush=True)
    assert seen > 300, seen
    assert not wrong, f"{wrong} of {seen} wrong, listed above"


def test_names_say_what_changed():
    ob = setup()
    sc = C.scene
    sc.world.name = "World"
    bsdf = lambda k: next(n for n in bpy.data.materials["Paint"].node_tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs[k]
    ui(lambda: None)
    for fn, want in ((lambda: setattr(ob, "location", (0, 0, 3)), "Location"),
                     (lambda: setattr(sc.render, "resolution_x", 1280), "Render: Resolution X"),
                     (lambda: setattr(sc.render, "fps", 30), "Render: FPS"),
                     (lambda: setattr(ob.modifiers["Bevel"], "width", 0.5), "Bevel: Width"),
                     (lambda: setattr(bpy.data.lights["Lamp"], "energy", 50), "Lamp: Power"),
                     (lambda: setattr(bpy.data.cameras["Cam"], "lens", 85), "Cam: Focal Length"),
                     (lambda: setattr(sc.world, "color", (1, 0, 0)), "World: Color"),
                     (lambda: setattr(bsdf("Base Color"), "default_value", (1, 0, 0, 1)), "Paint: Base Color"),
                     (lambda: setattr(bsdf("Roughness"), "default_value", 0.1), "Paint: Roughness")):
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
