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
OPS = "modifier material group shape uv constraint remove".split()
TWO = "key_held two_keys undo_in_drag scrub_typing click_playing slider_out tab_in_drag".split()
ACTIONS = sorted(ONE | {"hover", "menu", "rmb", "panel"}) * 3 + ["double", "type"] * 4 + ["undo", "save", "slider"] * 2 + OPS + TWO * 2
DIGITS = {".": "PERIOD", "0": "ZERO", "1": "ONE", "2": "TWO", "3": "THREE", "5": "FIVE"}
# state of the interface, not of the work
SKIP = re.compile(r"^(rna_type|name_full|session_uid|users|tag|hindsight.*|is_.*|select.*|show_expanded.*|active.*|"
                  r"use_pin_id|frame_current.*|frame_float|frame_subframe|cursor|original|library.*|asset_data|override_library|preview|"
                  r"animation_data|bl_.*|tool_settings|statistics|execution_time|location_ui|rigidbody_world|depsgraph|view_center|dimensions|color_tag_ui)$")
COLLS = {"modifiers", "constraints", "vertex_groups", "key_blocks", "uv_layers", "material_slots", "particle_systems",
         "nodes", "inputs", "materials", "color_attributes", "texture_slots"}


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


def picture(ob):
    """Everything the Properties editor shows for ob, as {path: value}, and ob's shape."""
    out, sc = {}, bpy.context.scene
    ids = [("scene", sc), ("view_layer", bpy.context.view_layer), ("world", sc.world), ("object", ob), ("data", ob.data),
           ("collection", ob.users_collection[0] if ob.users_collection else None), ("material", ob.active_material)]
    if getattr(ob.data, "shape_keys", None):
        ids.append(("keys", ob.data.shape_keys))
    for name, x in ids:
        if x is not None:
            walk(x, name, out)
    if ob.type == "MESH":
        out["shape"] = C.mesh_hash(ob)
    return out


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
    elif name in ("slider", "slider_out", "scrub_typing"):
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
            except RuntimeError as e:                            # not for this kind of object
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
    before, had, mark = picture(ob), {id(e): e for _u, e in entries()}, d.console_mark()
    yield from act(d, name, ob, R, area, reg)
    yield from tidy(d)
    yield 1.2
    bad = []
    if "Traceback (most recent call last)" in d.console_since(mark):
        text = d.console_since(mark)
        bad.append("traceback " + text[text.index("Traceback"):].strip().splitlines()[-1][:160])
    ob = bpy.data.objects.get(kind)                              # undo makes Blender build its objects again
    if ob is None:
        return ("gone", kind, tab, name, "", 0, "", "; ".join(bad + [f"{kind} was removed"]))
    after = picture(ob)
    changed = differ(before, after)
    if off:
        return ("ok", kind, tab, name, " ".join(changed[:4]), 0, "", "")
    made = [e.load().label for _u, e in entries() if id(e) not in had]
    if C.mod("guard").failed():
        bad.append(f"a feature switched itself off: {C.mod('guard').failed()}")
    if not C.mod("runtime").is_recording(ob):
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
    bpy.context.scene.hindsight.use_global = True
    i = C.info(d)
    if i and i["pos"] and (made or R.random() < 0.3):
        pos, mark = i["pos"], d.console_mark()
        with d.override():
            bpy.ops.hindsight.goto(position=max(0, pos - max(1, len(made))))
        yield 0.2
        ob = bpy.data.objects.get(kind)
        if ob is not None and name in ONE and len(made) == 1:
            wrong = differ(before, picture(ob))
            if wrong:
                bad.append("back is wrong: " + " ".join(wrong[:3]))
        with d.override():
            bpy.ops.hindsight.goto(position=pos)
        yield 0.2
        ob = bpy.data.objects.get(kind)
        wrong = differ(after, picture(ob)) if ob is not None else [kind + " is missing"]
        if wrong:
            bad.append("forward is wrong: " + " ".join(f"{k}={after.get(k)!r}->{picture(ob).get(k)!r}"[:120] if ob else k for k in wrong[:3]))
        if "Traceback (most recent call last)" in d.console_since(mark):
            bad.append("traceback in a jump " + d.console_since(mark).strip().splitlines()[-1][:160])
    return ("BAD" if bad else "ok", kind, tab, name, " ".join(changed[:4]), len(made), " | ".join(made[:4]), "; ".join(bad))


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
    d.shot("spam")
    d.check("the mouse really changed things", off or only or changes > done // 20, (changes, done))
