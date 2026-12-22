"""An impatient person in the Properties editor: every tab, every kind of object, real mouse and key events,
also two things at the same time. Action n is made from (seed, n) alone, so a fault is replayed with
--arg seed=S --arg only=4,17 (add "off=1" to run the same without recording).
After every action: no traceback, recording still on, one gesture = at most one step, a changed value has a
step, going back and forward gives the old and the new values and the same shape. rows.tsv has one line per
action, written at once so that a crash keeps it. The judge is tools/ci/spam_table.py."""
import os
import random
import re
import tempfile
import time

import bpy

import common as C

TABS = ("TOOL RENDER OUTPUT VIEW_LAYER SCENE WORLD COLLECTION OBJECT MODIFIER PARTICLES PHYSICS CONSTRAINT DATA "
        "MATERIAL TEXTURE").split()
KINDS = "Mesh Curve Lamp Cam Rig Text Empty".split()
ONE = {"click", "drag", "ctrl_drag", "reset", "paste"}          # one gesture: at most one step
NOTHING = {"hover", "menu", "rmb", "tabs", "panel"}              # nobody changed anything on purpose
STOP = 24                          # as many steps as a full check goes back
OPS = "modifier material group shape uv constraint remove".split()
TWO = "key_held two_keys undo_in_drag scrub_typing click_playing slider_out tab_in_drag undo_in_slider tab_in_slider remove_in_drag".split()
ACTIONS = sorted(ONE | {"hover", "menu", "rmb", "panel"}) * 3 + ["double", "type"] * 4 + ["undo", "save", "slider"] * 2 + OPS + TWO * 2
DIGITS = {".": "PERIOD", "0": "ZERO", "1": "ONE", "2": "TWO", "3": "THREE", "5": "FIVE"}
# state of the interface, not of the work
SKIP = re.compile(r"^(rna_type|name_full|matrix_.*|session_uid|users|tag|hindsight.*|is_.*|select.*|show_expanded.*|active.*|"
                  r"use_pin_id|frame_current.*|frame_float|frame_subframe|cursor|original|library.*|asset_data|override_library|preview|"
                  r"animation_data|bl_.*|tool_settings|statistics|execution_time|location_ui|rigidbody_world|depsgraph|view_center|dimensions|color_tag_ui)$")
COLLS = {"modifiers", "constraints", "vertex_groups", "key_blocks", "uv_layers", "material_slots", "particle_systems",
         "nodes", "inputs", "outputs", "materials", "color_attributes", "texture_slots", "splines", "passes"}


def walk(st, path, out, depth=0):
    for p in st.bl_rna.properties:
        n = p.identifier
        if SKIP.match(n) or (p.is_readonly and p.type not in {"POINTER", "COLLECTION"}):
            continue
        try:
            v = getattr(st, n)
        except Exception:                          # a property Blender itself can't read in this state
            continue
        key = f"{path}.{n}"
        if p.type == "POINTER":
            if isinstance(v, bpy.types.ID) and not v.is_embedded_data:
                out[key] = v.name
            elif v is not None and depth < 3:
                walk(v, key, out, depth + 1)
        elif p.type == "COLLECTION":
            if n in COLLS and depth < 3:
                out[key + "#"] = len(v)
                for i, item in enumerate(v):
                    if item is not None:
                        walk(item, f"{key}[{i}]", out, depth + 1)
        elif p.type == "FLOAT":
            out[key] = tuple(round(x, 4) for row in v for x in (row if hasattr(row, "__len__") else (row,))) \
                if getattr(p, "is_array", False) else float("%.5g" % v)
        else:
            out[key] = tuple(v) if getattr(p, "is_array", False) else sorted(v) if isinstance(v, set) else v


def picture():
    """Every setting of the file as {path: value}, node trees and shapes included (after hands/verify.py)."""
    out, D = {}, bpy.data
    for name, ids in (("scene", D.scenes), ("world", D.worlds), ("object", D.objects), ("mesh", D.meshes), ("curve", D.curves),
                      ("light", D.lights), ("camera", D.cameras), ("rig", D.armatures), ("material", D.materials),
                      ("keys", D.shape_keys), ("collection", D.collections), ("nodes", D.node_groups)):
        for x in ids:
            if x.users:
                walk(x, f"{name}:{x.name}", out)
                for link in getattr(x if name == "nodes" else getattr(x, "node_tree", None), "links", ()) or ():
                    out[f"{name}:{x.name}.link {link.to_node.name}.{link.to_socket.identifier}"] = \
                        f"{link.from_node.name}.{link.from_socket.identifier}"
    for vl in bpy.context.scene.view_layers:
        walk(vl, f"view_layer:{vl.name}", out)
    for ob in D.objects:
        if ob.type == "MESH":
            out[f"object:{ob.name} shape"] = C.mesh_hash(ob)
    return out


