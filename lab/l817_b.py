import sys, os
names = sys.argv[2:]; tree = sys.argv[1]
src = open(os.path.dirname(os.path.abspath(__file__)) + "/l817_a.py", encoding="utf-8").read().split("for n in names:\n")[0]
exec(compile(src, "h817_a.py", "exec"))
import time
from hindsight.bl.adapters import objects as OB, scene as SC
X = os.environ["HS_OUT"] + "/cross.blend"
def peak():
    import ctypes, ctypes.wintypes as w
    class M(ctypes.Structure): _fields_=[("cb",w.DWORD),("pf",w.DWORD)]+[(f"a{i}",ctypes.c_size_t) for i in range(8)]
    m=M(); m.cb=ctypes.sizeof(m); k=ctypes.windll.kernel32; k.GetCurrentProcess.restype=ctypes.c_void_p
    k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()),ctypes.byref(m),m.cb); return m.a0
def write_cross():
    import json
    low, top, was = T.begin("armature"); T.go(0); bpy.ops.wm.save_as_mainfile(filepath=X, copy=True); return low, top
def read_cross():
    T.H.fresh(); bpy.ops.wm.open_mainfile(filepath=X); T.tick(); T.tick()
    r = ["length", T.length(), "held", held(), arm()]; T.go(T.length()); r += ["at top", T.length(), len(T.look()), arm()]
    T.go(0); bpy.ops.wm.save_as_mainfile(filepath=P("x2")); D.orphans_purge(); r += ["saved, purged", held(), arm()]; return r
def nodetails():
    low, top, was = T.begin("armature"); T.go(low); runtime._TOLD[0] = ""
    real = SC._recreate_object
    SC._recreate_object = lambda s, u, body, snap: real(s, u, None if u not in {idmap.uid_of(o) for o in D.objects} else body, snap)
    n0 = T.length(); T.go(top); n1 = T.length(); T.go(low); n2 = T.length(); T.go(top)
    r = n0, n1, n2, T.length(), "told", runtime._TOLD[0], [t for _s, t in runtime.load_notes][-2:]
    SC._recreate_object = real; T.go(low); T.go(T.length()); return r, "then whole again:", len(T.look())
def comeback():
    low, top, was = T.begin("armature"); T.go(low); a = D.armatures[0]; u = idmap.uid_of(a); keep = a.copy(); del keep[idmap.UID_PROP]
    D.armatures.remove(a); T.go(top); r = T.length(), len(T.look()); keep[idmap.UID_PROP] = u; idmap.note(keep, u)
    T.go(low); T.go(top); return r, T.length(), len(T.look()), T.look() == was
def ids():
    low, top, was = T.begin("armature")
    for i in range(400):
        o = D.objects.new(f"o{i}", None); C.scene.collection.objects.link(o)
        if i % 4 == 0: T.tick(); T.L.tick_like("Add")
    T.tick()
    for i in range(300):
        D.objects.remove(D.objects[f"o{i}"]); T.tick(); T.L.tick_like("Del")
    T.tick(); D.armatures.new("Nobody")[idmap.UID_PROP] = "0123456789abcdef"
    save("ids"); opn("ids"); D.armatures.new("Nobody")[idmap.UID_PROP] = "0123456789abcdef"; ps._IDS.clear()
    t = time.perf_counter(); ps._hold_unused(txt() or D.texts.new(ps.TEXT_NAME)); dt = time.perf_counter() - t
    return "entries", T.length(), "s", round(dt, 3), "ids", sum(map(len, ps._IDS.values())), "most", max(map(len, ps._IDS.values()), default=0)
def crafted():
    out = []
    import numpy as np
    def deep(t, n):
        g = {}
        t["hindsight_kept"] = {"a": {}}; g = t["hindsight_kept"]
        for _ in range(n): g["a"] = {}; g = g["a"]
    def loop(t): t["hindsight_kept"] = {"a": t, "b": D.objects[0]}
    def million(t): t["hindsight_kept"] = {f"k{i}": i for i in range(20000)}
    def arr(t): t["hindsight_kept"] = np.zeros(30_000_000)
    def string(t): t["hindsight_kept"] = "abc"
    for n, f in (("string", string), ("loop", loop), ("million", million), ("array", arr), ("deep500", lambda t: deep(t, 500)), ("deep5000", lambda t: deep(t, 5000))):
        low, top, was = T.begin("armature"); T.go(0); save("c0")
        h = [(l, f2) for l in ("save_pre", "save_post") for f2 in list(getattr(bpy.app.handlers, l))]
        for l, f2 in h: getattr(bpy.app.handlers, l).remove(f2)
        ps.on_save_pre(P("c0")); f(txt()); print("  made", n, flush=True); save("c0"); print("  saved", n, flush=True); ps.on_save_post(P("c0"))
        for l, f2 in h: getattr(bpy.app.handlers, l).append(f2)
        m0 = peak(); t = time.perf_counter(); opn("c0")
        out.append((n, "open s", round(time.perf_counter() - t, 1), "peak MB", (m0 >> 20, peak() >> 20), "held", held(), "steps", T.length(), top))
        print("RESULT part", out[-1], flush=True)
    return "all"
for n in names:
    try: r = globals()[n]()
    except Exception: r = "RAISED " + traceback.format_exc()[-500:]
    print("RESULT", bpy.app.version_string[:4], os.path.basename(tree), n, "|", r, flush=True)
os._exit(0)
