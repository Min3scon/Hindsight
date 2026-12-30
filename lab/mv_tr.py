# mv_tr.py driver|keyed : the red plays with what datarec.write saw, swallowed and what looked at it later (needs TRACE=1 before mv_v)
import builtins, os, sys, tempfile
W = os.environ["HS_W"]; os.environ.setdefault("BROWSER", "true"); os.environ["BLENDER_USER_RESOURCES"] = tempfile.mkdtemp()
sys.path[:0] = [W, W + "/tests"]; os.chdir(W)
import bpy
BUF = []
def deep(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict): return [x for k in {**a, **b} for x in ([at + "/" + str(k)[-30:] + (" new" if k in b else " gone")] if k not in a or k not in b else deep(a[k], b[k], at + "/" + str(k)[-30:]))]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b): return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, at + "[%d]" % i)]
    return [] if repr(a) == repr(b) else ["%s %s > %s" % (at, repr(a)[:70], repr(b)[:70])]
def TR(what, name, d, *more): BUF.append("%s [%s] %s %s" % (what, name, "; ".join("%s:%s: %s" % (*k, ", ".join(deep(*v)[:4])) for k, v in d.items()), " ".join(str(m)[:160] for m in more)))
builtins.TR = TR
from hindsight.bl import adapters, datarec, runtime
from hindsight.core.history import History
def push(self, *a, _f=History.push, **k):
    r = _f(self, *a, **k); s = self.step(len(self.entries) - 1)
    for q in getattr(s, "records", None) or [s]:
        TR("PUSH " + str(self.entries[-1].meta.get("label")), str(getattr(q, "adapter", ""))[:20], {("", str(p)): c for p, c in (getattr(q, "changes", None) or {}).items()})
    return r
History.push = push
kd = adapters.keyed
def tc(idb, uid, values, new, _f=kd.take_curves):
    was = dict(values); r = _f(idb, uid, values, new)
    TR("take_curves", idb.name, {k: (was.get(k), values.get(k)) for k in {**was, **values} if repr(was.get(k)) != repr(values.get(k))}); return r
kd.take_curves = tc
def show(tag):
    print("ML ==", tag)
    for l in BUF[:40]: print("ML  ", l[:900])
if sys.argv[1] == "driver":
    import tests.test_bl_driver_back as T
    shown = []
    def look(self, k, when="", _f=T.Session.look):
        BUF.clear(); n = len(self.wrong); _f(self, k, when)
        if len(self.wrong) > n and len(shown) < 3: shown.append(1); print("ML WRONG", self.name, str(self.wrong[-1])[:600]); show("look %d" % k)
    T.Session.look = look
    for name in T.TARGETS:
        s = T.Session(name, True); T.source_goes(s); s.walk(); print("ML ROW", bpy.app.version_string[:5], name, "wrong", len(s.wrong), [w[:60] for w in s.wrong[:4]], flush=True)
else:
    import tests.test_bl_keyed_number as T
    def go(*a, _f=T.go): BUF.clear(); return _f(*a)
    T.go = go
    f = T.test_the_place_before_a_key_at_another_frame_shows_the_curve
    try: f(); print("ML KEYED green", bpy.app.version_string[:5])
    except AssertionError as e: print("ML KEYED red", bpy.app.version_string[:5], str(e)[:200])
    show("after go")
sys.stdout.flush(); os._exit(0)
