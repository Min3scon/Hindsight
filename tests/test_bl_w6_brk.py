import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Sixth wave: does the same session always record the same number of steps? Multires reshape and loose vertices, measured again."""
import random

import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, runtime
from tests import brk, t1_gate_lib as L, t1_ops as T
from tests import brk_cases as B
from tests import brk_sessions as S
from tests.brk import ob, say

C, D, SC = bpy.context, bpy.data, lambda: bpy.context.scene
runtime_on = [True]


def one_op(rng):
    names = sorted(o.name for o in C.scene.objects)
    meshes = [n for n in names if bpy.data.objects[n].type == "MESH"]
    n = rng.choice(names) if names else None
    m = rng.choice(meshes) if meshes else None
    others = [x for x in names if x != n]
    v = tuple(round(rng.uniform(-2, 2), 3) for _ in range(3))
    kind = rng.choice(["move", "move", "rot", "size", "parent", "unparent", "con", "delcon", "coll", "shade", "origin",
                       "apply", "edit", "edit", "add", "delete", "dup", "sculpt", "sculpt", "deltas"])
    if n is None or (m is None and kind in ("shade", "origin", "apply", "edit", "sculpt")):
        kind = "add"
    if kind in ("parent",) and not others or kind == "delcon" and not bpy.data.objects[n].constraints:
        kind = "move"
    if kind == "move": return T.translate(n, v)
    if kind == "rot": return T.rotate(n, v[0], rng.choice("XYZ"))
    if kind == "size": return T.resize(n, 0.5 + abs(v[0]))
    if kind == "parent":
        p = rng.choice(others); q = bpy.data.objects[p]
        while q:                                   # no loop: Blender refuses it
            if q.name == n: return T.translate(n, v)
            q = q.parent
        return T.parent(n, p, rng.random() < 0.5)
    if kind == "unparent": return T.unparent(n, rng.choice(["CLEAR", "CLEAR_KEEP_TRANSFORM", "CLEAR_INVERSE"]))
    if kind == "con": return T.add_constraint(n, rng.choice(["COPY_ROTATION", "LIMIT_LOCATION", "DAMPED_TRACK"]))
    if kind == "delcon": return T.delete_constraint(n, 0)
    if kind == "coll": return T.move_to_collection(n, rng.choice(["Props", "Extra"]))
    if kind == "shade": return T.shade(m, rng.random() < 0.5)
    if kind == "origin": return T.origin_to_geometry(m)
    if kind == "apply": return T.apply_transform(m, rng.choice(["scale", "rotation"]))
    if kind == "deltas": return T.to_deltas(n)
    if kind == "add": return T.add_primitive(rng.choice(T.PRIMITIVES), v)
    if kind == "delete": return T.delete([n])
    if kind == "dup": return T.duplicate(n, linked=rng.random() < 0.3)
    if kind == "edit":
        seed = rng.randrange(1000)
        ops = [o for o in T.edit_ops(m, seed) if o.label.split(": ")[-1] in ("grab", "rotate", "scale", "extrude", "subdivide")]
        ops = [rng.choice(ops)] if ops else []
        return [*ops, T.leave_edit(m)] if ops else T.translate(m, v)
    s, ch = rng.randrange(10 ** 6), rng.choice(["position", "position", "mask", "fset", "color"])
    def sculpt():
        ob = bpy.data.objects[m]
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, s, n=40, channel=ch)
        if runtime_on[0]: runtime.commit(ob)
        H.enter(ob, "OBJECT")
    rng.random()
    return T.Op(f"sculpt {ch} {m}", sculpt, ())


def new_steps(last):
    """The steps taken since last: (object, label), in order."""
    out = []
    names = {o.get(runtime.UID_PROP): o.name for o in D.objects}
    for uid, h in runtime.reg().histories.items():
        for e in h.entries:
            if e.seq > last:
                f = {k: getattr(e, k, None) for k in getattr(e, "__slots__", None) or vars(e)}
                f = {k: v if isinstance(v, (int, float, str, bool)) else type(v).__name__ + (str(len(v)) if hasattr(v, "__len__") else "") for k, v in f.items() if v is not None}
                out.append((e.seq, names.get(uid, "gone"), type(e).__name__, tuple(sorted((k, str(v)[:24]) for k, v in f.items() if k not in ("seq", "id", "uid", "time", "t", "ts", "when")))))
    return [x[1:] for x in sorted(out)]


def mine(seed):
    """One of the 30 sessions of wave 4, reopens included, without jumps."""
    case = S.CASES[seed % len(S.CASES)]; r = random.Random(seed)
    setup, ops, _ = getattr(B, case)()
    ops = r.sample(ops, min(10, len(ops)))
    for _ in range(2):
        ops.insert(r.randrange(1, len(ops) + 1), (S.REOPEN, S.reopen))
    H.fresh(); setup(); L.track_all(); L.tick_like("setup"); last = L.max_seq(); rows = []
    for label, fn in ops:
        try:
            fn()
        except Exception:
            label += " (refused)"
            if C.mode != "OBJECT" and C.active_object:
                bpy.ops.object.mode_set(mode="OBJECT")
        L.tick_like(label); rows.append((label, new_steps(last))); last = L.max_seq()
    return rows


def rust(seed, nops):
    """A session of the Rust attack."""
    H.fresh(); T.build_scene()
    if "Extra" not in D.collections: SC().collection.children.link(D.collections.new("Extra"))
    L.track_all(); rng = random.Random(seed); last = L.max_seq(); rows = []
    for _ in range(nops):
        if C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
        op = one_op(rng)
        for o in op if isinstance(op, list) else [op]:
            try:
                o.run()
            except RuntimeError:
                rows.append(("refused " + o.label, [])); continue
            datarec.finish_operation(o.label); rows.append((o.label, new_steps(last))); last = L.max_seq()
    return rows


def count():
    odd = []
    for name, fn, seeds in (("rust", lambda s: rust(s, 25), (126, 189)),):
        for s in seeds:
            runs = [fn(s) for _ in range(3 if name == "mine" else 6)]
            n = [sum(len(r[1]) for r in rows) for rows in runs]
            say(f"COUNT {name} {s} steps={n} {'SAME' if len(set(n)) == 1 else 'DIFFERENT'}")
            for k, rows in enumerate(runs[1:], 1):
                d = next((i for i, (a, b) in enumerate(zip(runs[0], rows)) if len(a[1]) != len(b[1])), None)
                if d is not None:
                    odd.append((name, s)); say(f"  COUNTDIFF {name} {s} run {k} at {d}: {runs[0][d]} != {rows[d]}"[:1500]); break
    say(f"COUNTS odd={odd} v={bpy.app.version_string}")
    assert not odd


def loose():
    """Edit Mode on loose points, how far a jump is off, with a control that has one more edge kind."""
    bad = []
    for name, verts, edges, faces in (("all_loose", 20, [], []), ("one_edge", 20, [(0, 1)], []), ("chain", 20, [(i, i + 1) for i in range(19)], []), ("two_points", 2, [], []), ("quad", 4, [], [(0, 1, 2, 3)])):
        H.fresh(); me = D.meshes.new("Loose"); SC().collection.objects.link(D.objects.new("Loose", me))
        me.from_pydata([(i % 2, i // 2, 0) for i in range(verts)] if faces else [(i, 0, 0) for i in range(verts)], edges, faces and [(0, 1, 3, 2)])
        co = lambda: np.array([v.co[:] for v in ob("Loose").data.vertices])
        L.track_all(); L.tick_like("setup"); at, seq = [co()], [L.max_seq()]
        brk.edit("Loose", lambda: bpy.ops.transform.translate(value=(0, 0, 1))); L.tick_like("Edit loose"); at.append(co()); seq.append(L.max_seq())
        SC().hindsight.use_global = True; off = []
        for i in (0, 1, 0, 1):
            L.goto_after(seq[i]); c = co(); off.append(round(float(abs(c - at[i]).max()), 5) if c.shape == at[i].shape else str(c.shape))
        moved = int((abs(at[1] - at[0]).max(axis=1) > .5).sum())
        say(f"W5 loose_{name} {'HELD' if not any(off) else 'BROKE'} moved={moved}/{verts} steps={seq} off={off} now_z={sorted(set(np.round(co()[:, 2], 3).tolist()))} selected={sum(v.select for v in ob('Loose').data.vertices)}")
        bad += [name] if any(off) else []
    assert not bad, bad


def multires():
    """Two reshapes over the global timeline. co() reads the way tests/test_bl_multires.py does."""
    for control in (True, False):
        H.fresh(); B.multires()[0](); m = ob("MR").modifiers["Multires"]; m.levels = m.sculpt_levels = m.total_levels
        L.track_all(); L.tick_like("setup")

        def co():
            m = ob("MR").modifiers["Multires"]; m.levels = m.sculpt_levels = m.total_levels
            C.view_layer.update(); ev = ob("MR").evaluated_get(C.evaluated_depsgraph_get()); me = ev.to_mesh()
            a = np.array([v.co[:] for v in me.vertices]).reshape(-1, 3); ev.to_mesh_clear(); return a
        at, seq = [co()], [L.max_seq()]
        for k in (1, 2):
            if control:                          # the reshape alone, no Hindsight step: does it move anything?
                H.enter(ob("MR"), "OBJECT")
            else:
                H.enter(ob("MR"), "SCULPT"); runtime._tick_once()
            with runtime.suspended():
                bpy.ops.object.mode_set(mode="OBJECT")
                t = D.objects.new("T", D.meshes.new("T")); SC().collection.objects.link(t)
                v = at[-1].copy(); v[:, 2] += .1 * k; ev = ob("MR").evaluated_get(C.evaluated_depsgraph_get()); t.data = D.meshes.new_from_object(ev)
                t.data.vertices.foreach_set("co", v.astype(np.float32).ravel()); t.data.update()
                brk.sel("MR"); t.select_set(True); bpy.ops.object.multires_reshape(modifier="Multires")
                D.objects.remove(t); brk.sel("MR")
                if not control: bpy.ops.object.mode_set(mode="SCULPT")
            H.enter(ob("MR"), "OBJECT")
            if not control: runtime._tick_once()
            at.append(co()); seq.append(L.max_seq())
        say(f"W5 multires control={control} points={[len(a) for a in at]} moved={[round(float(abs(a - at[0]).max()), 3) if a.shape == at[0].shape else a.shape for a in at]} steps={seq}")
        if control: continue
        SC().hindsight.use_global = True; off = []
        for i in (0, 1, 2, 0, 2, 1):
            L.goto_after(seq[i]); c = co(); off.append(round(float(abs(c - at[i]).max()), 5) if c.shape == at[i].shape else str(c.shape))
        say(f"W5 multires off={off}")
        assert len(set(seq)) == 3 and all(isinstance(o, float) and o < 1e-3 for o in off)


for fn in (count,):
    H.run(fn)
H.finish()
