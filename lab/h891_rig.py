"""h891_rig.py global|big|b3 : rig attack; tree = first of PYTHONPATH."""
import os, sys, time, math, random
W = os.environ["PYTHONPATH"].split(os.pathsep)[0]; sys.path.insert(0, W)
import bpy, hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import datarec, prefs, runtime
print("RESULT file", hindsight.__file__, bpy.app.version_string)
C, D, ops = bpy.context, bpy.data, bpy.ops
r4 = lambda v: [round(x, 3) + 0.0 for x in v]
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
POS = [0]
def go(n): runtime.goto(C, n); tick(); tick(); POS[0] = n
def length(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def cons(o): return [(c.name, getattr(getattr(c, "target", None), "name", None), getattr(c, "subtarget", ""), round(c.influence, 3)) for c in o.constraints]
def state():
    out = {}; dg = C.evaluated_depsgraph_get()
    for o in C.scene.objects:
        s = {"m": [r4(r) for r in o.matrix_world], "par": (o.parent and o.parent.name, o.parent_type, o.parent_bone), "cons": cons(o),
             "mods": [(m.name, m.type, getattr(getattr(m, "object", None), "name", None)) for m in o.modifiers],
             "act": o.animation_data and o.animation_data.action and o.animation_data.action.name,
             "drv": [(f.data_path, f.array_index, f.driver.expression, [t.id and t.id.name for v in f.driver.variables for t in v.targets]) for f in (o.animation_data.drivers if o.animation_data else ())]}
        if o.type == "ARMATURE":
            a = o.data
            s["data"] = a.name
            s["bones"] = [(b.name, b.parent and b.parent.name, r4(b.head_local), r4(b.tail_local), b.use_connect, b.use_deform, sorted(c.name for c in b.collections), b.color.palette) for b in a.bones]
            s["colls"] = [(c.name, c.is_visible) for c in a.collections_all]
            s["pose"] = [(p.name, r4(p.location), r4(p.rotation_quaternion), r4(p.scale), p.rotation_mode, cons(p), p.get("mine"), p.color.palette, [r4(r) for r in p.matrix]) for p in o.pose.bones]
        if o.type == "CURVES": s["hair"] = ([len(c.points) for c in o.data.curves], [r4(p.position) for p in o.data.points][::9])
        if o.type == "POINTCLOUD": s["cloud"] = (len(o.data.points), [r4(p.co) for p in o.data.points][::99])
        if o.type == "LIGHT_PROBE": s["probe"] = (o.data.type, round(o.data.influence_distance, 3))
        if o.type == "MESH":
            me = o.evaluated_get(dg).data
            s["shape"] = [r4(v.co) for v in me.vertices][::7]; s["groups"] = [g.name for g in o.vertex_groups]
        out[o.name] = s
    return out
def diff(a, b):
    out = []
    for n in sorted(set(a) | set(b)):
        if n not in a or n not in b: out.append(n + (" GONE" if n in a else " EXTRA")); continue
        for k in a[n]:
            if a[n][k] != b[n].get(k):
                x, y = a[n][k], b[n].get(k)
                if isinstance(x, list) and isinstance(y, list) and len(x) == len(y): x, y = next((p, q) for p, q in zip(x, y) if p != q)
                out.append(f"{n}.{k}: {str(x)[:110]} -> {str(y)[:110]}")
    return out
def rig(n=60, extra=True):
    ops.object.armature_add(); arm = C.object; arm.name = "Rig"
    ops.object.mode_set(mode="EDIT"); eb = arm.data.edit_bones; prev = eb[0]; prev.name = "b0"; prev.tail = (0, 0, .2)
    for i in range(1, n):
        b = eb.new(f"b{i}"); b.head = prev.tail; b.tail = (0.05 * math.sin(i), 0.02 * i, 0.2 + 0.1 * i); b.parent = prev; b.use_connect = i % 5 != 0; b.roll = i * .1; prev = b
    ops.object.mode_set(mode="OBJECT")
    if extra:
        for c in ("Arms", "Legs"): arm.data.collections.new(c)
        for i, b in enumerate(arm.data.bones):
            arm.data.collections["Arms" if i % 2 else "Legs"].assign(b); b.color.palette = "THEME0%d" % (1 + i % 9)
        arm.data.collections["Legs"].is_visible = False
    return arm
def skin(arm, name, x=0):
    ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8, location=(x, 0, 1)); m = C.object; m.name = name
    for i in range(0, 60, 3): m.vertex_groups.new(name=f"b{i}").add([i % 81, (i + 1) % 81], 1.0, "REPLACE")
    md = m.modifiers.new("Arm", "ARMATURE"); md.object = arm; m.parent = arm; return m
