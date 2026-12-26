"""hw_phys.py n|l own|glob: rigid bodies and force fields added, changed, removed: steps per action, and each place's values on the way down and up."""
import os, sys, traceback
B = sys.argv[1] == "l"; GLOB = sys.argv[2] == "glob"
sys.path[:0] = [os.environ["HS_BASE" if B else "HS_W"], os.environ["HS_BASE_ENG" if B else "HS_ENG"]]
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime, idmap
O, D = bpy.ops, bpy.data
S = lambda: bpy.context.scene
def tick(n=3):
    for _ in range(n): bpy.context.view_layer.update(); L.tick_like("x"); runtime._tick_once(); datarec.tick()
def act(name):
    o = D.objects[name]
    for x in bpy.context.view_layer.objects: x.select_set(False)
    bpy.context.view_layer.objects.active = o; o.select_set(True); return o
def snap():
    s, out = S(), {}
    w = s.rigidbody_world; c = w.collection if w else None
    out["fps"] = s.render.fps
    out["world"] = w and (w.substeps_per_frame, c and c.name, c and sorted(x.name for x in c.objects))
    for n in ("P", "Q"):
        o = D.objects.get(n)
        if o is None: out[n] = None; continue
        f, r, k = o.field, o.rigid_body, o.rigid_body_constraint
        out[n] = {"field": f and (f.type, f.type != "NONE" and (f.strength, f.shape)), "rb": r and (r.type, r.mass), "rbc": k and k.type}
    return out
diff = lambda a, b: {k: (a[k], b[k]) for k in a if a[k] != b[k]}
def rb(n): act(n); O.rigidbody.object_add()
def rbx(n): act(n); O.rigidbody.object_remove()
def fps(v): S().render.fps = v
def sub(v): S().rigidbody_world.substeps_per_frame = v
def fld(n): act(n); O.object.forcefield_toggle()
def fset(a, v): setattr(D.objects["P"].field, a, v)
wadd, wrem = (lambda: O.rigidbody.world_add()), (lambda: O.rigidbody.world_remove())
def mass(v): D.objects["P"].rigid_body.mass = v
SC = {"first body": [("body", rb, "P"), ("fps", fps, 30), ("mass", mass, 5.0)],
      "world, then body": [("world", wadd), ("body", rb, "P"), ("substeps", sub, 20)],
      "world with body set, fps": [("body", rb, "P"), ("substeps", sub, 20), ("body2", rb, "Q"), ("fps", fps, 30)],
      "world removed and made again": [("body", rb, "P"), ("substeps", sub, 20), ("world off", wrem), ("world on", wadd), ("body2", rb, "Q")],
      "body removed": [("body", rb, "P"), ("mass", mass, 5.0), ("body off", rbx, "P")],
      "constraint": [("rbc", lambda: (act("Q"), O.rigidbody.constraint_add())), ("rbc type", lambda: setattr(D.objects["Q"].rigid_body_constraint, "type", "HINGE")), ("rbc off", lambda: (act("Q"), O.rigidbody.constraint_remove()))],
      "field by the button": [("on", fld, "P"), ("strength", fset, "strength", 5.0), ("off", fld, "P"), ("on again", fld, "P")],
      "field by its type": [("wind", fset, "type", "WIND"), ("strength", fset, "strength", 5.0), ("none", fset, "type", "NONE"), ("vortex", fset, "type", "VORTEX")]}
lens = lambda: {u: len(h.entries) for u, h in runtime.reg().histories.items()}
groups = lambda: len(runtime._groups(runtime._visible_uids()))
for name, steps in SC.items():
    try:
        L.fresh_scene()
        for n, x in (("P", 0), ("Q", 4)): O.mesh.primitive_cube_add(location=(x, 0, 5)); bpy.context.object.name = n
        L.track_all(); S().hindsight.use_global = GLOB; tick()
        at0 = sum(lens().values()); g0 = groups(); made, seen = [], {groups(): snap()}
        for what, f, *a in steps:
            n = sum(lens().values()); f(*a); tick(); made.append((what, sum(lens().values()) - n)); seen[groups()] = snap()
        end, n = snap(), sum(lens().values()); print("RESULT", name, "steps", made, flush=True)
        if GLOB:
            top = groups()
            for p in [*range(top - 1, g0 - 1, -1), *range(g0 + 1, top + 1)]:
                runtime.global_goto(bpy.context, p, True); tick(1)
                if p in seen and (d := diff(seen[p], snap())): print("RESULT WRONG", name, "place", p, "of", top, d, flush=True)
        else:
            for u in list(lens()):
                h = runtime.reg().histories[u]; top = len(h.entries)
                for p in [*range(top - 1, -1, -1), *range(1, top + 1)]: runtime._goto_history(h, p, True); tick(1)
                if d := diff(end, snap()): print("RESULT WRONG after the slider of", getattr(idmap.find(u), "name", u), name, d, flush=True); end = snap()
        for f in range(1, 6): S().frame_set(f)
        S().frame_set(1); tick(1)
        if sum(lens().values()) != n: print("RESULT SLIDER OR FRAMES MADE", name, sum(lens().values()) - n, flush=True)
    except Exception: print("RESULT ERROR", name, traceback.format_exc()[-300:].replace("\n", " | "), flush=True)
print("RESULT done", flush=True); sys.stdout.flush(); os._exit(0)