def goto(d, pos):
    bpy.context.scene.hindsight.use_global = True
    with d.override():
        bpy.ops.hindsight.goto(position=pos)


def every_step(d):
    """All the last steps down and up again: each must show the same settings both times."""
    i = C.info(d)
    if not i or not i["pos"]:
        return []
    top, low = i["pos"], max(0, i["pos"] - STOP)
    seen, bad = {top: picture()}, []
    for k in range(top - 1, low - 1, -1):
        goto(d, k)
        seen[k] = picture()
    for k in range(low, top + 1):
        goto(d, k)
        wrong = differ(seen[k], picture())
        if wrong:
            bad.append(f"step {top - k} from the end differs coming up: " + " ".join(wrong[:3]))
    return bad[:3]


def labels(d, n):
    with d.override():
        return [l for _p, l, _c in C.mod("runtime").step_list(bpy.context, 60)[:n]] if n else []


def differ(a, b):
    return [k for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]


def scene():
    sc, D = bpy.context.scene, bpy.data
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8)
    mesh = bpy.context.object
    mesh.name = "Mesh"
    mat = D.materials.new("Paint")
    mat.use_nodes = True
    mesh.data.materials.append(mat)
    mesh.modifiers.new("Bevel", "BEVEL")
    arm = D.armatures.new("Rig")
    for name, data in (("Curve", D.curves.new("Curve", "CURVE")), ("Lamp", D.lights.new("Lamp", "SPOT")),
                       ("Cam", D.cameras.new("Cam")), ("Rig", arm), ("Text", D.curves.new("Text", "FONT")), ("Empty", None)):
        sc.collection.objects.link(D.objects.new(name, data))
    if sc.world is None:
        sc.world = D.worlds.new("World")


def entries():
    reg = C.mod("runtime").reg()
    return [(u, e) for u in reg.everything for h in [reg.history_for(u)] if h is not None for e in h.entries]


def operator(name, ob, R):
    """The add and remove buttons of the lists, as the button calls them (with Blender's own undo step)."""
    o, run = bpy.ops.object, ("EXEC_DEFAULT", True)
    if name == "modifier":
        o.modifier_add(*run, type=R.choice(["SUBSURF", "ARRAY", "MIRROR", "SOLIDIFY"]))
    elif name == "constraint":
        o.constraint_add(*run, type=R.choice(["COPY_LOCATION", "LIMIT_ROTATION"]))
    elif name == "material":
        o.material_slot_add(*run)
    elif name == "group":
        o.vertex_group_add(*run)
    elif name == "shape":
        o.shape_key_add(*run)
    elif name == "uv":
        bpy.ops.mesh.uv_texture_add(*run)
    elif R.random() < 0.5 and ob.modifiers:
        o.modifier_remove(*run, modifier=ob.modifiers[-1].name)
    elif ob.material_slots:
        o.material_slot_remove(*run)


