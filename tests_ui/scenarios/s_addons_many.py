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
        return {"scene": O.scene_state(sc), "ob": got}

    def same(a, b, where=None):
        df = [str(x)[:200] for x in O.diff(a, b)]
        if df and where:
            R.setdefault("diffs", {})[where] = df[:3]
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
            if ob not in obs:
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
        for k in ("G", "X", "ONE", "RET"):      # moved by 1 along X with the keyboard
            d.key(k)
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
        cands += [(ctx, n, "key", {}) for ctx in (OBJ, EDIT, NODE, UV) for n in found]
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
                if same(before, after):
                    continue
                hits += 1
                done.add(op)
                r = {"addon": short, "op": op, "mode": ctx, "how": how}
                R["ops"].append(r)
                if not alone:
                    r["steps"], r["label"] = n1 - n0, label() if n1 > n0 else None
                put("ctrl+z " + op)
                at("VIEW_3D")
                yield 0.2
                d.key("Z", ctrl=True)
                yield 1.2
                r["undo"] = same(before, state(), op + " undo")
                d.key("Z", ctrl=True, shift=True)
                yield 1.2
                r["redo"] = same(after, state(), op + " redo")
                if not alone and n1 > n0:
                    put("jump " + op)
                    goto(n0)
                    yield 0.6
                    r["back"] = same(before, state(), op + " back")
                    goto(n1)
                    yield 0.6
                    r["forward"] = same(after, state(), op + " forward")
                    first = first or (n0, before)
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
        kept["reopen_steps"] = steps() == n
        if first and steps() == n:
            goto(first[0])
            yield 0.8
            kept["reopen_back"] = same(first[1], state(), "reopen back")
            goto(n)
            yield 0.8
            kept["reopen_forward"] = same(pre, state(), "reopen forward")
    put("reopened", **kept)
    if not alone:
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
