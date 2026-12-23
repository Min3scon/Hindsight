import os, sys; sys.path.insert(0, os.getcwd())
import glob, traceback
import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
C = bpy.context
HERE = "%d.%d" % bpy.app.version[:2]
seen, out = {}, []

def steps():
    return {h.uid[:6]: [e.seq for e in h.entries] for h in runtime.reg().histories.values()}

def total():
    return sum(map(len, steps().values()))

def short(v):
    return repr(v)[:70]

def where(uid):
    idb = idmap.find(uid)
    return f"{type(idb).__name__}:{getattr(idb, 'name', None)}"

def table(tag, uid, a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if a.get(k) != b.get(k):
                table(tag + f"[{k}]", uid, a.get(k, "-absent-"), b.get(k, "-absent-"))
        return
    key = (tag, where(uid))
    seen.setdefault(key, (short(a), short(b)))

def look():
    for uid in datarec.tracked_uids():
        idb = idmap.find(uid)
        if idb is None:
            continue
        st = datarec._state(uid)
        for (aid, path), (a, b) in datarec._diff(st.values, datarec.capture(idb)).items():
            table(f"{aid}.{path}", uid, a, b)

for path in sorted(glob.glob(os.path.join(sys.argv[sys.argv.index("--") + 1], "*.blend"))):
    name = os.path.basename(path)[:-6]
    if tuple(map(int, name.split("_")[0].split("."))) > bpy.app.version[:2]:
        continue
    seen.clear()
    try:
        H.fresh()
        bpy.ops.wm.open_mainfile(filepath=path)
        ob = bpy.data.objects.get("Head") or bpy.data.objects.get("Head.001")
        C.view_layer.objects.active = ob
        n0 = total(); lab = [e.label if hasattr(e, "label") else "" for h in runtime.reg().histories.values() for e in h.entries]
        bad = []
        info = runtime.step_list(C, 99)
        end = n0
        for g in range(end - 1, -1, -1):
            s0 = steps()
            runtime.goto(C, g, True)
            look()
            C.view_layer.update()
            datarec.finish_operation("Select")
            if steps() != s0:
                bad.append(f"{g}:{sum(map(len, s0.values()))}->{total()}")
                break
        print("CASE", HERE, name, "steps at opening", n0, "bad", bad)
        for (t, w), (a, b) in list(seen.items())[:40]:
            print("  DIFF", name, w, t, "| recorded", a, "| read back", b)
        out.append(f"{name}>{HERE}:{n0}:{'LOST ' + bad[0] if bad else 'ok'}:{len(seen)}")
    except Exception:
        traceback.print_exc()
        out.append(f"{name}>{HERE}:ERROR")
print("OUTCOMES", HERE, " ".join(out))
