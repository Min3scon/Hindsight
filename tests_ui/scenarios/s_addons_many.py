"""One set of real add-ons beside Hindsight in a real window (Jack, 22 Dec: "loads of random add-ons").

Args: addons = module names (comma), alone = 1 without Hindsight (whose fault is it?), want = operators to test.
The add-ons' own operators are found by module and run as a user runs them (a key), until `want` of them changed
the document. Results go to many.json after every stage, so a crash keeps what came before it.
tests_ui/addons_many.py installs, runs and judges.
"""
import json
import os
import re
import sys
import tempfile
import time

import bpy

import common as C

SKIP = re.compile(r"url|doc|help|open|web|donat|pref|install|update|export|save|path|quit|file|reload|refresh|login|"
                  r"render|download|import|bake|send|server|play|sync|register|keymap|copy_to_clip|screencast", re.I)
OBJ, EDIT, NODE, UV = ("VIEW_3D", "OBJECT"), ("VIEW_3D", "EDIT"), ("NODE_EDITOR", "OBJECT"), ("IMAGE_EDITOR", "EDIT")
# main operators by add-on: (context, operator, "key" or "script", properties); the rest is found by module
MAIN = {
    "io_scene_fbx": [(OBJ, "export_scene.fbx", "script", {"filepath": "{tmp}/a.fbx"}),
                     (OBJ, "import_scene.fbx", "script", {"filepath": "{tmp}/a.fbx"})],
    "io_scene_gltf2": [(OBJ, "export_scene.gltf", "script", {"filepath": "{tmp}/a.glb"}),
                       (OBJ, "import_scene.gltf", "script", {"filepath": "{tmp}/a.glb"})],
    "rigify": [(OBJ, "object.armature_human_metarig_add", "key", {})],
    "node_wrangler": [(NODE, "node.nw_add_reroutes", "key", {}), (NODE, "node.nw_reset_nodes", "key", {})],
    "looptools": [(EDIT, "mesh.looptools_circle", "key", {}), (EDIT, "mesh.looptools_flatten", "key", {})],
    "bool_tool": [(OBJ, "object.boolean_auto_difference", "key", {})],
    "f2": [(EDIT, "mesh.f2", "key", {})],
    "auto_mirror": [(OBJ, "object.automirror", "key", {})],
    "extra_mesh_objects": [(OBJ, "mesh.primitive_round_cube_add", "key", {}), (OBJ, "mesh.primitive_gear", "key", {})],
    "copy_attributes_menu": [(OBJ, "object.copy_obj_loc", "key", {})],
    "animall": [(EDIT, "view3d.insert_keyframe_animall", "key", {})],
    "autodesk_3ds_format": [(OBJ, "export_scene.max3ds", "script", {"filepath": "{tmp}/a.3ds"}),
                            (OBJ, "import_scene.max3ds", "script", {"filepath": "{tmp}/a.3ds"})],
    "io_anim_bvh": [(OBJ, "import_anim.bvh", "script", {"filepath": "{tmp}/in.bvh"})],
    "io_curve_svg": [(OBJ, "import_curve.svg", "script", {"filepath": "{tmp}/in.svg"})],
    "io_mesh_uv_layout": [(EDIT, "uv.export_layout", "script", {"filepath": "{tmp}/a.svg", "mode": "SVG"})],
    "export_autocad_dxf_format_dxf": [(OBJ, "export_scene.dxf", "script", {"filepath": "{tmp}/a.dxf"}),
                                      (OBJ, "export.dxf", "script", {"filepath": "{tmp}/a.dxf"})],
    "import_autocad_dxf_format_dxf": [(OBJ, "import_scene.dxf", "script", {"filepath": "{tmp}/in.dxf"})],
    "magic_uv": [(EDIT, "uv.muv_flip_rotate_uv", "key", {}), (EDIT, "uv.muv_mirror_uv", "key", {})],
    "modifier_tools": [(OBJ, "object.apply_all_modifiers", "key", {}), (OBJ, "object.delete_all_modifiers", "key", {})],
    "smart_mesh_cleaner_pro": [(EDIT, "mesh.smart_cleaner_exec", "key", {}), (OBJ, "mesh.smart_cleaner_exec", "key", {})],
}
# what an add-on needs before its operator has something to do (run once, before the checks)
SETUP = {
    "animall": "for h in (bpy.context.scene, bpy.context.window_manager):\n"
               "    q = getattr(h, 'animall_properties', None)\n"
               "    if q: q.key_point_location = True",
    "modifier_tools": "bpy.data.objects['Cube'].modifiers.new('Bevel', 'BEVEL')",
    "smart_mesh_cleaner_pro": "me = bpy.data.objects['Cube'].data; me.vertices.add(8)",     # eight loose points
    "node_align": "for n in bpy.data.objects['Cube'].active_material.node_tree.nodes: n.select = True",
}
CURVE = ("VIEW_3D", "CURVE")
FILES = {
    "in.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><path d="M10 10 L90 10 L50 90 Z"/></svg>',
    "in.dxf": "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0.0\n20\n0.0\n30\n0.0\n11\n1.0\n21\n1.0\n31\n0.0\n0\nENDSEC\n0\nEOF\n",
    "in.bvh": "HIERARCHY\nROOT Hips\n{\n OFFSET 0 0 0\n CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation "
              "Yrotation\n JOINT Leg\n {\n  OFFSET 0 1 0\n  CHANNELS 3 Zrotation Xrotation Yrotation\n  End Site\n  {\n"
              "   OFFSET 0 1 0\n  }\n }\n}\nMOTION\nFrames: 2\nFrame Time: 0.04\n0 0 0 0 0 0 0 0 0\n1 0 0 10 0 0 0 20 0\n",
}


