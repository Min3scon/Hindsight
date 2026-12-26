"""ev12_silent.py : a slider move and a change nobody announces (no update_tag, no operator), then operators: it must be a step
and come back over 0 and the end. order: after = jump, change; before = change, jump."""
import collections, json, os, sys
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
D = bpy.data; CLOCK = [100.0]; datarec._now = lambda: CLOCK[0]
def look():
    bpy.context.view_layer.update()
    for _ in range(5): CLOCK[0] += 0.3; runtime._tick_once(); datarec.tick()
def act(f): f(); bpy.context.view_layer.update(); datarec.finish_operation(f.__name__); look()
def steps(): return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}
def move(): D.objects["O"].location.x += 1
def kept(): m = D.materials.new("Ma"); m.use_fake_user = True; m["n"] = 1
def text(): D.texts.new("Tx").write("hello")
def scene(): D.scenes.new("Sc").collection.objects.link(D.objects["P"])
def unuse(): D.objects["P"].data.materials.clear()
def nothing(): pass
def curve(v=None):
    p = D.curves["Cu"].splines[0].points[1]
    if v is None: return p.co[0]
    p.co = (v, 0, 0, 1)
def layer(v=None):
    lc = bpy.context.view_layer.layer_collection.children["Co"]
    if v is None: return float(lc.hide_viewport)
    lc.hide_viewport = bool(v)
def at(get, attr, i=None):
    def f(v=None):
        x = get()
        if v is None: return getattr(x, attr) if i is None else getattr(x, attr)[i]
        if i is None: setattr(x, attr, v)
        else: getattr(x, attr)[i] = v
    return f
def prop(v=None):
    if v is None: return D.objects["O"].get("note")
    D.objects["O"]["note"] = v
def tbody(v=None):
    if v is None: return D.texts["Keep"].as_string()
    D.texts["Keep"].from_string(v)
O = lambda: D.objects["O"]
CH = {"material colour": (at(lambda: D.materials["Used"], "diffuse_color", 0), .5), "constraint value": (at(lambda: O().constraints[0], "influence"), .5),
      "camera lens": (at(lambda: D.cameras["Ca"], "lens"), 77.0), "light power": (at(lambda: D.lights["Li"], "energy"), 77.0),
      "shape key value": (at(lambda: D.meshes["O"].shape_keys.key_blocks[1], "value"), .5), "modifier number": (at(lambda: O().modifiers[0], "width"), .5),
      "collection hidden": (at(lambda: D.collections["Co"], "hide_viewport"), True), "collection hidden in the layer": (layer, 1.0),
      "world colour": (at(lambda: D.worlds["Wo"], "color", 0), .5), "custom property": (prop, 7), "weight": (at(lambda: D.meshes["O"].vertices[0].groups[0], "weight"), .5),
      "curve point": (curve, 5.0), "text body": (at(lambda: D.curves["Fo"], "body"), "changed"), "text datablock": (tbody, "changed"),
      "kept material": (at(lambda: D.materials["Kept"], "roughness"), .75), "second scene": (at(lambda: D.scenes["Two"].render, "resolution_x"), 777)}
def link(name, data): o = D.objects.new(name, data); bpy.context.scene.collection.objects.link(o); return o
def setup():
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; H.make_mesh(8, name="P"); o = H.make_mesh(8, name="O") or O(); o = O(); o.data.name = "O"
    u = D.materials.new("Used"); o.data.materials.append(u); D.objects["P"].data.materials.append(D.materials.new("PMa"))
    D.materials.new("Kept").use_fake_user = True; D.texts.new("Keep").write("body")
    o.constraints.new("COPY_LOCATION").target = D.objects["P"]; o.constraints[0].mute = True; o.modifiers.new("B", "BEVEL").width = .1; o.shape_key_add(name="Basis"); o.shape_key_add(name="K")
    o.vertex_groups.new(name="G").add([0, 1], 1.0, "REPLACE"); link("Ca", D.cameras.new("Ca")); link("Li", D.lights.new("Li", "POINT"))
    c = D.curves.new("Cu", "CURVE"); c.splines.new("POLY").points.add(2); link("Cu", c); link("Fo", D.curves.new("Fo", "FONT"))
    co = D.collections.new("Co"); bpy.context.scene.collection.children.link(co); co.objects.link(D.objects.new("InCo", None))
    bpy.context.scene.world = D.worlds.new("Wo"); t = D.scenes.new("Two"); t.collection.objects.link(link("Q", None))
    bpy.context.view_layer.objects.active = o; o.select_set(True); bpy.context.view_layer.update(); L.track_all(); datarec.finish_operation("set up"); look()
def jump(tl, where):
    if tl == "global":
        n = len(runtime._groups(runtime._visible_uids())); runtime.global_goto(bpy.context, {"0": 0, "one": n - 1, "end": n}[where])
    else:
        for h in list(runtime.reg().histories.values()):
            n = len(h.entries)
            if n: runtime._goto_history(h, {"0": 0, "one": max(n - 1, 0), "end": n}[where], True)
SUM = collections.Counter()
for tl in ("own", "global"):
    for where in ("one", "0"):
        for order in ("after", "before"):
            for name, (f, v) in CH.items():
                try:
                    setup(); bpy.context.scene.hindsight.use_global = tl == "global"
                    for g in (move, kept, scene, text, unuse, move): act(g)
                    old = f(); was = steps()
                    if order == "after": jump(tl, where); f(v)
                    else: f(v); look(); jump(tl, where)
                    look()
                    for _ in range(3): act(nothing)
                    now = f(); made = len(steps() - was); lost = len(was - steps())
                    jump(tl, "0"); look(); zero = f(); jump(tl, "end"); look(); back = f()
                    r = "kept" if back == v and made and zero != v else "NOT IN THE STEPS" if back == v and made else "MISSED" if now == v else "TAKEN AWAY"
                except Exception as e: r, made, lost, now, back = "ERR " + repr(e)[:150], 0, 0, 0, 0
                SUM[tl, order, r] += 1; SUM[tl, order, "steps lost"] += lost
                if r != "kept": print("RESULT", json.dumps([tl, where, order, name, r, "made", made, "lost", lost, str(now)[:20], str(back)[:20]]), flush=True)
print("SUM", {" ".join(k): v for k, v in sorted(SUM.items())}, flush=True); os._exit(0)
