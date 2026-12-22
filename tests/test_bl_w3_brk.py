import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Third wave: subsets of the two-scene, shape key and NaN cases, and a Multires reshape inside Sculpt Mode."""
import bpy
import numpy as np
import tests.harness as H
from tests import brk, t1_gate_lib as L
from tests import brk_cases as B
from tests.brk import ob, say, sel


def subset(case, name, idx, reopen=False):
    setup, ops, _ = getattr(B, case)()
    def fn():
        brk.Attack(f"{case}3_{name}", reopen=reopen).run(setup, ops if idx is None else [ops[i] for i in idx])
    fn.__name__ = f"w3_{case}_{name}"
    H.run(fn)


for n, i in (("copy_unlink", [0, 5, 10, 15]), ("copy_add_unlink", [0, 5, 7, 10, 15]), ("copy_move_unlink", [0, 5, 6, 10, 15]),
             ("layer_copy_unlink", [0, 1, 2, 5, 10, 15]), ("copy_unlink_delete", [0, 5, 10, 14, 15]), ("all_same_session", None)):
    subset("scenes", n, i)
subset("scenes", "copy_unlink_reopen", [0, 5, 10, 15], True)
for n, i, r in (("all_same_session", None, False), ("sub_only", [0, 1, 2, 8], False), ("sub_reopen", [0, 1, 2, 8, 9, 10], True), ("remove_all", [0, 1, 2, 8, 16, 17], False)):
    subset("shapekeys", n, i, r)
subset("emptynan", "all_same_session", None)


def multires():
    for inside in (True, False):
        H.fresh(); B.multires()[0](); m = ob("MR").modifiers["Multires"]; m.levels = m.sculpt_levels = m.total_levels
        L.track_all(); sel("MR"); H.enter(ob("MR"), "SCULPT"); H.commit(ob("MR")); L.tick_like("visit"); s0 = L.max_seq()
        ev = lambda: bpy.data.meshes.new_from_object(ob("MR").evaluated_get(bpy.context.evaluated_depsgraph_get()))
        co = lambda me: np.array([v.co[:] for v in me.vertices])
        H.enter(ob("MR"), "OBJECT"); me = ev(); a0 = co(me)
        for v in me.vertices:
            v.co.z += .1
        t = bpy.data.objects.new("Tgt", me); bpy.context.collection.objects.link(t); bpy.context.view_layer.update()
        if inside:
            H.enter(ob("MR"), "SCULPT")
        t.select_set(True); bpy.context.view_layer.objects.active = ob("MR")
        try:
            r = bpy.ops.object.multires_reshape(modifier="Multires")
        except RuntimeError as e:
            r = str(e)[:80]
        H.enter(ob("MR"), "SCULPT"); H.commit(ob("MR")); L.tick_like("reshape"); H.enter(ob("MR"), "OBJECT"); a1 = co(ev()); s1 = L.max_seq()
        bpy.context.scene.hindsight.use_global = True; L.goto_after(s0); b0 = co(ev()); L.goto_after(s1); b1 = co(ev())
        say(f"MULTIRES3 inside={inside} {r} steps {s0}->{s1} moved {abs(a1 - a0).max():.4f} back off {abs(b0 - a0).max():.5f} on off {abs(b1 - a1).max():.5f}")


H.run(multires)
H.finish()