def act(d, name, ob, R, area, reg):
    """One gesture. Only real events, apart from the operators above, saving and starting playback."""
    X = lambda: (reg.x + R.randint(12, max(13, reg.width - 24)), reg.y + R.randint(8, max(9, reg.height - 8)))
    (x, y), (x2, y2) = X(), X()

    def click(px, py, button="LEFTMOUSE", **kw):
        d.ev("MOUSEMOVE", x=px, y=py)
        yield 0.1
        d.ev(button, "PRESS", x=px, y=py, **kw)
        yield 0.05
        d.ev(button, "RELEASE", x=px, y=py, **kw)
        yield 0.1

    def held(during=lambda: None, end=None, **kw):
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y, **kw)
        yield 0.05
        for k in range(1, 9):
            d.ev("MOUSEMOVE", x=x + 6 * k, y=y, **kw)
            if k == 5:
                during()
            yield 0.03
        ex, ey = end or (x + 48, y)
        d.ev("LEFTMOUSE", "RELEASE", x=ex, y=ey, **kw)
        yield 0.1

    def typed():
        yield from click(x, y)
        yield from click(x, y)
        for c in R.choice(["12", "3", "0.5"]):
            d.ev(DIGITS[c], "PRESS", unicode=c)
            yield 0.03

    if name == "hover":
        for _ in range(12):
            d.ev("MOUSEMOVE", x=X()[0], y=X()[1])
            yield 0.04
    elif name == "click":
        yield from click(x, y)
    elif name == "double":
        yield from click(x, y)
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
        d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
        yield 0.1
    elif name == "drag":
        yield from held()
    elif name == "ctrl_drag":
        yield from held(ctrl=True)
    elif name == "type":
        yield from typed()
        d.key("RET")
    elif name == "reset":
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.15
        d.key("BACK_SPACE")
    elif name == "paste":
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.15
        d.key("C", ctrl=True)
        d.ev("MOUSEMOVE", x=x2, y=y2)
        yield 0.15
        d.key("V", ctrl=True)
    elif name == "rmb":
        yield from click(x, y, "RIGHTMOUSE")
        yield 0.2
        d.key("ESC")
    elif name == "menu":                                         # opened, looked at, left
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        d.key("W" if R.random() < 0.3 else "F3")
        yield 0.2
        d.key("ESC")
    elif name == "panel":
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        d.key("A")
    elif name == "undo":
        back = R.randint(1, 5)
        for _ in range(back):
            d.key("Z", ctrl=True)
            if R.random() < 0.5:
                yield 0.05
        yield 0.3
        for _ in range(R.randint(0, back)):
            d.key("Z", ctrl=True, shift=True)
    elif name == "save":
        with d.override():
            bpy.ops.wm.save_mainfile(filepath=os.path.join(tempfile.gettempdir(), "spam.blend"), check_existing=False)
    elif name in ("slider", "slider_out", "scrub_typing", "undo_in_slider", "tab_in_slider"):
        if name == "scrub_typing":
            yield from typed()                                   # and no Enter: the number is still open
        i, lay = C.info(d), C.slider_layout(d)
        if i and i["len"] and lay:
            _w, _a, view, _u, _s = d.view3d()
            sc = C.mod("scrubber")
            by = view.y + int((lay["bar"][1] + lay["bar"][3]) / 2)
            x0 = view.x + int(sc.x_from_pos(i["pos"], lay, i["len"]))
            x1 = view.x + int(sc.x_from_pos(R.randint(0, i["len"]), lay, i["len"]))
            d.ev("MOUSEMOVE", x=x0, y=by)
            yield 0.1
            d.ev("LEFTMOUSE", "PRESS", x=x0, y=by)
            for k in range(1, 9):
                d.ev("MOUSEMOVE", x=x0 + (x1 - x0) * k // 8, y=by)
                if k == 5 and name == "undo_in_slider":
                    d.key("Z", ctrl=True)
                if k == 5 and name == "tab_in_slider":
                    d.key("TAB")
                yield 0.03
            out = name == "slider_out"
            if out:
                d.ev("MOUSEMOVE", x=-60, y=by)
                yield 0.05
            d.ev("LEFTMOUSE", "RELEASE", x=-60 if out else x1, y=by)
    elif name == "key_held":
        yield from held(lambda: d.key(R.choice(["TAB", "X", "G", "BACK_SPACE", "SPACE", "ESC"])))
    elif name == "two_keys":
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        a, b = R.sample(["BACK_SPACE", "A", "Z", "V", "C", "RET"], 2)
        d.ev(a, "PRESS", ctrl=a in "ZVC")
        d.ev(b, "PRESS", ctrl=b in "ZVC")
        d.ev(a, "RELEASE")
        d.ev(b, "RELEASE")
    elif name == "undo_in_drag":
        yield from held(lambda: d.key("Z", ctrl=True))
    elif name == "remove_in_drag":                               # X over a modifier's panel is Blender's own key
        def remove():
            d.key("X", ctrl=True)
            if ob.modifiers:
                with d.override(active_object=ob, object=ob):
                    bpy.ops.object.modifier_remove("EXEC_DEFAULT", True, modifier=ob.modifiers[0].name)
        yield from held(remove)
    elif name == "tab_in_drag":
        yield from held(lambda: d.ev("WHEELDOWNMOUSE", "PRESS", ctrl=True))
    elif name == "click_playing":
        with d.override():
            bpy.ops.screen.animation_play()
        yield 0.4
        yield from click(x, y)
        yield 0.3
        with d.override():
            bpy.ops.screen.animation_cancel(restore_frame=True)
    else:
        with d.override(active_object=ob, object=ob):
            try:
                operator(name, ob, R)
            except (RuntimeError, TypeError) as e:                            # not for this kind of object
                d.log("    ", str(e).strip()[:100])
    yield 0.1


def tidy(d):
    """Everything let go, menus and extra windows closed, as when the person looks up."""
    view = d.view3d()[2]
    d.key("ESC")
    yield 0.05
    d.ev("MOUSEMOVE", x=view.x + view.width // 2, y=view.y + view.height // 2)
    d.key("ESC")
    yield 0.1
    wm = bpy.context.window_manager
    for w in list(wm.windows)[1:]:
        with bpy.context.temp_override(window=w):
            bpy.ops.wm.window_close()
    if bpy.context.screen and bpy.context.screen.is_animation_playing:
        with d.override():
            bpy.ops.screen.animation_cancel()


def one(d, seed, n, off):
    R = random.Random(f"{seed}:{n}")
    combos = [(k, t) for k in KINDS for t in TABS]
    random.Random(seed).shuffle(combos)
    kind, tab = combos[(n // 2) % len(combos)]
    name = R.choice(ACTIONS)
    ob = bpy.data.objects.get(kind)
    if ob is None:
        return ("gone", kind, tab, name, "", 0, "", f"{kind} is no longer in the file")
    if bpy.context.view_layer.objects.active is not ob:
        with d.override():
            bpy.ops.object.select_all(action="DESELECT")
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
    area = next((a for a in d.window.screen.areas if a.type == "PROPERTIES"), None)
    if area is None:
        return ("gone", kind, tab, name, "", 0, "", "the Properties editor is gone")
    try:
        area.spaces.active.context = tab
    except TypeError:
        return ("no tab", kind, tab, name, "", 0, "", "")
    area.tag_redraw()
    yield 0.3
    reg = next(r for r in area.regions if r.type == "WINDOW")
    d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
    for k in range(20 + R.randint(0, 12)):
        d.ev("WHEELUPMOUSE" if k < 20 else "WHEELDOWNMOUSE", "PRESS")
    yield 0.6
    bpy.context.scene.hindsight.use_global = True
    before, had, mark = picture(), {id(e): e for _u, e in entries()}, d.console_mark()
    yield from act(d, name, ob, R, area, reg)
    yield from tidy(d)
    yield 1.2
    bad = []
    if "Traceback (most recent call last)" in d.console_since(mark):
        text = d.console_since(mark)
        bad.append("traceback " + text[text.index("Traceback"):].strip().splitlines()[-1][:160])
    ob = bpy.data.objects.get(kind)                              # undo makes Blender build its objects again
    if ob is None and not off:                                   # a jump to before it was made: the end has it
        was = C.info(d)
        goto(d, was["len"] if was else 0)
        yield 0.2
        ob = bpy.data.objects.get(kind)
        bad += [] if ob else [f"slider {was} then {C.info(d)}, objects {[o.name for o in bpy.data.objects]}"]
    if ob is None:
        return ("gone", kind, tab, name, "", 0, "", "; ".join(bad + [f"{kind} doesn't come back at the last step"]))
    if bpy.context.mode != "OBJECT":
        with d.override():
            bpy.ops.object.mode_set(mode="OBJECT")
    after = picture()
    changed = differ(before, after)
    if off:
        return ("ok", kind, tab, name, " ".join(changed[:4]), 0, "", "")
    made = labels(d, sum(id(e) not in had for _u, e in entries()))
    if C.mod("guard").failed():
        bad.append(f"a feature switched itself off: {C.mod('guard').failed()}")
    if not C.mod("datarec").file_tracked():
        bad.append("recording is off")
    if name in NOTHING and made and not changed:
        bad.append("a step without a change")
    if name in ONE:
        if changed and not made:
            bad.append("a change without a step")
        if len(made) > 1:
            bad.append(f"{len(made)} steps for one gesture")
        if made and not changed:
            bad.append("a step without a visible change")
    if any(re.search(r"^(Change$|Values\b)|\b[0-9a-f]{16}\b", m, re.I) for m in made):
        bad.append("a name that says nothing")
    i, mark = C.info(d), d.console_mark()
    if i and i["pos"] and len(made) == 1 and name in ONE and i["pos"] == i["len"]:
        goto(d, i["pos"] - 1)
        yield 0.2
        wrong = differ(before, picture())
        if wrong:
            bad.append("back is wrong: " + " ".join(wrong[:3]))
        goto(d, i["pos"])
        yield 0.2
        wrong = differ(after, picture())
        if wrong:
            bad.append("forward is wrong: " + " ".join(wrong[:3]))
    if n % 10 == 9:                                              # the end of a burst
        bad += every_step(d)
    if "Traceback (most recent call last)" in d.console_since(mark):
        bad.append("traceback in a jump " + d.console_since(mark).strip().splitlines()[-1][:160])
    return ("BAD" if bad else "ok", kind, tab, name, " ".join(changed[:4]), len(made), " | ".join(made[:4]), "; ".join(bad))


ROW = []


class HSSPAM_PT_panel(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_category, bl_label = "VIEW_3D", "UI", "HSSpam", "Spam"

    def draw(self, context):
        for st, prop, index in ROW:                              # one row each, so the mouse finds them
            self.layout.prop(st, prop, **({} if index is None else {"index": index}))


def quick(d):
    """Seen by hand on 22 Dec: three quick drags, a tick on a modifier, a modifier added. The buttons are
    Blender's own, in the sidebar. Yields rows for rows.tsv."""
    ob = bpy.data.objects["Mesh"]
    bpy.context.view_layer.objects.active = ob
    wave = ob.modifiers.new("Wave", "WAVE")
    bpy.utils.register_class(HSSPAM_PT_panel)
    yield from C.show_sidebar_tab(d, "HSSpam")
    rows = []
    for name, buttons, before, want in (
            ("three quick drags", [(ob, p, 0) for p in ("location", "rotation_euler", "scale")], None, ["Location", "Rotation", "Scale"]),
            ("cyclic off", [(wave, "use_cyclic", None)], "modifier_set_active", ["Cyclic"]),
            ("modifier added", [], "modifier_add", ["Subdivision"])):
        ROW[:] = buttons
        ui = d.view3d()[3]
        ui.tag_redraw()
        yield 1.5
        had, was = {id(e) for _u, e in entries()}, picture()
        if before:                                               # what a click in the modifier's panel does first
            with d.override(active_object=ob, object=ob):
                getattr(bpy.ops.object, before)("EXEC_DEFAULT", True, **({"modifier": "Wave"} if buttons else {"type": "SUBSURF"}))
        for k, (_st, prop, index) in enumerate(buttons):
            x, y = ui.x + ui.width // 2, ui.y + ui.height - 40 - 22 * k
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.05
            d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
            for j in range(6 if index is not None else 0):
                d.ev("MOUSEMOVE", x=x + 6 * j + 6, y=y)
                yield 0.02
            d.ev("LEFTMOUSE", "RELEASE", x=x + (36 if index is not None else 0), y=y)
            yield 0.05
        yield 2.0
        made, changed = labels(d, sum(id(e) not in had for _u, e in entries())), differ(was, picture())
        missing = [w for w in want if not any(w in m for m in made)]
        rows.append(("BAD" if missing else "ok", "Mesh", "QUICK", name, " ".join(changed[:9]), len(made), " | ".join(made),
                     "no step names " + ", ".join(missing) if missing else ""))
    ROW.clear()
    bpy.utils.unregister_class(HSSPAM_PT_panel)
    return rows


def run(d):
    seed, off = d.args.get("seed", "1"), d.args.get("off") == "1"
    only = [int(x) for x in d.args.get("only", "").split(",") if x]
    end = time.time() + float(d.args.get("minutes", "9")) * 60
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    with d.override():
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete()
        scene()
    C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    bpy.context.scene.hindsight.use_global = True
    with d.override():
        bpy.ops.hindsight.record_file(on=not off)
    yield 1.5
    done = changes = 0
    with open(os.path.join(d.out, "rows.tsv"), "w", encoding="utf-8") as f:
        f.write("n\tverdict\tobject\ttab\taction\tchanged\tsteps\tlabels\twhat\n")
        for row in ((yield from quick(d)) if not off and not only else ()):
            f.write("q\t" + "\t".join(map(str, row)) + "\n")
            d.check(row[3], row[0] == "ok", row[7])
        for n in only or range(100000):
            if time.time() > end:
                break
            f.write(f"{n}\t")                                    # a line that ends here is where Blender died
            f.flush()
            row = yield from one(d, seed, n, off)
            f.write("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in row) + "\n")
            f.flush()
            done += row[0] != "no tab"
            changes += bool(row[4])
            if row[0] not in ("ok", "no tab"):
                d.check(f"{n}: {row[3]} on {row[1]}, {row[2]}", False, row[7])
            if row[0] == "gone":                                 # the rest needs all objects again
                with d.override():
                    bpy.ops.object.select_all(action="SELECT")
                    bpy.ops.object.delete()
                    scene()
                yield 1.5
    d.shot("spam")
    d.check("the mouse really changed things", off or only or changes > done // 20, (changes, done))
