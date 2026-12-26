"""The price of guard-on beside its base. python g5_price.py [CASE ...]; child: g5_price.py --child CASE.
Every case in its own process, the two trees in turn, the order swapped each round, five rounds, the middle one."""
import json, os, statistics, subprocess, sys, time

CASES = ("idle", "commit", "fail_none", "fail_rna", "fail_zero", "fail_commit", "fail_bigzero", "fail_big")
N = int(os.environ.get("G5_N", 1000))
PTS = int(os.environ.get("G5_PTS", 400000))
SECS = float(os.environ.get("G5_SECS", 12))
WARM = float(os.environ.get("G5_WARM", 14))


def child(case):
    wt = os.environ.get("G5_TREE") or os.environ["HS_W"]
    sys.path.insert(0, wt)
    os.chdir(wt)
    from unittest import mock
    import bpy
    import tests.harness as H
    from hindsight.bl import adapters, datarec, guard, prefs, runtime
    pc = time.perf_counter

    def boom(*_a, **_k):
        raise RuntimeError("planted")

    def many():
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        obs = []
        for i in range(N):
            me = bpy.data.meshes.new(f"M{i}")
            me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
            ob = bpy.data.objects.new(f"O{i:04}", me)
            ob.location = i % 40, i // 40, 0
            bpy.context.collection.objects.link(ob)
            obs.append(ob)
        bpy.context.view_layer.objects.active = obs[0]
        bpy.context.view_layer.update()
        datarec.set_tracked(bpy.context.scene, True)
        for ob in obs:
            datarec.set_tracked(ob, True)
        settle()
        return obs

    def settle():
        bpy.context.view_layer.update()
        datarec.finish_operation("Change")
        for _ in range(3):
            time.sleep(datarec._settle_time() + 0.02)
            runtime.tick()

    def total():
        return sum(len(h.entries) for h in runtime.reg().all())

    def play(secs):
        """The timer as Blender runs it: ms of work in one second, and ticks in one second."""
        end, spent, n = pc() + secs, 0.0, 0
        while pc() < end:
            t = pc()
            wait = runtime.tick()
            spent += pc() - t
            n += 1
            time.sleep(wait)
        return round(spent * 1000 / secs, 4), round(n / secs, 1)

    out = {}
    if case == "idle":
        many()
        for _ in range(2000):
            runtime.tick()
        ts = []
        for _ in range(20):
            t = pc()
            for _ in range(500):
                runtime.tick()
            ts.append((pc() - t) * 2)        # ms per tick
        out = {"ms": statistics.median(ts)}
    elif case == "commit":
        H.fresh()
        ob = H.make_mesh(PTS, "Big")
        H.enter(ob, "SCULPT")
        runtime._tick_once()
        uid, ts = runtime.obj_uid(ob), []
        for seed in range(14):
            H.fake_stroke(ob, seed, 4000)
            runtime._DIRTY[uid] = time.time()
            runtime._STROKE_SEEN.add(uid)
            t = pc()
            runtime._tick_once()
            ts.append((pc() - t) * 1000)
        out = {"ms": statistics.median(ts[4:]), "steps": total(), "points": len(ob.data.vertices)}
    elif case == "move":
        obs, ts, had = many(), [], total()
        for r in range(9):
            for ob in obs:
                ob.location.z += 1.0
            bpy.context.view_layer.update()
            t = pc()
            datarec.finish_operation("Move")
            ts.append((pc() - t) * 1000)
        out = {"ms": statistics.median(ts[2:]), "steps": total() - had}
    else:
        if case.startswith("fail_big"):
            H.fresh()
            bad = H.make_mesh(PTS, "Big")
        else:
            bad = many()[N // 2]
        runtime.pack_idle_states(wait=True)
        runtime._maybe_pack = lambda: None
        tries, again = [], guard.again
        def counted(*a, **k):
            tries.append(pc())
            return again(*a, **k)
        guard.again = counted
        if case == "fail_none":
            play(3)
            out["ms"], out["ticks"] = play(SECS)
        elif case == "fail_rna":
            real = adapters.ADAPTERS["rna"].capture
            with mock.patch.object(adapters.ADAPTERS["rna"], "capture", lambda o: boom() if o == bad else real(o)):
                bad.location.z += 1.0
                bpy.context.view_layer.update()
                datarec.finish_operation("Move")
                play(WARM)                      # the growing waits are over
                out["ms"], out["ticks"] = play(SECS)
                out["fails"] = [w for w in guard.waiting()]
                out["tries"], out["gaps"] = len(tries), [round(b - a, 1) for a, b in zip(tries, tries[1:])]
        else:
            H.enter(bad, "SCULPT")
            runtime.tick()
            if case in ("fail_zero", "fail_bigzero"):
                play(3)
                out["ms"], out["ticks"] = play(SECS)
                out["product"] = guard.__file__
                print("CHILD " + json.dumps(out), flush=True)
                os._exit(0)
            with mock.patch.object(runtime, "_put_step" if hasattr(runtime, "_put_step") else "_observe", boom):
                H.fake_stroke(bad, 1)
                uid = runtime.obj_uid(bad)
                runtime._DIRTY[uid] = time.time()
                runtime._STROKE_SEEN.add(uid)
                play(WARM)
                out["ms"], out["ticks"] = play(SECS)
                out["fails"] = [w for w in guard.waiting()]
                out["tries"], out["gaps"] = len(tries), [round(b - a, 1) for a, b in zip(tries, tries[1:])]
    out["product"] = guard.__file__
    print("CHILD " + json.dumps(out), flush=True)
    os._exit(0)


def main(cases):
    new, base = os.environ["HS_W"], os.environ["HS_BASE"]
    engs = {new: os.environ["HS_ENG"], base: os.environ["HS_BASE_ENG"]}
    seen = set()
    for case in cases:
        trees = [("base", base), ("new", new)]
        got = {k: [] for k, _t in trees}
        for r in range(5):
            for k, tree in trees if r % 2 else trees[::-1]:
                env = dict(os.environ, G5_TREE=tree, PYTHONPATH=os.pathsep.join((tree, engs[tree])), PYTHONHASHSEED="0")
                p = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", case], env=env,
                                   capture_output=True, text=True, errors="replace")
                line = [l for l in p.stdout.splitlines() if l.startswith("CHILD ")]
                if not line:
                    print("RESULT", case, k, "DIED", p.returncode, (p.stdout + p.stderr)[-1500:], flush=True)
                    continue
                d = json.loads(line[0][6:])
                seen.add((k, d.pop("product")))
                got[k].append(d)
        row = {k: round(statistics.median(d["ms"] for d in v), 4) for k, v in got.items() if v}
        diff = f"{row['new'] - row['base']:+.4f} ms, {100 * (row['new'] / row['base'] - 1):+.1f} %" if len(row) == 2 else ""
        print("RESULT", case, row, diff, "all", {k: [round(d["ms"], 4) for d in v] for k, v in got.items()},
              {k: {x: y for x, y in v[0].items() if x != "ms"} for k, v in got.items() if v}, flush=True)
    print("RESULT products", sorted(seen), flush=True)


if sys.argv[1:2] == ["--child"]:
    child(sys.argv[2])
else:
    main(sys.argv[1:] or CASES)