def only(*names):
    ops.object.select_all(action="DESELECT")
    for n in names: D.objects[n].select_set(True)
    C.view_layer.objects.active = D.objects[names[0]]
def pose(seed, name="Rig"):
    rnd = random.Random(seed); a = D.objects[name]
    for i, p in enumerate(a.pose.bones):
        if i % 4 == seed % 4: p.rotation_mode = "QUATERNION"; p.rotation_quaternion = (0.95, rnd.random() * .3, 0.1, 0); p.location = (0, 0, rnd.random() * .1)
    a.pose.bones["b3"]["mine"] = seed; a.update_tag()
def build():
    arm = rig(); skin(arm, "Skin"); skin(arm, "Skin2", 3)
    ops.object.empty_add(location=(1, 1, 3)); C.object.name = "Goal"
    k = arm.pose.bones["b59"].constraints.new("IK"); k.target = D.objects["Goal"]; k.chain_count = 4
    d = arm.driver_add('pose.bones["b2"].location', 0).driver; v = d.variables.new(); v.name = "v"; v.targets[0].id = D.objects["Goal"]; v.targets[0].data_path = "location.x"; d.expression = "v*0.5"
    arm.pose.bones["b7"].rotation_mode = "XYZ"
    for f, x in ((20, 1), (1, 0)): arm.pose.bones["b7"].rotation_euler = (x, 0, 0); arm.keyframe_insert('pose.bones["b7"].rotation_euler', frame=f)
    if "hat" not in sys.argv: return
    ops.mesh.primitive_cube_add(size=.2); h = C.object; h.name = "Hat"; h.parent = arm; h.parent_type = "BONE"; h.parent_bone = "b10"
def dup():
    only("Rig", "Skin"); ops.object.duplicate()
def edit_rig():
    only("Rig"); ops.object.mode_set(mode="EDIT"); e = D.objects["Rig"].data.edit_bones; b = e.new("new"); b.head = (1, 0, 0); b.tail = (1, 0, 1); b.parent = e["b5"]; e["b20"].tail.x += .3; ops.object.mode_set(mode="OBJECT")
def x(*n): only(*n); ops.object.delete()
SEEN = {}
def do(label, f):
    # a step made with steps ahead: those are cut only at the next one, so length() is no key for the state
    if not SEEN: POS[0] = length()
    n0 = length(); f(); tick(); L.tick_like(label); tick(); POS[0] += 1
    for k in [k for k in SEEN if k >= POS[0]]: del SEEN[k]
    SEEN[POS[0]] = state(); return length() - n0
def walk(order, tag, bad):
    top = length()
    for i in order:
        go(i)
        if length() != top: bad.append((tag, i, f"steps {top} -> {length()}")); top = length()
        if i in SEEN:
            d = diff(SEEN[i], state())
            if d: bad.append((tag, i, len(d), d[:3]))
def report(name, bad): print("RESULT", name, "steps", length(), "wrong", len(bad), "| own" if not bad else "| " + " ## ".join(str(b)[:260] for b in bad[:3]))
def main():
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
    if len(C.scene.objects): ops.object.select_all(action="SELECT"); ops.object.delete()
    build(); C.scene.frame_set(1); tick(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); SEEN[length()] = state(); POS[0] = length()
    made = [do("Pose", lambda: pose(1)), do("Pose", lambda: pose(2)), do("Goal", lambda: setattr(D.objects["Goal"], "location", (2, 0, 2))), do("Duplicate", dup),
            do("Delete", lambda: x("Rig"))]
    print("RESULT made", made); bad = []; n = length()
    for t in range(3): walk([n - 1, n, 0, n, n // 2, n], f"del{t}", bad)
    report("delete rig alone, slider", bad); bad = []
    go(n - 1); made = [do("Pose", lambda: pose(3)), do("Edit", edit_rig), do("Delete", lambda: x("Rig", "Skin"))]; print("RESULT made", made, "expected", POS[0], "is", length()); n = POS[0]
    for t in range(3): walk([*range(n, -1, -1), *range(n + 1)], f"both{t}", bad)
    report("posed, edited, rig+skin deleted", bad); bad = []
    go(n - 1); runtime.set_global(C, False); only("Rig"); tick()
    want = state(); m = runtime.scrub_info(C, True).get("length", length())
    for t in range(3):
        for i in (0, m // 2, m): go(i)
    d = diff(want, state()); print("RESULT own history", m, "->", runtime.scrub_info(C, True).get("length", length()), len(d), d[:3])
if __name__ == "__main__":
    try: main()
    except Exception:
        import traceback; print("RESULT ERROR", repr(traceback.format_exc()[-260:]))
    sys.stdout.flush(); os._exit(0)
