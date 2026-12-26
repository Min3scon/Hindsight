"""b817_mem.py [STEPS OBJECTS KIND]: builds the history once, then saves it with each way of _hold_unused."""
import sys, os, time, re, gc, importlib.util
W = os.environ["HS_W"]; sys.path.insert(0, W)
steps, objs, kind = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]; sys.argv = sys.argv[:1]
import bpy
import tests.harness as H
sp = importlib.util.spec_from_file_location("T817", W + "/tests/test_bl_kinds_saved.py")
T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import persistence as ps, runtime, idmap
from hindsight.core import step as S
D, C = bpy.data, bpy.context
V = bpy.app.version_string[:3]
def rss(k="VmRSS"): return int(re.search(k + r":\s+(\d+)", open("/proc/self/status").read())[1]) // 1024
def out(*a): print("RESULT", V, kind, *a, flush=True)
low, top, was = T.begin("armature")
t0 = time.perf_counter()
sc = C.scene.collection.objects
mk = lambda i: sc.link(D.objects.new(f"o{i}", D.lights.new(f"l{i}", "POINT") if i % 2 else None))
for i in range(objs): mk(i)
T.tick(); T.L.tick_like("All"); T.tick()
n = 0
while T.length() < steps and time.perf_counter() - t0 < 1300:
    if kind == "lists":                       # every step names every object of the collection
        if n % 2: D.objects.remove(D.objects[f"x{n - 1}"])
        else: sc.link(D.objects.new(f"x{n}", None))
    else: D.objects[f"o{n % objs}"].location.x += 1
    n += 1
    runtime._tick_once(); T.datarec.tick(); T.L.tick_like("s")
    if n in (50, 500): out("built", n, "steps", T.length(), "s", round(time.perf_counter() - t0, 1), "MB", rss())
T.tick(); ps._drain_packer()
out("steps", T.length(), "objects", len(D.objects), "built in s", round(time.perf_counter() - t0), "MB", rss())
es = [e for h in runtime.reg().all() for e in h.entries if e.kind == runtime.DATA]
one = max((S._N.step_decode(S._plain(e.blob))[13] or b"" for e in es[-3:]), key=len)
out("entries", len(es), "raw", sum(e.step is not None for e in es), "bytes of one's records", len(one), "ids", len(re.findall(rb'"[0-9a-f]{16}"', one)))

def names(e, left):            # the ones of left in it, nothing kept
    if e.step is not None: return S.ids_in(e) & left.keys()
    b = S._plain(e.blob); r = S._N.step_info(b)
    if r[0] != 1 and not r[-1]: return set()
    return left.keys() & {u.decode() for u in re.findall(rb'"([0-9a-f]{16})"', S._N.step_decode(b)[13] or b"")}
def split(e, left):
    if e.step is not None: return S.ids_in(e) & left.keys()
    b = S._plain(e.blob); r = S._N.step_info(b)
    if r[0] != 1 and not r[-1]: return set()
    return {u.decode() for u in LB[0].intersection((S._N.step_decode(b)[13] or b"").split(b'"'))}
LB = [None]; ASKED = set(); KEEP = {}
def cached(e, left):
    if left.keys() - ASKED: ASKED.update(left); KEEP.clear(); LB[0] = {u.encode() for u in ASKED}
    if e not in KEEP: KEEP[e] = split(e, left) or None
    return (KEEP[e] or set()) & left.keys()
def hold(find):
    def run(text):
        from hindsight.bl.adapters import loose
        text.pop(ps.KEPT_PROP, None)
        colls = {*loose._DATA_COLLS, "grease_pencils", "grease_pencils_v3"} - {"meshes", "volumes"}
        left = {u: d for c in colls for d in getattr(D, c, ()) if not d.users and d.library is None and (u := idmap.uid_of(d)) and idmap.find(u) == d}
        LB[0] = {u.encode() for u in left}; need = {}; run.left = len(left)
        for e in (e for h in runtime.reg().all() for e in reversed(h.entries) if e.kind == runtime.DATA):
            if not left: break
            need.update((u, left.pop(u)) for u in find(e, left))
        run.need = len(need)
        if need: text[ps.KEPT_PROP] = need
    return run
if hasattr(ps, "_hold_unused"):
    real = ps._hold_unused
    ways = {"line": lambda text: None, "now": real, "plain": hold(names), "split": hold(split), "asked": hold(cached), "line again": lambda text: None}
else: ways = {"base": None}
p = os.path.join(T.FOLDER, "m.blend")
def saves(where):
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.save_as_mainfile(filepath=p)
    for name, f in ways.items():
        inner = [0.0]
        if f:
            def timed(text, f=f):
                t = time.perf_counter(); f(text); inner[0] = time.perf_counter() - t
            ps._hold_unused = timed
        gc.collect(); m = rss(); ts, ins = [], []
        for _ in range(4):
            t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=p); ts.append(round(time.perf_counter() - t, 3)); ins.append(round(inner[0], 3))
        gc.collect()
        out(where, "|", name, "| save s", ts, "| in it", ins, "| MB more", rss() - m, "peak", rss("VmHWM"), "| left, need", getattr(f, "left", "-"), getattr(f, "need", "-"), "| MB of file", os.path.getsize(p) >> 20)
        if name == "now" and hasattr(ps, "_IDS"): out("   ids kept now", sum(map(len, ps._IDS.values()))); ps._IDS.clear(); gc.collect()
if os.environ.get("ONLY") != "0":
    a = D.armatures.new("Nobody"); a[idmap.UID_PROP] = "0123456789abcdef"; idmap.find("0123456789abcdef")
    saves("one no step names")
    D.armatures.remove(a)
T.go(0); out("at 0: steps", T.length(), "unused lights", sum(not l.users for l in D.lights))
saves("slider at 0")
H.finish()
