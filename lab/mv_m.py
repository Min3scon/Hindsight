# mv_m.py TREE(ours|main) SAVER MODE : a file saved by Blender SAVER, opened in this job's Blender. MODE: keep (the private record is there),
# copy (it is not), or an edit made in SAVER's Blender without Hindsight in between: color, light, move, node (+ "copy": color,copy)
import os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1] != "in":
    tree, saver, mode = sys.argv[1:4]
    t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if tree == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
    py = sys.executable
    if saver != "same":
        v = tempfile.mkdtemp() + "/v"; py = v + "/bin/python"
        for c in ([sys.executable, "-m", "pip", "install", "-q", "uv"], [sys.executable, "-m", "uv", "venv", "-q", "--seed", "--python", "3.13" if saver >= "5.1" else "3.11", v],
                  [py, "-m", "pip", "install", "-q", "bpy==" + saver + ("" if saver.count(".") == 2 else ".*")], [py, t + "/tools/ci/install_deps.py", "--python", py]):
            r = subprocess.run(c, capture_output=True, text=True)
            if r.returncode: print("ML SETUP FAILED", c[-3:], (r.stdout + r.stderr)[-400:]); sys.exit(1)
    d = tempfile.mkdtemp(); f = d + "/scene.blend"
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp(), TMPDIR=tempfile.mkdtemp(), HS_TEST_TMP_OWNER="1")
    def go(p, *a):
        r = subprocess.run([p, os.path.abspath(__file__), "in", *a], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=900)
        for l in (r.stdout + r.stderr).splitlines():
            if l.startswith("ML") or "Error" in l: print(l[:int(os.environ.get("MV_W", "1500"))], flush=True)
        if not any(l.startswith("ML") for l in r.stdout.splitlines()): print("ML NOTHING", a[:1], r.returncode, (r.stdout + r.stderr)[-600:])
    print("ML ====", tree, saver, mode)
    go(py, "make", f)
    for m in mode.split(","):
        if m in ("color", "light", "move", "node"): go(py, "edit", f, m)
    shutil.copy2(f, os.environ["HS_OUT"] + "/scene.blend")
    if "copy" in mode:
        os.makedirs(d + "/other"); shutil.copy2(f, d + "/other/scene.blend"); f = d + "/other/scene.blend"
    go(sys.executable, "look", f)
    sys.exit(0)
act, blend = sys.argv[2:4]
import bpy
if act == "edit":       # Blender without Hindsight
    bpy.ops.wm.open_mainfile(filepath=blend); D = bpy.data
    if sys.argv[4] == "color": D.materials["Paint"].diffuse_color = (0.1, 0.9, 0.2, 1)
    if sys.argv[4] == "light": D.lights["Its light"].energy = 77.0
    if sys.argv[4] == "move": D.objects["O"].location.z = 5.0
    if sys.argv[4] == "node": next(n for n in D.materials["Paint"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"].default_value = 0.11
    bpy.ops.wm.save_mainfile(filepath=blend); print("ML EDIT", sys.argv[4]); os._exit(0)
sys.path.insert(0, os.getcwd())
import tests.harness as H
from hindsight.bl import runtime, datarec, prefs, persistence
from hindsight.core.history import History
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
def tick():
    for _ in range(2): bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
if act == "make":
    sys.argv = [sys.argv[0], "--", blend]; sys.path.insert(0, HERE)
    import mv_make
    mv_make.make(blend, tick)
    print("ML MADE", bpy.app.version_string, "steps", sum(len(h.entries) for h in runtime.reg().all()), "journal", os.path.exists(persistence.journal_path(blend))); H.finish() if hasattr(H, "finish") else None; os._exit(0)
def deep(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict): return [x for k in {**a, **b} for x in ([at + "/" + str(k)[-34:] + (" new" if k in b else " gone")] if k not in a or k not in b else deep(a[k], b[k], at + "/" + str(k)[-34:]))]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b): return [x for i, (p, q) in enumerate(zip(a, b)) for x in deep(p, q, at + "[%d]" % i)]
    return [] if repr(a) == repr(b) else ["%s %s>%s" % (at, repr(a)[:30], repr(b)[:30])]
MADE = []
import builtins
REST = {}
def TR(what, name, d, *more):
    for k, v in d.items():
        for x in deep(*v): REST.setdefault(what, {}).setdefault(str(k[1]).split(":")[0] + x[:110], 0)
builtins.TR = TR
def push(self, *a, _f=History.push, **k): r = _f(self, *a, **k); MADE.append((self, self.entries[-1])); return r
History.push = push
def say(tag):
    kinds, who = {}, []
    for h, e in MADE:
        if str(e.meta.get("label")).startswith("Back to"): continue
        i = h.entries.index(e) if e in h.entries else None
        s = h.step(i) if i is not None else None
        who.append(str(e.meta.get("label"))[:26])
        for r in (getattr(s, "records", None) or [s]) if s is not None else []:
            for k, c in (getattr(r, "changes", None) or {}).items():
                for x in deep(*c) if all(type(z) is dict for z in c) else ["%s>%s" % tuple(repr(z)[:25] for z in c)]: kinds.setdefault(str(k)[:40], {}).setdefault(x, 0)
    print("ML", tag, bpy.app.version_string[:5], "file", ".".join(map(str, bpy.data.version[:2])), "made", len(MADE), who[:4], " ; ".join("%s: %s" % (k, ", ".join(list(v)[:14])) for k, v in kinds.items())); MADE.clear()
    for q, v in REST.items(): print("ML REST", tag[:6], q, len(v), " | ".join(list(v)[:26]))
    REST.clear()
j = persistence.journal_path(blend)
print("ML record there", os.path.exists(j), "product", runtime.__file__.split("/")[-4])
bpy.ops.wm.open_mainfile(filepath=blend); bpy.context.scene.hindsight.use_global = True; tick()
if bpy.data.filepath != blend: print("ML NOT OPENED")
say("OPEN")
def state(): return sorted((h.uid, e.seq, str(e.meta.get("label"))) for h in runtime.reg().all() for e in h.entries)
for w in (1, 2):
    held = state(); info = runtime.scrub_info(bpy.context); n = info["len"] if info else 0
    for q in [*range(n, -1, -1), *range(n + 1)]: runtime.goto(bpy.context, q); tick()
    say("WALK %d of %d places, lost %d" % (w, n, len([x for x in held if x not in state()])))
if os.environ.get("DRV"):
    vals = []
    for w in (1, 2):
        for q in [*range(n, -1, -1), *range(n + 1)]:
            runtime.goto(bpy.context, q); tick()
            if bpy.data.objects.get("Sun") and round(bpy.data.objects["Sun"].location.x) == 5:
                r = next(x for x in bpy.data.materials["Paint"].node_tree.nodes if x.type == "BSDF_PRINCIPLED").inputs["Roughness"].default_value
                vals.append((q, round(r, 3), round(bpy.data.lights["Its light"].energy, 1)))
    print("ML DRV of", n, sorted(set(vals)))
for x in getattr(runtime, "load_notes", [])[:3]: print("ML NOTE", str(x)[:200])
os._exit(0)
