"""p.py ROOT MODE: fail (item 5), make/look (item 6), keys (what reads back differently, 4.2)"""
import os, sys, json, glob
ROOT, MODE = os.getcwd(), sys.argv[-1]; sys.path.insert(0, ROOT)
import bpy
import hindsight, tests.harness as H
from hindsight.bl import datarec, runtime
print("USES", hindsight.__file__, bpy.app.version_string)
C = bpy.context; V = os.path.abspath("../side/tests"); F6 = "/tmp/f6"; os.makedirs(F6, exist_ok=True)
class vj:           # (the test file runs its tests when it is imported: its few helpers, copied)
    FILES = [p for p in sorted(glob.glob(V + "/fixtures/versions/*.blend")) if tuple(map(int, os.path.basename(p).split("_")[0].split("."))) <= bpy.app.version[:2]]
    def steps(): return sorted(e.seq for h in runtime.reg().histories.values() for e in h.entries)
    def slider():
        if runtime.use_global(C):
            vis = runtime._visible_uids(); groups = runtime._groups(vis); return runtime._gpos(vis, groups), len(groups)
        h = runtime.history_of(C.view_layer.objects.active); return h.cursor, len(h.entries)
    def select(): C.view_layer.update(); datarec.finish_operation("Select")
tag = f"{MODE} {bpy.app.version_string[:3]} {os.path.basename(ROOT)}"
def recs():
    return {e.seq: [(r.target, r.adapter, sorted((repr(k), repr(v)) for k, v in r.changes.items())) for r in e.load().records or ()] for h in runtime.reg().histories.values() for e in h.entries}
def co(ob): return [c for v in ob.data.vertices for c in v.co]
if MODE == "fail":
    out = []
    for path in [*vj.FILES, V + "/fixtures/beta2/rich/scene.blend"]:
        for nth in (1, 2):
            H.fresh(); bpy.ops.wm.open_mainfile(filepath=path)
            ob = bpy.data.objects.get("Head") or next(o for o in bpy.data.objects if o.type == "MESH"); C.view_layer.objects.active = ob; C.view_layer.update()
            n = vj.slider()[1]; runtime.goto(C, n, True); had, first = recs(), vj.steps()
            st0 = {u: dict(datarec._state(u).values) for u in datarec.tracked_uids()}
            write, calls = datarec.write, []
            def fails(*a, **k):
                calls.append(1)
                if len(calls) == nth: raise MemoryError("planted")
                write(*a, **k)
            datarec.write = fails
            try: runtime.goto(C, 1, True)
            except MemoryError: pass
            finally: datarec.write = write
            pos = vj.slider()[0]
            ch = [(k, st0[u].get(k), v) for u in st0 for k, v in datarec._state(u).values.items() if pos == n and not datarec._same_value(st0[u].get(k), v)]
            vj.select(); same = recs() == had; k1 = vj.steps() == first
            before = ob.location.x; ob.location.x += 7.25; datarec.finish_operation("Move"); now = recs()
            came = [c for q in now if q not in had for r in now[q] for c in r[2]]; k2 = len(now) == len(had) + 1 and all(now.get(q) == had[q] for q in had)
            keys = sorted({k for k, _v in came}); runtime.goto(C, 1, True); runtime.goto(C, vj.slider()[1], True); vj.select(); had, first = now, vj.steps()
            out.append(f"{os.path.basename(path)[:9]}/{nth} hit={len(calls) >= nth} at={pos}/{n} records_same={same and recs() == had} steps_same={k1} change_is_one_step={k2} its_values={keys[:5]} state_replaced={len(ch)}{[repr(c)[:150] for c in ch[:1]]}")
    print("\n".join(out)); bad = [o for o in out if "False" in o.replace("hit=False", "")]
    print("OUTCOMES", tag, "cases", len(out), "records or steps changed", len(bad), "state replaced in", sum("state_replaced=0" not in o for o in out))
elif MODE == "make":
    H.fresh(); bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16); ob = C.object
    datarec.set_file_tracked(True); runtime.set_global(C, False); datarec.prime(); want = []
    for s in (1, 2):
        for v in ob.data.vertices:
            if v.co.z * (1 if s == 1 else -1) > .8: v.co *= 1.1 + s * .013
        ob.data.update(); runtime.commit(ob, label="Edit", mode="OBJECT"); want.append(co(ob))
    json.dump(want, open(F6 + "/want.json", "w")); bpy.ops.wm.save_as_mainfile(filepath=F6 + "/s.blend"); print("OUTCOMES", tag, len(vj.steps()), "steps")
elif MODE == "look":
    want = json.load(open(F6 + "/want.json")); bpy.ops.wm.open_mainfile(filepath=F6 + "/s.blend"); ob = next(o for o in bpy.data.objects if o.type == "MESH"); C.view_layer.objects.active = ob
    r = []
    for g in (2, 1, 2):
        runtime.goto(C, g, True); d = [abs(a - b) for a, b in zip(co(ob), want[g - 1])]; r.append((g, sum(x > 0 for x in d), max(d)))
    print("OUTCOMES", tag, "steps", len(vj.steps()), "(position, coordinates that differ, by up to):", r)
