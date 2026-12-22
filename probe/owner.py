# 363 smallest: run in a tree's root; prints which jumps are wrong, one step at a time and direct
import os, sys; sys.path.insert(0, os.getcwd())
import bpy, itertools
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime
from hindsight.core import globaltl
C = bpy.context
def ln(): return globaltl.global_length(runtime.reg(), runtime._visible_uids())
def see(): return {o.name: (len(o.data.vertices), o.data.name) for o in C.scene.objects}
def sub(n):
    for o in C.scene.objects: o.select_set(o.name == n)
    C.view_layer.objects.active = bpy.data.objects[n]
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide(); bpy.ops.object.mode_set(mode="OBJECT")
def single(n):
    for o in C.scene.objects: o.select_set(o.name == n)
    bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True)
def copy(n): bpy.data.objects[n].data = bpy.data.objects[n].data.copy()
def go(name, ops):
    H.fresh(); bpy.ops.mesh.primitive_cube_add(); a = C.object; a.name = "A"
    z = bpy.data.objects.new("Z", a.data); C.scene.collection.objects.link(z)
    L.track_all(); L.tick_like("s"); w = {ln(): see()}
    for i, (f, n) in enumerate(ops):
        f(n); L.tick_like(f"o{i}"); w[ln()] = see()
    e = ln(); print("@@", name, "steps", w)
    walk = []
    for p in sorted(w)[::-1] + sorted(w):
        runtime.global_goto(C, p); L.tick_like("t"); g = see()
        if {k: v[0] for k, v in g.items()} != {k: v[0] for k, v in w[p].items()}: walk.append((p, g))
    bad = []
    for x, y in itertools.permutations(sorted(w), 2):
        for p in (x, y):
            runtime.global_goto(C, p); L.tick_like("t"); g = see()
            if {k: v[0] for k, v in g.items()} != {k: v[0] for k, v in w[p].items()}: bad.append((x, y, p, g))
    print("@@", name, "len", e, ln(), "walk wrong", walk[:2], "direct wrong", len(bad), bad[:2])
for nm, ops in {"sub-single-sub": [(sub, "A"), (single, "A"), (sub, "A")], "single-sub": [(single, "A"), (sub, "A")],
                "copy-sub": [(copy, "A"), (sub, "A")], "issue": [(sub, "A"), (single, "A"), (sub, "Z"), (sub, "A")]}.items():
    try: go(nm, ops)
    except Exception as x: print("@@", nm, "RAISED", repr(x)[:200])
