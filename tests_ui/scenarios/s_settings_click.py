"""Settings changed with the mouse, as in the Properties editor: a drag on a number, a click on a tick or a
choice. Each is one step, named after what changed, and going back undoes it. The buttons are Blender's own
(layout.prop), drawn one at a time in the sidebar so that the mouse finds them. Every row goes into
.tmp/ui/settings_click-<version>.tsv, with the datablocks Blender reported as changed."""
import os
import re

import bpy

import common as C

ROW = []            # (struct, property, keywords of layout.prop) of the button on show


class HSCLICK_PT_panel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "HSClick"
    bl_label = "Click"

    def draw(self, context):
        if ROW:
            st, prop, kw = ROW[0]
            self.layout.row(align=True).prop(st(), prop, **kw)


def _scene():
    sc = bpy.context.scene
    ob = bpy.data.objects.new("Crate", bpy.data.meshes.new("Crate"))
    ob.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    ob.modifiers.new("Bevel", "BEVEL")
    ob["mass"] = 2.0
    mat = bpy.data.materials.new("Paint")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("World")
    sc.world.use_nodes = True
    sc.collection.objects.link(ob)
    for name, data in (("Lamp", bpy.data.lights.new("Lamp", "SPOT")), ("Cam", bpy.data.cameras.new("Cam")),
                       ("Curve", bpy.data.curves.new("Curve", "CURVE"))):
        sc.collection.objects.link(bpy.data.objects.new(name, data))


def _rows():
    sc, D = bpy.context.scene, bpy.data
    ob = D.objects["Crate"]
    bsdf = lambda k: lambda: next(n for n in D.materials["Paint"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs[k]
    sky = lambda: next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND").inputs["Color"]
    lamp, cam = lambda: D.objects["Lamp"].data, lambda: D.objects["Cam"].data
    red = {"index": 0}
    return [("light power", lamp, "energy", {}), ("light shadow", lamp, "use_shadow", {}),
            ("focal length", cam, "lens", {}), ("depth of field", lambda: cam().dof, "use_dof", {}),
            ("curve resolution", lambda: D.objects["Curve"].data, "resolution_u", {}),
            ("mesh mirror", lambda: ob.data, "use_mirror_x", {}),
            ("base colour", bsdf("Base Color"), "default_value", red), ("roughness", bsdf("Roughness"), "default_value", {}),
            ("viewport colour", lambda: D.materials["Paint"], "diffuse_color", red),
            ("modifier tick", lambda: ob.modifiers["Bevel"], "show_viewport", {}),
            ("modifier width", lambda: ob.modifiers["Bevel"], "width", {}),
            ("object name shown", lambda: ob, "show_name", {}), ("custom property", lambda: ob, '["mass"]', {}),
            ("world colour", lambda: sc.world, "color", red), ("world node colour", sky, "default_value", red),
            ("render engine", lambda: sc.render, "engine", {"expand": True}),
            ("resolution", lambda: sc.render, "resolution_x", {}), ("frame rate", lambda: sc.render, "fps", {}),
            ("film transparent", lambda: sc.render, "film_transparent", {}),
            ("exposure", lambda: sc.view_settings, "exposure", {}),
            ("unit scale", lambda: sc.unit_settings, "scale_length", {}),
            ("depth pass", lambda: bpy.context.view_layer, "use_pass_z", {}),
            ("cycles samples", lambda: sc.cycles, "samples", {}),
            ("cycles denoise", lambda: sc.cycles, "use_denoising", {})]


def _hists():
    reg = C.mod("runtime").reg()
    return {u: h for u in reg.everything for h in [reg.history_for(u)] if h is not None}


def _read(row):
    _n, st, prop, kw = row
    v = st()[prop[2:-2]] if prop.startswith("[") else getattr(st(), prop)
    v = v[kw["index"]] if "index" in kw else v
    return round(v, 4) if isinstance(v, float) else v


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, segments=24, rings=12)
    _scene()
    C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    with d.override():
        bpy.ops.hindsight.record_file(on=True)
    yield 1.5
    seen = set()

    def note(_scene, dg):
        seen.update(type(u.id.original).__name__ for u in dg.updates)
        seen.add("called")
    bpy.app.handlers.depsgraph_update_post.append(note)
    bpy.utils.register_class(HSCLICK_PT_panel)
    out = ["setting\tsteps\tlabels\tbefore\tafter\tback\tupdates"]
    try:
        yield from C.show_sidebar_tab(d, "HSClick")
        yield 0.5
        for row in _rows():
            name, st, prop, kw = row
            try:
                was = _read(row)
            except (AttributeError, KeyError, StopIteration) as e:
                d.check(f"{name}: is in this Blender", False, repr(e))
                continue
            ROW[:] = [(st, prop, kw)]
            win, area, reg, ui, space = d.view3d()
            ui.tag_redraw()
            yield 0.6
            before = {u: list(h.entries) for u, h in _hists().items()}
            seen.clear()
            x, y = ui.x + ui.width // 2, ui.y + ui.height - 40        # the first row under the panel header
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.15
            d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
            yield 0.05
            if not isinstance(was, (bool, str)):
                for k in range(8):
                    d.ev("MOUSEMOVE", x=x + 6 * (k + 1), y=y)
                    yield 0.03
                x += 48
            d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
            yield 2.0
            now, told = _read(row), sorted(seen)
            made = [(h, e.load().label) for u, h in _hists().items() for e in h.entries
                    if not any(e is b for b in before.get(u, ()))]
            labels = [n for _h, n in made]
            with d.override():
                for h, _n in made:
                    C.mod("runtime")._goto_history(h, h.cursor - 1, True)
            back = _read(row)
            out.append("\t".join(map(str, (name, len(made), labels, was, now, back, told))))
            print("SETTING", out[-1], flush=True)
            d.check(f"{name}: the mouse changed it", now != was, (was, now))
            d.check(f"{name}: one step that says what changed", len(made) == 1
                    and not re.search(r"^(Change$|Values\b)|\b[0-9a-f]{16}\b", labels[0], re.I), labels)
            d.check(f"{name}: going back undoes it", back == was, (was, now, back))
            yield 0.8
        d.shot("settings_click")
    finally:
        bpy.utils.unregister_class(HSCLICK_PT_panel)
        bpy.app.handlers.depsgraph_update_post.remove(note)
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".tmp", "ui",
                            f"settings_click-{bpy.app.version_string.split()[0]}.tsv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
