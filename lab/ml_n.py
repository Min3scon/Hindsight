# ml_n.py CASE... : opens a fixture of two_lists with Everything; prints whole each row that opening or the slider makes, and who made it
import os, subprocess, sys, tempfile
W = os.environ.get("HS_W", "")
if sys.argv[1] != "in":
    for c in sys.argv[1:]:
        e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ["HS_ENG"], BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", c], env=e, cwd=W, capture_output=True, text=True, errors="replace", timeout=900)
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith("ML") or "Error" in l: print(l[:3000], flush=True)
        print("ML END", c, r.returncode, flush=True)
    sys.exit(0)
import importlib.util, traceback
sys.path.insert(0, W)
s = importlib.util.spec_from_file_location("two", W + "/tests/test_bl_two_lists.py"); two = importlib.util.module_from_spec(s); s.loader.exec_module(two)
import bpy
from hindsight.bl import runtime, datarec
from hindsight.core.history import History
def deep(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in list(a) + [k for k in b if k not in a] for x in ([(at + "/" + str(k)[:60], str(a.get(k, "-"))[:200], str(b.get(k, "-"))[:200])] if k not in a or k not in b else deep(a[k], b[k], at + "/" + str(k)[:60]))]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b): return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, at + "[%d]" % i)]
    try: same = bool(a == b)
    except Exception: same = repr(a) == repr(b)
    return [] if same and type(a) is type(b) else [(at, repr(a)[:200], repr(b)[:200])]
ALL = os.environ.get("ALLROWS")
def told(h, i, tag):
    e = h.entries[i]; who = [o.name for o in bpy.data.objects if runtime.obj_uid(o) in h.members]; out = []
    try:
        for r in getattr(h.step(i), "records", None) or [h.step(i)]:
            ch = getattr(r, "changes", None)
            out += ["%s: %s" % (k, deep(c[0], c[1])[:10]) for k, c in ch.items()] if isinstance(ch, dict) else [type(r).__name__]
    except Exception as x: out.append(repr(x)[:200])
    print("ML ROW", tag, who, "seq", e.seq, e.kind, repr(e.meta.get("label")), "place", i, "of", len(h.entries), "|", " ; ".join(out)[:2600].replace("\n", " "), flush=True)
def push(self, *a, _f=History.push, **k):
    r = _f(self, *a, **k)
    if WATCH: print("ML MADE BY", " < ".join("%s:%s" % (f.name, f.lineno) for f in reversed(traceback.extract_stack(limit=12)[:-1])), flush=True)
    return r
History.push = push
WATCH = []
seen = set()
def news(tag):
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) not in seen:
                seen.add((h.uid, e.seq))
                if tag: told(h, i, tag)
case = sys.argv[2]
print("ML START", case, bpy.app.version_string)
WATCH.append(1)
blend, want = two.opened(case, "EVERYTHING")
old = {(x[0], x[1]) for x in want["steps"]}
for h in runtime.reg().all():
    for i, e in enumerate(h.entries):
        if ALL: told(h, i, "ALL")
        seen.add((h.uid, e.seq))
        if (h.uid, e.seq) not in old: told(h, i, "OPENING")
n = runtime.scrub_info(bpy.context)["len"]
print("ML LEN", n, "file", len(want["steps"]))
for q in [*range(n, -1, -1), *range(n + 1)]:
    c = len(seen)
    runtime.goto(bpy.context, q); two.tick(); datarec.tick(); two.tick()
    news("AT %d" % q)
    held = {(h.uid, e.seq) for h in runtime.reg().all() for e in h.entries}
    if held != seen: print("ML CUT at", q, sorted(seen - held)); seen &= held
    print("ML AT", q, "pos", runtime.scrub_info(bpy.context)["pos"], " ".join("%s:%s:%s" % (o.name, o.data.name, round(o.location.x, 2)) for o in bpy.context.scene.objects))
