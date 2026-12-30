# ml_o.py TREE(ours|main) FILE... : opens files of tests/fixtures with Everything; one short line for each step that opening made
import os, shutil, subprocess, sys, tempfile
if sys.argv[1] != "in":
    t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
    for f in sys.argv[2:]:
        d = tempfile.mkdtemp() + "/f"; src = os.environ["HS_W"] + "/tests/fixtures/" + f; shutil.copytree(os.path.dirname(src), d)
        e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", t, d + "/" + os.path.basename(f)], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=600)
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith("ML") or "Error" in l: print(l[:700], "" if l.startswith("ML O") else f, flush=True)
    sys.exit(0)
sys.path.insert(0, sys.argv[2])
import bpy, tests.harness as H
from hindsight.bl import runtime, datarec, prefs
from hindsight.core.history import History
def deep(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict): return [x for k in {**a, **b} for x in ([at + "/" + str(k)[-34:] + (" new" if k in b else " gone")] if k not in a or k not in b else deep(a[k], b[k], at + "/" + str(k)[-34:]))]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b): return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, at + "[%d]" % i)]
    return [] if repr(a) == repr(b) else ["%s %s>%s" % (at, repr(a)[:30], repr(b)[:30])]
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; MADE = []
def push(self, *a, _f=History.push, **k): r = _f(self, *a, **k); MADE.append((self, self.entries[-1])); return r
History.push = push
bpy.ops.wm.open_mainfile(filepath=sys.argv[3])
def tick():
    for _ in range(2): bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
def say(tag):
    kinds = {}
    for h, e in MADE:
        i = h.entries.index(e) if e in h.entries else None
        for r in (getattr(h.step(i), "records", None) or [h.step(i)]) if i is not None else []:
            for k, c in (getattr(r, "changes", None) or {}).items():
                for x in deep(*c) if all(type(z) is dict for z in c) else ["%s>%s" % tuple(repr(z)[:25] for z in c)]: kinds.setdefault(str(k)[:30], {}).setdefault(x, 0)
    print("ML", tag, bpy.app.version_string[:3], "file", ".".join(map(str, bpy.data.version[:2])), "/".join(sys.argv[3].split("/")[-2:]), "made", len(MADE), " ; ".join("%s: %s" % (k, ", ".join(list(v)[:9])) for k, v in kinds.items())); MADE.clear()
tick(); say("OPEN")
info = runtime.scrub_info(bpy.context); n = info["len"] if info else 0
for q in [*range(n, -1, -1), *range(n + 1)]: runtime.goto(bpy.context, q); tick()
say("WALK")
