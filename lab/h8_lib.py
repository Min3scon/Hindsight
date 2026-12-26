import os, sys
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime, idmap, prefs
from hindsight.core import globaltl
D, O = bpy.data, bpy.ops
S = lambda: bpy.context.scene

def tick(label="Change", n=1):
    for _ in range(n):
        bpy.context.view_layer.update(); L.tick_like(label); runtime._tick_once(); datarec.tick()

def entries():
    return {(u, i): e for u, h in runtime.reg().histories.items() for i, e in enumerate(h.entries)}

def count(): return sum(len(h.entries) for h in runtime.reg().histories.values())

def keys_of(e):
    s = e.step
    return sorted({k[2] for k in s.changed if type(k) is tuple and len(k) == 3} or [str(k) for k in s.changed])

def leaves(a, b, at="", out=None):
    """places where two recorded values differ"""
    out = [] if out is None else out
    if type(a) is dict and type(b) is dict:
        for k in sorted(set(a) | set(b), key=str): leaves(a.get(k, "<none>"), b.get(k, "<none>"), f"{at}.{k}", out)
    elif type(a) is list and type(b) is list and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)): leaves(x, y, f"{at}[{i}]", out)
    elif a != b: out.append((at, str(a)[:40], str(b)[:40]))
    return out

def news(since):
    out = []
    for u, h in runtime.reg().histories.items():
        ob = idmap.find(u)
        for e in h.entries[since.get(u, 0):]:
            out.append((getattr(ob, "name", u[:6]), e.step.label if e.step else '(packed)', where(e) if e.step else []))
    return out

def where(e):
    out = []
    for r in e.step.records:
        for p, (x, y) in r.changes.items():
            out += [f"{p}{q}: {u} > {v}" for q, u, v in leaves(x, y)][:6]
    return out[:8] or [e.step.kind]

def lens(): return {u: len(h.entries) for u, h in runtime.reg().histories.items()}

def obj(name, data=None):
    o = D.objects.new(name, data)
    S().collection.objects.link(o)
    return o

def act(o):
    for x in bpy.context.view_layer.objects: x.select_set(False)
    bpy.context.view_layer.objects.active = o; o.select_set(True)

def grid(name, n=6, size=2.0):
    O.mesh.primitive_grid_add(x_subdivisions=n, y_subdivisions=n, size=size)
    o = bpy.context.object; o.name = o.data.name = name
    return o

def rich(phys=True):
    """One of every struct the branch goes into."""
    L.fresh_scene(); s = S()
    if s.world is None: s.world = D.worlds.new("W")
    R = {}
    R["cloth"] = o = grid("Cloth"); o.location.z = 3; o.modifiers.new("M", "CLOTH")
    R["soft"] = o = grid("Soft"); o.location.x = 5; o.modifiers.new("M", "SOFT_BODY")
    R["coll"] = o = grid("Coll", 3, 9); o.modifiers.new("M", "COLLISION")
    R["dom"] = o = grid("Dom", 2); m = o.modifiers.new("M", "FLUID"); m.fluid_type = "DOMAIN"; bpy.context.view_layer.update()
    R["flow"] = o = grid("Flow", 2); m = o.modifiers.new("M", "FLUID"); m.fluid_type = "FLOW"; bpy.context.view_layer.update()
    R["eff"] = o = grid("Eff", 2); m = o.modifiers.new("M", "FLUID"); m.fluid_type = "EFFECTOR"; bpy.context.view_layer.update()
    R["rb"] = o = grid("Rb", 2); act(o)
    if s.rigidbody_world is None: O.rigidbody.world_add()
    O.rigidbody.object_add(); o.location.z = 4
    R["rbc"] = o = obj("Rbc"); act(o); O.rigidbody.constraint_add(); o.rigid_body_constraint.object1 = R["rb"]
    R["field"] = o = obj("Field"); act(o); O.object.forcefield_toggle(); o.field.type = "WIND"
    R["canvas"] = o = grid("Canvas", 4); act(o); m = o.modifiers.new("M", "DYNAMIC_PAINT"); m.ui_type = "CANVAS"; O.dpaint.type_toggle(type="CANVAS")
    R["brush"] = o = grid("Brush", 2); act(o); m = o.modifiers.new("M", "DYNAMIC_PAINT"); m.ui_type = "BRUSH"; O.dpaint.type_toggle(type="BRUSH")
    R["part"] = o = grid("Part", 3); o.modifiers.new("PS", "PARTICLE_SYSTEM"); o.particle_systems[0].settings.count = 50
    R["hair"] = o = grid("Hair", 3); o.modifiers.new("PS", "PARTICLE_SYSTEM"); p = o.particle_systems[0]; p.settings.type = "HAIR"; p.settings.count = 5; p.use_hair_dynamics = True
    R["cam"] = o = obj("CamX", D.cameras.new("CamX")); s.camera = o
    for k in ("POINT", "SUN", "SPOT", "AREA"): R[k] = obj("L" + k, D.lights.new("L" + k, k))
    im = D.images.new("Im", 8, 8)
    R["img"] = o = obj("ImE"); o.empty_display_type = "IMAGE"; o.data = im
    mt = D.materials.new("MtX"); mt.use_nodes = True; nt = mt.node_tree
    for i, t in enumerate(("ShaderNodeTexImage", "ShaderNodeTexNoise", "ShaderNodeTexEnvironment", "ShaderNodeMapping", "ShaderNodeValToRGB")):
        n = nt.nodes.new(t); n.name = t
        if hasattr(n, "image"): n.image = im
    R["mat"] = o = grid("Mat", 2); o.data.materials.append(mt)
    if hasattr(D.materials, "create_gpencil_data"):
        g = D.materials.new("GpM"); D.materials.create_gpencil_data(g); R["mat"].data.materials.append(g)
    s.view_layers[0].use_freestyle = True; s.render.use_freestyle = True
    R["lat"] = obj("Lat", D.lattices.new("Lat"))
    s.frame_start, s.frame_end = 1, 12
    s.frame_set(1); bpy.context.view_layer.update()
    return R

def ready():
    L.track_all(); tick("set up", 3)
