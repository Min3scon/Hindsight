# ma8_p.py ROUNDS | prof : the price on ours, s1 (790981f7) and main (bd63d2a9), one after the other in one job; the smallest of the rounds
import os, subprocess, sys, tempfile, time
ME = os.path.abspath(__file__); K = (2, 10, 100)
if len(sys.argv) < 4:
    W = os.environ["HS_W"]; s1 = "790981f782032637f3778b679ef9eca016e9745c"; t1 = os.path.join(os.path.dirname(W), "t_s1"); T = tempfile.mkdtemp()
    for a in (("fetch", "-q", "--depth", "1", "origin", s1), ("worktree", "add", "-q", "--detach", t1, s1)): subprocess.run(["git", "-C", W, *a], check=True)
    trees = {"ours": (W, os.environ["HS_ENG"]), "s1": (t1, os.environ["HS_ENG"]), "main": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}
    prof = sys.argv[1] == "prof"; got, tab = {}, {}
    def go(name, mode):
        t, eng = trees[name]; e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED="5")
        r = subprocess.run([sys.executable, ME, mode, t, os.path.join(T, name)], env=e, capture_output=True, text=True, errors="replace")
        open(f"{os.environ['HS_OUT']}/{mode}_{name}.txt", "a").write(r.stdout + r.stderr)
        for l in r.stdout.splitlines():
            if l.startswith("T "): _, k, v = l.split(); got.setdefault(k, {}).setdefault(name, []).append(float(v))
            elif l.startswith("P\t"): _, k, f, n, o = l.split("\t"); tab.setdefault(k, {}).setdefault(f, {})[name] = (int(n), float(o))
            elif l.startswith("FILE"): print(name, mode, l[-60:], flush=True)
        if r.returncode or "Traceback" in r.stderr: print("ERR", name, mode, r.returncode, r.stderr[-300:], flush=True)
    for name in trees: go(name, "build")
    for i in range(1 if prof else int(sys.argv[1])):
        for name in list(trees)[i % 3:] + list(trees)[:i % 3]: go(name, "prof" if prof else "run")
    if prof:
        for k, d in tab.items():
            for f, x in sorted(d.items(), key=lambda t: -(t[1].get("ours", (0, 0))[1] - t[1].get("main", (0, 0))[1]))[:7]: print("DIFF", k, f, *(f"{w} {x[w]}" for w in x))
    else:
        for k, d in got.items():
            m = {w: min(v) for w, v in d.items()}; print("PRICE", k, "ours/s1", round(m["ours"] / m["s1"], 3), "ours/main", round(m["ours"] / m["main"], 3), {w: round(v * 1000, 2) for w, v in m.items()}, flush=True)
    sys.exit(0)
mode, tree, stem = sys.argv[1:4]; sys.path.insert(0, tree)
import bpy, hindsight, tests.harness as H, cProfile, pstats
from hindsight.bl import datarec, runtime, prefs
print("FILE", hindsight.__file__); assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(tree))
C, D = bpy.context, bpy.data
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick()
def active(o):
    if C.object and C.object.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.objects.active = o
def stroke(o, i): active(o); H.enter(o, "SCULPT"); H.fake_stroke(o, i, n=9); H.commit(o)
def many(first, k, name):
    for i in range(1, k): o = first.copy(); o.name = f"{name}_{i}"; o.location.x = i; C.collection.objects.link(o); yield o
if mode == "build":
    for kind in ("pairs", "share"):
        H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
        if kind == "pairs":
            a = H.make_mesh(200, name="P0"); obs = [a, *many(a, 2, "Q0")]
            for j in range(1, 250): b = a.copy(); b.data = a.data.copy(); b.name = f"P{j}"; b.location.y = j; C.collection.objects.link(b); obs += [b, *many(b, 2, f"Q{j}")]
        else:
            obs = []
            for k in K: a = H.make_mesh(200, name=f"S{k}"); obs += [a, *many(a, k, f"S{k}")]
        for o in D.objects: datarec.set_tracked(o, True)
        datarec.set_tracked(C.scene, True); datarec.finish_operation("start"); tick()
        for i, o in enumerate(obs): stroke(o, i + 1)
        if kind == "share":
            for k in K: stroke(D.objects[f"S{k}"], 900 + k)
        active(obs[0]); tick(); bpy.ops.wm.save_as_mainfile(filepath=f"{stem}_{kind}.blend"); print("STEPS", kind, sum(len(h.entries) for h in runtime.reg().all()))
    sys.stdout.flush(); os._exit(0)
def timed(name, fns, times=5):
    """fns: what is timed, each followed by the product's timer; the smallest of the times"""
    best, p = 9e9, cProfile.Profile() if mode == "prof" else None
    for _ in range(times):
        t = time.perf_counter()
        if p: p.enable()
        for f in fns: f()
        if p: p.disable()
        best = min(best, time.perf_counter() - t)
    print("T", name, best, flush=True)
    for (fn, _l, fu), (_c, nc, own, _cum, _r) in (pstats.Stats(p).stats.items() if p else ()):
        if own > .001: print("P", name, f"{os.path.basename(fn)}:{fu}", nc, round(own, 4), sep="\t")
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; G = lambda q: lambda: (runtime.goto(C, q), tick())
timed("open500", [lambda: (bpy.ops.wm.open_mainfile(filepath=stem + "_pairs.blend"), tick())], 3)
o = D.objects["P7"]; active(o); H.enter(o, "SCULPT"); i = [50]
def pre(): i[0] += 1; H.fake_stroke(o, i[0], n=9)
best = 9e9
for _ in range(7): pre(); t = time.perf_counter(); H.commit(o); tick(); best = min(best, time.perf_counter() - t)
print("T commit500", best)
if mode == "prof": timed("commit500", [pre, lambda: (H.commit(o), tick())])
active(o); tick(); C.scene.hindsight.use_global = True; n = runtime.scrub_info(C)["len"]
timed("global500_one_step", [G(n - 1), G(n)]); timed("global500_whole", [G(0), G(n)], 2)
C.scene.hindsight.use_global = False; n = runtime.scrub_info(C)["len"]; timed("own_in500_one_step", [G(n - 1), G(n)])
bpy.ops.wm.open_mainfile(filepath=stem + "_share.blend"); C.scene.hindsight.use_global = False; tick()
for k in K:
    active(D.objects[f"S{k}"]); tick(); n = runtime.scrub_info(C)["len"]
    timed(f"share{k}_last_step", [G(n - 1), G(n)]); timed(f"share{k}_all_steps", [G(0), G(n)], 3); G(0)(); print("FILE", k, "histories back:", sum(h.cursor < len(h.entries) for h in runtime.reg().all()), f"own steps {n}"); G(n)()
sys.stdout.flush(); os._exit(0)
