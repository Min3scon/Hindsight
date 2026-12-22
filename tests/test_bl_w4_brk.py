import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Fourth wave: the smallest cases that were still open."""
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import runtime
from hindsight.bl.adapters.membership import _coll_ref
from tests import brk, t1_gate_lib as L
from tests import brk_cases as B
from tests import brk_sessions as S
from tests.brk import cube, ob, say

D, SC = bpy.data, lambda: bpy.context.scene


def small(case, name, idx):
    setup, ops, opts = getattr(B, case)()
    def fn():
        f = S.go(setup, [ops[i] for i in idx], opts)
        say(f"W4 {case}_{name} {'BROKE' if f else 'HELD'} {[ops[i][0][:24] for i in idx]}"); S.show(f"W4 {case}_{name}", f, 7)
        assert not f, f"{len(f)} kinds of difference"
    fn.__name__ = f"w4_{case}_{name}"
    H.run(fn)


small("scenes", "copy_unlink_only", [5, 10])
small("scenes", "copy_unlink_moveY", [5, 10, 15])
small("scenes", "moveX_copy_unlink", [0, 5, 10])
for n, i in (("basis_removeall", [0, 16]), ("keys_removeall", [0, 1, 16, 17]), ("edit_removeall", [0, 1, 2, 16]), ("sub_removeall", [0, 1, 8, 16]), ("sub_removeall_edit", [0, 1, 8, 16, 17])):
    small("shapekeys", n, i)
small("linked", "override_move", [6, 7, 1])
small("linked", "override_make_local", [6, 12, 1])
small("names", "no_mesh_rename", [i for i in range(20) if i != 13])
small("names", "long_first", [0, 1, 2, 3])
small("names", "long_swap", [0, 1, 5, 6, 7, 8])
small("names", "long_mesh_rename", [0, 2, 13])


def x_gone():
    """Where X is after each jump over the unlink."""
    setup, ops, _ = B.scenes(); H.fresh(); setup(); L.track_all(); L.tick_like("setup"); q = [L.max_seq()]
    for i in (0, 5, 10, 15):
        ops[i][1](); L.tick_like(ops[i][0]); q.append(L.max_seq())
    def where(t):
        x = D.objects.get("X")
        say(f"XGONE {t} in file={x is not None} in={[_coll_ref(c)[:14] for c in x.users_collection] if x else None} scenes={[(s.name, _coll_ref(s.collection)[:14], len(s.objects)) for s in D.scenes]}")
    SC().hindsight.use_global = True; where("before")
    for i in (0, 2, 3, 4, 1, 3):
        L.goto_after(q[i]); where(f"at {i}")


def hide_1000():
    def setup():
        for i in range(1000):
            o = D.objects.new(f"O{i}", D.meshes.new(f"O{i}")); SC().collection.objects.link(o)
        cube("Z")
    hide = lambda v: lambda: [ob(f"O{i}").hide_set(v) for i in range(1000)]
    f = S.go(setup, [B.move("Z"), ("Hide 1000", hide(True)), B.move("Z", (0, 2, 0)), ("Show 1000", hide(False)), B.move("Z")], {"snap": brk.light})
    say(f"W4 hide_1000 {'BROKE' if f else 'HELD'}"); S.show("W4 hide_1000", f)
    assert not f


def multires_visit():
    """The visit of tests/test_bl_multires.py, over the global timeline with everything recorded."""
    H.fresh(); B.multires()[0](); m = ob("MR").modifiers["Multires"]; m.levels = m.sculpt_levels = m.total_levels
    L.track_all(); L.tick_like("setup")
    def new():
        return D.meshes.new_from_object(ob("MR").evaluated_get(bpy.context.evaluated_depsgraph_get()))
    def co():
        me = new(); a = np.array([v.co[:] for v in me.vertices]); D.meshes.remove(me); return a
    at, seq = [co()], [L.max_seq()]
    for k in (1, 2):
        H.enter(ob("MR"), "SCULPT"); runtime._tick_once()
        with runtime.suspended():
            bpy.ops.object.mode_set(mode="OBJECT")
            me = new(); t = D.objects.new("T", me); SC().collection.objects.link(t)
            for v in me.vertices:
                v.co.z += .1 * k
            brk.sel("MR"); t.select_set(True); bpy.ops.object.multires_reshape(modifier="Multires")
            D.objects.remove(t); D.meshes.remove(me); bpy.ops.object.mode_set(mode="SCULPT")
        H.enter(ob("MR"), "OBJECT"); runtime._tick_once(); at.append(co()); seq.append(L.max_seq())
    SC().hindsight.use_global = True; off = []
    for i in (0, 1, 2, 0, 2, 1):
        L.goto_after(seq[i]); off.append(round(float(abs(co() - at[i]).max()), 5))
    say(f"W4 multires_visit steps={seq} moved={[round(float(abs(a - at[0]).max()), 3) for a in at]} off={off}")
    assert max(off) < 1e-3 and len(set(seq)) == 3


for fn in (x_gone, hide_1000, multires_visit):
    H.run(fn)
H.finish()
