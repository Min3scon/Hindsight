"""lab part "SIZES WHICH": files of N objects by Blender 4.2/4.5/this one; base and new in turn, 7 times, each reading its own process.
WHICH: all | 0 (this Blender's own file) | 1 | 2 (older ones). RESULT lines: the middle and the fastest, ms."""
import os, statistics as S, subprocess, sys, time
T0, ME = time.time(), os.path.abspath(__file__)
def make(out, n):
    import tests.harness as H, bpy, hindsight
    from hindsight.bl import runtime, datarec
    from hindsight.core.types import SETTINGS
    C = bpy.context
    H.fresh(); SETTINGS.save_mode = "EMBED"; obs = [H.make_mesh(12, name=f"O{i}") for i in range(n)]
    ms = [bpy.data.materials.new(f"M{i}") for i in range(max(1, n // 10))]
    for m in ms: m.use_nodes = True
    for i, o in enumerate(obs): o.modifiers.new("Bevel", "BEVEL"); o.data.materials.append(ms[i % len(ms)])
    datarec.set_file_tracked(True); runtime.set_global(C, True); datarec.prime()
    for k in range(3):
        for o in obs: o.location.x += 1.5; o.show_name = k % 2 == 0; o.modifiers[0].width = 0.1 + k / 10
        for m in ms: m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (k / 3, .2, .2, 1)
        C.view_layer.update(); datarec.finish_operation("Move")
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True); print("MADE", bpy.app.version_string, n, len(runtime._groups(runtime._visible_uids())), flush=True)
def check(path):
    import tests.harness as H, bpy, hindsight
    from hindsight.bl import runtime, datarec
    C, ADD = bpy.context, []; s = getattr(datarec, "settle_other_blender", None)
    def timed():
        a = time.perf_counter(); s(); ADD.append(round((time.perf_counter() - a) * 1000, 2))
    if s: datarec.settle_other_blender = timed
    H.fresh(); bpy.ops.wm.open_mainfile(filepath=path); C.view_layer.update()
    def tick():
        try: runtime._tick_once()
        except Exception as e: print("TICK", repr(e)[:200])
        datarec.tick()
    def pos(): return len(runtime._groups(runtime._visible_uids()))
    def go(g, final=True):
        a = time.perf_counter(); runtime.goto(C, g, final); C.view_layer.update(); return (time.perf_counter() - a) * 1000
    def N(): return sum(len(h.entries) for h in runtime._REG.histories.values())
    tick(); e = pos(); t = []; n0 = N()
    how = os.environ.get('HOW', 'all')
    for g in {'all': (0, e, 0), 'first': (0,), 'later': (0, e)}[how]: t.append(go(g))     # (no look between the jumps: the merged line would cut its steps there)
    n = N()
    if how == 'first': t += [0, 0, 0, 0]
    else:
        go(e) if how == 'all' else t.append(0); d, m = 0, 20 if how == 'all' else 3
        for i in range(m): d += go(abs((i % (2 * e)) - e), False)
        t += [d / m, go(e)]
    print("T", *[round(x, 2) for x in t], "S", *ADD, "P", e, pos(), hindsight.__file__, "STEPS", n0, n, N(), flush=True)
if len(sys.argv) > 2 and sys.argv[1] in ("make", "check"):
    make(sys.argv[2], int(sys.argv[3])) if sys.argv[1] == "make" else check(sys.argv[2])
    sys.stdout.flush(); os._exit(0)
E = os.environ; W, B, OUT = E["HS_W"], E["HS_BASE"], E["HS_OUT"]
import shutil
for x in ('datarec', 'runtime'): shutil.copy(os.path.join(os.path.dirname(ME), f'ob9_{x}.txt'), os.path.join(W, 'hindsight', 'bl', x + '.py'))
print('RESULT settle in new', open(W + '/hindsight/bl/datarec.py').read().count('def settle_other_blender'), 'in base', open(B + '/hindsight/bl/datarec.py').read().count('def settle_other_blender'), flush=True)
def py(exe, tree, eng, *a):
    r = subprocess.run([exe, ME, *a], capture_output=True, text=True, env={**E, "PYTHONPATH": tree + os.pathsep + eng}, cwd=OUT)
    return r.stdout + r.stderr[-1500:]
def sh(*a):
    r = subprocess.run(a, capture_output=True, text=True)
    if r.returncode: print("SH", a[:4], (r.stdout + r.stderr)[-800:], flush=True)
me = ".".join(subprocess.run([sys.executable, "-c", "import bpy;print(bpy.app.version_string)"], capture_output=True, text=True).stdout.split()[0].split(".")[:2])
eligible = [me] + [v for v in ("4.5", "4.2") if tuple(map(int, v.split("."))) < tuple(map(int, me.split(".")))]
sizes, which = sys.argv[1].split(","), sys.argv[2]
os.environ['HOW'] = E['HOW'] = sys.argv[3] if len(sys.argv) > 3 else 'all'
vs = [me if which == 'self' else which]
print("RESULT this Blender", me, "files of", vs, flush=True)
if any(v != me for v in vs): sh(sys.executable, "-m", "pip", "install", "-q", "uv")
files = []
for v in vs:
    exe = sys.executable
    if v != me:
        d = os.path.abspath("old" + v); exe = d + "/bin/python"
        sh(sys.executable, "-m", "uv", "venv", "-q", "--seed", "-p", "3.11", d); sh(exe, "-m", "pip", "install", "-q", f"bpy=={v}.*")
        sh(exe, W + "/tools/ci/install_deps.py", "--python", exe)
    for n in sizes:
        f = os.path.abspath(f"f{v}_{n}.blend"); o = py(exe, B, E["HS_BASE_ENG"], "make", f, n); print([l for l in o.splitlines() if l.startswith("MADE")] or o[-1500:], flush=True)
        files.append((v, n, f))
R = {}
for i in range(5):
    for v, n, f in files:
        for tag, tree, eng in (("base", B, E["HS_BASE_ENG"]), ("new", W, E["HS_ENG"]))[::1 if i % 2 else -1]:
            if time.time() - T0 > 1380: continue
            o = py(sys.executable, tree, eng, "check", f); l = [x for x in o.splitlines() if x.startswith("T ")]
            if not l or not l[0].split(" P ")[1].split()[2].startswith(tree) or "TICK" in o: print("BAD", tag, v, n, o[-1500:], flush=True)
            if l: print(i, tag, v, n, l[0], flush=True); R.setdefault((v, n, tag), []).append(l[0].split(" P ")[0][2:])
for (v, n, tag), ls in sorted(R.items()):
    a = [[float(x) for x in l.split(" S")[0].split()] for l in ls]; s = [[float(x) for x in l.split(" S")[1].split()] for l in ls]
    f = lambda rows, g: [round(g(c), 1) for c in zip(*rows)]
    print(f"RESULT {me} opens {v} {n} {tag} n={len(ls)} [back1 forward back2 frame let-go] middle", f(a, S.median), "fastest", f(a, min), "settle middle", f(s, S.median), flush=True)
print("RESULT END", round(time.time() - T0), "s", flush=True)
