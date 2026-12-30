# ms7.py MODE ARGS : measurements and plays of mesh-suite7, each in a process of its own without any wrapper round the product
#  drop N ROUNDS | prof N | commit OBJECTS ROUNDS | plain FILE SEED,SEED | act | play LO HI GLOB
import os, re, subprocess, sys, time
W, BASE, OUT = os.environ.get("HS_W"), os.environ.get("HS_BASE"), os.environ.get("HS_OUT")
HERE = os.path.dirname(os.path.abspath(__file__))
OLD = "            [*(e.of for e in h.entries[was:]), *(st.mesh_id"
NEW = '            [*(u for e in h.entries[was:] for u in (e.of, *((e.meta.get("extra") or {}).get("bodies") or ()))), *(st.mesh_id'


def child(which, *a, seed="1", cmd=None):
    t, eng = (BASE, os.environ["HS_BASE_ENG"]) if which == "base" else (W, os.environ["HS_ENG"])
    e = dict(os.environ, M7_IN=which, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", PYTHONHASHSEED=seed)
    r = subprocess.run(cmd(t) if cmd else [sys.executable, os.path.abspath(__file__), *map(str, a)], env=e, cwd=t, capture_output=True, text=True, errors="replace")
    s = r.stdout + r.stderr
    open(f"{OUT}/{which}-{'-'.join(map(str, a))}-{seed}.txt".replace(",", "_"), "a", encoding="utf-8").write(s)
    return r.returncode, s.splitlines()


def outer(mode, *a):
    if mode in ("drop", "commit"):
        got = {}
        for n in range(int(a[1])):
            for w in (("ours", "base"), ("base", "ours"))[n % 2]:
                rc, ls = child(w, mode, a[0])
                for l in ls:
                    if l.startswith("T "):
                        _, k, v = l.split(); got.setdefault(k, {}).setdefault(w, []).append(float(v))
                    elif l.startswith("FILE") and n == 0 or "Error" in l: print(w, l[:200])
        for k, d in got.items():
            m = {w: sorted(v)[len(v) // 2] for w, v in d.items()}
            print("RATIO", mode, a[0], k, round(m["ours"] / m["base"], 3) if len(m) == 2 else None, d, flush=True)
    elif mode == "prof":
        tab = {}
        for w in ("ours", "base"):
            for l in child(w, mode, a[0])[1]:
                if l.startswith("P\t"):
                    _, part, f, n, own, cum = l.split("\t"); tab.setdefault(part, {}).setdefault(f, {})[w] = (int(n), float(own), float(cum))
        for part, d in tab.items():
            z = (0, 0., 0.)
            for i, name in ((1, "OWN"), (2, "CUM")):
                for f, x in sorted(d.items(), key=lambda t: -abs(t[1].get("ours", z)[i] - t[1].get("base", z)[i]))[:16]:
                    print("DIFF", part, name, f, "ours", x.get("ours"), "base", x.get("base"))
    elif mode == "plain":
        for seed in a[1].split(","):
            for w in ("ours", "base"):
                rc, ls = child(w, a[0], seed=seed, cmd=lambda t: [sys.executable, "-u", f"{t}/tests/{a[0]}.py"])
                n = [sum(l.startswith(k) for l in ls) for k in ("PASS", "FAIL ", "SKIP")]
                print("WHOLE", w, a[0], "seed", seed, "rc", rc, "pass fail skip", n, [l[:90] for l in ls if l.startswith("FAIL ")], flush=True)
                for l in [l for l in ls if re.match(r"\w*(Error|Exception)\b", l)][:6]: print("  E", l[:260])
    elif mode == "act":
        subprocess.run(["git", "-C", W, "apply", "--include=tests/*", HERE + "/held.patch"], check=True)
        for l in child("ours", "act")[1]:
            if l.startswith("A "): print(l[:700])
    elif mode == "play":
        rt = W + "/hindsight/bl/runtime.py"; s = open(rt, encoding="utf-8").read(); assert s.count(OLD) == 1
        for w in ("ours", "line", "base"):
            open(rt, "w", encoding="utf-8", newline="\n").write(s.replace(OLD, NEW) if w == "line" else s)
            ls = [l for l in child(w, mode, *a)[1] if l.startswith(("W ", "END", "FILE")) or re.match(r"\w*Error", l)]
            for l in ls[:14] + ls[-1:]: print("PLAY", w, l[:420])


def inner(mode, *a):
    import hindsight
    print("FILE", hindsight.__file__)
    import bpy
    C = bpy.context
    if mode == "act":
        import runpy, traceback, tests.runner as R
        def only(fn):
            if "names_a_mesh" in fn.__name__:
                try: fn(); print("A PASS")
                except Exception:
                    for l in traceback.format_exc().splitlines(): print("A", l)
        R.run = only; sys.argv = [W + "/tests/test_bl_back_place.py"]; runpy.run_path(sys.argv[0], run_name="__main__"); return
    import tests.harness as H
    from hindsight.bl import datarec, prefs, runtime
    from hindsight.core import globaltl
    from tests import t1_gate_lib as L

    def tick():
        runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()
    if mode in ("drop", "prof"):
        import cProfile, pstats
        import numpy as np, tests.test_bl_never_drop as ND
        from hindsight.core.types import SETTINGS
        n = int(a[0]); t = time.perf_counter()

        def timed(name, f):
            p = cProfile.Profile() if mode == "prof" else None
            t = time.perf_counter()
            if p: p.enable()
            f()
            if p: p.disable()
            print("T", name, round(time.perf_counter() - t, 3), flush=True)
            for (fn, _l, fu), (_c, nc, own, cum, _r) in (pstats.Stats(p).stats.items() if p else ()):
                if own > .02 or cum > .2: print("P", name, f"{os.path.basename(fn)}:{fu}", nc, round(own, 2), round(cum, 2), sep="\t")
        path, pr = ND.start_child(n); pr.wait(1500)
        print("T record", round(time.perf_counter() - t, 3))
        z = np.load(path + ".npz")
        truth = [(*map(int, p), x, y) for p, x, y in zip(z["pos"], z["a"], z["b"])]
        H.fresh(); H.beta2_limits(); prefs.FORCE["record_scope"] = "SCULPT"; SETTINGS.crash_recovery = "INTERRUPTED"
        timed("recover", lambda: bpy.ops.wm.open_mainfile(filepath=path))
        timed("walk", lambda: ND.check(truth, z["sums"].tolist(), n, "after the kill"))
        timed("save", lambda: bpy.ops.wm.save_as_mainfile(filepath=path + "2.blend"))
        for _ in range(1 if mode == "prof" else 3): timed("open", lambda: bpy.ops.wm.open_mainfile(filepath=path + "2.blend"))
    elif mode == "commit":
        H.fresh(); first = H.make_mesh(200, name="O0")
        for i in range(1, int(a[0])):
            o = first.copy(); o.data = first.data.copy(); o.name = f"O{i}"; o.location.x = i; C.scene.collection.objects.link(o)
        C.view_layer.update(); C.view_layer.objects.active = first
        t = time.perf_counter(); L.track_all(); tick(); print("T start", round(time.perf_counter() - t, 3))
        com, tik, mov = [], [], []
        for k in range(25):
            first.data.vertices[k].co.x += .5; first.data.update()
            t = time.perf_counter(); assert runtime.commit(first, full=True) is not None; com.append(time.perf_counter() - t)
            t = time.perf_counter(); tick(); tik.append(time.perf_counter() - t)
            first.location.y += 1
            t = time.perf_counter(); tick(); mov.append(time.perf_counter() - t)
        for k, v in (("commit_ms", com), ("tick_ms", tik), ("move_ms", mov)): print("T", k, round(sorted(v)[len(v) // 2] * 1000, 3))
    elif mode == "play":
        import random
        glob = a[2] == "1"; bad = steps = 0
        for seed in range(int(a[0]), int(a[1]) + 1):
            r = random.Random(seed); log = []
            H.fresh(); C.scene.hindsight.use_global = glob
            for k, x in ((300, "A"), (400, "B"), (500, "C")): H.make_mesh(k, name=x)
            O = bpy.data.objects; C.view_layer.objects.active = O["B"]
            ms = {x: O[x].data.name for x in "ABC"}; L.track_all(); bpy.ops.ed.undo_push(message="start"); tick()
            for m in ms.values(): bpy.data.meshes[m].use_fake_user = True
            tick()
            now = lambda: tuple((x, len(O[x].data.vertices), round(O[x].data.vertices[0].co.x, 2)) for x in "ABC")
            h = lambda: runtime.history_of(O["B"])
            es = lambda: [e for g in runtime.reg().all() for e in g.entries] if glob else list(h().entries)
            ids = lambda: [(e.meta.get("seq"), e.kind, e.target) for e in es()]
            size = lambda: globaltl.global_length(runtime.reg()) if glob else len(h().entries)
            O["B"].location.y = .5; tick(); truth = {size(): now()}

            def go(p):
                runtime.global_goto(C, p) if glob else runtime._goto_history(h(), p, True); tick()

            def look(p, why):
                was = ids(); go(p)
                if now() != truth[p]: return f"SHAPE {why} at {p}: {now()} want {truth[p]}"
                if ids() != was: return f"STEPS {why} at {p}: {len(was)} -> {len(ids())}"
            err = None
            for k in range(9):
                if r.random() < .5 and len(truth) > 1:
                    p = r.choice(sorted(truth)); log.append(f"to{p}"); err = look(p, "jump")
                    if err: break
                before, n0 = now(), size(); act = r.choice("ABCssm")
                if act in "ABC":
                    me = bpy.data.meshes.get(ms[act])
                    if me is None or me == O["B"].data: act = "s"
                    else: O["B"].data = me
                if act == "s":
                    me = O["B"].data; me.vertices[0].co.x += k + 1; me.update(); runtime.commit(O["B"], full=True)
                elif act == "m": O["B"].location.y += 1
                tick(); log.append(act)
                if size() <= n0: err = f"STEPS no step for {act}: {n0} -> {size()}"; break
                if size() - n0 > 1: truth[size() - 1] = before
                truth[size()] = now()
                if size() == n0 + 1 and log[-2:-1] and log[-2].startswith("to") and int(log[-2][2:]) != n0: err = f"STEPS no Back: {n0} -> {size()}"; break
            if not err:
                ps = sorted(truth) * 2; r.shuffle(ps)
                for p in ps:
                    if err := look(p, "end"): break
            steps += size()
            if err: bad += 1; print("W", seed, " ".join(log), "|", err)
        print("END play glob", glob, "seeds", a[0], a[1], "bad", bad, "steps", steps)
    H.finish() if mode == "never" else (sys.stdout.flush(), os._exit(0))


inner(*sys.argv[1:]) if "M7_IN" in os.environ else outer(*sys.argv[1:])