def _subs(c):
    for s in c.__subclasses__():
        yield s
        yield from _subs(s)


def _find(module):
    ops = {}
    for c in _subs(bpy.types.Operator):
        name = getattr(c, "bl_idname", "")
        if (c.__module__ == module or c.__module__.startswith(module + ".")) and "." in name and not SKIP.search(name):
            ops[name] = "UNDO" not in getattr(c, "bl_options", ())
    return sorted(ops, key=lambda n: (ops[n], n))


def run(d):
    sys.path.insert(0, d.spec["repo"])
    from tests import oracle as O
    out, tmp = os.path.join(d.spec["out"], "many.json"), tempfile.mkdtemp(prefix="hs_many_")
    mods, alone, want = d.args["addons"].split(","), d.args.get("alone") == "1", int(d.args.get("want", "2"))
    R = {"stage": "start", "ops": [], "tried": 0, "blender": bpy.app.version_string}
    hold = {}

    def put(stage, **kw):
        R.update(kw, stage=stage)
        with open(out, "w") as f:
            json.dump(R, f, default=str)
        print("MANY", stage, json.dumps(kw, default=str)[:600], flush=True)

    def state():
        sc, got = bpy.context.scene, {}
        for ob in sc.objects:
            if ob.mode == "EDIT":
                ob.update_from_editmode()
            got[ob.name] = O.object_state(ob, derived=False)
            for s in ob.material_slots:
                t = s.material and s.material.node_tree
                if t:
                    got["mat " + s.material.name] = {
                        "nodes": sorted((n.name, n.type, tuple(round(v, 3) for v in n.location)) for n in t.nodes),
                        "links": sorted((k.from_node.name, k.to_node.name) for k in t.links)}
        return {"scene": O.scene_state(sc), "ob": got, "actions": {a.name: curves(a) for a in bpy.data.actions}}

    def curves(a):
        if hasattr(a, "fcurves"):
            return len(a.fcurves)
        return sum(len(b.fcurves) for y in a.layers for t in y.strips for b in t.channelbags)

    def same(a, b, where=None):
        df = [str(x)[:320] for x in O.diff(a, b)]
        if df and where:
            R.setdefault("diffs", {})[where] = df[:6]
        return not df

    def steps():
        i = None if alone else C.info(d)
        return i["len"] if i else 0

    def goto(n):
        with d.override():
            C.mod("runtime").goto(bpy.context, n)

    def label():
        es = sorted(((e.seq, e) for h in C.mod("runtime").reg().histories.values() for e in h.entries),
                    key=lambda x: x[0])
        e = es[-1][1]
        return str(C.step_detail(e.step if e.step is not None else e.blob)[0])

    def at(kind):
        """The mouse over this editor (the bottom area is made into a node or UV editor when one is needed)."""
        areas = d.window.screen.areas
        if kind != "VIEW_3D":
            a = next(a for a in areas if a.type in ("DOPESHEET_EDITOR", "NODE_EDITOR", "IMAGE_EDITOR"))
            a.ui_type = "ShaderNodeTree" if kind == "NODE_EDITOR" else "UV"
        a = next(a for a in areas if a.type == kind)
        r = next(r for r in a.regions if r.type == "WINDOW")
        d.ev("MOUSEMOVE", x=r.x + r.width // 2, y=r.y + r.height // 2)

    def prep(ctx):
        with d.override():
            vl = bpy.context.view_layer
            if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            obs = [o for o in vl.objects if o.type == "MESH" and o.visible_get() and len(o.data.polygons)]
            ob = bpy.data.objects.get("Cube")
            if ctx[1] == "CURVE":
                ob = bpy.data.objects.get("Bend")
                if ob is None:
                    bpy.ops.curve.primitive_bezier_curve_add()
                    ob = bpy.context.object
                    ob.name = "Bend"
            elif ob not in obs:
                if not obs:
                    bpy.ops.mesh.primitive_cube_add()
                    obs = [bpy.context.object]
                ob = obs[0]
            for o in vl.objects:
                o.select_set(o == ob or (ctx == OBJ and o.name == "Second"))
            vl.objects.active = ob
            if ctx[1] == "EDIT":
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
            elif ctx[1] == "CURVE":
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.curve.select_all(action="SELECT")
        yield 0.4
        at(ctx[0])
        yield 0.6

    def fire(op, how, props):
        props = {k: v.replace("{tmp}", tmp) if isinstance(v, str) else v for k, v in props.items()}
        if how == "script":
            with d.override():
                eval("bpy.ops." + op)(**props)
            yield 1.5
            return
        km = bpy.context.window_manager.keyconfigs.addon.keymaps.new(name="Window")
        kmi = km.keymap_items.new(op, "F13", "PRESS", ctrl=True, alt=True)
        for k, v in props.items():
            setattr(kmi.properties, k, v)
        yield 0.3
        d.key("F13", ctrl=True, alt=True)
        yield 1.2
        km.keymap_items.remove(kmi)

    def end_modal(changed):
        busy = [m.bl_idname for m in getattr(d.window, "modal_operators", ()) if "hindsight" not in m.bl_idname.lower()]
        if not changed or busy:
            for k in ("RET", "LEFTMOUSE", "ESC") if busy else ("RET", "ESC"):
                d.key(k)
                yield 0.6

    def control():
        """A plain edit of the user's: is it still one step?"""
        yield from prep(OBJ)
        n, ob = steps(), bpy.context.view_layer.objects.active
        x = ob.location.x
        for k in ("G", "X", "1", "RET"):        # moved by 1 along X with the keyboard
            C.type_text(d, k) if k == "1" else d.key(k)     # Blender reads the digit from the typed text
            yield 0.3
        yield 1.0
        moved = abs(bpy.data.objects[ob.name].location.x - x) > 1e-4
        hold["control"] = {"moved": moved, "steps": steps() - n}
        return moved and (alone or steps() == n + 1)

    yield 1.0
    C.dismiss_splash(d)
    yield 0.4
    with d.override():
        cube = bpy.data.objects["Cube"]
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, location=(0.8, 0.4, 0.3))
        bpy.context.object.name = "Second"
        cube.active_material.use_nodes = True
        for n in cube.active_material.node_tree.nodes:
            n.select = n.type == "BSDF_PRINCIPLED"
        for name, text in FILES.items():
            with open(os.path.join(tmp, name), "w") as f:
                f.write(text)
        for m in mods:
            exec(SETUP.get(m.rsplit(".", 1)[-1], ""), {"bpy": bpy})
        if not alone:
            C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
            bpy.ops.hindsight.record_file(on=True)
            bpy.context.scene.hindsight.use_global = True
    yield 1.0
    on = list(bpy.context.preferences.addons.keys())
    put("on", enabled=[m for m in on if m in mods or m == C.PKG], missing=[m for m in mods if m not in on])
    put("control", control_before=(yield from control()), control_detail=hold["control"])

    first, t0 = None, time.time()
    for m in mods:
        short, hits, tried = m.rsplit(".", 1)[-1], 0, 0
        cands = list(MAIN.get(short, []))
        known = {c[1] for c in cands}
        found = [n for n in _find(m) if n not in known]
        cands += [(ctx, n, "key", {}) for ctx in (OBJ, EDIT, NODE, UV, CURVE) for n in found]
        done = set()
        for ctx, op, how, props in cands:
            if hits >= want or tried >= 25 or time.time() - t0 > (150 if len(mods) == 1 else 900):
                break
            if op in done:
                continue
            try:
                yield from prep(ctx)
                area = "VIEW_3D" if ctx[0] == "VIEW_3D" else ctx[0]
                with d.override(area):
                    if not eval("bpy.ops." + op).poll():
                        continue
                tried += 1
                R["tried"] += 1
                before, n0 = state(), steps()
                put("run " + op)
                yield from fire(op, how, props)
                yield from end_modal(not same(before, state()))
                yield 0.8
                after, n1 = state(), steps()
                r = {"addon": short, "op": op, "mode": ctx, "how": how}
                if not alone:
                    r["steps"], r["label"] = n1 - n0, label() if n1 > n0 else None
                file = str(props.get("filepath", "")).replace("{tmp}", tmp)
                if same(before, after):
                    if "export" in op and os.path.isfile(file):     # writing a file is its whole action
                        R["ops"].append({**r, "file": os.path.getsize(file)})
                        done.add(op)
                    continue
                hits += 1
                done.add(op)
                R["ops"].append(r)
                # jumps first, with nothing in between: a Ctrl+Z before them hides whose fault it is
                if not alone and n1 > n0:
                    put("jump back " + op)
                    goto(n0)
                    yield 0.6
                    r["back"] = same(before, state(), op + " back")
                    put("jump forward " + op)
                    goto(n1)
                    yield 0.6
                    r["forward"] = same(after, state(), op + " forward")
                    first = first or (n0, before)
                yield from prep(ctx)
                before = state()
                put("again " + op)
                yield from fire(op, how, props)
                yield from end_modal(not same(before, state()))
                yield 0.8
                after = state()
                if not same(before, after):
                    put("ctrl+z " + op)
                    at("VIEW_3D")
                    yield 0.2
                    d.key("Z", ctrl=True)
                    yield 1.2
                    r["undo"] = same(before, state(), op + " undo")
                    d.key("Z", ctrl=True, shift=True)
                    yield 1.2
                    r["redo"] = same(after, state(), op + " redo")
                hold["again"] = (ctx, op, how, props)
                put("ran " + op)
            except Exception as e:
                R.setdefault("errors", []).append(f"{op}: {type(e).__name__}: {str(e)[:200]}")

    put("control after", control_after=(yield from control()), control_detail=hold["control"])
    path = os.path.join(tmp, "many.blend")
    pre, n = state(), steps()
    put("save")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 1.0
    put("reopen")
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 2.0
    kept = {"reopen_same": same(pre, state(), "reopen")}
    if not alone:
        kept["reopen_steps"], kept["reopen_n"] = steps() == n, [n, steps(), label() if steps() else None]
        if first and steps() == n:
            goto(first[0])
            yield 0.8
            kept["reopen_back"] = same(first[1], state(), "reopen back")
            goto(n)
            yield 0.8
            kept["reopen_forward"] = same(pre, state(), "reopen forward")
    put("reopened", **kept)
    for m in mods:
        put("off " + m)
        with d.override():
            bpy.ops.preferences.addon_disable(module=m)
        yield 0.3
    yield 0.7
    put("addon off", off_control=(yield from control()), control_detail=hold["control"])
    for m in mods:
        with d.override():
            bpy.ops.preferences.addon_enable(module=m)
    if not alone:
        with d.override():
            bpy.ops.preferences.addon_disable(module=C.PKG)
    yield 1.0
    if "again" in hold:
        put("hindsight off")
        ctx, op, how, props = hold["again"]
        yield from prep(ctx)
        before = state()
        yield from fire(op, how, props)
        yield from end_modal(not same(before, state()))
        yield 0.5
        put("hindsight off", addon_works_alone=not same(before, state()))
    put("done")
