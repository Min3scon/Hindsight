"""us5_time.py: a stroke through a linked copy of 1,000,000 points: the commit alone, and the whole tick after a stroke"""
import os, sys, time
T = os.environ["HS_T"]
sys.path.insert(0, T); sys.path.insert(0, os.path.join(T, "tests"))
import bpy
import tests.harness as H
import hindsight
from hindsight.bl import datarec, runtime
print("PRODUCT", hindsight.__file__, bpy.app.version_string, flush=True)
if os.name == "nt":
    import ctypes, ctypes.wintypes as w
    class M(ctypes.Structure): _fields_ = [("cb", w.DWORD), ("f", w.DWORD)] + [(n, ctypes.c_size_t) for n in "peak ws qpp qp qnp qn pf ppf".split()]
    def mem():
        m = M(); m.cb = ctypes.sizeof(m); k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = w.HANDLE; ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
        ctypes.windll.psapi.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(m), m.cb); return m.peak >> 20
else:
    import resource
    mem = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 10
H.fresh()
bpy.ops.mesh.primitive_grid_add(x_subdivisions=999, y_subdivisions=999)
a = bpy.context.object; a.name = "A"
bpy.ops.object.duplicate(linked=True)
b = bpy.context.object; b.name = "B"
assert a.data == b.data and len(a.data.vertices) == 1000000
H.enter(b, "SCULPT")
runtime.commit(b)
steps = lambda: sum(len(h.entries) for h in runtime.reg().histories.values())
own, tick = [], []
for i in range(9):
    H.fake_stroke(b, i, n=2000)
    n, t = steps(), time.perf_counter()
    s = runtime.commit(b)
    own.append(time.perf_counter() - t)
    assert s is not None and steps() == n + 1, ("no step", i, n, steps())
for i in range(9):
    H.fake_stroke(b, 100 + i, n=2000)
    b.data.update(); b.update_tag(); bpy.context.view_layer.update()
    n, t = steps(), time.perf_counter()
    runtime._tick_once(); datarec.tick()
    if steps() == n: runtime.commit(b)
    tick.append(time.perf_counter() - t)
    assert steps() == n + 1, ("ticks: no step", i, n, steps())
mid = lambda x: round(sorted(x)[len(x) // 2] * 1000, 2)
print("RESULT TIME commit ms", mid(own), "tick ms", mid(tick), "peak MB", mem(), "strokes", len(own) + len(tick), "all with their step", flush=True)
sys.stdout.flush(); os._exit(0)
