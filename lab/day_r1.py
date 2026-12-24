"""day_r1.py TREE: what a person does with Alt+D. a = stroke through the first, c = through the copy, D = Alt+D of the first, 3 = Alt+D again,
t = stroke through the third, O/P = own copy of the first/the copy, X = the first deleted, L = the copy linked back to the first's mesh (Ctrl+L), m = a script moves a vertex of the shared mesh"""
import sys
T = sys.argv[1]; sys.path[:0] = [T, T + "/tests"]
import bpy, hindsight, numpy as np
print("FILE", hindsight.__file__)
import tests.harness as H, tests.test_bl_shared_jump as S
from hindsight.bl import datarec as D, runtime as R
C = bpy.context; ob = lambda n: bpy.data.objects.get(n)
def dup(new):
    S.sel("One"); bpy.ops.object.duplicate(linked=True); C.view_layer.objects.active.name = new
def own(n): S.sel(n); bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True)
def run(scr, ev):
    H.fresh(); H.make_mesh(60, "One"); D.set_file_tracked(True); C.scene.hindsight.use_global = ev; C.view_layer.update(); D.finish_operation("Add")
    vis = lambda: R._visible_uids()
    place = lambda: R._gpos(vis(), R._groups(vis()))
    steps = lambda: sorted(e.seq for h in R.reg().histories.values() for e in h.entries)
    truth = {place(): S.every_mesh()}
    for i, op in enumerate(scr):
        o = ob({"a": "One", "c": "Two", "t": "Three"}.get(op, "One"))
        if op in "act":
            C.view_layer.objects.active = o; H.fake_stroke(o, i + 1); o.data.update(); C.view_layer.update(); H.commit(o)
        elif op in "D3": dup("Two" if op == "D" else "Three")
        elif op == "O": own("One")
        elif op == "P": own("Two")
        elif op == "X": S.sel("One"); bpy.ops.object.delete()
        elif op == "L": ob("Two").data = ob("One").data
        elif op == "m": o.data.vertices[3].co.x += .3; o.data.update()
        C.view_layer.update(); D.finish_operation("Stroke" if op in "act" else "Data"); truth[place()] = S.every_mesh()
    made, bad, ups = steps(), [], sorted(truth)
    def look(p, exact):
        now = S.every_mesh()
        if exact and (d := S.differ(now, truth[p])): bad.append((p, d))
        for k, v in now.items():
            if k.startswith("mesh ") and not any(k in t and np.array_equal(t[k], v) for t in truth.values()): bad.append((p, "NEVER " + k if ev else "mix " + k, int((~np.isfinite(v)).sum())))
        if steps() != made: bad.append((p, "steps", len(steps()) - len(made)))
    if ev:
        for p in (*ups[::-1], *ups, 0, ups[-1], ups[len(ups) // 2], 0, ups[-1]):
            try: R.goto(C, p, True)
            except Exception as e: bad.append((p, repr(e)[:70]))
            C.view_layer.update(); D.finish_operation("Select"); look(p, True)
    else:
        for n in ("One", "Two", "One"):
            o = ob(n); h = R.history_of(o) if o else None
            if h is None: continue
            C.view_layer.objects.active = o; e = h.cursor; end = S.every_mesh()
            for p in (*range(e, -1, -1), *range(e + 1), 0, e):
                try: R.goto(C, p, True)
                except Exception as x: bad.append((n, p, repr(x)[:70]))
                C.view_layer.update(); D.finish_operation("Select"); look((n, p), False)
            if (d := S.differ(S.every_mesh(), end)): bad.append((n, "not back at the end", d))
    return bad
for scr in ("aDc", "aDcac", "aDaca", "Dcac", "aDcOa", "aDcPc", "aDcPcac", "aDcX", "aDcacX", "aD3cta", "aDcPLc", "aDmc", "aDcma"):
    for ev in (True, False):
        try: b = run(scr, ev)
        except Exception as e: b = [("BUILD", repr(e)[:120])]
        print("RES", "ok" if not b else "WRONG", scr, "global" if ev else "own", len(b), str(b[:2])[:210], flush=True)
