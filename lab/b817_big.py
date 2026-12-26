"""b817_big.py TREE STEPS OBJECTS: 60 real steps that each name every object, copied up to STEPS; then saves with and without _hold_unused."""
import sys, os, time, re, gc, importlib.util
W, steps, objs = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); sys.path.insert(0, W); sys.argv = sys.argv[:1]
import bpy
import tests.harness as H
sp = importlib.util.spec_from_file_location("T817", os.environ.get("T817", W + "/tests/test_bl_kinds_saved.py"))
T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import persistence as ps, runtime, idmap
from hindsight.core import step as S
from hindsight.core.types import Entry
D, C = bpy.data, bpy.context
tag = bpy.app.version_string[:3] + (" ours" if hasattr(ps, "_hold_unused") else " line")
if os.name == "nt":
    import ctypes, ctypes.wintypes as w
    class M(ctypes.Structure): _fields_ = [("cb", w.DWORD), ("f", w.DWORD)] + [(n, ctypes.c_size_t) for n in ("peak", "rss", "a", "b", "c", "d", "page", "ppeak")]
    gp = ctypes.windll.psapi.GetProcessMemoryInfo; gp.argtypes = (w.HANDLE, ctypes.c_void_p, w.DWORD); ctypes.windll.kernel32.GetCurrentProcess.restype = w.HANDLE
    def rss(k="page"): m = M(); m.cb = ctypes.sizeof(m); gp(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(m), m.cb); return round(getattr(m, k) / 1048576, 1)
else:
    def rss(k="page"): return round(int(re.search(r"VmRSS:\s+(\d+)", open("/proc/self/status").read())[1]) / 1024, 1)
def out(*a): print("RESULT", tag, *a, flush=True)
T.begin("armature"); sc = C.scene.collection.objects; t0 = time.perf_counter()
for i in range(objs): sc.link(D.objects.new(f"o{i}", D.lights.new(f"l{i}", "POINT") if i % 2 else None))
T.tick(); T.L.tick_like("All"); T.tick()
for n in range(60):
    if n % 2: D.objects.remove(D.objects[f"x{n - 1}"])
    else: sc.link(D.objects.new(f"x{n}", None))
    runtime._tick_once(); T.datarec.tick(); T.L.tick_like("s")
T.tick(); ps._drain_packer(); T.go(0)
h = max(runtime.reg().all(), key=lambda h: len(h.entries))
from hindsight.core.types import SETTINGS
src = [e for e in h.entries if e.kind == runtime.DATA][-20:]
for e in h.entries:
    if e.step is not None: e.pack(ps._codec())
recs = [S._N.step_decode(S._plain(e.blob))[13] or b"" for e in src]
out("real steps", len(h.entries), "s", round(time.perf_counter() - t0), "a step's records", max(map(len, recs)), "bytes, ids", max(len(re.findall(rb'"[0-9a-f]{16}"', r)) for r in recs), "packed", max(len(e.blob) for e in src))
while len(h.entries) < steps:
    e = src[len(h.entries) % len(src)]; h.entries.append(Entry(blob=bytes(bytearray(e.blob)), meta=dict(e.meta)))
out("steps", len(h.entries), "objects", objs, "unused lights", sum(not l.users for l in D.lights), "MB", rss())
p = os.path.join(T.FOLDER, "m.blend"); inner = [0.0]
def saves(where, n=9):
    ts, ins = [], []; gc.collect(); m = rss()
    for _ in range(n):
        inner[0] = 0; t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=p); ts.append(round(time.perf_counter() - t, 3)); ins.append(round(inner[0], 3))
    gc.collect(); out(where, "| save s", ts, "median", sorted(ts)[n // 2], "| in it", ins, "| MB more", round(rss() - m, 1), "| file KB", os.path.getsize(p) >> 10)
nobody = lambda: (lambda a: (a.__setitem__(idmap.UID_PROP, "0123456789abcdef"), idmap.find("0123456789abcdef")))(D.armatures.new("Nobody"))
if hasattr(ps, "_hold_unused"):
    real = ps._hold_unused
    def timed(text): t = time.perf_counter(); real(text); inner[0] = time.perf_counter() - t
    ps._hold_unused = lambda text: None; saves("without it, warm up"); saves("without it")
    ps._hold_unused = timed; saves("slider at 0, with it")
    ps._hold_unused = lambda text: None; saves("without it")
    nobody(); ps._hold_unused = timed; saves("one no step names, first save", 1); saves("one no step names", 9); out("read", len(ps._READ)); ps.READ_S = 1e9; saves("reads all", 1); ps.READ_S = .004; saves("all read"); out("read", len(ps._READ), "named", len(ps._NAMED))
    ps._hold_unused = lambda text: None; saves("without it")
else: saves("warm up"); saves("slider at 0"); nobody(); saves("one no step names")
os._exit(0)
